"""
Pruebas de la Fase 3 (paginación y rendimiento) sin necesidad de Docker.

Usan **SQLite real** (no un adaptador falso) a través de `AdaptadorSQL`,
así que prueban de verdad el tope por defecto de `buscar()`, la
paginación por cursor (keyset) y el generador `iterar()`, como pide el
criterio de éxito: "consultar 1 millón de registros no consume más
memoria de la que consume consultar 100".
"""

import pytest
import sqlalchemy

from universal_db.adapters.sql_adapter import AdaptadorSQL
from universal_db.consulta import Consulta, siguiente_cursor
from universal_db.exceptions import ErrorDeConsulta


@pytest.fixture
def adaptador(tmp_path):
    url = f"sqlite:///{tmp_path / 'paginacion.db'}"
    motor = sqlalchemy.create_engine(url)
    with motor.begin() as conexion:
        conexion.execute(
            sqlalchemy.text(
                "CREATE TABLE personas (" "id INTEGER PRIMARY KEY AUTOINCREMENT, nombre TEXT, edad INTEGER)"
            )
        )
    motor.dispose()

    adaptador = AdaptadorSQL(url_conexion=url)
    yield adaptador
    adaptador.cerrar()


def _sembrar(adaptador, cantidad):
    # Inserción en lote dentro de una sola transacción: sembrar cientos de
    # filas con un commit por fila hace la prueba lenta sin aportar nada
    # (aquí lo que se prueba es la lectura, no el insertar).
    with adaptador.motor.begin() as conexion:
        conexion.execute(
            sqlalchemy.text("INSERT INTO personas (nombre, edad) VALUES (:nombre, :edad)"),
            [{"nombre": f"p{numero}", "edad": numero} for numero in range(cantidad)],
        )


# --- Consulta: nuevos builders y clave de caché -----------------------------


def test_todos_anula_el_limite_por_defecto():
    consulta = Consulta()
    assert consulta.sin_limite is False
    assert consulta.todos() is consulta
    assert consulta.sin_limite is True


def test_desde_cursor_guarda_el_valor():
    consulta = Consulta()
    assert consulta.desde_cursor(42) is consulta
    assert consulta.cursor == 42


def test_siguiente_cursor_devuelve_el_ultimo_valor():
    consulta = Consulta().ordenar("id", "asc")
    assert siguiente_cursor(consulta, [{"id": 1}, {"id": 7}]) == 7
    assert siguiente_cursor(consulta, []) is None
    assert siguiente_cursor(Consulta(), [{"id": 1}]) is None


def test_clave_estable_ignora_el_orden_de_las_condiciones():
    uno = Consulta().igual("pais", "CO").mayor_que("edad", 18)
    otro = Consulta().mayor_que("edad", 18).igual("pais", "CO")
    assert uno.clave_estable() == otro.clave_estable()
    assert uno.clave_estable() != Consulta().igual("pais", "MX").clave_estable()


def test_con_todos_no_muta_la_consulta_original(adaptador):
    original = Consulta().igual("edad", 1)
    copia = adaptador._con_todos(original)
    assert copia.sin_limite is True
    assert original.sin_limite is False


# --- buscar(): tope por defecto ---------------------------------------------


def test_buscar_aplica_limite_por_defecto(adaptador):
    _sembrar(adaptador, 150)
    assert len(adaptador.buscar("personas")) == 100


def test_buscar_con_todos_devuelve_todo(adaptador):
    _sembrar(adaptador, 150)
    assert len(adaptador.buscar("personas", Consulta().todos())) == 150


def test_buscar_con_limite_explicito(adaptador):
    _sembrar(adaptador, 50)
    assert len(adaptador.buscar("personas", Consulta().paginar(limite=10))) == 10


def test_filtro_dict_sigue_funcionando(adaptador):
    _sembrar(adaptador, 5)
    encontrados = adaptador.buscar("personas", {"edad": 3})
    assert [p["nombre"] for p in encontrados] == ["p3"]


# --- Paginación por cursor --------------------------------------------------


def test_cursor_recorre_todo_sin_solaparse(adaptador):
    _sembrar(adaptador, 25)

    vistos = []
    cursor = None
    while True:
        consulta = Consulta().ordenar("id", "asc").paginar(limite=10).desde_cursor(cursor)
        pagina = adaptador.buscar("personas", consulta)
        if not pagina:
            break
        vistos.extend(p["id"] for p in pagina)
        if len(pagina) < 10:
            break
        cursor = siguiente_cursor(consulta, pagina)

    assert vistos == list(range(1, 26))


def test_cursor_con_orden_descendente(adaptador):
    _sembrar(adaptador, 15)
    primera = adaptador.buscar("personas", Consulta().ordenar("id", "desc").paginar(limite=5))
    cursor = siguiente_cursor(Consulta().ordenar("id", "desc"), primera)
    segunda = adaptador.buscar(
        "personas", Consulta().ordenar("id", "desc").paginar(limite=5).desde_cursor(cursor)
    )
    assert [p["id"] for p in primera] == [15, 14, 13, 12, 11]
    assert [p["id"] for p in segunda] == [10, 9, 8, 7, 6]


def test_cursor_sin_orden_lanza_error(adaptador):
    with pytest.raises(ErrorDeConsulta):
        adaptador.buscar("personas", Consulta().desde_cursor(5).paginar(limite=10))


def test_cursor_con_desde_lanza_error(adaptador):
    with pytest.raises(ErrorDeConsulta):
        adaptador.buscar(
            "personas", Consulta().ordenar("id", "asc").paginar(limite=10, desde=3).desde_cursor(5)
        )


# --- iterar(): recorrido por lotes ------------------------------------------


def test_iterar_recorre_todo_por_lotes(adaptador):
    _sembrar(adaptador, 250)
    ids = [p["id"] for p in adaptador.iterar("personas", tamano_lote=100)]
    assert ids == list(range(1, 251))


def test_iterar_respeta_el_filtro(adaptador):
    _sembrar(adaptador, 30)
    generador = adaptador.iterar("personas", Consulta().mayor_que("edad", 26), tamano_lote=5)
    assert [p["edad"] for p in generador] == [27, 28, 29]


def test_iterar_es_un_generador_perezoso(adaptador):
    _sembrar(adaptador, 10)
    generador = adaptador.iterar("personas", tamano_lote=2)
    # Antes de consumirlo no se ha traído nada (no es una lista).
    assert not isinstance(generador, list)
    assert next(generador)["id"] == 1
