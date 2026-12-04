"""
Ejemplo de la Fase 5: operadores de escritura y consistencia.

Ejecutar desde la raíz del proyecto:
    python examples/ejemplo_lotes_y_transacciones.py
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from universal_db import GestorBases
from universal_db.saga import Paso, Saga

gestor = GestorBases()
gestor.cargar_desde_config(ruta_yaml="config/databases.yaml", ruta_env=".env")

if "ventas" in gestor:
    ventas = gestor.obtener("ventas")

    # --- insertar_muchos / actualizar_muchos: todo o nada en SQL ---------
    ids = ventas.insertar_muchos(
        "pedidos",
        [
            {"cliente": "Ana", "total": 100},
            {"cliente": "Beto", "total": 200},
        ],
    )
    ventas.actualizar_muchos("pedidos", [({"id": ids[0]}, {"estado": "pagado"})])

    # --- upsert: inserta si no existe, actualiza si ya existe ------------
    resultado = ventas.upsert("clientes", {"correo": "ana@example.com"}, {"nombre": "Ana"})
    print(f"upsert: {resultado.operacion}")

    # --- transaccion(): varias operaciones, todo o nada, DENTRO de "ventas" ---
    with ventas.transaccion() as tx:
        tx.actualizar("cuentas", {"id": 1}, {"saldo": 700})
        tx.actualizar("cuentas", {"id": 2}, {"saldo": 300})
    # si cualquiera de las dos líneas falla, ninguna de las dos queda aplicada

# --- Saga: coordina escrituras que SÍ cruzan varias bases -----------------
if "ventas" in gestor and "logs" in gestor:
    saga = Saga()
    saga.agregar(
        Paso(
            nombre="crear_pedido",
            accion=lambda: gestor.obtener("ventas").insertar("pedidos", {"estado": "pendiente"}),
            compensacion=lambda id_pedido: gestor.obtener("ventas").eliminar("pedidos", {"id": id_pedido}),
            reintentos=2,  # reintenta hasta 2 veces más si falla (p. ej. un corte de red)
            tiempo_max_segundos=5.0,
        )
    )
    saga.agregar(
        Paso(
            nombre="registrar_evento",
            accion=lambda: gestor.obtener("logs").insertar("eventos", {"tipo": "pedido_creado"}),
            compensacion=lambda id_evento: gestor.obtener("logs").eliminar("eventos", {"id": id_evento}),
        )
    )
    saga.ejecutar()  # lanza ErrorDeSaga y deshace lo ya hecho si algo falla

gestor.cerrar_todas()
