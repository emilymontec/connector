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
"""

from typing import Any

import firebase_admin
from firebase_admin import credentials, firestore

from ..base_adapter import AdaptadorBase
from ..consulta import Consulta, FiltroCompatible, Operador
from ..exceptions import ErrorDeConexion
from ..reintentos import con_reintentos

_OPERADORES_FIRESTORE = {
    Operador.IGUAL: "==",
    Operador.DISTINTO: "!=",
    Operador.MAYOR_QUE: ">",
    Operador.MENOR_QUE: "<",
    Operador.EN_LISTA: "in",
}


class AdaptadorFirebase(AdaptadorBase):
    OPERADORES_SOPORTADOS = frozenset(_OPERADORES_FIRESTORE.keys())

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
        if consulta.limite is not None:
            referencia = referencia.limit(consulta.limite)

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
    def insertar(self, tabla_o_coleccion: str, datos: dict[str, Any]) -> Any:
        _, referencia = self.cliente.collection(tabla_o_coleccion).add(datos)
        return referencia.id

    def actualizar(self, tabla_o_coleccion: str, filtro: FiltroCompatible, datos: dict[str, Any]) -> int:
        coincidencias = self.buscar(tabla_o_coleccion, filtro)
        for doc in coincidencias:
            self.cliente.collection(tabla_o_coleccion).document(doc["id"]).update(datos)
        return len(coincidencias)

    def eliminar(self, tabla_o_coleccion: str, filtro: FiltroCompatible) -> int:
        coincidencias = self.buscar(tabla_o_coleccion, filtro)
        for doc in coincidencias:
            self.cliente.collection(tabla_o_coleccion).document(doc["id"]).delete()
        return len(coincidencias)

    def probar_conexion(self) -> bool:
        try:
            # Una lectura mínima y barata solo para confirmar que el cliente responde.
            list(self.cliente.collections())
            return True
        except Exception:
            return False

    def cerrar(self) -> None:
        firebase_admin.delete_app(self._app)
