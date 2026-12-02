"""
Pruebas de integración del adaptador Mongo contra un MongoDB real y
efímero (testcontainers).
"""

import pytest

from universal_db.adapters.mongo_adapter import AdaptadorMongo
from universal_db.consulta import Consulta
from universal_db.exceptions import ErrorDeConexion

from .conftest import requiere_docker

pytestmark = [pytest.mark.integracion, requiere_docker]


@pytest.fixture
def adaptador(mongo_url_y_base):
    url, base = mongo_url_y_base
    # 10s de espera de selección de servidor: el primer arranque de un
    # contenedor Mongo puede tardar más que el valor por defecto y hacía
    # fallar la primera prueba de forma intermitente.
    adaptador = AdaptadorMongo(url_conexion=url, nombre_base=base, tiempo_espera_ms=10000)
    yield adaptador
    adaptador.base["usuarios"].delete_many({})
    adaptador.cerrar()


def test_crud_basico(adaptador):
    id_creado = adaptador.insertar("usuarios", {"nombre": "Emily", "edad": 25})
    assert id_creado is not None

    encontrados = adaptador.buscar("usuarios", {"nombre": "Emily"})
    assert len(encontrados) == 1
    assert encontrados[0]["edad"] == 25
    assert "id" in encontrados[0] and "_id" not in encontrados[0]

    modificados = adaptador.actualizar("usuarios", {"nombre": "Emily"}, {"edad": 26})
    assert modificados == 1

    eliminados = adaptador.eliminar("usuarios", {"nombre": "Emily"})
    assert eliminados == 1
    assert adaptador.buscar("usuarios", {"nombre": "Emily"}) == []


def test_operadores_orden_paginacion_y_proyeccion(adaptador):
    for nombre, edad in [("Ana", 30), ("Beto", 20), ("Caro", 40)]:
        adaptador.insertar("usuarios", {"nombre": nombre, "edad": edad})

    mayores_de_25 = adaptador.buscar("usuarios", Consulta().mayor_que("edad", 25))
    assert {u["nombre"] for u in mayores_de_25} == {"Ana", "Caro"}

    contiene = adaptador.buscar("usuarios", Consulta().contiene("nombre", "ar"))
    assert {u["nombre"] for u in contiene} == {"Caro"}

    consulta = Consulta().ordenar("edad", "desc").paginar(limite=2, desde=0).seleccionar("nombre")
    pagina = adaptador.buscar("usuarios", consulta)
    assert [u["nombre"] for u in pagina] == ["Caro", "Ana"]


def test_error_credenciales_o_host_invalido():
    with pytest.raises(ErrorDeConexion):
        AdaptadorMongo(
            url_conexion="mongodb://localhost:1/",
            nombre_base="no_existe",
            tiempo_espera_ms=1000,
        )


def test_buscar_en_coleccion_inexistente_devuelve_vacio(adaptador):
    # A diferencia de SQL, Mongo no exige que la colección exista de
    # antemano: buscar en una colección nunca usada simplemente no
    # encuentra nada, no es un error. Se documenta este comportamiento
    # con una prueba explícita en vez de dejarlo implícito.
    assert adaptador.buscar("coleccion_que_nunca_se_uso", {}) == []
