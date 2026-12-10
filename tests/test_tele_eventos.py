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

    def test_al_abrir_jarvis_en_hdmi_no_dispara(self):
        # 2026-12-10: con la tele ya en HDMI 2 al iniciar Jarvis, el primer repaso disparaba la rutina.
        self.assertEqual(self.vigia.observar(True, PAQUETE_ENTRADA), [])
        self.assertTrue(self.vigia.en_entrada())
        self.assertEqual(self.vigia.entrada_vista("hdmi2"), [])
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
