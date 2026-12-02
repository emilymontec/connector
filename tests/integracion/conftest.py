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
import time

import pytest


def _docker_disponible(intentos: int = 3) -> bool:
    if shutil.which("docker") is None:
        return False
    for intento in range(intentos):
        try:
            # Timeout generoso: en Windows con Docker Desktop, `docker info`
            # puede tardar bastante bajo carga (se han medido ~49s justo despues
            # de una corrida) y un limite corto hace que las pruebas de
            # integracion se salten de forma intermitente. Se reintenta porque
            # el primer intento a veces falla de forma puntual (p. ej. si el
            # motor de Docker acaba de arrancar).
            resultado = subprocess.run(["docker", "info"], capture_output=True, timeout=60)
            if resultado.returncode == 0:
                return True
        except Exception:
            pass
        if intento < intentos - 1:
            time.sleep(2)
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


def _esperar_mongo(url: str, intentos: int = 30) -> None:
    """
    testcontainers espera a que aparezca el log de arranque de mongod, pero en
    Windows la primera conexion al puerto mapeado puede abortarse
    (WinError 10053) antes de que el reenvio de puertos este listo. Sondeamos
    con un ping hasta que responda de verdad, para que ese primer fallo no lo
    pague el primer test de cada modulo.
    """
    import time

    from pymongo import MongoClient
    from pymongo.errors import PyMongoError

    ultimo_error: Exception | None = None
    for _ in range(intentos):
        try:
            cliente = MongoClient(url, serverSelectionTimeoutMS=2000)
            cliente.admin.command("ping")
            cliente.close()
            return
        except PyMongoError as error:
            ultimo_error = error
            time.sleep(1)
    raise RuntimeError(f"MongoDB no respondio tras {intentos}s: {ultimo_error}")


@pytest.fixture(scope="module")
def mongo_url_y_base():
    from testcontainers.mongodb import MongoDbContainer

    with MongoDbContainer("mongo:7") as contenedor:
        url = contenedor.get_connection_url()
        _esperar_mongo(url)
        yield url, "pruebas_integracion"


@pytest.fixture(scope="module")
def redis_url():
    from testcontainers.redis import RedisContainer

    with RedisContainer("redis:7-alpine") as contenedor:
        host = contenedor.get_container_host_ip()
        puerto = contenedor.get_exposed_port(6379)
        yield f"redis://{host}:{puerto}/0"
