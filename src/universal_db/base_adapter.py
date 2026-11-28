"""
Contrato que debe cumplir cualquier adaptador de base de datos.

Toda la app habla con las bases de datos a través de estos cuatro
métodos. No importa si por debajo hay SQL, documentos o lo que sea:
quien use un adaptador siempre llama buscar / insertar / actualizar /
eliminar con el mismo formato de argumentos (nombre de tabla o
colección + un filtro).

Desde la Fase 2, el filtro puede ser:
  - un diccionario simple `{"columna": valor}` (como antes, se sigue
    aceptando y se interpreta como condiciones de igualdad), o
  - un objeto `Consulta` (ver consulta.py) que soporta operadores
    (igual, distinto, mayor_que, menor_que, en_lista, contiene),
    orden, paginación (limite/desde) y proyección de campos.

Cada adaptador declara en `OPERADORES_SOPORTADOS` qué operadores de
`Consulta` puede ejecutar de verdad en su motor, y debe llamar a
`_normalizar()` antes de traducir la consulta, para fallar con un
mensaje claro (`OperadorNoSoportado`) en vez de un error oscuro del
driver subyacente o, peor, un resultado incorrecto silencioso.
"""

from abc import ABC, abstractmethod
from typing import Any

from .consulta import Consulta, FiltroCompatible, Operador, normalizar_consulta
from .exceptions import OperadorNoSoportado


class AdaptadorBase(ABC):
    """Interfaz común para todos los adaptadores de base de datos."""

    #: Operadores de `Consulta` que este adaptador sabe traducir a su motor.
    #: Cada subclase DEBE sobreescribirlo.
    OPERADORES_SOPORTADOS: frozenset[Operador] = frozenset()

    #: Si el motor soporta `ordenar_por`, `limite`/`desde` y `proyeccion`.
    SOPORTA_ORDEN: bool = True
    SOPORTA_PAGINACION: bool = True
    SOPORTA_PROYECCION: bool = True

    def _normalizar(self, filtro: FiltroCompatible) -> Consulta:
        """Convierte dict -> Consulta (compatibilidad) y valida operadores."""
        consulta = normalizar_consulta(filtro)
        self._validar_operadores(consulta)
        return consulta

    def _validar_operadores(self, consulta: Consulta) -> None:
        no_soportados = consulta.operadores_usados() - self.OPERADORES_SOPORTADOS
        if no_soportados:
            nombres = ", ".join(sorted(operador.value for operador in no_soportados))
            raise OperadorNoSoportado(
                f"{type(self).__name__} no soporta el/los operador(es): {nombres}. "
                f"Operadores soportados: {sorted(op.value for op in self.OPERADORES_SOPORTADOS)}"
            )
        if consulta.ordenar_por is not None and not self.SOPORTA_ORDEN:
            raise OperadorNoSoportado(f"{type(self).__name__} no soporta 'ordenar_por'")
        if (consulta.limite is not None or consulta.desde is not None) and not self.SOPORTA_PAGINACION:
            raise OperadorNoSoportado(f"{type(self).__name__} no soporta paginación (limite/desde)")
        if consulta.proyeccion is not None and not self.SOPORTA_PROYECCION:
            raise OperadorNoSoportado(f"{type(self).__name__} no soporta 'proyeccion'")

    @abstractmethod
    def buscar(self, tabla_o_coleccion: str, filtro: FiltroCompatible = None) -> list[dict[str, Any]]:
        """Devuelve una lista de registros/documentos que cumplen la consulta.

        `filtro` acepta un dict simple de igualdad o una `Consulta`
        (ver consulta.py) con operadores, orden, paginación y proyección.
        """

    @abstractmethod
    def insertar(self, tabla_o_coleccion: str, datos: dict[str, Any]) -> Any:
        """Inserta un registro/documento. Devuelve el id generado si aplica."""

    @abstractmethod
    def actualizar(self, tabla_o_coleccion: str, filtro: FiltroCompatible, datos: dict[str, Any]) -> int:
        """Actualiza los registros que cumplen el filtro. Devuelve cuántos se modificaron."""

    @abstractmethod
    def eliminar(self, tabla_o_coleccion: str, filtro: FiltroCompatible) -> int:
        """Elimina los registros que cumplen el filtro. Devuelve cuántos se borraron."""

    @abstractmethod
    def probar_conexion(self) -> bool:
        """Devuelve True si la base de datos responde, False si no."""

    @abstractmethod
    def cerrar(self) -> None:
        """Cierra la conexión de forma ordenada."""
