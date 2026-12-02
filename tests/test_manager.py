"""
Pruebas del gestor usando un adaptador falso (no necesitan ninguna
base de datos real corriendo). Las pruebas contra bases reales van en
test_adapters.py y se saltan si no hay conexión disponible.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from universal_db import GestorBases
from universal_db.base_adapter import AdaptadorBase
from universal_db.exceptions import BaseDeDatosNoRegistrada


class AdaptadorFalso(AdaptadorBase):
    """Adaptador en memoria, solo para pruebas."""

    def __init__(self):
        self.datos = {}
        self.contador = 0

    def buscar(self, tabla_o_coleccion, filtro):
        registros = self.datos.get(tabla_o_coleccion, [])
        return [r for r in registros if all(r.get(k) == v for k, v in filtro.items())]

    def insertar(self, tabla_o_coleccion, datos):
        self.contador += 1
        registro = {**datos, "id": self.contador}
        self.datos.setdefault(tabla_o_coleccion, []).append(registro)
        return self.contador

    def actualizar(self, tabla_o_coleccion, filtro, datos):
        coincidencias = self.buscar(tabla_o_coleccion, filtro)
        for registro in coincidencias:
            registro.update(datos)
        return len(coincidencias)

    def eliminar(self, tabla_o_coleccion, filtro):
        antes = len(self.datos.get(tabla_o_coleccion, []))
        self.datos[tabla_o_coleccion] = [
            r
            for r in self.datos.get(tabla_o_coleccion, [])
            if not all(r.get(k) == v for k, v in filtro.items())
        ]
        return antes - len(self.datos[tabla_o_coleccion])

    def probar_conexion(self):
        return True

    def cerrar(self):
        self.datos = {}


def test_registrar_y_obtener():
    gestor = GestorBases()
    gestor.registrar("prueba", AdaptadorFalso())
    assert "prueba" in gestor
    assert gestor.obtener("prueba") is not None


def test_obtener_base_no_registrada_lanza_error():
    gestor = GestorBases()
    with pytest.raises(BaseDeDatosNoRegistrada):
        gestor.obtener("no_existe")


def test_insertar_y_buscar():
    gestor = GestorBases()
    gestor.registrar("prueba", AdaptadorFalso())

    id_creado = gestor.obtener("prueba").insertar("usuarios", {"nombre": "Emily", "activo": True})
    assert id_creado == 1

    encontrados = gestor.obtener("prueba").buscar("usuarios", {"activo": True})
    assert len(encontrados) == 1
    assert encontrados[0]["nombre"] == "Emily"


def test_actualizar_y_eliminar():
    gestor = GestorBases()
    gestor.registrar("prueba", AdaptadorFalso())
    adaptador = gestor.obtener("prueba")

    adaptador.insertar("usuarios", {"nombre": "Emily", "activo": True})
    modificados = adaptador.actualizar("usuarios", {"nombre": "Emily"}, {"activo": False})
    assert modificados == 1

    eliminados = adaptador.eliminar("usuarios", {"nombre": "Emily"})
    assert eliminados == 1
    assert adaptador.buscar("usuarios", {}) == []


def test_probar_todas():
    gestor = GestorBases()
    gestor.registrar("prueba", AdaptadorFalso())
    assert gestor.probar_todas() == {"prueba": True}
