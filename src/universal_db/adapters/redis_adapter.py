"""
Adaptador para Redis.

Redis no es relacional ni documental: es clave-valor. Para que encaje
en la misma interfaz (buscar/insertar/actualizar/eliminar), este
adaptador simula "colecciones" usando un prefijo de clave:

    coleccion = "sesiones"  ->  claves reales "sesiones:<id>"

Cada registro se guarda como JSON bajo una clave simple. El filtro de
`buscar` se aplica del lado del cliente (Redis no tiene "WHERE"), así
que esto es apropiado para colecciones pequeñas o para usos tipo
caché/sesiones, no para búsquedas masivas.

Soporte de Consulta (Fase 2): igual, distinto, mayor_que, menor_que y
en_lista se evalúan en el cliente tras traer las claves del patrón.
`contiene` (subcadena en texto) NO está soportado: evaluarlo sobre
todo el dataset en cliente sería engañoso (costo oculto, sin índice
posible), así que se declara explícitamente como no soportado y se
lanza `OperadorNoSoportado` en vez de ejecutarlo "como se pueda".
`ordenar_por`, `limite`/`desde` y `proyeccion` sí se aplican en
cliente, después de filtrar.

Fase 3: `buscar()` aplica el tope por defecto si no se pide `limite`, y
soporta `cursor` (comparando el valor del campo de orden en cliente).
Como Redis no tiene índice ni orden nativo, `iterar()` carga la
colección una sola vez y va entregando los registros: sigue siendo
apropiado solo para colecciones pequeñas (caché/sesiones), lo cual queda
documentado a propósito.

Fase 5: `insertar_muchos()` arma todos los `SET` en un pipeline
(`MULTI`/`EXEC`) y los manda en una sola llamada al servidor: Redis
aplica un pipeline transaccional como una sola unidad (nada de lo que
hay en el pipeline queda visible a medias para otros clientes), y si
algo falla ANTES de mandar el pipeline (por ejemplo, un dato que no se
puede convertir a JSON), no se envía ningún comando, así que tampoco
queda nada escrito. `actualizar_muchos()` SÍ usa la implementación
genérica de `AdaptadorBase` (secuencial, no atómica): cada actualización
de este adaptador es en realidad un `GET` + decidir + `SET` (porque el
filtro se evalúa en cliente), y encadenar varias de esas en un solo
pipeline perdería la lectura intermedia que cada una necesita.
"""

import json
import uuid
from collections.abc import Iterator
from typing import Any

import redis
from redis.exceptions import RedisError

from ..base_adapter import AdaptadorBase
from ..consulta import Consulta, FiltroCompatible, Operador
from ..exceptions import ErrorDeConexion
from ..reintentos import con_reintentos


class AdaptadorRedis(AdaptadorBase):
    OPERADORES_SOPORTADOS = frozenset(
        {
            Operador.IGUAL,
            Operador.DISTINTO,
            Operador.MAYOR_QUE,
            Operador.MENOR_QUE,
            Operador.EN_LISTA,
        }
    )
    # CONTIENE queda fuera a propósito (ver docstring del módulo).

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

    def _cumple(self, registro: dict[str, Any], consulta: Consulta) -> bool:
        for condicion in consulta.condiciones:
            valor_registro = registro.get(condicion.campo)
            if condicion.operador is Operador.IGUAL:
                if valor_registro != condicion.valor:
                    return False
            elif condicion.operador is Operador.DISTINTO:
                if valor_registro == condicion.valor:
                    return False
            elif condicion.operador is Operador.MAYOR_QUE:
                if valor_registro is None or not (valor_registro > condicion.valor):
                    return False
            elif condicion.operador is Operador.MENOR_QUE:
                if valor_registro is None or not (valor_registro < condicion.valor):
                    return False
            elif condicion.operador is Operador.EN_LISTA:
                if valor_registro not in condicion.valor:
                    return False
            else:
                raise AssertionError(
                    f"Operador sin traducción Redis: {condicion.operador}"
                )  # pragma: no cover
        return True

    @con_reintentos((RedisError,), intentos=3)
    def _traer_coleccion(self, tabla_o_coleccion: str) -> list[dict[str, Any]]:
        resultado = []
        for clave in self.cliente.scan_iter(self._patron(tabla_o_coleccion)):
            crudo = self.cliente.get(clave)
            if crudo is None:
                continue
            registro = json.loads(crudo)
            registro["id"] = clave.split(":")[-1]
            resultado.append(registro)
        return resultado

    def _despues_del_cursor(self, registro: dict[str, Any], consulta: Consulta) -> bool:
        """True si el registro va después del cursor, según el orden pedido."""
        orden = consulta.ordenar_por
        assert orden is not None  # garantizado por _validar_cursor
        valor = registro.get(orden.campo)
        if valor is None:
            return False
        if orden.direccion == "desc":
            return valor < consulta.cursor
        return valor > consulta.cursor

    def buscar(self, tabla_o_coleccion: str, filtro: FiltroCompatible = None) -> list[dict[str, Any]]:
        consulta = self._normalizar(filtro)
        registros = [r for r in self._traer_coleccion(tabla_o_coleccion) if self._cumple(r, consulta)]

        if consulta.cursor is not None:
            registros = [r for r in registros if self._despues_del_cursor(r, consulta)]

        if consulta.ordenar_por:
            orden = consulta.ordenar_por
            registros.sort(
                key=lambda r: r.get(orden.campo),
                reverse=(orden.direccion == "desc"),
            )

        inicio = consulta.desde or 0
        limite = self._limite_efectivo(consulta)
        if inicio or limite is not None:
            fin = inicio + limite if limite is not None else None
            registros = registros[inicio:fin]

        if consulta.proyeccion:
            campos = set(consulta.proyeccion) | {"id"}
            registros = [{campo: valor for campo, valor in r.items() if campo in campos} for r in registros]

        return registros

    def iterar(
        self,
        tabla_o_coleccion: str,
        filtro: FiltroCompatible = None,
        tamano_lote: int = 1000,
        campo_cursor: str = "id",
    ) -> Iterator[dict[str, Any]]:
        """Carga la colección una vez y la entrega registro a registro.

        Redis no ofrece un cursor del lado del servidor para este patrón
        de "colección", así que no se puede evitar traerla a memoria; el
        valor está en no materializar además la lista de resultados
        filtrados de golpe. Para colecciones grandes, usa otro motor.
        """
        consulta = self._con_todos(self._normalizar(filtro))
        yield from self.buscar(tabla_o_coleccion, consulta)

    @con_reintentos((RedisError,), intentos=3)
    def insertar(self, tabla_o_coleccion: str, datos: dict[str, Any]) -> Any:
        id_registro = str(uuid.uuid4())
        self.cliente.set(self._clave(tabla_o_coleccion, id_registro), json.dumps(datos))
        return id_registro

    @con_reintentos((RedisError,), intentos=3)
    def insertar_muchos(self, tabla_o_coleccion: str, lista_de_datos: list[dict[str, Any]]) -> list[Any]:
        """Un solo pipeline (`MULTI`/`EXEC`): todo se manda y aplica como una unidad."""
        ids = [str(uuid.uuid4()) for _ in lista_de_datos]
        # Serializar ANTES de abrir el pipeline: si algo no es serializable,
        # falla aquí y no se manda ningún comando al servidor.
        pares = [
            (self._clave(tabla_o_coleccion, id_registro), json.dumps(datos))
            for id_registro, datos in zip(ids, lista_de_datos, strict=True)
        ]
        pipeline = self.cliente.pipeline(transaction=True)
        for clave, valor_json in pares:
            pipeline.set(clave, valor_json)
        pipeline.execute()
        return ids

    @con_reintentos((RedisError,), intentos=3)
    def actualizar(self, tabla_o_coleccion: str, filtro: FiltroCompatible, datos: dict[str, Any]) -> int:
        consulta = self._normalizar(filtro)
        coincidencias = [r for r in self._traer_coleccion(tabla_o_coleccion) if self._cumple(r, consulta)]
        for registro in coincidencias:
            id_registro = registro.pop("id")
            registro.update(datos)
            self.cliente.set(self._clave(tabla_o_coleccion, id_registro), json.dumps(registro))
        return len(coincidencias)

    @con_reintentos((RedisError,), intentos=3)
    def eliminar(self, tabla_o_coleccion: str, filtro: FiltroCompatible) -> int:
        consulta = self._normalizar(filtro)
        coincidencias = [r for r in self._traer_coleccion(tabla_o_coleccion) if self._cumple(r, consulta)]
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
