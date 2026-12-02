"""Adaptador para MongoDB usando pymongo.

Soporta el contrato de Consulta completo (Fase 2): todos los
operadores (traducidos a `$ne`, `$gt`, `$lt`, `$in`, `$regex`), orden
(`.sort()`), paginación (`.skip()`/`.limit()`) y proyección de campos.

Fase 3: `buscar()` aplica un tope por defecto si no se pide `limite`, y
soporta paginación por cursor (keyset) con `$gt`/`$lt` en vez de
`.skip()`, que es O(1) en vez de O(offset). El campo `"id"` del contrato
se traduce al `_id` real de Mongo (convirtiendo el valor a ObjectId
cuando corresponde). `iterar()` usa el cursor nativo de pymongo
(batch), así que no carga toda la colección en memoria.
"""

import re
from collections.abc import Iterator
from typing import Any

from bson import ObjectId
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
            self.cliente: MongoClient = MongoClient(url_conexion, serverSelectionTimeoutMS=tiempo_espera_ms)
            self._conectar_con_reintentos()
        except PyMongoError as error:
            raise ErrorDeConexion(f"No se pudo conectar a MongoDB: {error}") from error

        self.base = self.cliente[nombre_base]

    @con_reintentos((PyMongoError,), intentos=3)
    def _conectar_con_reintentos(self) -> None:
        # ping fuerza la conexión real; si el server no responde, lanza excepción aquí
        # y se reintenta antes de rendirse (útil ante cortes de red momentáneos).
        self.cliente.admin.command("ping")

    def _campo_real(self, campo: str) -> str:
        """Traduce el 'id' del contrato al `_id` real de Mongo."""
        return "_id" if campo == "id" else campo

    @staticmethod
    def _a_object_id(valor: Any) -> Any:
        """Convierte un id en texto a ObjectId si es válido; si no, lo deja igual."""
        if isinstance(valor, str) and ObjectId.is_valid(valor):
            return ObjectId(valor)
        return valor

    def _valor_de_campo(self, campo_real: str, valor: Any) -> Any:
        return self._a_object_id(valor) if campo_real == "_id" else valor

    def _filtro_mongo(self, consulta: Consulta) -> dict[str, Any]:
        filtro: dict[str, Any] = {}
        for condicion in consulta.condiciones:
            campo = self._campo_real(condicion.campo)
            if condicion.operador is Operador.IGUAL:
                filtro[campo] = self._valor_de_campo(campo, condicion.valor)
            elif condicion.operador is Operador.DISTINTO:
                filtro.setdefault(campo, {})["$ne"] = self._valor_de_campo(campo, condicion.valor)
            elif condicion.operador is Operador.MAYOR_QUE:
                filtro.setdefault(campo, {})["$gt"] = self._valor_de_campo(campo, condicion.valor)
            elif condicion.operador is Operador.MENOR_QUE:
                filtro.setdefault(campo, {})["$lt"] = self._valor_de_campo(campo, condicion.valor)
            elif condicion.operador is Operador.EN_LISTA:
                valores = condicion.valor
                if campo == "_id":
                    valores = [self._a_object_id(v) for v in valores]
                filtro.setdefault(campo, {})["$in"] = valores
            elif condicion.operador is Operador.CONTIENE:
                filtro.setdefault(campo, {})["$regex"] = re.escape(condicion.valor)
            else:
                raise AssertionError(
                    f"Operador sin traducción Mongo: {condicion.operador}"
                )  # pragma: no cover
        return filtro

    def _filtro_cursor(self, consulta: Consulta) -> dict[str, Any]:
        """Condición keyset: arranca después del valor del cursor (sin `.skip()`)."""
        orden = consulta.ordenar_por
        assert orden is not None  # garantizado por _validar_cursor
        campo = self._campo_real(orden.campo)
        valor = self._valor_de_campo(campo, consulta.cursor)
        operador = "$lt" if orden.direccion == "desc" else "$gt"
        return {campo: {operador: valor}}

    @con_reintentos((PyMongoError,), intentos=3)
    def buscar(self, tabla_o_coleccion: str, filtro: FiltroCompatible = None) -> list[dict[str, Any]]:
        consulta = self._normalizar(filtro)
        coleccion = self.base[tabla_o_coleccion]

        proyeccion_mongo = None
        if consulta.proyeccion:
            # id siempre se incluye para mantener consistencia con el resto de adaptadores.
            proyeccion_mongo = {campo: 1 for campo in consulta.proyeccion}

        filtro_mongo = self._filtro_mongo(consulta)
        if consulta.cursor is not None:
            filtro_mongo.update(self._filtro_cursor(consulta))

        cursor = coleccion.find(filtro_mongo, proyeccion_mongo)

        if consulta.ordenar_por:
            direccion = DESCENDING if consulta.ordenar_por.direccion == "desc" else ASCENDING
            cursor = cursor.sort(self._campo_real(consulta.ordenar_por.campo), direccion)
        if consulta.desde:
            cursor = cursor.skip(consulta.desde)
        limite = self._limite_efectivo(consulta)
        if limite is not None:
            cursor = cursor.limit(limite)

        return [self._a_registro(doc) for doc in cursor]

    @con_reintentos((PyMongoError,), intentos=3)
    def iterar(
        self,
        tabla_o_coleccion: str,
        filtro: FiltroCompatible = None,
        tamano_lote: int = 1000,
        campo_cursor: str = "id",
    ) -> Iterator[dict[str, Any]]:
        """Streaming nativo: itera el cursor de pymongo por lotes (`batch_size`).

        No materializa toda la colección en memoria: el cliente pide
        bloques de `tamano_lote` documentos a medida que se consumen.
        """
        consulta = self._normalizar(filtro)
        coleccion = self.base[tabla_o_coleccion]

        proyeccion_mongo = {campo: 1 for campo in consulta.proyeccion} if consulta.proyeccion else None
        cursor = coleccion.find(self._filtro_mongo(consulta), proyeccion_mongo)
        cursor = cursor.sort(self._campo_real(campo_cursor), ASCENDING).batch_size(tamano_lote)
        for doc in cursor:
            yield self._a_registro(doc)

    @staticmethod
    def _a_registro(doc: dict[str, Any]) -> dict[str, Any]:
        if "_id" in doc:
            doc["id"] = str(doc.pop("_id"))  # unifica el nombre del identificador con el resto de adaptadores
        return doc

    @con_reintentos((PyMongoError,), intentos=3)
    def insertar(self, tabla_o_coleccion: str, datos: dict[str, Any]) -> Any:
        coleccion = self.base[tabla_o_coleccion]
        # Copia defensiva: pymongo añade `_id` al documento in-place y no
        # queremos mutar el dict que nos pasó quien llama.
        resultado = coleccion.insert_one(dict(datos))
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
