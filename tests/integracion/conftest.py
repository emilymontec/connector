"""
Fixtures compartidas para las pruebas de integración (Fase 1).

Estas pruebas levantan bases de datos reales y efímeras con
`testcontainers`, en vez de usar adaptadores o librerías falsas. Eso
significa que requieren Docker corriendo en la máquina/runner de CI.
Si Docker no está disponible, las pruebas se saltan automáticamente
(no fallan el pipeline de pruebas unitarias) gracias a la marca
`integracion` y al chequeo en `_docker_disponible()`.

Todas las fixtures son de alcance "module" para no pagar el costo de
levantar un contenedor nuevo por cada test individual.
"""

import shutil
import subprocess

import pytest


def _docker_disponible() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        resultado = subprocess.run(
            ["docker", "info"], capture_output=True, timeout=5
        )
        return resultado.returncode == 0
    except Exception:
        return False


requiere_docker = pytest.mark.skipif(
    not _docker_disponible(),
    reason="Docker no está disponible: se saltan las pruebas de integración",
)


@pytest.fixture(scope="module")
def postgres_url():
    from testcontainers.postgres import PostgresContainer

    with PostgresContainer("postgres:16-alpine") as contenedor:
        yield contenedor.get_connection_url()


@pytest.fixture(scope="module")
def mongo_url_y_base():
    from testcontainers.mongodb import MongoDbContainer

    with MongoDbContainer("mongo:7") as contenedor:
        yield contenedor.get_connection_url(), "pruebas_integracion"


@pytest.fixture(scope="module")
def redis_url():
    from testcontainers.redis import RedisContainer

    with RedisContainer("redis:7-alpine") as contenedor:
        host = contenedor.get_container_host_ip()
        puerto = contenedor.get_exposed_port(6379)
        yield f"redis://{host}:{puerto}/0"
