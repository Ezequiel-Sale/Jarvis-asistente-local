"""Los temas del Inicio (2026-12-31): datos, medidas y, con Tk, que cada uno se dibuje entero y se pueda tocar."""

import logging
import tkinter as tk
import types
import unittest
from datetime import datetime
from unittest.mock import Mock, patch

import jarvis_dashboard
import jarvis_ui_ajustes
import jarvis_ui_inicio as ini
import jarvis_ui_inicio_base as base
import jarvis_ui_inicio_temas as temas

GB = 1024**3
CLIMA = ("Ahora en Rosario, Santa Fe, Argentina: 20 °C (sensación 21 °C), nublado, humedad 71 %, viento 4 km/h. "
         "Hoy: mínima 17 °C y máxima 25 °C, probabilidad de lluvia 87 %.")


def disco(unidad, pct, libre=100):
    return types.SimpleNamespace(unidad=unidad, usado_pct=pct, libre=libre * GB, total=1000 * GB)


def datos(**cambios):
    normales = dict(clima=CLIMA, sol=("06:30", "20:18"), sonando_titulo="Un título bastante largo, de los que no entran en la tarjeta",
                    sonando_artista="Alguien", sonando_app="brave", reproduciendo=True, volumen=14, auriculares=False, ram_pct=82,
                    ram_texto="26/32 GB", discos=[disco("C:", 94, 52), disco("D:", 55, 208), disco("E:", 97, 5)], ollama_ok=True)
    return jarvis_dashboard.DatosPanel(**{**normales, **cambios})


VACIOS = datos(clima=None, sol=None, sonando_titulo="", volumen=None, auriculares=True, bateria=9, discos=[],
               recordatorios=["18:30 · Un recordatorio larguísimo que no entra ni en dos renglones de ninguna de las tarjetas de ningún tema", "19:00 · Otro"],
               rutinas=["22:00 · Apagar las luces"])
MUCHOS = datos(discos=[disco(u, p, 1500) for u, p in (("C:", 10), ("D:", 99), ("E:", 50), ("F:", 91), ("G:", 30), ("H:", 95))])


class DatosTests(unittest.TestCase):
    def test_el_clima_en_partes(self):
        m = base.Modelo()
        base.poner_clima(m, CLIMA)
        self.assertEqual((m.grados, m.cielo, m.sensacion, m.humedad, m.viento, m.minima, m.maxima, m.lluvia),
                         ("20", "nublado", "21", "71", "4", "17", "25", 87))
        self.assertEqual(m.titular, "Viene agua: 87 % de lluvia para hoy")
        for vacio in (None, "", "No pude consultar el clima."):
            m = base.Modelo()
            base.poner_clima(m, vacio)
            self.assertFalse(m.hay_clima)
            self.assertIn("Sin datos", m.titular)
        m = base.Modelo()
        base.poner_clima(m, "Ahora en X: -3 °C (sensación -7 °C), despejado, humedad 40 %. Hoy: mínima -5 °C y máxima 6 °C.")
        self.assertEqual((m.grados, m.sensacion, m.cielo, m.lluvia, m.viento), ("-3", "-7", "despejado", None, ""))
        self.assertEqual(m.titular, "A abrigarse: no pasa de 6 °C")

    def test_el_texto_del_plugin_de_verdad(self):
        """Si cambia la frase del clima, los temas se quedan sin datos: que avise un test."""
        from plugins import clima

        import inspect
        codigo = inspect.getsource(clima)
        for parte in ("sensación", "humedad", "viento", "mínima", "máxima", "lluvia"):
            self.assertIn(parte, codigo)

    def test_medidas(self):
        self.assertEqual(base.medidas(960, 1010), (1.0, 960, 1010))
        for ancho, alto in ((957, 1000), (1920, 1040), (2560, 1400), (700, 900), (500, 500), (1300, 420), (900, 1600)):
            s, w, h = base.medidas(ancho, alto)
            self.assertGreaterEqual(w, base.ANCHO)
            self.assertGreaterEqual(h, base.ALTO)
            self.assertLessEqual(w * s, ancho + 1, (ancho, alto))  # a lo ancho siempre entra; a lo alto, se desplaza
        self.assertGreater(base.medidas(1300, 420)[2] * base.medidas(1300, 420)[0], 420)
        self.assertAlmostEqual(base.medidas(2880, 3030, 3.0)[0], 3.0)  # la tele, al 300 %

    def test_el_estado_en_minusculas(self):
        for antes, despues in (("●  LA CÁMARA DEL FRENTE DIO LA ALARMA", "La cámara del frente dio la alarma"), ("●  LISTO  ·  0.4 S", "Listo  ·  0.4 s"),
                               ("●  JARVIS USA OLLAMA EN LA GPU", "Jarvis usa Ollama en la GPU"), ("Ya estaba bien", "Ya estaba bien"), ("", "")):
            self.assertEqual(base.en_minusculas(antes), despues)

    def test_tema_guardado(self):
        self.assertEqual(temas.nombre_valido("hifi"), "hifi")
        for raro in (None, "", "otro"):
            self.assertEqual(temas.nombre_valido(raro), "orbita")
        with patch("jarvis_core.obtener_preferencia", side_effect=OSError("base rota")), self.assertLogs(level="WARNING"):
            self.assertEqual(temas.elegido(), "orbita")

    def test_cada_tema_tiene_su_muestra(self):
        for clave in temas.TEMAS:
            self.assertTrue((jarvis_ui_ajustes.carpeta_muestras() / f"{clave}.png").is_file(), clave)


class _App:
    """Lo que un tema le pide a Jarvis."""

    def __init__(self, raiz):
        self.root, self.avisos, self.hechos, self._campanas = raiz, 12, [], []
        self._aura_resumen = (2, 4, "#A98BFF")
        self.mobile = types.SimpleNamespace(activo=lambda: True)
        self.tv = types.SimpleNamespace(estado=None)
        self._voice_services_ready = False
        self._central_camaras = types.SimpleNamespace(camaras=[1, 2])
        self._caja_notificaciones = None
        for nombre in ("_show_page", "_show_commands_help", "_enter_compact_mode", "_start_direct_tool_action", "_discos_abrir", "_on_orb_click", "_refresh_home_now"):
            setattr(self, nombre, Mock(name=nombre))

    def _iconos(self):
        raise RuntimeError("sin íconos en la prueba")

    def _registrar_campana(self, campana):
        self._campanas.append(campana)


class TemasTests(unittest.TestCase):
    SIEMPRE = {"aura", "comandos", "compacto", "campana", "resumen", "anterior", "pausa", "siguiente", "volumen", "silencio",
               "chat", "rutinas", "juegos", "sonido", "claude", "sistema", "red", "programas", "mensajeria", "tareas", "ajustes"}

    def setUp(self):
        try:
            self.raiz = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Sin Tk: {error}")
        self.addCleanup(self.raiz.destroy)
        self.fallas = []
        self.raiz.report_callback_exception = lambda *e: self.fallas.append(e)
        self.addCleanup(lambda: self.assertEqual(self.fallas, []))
        self.app = _App(self.raiz)
        self.ahora = datetime(2026, 12, 31, 11, 23)
        reloj = Mock(wraps=datetime, now=lambda *_a: self.ahora)
        for parche in (patch.object(base, "bandeja_de", side_effect=lambda app: types.SimpleNamespace(no_leidas=app.avisos)),
                       patch.object(base, "datetime", reloj), patch.object(ini, "nombre_usuario", return_value="Maximiliano"),
                       patch("jarvis_core.obtener_preferencia", return_value=None),
                       patch("jarvis_audio_devices.cambiar_volumen_sistema")):
            parche.start()
            self.addCleanup(parche.stop)

    def armar(self, clave, ancho=960, alto=1010, con=None):
        self.raiz.geometry(f"{ancho}x{alto}")
        for hijo in self.raiz.winfo_children():
            hijo.destroy()
        pagina = tk.Frame(self.raiz, width=ancho, height=alto)
        pagina.pack_propagate(False)
        pagina.pack()
        self.raiz.update()
        vista = temas.TEMAS[clave][2](self.app, pagina)
        self.raiz.update()
        vista.pintar(con or datos())
        vista.dibujar_todo()
        self.raiz.update()
        return vista

    def tocar(self, vista, nombre, en=0.5):
        z = vista.zonas[nombre]
        x, y = round(z.x + z.w * en), round(z.y + z.h / 2 - vista.lienzo.canvasy(0))
        vista.lienzo.event_generate("<Button-1>", x=x, y=y)
        vista.lienzo.event_generate("<ButtonRelease-1>", x=x, y=y)

    CLAVES = [c for c, (_n, _r, clase) in temas.TEMAS.items() if clase is not None]

    def test_se_dibujan_enteros_con_cualquier_dato_y_tamano(self):
        casos = [(960, 1010, datos(), 11), (1800, 980, datos(), 17), (640, 800, datos(), 11), (960, 1010, VACIOS, 23), (960, 1010, MUCHOS, 3), (1200, 500, MUCHOS, 11)]
        for clave in self.CLAVES:
            for ancho, alto, con, hora in casos:
                with self.subTest(tema=clave, tamano=(ancho, alto), hora=hora):
                    self.ahora = datetime(2026, 12, 31, hora, 23)
                    with self.assertNoLogs(level=logging.ERROR):  # dibujar_todo anota lo que falla
                        vista = self.armar(clave, ancho, alto, con)
                    zonas = vista.zonas
                    self.assertLessEqual(self.SIEMPRE, set(zonas))
                    self.assertEqual(sum(n.startswith("disco ") for n in zonas) > 0, bool(con.discos))
                    if len(con.discos) > 5:
                        self.assertIn("disco D:", zonas)  # si no entran todos, los más llenos
                    largo = vista.H * vista.s
                    for z in zonas.values():
                        self.assertTrue(-1 <= z.x and z.x + z.w <= ancho + 1 and -1 <= z.y and z.y + z.h <= largo + 1, z)
                    lista = list(zonas.values())
                    for i, a in enumerate(lista):  # ninguna encima de otra
                        for b in lista[i + 1:]:
                            encima = min(a.x + a.w, b.x + b.w) - max(a.x, b.x) > 1.5 and min(a.y + a.h, b.y + b.h) - max(a.y, b.y) > 1.5
                            self.assertFalse(encima, (a, b))

    def test_los_textos_no_se_salen_de_la_ventana(self):
        for clave in self.CLAVES:
            for con in (datos(), VACIOS):
                vista = self.armar(clave, con=con)
                for item in vista.lienzo.find_withtag("dib"):
                    if vista.lienzo.type(item) == "text":
                        x0, y0, x1, y1 = vista.lienzo.bbox(item) or (0, 0, 0, 0)
                        self.assertTrue(x0 >= -3 and x1 <= 963 and y0 >= -8 and y1 <= 1014, (clave, vista.lienzo.itemcget(item, "text"), (x0, y0, x1, y1)))

    def test_cada_cosa_hace_lo_suyo(self):
        app = self.app
        for clave in self.CLAVES:
            with self.subTest(tema=clave):
                vista = self.armar(clave)
                for nombre, esperado, argumento in (("comandos", app._show_commands_help, None), ("compacto", app._enter_compact_mode, None),
                                                    ("aura", app._show_page, "aura"), ("chat", app._show_page, "chat"), ("ajustes", app._show_page, "ajustes"),
                                                    ("disco D:", app._discos_abrir, "D:"), ("resumen", app._start_direct_tool_action, "morning_briefing"),
                                                    ("pausa", app._start_direct_tool_action, "media_control")):
                    esperado.reset_mock()
                    self.tocar(vista, nombre)
                    esperado.assert_called_once()
                    if argumento:
                        self.assertEqual(esperado.call_args.args[0], argumento)

    def test_el_volumen_se_arrastra_y_la_rueda_lo_mueve(self):
        for clave in self.CLAVES:
            with self.subTest(tema=clave):
                vista = self.armar(clave)
                self.tocar(vista, "volumen", 0.8)
                self.assertAlmostEqual(vista.m.volumen, 80, delta=3)
                vista.pintar(datos(volumen=14))  # la lectura de recién no pisa lo que se acaba de tocar
                self.assertAlmostEqual(vista.m.volumen, 80, delta=3)
                antes, z = vista.m.volumen, vista.zonas["volumen"]
                vista._rueda(types.SimpleNamespace(x=z.x + 3, y=z.y + z.h / 2, delta=-120))
                self.assertEqual(vista.m.volumen, antes - 2)
                self.tocar(vista, "silencio")
                self.assertEqual(vista.m.volumen, 0)
                self.tocar(vista, "silencio")
                self.assertEqual(vista.m.volumen, antes - 2)

    def test_solo_dibuja_si_cambio_algo(self):
        vista = self.armar("orbita")
        antes = vista.dibujos
        for _ in range(3):
            vista.pintar(datos())
        self.assertEqual(vista.dibujos, antes)
        vista.pintar(datos(ram_pct=60))
        self.assertEqual(vista.dibujos, antes + 1)
        self.app.avisos = 3
        self.app._campanas[-1].pintar()  # llegó un aviso
        self.assertEqual((vista.dibujos, vista.m.texto_avisos), (antes + 2, "3"))
        self.app._aura_resumen = (0, 4, None)
        vista.pintar(0, 4, None)  # como a las insignias de AURA
        self.assertEqual(vista.m.texto_luces, "luces apagadas")
        self.ahora = datetime(2026, 12, 31, 11, 24)
        vista.reloj()
        self.assertEqual(vista.m.hora, "11:24")

    def test_el_estado_es_el_de_jarvis(self):
        import jarvis_theme

        for clave in self.CLAVES:
            vista = self.armar(clave)
            self.app.home_status.configure(text="●  TE ESCUCHO", fg=jarvis_theme.CYAN)
            normal = vista.estado._fg
            self.app.home_status.configure(text="●  LA CÁMARA DEL FRENTE DIO LA ALARMA", fg=jarvis_theme.ERROR)
            self.raiz.update()
            self.assertEqual(vista.estado._texto, "La cámara del frente dio la alarma")
            self.assertEqual(self.app.home_status.cget("text"), "●  LA CÁMARA DEL FRENTE DIO LA ALARMA")
            self.assertNotEqual(vista.estado._fg, normal, clave)
            self.assertTrue(vista.estado.winfo_ismapped() and self.app.home_orb_canvas.winfo_ismapped(), clave)

    def test_con_el_teclado(self):
        vista = self.armar("orbita")
        nombres = [n for n, z in vista.zonas.items() if z.accion is not None]
        self.assertEqual(vista._siguiente(1), "break")
        self.assertEqual(vista._foco, nombres[0])
        while vista._foco != "chat":
            self.assertEqual(vista._siguiente(1), "break")
        self.assertTrue(vista.lienzo.find_withtag("realce"))
        vista._activar(vista._foco)
        self.app._show_page.assert_called_with("chat")
        vista._enfocar(nombres[-1])
        self.assertIsNone(vista._siguiente(1))  # después de la última, sigue al próximo widget

    def test_la_campana_se_cierra_con_su_propio_clic(self):
        vista = self.armar("orbita")
        with patch.object(base.Campana, "alternar") as alternar:
            self.tocar(vista, "campana")
            alternar.assert_called_once()
            self.app._caja_notificaciones = types.SimpleNamespace(abierta=True)  # el clic de afuera ya la cierra
            self.tocar(vista, "campana")
            alternar.assert_called_once()
        ancla = vista.campana.boton
        self.assertGreater(ancla.winfo_width(), 20)
        self.assertGreater(ancla.winfo_rootx(), vista.lienzo.winfo_rootx() + 700)

    def test_el_viejo_deja_de_andar_y_el_tema_de_jarvis_no_lo_pinta(self):
        import jarvis_theme

        vista = self.armar("afiche")
        fondo = vista.lienzo.cget("bg")
        jarvis_theme.recolorear(self.raiz, {"#FDFDFD": "#000000", "#111111": "#222222", "#D81E05": "#333333"})
        self.assertEqual(vista.lienzo.cget("bg"), fondo)
        self.assertFalse(any(vista.lienzo.itemcget(i, "fill") == "#222222" for i in vista.lienzo.find_withtag("dib") if vista.lienzo.type(i) == "text"))
        vista.retirada = True
        vista.reloj()
        self.assertFalse(vista.campana.marco.winfo_exists())
        with self.assertRaises(tk.TclError):
            vista.pintar(1, 2, None)

    def test_si_un_tema_falla_queda_el_de_siempre(self):
        rota = Mock(side_effect=RuntimeError("roto"))
        with patch.dict(temas.TEMAS, {"hifi": ("Hi-Fi", "", rota)}), patch.object(temas, "elegido", return_value="hifi"), \
                patch.object(ini, "construir", return_value="siempre") as siempre, self.assertLogs(level="ERROR"):
            self.assertEqual(temas.construir(self.app, tk.Frame(self.raiz)), "siempre")
        siempre.assert_called_once()


if __name__ == "__main__":
    unittest.main()
