"""Pruebas del limitador de peticiones por cliente (Fase 4)."""

import time

import pytest

from universal_db.rate_limit import LimitadorPeticiones


def test_permite_hasta_el_limite_y_despues_no():
    limitador = LimitadorPeticiones(peticiones_por_minuto=3)
    assert limitador.permitir("app") is True
    assert limitador.permitir("app") is True
    assert limitador.permitir("app") is True
    assert limitador.permitir("app") is False  # 4ta petición en el mismo minuto


def test_clientes_distintos_tienen_contadores_independientes():
    limitador = LimitadorPeticiones(peticiones_por_minuto=1)
    assert limitador.permitir("app_a") is True
    assert limitador.permitir("app_b") is True  # no comparte contador con app_a
    assert limitador.permitir("app_a") is False
    assert limitador.permitir("app_b") is False


def test_restantes_disminuye_con_cada_peticion():
    limitador = LimitadorPeticiones(peticiones_por_minuto=5)
    assert limitador.restantes("app") == 5
    limitador.permitir("app")
    assert limitador.restantes("app") == 4
    limitador.permitir("app")
    assert limitador.restantes("app") == 3


def test_ventana_se_reinicia_pasado_el_minuto(monkeypatch):
    # Se parte del monotonic() real (su punto de referencia es arbitrario
    # según el sistema, así que no se puede hardcodear un valor absoluto
    # como "1000.0": hay que sumarle deltas al valor real del momento).
    tiempo_falso = {"ahora": time.monotonic()}
    monkeypatch.setattr("universal_db.rate_limit.time.monotonic", lambda: tiempo_falso["ahora"])

    limitador = LimitadorPeticiones(peticiones_por_minuto=1)
    assert limitador.permitir("app") is True
    assert limitador.permitir("app") is False

    tiempo_falso["ahora"] += 61  # simula que pasó más de un minuto
    assert limitador.permitir("app") is True


def test_peticiones_por_minuto_invalido():
    with pytest.raises(ValueError):
        LimitadorPeticiones(peticiones_por_minuto=0)
