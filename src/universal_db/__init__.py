from . import exceptions
from .base_adapter import AdaptadorBase
from .cache import AdaptadorConCache, CacheRedis
from .consulta import Condicion, Consulta, Operador, Orden, normalizar_consulta, siguiente_cursor
from .factory import FabricaAdaptadores
from .manager import GestorBases
from .saga import ErrorDeSaga, Paso, Saga

__all__ = [
    "GestorBases",
    "FabricaAdaptadores",
    "AdaptadorBase",
    "Consulta",
    "Condicion",
    "Orden",
    "Operador",
    "normalizar_consulta",
    "siguiente_cursor",
    "CacheRedis",
    "AdaptadorConCache",
    "Saga",
    "Paso",
    "ErrorDeSaga",
    "exceptions",
]

__version__ = "0.1.0"
