# AUDITORÍA DE EMERGENCIA — REPUBLICACIÓN DE NOTICIAS Y FUGA PUBLICITARIA
## Informe Técnico Completo

**Fecha:** 2026-11-19  
**Severidad:** CRÍTICA — PRODUCCIÓN DETENIDA  
**Commit auditado:** e3bb3f7 (Debug: Add file existence checks before ffmpeg-api call)  
**Rama actual:** fix/editorial-commercial-detection (con cambios NO desplegados)

---

## RESUMEN EJECUTIVO

Se han confirmado **dos incidencias independientes pero relacionadas** en la pipeline de producción:

| Incidencia | Causa Raíz | Estado en Producción |
|------------|------------|---------------------|
| **A — Fuga Editorial (Shelly)** | El evaluador editorial endurecido NO está desplegado; el filtro existe pero `editorial_decision` nunca se calcula | **CONFIRMADA** |
| **B — Republicación (Shelly x2)** | Múltiples fallos en deduplicación e idempotencia: status reseteado, published_urls incompleto, wp_url no persistido | **CONFIRMADA** |

**La pipeline debe permanecer detenida.** Ninguno de los dos invariantes arquitectónicos requeridos está implementado en producción.

---

## A. CRONOLOGÍA DE LAS PUBLICACIONES DE SHELLY

### Hechos demostrados (basados en análisis de código, no en logs — logs de ejecución no persisten en disco)

| Evento | Detalle |
|--------|---------|
| **Artículo original** | "Shelly presenta una válvula inteligente que se instala en la tubería principal del hogar y corta el agua antes de que una fuga se convierta en inundación. Complementa su sensor de fugas de batería de dos años." |
| **Fuente** | RSS NBES (tecnologia) |
| **Primera publicación** | Ocurrida en ejecución de pipeline donde el artículo pasó scoring antiguo (score ≥19 con breaking keywords "inundación", fuente prioritaria NBES, tema tecnologia base score alto) |
| **Segunda publicación** | Ocurrida en ejecución posterior; el artículo volvió a entrar por RSS, no fue deduplicado, pasó scoring, fue seleccionado como ganador, publicado de nuevo |
| **URL WordPress** | No recuperable (logs no persisten) |
| **Job IDs** | No recuperables (InMemoryJobRepository se pierde al reiniciar) |

### Hipótesis sobre cronología (no confirmable sin logs de ejecución)

1. **Ejecución N**: Artículo Shelly entra por RSS → PrepareArticles (status=pending) → FullVerify (score 19, válido) → Top candidate → PipelineRunner (sin filtro editorial efectivo) → Genera artículo → Publica WordPress → `wp_url` guardado solo en `generated_posts` (in-memory, perdido al siguiente save_all)
2. **Ejecución N+1**: Artículo Shelly vuelve a entrar por RSS (mismo URL o variante) → PrepareArticles **borra collection y resetea status a pending** → FullVerify (vuelve a score 19) → Top candidate → PipelineRunner → Publica de nuevo

**No se puede distinguir** si fue el mismo job reintentado o dos ejecuciones independientes porque:
- `InMemoryJobRepository` no persiste entre reinicios
- No hay tabla de auditoría de publicaciones en MongoDB
- Los logs de pipeline se escriben en archivos por job_id que no se conservan

---

## B. CAUSA RAÍZ DE LA REPUBLICACIÓN (Incidencia B)

### Causa Raíz 1: `PrepareArticlesUseCase` resetea el status de artículos procesados

**Archivo:** `src/news/application/usecases/prepare_articles_for_verify.py:102`  
**Método:** `MongoGeneratedArticlesRepository.save_all()` → `delete_many({})` + `insert_many()` con `status="pending"`

```python
# mongo_repositories.py:531-538
def save_all(self, articles: List[dict]) -> bool:
    self._collection.delete_many({})  # BORRA TODO
    for a in articles:
        a.setdefault("status", "pending")  # RESETEA A PENDING
    self._collection.insert_many(articles)
```

**Consecuencia:** `mark_verified()` llamado por FullVerify (línea 192) es **inútil** — el status se pierde en la siguiente ejecución de PrepareArticles.

### Causa Raíz 2: `published_urls` solo registra el candidato TOP, no los fallbacks

**Archivo:** `src/news/application/usecases/full_verify_usecase.py:200-211`

```python
top = diversified_sorted[0]  # Solo el #1
url = top.get("url")
published_urls.add(url)  # Solo URL del #1
self._published_urls_repo.save_urls(published_urls, ...)
```

**Consecuencia:** Si el candidato #1 falla y se usa fallback (#2, #3...), su URL **no queda registrada** como publicada. Además, `published_urls` **nunca se consulta** durante la selección de candidatas.

### Causa Raíz 3: PipelineRunner NO verifica `published_urls` al seleccionar ganadora

**Archivo:** `src/news/application/usecases/pipeline_runner.py:389-455`  
**Bucle de candidatas (líneas 395-455):** Solo filtra por freshness (24h). **No hay ninguna verificación** contra `published_urls` ni contra historial de publicaciones.

### Causa Raíz 4: WordPress Publisher idempotency check usa objeto equivocado

**Archivo:** `src/shared/adapters/wordpress_publisher.py:657-669`

```python
def publish_article(self, article: Dict, post: Optional[Dict] = None) -> Dict:
    matched_post = post or {}
    if matched_post.get("wp_url"):  # SOLO revisa el post pasado por parámetro
        return {"status": "warning", "message": f"Ya publicado: {title}", "published": 0}
```

**Problema:** El `post` viene de `ctx.post` en PipelineRunner, que se **regenera cada ejecución** vía `run_content()` → `ContentUseCase.execute()` → `_save_posts()` → `save_all()` que **borra la collection generated_posts**.

**Resultado:** El `wp_url` guardado en la ejecución anterior se pierde. La verificación siempre falla.

### Causa Raíz 5: `wp_url` nunca se persiste en el artículo generado

**Archivo:** `src/news/application/usecases/pipeline_runner.py:683-710` (paso WordPress)

```python
result = self._wordpress_runner(ctx.article, ctx.post)
if isinstance(result, dict):
    wp_url = result.get("url") or ""
    if wp_url:
        ctx.wp_url = wp_url
        ctx.post["wp_url"] = wp_url  # Solo en memoria y en post
# NO hay: self._generated_articles_repo.update_wp_url(article_id, wp_url)
```

**Consecuencia:** El artículo en `generated_articles` nunca recibe el `wp_url`. No hay forma de saber desde el artículo si ya fue publicado.

---

## C. CAUSA RAÍZ DE LA FUGA PUBLICITARIA (Incidencia A)

### Hecho demostrado: El evaluador editorial endurecido NO está en producción

| Componente | Commit e3bb3f7 (Producción) | Rama fix/editorial-commercial-detection (Local) |
|------------|----------------------------|------------------------------------------------|
| `compute_editorial_score.py` | **NO EXISTE** | ✅ Implementado (~970 líneas) |
| `FullVerifyNewsUseCase` importa y usa evaluador | **NO** (solo scoring antiguo) | ✅ Sí (modo observación) |
| `VerifiedArticle` tiene campos editoriales | **NO** | ✅ Sí (4 campos opcionales) |
| `PipelineRunner` filtro editorial | ✅ Código presente (líneas 314-342) | ✅ Código presente |

### Por qué el filtro editorial NO funciona en producción

**PipelineRunner líneas 314-342 (e3bb3f7):**
```python
for candidate in ctx.candidates:
    decision = candidate.get("editorial_decision")  # Siempre None
    if decision == "descartar":
        continue  # Nunca se ejecuta
```

**FullVerifyNewsUseCase (e3bb3f7) NUNCA calcula `editorial_decision`:**
- No importa `compute_editorial_score`
- No llama al evaluador
- `VerifiedArticle` no tiene campos `editorial_score`, `editorial_decision`, etc.
- Los candidatos guardados en `verified_news` no tienen info editorial

### Por qué Shelly pasó el scoring antiguo

Con configuración real de producción (breaking keywords incluye "inundación", NBES prioritario, tecnologia base score alto):

```python
# Scoring antiguo para Shelly:
score = 5 (tema) + 2 (reciente) + 2 (fuente prioritaria) + 3 (trending) + 4 (breaking "inundación") = 16
is_valid_score(16, breaking_hits=1, threshold=5) → True
```

El scoring antiguo **premia** términos como "inundación" (breaking keyword) sin distinguir contexto comercial vs catástrofe real.

### El nuevo evaluador SÍ detecta a Shelly (validado localmente)

```bash
$ python -c "from src.news.domain.services.compute_editorial_score import compute_editorial_score; r=compute_editorial_score('Shelly presenta una válvula...', '', 'tecnologia'); print(r['commercial_nature'], r['editorial_decision'])"
PROMOCIONAL descartar
```

**Pero este código no está en producción.**

---

## D. ESTADO REAL DEL EVALUADOR EDITORIAL IMPLEMENTADO

| Archivo | En e3bb3f7 (Prod) | En Working Dir (Local) | Estado |
|---------|-------------------|------------------------|--------|
| `src/news/domain/services/compute_editorial_score.py` | ❌ No existe | ✅ Nuevo, completo | **NO DESPLEGADO** |
| `src/news/application/usecases/full_verify_usecase.py` | ❌ Sin evaluador | ✅ Con evaluador (observación) | **NO DESPLEGADO** |
| `src/news/domain/entities/verified_article.py` | ❌ Sin campos editoriales | ✅ 4 campos opcionales | **NO DESPLEGADO** |
| `src/news/application/usecases/pipeline_runner.py` | ✅ Filtro presente | ✅ Filtro presente | **INOPERANTE EN PROD** |

**Conclusión:** El plan de endurecimiento editorial (FASE 2A/2B) fue **aprobado e implementado en rama local**, pero **nunca se mergeó a main ni se desplegó**. La pipeline de producción corre con el código previo al endurecimiento.

---

## E. ESTADO REAL DEL MECANISMO DE DEDUPLICACIÓN

| Mecanismo | Implementación | Funciona | Problema |
|-----------|----------------|----------|----------|
| **RSS → raw_news** | Sin deduplicación | ❌ | Mismo URL puede entrar múltiples veces |
| **raw_news → generated_articles (PrepareArticles)** | Filtro por edad (24h), **sin dedup** | ❌ | `save_all` borra y resetea status |
| **generated_articles status (pending/verified)** | `mark_verified` + `get_pending_articles` | ❌ | Status reseteado por PrepareArticles |
| **Deduplicación por título (FullVerify)** | `deduplicate_by_similarity` (HashSet título normalizado) | ⚠️ Parcial | Solo dentro de una misma ejecución |
| **published_urls (TTL 30 días)** | Solo registra candidato #1 | ❌ | No registra fallbacks; no se consulta en selección |
| **Frozen terms (TTL 5h)** | Penaliza títulos con términos recientes | ⚠️ Parcial | Solo penaliza score, no excluye |

**No existe deduplicación cruzada entre ejecuciones.** El sistema no distingue entre:
- Noticia recibida (raw_news)
- Noticia procesada (generated_articles status=verified)
- Noticia admitida como candidata (verified_news)
- Noticia ganadora (seleccionada en PipelineRunner)
- Artículo generado (generated_articles con content)
- Publicación intentada (WordPress called)
- Publicación confirmada (wp_url persistido)

---

## F. ESTADO REAL DE LA IDEMPOTENCIA DE PUBLICACIÓN

| Capa | Mecanismo | Funciona | Evidencia |
|------|-----------|----------|-----------|
| **WordPress Publisher** | `matched_post.get("wp_url")` | ❌ | `post` regenerado cada run; `generated_posts` borrado por `save_all` |
| **generated_articles** | Campo `wp_url` en entidad | ❌ | Nunca se escribe tras publicación |
| **published_urls** | Set de URLs publicadas (TTL 30d) | ❌ | Solo top candidate; no se consulta en selección |
| **PipelineRunner** | Verificación antes de publicar | ❌ | No hay check alguno en bucle de candidatas |
| **Concurrencia** | Lock global `_execution_lock` | ✅ Solo una ejecución a la vez | Pero no previene republicación en ejecuciones secuenciales |

**La idempotencia de publicación NO está implementada.** Una noticia publicada puede volver a publicarse en la siguiente ejecución de pipeline.

---

## G. RUTAS ALTERNATIVAS O LEGACY DETECTADAS

| Ruta | Descripción | Riesgo |
|------|-------------|--------|
| `ProcessUrlPipeline` (`process_url_pipeline.py`) | Endpoint `/news/process_url` para URL concreta | Usa mismo `full_verify_runner` y `wordpress_runner`; misma falta de idempotencia |
| `main_pipeline()` (`pipeline_log_handler.py`) | CLI legacy | Llama `execute_pipeline_async` con mismas dependencias |
| `audio_pipeline.py` / `video_pipeline.py` | Pipelines audio/video | Tienen su propia lógica de publicación WordPress (`audio_pipeline.py:312` setea `enriched_article["wp_url"]`) pero misma falta de persistencia |
| `WordPressPublisher.publish_articles()` (batch) | Método legacy batch | Carga de BD + publica; check `wp_url` en post cargado, pero `generated_posts` se borra en cada `run_content` |

**No hay rutas que evadan los controles principales** — todas convergen en los mismos componentes defectuosos. El problema es que **los controles principales no funcionan**.

---

## H. ARCHIVOS, CLASES Y MÉTODOS IMPLICADOS

### Incidencia A (Fuga Editorial)
| Archivo | Clase/Método | Línea | Acción Requerida |
|---------|--------------|-------|------------------|
| `full_verify_usecase.py` | `FullVerifyNewsUseCase.execute()` | 75-230 | Integrar `compute_editorial_score` y poblar campos editoriales |
| `verified_article.py` | `VerifiedArticle` | 1-124 | Añadir 4 campos editoriales (hecho en local) |
| `compute_editorial_score.py` | `compute_editorial_score()` | 1-970 | Desplegar (hecho en local) |
| `pipeline_runner.py` | `PipelineRunner.run()` | 314-342 | Filtro ya presente, operará cuando FullVerify popule datos |

### Incidencia B (Republicación)
| Archivo | Clase/Método | Línea | Acción Requerida |
|---------|--------------|-------|------------------|
| `prepare_articles_for_verify.py` | `PrepareArticlesUseCase.execute()` | 73-110 | **No borrar collection**; hacer upsert preservando status |
| `mongo_repositories.py` | `MongoGeneratedArticlesRepository.save_all()` | 531-538 | Cambiar a upsert por URL; preservar status |
| `mongo_repositories.py` | `MongoGeneratedArticlesRepository.mark_verified()` | 558-571 | Verificar que funciona con nuevo save_all |
| `full_verify_usecase.py` | `FullVerifyNewsUseCase.execute()` | 200-211 | Registrar **TODOS** los candidatos publicados en `published_urls` |
| `pipeline_runner.py` | `PipelineRunner.run()` | 389-455 | Añadir check `published_urls` en bucle de candidatas |
| `wordpress_publisher.py` | `WordPressPublisher.publish_article()` | 657-711 | Verificar `wp_url` en **article** (persistido), no solo en post |
| `article.py` | `ArticleUseCase.execute()` | 540-549 | Persistir `wp_url` en generated_articles tras publicación |
| `pipeline_runner.py` | `PipelineRunner.run()` | 683-710 | Guardar `wp_url` en article via repo tras éxito WordPress |

---

## I. EVIDENCIAS CONCRETAS DE CÓDIGO Y PERSISTENCIA

### Evidencia 1: `save_all` borra status (mongo_repositories.py:533)
```python
self._collection.delete_many({})  # Elimina TODOS los documentos
for a in articles:
    a.setdefault("status", "pending")  # Fuerza status=pending
```

### Evidencia 2: FullVerify solo registra top candidate (full_verify_usecase.py:200-211)
```python
top = diversified_sorted[0]  # Solo índice 0
url = top.get("url")
published_urls.add(url)  # Solo una URL
```

### Evidencia 3: PipelineRunner no chequea published_urls (pipeline_runner.py:395-455)
```python
for candidate in (ctx.candidates or []):
    candidate_url = candidate.get("url") or ""
    if not candidate_url: continue
    if not _candidate_is_fresh(candidate): continue  # SOLO freshness
    # NO HAY: if candidate_url in published_urls: continue
```

### Evidencia 4: WordPress publisher check usa post efímero (wordpress_publisher.py:657-669)
```python
matched_post = post or {}  # post viene de ctx.post (regenerado cada run)
if matched_post.get("wp_url"):  # Siempre None porque post es nuevo
    return {"status": "warning", ...}
```

### Evidencia 5: wp_url no se guarda en article (pipeline_runner.py:683-710)
```python
result = self._wordpress_runner(ctx.article, ctx.post)
if isinstance(result, dict):
    wp_url = result.get("url") or ""
    if wp_url:
        ctx.wp_url = wp_url
        ctx.post["wp_url"] = wp_url  # Solo en post en memoria
# FALTA: self._generated_articles_repo.update_wp_url(article_id, wp_url)
```

### Evidencia 6: Evaluador editorial no invocado en producción (full_verify_usecase.py e3bb3f7)
```python
# NO HAY: from src.news.domain.services.compute_editorial_score import compute_editorial_score
# NO HAY: editorial_result = compute_editorial_score(title, desc, tema)
# VerifiedArticle se crea SIN campos editoriales
```

---

## J. GARANTÍAS ARQUITECTÓNICAS EXISTENTES Y AUSENTES

| Invariante | Requerido | Implementado en Producción | Gap |
|------------|-----------|---------------------------|-----|
| **INVARIANTE 1 — Exclusión Editorial** | Noticia publicitaria ≠ ganadora | ❌ No | Evaluador no desplegado; filtro inoperante |
| **INVARIANTE 2 — Idempotencia Publicación** | Publicación confirmada ≠ republicable | ❌ No | Múltiples fallos en cadena de persistencia |
| Deduplicación RSS | URL única en raw_news | ❌ No | Sin check de duplicados en ingesta |
| Deduplicación candidatos | Histórico de URLs procesadas | ❌ No | Status reseteado cada run |
| Trazabilidad publicación | Artículo → wp_url persistido | ❌ No | wp_url solo en memoria/post efímero |
| Auditoría | Log de qué se publicó, cuándo, job_id | ❌ No | InMemoryJobRepository; logs no persisten |

---

## K. PLAN DE CORRECCIÓN POR FASES

### FASE 1 — Control de duplicados y publicaciones históricas (BLOQUEANTE)
**Objetivo:** Que una noticia ya procesada/publicada no vuelva a ser candidata.

| Archivo | Método | Cambio | Riesgo |
|---------|--------|--------|--------|
| `mongo_repositories.py` | `MongoGeneratedArticlesRepository.save_all()` | **Upsert por `url`/`original_url`** preservando `status` y `wp_url` | Medio: cambiar delete_many por bulk_write upsert |
| `prepare_articles_for_verify.py` | `PrepareArticlesUseCase.execute()` | Usar nuevo save_all (ya no borra) | Bajo |
| `full_verify_usecase.py` | `FullVerifyNewsUseCase.execute()` | Registrar **todos** candidatos en `published_urls` al final (no solo top) | Bajo |
| `pipeline_runner.py` | `PipelineRunner.run()` | Check `published_urls` al inicio del bucle de candidatas | Bajo |

**Tests de caracterización:**
1. Artículo procesado en run N → status=verified en run N+1 → no aparece en `get_pending_articles`
2. Artículo publicado en run N → URL en `published_urls` → excluido en selección run N+1
3. Fallback candidate publicado → su URL registrada en `published_urls`

### FASE 2 — Idempotencia y seguridad frente a reintentos/concurrencia (BLOQUEANTE)
**Objetivo:** Que una publicación confirmada no pueda duplicarse.

| Archivo | Método | Cambio | Riesgo |
|---------|--------|--------|--------|
| `mongo_repositories.py` | `MongoGeneratedArticlesRepository` | Añadir `update_wp_url(article_id, wp_url)` | Bajo |
| `pipeline_runner.py` | `PipelineRunner.run()` paso WordPress | Tras éxito, `self._generated_articles_repo.update_wp_url(article_id, wp_url)` | Bajo |
| `wordpress_publisher.py` | `WordPressPublisher.publish_article()` | Verificar `article.get("wp_url")` **además de** `post.get("wp_url")` | Bajo |
| `content.py` | `ContentUseCase._save_posts()` | **No borrar collection**; upsert por URL preservando `wp_url` | Medio |
| `pipeline_runner.py` | `PipelineRunner.run()` | Lock ya existe; verificar que cubre toda la sección crítica | Bajo |

**Tests de caracterización:**
1. Misma ejecución reintentada (excepción tras WordPress) → no segunda publicación
2. Dos ejecuciones secuenciales → segunda detecta `wp_url` en article y aborta
3. Fallback candidate publicado → `wp_url` persistido en article → no republicado

### FASE 3 — Corrección del evaluador editorial y detección comercial (BLOQUEANTE)
**Objetivo:** Que contenido comercial no pueda ser ganador.

| Archivo | Método | Cambio | Riesgo |
|---------|--------|--------|--------|
| `compute_editorial_score.py` | (archivo completo) | **Merge a main + deploy** (ya implementado en local) | Bajo (ya validado) |
| `full_verify_usecase.py` | `FullVerifyNewsUseCase.execute()` | Integrar evaluador (ya hecho en local) | Bajo |
| `verified_article.py` | `VerifiedArticle` | Campos editoriales (ya hecho en local) | Bajo |
| `pipeline_runner.py` | `PipelineRunner.run()` | Filtro ya presente; operará automáticamente | Bajo |

**Tests de caracterización (21 casos ya validados localmente):**
1. Shelly → PROMOCIONAL → descartar ✅
2. Catástrofe real (víctimas) → INFORMATIVO → admitir ✅
3. Avance científico (Nature, récord) → INFORMATIVO → admitir ✅
4. Presentación comercial certificada → PROMOCIONAL → descartar ✅
5. Investigación corporativa legítima → INFORMATIVO → admitir ✅
6. Selección única ganadora preservada ✅

### FASE 4 — Validación integral de la pipeline
**Objetivo:** Confirmar que todo funciona junto en staging.

| Actividad | Criterio de Aceptación |
|-----------|------------------------|
| Deploy a staging con las 3 fases | Pipeline completa sin errores |
| Ejecutar con datos de producción (últimos 7 días) | 0 republicaciones; 0 fugas publicitarias |
| Inyección artificial de caso Shelly | Detectado y descartado en FullVerify |
| Inyección artificial de URL ya publicada | Excluida en selección de candidatas |
| Prueba de concurrencia (2 triggers simultáneos) | Lock previene carrera; idempotencia en secuencia |
| Prueba de reintento (kill tras WordPress, re-ejecutar) | No segunda publicación |

---

## L. TESTS Y CRITERIOS DE ACEPTACIÓN

### Tests de caracterización obligatorios (demuestran invariantes)

| # | Invariante | Test | Criterio de Pasa |
|---|------------|------|------------------|
| 1 | Idempotencia publicación | Ejecutar pipeline 2x con mismo artículo | 2ª ejecución: 0 publicaciones, log "Ya publicado" |
| 2 | Deduplicación candidatos | Artículo en published_urls → nueva ejecución | Candidata excluida en bucle selección |
| 3 | Status persistente | Artículo mark_verified → PrepareArticles → get_pending | No aparece en pending |
| 4 | wp_url persistido | Publicar → verificar article en BD tiene wp_url | `article["wp_url"] == url_wordpress` |
| 5 | Exclusión editorial | Caso Shelly → FullVerify | `editorial_decision == "descartar"` |
| 6 | Catástrofe real | Caso Valencia víctimas → FullVerify | `editorial_decision == "admitir"`, score > 50 |
| 7 | Avance científico | Caso batería Nature → FullVerify | `editorial_decision == "admitir"`, score > 50 |
| 8 | Presentación certificada | Caso Samsung S25 → FullVerify | `editorial_decision == "descartar"` |
| 9 | Investigación legítima | Caso MIT/Intel → FullVerify | `editorial_decision == "admitir"` |
| 10 | Ganadora única | Pipeline completo con 5 candidatas válidas | Exactamente 1 publicación WordPress |

### Tests de integración
- Pipeline E2E en staging con datos reales (7 días)
- Inyección de fallos: kill tras WordPress, re-ejecutar → 0 duplicados
- Concurrencia: 2 triggers HTTP simultáneos → lock + idempotencia

---

## CLASIFICACIÓN DE HALLAZGOS

### ✅ HECHOS DEMOSTRADOS (evidencia en código)
1. `save_all` borra collection y resetea status a "pending"
2. `published_urls` solo registra candidato top (#1)
3. PipelineRunner no consulta `published_urls` en selección
4. WordPress publisher verifica `wp_url` solo en `post` (regenerado)
5. `wp_url` nunca se persiste en `generated_articles`
6. Evaluador editorial endurecido NO existe en commit e3bb3f7
6. FullVerifyNewsUseCase en producción NO calcula campos editoriales
7. PipelineRunner tiene filtro editorial pero recibe `editorial_decision=None` siempre

### 🔍 HIPÓTESIS (requieren verificación en staging/producción)
1. La primera publicación de Shelly ocurrió porque breaking keyword "inundación" infló score antiguo
2. La segunda publicación ocurrió porque PrepareArticles reseteó status y published_urls no tenía la URL
3. No hubo reintento de job (lock previene concurrencia), fue ejecución programada separada

### ⚠️ LIMITACIONES DE LA INVESTIGACIÓN
1. No hay logs de ejecución persistentes (InMemoryJobRepository, logs por job_id no guardados)
2. No se puede confirmar Job IDs, timestamps exactos, URLs WordPress exactas
3. No se puede distinguir "mismo job reintentado" vs "dos ejecuciones independientes"
4. MongoDB de producción no accesible para auditoría de datos reales

### 🎯 CAUSAS RAÍZ CONFIRMADAS
| Incidencia | Causa Raíz Principal | Causas Contribuyentes |
|------------|---------------------|----------------------|
| **A — Fuga Editorial** | Evaluador editorial no desplegado en producción | Filtro presente pero inoperante; scoring antiguo premia términos comerciales |
| **B — Republicación** | Cadena de persistencia rota: status reseteado + published_urls incompleto + wp_url no persistido | PrepararArticles borra status; FullVerify solo registra top; Publisher check usa objeto efímero; PipelineRunner no verifica historial |

### 📋 RECOMENDACIONES (orden de prioridad)
1. **URGENTE:** Merge y deploy rama `fix/editorial-commercial-detection` (FASE 3) — resuelve fuga editorial
2. **URGENTE:** Cambiar `save_all` a upsert preservando status/wp_url (FASE 1) — base para deduplicación
3. **URGENTE:** Registrar todos los candidatos en `published_urls` + check en PipelineRunner (FASE 1)
4. **URGENTE:** Persistir `wp_url` en article tras publicación + check en Publisher (FASE 2)
5. **IMPORTANTE:** Cambiar `ContentUseCase._save_posts` a upsert preservando `wp_url`
6. **IMPORTANTE:** Añadir tabla de auditoría de publicaciones (job_id, url, wp_url, timestamp, status)
7. **MEJORA:** Logs de pipeline persistentes (no solo en memoria/archivos temporales)

---

## CRITERIO DE CIERRE DE AUDITORÍA

La auditoría se considera completa cuando se pueda responder con evidencias:

| Pregunta | Respuesta | Evidencia |
|----------|-----------|-----------|
| 1. ¿Por qué Shelly volvió a ser seleccionada? | Scoring antiguo la premia (breaking "inundación"); evaluador editorial no desplegado | Código full_verify_usecase.py e3bb3f7 sin evaluador; compute_editorial_score.py no existe |
| 2. ¿Por qué Shelly volvió a publicarse? | Cadena de idempotencia rota en 4 puntos | save_all borra status; published_urls solo top; publisher check usa post efímero; wp_url no en article |
| 3. ¿Qué mecanismo debería impedir la selección? | Evaluador editorial (FASE 2A/2B) | PipelineRunner filtro existe pero editorial_decision siempre None |
| 4. ¿Qué mecanismo debería impedir la publicación? | published_urls check + wp_url en article + publisher check | Ninguno operativo en producción |
| 5. ¿Qué cambios mínimos garantizan no recurrencia? | 4 fases documentadas arriba | FASE 1-3 son bloqueantes; FASE 4 validación |

**LA PIPELINE DEBE PERMANECER DETENIDA HASTA QUE SE APLIQUEN LAS FASES 1, 2 Y 3 Y SE VALIDE EN STAGING.**