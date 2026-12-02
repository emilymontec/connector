"""
Benchmark sencillo de la Fase 3 (paginación y rendimiento).

Mide, contra SQLite real, lo que promete la Fase 3 del roadmap:

  1. `buscar()` sin `limite` devuelve como máximo el tope por defecto
     (no carga la tabla entera por accidente).
  2. La paginación por cursor (keyset) es mucho más barata que un
     `OFFSET` profundo, porque no tiene que saltar filas una a una.
  3. `iterar()` recorre todo el volumen **sin** que la memoria crezca con
     el número de filas: ese es el criterio de éxito de la fase
     ("consultar 1 millón de registros no consume más memoria de la que
     consume consultar 100").

Cómo ejecutarlo:

    python benchmarks/benchmark_paginacion.py
    python benchmarks/benchmark_paginacion.py --filas 1000000 --lote 1000

El único motor que se puede medir sin levantar infraestructura es SQLite
(no necesita servidor). Los demás adaptadores (Mongo, Redis, Firebase)
se miden con las pruebas de integración de `tests/integracion/`, que
requieren Docker; este script es intencionalmente autocontenido para
poder correr en cualquier máquina con solo Python.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
import tracemalloc

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import sqlalchemy  # noqa: E402

from universal_db.adapters.sql_adapter import AdaptadorSQL  # noqa: E402
from universal_db.consulta import Consulta  # noqa: E402


def _crear_adaptador(ruta: str) -> tuple[AdaptadorSQL, str]:
    url = f"sqlite:///{ruta}"
    motor = sqlalchemy.create_engine(url)
    with motor.begin() as conexion:
        conexion.execute(
            sqlalchemy.text(
                "CREATE TABLE personas (" "id INTEGER PRIMARY KEY AUTOINCREMENT, nombre TEXT, edad INTEGER)"
            )
        )
    motor.dispose()
    return AdaptadorSQL(url_conexion=url), url


def _sembrar(adaptador: AdaptadorSQL, filas: int, tamano_bloque: int = 20000) -> None:
    """Inserta `filas` en una sola transacción, por bloques (siembra rápida)."""
    sentencia = sqlalchemy.text("INSERT INTO personas (nombre, edad) VALUES (:nombre, :edad)")
    with adaptador.motor.begin() as conexion:
        for inicio in range(0, filas, tamano_bloque):
            fin = min(inicio + tamano_bloque, filas)
            ejecutar = [{"nombre": f"p{n}", "edad": n} for n in range(inicio, fin)]
            conexion.execute(sentencia, ejecutar)


def _medir(funcion):
    """Devuelve (duración_segundos, memoria_pico_bytes, resultado)."""
    tracemalloc.start()
    inicio = time.perf_counter()
    resultado = funcion()
    duracion = time.perf_counter() - inicio
    _, pico = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return duracion, pico, resultado


def _mib(bytes_: int) -> str:
    return f"{bytes_ / 1024 / 1024:.2f} MiB"


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark de paginación (Fase 3)")
    parser.add_argument("--filas", type=int, default=200_000, help="filas a sembrar (por defecto 200000)")
    parser.add_argument(
        "--lote", type=int, default=1000, help="tamaño de lote de iterar() (por defecto 1000)"
    )
    argumentos = parser.parse_args()

    archivo = os.path.join(tempfile.mkdtemp(prefix="udb_bench_"), "bench.db")
    adaptador, _ = _crear_adaptador(archivo)

    print(f"Sembrando {argumentos.filas:,} filas en SQLite ({archivo}) ...")
    duracion_siembra, _, _ = _medir(lambda: _sembrar(adaptador, argumentos.filas))
    print(f"Sembrado en {duracion_siembra:.2f}s\n")

    with adaptador.motor.connect() as conexion:
        filas_reales = conexion.execute(sqlalchemy.text("SELECT COUNT(*) FROM personas")).scalar_one()
    print(f"Filas realmente almacenadas: {filas_reales:,}\n")

    resultados = []

    # 1. buscar() sin limite -> tope por defecto.
    duracion, pico, filas = _medir(lambda: adaptador.buscar("personas"))
    resultados.append(("buscar() sin limite (tope por defecto)", len(filas), duracion, pico))

    # 2. buscar() con limite explícito de 100.
    duracion, pico, filas = _medir(lambda: adaptador.buscar("personas", Consulta().paginar(limite=100)))
    resultados.append(("buscar() limite=100", len(filas), duracion, pico))

    # 3. Página profunda con OFFSET (lo que la Fase 3 quiere evitar).
    desde = max(argumentos.filas - 200, 0)
    consulta_offset = Consulta().ordenar("id", "asc").paginar(limite=100, desde=desde)
    duracion, pico, filas = _medir(lambda: adaptador.buscar("personas", consulta_offset))
    resultados.append((f"OFFSET profundo (desde={desde:,})", len(filas), duracion, pico))

    # 4. La misma página profunda, pero con cursor (keyset).
    consulta_cursor = Consulta().ordenar("id", "asc").paginar(limite=100).desde_cursor(desde)
    duracion, pico, filas = _medir(lambda: adaptador.buscar("personas", consulta_cursor))
    resultados.append((f"Cursor profundo (desde id={desde:,})", len(filas), duracion, pico))

    # 5. iterar() sobre TODAS las filas, consumiendo el generador sin materializarlo.
    def consumir_iterar():
        total = 0
        for _ in adaptador.iterar("personas", tamano_lote=argumentos.lote):
            total += 1
        return total

    duracion, pico, total = _medir(consumir_iterar)
    resultados.append((f"iterar() todas las filas (lote={argumentos.lote})", total, duracion, pico))

    print(f"{'Operación':<44} {'Filas':>10} {'Tiempo':>10} {'Memoria pico':>14}")
    print("-" * 82)
    for nombre, cantidad, duracion, pico in resultados:
        print(f"{nombre:<44} {cantidad:>10,} {duracion:>9.3f}s {_mib(pico):>14}")

    print()
    print("Lectura del resultado:")
    print("  - Las dos filas de 'buscar()' devuelven 100 filas (tope por defecto),")
    print("    no la tabla entera: así no se agota memoria sin querer.")
    print("  - El 'OFFSET profundo' y el 'Cursor profundo' devuelven la misma página,")
    print("    pero el cursor no escala con la posición (no salta filas).")
    print("  - 'iterar()' recorre TODAS las filas con una memoria pico casi igual a la")
    print("    de una sola página: la memoria no crece con el volumen. Ese es el")
    print("    criterio de éxito de la Fase 3.")

    adaptador.cerrar()
    try:
        os.remove(archivo)
        os.rmdir(os.path.dirname(archivo))
    except OSError:
        pass


if __name__ == "__main__":
    main()
