"""«Reiniciá Claude» (2026-12-04): la orden y el orden de los pasos, sin tocar la barra de tareas real."""

import unittest

import jarvis_claude
import jarvis_reiniciar_claude as r


class FrasesTests(unittest.TestCase):
    def test_phrases(self) -> None:
        for frase in ("Reiniciá Claude", "reinicia claude code", "Jarvis, reiniciá a Claude por favor",
                      "Claude se colgó", "resetea claude",
                      # Como las transcribió Whisper el 2026-12-04:
                      "Reiniciar Cloud Decode", "Reinisia Claude Kode", "Reynísia Klaut Kodi.", "Reinicia Claudia"):
            self.assertEqual(r.detectar(frase), ("restart_claude", {}), frase)
        for frase in ("reiniciá la pc", "Claude, reiniciá el servidor", "reiniciá chrome"):
            self.assertIsNone(r.detectar(frase), frase)
        # No se la manda a Claude Code como mensaje.
        self.assertIsNone(jarvis_claude.detectar("Reiniciá Claude"))


class PasosTests(unittest.TestCase):
    def test_uses_the_tray_menu_when_open(self) -> None:
        pasos = []
        texto = r.reiniciar(abierto=lambda: True, por_menu=lambda: pasos.append("menu"),
                            abrir=lambda: pasos.append("abrir"))
        self.assertEqual(pasos, ["menu"])
        self.assertIn("Reiniciar Claude", texto)

    def test_opens_it_when_closed(self) -> None:
        pasos = []
        texto = r.reiniciar(abierto=lambda: False, por_menu=lambda: pasos.append("menu"),
                            abrir=lambda: pasos.append("abrir"))
        self.assertEqual(pasos, ["abrir"])
        self.assertIn("lo abrí", texto)


if __name__ == "__main__":
    unittest.main()
