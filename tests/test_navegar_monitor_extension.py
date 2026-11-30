"""«Navega a X en el monitor N» (2026-11-30: con el teclado no navegó y Jarvis dijo que sí). Sin ventanas reales."""

import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import jarvis_app_herramientas
import jarvis_windows

URL = "https://youtube.com"


def nada(_segundos):
    pass


class NavegarEnMonitorTests(unittest.TestCase):
    def navegar(self, *, conectada=True, al_frente=True, abre=True, cambia=True, ventanas=(10, 20), new_tab=False):
        user32 = Mock()
        user32.MonitorFromWindow.side_effect = lambda hwnd, _m: {10: 1, 20: 2}[hwnd]
        self.user32 = user32
        with patch("jarvis_vision.listar_monitores", return_value=[]), \
                patch("jarvis_vision.elegir_monitor", return_value=Mock()), \
                patch("jarvis_windows._user32", return_value=user32), \
                patch("jarvis_windows._monitor_destino", return_value=2), \
                patch("jarvis_windows.listar_ventanas", return_value=[]), \
                patch("jarvis_windows.mover", return_value=True), \
                patch("jarvis_windows.titulo_de", return_value="Twitch"), \
                patch("jarvis_windows.esperar_pagina", return_value=cambia), \
                patch("jarvis_windows.enfocar_y_esperar", return_value=al_frente) as self.enfocar, \
                patch("jarvis_system.obtener_ventanas_brave", return_value=list(ventanas)), \
                patch("jarvis_system.interactuar_con_ventana_brave", return_value=True) as self.teclado, \
                patch("jarvis_brave.disponible", return_value=conectada), \
                patch("jarvis_brave.abrir_url", return_value=abre) as self.abrir, \
                patch("jarvis_pestanas._ventana_nueva", return_value=Mock(hwnd=30)), \
                patch.object(jarvis_app_herramientas.subprocess, "Popen") as self.popen:
            return jarvis_app_herramientas.HerramientasMixin._navegar_en_monitor(
                Mock(), URL, Path("brave.exe"), 1, new_tab)

    def test_usa_la_extension_en_la_ventana_de_ese_monitor(self):
        self.assertEqual(self.navegar(), f"Abrí {URL} en Brave, en el monitor 1.")
        self.enfocar.assert_called_once_with(20, self.user32)
        self.abrir.assert_called_once_with(URL, nueva=False)
        self.teclado.assert_not_called()

    def test_pestana_nueva(self):
        self.assertIn("pestaña nueva", self.navegar(new_tab=True))
        self.abrir.assert_called_once_with(URL, nueva=True)

    def test_sin_foco_o_sin_extension_usa_el_teclado(self):
        for caso in ({"conectada": False}, {"al_frente": False}, {"abre": False}):
            with self.subTest(caso=caso):
                self.assertIn("monitor 1", self.navegar(**caso))
                self.teclado.assert_called_once()
                self.assertEqual(self.teclado.call_args.args[3]([10, 20]), 20)
        self.navegar(al_frente=False)
        self.abrir.assert_not_called()  # navegaría en otra ventana

    def test_teclado_sin_efecto_es_un_error(self):
        with self.assertRaisesRegex(RuntimeError, "no cambió"):
            self.navegar(conectada=False, cambia=False)

    def test_sin_ventana_en_ese_monitor_abre_una(self):
        self.assertIn("ventana nueva", self.navegar(ventanas=(10,)))
        self.popen.assert_called_once()


class EsperasTests(unittest.TestCase):
    def test_esperar_pagina(self):
        titulos = iter(["Twitch - Brave", "YouTube - Brave"])
        self.assertTrue(jarvis_windows.esperar_pagina(1, "Twitch - Brave", URL, titulo=lambda: next(titulos),
                                                      dormir=nada))
        self.assertFalse(jarvis_windows.esperar_pagina(1, "Twitch - Brave", URL, titulo=lambda: "Twitch - Brave",
                                                       dormir=nada))
        self.assertTrue(jarvis_windows.esperar_pagina(1, "YouTube - Brave", "https://www.youtube.com",
                                                      titulo=lambda: "YouTube - Brave", dormir=nada))

    def test_enfocar_y_esperar(self):
        user32 = Mock()
        user32.GetForegroundWindow.return_value = 5
        user32.IsIconic.return_value = False
        self.assertTrue(jarvis_windows.enfocar_y_esperar(5, user32, dormir=nada))
        self.assertFalse(jarvis_windows.enfocar_y_esperar(6, user32, dormir=nada))
        user32.SetForegroundWindow.assert_called_once_with(6)


if __name__ == "__main__":
    unittest.main()
