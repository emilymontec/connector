"""
Configuración de logging del proyecto.

Por defecto solo imprime en consola. Si defines SENTRY_DSN en el
.env, además manda los errores a Sentry automáticamente, sin tener
que cambiar nada más en el código.

Fase 7: todas las líneas de log incluyen `request_id` (un `-` cuando no
hay ninguna petición HTTP en curso, como al importar el paquete desde
un script). El middleware de `api/main.py` fija un id nuevo por cada
petición (o reutiliza el header `X-Request-ID` si el cliente ya mandó
uno), así que un log de error se puede cruzar directo con la petición
HTTP que lo causó, sin tener que adivinar por la hora.
"""

import contextvars
import logging
import os

_id_peticion_actual: contextvars.ContextVar[str] = contextvars.ContextVar("id_peticion_actual", default="-")


def establecer_id_peticion(id_peticion: str) -> contextvars.Token:
    """Fija el `request_id` para el contexto actual (un hilo o una tarea async). Devuelve un token para `restablecer_id_peticion`."""
    return _id_peticion_actual.set(id_peticion)


def restablecer_id_peticion(token: contextvars.Token) -> None:
    """Deshace `establecer_id_peticion`, para no filtrar el id de una petición a la siguiente."""
    _id_peticion_actual.reset(token)


def obtener_id_peticion() -> str:
    """El `request_id` actual, o `"-"` si no hay ninguno fijado."""
    return _id_peticion_actual.get()


class _FiltroIdPeticion(logging.Filter):
    """Añade `record.request_id` a cada línea de log, para que el formato pueda usarlo."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = obtener_id_peticion()
        return True


def configurar_logging(nivel: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, nivel.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)s | %(name)s | [req=%(request_id)s] | %(message)s",
    )
    # El filtro se añade a los HANDLERS del logger raíz, no al logger raíz
    # en sí: un filtro puesto en el logger solo se evalúa cuando se loguea
    # DIRECTO sobre ese logger, no cuando un logger hijo (como
    # "universal_db.auditoria") propaga su registro hacia arriba. Puesto
    # en el handler, en cambio, se evalúa para cualquier registro que
    # llegue a ese handler sin importar de qué logger haya salido.
    for manejador in logging.getLogger().handlers:
        manejador.addFilter(_FiltroIdPeticion())

    dsn_sentry = os.environ.get("SENTRY_DSN")
    if not dsn_sentry:
        return

    try:
        import sentry_sdk

        sentry_sdk.init(
            dsn=dsn_sentry,
            traces_sample_rate=float(os.environ.get("SENTRY_TRACES_SAMPLE_RATE", "0.0")),
            environment=os.environ.get("ENTORNO", "desarrollo"),
        )
        logging.getLogger("universal_db").info("Sentry inicializado correctamente")
    except ImportError:
        logging.getLogger("universal_db").warning(
            "SENTRY_DSN está definido pero 'sentry-sdk' no está instalado "
            "(agrégalo a requirements.txt si quieres usarlo)"
        )
