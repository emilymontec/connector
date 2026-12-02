"""
Pruebas de la validación de identificadores (tabla/columna) del
adaptador SQL (Fase 4). Usan **SQLite real** (igual que
`test_paginacion.py`), no mocks: lo que se prueba es que un nombre de
tabla o columna con forma de intento de inyección se rechaza ANTES de
llegar a SQLAlchemy, con un mensaje claro, en vez de dejarlo pasar o
fallar con un error oscuro del driver.
"""

import pytest
import sqlalchemy

from universal_db.adapters.sql_adapter import AdaptadorSQL
from universal_db.consulta import Consulta
from universal_db.exceptions import ErrorDeSeguridad


@pytest.fixture
def adaptador(tmp_path):
    url = f"sqlite:///{tmp_path / 'seguridad.db'}"
    motor = sqlalchemy.create_engine(url)
    with motor.begin() as conexion:
        conexion.execute(
            sqlalchemy.text("CREATE TABLE personas (id INTEGER PRIMARY KEY AUTOINCREMENT, nombre TEXT)")
        )
    motor.dispose()

    adaptador = AdaptadorSQL(url_conexion=url)
    yield adaptador
    adaptador.cerrar()


NOMBRES_MALICIOSOS = [
    "personas; DROP TABLE personas; --",
    "personas WHERE 1=1",
    "personas' OR '1'='1",
    "personas--",
    "personas/*comentario*/",
    "1personas",  # empieza por dígito
    "perso nas",  # espacio
]


@pytest.mark.parametrize("nombre_tabla", NOMBRES_MALICIOSOS)
def test_tabla_con_formato_invalido_se_rechaza(adaptador, nombre_tabla):
    with pytest.raises(ErrorDeSeguridad):
        adaptador.buscar(nombre_tabla, {})


@pytest.mark.parametrize("nombre_columna", NOMBRES_MALICIOSOS)
def test_columna_en_filtro_con_formato_invalido_se_rechaza(adaptador, nombre_columna):
    with pytest.raises(ErrorDeSeguridad):
        adaptador.buscar("personas", {nombre_columna: "valor"})


def test_columna_en_datos_de_insertar_con_formato_invalido_se_rechaza(adaptador):
    with pytest.raises(ErrorDeSeguridad):
        adaptador.insertar("personas", {"nombre; DROP TABLE personas; --": "x"})


def test_columna_en_ordenar_por_con_formato_invalido_se_rechaza(adaptador):
    with pytest.raises(ErrorDeSeguridad):
        adaptador.buscar("personas", Consulta().ordenar("nombre; DROP TABLE personas"))


def test_columna_en_proyeccion_con_formato_invalido_se_rechaza(adaptador):
    with pytest.raises(ErrorDeSeguridad):
        adaptador.buscar("personas", Consulta().seleccionar("nombre; DROP TABLE personas"))


def test_nombres_validos_siguen_funcionando(adaptador):
    adaptador.insertar("personas", {"nombre": "Ana"})
    encontrados = adaptador.buscar("personas", {"nombre": "Ana"})
    assert len(encontrados) == 1


def test_tabla_inexistente_pero_bien_formada_da_otro_error(adaptador):
    # Un nombre con formato válido que no existe es un problema distinto
    # (tabla inexistente), no de seguridad: no debe confundirse con
    # ErrorDeSeguridad.
    with pytest.raises(sqlalchemy.exc.NoSuchTableError):
        adaptador.buscar("tabla_que_no_existe", {})
