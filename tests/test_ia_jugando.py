"""Con un juego abierto la IA no se inicia por ningún camino (2026-12-26). Sin Ollama real."""

import re
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import jarvis_agent as A
import jarvis_core as core
from jarvis_commands import detectar_comando_gpu


class JugandoTests(unittest.TestCase):
    def setUp(self):
        self.juegos = {"GTA VI"}
        core.configurar_ia_en_pausa(lambda: self.juegos)
        self.addCleanup(core.configurar_ia_en_pausa, None)

    def test_nada_llama_a_ollama(self):
        import jarvis_aprendizaje
        import jarvis_documentos
        import jarvis_piloto
        import jarvis_vision

        with patch("requests.post", side_effect=AssertionError("llamó a Ollama")), \
                patch("requests.get", side_effect=AssertionError("llamó a Ollama")):
            for pedir in (lambda: A._request_chat([], []), lambda: core.procesar_llm("hola"),
                          lambda: jarvis_documentos.preguntar_al_modelo("a", "b", "c"),
                          lambda: jarvis_piloto.pedir_al_modelo([]), lambda: jarvis_vision._pedir_analisis(b"", "¿qué es?"),
                          lambda: jarvis_aprendizaje.extraer_hechos("x")):
                with self.assertRaisesRegex(core.IAEnPausa, "modo juego"):
                    pedir()
            self.assertFalse(A.precargar_modelo())
            self.assertFalse(A.calentar())

    def test_todo_uso_de_ollama_pregunta_antes(self):
        """Un módulo nuevo que le pida algo al modelo tiene que llamar a ``exigir_ia`` (o mirar ``ia_en_pausa``)."""
        raiz = Path(core.__file__).parent
        for archivo in raiz.glob("jarvis_*.py"):
            texto = archivo.read_text(encoding="utf-8")
            if re.search(r"core\.LLM_URL[^\n]*/(?:chat|embed)\"", texto):
                self.assertRegex(texto, r"exigir_ia\(\)|ia_en_pausa\(\)", archivo.name)

    def test_el_juego_se_abre_a_mitad_de_la_consulta(self):
        with patch.object(A, "_procesar_con_herramientas", side_effect=core.IAEnPausa()):
            respuesta = A.procesar_con_herramientas("abrí el juego y contame algo", "c", Mock(), Mock())
        self.assertIn("modo juego", respuesta)

    def test_al_cerrar_el_juego_vuelve(self):
        self.juegos.clear()
        core.exigir_ia()
        self.assertFalse(core.ia_en_pausa())

    def test_respuesta(self):
        with self.assertLogs(level="INFO") as registro:
            texto = A.respuesta_en_pausa("Aplica el tema de " + "ayer " * 40)
        self.assertIn("Va a la IA (frenada", registro.output[0])
        self.assertLess(len(texto), 240)
        self.assertIn("completo", A.respuesta_en_pausa("Desactivá"))  # falta qué: se pregunta, como siempre


class UndervoltTests(unittest.TestCase):
    def test_mal_oido(self):
        for frase in ("Aplica el underworld.", "Apica el undervolve", "Aplica en underbolt", "Aplica Underwoods", "aplica el humberball"):
            esperado = None if "humberball" in frase else ("apply_gpu_profile", {})
            self.assertEqual(detectar_comando_gpu(frase), esperado, frase)
        for frase in ("pon underworld", "abre el undertale", "aplica el android", "aplica el tema oscuro"):
            self.assertIsNone(detectar_comando_gpu(frase), frase)


if __name__ == "__main__":
    unittest.main()
