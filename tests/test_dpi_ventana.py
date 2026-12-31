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
        # 2026-12-06: el vigilante del DPI (``_vigilar_dpi``, a los 1,5 s) se disparaba dentro de un
        # ``update()`` y devolvía la ventana al DPI real del monitor justo después del ``_aplicar_dpi`` del
        # test (fallaba si armar la vista tardaba más de 1,5 s). Los tests eligen el DPI ellos mismos.
        for pendiente in self.root.tk.splitlist(self.root.tk.call("after", "info")):
            guion = self.root.tk.splitlist(self.root.tk.call("after", "info", pendiente))[0]
            if "_vigilar_dpi" in str(guion):
                self.root.after_cancel(pendiente)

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

    def test_text_tags_and_canvas_texts_follow_the_dpi_too(self) -> None:
        """2026-12-03: el texto de la sección Claude (una etiqueta de un Text) salió gigante al cambiar de
        monitor: ``cget("font")`` no alcanza las etiquetas ni los textos de los lienzos."""
        texto = tk.Text(self.root, font=("Segoe UI", 10))
        texto.tag_configure("vacio", font=("Segoe UI", 10, "italic"))
        lienzo = tk.Canvas(self.root)
        item = lienzo.create_text(10, 10, text="OK", font=("Segoe UI", 17, "bold"))
        self.vista._aplicar_dpi(288)
        self.assertEqual(self.root.tk.splitlist(texto.tag_cget("vacio", "font"))[1], "-40")
        self.assertEqual(self.root.tk.splitlist(lienzo.itemcget(item, "font"))[1], "-68")
        self.vista._aplicar_dpi(96)
        self.assertEqual(self.root.tk.splitlist(texto.tag_cget("vacio", "font"))[1], "-13")
        self.assertEqual(self.root.tk.splitlist(lienzo.itemcget(item, "font"))[1], "-23")

    def test_rescale_command_forces_everything(self) -> None:
        from unittest.mock import Mock

        from jarvis_commands import detectar_reescalar_jarvis

        for frase in ("Arreglá el escalado de Jarvis", "Jarvis se ve muy chico", "reajustá jarvis"):
            self.assertEqual(detectar_reescalar_jarvis(frase), ("fix_jarvis_scaling", {}), frase)
        self.assertIsNone(detectar_reescalar_jarvis("arreglá el escalado del monitor 2"))  # el de Windows
        self.vista._dpi_ventana = lambda: 144
        self.vista._refresh_games_widget = Mock()
        self.assertIn("150 %", self.vista._reaplicar_escala())
        self.vista._refresh_games_widget.assert_called_once_with(reconstruir=True)
        self.assertEqual(int(self.vista._sidebar_contenedor.cget("width")), 375)

    def test_chat_is_refitted_after_a_big_dpi(self) -> None:
        """2026-12-03: tras pasar por la tele (288 DPI) y volver, el marco de los mensajes quedaba con el alto
        grande y el chat se veía vacío."""
        import time

        self.root.deiconify()
        self.root.geometry("1000x780")
        self.vista._show_page("chat")
        for i in range(6):
            self.vista._add_message("user", f"Mensaje {i}")
            self.vista._add_message("assistant", "Respuesta " + "texto largo " * 20)

        def esperar(segundos: float) -> None:
            fin = time.monotonic() + segundos
            while time.monotonic() < fin:
                self.root.update()
                time.sleep(0.02)

        esperar(0.5)
        for dpi in (288, 96):
            self.vista._dpi_aplicado = self.vista.__dict__.get("_dpi_aplicado") or 96
            self.vista._aplicar_dpi(dpi)
            esperar(2)
        self.assertEqual(self.vista.messages.winfo_height(), self.vista.messages.winfo_reqheight())
        region = [int(float(x)) for x in str(self.vista.chat_canvas.cget("scrollregion")).split()]
        self.assertEqual(region[3], self.vista.messages.winfo_reqheight())
        self.assertEqual(self.vista.chat_canvas.yview()[1], 1.0)

    def test_chat_height_is_watched_until_it_matches(self) -> None:
        """2026-12-07: al volver de la tele (monitor 3 como principal) el marco quedaba más alto que su
        contenido después de los reajustes a tiempo fijo y el chat se veía vacío."""
        mensajes = Mock()
        mensajes.winfo_exists.return_value = True
        alturas = iter([(4116, 3456), (3456, 3456)])
        actual = {}

        def alto():
            actual["par"] = next(alturas, (3456, 3456))
            return actual["par"][0]

        mensajes.winfo_height.side_effect = alto
        mensajes.winfo_reqheight.side_effect = lambda: actual["par"][1]
        self.vista.messages = mensajes
        self.vista._reacomodar_chat = Mock()
        programadas = []
        self.vista.root = Mock()
        self.vista.root.after.side_effect = lambda ms, f: programadas.append(f)
        self.vista._vigilar_alto_chat(3)
        self.vista._reacomodar_chat.assert_called_once()
        programadas.pop()()
        programadas.pop()()
        self.assertEqual(programadas, [])  # tres vueltas y termina
        self.vista._reacomodar_chat.assert_called_once()  # ya coincidía: no lo vuelve a tocar
        self.vista.root = self.root

    def test_only_the_visible_section_is_rebuilt_at_once(self) -> None:
        """2026-12-03 (fluidez): al cambiar de escala se rehace solo la sección a la vista; las demás, al entrar."""
        self.vista._show_page("chat")
        self.vista._dpi_aplicado = 96
        self.vista._aplicar_dpi(144)
        pendientes = self.vista._paginas_por_rehacer
        self.assertNotIn("chat", pendientes)
        self.assertIn("tele", pendientes)
        self.vista._show_page("tele")
        self.assertNotIn("tele", pendientes)
        self.vista._aplicar_dpi(96)

    def test_home_is_rebuilt_with_the_new_scale(self) -> None:
        """2026-12-07: con la tele como monitor principal Jarvis arranca a 288 DPI y pasa a su monitor; Inicio
        quedaba con las medidas de la tele (el reloj encima del saludo)."""
        import jarvis_ui_inicio_temas

        parche = patch.object(jarvis_ui_inicio_temas, "elegido", return_value="puente")  # los demás: test_inicio_temas
        parche.start()
        self.addCleanup(parche.stop)
        self.vista._rehacer_inicio()
        self.vista._show_page("inicio")
        vieja = self.vista._vista_inicio
        self.assertAlmostEqual(vieja.e, 1, places=1)
        self.vista._dpi_aplicado = 96
        self.vista._aplicar_dpi(288)
        nueva = self.vista._vista_inicio
        self.assertIsNot(nueva, vieja)
        self.assertAlmostEqual(nueva.e, 3, places=1)
        self.assertNotIn("inicio", self.vista._paginas_por_rehacer)
        self.assertTrue(self.vista.home_clock.winfo_exists())
        self.assertNotIn("--", self.vista.home_clock.cget("text"))  # el reloj de la vista nueva anda
        self.assertTrue(vieja.retirada)
        vieja.reloj()  # el reloj de la vista vieja ya no anda (no toca lo destruido)
        self.vista._aplicar_dpi(96)
        self.assertAlmostEqual(self.vista._vista_inicio.e, 1, places=1)

    def test_tk_scale_reset_by_windows_is_corrected(self) -> None:
        """2026-12-08: al apagarse y volver la tele (WM_DISPLAYCHANGE), Windows le devolvía a Tk la escala de la
        tele con la ventana en un monitor al 100 %: Cámaras salía al triple y el vigilante no lo notaba."""
        import jarvis_theme

        self.vista._dpi_aplicado = 96
        self.vista._dpi_ventana = lambda: 96
        self.vista._camaras = Mock(return_value=Mock(camaras=[]))
        vieja = self.vista._vista_camaras
        self.root.tk.call("tk", "scaling", 288 / 72)  # lo que hace Windows
        with patch.object(jarvis_theme, "_actual", "nebula"):
            self.vista._show_page("camaras")
            self.vista._vigilar_dpi()
        self.assertAlmostEqual(float(self.root.winfo_fpixels("1i")), 96, delta=1)
        nueva = self.vista._vista_camaras
        self.assertIsNot(nueva, vieja)
        familia, tamano = self.root.tk.splitlist(nueva.b_avisos.cget("font"))[:2]
        self.assertEqual((familia, tamano), ("Bahnschrift SemiBold", "-11"))  # en píxeles, a 96 DPI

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
