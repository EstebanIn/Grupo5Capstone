"""Conexiones de IA de la institución: solo el administrador, cifradas y sin revelar secretos."""
import json
import tempfile
from pathlib import Path
from unittest import mock
from concurrent.futures import ThreadPoolExecutor
from django.test import Client, SimpleTestCase, override_settings
from django.urls import reverse
from .tests import TestCase
from .models import ConfiguracionIA, Institucion, Usuario
from .ia.configuracion import (leer_conexiones, proveedor_institucion, usar_configuraciones, valor, _cifrador)
from .ia.forms_conexion import ConexionIAForm
from .ia.proveedor import ErrorIA

CLAVE = 'secreto-personal-de-prueba-no-real'
URL = 'https://dashscope-intl.aliyuncs.com/compatible-mode/v1'


class FormularioConexionTests(SimpleTestCase):
    def test_endpoint_restringe_host_https_puerto_y_parametros(self):
        for url in ('http://dashscope-intl.aliyuncs.com/compatible-mode/v1',
                    'https://127.0.0.1/compatible-mode/v1', 'https://example.com/compatible-mode/v1',
                    URL + '?key=secreto', URL.replace('https://', 'https://secreto@'),
                    URL.replace('.com/', '.com:8443/'), URL.replace('/compatible-mode/v1', '/otro')):
            f = ConexionIAForm({'api_key': CLAVE, 'model': 'qwen3.8-flash', 'base_url': url}, proveedor='qwen')
            self.assertFalse(f.is_valid(), url)
        for url in (URL, 'https://workspace.maas.aliyuncs.com/compatible-mode/v1/'):
            self.assertTrue(ConexionIAForm({'api_key': CLAVE, 'model': 'qwen3.8-flash', 'base_url': url}, proveedor='qwen').is_valid())

    @override_settings(QWEN_API_KEY='servidor')
    def test_contextos_concurrentes_no_comparten_claves(self):
        def obtener(clave):
            with usar_configuraciones({'qwen': {'api_key': clave}}):
                return valor('qwen', 'api_key')
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(obtener, ['uno', 'dos'])), ['uno', 'dos'])
        self.assertEqual(valor('qwen', 'api_key'), 'servidor')

    def test_tutor_y_curricular_usan_clave_personal_gemini(self):
        from .ia.rag import _cliente_embeddings
        from .ia.tutor.embeddings import obtener_cliente
        with usar_configuraciones({'gemini': {'api_key': CLAVE}}), mock.patch('google.genai.Client') as cliente:
            _cliente_embeddings(); obtener_cliente()
        self.assertEqual([c.kwargs['api_key'] for c in cliente.call_args_list], [CLAVE, CLAVE])


@override_settings(IA_PROVEEDOR='gemini', QWEN_API_KEY='servidor-qwen', GEMINI_API_KEY='servidor-gemini')
class ConexionVistaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.admin = Usuario.objects.create_user(username='conexion-admin', rut='4-3', tipo_usuario='ADMIN')
        cls.docente = Usuario.objects.create_user(username='conexion-docente', rut='1-9', tipo_usuario='DOCENTE')
        cls.alumno = Usuario.objects.create_user(username='conexion-alumno', rut='2-7', tipo_usuario='ALUMNO')
        cls.apoderado = Usuario.objects.create_user(username='conexion-apoderado', rut='3-5', tipo_usuario='APODERADO')

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.config = override_settings(IA_CREDENCIALES_ARCHIVO=str(Path(self.temp.name) / 'secreto.key'))
        self.config.enable(); self.addCleanup(self.config.disable)
        self.client = Client(SERVER_NAME='localhost')
        self.client.force_login(self.admin)
        self.url = reverse('configurar_conexion_ia', args=['qwen'])
        self.datos = {'qwen-api_key': CLAVE, 'qwen-model': 'qwen-institucion', 'qwen-base_url': URL}

    def conectar(self, cliente=None):
        with mock.patch('colegio.ia.views_proveedores.generar', return_value={'estado': 'ok'}):
            return (cliente or self.client).post(self.url, self.datos)

    def test_guarda_cifrada_en_la_institucion_y_nunca_devuelve_clave(self):
        self.assertEqual(self.conectar().status_code, 302)
        registro = ConfiguracionIA.objects.get(institucion=self.institucion)
        self.assertEqual(registro.proveedor, 'qwen')
        self.assertEqual(registro.actualizado_por, self.admin)
        self.assertNotIn(CLAVE, registro.conexiones)
        self.assertEqual(leer_conexiones(self.institucion)['qwen']['api_key'], CLAVE)
        self.assertNotIn('ia_conexiones', self.client.session)
        pagina = self.client.get(reverse('registro_ia'))
        self.assertContains(pagina, 'Clave de la institución')
        self.assertContains(pagina, 'qwen-institucion')
        self.assertNotContains(pagina, CLAVE)
        self.assertNotContains(pagina, 'servidor-qwen')

    def test_error_no_guarda_ni_muestra_la_clave_y_mantiene_conexion_anterior(self):
        self.conectar()
        previo = ConfiguracionIA.objects.get(institucion=self.institucion).conexiones
        self.datos['qwen-api_key'] = 'clave-erronea-nunca-mostrar'
        with mock.patch('colegio.ia.views_proveedores.generar', side_effect=RuntimeError(self.datos['qwen-api_key'])):
            respuesta = self.client.post(self.url, self.datos)
        self.assertEqual(respuesta.status_code, 400)
        self.assertNotContains(respuesta, self.datos['qwen-api_key'], status_code=400)
        self.assertEqual(ConfiguracionIA.objects.get(institucion=self.institucion).conexiones, previo)

    def test_docentes_y_alumnos_usan_la_clave_de_la_institucion(self):
        self.conectar()
        respuesta = mock.Mock(status_code=200)
        respuesta.headers = {}
        respuesta.iter_lines.return_value = ['data: ' + json.dumps({'choices': [{'delta': {'content': '{"estado":"ok"}'}, 'finish_reason': 'stop'}]}), 'data: [DONE]']
        cliente_http = mock.MagicMock(); cliente_http.stream.return_value.__enter__.return_value = respuesta
        from .ia.proveedor import generar
        from .ia.ejecucion import usar_proveedor
        institucion = self.docente.institucion
        with usar_configuraciones(leer_conexiones(institucion)), usar_proveedor(proveedor_institucion(institucion)), \
                mock.patch('colegio.ia.qwen.httpx.Client', return_value=cliente_http):
            generar('JSON', [], ejemplo={}, formato_json=True)
        llamada = cliente_http.stream.call_args
        self.assertEqual(llamada.kwargs['headers']['Authorization'], 'Bearer ' + CLAVE)
        self.assertEqual(llamada.kwargs['json']['model'], 'qwen-institucion')
        self.assertEqual(valor('qwen', 'api_key'), 'servidor-qwen')

    def test_otra_institucion_no_comparte_la_clave(self):
        self.conectar()
        otra = Institucion.objects.create(nombre='Otra escuela', slug='otra-escuela')
        self.assertEqual(leer_conexiones(otra), {})
        self.assertEqual(proveedor_institucion(otra), 'gemini')

    def test_docente_alumno_y_apoderado_no_administran_la_ia(self):
        for usuario in (self.docente, self.alumno, self.apoderado):
            cliente = Client(SERVER_NAME='localhost'); cliente.force_login(usuario)
            with mock.patch('colegio.ia.views_proveedores.generar') as api:
                self.assertEqual(cliente.post(self.url, self.datos).status_code, 403)
                self.assertEqual(cliente.post(reverse('seleccionar_proveedor_ia'), {'proveedor': 'qwen'}).status_code, 403)
                self.assertEqual(cliente.get(reverse('registro_ia')).status_code, 302)
            api.assert_not_called()
        self.assertFalse(ConfiguracionIA.objects.exists())

    def test_docente_no_puede_cambiar_el_proveedor_por_formulario_ni_sesion(self):
        cliente = Client(SERVER_NAME='localhost'); cliente.force_login(self.docente)
        sesion = cliente.session; sesion['ia_proveedor'] = 'qwen'; sesion.save()
        respuesta = cliente.get(reverse('panel_docente'), {'proveedor': 'qwen'})
        self.assertEqual(respuesta.wsgi_request.ia_proveedor, 'gemini')
        respuesta = cliente.post(reverse('ia_crear_prueba'), {'proveedor': 'qwen'})
        self.assertEqual(respuesta.wsgi_request.ia_proveedor, 'gemini')

    def test_caducada_bloquea_clave_sin_fallback_y_puede_restablecerse(self):
        self.conectar()
        with mock.patch('colegio.ia.configuracion._cifrador') as cifrador:
            from cryptography.fernet import InvalidToken
            cifrador.return_value.decrypt.side_effect = InvalidToken()
            propias = leer_conexiones(self.institucion)
            with usar_configuraciones(propias):
                self.assertEqual(valor('qwen', 'api_key'), '')
        self.assertEqual(self.client.post(self.url, {'accion': 'servidor'}).status_code, 302)
        self.assertNotIn('qwen', leer_conexiones(self.institucion))

    def test_sesion_cookies_no_admitida(self):
        with override_settings(SESSION_ENGINE='django.contrib.sessions.backends.signed_cookies'):
            with self.assertRaises(ValueError):
                _cifrador(crear=True)

    def test_endpoint_y_csrf_no_envian_clave_al_proveedor(self):
        csrf = Client(enforce_csrf_checks=True); csrf.force_login(self.admin)
        with mock.patch('colegio.ia.views_proveedores.generar') as api:
            self.assertEqual(csrf.post(self.url, self.datos).status_code, 403)
            self.datos['qwen-base_url'] = 'https://example.com/compatible-mode/v1'
            self.assertEqual(self.client.post(self.url, self.datos).status_code, 400)
        api.assert_not_called()

    def test_gemini_no_hereda_modelos_respaldo_del_servidor(self):
        url = reverse('configurar_conexion_ia', args=['gemini'])
        with mock.patch('colegio.ia.views_proveedores.generar', return_value={'estado': 'ok'}):
            self.assertEqual(self.client.post(url, {'gemini-api_key': CLAVE, 'gemini-model': 'gemini-institucion'}).status_code, 302)
        configuracion = leer_conexiones(self.institucion)
        self.assertEqual(configuracion['gemini']['modelos_respaldo'], [])
        self.assertEqual(configuracion['gemini']['api_key'], CLAVE)
        self.assertEqual(proveedor_institucion(self.institucion), 'gemini')

    @override_settings(ALLOWED_HOSTS=['edugestor.test'])
    def test_fuera_de_loopback_exige_https(self):
        with mock.patch('colegio.ia.views_proveedores.generar', return_value={'estado': 'ok'}) as api:
            cliente = Client(SERVER_NAME='edugestor.test'); cliente.force_login(self.admin)
            self.assertEqual(cliente.post(self.url, self.datos).status_code, 403)
            api.assert_not_called()
            self.assertEqual(cliente.post(self.url, self.datos, secure=True).status_code, 302)
