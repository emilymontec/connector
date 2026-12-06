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
4. Declara en `OPERADORES_SOPORTADOS` qué operadores de `Consulta` puede traducir tu motor (ver sección siguiente).

### Contrato de consulta unificado (`Consulta`)

`buscar`, `actualizar` y `eliminar` siguen aceptando el diccionario
simple de siempre (`{"columna": valor}`, interpretado como igualdad),
pero ahora también aceptan un objeto `Consulta` con operadores, orden,
paginación y proyección de campos — **la misma consulta funciona igual
en SQL, Mongo, Redis o Firebase**, sin reescribirla por motor:

```python
from universal_db.consulta import Consulta

consulta = (
    Consulta()
    .mayor_que("edad", 18)
    .en_lista("pais", ["CO", "MX"])
    .ordenar("edad", "desc")
    .paginar(limite=20, desde=0)
    .seleccionar("nombre", "edad")
)

usuarios = gestor.obtener("ventas").buscar("usuarios", consulta)
```

Operadores disponibles: `igual`, `distinto`, `mayor_que`, `menor_que`,
`en_lista`, `contiene` (subcadena en texto).

No todos los motores pueden ejecutar los seis operadores de forma
razonable. Si pides uno que el motor no soporta, se lanza
`OperadorNoSoportado` con un mensaje claro, en vez de fallar en
silencio o con un error oscuro del driver:

| Operador     | SQL (SQLAlchemy) | MongoDB | Redis | Firebase |
|--------------|:---:|:---:|:---:|:---:|
| `igual`      | ✅ | ✅ | ✅ | ✅ |
| `distinto`   | ✅ | ✅ | ✅ | ✅ |
| `mayor_que`  | ✅ | ✅ | ✅ | ✅ |
| `menor_que`  | ✅ | ✅ | ✅ | ✅ |
| `en_lista`   | ✅ | ✅ | ✅ | ✅ |
| `contiene`   | ✅ | ✅ | ❌ | ❌ |
| `ordenar_por`| ✅ | ✅ | ✅ (en cliente) | ✅ |
| `limite`/`desde` | ✅ (`LIMIT`/`OFFSET`) | ✅ (`.limit()`/`.skip()`) | ✅ (en cliente) | ✅ (`.limit()`/`.offset()`) |
| `proyeccion` | ✅ | ✅ | ✅ (en cliente) | ✅ (`.select()`) |

`contiene` no está soportado en Redis ni Firebase a propósito: ninguno
de los dos tiene una forma eficiente de buscar subcadenas (Redis lo
tendría que hacer trayendo todo a memoria; Firestore no tiene operador
de subcadena nativo), así que en vez de simularlo mal se rechaza con
un error explícito.

### Paginación: tope por defecto y cursor (Fase 3)

`buscar()` no trae la tabla entera "por accidente": si no pides `limite`,
devuelve como máximo **100** registros (`LIMITE_POR_DEFECTO` en
`AdaptadorBase`). Si de verdad quieres todo, dilo a propósito con
`.todos()`:

```python
adaptador.buscar("pedidos")                                            # máximo 100
adaptador.buscar("pedidos", Consulta().todos())                        # todos (con cuidado)
adaptador.buscar("pedidos", Consulta().paginar(limite=50, desde=100))  # OFFSET clásico
```

En tablas grandes el `OFFSET` (y el `.skip()` de Mongo) se vuelven
lentos, porque la base tiene que leer y descartar todas las filas
anteriores. Para eso está la **paginación por cursor** (keyset): en vez
de "salta N filas", dices "continúa justo después de este valor del
campo de orden". Es O(1) en vez de O(N):

```python
from universal_db.consulta import Consulta, siguiente_cursor

consulta = Consulta().ordenar("id", "asc").paginar(limite=100)
pagina = adaptador.buscar("pedidos", consulta)

cursor = siguiente_cursor(consulta, pagina)          # id del último de la página
siguiente = adaptador.buscar(
    "pedidos",
    Consulta().ordenar("id", "asc").paginar(limite=100).desde_cursor(cursor),
)
```

Reglas del cursor: necesita un `ordenar(...)` (no puedes "continuar
desde un valor" sin un orden estable) y no se combina con `desde` en la
misma consulta. Si te equivocas, se lanza `ErrorDeConsulta` con un
mensaje claro en vez de devolver resultados incorrectos en silencio.
Firebase no soporta cursor (`SOPORTA_CURSOR = False`); para recorrer
colecciones grandes ahí, usa `iterar()`.

### Recorrer grandes volúmenes con `iterar()`

`iterar()` devuelve un **generador** que recorre todos los resultados por
lotes, sin cargarlos todos en memoria. Es la forma recomendada de
procesar tablas/colecciones grandes (ETL, exportaciones, migraciones):

```python
for pedido in adaptador.iterar("pedidos", Consulta().igual("estado", "pagado"), tamano_lote=1000):
    procesar(pedido)   # se traen 1000 a la vez, no todos
```

Por debajo, cada adaptador usa lo mejor de su motor: cursor keyset (SQL,
Mongo), `stream()` nativo de Firestore, o carga única documentada en
Redis (que no tiene cursores para este patrón "colección"). Nota honesta:
en Redis y Firestore `iterar()` trae la colección una sola vez; para
volúmenes enormes, usa un motor con cursor.

### Caché opcional con Redis

Si una consulta se repite mucho (dashboards, catálogos, endpoints
calientes), puedes activar una caché con TTL configurable **por base**
desde el YAML. Es totalmente opcional: si no la configuras, nada cambia.

```yaml
bases_datos:
  ventas:
    tipo: postgresql
    url: ${PG_VENTAS_URL}
    cache:
      url: redis://localhost:6379/0
      ttl: 60                  # segundos que vive cada entrada (por defecto 60)
      prefijo: "udb:cache:"    # opcional
```

Con eso, `buscar()` se sirve desde Redis cuando la misma consulta se
repite dentro del TTL, y cualquier escritura (`insertar`/`actualizar`/
`eliminar`) **invalida** la caché de esa tabla para no devolver datos
obsoletos. Internamente es un envoltorio transparente
(`AdaptadorConCache`) que hereda las capacidades del adaptador real, así
que puedes seguir usando `gestor.obtener("ventas")` igual que antes.

Nota honesta: los valores se guardan como JSON, así que al leerlos
vuelven como tipos JSON (una fecha se recupera como texto). Para
respuestas de API y catálogos es de sobra; si necesitas tipos exactos, no
caches esa consulta.

### Rendimiento medido (benchmark) e índices recomendados

`benchmarks/benchmark_paginacion.py` mide tiempos y memoria contra
SQLite real (el único motor que se puede medir sin levantar un servidor).
Resultado en una máquina de desarrollo con **1.000.000 de filas**:

| Operación                                |     Filas |  Tiempo | Memoria pico |
|------------------------------------------|----------:|--------:|-------------:|
| `buscar()` sin límite (tope por defecto) |       100 | 0.032 s |     0.21 MiB |
| `buscar()` con `limite=100`              |       100 | 0.002 s |     0.04 MiB |
| `OFFSET` profundo (`desde=999800`)       |       100 | 0.035 s |     0.05 MiB |
| Cursor profundo (`desde_cursor`)         |       100 | 0.005 s |     0.06 MiB |
| `iterar()` todas las filas (lote 1000)   | 1 000 000 |  31.5 s |     0.84 MiB |

La clave: con 200 000 filas `iterar()` sobre todas ellas consume
**0.83 MiB**, y con 1 000 000 sigue en **0.84 MiB**. La memoria de
`iterar()` **no crece con el volumen**: queda acotada por el tamaño de
lote. Ese es el criterio de éxito de la Fase 3 (que 1 millón de registros
no cueste más memoria que consultar 100): frente a traerlos de golpe con
`.todos()`, el ahorro es de órdenes de magnitud, y el cursor profundo es
claramente más barato que el OFFSET profundo.

**Índices recomendados** (documentado, no automático: el conector no crea
índices por ti):

- **SQL**: crea índices en las columnas por las que **filtras y
  ordenas**, empezando por el campo de orden del cursor. Para keyset, lo
  ideal es un índice **compuesto** en el orden `(columna_filtro,
  columna_orden)`:
  ```sql
  CREATE INDEX idx_pedidos_estado_id ON pedidos (estado, id);
  ```
- **Mongo**: el equivalente es un índice compuesto, en el mismo orden:
  ```javascript
  db.pedidos.createIndex({ estado: 1, _id: 1 })
  ```
- **Regla general**: el índice debe cubrir primero las condiciones de
  igualdad y después el campo de orden. `contiene`/`$regex` no aprovechan
  índices normales (necesitarían búsqueda de texto completo).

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

## 7. Operadores de escritura y consistencia (Fase 5)

### Lotes: `insertar_muchos()` / `actualizar_muchos()`

Para no ir registro por registro cuando hay varios:

```python
ids = ventas.insertar_muchos("pedidos", [
    {"cliente": "Ana", "total": 100},
    {"cliente": "Beto", "total": 200},
])
total = ventas.actualizar_muchos("pedidos", [
    ({"id": ids[0]}, {"estado": "pagado"}),
    ({"id": ids[1]}, {"estado": "cancelado"}),
])
```

**Lo que de verdad garantizan ("todo o nada") depende del motor** — esto
importa para el criterio de éxito del roadmap ("un fallo a mitad de un
lote no deja datos a medio escribir"):

| Adaptador | `insertar_muchos()` | `actualizar_muchos()` |
|---|---|---|
| SQL | ✅ atómico real (una transacción) | ✅ atómico real (una transacción) |
| Redis | ✅ atómico real (un pipeline `MULTI`/`EXEC`) | ⚠️ secuencial, NO atómico (cada actualización es un `GET`+decidir+`SET`) |
| Firebase | ✅ atómico real (un `batch()`, máx. 500 operaciones) | ✅ atómico real (mismo `batch()`) |
| MongoDB | ⚠️ atómico SOLO si el servidor es un replica set/clúster con sharding (necesario para transacciones multi-documento); si es standalone, cae a `insert_many`/`update_many` sin transacción y lo deja registrado en el log | (mismo caso) |

Donde dice "⚠️", si el adaptador no puede dar la garantía completa, lo
dice — ver el docstring de cada adaptador (`adapters/*.py`) para el
detalle exacto.

### `upsert()`: inserta si no existe, actualiza si ya existe

```python
resultado = ventas.upsert("clientes", {"correo": "ana@example.com"}, {"nombre": "Ana"})
resultado.operacion       # "insertar" o "actualizar"
resultado.id               # solo si operacion == "insertar"
resultado.modificados       # solo si operacion == "actualizar"
```

`filtro` solo acepta condiciones de **igualdad** (son los valores que
identifican el registro a crear si no existe; `mayor_que` u otro
operador no tiene un "valor" único que copiar). `AdaptadorMongo` usa el
`upsert` nativo de Mongo (`update_one(..., upsert=True)`), que es
atómico por documento de verdad. Los demás usan "buscar, luego
decidir" (en una sola transacción en el caso de SQL), que es
suficiente para el uso normal pero **no** es seguro ante dos upserts
concurrentes exactamente para la misma clave — para eso, una
restricción `UNIQUE` en la base y manejar el error de violación es más
confiable.

### Transacciones reales vs. Saga: ¿cuál uso?

- **Todas las operaciones son en la MISMA base** → `gestor.transaccion(nombre)` (hoy, solo soportado por SQL):

  ```python
  with gestor.transaccion("ventas") as tx:
      tx.actualizar("cuentas", {"id": origen}, {"saldo": saldo_origen - monto})
      tx.actualizar("cuentas", {"id": destino}, {"saldo": saldo_destino + monto})
  # si cualquiera de las dos líneas falla, NINGUNA de las dos queda aplicada —
  # es una transacción real de la base de datos, con rollback garantizado por el motor.
  ```

  En un adaptador que no la soporta (Mongo, Redis, Firebase — hoy
  ninguno la implementa todavía), `transaccion()` lanza
  `ErrorDeTransaccionNoSoportada` de inmediato, con un mensaje que
  apunta a Saga.

- **Las operaciones cruzan VARIAS bases** (por ejemplo, Postgres y
  Mongo) → `Saga` (ver sección "Saga mejorada" más abajo). No hay
  "rollback" real posible entre dos motores distintos, así que Saga
  simula el efecto deshaciendo en orden inverso lo que ya se había
  completado — no es atómico, pero evita datos huérfanos.

### Saga mejorada: reintentos por paso y tiempo máximo

```python
from universal_db.saga import Saga, Paso

saga = Saga()
saga.agregar(Paso(
    nombre="crear_pedido",
    accion=lambda: gestor.obtener("ventas").insertar("pedidos", {"estado": "pendiente"}),
    compensacion=lambda id_pedido: gestor.obtener("ventas").eliminar("pedidos", {"id": id_pedido}),
    reintentos=2,              # reintenta esta acción hasta 2 veces más si falla
    espera_entre_reintentos=1.0,  # segundos; crece exponencial: 1s, 2s, 4s...
    tiempo_max_segundos=5.0,   # incluyendo TODOS los reintentos
))
saga.agregar(Paso(
    nombre="registrar_evento",
    accion=lambda: gestor.obtener("logs").insertar("eventos", {"tipo": "pedido_creado"}),
    compensacion=lambda id_evento: gestor.obtener("logs").eliminar("eventos", {"id": id_evento}),
))

resultados = saga.ejecutar()  # si "registrar_evento" falla, se deshace "crear_pedido" automáticamente
```

`reintentos`/`espera_entre_reintentos` son para errores TRANSITORIOS
(un corte de red momentáneo) — un error de datos (una restricción
violada) va a seguir fallando igual en cada reintento, así que no
tiene sentido ponerle reintentos a esos pasos. Si se agotan los
reintentos, o se supera `tiempo_max_segundos`, se lanza `ErrorDeSaga`
con el nombre del paso que falló y la lista de pasos que sí se
lograron deshacer — igual que antes de la Fase 5, solo que ahora un
paso puede fallar varias veces antes de darse por vencido.

### Idempotencia: que un reintento no duplique datos

Si una base declara un bloque `idempotencia` en el YAML (ver sección 4,
"Contrato de consulta unificado", o `config/databases.example.yaml`),
`insertar`/`actualizar`/`eliminar`/`insertar_muchos`/`actualizar_muchos`/
`upsert` aceptan un `clave_idempotencia=` opcional:

```python
ventas.insertar("pedidos", {"total": 100}, clave_idempotencia="pedido-abc-intento-1")
# un reintento con la MISMA clave_idempotencia devuelve el mismo resultado,
# sin crear un segundo pedido — útil cuando la escritura sí se aplicó pero
# la respuesta se perdió en el camino y quien llama, sin saberlo, reintenta.
```

Es distinto del problema que resuelven los reintentos de
`reintentos.py`/Saga: esos reintentan automáticamente ante un error de
red (el intento nunca llegó a aplicarse, o no se sabe si llegó); la
idempotencia protege el caso en que SÍ se aplicó pero la confirmación
se perdió. En la API HTTP (sección 9), esto se activa con el header
`Idempotency-Key` en cualquier endpoint de escritura.

## 8. Esquemas, validación y migraciones (Fase 6)

### Esquema por tabla/colección, con Pydantic

Un modelo de Pydantic normal describe la forma esperada de los datos de
una tabla/colección. Se asocia en el YAML con un bloque `esquemas`
(ruta como texto, porque el YAML no puede guardar una clase de Python):

```python
# examples/esquemas_ejemplo.py
from pydantic import BaseModel

class Pedido(BaseModel):
    cliente: str
    total: float
    estado: str = "pendiente"
```

```yaml
bases_datos:
  ventas:
    tipo: postgresql
    url: ${PG_VENTAS_URL}
    esquemas:
      pedidos: "examples.esquemas_ejemplo:Pedido"
```

Con eso, `insertar`/`actualizar`/`insertar_muchos`/`actualizar_muchos`/
`upsert` rechazan datos que no cumplen el modelo ANTES de tocar la
base, con un mensaje que dice el campo y el problema exactos:

```python
ventas.insertar("pedidos", {"cliente": "Ana", "total": "no es un número"})
# ErrorDeValidacion: pedidos.total: Input should be a valid number [...]
```

También se puede usar directo, sin pasar por el YAML (por ejemplo, en
pruebas):

```python
from universal_db.esquema import AdaptadorConEsquema

adaptador_validado = AdaptadorConEsquema(adaptador_real, {"pedidos": Pedido})
```

**Dos niveles de exigencia, a propósito**: `insertar()`/
`insertar_muchos()` exigen el modelo COMPLETO (todos los campos
requeridos deben venir). `actualizar()`/`actualizar_muchos()`/
`upsert()` validan SOLO los campos presentes en `datos`, cada uno
contra el tipo que el modelo declara para ese campo — una
actualización parcial no tiene por qué traer todos los campos, así que
exigir el modelo completo ahí rechazaría actualizaciones legítimas por
"campos faltantes" que en realidad no se estaban tocando. Un campo que
el modelo no declara simplemente no se valida (el esquema no es una
lista blanca estricta de columnas permitidas).

### Detectar que el modelo quedó desactualizado respecto a la base

`comparar_esquema_sql()` refleja la tabla real (SQL) y la compara
contra el modelo: columnas que el modelo espera y no están, columnas
que la tabla tiene y el modelo no declara, y tipos que no coinciden.

```python
from universal_db.esquema import comparar_esquema_sql

reporte = comparar_esquema_sql(ventas, "pedidos", Pedido)
print(reporte)  # "El esquema coincide..." o el detalle de las diferencias
assert reporte.coincide
```

Es una herramienta de diagnóstico (para correr en CI o manualmente),
no algo que bloquee `insertar`/`actualizar` en tiempo real — esos ya
los protege el nivel de aplicación de arriba. NoSQL (Mongo/Firebase/
Redis) no tiene una "estructura real" fija contra la cual comparar
(son schemaless por diseño), así que esta función es específica de SQL.

### Migraciones con Alembic

`migrations/env.py` no requiere declarar modelos de SQLAlchemy aparte:
toma la `url` y el bloque `esquemas` directamente de
`config/databases.yaml` para la base que le indiques, y convierte esos
mismos modelos de Pydantic en el `target_metadata` que Alembic compara
contra la base real — es decir, el esquema que usa Alembic para generar
migraciones es EXACTAMENTE el mismo que valida los datos en tiempo de
ejecución, no una copia que se pueda desincronizar.

```bash
# Primera vez: generar la carpeta de versiones ya está hecho (migrations/versions/)
alembic -x base=ventas revision --autogenerate -m "agregar columna total a pedidos"
alembic -x base=ventas upgrade head
```

Si la base no declara `esquemas` en el YAML, Alembic sigue funcionando
para migraciones escritas a mano (`alembic revision -m "..."`, editando
el archivo generado en `migrations/versions/`), solo que sin
autogenerate basado en los modelos.

### Generar un modelo a partir de una tabla que ya existe

Para el caso contrario (una tabla que ya tiene datos y todavía no tiene
un modelo de Pydantic que la describa), `scripts/generar_esquema.py`
hace la introspección y genera el código:

```bash
python scripts/generar_esquema.py --base ventas --tabla pedidos --clase Pedido
```

Imprime el código a stdout (no escribe ningún archivo ni lo importa
automáticamente) para que se revise antes de incorporarlo: la
introspección puede adivinar un tipo más genérico de lo que en
realidad es — por ejemplo, una columna de texto que en la práctica solo
guarda 3 valores fijos se genera como `str`, no como un `Enum` de esos
3 valores.

## 9. Exponerlo como servicio HTTP (FastAPI)

Si otra app (que no sea Python) necesita usar el conector, puedes
levantar la API incluida en `api/main.py`:

```bash
uvicorn api.main:app --reload --port 8000
```

Antes necesitas `config/clientes.yaml` (copia `config/clientes.example.yaml`)
con al menos un cliente — ver sección 14 (Seguridad), porque **todos los
endpoints salvo `/salud` requieren el header `X-API-Key`**.

Endpoints disponibles:

| Método | Ruta                              | Uso                                      | Requiere API key |
|--------|------------------------------------|-------------------------------------------|:---:|
| GET    | `/salud`                            | Estado de todas las conexiones            | No |
| POST   | `/{base}/{coleccion}/buscar`        | Body: `{"filtro": {...}}`                 | Sí |
| POST   | `/{base}/{coleccion}`               | Body: `{"datos": {...}}` (insertar)       | Sí |
| PUT    | `/{base}/{coleccion}`               | Body: `{"filtro": {...}, "datos": {...}}` | Sí |
| DELETE | `/{base}/{coleccion}`               | Body: `{"filtro": {...}}`                 | Sí |
| POST   | `/{base}/{coleccion}/lote`          | Body: `{"lista_de_datos": [...]}` (insertar_muchos) | Sí |
| PUT    | `/{base}/{coleccion}/lote`          | Body: `{"actualizaciones": [[filtro, datos], ...]}` (actualizar_muchos) | Sí |
| POST   | `/{base}/{coleccion}/upsert`        | Body: `{"filtro": {...}, "datos": {...}}` (upsert; exige permiso de insertar Y actualizar) | Sí |

Ejemplo: `POST /ventas/pedidos/buscar` con header `X-API-Key: <tu-api-key>` y
body `{"filtro": {"estado": "pagado"}}`.

**Idempotencia (Fase 5)**: cualquier endpoint de escritura (`POST`/`PUT`/
`DELETE` salvo `/buscar`) acepta el header opcional `Idempotency-Key`.
Si la base de destino tiene `idempotencia` configurada en su YAML, un
reintento con la misma clave devuelve el resultado guardado de la
primera vez en vez de repetir la escritura; si no la tiene configurada,
el header simplemente se ignora (no es un error pedirlo donde no está
disponible).

## 10. Integración continua (CI) y calidad de código

El archivo `.github/workflows/ci.yml` corre en cada `push` o `pull
request` a `main`, con cuatro jobs independientes:

1. **`lint`**: `ruff check`, `ruff format --check` y `mypy` sobre `src/`, `tests/`, `api/`, `scripts/`, `migrations/`, `benchmarks/` y `examples/`.
2. **`seguridad`** (Fase 4): `bandit` (busca patrones de código inseguro, como `eval` o SQL armado por concatenación) y `pip-audit` (busca CVEs conocidos en las dependencias instaladas).
3. **`pruebas_unitarias`**: `pytest` sobre todo menos `tests/integracion`, con cobertura (`pytest-cov`) y falla si baja de 80% (`--cov-fail-under=80`).
4. **`pruebas_integracion`**: corre solo `tests/integracion`, que usa `testcontainers` para levantar Postgres, MongoDB y Redis **reales y efímeros** (requiere Docker en el runner). Es más lenta a propósito, por eso está separada del job de unitarias.

Para correrlo localmente:

```bash
pip install -r requirements-dev.txt

# Rápido, sin Docker:
pytest tests --ignore=tests/integracion --cov=src/universal_db --cov-report=term-missing

# Con Docker corriendo, bases reales:
pytest tests/integracion -m integracion -v

# Lint y tipos:
ruff check src tests api scripts migrations benchmarks examples
ruff format --check src tests api scripts migrations benchmarks examples
mypy src/universal_db

# Seguridad:
bandit -r src/universal_db -ll
pip-audit
```

> Nota sobre la cobertura: el umbral del 80% (`fail_under` en
> `pyproject.toml`) solo se alcanza cuando corren **también** las pruebas
> de integración, porque son ellas las que ejercitan los adaptadores (SQL,
> Mongo, Redis) contra bases reales. Una corrida "rápida, sin Docker" da un
> número bastante más bajo (los adaptadores quedan en gran parte sin
> ejecutar) y `pytest-cov` la marca como insuficiente: es esperado. Firebase
> todavía no tiene prueba de integración, así que su adaptador queda sin
> cubrir (pendiente).

### pre-commit

`.pre-commit-config.yaml` corre `ruff` (lint + formato) antes de cada
commit. Para activarlo una sola vez por clon del repo:

```bash
pip install pre-commit
pre-commit install
```

## 11. Observabilidad (Fase 7)

### Métricas en formato Prometheus

Cada operación contra cada base queda instrumentada automáticamente
(no hay que configurar nada): `GET /metricas` expone, en formato
Prometheus, tres series:

- `udb_operaciones_total{base, operacion, resultado}` — contador. Con
  PromQL: `rate(udb_operaciones_total[1m])` da las consultas por
  segundo, por base y operación.
- `udb_latencia_segundos{base, operacion}` — histograma. Con
  `histogram_quantile(0.95, sum by (le, base, operacion) (rate(udb_latencia_segundos_bucket[5m])))`
  se saca la latencia p95.
- `udb_errores_total{base, operacion, tipo_error}` — contador, para
  saber qué tipo de excepción está fallando sin ir a buscar en los
  logs.

```bash
curl http://localhost:8000/metricas
```

Apunta tu Prometheus a esa ruta (ejemplo de configuración en
`grafana/prometheus-scrape-ejemplo.yml`) e importa
`grafana/dashboard-ejemplo.json` en Grafana (pide elegir el datasource
de Prometheus al importarlo) para un punto de partida con paneles de
consultas por segundo, latencia p95/p50, errores y tasa de error.

### Trazas distribuidas con OpenTelemetry

Cada operación abre un span `udb.<operacion>` con atributos `db.base`/
`db.tabla`. Si `opentelemetry-instrumentation-fastapi` está instalado
(ya está en `requirements.txt`), la API HTTP se instrumenta sola al
arrancar: el span de la petición HTTP contiene anidados los spans de
cada operación de base que esa petición haga, así que una traza
completa se puede seguir de principio a fin — justo lo que pide el
roadmap ("seguir una petición a través de la API y las bases").

Para exportar los spans a un backend real (Jaeger, Tempo, un
Collector...), define `OTEL_EXPORTER_OTLP_ENDPOINT` en el entorno antes
de arrancar:

```bash
export OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318
uvicorn api.main:app
```

Sin esa variable, los spans se siguen creando (las métricas de
Prometheus no dependen de esto) pero no se exportan a ningún lado.

### `request_id` en los logs

Cada petición HTTP recibe un `request_id` — se reutiliza el header
`X-Request-ID` si el cliente ya mandó uno, o se genera un `uuid4`
nuevo si no — que queda en la respuesta (mismo header) y en TODAS las
líneas de log que esa petición genere:

```
2026-12-04 ... | INFO | universal_db.auditoria | [req=a1b2c3d4-...] | auditoria {"operacion": "insertar", ...}
```

Así, ante un error, se puede filtrar el log completo de una petición
por su `request_id` sin tener que adivinar por la hora. Si usas
`universal_db` como librería (sin pasar por la API HTTP), puedes fijar
tu propio `request_id` (por ejemplo, el id de un job o un mensaje de
cola) con `establecer_id_peticion()`/`restablecer_id_peticion()` de
`universal_db.logging_config`.

### `/salud`: liveness y readiness por separado

- `GET /salud/viva` — **liveness**: el proceso responde, sin tocar
  ninguna base. Si esto falla, el proceso está colgado y hay que
  reiniciarlo (así lo interpreta Kubernetes con un `livenessProbe`).
- `GET /salud/lista` — **readiness**: el estado real de cada base
  (`gestor.probar_todas()`); responde `503` si alguna falla. Si esto
  falla pero `/salud/viva` sigue bien, el proceso está sano pero no
  debería recibir tráfico todavía (una base reiniciando, por ejemplo) —
  no hace falta reiniciar el proceso por esto.
- `GET /salud` — alias de `/salud/lista`, por compatibilidad con
  versiones previas de esta API.

Con el criterio de éxito del roadmap en mente ("ante un problema de
latencia, identificar en menos de cinco minutos qué base o qué consulta
lo causa"): `/salud/lista` dice SI alguna base está mal; `/metricas`
(o el dashboard de Grafana) dice CUÁL operación en CUÁL base tiene
latencia alta o está fallando; y la traza de OpenTelemetry de una
petición lenta en particular dice EXACTAMENTE qué paso de esa petición
tardó.

## 12. Logging y monitoreo (Sentry opcional)

`src/universal_db/logging_config.py` configura logs estructurados en
consola, con `request_id` en cada línea (ver sección 11). Si defines
`SENTRY_DSN` en tu `.env`, los errores también se envían
automáticamente a Sentry, sin cambiar nada más en el código. Si no
defines `SENTRY_DSN`, el proyecto sigue funcionando igual, solo con
logs en consola.

```python
from universal_db.logging_config import configurar_logging
configurar_logging(nivel="INFO")
```

## 13. Gestión de secretos en producción

El proyecto ya separa credenciales (`.env`) de estructura
(`databases.yaml`), que es justo lo que piden los gestores de
secretos en la nube (AWS Secrets Manager, GCP Secret Manager, Vault):
todos ellos funcionan inyectando variables de entorno al proceso, así
que no hace falta cambiar código, solo configurar en la plataforma de
despliegue que esas variables (`PG_VENTAS_URL`, `MONGO_LOGS_URL`,
etc.) vengan del gestor de secretos en vez de un archivo `.env` local.

## 14. Seguridad (Fase 4)

### Autenticación por API key y permisos por cliente

Cada cliente de la API HTTP (una app, un equipo, un servicio) se
registra en `config/clientes.yaml` (copia `config/clientes.example.yaml`),
con su API key real resuelta desde `.env` (igual que `databases.yaml`
resuelve las credenciales de las bases) y qué puede hacer:

```yaml
clientes:
  app_movil:
    api_key: ${API_KEY_APP_MOVIL}
    permisos:
      ventas:
        tablas: [pedidos]              # o "*" para todas las tablas de esa base
        operaciones: [buscar, insertar] # subconjunto de: buscar, insertar, actualizar, eliminar
```

Toda petición a `/{base}/{coleccion}/...` (salvo `/salud`) debe traer el
header `X-API-Key`. Sin header o con una key que no coincide con
ninguna configurada → `401`. Con una key válida pero sin permiso para
esa base/tabla/operación → `403`.

El roadmap pedía "API key por cliente, o JWT"; se eligió API key porque
resuelve el mismo problema sin añadir una dependencia nueva. Si más
adelante hace falta JWT, el único punto que habría que tocar es
`ControlAcceso.autenticar()` en `src/universal_db/auth.py` — el resto
(permisos, rate limit, auditoría) no depende de cómo se autenticó el
cliente.

### Límite de peticiones (rate limiting)

Configurable con la variable de entorno `RATE_LIMIT_POR_MINUTO`
(por defecto 60). Al superarlo, la API responde `429`.

**Nota honesta sobre el alcance**: el contador (`LimitadorPeticiones`,
en `src/universal_db/rate_limit.py`) vive en memoria, por proceso. Si
corres la API con varios workers o varias réplicas, cada uno lleva su
propio contador, así que el límite real termina siendo
`RATE_LIMIT_POR_MINUTO × número de procesos`. Para un límite exacto en
ese escenario, el contador tendría que vivir en un sitio compartido
(Redis con `INCR`/`EXPIRE`, por ejemplo) — queda fuera del alcance de
esta primera versión, documentado a propósito en vez de prometer algo
que no se garantiza.

### Validación de nombres de tabla/columna (anti-inyección)

`AdaptadorSQL` valida cualquier nombre de tabla o columna (venga de
`buscar`, `insertar`, `actualizar`, `eliminar`, `ordenar_por` o
`proyeccion`) contra un patrón seguro (letras, dígitos y `_`, sin
empezar por dígito) **antes** de pasarlo a SQLAlchemy, y lanza
`ErrorDeSeguridad` si no cumple. Esto importa especialmente porque en
la API HTTP el nombre de tabla/colección viene de la URL
(`/{base}/{coleccion}/...`), así que es terreno 100% controlado por
quien llama; los valores normales de un filtro SÍ se parametrizan de
forma segura (eso ya lo hacía SQLAlchemy desde la Fase 2), pero los
**identificadores** (nombres de tabla/columna) no se pueden
parametrizar de la misma forma, así que hacía falta esta validación
aparte.

### Ocultar campos sensibles

Una base puede declarar `campos_sensibles` en el YAML:

```yaml
bases_datos:
  usuarios:
    tipo: postgresql
    url: ${PG_USUARIOS_URL}
    campos_sensibles: [password, token_sesion]
```

Con eso, `buscar()`/`iterar()` devuelven esos campos como `"***"` en
vez del valor real (lo que se guarda en la base no se toca, solo lo que
sale), y el log de auditoría (ver siguiente punto) también los redacta
antes de escribir la línea. Es un envoltorio transparente
(`AdaptadorConRedaccion`, en `src/universal_db/redaccion.py`), igual que
la caché de la Fase 3: si no lo configuras, nada cambia.

### Auditoría de escrituras

Cada `insertar`/`actualizar`/`eliminar` hecho a través de la API HTTP
queda en el log (`src/universal_db/auditoria.py`), con quién (el
cliente autenticado), qué (operación, base, tabla, filtro/datos — ya
redactados), y cuándo (timestamp UTC), en una línea de texto con un
JSON embebido, lista para que una plataforma de logs la indexe:

```
2026-11-29 ... | INFO | universal_db.auditoria | auditoria {"cuando": "...", "quien": "app_movil", "operacion": "insertar", "base": "ventas", "tabla": "pedidos", "filtro": null, "datos": {"estado": "pendiente"}, "resultado": {"id": 42}}
```

La auditoría vive en la capa de la API (no dentro de los adaptadores)
a propósito: un adaptador no sabe "quién" llama, esa identidad solo
existe donde sí se ve la petición HTTP entrante.

### Buenas prácticas adicionales (siguen aplicando)

- Crea un usuario de base de datos distinto para la app, con solo los permisos que necesita (nunca uses el usuario administrador) — esto es un control en la base de datos, independiente de los permisos por cliente de la API.
- Guarda `firebase-admin.json`, `.env`, `config/databases.yaml` y `config/clientes.yaml` fuera del control de versiones (ya están en `.gitignore`).
- `bandit` y `pip-audit` corren en cada CI (ver sección 10) — revisa sus hallazgos antes de ignorarlos.

## 15. Pendientes / lo que deberías revisar según tu caso

Las Fases 1 (pruebas de integración y calidad), 2 (contrato de consultas
unificado), 3 (paginación y rendimiento), 4 (seguridad), 5 (operadores
de escritura y consistencia), 6 (esquemas, validación y migraciones) y
7 (observabilidad) del roadmap ya están implementadas: `testcontainers`,
cobertura con `pytest-cov`, ruff/mypy/pre-commit, el objeto `Consulta`,
el tope por defecto de `buscar()`, la paginación por cursor, el
generador `iterar()`, la caché opcional con Redis, el benchmark de
rendimiento, los índices recomendados, autenticación por API key,
permisos por cliente, validación de identificadores SQL, rate limiting,
redacción de campos sensibles, auditoría de escrituras,
`bandit`/`pip-audit` en CI, `insertar_muchos()`/`actualizar_muchos()`
(atómicos de verdad en SQL, Redis y Firebase; en Mongo solo si el
servidor soporta transacciones multi-documento), `upsert()` (atómico
nativo en Mongo), transacciones reales dentro de SQL
(`gestor.transaccion()`), Saga con reintentos por paso y tiempo máximo,
idempotencia opcional en las operaciones de escritura, esquemas por
tabla con Pydantic (`AdaptadorConEsquema`), `comparar_esquema_sql()`,
Alembic (`migrations/`), el comando de introspección
(`scripts/generar_esquema.py`), métricas Prometheus
(`AdaptadorConObservabilidad`, `/metricas`), un dashboard de ejemplo en
Grafana, trazas con OpenTelemetry, `request_id` en los logs, y
`/salud/viva`+`/salud/lista` (liveness/readiness). Lo que sigue abierto
(Fase 8 en adelante):

- **JWT como alternativa a API key**: el roadmap pedía "API key o JWT"; se implementó API key (ver sección 14). JWT queda como extensión posible, acotada a `ControlAcceso.autenticar()`.
- **Rate limiting distribuido**: el limitador actual es por proceso (ver sección 14); para un límite exacto con varios workers/réplicas, el contador tendría que vivir en Redis.
- **Auditoría de lecturas**: hoy solo se audita escritura/eliminación (como pide el roadmap); auditar también `buscar()` sería mucho más ruido de log y no estaba en el criterio de éxito de la Fase 4.
- **Transacciones reales en Mongo/Redis/Firebase**: `gestor.transaccion()` hoy solo funciona con SQL (ver sección 7); Mongo podría sumarse con sesiones si siempre corre como replica set, pero eso no se puede asumir por defecto.
- **ON CONFLICT nativo para `upsert()` en SQL**: la versión actual es "buscar, luego decidir" dentro de una transacción (ver sección 7); una versión por dialecto (`INSERT ... ON CONFLICT` en Postgres/SQLite, `ON DUPLICATE KEY UPDATE` en MySQL) sería más segura ante concurrencia, pero exige que el filtro coincida con una restricción UNIQUE real de la tabla, así que se dejó fuera para no introducir ese acoplamiento implícito sin que quede claro en el código.
- **`comparar_esquema_sql()` es solo de diagnóstico**: no bloquea el arranque ni `insertar`/`actualizar` si el modelo quedó desactualizado respecto a la tabla real (ver sección 8); hay que correrlo a propósito (manualmente o en CI).
- **Esquemas en NoSQL son solo de aplicación**: `AdaptadorConEsquema` valida igual en Mongo/Firebase/Redis, pero no hay un "esquema real" de la base contra el cual compararlo (son schemaless por diseño) — `comparar_esquema_sql()`/Alembic son específicos de SQL.
- **Rate limiting por IP/cliente en `/metricas`**: ese endpoint no tiene ninguna protección (ni API key ni rate limit) — ver la nota de la sección 11 sobre protegerlo a nivel de red si hace falta.
- **Trazas sin exportador configurado no se pierden "bonito"**: si `OTEL_EXPORTER_OTLP_ENDPOINT` no está definido, los spans se crean y se descartan en silencio; no hay un aviso en el log de que "la observabilidad está a medias" — es un comportamiento estándar de OpenTelemetry, documentado en la sección 11, pero vale la pena confirmarlo en el arranque si dependes de las trazas.
- **Más motores NoSQL**: DynamoDB y Elasticsearch no están implementados.
  El patrón para agregarlos es el mismo que con Redis: un adaptador nuevo
  en `adapters/`, una rama en `factory.py` y declarar
  `OPERADORES_SOPORTADOS`.
- **Rotación automática de credenciales**: el proyecto ya es compatible
  con gestores de secretos (ver sección 13), pero no incluye lógica
  propia de rotación; eso lo maneja la plataforma de despliegue.

## 16. Estructura de archivos

```
universal-db-connector/
├── README.md
├── requirements.txt
├── requirements-dev.txt
├── pyproject.toml              # config de ruff, mypy, pytest y cobertura
├── .pre-commit-config.yaml
├── .env.example
├── Dockerfile
├── docker-compose.yml
├── alembic.ini                  # migraciones SQL (Fase 6)
├── migrations/
│   ├── env.py                   # toma url + esquemas directo de config/databases.yaml
│   ├── script.py.mako
│   └── versions/
├── scripts/
│   └── generar_esquema.py       # comando de introspección: tabla SQL -> modelo Pydantic (Fase 6)
├── grafana/
│   ├── dashboard-ejemplo.json    # dashboard de ejemplo: consultas/seg, latencia p95, errores (Fase 7)
│   └── prometheus-scrape-ejemplo.yml
├── .github/
│   └── workflows/
│       └── ci.yml               # lint + pruebas unitarias + pruebas de integración
├── api/
│   └── main.py
├── config/
│   ├── databases.example.yaml
│   └── clientes.example.yaml     # API keys y permisos por cliente (Fase 4)
├── examples/
│   ├── ejemplo_basico.py
│   ├── ejemplo_consulta.py       # ejemplo del contrato de Consulta (Fase 2)
│   ├── ejemplo_lotes_y_transacciones.py  # lotes, upsert, transaccion(), Saga mejorada (Fase 5)
│   └── esquemas_ejemplo.py       # modelos de Pydantic de ejemplo (Fase 6)
├── benchmarks/
│   └── benchmark_paginacion.py   # tiempos y memoria: tope, cursor e iterar (Fase 3)
├── tests/
│   ├── conftest.py
│   ├── test_manager.py
│   ├── test_factory.py
│   ├── test_saga.py              # + reintentos por paso y tiempo máximo (Fase 5)
│   ├── test_paginacion.py        # tope por defecto, cursor e iterar contra SQLite (Fase 3)
│   ├── test_cache.py             # caché de resultados y Redis falso (Fase 3)
│   ├── test_auth.py              # API keys y permisos por cliente (Fase 4)
│   ├── test_rate_limit.py        # límite de peticiones por cliente (Fase 4)
│   ├── test_redaccion.py         # campos sensibles ocultos (Fase 4)
│   ├── test_auditoria.py         # log de auditoría de escrituras (Fase 4)
│   ├── test_seguridad_sql.py     # validación de identificadores SQL (Fase 4)
│   ├── test_lotes_y_transacciones.py  # insertar_muchos/actualizar_muchos/upsert/transaccion contra SQLite (Fase 5)
│   ├── test_idempotencia.py      # AdaptadorConIdempotencia (Fase 5)
│   ├── test_esquema.py           # AdaptadorConEsquema con un adaptador en memoria (Fase 6)
│   ├── test_esquema_sql.py       # comparar_esquema_sql/metadata_desde_esquemas/generar_modelo_desde_tabla contra SQLite (Fase 6)
│   ├── test_observabilidad.py    # AdaptadorConObservabilidad: métricas y trazas (Fase 7)
│   ├── test_logging_request_id.py  # request_id en los logs, sin dependencias externas (Fase 7)
│   └── integracion/              # requieren Docker (testcontainers)
│       ├── conftest.py
│       ├── test_sql_adapter_integracion.py
│       ├── test_mongo_adapter_integracion.py
│       ├── test_redis_adapter_integracion.py
│       └── test_consulta_comparada.py
└── src/universal_db/
    ├── __init__.py
    ├── base_adapter.py             # + insertar_muchos/actualizar_muchos/upsert/transaccion genéricos (Fase 5)
    ├── consulta.py                # Consulta/Condicion/Orden/Operador (Fases 2 y 3)
    ├── cache.py                   # caché opcional con Redis (Fase 3)
    ├── auth.py                    # API keys y permisos por cliente (Fase 4)
    ├── rate_limit.py              # límite de peticiones por cliente (Fase 4)
    ├── redaccion.py               # oculta campos sensibles (Fase 4)
    ├── auditoria.py               # log de auditoría de escrituras (Fase 4)
    ├── idempotencia.py             # que un reintento no duplique datos (Fase 5)
    ├── esquema.py                  # esquemas con Pydantic, comparar_esquema_sql, Alembic (Fase 6)
    ├── observabilidad.py           # métricas Prometheus + trazas OpenTelemetry (Fase 7)
    ├── config.py
    ├── factory.py
    ├── manager.py                  # + transaccion() (Fase 5)
    ├── exceptions.py
    ├── reintentos.py
    ├── saga.py                     # + reintentos por paso y tiempo máximo (Fase 5)
    ├── logging_config.py           # + request_id en cada línea de log (Fase 7)
    └── adapters/
        ├── sql_adapter.py          # + validación de identificadores (Fase 4) + lotes/transaccion/upsert reales (Fase 5)
        ├── mongo_adapter.py        # + upsert nativo, lotes con sesión de transacción (Fase 5)
        ├── firebase_adapter.py     # + lotes atómicos con batch() (Fase 5)
        └── redis_adapter.py        # + insertar_muchos atómico con pipeline (Fase 5)
```
