"""Figuras de las pruebas: la IA entrega datos y el servidor dibuja el SVG.

Igual que en visuales.py y ficha.py, el modelo nunca entrega HTML, SVG ni URL. Cada
pregunta puede traer:
- "figuras": hasta 3 dibujos para el enunciado:
    {"tipo": "cubos", "alturas": [[...], ...]}   construcción con cubos iguales
    {"tipo": "vistas", "vistas": [{"rotulo": str, "celdas": ["#..", ...]}]}
    {"tipo": "cuerpo", "forma": str, "medidas": {"largo": str, "ancho": str, "alto": str}}
- "dibujos_alternativas" (selección): 4 dibujos en celdas, paralelos a "alternativas".
- "cuadriculas" (desarrollo): hasta 3 cuadrículas rotuladas donde el estudiante dibuja.
- "escala" (desarrollo): por ejemplo "1 cuadradito = 6 cm".
"""
import re

from django.utils.html import escape

MAX_FIGURAS = 3
MAX_LADO_CUBOS = 4
MAX_ALTURA_CUBOS = 5
MAX_LADO_VISTA = 6
MAX_VISTAS = 4
MAX_CUADRICULAS = 3
FORMAS = {'caja': 'Caja', 'cubo': 'Cubo', 'prisma_triangular': 'Prisma triangular', 'cilindro': 'Cilindro',
          'cono': 'Cono', 'piramide': 'Pirámide', 'esfera': 'Esfera'}
_FIGURA_TEXTO = re.compile(r'\s*\[(?:Figura|Imagen|Dibujo)\s*:[^\]]*\]', re.IGNORECASE)
_NUMERO_CRITERIO = re.compile(r'^\s*P\s*\d+\s*[·.:\-–—]\s*', re.IGNORECASE)

TRAZO = '#2f4f40'
CARA_FRENTE, CARA_ARRIBA, CARA_LADO = '#cfe3d8', '#eef6f1', '#a9c7b6'


# ------------------------------------------------------------ validación

def _texto(valor, largo):
    return re.sub(r'\s+', ' ', str(valor or '')).strip()[:largo]


def _entero(valor, minimo, maximo):
    try:
        numero = int(valor)
    except (TypeError, ValueError):
        return None
    return numero if minimo <= numero <= maximo else None


def validar_celdas(celdas):
    """Filas de arriba hacia abajo con '#' (pintado) y '.' (vacío). None si no es un dibujo usable."""
    if not isinstance(celdas, list) or not 1 <= len(celdas) <= MAX_LADO_VISTA:
        return None
    filas = [re.sub(r'[^#.]', '.', str(f).strip().replace('X', '#').replace('x', '#').replace('1', '#'))
             for f in celdas]
    ancho = max(len(f) for f in filas)
    if not 1 <= ancho <= MAX_LADO_VISTA or not any('#' in f for f in filas):
        return None
    return [f.ljust(ancho, '.') for f in filas]


def _validar_figura(figura):
    if not isinstance(figura, dict):
        return None
    tipo = figura.get('tipo')
    if tipo == 'cubos':
        alturas = figura.get('alturas')
        if not isinstance(alturas, list) or not 1 <= len(alturas) <= MAX_LADO_CUBOS:
            return None
        filas = []
        for fila in alturas:
            if not isinstance(fila, list) or not 1 <= len(fila) <= MAX_LADO_CUBOS:
                return None
            valores = [_entero(v, 0, MAX_ALTURA_CUBOS) for v in fila]
            if None in valores:
                return None
            filas.append(valores)
        ancho = max(len(f) for f in filas)
        filas = [f + [0] * (ancho - len(f)) for f in filas]
        if not any(any(f) for f in filas):
            return None
        return {'tipo': 'cubos', 'alturas': filas}
    if tipo == 'vistas':
        vistas = []
        for vista in (figura.get('vistas') or [])[:MAX_VISTAS]:
            if isinstance(vista, dict) and (celdas := validar_celdas(vista.get('celdas'))):
                vistas.append({'rotulo': _texto(vista.get('rotulo'), 24), 'celdas': celdas})
        return {'tipo': 'vistas', 'vistas': vistas,
                'escala': _texto(figura.get('escala'), 40)} if vistas else None
    if tipo == 'cuerpo':
        forma = str(figura.get('forma') or '').strip().lower()
        if forma not in FORMAS:
            return None
        medidas = figura.get('medidas') if isinstance(figura.get('medidas'), dict) else {}
        return {'tipo': 'cuerpo', 'forma': forma,
                'medidas': {k: _texto(medidas.get(k), 16) for k in ('largo', 'ancho', 'alto') if medidas.get(k)}}
    return None


def validar_figuras(figuras):
    if not isinstance(figuras, list):
        return []
    return [f for f in (_validar_figura(x) for x in figuras[:MAX_FIGURAS]) if f]


def validar_cuadriculas(cuadriculas):
    resultado = []
    for c in (cuadriculas if isinstance(cuadriculas, list) else [])[:MAX_CUADRICULAS]:
        if not isinstance(c, dict):
            continue
        columnas, filas = _entero(c.get('columnas'), 2, 10), _entero(c.get('filas'), 2, 10)
        if columnas and filas:
            resultado.append({'rotulo': _texto(c.get('rotulo'), 24), 'columnas': columnas, 'filas': filas})
    return resultado


def validar_dibujos_alternativas(dibujos):
    if not isinstance(dibujos, list) or len(dibujos) != 4:
        return []
    validos = [validar_celdas(d) for d in dibujos]
    return validos if all(validos) else []


def completar_pregunta(pregunta, original):
    """Agrega a una pregunta ya validada sus figuras, cuadrículas y dibujos de alternativas."""
    figuras = validar_figuras(original.get('figuras'))
    if figuras:
        pregunta['figuras'] = figuras
    if pregunta.get('tipo') == 'desarrollo':
        cuadriculas = validar_cuadriculas(original.get('cuadriculas'))
        if cuadriculas:
            pregunta['cuadriculas'] = cuadriculas
            if escala := _texto(original.get('escala'), 40):
                pregunta['escala'] = escala
    else:
        dibujos = validar_dibujos_alternativas(original.get('dibujos_alternativas'))
        if dibujos:
            pregunta['dibujos_alternativas'] = dibujos
    if figuras or pregunta.get('cuadriculas') or pregunta.get('dibujos_alternativas'):
        # El dibujo real reemplaza la descripción entre corchetes que algunos modelos agregan.
        pregunta['enunciado'] = _FIGURA_TEXTO.sub('', pregunta['enunciado']).strip()
    return pregunta


def tiene_figura_pendiente(pregunta):
    """True si el enunciado describe un dibujo entre corchetes que el sistema no dibujó."""
    return bool(_FIGURA_TEXTO.search(pregunta.get('enunciado', '')))


def sin_numero_pregunta(nombre):
    """'P5 · Dibujos de las vistas' -> 'Dibujos de las vistas' (el número lo agrega la plantilla)."""
    return _NUMERO_CRITERIO.sub('', str(nombre or '')).strip() or str(nombre or '')


# ------------------------------------------------------------ vistas calculadas

def vistas_de_cubos(alturas):
    """Vistas desde el frente, arriba y lado derecho de una construcción de cubos.

    alturas: filas desde el fondo (primera) hasta el frente (última), de izquierda a derecha.
    """
    profundidad, ancho = len(alturas), len(alturas[0])
    alto = max(max(f) for f in alturas)
    frente_col = [max(alturas[y][x] for y in range(profundidad)) for x in range(ancho)]
    lado_col = [max(alturas[y]) for y in reversed(range(profundidad))]  # desde la derecha, el frente queda a la izquierda
    def silueta(columnas):
        return [''.join('#' if h > fila else '.' for h in columnas) for fila in reversed(range(alto))]
    return [
        {'rotulo': 'Frente', 'celdas': silueta(frente_col)},
        {'rotulo': 'Arriba', 'celdas': [''.join('#' if h else '.' for h in fila) for fila in alturas]},
        {'rotulo': 'Lado derecho', 'celdas': silueta(lado_col)},
    ]


def total_cubos(alturas):
    return sum(sum(f) for f in alturas)


# ------------------------------------------------------------ dibujo SVG

def _poligono(puntos, relleno):
    return (f'<polygon points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in puntos)}" '
            f'fill="{relleno}" stroke="{TRAZO}" stroke-width="1.2" stroke-linejoin="round"/>')


def _flecha_frente(cx, y):
    return (f'<g><line x1="{cx:.1f}" y1="{y + 26:.1f}" x2="{cx:.1f}" y2="{y + 6:.1f}" stroke="{TRAZO}" stroke-width="1.6"/>'
            f'<polygon points="{cx - 5:.1f},{y + 12:.1f} {cx + 5:.1f},{y + 12:.1f} {cx:.1f},{y + 4:.1f}" fill="{TRAZO}"/>'
            f'<text x="{cx:.1f}" y="{y + 38:.1f}" text-anchor="middle" font-size="11" fill="{TRAZO}">Frente</text></g>')


def _svg(ancho, alto, contenido, etiqueta):
    return (f'<svg class="figura-prueba" role="img" aria-label="{escape(etiqueta)}" viewBox="0 0 {ancho:.0f} {alto:.0f}" '
            f'width="{ancho:.0f}" height="{alto:.0f}" xmlns="http://www.w3.org/2000/svg" '
            f'font-family="DejaVu Sans, sans-serif">{contenido}</svg>')


def svg_cubos(alturas, lado=30):
    """Proyección caballera: caras del frente como cuadrados y profundidad hacia arriba a la derecha."""
    profundidad, ancho = len(alturas), len(alturas[0])
    alto = max(max(f) for f in alturas)
    dx, dy = lado * 0.5, lado * 0.42
    margen = 8
    base_y = margen + alto * lado + profundidad * dy
    ancho_svg = margen * 2 + ancho * lado + profundidad * dx
    alto_svg = base_y + margen + 42

    def punto(x, y, z):  # y = filas hacia el fondo desde el frente
        return margen + x * lado + y * dx, base_y - z * lado - y * dy

    partes = []
    for fila in range(profundidad):  # la primera fila es el fondo
        y = profundidad - 1 - fila
        for x in range(ancho):
            for z in range(alturas[fila][x]):
                p = lambda a, b, c: punto(x + a, y + b, z + c)
                partes.append(_poligono([p(0, 0, 0), p(1, 0, 0), p(1, 0, 1), p(0, 0, 1)], CARA_FRENTE))
                partes.append(_poligono([p(0, 0, 1), p(1, 0, 1), p(1, 1, 1), p(0, 1, 1)], CARA_ARRIBA))
                partes.append(_poligono([p(1, 0, 0), p(1, 1, 0), p(1, 1, 1), p(1, 0, 1)], CARA_LADO))
    partes.append(_flecha_frente(margen + ancho * lado / 2, base_y))
    return _svg(ancho_svg, alto_svg, ''.join(partes), f'Construcción de {total_cubos(alturas)} cubos')


def svg_celdas(celdas, lado=16, rotulo=''):
    filas, columnas = len(celdas), len(celdas[0])
    margen = 2
    alto_rotulo = 16 if rotulo else 0
    ancho_dibujo = columnas * lado
    # El rótulo ("Lado derecho") puede ser más ancho que un dibujo angosto: se centra el dibujo.
    ancho = max(ancho_dibujo, len(rotulo) * 6.6) + margen * 2
    x0 = (ancho - ancho_dibujo) / 2
    partes = []
    for i, fila in enumerate(celdas):
        for j, celda in enumerate(fila):
            relleno = CARA_FRENTE if celda == '#' else '#ffffff'
            borde = TRAZO if celda == '#' else '#b8c4bd'
            partes.append(f'<rect x="{x0 + j * lado:.1f}" y="{margen + i * lado}" width="{lado}" height="{lado}" '
                          f'fill="{relleno}" stroke="{borde}" stroke-width="{1.3 if celda == "#" else 0.7}"/>')
    if rotulo:
        partes.append(f'<text x="{ancho / 2:.1f}" y="{margen * 2 + filas * lado + 12}" '
                      f'text-anchor="middle" font-size="11" fill="{TRAZO}">{escape(rotulo)}</text>')
    return _svg(ancho, margen * 2 + filas * lado + alto_rotulo, ''.join(partes), rotulo or 'Dibujo en cuadrícula')


def _numero(texto, predeterminado):
    m = re.search(r'\d+(?:[.,]\d+)?', str(texto or ''))
    return float(m.group().replace(',', '.')) if m else predeterminado


def svg_cuerpo(forma, medidas):
    largo, ancho, alto = (_numero(medidas.get('largo'), 3), _numero(medidas.get('ancho'), 2),
                          _numero(medidas.get('alto'), 2))
    if forma in ('cubo', 'esfera'):
        largo = ancho = alto = 1
    mayor = max(largo, ancho * 0.6, alto) or 1
    escala = 120 / mayor
    L, A, H = max(largo * escala, 30), max(ancho * escala * 0.55, 18), max(alto * escala, 24)
    m = 34
    ox, oy = m, m + A * 0.8 + H
    dx, dy = A, A * 0.8
    partes = []
    etiquetas = []

    def P(x, y, z):  # x largo, y profundidad (0..1), z alto
        return ox + x + y * dx, oy - z - y * dy

    if forma in ('caja', 'cubo'):
        partes.append(_poligono([P(0, 0, 0), P(L, 0, 0), P(L, 0, H), P(0, 0, H)], CARA_FRENTE))
        partes.append(_poligono([P(0, 0, H), P(L, 0, H), P(L, 1, H), P(0, 1, H)], CARA_ARRIBA))
        partes.append(_poligono([P(L, 0, 0), P(L, 1, 0), P(L, 1, H), P(L, 0, H)], CARA_LADO))
    elif forma == 'prisma_triangular':
        partes.append(_poligono([P(L, 0, 0), P(L, 1, 0), P(L / 2, 1, H), P(L / 2, 0, H)], CARA_LADO))
        partes.append(_poligono([P(0, 0, 0), P(L, 0, 0), P(L / 2, 0, H)], CARA_FRENTE))
    elif forma == 'piramide':
        cima = P(L / 2, 0.5, H)
        partes.append(_poligono([P(L, 0, 0), P(L, 1, 0), cima], CARA_LADO))
        partes.append(_poligono([P(0, 0, 0), P(L, 0, 0), cima], CARA_FRENTE))
    elif forma in ('cilindro', 'cono'):
        cx, rx, ry = ox + L / 2 + dx / 2, L / 2, dy / 2
        base = oy - dy / 2
        if forma == 'cilindro':
            partes.append(f'<path d="M{cx - rx:.1f},{base - H:.1f} L{cx - rx:.1f},{base:.1f} A{rx:.1f},{ry:.1f} 0 0 0 '
                          f'{cx + rx:.1f},{base:.1f} L{cx + rx:.1f},{base - H:.1f} Z" fill="{CARA_FRENTE}" stroke="{TRAZO}" stroke-width="1.2"/>')
            partes.append(f'<ellipse cx="{cx:.1f}" cy="{base - H:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" fill="{CARA_ARRIBA}" stroke="{TRAZO}" stroke-width="1.2"/>')
        else:
            partes.append(f'<path d="M{cx - rx:.1f},{base:.1f} A{rx:.1f},{ry:.1f} 0 0 0 {cx + rx:.1f},{base:.1f} '
                          f'L{cx:.1f},{base - H:.1f} Z" fill="{CARA_FRENTE}" stroke="{TRAZO}" stroke-width="1.2"/>')
            partes.append(f'<path d="M{cx - rx:.1f},{base:.1f} A{rx:.1f},{ry:.1f} 0 0 1 {cx + rx:.1f},{base:.1f}" '
                          f'fill="none" stroke="{TRAZO}" stroke-width="0.8" stroke-dasharray="3 3"/>')
    elif forma == 'esfera':
        cx, cy, r = ox + 60, oy - 60, 60
        partes.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{CARA_FRENTE}" stroke="{TRAZO}" stroke-width="1.2"/>')
        partes.append(f'<ellipse cx="{cx}" cy="{cy}" rx="{r}" ry="{r * 0.28:.1f}" fill="none" stroke="{TRAZO}" stroke-width="0.8" stroke-dasharray="3 3"/>')
        L, H = 120, 120

    def rotulo(x, y, texto, ancla='middle'):
        etiquetas.append(f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{ancla}" font-size="11" fill="{TRAZO}">'
                         f'{escape(texto)}</text>')
    if forma != 'esfera':
        if medidas.get('largo'):
            rotulo(ox + L / 2, oy + 14, medidas['largo'])
        if medidas.get('alto'):
            rotulo(ox - 5, oy - H / 2, medidas['alto'], 'end')
        if medidas.get('ancho') and forma not in ('cilindro', 'cono'):
            x, y = P(L, 0.5, 0)
            rotulo(x + 6, y + 6, medidas['ancho'], 'start')
    elif medidas.get('alto') or medidas.get('largo'):
        rotulo(ox + 60, oy + 14, medidas.get('alto') or medidas.get('largo'))
    ancho_svg = ox + L + dx + 70
    alto_svg = oy + 20 + 42
    partes.append(_flecha_frente(ox + L / 2, oy + 16))
    return _svg(ancho_svg, alto_svg, ''.join(partes + etiquetas), FORMAS[forma])


def svg_figura(figura):
    if figura['tipo'] == 'cubos':
        return svg_cubos(figura['alturas'])
    if figura['tipo'] == 'cuerpo':
        return svg_cuerpo(figura['forma'], figura.get('medidas', {}))
    return ''.join(svg_celdas(v['celdas'], rotulo=v['rotulo']) for v in figura['vistas'])


def svg_cuadricula(columnas, filas, rotulo='', lado=21):
    """Cuadrícula vacía para dibujar (lado en px; en el PDF ~5,5 mm por cuadradito)."""
    return svg_celdas(['.' * columnas] * filas, lado=lado, rotulo=rotulo)
