"""
Convierte una entrada de configuración (un diccionario con 'tipo' y
los datos de conexión) en una instancia del adaptador correcto.

Agregar soporte para un motor nuevo normalmente solo implica: escribir
el adaptador en adapters/, y añadir una línea aquí.
"""

from typing import Any

from .base_adapter import AdaptadorBase
from .exceptions import TipoDeBaseNoSoportado, ErrorDeConfiguracion
from .adapters import AdaptadorSQL, AdaptadorMongo, AdaptadorFirebase, AdaptadorRedis

# Motores SQL que soporta AdaptadorSQL (todos usan la misma clase; solo
# cambia el driver dentro de la URL de conexión, p. ej. postgresql+psycopg2://...)
TIPOS_SQL = {"postgresql", "mysql", "sqlite", "mssql", "oracle"}


class FabricaAdaptadores:
    @staticmethod
    def crear(nombre: str, configuracion: dict[str, Any]) -> AdaptadorBase:
        tipo = configuracion.get("tipo")
        if not tipo:
            raise ErrorDeConfiguracion(f"La base '{nombre}' no tiene 'tipo' definido en el YAML")

        tipo = tipo.lower()

        if tipo in TIPOS_SQL:
            url = configuracion.get("url")
            if not url:
                raise ErrorDeConfiguracion(f"La base '{nombre}' (tipo {tipo}) necesita 'url'")
            return AdaptadorSQL(
                url_conexion=url,
                pool_size=configuracion.get("pool_size", 5),
                echo=configuracion.get("echo", False),
            )

        if tipo == "mongodb":
            url = configuracion.get("url")
            base = configuracion.get("base")
            if not url or not base:
                raise ErrorDeConfiguracion(f"La base '{nombre}' (tipo mongodb) necesita 'url' y 'base'")
            return AdaptadorMongo(url_conexion=url, nombre_base=base)

        if tipo == "firebase":
            credenciales = configuracion.get("credenciales")
            if not credenciales:
                raise ErrorDeConfiguracion(f"La base '{nombre}' (tipo firebase) necesita 'credenciales'")
            return AdaptadorFirebase(ruta_credenciales=credenciales, nombre_app=nombre)

        if tipo == "redis":
            url = configuracion.get("url")
            if not url:
                raise ErrorDeConfiguracion(f"La base '{nombre}' (tipo redis) necesita 'url'")
            return AdaptadorRedis(url_conexion=url, prefijo_global=configuracion.get("prefijo", ""))

        raise TipoDeBaseNoSoportado(
            f"El tipo '{tipo}' no tiene adaptador. Tipos disponibles: "
            f"{sorted(TIPOS_SQL)} + ['mongodb', 'firebase', 'redis']"
        )
