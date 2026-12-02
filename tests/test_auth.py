"""
Pruebas de autenticación por API key y permisos por cliente (Fase 4).
No requieren Docker ni archivos reales: `cargar_clientes` se prueba
aparte, con un YAML temporal.
"""

import pytest

from universal_db.auth import Cliente, ControlAcceso, PermisoBase, cargar_clientes
from universal_db.exceptions import ErrorDeAutenticacion, ErrorDeConfiguracion, ErrorDePermiso


def _cliente(nombre, api_key, permisos=None):
    return Cliente(id=nombre, api_key=api_key, permisos=permisos or {})


# --- PermisoBase -------------------------------------------------------------


def test_permiso_con_tabla_especifica():
    permiso = PermisoBase(tablas=frozenset({"pedidos"}), operaciones=frozenset({"buscar"}))
    assert permiso.permite("pedidos", "buscar") is True
    assert permiso.permite("clientes", "buscar") is False
    assert permiso.permite("pedidos", "eliminar") is False


def test_permiso_con_todas_las_tablas():
    permiso = PermisoBase(tablas="*", operaciones=frozenset({"buscar"}))
    assert permiso.permite("cualquier_tabla", "buscar") is True
    assert permiso.permite("cualquier_tabla", "insertar") is False


# --- Cliente.autorizar -------------------------------------------------------


def test_cliente_autoriza_lo_permitido():
    permiso = PermisoBase(tablas=frozenset({"pedidos"}), operaciones=frozenset({"buscar"}))
    cliente = _cliente("app", "clave", {"ventas": permiso})
    cliente.autorizar("ventas", "pedidos", "buscar")  # no debe lanzar


def test_cliente_rechaza_base_no_autorizada():
    cliente = _cliente("app", "clave", {})
    with pytest.raises(ErrorDePermiso):
        cliente.autorizar("ventas", "pedidos", "buscar")


def test_cliente_rechaza_operacion_no_autorizada():
    permiso = PermisoBase(tablas="*", operaciones=frozenset({"buscar"}))
    cliente = _cliente("app", "clave", {"ventas": permiso})
    with pytest.raises(ErrorDePermiso):
        cliente.autorizar("ventas", "pedidos", "eliminar")


# --- ControlAcceso.autenticar -------------------------------------------------


def test_autenticar_con_api_key_valida():
    cliente = _cliente("app", "clave-correcta")
    control = ControlAcceso({"app": cliente})
    assert control.autenticar("clave-correcta") is cliente


def test_autenticar_con_api_key_invalida():
    control = ControlAcceso({"app": _cliente("app", "clave-correcta")})
    with pytest.raises(ErrorDeAutenticacion):
        control.autenticar("clave-incorrecta")


def test_autenticar_sin_api_key():
    control = ControlAcceso({"app": _cliente("app", "clave-correcta")})
    with pytest.raises(ErrorDeAutenticacion):
        control.autenticar(None)
    with pytest.raises(ErrorDeAutenticacion):
        control.autenticar("")


# --- cargar_clientes (YAML + .env) -------------------------------------------


def test_cargar_clientes_resuelve_variables_de_entorno(tmp_path, monkeypatch):
    monkeypatch.setenv("API_KEY_APP", "clave-secreta-123")
    yaml_clientes = tmp_path / "clientes.yaml"
    yaml_clientes.write_text(
        """
        clientes:
          app:
            api_key: ${API_KEY_APP}
            permisos:
              ventas:
                tablas: [pedidos]
                operaciones: [buscar, insertar]
        """
    )
    clientes = cargar_clientes(str(yaml_clientes), ruta_env="no_existe.env")
    assert clientes["app"].api_key == "clave-secreta-123"
    assert clientes["app"].permisos["ventas"].tablas == frozenset({"pedidos"})
    assert clientes["app"].permisos["ventas"].operaciones == frozenset({"buscar", "insertar"})


def test_cargar_clientes_sin_api_key_lanza_error(tmp_path):
    yaml_clientes = tmp_path / "clientes.yaml"
    yaml_clientes.write_text("clientes:\n  app:\n    permisos: {}\n")
    with pytest.raises(ErrorDeConfiguracion):
        cargar_clientes(str(yaml_clientes), ruta_env="no_existe.env")


def test_cargar_clientes_con_operacion_desconocida_lanza_error(tmp_path, monkeypatch):
    monkeypatch.setenv("API_KEY_APP", "x")
    yaml_clientes = tmp_path / "clientes.yaml"
    yaml_clientes.write_text(
        """
        clientes:
          app:
            api_key: ${API_KEY_APP}
            permisos:
              ventas:
                tablas: "*"
                operaciones: [volar]
        """
    )
    with pytest.raises(ErrorDeConfiguracion):
        cargar_clientes(str(yaml_clientes), ruta_env="no_existe.env")


def test_cargar_clientes_archivo_inexistente():
    with pytest.raises(ErrorDeConfiguracion):
        cargar_clientes("no_existe.yaml", ruta_env="no_existe.env")


def test_control_acceso_desde_config(tmp_path, monkeypatch):
    monkeypatch.setenv("API_KEY_APP", "clave-123")
    yaml_clientes = tmp_path / "clientes.yaml"
    yaml_clientes.write_text(
        """
        clientes:
          app:
            api_key: ${API_KEY_APP}
            permisos:
              ventas:
                tablas: "*"
                operaciones: [buscar]
        """
    )
    control = ControlAcceso.desde_config(str(yaml_clientes), ruta_env="no_existe.env")
    cliente = control.autenticar("clave-123")
    assert cliente.id == "app"
    cliente.autorizar("ventas", "pedidos", "buscar")
