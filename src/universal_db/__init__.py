from . import exceptions
from .auditoria import registrar_escritura
from .auth import Cliente, ControlAcceso, PermisoBase, cargar_clientes
from .base_adapter import AdaptadorBase, ResultadoUpsert
from .cache import AdaptadorConCache, CacheRedis
from .consulta import Condicion, Consulta, Operador, Orden, normalizar_consulta, siguiente_cursor
from .esquema import (
    AdaptadorConEsquema,
    ReporteEsquema,
    comparar_esquema_sql,
    generar_modelo_desde_tabla,
    metadata_desde_esquemas,
)
from .factory import FabricaAdaptadores
from .idempotencia import AdaptadorConIdempotencia
from .manager import GestorBases
from .observabilidad import AdaptadorConObservabilidad, configurar_observabilidad
from .rate_limit import LimitadorPeticiones
from .redaccion import AdaptadorConRedaccion
from .saga import ErrorDeSaga, Paso, Saga

__all__ = [
    "GestorBases",
    "FabricaAdaptadores",
    "AdaptadorBase",
    "ResultadoUpsert",
    "Consulta",
    "Condicion",
    "Orden",
    "Operador",
    "normalizar_consulta",
    "siguiente_cursor",
    "CacheRedis",
    "AdaptadorConCache",
    "AdaptadorConRedaccion",
    "AdaptadorConIdempotencia",
    "AdaptadorConEsquema",
    "ReporteEsquema",
    "comparar_esquema_sql",
    "generar_modelo_desde_tabla",
    "metadata_desde_esquemas",
    "AdaptadorConObservabilidad",
    "configurar_observabilidad",
    "Saga",
    "Paso",
    "ErrorDeSaga",
    "Cliente",
    "ControlAcceso",
    "PermisoBase",
    "cargar_clientes",
    "LimitadorPeticiones",
    "registrar_escritura",
    "exceptions",
]

__version__ = "0.1.0"
