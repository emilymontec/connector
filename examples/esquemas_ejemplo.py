"""
Modelos de Pydantic de ejemplo (Fase 6), para usar en el bloque
`esquemas` de `config/databases.yaml`:

    bases_datos:
      ventas:
        tipo: postgresql
        url: ${PG_VENTAS_URL}
        esquemas:
          pedidos: "examples.esquemas_ejemplo:Pedido"

Cualquier módulo importable sirve — este es solo un lugar cómodo para
el ejemplo. En un proyecto real, suele vivir junto al resto del código
de dominio (por ejemplo, `mi_app/esquemas.py`).
"""

from pydantic import BaseModel


class Pedido(BaseModel):
    cliente: str
    total: float
    estado: str = "pendiente"


class Cliente(BaseModel):
    nombre: str
    correo: str
    edad: int | None = None
