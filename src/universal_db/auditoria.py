"""
Auditoría de operaciones de escritura y eliminación (Fase 4): quién,
qué, cuándo.

Vive separada de los adaptadores a propósito: un adaptador (SQL, Mongo,
Redis...) no sabe "quién" llama — esa identidad (el cliente autenticado)
solo existe en la capa que sí ve la petición entrante, que hoy es
`api/main.py`. Si mañana hay otro punto de entrada (un CLI, un worker),
también puede llamar a `registrar_escritura()` con su propio
identificador de "quién".

El log se emite en formato estructurado (un dict) para que una
plataforma de logs (Datadog, CloudWatch, Loki...) lo pueda indexar y
filtrar por campo, en vez de tener que parsear texto libre.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

from .redaccion import redactar_registro

logger = logging.getLogger("universal_db.auditoria")


def registrar_escritura(
    *,
    cliente_id: str,
    operacion: str,
    base: str,
    tabla: str,
    filtro: Any = None,
    datos: dict[str, Any] | None = None,
    resultado: Any = None,
    campos_sensibles: frozenset[str] = frozenset(),
) -> None:
    """Registra una operación de escritura/eliminación en el log de auditoría.

    `datos` se redacta con los mismos `campos_sensibles` configurados
    para la base (ver `redaccion.py`), para no terminar escribiendo una
    contraseña en texto plano en los logs solo porque se guardó en la
    base de datos.
    """
    entrada = {
        "cuando": datetime.now(UTC).isoformat(),
        "quien": cliente_id,
        "operacion": operacion,
        "base": base,
        "tabla": tabla,
        "filtro": str(filtro) if filtro is not None else None,
        "datos": redactar_registro(datos, campos_sensibles) if datos is not None else None,
        "resultado": resultado,
    }
    # Se serializa la entrada entera como el mensaje (en vez de pasarla solo
    # por `extra=`) para que quede completa en el log incluso con el
    # formateador de texto plano por defecto (`logging_config.py`); un
    # handler de logs estructurados puede parsear esta línea como JSON.
    logger.info("auditoria %s", json.dumps(entrada, default=str, ensure_ascii=False))
