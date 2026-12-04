"""
Esquemas por tabla/colección, con Pydantic (Fase 6).

Define la forma esperada de los datos de una tabla/colección como un
modelo de Pydantic normal, y envuelve el adaptador con
`AdaptadorConEsquema` para que `insertar`/`actualizar`/`insertar_muchos`/
`actualizar_muchos`/`upsert` RECHACEN datos que no cumplen el esquema
ANTES de tocar la base, con un mensaje que dice exactamente qué campo
tiene el problema:

    from pydantic import BaseModel, EmailStr

    class Pedido(BaseModel):
        cliente: str
        total: float
        estado: str = "pendiente"

    adaptador = AdaptadorConEsquema(adaptador_real, {"pedidos": Pedido})
    adaptador.insertar("pedidos", {"cliente": "Ana", "total": "no es un número"})
    # ErrorDeValidacion: pedidos.total: Input should be a valid number [...]

Dos niveles de exigencia, a propósito:
  - `insertar()`/`insertar_muchos()` validan el registro COMPLETO contra
    el modelo (todos los campos requeridos deben estar).
  - `actualizar()`/`actualizar_muchos()` validan SOLO los campos que
    vienen en `datos`, cada uno contra el TIPO que el modelo declara
    para ese campo — una actualización parcial no tiene por qué traer
    todos los campos, así que exigir el modelo completo rechazaría
    actualizaciones válidas por "campos faltantes" que en realidad no
    se estaban tocando.
  - `upsert()` usa el nivel de `actualizar()` (campo por campo): esta
    envoltura no sabe, sin ejecutar la operación, si terminará
    insertando o actualizando, y exigir el modelo completo rechazaría
    upserts legítimos que solo traen los campos que cambian.

`esquema.py` también ofrece, aparte del wrapper:
  - `comparar_esquema_sql()`: compara un modelo contra la estructura
    REAL de una tabla SQL (vía reflexión de SQLAlchemy) y reporta
    columnas que faltan, columnas de más, y tipos que no coinciden —
    para detectar que el modelo quedó desactualizado respecto a la
    base, no al revés.
  - `metadata_desde_esquemas()`: arma un `MetaData` de SQLAlchemy a
    partir de los modelos registrados, para que Alembic pueda comparar
    "lo que el código espera" contra la base real y generar
    migraciones (ver `migrations/env.py` y la sección de Alembic en el
    README).
  - `generar_modelo_desde_tabla()`: el camino inverso — a partir de una
    tabla SQL ya existente, genera el código fuente de un modelo de
    Pydantic que la describe (ver `scripts/generar_esquema.py`).

NoSQL (Mongo/Firebase/Redis) no tiene un "esquema real" contra el cual
comparar como sí lo tiene una tabla SQL — son schemaless por diseño.
Ahí `AdaptadorConEsquema` sigue funcionando igual (validación de
aplicación antes de escribir), pero `comparar_esquema_sql()` y la
integración con Alembic son, como dice el nombre, específicas de SQL.
"""

from __future__ import annotations

import builtins
import datetime
import decimal
import typing
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, get_args, get_origin

from pydantic import BaseModel, TypeAdapter, ValidationError

from .base_adapter import AdaptadorBase, ResultadoUpsert
from .consulta import FiltroCompatible
from .exceptions import ErrorDeValidacion

# --- Formateo de errores de Pydantic -----------------------------------------


def _formatear_errores_pydantic(tabla_o_coleccion: str, error: ValidationError) -> str:
    partes = []
    for detalle in error.errors():
        campo = ".".join(str(parte) for parte in detalle["loc"]) or "(raíz)"
        partes.append(f"{tabla_o_coleccion}.{campo}: {detalle['msg']}")
    return "; ".join(partes)


def _validar_insercion(
    modelo: type[BaseModel], tabla_o_coleccion: str, datos: dict[str, Any], indice: int | None = None
) -> None:
    """Valida un registro COMPLETO (todos los campos requeridos deben estar)."""
    try:
        modelo.model_validate(datos)
    except ValidationError as error:
        prefijo = f"{tabla_o_coleccion}[{indice}]" if indice is not None else tabla_o_coleccion
        raise ErrorDeValidacion(_formatear_errores_pydantic(prefijo, error)) from error


def _validar_campos_parciales(
    modelo: type[BaseModel], tabla_o_coleccion: str, datos: dict[str, Any], indice: int | None = None
) -> None:
    """Valida SOLO los campos presentes en `datos`, cada uno contra su tipo declarado.

    Campos en `datos` que el modelo no declara se dejan pasar sin
    validar: el esquema describe lo que el modelo SÍ conoce, no una
    lista blanca estricta de campos permitidos (eso sería un cambio de
    comportamiento mucho más agresivo que "validar tipos").
    """
    errores = []
    for campo, valor in datos.items():
        campo_declarado = modelo.model_fields.get(campo)
        if campo_declarado is None:
            continue
        adaptador_tipo = TypeAdapter(campo_declarado.annotation)
        try:
            adaptador_tipo.validate_python(valor)
        except ValidationError as error:
            for detalle in error.errors():
                errores.append(f"{campo}: {detalle['msg']}")

    if errores:
        prefijo = f"{tabla_o_coleccion}[{indice}]" if indice is not None else tabla_o_coleccion
        mensaje = "; ".join(f"{prefijo}.{item}" for item in errores)
        raise ErrorDeValidacion(mensaje)


# --- El envoltorio ------------------------------------------------------------


class AdaptadorConEsquema(AdaptadorBase):
    """Envuelve un adaptador y valida los datos contra un esquema por tabla ANTES de escribir."""

    def __init__(self, adaptador: AdaptadorBase, esquemas: dict[str, type[BaseModel]]):
        self._adaptador = adaptador
        self.esquemas = dict(esquemas)
        self.OPERADORES_SOPORTADOS = adaptador.OPERADORES_SOPORTADOS
        self.SOPORTA_ORDEN = adaptador.SOPORTA_ORDEN
        self.SOPORTA_PAGINACION = adaptador.SOPORTA_PAGINACION
        self.SOPORTA_PROYECCION = adaptador.SOPORTA_PROYECCION
        self.SOPORTA_CURSOR = adaptador.SOPORTA_CURSOR
        self.SOPORTA_TRANSACCION = adaptador.SOPORTA_TRANSACCION
        self.LIMITE_POR_DEFECTO = adaptador.LIMITE_POR_DEFECTO

    @property
    def adaptador(self) -> AdaptadorBase:
        """El adaptador real envuelto (por si hace falta saltarse la validación)."""
        return self._adaptador

    def _modelo_de(self, tabla_o_coleccion: str) -> type[BaseModel] | None:
        return self.esquemas.get(tabla_o_coleccion)

    def buscar(self, tabla_o_coleccion: str, filtro: FiltroCompatible = None) -> list[dict[str, Any]]:
        return self._adaptador.buscar(tabla_o_coleccion, filtro)

    def iterar(
        self,
        tabla_o_coleccion: str,
        filtro: FiltroCompatible = None,
        tamano_lote: int = 1000,
        campo_cursor: str = "id",
    ) -> Iterator[dict[str, Any]]:
        yield from self._adaptador.iterar(tabla_o_coleccion, filtro, tamano_lote, campo_cursor)

    def insertar(self, tabla_o_coleccion: str, datos: dict[str, Any]) -> Any:
        modelo = self._modelo_de(tabla_o_coleccion)
        if modelo is not None:
            _validar_insercion(modelo, tabla_o_coleccion, datos)
        return self._adaptador.insertar(tabla_o_coleccion, datos)

    def actualizar(self, tabla_o_coleccion: str, filtro: FiltroCompatible, datos: dict[str, Any]) -> int:
        modelo = self._modelo_de(tabla_o_coleccion)
        if modelo is not None:
            _validar_campos_parciales(modelo, tabla_o_coleccion, datos)
        return self._adaptador.actualizar(tabla_o_coleccion, filtro, datos)

    def eliminar(self, tabla_o_coleccion: str, filtro: FiltroCompatible) -> int:
        return self._adaptador.eliminar(tabla_o_coleccion, filtro)

    def insertar_muchos(self, tabla_o_coleccion: str, lista_de_datos: list[dict[str, Any]]) -> list[Any]:
        modelo = self._modelo_de(tabla_o_coleccion)
        if modelo is not None:
            for indice, datos in enumerate(lista_de_datos):
                _validar_insercion(modelo, tabla_o_coleccion, datos, indice=indice)
        return self._adaptador.insertar_muchos(tabla_o_coleccion, lista_de_datos)

    def actualizar_muchos(
        self, tabla_o_coleccion: str, actualizaciones: list[tuple[FiltroCompatible, dict[str, Any]]]
    ) -> int:
        modelo = self._modelo_de(tabla_o_coleccion)
        if modelo is not None:
            for indice, (_filtro, datos) in enumerate(actualizaciones):
                _validar_campos_parciales(modelo, tabla_o_coleccion, datos, indice=indice)
        return self._adaptador.actualizar_muchos(tabla_o_coleccion, actualizaciones)

    def upsert(self, tabla_o_coleccion: str, filtro: FiltroCompatible, datos: dict[str, Any]) -> ResultadoUpsert:
        modelo = self._modelo_de(tabla_o_coleccion)
        if modelo is not None:
            # Nivel "parcial": ver el docstring del módulo para por qué
            # no se exige el modelo completo aquí.
            _validar_campos_parciales(modelo, tabla_o_coleccion, datos)
        return self._adaptador.upsert(tabla_o_coleccion, filtro, datos)

    def transaccion(self):
        # Una transacción trabaja directo con el motor real (ver el
        # mismo razonamiento en cache.py/redaccion.py/idempotencia.py);
        # no se valida nada aquí para no esconder en qué paso exacto
        # falló una validación dentro del bloque `with`.
        return self._adaptador.transaccion()

    def probar_conexion(self) -> bool:
        return self._adaptador.probar_conexion()

    def cerrar(self) -> None:
        self._adaptador.cerrar()


# --- Comparación contra una tabla SQL real -----------------------------------


@dataclass
class ReporteEsquema:
    """Lo que devuelve `comparar_esquema_sql()`: en qué se diferencian modelo y tabla real."""

    columnas_faltantes_en_la_base: list[str] = field(default_factory=list)
    columnas_de_mas_en_la_base: list[str] = field(default_factory=list)
    tipos_distintos: list[str] = field(default_factory=list)

    @property
    def coincide(self) -> bool:
        return not (self.columnas_faltantes_en_la_base or self.columnas_de_mas_en_la_base or self.tipos_distintos)

    def __str__(self) -> str:
        if self.coincide:
            return "El esquema coincide con la estructura real de la tabla."
        lineas = []
        if self.columnas_faltantes_en_la_base:
            lineas.append(
                "El modelo tiene campos que NO existen en la tabla: "
                + ", ".join(self.columnas_faltantes_en_la_base)
            )
        if self.columnas_de_mas_en_la_base:
            lineas.append(
                "La tabla tiene columnas que el modelo no declara: "
                + ", ".join(self.columnas_de_mas_en_la_base)
            )
        if self.tipos_distintos:
            lineas.append("Tipos que no coinciden: " + "; ".join(self.tipos_distintos))
        return "\n".join(lineas)


def _tipo_base(anotacion: Any) -> Any:
    """Quita el `| None` / `Optional[...]` de una anotación, para comparar el tipo real."""
    origen = get_origin(anotacion)
    if origen is typing.Union or (origen is not None and origen.__name__ == "UnionType"):
        argumentos = [arg for arg in get_args(anotacion) if arg is not type(None)]
        if len(argumentos) == 1:
            return argumentos[0]
    return anotacion


_CATEGORIA_POR_TIPO_PYTHON = {
    int: "entero",
    float: "decimal",
    decimal.Decimal: "decimal",
    str: "texto",
    bool: "booleano",
    datetime.datetime: "fecha_hora",
    datetime.date: "fecha",
    bytes: "binario",
    dict: "json",
    list: "json",
}


def _categoria_de_tipo_python(anotacion: Any) -> str:
    tipo = _tipo_base(anotacion)
    origen = get_origin(tipo)
    if origen in (dict, list, builtins.list, builtins.dict):
        return "json"
    return _CATEGORIA_POR_TIPO_PYTHON.get(tipo, "desconocido")


def _categoria_de_columna_sql(tipo_columna: Any) -> str:
    # Import perezoso: sqlalchemy no hace falta para nada más en este módulo.
    import sqlalchemy as sa

    mapa: list[tuple[type, str]] = [
        (sa.Boolean, "booleano"),  # ANTES que Integer: Boolean hereda de Integer en algunos dialectos
        (sa.Integer, "entero"),
        (sa.Float, "decimal"),
        (sa.Numeric, "decimal"),
        (sa.DateTime, "fecha_hora"),
        (sa.Date, "fecha"),
        (sa.LargeBinary, "binario"),
        (sa.JSON, "json"),
        (sa.String, "texto"),
        (sa.Text, "texto"),
    ]
    for clase_sa, categoria in mapa:
        if isinstance(tipo_columna, clase_sa):
            return categoria
    return "desconocido"


def _adaptador_real(adaptador: Any) -> Any:
    """Si `adaptador` está envuelto (caché, redacción, idempotencia, otro esquema...), llega hasta el real."""
    while hasattr(adaptador, "adaptador"):
        adaptador = adaptador.adaptador
    return adaptador


def comparar_esquema_sql(adaptador_sql, tabla_o_coleccion: str, modelo: type[BaseModel]) -> ReporteEsquema:
    """Compara `modelo` contra la estructura REAL de `tabla_o_coleccion` en la base SQL.

    `adaptador_sql` es una instancia de `AdaptadorSQL`, envuelta o no
    (se desenrolla `AdaptadorConCache`/`AdaptadorConRedaccion`/etc. si
    hace falta). Se pide así, sin importar el tipo directamente, para
    no obligar a este módulo a depender de SQLAlchemy si solo se usa la
    parte de validación en aplicación. Lee la tabla por reflexión (la
    misma que usa `buscar`/`insertar`/etc.), así que refleja la base TAL
    COMO ESTÁ ahora mismo, no una copia vieja.
    """
    tabla = _adaptador_real(adaptador_sql)._tabla(tabla_o_coleccion)  # reutiliza reflexión + validación de nombre
    columnas_reales = {columna.name: columna for columna in tabla.columns}

    reporte = ReporteEsquema()
    campos_modelo = set(modelo.model_fields)

    reporte.columnas_faltantes_en_la_base = sorted(campos_modelo - set(columnas_reales))
    reporte.columnas_de_mas_en_la_base = sorted(set(columnas_reales) - campos_modelo)

    for campo in sorted(campos_modelo & set(columnas_reales)):
        categoria_modelo = _categoria_de_tipo_python(modelo.model_fields[campo].annotation)
        categoria_columna = _categoria_de_columna_sql(columnas_reales[campo].type)
        if categoria_modelo == "desconocido" or categoria_columna == "desconocido":
            continue  # no se pudo clasificar alguno de los dos lados: no se reporta un falso positivo
        if categoria_modelo != categoria_columna:
            reporte.tipos_distintos.append(
                f"{campo} (modelo: {categoria_modelo}, columna real: {categoria_columna})"
            )

    return reporte


def metadata_desde_esquemas(esquemas: dict[str, type[BaseModel]]):
    """Arma un `MetaData` de SQLAlchemy a partir de los modelos registrados, para Alembic.

    Alembic compara este `MetaData` ("lo que el código dice que debería
    existir") contra la base real para generar migraciones automáticas
    (`alembic revision --autogenerate`) — ver `migrations/env.py`.
    """
    import sqlalchemy as sa

    _SQLALCHEMY_POR_CATEGORIA = {
        "entero": sa.Integer,
        "decimal": sa.Float,
        "texto": sa.Text,
        "booleano": sa.Boolean,
        "fecha_hora": sa.DateTime,
        "fecha": sa.Date,
        "binario": sa.LargeBinary,
        "json": sa.JSON,
    }

    metadata = sa.MetaData()
    for tabla_o_coleccion, modelo in esquemas.items():
        columnas = []
        for nombre_campo, campo in modelo.model_fields.items():
            categoria = _categoria_de_tipo_python(campo.annotation)
            tipo_sa = _SQLALCHEMY_POR_CATEGORIA.get(categoria, sa.Text)
            columnas.append(sa.Column(nombre_campo, tipo_sa, nullable=not campo.is_required()))
        sa.Table(tabla_o_coleccion, metadata, *columnas)
    return metadata


def generar_modelo_desde_tabla(adaptador_sql, tabla_o_coleccion: str, nombre_clase: str | None = None) -> str:
    """Genera el código fuente de un modelo de Pydantic a partir de una tabla SQL YA EXISTENTE.

    Lee la estructura real por reflexión y hace el camino inverso de
    `comparar_esquema_sql`/`metadata_desde_esquemas`: en vez de exigir
    que alguien escriba el modelo a mano antes de tener datos, parte de
    lo que ya hay en la base. Devuelve el código como texto — a
    propósito no escribe el archivo ni importa el resultado, para que
    quien lo use lo revise antes de incorporarlo (ver
    `scripts/generar_esquema.py`).
    """
    import sqlalchemy as sa

    _PYTHON_POR_CATEGORIA = {
        "entero": "int",
        "decimal": "float",
        "texto": "str",
        "booleano": "bool",
        "fecha_hora": "datetime.datetime",
        "fecha": "datetime.date",
        "binario": "bytes",
        "json": "dict",
        "desconocido": "typing.Any",
    }

    tabla = _adaptador_real(adaptador_sql)._tabla(tabla_o_coleccion)
    nombre_clase = nombre_clase or "".join(parte.capitalize() for parte in tabla_o_coleccion.split("_"))

    lineas = [
        "import datetime",
        "import typing",
        "",
        "from pydantic import BaseModel",
        "",
        "",
        f"class {nombre_clase}(BaseModel):",
    ]
    for columna in tabla.columns:
        categoria = _categoria_de_columna_sql(columna.type)
        tipo_python = _PYTHON_POR_CATEGORIA.get(categoria, "typing.Any")
        if columna.nullable:
            tipo_python = f"{tipo_python} | None"
            valor_por_defecto = " = None"
        else:
            valor_por_defecto = ""
        lineas.append(f"    {columna.name}: {tipo_python}{valor_por_defecto}")

    return "\n".join(lineas) + "\n"
