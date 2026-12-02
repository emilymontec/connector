"""
Caché opcional de resultados de `buscar()` usando Redis (Fase 3).

Consultar la misma consulta repetidamente (típico en un dashboard, un
endpoint caliente, o catálogos que casi no cambian) hace trabajo de más.
Aquí se ofrece una capa de caché con tiempo de vida (TTL) configurable:

  - `CacheRedis`: guarda/listar/invalidar valores en Redis como JSON.
  - `AdaptadorConCache`: envuelve cualquier adaptador y cachea las
    lecturas (`buscar`), invalidando la caché de una tabla cuando hay
    escrituras (`insertar`/`actualizar`/`eliminar`).

Es opcional: si no se configura, nada cambia. Se activa por base en el
YAML (`cache: {url, ttl, prefijo}`) y el `FabricaAdaptadores` se encarga
de envolver el adaptador.

Nota honesta: los valores se guardan como JSON, así que al leerlos vuelven
como tipos JSON (una fecha se recupera como texto, por ejemplo). Para
respuestas de API y catálogos es de sobra; si necesitas tipos exactos,
no caches esa consulta.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from typing import Any, Protocol

from .base_adapter import AdaptadorBase, ResultadoUpsert
from .consulta import Consulta, FiltroCompatible

logger = logging.getLogger("universal_db.cache")

PREFIJO_CACHE_POR_DEFECTO = "udb:cache:"
TTL_POR_DEFECTO = 60


class ProtocoloCache(Protocol):
    """Lo mínimo que necesita `AdaptadorConCache` (facilita pruebas con un doble)."""

    def obtener(self, clave: str) -> Any | None: ...

    def guardar(self, clave: str, valor: Any) -> None: ...

    def invalidar_tabla(self, tabla: str) -> int: ...


class CacheRedis:
    """Caché en Redis con TTL configurable.

    Parámetros:
        url_conexion: URL de Redis (p. ej. redis://localhost:6379/0).
        ttl_segundos: cuánto vive cada entrada antes de expirar.
        prefijo: prefijo de las claves (para no chocar con otras apps).
        cliente: cliente Redis ya construido (útil en pruebas); si se pasa,
            se ignora `url_conexion`.
    """

    def __init__(
        self,
        url_conexion: str | None = None,
        ttl_segundos: int = TTL_POR_DEFECTO,
        prefijo: str = PREFIJO_CACHE_POR_DEFECTO,
        cliente: Any | None = None,
    ):
        if cliente is not None:
            self.cliente = cliente
        else:
            import redis  # import perezoso: solo se necesita si de verdad se usa la caché

            self.cliente = redis.from_url(url_conexion, decode_responses=True)
        self.ttl_segundos = ttl_segundos
        self.prefijo = prefijo

    def _completa(self, clave: str) -> str:
        return f"{self.prefijo}{clave}"

    def obtener(self, clave: str) -> Any | None:
        crudo = self.cliente.get(self._completa(clave))
        if crudo is None:
            return None
        return json.loads(crudo)

    def guardar(self, clave: str, valor: Any) -> None:
        # default=str evita reventar con tipos no JSON (fechas, Decimal, ObjectId...).
        self.cliente.set(self._completa(clave), json.dumps(valor, default=str), ex=self.ttl_segundos)

    def invalidar_tabla(self, tabla: str) -> int:
        """Borra todas las entradas cacheadas de una tabla. Devuelve cuántas borró."""
        borradas = 0
        for clave in self.cliente.scan_iter(f"{self.prefijo}{tabla}:*"):
            self.cliente.delete(clave)
            borradas += 1
        return borradas

    def cerrar(self) -> None:
        try:
            self.cliente.close()
        except Exception as error:  # pragma: no cover - cierre best-effort
            logger.warning("Error cerrando la caché Redis: %s", error)


class AdaptadorConCache(AdaptadorBase):
    """Envuelve un adaptador y cachea `buscar()`, invalidando al escribir.

    Solo se cachean las lecturas: `insertar`, `actualizar` y `eliminar`
    pasan directo al adaptador real y después invalidan la caché de la
    tabla afectada (para no devolver datos obsoletos).
    """

    def __init__(self, adaptador: AdaptadorBase, cache: ProtocoloCache):
        self._adaptador = adaptador
        self._cache = cache
        # Se heredan las capacidades del adaptador envuelto: la caché no
        # cambia qué operadores ni qué paginación soporta el motor real.
        self.OPERADORES_SOPORTADOS = adaptador.OPERADORES_SOPORTADOS
        self.SOPORTA_ORDEN = adaptador.SOPORTA_ORDEN
        self.SOPORTA_PAGINACION = adaptador.SOPORTA_PAGINACION
        self.SOPORTA_PROYECCION = adaptador.SOPORTA_PROYECCION
        self.SOPORTA_CURSOR = adaptador.SOPORTA_CURSOR
        self.SOPORTA_TRANSACCION = adaptador.SOPORTA_TRANSACCION
        self.LIMITE_POR_DEFECTO = adaptador.LIMITE_POR_DEFECTO

    @property
    def adaptador(self) -> AdaptadorBase:
        """El adaptador real envuelto (por si hace falta saltarse la caché)."""
        return self._adaptador

    @staticmethod
    def _clave(tabla: str, consulta: Consulta) -> str:
        return f"{tabla}:{consulta.clave_estable()}"

    def buscar(self, tabla_o_coleccion: str, filtro: FiltroCompatible = None) -> list[dict[str, Any]]:
        consulta = self._normalizar(filtro)
        clave = self._clave(tabla_o_coleccion, consulta)

        cacheado = self._cache.obtener(clave)
        if cacheado is not None:
            logger.debug("Caché: acierto en '%s'", clave)
            return cacheado

        resultado = self._adaptador.buscar(tabla_o_coleccion, consulta)
        self._cache.guardar(clave, resultado)
        return resultado

    def iterar(
        self,
        tabla_o_coleccion: str,
        filtro: FiltroCompatible = None,
        tamano_lote: int = 1000,
        campo_cursor: str = "id",
    ) -> Iterator[dict[str, Any]]:
        # No se cachea el recorrido completo: se delega en el adaptador real.
        yield from self._adaptador.iterar(tabla_o_coleccion, filtro, tamano_lote, campo_cursor)

    def insertar(self, tabla_o_coleccion: str, datos: dict[str, Any]) -> Any:
        resultado = self._adaptador.insertar(tabla_o_coleccion, datos)
        self._cache.invalidar_tabla(tabla_o_coleccion)
        return resultado

    def actualizar(self, tabla_o_coleccion: str, filtro: FiltroCompatible, datos: dict[str, Any]) -> int:
        resultado = self._adaptador.actualizar(tabla_o_coleccion, filtro, datos)
        self._cache.invalidar_tabla(tabla_o_coleccion)
        return resultado

    def eliminar(self, tabla_o_coleccion: str, filtro: FiltroCompatible) -> int:
        resultado = self._adaptador.eliminar(tabla_o_coleccion, filtro)
        self._cache.invalidar_tabla(tabla_o_coleccion)
        return resultado

    def insertar_muchos(self, tabla_o_coleccion: str, lista_de_datos: list[dict[str, Any]]) -> list[Any]:
        # Delega en el adaptador real (Fase 5): así SQL/Redis/Firebase
        # conservan su atomicidad real; aquí solo se invalida la caché.
        resultado = self._adaptador.insertar_muchos(tabla_o_coleccion, lista_de_datos)
        self._cache.invalidar_tabla(tabla_o_coleccion)
        return resultado

    def actualizar_muchos(
        self, tabla_o_coleccion: str, actualizaciones: list[tuple[FiltroCompatible, dict[str, Any]]]
    ) -> int:
        resultado = self._adaptador.actualizar_muchos(tabla_o_coleccion, actualizaciones)
        self._cache.invalidar_tabla(tabla_o_coleccion)
        return resultado

    def upsert(self, tabla_o_coleccion: str, filtro: FiltroCompatible, datos: dict[str, Any]) -> ResultadoUpsert:
        resultado = self._adaptador.upsert(tabla_o_coleccion, filtro, datos)
        self._cache.invalidar_tabla(tabla_o_coleccion)
        return resultado

    def transaccion(self):
        # Una transacción real puede incluir buscar/insertar/actualizar
        # dentro del mismo `with`; invalidar la caché ANTES de saber si
        # confirma o se deshace sería incorrecto, así que se delega tal
        # cual en el adaptador real y NO se cachea ni se invalida nada
        # aquí — quien use transaccion() está trabajando directo con el
        # motor real, a propósito, fuera de la capa de caché.
        return self._adaptador.transaccion()

    def probar_conexion(self) -> bool:
        return self._adaptador.probar_conexion()

    def cerrar(self) -> None:
        self._adaptador.cerrar()
