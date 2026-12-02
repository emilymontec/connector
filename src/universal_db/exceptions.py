"""Excepciones propias del conector universal."""


class ErrorConectorDB(Exception):
    """Error base para todo lo relacionado con el conector."""


class BaseDeDatosNoRegistrada(ErrorConectorDB):
    """Se pidió una base de datos que no fue registrada en el gestor."""


class TipoDeBaseNoSoportado(ErrorConectorDB):
    """El 'tipo' indicado en la configuración no tiene adaptador."""


class ErrorDeConexion(ErrorConectorDB):
    """No fue posible conectar con la base de datos."""


class ErrorDeConfiguracion(ErrorConectorDB):
    """Falta un dato obligatorio en la configuración (.env o YAML)."""


class OperadorNoSoportado(ErrorConectorDB):
    """La Consulta pide un operador que este adaptador/motor no puede ejecutar.

    Por ejemplo: `contiene` en Redis, o en un motor que no tiene forma
    razonable de hacer búsqueda de subcadena sin traer todo a memoria.
    """


class ErrorDeConsulta(ErrorConectorDB):
    """La Consulta está mal formada (no es que el motor no la soporte).

    Por ejemplo: pedir paginación por cursor sin haber definido un orden,
    o combinar `desde` (OFFSET) con `cursor` en la misma consulta.
    """
