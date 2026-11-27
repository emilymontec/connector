"""
Configuración de logging del proyecto.

Por defecto solo imprime en consola. Si defines SENTRY_DSN en el
.env, además manda los errores a Sentry automáticamente, sin tener
que cambiar nada más en el código.
"""

import logging
import os


def configurar_logging(nivel: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, nivel.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )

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
