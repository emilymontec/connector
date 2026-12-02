"""
Convierte una entrada de configuración (un diccionario con 'tipo' y
los datos de conexión) en una instancia del adaptador correcto.

Agregar soporte para un motor nuevo normalmente solo implica: escribir
el adaptador en adapters/, y añadir una línea aquí.

Desde la Fase 3, una base puede además declarar un bloque `cache` en el
YAML (`url`, `ttl`, `prefijo`); en ese caso el adaptador se envuelve en
`AdaptadorConCache` y las lecturas repetidas se sirven desde Redis.
"""

from typing import Any

from .adapters import AdaptadorFirebase, AdaptadorMongo, AdaptadorRedis, AdaptadorSQL
from .base_adapter import AdaptadorBase
from .cache import PREFIJO_CACHE_POR_DEFECTO, TTL_POR_DEFECTO, AdaptadorConCache, CacheRedis
from .exceptions import ErrorDeConfiguracion, TipoDeBaseNoSoportado

# Motores SQL que soporta AdaptadorSQL (todos usan la misma clase; solo
# cambia el driver dentro de la URL de conexión, p. ej. postgresql+psycopg2://...)
TIPOS_SQL = {"postgresql", "mysql", "sqlite", "mssql", "oracle"}


class FabricaAdaptadores:
    @staticmethod
    def crear(nombre: str, configuracion: dict[str, Any]) -> AdaptadorBase:
        adaptador = FabricaAdaptadores._crear_base(nombre, configuracion)

        cache_cfg = configuracion.get("cache")
        if cache_cfg:
            adaptador = FabricaAdaptadores._envolver_con_cache(nombre, adaptador, cache_cfg)

        return adaptador

    @staticmethod
    def _envolver_con_cache(
        nombre: str, adaptador: AdaptadorBase, cache_cfg: dict[str, Any]
    ) -> AdaptadorBase:
        url = cache_cfg.get("url")
        if not url:
            raise ErrorDeConfiguracion(f"La base '{nombre}' tiene 'cache' pero le falta 'url' (de Redis)")
        cache = CacheRedis(
            url_conexion=url,
            ttl_segundos=cache_cfg.get("ttl", TTL_POR_DEFECTO),
            prefijo=cache_cfg.get("prefijo", PREFIJO_CACHE_POR_DEFECTO),
        )
        return AdaptadorConCache(adaptador, cache)

    @staticmethod
    def _crear_base(nombre: str, configuracion: dict[str, Any]) -> AdaptadorBase:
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
