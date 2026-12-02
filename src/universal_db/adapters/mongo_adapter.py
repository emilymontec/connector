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

Fase 5:
  - `upsert()` usa `update_one(..., upsert=True)` nativo de Mongo, que
    SÍ es atómico por documento (a diferencia del "buscar, luego
    decidir" genérico de `AdaptadorBase`): no hay ventana de carrera
    entre comprobar si existe y decidir si crear o actualizar.
  - `insertar_muchos()`/`actualizar_muchos()` intentan correr el lote
    en una transacción de sesión multi-documento. Eso SOLO funciona si
    el servidor es un replica set o un clúster con sharding — un
    MongoDB standalone (el más común en desarrollo local) no soporta
    transacciones multi-documento y lo rechaza. Si eso pasa, se detecta
    el error específico y se repite el lote SIN transacción (ordenado,
    se detiene en el primer fallo, pero lo insertado/actualizado ANTES
    del fallo queda confirmado) — se deja constancia en el log para
    que quede claro que, en ese caso, el lote NO fue atómico.
"""

import logging
import re
from collections.abc import Iterator
from typing import Any

from bson import ObjectId
from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.errors import OperationFailure, PyMongoError

from ..base_adapter import AdaptadorBase, ResultadoUpsert
from ..consulta import Consulta, FiltroCompatible, Operador, normalizar_consulta
from ..exceptions import ErrorDeConexion, ErrorDeConsulta
from ..reintentos import con_reintentos

logger = logging.getLogger("universal_db.mongo")


def _es_error_de_transacciones_no_soportadas(error: OperationFailure) -> bool:
    mensaje = str(error).lower()
    return "replica set" in mensaje or "transaction numbers" in mensaje or "mongos" in mensaje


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

    def upsert(self, tabla_o_coleccion: str, filtro: FiltroCompatible, datos: dict[str, Any]) -> ResultadoUpsert:
        """Atómico por documento: usa `update_one(..., upsert=True)` nativo de Mongo."""
        consulta = normalizar_consulta(filtro)
        for condicion in consulta.condiciones:
            if condicion.operador is not Operador.IGUAL:
                raise ErrorDeConsulta(
                    "upsert() solo acepta condiciones de igualdad en 'filtro': son los "
                    "valores que identifican el registro a crear si no existe. "
                    f"Se recibió el operador '{condicion.operador.value}'."
                )
        coleccion = self.base[tabla_o_coleccion]
        resultado = coleccion.update_one(self._filtro_mongo(consulta), {"$set": datos}, upsert=True)
        if resultado.upserted_id is not None:
            return ResultadoUpsert(operacion="insertar", id=str(resultado.upserted_id))
        return ResultadoUpsert(operacion="actualizar", modificados=resultado.modified_count)

    def insertar_muchos(self, tabla_o_coleccion: str, lista_de_datos: list[dict[str, Any]]) -> list[Any]:
        coleccion = self.base[tabla_o_coleccion]
        # Copia defensiva: insert_many también añade "_id" in-place a cada dict.
        documentos = [dict(datos) for datos in lista_de_datos]
        try:
            with self.cliente.start_session() as sesion, sesion.start_transaction():
                resultado = coleccion.insert_many(documentos, session=sesion)
            return [str(id_) for id_ in resultado.inserted_ids]
        except OperationFailure as error:
            if not _es_error_de_transacciones_no_soportadas(error):
                raise
            logger.warning(
                "MongoDB no soporta transacciones multi-documento aquí (no es un replica "
                "set/clúster con sharding): insertar_muchos('%s') NO será atómico para "
                "este lote. Detalle: %s",
                tabla_o_coleccion,
                error,
            )
            resultado = coleccion.insert_many(documentos)  # ordered=True por defecto: para en el 1er fallo
            return [str(id_) for id_ in resultado.inserted_ids]

    def actualizar_muchos(
        self, tabla_o_coleccion: str, actualizaciones: list[tuple[FiltroCompatible, dict[str, Any]]]
    ) -> int:
        coleccion = self.base[tabla_o_coleccion]
        try:
            with self.cliente.start_session() as sesion, sesion.start_transaction():
                total = 0
                for filtro, datos in actualizaciones:
                    consulta = self._normalizar(filtro)
                    resultado = coleccion.update_many(
                        self._filtro_mongo(consulta), {"$set": datos}, session=sesion
                    )
                    total += resultado.modified_count
            return total
        except OperationFailure as error:
            if not _es_error_de_transacciones_no_soportadas(error):
                raise
            logger.warning(
                "MongoDB no soporta transacciones multi-documento aquí (no es un replica "
                "set/clúster con sharding): actualizar_muchos('%s') NO será atómico para "
                "este lote. Detalle: %s",
                tabla_o_coleccion,
                error,
            )
            total = 0
            for filtro, datos in actualizaciones:
                consulta = self._normalizar(filtro)
                resultado = coleccion.update_many(self._filtro_mongo(consulta), {"$set": datos})
                total += resultado.modified_count
            return total

    def probar_conexion(self) -> bool:
        try:
            self.cliente.admin.command("ping")
            return True
        except PyMongoError:
            return False

    def cerrar(self) -> None:
        self.cliente.close()
