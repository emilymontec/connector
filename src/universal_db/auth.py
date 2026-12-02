"""
Autenticación por API key y permisos por cliente (Fase 4).

El roadmap pedía "API key por cliente, o JWT". Se implementó API key
porque resuelve el mismo problema (saber quién llama y qué puede hacer)
sin añadir una dependencia nueva ni la complejidad de rotar firmas/claves
de JWT; si más adelante hace falta JWT (por ejemplo, para integrarse con
un proveedor de identidad externo), `ControlAcceso.autenticar()` es el
único punto que habría que cambiar — el resto del código (permisos,
rate limit, auditoría) no depende de cómo se autenticó el cliente.

Configuración (`config/clientes.yaml`):

    clientes:
      app_movil:
        api_key: ${API_KEY_APP_MOVIL}      # el valor real vive en .env
        permisos:
          ventas:                           # nombre de la base, como en databases.yaml
            tablas: [pedidos, clientes]      # o "*" para todas
            operaciones: [buscar, insertar]  # subconjunto de: buscar, insertar, actualizar, eliminar
          logs:
            tablas: "*"
            operaciones: [buscar]

Un cliente que no aparece en el YAML, o cuya `api_key` no coincide con
ninguna configurada, no se autentica. Un cliente autenticado que pide
una base/tabla/operación fuera de sus `permisos` recibe `ErrorDePermiso`.
"""

from __future__ import annotations

import hmac
from dataclasses import dataclass, field

from .config import _resolver_variables
from .exceptions import ErrorDeAutenticacion, ErrorDeConfiguracion, ErrorDePermiso

OPERACIONES_VALIDAS = frozenset({"buscar", "insertar", "actualizar", "eliminar"})


@dataclass(frozen=True)
class PermisoBase:
    """Lo que un cliente puede hacer dentro de UNA base registrada."""

    tablas: frozenset[str] | str  # frozenset de nombres, o "*" (todas)
    operaciones: frozenset[str]

    def permite(self, tabla: str, operacion: str) -> bool:
        if operacion not in self.operaciones:
            return False
        return self.tablas == "*" or tabla in self.tablas


@dataclass(frozen=True)
class Cliente:
    """Un cliente autenticado (una app, un servicio, un equipo...)."""

    id: str
    api_key: str
    permisos: dict[str, PermisoBase] = field(default_factory=dict)

    def autorizar(self, base: str, tabla: str, operacion: str) -> None:
        permiso = self.permisos.get(base)
        if permiso is None or not permiso.permite(tabla, operacion):
            raise ErrorDePermiso(
                f"El cliente '{self.id}' no tiene permiso para '{operacion}' "
                f"en '{base}.{tabla}'."
            )


def _cargar_permiso(nombre_cliente: str, nombre_base: str, config: dict) -> PermisoBase:
    tablas_cfg = config.get("tablas", [])
    tablas: frozenset[str] | str
    if tablas_cfg == "*":
        tablas = "*"
    elif isinstance(tablas_cfg, list):
        tablas = frozenset(tablas_cfg)
    else:
        raise ErrorDeConfiguracion(
            f"clientes.{nombre_cliente}.permisos.{nombre_base}.tablas debe ser una lista o '*'"
        )

    operaciones_cfg = config.get("operaciones", [])
    operaciones = frozenset(operaciones_cfg)
    desconocidas = operaciones - OPERACIONES_VALIDAS
    if desconocidas:
        raise ErrorDeConfiguracion(
            f"clientes.{nombre_cliente}.permisos.{nombre_base}.operaciones tiene "
            f"operación(es) desconocida(s): {sorted(desconocidas)}. "
            f"Válidas: {sorted(OPERACIONES_VALIDAS)}"
        )
    return PermisoBase(tablas=tablas, operaciones=operaciones)


def cargar_clientes(ruta_yaml: str = "config/clientes.yaml", ruta_env: str = ".env") -> dict[str, Cliente]:
    """Lee `config/clientes.yaml`, resolviendo `${VARIABLE}` contra `.env`."""
    import os

    import yaml
    from dotenv import load_dotenv

    load_dotenv(ruta_env, override=False)

    if not os.path.exists(ruta_yaml):
        raise ErrorDeConfiguracion(f"No se encontró el archivo de clientes: {ruta_yaml}")

    with open(ruta_yaml, encoding="utf-8") as archivo:
        contenido = yaml.safe_load(archivo) or {}

    crudo = contenido.get("clientes", {})
    if not crudo:
        raise ErrorDeConfiguracion("El YAML no tiene ningún cliente registrado bajo 'clientes'")

    crudo = _resolver_variables(crudo)

    clientes: dict[str, Cliente] = {}
    for nombre_cliente, config_cliente in crudo.items():
        api_key = config_cliente.get("api_key")
        if not api_key:
            raise ErrorDeConfiguracion(f"clientes.{nombre_cliente} no tiene 'api_key'")

        permisos = {
            nombre_base: _cargar_permiso(nombre_cliente, nombre_base, permiso_cfg)
            for nombre_base, permiso_cfg in config_cliente.get("permisos", {}).items()
        }
        clientes[nombre_cliente] = Cliente(id=nombre_cliente, api_key=api_key, permisos=permisos)

    return clientes


class ControlAcceso:
    """Autentica API keys y da acceso al `Cliente` correspondiente."""

    def __init__(self, clientes: dict[str, Cliente]):
        self._clientes = clientes
        # Índice por api_key para no recorrer todos los clientes en cada petición.
        self._por_api_key = {cliente.api_key: cliente for cliente in clientes.values()}

    @classmethod
    def desde_config(cls, ruta_yaml: str = "config/clientes.yaml", ruta_env: str = ".env") -> ControlAcceso:
        return cls(cargar_clientes(ruta_yaml, ruta_env))

    def autenticar(self, api_key: str | None) -> Cliente:
        if not api_key:
            raise ErrorDeAutenticacion("Falta la API key (header 'X-API-Key').")
        for clave_valida, cliente in self._por_api_key.items():
            # Comparación en tiempo constante: evita filtrar por cuánto tiempo
            # tarda la comparación en qué tan parecida es la clave a la real
            # (ataque de timing), aunque el impacto aquí es modesto porque de
            # todas formas se compara contra TODAS las claves configuradas.
            if hmac.compare_digest(clave_valida, api_key):
                return cliente
        raise ErrorDeAutenticacion("API key inválida.")
