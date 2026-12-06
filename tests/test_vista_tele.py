"""Página 📺 TELE igual a la del celular y adaptable al ancho (2026-11-23; 2026-12-02)."""

import time
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

import jarvis_theme
import jarvis_ui_tele as tele
from jarvis_tools import crear_registro_herramientas
from test_ventana_unica import _Vista


class CalculosTests(unittest.TestCase):
    def test_columns_for_width(self):
        self.assertEqual(tele.columnas_para(520, 170), 3)
        self.assertEqual(tele.columnas_para(100, 170), 1)
        self.assertEqual(tele.columnas_para(5000, 170), 6)

    def test_chips_flow_to_next_row(self):
        self.assertEqual(tele.repartir([100, 100, 100], 250), [0, 0, 1])
        self.assertEqual(tele.repartir([300, 50], 200), [0, 1])  # una sola más ancha que todo: igual va

    def test_status_texts_like_the_phone(self):
        self.assertEqual(tele.texto_estado("Encendida", "on"), "●  TELE ENCENDIDA")
        self.assertEqual(tele.texto_estado("Apagada", "off"), "●  TELE APAGADA")
        self.assertEqual(tele.texto_estado("Sin conexión", "error"), "●  SIN CONEXIÓN")
        self.assertEqual(tele.texto_detalle("TV de Habitación", "Encendida", "YouTube · Volumen 8", "on"),
                         "TV de Habitación · YouTube · Volumen 8")
        self.assertIn("en reposo", tele.texto_detalle("TV de Habitación", "Apagada", "", "off"))

    def test_rounded_shape_fits(self):
        puntos = tele.puntos_redondeados(0, 0, 100, 40, 12)
        self.assertEqual(len(puntos), 24)
        self.assertTrue(all(0 <= x <= 100 for x in puntos[0::2]) and all(0 <= y <= 40 for y in puntos[1::2]))


class PaginaTests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Sin Tk: {error}")
        self.addCleanup(self.root.destroy)
        self.addCleanup(jarvis_theme.activar, "cian")
        with patch("jarvis_core.obtener_preferencia", return_value=None):
            self.vista = _Vista(self.root, crear_registro_herramientas(Mock()))
        self.vista._tv_button = Mock()
        self.vista._show_page("tele")

    def esperar(self, segundos=0.4):
        fin = time.monotonic() + segundos
        while time.monotonic() < fin:
            self.root.update()
            time.sleep(0.02)

    def botones(self):
        """Botones dibujados de la página, por el texto que muestran."""
        salida, pendientes = {}, [self.vista._pages["tele"]]
        while pendientes:
            w = pendientes.pop()
            pendientes.extend(w.winfo_children())
            if isinstance(w, tele.Boton):
                for item in w.find_all():
                    if w.type(item) == "text":
                        salida[w.itemcget(item, "text")] = w
        return salida

    def test_buttons_go_to_the_tv(self):
        self.esperar(0.2)
        self.vista._tv_power_toggle()  # estado desconocido: prende
        botones = self.botones()
        for texto in ("HDMI 3", "Atrás", "Silencio", "Netflix"):
            botones[texto]._accion(0)
        volumen = botones["V O L"]
        volumen._accion(0)  # mitad izquierda: baja (sin depender del ancho: en el CI la ventana puede no verse)
        volumen._accion(100_000)
        self.vista._paint_tv_status("TV", "Encendida", "", "on")
        self.vista._tv_power_toggle()  # prendida: apaga
        acciones = [c.args[0] for c in self.vista._tv_button.call_args_list]
        self.assertEqual(acciones, ["power_on", "hdmi3", "back", "mute", "app:netflix", "volume_down", "volume_up",
                                    "power_off"])

    def test_status_and_learned_apps(self):
        self.vista._paint_tv_status("TV de Habitación", "Sin conexión", "Puede estar apagada.", "error")
        self.assertEqual(self.vista.tv_page_name.cget("text"), "TV de Habitación")
        self.assertEqual(self.vista.tv_page_pill.cget("text"), "●  SIN CONEXIÓN")
        self.assertEqual(self.vista.tv_page_detail.cget("text"), "Puede estar apagada.")
        self.vista._render_tv_apps([("netflix", "Netflix"), ("zeus", "Zeus")])
        self.esperar(0.1)
        self.assertIn("Zeus", self.botones())
        self.assertEqual(len(self.vista._tv_apps_grid.winfo_children()), 2)

    def test_dpad_zones(self):
        """Por ángulo y distancia al centro (sin clics de verdad: en el CI la ventana puede no verse)."""
        lado = int(self.vista._tv_cruz.cget("width"))
        c = lado / 2
        zona = self.vista._tv_zona_en
        self.assertEqual([zona(c, c), zona(c, 12), zona(lado - 12, c), zona(c, lado - 12), zona(12, c)],
                         ["ok", "up", "right", "down", "left"])
        self.assertIsNone(zona(1, 1))  # la esquina, fuera del círculo

    def test_two_columns_wide_one_column_narrow(self):
        def columnas_de_la_derecha():
            return "dos" if self.vista._tv_columnas == 2 else "una"

        # El CI de GitHub tiene una pantalla de 1024×768 y Tk limita la ventana a la pantalla.
        self.root.maxsize(4000, 4000)

        def esperar_columnas(esperadas):
            # El reacomodo va postergado: con 0,4 s fijos a veces no llegaba (2026-12-05).
            fin = time.monotonic() + 3.0
            while columnas_de_la_derecha() != esperadas and time.monotonic() < fin:
                self.esperar(0.1)
            return columnas_de_la_derecha()

        self.root.geometry("1500x900")
        self.assertEqual(esperar_columnas("dos"), "dos")
        self.root.geometry("950x900")
        self.assertEqual(esperar_columnas("una"), "una")


if __name__ == "__main__":
    unittest.main()
