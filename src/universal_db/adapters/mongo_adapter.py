"""Adaptador para MongoDB usando pymongo.

Soporta el contrato de Consulta completo (Fase 2): todos los
operadores (traducidos a `$ne`, `$gt`, `$lt`, `$in`, `$regex`), orden
(`.sort()`), paginación (`.skip()`/`.limit()`) y proyección de campos.
"""

import re
from typing import Any

from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.errors import PyMongoError

from ..base_adapter import AdaptadorBase
from ..consulta import Consulta, FiltroCompatible, Operador
from ..exceptions import ErrorDeConexion
from ..reintentos import con_reintentos


class AdaptadorMongo(AdaptadorBase):
    # Mongo puede expresar los seis operadores de forma directa.
    OPERADORES_SOPORTADOS = frozenset(
        {
            Operador.IGUAL,
            Operador.DISTINTO,
            Operador.MAYOR_QUE,
            Operador.MENOR_QUE,
            Operador.EN_LISTA,
            Operador.CONTIENE,
        }
    )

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

    def _filtro_mongo(self, consulta: Consulta) -> dict[str, Any]:
        filtro: dict[str, Any] = {}
        for condicion in consulta.condiciones:
            if condicion.operador is Operador.IGUAL:
                filtro[condicion.campo] = condicion.valor
            elif condicion.operador is Operador.DISTINTO:
                filtro.setdefault(condicion.campo, {})["$ne"] = condicion.valor
            elif condicion.operador is Operador.MAYOR_QUE:
                filtro.setdefault(condicion.campo, {})["$gt"] = condicion.valor
            elif condicion.operador is Operador.MENOR_QUE:
                filtro.setdefault(condicion.campo, {})["$lt"] = condicion.valor
            elif condicion.operador is Operador.EN_LISTA:
                filtro.setdefault(condicion.campo, {})["$in"] = condicion.valor
            elif condicion.operador is Operador.CONTIENE:
                filtro.setdefault(condicion.campo, {})["$regex"] = re.escape(condicion.valor)
            else:
                raise AssertionError(f"Operador sin traducción Mongo: {condicion.operador}")  # pragma: no cover
        return filtro

    @con_reintentos((PyMongoError,), intentos=3)
    def buscar(self, tabla_o_coleccion: str, filtro: FiltroCompatible = None) -> list[dict[str, Any]]:
        consulta = self._normalizar(filtro)
        coleccion = self.base[tabla_o_coleccion]

        proyeccion_mongo = None
        if consulta.proyeccion:
            # id siempre se incluye para mantener consistencia con el resto de adaptadores.
            proyeccion_mongo = {campo: 1 for campo in consulta.proyeccion}

        cursor = coleccion.find(self._filtro_mongo(consulta), proyeccion_mongo)

        if consulta.ordenar_por:
            direccion = DESCENDING if consulta.ordenar_por.direccion == "desc" else ASCENDING
            cursor = cursor.sort(consulta.ordenar_por.campo, direccion)
        if consulta.desde is not None:
            cursor = cursor.skip(consulta.desde)
        if consulta.limite is not None:
            cursor = cursor.limit(consulta.limite)

        resultado = []
        for doc in cursor:
            if "_id" in doc:
                doc["id"] = str(doc.pop("_id"))  # unifica el nombre del identificador con el resto de adaptadores
            resultado.append(doc)
        return resultado

    @con_reintentos((PyMongoError,), intentos=3)
    def insertar(self, tabla_o_coleccion: str, datos: dict[str, Any]) -> Any:
        coleccion = self.base[tabla_o_coleccion]
        resultado = coleccion.insert_one(datos)
        return str(resultado.inserted_id)

    @con_reintentos((PyMongoError,), intentos=3)
    def actualizar(self, tabla_o_coleccion: str, filtro: FiltroCompatible, datos: dict[str, Any]) -> int:
        consulta = self._normalizar(filtro)
        coleccion = self.base[tabla_o_coleccion]
        resultado = coleccion.update_many(self._filtro_mongo(consulta), {"$set": datos})
        return resultado.modified_count

    @con_reintentos((PyMongoError,), intentos=3)
    def eliminar(self, tabla_o_coleccion: str, filtro: FiltroCompatible) -> int:
        consulta = self._normalizar(filtro)
        coleccion = self.base[tabla_o_coleccion]
        resultado = coleccion.delete_many(self._filtro_mongo(consulta))
        return resultado.deleted_count

    def probar_conexion(self) -> bool:
        try:
            self.cliente.admin.command("ping")
            return True
        except PyMongoError:
            return False

    def cerrar(self) -> None:
        self.cliente.close()
