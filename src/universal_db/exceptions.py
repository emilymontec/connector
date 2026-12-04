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


class ErrorDeSeguridad(ErrorConectorDB):
    """Un nombre de tabla/columna no cumple el formato permitido.

    Se lanza en vez de dejar pasar el valor tal cual al motor: nombres de
    tabla/columna no se pueden parametrizar como los valores normales, así
    que si vienen de afuera (por ejemplo, de la URL o el body de la API
    HTTP) hay que validarlos contra un patrón seguro antes de usarlos.
    """


class ErrorDeAutenticacion(ErrorConectorDB):
    """La API key/credencial no es válida o no vino en la petición."""


class ErrorDePermiso(ErrorConectorDB):
    """El cliente autenticado no tiene permiso para esta operación."""


class ErrorLimiteDePeticionesExcedido(ErrorConectorDB):
    """El cliente superó su límite de peticiones por minuto (rate limit)."""


class ErrorDeTransaccionNoSoportada(ErrorConectorDB):
    """Este adaptador no ofrece transacciones reales multi-operación.

    Una "transacción real" (`gestor.transaccion(nombre)`) solo tiene
    sentido dentro de UN motor que la soporte de verdad (hoy, SQL vía
    SQLAlchemy). Para coordinar escrituras que cruzan VARIAS bases,
    usa `Saga` (`saga.py`): no da atomicidad real, pero deshace en
    orden inverso lo que ya se completó si un paso falla.
    """


class ErrorDeSagaTiempoExcedido(ErrorConectorDB):
    """Un paso de la Saga superó su `tiempo_max_segundos` (incluyendo reintentos)."""


class ErrorDeValidacion(ErrorConectorDB):
    """Los datos no cumplen el esquema registrado para esta tabla/colección (Fase 6).

    Se lanza ANTES de tocar la base — ver `AdaptadorConEsquema` en
    `esquema.py`. El mensaje siempre nombra el campo y el problema
    concreto (nunca solo "datos inválidos"), para que se pueda corregir
    sin tener que adivinar.
    """
