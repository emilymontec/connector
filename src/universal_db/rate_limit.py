"""
Límite de peticiones por cliente (Fase 4): ventana fija, en memoria.

Nota honesta sobre el alcance: esto cuenta peticiones POR PROCESO. Si la
API corre en un solo proceso (`uvicorn api.main:app`), funciona tal cual.
Si corre con varios workers (`--workers 4`) o varias réplicas, cada uno
lleva su propio contador, así que el límite real termina siendo
`limite * número_de_procesos`. Para un límite exacto en ese escenario,
el contador tendría que vivir en un sitio compartido (Redis, por
ejemplo, con `INCR` + `EXPIRE`) en vez de en un diccionario de Python —
documentado aquí a propósito en vez de prometer algo que esta
implementación no garantiza.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass


@dataclass
class _Ventana:
    inicio: float
    conteo: int = 0


class LimitadorPeticiones:
    """Permite como máximo `peticiones_por_minuto` peticiones por cliente, por minuto.

    Ventana fija (no deslizante): se reinicia el contador cada 60s desde
    la primera petición de esa ventana. Es más simple que una ventana
    deslizante y de sobra para proteger contra abuso accidental o clientes
    mal configurados; no es a prueba de ráfagas justo en el borde de la
    ventana (un cliente podría hacer `2 * limite` peticiones repartidas
    entre el final de una ventana y el principio de la siguiente).
    """

    def __init__(self, peticiones_por_minuto: int = 60):
        if peticiones_por_minuto <= 0:
            raise ValueError("peticiones_por_minuto debe ser mayor que 0")
        self.peticiones_por_minuto = peticiones_por_minuto
        self._ventanas: dict[str, _Ventana] = {}
        self._lock = threading.Lock()

    def permitir(self, identificador_cliente: str) -> bool:
        """True si la petición puede pasar; False si se superó el límite."""
        ahora = time.monotonic()
        with self._lock:
            ventana = self._ventanas.get(identificador_cliente)
            if ventana is None or ahora - ventana.inicio >= 60:
                ventana = _Ventana(inicio=ahora, conteo=0)
                self._ventanas[identificador_cliente] = ventana
            if ventana.conteo >= self.peticiones_por_minuto:
                return False
            ventana.conteo += 1
            return True

    def restantes(self, identificador_cliente: str) -> int:
        """Peticiones que le quedan al cliente en la ventana actual (informativo)."""
        ahora = time.monotonic()
        with self._lock:
            ventana = self._ventanas.get(identificador_cliente)
            if ventana is None or ahora - ventana.inicio >= 60:
                return self.peticiones_por_minuto
            return max(0, self.peticiones_por_minuto - ventana.conteo)
