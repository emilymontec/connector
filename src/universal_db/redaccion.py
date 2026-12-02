"""
Oculta campos sensibles configurables (Fase 4): envuelve un adaptador y
reemplaza el valor de ciertos campos (p. ej. "password", "token") por
un marcador fijo en todo lo que `buscar()`/`iterar()` devuelven, y en lo
que se registra en el log de auditoría (ver `auditoria.py`).

Se activa por base en el YAML:

    bases_datos:
      usuarios:
        tipo: postgresql
        url: ${PG_USUARIOS_URL}
        campos_sensibles: [password, token_sesion]

Es opcional: si no se configura, nada cambia. Igual que la caché
(`cache.py`), es un envoltorio transparente que hereda las capacidades
del adaptador real.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from .base_adapter import AdaptadorBase, ResultadoUpsert
from .consulta import FiltroCompatible

MARCADOR_REDACTADO = "***"


def redactar_registro(registro: dict[str, Any], campos_sensibles: frozenset[str]) -> dict[str, Any]:
    """Devuelve una copia de `registro` con los campos sensibles ocultos.

    No muta el original: lo que guarda la caché o lo que ya tenía quien
    llama no debería verse afectado por esta redacción de salida.
    """
    if not campos_sensibles:
        return registro
    return {
        campo: (MARCADOR_REDACTADO if campo in campos_sensibles else valor)
        for campo, valor in registro.items()
    }


class AdaptadorConRedaccion(AdaptadorBase):
    """Envuelve un adaptador y oculta campos sensibles en las lecturas.

    Las escrituras (`insertar`/`actualizar`/`eliminar`) NO se tocan: la
    redacción es solo de lo que sale hacia quien consulta, no de lo que
    se guarda en la base.
    """

    def __init__(self, adaptador: AdaptadorBase, campos_sensibles: list[str] | frozenset[str]):
        self._adaptador = adaptador
        self.campos_sensibles = frozenset(campos_sensibles)
        self.OPERADORES_SOPORTADOS = adaptador.OPERADORES_SOPORTADOS
        self.SOPORTA_ORDEN = adaptador.SOPORTA_ORDEN
        self.SOPORTA_PAGINACION = adaptador.SOPORTA_PAGINACION
        self.SOPORTA_PROYECCION = adaptador.SOPORTA_PROYECCION
        self.SOPORTA_CURSOR = adaptador.SOPORTA_CURSOR
        self.SOPORTA_TRANSACCION = adaptador.SOPORTA_TRANSACCION
        self.LIMITE_POR_DEFECTO = adaptador.LIMITE_POR_DEFECTO

    @property
    def adaptador(self) -> AdaptadorBase:
        """El adaptador real envuelto (por si hace falta saltarse la redacción)."""
        return self._adaptador

    def buscar(self, tabla_o_coleccion: str, filtro: FiltroCompatible = None) -> list[dict[str, Any]]:
        registros = self._adaptador.buscar(tabla_o_coleccion, filtro)
        return [redactar_registro(registro, self.campos_sensibles) for registro in registros]

    def iterar(
        self,
        tabla_o_coleccion: str,
        filtro: FiltroCompatible = None,
        tamano_lote: int = 1000,
        campo_cursor: str = "id",
    ) -> Iterator[dict[str, Any]]:
        for registro in self._adaptador.iterar(tabla_o_coleccion, filtro, tamano_lote, campo_cursor):
            yield redactar_registro(registro, self.campos_sensibles)

    def insertar(self, tabla_o_coleccion: str, datos: dict[str, Any]) -> Any:
        return self._adaptador.insertar(tabla_o_coleccion, datos)

    def actualizar(self, tabla_o_coleccion: str, filtro: FiltroCompatible, datos: dict[str, Any]) -> int:
        return self._adaptador.actualizar(tabla_o_coleccion, filtro, datos)

    def eliminar(self, tabla_o_coleccion: str, filtro: FiltroCompatible) -> int:
        return self._adaptador.eliminar(tabla_o_coleccion, filtro)

    def insertar_muchos(self, tabla_o_coleccion: str, lista_de_datos: list[dict[str, Any]]) -> list[Any]:
        # Pasa directo (Fase 5): la redacción es solo de lecturas, y esto
        # preserva la atomicidad real que implemente el adaptador envuelto.
        return self._adaptador.insertar_muchos(tabla_o_coleccion, lista_de_datos)

    def actualizar_muchos(
        self, tabla_o_coleccion: str, actualizaciones: list[tuple[FiltroCompatible, dict[str, Any]]]
    ) -> int:
        return self._adaptador.actualizar_muchos(tabla_o_coleccion, actualizaciones)

    def upsert(self, tabla_o_coleccion: str, filtro: FiltroCompatible, datos: dict[str, Any]) -> ResultadoUpsert:
        return self._adaptador.upsert(tabla_o_coleccion, filtro, datos)

    def transaccion(self):
        return self._adaptador.transaccion()

    def probar_conexion(self) -> bool:
        return self._adaptador.probar_conexion()

    def cerrar(self) -> None:
        self._adaptador.cerrar()
