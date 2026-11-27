"""
Adaptador para cualquier base de datos SQL soportada por SQLAlchemy:
PostgreSQL, MySQL/MariaDB, SQLite, SQL Server, etc.

Se usa un solo adaptador para todas porque SQLAlchemy ya resuelve las
diferencias de dialecto (comillas, tipos, parámetros...). Lo único que
cambia entre motores es la URL de conexión.
"""

from typing import Any

from sqlalchemy import Table, MetaData, create_engine, select, insert, update, delete, text
from sqlalchemy.engine import Engine

from ..base_adapter import AdaptadorBase
from ..exceptions import ErrorDeConexion


class AdaptadorSQL(AdaptadorBase):
    def __init__(self, url_conexion: str, pool_size: int = 5, echo: bool = False):
        try:
            self.motor: Engine = create_engine(url_conexion, pool_size=pool_size, echo=echo)
            # Conexión de prueba inmediata para fallar rápido si algo está mal.
            with self.motor.connect():
                pass
        except Exception as error:
            raise ErrorDeConexion(f"No se pudo conectar a la base SQL: {error}") from error

        self.metadata = MetaData()

    def _tabla(self, nombre_tabla: str) -> Table:
        # autoload_with refleja la estructura real de la tabla desde la BD,
        # así no hay que declarar modelos a mano para cada tabla.
        return Table(nombre_tabla, self.metadata, autoload_with=self.motor)

    def buscar(self, tabla_o_coleccion: str, filtro: dict[str, Any]) -> list[dict[str, Any]]:
        tabla = self._tabla(tabla_o_coleccion)
        consulta = select(tabla)
        for columna, valor in filtro.items():
            consulta = consulta.where(tabla.c[columna] == valor)

        with self.motor.connect() as conexion:
            filas = conexion.execute(consulta).mappings().all()
            return [dict(fila) for fila in filas]

    def insertar(self, tabla_o_coleccion: str, datos: dict[str, Any]) -> Any:
        tabla = self._tabla(tabla_o_coleccion)
        with self.motor.begin() as conexion:  # begin() hace commit automático si no hay errores
            resultado = conexion.execute(insert(tabla).values(**datos))
            # inserted_primary_key existe si la tabla tiene llave primaria autogenerada
            claves = resultado.inserted_primary_key
            return claves[0] if claves else None

    def actualizar(self, tabla_o_coleccion: str, filtro: dict[str, Any], datos: dict[str, Any]) -> int:
        tabla = self._tabla(tabla_o_coleccion)
        sentencia = update(tabla).values(**datos)
        for columna, valor in filtro.items():
            sentencia = sentencia.where(tabla.c[columna] == valor)

        with self.motor.begin() as conexion:
            resultado = conexion.execute(sentencia)
            return resultado.rowcount

    def eliminar(self, tabla_o_coleccion: str, filtro: dict[str, Any]) -> int:
        tabla = self._tabla(tabla_o_coleccion)
        sentencia = delete(tabla)
        for columna, valor in filtro.items():
            sentencia = sentencia.where(tabla.c[columna] == valor)

        with self.motor.begin() as conexion:
            resultado = conexion.execute(sentencia)
            return resultado.rowcount

    def probar_conexion(self) -> bool:
        try:
            with self.motor.connect() as conexion:
                conexion.execute(text("SELECT 1"))
            return True
        except Exception:
            return False

    def cerrar(self) -> None:
        self.motor.dispose()
