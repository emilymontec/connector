"""
Contrato de consultas unificado (Fase 2 del roadmap).

Antes, `buscar()` solo aceptaba un diccionario simple {"columna": valor},
que únicamente podía expresar igualdad. Esta clase lo reemplaza por un
objeto `Consulta` que todos los adaptadores entienden de la misma forma,
y que cada uno traduce a su propio lenguaje (SQL, filtro de Mongo,
comparación en cliente para Redis, `where()` de Firestore, etc.).

Para no romper el código existente, `buscar()` sigue aceptando un
diccionario simple: `normalizar_consulta()` lo convierte automáticamente
en una `Consulta` con condiciones de igualdad.

Desde la Fase 3, la `Consulta` también expresa paginación por cursor
(`desde_cursor`), permite anular a propósito el tope por defecto de
`buscar()` (`todos()`), y ofrece una clave estable (`clave_estable()`)
para poder cachear resultados.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Union


class Operador(str, Enum):
    """Operadores de comparación soportados por el contrato unificado.

    No todos los motores pueden implementar todos los operadores (por
    ejemplo, Redis y Firestore no tienen un equivalente razonable para
    CONTIENE). Cada adaptador declara en `OPERADORES_SOPORTADOS` cuáles
    entiende, y lanza `OperadorNoSoportado` para el resto.
    """

    IGUAL = "igual"
    DISTINTO = "distinto"
    MAYOR_QUE = "mayor_que"
    MENOR_QUE = "menor_que"
    EN_LISTA = "en_lista"
    CONTIENE = "contiene"  # búsqueda de subcadena en campos de texto


@dataclass(frozen=True)
class Condicion:
    """Una condición individual: `campo <operador> valor`."""

    campo: str
    operador: Operador
    valor: Any

    def __post_init__(self) -> None:
        if not isinstance(self.operador, Operador):
            # Permite pasar el operador como texto: Condicion("edad", "mayor_que", 18)
            object.__setattr__(self, "operador", Operador(self.operador))


@dataclass(frozen=True)
class Orden:
    """Orden de los resultados: `ordenar_por(campo, direccion)`."""

    campo: str
    direccion: str = "asc"  # "asc" o "desc"

    def __post_init__(self) -> None:
        direccion = self.direccion.lower()
        if direccion not in ("asc", "desc"):
            raise ValueError(f"direccion debe ser 'asc' o 'desc', recibido: {self.direccion!r}")
        object.__setattr__(self, "direccion", direccion)


@dataclass
class Consulta:
    """Contrato unificado de consulta.

    Ejemplo:
        Consulta(
            condiciones=[Condicion("edad", Operador.MAYOR_QUE, 18)],
            ordenar_por=Orden("nombre", "asc"),
            limite=20,
            desde=0,
            proyeccion=["id", "nombre", "correo"],
        )

    `cursor` implementa la paginación por cursor (o "keyset"): en vez de
    saltar N filas con `desde` (OFFSET), se continúa a partir de un valor
    del campo de orden, que es mucho más eficiente en tablas grandes.
    Requiere haber fijado `ordenar_por`; el valor del cursor normalmente
    es el valor del campo de orden del último registro de la página
    anterior (ver `siguiente_cursor()`).
    """

    condiciones: list[Condicion] = field(default_factory=list)
    ordenar_por: Orden | None = None
    limite: int | None = None
    desde: int | None = None
    proyeccion: list[str] | None = None
    cursor: Any | None = None
    sin_limite: bool = False

    # --- Construcción fluida, cómoda para quien use el conector ---
    def igual(self, campo: str, valor: Any) -> Consulta:
        self.condiciones.append(Condicion(campo, Operador.IGUAL, valor))
        return self

    def distinto(self, campo: str, valor: Any) -> Consulta:
        self.condiciones.append(Condicion(campo, Operador.DISTINTO, valor))
        return self

    def mayor_que(self, campo: str, valor: Any) -> Consulta:
        self.condiciones.append(Condicion(campo, Operador.MAYOR_QUE, valor))
        return self

    def menor_que(self, campo: str, valor: Any) -> Consulta:
        self.condiciones.append(Condicion(campo, Operador.MENOR_QUE, valor))
        return self

    def en_lista(self, campo: str, valores: list[Any]) -> Consulta:
        self.condiciones.append(Condicion(campo, Operador.EN_LISTA, list(valores)))
        return self

    def contiene(self, campo: str, subcadena: str) -> Consulta:
        self.condiciones.append(Condicion(campo, Operador.CONTIENE, subcadena))
        return self

    def ordenar(self, campo: str, direccion: str = "asc") -> Consulta:
        self.ordenar_por = Orden(campo, direccion)
        return self

    def paginar(self, limite: int, desde: int = 0) -> Consulta:
        self.limite = limite
        self.desde = desde
        return self

    def seleccionar(self, *campos: str) -> Consulta:
        self.proyeccion = list(campos)
        return self

    def desde_cursor(self, valor: Any) -> Consulta:
        """Continúa la paginación a partir del último valor visto del campo de orden.

        Requiere haber llamado antes a `ordenar(...)`. Es la alternativa
        eficiente a `paginar(limite, desde)`: en vez de saltar N filas
        (OFFSET), el motor arranca justo después del valor indicado.
        """
        self.cursor = valor
        return self

    def todos(self) -> Consulta:
        """Anula el tope por defecto de `buscar()` y trae todos los registros.

        Úsalo a propósito (y con cuidado): sin esto, `buscar()` devuelve
        como máximo `LIMITE_POR_DEFECTO` registros si no se pidió `limite`.
        """
        self.sin_limite = True
        return self

    def operadores_usados(self) -> set[Operador]:
        return {condicion.operador for condicion in self.condiciones}

    def clave_estable(self) -> str:
        """Devuelve una clave determinista de la consulta (para caché).

        Dos consultas equivalentes producen la misma clave; condiciones
        en distinto orden también, porque el AND no depende del orden.
        """
        condiciones = sorted(
            (condicion.campo, condicion.operador.value, repr(condicion.valor))
            for condicion in self.condiciones
        )
        carga = {
            "condiciones": condiciones,
            "orden": (
                (self.ordenar_por.campo, self.ordenar_por.direccion) if self.ordenar_por is not None else None
            ),
            "limite": self.limite,
            "desde": self.desde,
            "proyeccion": sorted(self.proyeccion) if self.proyeccion else None,
            "cursor": repr(self.cursor),
            "sin_limite": self.sin_limite,
        }
        crudo = json.dumps(carga, sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha256(crudo.encode("utf-8")).hexdigest()


FiltroCompatible = Union["Consulta", dict[str, Any], None]


def normalizar_consulta(filtro: FiltroCompatible) -> Consulta:
    """Acepta el `filtro` simple de siempre (dict) o una `Consulta` ya construida.

    Mantiene compatibilidad con código anterior a la Fase 2: un
    diccionario `{"columna": valor}` se interpreta como condiciones de
    igualdad combinadas con AND, igual que antes.
    """
    if filtro is None:
        return Consulta()
    if isinstance(filtro, Consulta):
        return filtro
    if isinstance(filtro, dict):
        return Consulta(
            condiciones=[Condicion(campo, Operador.IGUAL, valor) for campo, valor in filtro.items()]
        )
    raise TypeError(f"filtro debe ser dict o Consulta, recibido: {type(filtro).__name__}")


def siguiente_cursor(consulta: Consulta, registros: list[dict[str, Any]]) -> Any | None:
    """Valor de cursor para pedir la página siguiente (o None si no hay más).

    Devuelve el valor del campo de orden del último registro recibido,
    listo para pasarlo a `Consulta.desde_cursor()`. Si la página vino
    vacía, devuelve None (no hay más resultados). Quien la use decide si
    hubo más páginas comparando el tamaño de `registros` con el `limite`
    pedido, ya que esta función no conoce el límite efectivo.
    """
    if consulta.ordenar_por is None or not registros:
        return None
    return registros[-1].get(consulta.ordenar_por.campo)
