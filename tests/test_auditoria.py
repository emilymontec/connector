"""Pruebas del registro de auditoría (Fase 4)."""

import json
import logging

from universal_db.auditoria import registrar_escritura


def test_registra_quien_que_cuando(caplog):
    with caplog.at_level(logging.INFO, logger="universal_db.auditoria"):
        registrar_escritura(
            cliente_id="app_movil",
            operacion="insertar",
            base="ventas",
            tabla="pedidos",
            datos={"estado": "pendiente"},
            resultado={"id": 42},
        )

    assert len(caplog.records) == 1
    mensaje = caplog.records[0].message if hasattr(caplog.records[0], "message") else caplog.records[0].msg
    # El mensaje es "auditoria <json>"; se parsea la parte JSON.
    cuerpo = caplog.records[0].getMessage().split(" ", 1)[1]
    entrada = json.loads(cuerpo)

    assert entrada["quien"] == "app_movil"
    assert entrada["operacion"] == "insertar"
    assert entrada["base"] == "ventas"
    assert entrada["tabla"] == "pedidos"
    assert entrada["datos"] == {"estado": "pendiente"}
    assert entrada["resultado"] == {"id": 42}
    assert "cuando" in entrada and entrada["cuando"]  # viene con timestamp ISO


def test_redacta_campos_sensibles_en_el_log(caplog):
    with caplog.at_level(logging.INFO, logger="universal_db.auditoria"):
        registrar_escritura(
            cliente_id="app",
            operacion="insertar",
            base="usuarios",
            tabla="cuentas",
            datos={"usuario": "ana", "password": "1234"},
            campos_sensibles=frozenset({"password"}),
        )

    cuerpo = caplog.records[0].getMessage().split(" ", 1)[1]
    entrada = json.loads(cuerpo)
    assert entrada["datos"] == {"usuario": "ana", "password": "***"}


def test_filtro_y_datos_opcionales(caplog):
    with caplog.at_level(logging.INFO, logger="universal_db.auditoria"):
        registrar_escritura(cliente_id="app", operacion="eliminar", base="ventas", tabla="pedidos")

    cuerpo = caplog.records[0].getMessage().split(" ", 1)[1]
    entrada = json.loads(cuerpo)
    assert entrada["filtro"] is None
    assert entrada["datos"] is None
