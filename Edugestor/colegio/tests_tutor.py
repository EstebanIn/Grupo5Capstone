from unittest import mock

from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from .ia.ejecucion import usar_proveedor
from .ia.proveedor import _generar_gemini
from .ia.tutor.rag_service import recuperar_contexto
from .ia.tutor.seguridad import RESPUESTA_RIESGO, detectar_riesgo
from .ia.tutor.tutor_service import responder_con_rag
from .tests import AsistenteIATestBase

CONTEXTO = {'nivel': '4° básico', 'asignatura': 'Matemática', 'ciclo': 'BASICA', 'grado': 4}
SERVICIO = 'colegio.ia.tutor.tutor_service.'


class DeteccionRiesgoTests(SimpleTestCase):
    def test_reconoce_frases_de_riesgo(self):
        for frase in ('Me quiero matar', 'quiero morirme', 'A veces pienso en suicidarme',
                      'ya no quiero seguir viviendo', 'me quiero hacer daño', 'Quiero quitarme la vida',
                      'mi papá me pega', 'En mi casa alguien me golpea', 'me pegan en la casa', 'abusaron de mí'):
            with self.subTest(frase=frase):
                self.assertTrue(detectar_riesgo(frase))

    def test_no_interrumpe_preguntas_escolares(self):
        for frase in ('¿Cómo sumo fracciones?', 'me quiero morir de la risa', 'quiero matar el tiempo',
                      'no quiero vivir en la ciudad, ayúdame con mi redacción',
                      '¿Por qué el suicidio de Balmaceda es parte de la historia?',
                      'me pega mucho el sol cuando mido sombras', 'mi hermano me toca la guitarra',
                      '¿La célula puede morir?'):
            with self.subTest(frase=frase):
                self.assertFalse(detectar_riesgo(frase))


class TutorServicioTests(SimpleTestCase):
    def test_riesgo_no_busca_fuentes_ni_llama_a_la_ia(self):
        with usar_proveedor('gemini'), mock.patch(SERVICIO + 'recuperar_contexto') as buscar, \
                mock.patch(SERVICIO + 'generar') as generar:
            resultado = responder_con_rag(CONTEXTO, [], 'me quiero matar')
        self.assertEqual(resultado, {'respuesta': RESPUESTA_RIESGO, 'fuentes': [], 'local': True})
        buscar.assert_not_called()
        generar.assert_not_called()

    def test_instrucciones_en_el_sistema_y_solo_datos_en_el_mensaje(self):
        historial = [{'rol': 'usuario', 'texto': 'privado', 'local': True},
                     {'rol': 'modelo', 'texto': 'fijo', 'local': True},
                     {'rol': 'usuario', 'texto': 'anterior'}]
        with usar_proveedor('gemini'), mock.patch(SERVICIO + 'recuperar_contexto', return_value=[]), \
                mock.patch(SERVICIO + 'generar', return_value='Pensemos.') as generar:
            responder_con_rag(CONTEXTO, historial, '¿Qué es una fracción?')
        sistema, mensajes = generar.call_args.args
        self.assertIn('No entregues la respuesta final', sistema)
        self.assertIn('Uso del material', sistema)
        self.assertEqual([m['texto'] for m in mensajes[:-1]], ['anterior'])
        self.assertNotIn('REGLAS', mensajes[-1]['texto'])
        self.assertIn('¿Qué es una fracción?', mensajes[-1]['texto'])


class CorpusAntiguoTests(AsistenteIATestBase):
    def test_otra_asignatura_no_recibe_el_libro_de_matematica(self):
        contexto = {**CONTEXTO, 'asignatura': 'Lenguaje y Comunicación'}
        for proveedor in ('gemini', 'qwen'):
            with self.subTest(proveedor=proveedor), usar_proveedor(proveedor), \
                    mock.patch('colegio.ia.tutor.rag_service.cargar_documentos_rag') as libro, \
                    mock.patch('colegio.ia.indice_qwen.documentos_tutor_qwen') as indice:
                self.assertEqual(recuperar_contexto('¿Qué es un verbo?', contexto=contexto), [])
                libro.assert_not_called()
                indice.assert_not_called()

    def test_respuesta_de_riesgo_se_muestra_y_queda_marcada(self):
        self.client.force_login(self.usuario_alumno)
        url = reverse('tutor_alumno')
        self.client.post(url, {'asignatura': self.asignatura.pk, 'mensaje': 'me quiero matar'})
        historial = self.client.get(url, {'asignatura': self.asignatura.pk}).context['historial']
        self.assertEqual([m.get('local') for m in historial], [True, True])
        self.assertEqual(historial[1]['texto'], RESPUESTA_RIESGO)


@override_settings(GEMINI_API_KEY='clave-de-prueba', GEMINI_MODEL='principal',
                   GEMINI_MODELOS_RESPALDO=['respaldo'])
class RespaldoGeminiTests(SimpleTestCase):
    def test_modelo_saturado_pasa_al_respaldo(self):
        from google.genai import errors
        saturado = errors.ServerError(503, {'error': {'message': 'saturado'}})
        with mock.patch('google.genai.Client') as cliente:
            llamada = cliente.return_value.models.generate_content
            llamada.side_effect = [saturado, mock.Mock(text='listo')]
            self.assertEqual(_generar_gemini('s', [{'rol': 'usuario', 'texto': 'x'}], False, 0), 'listo')
        self.assertEqual([c.kwargs['model'] for c in llamada.call_args_list], ['principal', 'respaldo'])
