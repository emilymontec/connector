# Roadmap: Conector Universal de Bases de Datos
 
## Estado actual
 
- Adaptadores para PostgreSQL/MySQL/SQLite (SQLAlchemy), MongoDB, Firebase y Redis.
- Gestor central (`GestorBases`) con configuración en YAML y variables de entorno.
- Reintentos automáticos en Mongo y Firebase.
- Patrón Saga para operaciones que tocan varias bases.
- Servicio HTTP con FastAPI (sin autenticación).
- Pruebas unitarias con adaptadores falsos (13 pruebas).
- CI con GitHub Actions y Docker Compose.
---
 
## Fase 1: Pruebas de integración y calidad
 
**Objetivo:** demostrar que cada adaptador funciona contra bases reales, no solo contra simulaciones.
 
- [x] Agregar `testcontainers` y levantar Postgres, MongoDB y Redis efímeros durante las pruebas.
- [x] Crear `tests/integracion/` con pruebas de `buscar`, `insertar`, `actualizar` y `eliminar` para cada adaptador.
- [x] Probar casos de error: base caída, credenciales incorrectas, tabla o colección inexistente.
- [x] Configurar en CI un job de integración separado del de pruebas unitarias (que corra más lento).
- [x] Medir cobertura de código con `pytest-cov` y fijar un mínimo (por ejemplo, 80%).
- [x] Agregar `ruff` (linter y formateador) y `mypy` (revisión de tipos) al pipeline de CI.
- [x] Agregar pre-commit hooks para correr `ruff` antes de cada commit.
**Criterio de éxito:** el pipeline de CI corre pruebas contra bases reales y falla si algún adaptador se rompe.
 
---
 
## Fase 2: Contrato de consultas unificado
 
**Objetivo:** que las mismas consultas funcionen igual en todos los motores.
 
- [x] Definir un objeto `Consulta` que reemplace al diccionario simple del filtro.
- [x] Soportar operadores: `igual`, `distinto`, `mayor_que`, `menor_que`, `en_lista`, `contiene` (texto).
- [x] Soportar `ordenar_por` con dirección ascendente o descendente.
- [x] Soportar `limite` y `desde` (paginación por desplazamiento).
- [x] Soportar selección de campos (`proyeccion`) para no traer columnas o campos innecesarios.
- [x] Documentar qué operadores soporta cada adaptador, y lanzar un error claro si una consulta pide algo que el motor no puede hacer (por ejemplo, `contiene` en Redis).
- [x] Agregar pruebas que comparen los resultados de la misma consulta en Postgres y Mongo.
**Criterio de éxito:** una misma consulta produce el mismo resultado en Postgres y en Mongo.
 
---
 
## Fase 3: Paginación y rendimiento
 
**Objetivo:** que el conector no se caiga al consultar tablas o colecciones grandes.
 
- [x] Hacer que `buscar()` devuelva un máximo por defecto (por ejemplo, 100 registros) si no se pide `limite`.
- [x] Agregar paginación por cursor (más eficiente que `OFFSET` en tablas grandes).
- [x] Implementar un generador (`iterar()`) para procesar grandes volúmenes sin cargarlos en memoria.
- [x] Agregar caché opcional con Redis para consultas repetidas, con tiempo de vida configurable.
- [x] Medir tiempos de respuesta de cada adaptador con un benchmark sencillo y documentar los resultados.
- [x] Revisar y crear índices recomendados para las consultas más usadas (documentado, no automático).
**Criterio de éxito:** consultar 1 millón de registros no consume más memoria de la que consume consultar 100.
 
---
 
## Fase 4: Seguridad
 
**Objetivo:** que el servicio pueda exponerse sin riesgo.
 
- [x] Agregar autenticación a la API HTTP con API key por cliente, o JWT.
- [x] Definir permisos por cliente: qué bases, tablas y operaciones puede usar (lectura, escritura, eliminación).
- [x] Validar nombres de tabla y columna contra una lista permitida en el adaptador SQL, para evitar inyección.
- [x] Agregar límite de peticiones por cliente (rate limiting).
- [x] Ocultar campos sensibles configurables (por ejemplo, contraseñas o tokens) en las respuestas y en los logs.
- [x] Registrar auditoría de operaciones de escritura y eliminación: quién, qué, cuándo.
- [x] Hacer una revisión de seguridad con `bandit` y `pip-audit` en CI.
**Criterio de éxito:** ninguna petición sin credenciales válidas llega a una base de datos, y cada cliente solo puede hacer lo que tiene permitido.
 
---
 
## Fase 5: Operadores de escritura y consistencia
 
**Objetivo:** dar más control sobre operaciones que afectan varias filas o bases.
 
- [ ] Agregar `insertar_muchos()` y `actualizar_muchos()` en lote, para reducir viajes a la base.
- [ ] Agregar `upsert` (insertar o actualizar si ya existe).
- [ ] Soportar transacciones reales dentro de un mismo adaptador SQL (`with gestor.transaccion("ventas"):`).
- [ ] Mejorar el orquestador Saga con reintentos por paso y tiempo máximo de ejecución.
- [ ] Agregar idempotencia en las operaciones de escritura para que un reintento no duplique datos.
- [ ] Documentar claramente la diferencia entre "transacción real" (un solo motor) y "saga" (varios motores).
**Criterio de éxito:** un fallo a mitad de un lote no deja datos a medio escribir dentro de un mismo motor.
 
---
 
## Fase 6: Esquemas, validación y migraciones
 
**Objetivo:** detectar errores de datos antes de que lleguen a la base.
 
- [ ] Permitir definir un esquema por colección o tabla (con Pydantic o similar).
- [ ] Validar los datos antes de `insertar` y `actualizar`, con mensajes de error claros.
- [ ] Detectar y reportar diferencias entre el esquema definido y la estructura real de la base.
- [ ] Integrar Alembic para documentar y versionar cambios de esquema en bases SQL.
- [ ] Ofrecer un comando para generar el esquema a partir de una base existente (introspección).
**Criterio de éxito:** un dato con tipo incorrecto se rechaza antes de tocar la base, con un mensaje que indica el campo y el problema.
 
---
 
## Fase 7: Observabilidad
 
**Objetivo:** saber qué está pasando en producción sin adivinar.
 
- [ ] Exponer métricas en formato Prometheus: consultas por segundo, latencia, errores por base.
- [ ] Crear un dashboard de ejemplo en Grafana (archivo JSON incluido en el repositorio).
- [ ] Agregar trazas distribuidas con OpenTelemetry, para seguir una petición a través de la API y las bases.
- [ ] Agregar un `request_id` a cada petición HTTP y incluirlo en los logs.
- [ ] Mejorar el endpoint `/salud` para distinguir entre "API viva" y "bases disponibles" (liveness y readiness).
**Criterio de éxito:** ante un problema de latencia, se puede identificar en menos de cinco minutos qué base o qué consulta lo causa.
 
---
 
## Fase 8: Nuevos adaptadores
 
**Objetivo:** ampliar los motores soportados sin cambiar la interfaz.
 
- [ ] Adaptador para DynamoDB.
- [ ] Adaptador para Elasticsearch / OpenSearch (búsqueda de texto completo).
- [ ] Adaptador para Cassandra (si hay casos de datos masivos de escritura).
- [ ] Adaptador para bases en memoria de prueba (ya existe el falso, convertirlo en oficial y documentado).
- [ ] Guía paso a paso para escribir un adaptador nuevo, con una plantilla y una lista de pruebas que debe pasar.
**Criterio de éxito:** agregar un motor nuevo requiere escribir un solo archivo y pasar la suite de pruebas de contrato.
 
---
 
## Fase 9: Experiencia de desarrollo
 
**Objetivo:** que otra persona pueda usar el conector en minutos.
 
- [ ] Publicar el paquete en PyPI (`pip install universal-db`).
- [ ] Crear un CLI (`udb`) con comandos como `udb probar`, `udb listar`, `udb consultar`.
- [ ] Generar documentación automática con MkDocs o Sphinx, publicada en GitHub Pages.
- [ ] Agregar tipado completo con `py.typed` para que los editores den autocompletado.
- [ ] Crear un proyecto de ejemplo completo (pedidos en Postgres, eventos en Mongo, carrito en Redis) como demo ejecutable con un solo comando.
- [ ] Agregar un `CHANGELOG.md` y seguir versionado semántico.
**Criterio de éxito:** una persona nueva instala el paquete, corre el ejemplo y ve resultados en menos de diez minutos.
 
---
 
## Fase 10: Portafolio y difusión
 
**Objetivo:** que el proyecto sea visible para reclutadores y para la comunidad.
 
- [ ] Agregar un diagrama de arquitectura en el README (Mermaid o imagen).
- [ ] Grabar una demo corta de dos a tres minutos y enlazarla en el README.
- [ ] Escribir un artículo técnico explicando el diseño (adaptador, fábrica, saga) y los problemas que resuelve.
- [ ] Agregar badges de CI, cobertura y versión en el README.
- [ ] Documentar decisiones de diseño en `docs/decisiones/` (formato ADR: contexto, decisión, consecuencias).
- [ ] Incluir una sección "Limitaciones conocidas" honesta en el README.
**Criterio de éxito:** el README permite entender el proyecto, su valor y sus límites en dos minutos de lectura.
 
---
 
## Prioridad sugerida
 
1. **Fase 1 y Fase 2:** son la base para que el proyecto sea confiable.
2. **Fase 4:** necesaria antes de cualquier uso fuera de tu computadora.
3. **Fase 3 y Fase 5:** mejoran rendimiento y consistencia.
4. **Fase 6 y Fase 7:** dan madurez para producción.
5. **Fase 8, 9 y 10:** crecen el alcance y la visibilidad del proyecto.
 