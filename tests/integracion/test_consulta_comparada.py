"""
Criterio de éxito explícito de la Fase 2 del roadmap:

    "una misma consulta produce el mismo resultado en Postgres y en Mongo"

Esta prueba carga el mismo conjunto de datos en ambos motores y
corre la misma `Consulta` (con operadores, orden, paginación y
proyección) contra los dos adaptadores, comparando los resultados
campo por campo (ignorando el id, que cada motor genera distinto).
"""

import pytest
import sqlalchemy

from universal_db.adapters.mongo_adapter import AdaptadorMongo
from universal_db.adapters.sql_adapter import AdaptadorSQL
from universal_db.consulta import Consulta

from .conftest import requiere_docker

pytestmark = [pytest.mark.integracion, requiere_docker]

DATOS = [
    {"nombre": "Ana", "edad": 30, "pais": "CO"},
    {"nombre": "Beto", "edad": 20, "pais": "MX"},
    {"nombre": "Caro", "edad": 40, "pais": "CO"},
    {"nombre": "Diego", "edad": 15, "pais": "AR"},
]


@pytest.fixture
def adaptador_sql(postgres_url):
    motor = sqlalchemy.create_engine(postgres_url)
    with motor.begin() as conexion:
        # La tabla se recrea en cada test: el contenedor de Postgres es de
        # alcance módulo y esta prueba está parametrizada, así que sin el
        # DROP la segunda parametrización fallaría con
        # "relation personas already exists" y arrastraría las filas de la
        # prueba anterior.
        conexion.execute(sqlalchemy.text("DROP TABLE IF EXISTS personas"))
        conexion.execute(
            sqlalchemy.text(
                "CREATE TABLE personas (id SERIAL PRIMARY KEY, nombre TEXT, edad INTEGER, pais TEXT)"
            )
        )
    motor.dispose()

    adaptador = AdaptadorSQL(url_conexion=postgres_url)
    for persona in DATOS:
        adaptador.insertar("personas", persona)
    yield adaptador
    adaptador.cerrar()


@pytest.fixture
def adaptador_mongo(mongo_url_y_base):
    url, base = mongo_url_y_base
    adaptador = AdaptadorMongo(url_conexion=url, nombre_base=base, tiempo_espera_ms=10000)
    # Limpia primero para que la prueba sea idempotente aunque una corrida
    # anterior se haya interrumpido antes de su teardown.
    adaptador.base["personas"].delete_many({})
    for persona in DATOS:
        adaptador.insertar("personas", persona)
    yield adaptador
    adaptador.base["personas"].delete_many({})
    adaptador.cerrar()


def _sin_id(registros: list[dict]) -> list[dict]:
    """Quita el id (cada motor genera uno distinto) para poder comparar."""
    return [{clave: valor for clave, valor in registro.items() if clave != "id"} for registro in registros]


@pytest.mark.parametrize(
    "consulta",
    [
        Consulta().mayor_que("edad", 18),
        Consulta().igual("pais", "CO"),
        Consulta().en_lista("pais", ["CO", "MX"]),
        Consulta().contiene("nombre", "a"),
        Consulta().mayor_que("edad", 10).ordenar("edad", "desc"),
        Consulta().mayor_que("edad", 10).ordenar("edad", "asc").paginar(limite=2, desde=1),
    ],
    ids=[
        "mayor_que",
        "igual",
        "en_lista",
        "contiene",
        "orden_desc",
        "orden_asc_paginado",
    ],
)
def test_misma_consulta_mismo_resultado_en_postgres_y_mongo(adaptador_sql, adaptador_mongo, consulta):
    resultado_sql = adaptador_sql.buscar("personas", consulta)
    resultado_mongo = adaptador_mongo.buscar("personas", consulta)

    # El orden importa cuando la consulta pide `ordenar_por`; si no, comparamos como conjuntos.
    if consulta.ordenar_por is not None:
        assert _sin_id(resultado_sql) == _sin_id(resultado_mongo)
    else:
        clave_orden = lambda r: r["nombre"]  # noqa: E731 - solo para ordenar la comparación, no es el resultado
        assert sorted(_sin_id(resultado_sql), key=clave_orden) == sorted(
            _sin_id(resultado_mongo), key=clave_orden
        )
