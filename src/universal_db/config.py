"""
Carga la configuración de todas las bases de datos desde un archivo
YAML, resolviendo las variables de entorno que aparezcan como
${NOMBRE_VARIABLE} (esas variables normalmente viven en un .env).

Así las credenciales reales nunca quedan escritas en el YAML, que sí
se puede subir a Git.
"""

import os
import re
import yaml
from dotenv import load_dotenv

from .exceptions import ErrorDeConfiguracion

PATRON_VARIABLE = re.compile(r"\$\{([A-Za-z0-9_]+)\}")


def _resolver_variables(valor):
    """Reemplaza ${VAR} por el valor real tomado de las variables de entorno."""
    if isinstance(valor, str):
        def reemplazar(match):
            nombre = match.group(1)
            resuelto = os.environ.get(nombre)
            if resuelto is None:
                raise ErrorDeConfiguracion(
                    f"La variable de entorno '{nombre}' no está definida (revisa tu .env)"
                )
            return resuelto
        return PATRON_VARIABLE.sub(reemplazar, valor)

    if isinstance(valor, dict):
        return {clave: _resolver_variables(v) for clave, v in valor.items()}

    if isinstance(valor, list):
        return [_resolver_variables(v) for v in valor]

    return valor


def cargar_configuracion(ruta_yaml: str = "config/databases.yaml", ruta_env: str = ".env") -> dict:
    """Devuelve un diccionario {nombre_base: config_resuelta} listo para el factory."""
    load_dotenv(ruta_env, override=False)

    if not os.path.exists(ruta_yaml):
        raise ErrorDeConfiguracion(f"No se encontró el archivo de configuración: {ruta_yaml}")

    with open(ruta_yaml, "r", encoding="utf-8") as archivo:
        contenido = yaml.safe_load(archivo) or {}

    bases = contenido.get("bases_datos", {})
    if not bases:
        raise ErrorDeConfiguracion("El YAML no tiene ninguna base registrada bajo 'bases_datos'")

    return _resolver_variables(bases)
