"""
Ejemplo mínimo: cargar la configuración y usar dos bases de datos
distintas (SQL y MongoDB) con la misma forma de llamar.

Ejecutar desde la raíz del proyecto:
    python examples/ejemplo_basico.py
"""

import sys
import os

# Permite ejecutar el ejemplo sin instalar el paquete (python -m pip install -e .)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from universal_db import GestorBases

gestor = GestorBases()
gestor.cargar_desde_config(
    ruta_yaml="config/databases.yaml",
    ruta_env=".env",
)

print("Estado de las conexiones:", gestor.probar_todas())

# Mismo patrón de llamada, aunque "ventas" sea SQL y "logs" sea Mongo
pedidos_pagados = gestor.obtener("ventas").buscar("pedidos", {"estado": "pagado"})
print(f"Pedidos pagados encontrados: {len(pedidos_pagados)}")

id_evento = gestor.obtener("logs").insertar(
    "eventos", {"tipo": "pago_recibido", "monto": 150000}
)
print(f"Evento registrado en logs con id: {id_evento}")

gestor.cerrar_todas()
