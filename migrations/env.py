"""
env.py de Alembic, adaptado para reusar `config/databases.yaml` en vez
de declarar modelos de SQLAlchemy aparte.

Cómo se arma `target_metadata` (lo que Alembic compara contra la base
real para generar migraciones): se lee la base indicada con `-x base=...`
(o `ALEMBIC_BASE` en el entorno) de `config/databases.yaml`, se toma su
`url` (ya resuelta contra `.env`, igual que el resto del conector) y su
bloque `esquemas` (si lo tiene), y se convierten esos modelos de
Pydantic a un `MetaData` de SQLAlchemy con
`universal_db.esquema.metadata_desde_esquemas()`. Así el esquema que
Alembic usa para comparar es EXACTAMENTE el mismo que valida
`insertar`/`actualizar` en tiempo de ejecución — no hay dos fuentes de
verdad que puedan desincronizarse entre sí.

Uso:
    alembic -x base=ventas revision --autogenerate -m "agregar columna total"
    alembic -x base=ventas upgrade head

Si la base no declara `esquemas` en el YAML, `target_metadata` queda en
None: Alembic seguirá funcionando para migraciones escritas a mano
(`alembic revision -m "..."`, editando el archivo generado), solo que
sin autogenerate basado en los modelos de Pydantic.
"""

import os
import sys
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from universal_db.config import cargar_configuracion  # noqa: E402
from universal_db.esquema import metadata_desde_esquemas  # noqa: E402
from universal_db.factory import FabricaAdaptadores  # noqa: E402

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

nombre_base = context.get_x_argument(as_dictionary=True).get(
    "base", os.environ.get("ALEMBIC_BASE", "ventas")
)

configuracion_bases = cargar_configuracion(
    ruta_yaml=os.environ.get("RUTA_CONFIG_YAML", "config/databases.yaml"),
    ruta_env=os.environ.get("RUTA_ENV", ".env"),
)
if nombre_base not in configuracion_bases:
    raise SystemExit(
        f"La base '{nombre_base}' no está en config/databases.yaml. "
        f"Bases disponibles: {sorted(configuracion_bases)}. "
        f"Usa: alembic -x base=<nombre> ..."
    )

config_de_la_base = configuracion_bases[nombre_base]
url = config_de_la_base.get("url")
if not url:
    raise SystemExit(f"La base '{nombre_base}' no tiene 'url' — ¿es una base SQL?")
config.set_main_option("sqlalchemy.url", url)

esquemas_cfg = config_de_la_base.get("esquemas") or {}
esquemas = FabricaAdaptadores.resolver_esquemas(nombre_base, esquemas_cfg) if esquemas_cfg else {}
target_metadata = metadata_desde_esquemas(esquemas) if esquemas else None


def run_migrations_offline() -> None:
    """Genera el SQL de las migraciones sin necesitar una conexión real a la base."""
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Aplica las migraciones conectándose de verdad a la base (el caso normal)."""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
