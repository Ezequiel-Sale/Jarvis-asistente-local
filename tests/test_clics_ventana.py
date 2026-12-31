"""Clics de verdad en la ventana completa, recién abierta y sin datos cargados (2026-12-24).

La vista Discos se entregó con todos sus tests bien y no abría: cada parte se probaba suelta y con los datos ya puestos. Acá se
usa la clase real (``JarvisApp``, con todos sus mixins y su bucle de eventos), sin su arranque (voz, red, Docker), y cualquier
error de la interfaz o de un evento hace fallar el test. **Toda vista o botón nuevo se prueba acá, como lo toca el usuario.**"""

import queue
import tempfile
import threading
import time
import tkinter as tk
import traceback
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import jarvis_app
import jarvis_core as core
import jarvis_costumbres
import jarvis_discos
import jarvis_system
import jarvis_system_info
import jarvis_ui_vistas
from jarvis_tools import crear_registro_herramientas
from test_ventana_unica import _Vista

GB = jarvis_discos.GB
DISCOS = [{"unidad": u, "titulo": u, "libre": libre * GB, "total": 900 * GB} for u, libre in (("C:", 79), ("D:", 74), ("E:", 5))]
MEDIDO = {"momento": time.time(), "arboles": {d["unidad"]: {"n": d["unidad"], "b": 500 * GB, "k": [
    {"n": f"Carpeta de {d['unidad'][0]}", "b": 400 * GB, "k": [{"n": "Adentro", "b": 300 * GB}]}]} for d in DISCOS}}
DISCOS_INICIO = [jarvis_system_info.Disco(unidad=d["unidad"], nombre="", libre=d["libre"], total=d["total"]) for d in DISCOS]
SISTEMA = {"ajustes": {}, "red": [], "encendido": [], "errores": [], "docker": None, "discos": DISCOS}


class _App(jarvis_app.JarvisApp):
    """JarvisApp sin su arranque (micrófono, Docker, red, bandeja): solo la ventana y el estado que ella usa."""

    __init__ = _Vista.__init__
    _closing_finished = False
    _routine_active = True  # las rutinas no arrancan

    def __getattr__(self, nombre):  # el estado que pone el arranque: vacío (y los «getattr(…, defecto)» usan su defecto)
        raise AttributeError(nombre)


class ClicsTests(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Sin Tk: {error}")
        self.addCleanup(self.root.destroy)
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        self.fallas = []
        self.root.report_callback_exception = lambda *e: self.fallas.append("".join(traceback.format_exception(*e)))
        vacio = lambda *_a, **_k: {"error": "sin datos en la prueba"}
        for parche in (patch.object(core, "DB_PATH", Path(carpeta.name) / "jarvis_memory.db"),
                       patch.object(core, "_database_initialized", False),
                       patch.object(jarvis_system, "juegos_guardados", return_value=None),
                       patch.object(jarvis_system, "listar_juegos", return_value=[]),
                       patch.object(jarvis_discos, "discos", return_value=DISCOS),
                       # Inicio los lee solo cada pocos segundos: sin esto pintaba los discos de la PC donde corre el test.
                       patch.object(jarvis_system_info, "listar_discos", return_value=DISCOS_INICIO),
                       patch.object(jarvis_discos, "leer_cache", return_value=MEDIDO),
                       patch.object(jarvis_discos, "medir", side_effect=AssertionError("no se mide en los tests")),
                       patch.object(jarvis_discos, "sugerencias", return_value=[]),
                       patch.object(jarvis_ui_vistas, "datos_sistema", return_value=SISTEMA),
                       patch.object(jarvis_ui_vistas, "datos_programas", vacio),
                       patch.object(jarvis_ui_vistas, "datos_mensajeria", vacio),
                       patch.object(jarvis_ui_vistas, "datos_tareas", vacio),
                       patch.object(jarvis_app.JarvisApp, "_datos_red", vacio)):
            parche.start()
            self.addCleanup(parche.stop)
        core.inicializar_base_datos()
        _App.events = queue.Queue()  # antes de armar la ventana, que ya la usa
        registro = crear_registro_herramientas(Mock())
        self.app = _App(self.root, registro)
        self.app.tool_registry = registro
        self.root.geometry("1200x900+0+0")
        self.app._poll_events()

    def hasta(self, condicion, segundos=5.0):
        fin = time.monotonic() + segundos
        while time.monotonic() < fin:
            self.root.update()
            if condicion():
                return True
            time.sleep(0.01)
        return False

    def boton(self, padre, texto):
        for w in padre.winfo_children():
            if isinstance(w, tk.Button) and texto in str(w.cget("text")):
                return w
            if (encontrado := self.boton(w, texto)) is not None:
                return encontrado
        return None

    def textos(self, padre):
        propios = []
        for w in padre.winfo_children():
            try:
                propios.append(str(w.cget("text")))
            except tk.TclError:
                pass
            propios += self.textos(w)
        return propios

    def muestra(self, unidad):
        return lambda: any(f"Carpeta de {unidad[0]}" in x for x in self.textos(self.app._pages["discos"]))

    def test_tocar_cada_disco_en_inicio(self):
        self.app._elegir_tema_inicio("puente")
        inicio = self.app._vista_inicio
        inicio._pintar_discos(DISCOS_INICIO)
        for d in reversed(DISCOS):  # el primer clic, con la vista todavía vacía
            self.app._show_page("inicio")
            self.root.update()
            inicio._disco_filas[d["unidad"]][0].event_generate("<Button-1>", x=2, y=2)
            self.assertTrue(self.hasta(self.muestra(d["unidad"])), (d["unidad"], self.fallas))
            self.assertEqual(self.app._current_page, "discos")
        self.assertEqual("\n".join(self.fallas), "")

    def test_las_tarjetas_de_inicio_vuelven_a_su_alto_solas(self):
        """2026-12-26: al arrancar y mover la ventana quedaban estiradas hasta girar la rueda del mouse."""
        self.app._elegir_tema_inicio("puente")
        self.app._show_page("inicio")
        inicio = self.app._vista_inicio
        lienzo = inicio.cuerpo.jarvis_scroll
        cuerpo = inicio.cuerpo

        def justo():
            """Ni estirada ni cortada: el alto que pide el contenido (o el de la ventana, si sobra lugar)."""
            alto = max(lienzo.winfo_height(), cuerpo.winfo_reqheight())
            return cuerpo.winfo_height() == alto == float((str(lienzo.cget("scrollregion")).split() or [0] * 4)[3])

        medidas = lambda: (lienzo.winfo_height(), cuerpo.winfo_height(), cuerpo.winfo_reqheight(), lienzo.cget("scrollregion"))
        # Sin comparar con una medida de antes: en una PC lenta la vista todavía se estaba acomodando al tomarla.
        for alto in (900, 1300):  # la segunda, con lugar de sobra: la vista llena la ventana
            self.root.geometry(f"960x{alto}")
            self.hasta(lambda: False, 0.6)
            self.assertTrue(self.hasta(justo), medidas())
            bloque = tk.Frame(inicio.clima1.master, height=900, width=10)  # como los textos con la vista todavía angosta
            bloque.pack()
            self.assertTrue(self.hasta(lambda: justo() and cuerpo.winfo_height() > 1500), medidas())
            estirada = cuerpo.winfo_height()
            bloque.destroy()
            self.assertTrue(self.hasta(lambda: justo() and cuerpo.winfo_height() < estirada - 200), medidas())

    def test_elegir_el_tema_de_inicio(self):
        """2026-12-31: cada tema se elige con un clic en su muestra, y en cada uno andan los discos y las secciones."""
        import jarvis_ui_inicio_temas as temas

        self.app._refresh_tv_views = lambda *_a: None  # la tele no está en la prueba
        self.app._refresh_home_now = lambda *_a: None
        self.app._show_page("ajustes")
        grupo = self.app._ajustes_nav["apariencia"][0]  # Ajustes → Apariencia
        self.assertTrue(self.hasta(grupo.winfo_viewable))
        grupo.event_generate("<Button-1>", x=3, y=3)
        self.assertTrue(self.hasta(self.app._temas_inicio["orbita"][1].winfo_viewable))
        for clave, (_nombre, _resumen, clase) in temas.TEMAS.items():
            with self.subTest(tema=clave):
                self.app._show_page("ajustes")
                _tarjeta, titulo, _n = self.app._temas_inicio[clave]
                self.assertTrue(self.hasta(titulo.winfo_viewable))
                titulo.event_generate("<Button-1>", x=3, y=3)
                self.assertEqual(core.obtener_preferencia(temas.PREFERENCIA), clave)
                self.assertTrue(titulo.cget("text").startswith("✓"))
                self.assertEqual(sum(t.cget("text").startswith("✓") for _t, t, _n in self.app._temas_inicio.values()), 1)
                self.app._show_page("inicio")
                vista = self.app._vista_inicio
                self.assertIs(type(vista), clase or type(vista))
                if clase is None:
                    continue
                import jarvis_dashboard

                vista.pintar(jarvis_dashboard.DatosPanel(discos=DISCOS_INICIO))
                self.assertTrue(self.hasta(lambda: "disco E:" in vista.zonas), vista.zonas.keys())

                def tocar(nombre):
                    z = vista.zonas[nombre]
                    x, y = round(z.x + z.w / 2), round(z.y + z.h / 2 - vista.lienzo.canvasy(0))
                    vista.lienzo.event_generate("<Button-1>", x=x, y=y)
                    vista.lienzo.event_generate("<ButtonRelease-1>", x=x, y=y)
                    self.root.update()
                tocar("disco E:")
                self.assertEqual(self.app._current_page, "discos")
                self.app._show_page("inicio")
                tocar("tareas")
                self.assertEqual(self.app._current_page, "tareas")
        self.assertEqual("\n".join(self.fallas), "")

    def test_activar_los_gestos_por_voz_no_deja_el_cartel(self):
        """2026-12-26: quedaba «GENERANDO RESPUESTA…» aunque ya estaba hecho; y el puntero, sin monitor con la tele apagada."""
        import jarvis_vision

        self.app.conversation_id, self.app._gesture, self.app._pending_plan_reply = "prueba", None, None
        self.app._spoken_audio = self.app._live_row = None
        with patch.object(self.app, "_start_gestures", return_value=None), \
                patch.object(self.app, "_gestures_active", return_value=True), \
                patch.object(self.app, "_listening_status", return_value="TE ESCUCHO SIEMPRE"):
            self.app._start_busy("PROCESANDO…")
            self.app.events.put(("transcript", "activa los gestos"))
            self.app.events.put(("gestures_toggle", "on", "activa los gestos"))
            self.assertTrue(self.hasta(lambda: "TE ESCUCHO SIEMPRE" in self.app.status.cget("text")),
                            (self.app.status.cget("text"), self.fallas))
        self.assertFalse(self.app.busy)
        uno, dos = Mock(numero=1, principal=True), Mock(numero=2, principal=False)
        with patch.object(jarvis_vision, "listar_monitores", return_value=[dos, uno]), \
                patch.object(self.app, "_gesture_monitor_number", side_effect=[3, 2]):
            self.assertIs(self.app._gesture_monitor(), uno)
            self.assertIs(self.app._gesture_monitor(), dos)

    def test_los_discos_se_abren_desde_sistema(self):
        self.app._nav_buttons["sistema"].invoke()
        pagina = self.app._pages["sistema"]
        self.assertTrue(self.hasta(lambda: self.boton(pagina, "VER QUÉ OCUPA") is not None), self.fallas)
        self.boton(pagina, "VER QUÉ OCUPA").invoke()
        self.assertTrue(self.hasta(self.muestra("C:")), self.fallas)
        self.app._show_page("sistema")
        self.boton(pagina, "QUÉ PUEDO BORRAR").invoke()
        self.assertTrue(self.hasta(lambda: "Para revisar" in self.textos(self.app._vista_discos.contenido)), self.fallas)
        self.assertEqual("\n".join(self.fallas), "")

    def test_escribir_en_la_barra_de_tareas(self):
        """Prenderlo en Ajustes, escribir y Enter: la orden entra como en el chat (2026-12-24)."""
        import jarvis_barra
        from test_campo_barra import _Windows

        w = _Windows()
        lector = Mock(medidas={h: w.medida(h) for h in w.lista}, claro=False, ultima=float("inf"))
        for parche in (patch.object(jarvis_barra, "Windows", return_value=w),
                       patch.object(jarvis_barra, "Lector", return_value=lector)):
            parche.start()
            self.addCleanup(parche.stop)
        app = self.app
        app.campo_barra, app._barra_vigila, app._campo_barra_activo = None, None, False
        app.floating, app._add_message = Mock(visible=Mock(return_value=False)), Mock()
        app.busy = app._closing = False
        app.recorder = app._pending_plan_reply = None
        app._refresh_tv_views = Mock()  # Ajustes muestra también la tele, que acá no hay
        self.addCleanup(app._cerrar_campo_barra)
        app._show_page("ajustes")
        app.campo_barra_button.invoke()
        self.assertIn("SÍ", app.campo_barra_button.cget("text"))
        self.assertEqual(core.obtener_preferencia("campo_barra"), "1")
        self.assertTrue(self.hasta(lambda: app.campo_barra.campos), self.fallas)
        campo = app.campo_barra.campos[102]
        campo.escribir("andá al chat")
        with patch.object(app, "_start_busy", side_effect=AssertionError("no hacía falta la IA")):
            campo.entrada.event_generate("<Return>") if campo.ventana.focus_get() is campo.entrada else campo._enviar()
            self.assertTrue(self.hasta(lambda: app._current_page == "chat"), self.fallas)
        app._add_message.assert_any_call("user", "andá al chat")
        self.assertEqual(w.activadas, [555])
        app.campo_barra_button.invoke()
        self.assertIsNone(app.campo_barra)
        self.assertEqual("\n".join(self.fallas), "")

    def _costumbres(self, *acciones):
        """Una semana de prender la PC y pedir siempre lo mismo."""
        ahora = datetime.now()
        with core.conexion_db() as connection:
            for d in range(7, 0, -1):
                momento = ahora - timedelta(days=d, minutes=17 * d)
                jarvis_costumbres._guardar(connection, momento, "evento", "pc_prendida", {}, True)
                for herramienta, argumentos in acciones:
                    jarvis_costumbres._guardar(connection, momento + timedelta(seconds=40), "accion", herramienta, argumentos, True)

    def test_rutinas_sugeridas(self):
        self._costumbres(("tv_control", {"action": "power_on"}), ("lights_control", {"action": "on"}),
                         ("set_system_volume", {"percentage": 30}))
        self.app._nav_buttons["rutinas"].invoke()
        pagina = self.app._pages["rutinas"]
        self.assertTrue(self.hasta(lambda: self.boton(pagina, "✓ CREAR") is not None), self.fallas)
        self.assertIn("1 DE 3", " ".join(self.textos(pagina)))
        self.boton(pagina, "✓ CREAR").invoke()
        self.assertTrue(self.hasta(lambda: "ACTIVA" in self.textos(pagina)), self.fallas)
        self.assertIn("1 DE 2", " ".join(self.textos(pagina)))
        self.boton(pagina, "AHORA NO").invoke()
        self.root.update()
        self.assertIn("💡  RUTINA SUGERIDA", self.textos(pagina))
        self.boton(pagina, "NUNCA").invoke()
        self.root.update()
        self.assertIsNone(self.boton(pagina, "✓ CREAR"))
        self.assertEqual(len(jarvis_costumbres.rutinas.listar_automatizaciones()), 1)
        self.assertEqual("\n".join(self.fallas), "")

    def test_el_aviso_de_una_sugerida_llega_con_rutinas_abierta(self):
        self.app._nav_buttons["rutinas"].invoke()
        self.root.update()
        self._costumbres(("tv_control", {"action": "power_on"}))
        avisos = []
        self.app._announce = avisos.append
        [sugerencia] = jarvis_costumbres.sugerencias(self.app.tool_registry)
        self.app.events.put(("rutina_sugerida", sugerencia))
        self.assertTrue(self.hasta(lambda: self.boton(self.app._pages["rutinas"], "✓ CREAR") is not None), self.fallas)
        self.assertIn("prender la tele", avisos[0])
        self.assertEqual("\n".join(self.fallas), "")

    def test_nueva_rutina_despues_de_una_accion(self):
        self.app._nav_buttons["rutinas"].invoke()
        self.boton(self.app._pages["rutinas"], "NUEVA RUTINA").invoke()
        self.root.update()
        opcion = next(w for w in self._todos(self.root) if isinstance(w, tk.Radiobutton) and "Después de una" in str(w.cget("text")))
        opcion.invoke()
        self.root.update()
        self.assertIn("extender un monitor", self.textos(self.root))
        self.assertEqual("\n".join(self.fallas), "")

    def test_elegir_que_luces_siguen_la_musica(self):
        """2026-12-24: tres luces; la música queda en la de la PC y los ventiladores, y se cambia sin cortarla."""
        import jarvis_audio_movil
        import jarvis_focos
        import jarvis_focos_musica
        import jarvis_focos_nube
        from test_focos import FocoDeMusica, _ConMusica

        archivo = Path(core.DB_PATH).parent / "focos.json"
        falsos = {i: FocoDeMusica() for i in ("cuarto", "pc", "torre")}
        for parche in (patch.object(jarvis_focos, "ruta", lambda: archivo), patch.object(jarvis_focos, "_dispositivo", lambda f: falsos[f.id]),
                       patch.object(jarvis_audio_movil, "capturar", _ConMusica._capturar),
                       patch.object(jarvis_focos_nube, "configurada", return_value=True)):
            parche.start()
            self.addCleanup(parche.stop)
        self.addCleanup(jarvis_focos_musica.SINCRO.detener)
        self.addCleanup(setattr, jarvis_focos_musica.SINCRO, "al_cambiar", None)
        jarvis_focos.guardar([jarvis_focos.Foco(n, i, "", "k") for n, i in (("Cuarto", "cuarto"), ("PC", "pc"), ("Torre", "torre"))])
        self.app.tool_registry = crear_registro_herramientas(self.app)
        siguen = lambda: {f.id for f in jarvis_focos_musica.SINCRO.focos} if jarvis_focos_musica.SINCRO.activa else set()
        self.app._show_page("luces")
        pagina = self.app._pages["luces"]
        self.assertTrue(self.hasta(lambda: self.boton(pagina, "✓  Cuarto") is not None), self.fallas)
        self.boton(pagina, "✓  Cuarto").invoke()
        self.assertIsNotNone(self.boton(pagina, "＋  Cuarto"))  # al toque, sin esperar la lectura
        self.assertTrue(self.hasta(lambda: [f.musica for f in jarvis_focos.cargar()] == [False, True, True]), self.fallas)
        self.boton(pagina, "SINCRONIZAR").invoke()
        self.assertTrue(self.hasta(lambda: self.boton(pagina, "DETENER") is not None and siguen() == {"pc", "torre"}), self.fallas)
        self.assertIn("PC + Torre", self.app._vista_luces.luces_musica.cget("text"))
        self.assertEqual(falsos["cuarto"].ordenes, [])
        self.boton(pagina, "＋  Cuarto").invoke()
        self.assertTrue(self.hasta(lambda: siguen() == {"cuarto", "pc", "torre"}), self.fallas)
        self.boton(pagina, "✓  Torre").invoke()
        self.assertTrue(self.hasta(lambda: siguen() == {"cuarto", "pc"}), self.fallas)
        self.boton(pagina, "Suave").invoke()  # otro estilo: las mismas luces
        self.assertTrue(self.hasta(lambda: jarvis_focos_musica.SINCRO.estilo == "suave"), self.fallas)
        self.assertEqual(siguen(), {"cuarto", "pc"})
        self.boton(pagina, "DETENER").invoke()
        self.assertTrue(self.hasta(lambda: self.boton(pagina, "SINCRONIZAR") is not None and not siguen()), self.fallas)
        self.assertIsNotNone(self.boton(pagina, "＋  Torre"))
        self.assertEqual("\n".join(self.fallas), "")

    def _casa(self, modulo, archivo, aparatos, falsos):
        """Aparatos falsos en la ventana de verdad; buscar en la red a uno que no contesta tarda hasta ``self.buscado``."""
        import jarvis_focos
        import jarvis_focos_nube

        jarvis_focos.buscar_de_nuevo()
        self.addCleanup(jarvis_focos.buscar_de_nuevo)
        self.buscado = threading.Event()
        self.addCleanup(self.buscado.set)
        ruta = Path(core.DB_PATH).parent / archivo
        for parche in (patch.object(modulo, "ruta", lambda: ruta), patch.object(modulo, "_dispositivo", lambda a: falsos[a.id]),
                       patch.object(modulo, "_buscar_ip", lambda _a: self.buscado.wait(60) and None), patch.object(modulo, "ESPERA_REINTENTO_S", 0),
                       patch.object(jarvis_focos_nube, "configurada", return_value=True)):
            parche.start()
            self.addCleanup(parche.stop)
        modulo.guardar(aparatos)
        self.app.tool_registry = crear_registro_herramientas(self.app)

    def _tocar(self, interruptor):
        self.root.update()
        interruptor.event_generate("<Button-1>", x=5, y=5)

    def test_los_interruptores_de_las_luces_cambian_en_el_clic(self):
        """2026-12-30: la luz cambiaba y el interruptor no, hasta que se leían todas; una cortada de la pared tardaba 16 s."""
        import jarvis_focos
        from test_focos import FocoDeMusica

        class Lento(FocoDeMusica):
            def status(self):
                foto = super().status()  # lo que había al preguntar llega después
                time.sleep(0.3)
                return foto

            def turn_on(self):
                time.sleep(0.3)
                return super().turn_on()

        falsos = {"cama": Lento(), "pc": Lento(responde=False), "torre": Lento()}
        self._casa(jarvis_focos, "focos.json", [jarvis_focos.Foco(n, i, "10.0.0.1", "k") for n, i in (
            ("Cama", "cama"), ("PC", "pc"), ("Torre", "torre"))], falsos)
        self.app._show_page("luces")
        vista = self.app._vista_luces
        esta = lambda clave: vista.filas[clave].interruptor.jarvis_encendido
        self.assertTrue(self.hasta(lambda: "cama" in vista.filas and esta("cama") is False and esta("torre") is False, 15), self.fallas)
        self.assertIn("Leyendo", vista.filas["pc"].detalle.cget("text"))  # las que contestan no la esperan

        self._tocar(vista.filas["torre"].interruptor)
        self.assertEqual((esta("torre"), esta("todas"), falsos["torre"].dps["20"]), (True, True, False))  # antes que la luz
        cambios = []
        self.assertFalse(self.hasta(lambda: cambios.append(esta("torre")) or not all(cambios), 2), "volvió atrás")
        self.assertTrue(falsos["torre"].dps["20"])
        self.assertIn("Prendí", vista.estado.cget("text"))

        self.assertIn("Leyendo", vista.filas["pc"].detalle.cget("text"))
        self.buscado.set()
        self.assertTrue(self.hasta(lambda: "No responde" in vista.filas["pc"].detalle.cget("text"), 15), self.fallas)
        self.assertIsNone(esta("pc"))
        self._tocar(vista.filas["todas"].interruptor)  # apaga las que contestan, aunque la PC esté cortada
        self.assertEqual((esta("todas"), esta("torre"), esta("cama")), (False, False, False))
        self.assertTrue(self.hasta(lambda: "«PC» no responde" in vista.estado.cget("text"), 15), self.fallas)
        self.assertEqual((falsos["torre"].dps["20"], falsos["cama"].dps["20"], esta("torre")), (False, False, False))

        falsos["cama"].responde = False  # se cortó recién: el clic se deshace y se dice por qué
        self._tocar(vista.filas["cama"].interruptor)
        self.assertTrue(esta("cama"))
        self.assertTrue(self.hasta(lambda: esta("cama") is None and "«Cama» no responde" in vista.estado.cget("text"), 15), self.fallas)
        self.assertEqual("\n".join(self.fallas), "")

    def test_la_voz_y_el_celular_se_ven_en_los_interruptores(self):
        import jarvis_focos
        from test_focos import FocoDeMusica

        falsos = {"cama": FocoDeMusica(), "pc": FocoDeMusica(responde=False)}
        self._casa(jarvis_focos, "focos.json", [jarvis_focos.Foco("Cama", "cama", "10.0.0.1", "k"), jarvis_focos.Foco("PC", "pc", "10.0.0.2", "k")],
                   falsos)
        self.app._show_page("luces")
        vista = self.app._vista_luces
        self.assertTrue(self.hasta(lambda: "cama" in vista.filas and vista.filas["cama"].interruptor.jarvis_encendido is False, 15), self.fallas)
        self.app._lights_action_from_mobile({"action": "on", "light": "cama"})
        self.assertTrue(self.hasta(lambda: vista.filas["cama"].interruptor.jarvis_encendido, 15), self.fallas)
        with patch("jarvis_app_focos.ESPERA_CELULAR_S", 1):
            luces = self.app._lights_for_mobile()["lights"]  # el celular tampoco espera a la que no contesta
        self.assertFalse(self.buscado.is_set())
        self.assertEqual((luces[0]["state"]["encendida"], luces[1]["state"], luces[1]["error"]), (True, None, "Todavía no contesta."))
        self.assertEqual("\n".join(self.fallas), "")

    def test_los_interruptores_de_los_enchufes_cambian_en_el_clic(self):
        import jarvis_enchufes
        from test_enchufes import EnchufeFalso

        class Lento(EnchufeFalso):
            def status(self):
                foto = super().status()
                time.sleep(0.3)
                return foto

        falsos = {"cargador": Lento(), "ventilador": Lento(responde=False)}
        self._casa(jarvis_enchufes, "enchufes.json", [jarvis_enchufes.Enchufe(n, i, "10.0.0.1", "k") for n, i in (
            ("Ventilador", "ventilador"), ("Cargador", "cargador"))], falsos)
        self.app._show_page("enchufes")
        vista = self.app._vista_enchufes
        esta = lambda: vista.filas["cargador"].interruptor.jarvis_encendido
        self.assertTrue(self.hasta(lambda: "cargador" in vista.filas and esta(), 15), self.fallas)
        self.app._enchufes_cargar()  # la lectura de cada 5 s, justo antes del clic
        self.root.update()
        self._tocar(vista.filas["cargador"].interruptor)
        self.assertFalse(esta())
        cambios = []
        self.assertFalse(self.hasta(lambda: cambios.append(esta()) or any(cambios), 2), "volvió atrás")
        self.assertFalse(falsos["cargador"].dps["1"])
        self.assertEqual("\n".join(self.fallas), "")

    def test_elegir_una_escena_tocando_su_ventilador(self):
        """2026-12-27: las tarjetas de las escenas son ventiladores; el clic cae en el dibujo, no en un botón."""
        import jarvis_focos
        import jarvis_focos_nube
        from test_focos import FocoDeMusica

        archivo = Path(core.DB_PATH).parent / "focos.json"
        falso = FocoDeMusica()
        for parche in (patch.object(jarvis_focos, "ruta", lambda: archivo), patch.object(jarvis_focos, "_dispositivo", lambda f: falso),
                       patch.object(jarvis_focos_nube, "configurada", return_value=True)):
            parche.start()
            self.addCleanup(parche.stop)
        jarvis_focos.guardar([jarvis_focos.Foco("Cuarto", "cuarto", "", "k")])
        self.app.tool_registry = crear_registro_herramientas(self.app)
        self.app._show_page("luces")
        vista = self.app._vista_luces
        self.assertTrue(self.hasta(lambda: vista.seleccion == "cuarto"), self.fallas)
        self.assertTrue(self.hasta(lambda: vista.ventiladores.lienzos["aurora"].find_withtag("ventilador")
                                   or vista.lienzo.yview_moveto(0.4)), self.fallas)
        for nombre in ("aurora", "tormenta"):
            vista.ventiladores.lienzos[nombre].event_generate("<Button-1>", x=20, y=20)
            self.assertTrue(self.hasta(lambda: jarvis_focos._escena_de(str(falso.dps.get("25") or "")) == nombre), self.fallas)
            self.assertTrue(self.hasta(lambda: vista.tarjetas_escena[nombre][2].cget("fg") == vista.tarjetas_escena[nombre][0].cget(
                "highlightbackground")), self.fallas)  # marcada como la que está puesta
        self.assertEqual("\n".join(self.fallas), "")

    def test_el_segundo_router_en_la_vista_red_y_su_aviso(self):
        import jarvis_homelab

        base = jarvis_homelab.Base(Path(core.DB_PATH).parent / "homelab.db")
        ahora = time.time()
        base.guardar_corte(ahora - 3600, ahora - 3360, ahora - 3360, "router2", "Cámara del frente", "", "volvió junto con sus aparatos")
        self.app.homelab, self.app.homelab_router2 = base, Mock(anda=True)
        self.app._hay_internet = lambda: True
        with patch.object(jarvis_app.JarvisApp, "_datos_red", jarvis_ui_vistas.VistasMixin._datos_red):
            self.app._nav_buttons["red"].invoke()
            pagina = self.app._pages["red"]
            self.assertTrue(self.hasta(lambda: "●  Segundo router" in self.textos(pagina)), self.fallas)
        textos = " | ".join(self.textos(pagina))
        self.assertIn("El segundo router anda. Se cayó 1 vez", textos)
        self.assertIn("cayeron con él: Cámara del frente", textos)
        self.app._announce = Mock()
        self.app.events.put(("router2_aviso", "Se cayó el segundo router."))
        self.assertTrue(self.hasta(lambda: self.app._announce.called), self.fallas)
        self.assertEqual("\n".join(self.fallas), "")

    def test_solo_ventiladores_en_ajustes(self):
        """2026-12-26: la curva de ventiladores sin el undervolt, con su botón (driver de mentira)."""
        import jarvis_gpu_tuning as gpu

        self.app._gpu_profile_enabled = False
        pedidos = []
        self.app._start_direct_tool_action = lambda nombre, *_a, **_k: pedidos.append(nombre)
        self.app._refresh_gpu_profile_button()
        undervolt, ventiladores = self.app.gpu_profile_button, self.app.gpu_fans_button
        self.assertIn("NO", ventiladores.cget("text"))
        ventiladores.invoke()
        self.assertEqual(pedidos, ["apply_gpu_fan_curve"])
        core.guardar_preferencia(gpu.PREFERENCIA_MODO, gpu.MODO_VENTILADORES)  # lo que deja la herramienta
        self.app._gpu_profile_enabled = True
        self.app.events.put(("gpu_profile_button",))
        self.assertTrue(self.hasta(lambda: "SÍ" in ventiladores.cget("text")), self.fallas)
        self.assertIn("NO", undervolt.cget("text"))
        self.app.gpu_watcher = Mock()
        undervolt.invoke()  # pasa al perfil completo
        self.assertIn("SÍ", undervolt.cget("text"))
        self.assertIn("NO", ventiladores.cget("text"))
        self.assertEqual("\n".join(self.fallas), "")

    def test_jugando_la_ia_no_se_inicia_y_las_ordenes_directas_si(self):
        """2026-12-26: «aplica el undervolt» mal oída fue a la IA en medio del GTA VI y trabó todo."""
        import jarvis_agent

        self.addCleanup(core.configurar_ia_en_pausa, None)
        jugando = {"Grand Theft Auto VI"}
        core.configurar_ia_en_pausa(lambda: jugando)
        hecho = []
        self.app.conversation_id = core.crear_conversacion()
        self.app.audio_enabled = False
        self.app._spoken_audio, self.app._pending_plan_reply, self.app._live_row = set(), None, None
        enviar = lambda texto: (self.app.input.delete("1.0", "end"), self.app.input.insert("1.0", texto), self.app._send_text())
        with patch.object(jarvis_agent.requests, "post", side_effect=AssertionError("llamó a Ollama")) as ollama, \
                patch.object(core, "generar_audio_tts", return_value=""), patch.object(core, "guardar_respuesta", return_value="x"), \
                patch.object(core, "guardar_turno") as guardar, patch("jarvis_app_ordenes.OrdenesMixin._ejecutar_ruta",
                                                                     lambda _app, ruta: hecho.append(ruta)):
            enviar("contame algo sobre los volcanes")
            chat = lambda: " | ".join([*self.textos(self.app._pages["chat"]), *(w.get("1.0", "end") for w in self._todos(
                self.app._pages["chat"]) if isinstance(w, tk.Text))])  # las respuestas son de texto seleccionable
            self.assertTrue(self.hasta(lambda: "Estás en modo juego" in chat() and not self.app.busy), (self.fallas, chat()[-600:]))
            self.assertIn("Entendí «contame algo sobre los volcanes»", chat())
            self.assertEqual(hecho, [])
            enviar("aplica el underworld")
            self.assertEqual(len(hecho), 1)
            self.assertIn("apply_gpu_profile", str(hecho[0]))
        ollama.assert_not_called()
        guardar.assert_not_called()
        self.assertEqual("\n".join(self.fallas), "")

    def _todos(self, padre):
        for w in padre.winfo_children():
            yield w
            yield from self._todos(w)

    def test_los_botones_de_la_barra_abren_su_pagina(self):
        for clave, boton in self.app._nav_buttons.items():
            if clave in ("claude", "sonido", "aura", "red", "ajustes"):
                continue  # al entrar leen la PC, la casa o la tele de verdad: cada una tiene sus tests
            boton.invoke()
            self.hasta(lambda: False, 0.1)
            self.assertEqual(self.app._current_page, clave)
        self.assertEqual("\n".join(self.fallas), "")


if __name__ == "__main__":
    unittest.main()
