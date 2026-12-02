"""
Patrón Saga: permite encadenar operaciones que tocan bases de datos
distintas (por ejemplo, insertar en Postgres y luego en Mongo) de modo
que, si un paso falla, se deshagan en orden inverso los pasos que ya
se habían completado.

No es una transacción real (no hay atomicidad garantizada por un
motor de bases de datos), pero evita dejar datos huérfanos cuando algo
falla a la mitad de un flujo que cruza varias bases.

Ejemplo:

    from universal_db.saga import Saga, Paso

    saga = Saga()
    saga.agregar(Paso(
        nombre="crear_pedido",
        accion=lambda: gestor.obtener("ventas").insertar("pedidos", {"estado": "pendiente"}),
        compensacion=lambda id_pedido: gestor.obtener("ventas").eliminar("pedidos", {"id": id_pedido}),
        reintentos=2,                 # reintenta esta acción hasta 2 veces más si falla
        tiempo_max_segundos=5.0,      # incluyendo los reintentos
    ))
    saga.agregar(Paso(
        nombre="registrar_evento",
        accion=lambda: gestor.obtener("logs").insertar("eventos", {"tipo": "pedido_creado"}),
        compensacion=lambda id_evento: gestor.obtener("logs").eliminar("eventos", {"id": id_evento}),
    ))

    resultados = saga.ejecutar()   # lanza ErrorDeSaga y deshace lo ya hecho si algo falla

--------------------------------------------------------------------
Transacción real (`gestor.transaccion(nombre)`) vs. Saga — ¿cuál usar?
--------------------------------------------------------------------
Una TRANSACCIÓN REAL (ver `AdaptadorSQL.transaccion()` / `base_adapter.py`)
vive DENTRO de un solo motor: varias operaciones se agrupan en una sola
transacción de la base de datos, con atomicidad real garantizada por el
motor (si algo falla, el motor mismo hace rollback de TODO, no queda
nada a medio escribir). Solo tiene sentido cuando todas las operaciones
son en la MISMA base de datos.

Una SAGA (esta clase) existe para el caso que una transacción real NO
puede resolver: operaciones que cruzan VARIAS bases (por ejemplo, crear
un pedido en Postgres y después un evento en Mongo). No hay forma de
hacer un "rollback" real entre dos motores distintos, así que Saga
simula el efecto con COMPENSACIÓN: si un paso falla, ejecuta en orden
inverso una función de "deshacer" por cada paso que ya se había
completado. No es atómico (hay una ventana de tiempo en la que el
primer paso ya se aplicó y el segundo todavía no), pero evita que un
fallo a mitad de camino deje datos huérfanos sin que nadie se entere.

Regla simple: si todas las operaciones son en la misma base → usa
`gestor.transaccion(nombre)` (o `insertar_muchos`/`actualizar_muchos`
para lotes). Si cruzan bases distintas → usa `Saga`.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .exceptions import ErrorConectorDB, ErrorDeSagaTiempoExcedido

logger = logging.getLogger("universal_db.saga")


class ErrorDeSaga(ErrorConectorDB):
    """Un paso de la saga falló; ya se intentó deshacer los pasos anteriores."""

    def __init__(self, paso_fallido: str, error_original: Exception, pasos_deshechos: list[str]):
        self.paso_fallido = paso_fallido
        self.error_original = error_original
        self.pasos_deshechos = pasos_deshechos
        super().__init__(
            f"Falló el paso '{paso_fallido}': {error_original}. "
            f"Se deshicieron los pasos: {pasos_deshechos}"
        )


@dataclass
class Paso:
    nombre: str
    # accion recibe los resultados de los pasos anteriores (en orden) y debe devolver
    # el resultado de este paso (ej. el id creado), que se guarda para pasarlo a compensacion.
    accion: Callable[..., Any]
    # compensacion recibe el resultado que devolvió "accion" y deshace lo que haya que deshacer.
    # Si un paso no se puede/necesita deshacer (ej. una lectura), deja compensacion=None.
    compensacion: Callable[[Any], None] | None = None
    # Cuántas veces reintentar "accion" si falla (0 = sin reintentos, se intenta una sola vez).
    # Útil para errores transitorios (un corte de red momentáneo), no para errores de datos
    # (esos van a seguir fallando igual en el reintento).
    reintentos: int = 0
    # Espera base entre reintentos, en segundos. Crece exponencialmente
    # (espera_entre_reintentos * 2**intento), para no bombardear una base
    # que ya está teniendo problemas.
    espera_entre_reintentos: float = 1.0
    # Tiempo máximo total para este paso, incluyendo TODOS los reintentos.
    # None = sin límite (solo lo acotan los reintentos). Si se supera,
    # el paso se da por fallido (ErrorDeSagaTiempoExcedido) y la saga
    # empieza a deshacer lo ya completado, igual que con cualquier otro error.
    tiempo_max_segundos: float | None = None


class Saga:
    def __init__(self):
        self._pasos: list[Paso] = []

    def agregar(self, paso: Paso) -> "Saga":
        self._pasos.append(paso)
        return self  # permite encadenar .agregar(...).agregar(...)

    def ejecutar(self) -> dict[str, Any]:
        """Ejecuta los pasos en orden. Si uno falla (tras sus reintentos), deshace los anteriores."""
        resultados: dict[str, Any] = {}
        completados: list[Paso] = []

        for paso in self._pasos:
            try:
                resultados[paso.nombre] = self._ejecutar_con_reintentos(paso)
                completados.append(paso)
                logger.info("Saga: paso '%s' completado", paso.nombre)
            except Exception as error:
                logger.error("Saga: falló el paso '%s', deshaciendo lo anterior", paso.nombre)
                deshechos = self._deshacer(completados, resultados)
                raise ErrorDeSaga(paso.nombre, error, deshechos) from error

        return resultados

    def _ejecutar_con_reintentos(self, paso: Paso) -> Any:
        limite = time.monotonic() + paso.tiempo_max_segundos if paso.tiempo_max_segundos is not None else None

        for intento in range(paso.reintentos + 1):
            if limite is not None and time.monotonic() >= limite:
                raise ErrorDeSagaTiempoExcedido(
                    f"El paso '{paso.nombre}' excedió su tiempo máximo de "
                    f"{paso.tiempo_max_segundos}s (en el intento {intento + 1})"
                )
            try:
                return paso.accion()
            except Exception as error:
                if intento >= paso.reintentos:
                    raise
                espera = paso.espera_entre_reintentos * (2**intento)
                logger.warning(
                    "Saga: paso '%s' falló (intento %d/%d), reintentando en %.1fs: %s",
                    paso.nombre,
                    intento + 1,
                    paso.reintentos + 1,
                    espera,
                    error,
                )
                time.sleep(espera)

        raise AssertionError("inalcanzable: el bucle siempre retorna o lanza")  # pragma: no cover

    def _deshacer(self, completados: list[Paso], resultados: dict[str, Any]) -> list[str]:
        deshechos = []
        for paso in reversed(completados):
            if paso.compensacion is None:
                continue
            try:
                paso.compensacion(resultados.get(paso.nombre))
                deshechos.append(paso.nombre)
                logger.info("Saga: paso '%s' deshecho", paso.nombre)
            except Exception as error_compensacion:
                # Si la compensación también falla, se registra pero se sigue
                # deshaciendo el resto: un fallo de limpieza no debe detener
                # la limpieza de los demás pasos.
                logger.error("Saga: no se pudo deshacer el paso '%s': %s", paso.nombre, error_compensacion)
        return deshechos
