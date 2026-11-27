"""
Decorador de reintentos con backoff exponencial, usado por los
adaptadores de Mongo y Firebase para no caerse ante un corte de red
momentáneo (Postgres/MySQL/SQLite ya traen su propio pool con
reconexión vía SQLAlchemy, así que no lo necesitan aquí).
"""

import logging

from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
    before_sleep_log,
)

logger = logging.getLogger("universal_db")


def con_reintentos(excepciones: tuple, intentos: int = 3, espera_inicial: float = 1.0):
    """
    Reintenta una función hasta `intentos` veces si lanza alguna de las
    excepciones indicadas, esperando cada vez más tiempo entre intento
    e intento (1s, 2s, 4s...).

    Uso:
        @con_reintentos((PyMongoError,), intentos=3)
        def conectar(self):
            ...
    """
    return retry(
        reraise=True,  # si se agotan los intentos, deja ver el error real, no uno genérico de tenacity
        stop=stop_after_attempt(intentos),
        wait=wait_exponential(multiplier=espera_inicial, min=espera_inicial, max=30),
        retry=retry_if_exception_type(excepciones),
        before_sleep=before_sleep_log(logger, logging.WARNING),
    )
