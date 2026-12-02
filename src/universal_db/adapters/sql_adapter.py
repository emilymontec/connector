"""
Adaptador para cualquier base de datos SQL soportada por SQLAlchemy:
PostgreSQL, MySQL/MariaDB, SQLite, SQL Server, etc.

Se usa un solo adaptador para todas porque SQLAlchemy ya resuelve las
diferencias de dialecto (comillas, tipos, parámetros...). Lo único que
cambia entre motores es la URL de conexión.

Soporta el contrato de Consulta completo (Fase 2): todos los
operadores, `ordenar_por`, paginación `limite`/`desde` (con OFFSET) y
`proyeccion` de columnas.

Fase 3: `buscar()` aplica un tope por defecto (LIMITE_POR_DEFECTO) si la
consulta no pide `limite`, y soporta paginación por cursor (keyset):
cuando la consulta trae `cursor`, se añade una condición
`columna > valor` (o `<` si el orden es descendente) en lugar de un
OFFSET, que es mucho más rápido en tablas grandes.

Fase 4: los nombres de tabla y columna NO se pueden parametrizar como
los valores normales (son identificadores SQL, no datos), así que si
vienen de afuera sin validar (por ejemplo, de la URL o el body de la
API HTTP: `POST /{base}/{coleccion}/buscar`) son una vía de inyección
o de exploración de esquema. Antes de usarlos, se validan contra un
patrón seguro (letras, dígitos y guion bajo, sin empezar por dígito) y
se rechazan si no cumplen, con `ErrorDeSeguridad`.

Fase 5: `insertar_muchos()`/`actualizar_muchos()` corren TODO el lote en
una sola transacción real (`motor.begin()` una vez, no una por
operación): si algo falla a mitad de camino, SQLAlchemy hace rollback
de todo — es el único adaptador del proyecto con esa garantía completa,
porque es el único con transacciones ACID de verdad. `transaccion()`
expone esa misma transacción para que el código de quien usa el
conector agrupe varias llamadas (`buscar`/`insertar`/`actualizar`/
`eliminar`) como una sola unidad atómica:

    with adaptador.transaccion() as tx:
        tx.actualizar("cuentas", {"id": origen}, {"saldo": saldo_origen - monto})
        tx.actualizar("cuentas", {"id": destino}, {"saldo": saldo_destino + monto})
    # si cualquiera de las dos líneas lanza, NINGUNA de las dos queda aplicada

`upsert()` también corre dentro de una sola transacción (reduce, pero
no elimina del todo, la ventana de carrera entre comprobar si existe y
decidir si inserta o actualiza — ver el docstring de
`AdaptadorBase.upsert`).
"""

import re
from contextlib import contextmanager
from typing import Any

from sqlalchemy import MetaData, Table, create_engine, delete, insert, select, text, update
from sqlalchemy.engine import Connection, Engine

from ..base_adapter import AdaptadorBase, ResultadoUpsert
from ..consulta import Consulta, FiltroCompatible, Operador, normalizar_consulta
from ..exceptions import ErrorDeConexion, ErrorDeConsulta, ErrorDeSeguridad

# Identificador SQL seguro: letras, dígitos y '_', sin empezar por dígito.
# No cubre nombres con comillas/acentos a propósito: son poco comunes y
# ampliar el patrón ensancha la superficie de ataque sin necesidad real.
_IDENTIFICADOR_VALIDO = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _validar_identificador(nombre: str, que_es: str = "nombre") -> str:
    if not isinstance(nombre, str) or not _IDENTIFICADOR_VALIDO.match(nombre):
        raise ErrorDeSeguridad(
            f"{que_es.capitalize()} inválido: {nombre!r}. Solo se permiten letras, "
            f"dígitos y '_', sin empezar por un dígito."
        )
    return nombre


class AdaptadorSQL(AdaptadorBase):
    # SQLAlchemy puede expresar los seis operadores de forma directa.
    OPERADORES_SOPORTADOS = frozenset(
        {
            Operador.IGUAL,
            Operador.DISTINTO,
            Operador.MAYOR_QUE,
            Operador.MENOR_QUE,
            Operador.EN_LISTA,
            Operador.CONTIENE,
        }
    )
    SOPORTA_TRANSACCION = True

    def __init__(self, url_conexion: str, pool_size: int = 5, echo: bool = False):
        try:
            self.motor: Engine = create_engine(url_conexion, pool_size=pool_size, echo=echo)
            # Conexión de prueba inmediata para fallar rápido si algo está mal.
            with self.motor.connect():
                pass
        except Exception as error:
            raise ErrorDeConexion(f"No se pudo conectar a la base SQL: {error}") from error

        self.metadata = MetaData()

    def _tabla(self, nombre_tabla: str) -> Table:
        _validar_identificador(nombre_tabla, "nombre de tabla")
        # autoload_with refleja la estructura real de la tabla desde la BD,
        # así no hay que declarar modelos a mano para cada tabla.
        return Table(nombre_tabla, self.metadata, autoload_with=self.motor)

    @staticmethod
    def _validar_columnas_de_consulta(consulta: Consulta) -> None:
        for condicion in consulta.condiciones:
            _validar_identificador(condicion.campo, "nombre de columna")
        if consulta.ordenar_por:
            _validar_identificador(consulta.ordenar_por.campo, "nombre de columna")
        if consulta.proyeccion:
            for campo in consulta.proyeccion:
                _validar_identificador(campo, "nombre de columna")

    @staticmethod
    def _validar_columnas_de_datos(datos: dict[str, Any]) -> None:
        for campo in datos:
            _validar_identificador(campo, "nombre de columna")

    def _condicion_sql(self, tabla: Table, condicion):
        columna = tabla.c[condicion.campo]
        valor = condicion.valor
        if condicion.operador is Operador.IGUAL:
            return columna == valor
        if condicion.operador is Operador.DISTINTO:
            return columna != valor
        if condicion.operador is Operador.MAYOR_QUE:
            return columna > valor
        if condicion.operador is Operador.MENOR_QUE:
            return columna < valor
        if condicion.operador is Operador.EN_LISTA:
            return columna.in_(valor)
        if condicion.operador is Operador.CONTIENE:
            return columna.contains(valor)
        raise AssertionError(f"Operador sin traducción SQL: {condicion.operador}")  # pragma: no cover

    def _aplicar_consulta(self, sentencia, tabla: Table, consulta: Consulta):
        for condicion in consulta.condiciones:
            sentencia = sentencia.where(self._condicion_sql(tabla, condicion))
        return sentencia

    def _condicion_cursor(self, tabla: Table, consulta: Consulta):
        """Condición keyset: arranca después del valor del cursor (sin OFFSET)."""
        orden = consulta.ordenar_por
        assert orden is not None  # garantizado por _validar_cursor
        columna = tabla.c[orden.campo]
        if orden.direccion == "desc":
            return columna < consulta.cursor
        return columna > consulta.cursor

    # --- Núcleo: cada operación recibe una conexión ya abierta --------------
    # Así tanto los métodos públicos (que abren su propia conexión/transacción
    # por llamada) como insertar_muchos/actualizar_muchos/upsert/transaccion()
    # (que abren UNA sola para varias operaciones) comparten la misma lógica.

    def _buscar_en(
        self, conexion: Connection, tabla_o_coleccion: str, filtro: FiltroCompatible = None
    ) -> list[dict[str, Any]]:
        consulta = self._normalizar(filtro)
        self._validar_columnas_de_consulta(consulta)
        tabla = self._tabla(tabla_o_coleccion)

        if consulta.proyeccion:
            columnas = [tabla.c[campo] for campo in consulta.proyeccion]
            sentencia = select(*columnas)
        else:
            sentencia = select(tabla)

        sentencia = self._aplicar_consulta(sentencia, tabla, consulta)

        if consulta.cursor is not None:
            sentencia = sentencia.where(self._condicion_cursor(tabla, consulta))

        if consulta.ordenar_por:
            columna_orden = tabla.c[consulta.ordenar_por.campo]
            sentencia = sentencia.order_by(
                columna_orden.desc() if consulta.ordenar_por.direccion == "desc" else columna_orden.asc()
            )

        limite = self._limite_efectivo(consulta)
        if limite is not None:
            sentencia = sentencia.limit(limite)
        if consulta.desde:
            sentencia = sentencia.offset(consulta.desde)

        filas = conexion.execute(sentencia).mappings().all()
        return [dict(fila) for fila in filas]

    def _insertar_en(self, conexion: Connection, tabla_o_coleccion: str, datos: dict[str, Any]) -> Any:
        self._validar_columnas_de_datos(datos)
        tabla = self._tabla(tabla_o_coleccion)
        resultado = conexion.execute(insert(tabla).values(**datos))
        # inserted_primary_key existe si la tabla tiene llave primaria autogenerada
        claves = resultado.inserted_primary_key
        return claves[0] if claves else None

    def _actualizar_en(
        self, conexion: Connection, tabla_o_coleccion: str, filtro: FiltroCompatible, datos: dict[str, Any]
    ) -> int:
        consulta = self._normalizar(filtro)
        self._validar_columnas_de_consulta(consulta)
        self._validar_columnas_de_datos(datos)
        tabla = self._tabla(tabla_o_coleccion)
        sentencia = update(tabla).values(**datos)
        sentencia = self._aplicar_consulta(sentencia, tabla, consulta)
        return conexion.execute(sentencia).rowcount

    def _eliminar_en(self, conexion: Connection, tabla_o_coleccion: str, filtro: FiltroCompatible) -> int:
        consulta = self._normalizar(filtro)
        self._validar_columnas_de_consulta(consulta)
        tabla = self._tabla(tabla_o_coleccion)
        sentencia = delete(tabla)
        sentencia = self._aplicar_consulta(sentencia, tabla, consulta)
        return conexion.execute(sentencia).rowcount

    def _upsert_en(
        self, conexion: Connection, tabla_o_coleccion: str, filtro: FiltroCompatible, datos: dict[str, Any]
    ) -> ResultadoUpsert:
        consulta = normalizar_consulta(filtro)
        valores_filtro: dict[str, Any] = {}
        for condicion in consulta.condiciones:
            if condicion.operador is not Operador.IGUAL:
                raise ErrorDeConsulta(
                    "upsert() solo acepta condiciones de igualdad en 'filtro': son los "
                    "valores que identifican el registro a crear si no existe. "
                    f"Se recibió el operador '{condicion.operador.value}'."
                )
            valores_filtro[condicion.campo] = condicion.valor

        coincide = self._buscar_en(
            conexion, tabla_o_coleccion, Consulta(condiciones=list(consulta.condiciones)).paginar(limite=1)
        )
        if coincide:
            modificados = self._actualizar_en(conexion, tabla_o_coleccion, filtro, datos)
            return ResultadoUpsert(operacion="actualizar", modificados=modificados)
        id_creado = self._insertar_en(conexion, tabla_o_coleccion, {**valores_filtro, **datos})
        return ResultadoUpsert(operacion="insertar", id=id_creado)

    # --- API pública: cada llamada abre su propia conexión/transacción -------

    def buscar(self, tabla_o_coleccion: str, filtro: FiltroCompatible = None) -> list[dict[str, Any]]:
        with self.motor.connect() as conexion:
            return self._buscar_en(conexion, tabla_o_coleccion, filtro)

    def insertar(self, tabla_o_coleccion: str, datos: dict[str, Any]) -> Any:
        with self.motor.begin() as conexion:  # begin() hace commit automático si no hay errores
            return self._insertar_en(conexion, tabla_o_coleccion, datos)

    def actualizar(self, tabla_o_coleccion: str, filtro: FiltroCompatible, datos: dict[str, Any]) -> int:
        with self.motor.begin() as conexion:
            return self._actualizar_en(conexion, tabla_o_coleccion, filtro, datos)

    def eliminar(self, tabla_o_coleccion: str, filtro: FiltroCompatible) -> int:
        with self.motor.begin() as conexion:
            return self._eliminar_en(conexion, tabla_o_coleccion, filtro)

    def upsert(self, tabla_o_coleccion: str, filtro: FiltroCompatible, datos: dict[str, Any]) -> ResultadoUpsert:
        with self.motor.begin() as conexion:
            return self._upsert_en(conexion, tabla_o_coleccion, filtro, datos)

    def insertar_muchos(self, tabla_o_coleccion: str, lista_de_datos: list[dict[str, Any]]) -> list[Any]:
        """Inserta todo el lote en UNA transacción: si algo falla, no queda nada insertado."""
        with self.motor.begin() as conexion:
            return [self._insertar_en(conexion, tabla_o_coleccion, datos) for datos in lista_de_datos]

    def actualizar_muchos(
        self, tabla_o_coleccion: str, actualizaciones: list[tuple[FiltroCompatible, dict[str, Any]]]
    ) -> int:
        """Aplica todo el lote en UNA transacción: si algo falla, ninguna actualización queda aplicada."""
        with self.motor.begin() as conexion:
            return sum(
                self._actualizar_en(conexion, tabla_o_coleccion, filtro, datos)
                for filtro, datos in actualizaciones
            )

    @contextmanager
    def transaccion(self):
        """Agrupa varias operaciones en una sola transacción real (ver docstring del módulo)."""
        with self.motor.begin() as conexion:
            yield _TransaccionSQL(self, conexion)

    def probar_conexion(self) -> bool:
        try:
            with self.motor.connect() as conexion:
                conexion.execute(text("SELECT 1"))
            return True
        except Exception:
            return False

    def cerrar(self) -> None:
        self.motor.dispose()


class _TransaccionSQL:
    """Lo que `AdaptadorSQL.transaccion()` entrega dentro del `with`.

    Misma API (buscar/insertar/actualizar/eliminar/upsert) que el
    adaptador, pero todas las llamadas comparten la MISMA conexión y
    transacción: se confirman juntas al salir del `with` sin errores, o
    se deshacen juntas si algo lanza una excepción.
    """

    def __init__(self, adaptador: AdaptadorSQL, conexion: Connection):
        self._adaptador = adaptador
        self._conexion = conexion

    def buscar(self, tabla_o_coleccion: str, filtro: FiltroCompatible = None) -> list[dict[str, Any]]:
        return self._adaptador._buscar_en(self._conexion, tabla_o_coleccion, filtro)

    def insertar(self, tabla_o_coleccion: str, datos: dict[str, Any]) -> Any:
        return self._adaptador._insertar_en(self._conexion, tabla_o_coleccion, datos)

    def actualizar(self, tabla_o_coleccion: str, filtro: FiltroCompatible, datos: dict[str, Any]) -> int:
        return self._adaptador._actualizar_en(self._conexion, tabla_o_coleccion, filtro, datos)

    def eliminar(self, tabla_o_coleccion: str, filtro: FiltroCompatible) -> int:
        return self._adaptador._eliminar_en(self._conexion, tabla_o_coleccion, filtro)

    def upsert(self, tabla_o_coleccion: str, filtro: FiltroCompatible, datos: dict[str, Any]) -> ResultadoUpsert:
        return self._adaptador._upsert_en(self._conexion, tabla_o_coleccion, filtro, datos)
