"""
Pruebas de la Fase 5 (operadores de escritura y consistencia) contra
**SQLite real** (igual que `test_paginacion.py`), no mocks: lo que
importa aquí es demostrar el criterio de éxito del roadmap — "un fallo
a mitad de un lote no deja datos a medio escribir dentro de un mismo
motor" — con una transacción real de SQLAlchemy, no con un doble
simulado que finja que hace rollback.
"""

import pytest
import sqlalchemy

from universal_db.adapters.sql_adapter import AdaptadorSQL
from universal_db.consulta import Consulta
from universal_db.exceptions import ErrorDeConsulta, ErrorDeTransaccionNoSoportada


@pytest.fixture
def adaptador(tmp_path):
    url = f"sqlite:///{tmp_path / 'lotes.db'}"
    motor = sqlalchemy.create_engine(url)
    with motor.begin() as conexion:
        conexion.execute(
            sqlalchemy.text(
                "CREATE TABLE cuentas ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "titular TEXT NOT NULL, "
                "saldo INTEGER NOT NULL)"
            )
        )
    motor.dispose()

    adaptador = AdaptadorSQL(url_conexion=url)
    yield adaptador
    adaptador.cerrar()


# --- insertar_muchos ---------------------------------------------------------


def test_insertar_muchos_inserta_todo_el_lote(adaptador):
    ids = adaptador.insertar_muchos(
        "cuentas",
        [
            {"titular": "Ana", "saldo": 100},
            {"titular": "Beto", "saldo": 200},
            {"titular": "Caro", "saldo": 300},
        ],
    )
    assert len(ids) == 3
    assert len(adaptador.buscar("cuentas", Consulta().todos())) == 3


def test_insertar_muchos_con_fallo_a_mitad_no_deja_nada_insertado(adaptador):
    # El tercer registro viola NOT NULL en "titular": la base lo rechaza.
    with pytest.raises(sqlalchemy.exc.IntegrityError):
        adaptador.insertar_muchos(
            "cuentas",
            [
                {"titular": "Ana", "saldo": 100},
                {"titular": "Beto", "saldo": 200},
                {"titular": None, "saldo": 300},  # <- rompe NOT NULL
                {"titular": "Dana", "saldo": 400},
            ],
        )
    # Ni Ana ni Beto (insertados ANTES del fallo) quedaron confirmados:
    # toda la transacción se deshizo, no solo el registro que falló.
    assert adaptador.buscar("cuentas", Consulta().todos()) == []


def test_insertar_muchos_abre_una_sola_transaccion(adaptador, monkeypatch):
    llamadas = {"n": 0}
    begin_original = adaptador.motor.begin

    def begin_contado():
        llamadas["n"] += 1
        return begin_original()

    monkeypatch.setattr(adaptador.motor, "begin", begin_contado)
    adaptador.insertar_muchos("cuentas", [{"titular": f"p{i}", "saldo": i} for i in range(5)])
    assert llamadas["n"] == 1  # no 5


# --- actualizar_muchos --------------------------------------------------------


def test_actualizar_muchos_aplica_todo_el_lote(adaptador):
    ids = adaptador.insertar_muchos(
        "cuentas", [{"titular": "Ana", "saldo": 100}, {"titular": "Beto", "saldo": 200}]
    )
    total = adaptador.actualizar_muchos(
        "cuentas",
        [
            ({"id": ids[0]}, {"saldo": 150}),
            ({"id": ids[1]}, {"saldo": 250}),
        ],
    )
    assert total == 2
    assert adaptador.buscar("cuentas", {"id": ids[0]})[0]["saldo"] == 150
    assert adaptador.buscar("cuentas", {"id": ids[1]})[0]["saldo"] == 250


def test_actualizar_muchos_con_fallo_a_mitad_no_deja_nada_aplicado(adaptador):
    ids = adaptador.insertar_muchos(
        "cuentas", [{"titular": "Ana", "saldo": 100}, {"titular": "Beto", "saldo": 200}]
    )
    with pytest.raises(sqlalchemy.exc.IntegrityError):
        adaptador.actualizar_muchos(
            "cuentas",
            [
                ({"id": ids[0]}, {"saldo": 999}),
                ({"id": ids[1]}, {"titular": None}),  # <- rompe NOT NULL
            ],
        )
    # El saldo de Ana (actualizado ANTES del fallo) sigue en el valor original.
    assert adaptador.buscar("cuentas", {"id": ids[0]})[0]["saldo"] == 100


# --- upsert --------------------------------------------------------------


def test_upsert_inserta_cuando_no_existe(adaptador):
    resultado = adaptador.upsert("cuentas", {"titular": "Ana"}, {"saldo": 100})
    assert resultado.operacion == "insertar"
    encontrada = adaptador.buscar("cuentas", {"titular": "Ana"})
    assert len(encontrada) == 1 and encontrada[0]["saldo"] == 100


def test_upsert_actualiza_cuando_ya_existe(adaptador):
    adaptador.insertar("cuentas", {"titular": "Ana", "saldo": 100})
    resultado = adaptador.upsert("cuentas", {"titular": "Ana"}, {"saldo": 500})
    assert resultado.operacion == "actualizar" and resultado.modificados == 1
    assert adaptador.buscar("cuentas", {"titular": "Ana"})[0]["saldo"] == 500


def test_upsert_rechaza_operadores_distintos_de_igual(adaptador):
    with pytest.raises(ErrorDeConsulta):
        adaptador.upsert("cuentas", Consulta().mayor_que("saldo", 0), {"saldo": 1})


# --- transaccion() real -------------------------------------------------------


def test_transaccion_confirma_junto_si_todo_sale_bien(adaptador):
    with adaptador.transaccion() as tx:
        id_origen = tx.insertar("cuentas", {"titular": "Origen", "saldo": 1000})
        id_destino = tx.insertar("cuentas", {"titular": "Destino", "saldo": 0})
        tx.actualizar("cuentas", {"id": id_origen}, {"saldo": 700})
        tx.actualizar("cuentas", {"id": id_destino}, {"saldo": 300})

    assert adaptador.buscar("cuentas", {"id": id_origen})[0]["saldo"] == 700
    assert adaptador.buscar("cuentas", {"id": id_destino})[0]["saldo"] == 300


def test_transaccion_deshace_todo_si_algo_falla_a_mitad(adaptador):
    id_origen = adaptador.insertar("cuentas", {"titular": "Origen", "saldo": 1000})

    with pytest.raises(sqlalchemy.exc.IntegrityError):
        with adaptador.transaccion() as tx:
            tx.actualizar("cuentas", {"id": id_origen}, {"saldo": 700})  # esta SÍ se aplicaría...
            tx.insertar("cuentas", {"titular": None, "saldo": 300})  # ...pero esta rompe NOT NULL

    # ...si no fuera porque toda la transacción se deshizo: el saldo original sigue intacto.
    assert adaptador.buscar("cuentas", {"id": id_origen})[0]["saldo"] == 1000


def test_transaccion_no_soportada_por_defecto_en_otros_adaptadores():
    # AdaptadorBase (y cualquier adaptador que no la sobreescriba) la rechaza.
    from universal_db.base_adapter import AdaptadorBase
    from universal_db.consulta import Operador

    class AdaptadorSinTransaccion(AdaptadorBase):
        OPERADORES_SOPORTADOS = frozenset(Operador)

        def buscar(self, t, filtro=None):
            return []

        def insertar(self, t, d):
            return None

        def actualizar(self, t, f, d):
            return 0

        def eliminar(self, t, f):
            return 0

        def probar_conexion(self):
            return True

        def cerrar(self):
            pass

    with pytest.raises(ErrorDeTransaccionNoSoportada):
        with AdaptadorSinTransaccion().transaccion():
            pass
