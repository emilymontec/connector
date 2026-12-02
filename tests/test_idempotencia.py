"""Pruebas de `AdaptadorConIdempotencia` (Fase 5)."""

from universal_db.base_adapter import AdaptadorBase, ResultadoUpsert
from universal_db.consulta import Operador
from universal_db.idempotencia import AdaptadorConIdempotencia


class AdaptadorMemoria(AdaptadorBase):
    OPERADORES_SOPORTADOS = frozenset(Operador)

    def __init__(self):
        self.llamadas_insertar = 0
        self.llamadas_insertar_muchos = 0
        self.llamadas_upsert = 0
        self._id = 0

    def buscar(self, t, filtro=None):
        return []

    def insertar(self, t, datos):
        self.llamadas_insertar += 1
        self._id += 1
        return self._id

    def actualizar(self, t, f, d):
        return 1

    def eliminar(self, t, f):
        return 0

    def insertar_muchos(self, t, lista_de_datos):
        self.llamadas_insertar_muchos += 1
        return [self.insertar(t, d) for d in lista_de_datos]

    def upsert(self, t, f, d):
        self.llamadas_upsert += 1
        return ResultadoUpsert(operacion="insertar", id=99)

    def probar_conexion(self):
        return True

    def cerrar(self):
        pass


class AlmacenMemoria:
    def __init__(self):
        self.datos = {}

    def obtener(self, clave):
        return self.datos.get(clave)

    def guardar(self, clave, valor):
        self.datos[clave] = valor


def _envuelto():
    real = AdaptadorMemoria()
    envuelto = AdaptadorConIdempotencia(real, AlmacenMemoria())
    return real, envuelto


def test_sin_clave_idempotencia_ejecuta_siempre():
    real, envuelto = _envuelto()
    id1 = envuelto.insertar("pedidos", {"total": 1})
    id2 = envuelto.insertar("pedidos", {"total": 1})
    assert id1 != id2
    assert real.llamadas_insertar == 2


def test_misma_clave_idempotencia_no_duplica():
    real, envuelto = _envuelto()
    id1 = envuelto.insertar("pedidos", {"total": 1}, clave_idempotencia="pedido-1")
    id2 = envuelto.insertar("pedidos", {"total": 1}, clave_idempotencia="pedido-1")
    assert id1 == id2
    assert real.llamadas_insertar == 1  # la segunda llamada NI SIQUIERA tocó el adaptador real


def test_clave_idempotencia_distinta_si_ejecuta():
    real, envuelto = _envuelto()
    envuelto.insertar("pedidos", {"total": 1}, clave_idempotencia="a")
    envuelto.insertar("pedidos", {"total": 1}, clave_idempotencia="b")
    assert real.llamadas_insertar == 2


def test_funciona_para_insertar_muchos():
    real, envuelto = _envuelto()
    r1 = envuelto.insertar_muchos("pedidos", [{"n": 1}, {"n": 2}], clave_idempotencia="lote-1")
    r2 = envuelto.insertar_muchos("pedidos", [{"n": 1}, {"n": 2}], clave_idempotencia="lote-1")
    assert r1 == r2
    assert real.llamadas_insertar_muchos == 1


def test_funciona_para_upsert():
    real, envuelto = _envuelto()
    r1 = envuelto.upsert("pedidos", {"codigo": "x"}, {"n": 1}, clave_idempotencia="up-1")
    r2 = envuelto.upsert("pedidos", {"codigo": "x"}, {"n": 1}, clave_idempotencia="up-1")
    assert r1 == r2
    assert real.llamadas_upsert == 1


def test_hereda_las_capacidades_del_adaptador_envuelto():
    real, envuelto = _envuelto()
    assert envuelto.OPERADORES_SOPORTADOS == real.OPERADORES_SOPORTADOS
    assert envuelto.SOPORTA_TRANSACCION == real.SOPORTA_TRANSACCION
    assert envuelto.adaptador is real
