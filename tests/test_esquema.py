"""
Pruebas de `AdaptadorConEsquema` (Fase 6): validación de datos contra
un modelo de Pydantic ANTES de insertar/actualizar, con un adaptador en
memoria (no hace falta una base real para esto — la validación ocurre
antes de que el adaptador real vea el dato).
"""

import pytest
from pydantic import BaseModel

from universal_db.base_adapter import AdaptadorBase, ResultadoUpsert
from universal_db.consulta import Operador
from universal_db.esquema import AdaptadorConEsquema
from universal_db.exceptions import ErrorDeValidacion


class Pedido(BaseModel):
    cliente: str
    total: float
    estado: str = "pendiente"


class AdaptadorMemoria(AdaptadorBase):
    OPERADORES_SOPORTADOS = frozenset(Operador)

    def __init__(self):
        self.escrituras = []
        self._id = 0

    def buscar(self, t, filtro=None):
        return []

    def insertar(self, t, datos):
        self._id += 1
        self.escrituras.append(dict(datos))
        return self._id

    def actualizar(self, t, f, datos):
        self.escrituras.append(dict(datos))
        return 1

    def eliminar(self, t, f):
        return 0

    def insertar_muchos(self, t, lista_de_datos):
        return [self.insertar(t, d) for d in lista_de_datos]

    def actualizar_muchos(self, t, actualizaciones):
        return sum(self.actualizar(t, f, d) for f, d in actualizaciones)

    def upsert(self, t, f, d):
        self.escrituras.append(dict(d))
        return ResultadoUpsert(operacion="insertar", id=1)

    def probar_conexion(self):
        return True

    def cerrar(self):
        pass


@pytest.fixture
def envuelto():
    return AdaptadorConEsquema(AdaptadorMemoria(), {"pedidos": Pedido})


# --- insertar: exige el modelo completo --------------------------------------


def test_insertar_valido_pasa(envuelto):
    id_creado = envuelto.insertar("pedidos", {"cliente": "Ana", "total": 100.0})
    assert id_creado == 1


def test_insertar_con_tipo_incorrecto_se_rechaza(envuelto):
    with pytest.raises(ErrorDeValidacion) as excepcion:
        envuelto.insertar("pedidos", {"cliente": "Ana", "total": "no es un número"})
    assert "pedidos.total" in str(excepcion.value)


def test_insertar_con_campo_requerido_faltante_se_rechaza(envuelto):
    with pytest.raises(ErrorDeValidacion) as excepcion:
        envuelto.insertar("pedidos", {"total": 100.0})
    assert "cliente" in str(excepcion.value)


def test_insertar_usa_el_valor_por_defecto_del_modelo(envuelto):
    # "estado" tiene default="pendiente" en el modelo: no es obligatorio.
    envuelto.insertar("pedidos", {"cliente": "Ana", "total": 100.0})


# --- actualizar: solo valida los campos presentes ----------------------------


def test_actualizar_parcial_no_exige_el_modelo_completo(envuelto):
    modificados = envuelto.actualizar("pedidos", {"id": 1}, {"estado": "pagado"})
    assert modificados == 1


def test_actualizar_parcial_rechaza_tipo_incorrecto_en_campo_presente(envuelto):
    with pytest.raises(ErrorDeValidacion) as excepcion:
        envuelto.actualizar("pedidos", {"id": 1}, {"total": "no es un número"})
    assert "pedidos.total" in str(excepcion.value)


def test_actualizar_con_campo_no_declarado_en_el_modelo_pasa_sin_validar(envuelto):
    # El esquema no es una lista blanca estricta de campos permitidos.
    modificados = envuelto.actualizar("pedidos", {"id": 1}, {"campo_libre": "lo que sea"})
    assert modificados == 1


# --- insertar_muchos / actualizar_muchos: reportan el índice -----------------


def test_insertar_muchos_valida_cada_elemento(envuelto):
    ids = envuelto.insertar_muchos(
        "pedidos", [{"cliente": "Ana", "total": 1.0}, {"cliente": "Beto", "total": 2.0}]
    )
    assert len(ids) == 2


def test_insertar_muchos_reporta_el_indice_del_elemento_invalido(envuelto):
    with pytest.raises(ErrorDeValidacion) as excepcion:
        envuelto.insertar_muchos(
            "pedidos", [{"cliente": "Ana", "total": 1.0}, {"cliente": "Beto", "total": "mal"}]
        )
    assert "[1]" in str(excepcion.value)


def test_actualizar_muchos_valida_cada_par(envuelto):
    with pytest.raises(ErrorDeValidacion) as excepcion:
        envuelto.actualizar_muchos(
            "pedidos", [({"id": 1}, {"estado": "pagado"}), ({"id": 2}, {"total": "mal"})]
        )
    assert "[1]" in str(excepcion.value)


# --- upsert: usa el nivel "parcial" -------------------------------------------


def test_upsert_valida_de_forma_parcial(envuelto):
    resultado = envuelto.upsert("pedidos", {"cliente": "Ana"}, {"estado": "pagado"})
    assert resultado.operacion == "insertar"


def test_upsert_rechaza_tipo_incorrecto(envuelto):
    with pytest.raises(ErrorDeValidacion):
        envuelto.upsert("pedidos", {"cliente": "Ana"}, {"total": "mal"})


# --- tabla sin esquema registrado: pasa todo sin validar ---------------------


def test_tabla_sin_esquema_registrado_no_valida_nada(envuelto):
    envuelto.insertar("otra_tabla", {"cualquier_cosa": 123, "sin_forma_definida": True})


# --- hereda capacidades del adaptador envuelto -------------------------------


def test_hereda_las_capacidades_del_adaptador_envuelto():
    real = AdaptadorMemoria()
    envuelto = AdaptadorConEsquema(real, {})
    assert envuelto.OPERADORES_SOPORTADOS == real.OPERADORES_SOPORTADOS
    assert envuelto.SOPORTA_TRANSACCION == real.SOPORTA_TRANSACCION
    assert envuelto.adaptador is real
