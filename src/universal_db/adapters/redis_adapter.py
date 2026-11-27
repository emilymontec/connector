"""
Adaptador para Redis.

Redis no es relacional ni documental: es clave-valor. Para que encaje
en la misma interfaz (buscar/insertar/actualizar/eliminar), este
adaptador simula "colecciones" usando un prefijo de clave:

    coleccion = "sesiones"  →  claves reales "sesiones:<id>"

Cada registro se guarda como un hash de Redis (campo -> valor). El
filtro de `buscar` se aplica del lado del cliente (Redis no tiene
"WHERE"), así que esto es apropiado para colecciones pequeñas o para
usos tipo caché/sesiones, no para búsquedas masivas.
"""

import json
import uuid
from typing import Any

import redis
from redis.exceptions import RedisError

from ..base_adapter import AdaptadorBase
from ..exceptions import ErrorDeConexion
from ..reintentos import con_reintentos


class AdaptadorRedis(AdaptadorBase):
    def __init__(self, url_conexion: str, prefijo_global: str = ""):
        try:
            self.cliente = redis.from_url(url_conexion, decode_responses=True)
            self.cliente.ping()
        except RedisError as error:
            raise ErrorDeConexion(f"No se pudo conectar a Redis: {error}") from error

        self.prefijo_global = prefijo_global

    def _clave(self, coleccion: str, id_registro: str) -> str:
        return f"{self.prefijo_global}{coleccion}:{id_registro}"

    def _patron(self, coleccion: str) -> str:
        return f"{self.prefijo_global}{coleccion}:*"

    @con_reintentos((RedisError,), intentos=3)
    def buscar(self, tabla_o_coleccion: str, filtro: dict[str, Any]) -> list[dict[str, Any]]:
        resultado = []
        for clave in self.cliente.scan_iter(self._patron(tabla_o_coleccion)):
            crudo = self.cliente.get(clave)
            if crudo is None:
                continue
            registro = json.loads(crudo)
            if all(registro.get(campo) == valor for campo, valor in filtro.items()):
                registro["id"] = clave.split(":")[-1]
                resultado.append(registro)
        return resultado

    @con_reintentos((RedisError,), intentos=3)
    def insertar(self, tabla_o_coleccion: str, datos: dict[str, Any]) -> Any:
        id_registro = str(uuid.uuid4())
        self.cliente.set(self._clave(tabla_o_coleccion, id_registro), json.dumps(datos))
        return id_registro

    @con_reintentos((RedisError,), intentos=3)
    def actualizar(self, tabla_o_coleccion: str, filtro: dict[str, Any], datos: dict[str, Any]) -> int:
        coincidencias = self.buscar(tabla_o_coleccion, filtro)
        for registro in coincidencias:
            id_registro = registro.pop("id")
            registro.update(datos)
            self.cliente.set(self._clave(tabla_o_coleccion, id_registro), json.dumps(registro))
        return len(coincidencias)

    @con_reintentos((RedisError,), intentos=3)
    def eliminar(self, tabla_o_coleccion: str, filtro: dict[str, Any]) -> int:
        coincidencias = self.buscar(tabla_o_coleccion, filtro)
        for registro in coincidencias:
            self.cliente.delete(self._clave(tabla_o_coleccion, registro["id"]))
        return len(coincidencias)

    def probar_conexion(self) -> bool:
        try:
            return bool(self.cliente.ping())
        except RedisError:
            return False

    def cerrar(self) -> None:
        self.cliente.close()
