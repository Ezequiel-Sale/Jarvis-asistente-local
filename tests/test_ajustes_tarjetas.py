"""Ajustes en tarjetas (2026-12-31): lo que leen, que nada se corte ni se pise, y los colores. Los clics, en test_clics_ventana."""

import tkinter as tk
import unittest
from unittest.mock import Mock, patch

import jarvis_iconos
import jarvis_monitor_view
import jarvis_theme
import jarvis_ui_ajustes_tarjetas as a


class LecturaTests(unittest.TestCase):
    def test_lo_que_dice_un_boton(self):
        for texto, espera in (("▤  AVISO FLOTANTE: SÍ", True), ("AUDIO ON", True), ("HEY JARVIS OFF", False), ("☀  RESUMEN: NO", False),
                              ("GESTOS …", None), ("SIN MICRÓFONO", None), ("", None), ("PAUSA AUTOMÁTICA ON", True)):
            self.assertIs(a.encendido(texto), espera, texto)

    def test_los_iconos_existen(self):
        for nombre in ("mic", "tele", "paleta", "juegos", "mano", "vinculo", "encendido", "lupa", "deshacer", *(c for c, _t in a._Dock.DOCK)):
            self.assertIn(nombre, jarvis_iconos.FIGURAS)
            self.assertIsNotNone(jarvis_iconos.imagen(nombre, "#8CC8F0", 22).getbbox(), nombre)


class VistaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as error:
            raise unittest.SkipTest(f"Sin Tk: {error}")
        from jarvis_tools import crear_registro_herramientas
        from test_ventana_unica import _Vista

        with patch("jarvis_core.obtener_preferencia", return_value=None):
            cls.app = _Vista(cls.root, crear_registro_herramientas(Mock()))
        cls.vista = cls.app._ajustes_tarjetas
        cls.root.geometry("960x1010+0+0")
        cls.app._show_page("ajustes")
        cls.root.update()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def con(self, ancho, alto):
        """Las tarjetas dibujadas en una ventana de ese tamaño (sin depender de la pantalla)."""
        c = self.vista.lienzo
        with patch.object(c, "winfo_width", return_value=ancho), patch.object(c, "winfo_height", return_value=alto):
            self.vista.m = a.leer(self.app)
            self.vista.dibujar_todo()
        return self.vista

    TAMANOS = (960, 1010), (940, 640), (1200, 900), (1366, 700), (1900, 1000), (2560, 1400), (1000, 1800), (3800, 2000)

    def test_todo_esta_y_nada_se_pisa_ni_se_sale(self):
        V = jarvis_monitor_view.MonitorVista
        self.app._monitor_views = [V(1, "Uno", True, (0, 0, 1920, 1080), 100, True), V(2, "Dos", True, (-1920, 0, 1920, 1080), 100, False),
                                   V(3, "Tele", False, None, None, False)]
        self.addCleanup(self.app.__dict__.__setitem__, "_monitor_views", [])
        esperadas = {*a.INTERRUPTORES, *a.CICLOS, *(f"placa {c}" for c, _t in a.PLACA), *(f"tema {c[0]}" for c in a.TEMAS), "sensibilidad", "monitor 1",
                     "monitor 3", "voz probar", "voz cambiar", "tema_inicio", "cerrar", "camaras", "propios", "celular", "tele", "internet", "documentos",
                     *(f"grupo {g}" for g in ("voz", "pantallas", "apariencia", "juego", "gestos", "conexiones", "inicio")), *(c for c, _t in a._Dock.DOCK)}
        for ancho, alto in self.TAMANOS:
            with self.subTest(ancho=ancho, alto=alto):
                v = self.con(ancho, alto)
                self.assertLessEqual(esperadas - set(v.zonas), set())
                zonas = list(v.zonas.values())
                largo = max(alto, v.H * v.s)
                for i, z in enumerate(zonas):
                    self.assertGreaterEqual(z.x, -1, z.nombre)
                    self.assertLessEqual(z.x + z.w, ancho + 1, z.nombre)
                    self.assertLessEqual(z.y + z.h, largo + 1, z.nombre)
                    for otra in zonas[i + 1:]:
                        pisa = min(z.x + z.w, otra.x + otra.w) - max(z.x, otra.x) > 2 and min(z.y + z.h, otra.y + otra.h) - max(z.y, otra.y) > 2
                        self.assertFalse(pisa, (z.nombre, otra.nombre))

    def test_ningun_texto_se_corta_ni_se_encima(self):
        for ancho, alto in self.TAMANOS:
            with self.subTest(ancho=ancho, alto=alto):
                v = self.con(ancho, alto)
                c = v.lienzo
                textos = [(c.itemcget(i, "text"), c.bbox(i)) for i in c.find_withtag("dib") if c.type(i) == "text"]
                self.assertGreater(len(textos), 50)
                for i, (texto, (x0, y0, x1, y1)) in enumerate(textos):
                    self.assertFalse(texto.endswith("…") and len(texto) > 1, texto)
                    self.assertTrue(-1 <= x0 and x1 <= ancho + 1, texto)
                    for otro, (a0, b0, a1, b1) in textos[i + 1:]:
                        # 6 px: el aire de arriba y abajo de cada letra
                        self.assertFalse(min(x1, a1) - max(x0, a0) > 1 and min(y1, b1) - max(y0, b0) > 6 * max(1, v.s), (texto, otro))

    def test_la_lectura_de_los_valores(self):
        app = self.app
        app.mobile_info.configure(text="Dirección para la app:  x\nVinculados: Uno")
        app.tv_settings_status.configure(text="La tele está apagada (en reposo).")
        app.game_close_entry.delete(0, "end")
        app.game_close_entry.insert(0, "Docker, Claude")
        app.search_info.configure(text="Este mes llevas 0 búsquedas en Tavily; te quedan 1000 de 1000.")
        app.wakeword_button.configure(text="SIN MICRÓFONO")
        for entrada, valor in ((app.frigate_desde_entry, "00:00"), (app.frigate_hasta_entry, "07:00")):
            entrada.delete(0, "end")
            entrada.insert(0, valor)
        m = a.leer(app)
        self.assertEqual((m.valores["celular"], m.valores["tele"], m.valores["cerrar"], m.valores["internet"], m.valores["camaras"]),
                         ("Vinculado", "Vinculada", "2 programas", "Tavily", "00:00 a 07:00"))
        self.assertEqual(m.avisos, {"activacion": "Sin micrófono"})
        app.wakeword_button.configure(text="HEY JARVIS ON")
        app.mobile_info.configure(text="Esperando a Tailscale: no está conectado en esta PC.")
        app.tv_settings_status.configure(text="La tele no está vinculada todavía (⚙ Ajustes → Televisor → VINCULAR).")
        app.game_close_entry.delete(0, "end")
        m = a.leer(app)
        self.assertEqual((m.valores["celular"], m.valores["tele"], m.valores["cerrar"], m.avisos), ("Sin Tailscale", "Sin vincular", "nada", {}))

    def test_un_cambio_por_voz_se_ve_solo(self):
        self.app.floating_button.configure(text="▤  AVISO FLOTANTE: NO")
        self.vista.refrescar()
        dibujos = self.vista.dibujos
        self.vista.mirar()
        self.assertEqual(self.vista.dibujos, dibujos)  # sin cambios no se vuelve a dibujar
        self.app.floating_button.configure(text="▤  AVISO FLOTANTE: SÍ")
        self.vista.mirar()
        self.assertIs(self.vista.m.llaves["aviso"], True)
        self.assertEqual(self.vista.dibujos, dibujos + 1)

    def test_la_pagina_del_grupo_con_estos_colores(self):
        self.vista.abrir("voz")
        self.addCleanup(self.vista.volver)
        fuera = set()
        for tema in jarvis_theme.TEMAS.values():
            fuera |= {tema[n].upper() for n in ("BG", "PANEL", "PANEL_LIGHT", "CYAN", "MUTED")}
        self.app.audio_toggle_button.configure(fg=jarvis_theme.CYAN)  # como lo pinta su refresco
        self.vista.tenir()
        for w in a._descendientes(self.app._ajustes_grupos["voz"]):
            if isinstance(w, (tk.Label, tk.Button)):
                self.assertNotIn(str(w.cget("bg")).upper(), fuera, w)
                self.assertNotIn(str(w.cget("fg")).upper(), fuera, w)


if __name__ == "__main__":
    unittest.main()
