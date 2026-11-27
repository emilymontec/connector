# Conector Universal de Bases de Datos

Librería en Python que permite conectar **cualquier base de datos**
(PostgreSQL, MySQL, SQLite, MongoDB, Firebase, y cualquier motor SQL
soportado por SQLAlchemy) a una app con una **única forma de llamar**:
`buscar`, `insertar`, `actualizar`, `eliminar`, sin importar el motor
real que haya detrás.

## 1. Arquitectura

```
tu app
  │
  ▼
GestorBases  ──► decide qué adaptador usar según el nombre ("ventas", "logs", "usuarios"...)
  │
  ├── AdaptadorSQL      (Postgres, MySQL, SQLite...) vía SQLAlchemy
  ├── AdaptadorMongo    (MongoDB) vía pymongo
  └── AdaptadorFirebase (Firestore) vía firebase-admin
```

- **`base_adapter.py`**: el contrato (interfaz) que cumplen todos los adaptadores.
- **`factory.py`**: lee la configuración y crea el adaptador correcto.
- **`manager.py` (`GestorBases`)**: guarda todas las conexiones abiertas y es lo único con lo que interactúa el resto de tu app.
- **`config.py`**: lee `config/databases.yaml` y reemplaza `${VARIABLE}` con lo que haya en tu `.env`.

## 2. Bases de datos soportadas

| Tipo (`tipo` en el YAML) | Motor real          | Adaptador             |
|---------------------------|---------------------|------------------------|
| `postgresql`               | PostgreSQL           | `AdaptadorSQL`         |
| `mysql`                    | MySQL / MariaDB      | `AdaptadorSQL`         |
| `sqlite`                   | SQLite               | `AdaptadorSQL`         |
| `mssql`, `oracle`           | SQL Server, Oracle   | `AdaptadorSQL`         |
| `mongodb`                   | MongoDB              | `AdaptadorMongo`       |
| `firebase`                  | Firestore            | `AdaptadorFirebase`    |
| `redis`                     | Redis (clave-valor)  | `AdaptadorRedis`       |

## 3. Instalación local

Requisitos: Python 3.11 o superior.

```bash
# 1. Clona o descomprime el proyecto, y entra a la carpeta
cd universal-db-connector

# 2. Crea un entorno virtual
python -m venv .venv
source .venv/bin/activate        # En Windows: .venv\Scripts\activate

# 3. Instala las dependencias
pip install -r requirements.txt

# 4. Copia los archivos de ejemplo y ajústalos con tus datos reales
cp .env.example .env
cp config/databases.example.yaml config/databases.yaml
```

Edita `.env` con tus credenciales reales y `config/databases.yaml` con
las bases que de verdad quieras conectar (puedes borrar las que no
uses).

### Probar sin tener Postgres/Mongo instalados

Si solo quieres probar el proyecto sin montar bases reales, usa SQLite
(no necesita servidor, es un archivo local). En `config/databases.yaml`:

```yaml
bases_datos:
  cache_local:
    tipo: sqlite
    url: sqlite:///./cache_local.db
```

### Ejecutar el ejemplo

```bash
python examples/ejemplo_basico.py
```

### Ejecutar las pruebas

```bash
pytest
```

Las pruebas en `tests/test_manager.py` y `tests/test_factory.py` no
necesitan ninguna base de datos real: usan un adaptador falso en
memoria para probar la lógica del gestor.

## 4. Guía de uso

```python
from universal_db import GestorBases

gestor = GestorBases()
gestor.cargar_desde_config("config/databases.yaml", ".env")

# Revisar que todo esté conectado
print(gestor.probar_todas())
# {'ventas': True, 'logs': True, 'usuarios': True}

# Buscar (mismo formato sin importar el motor)
pedidos = gestor.obtener("ventas").buscar("pedidos", {"estado": "pagado"})

# Insertar
id_nuevo = gestor.obtener("logs").insertar("eventos", {"tipo": "login", "usuario_id": 42})

# Actualizar
gestor.obtener("ventas").actualizar("pedidos", {"id": 10}, {"estado": "enviado"})

# Eliminar
gestor.obtener("logs").eliminar("eventos", {"tipo": "temporal"})

# Cerrar todas las conexiones al terminar (por ejemplo, al apagar la app)
gestor.cerrar_todas()
```

### Agregar una base de datos nueva (sin tocar código)

Solo edita `config/databases.yaml`:

```yaml
bases_datos:
  reportes:
    tipo: mysql
    url: ${MYSQL_REPORTES_URL}
```

Y agrega la variable correspondiente en `.env`. `GestorBases` la carga
automáticamente la próxima vez que llames `cargar_desde_config()`.

### Agregar un motor de base de datos nuevo (si no está en la lista)

1. Crea `src/universal_db/adapters/mi_adaptador.py` heredando de `AdaptadorBase` e implementando los 6 métodos.
2. Regístralo en `src/universal_db/adapters/__init__.py`.
3. Agrega una rama para ese `tipo` en `factory.py`.

## 5. Despliegue

### Opción A: Docker Compose (recomendada para probar todo junto)

Levanta Postgres, Mongo y la app en un solo comando:

```bash
docker compose up --build
```

Esto usa las variables ya definidas en `docker-compose.yml` (no
necesitas `.env` para este modo, aunque puedes seguir usando
`config/databases.yaml` montado como volumen).

### Opción B: Solo la imagen de la app, bases de datos externas

```bash
docker build -t conector-universal .
docker run --env-file .env -v $(pwd)/config:/app/config conector-universal
```

Útil cuando tus bases de datos ya existen en un servidor o en la nube
(por ejemplo, Render, Railway, Supabase, MongoDB Atlas, o Firebase) y
solo necesitas desplegar la app.

### Variables de entorno en producción

No subas `.env` ni `config/databases.yaml` con datos reales al
repositorio. En producción, define las variables directamente en la
plataforma de despliegue (paneles de Railway/Render/Heroku, secrets de
Docker, o variables de entorno del servidor) y sube solo los archivos
`.example`.

### Firebase en Docker

El archivo de credenciales de Firebase (`firebase-admin.json`) no debe
ir dentro de la imagen. Móntalo como volumen o como *secret*, nunca lo
copies con un `COPY` en el Dockerfile.

## 6. Resiliencia: reintentos automáticos

`AdaptadorMongo` y `AdaptadorFirebase` reintentan automáticamente (3
intentos, con espera creciente: 1s, 2s, 4s...) ante errores de red
momentáneos, usando el decorador `con_reintentos` de
`reintentos.py`. `AdaptadorSQL` no lo necesita porque SQLAlchemy ya
maneja su propio pool de conexiones.

Si quieres ajustar cuántos intentos hacer, edita el valor de
`intentos` donde se usa `@con_reintentos(...)` en cada adaptador.

## 7. Transacciones entre bases distintas (patrón Saga)

Cuando una operación necesita tocar dos bases diferentes (por
ejemplo, crear un pedido en Postgres y registrar un evento en Mongo),
no existe una transacción real que las una. Para eso está
`src/universal_db/saga.py`: un orquestador simple que ejecuta una
serie de pasos y, si alguno falla, deshace en orden inverso los que
ya se habían completado.

```python
from universal_db.saga import Saga, Paso

saga = Saga()
saga.agregar(Paso(
    nombre="crear_pedido",
    accion=lambda: gestor.obtener("ventas").insertar("pedidos", {"estado": "pendiente"}),
    compensacion=lambda id_pedido: gestor.obtener("ventas").eliminar("pedidos", {"id": id_pedido}),
))
saga.agregar(Paso(
    nombre="registrar_evento",
    accion=lambda: gestor.obtener("logs").insertar("eventos", {"tipo": "pedido_creado"}),
    compensacion=lambda id_evento: gestor.obtener("logs").eliminar("eventos", {"id": id_evento}),
))

resultados = saga.ejecutar()  # si "registrar_evento" falla, se deshace "crear_pedido" automáticamente
```

Si falla un paso, se lanza `ErrorDeSaga` con el nombre del paso que
falló y la lista de pasos que sí se lograron deshacer.

## 8. Exponerlo como servicio HTTP (FastAPI)

Si otra app (que no sea Python) necesita usar el conector, puedes
levantar la API incluida en `api/main.py`:

```bash
uvicorn api.main:app --reload --port 8000
```

Endpoints disponibles:

| Método | Ruta                              | Uso                                      |
|--------|------------------------------------|-------------------------------------------|
| GET    | `/salud`                            | Estado de todas las conexiones            |
| POST   | `/{base}/{coleccion}/buscar`        | Body: `{"filtro": {...}}`                 |
| POST   | `/{base}/{coleccion}`               | Body: `{"datos": {...}}` (insertar)       |
| PUT    | `/{base}/{coleccion}`               | Body: `{"filtro": {...}, "datos": {...}}` |
| DELETE | `/{base}/{coleccion}`               | Body: `{"filtro": {...}}`                 |

Ejemplo: `POST /ventas/pedidos/buscar` con `{"filtro": {"estado": "pagado"}}`.

## 9. Integración continua (CI)

El archivo `.github/workflows/tests.yml` corre `pytest` automáticamente
en cada `push` o `pull request`, en cualquier rama. No necesitas
configurar nada adicional: en cuanto subas el proyecto a GitHub, el
workflow se activa solo.

## 10. Logging y monitoreo (Sentry opcional)

`src/universal_db/logging_config.py` configura logs estructurados en
consola. Si defines `SENTRY_DSN` en tu `.env`, los errores también se
envían automáticamente a Sentry, sin cambiar nada más en el código.
Si no defines `SENTRY_DSN`, el proyecto sigue funcionando igual, solo
con logs en consola.

```python
from universal_db.logging_config import configurar_logging
configurar_logging(nivel="INFO")
```

## 11. Gestión de secretos en producción

El proyecto ya separa credenciales (`.env`) de estructura
(`databases.yaml`), que es justo lo que piden los gestores de
secretos en la nube (AWS Secrets Manager, GCP Secret Manager, Vault):
todos ellos funcionan inyectando variables de entorno al proceso, así
que no hace falta cambiar código, solo configurar en la plataforma de
despliegue que esas variables (`PG_VENTAS_URL`, `MONGO_LOGS_URL`,
etc.) vengan del gestor de secretos en vez de un archivo `.env` local.

## 12. Seguridad (importante antes de usar en producción)

- Crea un usuario de base de datos distinto para la app, con solo los permisos que necesita (nunca uses el usuario administrador).
- No construyas consultas SQL concatenando texto que venga de un usuario externo; si en algún punto permites que el nombre de tabla o columna venga de afuera, valídalo contra una lista fija de nombres permitidos.
- Guarda `firebase-admin.json` y el `.env` fuera del control de versiones (ya están en `.gitignore`).

## 13. Pendientes / lo que deberías revisar según tu caso

Lo que ya estaba en el roadmap original se implementó (reintentos,
Saga, Redis, API HTTP, CI, logging). Lo que sigue abierto:

- **Más motores NoSQL**: DynamoDB y Elasticsearch no están implementados todavía (no eran parte del stack de Emily). El patrón para agregarlos es el mismo que con Redis: un adaptador nuevo en `adapters/` + una rama en `factory.py`.
- **Rotación automática de credenciales**: el proyecto ya es compatible con gestores de secretos (ver sección 11), pero no incluye lógica propia de rotación; eso lo maneja la plataforma de despliegue (AWS/GCP/Vault), no el código.
- **Autenticación en la API HTTP**: `api/main.py` no tiene autenticación todavía (ni API key ni JWT). Si vas a exponerla fuera de tu red interna, agrega un middleware de autenticación antes de desplegarla.
- **Paginación en `buscar`**: hoy `buscar` siempre devuelve todos los resultados que cumplen el filtro. Para colecciones grandes conviene agregar límite y cursor/offset.

## 14. Estructura de archivos

```
universal-db-connector/
├── README.md
├── requirements.txt
├── .env.example
├── Dockerfile
├── docker-compose.yml
├── .github/
│   └── workflows/
│       └── tests.yml
├── api/
│   └── main.py
├── config/
│   └── databases.example.yaml
├── examples/
│   └── ejemplo_basico.py
├── tests/
│   ├── test_manager.py
│   ├── test_factory.py
│   └── test_saga.py
└── src/universal_db/
    ├── __init__.py
    ├── base_adapter.py
    ├── config.py
    ├── factory.py
    ├── manager.py
    ├── exceptions.py
    ├── reintentos.py
    ├── saga.py
    ├── logging_config.py
    └── adapters/
        ├── sql_adapter.py
        ├── mongo_adapter.py
        ├── firebase_adapter.py
        └── redis_adapter.py
```
