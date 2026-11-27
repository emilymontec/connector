"""Adaptador para Firebase Firestore usando firebase-admin."""

from typing import Any

import firebase_admin
from firebase_admin import credentials, firestore

from ..base_adapter import AdaptadorBase
from ..exceptions import ErrorDeConexion
from ..reintentos import con_reintentos


class AdaptadorFirebase(AdaptadorBase):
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

    @con_reintentos((Exception,), intentos=3)
    def buscar(self, tabla_o_coleccion: str, filtro: dict[str, Any]) -> list[dict[str, Any]]:
        consulta = self.cliente.collection(tabla_o_coleccion)
        for campo, valor in filtro.items():
            consulta = consulta.where(campo, "==", valor)

        resultado = []
        for doc in consulta.stream():
            dato = doc.to_dict()
            dato["id"] = doc.id
            resultado.append(dato)
        return resultado

    @con_reintentos((Exception,), intentos=3)
    def insertar(self, tabla_o_coleccion: str, datos: dict[str, Any]) -> Any:
        _, referencia = self.cliente.collection(tabla_o_coleccion).add(datos)
        return referencia.id

    def actualizar(self, tabla_o_coleccion: str, filtro: dict[str, Any], datos: dict[str, Any]) -> int:
        coincidencias = self.buscar(tabla_o_coleccion, filtro)
        for doc in coincidencias:
            self.cliente.collection(tabla_o_coleccion).document(doc["id"]).update(datos)
        return len(coincidencias)

    def eliminar(self, tabla_o_coleccion: str, filtro: dict[str, Any]) -> int:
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
