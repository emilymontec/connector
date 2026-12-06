"""
Convierte una entrada de configuración (un diccionario con 'tipo' y
los datos de conexión) en una instancia del adaptador correcto.

Agregar soporte para un motor nuevo normalmente solo implica: escribir
el adaptador en adapters/, y añadir una línea aquí.

Desde la Fase 3, una base puede además declarar un bloque `cache` en el
YAML (`url`, `ttl`, `prefijo`); en ese caso el adaptador se envuelve en
`AdaptadorConCache` y las lecturas repetidas se sirven desde Redis.

Desde la Fase 4, una base puede declarar `campos_sensibles` (lista de
nombres de campo); en ese caso el adaptador se envuelve en
`AdaptadorConRedaccion`, que oculta esos campos en todo lo que
`buscar()`/`iterar()` devuelven. Si una base tiene `cache` Y
`campos_sensibles` a la vez, se redacta DESPUÉS de cachear (se cachea el
dato completo, y cada lectura —venga de caché o no— se redacta al
salir), para no quedar sirviendo desde la caché un redactado de un
redactado si se cambia la lista de campos sensibles más adelante.

Desde la Fase 5, una base puede declarar un bloque `idempotencia` en el
YAML (`url`, `ttl`, `prefijo`; mismos campos que `cache`, reutiliza
`CacheRedis` como almacén). En ese caso el adaptador se envuelve, AL
FINAL (por fuera de todo lo demás, incluyendo los esquemas de la Fase
6), en `AdaptadorConIdempotencia`: así una escritura retenida por una
`clave_idempotencia` ya usada ni siquiera llega a validarse de nuevo
contra el esquema, ni a tocar la caché o la redacción — se corta en el
punto más externo posible.

Desde la Fase 6, una base puede declarar un bloque `esquemas` en el
YAML, mapeando nombre de tabla/colección a la ruta de un modelo de
Pydantic como texto (`"modulo.submodulo:NombreDeClase"`, igual que un
entry point): en ese caso el adaptador se envuelve en
`AdaptadorConEsquema`, que valida los datos ANTES de
`insertar`/`actualizar`/etc. (ver `esquema.py`). Se declara como ruta de
texto (no la clase importada directamente) porque el YAML no puede
guardar una clase de Python — se resuelve con `importlib` al armar el
adaptador.

Desde la Fase 7, TODA base se envuelve siempre (no es opcional por
YAML, a diferencia de lo anterior) en `AdaptadorConObservabilidad`, que
mide cada operación con métricas Prometheus y trazas OpenTelemetry (ver
`observabilidad.py`). Se envuelve como la capa MÁS INTERNA (sobre el
adaptador real, antes de caché/redacción/esquemas/idempotencia) para
medir el tiempo real de la base, no el tiempo que además tardan las
demás capas.

Orden final de envoltura (de adentro hacia afuera):
    adaptador real → observabilidad → caché → redacción → esquemas → idempotencia
"""

import importlib
from typing import Any

from .adapters import AdaptadorFirebase, AdaptadorMongo, AdaptadorRedis, AdaptadorSQL
from .base_adapter import AdaptadorBase
from .cache import PREFIJO_CACHE_POR_DEFECTO, TTL_POR_DEFECTO, AdaptadorConCache, CacheRedis
from .esquema import AdaptadorConEsquema
from .exceptions import ErrorDeConfiguracion, TipoDeBaseNoSoportado
from .idempotencia import AdaptadorConIdempotencia
from .observabilidad import AdaptadorConObservabilidad
from .redaccion import AdaptadorConRedaccion

# Motores SQL que soporta AdaptadorSQL (todos usan la misma clase; solo
# cambia el driver dentro de la URL de conexión, p. ej. postgresql+psycopg2://...)
TIPOS_SQL = {"postgresql", "mysql", "sqlite", "mssql", "oracle"}


class FabricaAdaptadores:
    @staticmethod
    def crear(nombre: str, configuracion: dict[str, Any]) -> AdaptadorBase:
        adaptador = FabricaAdaptadores._crear_base(nombre, configuracion)

        # Fase 7: siempre activo, como capa más interna (ver docstring del módulo).
        adaptador = AdaptadorConObservabilidad(adaptador, nombre_base=nombre)

        cache_cfg = configuracion.get("cache")
        if cache_cfg:
            adaptador = FabricaAdaptadores._envolver_con_cache(nombre, adaptador, cache_cfg)

        campos_sensibles = configuracion.get("campos_sensibles")
        if campos_sensibles:
            adaptador = AdaptadorConRedaccion(adaptador, campos_sensibles)

        esquemas_cfg = configuracion.get("esquemas")
        if esquemas_cfg:
            adaptador = AdaptadorConEsquema(adaptador, FabricaAdaptadores.resolver_esquemas(nombre, esquemas_cfg))

        idempotencia_cfg = configuracion.get("idempotencia")
        if idempotencia_cfg:
            adaptador = FabricaAdaptadores._envolver_con_idempotencia(nombre, adaptador, idempotencia_cfg)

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
    def _envolver_con_idempotencia(
        nombre: str, adaptador: AdaptadorBase, idempotencia_cfg: dict[str, Any]
    ) -> AdaptadorBase:
        url = idempotencia_cfg.get("url")
        if not url:
            raise ErrorDeConfiguracion(
                f"La base '{nombre}' tiene 'idempotencia' pero le falta 'url' (de Redis)"
            )
        almacen = CacheRedis(
            url_conexion=url,
            ttl_segundos=idempotencia_cfg.get("ttl", TTL_POR_DEFECTO),
            prefijo=idempotencia_cfg.get("prefijo", "udb:idemp:"),
        )
        return AdaptadorConIdempotencia(adaptador, almacen)

    @staticmethod
    def resolver_esquemas(nombre: str, esquemas_cfg: dict[str, str]) -> dict[str, Any]:
        resueltos = {}
        for tabla_o_coleccion, ruta in esquemas_cfg.items():
            if ":" not in ruta:
                raise ErrorDeConfiguracion(
                    f"bases_datos.{nombre}.esquemas.{tabla_o_coleccion} debe tener la forma "
                    f"'modulo.submodulo:NombreDeClase', se recibió: {ruta!r}"
                )
            nombre_modulo, nombre_clase = ruta.split(":", 1)
            try:
                modulo = importlib.import_module(nombre_modulo)
                clase = getattr(modulo, nombre_clase)
            except (ImportError, AttributeError) as error:
                raise ErrorDeConfiguracion(
                    f"No se pudo importar el esquema '{ruta}' para "
                    f"bases_datos.{nombre}.esquemas.{tabla_o_coleccion}: {error}"
                ) from error
            resueltos[tabla_o_coleccion] = clase
        return resueltos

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
