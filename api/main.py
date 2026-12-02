"""
Expone el conector universal como un servicio HTTP con FastAPI, para
que aplicaciones que no estén en Python (una app móvil, un frontend,
otro backend) también puedan usarlo.

Ejecutar en desarrollo:
    uvicorn api.main:app --reload --port 8000

Endpoints:
    GET    /salud                                   → estado de todas las conexiones (no requiere API key)
    POST   /{base}/{coleccion}/buscar                → body: {"filtro": {...}}
    POST   /{base}/{coleccion}                       → body: {"datos": {...}}         (insertar)
    PUT    /{base}/{coleccion}                        → body: {"filtro": {...}, "datos": {...}} (actualizar)
    DELETE /{base}/{coleccion}                        → body: {"filtro": {...}}        (eliminar)

Fase 4 (seguridad): todos los endpoints que tocan una base requieren el
header `X-API-Key`, y cada cliente solo puede hacer lo que su entrada en
`config/clientes.yaml` permite (qué bases, qué tablas, qué operaciones).
Además hay un límite de peticiones por minuto por cliente, y las
operaciones de escritura/eliminación quedan en el log de auditoría.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

from universal_db import GestorBases
from universal_db.auditoria import registrar_escritura
from universal_db.auth import Cliente, ControlAcceso
from universal_db.exceptions import (
    ErrorConectorDB,
    ErrorDeAutenticacion,
    ErrorDePermiso,
)
from universal_db.logging_config import configurar_logging
from universal_db.rate_limit import LimitadorPeticiones
from universal_db.redaccion import AdaptadorConRedaccion

configurar_logging()

app = FastAPI(
    title="Conector Universal de Bases de Datos",
    description="API para consultar varias bases de datos (SQL, Mongo, Firebase, Redis) con una sola interfaz.",
    version="0.1.0",
)

gestor = GestorBases()
control_acceso: ControlAcceso | None = None
limitador = LimitadorPeticiones(peticiones_por_minuto=int(os.environ.get("RATE_LIMIT_POR_MINUTO", "60")))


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


@app.get("/salud")
def salud():
    # Deliberadamente sin autenticación: es el endpoint que usa el propio
    # orquestador (Docker/Kubernetes) para saber si la app sigue viva, y
    # no expone datos de ninguna base, solo True/False por nombre.
    return gestor.probar_todas()


@app.post("/{base}/{coleccion}/buscar")
def buscar(base: str, coleccion: str, body: FiltroBody, cliente: Cliente = Depends(autenticar)):
    _autorizar(cliente, base, coleccion, "buscar")
    adaptador = _obtener_adaptador(base)
    try:
        return adaptador.buscar(coleccion, body.filtro)
    except ErrorConectorDB as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.post("/{base}/{coleccion}")
def insertar(base: str, coleccion: str, body: InsertarBody, cliente: Cliente = Depends(autenticar)):
    _autorizar(cliente, base, coleccion, "insertar")
    adaptador = _obtener_adaptador(base)
    try:
        id_creado = adaptador.insertar(coleccion, body.datos)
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
def actualizar(base: str, coleccion: str, body: ActualizarBody, cliente: Cliente = Depends(autenticar)):
    _autorizar(cliente, base, coleccion, "actualizar")
    adaptador = _obtener_adaptador(base)
    try:
        modificados = adaptador.actualizar(coleccion, body.filtro, body.datos)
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
def eliminar(base: str, coleccion: str, body: FiltroBody, cliente: Cliente = Depends(autenticar)):
    _autorizar(cliente, base, coleccion, "eliminar")
    adaptador = _obtener_adaptador(base)
    try:
        eliminados = adaptador.eliminar(coleccion, body.filtro)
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
