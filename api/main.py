"""
Expone el conector universal como un servicio HTTP con FastAPI, para
que aplicaciones que no estén en Python (una app móvil, un frontend,
otro backend) también puedan usarlo.

Ejecutar en desarrollo:
    uvicorn api.main:app --reload --port 8000

Endpoints:
    GET    /salud                                   → estado de todas las conexiones
    POST   /{base}/{coleccion}/buscar                → body: {"filtro": {...}}
    POST   /{base}/{coleccion}                       → body: {"datos": {...}}         (insertar)
    PUT    /{base}/{coleccion}                        → body: {"filtro": {...}, "datos": {...}} (actualizar)
    DELETE /{base}/{coleccion}                        → body: {"filtro": {...}}        (eliminar)
"""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from universal_db import GestorBases
from universal_db.exceptions import ErrorConectorDB
from universal_db.logging_config import configurar_logging

configurar_logging()

app = FastAPI(
    title="Conector Universal de Bases de Datos",
    description="API para consultar varias bases de datos (SQL, Mongo, Firebase, Redis) con una sola interfaz.",
    version="0.1.0",
)

gestor = GestorBases()


@app.on_event("startup")
def al_iniciar():
    gestor.cargar_desde_config(
        ruta_yaml=os.environ.get("RUTA_CONFIG_YAML", "config/databases.yaml"),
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
        raise HTTPException(status_code=404, detail=str(error))


@app.get("/salud")
def salud():
    return gestor.probar_todas()


@app.post("/{base}/{coleccion}/buscar")
def buscar(base: str, coleccion: str, body: FiltroBody):
    adaptador = _obtener_adaptador(base)
    try:
        return adaptador.buscar(coleccion, body.filtro)
    except ErrorConectorDB as error:
        raise HTTPException(status_code=400, detail=str(error))


@app.post("/{base}/{coleccion}")
def insertar(base: str, coleccion: str, body: InsertarBody):
    adaptador = _obtener_adaptador(base)
    try:
        id_creado = adaptador.insertar(coleccion, body.datos)
        return {"id": id_creado}
    except ErrorConectorDB as error:
        raise HTTPException(status_code=400, detail=str(error))


@app.put("/{base}/{coleccion}")
def actualizar(base: str, coleccion: str, body: ActualizarBody):
    adaptador = _obtener_adaptador(base)
    try:
        modificados = adaptador.actualizar(coleccion, body.filtro, body.datos)
        return {"modificados": modificados}
    except ErrorConectorDB as error:
        raise HTTPException(status_code=400, detail=str(error))


@app.delete("/{base}/{coleccion}")
def eliminar(base: str, coleccion: str, body: FiltroBody):
    adaptador = _obtener_adaptador(base)
    try:
        eliminados = adaptador.eliminar(coleccion, body.filtro)
        return {"eliminados": eliminados}
    except ErrorConectorDB as error:
        raise HTTPException(status_code=400, detail=str(error))
