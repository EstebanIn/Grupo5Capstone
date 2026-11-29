"""

Vistas de los asistentes de IA: asistente docente y tutor del alumno.

"""


from functools import wraps
import uuid

from .ia.trabajos import crear_trabajo, respuesta_trabajo
from .ia.configuracion import valor


from django.contrib import messages

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator

from django.db.models import Avg, Count
from django.db import transaction
from .ia.pedagogia import revisar_rubrica

from django.shortcuts import get_object_or_404, redirect, render

from django.utils import timezone

from django.views.decorators.http import require_POST


from .ia import asistentes, dominio, rag, biblioteca

from .ia.formularios import (

    FormularioMaterial,

    FormularioPrueba,

    FormularioRevision,

    FormularioRubrica,

    FormularioTutor,

)

from .ia.proveedor import ErrorIA, proveedor_activo
from .ia.ejecucion import anotar, anotar_fuentes

from .ia.tutor.tutor_service import responder_con_rag

from .models import Alumno, CorreccionPrueba, Docente, Evaluacion, InstrumentoIA, Nota

from .views import redireccionar_por_rol


def solo_rol(tipo_usuario):

    def decorador(vista):

        @wraps(vista)

        @login_required

        def envoltura(request, *args, **kwargs):

            if request.user.tipo_usuario != tipo_usuario:

                return redireccionar_por_rol(request.user)

            return vista(request, *args, **kwargs)

        return envoltura

    return decorador


def _contexto_base(request, **extra):

    return {"modo_simulado": proveedor_activo() == "simulado",
            "idempotencia": str(uuid.uuid4()), "ia_modelo": valor(proveedor_activo(), 'model') or proveedor_activo(), **extra}


# ============================================================

# ASISTENTE DOCENTE

# ============================================================

@solo_rol("DOCENTE")

def asistente_docente(request):
    from .ia.trabajos import limpiar
    limpiar()


    docente = get_object_or_404(Docente, usuario=request.user)

    instrumentos = InstrumentoIA.objects.filter(docente=docente).select_related("carga__curso", "carga__asignatura")

    aprobados = instrumentos.filter(estado=InstrumentoIA.ESTADO_APROBADO)


    return render(request, "colegio/ia/asistente_docente.html", _contexto_base(

        request,

        docente=docente,

        cobertura=_cobertura_docente(docente),
        total_generados=instrumentos.count(),

        total_aprobados=aprobados.count(),

        promedio_corregido=aprobados.aggregate(promedio=Avg("porcentaje_corregido"))["promedio"],

    ))


@solo_rol("DOCENTE")
def ia_documentos(request):
    docente = get_object_or_404(Docente, usuario=request.user)
    documentos = InstrumentoIA.objects.filter(docente=docente, institucion=request.institucion).select_related(
        "carga__curso", "carga__asignatura").order_by('-fecha_creacion', '-pk')
    pagina = Paginator(documentos, 15).get_page(request.GET.get('pagina'))
    return render(request, 'colegio/ia/documentos_docente.html', _contexto_base(
        request, docente=docente, pagina=pagina))


@solo_rol("DOCENTE")
def ia_operaciones(request):
    from .models import TrabajoIA
    docente = get_object_or_404(Docente, usuario=request.user)
    trabajos = TrabajoIA.objects.filter(usuario=request.user, institucion=request.institucion).order_by('-creado', '-pk')
    pagina = Paginator(trabajos, 20).get_page(request.GET.get('pagina'))
    return render(request, 'colegio/ia/operaciones_docente.html', _contexto_base(
        request, docente=docente, pagina=pagina))


def _crear_instrumento(request, *, formulario_clase, tipo, plantilla, generar):
    docente = get_object_or_404(Docente, usuario=request.user)
    inicial, extra = {}, {}
    if request.GET.get('trabajo'):
        from .models import TrabajoIA
        anterior = get_object_or_404(TrabajoIA, pk=request.GET['trabajo'], usuario=request.user,
                                    institucion=request.institucion, operacion=tipo.lower())
        inicial = anterior.parametros
        extra = {'ia_proveedor': anterior.proveedor, 'ia_modelo': anterior.modelo}
    formulario = formulario_clase(request.POST or None, docente=docente, initial=inicial)
    if request.method == 'POST' and formulario.is_valid():
        datos = {k: v.pk if k == 'carga' else v for k, v in formulario.cleaned_data.items()}
        try:
            trabajo = crear_trabajo(request, tipo.lower(), datos)
            return respuesta_trabajo(request, trabajo)
        except ErrorIA as error:
            messages.error(request, str(error))
    return render(request, plantilla, _contexto_base(request, docente=docente, form=formulario, **extra))


@solo_rol("DOCENTE")

def ia_crear_prueba(request):

    return _crear_instrumento(

        request, formulario_clase=FormularioPrueba, tipo=InstrumentoIA.TIPO_PRUEBA,

        plantilla="colegio/ia/crear_prueba.html",

        generar=_generar_prueba_con_rag,

    )


def _generar_prueba_con_rag(contexto, datos):
    return asistentes.crear_prueba(
        contexto, datos["objetivo"], datos["tema"], datos["cantidad"], datos["dificultad"],
        fragmentos=_fragmentos_docentes(contexto, datos),
        cantidad_desarrollo=datos.get("cantidad_desarrollo") or 0,
    )


@solo_rol("DOCENTE")

def ia_crear_rubrica(request):

    return _crear_instrumento(

        request, formulario_clase=FormularioRubrica, tipo=InstrumentoIA.TIPO_RUBRICA,

        plantilla="colegio/ia/crear_rubrica.html",

        generar=lambda contexto, d: asistentes.crear_rubrica(

            contexto, d["objetivo"], d["actividad"], d["criterios"], d["niveles"]),

    )


@solo_rol("DOCENTE")

def ia_crear_material(request):

    return _crear_instrumento(

        request, formulario_clase=FormularioMaterial, tipo=InstrumentoIA.TIPO_MATERIAL,

        plantilla="colegio/ia/crear_material.html",

        generar=lambda contexto, d: asistentes.crear_material(

            contexto, d["objetivo"], d["tema"], d["tipo"]),

    )


@solo_rol("DOCENTE")

def ia_revisar_prueba(request):
    docente = get_object_or_404(Docente, usuario=request.user)
    inicial, extra, prueba = {}, {}, None
    if request.GET.get('instrumento'):
        prueba = get_object_or_404(InstrumentoIA, pk=request.GET['instrumento'], docente=docente, tipo='PRUEBA')
        inicial = {'carga': prueba.carga, 'objetivo': prueba.objetivo,
                   'texto': asistentes.texto_de_prueba(prueba.contenido, con_pauta=True)}
    if request.GET.get('trabajo'):
        from .models import TrabajoIA
        anterior = get_object_or_404(TrabajoIA, pk=request.GET['trabajo'], usuario=request.user,
                                    institucion=request.institucion, operacion='revision')
        inicial = anterior.parametros
        extra = {'ia_proveedor': anterior.proveedor, 'ia_modelo': anterior.modelo}
    formulario = FormularioRevision(request.POST or None, docente=docente, initial=inicial)
    if request.method == 'POST' and formulario.is_valid():
        datos = {k: v.pk if k == 'carga' else v for k, v in formulario.cleaned_data.items()}
        try:
            # Vincular la prueba permite aplicar después las mejoras a una copia.
            vinculada = prueba if prueba and prueba.carga_id == datos['carga'] else None
            return respuesta_trabajo(request, crear_trabajo(request, 'revision', datos, instrumento=vinculada))
        except ErrorIA as error:
            messages.error(request, str(error))
    return render(request, 'colegio/ia/revisar_prueba.html', _contexto_base(
        request, docente=docente, form=formulario, revision=None, **extra))


def _fragmentos_docentes(contexto, d):
    """Fuentes para la IA: primero el OA oficial elegido (si hay) y luego la búsqueda en la biblioteca."""
    from .ia import curriculo
    oa = curriculo.objetivo(d['oa'], carga=d['carga']) if d.get('oa') else None
    fragmentos = []
    if proveedor_activo() in ('gemini', 'qwen'):
        fragmentos = biblioteca.recuperar(consulta='\n'.join((contexto['asignatura'], contexto['nivel'], d.get('objetivo', ''), d.get('actividad', d.get('tema', '')))),
            asignatura=contexto['asignatura'], ciclo=d['carga'].curso.ciclo, nivel=d['carga'].curso.nivel)
    if oa:
        # La lista completa de OA ya está en el catálogo y solo traería otros OA a la IA.
        lista = curriculo.paginas_lista(d['carga'])
        fragmentos = [curriculo.fragmento(oa)] + [f for f in fragmentos if f.get('pagina') not in lista]
    anotar_fuentes(fragmentos)
    return fragmentos


def _generar_rubrica_con_rag(contexto, d):
    return asistentes.crear_rubrica(contexto, d['objetivo'], d['actividad'], d['criterios'], d['niveles'],
                                  fragmentos=_fragmentos_docentes(contexto, d))


def _generar_material_con_rag(contexto, d):
    modo = d.get('contexto_curricular', 'curricular')
    if modo not in ('curricular', 'personalizado'):
        raise ErrorIA('Selecciona una opción válida para las fuentes del material.')
    if modo == 'personalizado':
        # Sin búsqueda en la biblioteca; si el docente eligió un OA oficial, su texto igual se entrega.
        from .ia import curriculo
        oa = curriculo.objetivo(d['oa'], carga=d['carga']) if d.get('oa') else None
        fragmentos = [curriculo.fragmento(oa)] if oa else []
        anotar_fuentes(fragmentos)
    else:
        fragmentos = _fragmentos_docentes(contexto, d)
        if proveedor_activo() in ('gemini', 'qwen') and not fragmentos:
            raise ErrorIA('No se recuperaron fuentes para esta asignatura y nivel. Indexa las fuentes o elige objetivo personalizado para continuar sin ellas.')
    return asistentes.crear_material(contexto, d['objetivo'], d['tema'], d['tipo'], fragmentos=fragmentos)


MAX_PREGUNTAS_PRUEBA = 25  # 20 de selección múltiple + 5 de desarrollo


def _dibujos_desde_post(post, i):
    """Figuras guardadas en el editor (campo oculto). Se vuelven a validar en validar_pregunta."""
    import json
    if post.get(f'p{i}_quitar_dibujos') or not post.get(f'p{i}_dibujos'):
        return {}
    try:
        datos = json.loads(post[f'p{i}_dibujos'])
    except ValueError:
        return {}
    claves = ('figuras', 'dibujos_alternativas', 'cuadriculas', 'escala')
    return {k: datos[k] for k in claves if isinstance(datos, dict) and k in datos}


def _pregunta_desde_post(post, i):
    return {**_pregunta_campos_post(post, i), **_dibujos_desde_post(post, i)}


def _pregunta_campos_post(post, i):
    if post.get(f'p{i}_tipo') == asistentes.TIPO_DESARROLLO:
        criterios = []
        for j, clave in enumerate(asistentes.CLAVES_DESARROLLO):
            clave = post.get(f'p{i}_c{j}_clave', clave)
            nombre = post.get(f'p{i}_c{j}_nombre', '').strip()
            if not nombre:
                continue  # el docente puede quitar un criterio dejando su nombre vacío
            criterios.append({'clave': clave, 'nombre': nombre,
                              'puntaje_maximo': post.get(f'p{i}_c{j}_puntaje', ''),
                              'descriptor': post.get(f'p{i}_c{j}_descriptor', '')})
        return {'tipo': asistentes.TIPO_DESARROLLO, 'enunciado': post.get(f'p{i}_enunciado', ''),
                'formula': post.get(f'p{i}_formula', ''),
                'desarrollo_esperado': post.get(f'p{i}_desarrollo_esperado', ''),
                'resultado': post.get(f'p{i}_resultado', ''),
                'explicacion': post.get(f'p{i}_explicacion', ''), 'criterios': criterios}
    correcta = post.get(f'p{i}_correcta', '0')
    return {'tipo': asistentes.TIPO_SELECCION, 'enunciado': post.get(f'p{i}_enunciado', ''),
            'alternativas': [post.get(f'p{i}_alt{j}', '') for j in range(4)],
            'correcta': int(correcta) if correcta in ('0', '1', '2', '3') else None,
            'explicacion': post.get(f'p{i}_explicacion', '')}


def _contenido_desde_post(tipo, post, *, validar=True, anterior=None):
    import re
    base = {'titulo': post.get('titulo', '').strip()[:200]}
    if tipo == 'PRUEBA':
        indices = sorted({int(m[1]) for k in post if (m := re.fullmatch(r'p(\d{1,2})_enunciado', k))})[:MAX_PREGUNTAS_PRUEBA]
        base.update(instrucciones=post.get('instrucciones', ''), preguntas=[
            _pregunta_desde_post(post, i) for i in indices if not post.get(f'p{i}_eliminar')])
        return asistentes.validar_prueba(base) if validar else base
    if tipo == 'RUBRICA':
        indices_niveles = sorted({int(m[1]) for k in post if (m := re.fullmatch(r'nivel_(\d)', k))})[:4]
        niveles = [post.get(f'nivel_{i}', '') for i in indices_niveles]
        puntos = [post.get(f'puntaje_{j}', str(len(niveles)-j)) for j in range(len(niveles))]
        if validar:
            try:
                puntos = [int(p) for p in puntos]
            except ValueError:
                raise ErrorIA('Los puntajes deben ser números enteros.') from None
        indices = sorted({int(m[1]) for k in post if (m := re.fullmatch(r'c(\d{1,2})_criterio', k))})[:12]
        base.update(descripcion=post.get('descripcion', ''), niveles=niveles, puntajes=puntos,
            criterios=[{'criterio': post.get(f'c{i}_criterio', ''),
                **{k: post.get(f'c{i}_{k}', '') for k in ('aprendizaje', 'evidencia', 'actividad')},
                'descriptores': [post.get(f'c{i}_d{j}', '') for j in range(len(niveles))]}
                for i in indices if not post.get(f'c{i}_eliminar')])
        return asistentes.validar_rubrica(base) if validar else base
    base.update({k: post.get(k, '') for k in ('contenido', 'ejercicios', 'solucionario', 'separacion_revisada')})
    from .ia.visuales import visuales_desde_post
    recursos = visuales_desde_post(post, validar=validar)
    if recursos or any(k.startswith('visual_') for k in post):
        base['recursos_visuales'] = recursos
    from .ia.ficha import ficha_desde_post, validar_ficha
    ficha, presente = ficha_desde_post(post)
    if presente and ficha is not None:
        if validar and validar_ficha(ficha) is None:
            raise ErrorIA('La ficha visual necesita un título y al menos 4 tarjetas con título. '
                          'Si no quieres usarla, marca «Quitar ficha visual».')
        base['ficha'] = ficha
    elif not presente and anterior and anterior.get('ficha'):
        base['ficha'] = anterior['ficha']  # formularios sin la sección de ficha la conservan
    return asistentes.validar_material(base) if validar else base


def _cobertura_docente(docente):
    from .models import FragmentoCurricular
    from django.db.models import Q
    from .ia.indice_qwen import huella
    filas = []
    for carga in dominio.cargas_docente(docente).select_related('curso', 'asignatura'):
        base = FragmentoCurricular.objects.filter(documento__activo=True,
            documento__asignatura__iexact=carga.asignatura.nombre_asignatura,
            documento__ciclo__in=(carga.curso.ciclo, '')).filter(
            Q(documento__nivel=carga.curso.nivel) | Q(documento__nivel__isnull=True))
        total = base.count()
        textual = (len(biblioteca.filas_buscables(biblioteca.fragmentos_scope(asignatura=carga.asignatura.nombre_asignatura,
            ciclo=carga.curso.ciclo, nivel=carga.curso.nivel)))
            if biblioteca.settings.BIBLIOTECA_BUSQUEDA == 'textual' else 0)
        disponibles = textual or (total if proveedor_activo() != 'qwen' else sum(
            1 for f in base if f.embedding_qwen is not None and
            f.modelo_embedding_qwen == valor('qwen', 'embedding_model') and f.huella_texto_qwen == huella(f.texto)))
        filas.append({'carga': carga, 'total': total, 'disponibles': disponibles,
                      'metodo': 'Búsqueda textual local' if textual else 'Índice vectorial'})
    return filas


@solo_rol("DOCENTE")

@transaction.atomic
def ia_instrumento(request, pk):

    docente = get_object_or_404(Docente, usuario=request.user)

    instrumento = get_object_or_404(

        InstrumentoIA.objects.select_for_update().select_related("carga__curso", "carga__asignatura"), pk=pk, docente=docente)


    contenido_pantalla = instrumento.contenido
    if request.method == "POST" and instrumento.estado == InstrumentoIA.ESTADO_BORRADOR:

        try:

            contenido = _contenido_desde_post(instrumento.tipo, request.POST, anterior=instrumento.contenido)
            if instrumento.tipo == 'MATERIAL':
                from .ia.visuales import proponer_visuales, validar_visuales
                if not any(k.startswith('visual_') for k in request.POST):
                    contenido['recursos_visuales'] = validar_visuales(instrumento.contenido.get('recursos_visuales', []))
                if request.POST.get('accion') == 'proponer_visuales':
                    if instrumento.carga.asignatura.nombre_asignatura.lower().startswith('matem'):
                        anteriores = len(contenido.get('recursos_visuales', []))
                        contenido = proponer_visuales(contenido)
                        nuevos = len(contenido['recursos_visuales'])-anteriores
                        messages.info(request, f'Se añadieron {nuevos} apoyos visuales a partir de los ejemplos. Revísalos antes de aprobar.' if nuevos else 'No se encontraron nuevos ejemplos compatibles. Puedes añadir un apoyo visual con sus cantidades.')
                if request.POST.get('accion') == 'agregar_visual':
                    recursos = list(contenido.get('recursos_visuales', []))
                    if len(recursos)>=6:
                        raise ErrorIA('El material admite hasta seis apoyos visuales.')
                    rid = next(n for n in range(1,7) if n not in {r['id'] for r in recursos})
                    try:
                        nuevo = {'id':rid, 'tipo':request.POST.get('nuevo_visual_tipo'),
                            'a':int(request.POST.get('nuevo_visual_a','')), 'b':int(request.POST.get('nuevo_visual_b','')),
                            'operacion':request.POST.get('nuevo_visual_operacion','+'),
                            'ubicacion':request.POST.get('nuevo_visual_ubicacion','contenido')}
                    except ValueError:
                        raise ErrorIA('Introduce las dos cantidades del apoyo visual.') from None
                    nuevo = validar_visuales([nuevo])[0]
                    recursos.append(nuevo);contenido['recursos_visuales'] = recursos
                    campo = nuevo['ubicacion']; contenido[campo] = contenido.get(campo,'').rstrip()+f'\n\n[[visual:{rid}]]'
                    messages.info(request, 'Apoyo visual añadido. Revisa sus cantidades y ubicación antes de aprobar.')

        except (ErrorIA, ValueError) as error:
            contenido_pantalla = _contenido_desde_post(instrumento.tipo, request.POST, validar=False,
                                                       anterior=instrumento.contenido)

            messages.error(request, f"No se guardó: {error} Revisa que no queden campos vacíos.")

        else:
            for clave in ('fuentes', 'rag_aplicado', 'objetivo_personalizado'):
                if clave in instrumento.contenido_ia:
                    contenido[clave] = instrumento.contenido_ia[clave]
            if request.POST.get('accion') == 'aprobar':
                if instrumento.tipo == 'RUBRICA' and not all(request.POST.get('revision_' + str(i)) for i in range(5)):
                    messages.error(request, 'Confirma la revisión de los cinco aspectos antes de aprobar.')
                    return render(request, 'colegio/ia/instrumento.html', _contexto_base(request, docente=docente,
                        instrumento=instrumento, contenido=contenido, editable=True,
                        revision_rubrica=revisar_rubrica(contenido, instrumento.objetivo)))
                if instrumento.tipo == 'MATERIAL' and not contenido.get('separacion_revisada'):
                    messages.error(request, 'Revisa la separación de ejercicios y solucionario antes de aprobar.')
                    return render(request, 'colegio/ia/instrumento.html', _contexto_base(request, docente=docente,
                        instrumento=instrumento, contenido=contenido, editable=True))
            if "fuentes" in instrumento.contenido_ia:

                contenido["fuentes"] = instrumento.contenido_ia["fuentes"]

                contenido["rag_aplicado"] = instrumento.contenido_ia.get("rag_aplicado", False)
                contenido["objetivo_personalizado"] = instrumento.contenido_ia.get("objetivo_personalizado", True)

            instrumento.contenido = contenido

            instrumento.titulo = contenido["titulo"]

            if request.POST.get("accion") == "aprobar":

                instrumento.estado = InstrumentoIA.ESTADO_APROBADO

                instrumento.fecha_aprobacion = timezone.now()

                instrumento.porcentaje_corregido = asistentes.porcentaje_corregido(

                    instrumento.tipo, instrumento.contenido_ia, contenido)

                messages.success(

                    request, f"Aprobado. Corregiste el {instrumento.porcentaje_corregido}% del borrador.")

            else:

                messages.success(request, "Cambios guardados.")

            instrumento.save()

            return redirect("ia_instrumento", pk=instrumento.pk)


    return render(request, "colegio/ia/instrumento.html", _contexto_base(

        request, docente=docente, instrumento=instrumento, contenido=contenido_pantalla,

        editable=instrumento.estado == InstrumentoIA.ESTADO_BORRADOR,
        revision_rubrica=revisar_rubrica(contenido_pantalla, instrumento.objetivo) if instrumento.tipo == 'RUBRICA' else [],
        **(_contexto_prueba(instrumento, contenido_pantalla) if instrumento.tipo == 'PRUEBA' else {}),
        **(_contexto_material(instrumento, contenido_pantalla) if instrumento.tipo == 'MATERIAL' else {})))


def _contexto_material(instrumento, contenido):
    """Datos del editor de la ficha visual: íconos disponibles y una ficha vacía para crearla."""
    from .ia.ficha import ICONOS, MAX_TARJETAS, ficha_vacia
    ficha = contenido.get('ficha')
    tarjetas = (ficha or {}).get('tarjetas', []) if isinstance(ficha, dict) else []
    return {'iconos_ficha': ICONOS, 'max_tarjetas_ficha': MAX_TARJETAS,
            'ficha_nueva': ficha_vacia(contenido.get('titulo', '')),
            'indice_tarjeta_nueva': len(tarjetas)}


def _contexto_prueba(instrumento, contenido):
    """Datos del editor de pruebas: puntaje total y criterios por defecto para una pregunta de desarrollo nueva."""
    preguntas = contenido.get('preguntas', [])
    try:
        total = asistentes.puntaje_total_prueba(contenido)
    except (TypeError, KeyError):
        total = None
    return {
        'puntaje_total': total,
        'criterios_nuevos': asistentes.componentes_desarrollo(instrumento.carga.asignatura.nombre_asignatura),
        'indice_nuevo': len(preguntas),
        'max_preguntas': MAX_PREGUNTAS_PRUEBA,
    }


@solo_rol("DOCENTE")

@require_POST

def ia_eliminar_instrumento(request, pk):

    docente = get_object_or_404(Docente, usuario=request.user)

    instrumento = get_object_or_404(InstrumentoIA, pk=pk, docente=docente)

    instrumento.delete()

    messages.success(request, "Instrumento eliminado.")

    return redirect("asistente_docente")


# ============================================================

# TUTOR DEL ALUMNO

# ============================================================

def _clave_historial(asignatura):
    return f"tutor_historial_{asignatura.pk}" + ("_qwen" if proveedor_activo() == "qwen" else "")


@solo_rol("ALUMNO")
def tutor_alumno(request):
    """Gestiona el chat del alumno usando recuperación documental y Gemini."""
    alumno = get_object_or_404(Alumno, usuario=request.user)
    asignaturas = dominio.asignaturas_alumno(alumno)

    asignatura = None
    asignatura_id = request.GET.get("asignatura") or request.POST.get("asignatura")
    if asignatura_id:
        asignatura = get_object_or_404(asignaturas, pk=asignatura_id)
    elif asignaturas:
        asignatura = asignaturas[0]

    historial = request.session.get(_clave_historial(asignatura), []) if asignatura else []
    formulario = FormularioTutor(request.POST or None)

    if request.method == "POST" and asignatura:
        if request.POST.get("accion") == "nueva":
            request.session.pop(_clave_historial(asignatura), None)
            return redirect(f"{request.path}?asignatura={asignatura.pk}")

        if formulario.is_valid():
            mensaje = formulario.cleaned_data["mensaje"].strip()
            try:
                resultado = responder_con_rag(
                    contexto=dominio.contexto_tutor(asignatura),
                    historial=historial,
                    pregunta=mensaje,
                )
            except ErrorIA as error:
                anotar(estado='ERROR', detalle=str(error))
                messages.error(request, str(error))
            else:
                nuevos = [
                    {"rol": "usuario", "texto": mensaje},
                    {
                        "rol": "modelo",
                        "texto": resultado["respuesta"],
                        "fuentes": resultado.get("fuentes", []),
                    },
                ]
                if resultado.get("local"):
                    # Respuesta fija de seguridad: queda marcada y no se envía al proveedor después.
                    for item in nuevos:
                        item["local"] = True
                historial = (historial + nuevos)[-2 * asistentes.MAX_MENSAJES_HISTORIAL:]
                request.session[_clave_historial(asignatura)] = historial
                return redirect(f"{request.path}?asignatura={asignatura.pk}#ultimo")

    return render(request, "colegio/ia/tutor_alumno.html", _contexto_base(
        request, alumno=alumno, asignaturas=asignaturas, asignatura=asignatura,
        historial=historial, form=formulario))


# CORREGIR PRUEBAS RESPONDIDAS POR ALUMNOS
# ============================================================

TIPOS_HOJA_PERMITIDOS = {"image/jpeg", "image/png", "image/webp", "image/heic", "application/pdf"}

MAX_ARCHIVOS_HOJA = 5

MAX_BYTES_HOJA = 10 * 1024 * 1024


def _prueba_del_docente(request, pk):

    docente = get_object_or_404(Docente, usuario=request.user)

    instrumento = get_object_or_404(

        InstrumentoIA.objects.select_related("carga__curso", "carga__asignatura", "carga__periodo"),

        pk=pk, docente=docente, tipo=InstrumentoIA.TIPO_PRUEBA,

    )

    return docente, instrumento


@solo_rol("DOCENTE")

def ia_corregir(request):

    """Elegir cuál prueba aprobada se va a corregir."""

    docente = get_object_or_404(Docente, usuario=request.user)

    pruebas = (

        InstrumentoIA.objects.filter(docente=docente, tipo=InstrumentoIA.TIPO_PRUEBA)

        .select_related("carga__curso", "carga__asignatura")

        .annotate(total_correcciones=Count("correcciones"))

    )

    return render(request, "colegio/ia/corregir.html", _contexto_base(

        request, docente=docente,

        aprobadas=[p for p in pruebas if p.estado == InstrumentoIA.ESTADO_APROBADO],

        borradores=[p for p in pruebas if p.estado == InstrumentoIA.ESTADO_BORRADOR],

    ))


def _leer_archivos(request):

    """Valida los archivos subidos y los retorna como [(bytes, mime)]. No se guardan en disco."""

    archivos = request.FILES.getlist("archivos")

    if not archivos:

        raise ErrorIA("Sube al menos una foto o PDF de la prueba respondida.")

    if len(archivos) > MAX_ARCHIVOS_HOJA:

        raise ErrorIA(f"Puedes subir hasta {MAX_ARCHIVOS_HOJA} archivos por prueba.")

    leidos = []

    for archivo in archivos:

        if archivo.content_type not in TIPOS_HOJA_PERMITIDOS:

            raise ErrorIA(f"El archivo {archivo.name} no es una imagen (JPG, PNG, WEBP, HEIC) ni un PDF.")

        if archivo.size > MAX_BYTES_HOJA:

            raise ErrorIA(f"El archivo {archivo.name} pesa más de 10 MB.")

        leidos.append((archivo.read(), archivo.content_type))

    return leidos


def _lectura_por_revisar(lectura):
    """La fila se destaca si la lectura es dudosa o si la IA advirtió un problema de coherencia."""
    if lectura.get('estado') != 'respondida':
        return True
    return str(lectura.get('coherencia', '')).lower().startswith('revisar')


def _lecturas_del_trabajo(request, instrumento):
    """Lectura de la IA asociada a la corrección (para guardar la transcripción del desarrollo)."""
    from .models import TrabajoIA
    import uuid
    try:
        trabajo_id = uuid.UUID(request.POST.get('trabajo', ''))
    except ValueError:
        return []
    trabajo = TrabajoIA.objects.filter(pk=trabajo_id, usuario=request.user, institucion=request.institucion,
                                       instrumento=instrumento, operacion='lectura', estado='completado').first()
    return (trabajo.resultado or {}).get('lecturas', []) if trabajo else []


@solo_rol("DOCENTE")

def ia_corregir_prueba(request, pk):

    """

    Paso 1: elegir alumno y subir la hoja (o ingresar las respuestas a mano).

    Paso 2: el docente confirma o ajusta las respuestas leídas y se calcula la nota.

    """

    docente, instrumento = _prueba_del_docente(request, pk)

    if instrumento.estado != InstrumentoIA.ESTADO_APROBADO:

        messages.error(request, "Aprueba la prueba antes de corregir: la pauta tiene que ser la definitiva.")

        return redirect("ia_instrumento", pk=instrumento.pk)


    preguntas = instrumento.contenido["preguntas"]

    alumnos = dominio.alumnos_de_carga(instrumento.carga)

    contexto = _contexto_base(

        request, docente=docente, instrumento=instrumento, alumnos=alumnos,

        correcciones=instrumento.correcciones.select_related("alumno")[:50],

        paso="subir",

    )


    if request.method == 'GET' and request.GET.get('trabajo'):
        from .models import TrabajoIA
        trabajo = get_object_or_404(TrabajoIA, pk=request.GET['trabajo'], usuario=request.user,
                                    institucion=request.institucion, instrumento=instrumento,
                                    operacion='lectura', estado='completado')
        lecturas = trabajo.resultado['lecturas']
        contexto.update(paso='confirmar', filas=list(zip(preguntas, lecturas)), leida_con_ia=True,
                        alumno_id=trabajo.resultado.get('alumno', ''), trabajo_id=trabajo.pk,
                        por_revisar=sum(1 for l in lecturas if _lectura_por_revisar(l)))

    if request.method == "GET" and request.GET.get("manual"):

        lecturas = [{"pregunta": n, "marcada": None, "estado": "manual", "observacion": "",
                     **({"tipo": asistentes.TIPO_DESARROLLO, "transcripcion": {}, "sugerencia": {}}
                        if asistentes.es_desarrollo(p) else {})}

                    for n, p in enumerate(preguntas, 1)]

        contexto.update(paso="confirmar", filas=list(zip(preguntas, lecturas)),

                        alumno_id=request.GET.get("alumno", ""), leida_con_ia=False)


    elif request.method == "POST" and request.POST.get("accion") == "leer":

        try:

            archivos = _leer_archivos(request)
            alumno_id = request.POST.get('alumno', '')
            if alumno_id:
                get_object_or_404(alumnos, pk=alumno_id)
            trabajo = crear_trabajo(request, 'lectura', {'alumno': alumno_id}, instrumento=instrumento, archivos=archivos)
            return respuesta_trabajo(request, trabajo)
        except ErrorIA as error:
            messages.error(request, str(error))

    elif request.method == "POST" and request.POST.get("accion") == "calcular":

        respuestas, ajustes = [], 0

        for numero, pregunta in enumerate(preguntas, 1):

            if asistentes.es_desarrollo(pregunta):
                puntajes = {}
                for criterio in pregunta.get("criterios", []):
                    campo = f"r{numero}_{criterio['clave']}"
                    valor = request.POST.get(campo, "").strip()
                    puntaje = asistentes.acotar_puntaje(valor, criterio["puntaje_maximo"]) if valor else None
                    puntajes[criterio["clave"]] = puntaje
                    leida = request.POST.get(f"ia{numero}_{criterio['clave']}")
                    if leida is not None and asistentes.acotar_puntaje(leida, criterio["puntaje_maximo"]) != puntaje:
                        ajustes += 1
                respuestas.append(puntajes)
                continue

            valor = request.POST.get(f"r{numero}", "")

            respuestas.append(int(valor) if valor in ("0", "1", "2", "3") else None)

            leida = request.POST.get(f"ia{numero}")

            if leida is not None and leida != valor:

                ajustes += 1


        resultado = asistentes.corregir_respuestas(instrumento.contenido, respuestas,
                                                   _lecturas_del_trabajo(request, instrumento))

        alumno = alumnos.filter(pk=request.POST.get("alumno") or None).first()

        correccion = CorreccionPrueba.objects.create(

            instrumento=instrumento,

            alumno=alumno,

            respuestas=resultado["detalle"],

            correctas=resultado["correctas"],

            total=resultado["total"],

            nota=resultado["nota"],

            leida_con_ia=request.POST.get("leida_con_ia") == "1",

            ajustes_docente=ajustes,

            puntaje_obtenido=resultado["puntaje_obtenido"],

            puntaje_maximo=resultado["puntaje_maximo"],

        )

        return redirect("ia_correccion", pk=correccion.pk)


    return render(request, "colegio/ia/corregir_prueba.html", contexto)


@solo_rol("DOCENTE")

def ia_correccion(request, pk):

    docente = get_object_or_404(Docente, usuario=request.user)

    correccion = get_object_or_404(

        CorreccionPrueba.objects.select_related(

            "instrumento__carga__curso", "instrumento__carga__asignatura",

            "alumno", "nota_registrada__evaluacion"),

        pk=pk, instrumento__docente=docente,

    )

    instrumento = correccion.instrumento

    evaluaciones = Evaluacion.objects.filter(carga=instrumento.carga).order_by("numero_evaluacion")


    if request.method == "POST" and correccion.alumno:

        evaluacion = evaluaciones.filter(pk=request.POST.get("evaluacion") or None).first()

        if evaluacion is None:

            messages.error(request, "Elige la evaluación del libro donde registrar la nota.")

        else:

            nota, _ = Nota.objects.update_or_create(

                evaluacion=evaluacion, alumno=correccion.alumno,

                defaults={"valor_nota": correccion.nota,

                          "observacion": f"Corregida con el Asistente IA: {instrumento.titulo}"},

            )

            correccion.nota_registrada = nota

            correccion.save(update_fields=["nota_registrada"])

            messages.success(request, f"Nota {correccion.nota} registrada en {evaluacion.nombre_evaluacion}.")

            return redirect("ia_correccion", pk=correccion.pk)


    preguntas = instrumento.contenido["preguntas"]

    detalle = [

        {"numero": numero, "pregunta": pregunta, **item}

        for numero, (pregunta, item) in enumerate(zip(preguntas, correccion.respuestas), 1)

    ]

    return render(request, "colegio/ia/correccion.html", _contexto_base(

        request, docente=docente, correccion=correccion, instrumento=instrumento, detalle=detalle,

        omitidas=sum(1 for item in detalle if item["estado"] == "omitida"),

        incorrectas=sum(1 for item in detalle if item["estado"] == "incorrecta"),

        porcentaje=(round(100 * float(correccion.puntaje_obtenido) / float(correccion.puntaje_maximo), 1)
                    if correccion.puntaje_maximo else
                    round(100 * correccion.correctas / correccion.total, 1) if correccion.total else 0),

        parciales=sum(1 for item in detalle if item["estado"] == "parcial"),

        evaluaciones=evaluaciones,

    ))
