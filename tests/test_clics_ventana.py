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


def vista_interruptores():
    import jarvis_ui_ajustes_tarjetas

    return jarvis_ui_ajustes_tarjetas.INTERRUPTORES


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

    def tocar_ajuste(self, zona):
        """Un clic de verdad en Ajustes: en las tarjetas de la entrada o en la página del grupo que esté abierta."""
        tarjetas = self.app._ajustes_tarjetas
        vista = tarjetas.paginas if tarjetas.en_detalle else tarjetas
        self.assertTrue(self.hasta(lambda: zona in vista.zonas and vista.lienzo.winfo_viewable()), (zona, list(vista.zonas), self.fallas))
        z = vista.zonas[zona]
        if z.y + z.h > vista.lienzo.canvasy(vista.lienzo.winfo_height()):  # más abajo: con la rueda, como el usuario
            vista.lienzo.yview_moveto(max(0, z.y - 40) / max(1, vista.H * vista.s))
            self.root.update()
        x, y = round(z.x + z.w / 2), round(z.y + z.h / 2 - vista.lienzo.canvasy(0))
        vista.lienzo.event_generate("<Button-1>", x=x, y=y)
        vista.lienzo.event_generate("<ButtonRelease-1>", x=x, y=y)
        self.root.update()

    def test_ajustes_en_tarjetas(self):
        """2026-12-31: cada tarjeta hace lo mismo que el botón de siempre, «Deshacer» lo vuelve atrás y todo lo demás se abre."""
        import jarvis_theme
        import jarvis_ui_ajustes_tarjetas as tarjetas

        app = self.app
        app._refresh_tv_views = app._refresh_home_now = app._refresh_monitor_map = lambda *_a: None  # ni la tele ni los monitores de verdad
        app.floating = Mock()
        self.addCleanup(lambda: jarvis_theme.activar("cian"))
        app._floating_enabled, app._interrupt_enabled, app._pausa_auto = True, True, True
        app._refresh_floating_button()
        app._refresh_interrupt_button()
        app._refresh_animations_button()
        app._show_page("ajustes")
        vista = app._ajustes_tarjetas
        # Con la acción de verdad (guardan en la base de la prueba).
        for clave, preferencia in (("aviso", app._PREFERENCIA_AVISO), ("interrumpir", app._PREFERENCIA_INTERRUMPIR), ("animaciones", None),
                                   ("silencio", None), ("pausa", None), ("resumen_dia", None)):
            with self.subTest(interruptor=clave):
                antes = vista.m.llaves[clave]
                self.assertIsNotNone(antes)
                self.tocar_ajuste(clave)
                self.assertIs(vista.m.llaves[clave], not antes)
                self.assertIs(tarjetas.encendido(vista._boton(clave).cget("text")), not antes)
                if preferencia:
                    self.assertEqual(core.obtener_preferencia(preferencia), "0" if antes else "1")
                self.tocar_ajuste("deshacer")
                self.assertIs(vista.m.llaves[clave], antes)
                self.assertNotIn("deshacer", vista.zonas)  # no queda nada por deshacer
        # Los que tocan Windows, la cámara, la placa o el celular: que aprieten su botón.
        apretados = []

        def fingir(boton, textos):
            def orden():
                apretados.append(str(boton))
                boton.configure(text=textos[(textos.index(boton.cget("text")) + 1) % len(textos)])
            boton.configure(text=textos[0], command=orden)
        for clave in ("respuestas", "activacion", "continua", "mi_voz", "barra_sola", "campo_barra", "gestos", "ver_pantalla", "control", "windows"):
            fingir(vista._boton(clave), ["X: NO", "X: SÍ"])
        fingir(vista._boton("exigencia"), ["EXIGENCIA: MEDIA", "EXIGENCIA: ALTA", "EXIGENCIA: BAJA"])
        fingir(vista._boton("mano"), ["✋  MANO: DERECHA", "✋  MANO: IZQUIERDA"])
        fingir(vista._boton("puntero"), ["🖱  PUNTERO: MONITOR 1", "🖱  PUNTERO: MONITOR 2", "🖱  PUNTERO: MONITOR 3"])
        vista.refrescar()
        for clave in ("respuestas", "activacion", "continua", "mi_voz", "barra_sola", "campo_barra", "gestos", "ver_pantalla", "control", "windows",
                      "exigencia", "mano", "puntero"):
            with self.subTest(boton=clave):
                antes = vista._valor(clave, vista.m)
                apretados.clear()
                self.tocar_ajuste(clave)
                self.assertEqual(apretados, [str(vista._boton(clave))])
                self.assertNotEqual(vista._valor(clave, vista.m), antes)
                self.tocar_ajuste("deshacer")
                self.assertEqual(vista._valor(clave, vista.m), antes)
        # Placa: una u otra; «Nada» apaga la que esté.
        pedidos = []
        ventiladores, undervolt = app.gpu_fans_button, app.gpu_profile_button

        def placa(modo):
            pedidos.append(modo)
            ventiladores.configure(text="V: SÍ" if modo == "curva" else "V: NO")
            undervolt.configure(text="U: SÍ" if modo == "undervolt" else "U: NO")
        ventiladores.configure(command=lambda: placa("nada" if tarjetas.encendido(ventiladores.cget("text")) else "curva"))
        undervolt.configure(command=lambda: placa("nada" if tarjetas.encendido(undervolt.cget("text")) else "undervolt"))
        placa("nada")
        for modo in ("curva", "nada", "undervolt", "nada"):
            self.tocar_ajuste(f"placa {modo}")
            self.assertEqual((vista.m.placa, pedidos[-1]), (modo, modo))
        cuantos = len(pedidos)
        self.tocar_ajuste("placa nada")
        self.assertEqual(len(pedidos), cuantos)  # ya estaba así
        # Tema, sensibilidad, voz de prueba.
        self.tocar_ajuste("tema mark")
        self.assertEqual((jarvis_theme.tema_actual(), vista.m.tema), ("mark", "mark"))
        self.assertEqual(str(vista.lienzo.cget("bg")), tarjetas.FONDO)  # Ajustes sigue con los suyos
        self.tocar_ajuste("deshacer")
        self.assertEqual(jarvis_theme.tema_actual(), "cian")
        z = vista.zonas["sensibilidad"]
        vista.lienzo.event_generate("<Button-1>", x=round(z.x + z.w * 0.98), y=round(z.y + z.h / 2))
        vista.lienzo.event_generate("<ButtonRelease-1>", x=round(z.x + z.w * 0.98), y=round(z.y + z.h / 2))
        self.assertTrue(self.hasta(lambda: vista.m.sensibilidad == 10), vista.m.sensibilidad)
        with patch.object(app, "_test_voice", create=True) as probar:
            self.tocar_ajuste("voz probar")
        probar.assert_called_once()
        self.assertEqual("\n".join(self.fallas), "")

    def _ajustes(self):
        """Ajustes a la vista, sin la tele ni los monitores de verdad."""
        app = self.app
        app._refresh_tv_views = app._refresh_home_now = app._refresh_monitor_map = lambda *_a: None
        app._show_page("ajustes")
        return app, app._ajustes_tarjetas, app._ajustes_tarjetas.paginas

    def test_ajustes_todo_se_abre_y_se_vuelve(self):
        """2026-12-31: cada título y cada valor con flecha abre su página, el buscador también, y «‹ Ajustes» trae las tarjetas."""
        import jarvis_ui_ajustes_paginas as paginas

        app, vista, pagina = self._ajustes()
        casos = {f"grupo {g}": (g, "") for g in ("voz", "pantallas", "apariencia", "juego", "gestos", "conexiones", "inicio")}
        casos |= {"voz cambiar": ("voz", ""), "tema_inicio": ("apariencia", "temas"), "cerrar": ("juego", "cerrar"), "camaras": ("juego", "camaras"),
                  "propios": ("gestos", "propios"), "celular": ("conexiones", "celular"), "tele": ("conexiones", "tele"),
                  "internet": ("conexiones", "internet"), "documentos": ("memoria", "")}
        for zona, (grupo, tarjeta) in casos.items():
            with self.subTest(zona=zona):
                self.tocar_ajuste(zona)
                self.assertTrue(self.hasta(lambda: pagina.lienzo.winfo_viewable() and pagina._lugares), self.fallas)
                self.assertEqual((pagina.m.grupo, pagina.m.resaltada), (grupo, tarjeta))
                self.assertFalse(vista.lienzo.winfo_viewable())
                self.assertEqual(set(pagina._lugares), {n for fila in paginas.PAGINAS[grupo] for n in fila})
                self.tocar_ajuste("volver")
                self.assertTrue(self.hasta(vista.lienzo.winfo_viewable))
                self.assertFalse(pagina.lienzo.winfo_viewable())
        # De un grupo a otro, con las pestañas; y el buscador de arriba vuelve a las tarjetas para escribir.
        self.tocar_ajuste("grupo voz")
        for grupo, *_resto in paginas.PESTANAS:
            self.tocar_ajuste(f"pestana {grupo}")
            self.assertEqual(pagina.m.grupo, grupo)
        self.tocar_ajuste("buscar")
        self.assertTrue(self.hasta(vista.lienzo.winfo_viewable))
        # El buscador: sin tilde, y Enter abre el primero en su tarjeta.
        vista.busqueda.set("camaras")
        self.assertTrue(self.hasta(lambda: "resultado 0" in vista.zonas), self.fallas)
        self.assertNotIn("silencio", vista.zonas)
        self.assertIn("cámaras", vista._resultados[0][2])
        vista._primer_resultado()
        self.assertTrue(self.hasta(pagina.lienzo.winfo_viewable))
        self.assertEqual((pagina.m.grupo, pagina.m.resaltada), ("juego", "camaras"))
        app._show_page("tareas")
        app._show_page("ajustes")  # viniendo de otra sección, las tarjetas
        self.assertTrue(self.hasta(vista.lienzo.winfo_viewable))
        self.assertEqual(vista.busqueda.get(), "")
        vista.busqueda.set("palabra que no está")
        self.assertTrue(self.hasta(lambda: not any(z.startswith("resultado") for z in vista.zonas)))
        vista.busqueda.set("")
        # Las secciones, desde las tarjetas y desde la página de un grupo.
        self.tocar_ajuste("tareas")
        self.assertEqual(app._current_page, "tareas")
        app._show_page("ajustes")
        self.tocar_ajuste("grupo voz")
        vista.detalle.dock.zonas["ajustes"].accion()
        self.assertTrue(self.hasta(vista.lienzo.winfo_viewable))
        self.assertEqual("\n".join(self.fallas), "")

    def test_ajustes_cada_pagina_hace_lo_suyo(self):
        """2026-12-31: cada control de las ocho páginas, tocado como el usuario; lo que sale de Jarvis, de mentira."""
        import jarvis_mobile
        import jarvis_monitor_view
        import jarvis_theme
        import jarvis_ui_ajustes_paginas as paginas

        app, vista, pagina = self._ajustes()
        self.addCleanup(lambda: jarvis_theme.activar("cian"))
        hecho = []
        anotar = lambda nombre: lambda *a, **_k: hecho.append((nombre, *a))  # noqa: E731
        app._set_status = lambda *_a, **_k: None
        app.floating = Mock()

        def fingir(boton, *textos):
            def orden():
                hecho.append((str(boton),))
                boton.configure(text=textos[(textos.index(boton.cget("text")) + 1) % len(textos)])
            boton.configure(text=textos[0], command=orden)

        def toca_boton(zona, boton):
            hecho.clear()
            self.tocar_ajuste(zona)
            self.assertEqual(hecho, [(str(boton),)], zona)

        # Los interruptores, en sus páginas.
        donde = {n: g for g, filas in paginas.PAGINAS.items() for fila in filas for n in fila} | {"ver_pantalla": "conexiones", "control": "conexiones"}
        for clave, (boton, _t) in vista_interruptores().items():
            fingir(getattr(app, boton), "X: NO", "X: SÍ")
        fingir(app.mobile_button, "X: SÍ", "X: NO")
        movil = app.mobile = Mock(direccion="una:8765")
        guardado = {jarvis_mobile.PREFERENCIA_DISPOSITIVOS: '[{"nombre":"Uno","hash":"aaaaaaaaaaaaaaaa","desde":"2026-01-05 10:20"},'
                                                            '{"nombre":"Dos","hash":"bbbbbbbbbbbbbbbb","desde":"2026-02-06 11:30"}]'}
        movil.vinculacion = jarvis_mobile.Vinculacion(guardado.get, guardado.__setitem__)
        app._refresh_mobile_settings = lambda: None
        vista.abrir("voz")
        for clave in vista_interruptores():
            with self.subTest(interruptor=clave):
                self.tocar_ajuste(f"pestana {donde[clave]}")
                toca_boton(clave, vista._boton(clave))
                self.assertIs(pagina.m.m.llaves[clave], True)
        # Voz: elegir, probar, exigencia, registrar, programas y palabras.
        self.tocar_ajuste("pestana voz")
        for clave, boton in app._voice_buttons.items():
            boton.configure(state="normal", command=anotar(f"voz {clave}"))
        app._test_voice = anotar("probar")
        pagina.refrescar()
        for clave in app._voice_buttons:
            hecho.clear()
            self.tocar_ajuste(f"voz {clave}")
            self.tocar_ajuste(f"probar {clave}")
            self.assertEqual(hecho, [(f"voz {clave}",), ("probar", clave)])
        fingir(app.speaker_strictness_button, "EXIGENCIA: MEDIA", "EXIGENCIA: ALTA", "EXIGENCIA: BAJA")
        pagina.refrescar()
        for nombre in ("Baja", "Alta", "Media"):
            self.tocar_ajuste(f"exigencia {nombre}")
            self.assertEqual(pagina.m.m.ciclos["exigencia"], nombre)
        fingir(app.speaker_enroll_button, "R")
        toca_boton("registrar", app.speaker_enroll_button)
        app._pausa_programas_texto = "WhatsApp"
        pagina.refrescar()
        self.tocar_ajuste("agregar pausa")
        pagina.nuevo.insert(0, " Discord ")
        pagina._agregar()  # Enter
        self.assertEqual(app._pausa_programas(), ["WhatsApp", "Discord"])
        self.tocar_ajuste("sacar pausa WhatsApp")
        self.assertEqual((app._pausa_programas(), pagina.m.datos["programas"]), (["Discord"], ("Discord",)))
        import jarvis_correcciones

        core.guardar_preferencia(jarvis_correcciones.PREFERENCIA, '{"desmuntea": "desmutea", "carcador": "cargador"}')
        app._correcciones_aprendidas = jarvis_correcciones.cargar(core.obtener_preferencia)
        pagina.refrescar()
        self.tocar_ajuste("palabras")
        self.tocar_ajuste("olvidar carcador")
        self.assertEqual(jarvis_correcciones.cargar(core.obtener_preferencia), {"desmuntea": "desmutea"})
        self.assertNotIn("olvidar carcador", pagina.zonas)
        # Gestos.
        self.tocar_ajuste("pestana gestos")
        fingir(app.gesture_hand_button, "✋  MANO: DERECHA", "✋  MANO: IZQUIERDA")
        fingir(app.gesture_monitor_button, "🖱  PUNTERO: MONITOR 1", "🖱  PUNTERO: MONITOR 2")
        fingir(app.gesture_scroll_button, "↕  SCROLL: COMO EL CELULAR", "↕  SCROLL: INVERTIDO")
        app._open_gesture_preview, app._teach_gesture, app._assign_custom_gesture = anotar("camara"), anotar("ensenar"), anotar("asignar")
        app._delete_learned_gesture, app._gesture_label = anotar("borrar"), lambda _g: ("✋", "Garra")
        app.custom_gesture_labels["aprendido:g1"] = tk.Label(app._pages["ajustes"], text="sin asignar")
        pagina._cambiar()
        toca_boton("mano", app.gesture_hand_button)
        toca_boton("puntero", app.gesture_monitor_button)
        toca_boton("scroll", app.gesture_scroll_button)
        hecho.clear()
        for zona in ("ver camara", "ensenar", "asignar cuernos", "asignar aprendido:g1", "borrar aprendido:g1"):
            self.tocar_ajuste(zona)
        self.assertEqual(hecho, [("camara",), ("ensenar",), ("asignar", "cuernos"), ("asignar", "aprendido:g1"), ("borrar", "g1")])
        # Pantallas: tocar una muestra lo que se puede hacer con ella.
        V = jarvis_monitor_view.MonitorVista
        app._monitor_views = [V(1, "Uno", True, (0, 0, 1920, 1080), 100, True), V(2, "Dos", True, (-1920, 0, 1920, 1080), 100, False), V(3, "Tele", False, None, None, False)]
        app._run_monitor_action = anotar("monitor")
        self.tocar_ajuste("pestana pantallas")
        self.assertEqual(pagina._elegido().numero, 1)
        for numero in (3, 2):
            self.tocar_ajuste(f"monitor {numero}")
            hecho.clear()
            esperadas = jarvis_monitor_view.acciones(app._monitor_views[numero - 1])
            for i in range(len(esperadas)):
                self.tocar_ajuste(f"monitor accion {i}")
            self.assertEqual(hecho, [("monitor", h, a, t) for t, h, a in esperadas])
        app._refresh_monitor_map = anotar("mapa")
        hecho.clear()
        self.tocar_ajuste("actualizar monitores")
        self.assertEqual(hecho, [("mapa",)])
        # Apariencia (los temas de inicio, en su propio test).
        self.tocar_ajuste("pestana apariencia")
        for tema in ("nebula", "claro", "mark", "cian"):
            self.tocar_ajuste(f"tema {tema}")
            self.assertEqual((jarvis_theme.tema_actual(), pagina.m.m.tema), (tema, tema))
        # Juegos.
        self.tocar_ajuste("pestana juego")
        with patch.object(vista, "_poner_placa") as placa:
            for modo in ("nada", "curva", "undervolt"):
                self.tocar_ajuste(f"placa {modo}")
        self.assertEqual([c.args[0] for c in placa.call_args_list], ["nada", "curva", "undervolt"])
        self.tocar_ajuste("sacar cerrar Claude")
        self.assertEqual(pagina.m.datos["cerrar"], ("Docker",))
        self.tocar_ajuste("agregar cerrar")
        pagina.nuevo.insert(0, "discord")
        pagina._agregar()
        self.assertEqual(pagina.m.datos["cerrar"], ("Docker", "Discord"))
        for campo, valor in ((pagina.desde, "1:30"), (pagina.hasta, "6:00")):
            campo.delete(0, "end")
            campo.insert(0, valor)
        pagina._guardar_horario()  # Enter o salir del campo
        self.assertEqual((app._horario_descripciones(), pagina.desde.get()), (("01:30", "06:00"), "01:30"))
        pagina.desde.delete(0, "end")
        pagina.desde.insert(0, "cualquiera")
        pagina._guardar_horario()
        self.assertEqual((app._horario_descripciones(), pagina.desde.get()), (("01:30", "06:00"), "01:30"))
        self.tocar_ajuste("todo el dia")
        self.assertEqual(app._horario_descripciones(), ("00:00", "00:00"))
        # Conexiones.
        self.tocar_ajuste("pestana conexiones")
        app._pair_mobile, app._tv_search, app._tv_pair_start = anotar("vincular"), anotar("buscar"), anotar("vincular tele")
        app._tv_pair_finish = lambda: hecho.append(("codigo", app.tv_code_entry.get()))
        app._tv_forget = anotar("olvidar")
        app.tv_settings_status.configure(text="Esperando el código que muestra la tele…")
        app.mobile_pair_button.configure(state="normal")
        pagina._cambiar()
        hecho.clear()
        for zona in ("vincular", "copiar", "buscar tele", "vincular tele"):
            self.tocar_ajuste(zona)
        self.assertEqual(hecho, [("vincular",), ("buscar",), ("vincular tele",)])
        self.assertEqual(self.root.clipboard_get(), "una:8765")
        pagina.codigo.insert(0, " a1b2c3 ")
        self.tocar_ajuste("confirmar tele")
        self.assertEqual(hecho[-1], ("codigo", "a1b2c3"))
        with patch.object(paginas.messagebox, "askyesno", return_value=False):
            self.tocar_ajuste("desvincular aaaaaaaaaaaa")
            self.tocar_ajuste("olvidar tele")
        self.assertEqual((len(movil.vinculacion.vinculados()), hecho[-1][0]), (2, "codigo"))
        with patch.object(paginas.messagebox, "askyesno", return_value=True):
            self.tocar_ajuste("desvincular aaaaaaaaaaaa")
            self.tocar_ajuste("olvidar tele")
        self.assertEqual(([v[1] for v in movil.vinculacion.vinculados()], hecho[-1]), (["Dos"], ("olvidar",)))
        toca_boton("app celular", app.mobile_button)
        self.assertNotIn("vincular", pagina.zonas)  # apagada: solo el interruptor
        # Arranque y Memoria.
        app._start_direct_tool_action, app._tool_knowledge_update = anotar("herramienta"), anotar("memoria")
        hecho.clear()
        self.tocar_ajuste("pestana inicio")
        self.tocar_ajuste("escuchar resumen")
        self.tocar_ajuste("pestana memoria")
        self.tocar_ajuste("revisar documentos")
        self.assertEqual([h[:2] for h in hecho], [("herramienta", "morning_briefing"), ("memoria",)])
        self.assertEqual("\n".join(self.fallas), "")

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
        for clave, (_nombre, _resumen, clase) in temas.TEMAS.items():
            with self.subTest(tema=clave):
                self.app._show_page("ajustes")
                self.tocar_ajuste("tema_inicio")  # Ajustes → Apariencia → Tema de inicio
                self.tocar_ajuste(f"inicio {clave}")
                titulo = self.app._temas_inicio[clave][1]
                self.assertEqual(self.app._ajustes_tarjetas.paginas.m.m.valores["tema_inicio"], temas.TEMAS[clave][0])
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

    PROGRAMAS = {"actualizaciones": [("Git", "Git.Git", "2.56.1", "2.56.1.2"), ("Docker Desktop", "Docker.DockerDesktop", "4.102.0", "4.103.0")],
                 "inicio": [("Steam", True), ("Discord", False)], "error_winget": ""}

    def _vista_programas(self):
        """PROGRAMAS a la vista, con winget de mentira: (la vista, órdenes ejecutadas, cada lectura de los datos)."""
        app, hechas, lecturas = self.app, [], []
        app.conversation_id, app.audio_enabled, app._closing, app.busy = "prueba", False, False, False
        app._spoken_audio, app._pending_plan_reply, app._live_row, app._gesture = set(), None, None, None
        app._last_action_cards, app._recording_for_plan_approval, app.recorder = {}, False, None
        app._mobile_question = lambda *_a, **_k: None
        app._floating_active = lambda: False
        app.floating = Mock()

        def ejecutar(nombre, argumentos, **_k):
            hechas.append((nombre, argumentos))
            return "Actualicé Git a la 2.56.1.2."

        def datos(inicio_nomas=False):
            lecturas.append(inicio_nomas)
            return {**self.PROGRAMAS, "parcial": inicio_nomas}
        for parche in (patch.object(jarvis_ui_vistas, "datos_programas", side_effect=datos), patch.object(core, "guardar_turno"),
                       patch.object(app.tool_registry, "execute", side_effect=ejecutar), patch.object(app, "_listening_status", return_value="LISTO")):
            parche.start()
            self.addCleanup(parche.stop)
        self.hasta(lambda: False, 0.1)
        app._show_page("inicio")
        self.assertTrue(self.hasta(lambda: self.vista_inicio().zonas.get("programas") is not None), self.fallas)
        self.tocar_en(self.vista_inicio(), "programas")  # como el usuario: desde el dock del Inicio
        self.assertEqual(app._current_page, "programas")
        vista = app._vista_programas
        self.assertTrue(self.hasta(lambda: "todo" in vista.zonas), (list(vista.zonas), self.fallas))
        return vista, hechas, lecturas

    def vista_inicio(self):
        return self.app._vista_inicio

    def tocar_en(self, vista, zona):
        """Un clic de verdad en una zona de una vista dibujada; si está más abajo, se desplaza hasta ella."""
        self.assertTrue(self.hasta(lambda: zona in vista.zonas and vista.lienzo.winfo_viewable()), (zona, list(vista.zonas), self.fallas))
        z = vista.zonas[zona]
        if not vista.lienzo.canvasy(0) <= z.y <= vista.lienzo.canvasy(vista.lienzo.winfo_height()) - z.h:
            vista.lienzo.yview_moveto(max(0, z.y - 40) / max(1, vista.H * vista.s))
            self.root.update()
        x, y = round(z.x + z.w / 2), round(z.y + z.h / 2 - vista.lienzo.canvasy(0))
        vista.lienzo.event_generate("<Button-1>", x=x, y=y)
        vista.lienzo.event_generate("<ButtonRelease-1>", x=x, y=y)
        self.root.update()

    @staticmethod
    def dibujado(vista):
        c = vista.lienzo
        return " ".join(c.itemcget(i, "text") for i in c.find_withtag("dib") if c.type(i) == "text")

    def test_autorizar_una_actualizacion_en_programas(self):
        """2026-12-31, pedido del usuario: autorizar en la misma vista, sin pasar por el chat."""
        app = self.app
        vista, hechas, lecturas = self._vista_programas()
        pregunta = lambda: "si" in vista.zonas  # noqa: E731
        libre = lambda: not app.busy and not vista.m.leyendo  # noqa: E731
        # «No»: no hace nada y el botón vuelve.
        self.tocar_en(vista, "programa Git.Git")
        self.assertTrue(self.hasta(pregunta), self.fallas)
        self.assertEqual(app._current_page, "programas")  # no se fue al chat
        self.assertEqual(vista.m.pregunta[:2], ("programa Git.Git", "Actualizar Git a la 2.56.1.2"))
        self.assertNotIn("programa Git.Git", vista.zonas)  # en su lugar están «Sí, autorizar» y «No»
        self.assertIn("programa Docker.DockerDesktop", vista.zonas)
        self.assertEqual(hechas, [])
        self.tocar_en(vista, "no")
        self.assertTrue(self.hasta(libre), self.fallas)
        self.assertEqual((hechas, app._pending_plan_reply, vista.m.pregunta), ([], None, None))
        # «Sí, autorizar» en la tarjeta: se ejecuta, y en el chat queda resuelta.
        self.hasta(lambda: False, 1.0)  # la vista se vuelve a leer
        self.tocar_en(vista, "programa Git.Git")
        self.assertTrue(self.hasta(pregunta), self.fallas)
        self.tocar_en(vista, "si")
        self.assertTrue(self.hasta(lambda: hechas and libre()), self.fallas)
        self.assertEqual(hechas, [("update_programs", {"name": "Git.Git"})])
        self.assertEqual(app._current_page, "programas")
        self.assertIsNone(self.boton(app._pages["chat"], "AUTORIZAR"))
        # Con el teclado: Escape es «no».
        self.hasta(lambda: False, 1.0)
        hechas.clear()
        self.tocar_en(vista, "programa Git.Git")
        self.assertTrue(self.hasta(pregunta), self.fallas)
        self.assertEqual(vista._foco, "si")
        app._show_page("tareas")  # irse con la pregunta abierta y volver: sigue ahí
        self.root.update()
        app._show_page("programas")
        self.root.update()
        self.assertTrue(pregunta())
        vista._escape()
        self.assertTrue(self.hasta(libre), self.fallas)
        self.assertEqual((hechas, vista.m.pregunta), ([], None))
        # Todas; con un «sí» (la voz, el celular o el chat): la pregunta de la vista también se va.
        self.hasta(lambda: False, 1.0)
        self.tocar_en(vista, "todo")
        self.assertTrue(self.hasta(pregunta), self.fallas)
        self.assertIn("¿Actualizar los 2 programas?", self.dibujado(vista))
        cuantas = len(lecturas)
        self.tocar_en(vista, "revisar")  # «Revisar» con la pregunta abierta: no se pierde
        self.assertTrue(self.hasta(lambda: len(lecturas) > cuantas and not vista.m.leyendo), self.fallas)
        self.assertTrue(pregunta())
        app._resolve_plan_approval(True)
        self.assertTrue(self.hasta(lambda: hechas and libre()), self.fallas)
        self.assertEqual(hechas, [("update_programs", {"name": "all"})])
        self.assertFalse(pregunta())
        # Mirando otra sección cuando llega la pregunta: al chat, como siempre.
        self.hasta(lambda: False, 1.0)
        vista.zonas["programa Git.Git"].accion()  # sin atender eventos en el medio: la pregunta llega con otra sección a la vista
        app._show_page("tareas")
        self.assertTrue(self.hasta(lambda: app._current_page == "chat" and self.boton(app._pages["chat"], "AUTORIZAR") is not None), self.fallas)
        self.boton(app._pages["chat"], "NO").invoke()
        self.assertTrue(self.hasta(lambda: not app.busy))
        self.assertEqual("\n".join(self.fallas), "")

    def test_el_avance_y_la_falla_en_la_tarjeta_del_programa(self):
        """2026-12-31: el motivo salía arriba, cortado, y se iba solo a los seis segundos."""
        app = self.app
        vista, _hechas, _lecturas = self._vista_programas()

        def progreso(fase, fraccion, detalle):
            app.events.put(("winget_progreso", {"paquete": "Git", "fase": fase, "fraccion": fraccion, "detalle": detalle, "indice": 1, "cantidad": 1}))
            self.hasta(lambda: False, 0.3)
        progreso("descargando", 0.4, "12 MB de 30 MB")
        self.assertIn("12 MB de 30 MB", self.dibujado(vista))
        self.assertIn("40 %", self.dibujado(vista))
        self.assertNotIn("programa Git.Git", vista.zonas)
        progreso("error", None, "No pude actualizar Git: lo está usando bash.exe. Cerralo y probá de nuevo.")
        app._cargar_vista("programas", forzar=True)  # se vuelve a leer la vista
        self.assertTrue(self.hasta(lambda: not vista.m.leyendo))
        self.assertIn("lo está usando bash.exe", self.dibujado(vista))
        self.assertIn("Probar de nuevo", self.dibujado(vista))
        self.assertIn("programa Git.Git", vista.zonas)
        progreso("descargando", 0.1, "3 MB de 30 MB")  # otro intento: el motivo viejo se va
        self.assertNotIn("bash.exe", self.dibujado(vista))
        progreso("terminado", 1.0, "Listo")
        self.assertIn("Listo", self.dibujado(vista))
        app._cargar_vista("programas", forzar=True)
        self.assertTrue(self.hasta(lambda: not vista.m.leyendo and not vista.m.progresos))
        self.assertEqual("\n".join(self.fallas), "")

    def test_cambiar_lo_que_arranca_con_windows(self):
        """El interruptor lanza la herramienta y vuelve a leer solo el inicio: winget tarda segundos."""
        self.app._refresh_tv_views = Mock()  # Ajustes muestra también la tele, que acá no hay
        vista, hechas, lecturas = self._vista_programas()
        self.assertEqual(lecturas, [False])
        self.tocar_en(vista, "inicio Discord")
        self.assertTrue(self.hasta(lambda: len(lecturas) == 2 and not vista.m.cambiando), self.fallas)
        self.assertEqual((hechas, lecturas), ([("startup_apps", {"action": "enable", "name": "Discord"})], [False, True]))
        self.assertEqual(len(vista.m.actualizaciones), 2)  # lo de winget sigue
        self.tocar_en(vista, "inicio Steam")
        self.assertTrue(self.hasta(lambda: len(hechas) == 2 and not self.app.busy), self.fallas)
        self.assertEqual(hechas[-1], ("startup_apps", {"action": "disable", "name": "Steam"}))
        self.assertTrue(self.app.orb_canvas.winfo_ismapped() and self.app.status.winfo_ismapped())  # 2027-01-02: el orbe y la respuesta
        self.app._nav_buttons["ajustes"].invoke()
        self.root.update()
        self.assertEqual(self.app._current_page, "ajustes")
        self.assertEqual("\n".join(self.fallas), "")

    def test_buscar_e_instalar_un_programa(self):
        """Escribir, Enter, «Instalar» y autorizar ahí mismo."""
        import jarvis_ui_programas

        app = self.app
        vista, hechas, _lecturas = self._vista_programas()
        encontrado = {"resultados": [("VLC media player", "VideoLAN.VLC", "3.0.24", False), ("Git", "Git.Git", "2.56.1.2", True)], "iconos": {}}
        with patch.object(jarvis_ui_programas, "buscar_para_instalar", return_value=encontrado) as buscar:
            self.root.focus_force()
            vista.entrada.focus_force()
            vista.entrada.insert(0, "vlc")
            self.root.update()
            vista.entrada.event_generate("<Return>")
            self.assertTrue(self.hasta(lambda: "instalar VideoLAN.VLC" in vista.zonas), self.fallas)
            buscar.assert_called_once_with("vlc")
        self.assertIn("Ya lo tenés", self.dibujado(vista))
        self.assertNotIn("instalar Git.Git", vista.zonas)
        self.tocar_en(vista, "instalar VideoLAN.VLC")
        self.assertTrue(self.hasta(lambda: "si" in vista.zonas), self.fallas)
        self.assertEqual((app._current_page, vista.m.pregunta[1], hechas), ("programas", "Instalar VLC media player", []))
        self.tocar_en(vista, "si")
        self.assertTrue(self.hasta(lambda: hechas and not app.busy), self.fallas)
        self.assertEqual(hechas, [("install_program", {"name": "VideoLAN.VLC"})])
        self.tocar_en(vista, "cerrar busqueda")
        self.assertTrue(self.hasta(lambda: "todo" in vista.zonas))
        self.assertEqual(vista.entrada.get(), "")
        # Lo que llega de una búsqueda que ya se cerró no aparece.
        app.events.put(("programas_busqueda", "vlc", encontrado))
        self.hasta(lambda: False, 0.3)
        self.assertNotIn("instalar VideoLAN.VLC", vista.zonas)
        self.assertEqual("\n".join(self.fallas), "")

    def test_tab_completa_en_el_chat_y_en_la_barra(self):
        """2026-12-31, pedido del usuario: al escribir «acomo…», lo que falta en gris, y Tab lo escribe."""
        import jarvis_barra
        from test_campo_barra import _Windows

        app = self.app
        with core.conexion_db() as connection:
            connection.execute("INSERT INTO conversaciones (id) VALUES ('c')")
            for _ in range(2):
                connection.execute("INSERT INTO mensajes (conversacion_id, rol, contenido) VALUES ('c', 'user', 'Acomodá las ventanas')")
        app._adivino = None
        app._iniciar_adivino()
        self.assertTrue(self.hasta(lambda: app._adivino.completar("acomo") == "dá las ventanas"))
        app._send_text = Mock()
        app._show_page("chat")
        campo, gris = app.input, app._fantasma_chat
        with patch.object(campo, "focus_get", return_value=campo):  # el escritorio de los tests no da el teclado
            campo.insert("end", "Acomo")
            self.assertTrue(self.hasta(gris.cartel.winfo_ismapped), self.fallas)
            self.assertEqual((gris.cartel.cget("text"), campo.get("1.0", "end-1c")), ("dá las ventanas", "Acomo"))
            self.root.focus_force()  # las teclas van adonde Tk tiene el foco
            campo.focus_force()
            self.assertTrue(self.hasta(lambda: gris.falta), self.fallas)
            campo.event_generate("<Tab>")
            self.assertEqual(campo.get("1.0", "end-1c"), "Acomodá las ventanas")
            self.assertTrue(self.hasta(lambda: not gris.cartel.winfo_ismapped()))
            app._send_text.assert_not_called()  # Tab completa; mandarlo es con Enter

        w = _Windows()
        lector = Mock(medidas={h: w.medida(h) for h in w.lista}, claro=False, ultima=float("inf"))
        for parche in (patch.object(jarvis_barra, "Windows", return_value=w), patch.object(jarvis_barra, "Lector", return_value=lector)):
            parche.start()
            self.addCleanup(parche.stop)
        app.campo_barra, app._closing = None, False
        self.addCleanup(app._cerrar_campo_barra)
        app._abrir_campo_barra()
        self.assertTrue(self.hasta(lambda: app.campo_barra.campos), self.fallas)
        barra = app.campo_barra.campos[102]
        with patch.object(barra.entrada, "focus_get", return_value=barra.entrada):
            self.hasta(lambda: False, 0.1)
            self.assertFalse(barra.fantasma.falta)  # la ayuda («Escribile a Jarvis…») no se completa
            barra.escribir("acomo")
            barra.enfocar()
            barra.entrada.icursor("end")
            self.assertTrue(self.hasta(barra.fantasma.cartel.winfo_ismapped), self.fallas)
            barra.entrada.focus_force()
            self.assertTrue(self.hasta(lambda: barra.fantasma.falta), self.fallas)
            barra.entrada.event_generate("<Tab>")
            self.assertEqual(barra.texto(), "acomodá las ventanas")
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

    def _vista_rutinas(self):
        self.app._nav_buttons["rutinas"].invoke()
        self.root.update()
        return self.app._vista_rutinas

    def test_rutinas_sugeridas(self):
        self._costumbres(("tv_control", {"action": "power_on"}), ("lights_control", {"action": "on"}),
                         ("set_system_volume", {"percentage": 30}))
        vista = self._vista_rutinas()
        self.assertTrue(self.hasta(lambda: "sugerida crear" in vista.zonas), self.fallas)
        self.assertEqual(len(vista.m.sugerencias), 3)
        self.tocar_en(vista, "sugerida crear")
        [creada] = vista.m.rutinas
        self.assertTrue(creada.active)
        self.assertIn(f"rutina {creada.identifier}", vista.zonas)
        self.assertEqual(len(vista.m.sugerencias), 2)
        self.tocar_en(vista, "sugerida ahora no")
        self.assertEqual(len(vista.m.sugerencias), 1)
        self.tocar_en(vista, "sugerida nunca")
        self.assertNotIn("sugerida crear", vista.zonas)
        self.assertEqual(len(jarvis_costumbres.rutinas.listar_automatizaciones()), 1)
        self.assertEqual("\n".join(self.fallas), "")

    def test_el_aviso_de_una_sugerida_llega_con_rutinas_abierta(self):
        vista = self._vista_rutinas()
        self._costumbres(("tv_control", {"action": "power_on"}))
        avisos = []
        self.app._announce = avisos.append
        [sugerencia] = jarvis_costumbres.sugerencias(self.app.tool_registry)
        self.app.events.put(("rutina_sugerida", sugerencia))
        self.assertTrue(self.hasta(lambda: "sugerida crear" in vista.zonas), self.fallas)
        self.assertIn("prender la tele", avisos[0])
        self.assertEqual("\n".join(self.fallas), "")

    def escribir_en(self, vista, campo, texto):
        """Lo escrito en un campo de la vista, con el teclado puesto ahí."""
        entrada = vista._entradas[campo][1]
        self.assertTrue(self.hasta(entrada.winfo_ismapped), (campo, self.fallas))
        entrada.delete(0, "end")
        entrada.insert(0, texto)
        self.root.update()

    def test_crear_cambiar_y_eliminar_una_rutina(self):
        """2027-01-02, pedido del usuario: tarjetas con su ficha, sin perder el orbe ni la respuesta. De punta a punta, con clics, en
        una ventana angosta y en una ancha."""
        listar = jarvis_costumbres.rutinas.listar_automatizaciones
        for tamano in ("960x1000+0+0", "1800x950+0+0"):
            with self.subTest(tamano=tamano):
                self.root.geometry(tamano)
                vista = self._vista_rutinas()
                self.hasta(lambda: False, 0.3)
                self.assertTrue(self.app.orb_canvas.winfo_ismapped() and self.app.status.winfo_ismapped())  # el orbe y la respuesta
                tocar = lambda *zonas: [self.tocar_en(vista, z) for z in zonas]  # noqa: B023, E731
                tocar("nueva", "guardar")
                self.assertIn("cuándo", vista.m.error)
                tocar("cuando frase")
                self.escribir_en(vista, "frases", "modo prueba, probando")
                tocar("categoria Luces", "accion lights_control", "valor action brightness", "accion lista")
                self.assertIn("Nivel", vista.m.accion.error)  # falta cuánto
                self.escribir_en(vista, "dato level", "20")
                tocar("accion lista", "agregar")
                self.escribir_en(vista, "buscar_accion", "bloquear")
                tocar("accion lock_computer")  # no lleva datos
                self.assertIn("Al decir «modo prueba» o «probando»: poner las luces al 20 %", self.dibujado(vista))
                tocar("guardar")
                [r] = listar()
                self.assertEqual((r.name, r.phrases, [s.tool for s in r.steps]), ("Modo prueba", ("modo prueba", "probando"), ["lights_control", "lock_computer"]))
                # La tarjeta: el interruptor la pausa sin abrirla; tocarla abre la ficha.
                tocar(f"llave {r.identifier}")
                self.assertEqual((listar()[0].active, vista.m.borrador), (False, None))
                tocar(f"llave {r.identifier}", f"rutina {r.identifier}")
                self.assertTrue(listar()[0].active)
                # Cambiar cuándo, el nombre y los pasos, ahí mismo.
                tocar("cambiar cuando", "cuando hora")
                self.escribir_en(vista, "hora", "07:45")
                tocar("dia 6", "dia 7", "cambiar cuando", "sacar 1", "paso 0")
                self.escribir_en(vista, "dato level", "35")
                tocar("accion lista", "sola")
                self.escribir_en(vista, "nombre", "Despertar")
                self.assertEqual(listar()[0].name, "Modo prueba")  # todavía no
                tocar("guardar")
                [r] = listar()
                self.assertEqual((r.name, r.trigger, r.time, r.days, r.permission), ("Despertar", "hora", "07:45", (1, 2, 3, 4, 5), "automatica"))
                self.assertEqual([dict(s.arguments) for s in r.steps], [{"action": "brightness", "level": 35}])
                # Probar la hace de verdad, y eliminar pregunta.
                self.app.busy = False
                with patch.object(self.app, "_run_routine_from_mobile", create=True) as probar:
                    tocar("probar")
                probar.assert_called_once_with(r.identifier, desde="desde Rutinas")
                tocar("eliminar", "no eliminar")
                self.assertEqual(len(listar()), 1)
                tocar("eliminar", "si eliminar")
                self.assertEqual((listar(), vista.m.borrador), ([], None))
        self.assertEqual("\n".join(self.fallas), "")

    def test_nueva_rutina_despues_de_una_accion(self):
        vista = self._vista_rutinas()
        for zona in ("nueva", "cuando accion"):
            self.tocar_en(vista, zona)
        self.assertIn("previa extender un monitor", vista.zonas)
        self.assertEqual(vista.m.borrador.cuando(), "Después de extender un monitor")
        vista.lienzo.focus_force()
        vista.lienzo.event_generate("<Escape>")
        self.assertIsNotNone(vista.m.salir)  # había algo elegido: pregunta
        self.tocar_en(vista, "salir descartar")
        self.assertIsNone(vista.m.borrador)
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

    def test_aura_al_lado_de_jarvis_en_las_secciones_sin_cabecera(self):
        """2027-01-02: Rutinas y Programas no tienen la cabecera común, y con ella se había ido la insignia de AURA."""
        import jarvis_enchufes
        import jarvis_ui_aura
        from test_enchufes import EnchufeFalso

        app, insignia = self.app, self.app._aura_lateral
        self._casa(jarvis_enchufes, "enchufes.json", [jarvis_enchufes.Enchufe("Cargador", "cargador", "10.0.0.1", "k")],
                   {"cargador": EnchufeFalso()})
        app._show_page("enchufes")
        self.assertTrue(self.hasta(lambda: "cargador" in app._vista_enchufes.filas, 15), self.fallas)
        luces = lambda n, de=12: [{"estado": {"encendida": i < n, "modo": "color", "color": "#a020f0"}} for i in range(de)]
        for alto in (1000, 640):  # con la ventana baja aparece la barra de desplazamiento y hay menos lugar
            self.root.geometry(f"960x{alto}")
            for seccion in ("rutinas", "programas"):
                app._show_page(seccion)
                self.assertTrue(self.hasta(insignia.winfo_ismapped))
                for focos, texto in (([], "LUCES · TELE · CÁMARAS"), (luces(0), "LUCES APAGADAS"), (luces(1), "1 LUZ PRENDIDA"),
                                     (luces(12), "12 LUCES PRENDIDAS")):
                    jarvis_ui_aura.pintar_insignias(app, focos)
                    self.root.update()
                    self.assertEqual(insignia.detalle.cget("text"), texto)
                    self.assertGreaterEqual(insignia.nombre.winfo_width(), insignia.nombre.winfo_reqwidth())
                with patch.object(type(insignia.detalle), "PAUSA_MS", 50):  # el largo no entra: se desliza, como «Sonando ahora»
                    jarvis_ui_aura.pintar_insignias(app, [])
                    self.assertTrue(insignia.detalle.desborda())
                    self.assertTrue(self.hasta(lambda: insignia.detalle._desplazado > 2), (alto, seccion))
                    jarvis_ui_aura.pintar_insignias(app, [])  # la lectura de cada rato no lo vuelve a empezar
                    self.assertGreater(insignia.detalle._desplazado, 2)
            app._show_page("chat")  # acá está la de la cabecera: una sola
            self.assertTrue(self.hasta(lambda: not insignia.winfo_ismapped()))
        app._show_page("rutinas")
        self.assertTrue(self.hasta(insignia.winfo_ismapped))
        insignia.nombre.event_generate("<Button-1>", x=3, y=3)
        self.root.update()
        self.assertEqual(app._current_page, "enchufes")  # AURA, en la última pestaña que se vio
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
