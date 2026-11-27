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

## 6. Seguridad (importante antes de usar en producción)

- Crea un usuario de base de datos distinto para la app, con solo los permisos que necesita (nunca uses el usuario administrador).
- No construyas consultas SQL concatenando texto que venga de un usuario externo; si en algún punto permites que el nombre de tabla o columna venga de afuera, valídalo contra una lista fija de nombres permitidos.
- Guarda `firebase-admin.json` y el `.env` fuera del control de versiones (ya están en `.gitignore`).

## 7. Pendientes / lo que deberías agregar según tu caso

Esto es lo que el proyecto **no** resuelve todavía, y que te
recomendamos revisar antes de usarlo en algo serio:

- **Pool de conexiones y reconexión automática**: `AdaptadorSQL` ya usa pool de SQLAlchemy, pero Mongo y Firebase no reintentan solos si se cae la red. Si tu app corre mucho tiempo, agrega lógica de reintento.
- **Transacciones entre bases distintas**: no existe forma de que una operación en Postgres y otra en Mongo se confirmen o se deshagan juntas. Si lo necesitas, hay que implementar un patrón tipo *Saga* (deshacer manualmente el primer paso si el segundo falla).
- **Más motores**: si luego necesitas Redis, DynamoDB o Elasticsearch, el patrón es el mismo: un adaptador nuevo + una línea en el factory.
- **Logging y monitoreo**: hay logs básicos con el módulo `logging` de Python; en producción conviene mandarlos a un servicio centralizado (por ejemplo, con Sentry o un stack de logs).
- **Exponerlo como servicio HTTP**: si quieres que otras apps (no Python) usen este conector, se puede envolver con FastAPI y exponer endpoints `/buscar`, `/insertar`, etc. No está incluido aquí porque pediste la librería base.
- **CI/CD**: no incluí un pipeline de GitHub Actions; si quieres que las pruebas corran automáticamente en cada push, lo puedo agregar.
- **Encriptar credenciales en reposo**: hoy dependen de variables de entorno. Si tu empresa exige rotación o bóvedas de secretos, habría que integrar algo como Vault o los *secrets managers* de AWS/GCP.

## 8. Estructura de archivos

```
universal-db-connector/
├── README.md
├── requirements.txt
├── .env.example
├── Dockerfile
├── docker-compose.yml
├── config/
│   └── databases.example.yaml
├── examples/
│   └── ejemplo_basico.py
├── tests/
│   ├── test_manager.py
│   └── test_factory.py
└── src/universal_db/
    ├── __init__.py
    ├── base_adapter.py
    ├── config.py
    ├── factory.py
    ├── manager.py
    ├── exceptions.py
    └── adapters/
        ├── sql_adapter.py
        ├── mongo_adapter.py
        └── firebase_adapter.py
```
