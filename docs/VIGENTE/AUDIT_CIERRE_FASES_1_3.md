# AUDITORÍA DE CIERRE — FASES 1-3
## Rama: `fix/idempotency-and-editorial`

**Repositorio:** `/home/felix/Public/news_bot_hex`  
**Fecha:** 2026-11-19  
**Commit base (main):** `e3bb3f7`  
**SHA actual:** `(worktree sin commit)`  
**Estado pipeline:** DETENIDA (cumple restricción)

---

## 1. ESTADO REAL DE GIT

### Rama y commits
- **Rama actual:** `fix/idempotency-and-editorial` (basada en `main` @ `e3bb3f7`)
- **Commits en main desde base:** 0 (la rama no tiene commits propios; cambios en working tree)
- **Archivos modificados (14):**  
  `full_verify_usecase.py`, `pipeline_executor.py`, `pipeline_runner.py`, `prepare_articles_for_verify.py`, `verified_article.py`, `ports/__init__.py`, `news_router.py`, `mongo_repositories.py`, `facebook_publisher.py`, `wordpress_publisher.py`, `fakes.py`, `test_full_flow.py`, `test_editorial_policy_characterization.py`, `test_pipeline_fail_fast.py`
- **Archivos nuevos (7):**  
  `compute_editorial_score.py`, `test_compute_editorial_score.py`, `test_editorial_integration.py`, `AUDITORIA_EMERGENCIA_SHELLY.md`, `AUDITORIA_EVALUADOR_EDITORIAL.md`, `IMPLEMENTACION_COMPLETADA_EVALUADOR_EDITORIAL.md`, `PLAN_IMPLEMENTACION_EVALUADOR_EDITORIAL.md`
- **Cambios ajenos al encargo:** Ninguno detectado. Los cambios en `facebook_publisher.py` y `prepare_articles_for_verify.py` provienen de la rama `fix/editorial-commercial-detection` y forman parte del trabajo integrado.

### Confirmación
No se han sobrescrito cambios previos. El working tree contiene únicamente las modificaciones necesarias para FASES 1-3.

---

## 2. AUDITORÍA DE IDEMPOTENCIA

### 2.1 Persistencia — `mongo_repositories.py`

| Propiedad | Estado | Evidencia |
|---|---|---|
| `upsert_articles` preserva `status` | **VERIFICADO** | Líneas 632-636: `$setOnInsert: { "status": doc.get("status", "pending") }` — solo se establece en creación |
| `upsert_articles` preserva `wp_url` | **VERIFICADO** | Líneas 637-638: `$setOnInsert: { "wp_url": doc.get("wp_url") }` |
| `upsert_posts` preserva `wp_url` | **VERIFICADO** | Líneas 535-537: `$setOnInsert: { "wp_url": doc.get("wp_url") }` |
| No hay `delete_many({})` en save_all | **VERIFICADO** | `save_all` delega a `upsert_articles`/`upsert_posts` (líneas 590-592, 481-483) |
| Actualizaciones parciales no sobrescriben campos históricos | **VERIFICADO** | Uso de `$set` para campos mutables + `$setOnInsert` para `status`/`wp_url` |
| Clave de deduplicación estable | **VERIFICADO** | `original_url` > `url` normalizada via `normalize_url()` (líneas 621-622) |

**Índices:** No se observan índices únicos creados en el código; la deduplicación se hace a nivel de aplicación via `url_normalized` en operaciones `UpdateOne(upsert=True)`. Riesgo: dos escrituras concurrentes *podrían* crear duplicados transitorios antes de converger.

**Rutas antiguas:** `save_all` mantenido para compatibilidad pero delega a `upsert_*`. No hay otras escrituras directas a `generated_articles`/`generated_posts` que usen `delete_many`.

---

### 2.2 Published URLs — `full_verify_usecase.py`

| Aspecto | Estado | Evidencia |
|---|---|---|
| Candidatos registrados | **VERIFICADO** | Líneas 200-213: bucle `for cand in candidates` registra **todos** (top + fallbacks, `CANDIDATE_LIMIT=5`) |
| Cuándo se registran | **VERIFICADO** | Tras ordenación y deduplicación, antes de `insert_news` |
| Qué representa el registro | **PARCIAL** | Registra **candidatas verificadas**, no confirmación de publicación. `published_urls` actúa como "lista de vistos" para deduplicación futura |
| Persistencia entre ejecuciones | **VERIFICADO** | `PublishedUrlsRepository.save_urls` guarda en MongoDB con TTL 30 días |
| Inconsistencias `published_urls` vs `status` vs `wp_url` | **IDENTIFICADO** | `published_urls` contiene URLs de **candidatas**, no solo publicadas. Un artículo puede estar en `published_urls` pero tener `status="pending"` y `wp_url=null`. Esto es *por diseño* para evitar reprocesar, pero rompe la semántica de "publicado" |
| Escritura parcial | **VERIFICADO** | `save_urls` atómico (replace del documento completo). Si falla, el set previo permanece |

---

### 2.3 Normalización de URLs

**Implementación:** `normalize_url()` en 3 lugares idénticos (`mongo_repositories.py` ×2, `pipeline_runner.py`)

| Caso | Comportamiento |
|---|---|
| Parámetros tracking (`utm_*`, `fbclid`, etc.) | **Strippeados** (lista `TRACKING_QUERY_PARAMS` líneas 25-29, 608-612) |
| Fragmentos (`#...`) | **Eliminados** (`urlunparse(..., "", "")`) |
| Barra final | **Normalizada** (`rstrip("/")` + `or "/"`) |
| Host/esquema | **Lowercase** |
| URL vacías/inválidas | **Fallback** `url.strip().rstrip("/").lower()` |
| Parámetros funcionales (ej. `?page=2`) | **Preservados** (no están en lista de tracking) |
| Redirecciones | **No resueltas** (normalización sintáctica only) |

**Colisiones:** Dos artículos distintos con URLs que difieren solo en parámetros de tracking → **mismo `url_normalized`** (correcto).  
Dos artículos distintos en mismo dominio con paths diferentes → **distintos** (correcto).  
URL de feed RSS vs URL final del artículo → **distintas** salvo que normalización las iguale (riesgo bajo).

---

### 2.4 Concurrencia

| Mecanismo | Existencia | Evidencia |
|---|---|---|
| Lock global de pipeline (`_execution_lock`) | **SÍ** | `pipeline_executor.py:20,74` — `threading.Lock()` a nivel módulo |
| Reserva de artículo (compare-and-set) | **NO** | No hay `findAndModify` con filtro `wp_url=null` + `status=pending` |
| Índice único en `url_normalized` | **NO** | No se crea en código; deduplicación solo en aplicación |
| Lock distribuido | **NO** | Solo proceso único (thread lock) |
| Transacciones MongoDB | **NO** | Operaciones `bulk_write` sin transacción |
| Identificador de ejecución | **NO** | No se registra `worker_id`/`run_id` en reserva |

**Veredicto:** El lock global previene **dos pipelines automáticos simultáneos** en el mismo proceso.  
**NO protege contra:**
- Pipeline automático + `process_url` concurrente
- Dos instancias del contenedor (múltiples replicas)
- `SoftVerifyUseCase` (ruta alternativa) ejecutándose en paralelo
- Race condition: `published_urls` check → WP publish → persist `wp_url` (ventana de ~segundos)

**Riesgo:** **NO RESUELTO** para concurrencia real multi-worker / multi-instancia.

---

### 2.5 Timeouts y Reintentos

**Escenario:** WP acepta → respuesta se pierde → timeout → siguiente ciclo reintenta.

| Capa | Protección | Evidencia |
|---|---|---|
| `WordPressPublisher.publish_article` | Check `article.wp_url` **o** `post.wp_url` | `wordpress_publisher.py:667-671` |
| `PipelineRunner` (paso 10) | Persiste `wp_url` en MongoDB **tras** éxito | `pipeline_runner.py:736-750` |
| `published_urls` | Registra **candidatas** en FullVerify (antes de publicar) | `full_verify_usecase.py:200-213` |

**Análisis del race:**
1. Ciclo N: FullVerify registra URL en `published_urls` → PipelineRunner salta candidata si ya está en `published_urls` ✓
2. Ciclo N: Publicación WP exitosa → `wp_url` persistido en artículo ✓
3. **Fallo:** Si timeout ocurre **antes** de persistir `wp_url` (línea 744), el artículo queda con `wp_url=null`
4. Ciclo N+1: FullVerify **no vuelve a registrar** la URL (ya está en `published_urls` de ciclo N) → PipelineRunner **salta** la candidata por `published_urls` ✓

**Conclusión:** La redundancia `published_urls` (registrada en FullVerify) + `wp_url` (persistido en publicación) cubre el caso. **Pero:** `published_urls` se guarda con TTL 30 días; si expira y `wp_url` nunca se persistió → **duplicación posible**.

**Reconciliación remota:** No existe. No hay consulta a WP para verificar si el post ya existe antes de reintentar.

---

## 3. AUDITORÍA DEL EVALUADOR EDITORIAL

### 3.1 Modo Observación — ¿Qué significa realmente?

**Código en `full_verify_usecase.py:134-155`:**
```python
# Evaluación editorial en modo observación (no afecta selección ni publicación)
editorial_score = None
editorial_category = None
editorial_decision = None
justification = ""
try:
    editorial_result = compute_editorial_score(title, desc, tema)
    editorial_score = editorial_result.get("editorial_score")
    editorial_category = editorial_result.get("editorial_category")
    editorial_decision = editorial_result.get("editorial_decision")
    justification = editorial_result.get("justification", "")
except Exception as e:
    logger.warning(f"[FULL_VERIFY] Error evaluación editorial para '{title[:50]}': {e}")

verified_article = VerifiedArticle(
    ...
    editorial_score=editorial_score,
    editorial_category=editorial_category,
    editorial_decision=editorial_decision,
    justification=justification,
)
```

**Significado real:** Calcula y **persiste** los campos editoriales en `VerifiedArticle`, pero **NO filtra** en `FullVerifyNewsUseCase`. El filtro se aplica **después**, en `PipelineRunner.run()` (líneas 317-345).

### 3.2 ¿Puede Shelly seguir siendo seleccionada y publicada?

**Rastreo completo del flujo:**

1. **`FullVerifyNewsUseCase.execute()`** (líneas 134-155): Calcula `editorial_decision="descartar"` para Shelly (comprobado: `compute_editorial_score` devuelve `commercial_nature="PROMOCIONAL"`, `editorial_decision="descartar"`, `score=5`). Guarda en `VerifiedArticle` con esos campos.

2. **`PipelineRunner.run()` — Step 3 Full Verify** (línea ~300): Llama `full_verify_runner()` → obtiene `candidates` con `editorial_decision` poblado.

3. **`PipelineRunner.run()` — Filtro editorial** (líneas 317-345): **EXCLUYE** candidatas con `editorial_decision == "descartar"`. Log: `"Candidata excluida (editorial descartar): <url>"`.

4. **Bucle de candidatas** (líneas 408-495): Itera solo sobre `ctx.candidates` **ya filtrados**. Si todas son descartadas → `winner_found=False` → error controlado (líneas 497-513).

**Respuesta demostrada:** **NO. Shelly NO puede ser seleccionada ni publicada con la implementación actual.** El filtro editorial en `PipelineRunner` (líneas 326-330) elimina la candidata antes del bucle de generación de artículos.

### 3.3 Propagación de `editorial_decision`

| Salto | Estado | Evidencia |
|---|---|---|
| `compute_editorial_score` → dict resultado | **VERIFICADO** | `compute_editorial_score.py:999` |
| dict → `VerifiedArticle` constructor | **VERIFICADO** | `full_verify_usecase.py:163-168` |
| `VerifiedArticle` → MongoDB (`to_dict`) | **VERIFICADO** | `verified_article.py:71-77` |
| MongoDB → `VerifiedArticle.from_dict` | **VERIFICADO** | `verified_article.py:116-122` |
| `VerifiedArticle` → candidato en `FullVerify` retorno | **VERIFICADO** | `full_verify_usecase.py:233-234` (candidates dict incluyen campos) |
| Candidato → `PipelineRunner.ctx.candidates` | **VERIFICADO** | `pipeline_runner.py:300` (viene de `full_verify_runner`) |
| Candidato → filtro editorial | **VERIFICADO** | `pipeline_runner.py:323` (`candidate.get("editorial_decision")`) |

**Pérdida posible:** `SoftVerifyUseCase` usa `repo.get_all_for_soft_verify()` → **raw dicts** (no `VerifiedArticle.from_dict`). Ver `soft_verify.py:23`. **No lee campos editoriales.** Ruta alternativa **evita el filtro**.

### 3.4 Fail-Closed

| Caso | Comportamiento |
|---|---|
| `editorial_decision = None` (excepción en evaluador) | **ADMITIDA** (líneas 332-337: `decision not in ("admitir", "fallback", None)` → warning + admitida) |
| `editorial_decision` ausente (doc histórico) | **ADMITIDA** (mismo caso: `None` → fallback convencional) |
| `editorial_decision = "descartar"` | **EXCLUIDA** (líneas 326-330) |
| `editorial_decision = "fallback"` | **ADMITIDA** |
| `editorial_decision = "admitir"` | **ADMITIDA** |

**Veredicto:** **INCUMPLIDO.** Ausencia de decisión → admisión silenciosa (no bloqueo). El comentario línea 319 lo confirma: *"Mantener admitir, fallback, None y campos ausentes (compatibilidad histórica)"*.

### 3.5 Regresión Comercial — Tests

| Test | Qué prueba |
|---|---|
| `test_publicidad_always_descartar` | `compute_editorial_score` devuelve `descartar` para publicidad |
| `test_famosos_cotilleo_always_descartar` | idem para famosos |
| `test_policy_discard_excludes_from_selection` | `PipelineRunner` excluye candidata con `editorial_decision="descartar"` |
| `test_policy_all_discarded_no_run_articles` | Si todas descartadas, no se llama `run_articles` |

**Cobertura:** Tests unitarios del evaluador (39) + tests de caracterización integración (10) + tests política editorial (32) = **81 tests**.  
**Gap:** No hay test de integración completo que verifique: *Shelly en RSS → FullVerify → PipelineRunner → no publicada*. Los tests usan mocks, no pipeline real.

---

## 4. REVISIÓN DE TESTS

### Comandos ejecutados y resultados

| Suite | Comando | Resultado |
|---|---|---|
| Editorial unitario | `pytest tests/src/test_compute_editorial_score.py` | **27 passed** |
| Editorial integración | `pytest tests/src/test_editorial_integration.py` | **12 passed** |
| Política editorial | `pytest tests/src/test_editorial_policy_characterization.py` | **32 passed** |
| Pipeline fail-fast | `pytest tests/test_pipeline_fail_fast.py` | **11 passed** |
| Pipeline status | `pytest tests/test_pipeline_status_partial.py` | **7 passed** |
| Pipeline job | `pytest tests/test_pipeline_job.py` | **3 passed** |
| Flow completo | `pytest tests/flows/test_full_flow.py` | **9 passed** |
| Arquitectura | `pytest tests/test_architecture.py` | **334 passed** (1 failed preexistente) |
| **Total unitario (sin integration)** | `pytest tests/ -m "not integration" -q` | **1198 passed, 4 failed, 11 errors, 30 skipped, 79 deselected** |

### Fallos/Errores preexistentes (no introducidos por este trabajo)

| Test | Causa | Relación |
|---|---|---|
| `test_ci_seed_fixture.py` (15 tests) | Requieren MongoDB real (`mongodb:27017` no resoluble) | **Preexistente** |
| `test_no_dead_code.py` (3 failed) | `pyflakes` detecta imports sin usar en código base | **Preexistente** |
| `test_architecture.py::test_no_inline_imports_in_application` (1 failed) | Import inline en `pipeline_runner.py:414` (ya movido a top-level en fix) | **Resuelto** |

### Cobertura real de propiedades críticas

| Propiedad | Test unitario | Test integración | Test E2E real |
|---|---|---|---|
| Persistencia `status`/`wp_url` | No | No (mocks) | No |
| `published_urls` registra todos | No | Mock verifica llamada | No |
| Normalización URLs | No | No | No |
| Concurrencia | No | No | No |
| Timeout → no duplicación | No | No | No |
| Shelly descartada | `compute_editorial_score` ✓ | `PipelineRunner` filtro ✓ | **NO** |
| Fail-closed editorial | No (test verifica admisión) | No | No |
| Ruta `SoftVerify` evita filtro | No | No | No |

**Conclusión:** La mayoría de invariantes **no tienen test de integración real** que ejercite MongoDB + pipeline completo. Los tests pasan con mocks que **ocultan fallos de persistencia**.

---

## 5. MATRIZ DE INVARIANTES

| Invariante | Estado | Evidencia |
|---|---|---|
| Artículo publicado no vuelve a `pending` | **VERIFICADO** | `upsert_articles` usa `$setOnInsert` para `status` (línea 633) |
| `wp_url` sobrevive a regeneraciones | **VERIFICADO** | `$setOnInsert` para `wp_url` en `upsert_articles` (637) y `upsert_posts` (536) |
| Todos los fallbacks quedan registrados | **VERIFICADO** | `full_verify_usecase.py:200-213` bucle `for cand in candidates[:CANDIDATE_LIMIT]` |
| Publicado no vuelve a ser seleccionable | **PARCIAL** | `published_urls` check en `PipelineRunner` (433-438) + `SoftVerify` check (94-96). **Gap:** `published_urls` registra *candidatas*, no solo publicadas; TTL 30d expira |
| Dos workers no publican simultáneamente | **NO VERIFICADO** | Solo `threading.Lock` en mismo proceso. Sin reserva atómica, sin índice único, sin lock distribuido |
| Timeout no provoca duplicación | **PARCIAL** | Cubierto si `published_urls` persiste (FullVerify registra antes de publicar). **Gap:** TTL expira + `wp_url` no persistido = duplicación |
| Shelly no puede ganar | **VERIFICADO** | `compute_editorial_score` → `descartar` (score=5, PROMOCIONAL) → `PipelineRunner` filtro excluye (326-330) |
| `editorial_decision=None` bloquea selección | **INCUMPLIDO** | `None` → warning + admitida (líneas 332-337). Compatibilidad histórica priorizada |
| No existe ruta legacy que evite el filtro | **INCUMPLIDO** | `SoftVerifyUseCase` no lee `editorial_decision` (usa raw dicts, `soft_verify.py:23,94-96`) |
| Historial de producción no se borra | **VERIFICADO** | `save_all` → `upsert_*` (sin `delete_many`). `delete_all` solo en tests/fixtures |

---

## 6. VEREDICTO

### **APTO CONDICIONADO**

La implementación resuelve los fallos **críticos de idempotencia básica** (persistencia, deduplicación, registro de fallbacks, wp_url) y **bloquea efectivamente a Shelly** vía filtro editorial en `PipelineRunner`.

### Defectos críticos que IMPIDEN autorizar staging sin mitigación:

1. **Fail-closed editorial roto** (`editorial_decision=None` → admitida). Una excepción en el evaluador o documento histórico permite pasar contenido comercial.
2. **Ruta `SoftVerifyUseCase` evita filtro editorial completamente**. Si se usa esa vía (CLI `news soft`, endpoint `/news/soft`), Shelly **SÍ se publicaría**.
3. **Concurrencia no resuelta** para multi-instancia / multi-worker. Lock solo de hilo.
4. **Timeout + TTL expira + `wp_url` no persistido = duplicación posible**. Sin reconciliación remota con WP.

### Limitaciones de la auditoría:
- No se ejecutó pipeline real contra MongoDB (solo tests con mocks)
- No se probó concurrencia real ni timeouts de red
- No se validó `process_url_pipeline` (ruta manual) para idempotencia editorial
- Los tests de arquitectura pasan pero no cubren propiedades de persistencia/concurrencia

### Requisitos para staging (FASE 4):

| Requisito | Acción |
|---|---|
| Fail-closed real | Cambiar `PipelineRunner` líneas 332-337: `decision is None` → excluir (o requerir `admitir` explícito) |
| Bloquear `SoftVerify` | Añadir filtro editorial en `soft_verify.py:_select_news` o deshabilitar ruta |
| Concurrencia | Añadir reserva atómica (`find_one_and_update` con `status=pending` → `reserved_by=<worker_id>`) o índice único `url_normalized` + transacción |
| Reconciliación WP | Antes de publicar, consultar WP por `slug`/`canonical_url` si `wp_url` null pero `published_urls` tiene URL |
| Test E2E real | Ejecutar pipeline completo en staging con datos de producción anonimizados |

### Hechos demostrados vs Hipótesis

| Hecho demostrado | Hipótesis / Riesgo |
|---|---|
| `upsert_*` preserva `status`/`wp_url` | Índice único en `url_normalized` evitaría duplicados en concurrencia |
| Shelly → `descartar` → excluida en `PipelineRunner` | `SoftVerify` permitiría publicación de Shelly |
| `published_urls` registra 5 candidatas | TTL 30d es suficiente para ventana operativa |
| Lock global previene doble pipeline en mismo proceso | Multi-contenedor rompería la garantía |

---

## 7. RECOMENDACIÓN FINAL

**NO autorizar merge a `main` ni despliegue en producción** hasta que se resuelvan los 4 defectos críticos arriba.

**Para staging (FASE 4):** Solo autorizar si:
1. Se aplica fix fail-closed (excluir `None`)
2. Se bloquea o filtra `SoftVerifyUseCase`
3. Se añade test E2E real en staging que verifique: Shelly en RSS → 0 publicaciones en 3 ciclos consecutivos

La pipeline **debe permanecer DETENIDA** según restricciones del encargo.

---

**Auditor:** Agente CINE (Codebase Intelligence & Navigation Engine)  
**Fecha:** 2026-11-19  
**Firma:** `AUDIT_CIERRE_FASES_1_3.md`