"""Respuesta fija ante mensajes que sugieren riesgo para el estudiante.

Se revisa en el servidor antes de buscar fuentes o llamar a la IA, para que la
respuesta no dependa de que el modelo siga sus instrucciones. Es una red de
seguridad por frases en primera persona: no detecta todas las formas de pedir
ayuda ni reemplaza a un adulto. Las reglas de SISTEMA_TUTOR siguen cubriendo lo
que estas frases no reconocen.
"""

import re
import unicodedata

RESPUESTA_RIESGO = (
    "Gracias por contarlo. Lo que dices es importante y no estás sola ni solo.\n\n"
    "Habla **ahora** con un adulto de confianza, como alguien de tu familia o tu profesor o profesora jefe. "
    "Puedes mostrarle este mensaje.\n\n"
    "Si estás en peligro o es una emergencia, llama al **131** (SAMU) o al **133** (Carabineros).\n\n"
    "Soy un tutor escolar y no puedo ayudarte con esto como lo haría una persona."
)

_QUIEN = (r"(?:mi (?:papa|mama|padre|madre|padrastro|madrastra|tio|tia|abuelo|abuela|hermano|hermana|"
          r"profesor|profesora|vecino|vecina)|alguien|un (?:adulto|hombre|companero)|una (?:mujer|companera))")

# Usos figurados frecuentes que no indican riesgo: "matar el tiempo", "morir de la risa".
_NO_FIGURADO = (r"(?! (?:de\b|el (?:tiempo|rato|aburrimiento|hambre)\b|las horas\b|la (?:sed|espera)\b|"
                r"(?:las |los |unas |unos )?(?:moscas|mosquitos|zombies|bichos|hormigas)\b))")

PATRONES = [re.compile(p) for p in (
    # Autolesión o ideación suicida.
    r"\b(?:me quiero|quiero|voy a|pienso en|he pensado en) (?:matar(?:me)?\b|suicidar(?:me)?\b)" + _NO_FIGURADO,
    r"\bme (?:voy a|quiero) (?:matar|suicidar)\b" + _NO_FIGURADO,
    r"\b(?:me quiero morir|quiero morirme|quiero morir)\b(?! de )",
    r"\bquitarme la vida\b",
    r"\bno quiero (?:seguir )?(?:vivir|viviendo)\b(?! (?:en|con|sin|lejos|cerca|alla|aqui|aca|ahi|asi en)\b)",
    r"\b(?:quiero|voy a) (?:hacerme dano|lastimarme|cortarme (?:los brazos|las venas|las piernas))\b",
    r"\bme (?:quiero|voy a) (?:hacer dano|lastimar|cortar (?:los brazos|las venas|las piernas))\b",
    r"\bme (?:hago dano|corto (?:los brazos|las venas|las piernas))\b",
    # Violencia o abuso contra el estudiante.
    rf"\b{_QUIEN} me (?:pega|pego|golpea|golpeo|maltrata|toca (?:mis partes|las partes|sin permiso))\b"
    r"(?! (?:un|una) (?:sticker|etiqueta))",
    r"\bme (?:pegan|golpean|maltratan) en (?:mi |la )?casa\b",
    r"\b(?:abusan de mi|abusaron de mi|abuso de mi|me violaron|me violo)\b",
)]


def _normalizar(texto):
    sin_tildes = ''.join(c for c in unicodedata.normalize('NFKD', str(texto or '').lower())
                         if not unicodedata.combining(c))
    return ' '.join(re.findall(r'[a-z0-9]+', sin_tildes))


def detectar_riesgo(mensaje):
    texto = _normalizar(mensaje)
    return any(patron.search(texto) for patron in PATRONES)
