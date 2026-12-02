"""
Punto de entrada principal del proyecto: el GestorBases.

Mantiene abiertas las conexiones a todas las bases de datos
registradas y le da al resto de la app una sola forma de pedirlas,
sin importar si por debajo hay SQL, Mongo o Firebase.
"""

import logging
from contextlib import contextmanager

from .base_adapter import AdaptadorBase
from .config import cargar_configuracion
from .exceptions import BaseDeDatosNoRegistrada
from .factory import FabricaAdaptadores

logger = logging.getLogger("universal_db")


class GestorBases:
    def __init__(self):
        self._conexiones: dict[str, AdaptadorBase] = {}

    def registrar(self, nombre: str, adaptador: AdaptadorBase) -> None:
        """Registra manualmente un adaptador ya creado (útil en tests)."""
        self._conexiones[nombre] = adaptador

    def cargar_desde_config(self, ruta_yaml: str = "config/databases.yaml", ruta_env: str = ".env") -> None:
        """Lee el YAML + .env y crea automáticamente un adaptador por cada base listada."""
        configuraciones = cargar_configuracion(ruta_yaml, ruta_env)
        for nombre, config_base in configuraciones.items():
            try:
                adaptador = FabricaAdaptadores.crear(nombre, config_base)
                self._conexiones[nombre] = adaptador
                logger.info("Conectado a '%s' (tipo=%s)", nombre, config_base.get("tipo"))
            except Exception as error:
                # Si una base falla al conectar, las demás igual se cargan.
                # Así un problema puntual no tumba toda la app.
                logger.error("No se pudo conectar a '%s': %s", nombre, error)

    def obtener(self, nombre: str) -> AdaptadorBase:
        if nombre not in self._conexiones:
            raise BaseDeDatosNoRegistrada(
                f"No existe una base registrada con el nombre '{nombre}'. "
                f"Bases disponibles: {list(self._conexiones.keys())}"
            )
        return self._conexiones[nombre]

    @contextmanager
    def transaccion(self, nombre: str):
        """Atajo para `gestor.obtener(nombre).transaccion()` (Fase 5).

        Da una transacción real multi-operación DENTRO de la base
        `nombre` (hoy, solo si es SQL — ver `AdaptadorBase.transaccion`
        y el docstring de `saga.py` para la diferencia con `Saga`, que
        es lo que corresponde si la operación cruza varias bases).

            with gestor.transaccion("ventas") as tx:
                tx.actualizar("cuentas", {"id": origen}, {"saldo": saldo_origen - monto})
                tx.actualizar("cuentas", {"id": destino}, {"saldo": saldo_destino + monto})
        """
        with self.obtener(nombre).transaccion() as tx:
            yield tx

    def probar_todas(self) -> dict[str, bool]:
        """Revisa el estado de cada conexión. Útil para un endpoint de healthcheck."""
        return {nombre: adaptador.probar_conexion() for nombre, adaptador in self._conexiones.items()}

    def cerrar_todas(self) -> None:
        for nombre, adaptador in self._conexiones.items():
            try:
                adaptador.cerrar()
            except Exception as error:
                logger.warning("Error cerrando '%s': %s", nombre, error)
        self._conexiones.clear()

    def __contains__(self, nombre: str) -> bool:
        return nombre in self._conexiones
