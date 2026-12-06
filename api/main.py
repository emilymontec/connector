"""
Expone el conector universal como un servicio HTTP con FastAPI, para
que aplicaciones que no estén en Python (una app móvil, un frontend,
otro backend) también puedan usarlo.

Ejecutar en desarrollo:
    uvicorn api.main:app --reload --port 8000

Endpoints:
    GET    /salud/viva                                → liveness: el proceso responde (no toca bases, no requiere API key)
    GET    /salud/lista                               → readiness: estado real de cada base (no requiere API key)
    GET    /salud                                      → alias de /salud/lista (compatibilidad con versiones previas)
    GET    /metricas                                   → métricas en formato Prometheus (no requiere API key)
    POST   /{base}/{coleccion}/buscar                → body: {"filtro": {...}}
    POST   /{base}/{coleccion}                       → body: {"datos": {...}}         (insertar)
    PUT    /{base}/{coleccion}                        → body: {"filtro": {...}, "datos": {...}} (actualizar)
    DELETE /{base}/{coleccion}                        → body: {"filtro": {...}}        (eliminar)
    POST   /{base}/{coleccion}/lote                   → body: {"lista_de_datos": [...]}           (insertar_muchos)
    PUT    /{base}/{coleccion}/lote                   → body: {"actualizaciones": [[filtro, datos], ...]} (actualizar_muchos)
    POST   /{base}/{coleccion}/upsert                 → body: {"filtro": {...}, "datos": {...}}   (upsert)

Fase 4 (seguridad): todos los endpoints que tocan una base requieren el
header `X-API-Key`, y cada cliente solo puede hacer lo que su entrada en
`config/clientes.yaml` permite (qué bases, qué tablas, qué operaciones).
Además hay un límite de peticiones por minuto por cliente, y las
operaciones de escritura/eliminación quedan en el log de auditoría.

Fase 5: cualquier endpoint de escritura acepta el header opcional
`Idempotency-Key`. Si la base tiene un bloque `idempotencia` en su YAML
(ver `factory.py`), un reintento con la MISMA clave devuelve el
resultado de la primera vez sin repetir la operación; si la base no
tiene idempotencia configurada, el header simplemente se ignora (no es
un error pedirlo donde no está disponible).

Fase 7 (observabilidad):
  - Cada petición recibe un `request_id` (se reutiliza el header
    `X-Request-ID` si el cliente ya mandó uno, o se genera un `uuid4`
    nuevo) que queda en la respuesta (mismo header) y en TODAS las
    líneas de log que esa petición genere — incluyendo las de
    adaptadores internos, gracias al filtro de `logging_config.py`.
  - `/metricas` expone contadores/histogramas de Prometheus por base,
    operación y resultado (ver `observabilidad.py`).
  - Si `opentelemetry-instrumentation-fastapi` está instalado, cada
    petición HTTP abre un span que contiene anidados los spans de cada
    operación de base que haga esa petición — una traza completa se
    puede seguir de principio a fin.
"""

import inspect
import os
import sys
import time
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel

from universal_db import GestorBases
from universal_db.auditoria import registrar_escritura
from universal_db.auth import Cliente, ControlAcceso
from universal_db.exceptions import (
    ErrorConectorDB,
    ErrorDeAutenticacion,
    ErrorDePermiso,
)
from universal_db.logging_config import configurar_logging, establecer_id_peticion, restablecer_id_peticion
from universal_db.observabilidad import configurar_observabilidad
from universal_db.rate_limit import LimitadorPeticiones
from universal_db.redaccion import AdaptadorConRedaccion

configurar_logging()
configurar_observabilidad()

app = FastAPI(
    title="Conector Universal de Bases de Datos",
    description="API para consultar varias bases de datos (SQL, Mongo, Firebase, Redis) con una sola interfaz.",
    version="0.1.0",
)

try:
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    FastAPIInstrumentor.instrument_app(app)
except ImportError:
    # Opcional: sin este paquete, los spans de cada operación de base
    # igual se crean (ver observabilidad.py), solo que no quedan
    # anidados dentro de un span de la petición HTTP en sí.
    pass

gestor = GestorBases()
control_acceso: ControlAcceso | None = None
limitador = LimitadorPeticiones(peticiones_por_minuto=int(os.environ.get("RATE_LIMIT_POR_MINUTO", "60")))


@app.middleware("http")
async def middleware_request_id(request: Request, call_next):
    """Fase 7: fija un `request_id` para toda la petición y lo devuelve en la respuesta.

    Se reutiliza el header `X-Request-ID` si el cliente ya mandó uno
    (útil cuando hay un API gateway o balanceador por delante que ya
    genera uno), o se genera un `uuid4` nuevo si no.
    """
    id_peticion = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    token = establecer_id_peticion(id_peticion)
    try:
        respuesta = await call_next(request)
    finally:
        restablecer_id_peticion(token)
    respuesta.headers["X-Request-ID"] = id_peticion
    return respuesta


@app.on_event("startup")
def al_iniciar():
    global control_acceso
    gestor.cargar_desde_config(
        ruta_yaml=os.environ.get("RUTA_CONFIG_YAML", "config/databases.yaml"),
        ruta_env=os.environ.get("RUTA_ENV", ".env"),
    )
    control_acceso = ControlAcceso.desde_config(
        ruta_yaml=os.environ.get("RUTA_CONFIG_CLIENTES", "config/clientes.yaml"),
        ruta_env=os.environ.get("RUTA_ENV", ".env"),
    )


@app.on_event("shutdown")
def al_apagar():
    gestor.cerrar_todas()


class FiltroBody(BaseModel):
    filtro: dict = {}


class InsertarBody(BaseModel):
    datos: dict


class ActualizarBody(BaseModel):
    filtro: dict
    datos: dict


class InsertarMuchosBody(BaseModel):
    lista_de_datos: list[dict]


class ActualizarMuchosBody(BaseModel):
    # Cada entrada es [filtro, datos]; una lista de 2 elementos en vez de
    # una tupla porque así es como llega un array JSON.
    actualizaciones: list[list[dict]]


class UpsertBody(BaseModel):
    filtro: dict
    datos: dict


def _llamar_con_clave_opcional(funcion, *args, clave_idempotencia: str | None, **kwargs):
    """Pasa `clave_idempotencia` solo si la base la soporta (tiene `idempotencia` configurada).

    Comprueba la firma de `funcion` con `inspect` ANTES de llamarla, en
    vez de intentar con el kwarg y recurrir a un `except TypeError` si
    falla: si la operación tuviera un bug real que lanza TypeError por
    otra razón, ese fallback la ejecutaría una segunda vez sin querer —
    justo lo que la idempotencia existe para evitar.
    """
    if clave_idempotencia is not None and "clave_idempotencia" in inspect.signature(funcion).parameters:
        return funcion(*args, **kwargs, clave_idempotencia=clave_idempotencia)
    return funcion(*args, **kwargs)


def _obtener_adaptador(base: str):
    try:
        return gestor.obtener(base)
    except ErrorConectorDB as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


def _campos_sensibles_de(adaptador) -> frozenset[str]:
    """Si el adaptador está envuelto en redacción, sus campos sensibles; si no, vacío."""
    actual = adaptador
    while hasattr(actual, "adaptador"):  # desenrolla envoltorios (caché, redacción...)
        if isinstance(actual, AdaptadorConRedaccion):
            return actual.campos_sensibles
        actual = actual.adaptador
    return frozenset()


def autenticar(x_api_key: str | None = Header(default=None)) -> Cliente:
    """Dependencia de FastAPI: valida la API key y aplica el rate limit.

    Se valida la API key ANTES del rate limit a propósito: así el
    contador de peticiones es por cliente identificado, no por string
    arbitrario que alguien mande en el header (que sería fácil de evadir
    mandando una clave distinta en cada petición).
    """
    if control_acceso is None:  # pragma: no cover - solo pasa si el startup no corrió
        raise HTTPException(status_code=503, detail="El servicio todavía no terminó de iniciar.")
    try:
        cliente = control_acceso.autenticar(x_api_key)
    except ErrorDeAutenticacion as error:
        raise HTTPException(status_code=401, detail=str(error)) from error

    if not limitador.permitir(cliente.id):
        raise HTTPException(status_code=429, detail="Límite de peticiones por minuto excedido.")

    return cliente


def _autorizar(cliente: Cliente, base: str, tabla: str, operacion: str) -> None:
    try:
        cliente.autorizar(base, tabla, operacion)
    except ErrorDePermiso as error:
        raise HTTPException(status_code=403, detail=str(error)) from error


@app.get("/salud/viva")
def salud_viva():
    """Liveness: el proceso responde. NO toca ninguna base — si esto falla, hay que reiniciar el proceso.

    Un orquestador (Docker/Kubernetes) usa esto para decidir si el
    contenedor está "colgado" y necesita reiniciarse, sin importar si
    las bases de datos están arriba o no (eso es `/salud/lista`).
    """
    return {"vivo": True}


@app.get("/salud/lista")
def salud_lista(response: Response):
    """Readiness: estado real de cada base. Si alguna falla, responde 503.

    Un orquestador usa esto para decidir si el proceso puede recibir
    tráfico ahora mismo — a diferencia de liveness, esto SÍ puede fallar
    temporalmente (una base reiniciando) sin que haga falta reiniciar
    el proceso en sí.
    """
    estado = gestor.probar_todas()
    if not all(estado.values()):
        response.status_code = 503
    return estado


@app.get("/salud")
def salud(response: Response):
    """Alias de `/salud/lista`, por compatibilidad con versiones previas de esta API."""
    return salud_lista(response)


@app.get("/metricas")
def metricas():
    """Métricas en formato Prometheus (Fase 7): apunta tu Prometheus a esta ruta.

    Deliberadamente sin autenticación, igual que `/salud`: es un
    endpoint operativo (lo scrapea Prometheus, no un cliente de datos),
    y no expone valores de filas — solo contadores y latencias
    agregadas por base/operación. Si tu red exige protegerlo igual,
    hazlo a nivel de red (firewall/NetworkPolicy), no con las API keys
    de clientes de datos.
    """
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/{base}/{coleccion}/buscar")
def buscar(base: str, coleccion: str, body: FiltroBody, cliente: Cliente = Depends(autenticar)):
    _autorizar(cliente, base, coleccion, "buscar")
    adaptador = _obtener_adaptador(base)
    try:
        return adaptador.buscar(coleccion, body.filtro)
    except ErrorConectorDB as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.post("/{base}/{coleccion}")
def insertar(
    base: str,
    coleccion: str,
    body: InsertarBody,
    cliente: Cliente = Depends(autenticar),
    idempotency_key: str | None = Header(default=None),
):
    _autorizar(cliente, base, coleccion, "insertar")
    adaptador = _obtener_adaptador(base)
    try:
        id_creado = _llamar_con_clave_opcional(
            adaptador.insertar, coleccion, body.datos, clave_idempotencia=idempotency_key
        )
    except ErrorConectorDB as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    registrar_escritura(
        cliente_id=cliente.id,
        operacion="insertar",
        base=base,
        tabla=coleccion,
        datos=body.datos,
        resultado={"id": id_creado},
        campos_sensibles=_campos_sensibles_de(adaptador),
    )
    return {"id": id_creado}


@app.put("/{base}/{coleccion}")
def actualizar(
    base: str,
    coleccion: str,
    body: ActualizarBody,
    cliente: Cliente = Depends(autenticar),
    idempotency_key: str | None = Header(default=None),
):
    _autorizar(cliente, base, coleccion, "actualizar")
    adaptador = _obtener_adaptador(base)
    try:
        modificados = _llamar_con_clave_opcional(
            adaptador.actualizar, coleccion, body.filtro, body.datos, clave_idempotencia=idempotency_key
        )
    except ErrorConectorDB as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    registrar_escritura(
        cliente_id=cliente.id,
        operacion="actualizar",
        base=base,
        tabla=coleccion,
        filtro=body.filtro,
        datos=body.datos,
        resultado={"modificados": modificados},
        campos_sensibles=_campos_sensibles_de(adaptador),
    )
    return {"modificados": modificados}


@app.delete("/{base}/{coleccion}")
def eliminar(
    base: str,
    coleccion: str,
    body: FiltroBody,
    cliente: Cliente = Depends(autenticar),
    idempotency_key: str | None = Header(default=None),
):
    _autorizar(cliente, base, coleccion, "eliminar")
    adaptador = _obtener_adaptador(base)
    try:
        eliminados = _llamar_con_clave_opcional(
            adaptador.eliminar, coleccion, body.filtro, clave_idempotencia=idempotency_key
        )
    except ErrorConectorDB as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    registrar_escritura(
        cliente_id=cliente.id,
        operacion="eliminar",
        base=base,
        tabla=coleccion,
        filtro=body.filtro,
        resultado={"eliminados": eliminados},
        campos_sensibles=_campos_sensibles_de(adaptador),
    )
    return {"eliminados": eliminados}


@app.post("/{base}/{coleccion}/lote")
def insertar_muchos(
    base: str,
    coleccion: str,
    body: InsertarMuchosBody,
    cliente: Cliente = Depends(autenticar),
    idempotency_key: str | None = Header(default=None),
):
    _autorizar(cliente, base, coleccion, "insertar")
    adaptador = _obtener_adaptador(base)
    try:
        ids = _llamar_con_clave_opcional(
            adaptador.insertar_muchos, coleccion, body.lista_de_datos, clave_idempotencia=idempotency_key
        )
    except ErrorConectorDB as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    registrar_escritura(
        cliente_id=cliente.id,
        operacion="insertar_muchos",
        base=base,
        tabla=coleccion,
        resultado={"ids": ids, "cantidad": len(ids)},
        campos_sensibles=_campos_sensibles_de(adaptador),
    )
    return {"ids": ids}


@app.put("/{base}/{coleccion}/lote")
def actualizar_muchos(
    base: str,
    coleccion: str,
    body: ActualizarMuchosBody,
    cliente: Cliente = Depends(autenticar),
    idempotency_key: str | None = Header(default=None),
):
    _autorizar(cliente, base, coleccion, "actualizar")
    adaptador = _obtener_adaptador(base)
    pares = [(par[0], par[1]) for par in body.actualizaciones]
    try:
        total = _llamar_con_clave_opcional(
            adaptador.actualizar_muchos, coleccion, pares, clave_idempotencia=idempotency_key
        )
    except ErrorConectorDB as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    registrar_escritura(
        cliente_id=cliente.id,
        operacion="actualizar_muchos",
        base=base,
        tabla=coleccion,
        resultado={"modificados": total},
        campos_sensibles=_campos_sensibles_de(adaptador),
    )
    return {"modificados": total}


@app.post("/{base}/{coleccion}/upsert")
def upsert(
    base: str,
    coleccion: str,
    body: UpsertBody,
    cliente: Cliente = Depends(autenticar),
    idempotency_key: str | None = Header(default=None),
):
    # upsert() puede terminar insertando O actualizando según si el
    # registro ya existe, y eso no se sabe hasta ejecutarlo: se exigen
    # AMBOS permisos para no dejar un hueco por el que un cliente con
    # solo "actualizar" termine creando registros que no debería poder
    # crear (o uno con solo "insertar" termine modificando existentes).
    _autorizar(cliente, base, coleccion, "insertar")
    _autorizar(cliente, base, coleccion, "actualizar")
    adaptador = _obtener_adaptador(base)
    try:
        resultado = _llamar_con_clave_opcional(
            adaptador.upsert, coleccion, body.filtro, body.datos, clave_idempotencia=idempotency_key
        )
    except ErrorConectorDB as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    registrar_escritura(
        cliente_id=cliente.id,
        operacion=f"upsert:{resultado.operacion}",
        base=base,
        tabla=coleccion,
        filtro=body.filtro,
        datos=body.datos,
        resultado={"operacion": resultado.operacion, "id": resultado.id, "modificados": resultado.modificados},
        campos_sensibles=_campos_sensibles_de(adaptador),
    )
    return {"operacion": resultado.operacion, "id": resultado.id, "modificados": resultado.modificados}
