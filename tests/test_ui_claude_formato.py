"""Sección Claude (2026-12-04, diseño «Conversación»): el formato de las respuestas, sin Tk."""

import unittest

import jarvis_ui_claude as ui


class FormatoTests(unittest.TestCase):
    def test_blocks(self) -> None:
        texto = ("Te propongo 10 disparadores.\nHoy tiene 12.\n\n**Los que mejor encajan:**\n"
                 "1. **Al volver a la PC**: te resume los mensajes.\n2. **Al bloquear Windows**: para «me voy».\n\n"
                 "- uno\n- dos\n\n```\nprint('hola')\n```")
        self.assertEqual(ui.bloques(texto), [
            ("parrafo", "Te propongo 10 disparadores. Hoy tiene 12."),
            ("titulo", "Los que mejor encajan"),
            ("numerada", [("1", "Al volver a la PC", "te resume los mensajes."),
                          ("2", "Al bloquear Windows", "para «me voy».")]),
            ("lista", ["uno", "dos"]),
            ("codigo", "print('hola')"),
        ])

    def test_numbered_without_title_and_inline_styles(self) -> None:
        self.assertEqual(ui.bloques("1. Corré los tests"), [("numerada", [("1", "", "Corré los tests")])])
        self.assertEqual(ui.segmentos("Editá **jarvis_ui.py** y `F9`"),
                         [("Editá ", ""), ("jarvis_ui.py", "negrita"), (" y ", ""), ("F9", "codigo")])
        self.assertEqual(ui.texto_plano("**Hola** `x`"), "Hola x")


if __name__ == "__main__":
    unittest.main()
