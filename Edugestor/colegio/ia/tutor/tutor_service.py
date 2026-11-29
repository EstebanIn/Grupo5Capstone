"""
Orquestador del Tutor Escolar RAG - EduGestor.
"""

from .rag_service import recuperar_contexto
from .prompts import REGLAS_MATERIAL, construir_prompt_tutor
from .seguridad import RESPUESTA_RIESGO, detectar_riesgo
from colegio.ia.proveedor import generar
from colegio.ia.asistentes import (
    SISTEMA_TUTOR,
    MAX_MENSAJES_HISTORIAL,
)


def responder_con_rag(contexto, historial, pregunta):
    """
    Ejecuta el flujo RAG:
    0. Si el mensaje sugiere riesgo para el estudiante, responde con un mensaje fijo
       sin buscar fuentes ni llamar a la IA ('local': True).
    1. Recupera fragmentos relevantes.
    2. Construye el mensaje con los datos (contexto, fragmentos y pregunta).
    3. Genera la respuesta con las reglas en las instrucciones de sistema.
    4. Devuelve respuesta y fuentes.
    """
    if detectar_riesgo(pregunta):
        return {'respuesta': RESPUESTA_RIESGO, 'fuentes': [], 'local': True}

    # Los mensajes respondidos localmente (riesgo) no se envían al proveedor.
    historial = [m for m in historial if not m.get('local')]

    from colegio.ia.proveedor import proveedor_activo
    from colegio.ia.ejecucion import anotar_fuentes
    if proveedor_activo() == 'simulado':
        from colegio.ia import asistentes
        return {'respuesta': asistentes.responder_tutor(contexto, historial, pregunta), 'fuentes': []}
    try:
        fragmentos = recuperar_contexto(pregunta, top_k=4, contexto=contexto)
    except Exception as error:
        from colegio.ia.proveedor import ErrorIA
        if isinstance(error, ErrorIA):
            raise
        raise ErrorIA('No fue posible consultar el índice del tutor con el proveedor seleccionado.') from None

    prompt = construir_prompt_tutor(pregunta, fragmentos, contexto_escolar=contexto)
    sistema = SISTEMA_TUTOR.format(**contexto) + REGLAS_MATERIAL

    mensajes = [{'rol': m['rol'], 'texto': m['texto']} for m in historial[-MAX_MENSAJES_HISTORIAL:]]
    mensajes.append({"rol": "usuario", "texto": prompt})

    anotar_fuentes(fragmentos)
    respuesta = generar(
        sistema,
        mensajes,
        ejemplo=(
            "Modo simulado: encontré información relacionada "
            "con tu pregunta. ¿Qué sabes sobre este tema?"
        ),
        temperatura=0.5,
    )

    fuentes = [
        {
            "id": item["id"],
            "pagina": item["pagina"],
            "similitud": round(item["similitud"], 4) if item.get("similitud") is not None else None,
            "metodo": item.get("metodo_recuperacion", "vectorial"),
            "titulo": item.get('titulo', 'Libro de Matemática'),
            "url": item.get('url', ''),
        }
        for item in fragmentos
    ]

    return {
        "respuesta": respuesta,
        "fuentes": fuentes,
    }
