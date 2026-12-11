"""Ecualizador de Equalizer APO (2026-12-09): archivos, ajustes, frases y la sección Sonido. Sin tocar la
configuración real de Equalizer APO: todo en carpetas temporales con dispositivos falsos."""

import queue
import shutil
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock

import jarvis_ecualizador as eq

ORIGINAL = ("Preamp: 20 dB\nInclude: example.txt\nGraphicEQ: 25 0; 40 0; 63 0; 100 0; 160 0; 250 0; 400 0; 630 0; "
            "1000 0; 1600 0; 2500 0; 4000 0; 6300 0; 10000 0; 16000 0\n")


def _equipos():
    return {"auriculares": eq.Equipo("{a}", "Logitech G533 Gaming Headset", "Speakers", True),
            "microfono": eq.Equipo("{b}", "Logitech G533 Gaming Headset", "Microphone", True),
            "parlantes": eq.Equipo("{c}", "High Definition Audio Device", "Speakers", False)}


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        self.carpeta = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.carpeta, True)
        (self.carpeta / "config.txt").write_text(ORIGINAL, encoding="utf-8")
        self.eq = eq.Ecualizador(self.carpeta, equipos=_equipos)


class ArchivosTests(_Base):
    def test_lee_y_escribe_sin_perder_lo_demas(self):
        ajuste = eq.leer_ajuste("# nota\nPreamp: 20 dB\nPreamp: -2,5 dB\nInclude: example.txt\n"
                                "GraphicEQ: 25 6; 40 4.5; 1000 -3; 12345 9\n")
        self.assertEqual(ajuste.ganancia, 17.5)  # se suman, como en Equalizer APO
        self.assertEqual(ajuste.bandas[:2], [6.0, 4.5])
        self.assertEqual(ajuste.bandas[eq.BANDAS.index(1000)], -3.0)
        self.assertEqual(ajuste.extra, ["Include: example.txt"])
        texto = eq.texto_ajuste(ajuste, eq.POR_CLAVE["auriculares"])
        self.assertTrue(texto.startswith(eq.MARCA))
        self.assertTrue(texto.isascii())
        self.assertEqual(eq.leer_ajuste(texto).bandas, ajuste.bandas)
        self.assertIn("Include: example.txt", texto)

    def test_la_primera_vez_cada_dispositivo_arranca_con_lo_que_habia(self):
        self.eq.preparar()
        config = (self.carpeta / "config.txt").read_text(encoding="utf-8")
        self.assertTrue(config.startswith(eq.MARCA))
        self.assertIn("Device: Logitech G533 Gaming Headset Speakers\nInclude: jarvis-auriculares.txt", config)
        self.assertIn("Device: Logitech G533 Gaming Headset Microphone\nInclude: jarvis-microfono.txt", config)
        self.assertIn("Device: High Definition Audio Device Speakers\nInclude: jarvis-parlantes.txt", config)
        self.assertTrue(config.rstrip().endswith("Device: all"))
        self.assertEqual((self.carpeta / eq.RESPALDO).read_text(encoding="utf-8"), ORIGINAL)
        self.assertEqual(self.eq.ajuste("auriculares").ganancia, 20)
        self.assertEqual(self.eq.ajuste("microfono").extra, ["Include: example.txt"])
        # Los parlantes no tienen Equalizer APO: en plano, para que no suenen +20 dB más fuerte al activarlo.
        self.assertEqual(self.eq.ajuste("parlantes").ganancia, 0)
        self.eq.preparar()  # ya es de Jarvis: no cambia nada
        self.assertEqual((self.carpeta / "config.txt").read_text(encoding="utf-8"), config)

    def test_no_pisa_una_config_cambiada_desde_el_editor(self):
        self.eq.preparar()
        (self.carpeta / "config.txt").write_text("Preamp: -3 dB\n", encoding="utf-8")
        with self.assertRaises(eq.ConfigAjena):
            self.eq.ajuste("auriculares")
        self.eq.preparar(tomar_control=True)
        self.assertTrue(self.eq.es_de_jarvis())
        self.assertEqual(self.eq.ajuste("auriculares").ganancia, 20)  # su archivo se conserva

    def test_escribe_sobre_el_archivo_sin_reemplazarlo(self):
        """2026-12-09: Equalizer APO tiene abiertos los archivos que incluye y Windows no deja reemplazarlos
        («acceso denegado»): se escribe encima, se reintenta si está ocupado y se borra el temporal viejo."""
        self.eq.preparar()
        archivo = self.carpeta / "jarvis-parlantes.txt"
        (self.carpeta / "jarvis-parlantes.txt.tmp").write_text("viejo", encoding="utf-8")
        with unittest.mock.patch.object(eq.os, "replace", side_effect=PermissionError(5, "Acceso denegado")):
            self.eq.aplicar("parlantes", "set", zona="graves", db=2)
        self.assertEqual(eq.leer_ajuste(archivo.read_text(encoding="utf-8")).bandas[0], 2.0)
        self.assertFalse((self.carpeta / "jarvis-parlantes.txt.tmp").exists())
        esperas = []
        real = open
        intentos = {"n": 0}

        def ocupado(ruta, *args, **kwargs):
            if str(ruta).endswith("jarvis-parlantes.txt") and args and args[0] == "w" and intentos["n"] < 2:
                intentos["n"] += 1
                raise PermissionError(13, "Permission denied")
            return real(ruta, *args, **kwargs)

        with unittest.mock.patch("builtins.open", ocupado):
            eq._escribir(archivo, "Preamp: 1 dB\n", esperar=esperas.append)
        self.assertEqual(len(esperas), 2)
        self.assertIn("Preamp: 1 dB", archivo.read_text(encoding="utf-8"))
        with unittest.mock.patch("builtins.open", side_effect=PermissionError(13, "Permission denied")):
            with self.assertRaises(eq.ErrorEcualizador):
                eq._escribir(archivo, "x", esperar=lambda _s: None)

    def test_editor_se_abre_desde_su_carpeta(self):
        # El editor busca sus plugins de Qt en «qt\» relativo a la carpeta de trabajo (2026-12-11).
        programa = self.carpeta / "Editor.exe"
        programa.write_bytes(b"")
        with unittest.mock.patch.object(eq, "carpeta_programa", return_value=self.carpeta), \
                unittest.mock.patch.object(eq.os, "startfile", create=True) as abrir:
            self.eq.abrir_editor()
        abrir.assert_called_once_with(str(programa), cwd=str(self.carpeta))

    def test_sin_equalizer_apo(self):
        sin = eq.Ecualizador(None, equipos=_equipos)
        with unittest.mock.patch.object(eq, "carpeta_config", return_value=None):
            with self.assertRaises(eq.ErrorEcualizador):
                sin.ajuste("auriculares")


class AjustesTests(_Base):
    def test_zonas_presets_y_limites(self):
        ajuste = self.eq.aplicar("auriculares", "adjust", zona="graves", db=4)
        self.assertEqual(ajuste.bandas[:5], [4.0] * 5)
        self.assertEqual(ajuste.bandas[5:], [0.0] * 10)
        ajuste = self.eq.aplicar("auriculares", "adjust", zona="graves")  # sin cuánto: 3 dB
        self.assertEqual(ajuste.bandas[0], 7.0)
        ajuste = self.eq.aplicar("auriculares", "set", zona="agudos", db=-2)
        self.assertEqual(ajuste.bandas[-4:], [-2.0] * 4)
        ajuste = self.eq.aplicar("auriculares", "adjust", zona="ganancia", db=50)
        self.assertEqual(ajuste.ganancia, eq.GANANCIA_MAX)
        ajuste = self.eq.aplicar("microfono", "preset", preset="voz_clara")
        self.assertEqual(ajuste.bandas, [float(v) for v in eq.PRESETS["voz_clara"]])
        self.assertEqual(ajuste.ganancia, 20)  # el ajuste listo no toca la ganancia
        ajuste = self.eq.aplicar("microfono", "set", ganancia=6, bandas=[1.26] * 15)
        self.assertEqual((ajuste.ganancia, ajuste.bandas[0]), (6.0, 1.5))  # de a medio dB
        self.assertEqual(self.eq.ultimo["microfono"].ganancia, 6.0)
        with self.assertRaises(eq.ErrorEcualizador):
            self.eq.aplicar("auriculares", "adjust")
        with self.assertRaises(eq.ErrorEcualizador):
            self.eq.aplicar("tele", "status")

    def test_saturacion(self):
        """2026-12-09: «siento un ruido, como de saturación»: ganancia +20, Loudness (+6) y el ejemplo de Equalizer
        APO (+4) pasaban de 0 dB. ``pico`` lo calcula y «sin_saturar» deja la ganancia justa, sin el ejemplo."""
        (self.carpeta / "example.txt").write_text(
            "Filter  1: ON  PK       Fc    20,0 Hz  Gain   4,0 dB  Q  1,00\n"
            "Filter  2: ON  PK       Fc    45,0 Hz  Gain   2,0 dB  Q  1,00\nFilter  3: OFF None\n", encoding="utf-8")
        ajuste = self.eq.aplicar("auriculares", "preset", preset="loudness")
        self.assertEqual(self.eq.refuerzo_incluido(ajuste), 4.0)
        self.assertEqual(self.eq.pico(ajuste), 20 + 6 + 4)
        self.assertIn("Puede saturar (hasta +30 dB", eq.resumen("auriculares", ajuste, None, self.eq.pico(ajuste)))
        ajuste = self.eq.aplicar("auriculares", "sin_saturar")
        self.assertEqual((ajuste.ganancia, ajuste.extra), (-6.0, []))
        self.assertEqual(self.eq.pico(ajuste), 0.0)
        self.assertEqual(eq.leer_ajuste((self.carpeta / "jarvis-auriculares.txt").read_text(encoding="utf-8")).ganancia,
                         -6.0)
        self.assertNotIn("Puede saturar", eq.resumen("auriculares", ajuste, None, 0.0))
        plano = self.eq.aplicar("microfono", "sin_saturar")  # bandas en 0: queda en 0 dB
        self.assertEqual(plano.ganancia, 0.0)

    def test_resumen(self):
        ajuste = self.eq.aplicar("auriculares", "set", zona="graves", db=3)
        texto = eq.resumen("auriculares", ajuste, _equipos()["auriculares"])
        self.assertEqual(texto, "Auriculares: ganancia +20 dB; graves +3, medios 0, agudos 0 dB.")
        self.assertIn("no está activado", eq.resumen("parlantes", eq.Ajuste(), _equipos()["parlantes"]))

    def test_ajustes_listos_agrupados_y_dentro_del_rango(self):
        agrupados = [clave for _grupo, claves in eq.GRUPOS_PRESET for clave in claves]
        self.assertEqual(sorted(agrupados), sorted(eq.PRESETS))  # cada uno en un grupo, sin repetir
        self.assertEqual(set(eq.NOMBRES_PRESET), set(eq.PRESETS))
        self.assertEqual(set(eq.DESCRIPCION_PRESET), set(eq.PRESETS))
        for clave, valores in eq.PRESETS.items():
            self.assertEqual(len(valores), len(eq.BANDAS), clave)
            self.assertTrue(all(eq.BANDA_MIN <= v <= eq.BANDA_MAX for v in valores), clave)
        self.assertGreaterEqual(len(eq.PRESETS), 20)

    def test_validar_bandas(self):
        self.assertEqual(eq.validar_bandas([1] * 15), [1.0] * 15)
        for malo in ([1] * 14, [99] * 15, [True] * 15, "x"):
            with self.assertRaises(ValueError):
                eq.validar_bandas(malo)


class FrasesTests(unittest.TestCase):
    def test_frases(self):
        casos = {
            "Subí los graves de los auriculares": {"device": "auriculares", "zone": "graves", "action": "adjust", "db": 3.0},
            "bajá los agudos 2 dB": {"device": "actual", "zone": "agudos", "action": "adjust", "db": -2.0},
            "Subí la ganancia del micrófono a 10": {"device": "microfono", "zone": "ganancia", "action": "set", "db": 10.0},
            "Poné la ganancia del micrófono en menos 6": {"device": "microfono", "action": "set", "zone": "ganancia",
                                                         "db": -6.0},
            "Poné el ecualizador de los parlantes en plano": {"device": "parlantes", "action": "preset",
                                                             "preset": "plano"},
            "pone el ecualizador en voz clara": {"device": "actual", "action": "preset", "preset": "voz_clara"},
            "Reseteá el ecualizador": {"device": "actual", "action": "preset", "preset": "plano"},
            "Poné el ecualizador de los auriculares en cumbia": {"device": "auriculares", "action": "preset",
                                                                "preset": "latina"},
            "Poné el ecualizador en modo juegos": {"device": "actual", "action": "preset", "preset": "juegos"},
            "Poné el ecualizador del micrófono en sin zumbido": {"device": "microfono", "action": "preset",
                                                                "preset": "sin_zumbido"},
            "¿Cómo está el ecualizador del micrófono?": {"device": "microfono", "action": "status"},
            "Evitá la saturación de los auriculares": {"device": "auriculares", "action": "sin_saturar"},
            "que no sature": {"device": "actual", "action": "sin_saturar"},
        }
        for frase, argumentos in casos.items():
            self.assertEqual(eq.detectar(frase), ("audio_equalizer", argumentos), frase)
        for frase in ("subí el volumen", "bajá el volumen de la tele", "poné música", "más ganancia"):
            self.assertIsNone(eq.detectar(frase), frase)

    def test_navegacion_y_tema(self):
        import jarvis_commands
        import jarvis_temas

        self.assertEqual(jarvis_commands.detectar_navegacion("abrí el ecualizador"), "sonido")
        self.assertTrue(jarvis_temas.TEMAS[jarvis_temas.SONIDO][1].search("subi los graves"))


class HerramientaTests(_Base):
    def test_por_el_registro(self):
        from jarvis_app_sonido import SonidoMixin
        from jarvis_tools import crear_registro_herramientas
        from jarvis_verifiers import crear_verificadores

        class Host(SonidoMixin):
            def __getattr__(self, nombre):  # las demás herramientas del registro no se usan acá
                if nombre.startswith("_tool_"):
                    return Mock()
                raise AttributeError(nombre)

        host = Host()
        host._eq = self.eq
        host.events = queue.Queue()
        verificadores = crear_verificadores(host)
        registro = crear_registro_herramientas(host, verificadores={"audio_equalizer": verificadores["audio_equalizer"]})
        texto = registro.execute("audio_equalizer", {"device": "auriculares", "action": "adjust", "zone": "graves",
                                                     "db": 2}, confirmed=True)
        self.assertIn("Listo. Auriculares: ganancia +20 dB; graves +2", str(texto))
        self.assertEqual(host.events.get_nowait(), ("sonido_refrescar", "auriculares"))
        with self.assertRaises(Exception):
            registro.execute("audio_equalizer", {"device": "auriculares", "action": "set", "bands": [99] * 15},
                             confirmed=True)
        with unittest.mock.patch.object(Host, "_dispositivo_eq", staticmethod(lambda _d: "parlantes")):
            texto = registro.execute("audio_equalizer", {"device": "actual", "action": "preset", "preset": "mas_graves"},
                                     confirmed=True)
        self.assertIn("Listo, en «Más graves». Parlantes", str(texto))


class VistaTests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Sin Tk: {error}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_se_adapta_al_tamano(self):
        """2026-12-09: con la ventana a media pantalla los ajustes listos se cortaban y los faders dejaban la mitad
        de abajo vacía. Ahora entran todos en cualquier ancho y los faders toman el alto que haya."""
        import jarvis_ui_sonido

        app = Mock()
        app._ui_button = lambda padre, texto, comando, fg=None: tk.Button(padre, text=texto, command=comando)
        self.root.deiconify()
        pagina = tk.Frame(self.root)
        pagina.pack(fill="both", expand=True)
        jarvis_ui_sonido.construir(app, pagina)
        vista = app._vista_sonido
        vista.pintar("auriculares", eq.Ajuste(20, [0.0] * 15), _equipos())
        altos = []
        for ancho, alto in ((620, 640), (1500, 1000)):
            self.root.geometry(f"{ancho}x{alto}")
            for _ in range(4):
                self.root.update()
            caja = vista.presets.winfo_width()
            for boton in (vista.selector, vista.b_plano):
                self.assertTrue(boton.winfo_ismapped())
                self.assertLessEqual(boton.winfo_x() + boton.winfo_width(), caja + 1, (ancho, boton.cget("text")))
            altos.append((vista.faders.alto_pista, vista.ganancia.alto_pista))
        self.assertGreater(altos[1][0], altos[0][0] + 100)  # más alto, faders más largos
        self.assertGreater(altos[1][1], altos[0][1] + 100)

    def test_pinta_y_escribe_lo_que_se_mueve(self):
        import jarvis_ui_sonido

        app = Mock()
        app._ui_button = lambda padre, texto, comando, fg=None: tk.Button(padre, text=texto, command=comando)
        pagina = tk.Frame(self.root)
        jarvis_ui_sonido.construir(app, pagina)
        vista = app._vista_sonido
        vista.entrar()
        app._sonido_cargar.assert_called_once_with("auriculares", preparar=True)
        ajuste = eq.Ajuste(20, [float(v) for v in eq.PRESETS["mas_graves"]])
        vista.pintar("auriculares", ajuste, _equipos())
        app._sonido_ejecutar.assert_not_called()  # pintar no escribe
        self.assertEqual(vista.valor_ganancia.cget("text"), "+20 dB")
        self.assertEqual(vista.faders.valores[0], 6.0)
        # El desplegable muestra (y marca) el ajuste listo que coincide.
        self.assertEqual(vista.selector.cget("text"), "MÁS GRAVES  ▾")
        self.assertEqual(vista.preset_actual.get(), "mas_graves")
        # El selector (pestañas y tarjetas) abre en el grupo del ajuste puesto, con ese marcado.
        panel = vista.panel_ajustes
        vista._abrir_menu()
        self.assertTrue(panel.abierto)
        self.assertEqual(panel.grupo, "General")
        self.assertEqual(list(panel.pestanas), [g for g, _ in eq.GRUPOS_PRESET])
        self.assertEqual(len(panel.tarjetas), 8)
        self.assertEqual(panel.tarjetas["mas_graves"].cget("highlightbackground"), jarvis_ui_sonido.t.CYAN)
        panel.pestanas["Micrófono"].invoke()
        self.assertEqual(list(panel.tarjetas), ["sin_zumbido", "voz_de_radio"])
        vista._abrir_menu()  # el mismo botón lo cierra
        self.assertFalse(panel.abierto)
        # Arrastrar: la altura del puntero da el valor, de a medio dB y dentro del rango.
        faders = vista.faders
        self.assertEqual(faders._valor_en(faders._y(5)), 5.0)
        self.assertEqual(faders._valor_en(faders._y(4.8)), 5.0)
        self.assertEqual(faders._valor_en(-1000), eq.BANDA_MAX)
        self.assertEqual(vista.ganancia._valor_en(vista.ganancia._y(-12)), -12.0)
        faders._cambiar(14, -4.0)
        vista._escribir_pendiente()
        argumentos = app._sonido_ejecutar.call_args.args[0]
        self.assertEqual((argumentos["device"], argumentos["action"], argumentos["preamp_db"]), ("auriculares", "set", 20.0))
        self.assertEqual(argumentos["bands"][14], -4.0)
        self.assertEqual(vista.selector.cget("text"), "PERSONALIZADO  ▾")  # movido a mano
        self.assertEqual(vista.preset_actual.get(), "")
        vista._abrir_menu()  # «Personalizado»: abre en el último grupo visto
        panel.mostrar("Música")
        tarjeta = panel.tarjetas["rock"]
        tarjeta.winfo_children()[0].event_generate("<Button-1>")  # un clic en cualquier parte de la tarjeta
        self.assertEqual(app._sonido_ejecutar.call_args.args[0],
                         {"device": "auriculares", "action": "preset", "preset": "rock"})
        self.assertFalse(panel.abierto)
        # Ganancia +20 con graves en +6 (y +4 de un archivo incluido): aviso de saturación y botón para evitarla.
        vista.pintar("auriculares", eq.Ajuste(20, [float(v) for v in eq.PRESETS["loudness"]]), _equipos(), 4.0)
        self.assertTrue(vista.aviso_saturacion.winfo_manager())
        self.assertIn("+30 dB", vista.texto_saturacion.cget("text"))
        vista.b_sin_saturar.invoke()
        self.assertEqual(app._sonido_ejecutar.call_args.args[0], {"device": "auriculares", "action": "sin_saturar"})
        vista.pintar("auriculares", eq.Ajuste(-6, [float(v) for v in eq.PRESETS["loudness"]]), _equipos(), 0.0)
        self.assertFalse(vista.aviso_saturacion.winfo_manager())
        vista.elegir("parlantes")
        vista.pintar("parlantes", eq.Ajuste(), _equipos())
        self.assertIn("no está activado", vista.estado.cget("text"))
        self.assertTrue(vista.b_activar.winfo_manager())  # el botón para activarlo


if __name__ == "__main__":
    unittest.main()
