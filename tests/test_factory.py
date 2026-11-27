"""
Pruebas del factory: solo revisan que elija el adaptador correcto y
que lance errores claros si falta configuración, sin conectar de
verdad a ninguna base (eso se prueba en test_adapters.py).
"""

import sys
import os
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from universal_db.factory import FabricaAdaptadores
from universal_db.exceptions import TipoDeBaseNoSoportado, ErrorDeConfiguracion


def test_tipo_no_soportado_lanza_error():
    with pytest.raises(TipoDeBaseNoSoportado):
        FabricaAdaptadores.crear("rara", {"tipo": "cassandra"})


def test_falta_tipo_lanza_error_de_configuracion():
    with pytest.raises(ErrorDeConfiguracion):
        FabricaAdaptadores.crear("sin_tipo", {"url": "algo"})


def test_mongo_sin_base_lanza_error_de_configuracion():
    with pytest.raises(ErrorDeConfiguracion):
        FabricaAdaptadores.crear("logs", {"tipo": "mongodb", "url": "mongodb://localhost"})


def test_postgres_sin_url_lanza_error_de_configuracion():
    with pytest.raises(ErrorDeConfiguracion):
        FabricaAdaptadores.crear("ventas", {"tipo": "postgresql"})


def test_redis_sin_url_lanza_error_de_configuracion():
    with pytest.raises(ErrorDeConfiguracion):
        FabricaAdaptadores.crear("cache_sesiones", {"tipo": "redis"})
