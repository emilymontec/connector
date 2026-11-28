"""
Pruebas de integración del adaptador Redis contra un Redis real y
efímero (testcontainers).
"""

import pytest

from universal_db.adapters.redis_adapter import AdaptadorRedis
from universal_db.consulta import Consulta
from universal_db.exceptions import ErrorDeConexion, OperadorNoSoportado

from .conftest import requiere_docker

pytestmark = [pytest.mark.integracion, requiere_docker]


@pytest.fixture
def adaptador(redis_url):
    adaptador = AdaptadorRedis(url_conexion=redis_url, prefijo_global="pruebas:")
    yield adaptador
    for clave in adaptador.cliente.scan_iter("pruebas:*"):
        adaptador.cliente.delete(clave)
    adaptador.cerrar()


def test_crud_basico(adaptador):
    id_creado = adaptador.insertar("usuarios", {"nombre": "Emily", "edad": 25})
    assert id_creado

    encontrados = adaptador.buscar("usuarios", {"nombre": "Emily"})
    assert len(encontrados) == 1

    modificados = adaptador.actualizar("usuarios", {"nombre": "Emily"}, {"edad": 26})
    assert modificados == 1
    assert adaptador.buscar("usuarios", {"nombre": "Emily"})[0]["edad"] == 26

    eliminados = adaptador.eliminar("usuarios", {"nombre": "Emily"})
    assert eliminados == 1
    assert adaptador.buscar("usuarios", {"nombre": "Emily"}) == []


def test_operadores_orden_y_paginacion(adaptador):
    for nombre, edad in [("Ana", 30), ("Beto", 20), ("Caro", 40)]:
        adaptador.insertar("usuarios", {"nombre": nombre, "edad": edad})

    mayores_de_25 = adaptador.buscar("usuarios", Consulta().mayor_que("edad", 25))
    assert {u["nombre"] for u in mayores_de_25} == {"Ana", "Caro"}

    consulta = Consulta().ordenar("edad", "desc").paginar(limite=2, desde=0)
    pagina = adaptador.buscar("usuarios", consulta)
    assert [u["nombre"] for u in pagina] == ["Caro", "Ana"]


def test_contiene_no_soportado(adaptador):
    adaptador.insertar("usuarios", {"nombre": "Emily"})
    with pytest.raises(OperadorNoSoportado):
        adaptador.buscar("usuarios", Consulta().contiene("nombre", "em"))


def test_error_host_invalido():
    with pytest.raises(ErrorDeConexion):
        AdaptadorRedis(url_conexion="redis://localhost:1/0")
