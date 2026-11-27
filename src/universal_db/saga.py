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
    ))
    saga.agregar(Paso(
        nombre="registrar_evento",
        accion=lambda: gestor.obtener("logs").insertar("eventos", {"tipo": "pedido_creado"}),
        compensacion=lambda id_evento: gestor.obtener("logs").eliminar("eventos", {"id": id_evento}),
    ))

    resultados = saga.ejecutar()   # lanza ErrorDeSaga y deshace lo ya hecho si algo falla
"""

import logging
from dataclasses import dataclass
from typing import Any, Callable, Optional

from .exceptions import ErrorConectorDB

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
    compensacion: Optional[Callable[[Any], None]] = None


class Saga:
    def __init__(self):
        self._pasos: list[Paso] = []

    def agregar(self, paso: Paso) -> "Saga":
        self._pasos.append(paso)
        return self  # permite encadenar .agregar(...).agregar(...)

    def ejecutar(self) -> dict[str, Any]:
        """Ejecuta los pasos en orden. Si uno falla, deshace los anteriores en orden inverso."""
        resultados: dict[str, Any] = {}
        completados: list[Paso] = []

        for paso in self._pasos:
            try:
                resultados[paso.nombre] = paso.accion()
                completados.append(paso)
                logger.info("Saga: paso '%s' completado", paso.nombre)
            except Exception as error:
                logger.error("Saga: falló el paso '%s', deshaciendo lo anterior", paso.nombre)
                deshechos = self._deshacer(completados, resultados)
                raise ErrorDeSaga(paso.nombre, error, deshechos) from error

        return resultados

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
                logger.error(
                    "Saga: no se pudo deshacer el paso '%s': %s", paso.nombre, error_compensacion
                )
        return deshechos
