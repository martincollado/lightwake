# ADR-030 — Corpus de cine en PostgreSQL con pgvector y embeddings locales

- **Estado**: propuesto (23 nov 2026)
- **Fecha**: 2026-11-23
- **Sustituye a**: —
- **Relacionado**: ADR-004 (solo PostgreSQL, también como cola), ADR-006 (la IA entra por MCP), ADR-013 (nada de pago sin un sí), ADR-017 (Python 3.15), ADR-020 (AGPL), ADR-025 (el asistente), ADR-026 (referencias visuales)

## Contexto y problema

El asistente y la app necesitan oficio de cine con fuentes, no de memoria: tipos de plano, focales, hora dorada y azul, movimientos de cámara, eje y raccord, ritmo de montaje, sonido directo, color y dron. Tiene que salir citado (título, autor, licencia y enlace) para que se pueda comprobar y para cumplir las licencias.

Restricciones:

- **Sin gasto.** Ni API de embeddings de pago ni nada que gaste por consulta (ADR-013).
- **Solo PostgreSQL** (ADR-004). Ni Qdrant, ni Elasticsearch, ni Redis.
- **Python 3.15** (ADR-017). **No hay wheel de `onnxruntime` para cp315**: lo comprobé con `uv pip install --dry-run fastembed` (todas sus versiones dependen de un onnxruntime sin wheel cp315). Así que fastembed y ONNX quedan fuera. `torch` sí resuelve en 3.15, pero son cientos de MB (más de 2 GB con CUDA en Linux), demasiado para las imágenes de api, mcp y worker.
- **Licencias.** Solo texto reutilizable: dominio público, CC BY-SA (Wikipedia, Wikibooks), documentación abierta y notas propias. Ningún libro con derechos.
- **Memoria en producción** (el repositorio GitOps): worker con límite de 1280 Mi; api y mcp con 256 Mi.

## Decisión

### 1. pgvector en el mismo PostgreSQL 18

Dos tablas, `cine_sources` y `cine_chunks` (migración `0033`):

- **`cine_sources`**:
  - Una fila por texto: `key` estable (por ejemplo, `es.wikipedia:Hora dorada`), `kind`, título, autor, licencia y su URL.
  - `url` es el **permalink de la revisión indexada** (`?oldid=`), con su idioma y la fecha de esa revisión.
  - Guarda el texto completo, `content_sha256` y lo que se indexó (`indexed_sha256` e `indexed_with` = modelo@revisión/chunker vN).
- **`cine_chunks`**:
  - Campos: `body`, `section` (ruta de encabezados), `ordinal`, `token_count` e idioma.
  - `ts_config` (`spanish` o `english`).
  - `tsv`: columna **generada** y ponderada, con la sección en A y el cuerpo en B.
  - `embedding vector(384)`.
- **Índices**: HNSW (`vector_cosine_ops`, `m = 16`, `ef_construction = 64`) sobre `embedding`, y GIN sobre `tsv`.
- **Licencia y atribución**: se guardan una vez por fuente en `cine_sources`, no copiadas en cada fragmento. Cada fragmento las hereda por `source_id` (clave ajena obligatoria), y toda respuesta de búsqueda las devuelve con el enlace. Así no pueden divergir entre fragmentos de la misma revisión.

### 2. Conocimiento global con RLS de solo lectura

El corpus no es de un proyecto ni de un espacio, así que **no lleva `workspace_id`**. El aislamiento no se confía a la app:

- Las dos tablas llevan **`ENABLE` + `FORCE ROW LEVEL SECURITY`** con una única política **`FOR SELECT USING (true)`** (`rls.read_only_statements`).
- **`lightwake_app` lee todo y no puede escribir nada**: sin política de `INSERT`, `UPDATE` ni `DELETE`, esas órdenes fallan cerradas.
- Un `REVOKE` no bastaría: `grant_statements()` vuelve a dar `INSERT/UPDATE/DELETE ON ALL TABLES` en cada migración. Por eso la garantía es la política. Un test lo comprueba justo después de volver a ejecutar los grants.
- **Escribe solo el rol dueño** (`lightwake_owner`, `BYPASSRLS`): el cargador y el job del worker.
- En la fase B (varios espacios), ningún espacio puede envenenar el corpus global. Por eso no hay endpoint de ingesta en la API.

### 3. Embeddings locales sin gasto: multilingual-e5-small con NumPy

- **Modelo** (por qué este y no otro, en «Alternativas descartadas»):
  - [`intfloat/multilingual-e5-small`](https://huggingface.co/intfloat/multilingual-e5-small), con licencia MIT.
  - **384 dimensiones**: son el número fijado en la columna y en el ADR.
  - Cubre unos 100 idiomas, entre ellos español e inglés. Comparte espacio entre idiomas, pero en la práctica los resultados **tiran hacia el idioma de la pregunta**: incluso la pata vectorial sola pone por delante los fragmentos en español de una pregunta en español (ver «Medidas»).
- **Revisión fijada**: `614241f622f53c4eeff9890bdc4f31cfecc418b3`. Lleva `sha256` fijado para `config.json`, `tokenizer.json` y `model.safetensors`. Un fichero que no coincide se rechaza.
- **Motor**:
  - `lightwake_domain.cine.embedding` implementa el codificador BERT con **NumPy** en unas cien líneas: 12 capas de 384 con LayerNorm posterior, GELU exacta, *mean pooling* y normalización L2.
  - Tokeniza con **`sentencepiece`** (wheel cp315) a partir de `sentencepiece.bpe.model`, con los ids de XLM-R (orden fairseq: el id de SentencePiece más uno, y su `<unk>` pasa a 3). Al principio usé `tokenizers` con `tokenizer.json`, pero cargar ese vocabulario de 250 000 entradas cuesta unos 280 MB de memoria anónima, más de lo que tienen api y mcp. SentencePiece guarda el mismo vocabulario en unos 20 MB y da ids idénticos.
  - Los pesos se **mapean en memoria** desde `model.safetensors`: la tabla de 250 000 × 384 (el 80 % del fichero) se queda en disco y solo se cargan las filas usadas.
- **Verificación contra `transformers` + torch**, en la misma revisión y en un venv aparte:
  - Diferencia máxima de **1,2·10⁻⁷**.
  - Ids de tokens idénticos a los del tokenizador rápido de HF con acentos, ñ, comillas, saltos de línea, espacios dobles, CJK, griego, emoji, ligaduras, caracteres de ancho completo y truncado a 512.
  - Los espacios se colapsan antes de tokenizar: un espacio final añadía un token «▁» suelto.
  - Los vectores congelados están en `test_cine_embedding.py`, que se salta si el modelo no está.
- **Prefijos de E5**: `query:` para la pregunta y `passage:` para los fragmentos.
- **Alternativas descartadas**:
  - bge-m3 (1024 d, 568 M parámetros, el de la tarea): 2,2 GB en fp32, no cabe en api ni en mcp, y con NumPy sería unas 15 veces más lento por fragmento.
  - multilingual-e5-base (768 d): el doble de capas anchas y de memoria, para una mejora pequeña en recuperación; se puede cambiar más adelante (ver «Si se cambia de modelo»).
  - fastembed u ONNX: sin wheel para 3.15.
  - Un servidor aparte (TEI u Ollama): otro servicio que desplegar, y TEI no tiene imagen arm64 para el Mac.

### 4. Búsqueda híbrida con RRF

- **Pata léxica**:
  - Se extraen los lexemas de la consulta con `spanish` **y** `english` y se unen con **OR** (`to_tsquery('simple', 'a' | 'b' | …)`).
  - `websearch_to_tsquery` une con AND, y una pregunta entera no encontraría nada.
  - Se ordena con `ts_rank_cd` sobre el GIN.
- **Pata semántica**: `embedding <=> query` sobre el HNSW.
- **Fusión**:
  - Reciprocal Rank Fusion con **k = 60**, el valor del artículo original y el que usa Aerset. Cada pata trae `4 × limit` candidatos, con un mínimo de 20.
  - Máximo 3 fragmentos por fuente.
  - Cada resultado dice qué patas lo encontraron (`matched`).
- **Sin modelo**:
  - Si faltan los ficheros, la búsqueda responde solo con la pata léxica y lo dice: `mode: "lexical"`. Nunca finge.
  - La web muestra un aviso.
- **Filtro de idioma** opcional: `lang=es|en`.

### 5. Ingesta: un job del worker, idempotente

- **Troceado** (`lightwake_domain.cine.chunking`, puro):
  - Por secciones de MediaWiki (`== … ==`) o de Markdown (`## …`); un fragmento nunca cruza una sección.
  - Párrafos agrupados hasta unos **1000 caracteres** (unos 250 tokens, lejos de los 512 de E5), con **150 de solapamiento** cortado en palabra.
  - Los párrafos largos se parten por frases.
  - Se descartan las secciones de referencias, «véase también», enlaces externos y bibliografía.
  - El título y la sección se anteponen al texto que se embebe.
- **`ingest_cine_source`**:
  - Payload `{source_id}`, no el texto: las filas de `jobs` no se borran.
  - Escribe con la sesión del **rol dueño**, que se añade a `Context.owner` del worker.
  - **Idempotente**: si `sha256(texto)`, el modelo y la versión del troceador no cambian, devuelve `unchanged` y no toca nada. Si cambian, sustituye los fragmentos en una transacción.
- **Cargador** (`python -m lightwake_worker.cine_corpus load`):
  - Lee `apps/worker/src/lightwake_worker/cine_manifest.toml`. En el repo va solo la lista, nunca los textos.
  - Descarga cada página con la API de MediaWiki (TextExtracts) y **rechaza las páginas de desambiguación** (`pageprops.disambiguation`).
  - Guarda la **licencia que devuelve el propio wiki** (`siteinfo/rightsinfo`), «Colaboradores de Wikipedia» como autor y el permalink con `oldid`.
  - Hace upsert como dueño y encola un job por fuente.
  - Peticiones en serie, con pausa, User-Agent genérico y respeto del 429.
- **`fetch-model`** descarga el modelo comprobando el `sha256`.

### 6. Superficies

- **MCP**: `cine_search(query, limit, lang)`, de solo lectura, visible para el rol lector. Las instrucciones piden citar la fuente y recuerdan que CC BY-SA viaja con el texto citado.
- **API**:
  - `GET /v1/cine/search?q=&limit=&lang=` y `GET /v1/cine/sources`, para cualquier miembro con rol de lectura.
  - El codificador corre en `asyncio.to_thread`, y el modelo se carga una vez por proceso.
- **Web**:
  - Página «Saber de cine» / «Film craft» (`/saber-de-cine`), con su entrada en la barra lateral del lienzo, bajo «Referencias».
  - Calca el buscador de referencias (ADR-026), porque **no hay pantalla en Pen para ella**. Queda pendiente de que Martin la apruebe o la diseñe (ADR-018).
  - Textos en los catálogos es/en y tokens de `DESIGN.md`.

## Despliegue (lo que hace falta antes de migrar)

1. **pgvector en el clúster, sin perder datos.** El cambio de GitOps está preparado en la rama `feat/pgvector-corpus` del repositorio GitOps privado. Pasó un `kubectl apply --dry-run=server`.
   - **Qué cambia**:
     - `cluster.yaml`: `imageName` pasa de `18-minimal-trixie` a `ghcr.io/cloudnative-pg/postgresql:18-system-trixie`, la misma imagen que aerset-db.
     - `database.yaml` (nuevo, en `kustomization.yaml`): un CR `Database` llamado `lightwake` (owner `lightwake_owner`, cluster `lightwake-db`) con `extensions: [{name: vector, ensure: present}]`. Lleva `databaseReclaimPolicy: retain` y `Prune=false,Delete=false`: si se borra el objeto, la base se queda.
   - **Por qué no se pierden datos**:
     - Las dos imágenes tienen la misma versión mayor (18) y el mismo Debian (trixie, con la misma glibc y las mismas collations). Cambiar `imageName` no exige ni `pg_upgrade` ni volcado.
     - CNPG reinicia las instancias sobre **los mismos PVC**: primero la réplica y después un *switchover* (`primaryUpdateMethod: switchover`). El corte dura segundos.
     - El CR `Database` adopta la base que ya existe (la creó initdb) y solo ejecuta `CREATE EXTENSION vector`, que no toca ninguna tabla.
   - **Pasos** (los da la sesión principal):
     1. Lanzar un backup a demanda: `kubectl cnpg backup lightwake-db -n lightwake --method plugin --plugin-name barman-cloud.cloudnative-pg.io`. Esperar a que salga `completed`. Comprobar también que el archivo de WAL está al día (`kubectl cnpg status`).
     2. Fusionar y sincronizar la rama del GitOps (Application `lightwake-db-pro`). Seguir el rollout con `kubectl cnpg status lightwake-db -n lightwake` hasta que haya 2/2 instancias sanas con la imagen nueva.
     3. Comprobar que el `Database` está `APPLIED=true` y que la base tiene la extensión: `SELECT extversion FROM pg_extension WHERE extname='vector'`.
     4. Solo después, desplegar la versión de la app que trae la migración `0033` (el job PreSync de Alembic). Si se invierte el orden, la 0033 se para con un mensaje claro y no deja nada a medias.
     5. Ejecutar `fetch-model` y `cine_corpus load --workspace <id>` (puntos 3 y 4).
   - **Vuelta atrás**:
     - Antes de la 0033, basta con revertir el commit del GitOps. La extensión creada pero sin usar no molesta, y se puede quitar con `ensure: absent`.
     - Después de la 0033, primero `alembic downgrade 0032` (borra `cine_*`) y luego revertir.
     - Con la imagen `minimal`, PostgreSQL arranca, pero cualquier acceso a una columna `vector` falla porque falta la librería. Así que **nunca se vuelve a `minimal` con la 0033 aplicada**.
   - **Contexto**: `vector` **no es una extensión «trusted»** (`vector.control` 0.8.x no lo declara). Solo un superusuario puede crearla, y aquí la crea el operador.
2. **Desarrollo local**: `docker-compose.yml`, `deploy/compose.yml` y CI pasan a `pgvector/pgvector:pg18-trixie`. Es Debian trixie, como `postgres:18` (comprobado en el contenedor compartido: `pgdg13`), así que el volumen existente sirve sin cambiar glibc ni las collations. La etiqueta `pg18` a secas es bookworm y no valdría.
   - `init-roles.sql` crea la extensión en la base `lightwake`.
   - En un volumen que ya existe, `make dev-owner-role` la crea también.
   - Los tests la recrean en cada `reset_schema`, porque el usuario de test es superusuario.
3. **El modelo en los pods.**
   - El modelo (470 MB) **va dentro de las imágenes de api, mcp y worker**, como una capa propia: una etapa `model` al principio de cada Dockerfile que descarga los tres ficheros de la revisión fijada, comprueba su sha256 (si no coincide, falla el build) y los deja en `/opt/lightwake/models/multilingual-e5-small`, con `CINE_MODEL_DIR` ya puesto en la imagen. La etapa no depende de nada del repositorio, así que se cachea entre builds y la capa es idéntica en las tres imágenes. El hash y la revisión están duplicados en los Dockerfiles y en `embedding.py`: se cambian a la vez.
   - Al arrancar un pod no se descarga nada, y se quitó el `initContainer` `fetch-model` de los manifiestos (también el volumen `models`). Antes eran 3 × 470 MB por cada despliegue.
   - No se usa un PVC compartido porque el clúster no tiene clase de almacenamiento ReadWriteMany.
   - `fetch-model` se mantiene para el desarrollo local, donde el modelo se baja a `~/.cache/lightwake/models`.
4. **Memoria**: el worker cabe holgado en sus 1280 Mi. **api y mcp pasan de 256 Mi a 384 Mi** en `deploy/kustomize/base`, que `gitops-sync.sh` copia al `vendor/` del GitOps. Con el modelo caben en 256 Mi, pero sin margen para la caché de páginas del mapeo (ver «Medidas»).

## Medidas

Contenedor Linux arm64 (Docker en el Mac), con las imágenes de api y worker de esta rama y el límite de memoria del pod (`--memory`). Memoria anónima según `memory.stat` del cgroup; la caché de páginas del mapeo es recuperable y no cuenta para el OOM.

| Proceso | Límite | Antes de cargar el modelo | Con el modelo cargado | Pico del cgroup | Tiempo |
| --- | --- | --- | --- | --- | --- |
| api (importa `lightwake_api.main`) | 256 Mi | 95 MB anón. | 157 MB anón. + 76 MB de caché | 256 MB (llega al límite por la caché; sin OOM) | carga 0,9 s; consulta 66–277 ms (más lenta cuando la caché se queda sin sitio) |
| worker | 1280 Mi | 54 MB anón. | 136 MB anón. + 91 MB de caché | 554 MB | carga 1,2 s; fragmento de unos 1000 caracteres: 0,5 s en el contenedor (0,1 s en el Mac nativo) |

Con `tokenizers` en lugar de SentencePiece, la api llegaba a 214 MB anónimos solo al cargar.

**Corpus inicial** (local): 82 fuentes de `apps/worker/src/lightwake_worker/cine_manifest.toml` (29 de Wikipedia en español, 45 de Wikipedia en inglés y 8 de Wikibooks en inglés, todas CC BY-SA 4.0 según `rightsinfo`). Dan 1010 fragmentos, de unos 170 tokens de media, y el worker las indexó en unos 7 minutos. Tres entradas de la primera lista eran páginas de desambiguación («Zoom» y «Fundido» en español, «Crossing the Line» en inglés). Se cambiaron por «Zum», «Zoom lens» y «Dissolve (filmmaking)», y desde entonces el cargador las rechaza.

**Calidad, primera prueba en español**: 8 preguntas.
- 7 devuelven fragmentos pertinentes y citados: focal para retrato, hora dorada, sonido ambiente, trávelin frente a panorámica, plano general, corrección de color y fotografía aérea.
- Fallo: «¿qué pasa si la cámara cruza el eje entre dos personajes?» no saca la regla de los 180 grados. Comprobado:
  - Los 8 primeros resultados son en español y los encuentran las dos patas. La regla está en «180-degree rule» (inglés), y en español solo de pasada en «Continuidad cinematográfica».
  - La pata vectorial sola tampoco la saca. Sus 12 primeros son fragmentos en español (trávelin, movimientos de cámara, continuidad), con distancias de coseno entre 0,152 y 0,162. Es decir, multilingual-e5-small prefiere el mismo idioma.
  - Además, con RRF k = 60, un fragmento que está en las dos listas suma al menos 2/80 y supera a cualquiera que esté solo en una (1/61). Un fragmento en inglés casi nunca entra en la pata léxica de una pregunta en español, así que queda por detrás.
  - Pasa lo mismo con preguntas cuya respuesta solo está en inglés. «¿Cómo grabo el tono de sala?» no saca «Presence (sound recording)», y «¿dónde se coloca el micrófono de corbata?» no saca «Lavalier microphone». «¿Qué es un jump cut?» sí, porque el término es el mismo en los dos idiomas.
- Mejoras posibles, sin tocar el esquema:
  - Fuentes en español sobre el eje, el raccord y el sonido.
  - Una tercera pata, la consulta traducida al inglés por un glosario (como hace Aerset).
  - Más adelante, un modelo mayor (multilingual-e5-base).
  - Mientras tanto, la herramienta del MCP lo dice: pregunta en inglés, o pasa `lang=en`, para llegar a las fuentes inglesas.

## Consecuencias

- **A favor**:
  - Búsqueda con citas y sin gasto, dentro del mismo PostgreSQL.
  - Multilingüe.
  - Reproducible, con modelo y troceador versionados por fuente.
  - El corpus es de solo lectura para la app por construcción.
- **En contra**:
  - Un codificador propio que mantener; está cubierto por los vectores congelados.
  - 470 MB de modelo que llevar a los pods.
  - La extensión `vector` obliga a cambiar la imagen de CNPG.
- **Si se cambia de modelo**: la nueva dimensión exige una columna nueva y reindexar, y `indexed_with` lo detecta por fuente.
- **Notas propias de Martin**: el manifiesto tiene el hueco (`[[notes]]`), pero no hay ninguna. No se redactan notas a su nombre.
