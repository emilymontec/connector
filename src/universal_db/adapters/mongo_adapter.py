"""Adaptador para MongoDB usando pymongo."""

from typing import Any

from pymongo import MongoClient
from pymongo.errors import PyMongoError

from ..base_adapter import AdaptadorBase
from ..exceptions import ErrorDeConexion
from ..reintentos import con_reintentos


class AdaptadorMongo(AdaptadorBase):
    def __init__(self, url_conexion: str, nombre_base: str, tiempo_espera_ms: int = 5000):
        try:
            self.cliente: MongoClient = MongoClient(
                url_conexion, serverSelectionTimeoutMS=tiempo_espera_ms
            )
            self._conectar_con_reintentos()
        except PyMongoError as error:
            raise ErrorDeConexion(f"No se pudo conectar a MongoDB: {error}") from error

        self.base = self.cliente[nombre_base]

    @con_reintentos((PyMongoError,), intentos=3)
    def _conectar_con_reintentos(self) -> None:
        # ping fuerza la conexión real; si el server no responde, lanza excepción aquí
        # y se reintenta antes de rendirse (útil ante cortes de red momentáneos).
        self.cliente.admin.command("ping")

    @con_reintentos((PyMongoError,), intentos=3)
    def buscar(self, tabla_o_coleccion: str, filtro: dict[str, Any]) -> list[dict[str, Any]]:
        coleccion = self.base[tabla_o_coleccion]
        documentos = coleccion.find(filtro)
        resultado = []
        for doc in documentos:
            doc["id"] = str(doc.pop("_id"))  # unifica el nombre del identificador con el resto de adaptadores
            resultado.append(doc)
        return resultado

    @con_reintentos((PyMongoError,), intentos=3)
    def insertar(self, tabla_o_coleccion: str, datos: dict[str, Any]) -> Any:
        coleccion = self.base[tabla_o_coleccion]
        resultado = coleccion.insert_one(datos)
        return str(resultado.inserted_id)

    @con_reintentos((PyMongoError,), intentos=3)
    def actualizar(self, tabla_o_coleccion: str, filtro: dict[str, Any], datos: dict[str, Any]) -> int:
        coleccion = self.base[tabla_o_coleccion]
        resultado = coleccion.update_many(filtro, {"$set": datos})
        return resultado.modified_count

    @con_reintentos((PyMongoError,), intentos=3)
    def eliminar(self, tabla_o_coleccion: str, filtro: dict[str, Any]) -> int:
        coleccion = self.base[tabla_o_coleccion]
        resultado = coleccion.delete_many(filtro)
        return resultado.deleted_count

    def probar_conexion(self) -> bool:
        try:
            self.cliente.admin.command("ping")
            return True
        except PyMongoError:
            return False

    def cerrar(self) -> None:
        self.cliente.close()
