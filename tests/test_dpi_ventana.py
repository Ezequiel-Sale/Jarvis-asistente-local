"""Textos al tamaño del monitor (2026-11-28: en la tele 4K al 300 % se veían diminutos)."""

import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from jarvis_tools import crear_registro_herramientas
from test_ventana_unica import _Vista


class DpiTests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Sin Tk: {error}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.root.tk.call("tk", "scaling", 96 / 72)
        with patch("jarvis_core.obtener_preferencia", return_value=None):
            self.vista = _Vista(self.root, crear_registro_herramientas(Mock()))

    def test_fonts_and_sidebar_follow_the_monitor_dpi(self) -> None:
        self.root.update()
        alto_antes = self.vista.page_title.winfo_reqheight()
        self.vista._aplicar_dpi(288)
        self.root.update()
        self.assertGreater(self.vista.page_title.winfo_reqheight(), alto_antes * 2.5)
        self.assertEqual(int(self.vista._sidebar_contenedor.cget("width")), 750)
        self.assertEqual(int(self.vista.status.cget("wraplength")), 630)
        self.vista._aplicar_dpi(96)
        self.root.update()
        self.assertLessEqual(abs(self.vista.page_title.winfo_reqheight() - alto_antes), 1)
        self.assertEqual(int(self.vista._sidebar_contenedor.cget("width")), 250)

    def test_title_bar_mode_is_set_before_the_window(self) -> None:
        """2026-11-30: la barra del título quedaba con la escala del arranque (per-monitor v1)."""
        import inspect

        import jarvis_app

        fuente = inspect.getsource(jarvis_app.main)
        self.assertLess(fuente.index("dpi_por_monitor()"), fuente.index("root = tk.Tk()"))
        with patch("ctypes.windll") as windll:  # sin tocar el modo del proceso de los tests
            self.assertTrue(jarvis_app.dpi_por_monitor())
            for llamada in (windll.user32.SetProcessDpiAwarenessContext, windll.user32.SetThreadDpiAwarenessContext):
                self.assertEqual(llamada.call_args.args[0].value, (1 << 64) - 4)
            windll.user32.SetThreadDpiAwarenessContext.return_value = None
            with self.assertLogs(level="WARNING"):
                self.assertFalse(jarvis_app.dpi_por_monitor())


if __name__ == "__main__":
    unittest.main()
