"""SENTINEL (2026-12-03): cámaras de seguridad en Jarvis. Sin red, sin cámaras y sin el Administrador de
credenciales real (las claves se inyectan)."""

import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import jarvis_cam_ptz
import jarvis_camaras
import jarvis_ui_camaras

CAMARAS = [
    {"label": "GEOTEK 77 - Lente 1", "ip": "10.0.0.77", "user": "admin", "url": "rtsp://10.0.0.77:554/cam/realmonitor?channel=1&subtype=0"},
    {"label": "GEOTEK 91 - Lente 1", "ip": "10.0.0.91", "user": "admin", "url": "rtsp://10.0.0.91:554/cam/realmonitor?channel=1&subtype=1"},
]


class ConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self.carpeta = Path(tempfile.mkdtemp())
        self.ruta = self.carpeta / "camaras.json"

    def test_passwords_only_in_memory_never_on_disk(self) -> None:
        jarvis_camaras.guardar([dict(c, **{"pass": "secreta"}) for c in CAMARAS], self.ruta)
        self.assertNotIn("secreta", self.ruta.read_text(encoding="utf-8"))
        camaras = jarvis_camaras.cargar(self.ruta, claves=lambda u, ip: "clave&1")
        self.assertEqual([c["nombre"] for c in camaras], ["GEOTEK 77", "GEOTEK 91"])
        self.assertEqual(camaras[0]["pass"], "clave&1")
        self.assertIn("admin:clave%261@10.0.0.77", camaras[0]["url"])
        self.assertNotIn("clave", self.ruta.read_text(encoding="utf-8"))

    def test_first_use_imports_from_the_desktop_app_without_passwords(self) -> None:
        origen = self.carpeta / "config_cameras.json"
        origen.write_text(json.dumps({"cameras": [dict(CAMARAS[0], url="rtsp://admin:x@10.0.0.77:554/a")]}),
                          encoding="utf-8")
        with mock.patch.object(jarvis_camaras, "ORIGENES", (origen,)):
            camaras = jarvis_camaras.cargar(self.ruta, claves=lambda u, ip: None)
        self.assertEqual(len(camaras), 1)
        guardado = json.loads(self.ruta.read_text(encoding="utf-8"))
        self.assertEqual(guardado["camaras"][0]["url"], "rtsp://10.0.0.77:554/a")

    def test_broken_file_gives_no_cameras(self) -> None:
        self.ruta.write_text("{roto", encoding="utf-8")
        self.assertEqual(jarvis_camaras.cargar(self.ruta, claves=lambda u, ip: None), [])


class BuscarTests(unittest.TestCase):
    def setUp(self) -> None:
        self.camaras = [dict(c, nombre=jarvis_camaras.nombre_corto(c["label"])) for c in CAMARAS]

    def test_by_number_name_or_order(self) -> None:
        buscar = jarvis_camaras.buscar
        self.assertEqual([c["nombre"] for c in buscar(self.camaras, "91")], ["GEOTEK 91"])
        self.assertEqual([c["nombre"] for c in buscar(self.camaras, "geotek 77")], ["GEOTEK 77"])
        self.assertEqual([c["nombre"] for c in buscar(self.camaras, "la segunda")], ["GEOTEK 91"])
        self.assertEqual([c["nombre"] for c in buscar(self.camaras, "frente")], ["GEOTEK 77"])
        self.assertEqual([c["nombre"] for c in buscar(self.camaras, "salón")], ["GEOTEK 91"])
        self.assertEqual(len(buscar(self.camaras, None)), 2)
        self.assertEqual(buscar(self.camaras, "patio"), [])

    def test_file_names_are_safe(self) -> None:
        import datetime as dt

        nombre = jarvis_camaras.nombre_archivo({"nombre": 'Cam: "A"/B'}, dt.datetime(2026, 12, 3, 9, 5, 7), "jpg")
        self.assertEqual(nombre, "Cam AB 2026-12-03 09.05.07.jpg")


class OrdenesTests(unittest.TestCase):
    def test_voice_orders(self) -> None:
        d = jarvis_camaras.detectar
        self.assertEqual(d("Mostrame las cámaras"), ("show_cameras", {}))
        self.assertEqual(d("mostrame las cámaras de seguridad"), ("show_cameras", {}))
        self.assertEqual(d("Jarvis, mostrame la cámara 91"), ("show_cameras", {"camera": "91"}))
        self.assertEqual(d("Muéstrame la cámara del frente"), ("show_cameras", {"camera": "frente"}))
        self.assertEqual(d("muestrame la camara del salon"), ("show_cameras", {"camera": "salon"}))
        self.assertEqual(d("prendé la luz de la cámara 77"), ("camera_light", {"on": True, "camera": "77"}))
        self.assertEqual(d("apagá la luz de las cámaras"), ("camera_light", {"on": False}))
        self.assertEqual(d("sacale una foto a la cámara 91"), ("camera_snapshot", {"camera": "91"}))
        self.assertEqual(d("activá la sirena de la cámara 77"), ("camera_siren", {"camera": "77"}))
        # Whisper cortó «cámara» en «cama» (2026-12-04); sin decir cuál, es una cama.
        self.assertEqual(d("Mostrame la cama del frente"), ("show_cameras", {"camera": "frente"}))
        self.assertIsNone(d("mostrame la cama"))
        self.assertIsNone(d("mostrame el clima"))
        self.assertIsNone(d("prendé la luz del living"))

    def test_detections(self) -> None:
        # 2026-12-07: fue a la IA (10 s de LLM para llamar a camera_events).
        d = jarvis_camaras.detectar
        self.assertEqual(d("Mostrame las detecciones de la cámara del frente"),
                         ("camera_events", {"period": "today", "camera": "frente"}))
        self.assertEqual(d("muéstrame los eventos de ayer de la cámara 91"),
                         ("camera_events", {"period": "yesterday", "camera": "91"}))
        self.assertEqual(d("decime las detecciones de las cámaras"), ("camera_events", {"period": "today"}))
        self.assertIsNone(d("mostrame los eventos del calendario"))


class PtzTests(unittest.TestCase):
    def test_profile_with_ptz_is_preferred(self) -> None:
        xml = ('<trt:Profiles token="a"><tt:Name>x</tt:Name></trt:Profiles>'
               '<trt:Profiles fixed="true" token="b"><tt:PTZConfiguration/></trt:Profiles>')
        self.assertEqual(jarvis_cam_ptz.perfil_ptz(xml), "b")

    def test_digest_header_is_deterministic_with_given_nonce(self) -> None:
        cabecera = jarvis_cam_ptz.cabecera_seguridad("u<", "p", "digest", nonce=b"\0" * 16,
                                                     creado="2026-12-03T00:00:00Z")
        self.assertIn("<wsse:Username>u&lt;</wsse:Username>", cabecera)
        self.assertIn("PasswordDigest", cabecera)
        self.assertNotIn(">p<", cabecera)

    def test_move_is_refreshed_and_stop_sent_on_release(self) -> None:
        enviados = []
        listo = threading.Event()

        def pedir(url, accion, cabecera, cuerpo):
            enviados.append(accion.rsplit("/", 1)[1])
            if enviados.count("ContinuousMove") >= 2:
                listo.set()
            return "<ok/>"

        sesion = jarvis_cam_ptz.SesionPtz("http://cam/ptz", "perfil", "u", "p", "text")
        controlador = jarvis_cam_ptz.ControladorPtz({"label": "x"}, conectar_fn=lambda c: sesion, pedir_fn=pedir)
        with mock.patch.object(jarvis_cam_ptz, "REFRESCO_MOVIMIENTO", 0.01):
            controlador.mover("izquierda")
            self.assertTrue(listo.wait(2))
            controlador.parar()
            controlador._hilo.join(2)
        self.assertEqual(enviados[-1], "Stop")
        self.assertGreaterEqual(enviados.count("ContinuousMove"), 2)

    def test_failed_connection_reports_and_stops(self) -> None:
        estados = []

        def conectar(_c):
            raise ConnectionError("sin ONVIF")

        controlador = jarvis_cam_ptz.ControladorPtz({"label": "x"}, estados.append, conectar_fn=conectar)
        controlador.mover("arriba")
        controlador._hilo.join(2)
        self.assertTrue(any("sin ONVIF" in e for e in estados))


class CentralTests(unittest.TestCase):
    def test_only_one_camera_talks_and_listening_stops(self) -> None:
        camaras = [dict(c, nombre=c["label"], **{"pass": "p"}) for c in CAMARAS]
        central = jarvis_camaras.Central(camaras)
        sesion = mock.Mock()
        with mock.patch("jarvis_cam_dvrip.list_input_devices",
                        return_value=[{"index": 1, "name": "Mic", "sample_rate": 48000, "preferred": True}]), \
                mock.patch("jarvis_cam_dvrip.CameraTalkSession", return_value=sesion):
            central.estado(camaras[1]).escuchando = True
            central._audios[camaras[1]["ip"]] = mock.Mock()
            central.hablar(camaras[0])
            self.assertEqual(central.transmitiendo(), camaras[0]["ip"])
            self.assertFalse(central.estado(camaras[1]).escuchando)
            self.assertIn("Ya hay", central.hablar(camaras[1]))
            self.assertIn("Ya hay", central.sirena(camaras[1]))
            central._estado_voz(camaras[0], "Transmisión de voz detenida.")
        self.assertIsNone(central.transmitiendo())


class VistaTests(unittest.TestCase):
    def test_columns_and_badges(self) -> None:
        self.assertEqual(jarvis_ui_camaras.columnas_para(1600, 2), 2)
        self.assertEqual(jarvis_ui_camaras.columnas_para(1600, 2, 3.0), 1)
        self.assertEqual(jarvis_ui_camaras.columnas_para(1600, 1), 1)
        self.assertEqual(jarvis_ui_camaras.texto_pastilla("live", "main", None), ("●  EN VIVO · HD", "CYAN"))
        self.assertEqual(jarvis_ui_camaras.texto_pastilla("reconnecting", None, 4)[1], "ERROR")


if __name__ == "__main__":
    unittest.main()


class ReproductorTests(unittest.TestCase):
    """Grabaciones en streaming: el XM se separa aunque llegue partido y nada se escribe en disco."""

    @staticmethod
    def _xm() -> bytes:
        import struct

        def iframe(dato):
            return b"\x00\x00\x01\xfc" + bytes([0x52, 10, 0x20, 0x44]) + b"\x00" * 4 + struct.pack("<I", len(dato)) + dato

        def pframe(dato):
            return b"\x00\x00\x01\xfd" + struct.pack("<I", len(dato)) + dato

        def audio(dato):
            return b"\x00\x00\x01\xfa" + bytes([0x0E, 0x02]) + struct.pack("<H", len(dato)) + dato

        return iframe(b"I0") + audio(b"\xd5" * 8) + pframe(b"P1") + pframe(b"P2") + iframe(b"I3") + pframe(b"P4")

    def test_reader_handles_any_chunking(self) -> None:
        import jarvis_cam_reproductor as r

        datos = self._xm()
        for tamano in (1, 3, 7, len(datos)):
            lector = r.LectorXm()
            for i in range(0, len(datos), tamano):
                lector.agregar(datos[i:i + tamano])
            self.assertEqual([c.datos for c in lector.cuadros], [b"I0", b"P1", b"P2", b"I3", b"P4"])
            self.assertEqual([c.clave for c in lector.cuadros], [True, False, False, True, False])
            self.assertEqual(lector.fps, 10)
            self.assertEqual(lector.audio, [(1, b"\xd5" * 8)])
        self.assertEqual(r.clave_anterior(lector.cuadros, 4), 3)
        self.assertEqual(r.clave_anterior(lector.cuadros, 2), 0)
        self.assertEqual(r.formato_tiempo(75), "01:15")

    def test_streams_to_memory_and_plays_without_saving(self) -> None:
        import datetime as dt

        import jarvis_cam_archivos
        import jarvis_cam_reproductor as r

        datos = self._xm()

        class Cliente:
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def download(self, _grabacion, salida, _progreso, _cancelar):
                for i in range(0, len(datos), 5):
                    salida.write(datos[i:i + 5])

        grabacion = jarvis_cam_archivos.Recording("a[M].h264", dt.datetime(2026, 12, 3, 10), dt.datetime(2026, 12, 3, 10, 0, 1), len(datos))
        mostrados = []
        rep = r.Reproductor({"ip": "x", "user": "u", "pass": "p"}, grabacion, cliente=Cliente)
        rep._decodificador = lambda: object()
        rep._decodificar = lambda _codec, cuadro: cuadro.datos
        rep._publicar = mostrados.append
        rep._abrir_audio = lambda: None
        with mock.patch.object(r, "PRECARGA_SEGUNDOS", 0):
            rep.iniciar()
            for _ in range(200):
                if rep.terminado:
                    break
                threading.Event().wait(0.02)
        rep.cerrar()
        self.assertTrue(rep.bajada_completa)
        self.assertTrue(rep.terminado)
        self.assertEqual(mostrados, [b"I0", b"P1", b"P2", b"I3", b"P4"])
        self.assertIn("Se guarda", r.Reproductor({}, grabacion).guardar(Path(tempfile.gettempdir()) / "nunca.mp4"))
