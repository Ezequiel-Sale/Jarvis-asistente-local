"""Ajustes en tarjetas (2026-12-31): lo que leen, que nada se corte ni se pise, y los colores. Los clics, en test_clics_ventana."""

import re
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

import jarvis_iconos
import jarvis_monitor_view
import jarvis_ui_ajustes_paginas as p
import jarvis_ui_ajustes_tarjetas as a


class LecturaTests(unittest.TestCase):
    def test_lo_que_dice_un_boton(self):
        for texto, espera in (("▤  AVISO FLOTANTE: SÍ", True), ("AUDIO ON", True), ("HEY JARVIS OFF", False), ("☀  RESUMEN: NO", False),
                              ("GESTOS …", None), ("SIN MICRÓFONO", None), ("", None), ("PAUSA AUTOMÁTICA ON", True)):
            self.assertIs(a.encendido(texto), espera, texto)

    def test_los_iconos_existen(self):
        for nombre in ("mic", "tele", "paleta", "juegos", "mano", "vinculo", "encendido", "lupa", "deshacer", "documento", "codigo", "bajar", "sol", "campana_linea", "actualizar", "celular", "mundo", "info", "mas",
                       "copiar", "foto", "camaras", *(c for c, _t in a._Dock.DOCK)):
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

    def test_las_paginas_en_cualquier_tamano(self):
        """Nada se corta, se encima ni queda más allá de lo que se puede desplazar; y cada una tiene todas sus tarjetas."""
        V = jarvis_monitor_view.MonitorVista
        app, vista = self.app, self.vista
        app._monitor_views = [V(1, "Monitor largo", True, (0, 0, 1920, 1080), 100, True), V(2, "Otro", True, (-1920, 0, 1920, 1080), 100, False), V(3, "Tele", False, None, None, False)]
        app.__dict__["mobile"] = Mock()
        app.mobile.vinculacion.vinculados.return_value = [("a", "Celular de prueba", "2026-01-05 10:20"), ("b", "Otro", "2026-02-06 11:30")]
        app.mobile_button.configure(text="▯  CELULAR: SÍ")
        app.gesture_hand_button.configure(text="✋  MANO: IZQUIERDA")
        app.gesture_monitor_button.configure(text="🖱  PUNTERO: MONITOR 3")
        app.mobile_info.configure(text="Esperando a Tailscale: no está conectado en esta PC.")
        app.mobile_code.configure(text="Código: 123 456   (vale 5 minutos)")
        app.tv_settings_status.configure(text="Esperando el código que muestra la tele…")
        app.search_info.configure(text="Este mes llevas 6 búsquedas en Tavily; te quedan 994 de 1000.")
        app.oraculo_info.configure(text="2310 archivos y commits · 26747 fragmentos · indexando (12 pendientes)")
        app.__dict__["_correcciones_aprendidas"] = {f"palabra{i}": f"correcta{i}" for i in range(9)}
        self.addCleanup(app.__dict__.pop, "mobile")
        self.addCleanup(app.__dict__.__setitem__, "_monitor_views", [])
        paginas = vista.paginas
        vista.abrir("voz")
        self.addCleanup(vista.volver)
        c = paginas.lienzo
        for ancho, alto in self.TAMANOS:
            for grupo, filas in p.PAGINAS.items():
                with self.subTest(ancho=ancho, alto=alto, grupo=grupo), patch.object(c, "winfo_width", return_value=ancho), \
                        patch.object(c, "winfo_height", return_value=alto):
                    paginas.mostrar(grupo, "palabras" if grupo == "voz" else "")
                    self.assertEqual(set(paginas._lugares), {n for fila in filas for n in fila})
                    largo = paginas.H * paginas.s
                    zonas = list(paginas.zonas.values())
                    for i, z in enumerate(zonas):
                        self.assertTrue(-1 <= z.x and z.x + z.w <= ancho + 1 and z.y + z.h <= largo + 1, z.nombre)
                        for otra in zonas[i + 1:]:
                            pisa = min(z.x + z.w, otra.x + otra.w) - max(z.x, otra.x) > 2 and min(z.y + z.h, otra.y + otra.h) - max(z.y, otra.y) > 2
                            self.assertFalse(pisa, (z.nombre, otra.nombre))
                    textos = [(c.itemcget(i, "text"), c.bbox(i)) for i in c.find_withtag("dib") if c.type(i) == "text"]
                    for i, (texto, (x0, y0, x1, y1)) in enumerate(textos):
                        self.assertFalse(texto.endswith("…") and texto != "…" and "tele…" not in texto, texto)
                        self.assertTrue(-1 <= x0 and x1 <= ancho + 1, texto)
                        for otro, (a0, b0, a1, b1) in textos[i + 1:]:
                            self.assertFalse(min(x1, a1) - max(x0, a0) > 1 and min(y1, b1) - max(y0, b0) > 6 * max(1, paginas.s), (texto, otro))

    def test_la_marca_dura_lo_mismo_al_abrirla_dos_veces(self):
        """El reloj de la primera vez apagaba la marca de la segunda (2026-12-31)."""
        paginas = self.vista.paginas
        self.addCleanup(self.vista.volver)
        self.vista.abrir("juego", "camaras")
        primero = paginas._apagar
        self.vista.abrir("juego", "camaras")
        self.assertNotEqual(paginas._apagar, primero)
        self.assertNotIn(primero, self.root.tk.splitlist(self.root.tk.call("after", "info")))
        self.assertEqual(paginas.m.resaltada, "camaras")
        paginas._sin_marca()
        self.assertEqual(paginas.m.resaltada, "")

    def test_cada_ajuste_del_buscador_tiene_su_tarjeta(self):
        """Un ajuste nuevo en la página de siempre que no esté en las tarjetas no se vería en ningún lado."""
        tarjetas = {n for filas in p.PAGINAS.values() for fila in filas for n in fila}
        for grupo, marco in self.app._ajustes_grupos.items():
            for tarjeta in marco.winfo_children():
                textos = [str(w.cget("text")) for w in a._descendientes(tarjeta) if isinstance(w, tk.Label) and str(w.cget("text")).strip()]
                titulo = re.sub(r" \(\d+\)$", "", textos[0])
                self.assertIn(p.TARJETA_DE.get(titulo), tarjetas, titulo)
                self.assertIn(p.TARJETA_DE[titulo], {n for fila in p.PAGINAS[grupo] for n in fila}, titulo)
        for nombre in tarjetas - set(p.LLAVES):
            self.assertTrue(callable(getattr(self.vista.paginas, f"_t_{nombre}")), nombre)

    def test_el_horario_en_la_barra(self):
        self.assertEqual(p.tramos("00:00", "06:00"), [(0.0, 0.25)])
        self.assertEqual(p.tramos("18:00", "06:00"), [(0.0, 0.25), (0.75, 1.0)])
        self.assertEqual(p.tramos("03:00", "03:00"), [(0.0, 1.0)])
        self.assertEqual(p.tramos("", "x"), [])
        self.assertEqual(p.en_palabras("2026-01-05 10:20"), "5 de enero de 2026, 10:20")
        self.assertEqual(p.en_palabras("?"), "?")


if __name__ == "__main__":
    unittest.main()
