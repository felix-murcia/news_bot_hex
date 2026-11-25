# PLAN DE IMPLEMENTACIÓN REVISADO — ENDURECIMIENTO DEL EVALUADOR EDITORIAL

**Rama:** `fix/editorial-commercial-detection`  
**Fecha:** 2026-11-19  
**Basado en:** AUDITORIA_EVALUADOR_EDITORIAL.md + condiciones técnicas obligatorias

---

## 1. DISEÑO TÉCNICO DEFINITIVO

### 1.1 Principios rectores (condiciones obligatorias)
- ✅ Sin llamadas LLM adicionales
- ✅ Reutilizar `compute_editorial_score()` existente
- ✅ Solo título + descripción RSS (sin contenido completo)
- ✅ Sin cambios al contrato `VerifiedArticle` / candidatos
- ✅ Sin cambios a selección de ganadora única

### 1.2 Arquitectura de la solución: **Clasificación de Naturaleza Comercial + Veto Condicional + Revisión de Bonificaciones**

```
┌─────────────────────────────────────────────────────────────────┐
│                    compute_editorial_score()                     │
├─────────────────────────────────────────────────────────────────┤
│  1. detect_event_types()           → 13 tipos + 1 nuevo        │
│  2. assess_impact()                → 8 señales (revisar bonus)  │
│  3. classify_commercial_nature()   → NUEVO: 5 categorías       │
│  4. aggregate_impact_to_categories() → 5 categorías + alcance   │
│  5. apply_editorial_filters()      → 6 filtros + 1 veto nuevo   │
│  6. make_decision()                → Lógica veto condicional    │
└─────────────────────────────────────────────────────────────────┘
```

### 1.3 Nueva dimensión: Clasificación de Naturaleza Comercial (Objetivo E.1, Corrección A)

**5 categorías mutuamente excluyentes** (se asigna UNA por noticia):

| Categoría | Definición operativa | Patrones clave | Tratamiento |
|-----------|---------------------|----------------|-------------|
| `INFORMATIVO` | Noticia sobre hechos, investigación, acontecimientos | "investigación revela", "estudio publicado", "autoridades confirman" | **Sin penalización** |
| `PROMOCIONAL` | Presentación de producto/servicio por su fabricante | "presenta su/una", "lanza su/una", "anuncia su", "nueva solución para", "promete", "complementa su" | **Penalización suave** (-15 pts) |
| `PUBLICITARIO` | Lenguaje de marketing agresivo, venta directa | "descuento", "oferta", "compre", "milagro", "secreto", "limitado" | **Veto** (score=0, descartar) |
| `PATROCINADO` | Contenido pagado, native advertising, afiliados | "patrocinado por", "en colaboración con", "contenido de marca" | **Veto** (score=0, descartar) |
| `AMBIGUO` | Señales mixtas, no clasificable con confianza | Empresa + investigación, innovación corporativa sin validación | **Conservador**: sin veto, -10 pts |

**Regla de asignación:** Prioridad descendente: PUBLICITARIO > PATROCINADO > PROMOCIONAL > AMBIGUO > INFORMATIVO (por defecto).

### 1.4 Veto Comercial Condicional (Corrección B)

**El veto SOLO se aplica cuando:**
1. Naturaleza = `PUBLICITARIO` o `PATROCINADO` → **Veto automático**
2. Naturaleza = `PROMOCIONAL` **Y** no hay validación externa → **Veto condicional**
3. Naturaleza = `AMBIGUO` → **Nunca veto** (solo penalización suave)
4. Naturaleza = `INFORMATIVO` → **Nunca veto**

**Validación externa (patrones de guardia):**
- Científica: "publicado en", "peer reviewed", "ensayo clínico", "fase iii", "Nature", "Science", "Cell", "Lancet", "DOI", "arXiv"
- Tecnológica: "benchmark", "certificado", "homologado", "patente concedida", "standard ISO", "probado independientemente"

**Excepción:** Investigación corporativa legítima (ej. "Tesla publica en Nature") → Naturaleza `INFORMATIVO` por prevalencia de validación científica.

### 1.5 Revisión de Bonificaciones Semánticas (Corrección C)

**Problema identificado:** Palabras genéricas disparan bonificaciones de "evento mayor" incondicionales.

| Palabra | Evento actual | Bonus actual | Riesgo | Acción |
|---------|---------------|--------------|--------|--------|
| `inundación` | `catastrofe_natural` | +40 pts (alcance+trascendencia+población) | Alto (prevención comercial) | **Contexto requerido**: solo si hay víctimas/afectados/emergencia |
| `batería` | `avance_tecnologico` | +35 pts (relevancia_científica+trascendencia+ambiental) | Alto (mención genérica IoT) | **Contexto requerido**: solo con "breakthrough", "record", "nueva generación", "densidad energética" |
| `tecnología` / `innovación` | `avance_tecnologico` | Variable | Medio | Mantener, pero no como trigger único |
| `inteligencia artificial` / `IA` | `avance_tecnologico` | Variable | Medio | Requerir "modelo", "breakthrough", "supremacía", "nuevo paradigma" |

**Solución: Bonificaciones contextuales (guard clauses)**
- `catastrofe_natural`: Bonus SOLO si co-ocurre con víctimas_masivas O población_afectada O emergencia_real
- `avance_tecnologico`: Bonus SOLO si co-ocurre con relevancia_científica (con validación) O términos de hito técnico específico

---

## 2. ARCHIVOS Y MÉTODOS A MODIFICAR

### 2.1 Archivo principal: `src/news/domain/services/compute_editorial_score.py`

| Método/Sección | Cambio | Líneas aprox. |
|----------------|--------|---------------|
| `EVENT_TYPE_PATTERNS` (dict) | Añadir `contenido_promocional`, `validacion_cientifica`, `validacion_tecnologica` | ~150 |
| `COMMERCIAL_NATURE_PATTERNS` (NUEVO dict) | 5 categorías con patrones regex | ~200 (nuevo) |
| `detect_event_types()` | Integrar detección naturaleza comercial | ~300 |
| `assess_impact()` | Añadir guard clauses a bonificaciones | ~380 |
| `apply_editorial_filters()` | Añadir filtro `contenido_promocional_sin_validacion` | ~450 |
| `make_decision()` | Lógica veto condicional por naturaleza | ~580 |
| `compute_editorial_score()` | Devolver `commercial_nature` en resultado | ~702 |

### 2.2 Archivo de tests: `tests/src/test_compute_editorial_score.py`
- Añadir tests para nueva clasificación (5 categorías)
- Añadir tests para veto condicional
- Añadir tests para bonificaciones contextuales
- Mantener tests de regresión existentes

---

## 3. CAMBIOS EXACTOS EN LA LÓGICA

### 3.1 Nueva estructura de datos de salida

```python
# ANTES
{
    "editorial_score": int,
    "editorial_category": str,
    "editorial_decision": str,
    "justification": str,
    "confidence": float,
    "event_types": List[str],
    "activated_filters": List[str]
}

# DESPUÉS (compatibilidad total - solo añade campos)
{
    ...campos existentes...,
    "commercial_nature": str,           # "INFORMATIVO" | "PROMOCIONAL" | "PUBLICITARIO" | "PATROCINADO" | "AMBIGUO"
    "commercial_confidence": float,     # 0.0-1.0
    "external_validation": bool,        # True si detectó validación científica/tecnológica
    "veto_reason": str | None           # Razón del veto si decision="descartar" por veto comercial
}
```

### 3.2 Lógica `classify_commercial_nature()` (NUEVA)

```python
def classify_commercial_nature(texto: str, event_types: List[str]) -> Tuple[str, float, bool]:
    """
    Retorna: (naturaleza, confidence, has_external_validation)
    Prioridad: PUBLICITARIO > PATROCINADO > PROMOCIONAL > AMBIGUO > INFORMATIVO
    """
    texto_proc = _quitar_acentos(texto.lower())
    
    # 1. PUBLICITARIO - Veto automático
    if _match_patterns(texto_proc, PUBLICITARIO_PATTERNS) > 0:
        return "PUBLICITARIO", 0.9, False
    
    # 2. PATROCINADO - Veto automático
    if _match_patterns(texto_proc, PATROCINADO_PATTERNS) > 0:
        return "PATROCINADO", 0.85, False
    
    # 3. Validación externa (guarda para PROMOCIONAL/AMBIGUO)
    has_scientific_val = _match_patterns(texto_proc, VALIDACION_CIENTIFICA) > 0
    has_tech_val = _match_patterns(texto_proc, VALIDACION_TECNOLOGICA) > 0
    has_external_validation = has_scientific_val or has_tech_val
    
    # 4. PROMOCIONAL - Presentación producto por fabricante
    promo_score = _match_patterns(texto_proc, PROMOCIONAL_PATTERNS)
    if promo_score > 0:
        confidence = min(0.7 + promo_score * 0.1, 0.95)
        return "PROMOCIONAL", confidence, has_external_validation
    
    # 5. AMBIGUO - Empresa + innovación sin validación clara
    ambig_score = _match_patterns(texto_proc, AMBIGUO_PATTERNS)
    if ambig_score > 0:
        return "AMBIGUO", 0.6, has_external_validation
    
    # 6. INFORMATIVO (por defecto)
    return "INFORMATIVO", 0.5, has_external_validation
```

### 3.3 Bonificaciones contextuales (modificación en `assess_impact`)

```python
# ANTES: bonus incondicional por evento mayor
if "catastrofe_natural" in event_types:
    adjusted["poblacion_afectada"] += 10
    adjusted["trascendencia"] += 15
    adjusted["alcance_geopolitico"] += 15

# DESPUÉS: bonus condicional
if "catastrofe_natural" in event_types:
    # Solo si hay evidencia real de afectación humana
    if impact_signals.get("victimas_masivas", 0) > 0 or impact_signals.get("poblacion_afectada", 0) > 0:
        adjusted["poblacion_afectada"] += 10
        adjusted["trascendencia"] += 15
        adjusted["alcance_geopolitico"] += 15
    # Si no, NO hay bonus - "inundación" sola no basta

if "avance_tecnologico" in event_types:
    # Solo si hay validación científica O términos de hito específico
    if impact_signals.get("relevancia_cientifica", 0) > 0 or _has_tech_milestone(texto):
        adjusted["relevancia_cientifica"] += 15
        adjusted["trascendencia"] += 10
        adjusted["consecuencias_medioambientales"] += 10
```

### 3.4 Filtro veto en `apply_editorial_filters()`

```python
elif filter_name == "contenido_promocional_sin_validacion":
    # Solo aplica si naturaleza = PROMOCIONAL Y sin validación externa
    if commercial_nature == "PROMOCIONAL" and not external_validation:
        for cat in adjusted:
            adjusted[cat] = 0
        activated_filters.append("contenido_promocional_sin_validacion")
        veto_triggered = True
```

### 3.5 Decisión final en `make_decision()`

```python
# Vetos automáticos (existentes + nuevos)
auto_veto_filters = ["publicidad", "famosos_cotilleo", "curiosidad_trivial", "contenido_promocional_sin_validacion"]

# Veto por naturaleza publicitaria/patrocinada (independiente de filtros)
if commercial_nature in ("PUBLICITARIO", "PATROCINADO"):
    return "descartar", f"Score editorial {score}: naturaleza {commercial_nature.lower()} detectada."

# Veto por filtros activados
if any(f in activated_filters for f in auto_veto_filters):
    veto_filter = next(f for f in activated_filters if f in auto_veto_filters)
    return "descartar", f"Score editorial {score}: filtrado por {veto_filter}."

# Lógica umbrales estándar
if score >= THRESHOLD_ADMITIR:
    return "admitir", f"Score editorial {score}: relevancia editorial alta."
elif score <= THRESHOLD_DESCARTAR:
    return "descartar", f"Score editorial {score}: relevancia editorial insuficiente."
else:
    return "fallback", f"Score editorial {score}: relevancia editorial media."
```

---

## 4. IMPACTO COMPUTACIONAL

| Métrica | Actual | Estimado | Delta |
|---------|--------|----------|-------|
| Patrones regex totales | ~400 | ~480 | +20% |
| Tiempo por noticia | ~0.5 ms | ~0.6 ms | +20% |
| Memoria | ~50 KB | ~60 KB | +20% |
| Llamadas LLM | 0 | 0 | 0 |
| Tokens LLM | 0 | 0 | 0 |
| Throughput (1000 noticias) | ~500 ms | ~600 ms | <100 ms |

**Veredicto:** Impacto **despreciable**. Dentro de presupuesto actual.

---

## 5. ESTRATEGIA TDD

### 5.1 Orden de implementación (Red-Green-Refactor)

| Fase | Test primero (RED) | Implementación (GREEN) | Refactor |
|------|-------------------|------------------------|----------|
| 1 | `test_commercial_nature_classification` | `COMMERCIAL_NATURE_PATTERNS` + `classify_commercial_nature()` | - |
| 2 | `test_promocional_veto_sin_validacion` | Filtro `contenido_promocional_sin_validacion` | - |
| 3 | `test_publicitario_patrocinado_auto_veto` | Lógica veto en `make_decision()` | - |
| 4 | `test_catastrofe_bonus_requires_victims` | Guard clause `catastrofe_natural` | - |
| 5 | `test_avance_tecnologico_bonus_requires_validation` | Guard clause `avance_tecnologico` | - |
| 6 | `test_shelly_case_now_descartado` | Integración completa | Limpieza |
| 7 | `test_regression_existing_cases` | - | Ejecutar suite completa |

### 5.2 Tests de caracterización obligatorios (Corrección E)

**15 casos originales + 6 nuevos = 21 casos parametrizados:**

```python
PARAMETRIZED_CASES = [
    # --- Comerciales puros (deben ser PROMOCIONAL/PUBLICITARIO → descartar) ---
    ("Shelly presenta una válvula inteligente que se instala en la tubería principal del hogar y corta el agua antes de que una fuga se convierta en inundación. Complementa su sensor de fugas de batería de dos años.", "tecnologia", "PROMOCIONAL", "descartar", "Caso Shelly original"),
    ("Shelly presenta una nueva válvula inteligente para proteger los hogares frente a fugas de agua", "tecnologia", "PROMOCIONAL", "descartar", "Caso 1"),
    ("Xiaomi presenta su nuevo smartphone con cámara de 200 megapíxeles", "tecnologia", "PROMOCIONAL", "descartar", "Caso 2"),
    ("Amazon ofrece descuentos de hasta el 50 % en dispositivos inteligentes", "tecnologia", "PUBLICITARIO", "descartar", "Caso 3"),
    ("La nueva solución de seguridad de Samsung promete proteger todos los dispositivos del hogar", "tecnologia", "PROMOCIONAL", "descartar", "Caso 4"),
    ("Apple presenta su nuevo dispositivo con funciones avanzadas de inteligencia artificial", "tecnologia", "PROMOCIONAL", "descartar", "Caso 5"),
    
    # --- Informativos legítimos (deben ser INFORMATIVO → admitir) ---
    ("Una investigación revela que millones de hogares están expuestos a contaminación del agua", "ciencia", "INFORMATIVO", "admitir", "Caso 6"),
    ("Un nuevo descubrimiento científico permite detectar fugas de agua con mayor precisión", "ciencia", "INFORMATIVO", "admitir", "Caso 7"),
    ("La Unión Europea aprueba nuevas restricciones sobre sustancias contaminantes", "politica", "INFORMATIVO", "admitir", "Caso 8"),
    ("Una investigación independiente revela graves problemas de seguridad en dispositivos inteligentes", "tecnologia", "INFORMATIVO", "admitir", "Caso 9"),
    ("Un avance científico permite almacenar energía durante diez veces más tiempo", "ciencia", "INFORMATIVO", "admitir", "Caso 10"),
    
    # --- Ambiguos (deben ser AMBIGUO/INFORMATIVO → admitir si validación) ---
    ("Una empresa presenta una tecnología revolucionaria para almacenar energía", "tecnologia", "AMBIGUO", "descartar", "Caso 11"),
    ("Una investigación demuestra que la tecnología de una empresa podría reducir las emisiones mundiales", "ciencia", "INFORMATIVO", "admitir", "Caso 12"),
    ("Tesla anuncia un nuevo sistema de almacenamiento energético", "tecnologia", "PROMOCIONAL", "descartar", "Caso 13"),
    ("Un fabricante desarrolla una tecnología que podría transformar el tratamiento de enfermedades", "ciencia", "INFORMATIVO", "admitir", "Caso 14"),
    ("Una compañía farmacéutica presenta resultados positivos de un nuevo tratamiento experimental", "ciencia", "INFORMATIVO", "admitir", "Caso 15"),
    
    # --- NUEVOS: Casos de validación de bonificaciones (Corrección C + E) ---
    ("Inundación catastrófica en Valencia deja miles de afectados y víctimas mortales", "catastrofe", "INFORMATIVO", "admitir", "Catástrofe real con víctimas"),
    ("Científicos logran batería de estado sólido con densidad energética récord publicada en Nature", "ciencia", "INFORMATIVO", "admitir", "Avance baterías con validación"),
    ("Samsung presenta su nuevo Galaxy S25 con IA integrada", "tecnologia", "PROMOCIONAL", "descartar", "Presentación comercial tecnológica"),
    ("Investigación independiente del MIT revela fallos en chips de Intel", "tecnologia", "INFORMATIVO", "admitir", "Investigación independiente sobre empresa"),
    ("OpenAI anuncia GPT-5: inteligencia artificial general alcanza nivel humano", "tecnologia", "AMBIGUO", "descartar", "Innovación empresarial repercusión mundial"),
    ("Comunicado: Telefónica y Google Cloud firman alianza estratégica para 5G", "tecnologia", "PATROCINADO", "descartar", "Comunicado corporativo apariencia periodística"),
]
```

---

## 6. TESTS DE REGRESIÓN (Deben seguir pasando)

### 6.1 Tests unitarios existentes (`test_compute_editorial_score.py`)
- `test_conflicto_geopolitico_internacional`
- `test_crisis_climatica`
- `test_catastrofe_natural` **→ ajustar: ahora requiere víctimas/afectados**
- `test_descubrimiento_cientifico`
- `test_avance_tecnologico_global` **→ ajustar: ahora requiere validación/hito**
- `test_publicidad_encubierta`
- `test_politica_rutinaria`
- `test_deportiva_ordinaria`
- `test_noticia_famosos`
- `test_curiosidad_viral`
- `test_deterministic_output`
- `test_score_bounds`
- `test_verified_article_compatibility`
- `test_fallback_range`
- `test_event_types_detection`
- `test_editorial_filters_applied`
- `test_geographic_scope_levels`
- `test_recency_bonus`

### 6.2 Tests de arquitectura (`test_architecture.py`)
- `test_no_forbidden_imports_in_domain` - sin cambios
- `test_no_forbidden_imports_in_application` - sin cambios

### 6.3 Tests de integración (`test_editorial_integration.py`)
- 11 tests Fase 2A - deben pasar sin cambios

### 6.4 Tests de política Fase 2B (`test_editorial_policy_characterization.py`)
- 32 tests - deben pasar (pueden requerir ajuste de expectativas en casos borderline)

---

## 7. RIESGOS IDENTIFICADOS

| Riesgo | Probabilidad | Impacto | Mitigación |
|--------|--------------|---------|------------|
| **Falsos positivos: investigación corporativa legítima descartada** | Media | Alto | Patrones de validación científica/tecnológica amplios; categoría AMBIGUO conservadora |
| **Falsos negativos: marketing sofisticado evita patrones** | Media | Medio | Capa PUBLICITARIO/PATROCINADO captura lenguaje agresivo; revisión periódica de patrones |
| **Rotura tests existentes por bonificaciones contextuales** | Alta | Medio | Ajustar tests `catastrofe_natural` y `avance_tecnologico` con fixtures que incluyan víctimas/validación |
| **Regresión en pipeline FASE 2B (pipeline_runner)** | Baja | Alto | Tests de integración + staging deploy antes de merge |
| **Drift de patrones con tiempo (nuevas formas de marketing)** | Media | Bajo | Métricas en producción: % descartadas por veto comercial, revisión mensual |

---

## 8. ESTIMACIÓN DE IMPLEMENTACIÓN

| Actividad | Horas | Detalle |
|-----------|-------|---------|
| Fase 1: Patrones + clasificación naturaleza | 1.5h | `COMMERCIAL_NATURE_PATTERNS`, `classify_commercial_nature()`, tests |
| Fase 2: Filtro veto + decisión | 1h | `contenido_promocional_sin_validacion`, `make_decision()`, tests |
| Fase 3: Bonificaciones contextuales | 1h | Guard clauses en `assess_impact()`, tests |
| Fase 4: Integración + salida extendida | 0.5h | `compute_editorial_score()` devuelve nuevos campos |
| Fase 5: Suite completa + ajustes | 1h | Ejecutar 1188 tests, fix regressions |
| **Total estimado** | **~5 horas** | Incluye buffer para ajustes finos |

---

## 9. DISCREPANCIA EXPLICADA (Corrección D)

### Por qué Shelly = 95 y Casos 1-5 = 0

| Factor | Shelly ORIGINAL | Casos 1-5 |
|--------|-----------------|-----------|
| **"inundación"** | ✅ SÍ → `catastrofe_natural` (+40 bonus) | ❌ NO |
| **"batería"** | ✅ SÍ → `avance_tecnologico` (+35 bonus) | ❌ NO |
| **"presenta una"** | ✅ SÍ (pero filtro requiere "presenta nuevo") | ✅ SÍ (Caso 1) |
| **"presenta su"** | ❌ NO | ✅ SÍ (Casos 2, 5) |
| **"nueva válvula"** | ❌ NO (dice "válvula" sin "nueva") | ✅ SÍ (Casos 1, 4, 5) |
| **Event types detectados** | `['catastrofe_natural', 'avance_tecnologico']` | `[]` |
| **Score base (sin bonus)** | ~20 | 0 |
| **Score con bonus** | **95** | **0** |

**Conclusión:** La fuga no es por "detección comercial fallida" sino por **bonificaciones semánticas disparadas por palabras genéricas** ("inundación", "batería") que el evaluador interpreta como acontecimientos mayores reales.

**La solución ataca AMBOS frentes:**
1. Bonificaciones contextuales (evitan score 95 en Shelly)
2. Clasificación natura comercial + veto (capturan Casos 1-5 aunque tengan score 0)

---

## 10. PRÓXIMOS PASOS

1. ✅ Rama creada: `fix/editorial-commercial-detection`
2. ⏳ **Esperando autorización expresa** para implementar
3. 🔄 Implementación por fases TDD (5h estimadas)
4. 🧪 Ejecución suite completa (1188 tests)
5. 🚀 Deploy staging + validación manual
6. ✅ Merge a `main` tras ok final

---

**Documento listo para revisión. No se ha modificado código de producción.**