"""
Pruebas del patrón Saga: ejecución exitosa, deshacer ante un fallo, y
(Fase 5) reintentos por paso con tiempo máximo de ejecución.
"""

import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from universal_db.exceptions import ErrorDeSagaTiempoExcedido
from universal_db.saga import ErrorDeSaga, Paso, Saga


def test_saga_exitosa_ejecuta_todos_los_pasos():
    registro = []

    saga = Saga()
    saga.agregar(Paso(nombre="paso_1", accion=lambda: registro.append("1") or "resultado_1"))
    saga.agregar(Paso(nombre="paso_2", accion=lambda: registro.append("2") or "resultado_2"))

    resultados = saga.ejecutar()

    assert registro == ["1", "2"]
    assert resultados == {"paso_1": "resultado_1", "paso_2": "resultado_2"}


def test_saga_deshace_pasos_completados_si_uno_falla():
    deshechos = []

    def accion_falla():
        raise RuntimeError("fallo simulado")

    saga = Saga()
    saga.agregar(
        Paso(
            nombre="crear_pedido",
            accion=lambda: "id_pedido_123",
            compensacion=lambda id_pedido: deshechos.append(("crear_pedido", id_pedido)),
        )
    )
    saga.agregar(Paso(nombre="paso_que_falla", accion=accion_falla))

    with pytest.raises(ErrorDeSaga) as excepcion:
        saga.ejecutar()

    assert excepcion.value.paso_fallido == "paso_que_falla"
    assert deshechos == [("crear_pedido", "id_pedido_123")]
    assert excepcion.value.pasos_deshechos == ["crear_pedido"]


def test_saga_sigue_deshaciendo_aunque_una_compensacion_falle():
    deshechos = []

    saga = Saga()
    saga.agregar(
        Paso(
            nombre="paso_1",
            accion=lambda: "ok",
            compensacion=lambda _: deshechos.append("paso_1"),
        )
    )
    saga.agregar(
        Paso(
            nombre="paso_2_compensacion_rota",
            accion=lambda: "ok",
            compensacion=lambda _: (_ for _ in ()).throw(RuntimeError("no se pudo deshacer")),
        )
    )
    saga.agregar(Paso(nombre="paso_3_falla", accion=lambda: (_ for _ in ()).throw(RuntimeError("falla"))))

    with pytest.raises(ErrorDeSaga):
        saga.ejecutar()

    # Aunque la compensación de "paso_2" falló, "paso_1" sí se deshizo.
    assert deshechos == ["paso_1"]


# --- Fase 5: reintentos por paso y tiempo máximo de ejecución ----------------


def test_reintenta_hasta_que_la_accion_funciona():
    intentos = {"n": 0}

    def accion_con_fallas_transitorias():
        intentos["n"] += 1
        if intentos["n"] < 3:
            raise RuntimeError(f"falla transitoria #{intentos['n']}")
        return "ok"

    saga = Saga().agregar(
        Paso(nombre="paso_inestable", accion=accion_con_fallas_transitorias, reintentos=2, espera_entre_reintentos=0.01)
    )
    resultados = saga.ejecutar()

    assert resultados == {"paso_inestable": "ok"}
    assert intentos["n"] == 3  # 1 intento original + 2 reintentos


def test_agota_los_reintentos_y_deshace_lo_anterior():
    intentos = {"n": 0}
    deshecho = {"paso_ok": False}

    def accion_siempre_falla():
        intentos["n"] += 1
        raise RuntimeError("siempre falla")

    saga = Saga()
    saga.agregar(
        Paso(nombre="paso_ok", accion=lambda: "creado", compensacion=lambda r: deshecho.__setitem__("paso_ok", True))
    )
    saga.agregar(
        Paso(nombre="paso_malo", accion=accion_siempre_falla, reintentos=2, espera_entre_reintentos=0.01)
    )

    with pytest.raises(ErrorDeSaga) as excepcion:
        saga.ejecutar()

    assert intentos["n"] == 3  # 1 intento original + 2 reintentos, todos fallaron
    assert deshecho["paso_ok"] is True
    assert excepcion.value.pasos_deshechos == ["paso_ok"]


def test_tiempo_maximo_corta_los_reintentos():
    def accion_lenta_que_falla():
        time.sleep(0.05)
        raise RuntimeError("falla")

    saga = Saga().agregar(
        Paso(
            nombre="paso_lento",
            accion=accion_lenta_que_falla,
            reintentos=10,
            espera_entre_reintentos=0.05,
            tiempo_max_segundos=0.08,
        )
    )

    with pytest.raises(ErrorDeSaga) as excepcion:
        saga.ejecutar()

    assert isinstance(excepcion.value.error_original, ErrorDeSagaTiempoExcedido)


def test_sin_reintentos_por_defecto_falla_en_el_primer_intento():
    intentos = {"n": 0}

    def accion_falla():
        intentos["n"] += 1
        raise RuntimeError("falla")

    saga = Saga().agregar(Paso(nombre="paso_sin_reintentos", accion=accion_falla))

    with pytest.raises(ErrorDeSaga):
        saga.ejecutar()

    assert intentos["n"] == 1  # sin reintentos: un solo intento, como antes de la Fase 5
