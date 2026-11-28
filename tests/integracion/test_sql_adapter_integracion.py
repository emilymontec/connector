"""
Pruebas de integración del adaptador SQL contra un Postgres real y
efímero (testcontainers). Cubren buscar/insertar/actualizar/eliminar,
el contrato de Consulta (operadores, orden, paginación, proyección) y
los casos de error pedidos en la Fase 1: base caída, credenciales
incorrectas y tabla inexistente.
"""

import pytest
import sqlalchemy

from universal_db.adapters.sql_adapter import AdaptadorSQL
from universal_db.consulta import Consulta
from universal_db.exceptions import ErrorDeConexion

from .conftest import requiere_docker

pytestmark = [pytest.mark.integracion, requiere_docker]


@pytest.fixture(scope="module")
def tabla_usuarios_creada(postgres_url):
    """Crea la tabla antes de que el adaptador intente reflejarla (autoload_with)."""
    motor = sqlalchemy.create_engine(postgres_url)
    with motor.begin() as conexion:
        conexion.execute(
            sqlalchemy.text(
                """
                CREATE TABLE usuarios (
                    id SERIAL PRIMARY KEY,
                    nombre TEXT NOT NULL,
                    edad INTEGER,
                    activo BOOLEAN DEFAULT true
                )
                """
            )
        )
    motor.dispose()
    return postgres_url


@pytest.fixture
def adaptador(tabla_usuarios_creada):
    adaptador = AdaptadorSQL(url_conexion=tabla_usuarios_creada)
    yield adaptador
    # Limpiamos la tabla entre pruebas para que no se contaminen entre sí.
    with adaptador.motor.begin() as conexion:
        conexion.execute(sqlalchemy.text("DELETE FROM usuarios"))
    adaptador.cerrar()


def test_crud_basico(adaptador):
    id_creado = adaptador.insertar("usuarios", {"nombre": "Emily", "edad": 25})
    assert id_creado is not None

    encontrados = adaptador.buscar("usuarios", {"nombre": "Emily"})
    assert len(encontrados) == 1
    assert encontrados[0]["edad"] == 25

    modificados = adaptador.actualizar("usuarios", {"nombre": "Emily"}, {"edad": 26})
    assert modificados == 1
    assert adaptador.buscar("usuarios", {"nombre": "Emily"})[0]["edad"] == 26

    eliminados = adaptador.eliminar("usuarios", {"nombre": "Emily"})
    assert eliminados == 1
    assert adaptador.buscar("usuarios", {"nombre": "Emily"}) == []


def test_operadores_de_consulta(adaptador):
    adaptador.insertar("usuarios", {"nombre": "Ana", "edad": 30})
    adaptador.insertar("usuarios", {"nombre": "Beto", "edad": 20})
    adaptador.insertar("usuarios", {"nombre": "Caro", "edad": 40})

    mayores_de_25 = adaptador.buscar("usuarios", Consulta().mayor_que("edad", 25))
    assert {u["nombre"] for u in mayores_de_25} == {"Ana", "Caro"}

    en_lista = adaptador.buscar("usuarios", Consulta().en_lista("nombre", ["Ana", "Beto"]))
    assert {u["nombre"] for u in en_lista} == {"Ana", "Beto"}

    contiene = adaptador.buscar("usuarios", Consulta().contiene("nombre", "ar"))
    assert {u["nombre"] for u in contiene} == {"Caro"}


def test_orden_paginacion_y_proyeccion(adaptador):
    for nombre, edad in [("Ana", 30), ("Beto", 20), ("Caro", 40)]:
        adaptador.insertar("usuarios", {"nombre": nombre, "edad": edad})

    consulta = Consulta().ordenar("edad", "desc").paginar(limite=2, desde=0).seleccionar("nombre")
    pagina = adaptador.buscar("usuarios", consulta)
    assert [u["nombre"] for u in pagina] == ["Caro", "Ana"]
    assert all(set(u.keys()) == {"nombre"} for u in pagina)


def test_error_credenciales_incorrectas(postgres_url):
    url = sqlalchemy.engine.make_url(postgres_url).set(
        username="usuario_falso", password="clave_falsa"
    )
    with pytest.raises(ErrorDeConexion):
        AdaptadorSQL(url_conexion=url)


def test_error_base_caida():
    with pytest.raises(ErrorDeConexion):
        AdaptadorSQL(url_conexion="postgresql+psycopg2://usuario:clave@localhost:1/no_existe")


def test_error_tabla_inexistente(adaptador):
    with pytest.raises(sqlalchemy.exc.NoSuchTableError):
        adaptador.buscar("tabla_que_no_existe", {})
