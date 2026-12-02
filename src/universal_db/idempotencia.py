"""
Idempotencia en operaciones de escritura (Fase 5): si un reintento
(del cliente HTTP, de un worker, de lo que sea) manda la MISMA
`clave_idempotencia` que una escritura que ya se procesó, se devuelve
el resultado guardado de la primera vez en vez de ejecutar la
operación de nuevo.

Resuelve un problema real y distinto del que resuelven los reintentos
de `reintentos.py`/`Saga`: esos reintentan automáticamente ante un
error de RED (el intento nunca llegó a aplicarse, o no se sabe si
llegó); la idempotencia protege el caso en que SÍ se aplicó pero la
confirmación (la respuesta) se perdió en el camino, y quien llama,
sin saberlo, reintenta algo que ya había funcionado — sin esto, un
"insertar pedido" reintentado crearía el pedido dos veces.

Es un envoltorio transparente (como `cache.py`/`redaccion.py`): si no
se le pasa `clave_idempotencia` a una llamada, se comporta exactamente
como el adaptador real, sin guardar ni comprobar nada.

    adaptador_con_idempotencia.insertar(
        "pedidos", {"total": 100}, clave_idempotencia="pedido-abc-intento-1"
    )
    # un reintento con la MISMA clave_idempotencia devuelve el mismo id,
    # sin crear un segundo pedido.

El almacén reutiliza el mismo contrato que la caché de la Fase 3
(`obtener`/`guardar`; ver `cache.py`): de hecho, se puede pasar
directamente una instancia de `CacheRedis` ya existente, con un TTL
razonable (el tiempo que un cliente podría tardar en reintentar — no
hace falta guardar esto para siempre).
"""

from __future__ import annotations

from typing import Any, Protocol

from .base_adapter import AdaptadorBase, ResultadoUpsert
from .consulta import FiltroCompatible


class ProtocoloIdempotencia(Protocol):
    """Lo mínimo que necesita `AdaptadorConIdempotencia`. `CacheRedis` ya lo cumple."""

    def obtener(self, clave: str) -> Any | None: ...

    def guardar(self, clave: str, valor: Any) -> None: ...


class AdaptadorConIdempotencia(AdaptadorBase):
    """Envuelve un adaptador y memoriza el resultado de cada `clave_idempotencia` usada.

    Las lecturas (`buscar`/`iterar`) no tienen ningún concepto de
    idempotencia (no mutan nada, repetirlas no tiene costo de
    "duplicar"), así que pasan directo al adaptador real.
    """

    def __init__(self, adaptador: AdaptadorBase, almacen: ProtocoloIdempotencia):
        self._adaptador = adaptador
        self._almacen = almacen
        self.OPERADORES_SOPORTADOS = adaptador.OPERADORES_SOPORTADOS
        self.SOPORTA_ORDEN = adaptador.SOPORTA_ORDEN
        self.SOPORTA_PAGINACION = adaptador.SOPORTA_PAGINACION
        self.SOPORTA_PROYECCION = adaptador.SOPORTA_PROYECCION
        self.SOPORTA_CURSOR = adaptador.SOPORTA_CURSOR
        self.SOPORTA_TRANSACCION = adaptador.SOPORTA_TRANSACCION
        self.LIMITE_POR_DEFECTO = adaptador.LIMITE_POR_DEFECTO

    @property
    def adaptador(self) -> AdaptadorBase:
        """El adaptador real envuelto (por si hace falta saltarse la idempotencia)."""
        return self._adaptador

    def _con_clave(self, clave_idempotencia: str | None, ejecutar) -> Any:
        if clave_idempotencia is None:
            return ejecutar()
        clave = f"idemp:{clave_idempotencia}"
        previo = self._almacen.obtener(clave)
        if previo is not None:
            return previo
        resultado = ejecutar()
        self._almacen.guardar(clave, resultado)
        return resultado

    def buscar(self, tabla_o_coleccion: str, filtro: FiltroCompatible = None) -> list[dict[str, Any]]:
        return self._adaptador.buscar(tabla_o_coleccion, filtro)

    def iterar(self, tabla_o_coleccion: str, filtro: FiltroCompatible = None, tamano_lote: int = 1000, campo_cursor: str = "id"):
        yield from self._adaptador.iterar(tabla_o_coleccion, filtro, tamano_lote, campo_cursor)

    def insertar(self, tabla_o_coleccion: str, datos: dict[str, Any], clave_idempotencia: str | None = None) -> Any:
        return self._con_clave(
            clave_idempotencia, lambda: self._adaptador.insertar(tabla_o_coleccion, datos)
        )

    def actualizar(
        self,
        tabla_o_coleccion: str,
        filtro: FiltroCompatible,
        datos: dict[str, Any],
        clave_idempotencia: str | None = None,
    ) -> int:
        return self._con_clave(
            clave_idempotencia, lambda: self._adaptador.actualizar(tabla_o_coleccion, filtro, datos)
        )

    def eliminar(
        self, tabla_o_coleccion: str, filtro: FiltroCompatible, clave_idempotencia: str | None = None
    ) -> int:
        return self._con_clave(
            clave_idempotencia, lambda: self._adaptador.eliminar(tabla_o_coleccion, filtro)
        )

    def insertar_muchos(
        self,
        tabla_o_coleccion: str,
        lista_de_datos: list[dict[str, Any]],
        clave_idempotencia: str | None = None,
    ) -> list[Any]:
        return self._con_clave(
            clave_idempotencia, lambda: self._adaptador.insertar_muchos(tabla_o_coleccion, lista_de_datos)
        )

    def actualizar_muchos(
        self,
        tabla_o_coleccion: str,
        actualizaciones: list[tuple[FiltroCompatible, dict[str, Any]]],
        clave_idempotencia: str | None = None,
    ) -> int:
        return self._con_clave(
            clave_idempotencia, lambda: self._adaptador.actualizar_muchos(tabla_o_coleccion, actualizaciones)
        )

    def upsert(
        self,
        tabla_o_coleccion: str,
        filtro: FiltroCompatible,
        datos: dict[str, Any],
        clave_idempotencia: str | None = None,
    ) -> ResultadoUpsert:
        return self._con_clave(
            clave_idempotencia, lambda: self._adaptador.upsert(tabla_o_coleccion, filtro, datos)
        )

    def transaccion(self):
        # Una transacción es, por definición, varias operaciones agrupadas;
        # no tiene sentido una sola clave_idempotencia para "todo el bloque"
        # sin saber de antemano qué se va a ejecutar dentro. Se delega tal
        # cual: si se necesita idempotencia ahí dentro, se aplica a cada
        # llamada individual sobre el proxy que entrega transaccion().
        return self._adaptador.transaccion()

    def probar_conexion(self) -> bool:
        return self._adaptador.probar_conexion()

    def cerrar(self) -> None:
        self._adaptador.cerrar()
