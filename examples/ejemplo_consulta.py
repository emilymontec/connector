"""
Ejemplo del contrato de Consulta unificado (Fase 2).

Muestra que la MISMA Consulta, con los mismos operadores, orden,
paginación y proyección, se puede usar contra una base SQL o contra
Mongo sin cambiar una sola línea de la consulta en sí.

Ejecutar desde la raíz del proyecto:
    python examples/ejemplo_consulta.py
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from universal_db import GestorBases
from universal_db.consulta import Consulta

gestor = GestorBases()
gestor.cargar_desde_config(ruta_yaml="config/databases.yaml", ruta_env=".env")

# La misma Consulta sirve sin importar si "ventas" es Postgres o "logs" es Mongo.
consulta = (
    Consulta()
    .mayor_que("edad", 18)
    .distinto("pais", "XX")
    .ordenar("edad", "desc")
    .paginar(limite=10, desde=0)
    .seleccionar("nombre", "edad")
)

for nombre_base in ("ventas", "logs"):
    if nombre_base in gestor:
        resultados = gestor.obtener(nombre_base).buscar("usuarios", consulta)
        print(f"[{nombre_base}] {len(resultados)} resultado(s): {resultados}")

# También se puede seguir usando el dict simple de siempre (compatibilidad):
# gestor.obtener("ventas").buscar("usuarios", {"pais": "CO"})

gestor.cerrar_todas()
