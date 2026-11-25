from __future__ import annotations

import re
from typing import Optional, Dict, Any, Tuple, List

# ============================================================================
# CONFIGURATION
# ============================================================================

WEIGHTS: dict[str, int] = {
    "impacto_humano": 30,
    "geopolítica": 25,
    "importancia": 25,
    "científico/ambiental": 30,
    "alcance": 10,
    "actualidad": 5,
}

# Decision thresholds
THRESHOLD_ADMITIR = 50
THRESHOLD_DESCARTAR = 30

# ============================================================================
# UTILITIES
# ============================================================================

def _quitar_acentos(texto: str) -> str:
    """Quita los acentos de un texto para permitir coincidencias con patrones ASCII."""
    return "".join(c for c in __import__("unicodedata").normalize("NFD", texto) if c not in "\u0300\u0301\u0302\u0303\u00A8")


def _match_patterns(texto: str, patrones: list[str]) -> int:
    """Cuenta cuántos patrones coinciden con el texto procesado."""
    if not texto:
        return 0
    texto_procesado = _quitar_acentos(texto.lower())
    return sum(1 for pat in patrones if re.search(pat, texto_procesado))


def _score_from_matches(match_count: int, max_points: int) -> int:
    """Convierte número de matches en puntos, con tope."""
    return min(match_count * 10, max_points)


def _has_tech_milestone(texto: str) -> bool:
    """Verifica si hay términos de hito técnico específico (no genéricos)."""
    milestone_patterns = [
        r"\brecord\b", r"\brécord\b", r"\bnueva generacion\b", r"\bnueva generacion\b",
        r"\bdensidad energetica\b", r"\bdensidad de energia\b", r"\beficiencia record\b",
        r"\bsupremacia\b", r"\bbreakthrough\b", r"\bhito\b", r"\bmilestone\b",
        r"\bprimera vez\b", r"\bprimer\b", r"\bunprecedented\b", r"\binedito\b",
    ]
    return _match_patterns(texto, milestone_patterns) > 0


def _has_real_catastrophe_context(texto: str) -> bool:
    """Verifica si hay evidencia real de catástrofe (víctimas, afectados, emergencia)."""
    real_catastrophe_patterns = [
        # English
        r"\bdead\b", r"\bkilled\b", r"\bfatalities\b", r"\bcasualties\b", r"\bvictims\b",
        r"\bdisplaced\b", r"\bevacuated\b", r"\bhomeless\b", r"\bhumanitarian\b", r"\bemergency\b",
        r"\bhundreds\b", r"\bthousands\b", r"\bmillions\b",
        r"\bdead\b", r"\bkilled\b",
        # Spanish
        r"\bmuertos\b", r"\bfallecidos\b", r"\bvictimas\b", r"\bheridos\b",
        r"\bafectados\b", r"\bdesplazados\b", r"\bevacuados\b", r"\brefugiados\b",
        r"\bsin hogar\b", r"\bayuda humanitaria\b", r"\bemergencia\b",
        r"\bcientos\b", r"\bmiles\b", r"\bmillones\b",
    ]
    return _match_patterns(texto, real_catastrophe_patterns) > 0


# ============================================================================
# A. EVENT DETECTION — Identificar tipo de acontecimiento
# ============================================================================

EVENT_TYPE_PATTERNS: dict[str, list[str]] = {
    "conflicto_internacional": [
        # English
        r"\bwar\b", r"\bconflict\b", r"\binvasion\b", r"\boffensive\b", r"\battack\b",
        r"\bmissile\b", r"\bstrike\b", r"\bbombard\b", r"\bceasefire\b", r"\btruce\b",
        r"\bnato\b", r"\bun security council\b", r"\bunsc\b", r"\bpeacekeeping\b",
        r"\bterritorial dispute\b", r"\bborder clash\b", r"\bmilitary operation\b",
        # Spanish
        r"\bguerra\b", r"\bconflicto\b", r"\binvasion\b", r"\bofensiva\b", r"\bataque\b",
        r"\bmisil\b", r"\bbombardeo\b", r"\b alto el fuego\b", r"\btregua\b",
        r"\botan\b", r"\bconsejo de seguridad\b", r"\bmision de paz\b",
        r"\bdisputa territorial\b", r"\bchoque fronterizo\b", r"\boperacion militar\b",
    ],
    "crisis_institucional": [
        # English
        r"\bno confidence\b", r"\bimpeachment\b", r"\bresignation\b", r"\bconstitutional crisis\b",
        r"\bparliament dissolved\b", r"\bsnap election\b", r"\bgovernment falls\b",
        r"\bpolitical crisis\b", r"\binstitutional crisis\b", r"\bpower vacuum\b",
        # Spanish
        r"\bmocion de censura\b", r"\bjuicio politico\b", r"\bdimision\b", r"\bcrisis constitucional\b",
        r"\bparlamento disuelto\b", r"\belecciones anticipadas\b", r"\bgobierno cae\b",
        r"\bcrisis politica\b", r"\bcrisis institucional\b", r"\bvacio de poder\b",
    ],
    "reforma_legislativa": [
        # English
        r"\bbill passed\b", r"\blegislation\b", r"\breform\b", r"\bamendment\b",
        r"\bparliament approves\b", r"\bcongress passes\b", r"\blaw enacted\b",
        r"\bparliament approves\b", r"\bcongress approves\b", r"\blegislature approves\b",
        r"\bapproves bill\b", r"\bapproves law\b", r"\bapproves reform\b",
        r"\badopts\b", r"\badopt\b",
        r"\blegislative\b", r"\bstatute\b", r"\bact\b",
        # Spanish
        r"\bley aprobada\b", r"\blegislacion\b", r"\breforma\b", r"\benmienda\b",
        r"\bparlamento aprueba\b", r"\bcongreso aprueba\b", r"\bley promulgada\b",
        r"\bparlamento aprueba\b", r"\bcongreso aprueba\b", r"\blegislatura aprueba\b",
        r"\baprueba ley\b", r"\baprueba reforma\b",
        r"\baprueba\b", r"\baprueban\b",
        r"\blegislativa\b", r"\bestatuto\b",
    ],
    "decision_politica": [
        # English
        r"\bexecutive order\b", r"\bdecree\b", r"\bpolicy change\b", r"\bnew policy\b",
        r"\bgovernment announces\b", r"\badministration\b", r"\bcabinet\b", r"\bministerial\b",
        # Spanish
        r"\bdecreto\b", r"\borden ejecutiva\b", r"\bcambio de politica\b", r"\bnueva politica\b",
        r"\bgobierno anuncia\b", r"\badministracion\b", r"\bgabinete\b", r"\bministerial\b",
    ],
    "catastrofe_natural": [
        # English
        r"\bearthquake\b", r"\btsunami\b", r"\bhurricane\b", r"\bcyclone\b", r"\btyphoon\b",
        r"\bflood\b", r"\bwildfire\b", r"\bforest fire\b", r"\blandslide\b", r"\bvolcanic eruption\b",
        r"\bmagnitude\b", r"\brichter\b", r"\bepicenter\b", r"\baftershock\b",
        # Spanish
        r"\bterremoto\b", r"\bmaremoto\b", r"\bhuracan\b", r"\bciclon\b", r"\btifon\b",
        r"\binundacion\b", r"\bincendio forestal\b", r"\bdeslizamiento\b", r"\berupcion volcanica\b",
        r"\bmagnitud\b", r"\brichter\b", r"\bepicentro\b", r"\breplica\b",
    ],
    "crisis_humanitaria": [
        # English
        r"\bhumanitarian crisis\b", r"\bfamine\b", r"\bstarvation\b", r"\bmalnutrition\b",
        r"\brefugee crisis\b", r"\bdisplaced\b", r"\basylum seeker\b", r"\bhumanitarian aid\b",
        r"\bunhcr\b", r"\bred cross\b", r"\bdoctors without borders\b", r"\bmsf\b",
        # Spanish
        r"\bcrisis humanitaria\b", r"\bhambruna\b", r"\bdesnutricion\b",
        r"\bcrisis de refugiados\b", r"\bdesplazados\b", r"\bsolicitantes de asilo\b", r"\bayuda humanitaria\b",
        r"\bacnur\b", r"\bcruz roja\b", r"\bmedicos sin fronteras\b",
    ],
    "crisis_medioambiental": [
        # English
        r"\bclimate emergency\b", r"\bclimate crisis\b", r"\bglobal warming\b", r"\bcarbon emissions\b",
        r"\bice melt\b", r"\bsea level rise\b", r"\bextreme weather\b", r"\bheatwave\b",
        r"\bdrought\b", r"\bwildfire\b", r"\bbiodiversity loss\b", r"\bextinction\b",
        r"\bipcc\b", r"\bcop\d+\b", r"\bparis agreement\b",
        # Spanish
        r"\bemergencia climatica\b", r"\bcrisis climatica\b", r"\bcalentamiento global\b", r"\bemisiones de carbono\b",
        r"\bderretimiento\b", r"\bnivel del mar\b", r"\bclima extremo\b", r"\bola de calor\b",
        r"\bsequia\b", r"\bincendio forestal\b", r"\bperdida de biodiversidad\b", r"\bextincion\b",
        r"\bipcc\b", r"\bcop\d+\b", r"\bacuerdo de paris\b",
    ],
    "descubrimiento_cientifico": [
        # English - specific scientific breakthrough patterns
        r"\bdiscovery\b", r"\bbreakthrough\b", r"\bfinding\b", r"\bresearch\b", r"\bstudy\b",
        r"\bpublished in\b", r"\bjournal\b", r"\bpeer review\b", r"\bpeer reviewed\b",
        r"\bclinical trial\b", r"\bphase iii\b", r"\bphase 3\b", r"\bnature\b", r"\bscience\b", r"\bcell\b", r"\blancet\b",
        r"\bscientists\b", r"\bresearchers\b", r"\bexperiment\b", r"\bevidence\b",
        r"\bmolecule\b", r"\bdrug\b", r"\btreatment\b", r"\btherapy\b", r"\befficacy\b",
        r"\benables\b", r"\ballows\b", r"\bpermits\b", r"\bachieves\b", r"\bdemonstrates\b",
        # Spanish
        r"\bdescubrimiento\b", r"\bhallazgo\b", r"\binvestigacion\b", r"\bestudio\b",
        r"\bpublicado en\b", r"\brevista\b", r"\brevision por pares\b",
        r"\bensayo clinico\b", r"\bfase iii\b", r"\bfase 3\b", r"\bnature\b", r"\bscience\b", r"\bcell\b", r"\blancet\b",
        r"\bcientificos\b", r"\binvestigadores\b", r"\bexperimento\b", r"\bevidencia\b",
        r"\bmolecula\b", r"\bfarmaco\b", r"\btratamiento\b", r"\bterapia\b", r"\beficiencia\b",
        r"\bavance\b", r"\bpermite\b", r"\bhace posible\b", r"\blogra\b", r"\bdemuestra\b",
    ],
    "avance_tecnologico": [
        # English - specific technological breakthrough patterns
        r"\bquantum\b", r"\bfusion\b", r"\bbattery\b", r"\benergy storage\b", r"\bsemiconductor\b",
        r"\bchip\b", r"\bprocessor\b", r"\bai model\b", r"\bfoundation model\b", r"\bllm\b",
        r"\bprotein folding\b", r"\balphafold\b", r"\bquantum computing\b", r"\bqubit\b",
        r"\bsuperconduct\b", r"\bmaterial\b", r"\bgraphene\b", r"\bcarbon nanotube\b",
        r"\bquantum supremacy\b", r"\bmilestone\b", r"\bbreakthrough\b",
        # Spanish
        r"\bcuantico\b", r"\bfusion\b", r"\bbateria\b", r"\balmacenamiento de energia\b", r"\bsemiconductor\b",
        r"\bchip\b", r"\bprocesador\b", r"\bmodelo de ia\b", r"\bmodelo fundacional\b", r"\bllm\b",
        r"\bplegamiento de proteinas\b", r"\balphafold\b", r"\bcomputacion cuantica\b", r"\bqubit\b",
        r"\bsuperconductor\b", r"\bmaterial\b", r"\bgrafeno\b", r"\bnanotubo de carbono\b",
        r"\bsupremacia cuantica\b", r"\bhito\b", r"\bbreakthrough\b",
    ],
    "anuncio_comercial": [
        # English - commercial announcements (generic, require product/service context)
        r"\bannounces new\b", r"\blaunches new\b", r"\breleases new\b", r"\bunveils new\b", r"\bintroduces new\b",
        r"\bnew product\b", r"\bnew service\b", r"\bnew platform\b", r"\bnew app\b", r"\bnew software\b",
        r"\bnew tool\b", r"\bstartup\b", r"\bcompany announces\b", r"\bcompany launches\b",
        r"\bpartnership\b", r"\bcollaboration\b",
        r"\bai powered\b", r"\bpowered by ai\b", r"\bmachine learning\b", r"\bml\b",
        r"\bpatent\b", r"\bpatented\b", r"\bintellectual property\b",
        # Spanish
        r"\banuncia nuevo\b", r"\blanza nuevo\b", r"\bpresenta nuevo\b", r"\bda a conocer nuevo\b", r"\bintroduce nuevo\b",
        r"\bnuevo producto\b", r"\bnuevo servicio\b", r"\bnueva plataforma\b", r"\bnueva aplicacion\b", r"\bnuevo software\b",
        r"\bnueva herramienta\b", r"\bstartup\b", r"\bempresa anuncia\b", r"\bempresa lanza\b",
        r"\basociacion\b", r"\bcolaboracion\b",
        r"\bimpulsado por ia\b", r"\baprendizaje automatico\b",
        r"\bpatente\b", r"\bpatentado\b", r"\bpropiedad intelectual\b",
    ],
    "deporte_ordinario": [
        # English
        r"\bleague\b", r"\bmatch\b", r"\bgame\b", r"\bscore\b", r"\bwin\b", r"\bloss\b",
        r"\bseason\b", r"\bround\b", r"\bstanding\b", r"\btable\b", r"\bchampionship\b",
        r"\btournament\b", r"\bfixture\b", r"\bpreview\b", r"\brecap\b",
        # Spanish
        r"\bliga\b", r"\bpartido\b", r"\bjornada\b", r"\bmarcador\b", r"\bgana\b", r"\bpierde\b",
        r"\btemporada\b", r"\bclasificacion\b", r"\btabla\b", r"\bcampeonato\b",
        r"\btorneo\b", r"\bcalendario\b", r"\bprevia\b", r"\bresumen\b",
    ],
    "deporte_historico": [
        # English - specific historic sports patterns (require explicit sports context)
        r"\bworld cup\b", r"\bolympics\b", r"\bolympic\b", r"\bworld champion\b", r"\bworld title\b",
        r"\bhistoric win\b", r"\bhistoric victory\b", r"\bhistoric match\b", r"\bhistoric game\b",
        r"\bunprecedented\b", r"\bfirst time\b", r"\brecord\b", r"\bmilestone\b",
        r"\b50 years\b", r"\blast minute\b", r"\bcomeback\b", r"\blegendary\b",
        # Spanish
        r"\bmundial\b", r"\bolimpico\b", r"\bcampeon mundial\b", r"\btitulo mundial\b",
        r"\bhistorico\b", r"\binedito\b", r"\bprimer vez\b", r"\brecord\b", r"\bhito\b",
        r"\b50 anos\b", r"\bultimo minuto\b", r"\bremontada\b", r"\blegendario\b",
    ],
    "entretenimiento_famosos": [
        # English
        r"\bcelebrity\b", r"\bstar\b", r"\bactor\b", r"\bactress\b", r"\bsinger\b",
        r"\bmovie\b", r"\bfilm\b", r"\bpremiere\b", r"\bred carpet\b", r"\baward\b",
        r"\boscar\b", r"\bgrammy\b", r"\bgolden globe\b", r"\bfashion\b", r"\bstyle\b",
        r"\bgossip\b", r"\bromance\b", r"\bdating\b", r"\bbreakup\b", r"\bwedding\b",
        # Spanish
        r"\bfamoso\b", r"\bestrella\b", r"\bactor\b", r"\bactriz\b", r"\bcantante\b",
        r"\bpelicula\b", r"\bestreno\b", r"\balfombra roja\b", r"\bpremio\b",
        r"\boscar\b", r"\bgrammy\b", r"\bglobo de oro\b", r"\bmoda\b", r"\bestilo\b",
        r"\bchisme\b", r"\bromance\b", r"\bnoviazgo\b", r"\bruptura\b", r"\bboda\b",
    ],
    "publicidad_promocion": [
        # English - promotional/marketing language (specific, not medical/scientific terms)
        r"\bmiracle\b", r"\bsecret\b", r"\bamazing\b",
        r"\bincredible\b", r"\bshocking\b", r"\byou won't believe\b", r"\bdoctors hate\b",
        r"\blimited offer\b", r"\bbuy now\b", r"\bdiscount\b", r"\bfree trial\b",
        r"\bsupplement\b", r"\bweight loss\b", r"\banti-aging\b", r"\bdetox\b",
        r"\bclick here\b", r"\bvisit our\b", r"\border now\b",
        # Spanish
        r"\bmilagro\b", r"\bsecreto\b", r"\basombroso\b",
        r"\bincreible\b", r"\bimpactante\b", r"\bno creer\b", r"\bmedicos odian\b",
        r"\boferta limitada\b", r"\bcompre ahora\b", r"\bdescuento\b", r"\bprueba gratis\b",
        r"\bsuplemento\b", r"\bperder peso\b", r"\banti-envejecimiento\b", r"\bdetox\b",
        r"\bhaga clic\b", r"\bvisite nuestra\b", r"\bpedido ahora\b",
    ],
}

# ============================================================================
# NEW: COMMERCIAL NATURE CLASSIFICATION PATTERNS
# ============================================================================

COMMERCIAL_NATURE_PATTERNS: dict[str, list[str]] = {
    # PUBLICITARIO - Lenguaje de marketing agresivo, venta directa (VETO AUTOMÁTICO)
    "PUBLICITARIO": [
        # English - aggressive marketing/sales language
        r"\blimited offer\b", r"\bbuy now\b", r"\bdiscount\b", r"\bdiscounts\b", r"\bfree trial\b",
        r"\bclick here\b", r"\bvisit our\b", r"\border now\b", r"\bact now\b",
        r"\bsupplement\b", r"\bweight loss\b", r"\banti-aging\b", r"\bdetox\b",
        r"\bmiracle\b", r"\bsecret\b", r"\bamazing\b", r"\bincredible\b",
        r"\byou won't believe\b", r"\bdoctors hate\b",
        # Spanish
        r"\boferta limitada\b", r"\bcompre ahora\b", r"\bdescuento\b", r"\bdescuentos\b", r"\bprueba gratis\b",
        r"\bhaga clic\b", r"\bvisite nuestra\b", r"\bpedido ahora\b", r"\bactue ya\b",
        r"\bsuplemento\b", r"\bperder peso\b", r"\banti-envejecimiento\b", r"\bdetox\b",
        r"\bmilagro\b", r"\bsecreto\b", r"\basombroso\b", r"\bincreible\b",
        r"\bno creer\b", r"\bmedicos odian\b",
    ],
    
    # PATROCINADO - Marcadores EXPLÍCITOS de contenido pagado (VETO AUTOMÁTICO).
    # Términos ambiguos en prensa ("alianza", "comunicado", "con el apoyo de",
    # "presentado por", "partnership"...) NO están aquí: van en AMBIGUO (penalización suave).
    "PATROCINADO": [
        # English
        r"\bsponsored\b", r"\bpaid partnership\b", r"\badvertisement\b",
        r"\bpromotional content\b", r"\bbrand partner\b",
        # Spanish
        r"\bpatrocinado\b", r"\bcontenido patrocinado\b", r"\bcontenido promocional\b",
        r"\bsocio de marca\b", r"\bpublicidad nativa\b",
    ],
    
    # PROMOCIONAL - Presentación de producto/servicio por su fabricante
    "PROMOCIONAL": [
        # English - product launches/presentations by manufacturer
        r"\bpresents its\b", r"\bpresents a\b", r"\blaunches its\b", r"\blaunches a\b",
        r"\bannounces its\b", r"\bannounces a\b", r"\bunveils its\b", r"\bunveils a\b",
        r"\bintroduces its\b", r"\bintroduces a\b", r"\breleases its\b", r"\breleases a\b",
        r"\bnew solution\b", r"\bnew device\b", r"\bnew system\b", r"\bnew technology\b",
        r"\bpromises to\b", r"\bdesigned to\b", r"\bcomplements its\b", r"\benhances its\b",
        r"\bintegrates with\b", r"\bexpands its\b", r"\bcompany presents\b",
        r"\bfirm presents\b", r"\bmanufacturer presents\b", r"\bbrand presents\b",
        # Spanish
        r"\bpresenta su\b", r"\bpresenta una\b", r"\blanza su\b", r"\blanza una\b",
        r"\banuncia su\b", r"\banuncia una\b", r"\bda a conocer su\b", r"\bda a conocer una\b",
        r"\bintroduce su\b", r"\bintroduce una\b", r"\blibera su\b", r"\blibera una\b",
        r"\bnueva solucion\b", r"\bnuevo dispositivo\b", r"\bnuevo sistema\b", r"\bnueva tecnologia\b",
        r"\bpromete\b", r"\bdiseñado para\b", r"\bcomplementa su\b", r"\bmejora su\b",
        r"\bintegra\b", r"\bamplia su\b", r"\bempresa presenta\b",
        r"\bcompania presenta\b", r"\bfabricante presenta\b", r"\bmarca presenta\b",
    ],
    
    # AMBIGUO - Señales mixtas, empresa + innovación sin validación clara
    "AMBIGUO": [
        # English - corporate innovation without clear validation (require corporate subject)
        r"\bcompany develops\b", r"\bfirm develops\b", r"\bcompany creates\b",
        r"\bcompany unveils\b", r"\bcompany reveals\b", r"\bcompany announces breakthrough\b",
        r"\bcorporate research\b", r"\bcompany research\b", r"\bcompany study\b",
        r"\brevolutionary technology\b", r"\bgame changing\b", r"\btransformative\b",
        r"\b(openai|google|microsoft|amazon|apple|meta|tesla|samsung|xiaomi) announces\b",
        r"\b(openai|google|microsoft|amazon|apple|meta|tesla|samsung|xiaomi) unveils\b",
        # Alianza empresarial explícita: penalización suave, nunca veto.
        # (Vocabulario genérico de prensa —comunicado, con el apoyo de, presentado
        # por, partnership— NO puntúa: aparece en noticias informativas normales.)
        r"\bstrategic alliance\b", r"\balianza estrategica\b",
        # Spanish - require corporate subject, not generic verbs
        r"\bempresa desarrolla\b", r"\bcompania desarrolla\b", r"\bempresa crea\b",
        r"\bempresa revela\b", r"\bempresa anuncia avance\b",
        r"\binvestigacion corporativa\b", r"\binvestigacion de la empresa\b",
        r"\btecnologia revolucionaria\b", r"\bcambia las reglas\b", r"\btransformador\b",
        r"\b(openai|google|microsoft|amazon|apple|meta|tesla|samsung|xiaomi) anuncia\b",
        r"\b(openai|google|microsoft|amazon|apple|meta|tesla|samsung|xiaomi) presenta\b",
        r"\b(openai|google|microsoft|amazon|apple|meta|tesla|samsung|xiaomi) lanza\b",
    ],
}

# External validation patterns (scientific/technical verification)
EXTERNAL_VALIDATION_PATTERNS: dict[str, list[str]] = {
    "VALIDACION_CIENTIFICA": [
        # English
        r"\bpublished in\b", r"\bpeer reviewed\b", r"\bpeer review\b",
        r"\bclinical trial\b", r"\bphase iii\b", r"\bphase 3\b",
        r"\bnature\b", r"\bscience\b", r"\bcell\b", r"\blancet\b", r"\bnejm\b",
        r"\bdoi\b", r"\barxiv\b", r"\bpreprint\b", r"\bjournal\b",
        # Spanish
        r"\bpublicado en\b", r"\brevision por pares\b", r"\brevisado por pares\b",
        r"\bensayo clinico\b", r"\bfase iii\b", r"\bfase 3\b",
        r"\bnature\b", r"\bscience\b", r"\bcell\b", r"\blancet\b",
        r"\bdoi\b", r"\barxiv\b", r"\bpreprint\b", r"\brevista\b",
    ],
    "VALIDACION_TECNOLOGICA": [
        # English
        r"\bbenchmark\b", r"\bcertified\b", r"\bcertification\b",
        r"\bhomologated\b", r"\bstandard\b", r"\biso\b",
        r"\bpatent granted\b", r"\bpatent awarded\b",
        r"\btested independently\b", r"\bindependently verified\b",
        r"\bvalidated by\b", r"\bapproved by\b",
        # Spanish
        r"\bbenchmark\b", r"\bcertificado\b", r"\bcertificacion\b",
        r"\bhomologado\b", r"\bhomologacion\b", r"\bnorma\b", r"\biso\b",
        r"\bpatente concedida\b", r"\bpatente otorgada\b",
        r"\bprobado independientemente\b", r"\bverificado independientemente\b",
        r"\bvalidado por\b", r"\baprobado por\b",
    ],
}

# Flatten for easy access
ALL_VALIDATION_PATTERNS = EXTERNAL_VALIDATION_PATTERNS["VALIDACION_CIENTIFICA"] + EXTERNAL_VALIDATION_PATTERNS["VALIDACION_TECNOLOGICA"]


# High-impact signal patterns (used for impact assessment)
IMPACT_SIGNALS: dict[str, list[str]] = {
    "victimas_masivas": [
        # English - specific casualty patterns
        r"\bhundreds dead\b", r"\bthousands dead\b", r"\bmillions dead\b", r"\bdeath toll\b",
        r"\bmass casualties\b", r"\bmassive casualties\b", r"\bhundreds killed\b", r"\bthousands killed\b",
        r"\bdeadliest\b", r"\bworst\b", r"\blargest\b",
        r"\bat least \d+ dead\b", r"\bmore than \d+ dead\b", r"\bover \d+ dead\b",
        r"\b\d+ dead\b", r"\b\d+ killed\b",
        r"\bthousand dead\b", r"\bthousands dead\b", r"\bhundred dead\b", r"\bhundreds dead\b",
        r"\bdead\b", r"\bkilled\b", r"\bfatalities\b", r"\bcasualties\b", r"\bvictims\b",
        # Spanish
        r"\bcientos de muertos\b", r"\bmiles de muertos\b", r"\bmillones de muertos\b", r"\bbalance de muertos\b",
        r"\bmasivas\b", r"\bmayor numero\b", r"\bpeor\b", r"\bmas grande\b",
        r"\bal menos \d+ muertos\b", r"\bmas de \d+ muertos\b", r"\bsobre \d+ muertos\b",
        r"\b\d+ muertos\b", r"\b\d+ fallecidos\b",
        r"\bmil muertos\b", r"\bmiles de muertos\b", r"\bcien muertos\b", r"\bcientos de muertos\b",
        r"\bmuertos\b", r"\bfallecidos\b", r"\bvictimas\b", r"\bheridos\b",
    ],
    "poblacion_afectada": [
        # English
        r"\bmillions affected\b", r"\bthousands affected\b", r"\bdisplaced\b", r"\brefugees\b",
        r"\bevacuated\b", r"\bhomeless\b", r"\baid needed\b", r"\bhumanitarian\b",
        r"\bmillions displaced\b", r"\bthousands displaced\b",
        r"\bmillion people\b", r"\bthousand people\b", r"\bpeople affected\b", r"\baffected\b",
        r"\bimpacts millions\b", r"\baffects millions\b", r"\bmillions of people\b", r"\bentire population\b",
        r"\bnationwide\b", r"\bnational\b", r"\bhealthcare\b", r"\bhealth\b",
        # Spanish
        r"\bmillones afectados\b", r"\bmiles afectados\b", r"\bdesplazados\b", r"\brefugiados\b",
        r"\bevacuados\b", r"\bsin hogar\b", r"\bayuda necesaria\b", r"\bhumanitaria\b",
        r"\bmillones desplazados\b", r"\bmiles desplazados\b",
        r"\bmillon de personas\b", r"\bmiles de personas\b", r"\bpersonas afectadas\b", r"\bafectados\b",
        r"\bafecta a millones\b", r"\btoda la poblacion\b", r"\bnacional\b", r"\bsalud\b", r"\bsanidad\b",
    ],
    "consecuencias_economicas": [
        # English
        r"\bmarket crash\b", r"\bstock market\b", r"\brecession\b", r"\beconomic crisis\b",
        r"\binflation\b", r"\bunemployment\b", r"\bgdp\b", r"\btrade war\b", r"\btariff\b",
        r"\btariffs\b", r"\bsanctions\b", r"\bfinancial crisis\b", r"\bbankruptcy\b",
        r"\beconomy\b", r"\bmarkets\b", r"\bfinancial\b", r"\binvestment\b",
        r"\beconomic\b", r"\btrade\b", r"\bretaliation\b", r"\bglobal markets\b",
        # Spanish
        r"\bcaida de bolsa\b", r"\bolsa\b", r"\brecesion\b", r"\bcrisis economica\b",
        r"\binflacion\b", r"\bdesempleo\b", r"\bpib\b", r"\bguerra comercial\b", r"\barancel\b",
        r"\baranceles\b", r"\bsanciones\b", r"\bcrisis financiera\b", r"\bquiebra\b",
        r"\beconomia\b", r"\bmercados\b", r"\bfinanciero\b", r"\binversion\b",
        r"\beconomico\b", r"\bcomercio\b", r"\brepresalias\b", r"\bmercados globales\b",
    ],
    "consecuencias_institucionales": [
        # English
        r"\bconstitutional\b", r"\bparliament\b", r"\bcongress\b", r"\bsupreme court\b",
        r"\bjudiciary\b", r"\brule of law\b", r"\bdemocracy\b", r"\belection\b",
        r"\bimpeachment\b", r"\bresignation\b", r"\bcoalition\b", r"\bmajority\b",
        r"\bgovernment\b", r"\badministration\b", r"\blegislative\b", r"\bpolicy\b",
        r"\blegislation\b", r"\breform\b", r"\bamendment\b", r"\bbill\b", r"\blaw\b",
        # Spanish
        r"\bconstitucional\b", r"\bparlamento\b", r"\bcongreso\b", r"\btribunal supremo\b",
        r"\bpoder judicial\b", r"\bestado de derecho\b", r"\bdemocracia\b", r"\belecciones\b",
        r"\bjuicio politico\b", r"\bdimision\b", r"\bcoalicion\b", r"\bmayoria\b",
        r"\bgobierno\b", r"\badministracion\b", r"\blegislativa\b", r"\bpolitica\b",
        r"\blegislacion\b", r"\breforma\b", r"\benmienda\b", r"\bley\b",
    ],
    "alcance_geopolitico": [
        # English - geopolitical scope context (NOT country names alone)
        r"\bnato\b", r"\bun\b", r"\bunited nations\b", r"\beu\b", r"\beuropean union\b",
        r"\bg7\b", r"\bg20\b", r"\bsummit\b", r"\btreaty\b", r"\balliance\b",
        r"\bsanctions\b", r"\bdiplomacy\b", r"\bforeign minister\b", r"\bsecretary of state\b",
        r"\binternational\b", r"\bglobal\b", r"\bmultilateral\b", r"\bbilateral\b",
        r"\bmultiple countries\b", r"\bseveral nations\b", r"\bcross.border\b",
        r"\bwar\b", r"\bconflict\b", r"\boffensive\b", r"\binvasion\b",
        r"\bescalation\b", r"\bconfrontation\b", r"\bmissile\b", r"\bstrike\b",
        r"\bterritorial\b", r"\bgains\b", r"\bmilitary\b", r"\bnuclear\b",
        # Spanish
        r"\botan\b", r"\bonu\b", r"\bnaciones unidas\b", r"\bue\b", r"\bunion europea\b",
        r"\bg7\b", r"\bg20\b", r"\bcumbre\b", r"\btratado\b", r"\balianza\b",
        r"\bsanciones\b", r"\bdiplomacia\b", r"\bministro de exteriores\b", r"\bsecretario de estado\b",
        r"\binternacional\b", r"\bglobal\b", r"\bmultilateral\b", r"\bbilateral\b",
        r"\bvarios paises\b", r"\bvarias naciones\b", r"\btransfronterizo\b",
        r"\bguerra\b", r"\bconflicto\b", r"\bofensiva\b", r"\binvasion\b",
        r"\bescalada\b", r"\bconfrontacion\b", r"\bmisil\b", r"\bataque\b",
        r"\bterritorial\b", r"\bganancias\b", r"\bmilitar\b", r"\bnuclear\b",
    ],
    "consecuencias_medioambientales": [
        # English
        r"\bclimate\b", r"\bcarbon\b", r"\bemissions\b", r"\bwarming\b", r"\bice\b",
        r"\bsea level\b", r"\bbiodiversity\b", r"\bextinction\b", r"\bpollution\b",
        r"\brenewable\b", r"\bfossil fuel\b", r"\bgreenhouse\b",
        r"\benvironment\b", r"\becosystem\b", r"\bsustainability\b",
        r"\bdrought\b", r"\bflood\b", r"\bwildfire\b", r"\bheatwave\b", r"\btemperature\b",
        # Spanish
        r"\bclima\b", r"\bcarbono\b", r"\bemisiones\b", r"\bcalentamiento\b", r"\bhielo\b",
        r"\bnivel del mar\b", r"\bbiodiversidad\b", r"\bextincion\b", r"\bcontaminacion\b",
        r"\brenovable\b", r"\bcombustible fosil\b", r"\binvernadero\b",
        r"\bmedio ambiente\b", r"\becosistema\b", r"\bsostenibilidad\b",
        r"\bsequia\b", r"\binundacion\b", r"\bincendio forestal\b", r"\bola de calor\b", r"\btemperatura\b",
    ],
    "relevancia_cientifica": [
        # English - scientific validation markers
        r"\bbreakthrough\b", r"\bnovel\b", r"\bunprecedented\b", r"\bfirst\b", r"\bparadigm\b",
        r"\bpublished in nature\b", r"\bpublished in science\b", r"\bpeer reviewed\b",
        r"\bclinical trial\b", r"\bphase iii\b", r"\bphase 3\b", r"\befficacy\b",
        r"\bquantum supremacy\b", r"\bmilestone\b", r"\brecord\b",
        r"\bstudy\b", r"\bresearch\b", r"\bexperiment\b", r"\bevidence\b", r"\bhypothesis\b",
        r"\bdiscovery\b", r"\bfinding\b", r"\bjournal\b", r"\bscientists\b", r"\bresearchers\b",
        r"\bmolecule\b", r"\btreatment\b", r"\btherapy\b", r"\bcancer\b", r"\btumor\b",
        r"\brevolutionize\b", r"\brevolutionary\b", r"\bquantum\b", r"\bchip\b", r"\bprocessor\b",
        r"\bsemiconductor\b", r"\benergy storage\b", r"\bbattery\b", r"\blithium\b",
        # Spanish
        r"\bprimicia\b", r"\binedito\b", r"\bparadigma\b", r"\bpublicado en nature\b", r"\bpublicado en science\b",
        r"\brevision por pares\b", r"\bensayo clinico\b", r"\bfase iii\b", r"\bfase 3\b", r"\beficiencia\b",
        r"\bsupremacia cuantica\b", r"\bhito\b", r"\brecord\b",
        r"\bestudio\b", r"\binvestigacion\b", r"\bexperimento\b", r"\bevidencia\b", r"\bhipotesis\b",
        r"\bdescubrimiento\b", r"\bhallazgo\b", r"\brevista\b", r"\bcientificos\b", r"\binvestigadores\b",
        r"\bmolecula\b", r"\btratamiento\b", r"\bterapia\b", r"\bcancer\b", r"\btumor\b",
        r"\brevolucionar\b", r"\brevolucionario\b", r"\bcuantico\b", r"\bchip\b", r"\bprocesador\b",
        r"\bsemiconductor\b", r"\balmacenamiento de energia\b", r"\bbateria\b", r"\blitio\b",
    ],
    "trascendencia": [
        # English
        r"\bhistoric\b", r"\bunprecedented\b", r"\blandmark\b", r"\bturning point\b",
        r"\bgame changer\b", r"\bwatershed\b", r"\bepoch\b", r"\bnew era\b",
        r"\bsignificant\b", r"\bmajor\b", r"\bcritical\b", r"\bcrucial\b",
        r"\bworld cup\b", r"\bolympics\b", r"\bworld champion\b", r"\bworld title\b",
        r"\b50 years\b", r"\blast minute\b", r"\bcomeback\b", r"\blegendary\b",
        # Spanish
        r"\bhistorico\b", r"\binedito\b", r"\bhito\b", r"\bpunto de inflexion\b",
        r"\bcambio de juego\b", r"\bdivisoria de aguas\b", r"\bnueva era\b",
        r"\bsignificativo\b", r"\bimportante\b", r"\bcritico\b", r"\bcrucial\b",
        r"\bmundial\b", r"\bolimpico\b", r"\bcampeon mundial\b", r"\btitulo mundial\b",
        r"\b50 anos\b", r"\bultimo minuto\b", r"\bremontada\b", r"\blegendario\b",
    ],
}

# Editorial filter patterns (penalties)
FILTER_PATTERNS: dict[str, list[str]] = {
    "politica_rutinaria": [
        # English - specific routine patterns
        r"\bcity council meeting\b", r"\btown council\b", r"\bcouncil agenda\b",
        r"\bmunicipal budget\b", r"\bzoning\b", r"\bpermit\b", r"\bordnance\b",
        r"\bplanning commission\b", r"\bschool board\b", r"\bcommittee meeting\b",
        r"\broutine\b", r"\bprocedural\b", r"\badministrative\b",
        # Spanish - política rutinaria específica
        r"\bsesion plenaria\b", r"\bconsejo municipal\b", r"\borden del dia\b",
        r"\bpresupuesto municipal\b", r"\bzonificacion\b", r"\bpermiso\b", r"\bordenanza\b",
        r"\bcomision de urbanismo\b", r"\bjunta escolar\b", r"\breunion de comision\b",
        r"\brutinaria\b", r"\bprocedimental\b", r"\badministrativa\b",
    ],
    "deporte_ordinario": [
        # English
        r"\bleague match\b", r"\bregular season\b", r"\bweek \d+\b", r"\bround \d+\b",
        r"\bstandings\b", r"\btable\b", r"\bpreview\b", r"\brecap\b", r"\bhighlights\b",
        # Spanish
        r"\bpartido de liga\b", r"\btemporada regular\b", r"\bjornada \d+\b", r"\bronda \d+\b",
        r"\bclasificacion\b", r"\btabla\b", r"\bprevia\b", r"\bresumen\b", r"\bresumenes\b",
    ],
    "famosos_cotilleo": [
        # English
        r"\bcelebrity\b", r"\bstar spotted\b", r"\bdating\b", r"\bromance\b",
        r"\bbreakup\b", r"\bwedding\b", r"\bfashion\b", r"\boutfit\b", r"\bstyle\b",
        r"\bparty\b", r"\bvacation\b", r"\bholiday\b", r"\bgossip\b",
        # Spanish
        r"\bfamoso\b", r"\bestrella vista\b", r"\bnoviazgo\b", r"\bromance\b",
        r"\bruptura\b", r"\bboda\b", r"\bmoda\b", r"\batuendo\b", r"\bestilo\b",
        r"\bfiesta\b", r"\bvacaciones\b", r"\bchisme\b",
    ],
    "curiosidad_trivial": [
        # English
        r"\brescued\b", r"\bstuck\b", r"\btree\b", r"\bcat\b", r"\bdog\b", r"\bpet\b",
        r"\bviral\b", r"\bfunny\b", r"\bweird\b", r"\bstrange\b", r"\bodd\b",
        r"\bvideo shows\b", r"\bcaught on camera\b",
        # Spanish
        r"\brescatado\b", r"\batrapado\b", r"\barbol\b", r"\bgato\b", r"\bperro\b", r"\bmascota\b",
        r"\bviral\b", r"\bdivertido\b", r"\bextraño\b", r"\braro\b",
        r"\bvideo muestra\b", r"\bcaptado por camara\b",
    ],
    "publicidad": [
        # English - promotional/marketing (NOT medical terms like "cure")
        r"\bmiracle\b", r"\bsecret\b", r"\byou won't believe\b",
        r"\bdoctors hate\b", r"\blimited offer\b", r"\bbuy now\b", r"\bdiscount\b",
        r"\bfree trial\b", r"\bclick here\b", r"\bvisit our\b", r"\border now\b",
        r"\bsupplement\b", r"\bweight loss\b", r"\banti-aging\b", r"\bdetox\b",
        # Spanish
        r"\bmilagro\b", r"\bsecreto\b", r"\bno creer\b",
        r"\bmedicos odian\b", r"\boferta limitada\b", r"\bcompre ahora\b", r"\bdescuento\b",
        r"\bprueba gratis\b", r"\bhaga clic\b", r"\bvisite nuestra\b", r"\bpedido ahora\b",
        r"\bsuplemento\b", r"\bperder peso\b", r"\banti-envejecimiento\b", r"\bdetox\b",
    ],
    "anuncio_comercial_filtro": [
        # English - commercial announcements that should NOT score high (require product/service context)
        r"\bannounces new\b", r"\blaunches new\b", r"\breleases new\b", r"\bunveils new\b",
        r"\bnew app\b", r"\bnew platform\b", r"\bnew tool\b", r"\bnew service\b",
        r"\bai powered\b", r"\bml powered\b", r"\bpowered by ai\b",
        r"\bpatent\b", r"\bpatented\b",
        r"\bcompany announces\b", r"\bcompany launches\b", r"\bstartup\b",
        # Spanish
        r"\banuncia nuevo\b", r"\blanza nuevo\b", r"\bpresenta nuevo\b", r"\bda a conocer nuevo\b",
        r"\bnueva app\b", r"\bnueva plataforma\b", r"\bnueva herramienta\b", r"\bnuevo servicio\b",
        r"\bimpulsado por ia\b", r"\baprendizaje automatico\b",
        r"\bpatente\b", r"\bpatentado\b",
        r"\bempresa anuncia\b", r"\bempresa lanza\b", r"\bstartup\b",
    ],
}

# Geographic scope context patterns (NOT just toponyms)
GEOGRAPHIC_SCOPE_PATTERNS: dict[str, list[str]] = {
    "global": [
        # English
        r"\bglobal\b", r"\bworldwide\b", r"\binternational\b", r"\bacross the world\b",
        r"\bglobal impact\b", r"\bworld economy\b", r"\bglobal markets\b", r"\bglobal security\b",
        r"\bglobal health\b", r"\bglobal climate\b", r"\bglobal supply\b",
        # Spanish
        r"\bglobal\b", r"\bmundial\b", r"\binternacional\b", r"\ben todo el mundo\b",
        r"\bimpacto global\b", r"\beconomia mundial\b", r"\bmercados globales\b", r"\bseguridad global\b",
        r"\bsalud global\b", r"\bclima global\b", r"\bcadenas globales\b",
    ],
    "internacional": [
        # English
        r"\bmultilateral\b", r"\bbilateral\b", r"\bsummit\b", r"\btreaty\b",
        r"\balliance\b", r"\bcoalition\b", r"\bpartnership\b", r"\bcross.border\b",
        r"\bmultiple countries\b", r"\bseveral nations\b", r"\bregional\b",
        # Spanish
        r"\bmultilateral\b", r"\bbilateral\b", r"\bcumbre\b", r"\btratado\b",
        r"\balianza\b", r"\bcoalicion\b", r"\basociacion\b", r"\btransfronterizo\b",
        r"\bvarios paises\b", r"\bvarias naciones\b", r"\bregional\b",
    ],
    "nacional": [
        # English
        r"\bnationwide\b", r"\bacross the country\b", r"\bnational\b", r"\bfederal\b",
        r"\bstate of emergency\b", r"\bnational emergency\b", r"\bgovernment\b",
        r"\bparliament\b", r"\bcongress\b", r"\bsupreme court\b",
        # Spanish
        r"\ben todo el pais\b", r"\bnacional\b", r"\bfederal\b",
        r"\bestado de emergencia\b", r"\bgobierno\b", r"\bparlamento\b", r"\bcongreso\b", r"\btribunal supremo\b",
    ],
    "local": [
        # English
        r"\blocal\b", r"\bmunicipal\b", r"\btown\b", r"\bcity\b", r"\bcounty\b",
        r"\bneighborhood\b", r"\bcommunity\b", r"\bdistrict\b", r"\bward\b",
        # Spanish
        r"\blocal\b", r"\bmunicipal\b", r"\bpueblo\b", r"\bciudad\b", r"\bprovincia\b",
        r"\bbarrio\b", r"\bcomunidad\b", r"\bdistrito\b", r"\bzona\b",
    ],
}

# Recency patterns
RECENCY_PATTERNS: list[str] = [
    # English
    r"\btoday\b", r"\bjust\b", r"\bjust now\b", r"\bbreaking\b", r"\bjust published\b", r"\bpublished today\b",
    r"\bthis morning\b", r"\bthis afternoon\b", r"\bhours ago\b", r"\bminutes ago\b",
    # Spanish
    r"\bhoy\b", r"\bya\b", r"\bacaba de\b", r"\bacaba de publicarse\b", r"\brecién\b", r"\brecien\b",
    r"\besta mañana\b", r"\besta tarde\b", r"\bhoras\b", r"\bminutos\b",
]


# ============================================================================
# A. EVENT DETECTION
# ============================================================================

def detect_event_types(texto: str) -> List[str]:
    """Identifica qué tipos de acontecimiento describe la noticia. Devuelve lista ordenada por matches."""
    matches = {}
    for event_type, patterns in EVENT_TYPE_PATTERNS.items():
        count = _match_patterns(texto, patterns)
        if count > 0:
            matches[event_type] = count
    # Ordenar por número de matches descendente
    return sorted(matches.keys(), key=lambda k: matches[k], reverse=True)


# ============================================================================
# NEW: COMMERCIAL NATURE CLASSIFICATION
# ============================================================================

def classify_commercial_nature(texto: str, event_types: List[str]) -> Tuple[str, float, bool]:
    """
    Clasifica la naturaleza comercial del contenido.
    
    Retorna: (naturaleza, confidence, has_external_validation)
    Prioridad: PUBLICITARIO > PATROCINADO > PROMOCIONAL > AMBIGUO > INFORMATIVO
    """
    texto_proc = _quitar_acentos(texto.lower())
    
    # 1. Validación externa (se calcula primero para uso en PROMOCIONAL/AMBIGUO)
    has_scientific_val = _match_patterns(texto_proc, EXTERNAL_VALIDATION_PATTERNS["VALIDACION_CIENTIFICA"]) > 0
    has_tech_val = _match_patterns(texto_proc, EXTERNAL_VALIDATION_PATTERNS["VALIDACION_TECNOLOGICA"]) > 0
    has_external_validation = has_scientific_val or has_tech_val
    
    # 2. PUBLICITARIO - Veto automático (máxima prioridad)
    publicitario_matches = _match_patterns(texto_proc, COMMERCIAL_NATURE_PATTERNS["PUBLICITARIO"])
    if publicitario_matches > 0:
        confidence = min(0.7 + publicitario_matches * 0.1, 0.95)
        return "PUBLICITARIO", confidence, has_external_validation
    
    # 3. PATROCINADO - Veto automático
    patrocinado_matches = _match_patterns(texto_proc, COMMERCIAL_NATURE_PATTERNS["PATROCINADO"])
    if patrocinado_matches > 0:
        confidence = min(0.75 + patrocinado_matches * 0.1, 0.95)
        return "PATROCINADO", confidence, has_external_validation
    
    # 4. PROMOCIONAL - Presentación producto por fabricante
    promo_matches = _match_patterns(texto_proc, COMMERCIAL_NATURE_PATTERNS["PROMOCIONAL"])
    if promo_matches > 0:
        confidence = min(0.6 + promo_matches * 0.1, 0.9)
        return "PROMOCIONAL", confidence, has_external_validation
    
    # 5. AMBIGUO - Empresa + innovación sin validación clara
    ambig_matches = _match_patterns(texto_proc, COMMERCIAL_NATURE_PATTERNS["AMBIGUO"])
    if ambig_matches > 0:
        return "AMBIGUO", 0.6, has_external_validation
    
    # 6. INFORMATIVO (por defecto)
    return "INFORMATIVO", 0.5, has_external_validation


# ============================================================================
# B. IMPACT ASSESSMENT
# ============================================================================

def assess_impact(texto: str, event_types: List[str]) -> Dict[str, int]:
    """Evalúa señales de impacto. Devuelve dict con puntos por categoría (0-máx)."""
    impact_scores = {}
    max_points = {
        "victimas_masivas": 30,
        "poblacion_afectada": 20,
        "consecuencias_economicas": 15,
        "consecuencias_institucionales": 15,
        "alcance_geopolitico": 20,
        "consecuencias_medioambientales": 15,
        "relevancia_cientifica": 20,
        "trascendencia": 10,
    }
    for signal, patterns in IMPACT_SIGNALS.items():
        count = _match_patterns(texto, patterns)
        points = min(count * 10, max_points.get(signal, 10))
        if points > 0:
            impact_scores[signal] = points
    return impact_scores


def aggregate_impact_to_categories(impact_scores: Dict[str, int], event_types: List[str], texto: str) -> Dict[str, int]:
    """Agrega señales de impacto a las 5 categorías principales del score editorial."""
    mapping = {
        "impacto_humano": ["victimas_masivas", "poblacion_afectada"],
        "geopolítica": ["alcance_geopolitico", "consecuencias_institucionales"],
        "importancia": ["trascendencia", "consecuencias_economicas", "consecuencias_medioambientales", "relevancia_cientifica"],
        "científico/ambiental": ["relevancia_cientifica", "consecuencias_medioambientales"],
        "alcance": ["alcance_geopolitico", "poblacion_afectada"],
    }
    result = {cat: 0 for cat in mapping}
    for cat, signals in mapping.items():
        total = sum(impact_scores.get(s, 0) for s in signals)
        result[cat] = min(total, WEIGHTS.get(cat, 10))
    
    # Bonus por tipo de evento mayor validado (usa nombres de SEÑALES, no categorías)
    # CON GUARDS: bonificaciones solo si hay evidencia contextual real
    major_events = {
        "conflicto_internacional": {"alcance_geopolitico": 15, "trascendencia": 10, "consecuencias_institucionales": 5},
        "crisis_institucional": {"alcance_geopolitico": 10, "trascendencia": 15, "consecuencias_institucionales": 10},
        "reforma_legislativa": {"trascendencia": 15, "consecuencias_institucionales": 10},
        "decision_politica": {"trascendencia": 10, "consecuencias_institucionales": 10, "poblacion_afectada": 10},
        "catastrofe_natural": {"victimas_masivas": 15, "trascendencia": 15, "poblacion_afectada": 10},
        "crisis_humanitaria": {"victimas_masivas": 15, "poblacion_afectada": 15, "alcance_geopolitico": 10},
        "crisis_medioambiental": {"trascendencia": 10, "consecuencias_medioambientales": 20, "alcance_geopolitico": 10, "relevancia_cientifica": 10},
        "descubrimiento_cientifico": {"relevancia_cientifica": 15, "trascendencia": 10, "consecuencias_medioambientales": 10},
        "avance_tecnologico": {"relevancia_cientifica": 15, "trascendencia": 10, "consecuencias_medioambientales": 10},
        "deporte_historico": {"trascendencia": 15, "relevancia_cientifica": 15, "consecuencias_medioambientales": 5},
    }
    
    for event, bonuses in major_events.items():
        if event in event_types:
            # GUARD: catastrofe_natural solo si hay contexto real de catástrofe
            if event == "catastrofe_natural" and not _has_real_catastrophe_context(texto):
                continue  # No bonus - "inundación" sola no basta
            
            # GUARD: avance_tecnologico solo si hay validación científica O hito técnico específico
            if event == "avance_tecnologico":
                has_scientific_validation = impact_scores.get("relevancia_cientifica", 0) > 0
                has_tech_milestone = _has_tech_milestone(texto)
                if not (has_scientific_validation or has_tech_milestone):
                    continue  # No bonus - "batería" sola no basta
            
            for signal, bonus in bonuses.items():
                if signal in impact_scores:
                    impact_scores[signal] = min(impact_scores[signal] + bonus, 30)
                else:
                    impact_scores[signal] = bonus
    
    # Recalculate after bonuses
    result = {cat: 0 for cat in mapping}
    for cat, signals in mapping.items():
        total = sum(impact_scores.get(s, 0) for s in signals)
        result[cat] = min(total, WEIGHTS.get(cat, 10))
    return result


# ============================================================================
# C. EDITORIAL FILTERS (Penalties)
# ============================================================================

def apply_editorial_filters(texto: str, event_types: List[str], category_scores: Dict[str, int], commercial_nature: str, external_validation: bool) -> Tuple[Dict[str, int], List[str]]:
    """Aplica filtros editoriales (penalizaciones). Devuelve scores ajustados y lista de filtros activados."""
    adjusted = category_scores.copy()
    activated_filters = []
    
    for filter_name, patterns in FILTER_PATTERNS.items():
        count = _match_patterns(texto, patterns)
        if count == 0:
            continue
        
        if filter_name == "politica_rutinaria":
            high_relevance = any(e in event_types for e in [
                "crisis_institucional", "reforma_legislativa", "conflicto_internacional",
                "catastrofe_natural", "crisis_humanitaria"
            ])
            if not high_relevance:
                for cat in adjusted:
                    adjusted[cat] = max(0, adjusted[cat] - 15)
                activated_filters.append("politica_rutinaria")
        
        elif filter_name == "deporte_ordinario":
            if "deporte_historico" not in event_types:
                for cat in adjusted:
                    adjusted[cat] = max(0, adjusted[cat] - 20)
                activated_filters.append("deporte_ordinario")
        
        elif filter_name == "famosos_cotilleo":
            for cat in adjusted:
                adjusted[cat] = max(0, adjusted[cat] - 25)
            activated_filters.append("famosos_cotilleo")
        
        elif filter_name == "curiosidad_trivial":
            for cat in adjusted:
                adjusted[cat] = max(0, adjusted[cat] - 20)
            activated_filters.append("curiosidad_trivial")
        
        elif filter_name == "publicidad":
            for cat in adjusted:
                adjusted[cat] = max(0, adjusted[cat] - 30)
            activated_filters.append("publicidad")
        
        elif filter_name == "anuncio_comercial_filtro":
            has_validation = any(e in event_types for e in ["descubrimiento_cientifico", "avance_tecnologico"])
            if not has_validation:
                adjusted["científico/ambiental"] = max(0, adjusted["científico/ambiental"] - 15)
                adjusted["importancia"] = max(0, adjusted["importancia"] - 10)
                activated_filters.append("anuncio_comercial")
    
    # NEW: Filtro veto para contenido promocional sin validación externa
    if commercial_nature == "PROMOCIONAL" and not external_validation:
        for cat in adjusted:
            adjusted[cat] = 0
        activated_filters.append("contenido_promocional_sin_validacion")
    
    # NEW: Penalización suave para AMBIGUO (no veto, solo -10 pts)
    if commercial_nature == "AMBIGUO":
        for cat in adjusted:
            adjusted[cat] = max(0, adjusted[cat] - 10)
        if "ambiguo_sin_validacion" not in activated_filters:
            activated_filters.append("ambiguo_sin_validacion")
    
    return adjusted, activated_filters


# ============================================================================
# GEOGRAPHIC SCOPE (based on context, not toponyms)
# ============================================================================

def assess_geographic_scope(texto: str, event_types: List[str]) -> int:
    """Evalúa alcance geográfico por CONTEXTO, no por mención de toponimios."""
    scope_scores = {}
    for scope, patterns in GEOGRAPHIC_SCOPE_PATTERNS.items():
        count = _match_patterns(texto, patterns)
        scope_scores[scope] = count
    
    if scope_scores.get("global", 0) > 0:
        return 10
    if scope_scores.get("internacional", 0) > 0:
        return 8
    if scope_scores.get("nacional", 0) > 0:
        return 5
    if scope_scores.get("local", 0) > 0:
        return 2
    
    # Fallback: inferir desde tipo de evento
    if any(e in event_types for e in ["conflicto_internacional", "crisis_humanitaria", "crisis_medioambiental"]):
        return 8
    if any(e in event_types for e in ["reforma_legislativa", "crisis_institucional", "catastrofe_natural"]):
        return 5
    if any(e in event_types for e in ["politica_rutinaria", "deporte_ordinario", "curiosidad_trivial"]):
        return 1
    
    return 0


# ============================================================================
# RECENCY
# ============================================================================

def assess_recency(texto: str) -> int:
    """Evalúa actualidad (0-5)."""
    count = _match_patterns(texto, RECENCY_PATTERNS)
    return min(count * 2, 5)


# ============================================================================
# D. SCORING & DECISION
# ============================================================================

def compute_final_score(category_scores: Dict[str, int], geo_score: int, recency_score: int) -> int:
    """Calcula score final 0-100."""
    total = sum(category_scores.values()) + geo_score + recency_score
    return max(0, min(100, total))


def determine_category(category_scores: Dict[str, int], geo_score: int) -> str:
    """Determina categoría principal por score más alto."""
    all_scores = category_scores.copy()
    all_scores["alcance"] = geo_score
    if not all_scores:
        return "noticias"
    return max(all_scores.items(), key=lambda x: (x[1], x[0]))[0]


def make_decision(score: int, event_types: List[str], activated_filters: List[str], tema: str, commercial_nature: str = "INFORMATIVO") -> Tuple[str, str]:
    """Determina decisión editorial y justificación."""
    # VETO AUTOMÁTICO por naturaleza comercial inequívoca
    if commercial_nature in ("PUBLICITARIO", "PATROCINADO"):
        return "descartar", f"Score editorial {score}: naturaleza {commercial_nature.lower()} detectada."
    
    # Vetos por filtros activados (existentes + nuevo)
    veto_filters = ["publicidad", "famosos_cotilleo", "curiosidad_trivial", "contenido_promocional_sin_validacion"]
    if any(f in activated_filters for f in veto_filters):
        veto_filter = next(f for f in activated_filters if f in veto_filters)
        return "descartar", f"Score editorial {score}: contenido filtrado por {veto_filter}."
    
    if "politica_rutinaria" in activated_filters and not any(e in event_types for e in [
        "crisis_institucional", "reforma_legislativa", "conflicto_internacional",
        "catastrofe_natural", "crisis_humanitaria"
    ]):
        return "descartar", f"Score editorial {score}: política rutinaria sin relevancia extraordinaria."
    
    if "deporte_ordinario" in activated_filters and "deporte_historico" not in event_types:
        return "descartar", f"Score editorial {score}: deporte ordinario sin relevancia global."
    
    if "anuncio_comercial" in activated_filters:
        # Solo fallback si el score está en rango medio; si es muy bajo, descartar
        if score > THRESHOLD_DESCARTAR:
            return "fallback", f"Score editorial {score}: anuncio comercial sin validación científica/tecnológica independiente."
        # Si score <= THRESHOLD_DESCARTAR, dejar que la lógica normal lo descarte
    
    if score >= THRESHOLD_ADMITIR:
        return "admitir", f"Score editorial {score}: relevancia editorial alta."
    elif score <= THRESHOLD_DESCARTAR:
        return "descartar", f"Score editorial {score}: relevancia editorial insuficiente."
    else:
        return "fallback", f"Score editorial {score}: relevancia media; requiere revisión editorial."


# ============================================================================
# MAIN FUNCTION
# ============================================================================

def compute_editorial_score(
    title: str,
    desc: str,
    tema: str,
    *,
    weights: Optional[dict[str, int]] = None,
    include_penalty: bool = True,
) -> dict[str, Any]:
    """Evalúa la relevancia editorial de una noticia.

    Produce un diccionario con:
        - editorial_score: int 0-100 (puntuación compuesta)
        - editorial_category: str (categoría principal detectada)
        - editorial_decision: str ("admitir", "descartar", "fallback")
        - justification: str (explicación breve)
        - confidence: float (confianza en la decisión, 0.0-1.0)
        - event_types: list[str] (tipos de acontecimiento detectados)
        - activated_filters: list[str] (filtros editoriales aplicados)
        - commercial_nature: str ("INFORMATIVO" | "PROMOCIONAL" | "PUBLICITARIO" | "PATROCINADO" | "AMBIGUO")
        - commercial_confidence: float (0.0-1.0)
        - external_validation: bool (True si detectó validación científica/tecnológica)
        - veto_reason: str | None (razón del veto si decision="descartar" por veto comercial)

    La función es 100% determinista, sin llamadas a LLM ni IO.
    """
    global WEIGHTS
    if weights:
        WEIGHTS = weights
    
    texto = f"{title} {desc}".lower()
    
    # A. Detección del acontecimiento
    event_types = detect_event_types(texto)
    
    # NEW: Clasificación de naturaleza comercial
    commercial_nature, commercial_confidence, external_validation = classify_commercial_nature(texto, event_types)
    
    # B. Evaluación del impacto
    impact_scores = assess_impact(texto, event_types)
    category_scores = aggregate_impact_to_categories(impact_scores, event_types, texto)
    
    # C. Filtros editoriales (penalizaciones)
    if include_penalty:
        category_scores, activated_filters = apply_editorial_filters(texto, event_types, category_scores, commercial_nature, external_validation)
    else:
        activated_filters = []
    
    # Alcance geográfico (por contexto, no toponimios)
    geo_score = assess_geographic_scope(texto, event_types)
    
    # Actualidad
    recency_score = assess_recency(texto)
    
    # D. Puntuación y decisión
    editorial_score = compute_final_score(category_scores, geo_score, recency_score)
    editorial_category = determine_category(category_scores, geo_score)
    editorial_decision, justification = make_decision(editorial_score, event_types, activated_filters, tema, commercial_nature)
    confidence = round(editorial_score / 100.0, 2)
    
    # Determinar veto_reason si aplica
    veto_reason = None
    if editorial_decision == "descartar":
        if commercial_nature in ("PUBLICITARIO", "PATROCINADO"):
            veto_reason = f"naturaleza_{commercial_nature.lower()}"
        elif "contenido_promocional_sin_validacion" in activated_filters:
            veto_reason = "contenido_promocional_sin_validacion"
        elif "publicidad" in activated_filters:
            veto_reason = "publicidad"
        elif "famosos_cotilleo" in activated_filters:
            veto_reason = "famosos_cotilleo"
        elif "curiosidad_trivial" in activated_filters:
            veto_reason = "curiosidad_trivial"
    
    result: dict[str, Any] = {
        "editorial_score": editorial_score,
        "editorial_category": editorial_category,
        "editorial_decision": editorial_decision,
        "justification": justification,
        "confidence": confidence,
        "event_types": event_types,
        "activated_filters": activated_filters,
        "commercial_nature": commercial_nature,
        "commercial_confidence": commercial_confidence,
        "external_validation": external_validation,
        "veto_reason": veto_reason,
    }
    return result


# ============================================================================
# PATTERN EXPORTS (for test compatibility)
# ============================================================================

# Export flat pattern lists for backward compatibility with tests
IMPACTO_HUMANO_PATTERNS: list[str] = IMPACT_SIGNALS["victimas_masivas"] + IMPACT_SIGNALS["poblacion_afectada"]
GEOPOLITICA_PATTERNS: list[str] = IMPACT_SIGNALS["alcance_geopolitico"] + IMPACT_SIGNALS["consecuencias_institucionales"]
CIENTIFICO_AMBIENTAL_PATTERNS: list[str] = IMPACT_SIGNALS["relevancia_cientifica"] + IMPACT_SIGNALS["consecuencias_medioambientales"]