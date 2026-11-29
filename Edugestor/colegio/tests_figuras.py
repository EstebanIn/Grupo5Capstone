"""Figuras de las pruebas: la IA entrega datos (cubos, vistas, cuerpos, cuadrículas) y el servidor dibuja."""
import html
import random
import re

from django.test import SimpleTestCase
from django.urls import reverse

from .ia import asistentes, figuras_prueba as fp
from .ia.documentos import contexto_documento
from .models import InstrumentoIA
from .tests import AsistenteIATestBase
from .tests_desarrollo import DESARROLLO, PruebaConDesarrolloTests

CUBOS = {"tipo": "cubos", "alturas": [[2, 1, 1]]}
DIBUJOS = [["###"], ["#..", "###"], ["#", "#"], ["..#", "###"]]


class ValidacionFigurasTests(SimpleTestCase):
    def test_valida_y_normaliza_cada_tipo(self):
        figuras = fp.validar_figuras([
            {"tipo": "cubos", "alturas": [[1, 2], [3]]},
            {"tipo": "vistas", "vistas": [{"rotulo": "Frente", "celdas": ["X.", "XX"]}, {"rotulo": "Vacía", "celdas": [".."]}]},
            {"tipo": "cuerpo", "forma": "Caja", "medidas": {"largo": "24 cm", "color": "rojo"}},
            {"tipo": "svg", "contenido": "<script>"},
        ])
        self.assertEqual(figuras[0]["alturas"], [[1, 2], [3, 0]])
        self.assertEqual(figuras[1]["vistas"], [{"rotulo": "Frente", "celdas": ["#.", "##"]}])
        self.assertEqual(figuras[2], {"tipo": "cuerpo", "forma": "caja", "medidas": {"largo": "24 cm"}})
        self.assertEqual(len(figuras), 3)

    def test_rechaza_datos_fuera_de_rango(self):
        for figura in ({"tipo": "cubos", "alturas": [[9]]}, {"tipo": "cubos", "alturas": [[0, 0]]},
                       {"tipo": "cubos", "alturas": [[1] * 5]}, {"tipo": "cuerpo", "forma": "dodecaedro"},
                       {"tipo": "vistas", "vistas": [{"celdas": ["#" * 7]}]}):
            with self.subTest(figura=figura):
                self.assertEqual(fp.validar_figuras([figura]), [])
        self.assertEqual(fp.validar_cuadriculas([{"rotulo": "Frente", "columnas": 40, "filas": 3}]), [])
        self.assertEqual(fp.validar_dibujos_alternativas(DIBUJOS[:3]), [])

    def test_vistas_calculadas_de_una_construccion(self):
        # Fondo: 1 cubo a la izquierda. Frente: 2 cubos apilados a la izquierda y 1 a la derecha.
        vistas = {v["rotulo"]: v["celdas"] for v in fp.vistas_de_cubos([[1, 0], [2, 1]])}
        self.assertEqual(vistas["Frente"], ["#.", "##"])
        self.assertEqual(vistas["Arriba"], ["#.", "##"])
        self.assertEqual(vistas["Lado derecho"], ["#.", "##"])  # desde la derecha, el frente queda a la izquierda
        self.assertEqual(fp.total_cubos([[1, 0], [2, 1]]), 4)

    def test_el_svg_escapa_los_rotulos(self):
        svg = fp.svg_celdas(["#"], rotulo='<b onload="x">')
        self.assertNotIn("<b ", svg)
        self.assertIn("&lt;b", svg)


class PreguntaConFigurasTests(SimpleTestCase):
    def test_el_dibujo_reemplaza_la_descripcion_entre_corchetes(self):
        prueba = asistentes.validar_prueba({"preguntas": [{
            "enunciado": "¿Cuál es la vista desde el frente? [Figura: dibujo isométrico de 4 cubos]",
            "alternativas": ["", "", "", ""], "correcta": 1, "figuras": [CUBOS],
            "dibujos_alternativas": DIBUJOS}]})
        pregunta = prueba["preguntas"][0]
        self.assertEqual(pregunta["enunciado"], "¿Cuál es la vista desde el frente?")
        self.assertEqual(pregunta["figuras"], [CUBOS])
        self.assertFalse(fp.tiene_figura_pendiente(pregunta))

    def test_sin_dibujos_las_alternativas_vacias_se_rechazan(self):
        with self.assertRaises(asistentes.ErrorIA):
            asistentes.validar_prueba({"preguntas": [{"enunciado": "x", "alternativas": ["", "", "", ""], "correcta": 0}]})

    def test_criterios_sin_numero_de_pregunta(self):
        criterios = [{**c, "nombre": f"P5 · {c['nombre']}"} for c in DESARROLLO["criterios"]]
        prueba = asistentes.validar_prueba({"preguntas": [{**DESARROLLO, "criterios": criterios,
                                                           "cuadriculas": [{"rotulo": "Frente", "columnas": 6, "filas": 4}],
                                                           "escala": "1 cuadradito = 6 cm"}]})
        pregunta = prueba["preguntas"][0]
        self.assertEqual([c["nombre"] for c in pregunta["criterios"]], ["Desarrollo", "Fórmula", "Resultado"])
        self.assertEqual((pregunta["cuadriculas"][0]["columnas"], pregunta["escala"]), (6, "1 cuadradito = 6 cm"))

    def test_los_dibujos_se_reordenan_con_sus_alternativas(self):
        for semilla in range(8):
            pregunta = {"tipo": "seleccion", "enunciado": "x", "alternativas": ["a", "b", "c", "d"], "correcta": 1,
                        "dibujos_alternativas": [["#"], ["##"], ["###"], ["####"]]}
            asistentes.ordenar_alternativas([pregunta], random.Random(semilla))
            pares = dict(zip(pregunta["alternativas"], pregunta["dibujos_alternativas"]))
            self.assertEqual(pares, {"a": ["#"], "b": ["##"], "c": ["###"], "d": ["####"]})
            self.assertEqual(pregunta["alternativas"][pregunta["correcta"]], "b")


class FigurasEnLaPruebaTests(AsistenteIATestBase):
    post_editor = PruebaConDesarrolloTests.post_editor
    aprobar = PruebaConDesarrolloTests.aprobar

    def setUp(self):
        super().setUp()
        self.client.force_login(self.usuario_docente)
        self.client.post(reverse("ia_crear_prueba"), {
            "carga": self.carga.pk, "objetivo": "OA 16: vistas de figuras 3D", "tema": "vistas",
            "cantidad": 3, "cantidad_desarrollo": 2, "dificultad": "media",
        })
        self.prueba = InstrumentoIA.objects.get()

    def agregar_figuras(self):
        contenido = self.prueba.contenido
        contenido["preguntas"][0].update(figuras=[CUBOS], dibujos_alternativas=DIBUJOS)
        contenido["preguntas"][3].update(
            figuras=[{"tipo": "cuerpo", "forma": "caja", "medidas": {"largo": "24 cm", "alto": "6 cm"}}],
            cuadriculas=[{"rotulo": "Frente", "columnas": 6, "filas": 4}, {"rotulo": "Lado derecho", "columnas": 3, "filas": 4}],
            escala="1 cuadradito = 6 cm")
        self.prueba.save()

    def test_ambas_versiones_dibujan_figuras_y_cuadriculas(self):
        self.aprobar()
        self.agregar_figuras()
        estudiante = self.client.get(reverse("ia_imprimir", args=[self.prueba.pk, "estudiante"])).content.decode()
        docente = self.client.get(reverse("ia_imprimir", args=[self.prueba.pk, "docente"])).content.decode()

        for pagina in (estudiante, docente):
            self.assertIn('aria-label="Construcción de 4 cubos"', pagina)
            self.assertIn('aria-label="Caja"', pagina)
            self.assertEqual(pagina.count('class="dibujo-alternativa"'), 4)
        self.assertIn('class="cuadriculas-pregunta"', estudiante)
        self.assertIn("Escala: 1 cuadradito = 6 cm", estudiante)
        self.assertIn("Lado derecho", estudiante)
        # Las vistas correctas solo van en la pauta.
        self.assertIn("Vistas correctas", docente)
        self.assertNotIn("Vistas correctas", estudiante)
        documento = contexto_documento(self.prueba, "estudiante")["documento"]
        self.assertEqual(documento["preguntas"][3]["cuadriculas"][0]["rotulo"], "Frente")

    def test_codigo_de_criterio_no_se_repite_en_pruebas_antiguas(self):
        self.aprobar()
        contenido = self.prueba.contenido
        contenido["preguntas"][3]["criterios"][0]["nombre"] = "P4 · Dibujos de las vistas"
        self.prueba.save()
        pagina = self.client.get(reverse("ia_imprimir", args=[self.prueba.pk, "estudiante"]))
        self.assertNotContains(pagina, "P4 · P4")

    def test_el_editor_conserva_las_figuras_y_permite_quitarlas(self):
        self.agregar_figuras()
        pagina = self.client.get(reverse("ia_instrumento", args=[self.prueba.pk])).content.decode()
        self.assertIn("Dibujos de la pregunta", pagina)
        valores = {m[1]: html.unescape(m[3]) for m in re.finditer(r'name="(p(\d)_dibujos)" value="([^"]*)"', pagina)}
        self.assertEqual(set(valores), {"p0_dibujos", "p3_dibujos"})

        self.post_editor("guardar", **valores, p0_alt0="", p0_alt1="", p0_alt2="", p0_alt3="")
        self.prueba.refresh_from_db()
        primera, cuarta = self.prueba.contenido["preguntas"][0], self.prueba.contenido["preguntas"][3]
        self.assertEqual(primera["figuras"], [CUBOS])
        self.assertEqual(len(primera["dibujos_alternativas"]), 4)
        self.assertEqual(cuarta["escala"], "1 cuadradito = 6 cm")

        self.post_editor("guardar", **valores, p3_quitar_dibujos="on")
        self.prueba.refresh_from_db()
        self.assertNotIn("figuras", self.prueba.contenido["preguntas"][3])
        self.assertIn("figuras", self.prueba.contenido["preguntas"][0])

    def test_dibujos_manipulados_se_vuelven_a_validar(self):
        self.post_editor("guardar", p0_dibujos='{"figuras": [{"tipo": "cubos", "alturas": [[99]]}], "otro": 1}')
        self.prueba.refresh_from_db()
        self.assertNotIn("figuras", self.prueba.contenido["preguntas"][0])

    def test_aviso_si_quedo_una_figura_sin_dibujar(self):
        self.prueba.contenido["preguntas"][1]["enunciado"] += " [Figura: una pirámide]"
        self.prueba.save()
        self.assertContains(self.client.get(reverse("ia_instrumento", args=[self.prueba.pk])),
                            "describe un dibujo entre corchetes")
