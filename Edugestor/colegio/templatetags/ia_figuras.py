"""Dibujo de figuras de prueba en plantillas (el SVG lo arma el servidor desde datos validados)."""
import json

from django import template
from django.utils.html import escape, format_html_join
from django.utils.safestring import mark_safe

from colegio.ia import figuras_prueba as fp

register = template.Library()


@register.simple_tag
def figuras_pregunta(pregunta, version='estudiante'):
    """Figuras del enunciado. En la pauta docente agrega las vistas correctas de cada construcción."""
    partes = []
    for figura in fp.validar_figuras(pregunta.get('figuras')):
        dibujo = fp.svg_figura(figura)
        escala = f'<p class="figura-escala">Escala: {escape(figura["escala"])}</p>' if figura.get('escala') else ''
        partes.append(f'<div class="figura-pregunta figura-{figura["tipo"]}">{dibujo}{escala}</div>')
        if version == 'docente' and figura['tipo'] == 'cubos':
            vistas = ''.join(fp.svg_celdas(v['celdas'], lado=12, rotulo=v['rotulo'])
                             for v in fp.vistas_de_cubos(figura['alturas']))
            partes.append(f'<div class="figura-pauta"><strong>Vistas correctas (calculadas por el sistema) · '
                          f'{fp.total_cubos(figura["alturas"])} cubos:</strong><div>{vistas}</div></div>')
    return mark_safe(f'<div class="figuras-pregunta">{"".join(partes)}</div>') if partes else ''


@register.simple_tag
def dibujo_alternativa(pregunta, indice):
    dibujos = fp.validar_dibujos_alternativas(pregunta.get('dibujos_alternativas'))
    if not dibujos:
        return ''
    return mark_safe(f'<span class="dibujo-alternativa">{fp.svg_celdas(dibujos[indice], lado=17)}</span>')


@register.simple_tag
def cuadriculas_pregunta(pregunta):
    cuadriculas = fp.validar_cuadriculas(pregunta.get('cuadriculas'))
    if not cuadriculas:
        return ''
    dibujos = ''.join(f'<div class="cuadricula-rotulada">{fp.svg_cuadricula(c["columnas"], c["filas"], c["rotulo"])}</div>'
                      for c in cuadriculas)
    escala = (format_html_join('', '<p class="figura-escala">Escala: {}</p>', [(pregunta['escala'],)])
              if pregunta.get('escala') else '')
    return mark_safe(f'<div class="cuadriculas-pregunta">{dibujos}</div>{escala}')


@register.filter
def sin_numero(nombre):
    return fp.sin_numero_pregunta(nombre)


@register.filter
def figura_pendiente(pregunta):
    return fp.tiene_figura_pendiente(pregunta)


@register.filter
def datos_figuras(pregunta):
    """JSON con los datos de dibujo de una pregunta, para conservarlos al guardar el editor."""
    claves = ('figuras', 'dibujos_alternativas', 'cuadriculas', 'escala')
    datos = {k: pregunta[k] for k in claves if pregunta.get(k)}
    return json.dumps(datos, ensure_ascii=False) if datos else ''
