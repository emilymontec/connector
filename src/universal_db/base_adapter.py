"""
Contrato que debe cumplir cualquier adaptador de base de datos.

Toda la app habla con las bases de datos a través de estos cuatro
métodos. No importa si por debajo hay SQL, documentos o lo que sea:
quien use un adaptador siempre llama buscar / insertar / actualizar /
eliminar con el mismo formato de argumentos (nombre de tabla o
colección + un filtro).

Desde la Fase 2, el filtro puede ser:
  - un diccionario simple `{"columna": valor}` (como antes, se sigue
    aceptando y se interpreta como condiciones de igualdad), o
  - un objeto `Consulta` (ver consulta.py) que soporta operadores
    (igual, distinto, mayor_que, menor_que, en_lista, contiene),
    orden, paginación (limite/desde) y proyección de campos.

Cada adaptador declara en `OPERADORES_SOPORTADOS` qué operadores de
`Consulta` puede ejecutar de verdad en su motor, y debe llamar a
`_normalizar()` antes de traducir la consulta, para fallar con un
mensaje claro (`OperadorNoSoportado`) en vez de un error oscuro del
driver subyacente o, peor, un resultado incorrecto silencioso.

Desde la Fase 3:
  - `buscar()` aplica un tope por defecto (`LIMITE_POR_DEFECTO`) cuando
    la consulta no pide `limite`, para no cargar tablas enormes enteras
    sin querer. La `Consulta` puede anular ese tope con `.todos()`.
  - Si la consulta pide un `cursor` (paginación por keyset), el adaptador
    lo traduce a su motor en vez de usar un OFFSET.
  - `iterar()` recorre todos los resultados por lotes, sin cargarlos
    todos en memoria, apoyándose en `buscar()` + cursor.

Desde la Fase 5:
  - `insertar_muchos()`/`actualizar_muchos()` procesan varios registros
    en un solo viaje (o el mínimo posible) a la base. Aquí se ofrece una
    implementación GENÉRICA (secuencial, NO atómica) para que cualquier
    adaptador funcione sin más; los adaptadores que pueden dar una
    garantía real de "todo o nada" (SQL con una transacción, Mongo con
    una sesión, Redis con un pipeline, Firestore con un batch) la
    sobreescriben — ver el docstring de cada adaptador para lo que
    garantiza realmente.
  - `upsert()` (inserta si no existe, actualiza si ya existe) también
    tiene una implementación genérica ("buscar, luego decidir"), que
    documentadamente NO es segura ante upserts concurrentes para la
    misma clave (hay una ventana entre el `buscar` y el
    `insertar`/`actualizar`). Mongo la sobreescribe con su `upsert`
    nativo, que sí es atómico por documento.
  - `transaccion()` da una transacción real multi-operación DENTRO de
    un mismo motor (hoy, solo SQL). Por defecto lanza
    `ErrorDeTransaccionNoSoportada`: usa `Saga` (`saga.py`) para
    coordinar escrituras que cruzan VARIAS bases, que es un problema
    distinto (ver el docstring de `saga.py`).
"""

from abc import ABC, abstractmethod
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import Any

from .consulta import Consulta, FiltroCompatible, Operador, normalizar_consulta
from .exceptions import ErrorDeConsulta, ErrorDeTransaccionNoSoportada, OperadorNoSoportado


@dataclass(frozen=True)
class ResultadoUpsert:
    """Lo que devuelve `upsert()`: qué pasó, y el dato relevante según el caso."""

    operacion: str  # "insertar" o "actualizar"
    id: Any = None  # solo si operacion == "insertar"
    modificados: int = 0  # solo si operacion == "actualizar"


class AdaptadorBase(ABC):
    """Interfaz común para todos los adaptadores de base de datos."""

    #: Operadores de `Consulta` que este adaptador sabe traducir a su motor.
    #: Cada subclase DEBE sobreescribirlo.
    OPERADORES_SOPORTADOS: frozenset[Operador] = frozenset()

    #: Si el motor soporta `ordenar_por`, `limite`/`desde` y `proyeccion`.
    SOPORTA_ORDEN: bool = True
    SOPORTA_PAGINACION: bool = True
    SOPORTA_PROYECCION: bool = True

    #: Si el motor sabe continuar a partir de un valor (`cursor`) sin usar OFFSET.
    SOPORTA_CURSOR: bool = True

    #: Si `transaccion()` da una transacción real multi-operación (Fase 5).
    #: Por defecto no (ver `transaccion()` más abajo); hoy solo `AdaptadorSQL` la soporta.
    SOPORTA_TRANSACCION: bool = False

    #: Tope de registros que devuelve `buscar()` cuando la consulta no pide
    #: `limite` (se puede anular con `Consulta().todos()`).
    LIMITE_POR_DEFECTO: int = 100

    def _normalizar(self, filtro: FiltroCompatible) -> Consulta:
        """Convierte dict -> Consulta (compatibilidad) y valida operadores."""
        consulta = normalizar_consulta(filtro)
        self._validar_operadores(consulta)
        return consulta

    def _validar_operadores(self, consulta: Consulta) -> None:
        no_soportados = consulta.operadores_usados() - self.OPERADORES_SOPORTADOS
        if no_soportados:
            nombres = ", ".join(sorted(operador.value for operador in no_soportados))
            raise OperadorNoSoportado(
                f"{type(self).__name__} no soporta el/los operador(es): {nombres}. "
                f"Operadores soportados: {sorted(op.value for op in self.OPERADORES_SOPORTADOS)}"
            )
        if consulta.ordenar_por is not None and not self.SOPORTA_ORDEN:
            raise OperadorNoSoportado(f"{type(self).__name__} no soporta 'ordenar_por'")
        if (consulta.limite is not None or consulta.desde is not None) and not self.SOPORTA_PAGINACION:
            raise OperadorNoSoportado(f"{type(self).__name__} no soporta paginación (limite/desde)")
        if consulta.proyeccion is not None and not self.SOPORTA_PROYECCION:
            raise OperadorNoSoportado(f"{type(self).__name__} no soporta 'proyeccion'")
        self._validar_cursor(consulta)

    def _validar_cursor(self, consulta: Consulta) -> None:
        if consulta.cursor is None:
            return
        if not self.SOPORTA_CURSOR:
            raise OperadorNoSoportado(
                f"{type(self).__name__} no soporta paginación por cursor; "
                f"usa 'limite'/'desde' o 'iterar()'"
            )
        if consulta.ordenar_por is None:
            raise ErrorDeConsulta(
                "La paginación por cursor necesita un orden estable: "
                "llama antes a Consulta().ordenar(campo, direccion)."
            )
        if consulta.desde:
            raise ErrorDeConsulta(
                "No combines 'desde' (OFFSET) con 'cursor' en la misma consulta: "
                "el cursor ya indica desde dónde continuar."
            )

    def _limite_efectivo(self, consulta: Consulta) -> int | None:
        """Límite real a aplicar en `buscar()`: el pedido, o el tope por defecto."""
        if consulta.sin_limite:
            return None
        if consulta.limite is not None:
            return consulta.limite
        return self.LIMITE_POR_DEFECTO

    @staticmethod
    def _con_todos(consulta: Consulta) -> Consulta:
        """Copia la consulta anulando el tope por defecto, sin mutar la original."""
        return replace(consulta, sin_limite=True)

    @abstractmethod
    def buscar(self, tabla_o_coleccion: str, filtro: FiltroCompatible = None) -> list[dict[str, Any]]:
        """Devuelve una lista de registros/documentos que cumplen la consulta.

        `filtro` acepta un dict simple de igualdad o una `Consulta`
        (ver consulta.py) con operadores, orden, paginación y proyección.
        Si la consulta no pide `limite`, se devuelven como máximo
        `LIMITE_POR_DEFECTO` registros (usa `Consulta().todos()` para traerlos todos).
        """

    def iterar(
        self,
        tabla_o_coleccion: str,
        filtro: FiltroCompatible = None,
        tamano_lote: int = 1000,
        campo_cursor: str = "id",
    ) -> Iterator[dict[str, Any]]:
        """Genera todos los registros que cumplen la consulta, por lotes.

        Procesa grandes volúmenes sin cargarlos todos en memoria: pide
        `tamano_lote` registros, los entrega uno a uno, y continúa desde
        el último con paginación por cursor sobre `campo_cursor`.

        Se ignoran el `limite`, `desde`, `cursor` y `ordenar_por` del
        filtro de entrada: `iterar` recorre TODO, ordenando por
        `campo_cursor` ascendente. Los adaptadores con streaming nativo
        (Mongo, Firebase) o con carga completa en una sola pasada (Redis)
        lo sobrescriben.
        """
        consulta = self._normalizar(filtro)
        cursor: Any | None = None
        while True:
            lote = self.buscar(
                tabla_o_coleccion,
                Consulta(
                    condiciones=list(consulta.condiciones),
                    proyeccion=consulta.proyeccion,
                )
                .ordenar(campo_cursor, "asc")
                .paginar(tamano_lote, 0)
                .desde_cursor(cursor),
            )
            if not lote:
                return
            yield from lote
            if len(lote) < tamano_lote:
                return
            cursor = lote[-1][campo_cursor]

    @abstractmethod
    def insertar(self, tabla_o_coleccion: str, datos: dict[str, Any]) -> Any:
        """Inserta un registro/documento. Devuelve el id generado si aplica."""

    @abstractmethod
    def actualizar(self, tabla_o_coleccion: str, filtro: FiltroCompatible, datos: dict[str, Any]) -> int:
        """Actualiza los registros que cumplen el filtro. Devuelve cuántos se modificaron."""

    @abstractmethod
    def eliminar(self, tabla_o_coleccion: str, filtro: FiltroCompatible) -> int:
        """Elimina los registros que cumplen el filtro. Devuelve cuántos se borraron."""

    def insertar_muchos(self, tabla_o_coleccion: str, lista_de_datos: list[dict[str, Any]]) -> list[Any]:
        """Inserta varios registros. Devuelve la lista de ids, en el mismo orden.

        Implementación genérica: un `insertar()` por registro, SIN
        garantía de atomicidad (un fallo a mitad de la lista deja los
        anteriores ya insertados). Los adaptadores que sí pueden dar
        "todo o nada" dentro de un motor (SQL, Redis, Firebase) lo
        sobreescriben — ver su propio docstring para los detalles.
        """
        return [self.insertar(tabla_o_coleccion, datos) for datos in lista_de_datos]

    def actualizar_muchos(
        self, tabla_o_coleccion: str, actualizaciones: list[tuple[FiltroCompatible, dict[str, Any]]]
    ) -> int:
        """Aplica varias actualizaciones `(filtro, datos)`. Devuelve el total de registros modificados.

        Útil cuando cada registro necesita un valor distinto (si todos
        reciben el mismo cambio, un solo `actualizar()` con un filtro
        que los cubra a todos ya es más simple y eficiente).

        Implementación genérica: un `actualizar()` por par, SIN garantía
        de atomicidad. Ver el docstring de cada adaptador para lo que
        sobreescribe.
        """
        total = 0
        for filtro, datos in actualizaciones:
            total += self.actualizar(tabla_o_coleccion, filtro, datos)
        return total

    def upsert(self, tabla_o_coleccion: str, filtro: FiltroCompatible, datos: dict[str, Any]) -> ResultadoUpsert:
        """Actualiza el/los registro(s) que cumplen `filtro`, o inserta uno nuevo si no hay ninguno.

        `filtro` debe ser condiciones de IGUALDAD únicamente (un dict
        simple, o una `Consulta` sin más operador que `igual`): son los
        valores que identifican el registro a crear si no existe, así
        que operadores como `mayor_que` no tienen un "valor" único que
        copiar al registro nuevo. Si `filtro` trae otro operador, se
        lanza `ErrorDeConsulta`.

        Implementación genérica ("buscar, luego decidir"): NO es segura
        ante upserts concurrentes para la misma clave — hay una ventana
        de tiempo entre el `buscar()` y el `insertar()`/`actualizar()`
        en la que otro proceso podría colarse. `AdaptadorMongo` la
        sobreescribe con su `upsert` nativo (atómico por documento);
        para los demás, si necesitas concurrencia segura, usa una
        restricción UNIQUE en la base y maneja el error de violación
        tú mismo, o usa `transaccion()` con tu propio bloqueo.
        """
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

        coincide = self.buscar(
            tabla_o_coleccion, Consulta(condiciones=list(consulta.condiciones)).paginar(limite=1)
        )
        if coincide:
            modificados = self.actualizar(tabla_o_coleccion, filtro, datos)
            return ResultadoUpsert(operacion="actualizar", modificados=modificados)

        id_creado = self.insertar(tabla_o_coleccion, {**valores_filtro, **datos})
        return ResultadoUpsert(operacion="insertar", id=id_creado)

    @contextmanager
    def transaccion(self):
        """Transacción real multi-operación DENTRO de este motor (ver docstring del módulo).

        Por defecto, no soportada. `AdaptadorSQL` la sobreescribe.
        """
        raise ErrorDeTransaccionNoSoportada(
            f"{type(self).__name__} no ofrece transacciones reales multi-operación. "
            f"Para cruzar varias bases, usa Saga (universal_db.saga)."
        )
        yield  # pragma: no cover - nunca se alcanza; existe para que el método sea un generador

    @abstractmethod
    def probar_conexion(self) -> bool:
        """Devuelve True si la base de datos responde, False si no."""

    @abstractmethod
    def cerrar(self) -> None:
        """Cierra la conexión de forma ordenada."""
