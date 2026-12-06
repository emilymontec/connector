"""
Observabilidad (Fase 7): métricas en formato Prometheus y trazas
distribuidas con OpenTelemetry, por CADA operación contra CADA base.

El objetivo del roadmap es concreto: "ante un problema de latencia, se
puede identificar en menos de cinco minutos qué base o qué consulta lo
causa". Por eso `AdaptadorConObservabilidad` se envuelve como la capa
MÁS INTERNA (justo encima del adaptador real, antes de caché/redacción/
esquema/idempotencia): mide el tiempo real que tarda la base, no el
tiempo que tarda además pasar por las demás capas — si se midiera por
fuera, un "dato lento" podría en realidad ser una caché fría y no un
problema de la base.

Se envuelve automáticamente TODA base (no es opcional por YAML, a
diferencia de caché/redacción/idempotencia/esquemas): el costo de medir
un contador y una métrica de histograma es insignificante comparado con
el costo de un viaje de red a una base de datos, así que no tiene
sentido pedir que alguien lo active a propósito.

Métricas expuestas (formato Prometheus, ver `/metricas` en la API):
  - `udb_operaciones_total{base, operacion, resultado}`: contador. A
    partir de esto se calculan las "consultas por segundo" con
    `rate(udb_operaciones_total[1m])` en PromQL.
  - `udb_latencia_segundos{base, operacion}`: histograma, para sacar
    percentiles (p50/p95/p99) con `histogram_quantile(...)`.
  - `udb_errores_total{base, operacion, tipo_error}`: contador, para
    saber si el problema es, por ejemplo, `ErrorDeConexion` vs.
    `OperadorNoSoportado` sin tener que ir a buscar en los logs.

Trazas: cada operación abre un span `udb.<operacion>` con atributos
`db.base`/`db.tabla` (convención de nombres parecida a las semantic
conventions de OpenTelemetry para bases de datos). Si la API HTTP está
instrumentada (ver `api/main.py`, que usa
`opentelemetry-instrumentation-fastapi`), estos spans quedan anidados
DENTRO del span de la petición HTTP, así que una traza completa
muestra "la petición X tardó 800ms, de los cuales 750ms fueron el
`buscar` en la tabla `pedidos` de la base `ventas`" — se puede seguir
una petición a través de la API y las bases, que es justo lo que pide
el roadmap.

Si nadie configura un exportador (`configurar_observabilidad()` no se
llama, o se llama sin backend configurado), OpenTelemetry usa su
`TracerProvider` global por defecto: los spans se crean pero no se
exportan a ningún lado (no es un error, simplemente no hay dónde
verlos). Prometheus, en cambio, SIEMPRE acumula las métricas en memoria
del proceso aunque nadie las scrapee — por eso `/metricas` funciona
igual sin configurar nada aparte.
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from opentelemetry import trace
from prometheus_client import Counter, Histogram

from .base_adapter import AdaptadorBase, ResultadoUpsert
from .consulta import FiltroCompatible

OPERACIONES_TOTAL = Counter(
    "udb_operaciones_total",
    "Operaciones ejecutadas contra una base, por resultado (ok/error).",
    ["base", "operacion", "resultado"],
)
LATENCIA_SEGUNDOS = Histogram(
    "udb_latencia_segundos",
    "Latencia de cada operación contra una base, en segundos.",
    ["base", "operacion"],
)
ERRORES_TOTAL = Counter(
    "udb_errores_total",
    "Errores al ejecutar una operación, por tipo de excepción.",
    ["base", "operacion", "tipo_error"],
)

_tracer = trace.get_tracer("universal_db")


def configurar_observabilidad(nombre_servicio: str = "universal-db-connector") -> None:
    """Configura el `TracerProvider` global de OpenTelemetry (llamar UNA vez al arrancar).

    Si la variable de entorno `OTEL_EXPORTER_OTLP_ENDPOINT` está
    definida, exporta spans por OTLP/HTTP a ese endpoint (un Collector,
    Jaeger, Tempo, etc.). Si no está definida, no configura ningún
    exportador: los spans se siguen creando (por si algo los consulta
    en proceso), pero no se mandan a ningún backend — útil para no
    forzar a nadie a tener un backend de trazas corriendo solo para
    probar el conector.
    """
    from opentelemetry.sdk.resources import SERVICE_NAME, Resource
    from opentelemetry.sdk.trace import TracerProvider

    proveedor = TracerProvider(resource=Resource.create({SERVICE_NAME: nombre_servicio}))

    endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    if endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        proveedor.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))

    trace.set_tracer_provider(proveedor)


class AdaptadorConObservabilidad(AdaptadorBase):
    """Envuelve un adaptador y mide cada operación (Prometheus + OpenTelemetry)."""

    def __init__(self, adaptador: AdaptadorBase, nombre_base: str):
        self._adaptador = adaptador
        self.nombre_base = nombre_base
        self.OPERADORES_SOPORTADOS = adaptador.OPERADORES_SOPORTADOS
        self.SOPORTA_ORDEN = adaptador.SOPORTA_ORDEN
        self.SOPORTA_PAGINACION = adaptador.SOPORTA_PAGINACION
        self.SOPORTA_PROYECCION = adaptador.SOPORTA_PROYECCION
        self.SOPORTA_CURSOR = adaptador.SOPORTA_CURSOR
        self.SOPORTA_TRANSACCION = adaptador.SOPORTA_TRANSACCION
        self.LIMITE_POR_DEFECTO = adaptador.LIMITE_POR_DEFECTO

    @property
    def adaptador(self) -> AdaptadorBase:
        """El adaptador real envuelto."""
        return self._adaptador

    @contextmanager
    def _medir(self, operacion: str, tabla_o_coleccion: str):
        inicio = time.monotonic()
        with _tracer.start_as_current_span(
            f"udb.{operacion}",
            attributes={"db.system": "universal_db", "db.base": self.nombre_base, "db.tabla": tabla_o_coleccion},
        ) as span:
            try:
                yield
            except Exception as error:
                ERRORES_TOTAL.labels(self.nombre_base, operacion, type(error).__name__).inc()
                OPERACIONES_TOTAL.labels(self.nombre_base, operacion, "error").inc()
                span.record_exception(error)
                span.set_status(trace.Status(trace.StatusCode.ERROR, str(error)))
                raise
            else:
                OPERACIONES_TOTAL.labels(self.nombre_base, operacion, "ok").inc()
            finally:
                LATENCIA_SEGUNDOS.labels(self.nombre_base, operacion).observe(time.monotonic() - inicio)

    def buscar(self, tabla_o_coleccion: str, filtro: FiltroCompatible = None) -> list[dict[str, Any]]:
        with self._medir("buscar", tabla_o_coleccion):
            return self._adaptador.buscar(tabla_o_coleccion, filtro)

    def iterar(
        self,
        tabla_o_coleccion: str,
        filtro: FiltroCompatible = None,
        tamano_lote: int = 1000,
        campo_cursor: str = "id",
    ) -> Iterator[dict[str, Any]]:
        # Se mide el recorrido COMPLETO (todos los lotes), no cada lote por
        # separado: así "iterar" se reporta como una sola operación larga,
        # consistente con cómo se usa (un solo `for` que recorre todo).
        with self._medir("iterar", tabla_o_coleccion):
            yield from self._adaptador.iterar(tabla_o_coleccion, filtro, tamano_lote, campo_cursor)

    def insertar(self, tabla_o_coleccion: str, datos: dict[str, Any]) -> Any:
        with self._medir("insertar", tabla_o_coleccion):
            return self._adaptador.insertar(tabla_o_coleccion, datos)

    def actualizar(self, tabla_o_coleccion: str, filtro: FiltroCompatible, datos: dict[str, Any]) -> int:
        with self._medir("actualizar", tabla_o_coleccion):
            return self._adaptador.actualizar(tabla_o_coleccion, filtro, datos)

    def eliminar(self, tabla_o_coleccion: str, filtro: FiltroCompatible) -> int:
        with self._medir("eliminar", tabla_o_coleccion):
            return self._adaptador.eliminar(tabla_o_coleccion, filtro)

    def insertar_muchos(self, tabla_o_coleccion: str, lista_de_datos: list[dict[str, Any]]) -> list[Any]:
        with self._medir("insertar_muchos", tabla_o_coleccion):
            return self._adaptador.insertar_muchos(tabla_o_coleccion, lista_de_datos)

    def actualizar_muchos(
        self, tabla_o_coleccion: str, actualizaciones: list[tuple[FiltroCompatible, dict[str, Any]]]
    ) -> int:
        with self._medir("actualizar_muchos", tabla_o_coleccion):
            return self._adaptador.actualizar_muchos(tabla_o_coleccion, actualizaciones)

    def upsert(self, tabla_o_coleccion: str, filtro: FiltroCompatible, datos: dict[str, Any]) -> ResultadoUpsert:
        with self._medir("upsert", tabla_o_coleccion):
            return self._adaptador.upsert(tabla_o_coleccion, filtro, datos)

    @contextmanager
    def transaccion(self):
        # Se mide como una sola operación de principio a fin: el "qué tabla"
        # no aplica aquí (una transacción puede tocar varias), así que se
        # usa "(transaccion)" como valor fijo de la etiqueta tabla.
        with self._medir("transaccion", "(transaccion)"):
            with self._adaptador.transaccion() as tx:
                yield tx

    def probar_conexion(self) -> bool:
        return self._adaptador.probar_conexion()

    def cerrar(self) -> None:
        self._adaptador.cerrar()
