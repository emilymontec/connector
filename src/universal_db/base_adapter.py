"""
Contrato que debe cumplir cualquier adaptador de base de datos.

Toda la app habla con las bases de datos a través de estos cuatro
métodos. No importa si por debajo hay SQL, documentos o lo que sea:
quien use un adaptador siempre llama buscar / insertar / actualizar /
eliminar con el mismo formato de argumentos (nombre de tabla o
colección + un diccionario Python).
"""

from abc import ABC, abstractmethod
from typing import Any


class AdaptadorBase(ABC):
    """Interfaz común para todos los adaptadores de base de datos."""

    @abstractmethod
    def buscar(self, tabla_o_coleccion: str, filtro: dict[str, Any]) -> list[dict[str, Any]]:
        """Devuelve una lista de registros/documentos que cumplen el filtro.

        El filtro siempre es un diccionario simple: {"columna": valor}.
        Cada adaptador lo traduce a su propio lenguaje de consulta.
        """

    @abstractmethod
    def insertar(self, tabla_o_coleccion: str, datos: dict[str, Any]) -> Any:
        """Inserta un registro/documento. Devuelve el id generado si aplica."""

    @abstractmethod
    def actualizar(self, tabla_o_coleccion: str, filtro: dict[str, Any], datos: dict[str, Any]) -> int:
        """Actualiza los registros que cumplen el filtro. Devuelve cuántos se modificaron."""

    @abstractmethod
    def eliminar(self, tabla_o_coleccion: str, filtro: dict[str, Any]) -> int:
        """Elimina los registros que cumplen el filtro. Devuelve cuántos se borraron."""

    @abstractmethod
    def probar_conexion(self) -> bool:
        """Devuelve True si la base de datos responde, False si no."""

    @abstractmethod
    def cerrar(self) -> None:
        """Cierra la conexión de forma ordenada."""
