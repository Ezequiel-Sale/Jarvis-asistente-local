"""Rutinas sugeridas (jarvis_costumbres): qué se considera costumbre, qué no se sugiere nunca y qué pasa al contestar.
Base de datos temporal, nunca la del usuario."""

import json
import queue
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import jarvis_actions
import jarvis_app_rutinas
import jarvis_buenos_dias
import jarvis_core as core
import jarvis_costumbres as c
import jarvis_routines as r
from jarvis_app_rutinas import RutinasMixin
from jarvis_tools import crear_registro_herramientas

AHORA = datetime(2026, 12, 24, 20, 0)
PRENDER_TELE = ("tv_control", {"action": "power_on"})


def accion(momento, nombre, argumentos, manual=True):
    return c.Fila(momento, "accion", nombre, argumentos, manual)


def evento(momento, nombre, detalle=""):
    return c.Fila(momento, "evento", nombre, {"detalle": detalle} if detalle else {}, True)


def dia(hace, hora=18, minuto=0):
    return (AHORA - timedelta(days=hace)).replace(hour=hora, minute=minuto)


def tras_evento(trigger, despues, dias=range(6, 0, -1), aciertos=None, detalle=""):
    """Un episodio por día, a horas distintas (para que no sea además una costumbre de hora)."""
    filas = []
    for n, d in enumerate(dias):
        momento = dia(d, 8 + (n * 5) % 12)
        filas.append(evento(momento, trigger, detalle))
        if aciertos is None or n in aciertos:
            filas.append(accion(momento + timedelta(seconds=40), *despues))
    return filas


class BuscarTests(unittest.TestCase):
    def test_tras_un_evento(self):
        [s] = c.buscar(tras_evento(r.DISPARADOR_PC_PRENDIDA, PRENDER_TELE), AHORA)
        self.assertEqual((s.trigger, s.herramienta, s.veces, s.de, s.dias_vistos), ("pc_prendida", "tv_control", 6, 6, 6))
        self.assertEqual(s.texto, "Cuando prendés la PC, casi siempre me pedís prender la tele. ¿Lo hago solo?")

    def test_umbral_de_dias_y_proporcion(self):
        auris = r.DISPARADOR_AURICULARES_CONECTADOS
        self.assertEqual(c.buscar(tras_evento(auris, PRENDER_TELE, range(4, 0, -1)), AHORA), [])  # 4 días
        ocho = range(9, 0, -1)
        self.assertTrue(c.buscar(tras_evento(auris, PRENDER_TELE, ocho, {0, 2, 4, 5, 7, 8}), AHORA))  # 6 de 9
        self.assertEqual(c.buscar(tras_evento(auris, PRENDER_TELE, ocho, {0, 3, 5, 7, 8}), AHORA), [])  # 5 de 9
        mismo_dia = [f for h in range(8, 16) for f in (evento(dia(1, h), auris), accion(dia(1, h, 1), *PRENDER_TELE))]
        self.assertEqual(c.buscar(mismo_dia, AHORA), [])

    def test_lo_que_se_dejo_de_hacer_no_se_sugiere(self):
        """El reajuste de la tele: semanas de costumbre y después nada, porque pasó a hacerse solo."""
        filas = tras_evento(r.DISPARADOR_USB_CONECTADO, PRENDER_TELE, range(20, 0, -1), set(range(17)))
        self.assertEqual(c.buscar(filas, AHORA), [])
        viejas = tras_evento(r.DISPARADOR_USB_CONECTADO, PRENDER_TELE, range(40, 30, -1))
        self.assertEqual(c.buscar(viejas, AHORA), [])

    def test_tras_una_accion_de_cualquier_origen(self):
        filas = []
        for d in range(6, 0, -1):
            m = dia(d, 8 + d)
            filas += [accion(m, "configure_display", {"action": "extend"}, manual=False),
                      accion(m + timedelta(seconds=5), "configure_display", {"action": "extend"}, manual=False),
                      accion(m + timedelta(seconds=30), "set_system_volume", {"percentage": 30})]
        [s] = c.buscar(filas, AHORA)
        self.assertEqual((s.trigger, s.frases, s.de), ("tras_accion", ("extender un monitor",), 6))
        self.assertEqual(s.cuando, "Después de extender un monitor")

    def test_lo_que_hace_una_rutina_no_es_una_costumbre(self):
        filas = [accion(f.momento, f.nombre, f.argumentos, manual=f.tipo == "evento") if f.tipo == "accion" else f
                 for f in tras_evento(r.DISPARADOR_PC_PRENDIDA, PRENDER_TELE)]
        self.assertEqual(c.buscar(filas, AHORA), [])

    def test_el_uso_normal_no_se_sugiere(self):
        apagar = ("tv_control", {"action": "power_off"})
        self.assertEqual(c.buscar(tras_evento(r.DISPARADOR_TELE_ENCENDIDA, apagar), AHORA), [])
        app = tras_evento(r.DISPARADOR_TELE_APP_ABIERTA, ("tv_control", {"action": "set_volume", "level": 20}), detalle="YouTube")
        self.assertEqual(c.buscar(app, AHORA), [])
        luces = [f for d in range(6, 0, -1) for f in (accion(dia(d, 8 + d), "lights_control", {"action": "on"}),
                                                      accion(dia(d, 8 + d, 2), "lights_control", {"action": "off"}))]
        self.assertEqual(c.buscar(luces, AHORA), [])
        self.assertTrue(c.buscar(tras_evento(r.DISPARADOR_TELE_ENCENDIDA, ("tv_control", {"action": "hdmi2"})), AHORA))

    def test_nunca_sugiere_nada_riesgoso(self):
        for prohibida in (("power_control", {"action": "shutdown"}), ("reset_gpu_defaults", {}), ("close_program", {"names": "x"}),
                          ("configure_display", {"action": "disable", "monitor": 2}), ("launch_game", {"name": "x"}),
                          ("windows_setting", {"setting": "wifi", "state": "off"}), ("delete_file", {"path": "x"}),
                          ("search_youtube", {"query": "x"}), ("tv_control", {"action": "volume_up"})):
            self.assertEqual(c.buscar(tras_evento(r.DISPARADOR_PC_PRENDIDA, prohibida), AHORA), [], prohibida)
        registro = crear_registro_herramientas(Mock())
        for herramienta in c._TEXTOS:
            self.assertIn(herramienta, r._ROUTINE_ALLOWED_TOOLS)
            self.assertNotEqual(registro.get(herramienta).risk.name, "HIGH", herramienta)

    def test_a_una_hora(self):
        filas = [accion(dia(d, 9, 2 + d), "lights_control", {"action": "on"}) for d in range(7, 0, -1)]
        [s] = c.buscar(filas, AHORA)
        self.assertEqual((s.trigger, s.hora, s.dias), ("hora", "09:05", "1,2,3,4,5,6,7"))
        self.assertEqual(s.motivo, "Pasó 7 de los últimos 7 días")
        dispersas = [accion(dia(d, 6 + 2 * d), "lights_control", {"action": "on"}) for d in range(7, 0, -1)]
        self.assertEqual(c.buscar(dispersas, AHORA), [])

    def test_a_una_hora_solo_dias_de_semana(self):
        filas = []
        for d in range(14, 0, -1):
            nombre, hora = ("lights_control", 9) if dia(d).isoweekday() <= 5 else ("mute_browser_tab", 15)
            filas.append(accion(dia(d, hora, 10), nombre, {"action": "on"}))
        [s] = c.buscar(filas, AHORA)
        self.assertEqual(s.dias, "1,2,3,4,5")
        self.assertTrue(s.cuando.startswith("De lunes a viernes"))

    def test_una_sola_por_accion(self):
        filas = tras_evento(r.DISPARADOR_TELE_ENCENDIDA, ("lights_control", {"action": "off"}))
        filas += [evento(f.momento + timedelta(seconds=3), r.DISPARADOR_TELE_ENTRADA, "HDMI 2") for f in filas if f.tipo == "evento"]
        self.assertEqual(len(c.buscar(filas, AHORA)), 1)

    def test_rapido_con_60_dias(self):
        filas = [accion(AHORA - timedelta(minutes=12 * n), "tv_control", {"action": ("power_on", "hdmi1", "hdmi2")[n % 3]})
                 for n in range(7000)]
        filas += [evento(f.momento - timedelta(seconds=30), r.DISPARADOR_USB_CONECTADO) for f in filas[::3]]
        inicio = time.perf_counter()
        c.buscar(filas, AHORA)
        self.assertLess(time.perf_counter() - inicio, 3)


class ConBase(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        for parche in (patch.object(core, "DB_PATH", Path(carpeta.name) / "prueba.db"),
                       patch.object(core, "_database_initialized", False)):
            parche.start()
            self.addCleanup(parche.stop)
        core.inicializar_base_datos()
        self.registro = crear_registro_herramientas(Mock())

    def llenar(self, filas):
        with core.conexion_db() as connection:
            for f in filas:
                c._guardar(connection, f.momento, f.tipo, f.nombre, f.argumentos, f.manual)

    def pc_y_tele(self, herramienta=PRENDER_TELE):
        self.llenar(tras_evento(r.DISPARADOR_PC_PRENDIDA, herramienta))
        [s] = c.sugerencias(self.registro, AHORA)
        return s


class GuardarTests(ConBase):
    def hecha(self, herramienta, argumentos, origen="directo", estado=jarvis_actions.EstadoAccion.EXITO):
        jarvis_actions.registrar_accion(jarvis_actions.ResultadoAccion(herramienta, herramienta, origen, estado, 0.1, argumentos))

    def test_se_anota_sin_textos_propios(self):
        self.hecha("tv_control", {"action": "power_on"})
        self.hecha("search_youtube", {"query": "algo privado"})
        self.hecha("configure_display", {"action": "extend", "monitor": 3}, "rutina")
        self.hecha("tv_control", {"action": "power_on"}, estado=jarvis_actions.EstadoAccion.ERROR)
        filas = c.leer_filas()
        self.assertEqual([(f.nombre, dict(f.argumentos), f.manual) for f in filas],
                         [("tv_control", {"action": "power_on"}, True), ("search_youtube", {}, True),
                          ("configure_display", {"action": "extend"}, False)])

    def test_60_dias(self):
        with core.conexion_db() as connection:
            for hace in (70, 59, 0):
                c.anotar_accion(connection, *("tv_control", "directo", {"action": "power_on"}), AHORA - timedelta(days=hace))
        self.assertEqual(len(c.leer_filas()), 2)

    def test_eventos(self):
        c.anotar_evento(r.DISPARADOR_TELE_APP_ABIERTA, "YouTube|com.google.youtube")
        c.anotar_evento(r.DISPARADOR_CAMARA, "frente")
        self.assertEqual([(f.nombre, dict(f.argumentos)) for f in c.leer_filas()], [("tele_app_abierta", {"detalle": "YouTube"})])

    def test_sembrar_una_vez(self):
        with core.conexion_db() as connection:
            for argumentos in ('{"action": "power_on"}', '{"cortado": "…'):
                connection.execute("INSERT INTO acciones (herramienta, etiqueta, origen, estado, argumentos, duracion_ms) "
                                   "VALUES ('tv_control', 'x', 'directo', 'exito', ?, 1)", (argumentos,))
        self.assertEqual((c.sembrar(), c.sembrar()), (2, 0))
        self.assertEqual(len(c.leer_filas()), 2)


class ResponderTests(ConBase):
    def test_crear_queda_automatica_y_no_se_repite(self):
        nombre = c.crear(self.pc_y_tele(), self.registro)
        [rutina] = r.listar_automatizaciones()
        self.assertEqual((rutina.name, rutina.trigger, rutina.permission), (nombre, "pc_prendida", "automatica"))
        self.assertEqual(c.sugerencias(self.registro, AHORA), [])
        self.assertEqual(len(r.rutinas_para_evento("pc_prendida")), 1)

    def test_riesgo_medio_pregunta(self):
        s = self.pc_y_tele(("open_app", {"name": "Spotify"}))
        self.assertIn("¿Te lo propongo cada vez?", s.texto)
        c.crear(s, self.registro)
        self.assertEqual(r.listar_automatizaciones()[0].permission, "preguntar")

    def test_ahora_no_vuelve_al_mes(self):
        c.responder(self.pc_y_tele(), "ahora_no", AHORA)
        self.assertEqual(c.sugerencias(self.registro, AHORA + timedelta(days=1)), [])
        with patch.object(c, "DIAS_VIGENTE", 90):
            self.assertEqual(c.sugerencias(self.registro, AHORA + timedelta(days=29)), [])
            self.assertEqual(len(c.sugerencias(self.registro, AHORA + timedelta(days=31))), 1)

    def test_nunca(self):
        c.responder(self.pc_y_tele(), "nunca", AHORA)
        with patch.object(c, "DIAS_VIGENTE", 900):
            self.assertEqual(c.sugerencias(self.registro, AHORA + timedelta(days=400)), [])

    def test_una_rutina_pausada_tambien_cuenta(self):
        s = self.pc_y_tele()
        c.crear(s, self.registro)
        r.cambiar_estado_rutina(r.listar_automatizaciones()[0].identifier, False)
        self.assertEqual(c.sugerencias(self.registro, AHORA), [])

    def test_por_voz(self):
        self.pc_y_tele()
        app = SimpleNamespace(tool_registry=self.registro, events=queue.Queue())
        with patch.object(c, "sugerencias", side_effect=lambda reg, f=c.sugerencias: f(reg, AHORA)):
            self.assertIn("prender la tele", RutinasMixin._tool_suggested_routines(app))
            self.assertIn("creé la rutina «Prender la tele»", RutinasMixin._tool_answer_suggested_routine(app, "create"))
            self.assertEqual(app.events.get_nowait(), ("rutinas_cambiaron",))
            self.assertIn("ninguna costumbre", RutinasMixin._tool_suggested_routines(app))
            with self.assertRaises(ValueError):
                RutinasMixin._tool_answer_suggested_routine(app, "never")


class DisparadoresTests(ConBase):
    VOLUMEN = json.dumps([{"tool": "set_system_volume", "arguments": {"percentage": 30}}])

    def app(self, **extra):
        app = SimpleNamespace(_closing=False, busy=False, _pending_routines=queue.Queue(), events=queue.Queue(), _set_status=Mock(),
                              _ESTADOS_EVENTO=RutinasMixin._ESTADOS_EVENTO, ORIGEN_TRAS_ACCION=RutinasMixin.ORIGEN_TRAS_ACCION,
                              PREFERENCIA_SESION=RutinasMixin.PREFERENCIA_SESION, tool_registry=self.registro, **extra)
        app._handle_device_event = lambda *a, **k: RutinasMixin._handle_device_event(app, *a, **k)
        return app

    def resultado(self, accion_, origen="directo", estado=jarvis_actions.EstadoAccion.EXITO):
        return jarvis_actions.ResultadoAccion("configure_display", "x", origen, estado, 1, {"action": accion_, "monitor": 3})

    def test_despues_de_una_accion(self):
        r.crear_rutina("Volumen", "", "", self.VOLUMEN, self.registro, trigger="after_action", automatic=True,
                       phrases=["Extender un monitor"])
        app = self.app()
        RutinasMixin._after_action(app, self.resultado("disable"))
        RutinasMixin._after_action(app, self.resultado("extend", estado=jarvis_actions.EstadoAccion.ERROR))
        RutinasMixin._after_action(app, self.resultado("extend", RutinasMixin.ORIGEN_TRAS_ACCION))  # sin círculos
        self.assertTrue(app._pending_routines.empty())
        RutinasMixin._after_action(app, self.resultado("extend"))
        RutinasMixin._after_action(app, self.resultado("extend", "rutina"))
        self.assertEqual(app._pending_routines.qsize(), 1)

    def test_la_rutina_corre_con_su_propio_origen(self):
        r.crear_rutina("Volumen", "", "", self.VOLUMEN, self.registro, trigger="after_action", automatic=True,
                       phrases=["extender un monitor"])
        [rutina] = r.rutinas_para_evento("tras_accion", "configure_display:extend")
        registro = Mock(wraps=self.registro)
        registro.execute = Mock(return_value="ok")
        app = self.app()
        app.tool_registry = registro
        app._start_display_batch = lambda: None
        app._confirm_display_batch = lambda *_a: None
        app._finish_display_batch = Mock()
        RutinasMixin._routine_worker(app, rutina)
        self.assertEqual(registro.execute.call_args.kwargs["origin"], RutinasMixin.ORIGEN_TRAS_ACCION)

    def test_accion_desconocida(self):
        with self.assertRaisesRegex(ValueError, "extender un monitor"):
            r.crear_rutina("Mal", "", "", self.VOLUMEN, self.registro, trigger="after_action", phrases=["volar"])
        self.assertEqual(r.describir_disparador("tras_accion", "", (), ("extender un monitor",)), "después de extender un monitor")

    def test_prender_la_pc_una_vez_por_sesion(self):
        r.crear_rutina("Inicio", "", "", self.VOLUMEN, self.registro, trigger="pc_started", automatic=True)
        app = self.app()
        with patch.object(jarvis_app_rutinas.psutil, "users", return_value=[SimpleNamespace(started=time.time() - 5000)]):
            RutinasMixin._check_pc_started(app)  # Jarvis reiniciado con la PC prendida hace rato
        self.assertTrue(app._pending_routines.empty())
        with patch.object(jarvis_app_rutinas.psutil, "users", return_value=[SimpleNamespace(started=time.time() - 60)]):
            RutinasMixin._check_pc_started(app)
            RutinasMixin._check_pc_started(app)
        self.assertEqual(app._pending_routines.qsize(), 1)

    def test_por_frase(self):
        self.assertEqual(r.detectar_disparador("cuando prenda la compu, poné el volumen al 30")[0], "pc_prendida")
        self.assertEqual(r.detectar_disparador("cuando inicie Spotify, poné el volumen al 30")[0], "programa_abierto")


class AvisoTests(ConBase):
    def avisar(self, hora=12, inactivo=5, dias=0):
        app = SimpleNamespace(tool_registry=self.registro, events=queue.Queue())
        ahora = AHORA.replace(hour=hora) + timedelta(days=dias)
        with patch.object(jarvis_app_rutinas, "dt", SimpleNamespace(datetime=SimpleNamespace(now=lambda: ahora))), \
                patch.object(jarvis_buenos_dias, "segundos_inactivo", return_value=inactivo), \
                patch.object(c, "sugerencias", return_value=self.dos):
            RutinasMixin._suggestions_worker(app)
        return app.events.qsize()

    def test_uno_por_dia_y_cada_una_una_vez(self):
        self.dos = [c.Sugerencia("hora", (), "tv_control", {"action": a}, "x", "y", 5, 5, 5) for a in ("power_on", "hdmi2")]
        self.assertEqual([self.avisar(hora=3), self.avisar(inactivo=900)], [0, 0])
        self.assertEqual([self.avisar(), self.avisar(hora=15), self.avisar(dias=1), self.avisar(dias=2)], [1, 0, 1, 0])

    def test_jugando_u_ocupado_no_busca(self):
        for busy, jugando in ((True, False), (False, True)):
            app = SimpleNamespace(_closing=False, busy=busy, root=Mock(), INTERVALO_SUGERENCIAS_MS=1, _check_suggestions=None,
                                  games_watcher=SimpleNamespace(jugando=jugando))
            with patch.object(jarvis_app_rutinas.threading, "Thread") as hilo:
                RutinasMixin._check_suggestions(app)
            hilo.assert_not_called()
            app.root.after.assert_called_once()


class FrasesTests(unittest.TestCase):
    def test_frases(self):
        for frase in ("¿Qué rutinas me sugerís?", "que rutinas me recomendas", "rutinas sugeridas", "sugerime una rutina",
                      "¿tenés alguna rutina para sugerirme?", "mostrame las rutinas sugeridas", "¿qué sugerencias de rutinas hay?"):
            self.assertEqual(c.detectar(frase), ("suggested_routines", {}), frase)
        for frase, esperado in (("creá la rutina sugerida", {"answer": "create"}),
                                ("Jarvis, creá la rutina sugerida 2", {"answer": "create", "number": 2}),
                                ("creá la segunda rutina sugerida", {"answer": "create", "number": 2}),
                                ("aceptá la sugerencia", {"answer": "create"}),
                                ("ahora no a la sugerencia", {"answer": "later"}),
                                ("no me la sugieras más", {"answer": "never"}),
                                ("descartá la rutina sugerida", {"answer": "never"})):
            self.assertEqual(c.detectar(frase), ("answer_suggested_routine", esperado), frase)
        for frase in ("ahora no", "qué rutinas tengo", "creá una rutina", "sugerime una película", "después"):
            self.assertIsNone(c.detectar(frase), frase)


if __name__ == "__main__":
    unittest.main()
