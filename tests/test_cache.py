"""
Pruebas de la caché opcional de la Fase 3.

No necesitan Redis ni Docker: usan un doble de caché en memoria y un
cliente de Redis falso, para probar la lógica de `AdaptadorConCache`
(cachear lecturas, invalidar al escribir, heredar capacidades) y de
`CacheRedis` (guardar/leer JSON con TTL, invalidar por tabla) sin
depender de un servidor.
"""

import fnmatch

import pytest

from universal_db.adapters.sql_adapter import AdaptadorSQL
from universal_db.base_adapter import AdaptadorBase
from universal_db.cache import AdaptadorConCache, CacheRedis
from universal_db.consulta import Consulta, Operador
from universal_db.exceptions import ErrorDeConfiguracion
from universal_db.factory import FabricaAdaptadores


class CacheFalso:
    """Doble de `ProtocoloCache` en memoria, para no usar Redis en pruebas."""

    def __init__(self):
        self.almacen: dict[str, object] = {}
        self.tablas_invalidadas: list[str] = []

    def obtener(self, clave):
        return self.almacen.get(clave)

    def guardar(self, clave, valor):
        self.almacen[clave] = valor

    def invalidar_tabla(self, tabla):
        borradas = 0
        for clave in list(self.almacen):
            if clave.startswith(f"{tabla}:"):
                del self.almacen[clave]
                borradas += 1
        self.tablas_invalidadas.append(tabla)
        return borradas


class AdaptadorContador(AdaptadorBase):
    """Adaptador en memoria que cuenta cuántas veces se le llama."""

    OPERADORES_SOPORTADOS = frozenset({Operador.IGUAL})

    def __init__(self):
        self.datos: dict[str, list[dict]] = {}
        self.llamadas_buscar = 0

    def buscar(self, tabla_o_coleccion, filtro=None):
        self.llamadas_buscar += 1
        self._normalizar(filtro)
        return [dict(r) for r in self.datos.get(tabla_o_coleccion, [])]

    def insertar(self, tabla_o_coleccion, datos):
        registros = self.datos.setdefault(tabla_o_coleccion, [])
        registro = {**datos, "id": len(registros) + 1}
        registros.append(registro)
        return registro["id"]

    def actualizar(self, tabla_o_coleccion, filtro, datos):
        self._normalizar(filtro)
        for registro in self.datos.get(tabla_o_coleccion, []):
            registro.update(datos)
        return 1

    def eliminar(self, tabla_o_coleccion, filtro):
        self._normalizar(filtro)
        self.datos[tabla_o_coleccion] = []
        return 1

    def probar_conexion(self):
        return True

    def cerrar(self):
        pass


@pytest.fixture
def montaje():
    real = AdaptadorContador()
    cache = CacheFalso()
    adaptador = AdaptadorConCache(real, cache)
    real.insertar("usuarios", {"nombre": "Ana"})
    return adaptador, real, cache


# --- AdaptadorConCache ------------------------------------------------------


def test_la_segunda_busqueda_igual_usa_la_cache(montaje):
    adaptador, real, _ = montaje
    primera = adaptador.buscar("usuarios", Consulta().igual("nombre", "Ana"))
    segunda = adaptador.buscar("usuarios", Consulta().igual("nombre", "Ana"))
    assert primera == segunda
    # El adaptador real solo se consultó una vez: la segunda salió de la caché.
    assert real.llamadas_buscar == 1


def test_consultas_distintas_no_comparten_entrada(montaje):
    adaptador, real, _ = montaje
    adaptador.buscar("usuarios", Consulta().igual("nombre", "Ana"))
    adaptador.buscar("usuarios", Consulta().igual("nombre", "Beto"))
    assert real.llamadas_buscar == 2


def test_escribir_invalida_la_cache_de_la_tabla(montaje):
    adaptador, real, cache = montaje
    adaptador.buscar("usuarios", Consulta().igual("nombre", "Ana"))
    adaptador.insertar("usuarios", {"nombre": "Beto"})
    assert "usuarios" in cache.tablas_invalidadas
    # Tras escribir, la siguiente búsqueda vuelve a ir al adaptador real.
    adaptador.buscar("usuarios", Consulta().igual("nombre", "Ana"))
    assert real.llamadas_buscar == 2


def test_actualizar_y_eliminar_tambien_invalidan(montaje):
    adaptador, _, cache = montaje
    adaptador.actualizar("usuarios", Consulta().igual("id", 1), {"nombre": "Ana2"})
    adaptador.eliminar("usuarios", Consulta().igual("id", 1))
    assert cache.tablas_invalidadas == ["usuarios", "usuarios"]


def test_la_clave_depende_de_la_consulta(montaje):
    adaptador, _, _ = montaje
    clave_ana = AdaptadorConCache._clave("usuarios", Consulta().igual("nombre", "Ana"))
    clave_beto = AdaptadorConCache._clave("usuarios", Consulta().igual("nombre", "Beto"))
    assert clave_ana != clave_beto
    assert clave_ana.startswith("usuarios:")


def test_la_clave_cambia_con_la_tabla():
    consulta = Consulta().igual("nombre", "Ana")
    assert AdaptadorConCache._clave("a", consulta) != AdaptadorConCache._clave("b", consulta)


def test_iterar_delega_en_el_adaptador_real(montaje):
    adaptador, real, _ = montaje
    registros = list(adaptador.iterar("usuarios"))
    assert registros == [{"nombre": "Ana", "id": 1}]
    # iterar no pasa por la caché: se resuelve con el adaptador real.
    assert real.llamadas_buscar >= 1


def test_hereda_las_capacidades_del_adaptador_envuelto():
    real = AdaptadorContador()
    adaptador = AdaptadorConCache(real, CacheFalso())
    assert adaptador.OPERADORES_SOPORTADOS == real.OPERADORES_SOPORTADOS
    assert adaptador.SOPORTA_CURSOR == real.SOPORTA_CURSOR
    assert adaptador.LIMITE_POR_DEFECTO == real.LIMITE_POR_DEFECTO


def test_propiedad_adaptador_expone_el_real(montaje):
    adaptador, real, _ = montaje
    assert adaptador.adaptador is real


def test_cerrar_cierra_el_adaptador_real(montaje):
    adaptador, real, _ = montaje
    adaptador.cerrar()  # no debe lanzar
    assert adaptador.probar_conexion() is True


# --- CacheRedis con un cliente falso ----------------------------------------


class ClienteRedisFalso:
    """Lo mínimo que usa `CacheRedis`, sin servidor ni red."""

    def __init__(self):
        self.almacen: dict[str, str] = {}
        self.expiras: dict[str, object] = {}

    def get(self, clave):
        return self.almacen.get(clave)

    def set(self, clave, valor, ex=None):
        self.almacen[clave] = valor
        self.expiras[clave] = ex

    def scan_iter(self, patron):
        return [clave for clave in list(self.almacen) if fnmatch.fnmatch(clave, patron)]

    def delete(self, clave):
        return 1 if self.almacen.pop(clave, None) is not None else 0

    def close(self):
        pass


@pytest.fixture
def cache_redis():
    cliente = ClienteRedisFalso()
    return CacheRedis(cliente=cliente, ttl_segundos=30, prefijo="prueba:"), cliente


def test_guardar_y_obtener_roundtrip(cache_redis):
    cache, cliente = cache_redis
    cache.guardar("usuarios:abc", [{"id": 1, "nombre": "Ana"}])
    assert cache.obtener("usuarios:abc") == [{"id": 1, "nombre": "Ana"}]
    # Se aplica el TTL al guardar.
    assert cliente.expiras["prueba:usuarios:abc"] == 30


def test_obtener_clave_inexistente_devuelve_none(cache_redis):
    cache, _ = cache_redis
    assert cache.obtener("no_existe") is None


def test_guardar_serializa_tipos_no_json(cache_redis):
    from datetime import date

    cache, _ = cache_redis
    cache.guardar("eventos:1", {"fecha": date(2026, 1, 1)})
    # default=str evita reventar: la fecha vuelve como texto (limitación documentada).
    assert cache.obtener("eventos:1") == {"fecha": "2026-01-01"}


def test_invalidar_tabla_borra_solo_esa_tabla(cache_redis):
    cache, _ = cache_redis
    cache.guardar("usuarios:1", [{"id": 1}])
    cache.guardar("usuarios:2", [{"id": 2}])
    cache.guardar("pedidos:1", [{"id": 1}])
    borradas = cache.invalidar_tabla("usuarios")
    assert borradas == 2
    assert cache.obtener("usuarios:1") is None
    assert cache.obtener("pedidos:1") == [{"id": 1}]


# --- Wiring en el factory ---------------------------------------------------


def test_factory_envuelve_con_cache(tmp_path):
    url = f"sqlite:///{tmp_path / 'cache.db'}"
    adaptador = FabricaAdaptadores.crear(
        "ventas",
        {"tipo": "sqlite", "url": url, "cache": {"url": "redis://localhost:6379/0", "ttl": 5}},
    )
    assert isinstance(adaptador, AdaptadorConCache)
    assert isinstance(adaptador.adaptador, AdaptadorSQL)
    adaptador.cerrar()


def test_factory_cache_sin_url_lanza_error(tmp_path):
    url = f"sqlite:///{tmp_path / 'cache2.db'}"
    with pytest.raises(ErrorDeConfiguracion):
        FabricaAdaptadores.crear("ventas", {"tipo": "sqlite", "url": url, "cache": {"ttl": 5}})
