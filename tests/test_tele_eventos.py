"""Rutinas con disparadores de la tele: qué cambió (VigiaTV), qué entrada HDMI dice ADB y qué rutinas
corresponden. Sin red ni tele: estados y salidas de ``dumpsys`` armados a mano."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import jarvis_adb
import jarvis_routines as rutinas
from jarvis_tv_eventos import PAQUETE_ENTRADA, PAQUETE_PROTECTOR, VigiaTV

YOUTUBE = "com.google.android.youtube.tv"
TWITCH = "tv.twitch.android.app"
INICIO = "com.google.android.apps.tv.launcherx"

DUMPSYS = """TvInputManagerService:
  sessionStateMap: ITvInputSession -> SessionState
    android.os.Binder@aaa: com.android.server.tv.TvInputManagerService$SessionState@111
      inputId: com.tcl.tvinput/.TvPassThroughService/HW16
      sessionId: 0000
  mainSessionToken: android.os.Binder@aaa
TvInputHardwareManager Info:
  mConnections: deviceId -> Connection
    15: Connection{ mHardwareInfo: TvInputHardwareInfo {id=15, type=9, audio_type=-1, audio_addr=, hdmi_port=1, cable_connection_status=0}, mInfo: null}
    16: Connection{ mHardwareInfo: TvInputHardwareInfo {id=16, type=9, audio_type=-1, audio_addr=, hdmi_port=2, cable_connection_status=0}, mInfo: null}
"""


def nombrar(paquete):
    return {YOUTUBE: "YouTube", TWITCH: "Twitch"}.get(paquete, paquete)


class EntradaAdbTests(unittest.TestCase):
    def test_lee_la_entrada_de_la_sesion_principal(self):
        self.assertEqual(jarvis_adb.interpretar_entrada(DUMPSYS), 2)

    def test_sin_sesion_o_sin_hdmi(self):
        self.assertIsNone(jarvis_adb.interpretar_entrada(""))
        self.assertIsNone(jarvis_adb.interpretar_entrada(DUMPSYS.replace("mainSessionToken: android.os.Binder@aaa",
                                                                         "mainSessionToken: null")))
        self.assertIsNone(jarvis_adb.interpretar_entrada(DUMPSYS.replace("HW16", "HW99")))


class VigiaTests(unittest.TestCase):
    def setUp(self):
        self.vigia = VigiaTV(nombrar)

    def test_la_primera_vez_no_dispara(self):
        self.assertEqual(self.vigia.observar(True, YOUTUBE), [])

    def test_sin_conexion_no_cambia_nada(self):
        self.vigia.observar(True, YOUTUBE)
        self.assertEqual(self.vigia.observar(None, ""), [])
        self.assertEqual(self.vigia.observar(True, YOUTUBE), [])

    def test_prender_y_apagar(self):
        self.vigia.observar(False, "")
        self.assertEqual(self.vigia.observar(True, INICIO), [(rutinas.DISPARADOR_TELE_ENCENDIDA, "")])
        self.assertEqual(self.vigia.observar(True, YOUTUBE),
                         [(rutinas.DISPARADOR_TELE_APP_ABIERTA, f"YouTube|{YOUTUBE}")])
        self.assertEqual(self.vigia.observar(False, YOUTUBE),
                         [(rutinas.DISPARADOR_TELE_APP_CERRADA, f"YouTube|{YOUTUBE}"),
                          (rutinas.DISPARADOR_TELE_APAGADA, "")])
        # Al prenderla vuelve a la misma app: cuenta como abrirla.
        self.assertEqual(self.vigia.observar(True, YOUTUBE),
                         [(rutinas.DISPARADOR_TELE_ENCENDIDA, ""),
                          (rutinas.DISPARADOR_TELE_APP_ABIERTA, f"YouTube|{YOUTUBE}")])

    def test_cambiar_de_app_y_protector(self):
        self.vigia.observar(True, YOUTUBE)
        self.assertEqual(self.vigia.observar(True, TWITCH),
                         [(rutinas.DISPARADOR_TELE_APP_CERRADA, f"YouTube|{YOUTUBE}"),
                          (rutinas.DISPARADOR_TELE_APP_ABIERTA, f"Twitch|{TWITCH}")])
        self.assertEqual(self.vigia.observar(True, TWITCH), [])  # cambió el volumen, no la app
        self.vigia.observar(True, INICIO)
        self.assertEqual(self.vigia.observar(True, PAQUETE_PROTECTOR), [(rutinas.DISPARADOR_TELE_PROTECTOR, "")])

    def test_entrada_hdmi(self):
        self.vigia.observar(True, INICIO)
        self.assertEqual(self.vigia.observar(True, PAQUETE_ENTRADA), [])
        self.assertTrue(self.vigia.pedir_entrada)
        self.assertEqual(self.vigia.entrada_vista("hdmi2", recien=True), [(rutinas.DISPARADOR_TELE_ENTRADA, "hdmi2")])
        # El repaso de cada minuto solo dispara si cambió de entrada.
        self.assertEqual(self.vigia.entrada_vista("hdmi2"), [])
        self.assertEqual(self.vigia.entrada_vista(None), [])
        self.assertEqual(self.vigia.entrada_vista("hdmi1"), [(rutinas.DISPARADOR_TELE_ENTRADA, "hdmi1")])
        self.vigia.observar(True, INICIO)
        self.assertFalse(self.vigia.en_entrada())
        self.assertEqual(self.vigia.entrada_vista("hdmi1"), [])

    def test_ya_estaba_en_hdmi_al_conectarse(self):
        # 2026-12-10: con la tele ya en HDMI 2 al iniciar Jarvis, el primer repaso disparaba la rutina.
        # 2026-12-22: sin avisar nada, el monitor 3 quedaba sin extender. Va marcado: solo sirve para los monitores.
        self.assertEqual(self.vigia.observar(True, PAQUETE_ENTRADA), [])
        self.assertTrue(self.vigia.en_entrada())
        self.assertEqual(self.vigia.entrada_vista("hdmi2"), [(rutinas.DISPARADOR_TELE_ENTRADA, "hdmi2|inicial")])
        self.assertEqual(self.vigia.entrada_vista("hdmi2"), [])
        self.assertEqual(self.vigia.entrada_vista("hdmi1"), [(rutinas.DISPARADOR_TELE_ENTRADA, "hdmi1")])

    def test_entrada_sin_adb(self):
        self.vigia.observar(True, INICIO)
        self.vigia.observar(True, PAQUETE_ENTRADA)
        self.assertEqual(self.vigia.entrada_vista(None, recien=True), [(rutinas.DISPARADOR_TELE_ENTRADA, "")])


class HiloInmediato:
    def __init__(self, target, **_):
        self.target = target

    def start(self):
        self.target()


class PreguntarEntradaTests(unittest.TestCase):
    """Al pasar a una entrada la tele tarda en tener la sesión: se reintenta cada segundo (2026-12-10)."""

    def preguntar(self, respuestas, recien=True, hay=True):
        import queue

        import jarvis_app_tv

        class Host(jarvis_app_tv.TvMixin):
            pass

        host = Host()
        host.events = queue.Queue()
        host.tv = Mock()
        host.tv.entrada.side_effect = respuestas
        with patch.object(jarvis_app_tv.threading, "Thread", HiloInmediato), \
                patch.object(jarvis_app_tv.time, "sleep") as dormir, \
                patch.object(jarvis_app_tv.jarvis_routines, "hay_rutinas_activas", return_value=hay):
            host._tv_preguntar_entrada(recien=recien)
        eventos = []
        while not host.events.empty():
            eventos.append(host.events.get_nowait())
        return eventos, host.tv.entrada.call_count, dormir.call_count

    def test_reintenta_hasta_saber_cual(self):
        self.assertEqual(self.preguntar([None, None, "hdmi2"]), ([("tv_entrada", "hdmi2", True)], 3, 2))

    def test_si_nunca_sabe_avisa_sin_numero(self):
        eventos, llamadas, _ = self.preguntar([None] * 20)
        self.assertEqual((eventos, llamadas), ([("tv_entrada", None, True)], 8))

    def test_el_repaso_pregunta_una_vez(self):
        self.assertEqual(self.preguntar([None], recien=False), ([("tv_entrada", None, False)], 1, 0))

    def test_sin_rutinas_no_pregunta(self):
        self.assertEqual(self.preguntar(["hdmi2"], hay=False), ([], 0, 0))


class UsoComoMonitorTests(unittest.TestCase):
    """2026-12-20 (pedido del usuario): la tele solo cuenta como monitor en HDMI 2; en cualquier otra cosa (apagada, una
    app, el inicio, otra entrada) tiene que saltar el cartel para desactivar esa pantalla."""

    def setUp(self):
        import jarvis_app_tv

        prueba = self

        class Reloj:
            """``root.after`` a mano: ``pasar`` corre lo que ya venció."""

            def __init__(self):
                self.ahora, self.tareas, self.numero = 0, {}, 0

            def after(self, ms, funcion):
                self.numero += 1
                self.tareas[self.numero] = (self.ahora + ms, funcion)
                return self.numero

            def after_cancel(self, numero):
                self.tareas.pop(numero, None)

            def pasar(self, ms):
                self.ahora += ms
                for numero, (cuando, funcion) in sorted(self.tareas.items()):
                    if cuando <= self.ahora and self.tareas.pop(numero, None):
                        funcion()

        class Host(jarvis_app_tv.TvMixin):
            def _tv_preguntar_entrada(self, recien):
                pass  # ADB: lo contesta ``entrada`` a mano

            def _tv_repasar_entrada(self):
                pass

            def _handle_device_event(self, disparador, detalle=""):
                if disparador == rutinas.DISPARADOR_TELE_SIN_ENTRADA and rutinas.dejo_la_entrada(detalle, "HDMI 2"):
                    prueba.carteles += 1

        self.carteles = 0
        self.host = Host()
        self.host.root = self.reloj = Reloj()
        self.host.tv = Mock()
        self.host.tv.nombre_app = lambda paquete: paquete

    def tele(self, encendida, app="", conectada=True):
        self.host.tv.estado = Mock(encendida=encendida, app=app, conectada=conectada, vinculada=True)
        self.host._tv_eventos()

    def en_hdmi(self, entrada):
        self.tele(True, PAQUETE_ENTRADA)
        self.host._on_tv_entrada(entrada, True)
        self.reloj.pasar(11_000)

    def test_ya_en_hdmi_solo_acomoda_monitores(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        import jarvis_app_rutinas

        pedidos = []
        self.host._handle_device_event = lambda *a, **k: pedidos.append((a, k))
        self.tele(True, PAQUETE_ENTRADA)  # la primera vez que Jarvis la ve ya está en HDMI 2
        self.host._on_tv_entrada("hdmi2", False)
        self.assertEqual(pedidos, [((rutinas.DISPARADOR_TELE_ENTRADA, "hdmi2"), {"solo_monitores": True})])
        paso = lambda *herramientas: SimpleNamespace(steps=[SimpleNamespace(tool=h) for h in herramientas])
        monitor, otra, mezcla = paso("configure_display"), paso("lights_control"), paso("configure_display", "lights_control")
        app = Mock(busy=True)
        with patch.object(rutinas, "rutinas_para_evento", return_value=[monitor, otra, mezcla]):
            jarvis_app_rutinas.RutinasMixin._handle_device_event(app, "tele_entrada", "hdmi2", solo_monitores=True)
        self.assertEqual([c.args[0] for c in app._pending_routines.put.call_args_list], [monitor])

    def test_salta_al_dejar_hdmi_2_por_lo_que_sea(self):
        for nombre, cambiar in (("apagarla", lambda: self.tele(False)), ("una app", lambda: self.tele(True, YOUTUBE)),
                                ("el inicio", lambda: self.tele(True, "com.google.android.apps.tv.launcherx")),
                                ("otra entrada", lambda: self.host._on_tv_entrada("hdmi1", False))):
            with self.subTest(nombre):
                self.setUp()
                self.en_hdmi("hdmi2")
                self.assertEqual(self.carteles, 0)
                cambiar()
                self.reloj.pasar(5_000)
                self.assertEqual(self.carteles, 0)  # todavía puede estar cambiando
                self.reloj.pasar(6_000)
                self.assertEqual(self.carteles, 1)

    def test_si_vuelve_enseguida_no_salta(self):
        self.en_hdmi("hdmi2")
        self.tele(True, YOUTUBE)
        self.reloj.pasar(4_000)
        self.en_hdmi("hdmi2")
        self.reloj.pasar(60_000)
        self.assertEqual(self.carteles, 0)

    def test_una_vez_sola_aunque_siga_cambiando_de_app(self):
        self.en_hdmi("hdmi2")
        self.tele(True, YOUTUBE)
        for app in (TWITCH, YOUTUBE, TWITCH):  # los avisos seguidos tampoco demoran el cartel
            self.reloj.pasar(4_000)
            self.tele(True, app)
        self.reloj.pasar(60_000)
        self.assertEqual(self.carteles, 1)

    def test_al_abrir_jarvis_con_la_tele_en_otra_cosa(self):
        for encendida, app in ((False, ""), (True, YOUTUBE)):
            with self.subTest(encendida=encendida):
                self.setUp()
                self.tele(encendida, app)
                self.reloj.pasar(11_000)
                self.assertEqual(self.carteles, 1)
        self.setUp()
        self.en_hdmi("hdmi2")  # ya estaba en HDMI 2: se está usando
        self.reloj.pasar(60_000)
        self.assertEqual(self.carteles, 0)

    def test_al_prenderla_se_mira_de_nuevo(self):
        self.tele(False)
        self.reloj.pasar(11_000)
        self.tele(True, "com.google.android.apps.tv.launcherx")
        self.reloj.pasar(11_000)
        self.assertEqual(self.carteles, 2)

    def test_apagada_del_todo_al_abrir_jarvis(self):
        self.tele(None, conectada=False)
        self.reloj.pasar(60_000)
        self.assertEqual(self.carteles, 0)  # sin conexión no se sabe
        self.host._tv_sin_conexion()
        self.assertEqual(self.carteles, 1)
        self.host._tv_sin_conexion()
        self.assertEqual(self.carteles, 1)

    def test_un_corte_de_wifi_no_salta(self):
        self.en_hdmi("hdmi2")
        self.tele(None, conectada=False)
        self.host._tv_sin_conexion()
        self.reloj.pasar(600_000)
        self.assertEqual(self.carteles, 0)


class CoincidenciaTests(unittest.TestCase):
    def test_app(self):
        self.assertTrue(rutinas.app_tele_coincide(f"YouTube|{YOUTUBE}", "youtube"))
        self.assertTrue(rutinas.app_tele_coincide(f"YouTube|{YOUTUBE}", "You Tube"))
        self.assertTrue(rutinas.app_tele_coincide("Disney+|com.disney.disneyplus", "Disney Plus"))
        self.assertTrue(rutinas.app_tele_coincide(f"Twitch|{TWITCH}", TWITCH))
        self.assertFalse(rutinas.app_tele_coincide(f"Twitch|{TWITCH}", "YouTube"))
        self.assertFalse(rutinas.app_tele_coincide("YouTube Music|com.google.android.youtube.tvmusic", "Max"))

    def test_entrada(self):
        for texto in ("HDMI 2", "hdmi2", "2", "entrada hdmi 2"):
            self.assertEqual(rutinas.numero_entrada(texto), 2, texto)
        self.assertIsNone(rutinas.numero_entrada("hdmi 7"))
        self.assertIsNone(rutinas.numero_entrada("YouTube"))


class RutinasTeleTests(unittest.TestCase):
    def setUp(self):
        import jarvis_core as core
        from jarvis_tools import crear_registro_herramientas

        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        for parche in (patch.object(core, "DB_PATH", Path(carpeta.name) / "jarvis_memory.db"),
                       patch.object(core, "_database_initialized", False)):
            parche.start()
            self.addCleanup(parche.stop)
        core.inicializar_base_datos()
        self.registro = crear_registro_herramientas(Mock())
        self.pasos = json.dumps([{"tool": "set_system_volume", "arguments": {"percentage": 5}}])

    def crear(self, nombre, disparador, frases=()):
        return rutinas.crear_rutina(nombre, "", "", self.pasos, self.registro, trigger=disparador,
                                    phrases=list(frases))

    def ids(self, disparador, valor=""):
        return [r.identifier for r in rutinas.rutinas_para_evento(disparador, valor)]

    def test_por_app(self):
        youtube = self.crear("Con YouTube", "tv_app_opened", ["YouTube"])
        cualquiera = self.crear("Cualquier app", "tv_app_opened")
        self.assertEqual(self.ids(rutinas.DISPARADOR_TELE_APP_ABIERTA, f"YouTube|{YOUTUBE}"), [youtube, cualquiera])
        self.assertEqual(self.ids(rutinas.DISPARADOR_TELE_APP_ABIERTA, f"Twitch|{TWITCH}"), [cualquiera])
        self.assertEqual(self.ids(rutinas.DISPARADOR_TELE_APP_CERRADA, f"YouTube|{YOUTUBE}"), [])

    def test_por_entrada(self):
        hdmi2 = self.crear("PC en la tele", "tv_input", ["2"])  # «2» se guarda como «HDMI 2»
        cualquiera = self.crear("Cualquier HDMI", "tv_input")
        self.assertEqual(self.ids(rutinas.DISPARADOR_TELE_ENTRADA, "hdmi2"), [hdmi2, cualquiera])
        self.assertEqual(self.ids(rutinas.DISPARADOR_TELE_ENTRADA, "hdmi1"), [cualquiera])
        self.assertEqual(self.ids(rutinas.DISPARADOR_TELE_ENTRADA, ""), [cualquiera])  # sin ADB
        with self.assertRaises(ValueError):
            self.crear("Mal", "tv_input", ["HDMI 9"])
        self.assertTrue(rutinas.hay_rutinas_activas(rutinas.DISPARADOR_TELE_ENTRADA))
        self.assertFalse(rutinas.hay_rutinas_activas(rutinas.DISPARADOR_TELE_PROTECTOR))

    def test_al_dejar_la_entrada(self):
        hdmi2 = self.crear("Sin monitor", "tv_left_input", ["HDMI 2"])
        cualquiera = self.crear("Sin HDMI", "tv_left_input")
        ids = lambda cambio: self.ids(rutinas.DISPARADOR_TELE_SIN_ENTRADA, cambio)
        self.assertEqual(ids("|hdmi2"), [hdmi2, cualquiera])
        self.assertEqual(ids("hdmi1|hdmi2"), [hdmi2])
        self.assertEqual(ids("|?"), [hdmi2, cualquiera])
        self.assertEqual(ids("hdmi2|?"), [])
        self.assertEqual(ids("|hdmi1"), [cualquiera])
        self.assertEqual(ids("hdmi2|hdmi1"), [])
        self.assertEqual(rutinas.describir_disparador(rutinas.DISPARADOR_TELE_SIN_ENTRADA, "", (), ("HDMI 2",)),
                         "cuando la tele deja HDMI 2 (apagada, una app u otra entrada)")

    def test_prender_apagar_y_textos(self):
        prender = self.crear("Al prender", "tv_on")
        self.assertEqual(self.ids(rutinas.DISPARADOR_TELE_ENCENDIDA), [prender])
        self.assertEqual(self.ids(rutinas.DISPARADOR_TELE_APAGADA), [])
        self.assertEqual(rutinas.describir_disparador(rutinas.DISPARADOR_TELE_ENTRADA, "", (), ("HDMI 2",)),
                         "al cambiar la tele a HDMI 2")
        self.assertEqual(rutinas.describir_disparador(rutinas.DISPARADOR_TELE_APP_CERRADA, "", (), ("Twitch",)),
                         "al salir de Twitch en la tele")
        self.assertEqual(rutinas.describir_disparador(rutinas.DISPARADOR_TELE_PROTECTOR, "", ()),
                         "al activarse el protector de pantalla de la tele")


if __name__ == "__main__":
    unittest.main()
