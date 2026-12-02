"""Adaptador para Firebase Firestore usando firebase-admin.

Soporte de Consulta (Fase 2): igual, distinto, mayor_que, menor_que y
en_lista se traducen a `.where()` de Firestore. `ordenar_por` usa
`.order_by()`, `limite` usa `.limit()` y `desde` usa `.offset()`
(nota: offset en Firestore sigue leyendo y descartando documentos del
lado del servidor, así que es correcto pero no tan eficiente como un
cursor; se documenta aquí a propósito). `proyeccion` usa `.select()`.

`contiene` (subcadena en texto) NO está soportado: Firestore no tiene
un operador de subcadena nativo (solo prefijos con trucos de rango),
así que en vez de simular algo poco fiable se declara explícitamente
como no soportado.

Fase 3: `buscar()` aplica el tope por defecto si no se pide `limite`.
La paginación por cursor (keyset) NO está soportada (`SOPORTA_CURSOR`
es False): Firestore no permite comparar por un valor de campo
arbitrario como arranque de forma sencilla; para recorrer grandes
colecciones usa `iterar()`, que aprovecha el `stream()` perezoso de
Firestore y no carga todo en memoria.

Fase 5: `insertar_muchos()`/`actualizar_muchos()` usan un `batch()` de
Firestore, que SÍ es atómico de verdad (todo o nada, aplicado por el
propio servidor) — hasta un máximo de 500 operaciones por batch, límite
que impone Firestore; si se pide más, se lanza `ErrorDeConsulta` antes
de mandar nada, sugiriendo partir el lote. `upsert()` no tiene una
versión nativa aquí (Firestore solo ofrece upsert-por-id con
`.set(..., merge=True)`, y nuestro contrato busca por CUALQUIER campo
de igualdad, no necesariamente el id), así que usa la implementación
genérica de `AdaptadorBase` ("buscar, luego decidir").
"""

from collections.abc import Iterator
from typing import Any

import firebase_admin
from firebase_admin import credentials, firestore

from ..base_adapter import AdaptadorBase
from ..consulta import Consulta, FiltroCompatible, Operador
from ..exceptions import ErrorDeConexion, ErrorDeConsulta
from ..reintentos import con_reintentos

_OPERADORES_FIRESTORE = {
    Operador.IGUAL: "==",
    Operador.DISTINTO: "!=",
    Operador.MAYOR_QUE: ">",
    Operador.MENOR_QUE: "<",
    Operador.EN_LISTA: "in",
}

# Límite que impone Firestore a un único batch atómico (no es configurable).
_MAX_OPERACIONES_POR_LOTE = 500


class AdaptadorFirebase(AdaptadorBase):
    OPERADORES_SOPORTADOS = frozenset(_OPERADORES_FIRESTORE.keys())
    # Firestore no ofrece keyset sobre un campo arbitrario de forma sencilla.
    SOPORTA_CURSOR = False

    def __init__(self, ruta_credenciales: str, nombre_app: str = "conector_universal"):
        try:
            # Permite registrar varias instancias de firebase_admin sin chocar
            # si el proyecto ya usa Firebase para otra cosa.
            if nombre_app in firebase_admin._apps:
                self._app = firebase_admin.get_app(nombre_app)
            else:
                credencial = credentials.Certificate(ruta_credenciales)
                self._app = firebase_admin.initialize_app(credencial, name=nombre_app)

            self.cliente = firestore.client(self._app)
        except Exception as error:
            raise ErrorDeConexion(f"No se pudo conectar a Firebase: {error}") from error

    def _aplicar_consulta(self, referencia, consulta: Consulta):
        for condicion in consulta.condiciones:
            operador_firestore = _OPERADORES_FIRESTORE[condicion.operador]
            referencia = referencia.where(condicion.campo, operador_firestore, condicion.valor)

        if consulta.proyeccion:
            referencia = referencia.select(consulta.proyeccion)

        if consulta.ordenar_por:
            direccion = (
                firestore.Query.DESCENDING
                if consulta.ordenar_por.direccion == "desc"
                else firestore.Query.ASCENDING
            )
            referencia = referencia.order_by(consulta.ordenar_por.campo, direction=direccion)

        if consulta.desde:
            referencia = referencia.offset(consulta.desde)
        limite = self._limite_efectivo(consulta)
        if limite is not None:
            referencia = referencia.limit(limite)

        return referencia

    @con_reintentos((Exception,), intentos=3)
    def buscar(self, tabla_o_coleccion: str, filtro: FiltroCompatible = None) -> list[dict[str, Any]]:
        consulta = self._normalizar(filtro)
        referencia = self._aplicar_consulta(self.cliente.collection(tabla_o_coleccion), consulta)

        resultado = []
        for doc in referencia.stream():
            dato = doc.to_dict()
            dato["id"] = doc.id
            resultado.append(dato)
        return resultado

    @con_reintentos((Exception,), intentos=3)
    def iterar(
        self,
        tabla_o_coleccion: str,
        filtro: FiltroCompatible = None,
        tamano_lote: int = 1000,
        campo_cursor: str = "id",
    ) -> Iterator[dict[str, Any]]:
        """Streaming perezoso: `stream()` de Firestore no carga todo en memoria.

        Firestore no soporta keyset, así que `iterar()` se apoya en el
        `stream()` nativo (el SDK pide los documentos por bloques) para
        recorrer colecciones grandes sin materializarlas.
        """
        consulta = self._normalizar(filtro)
        referencia = self.cliente.collection(tabla_o_coleccion)
        for condicion in consulta.condiciones:
            operador = _OPERADORES_FIRESTORE[condicion.operador]
            referencia = referencia.where(condicion.campo, operador, condicion.valor)
        if consulta.proyeccion:
            referencia = referencia.select(consulta.proyeccion)

        for doc in referencia.stream():
            dato = doc.to_dict()
            dato["id"] = doc.id
            yield dato

    @con_reintentos((Exception,), intentos=3)
    def insertar(self, tabla_o_coleccion: str, datos: dict[str, Any]) -> Any:
        _, referencia = self.cliente.collection(tabla_o_coleccion).add(datos)
        return referencia.id

    def actualizar(self, tabla_o_coleccion: str, filtro: FiltroCompatible, datos: dict[str, Any]) -> int:
        # Se buscan TODOS los coincidentes (sin el tope por defecto de buscar()).
        coincidencias = self.buscar(tabla_o_coleccion, self._con_todos(self._normalizar(filtro)))
        for doc in coincidencias:
            self.cliente.collection(tabla_o_coleccion).document(doc["id"]).update(datos)
        return len(coincidencias)

    def eliminar(self, tabla_o_coleccion: str, filtro: FiltroCompatible) -> int:
        coincidencias = self.buscar(tabla_o_coleccion, self._con_todos(self._normalizar(filtro)))
        for doc in coincidencias:
            self.cliente.collection(tabla_o_coleccion).document(doc["id"]).delete()
        return len(coincidencias)

    def insertar_muchos(self, tabla_o_coleccion: str, lista_de_datos: list[dict[str, Any]]) -> list[Any]:
        """Un solo `batch()` atómico: Firestore aplica todo o nada."""
        if len(lista_de_datos) > _MAX_OPERACIONES_POR_LOTE:
            raise ErrorDeConsulta(
                f"Firestore permite como máximo {_MAX_OPERACIONES_POR_LOTE} operaciones por "
                f"batch atómico; se pidieron {len(lista_de_datos)}. Divide el lote en partes más pequeñas."
            )
        coleccion = self.cliente.collection(tabla_o_coleccion)
        lote = self.cliente.batch()
        referencias = []
        for datos in lista_de_datos:
            referencia = coleccion.document()  # genera un id nuevo sin escribir todavía
            lote.set(referencia, datos)
            referencias.append(referencia)
        lote.commit()
        return [referencia.id for referencia in referencias]

    def actualizar_muchos(
        self, tabla_o_coleccion: str, actualizaciones: list[tuple[FiltroCompatible, dict[str, Any]]]
    ) -> int:
        """Un solo `batch()` atómico para todas las actualizaciones encontradas.

        Nota: las lecturas (buscar a quién le toca cada actualización) se
        hacen ANTES del batch y no forman parte de su atomicidad — solo
        las escrituras se aplican todas o ninguna.
        """
        coleccion = self.cliente.collection(tabla_o_coleccion)
        lote = self.cliente.batch()
        total_operaciones = 0
        for filtro, datos in actualizaciones:
            coincidencias = self.buscar(tabla_o_coleccion, self._con_todos(self._normalizar(filtro)))
            for doc in coincidencias:
                if total_operaciones >= _MAX_OPERACIONES_POR_LOTE:
                    raise ErrorDeConsulta(
                        f"Este lote de actualizaciones coincide con más de "
                        f"{_MAX_OPERACIONES_POR_LOTE} documentos (el máximo de un batch atómico "
                        f"de Firestore). Divide el lote en partes más pequeñas."
                    )
                lote.update(coleccion.document(doc["id"]), datos)
                total_operaciones += 1
        lote.commit()
        return total_operaciones

    def probar_conexion(self) -> bool:
        try:
            # Una lectura mínima y barata solo para confirmar que el cliente responde.
            list(self.cliente.collections())
            return True
        except Exception:
            return False

    def cerrar(self) -> None:
        firebase_admin.delete_app(self._app)
