from src.news.domain.services.compute_editorial_score import compute_editorial_score

# Run each test case and print results
test_cases = [
    ('rango_0_100_1', 'Hola mundo', 'Mundo hola', 'Noticias'),
    ('rango_0_100_2', 'Guerra entre naciones deja cientos de muertos', 'Conflicto armado en region fronteriza', 'Geopolitica'),
    ('det_minimo', 'Noticias locales del dia', 'Hecho occurrado en el pueblo', 'Sociedad'),
    ('alto_geopolitica', 'Guerra comercial entre EUA y China afecta mercados globales', 'Nuevas tarifas y represalias economicas entre las mayores potencias', 'Geopolitica'),
    ('cientifico', 'Cientificos discovers nueva cura para el cancer', 'Estudio clinico muestra resultados prometedores en fase III', 'Ciencia'),
    ('categoria_geo', 'Guerra entre Rusia y Ucrania se intensifica', 'Ofensiva militar en el este del pais', 'Politics'),
    ('categoria_impacto', 'Terremoto deja mil muertos en zona rural', 'Desastre natural afecta a toda la region', 'Noticias'),
    ('categoria_cien', 'Nuevo estudio revela efecto del cambio climatico en oceanos', 'Investigacion demueve comunidad cientifica internacional', 'Science'),
    ('decision_alta', 'Guerra nuclear escalada: OTAN y Rusia en confronto directo', 'Misiles lanzados y alerta global en multiples frentes', 'Geopolitica'),
    ('decision_deport', 'Resultado liga local: equipo A gana 2-1 al equipo B', 'Partido correspondiente a la jornada 5 de la liga regional', 'Deportes'),
]

for name, title, desc, tema in test_cases:
    r = compute_editorial_score(title, desc, tema, include_penalty=True)
    score = r['editorial_score']
    category = r['editorial_category']
    decision = r['editorial_decision']
    
    if name == 'decision_deport' or name == 'decision_alta':
        # Re-run with include_penalty=False for fallback test
        pass
    
    print(f'{name}: score={score}, category={category}, decision={decision}')