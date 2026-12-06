"""
Pruebas del `request_id` en los logs (Fase 7). No depende de ninguna
librería externa (solo `logging`, stdlib), así que corre siempre, sin
necesitar Docker ni las dependencias de los adaptadores.
"""

import io
import logging

from universal_db.logging_config import configurar_logging, establecer_id_peticion, obtener_id_peticion, restablecer_id_peticion


def _capturar_logs():
    """Configura logging una vez y devuelve un buffer donde cae todo lo logueado."""
    buffer = io.StringIO()
    configurar_logging("INFO")
    raiz = logging.getLogger()
    raiz.handlers[0].stream = buffer
    return buffer


def test_sin_peticion_el_log_muestra_un_guion():
    buffer = _capturar_logs()
    logging.getLogger("universal_db.auditoria").info("mensaje sin petición")
    assert "[req=-]" in buffer.getvalue()


def test_con_peticion_el_log_de_un_logger_hijo_muestra_el_id():
    buffer = _capturar_logs()
    token = establecer_id_peticion("abc-123")
    try:
        logging.getLogger("universal_db.auditoria").info("mensaje durante una petición")
    finally:
        restablecer_id_peticion(token)
    assert "[req=abc-123]" in buffer.getvalue()


def test_tras_restablecer_vuelve_al_guion():
    buffer = _capturar_logs()
    token = establecer_id_peticion("xyz-789")
    restablecer_id_peticion(token)
    logging.getLogger("universal_db.auditoria").info("mensaje después de restablecer")
    assert "[req=xyz-789]" not in buffer.getvalue()
    assert "[req=-]" in buffer.getvalue()


def test_obtener_id_peticion_refleja_el_contextvar():
    assert obtener_id_peticion() == "-"
    token = establecer_id_peticion("algo")
    try:
        assert obtener_id_peticion() == "algo"
    finally:
        restablecer_id_peticion(token)
    assert obtener_id_peticion() == "-"
