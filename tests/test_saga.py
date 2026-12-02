"""Pruebas del patrón Saga: ejecución exitosa y deshacer ante un fallo."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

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
