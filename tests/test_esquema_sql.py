"""
Pruebas de `comparar_esquema_sql`, `metadata_desde_esquemas` y
`generar_modelo_desde_tabla` contra **SQLite real** (igual que
`test_paginacion.py`): lo que importa aquí es que la reflexión de la
tabla real (vía SQLAlchemy) se compare/genere correctamente, no una
versión simulada de cómo se comporta SQLAlchemy.
"""

import datetime

import pytest
import sqlalchemy
from pydantic import BaseModel

from universal_db.adapters.sql_adapter import AdaptadorSQL
from universal_db.esquema import comparar_esquema_sql, generar_modelo_desde_tabla, metadata_desde_esquemas


@pytest.fixture
def adaptador(tmp_path):
    url = f"sqlite:///{tmp_path / 'esquema.db'}"
    motor = sqlalchemy.create_engine(url)
    with motor.begin() as conexion:
        conexion.execute(
            sqlalchemy.text(
                "CREATE TABLE pedidos ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "cliente TEXT NOT NULL, "
                "total REAL NOT NULL, "
                "creado_en TIMESTAMP)"
            )
        )
    motor.dispose()

    adaptador = AdaptadorSQL(url_conexion=url)
    yield adaptador
    adaptador.cerrar()


class PedidoCompleto(BaseModel):
    id: int
    cliente: str
    total: float
    creado_en: datetime.datetime | None = None


class PedidoDesfasado(BaseModel):
    id: int
    cliente: str
    total: str  # <- debería ser float, no str
    estado: str  # <- no existe en la tabla real
    # falta "creado_en"


def test_comparar_esquema_sql_cuando_coincide(adaptador):
    reporte = comparar_esquema_sql(adaptador, "pedidos", PedidoCompleto)
    assert reporte.coincide, reporte


def test_comparar_esquema_sql_detecta_diferencias(adaptador):
    reporte = comparar_esquema_sql(adaptador, "pedidos", PedidoDesfasado)
    assert not reporte.coincide
    assert reporte.columnas_faltantes_en_la_base == ["estado"]
    assert reporte.columnas_de_mas_en_la_base == ["creado_en"]
    assert any("total" in t for t in reporte.tipos_distintos)


def test_metadata_desde_esquemas_genera_columnas_correctas():
    metadata = metadata_desde_esquemas({"pedidos": PedidoCompleto})
    tabla = metadata.tables["pedidos"]
    nombres = {columna.name for columna in tabla.columns}
    assert nombres == {"id", "cliente", "total", "creado_en"}


def test_generar_modelo_desde_tabla_produce_codigo_python_valido(adaptador):
    codigo = generar_modelo_desde_tabla(adaptador, "pedidos", nombre_clase="PedidoGenerado")
    assert "class PedidoGenerado(BaseModel):" in codigo
    assert "cliente: str" in codigo
    assert "total: float" in codigo

    # El código generado debe ser Python válido y ejecutable de verdad.
    espacio_nombres = {}
    exec(codigo, espacio_nombres)  # noqa: S102 - es justamente lo que este comando produce para usar
    PedidoGenerado = espacio_nombres["PedidoGenerado"]
    instancia = PedidoGenerado(id=1, cliente="Ana", total=100.0, creado_en=None)
    assert instancia.cliente == "Ana"
