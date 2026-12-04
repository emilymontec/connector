#!/usr/bin/env python3
"""
Genera el código de un modelo de Pydantic a partir de una tabla SQL que
YA EXISTE (Fase 6: "ofrecer un comando para generar el esquema a partir
de una base existente, por introspección").

Uso:
    python scripts/generar_esquema.py --base ventas --tabla pedidos
    python scripts/generar_esquema.py --base ventas --tabla pedidos --clase Pedido > esquemas/pedido.py

No escribe ningún archivo por sí mismo (imprime a stdout): revisa el
resultado antes de incorporarlo a tu código — la introspección puede
adivinar un tipo más genérico de lo que en realidad es (por ejemplo,
una columna de texto que en la práctica solo guarda 3 valores fijos se
genera como `str`, no como un `Enum` de esos 3 valores).
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from universal_db import GestorBases
from universal_db.exceptions import ErrorConectorDB
from universal_db.esquema import generar_modelo_desde_tabla


def _adaptador_real(adaptador):
    """Si `adaptador` está envuelto (caché, redacción, idempotencia, esquema...), llega hasta el real."""
    while hasattr(adaptador, "adaptador"):
        adaptador = adaptador.adaptador
    return adaptador


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", required=True, help="Nombre de la base tal como está en config/databases.yaml")
    parser.add_argument("--tabla", required=True, help="Nombre de la tabla a inspeccionar")
    parser.add_argument("--clase", default=None, help="Nombre de la clase generada (por defecto, se deriva de --tabla)")
    parser.add_argument("--config", default="config/databases.yaml", help="Ruta al YAML de configuración")
    parser.add_argument("--env", default=".env", help="Ruta al archivo .env")
    argumentos = parser.parse_args()

    gestor = GestorBases()
    try:
        gestor.cargar_desde_config(ruta_yaml=argumentos.config, ruta_env=argumentos.env)
        adaptador = _adaptador_real(gestor.obtener(argumentos.base))
        if not hasattr(adaptador, "_tabla"):
            print(
                f"error: la base '{argumentos.base}' no es una base SQL "
                f"(este comando solo sirve para bases SQL, que tienen estructura fija).",
                file=sys.stderr,
            )
            return 1
        codigo = generar_modelo_desde_tabla(adaptador, argumentos.tabla, nombre_clase=argumentos.clase)
    except ErrorConectorDB as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    finally:
        gestor.cerrar_todas()

    print(codigo, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
