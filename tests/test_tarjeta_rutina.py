"""«¿Autorizas esta acción?» de «Programar rutina» en texto (2026-12-13): antes mostraba el JSON de los pasos."""

import json
import unittest

import jarvis_cards as cards

PASOS = [
    {"tool": "window_control", "arguments": {"app": "jarvis", "action": "window_focus"}},
    {"tool": "move_window", "arguments": {"app": "claude", "monitor": 2, "position": "right"}},
]


class TarjetaRutinaTests(unittest.TestCase):
    def test_nombre_cuando_y_pasos_en_palabras(self):
        texto = cards.describir_paso("schedule_routine", {
            "name": "Acomodar monitores", "steps_json": json.dumps(PASOS), "trigger": "phrase",
            "phrases": "acomodar monitores, ordená las ventanas"})
        self.assertEqual(texto.splitlines(), [
            "Nombre: Acomodar monitores",
            "Cuándo: al decir «acomodar monitores» o «ordená las ventanas»",
            "Pasos:",
            "  1. Traer al frente la ventana de jarvis",
            "  2. Mover la ventana de claude al monitor 2 a la derecha",
        ])
        self.assertNotIn("{", texto)

    def test_por_horario_una_vez_y_automatica(self):
        texto = cards.describir_paso("schedule_routine", {
            "name": "Apagar la tele", "time": "23:00", "days": "1,2,3,4,5", "once": True, "automatic": True,
            "steps_json": json.dumps([{"tool": "tv_control", "arguments": {"action": "power_off"}}])})
        self.assertIn("Cuándo: a las 23:00, de lunes a viernes, una sola vez", texto)
        self.assertIn("1. Apagar la tele", texto)
        self.assertTrue(texto.endswith("Se ejecuta sin preguntar"))

    def test_pasos_ilegibles_no_rompen_la_tarjeta(self):
        texto = cards.describir_paso("schedule_routine", {"name": "X", "steps_json": "{roto", "trigger": "raro"})
        self.assertEqual(texto, "Nombre: X\nPasos: no se pudieron leer")


if __name__ == "__main__":
    unittest.main()
