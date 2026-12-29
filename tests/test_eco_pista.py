"""Whisper copia a veces la pista alrededor de lo dicho (2026-12-13): «Claude Code. Nombres: Muéstrame la cámara
del frente. Claude Code. Nombres:». Sin modelo ni micrófono."""

import unittest
from unittest.mock import patch

import jarvis_core as core


class EcoPistaTests(unittest.TestCase):
    def test_quita_los_rotulos_de_la_pista(self):
        casos = {
            "Claude Code. Nombres: Muéstrame la cámara del frente. Claude Code. Nombres:":
                "Muéstrame la cámara del frente",
            "abre Claude Code. Nombres:": "abre Claude Code",
            "Órdenes para Jarvis: pausa el video": "pausa el video",
            "Claude Code: acomodar Jarvis": "acomodar Jarvis",  # 2026-12-18
            "Claude Code. ¿Qué hora es?": "¿Qué hora es?",
            "Volumen al 20. Claude Code.": "Volumen al 20",  # 2026-12-27
            "Volumen al 20. Nombres: Claude Code": "Volumen al 20",
        }
        for texto, esperado in casos.items():
            with self.subTest(texto=texto):
                self.assertEqual(core.quitar_eco_pista(texto), esperado)

    def test_lo_que_dice_el_usuario_queda(self):
        for texto in ("abre Claude Code", "Claude Code", "Claude Code.", "Claude, arregla el widget", "Claude: arregla el widget",
                      "Claude Code, arregla el widget", "Jarvis a la izquierda y Claude Code a la derecha", "cambia los nombres de las rutinas", "pon el monitor 2", ""):
            with self.subTest(texto=texto):
                self.assertEqual(core.quitar_eco_pista(texto), texto)

    def test_se_aplica_solo_con_pista(self):
        eco = "Claude Code. Nombres: hola"
        with patch("jarvis_stt_gpu.transcribir", return_value=eco), \
                patch.object(core, "prompt_stt", return_value="pista"), \
                patch.object(core, "registrar_latencia"):
            self.assertEqual(core.procesar_stt("audio.wav"), "hola")
            self.assertEqual(core.procesar_stt("audio.wav", pista=False), eco)

    def test_solo_la_pista_se_transcribe_de_nuevo_sin_ella(self):
        """2026-12-28: «Claude Code.» fue a la IA, que trajo la ventana de Claude."""
        for real in ("Pausa el video.", ""):
            with self.subTest(real=real), \
                    patch("jarvis_stt_gpu.transcribir", side_effect=["Claude Code.", real]) as transcribir, \
                    patch.object(core, "prompt_stt", return_value="pista"), \
                    patch.object(core, "registrar_latencia"):
                self.assertEqual(core.procesar_stt("audio.wav"), real)
                self.assertEqual([c.args[1] for c in transcribir.call_args_list], ["pista", ""])


if __name__ == "__main__":
    unittest.main()
