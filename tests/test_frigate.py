import json
import unittest
from unittest.mock import Mock, patch

import jarvis_frigate as F

CAMARAS = [
    {"ip": "10.0.0.7", "nombre": "GEOTEK 77", "label": "GEOTEK 77", "user": "usuario", "pass": "cl@ve/1",
     "url": "rtsp://10.0.0.7:554/cam/realmonitor?channel=1&subtype=0"},
    {"ip": "10.0.0.9", "nombre": "GEOTEK 91", "label": "GEOTEK 91", "user": "otro", "pass": "x",
     "url": "rtsp://10.0.0.9:554/cam/realmonitor?channel=1&subtype=1"},
]


class ConfigTests(unittest.TestCase):
    def test_nombres(self):
        self.assertEqual([F.nombre_frigate(c) for c in CAMARAS], ["frente", "salon"])
        self.assertEqual(F.nombre_frigate({"nombre": "Patio 12", "ip": "10.0.0.1"}), "cam_12")

    def test_config_sin_contraseñas_y_solo_eventos(self):
        texto = F.generar_config(CAMARAS)
        for secreto in ("usuario", "cl@ve", "cl%40ve"):
            self.assertNotIn(secreto, texto)
        config = json.loads(texto)
        frente = config["cameras"]["frente"]["ffmpeg"]["inputs"]
        # Frigate y Jarvis leen del retransmisor; él es el único que se conecta a la cámara.
        self.assertEqual(frente[0]["path"], "rtsp://127.0.0.1:8554/frente")
        self.assertEqual(frente[0]["roles"], ["record"])
        self.assertEqual(frente[1]["path"], "rtsp://127.0.0.1:8554/frente_sub")
        self.assertEqual(frente[1]["roles"], ["detect"])
        principal = config["go2rtc"]["streams"]["frente"][0]
        self.assertEqual(principal, "rtsp://10.0.0.7:554/user={FRIGATE_FRENTE_USER}"
                                    "&password={FRIGATE_FRENTE_PASS}&channel=1&stream=0.sdp")
        self.assertNotIn("?", principal)  # Frigate rompe la config de go2rtc con un «?»
        self.assertTrue(config["go2rtc"]["streams"]["frente_sub"][0].endswith("stream=1.sdp"))
        self.assertEqual(config["record"]["continuous"]["days"], 0)
        self.assertEqual(config["record"]["alerts"]["retain"]["days"], 7)
        self.assertFalse(config["mqtt"]["enabled"])
        self.assertTrue(config["cameras"]["frente"]["detect"]["enabled"])  # en 0.18 viene apagada

    def test_jarvis_lee_el_video_por_el_retransmisor(self):
        import jarvis_cam_video

        url = F.url_retransmision(CAMARAS[0])
        self.assertEqual(jarvis_cam_video.ordered_urls(url, "sub"),
                         ["rtsp://127.0.0.1:8554/frente_sub", "rtsp://127.0.0.1:8554/frente"])
        self.assertEqual(jarvis_cam_video.quality_of("rtsp://127.0.0.1:8554/frente_sub"), "sub")
        self.assertEqual(jarvis_cam_video.quality_of("rtsp://127.0.0.1:8554/frente"), "main")

    def test_variables_codificadas_y_fuera_de_la_linea_de_comandos(self):
        datos = F.variables(CAMARAS)
        self.assertEqual(datos["FRIGATE_FRENTE_PASS"], "cl%40ve%2F1")
        argumentos = F.comando_run(CAMARAS)
        self.assertIn("127.0.0.1:5000:5000", argumentos)
        self.assertIn("127.0.0.1:8554:8554", argumentos)
        self.assertNotIn("cl%40ve%2F1", " ".join(argumentos))
        self.assertIn("FRIGATE_FRENTE_PASS", argumentos)


class VigilanteTests(unittest.TestCase):
    def test_publica_cada_evento_una_vez(self):
        eventos = []
        lectura = [[{"id": "a", "camera": "frente", "label": "person", "start_time": 100.0},
                    {"id": "b", "camera": "salon", "label": "bicycle", "start_time": 101.0},
                    {"id": "c", "camera": "salon", "label": "dog", "start_time": 102.0, "false_positive": True}]]
        reloj = [10.0]
        v = F.VigilanteFrigate(eventos.append, leer=lambda _d: lectura[0], reloj=lambda: 50.0,
                               monotono=lambda: reloj[0])
        self.assertFalse(v.activo)
        v.revisar()
        v.revisar()
        self.assertEqual(eventos, [("frigate_event", "frente", "persona", "a")])
        self.assertTrue(v.activo)
        reloj[0] += F.VIGENCIA + 1
        self.assertFalse(v.activo)  # sin respuesta: vuelven las alarmas de las cámaras
        v._ultimo_ok = reloj[0]
        v.pausado = True
        self.assertFalse(v.activo)


class AppTests(unittest.TestCase):
    def _host(self):
        from jarvis_app import JarvisApp

        host = Mock()
        host._camaras.return_value.camaras = CAMARAS
        host.__dict__["_ultimo_aviso_frigate"] = {}
        host._avisos_camaras_activos.return_value = True
        return host, JarvisApp

    def test_evento_de_persona_dispara_rutinas_y_avisa_una_vez(self):
        host, App = self._host()
        with patch("threading.Thread") as hilo:
            App._on_frigate_event(host, "frente", "persona", "ev1")
            App._on_frigate_event(host, "frente", "persona", "ev2")  # dentro de la pausa: nada
        host._handle_device_event.assert_called_once()
        self.assertEqual(hilo.call_count, 1)

    def test_con_frigate_la_alarma_espera_y_avisa_si_frigate_no_vio_nada(self):
        host, App = self._host()
        host._frigate_activo.return_value = True
        App._on_camera_alarm(host, CAMARAS[0], "persona")
        host._avisar_alarma_camara.assert_not_called()  # primero espera a Frigate
        demora, revisar = host.root.after.call_args.args
        revisar()
        host._avisar_alarma_camara.assert_called_once_with(CAMARAS[0], "persona")

    def test_con_frigate_la_alarma_no_repite_si_frigate_ya_aviso(self):
        host, App = self._host()
        host._frigate_activo.return_value = True
        App._on_camera_alarm(host, CAMARAS[0], "persona")
        _demora, revisar = host.root.after.call_args.args
        with patch("threading.Thread"):
            App._on_frigate_event(host, "frente", "persona", "ev1")  # Frigate avisó mientras esperaba
        revisar()
        host._avisar_alarma_camara.assert_not_called()
        host.root.after.reset_mock()
        App._on_camera_alarm(host, CAMARAS[0], "persona")  # otra alarma enseguida: Frigate ya avisó
        host.root.after.assert_not_called()

    def test_jugando_frigate_se_congela(self):
        host, App = self._host()
        vigilante = Mock(pausado=False)
        host.__dict__["_frigate"] = vigilante
        with patch("threading.Thread") as hilo:
            App._frigate_por_juego(host, True)
        self.assertTrue(vigilante.pausado)
        self.assertEqual(hilo.call_args.kwargs["args"], (True,))



class LuzTemporizadaTests(unittest.TestCase):
    """2026-12-05: la rutina «al detectar a alguien» prendía la luz y quedaba prendida."""

    def test_orden_con_minutos(self):
        from jarvis_camaras import detectar

        self.assertEqual(detectar("prendé la luz de la cámara del frente por 2 minutos"),
                         ("camera_light", {"on": True, "camera": "frente", "minutes": 2}))
        self.assertEqual(detectar("prendé la luz de la cámara 91 durante cinco minutos")[1]["minutes"], 5)
        self.assertNotIn("minutes", detectar("prendé la luz de la cámara del frente")[1])
        self.assertEqual(detectar("prendé la luz de la cámara del frente por 20 segundos")[1]["seconds"], 20)

    def test_se_apaga_sola_y_una_nueva_deteccion_reinicia_el_plazo(self):
        from jarvis_app import JarvisApp

        host = Mock()
        host.__dict__["_apagar_luz"] = {}
        host._camaras_elegidas.return_value = [CAMARAS[0]]
        central = host._camaras.return_value
        with patch("threading.Timer") as timer:
            JarvisApp._tool_camera_light(host, True, "frente", minutes=3)
            primero = timer.return_value
            self.assertEqual(timer.call_args.args[0], 180)
            JarvisApp._tool_camera_light(host, True, "frente", minutes=3)
        primero.cancel.assert_called_once()
        with patch("threading.Timer") as timer2:
            texto = JarvisApp._tool_camera_light(host, True, "frente", seconds=20)
        self.assertEqual(timer2.call_args.args[0], 20)
        self.assertIn("por 20 segundos", texto)
        apagar = timer.call_args.args[1]
        apagar()
        central.luz.assert_called_with(CAMARAS[0], False)

    def test_rutina_por_camara_apaga_la_luz_a_los_3_minutos(self):
        from jarvis_app import JarvisApp

        host = Mock()
        host._chained_orders.return_value = None
        host._direct_tool_for = lambda texto: JarvisApp._direct_tool_for(host, texto)
        pedido = JarvisApp._rutina_de_evento_con_ordenes(
            host, "cuando la cámara del frente detecte a alguien, prendé la luz de la cámara del frente")
        self.assertIn('"minutes":3', pedido.steps_json.replace(" ", ""))


class QuePasoTests(unittest.TestCase):
    def test_frases(self):
        from jarvis_camaras import detectar

        self.assertEqual(detectar("¿Qué pasó ayer en el frente?"),
                         ("camera_events", {"period": "yesterday", "camera": "frente"}))
        self.assertEqual(detectar("¿Hubo alguien anoche?"), ("camera_events", {"period": "last_night"}))
        self.assertEqual(detectar("¿quién pasó por el salón hoy?"),
                         ("camera_events", {"period": "today", "camera": "salon"}))
        self.assertEqual(detectar("qué pasó en las cámaras en las últimas tres horas"),
                         ("camera_events", {"period": "last_hours", "hours": 3}))
        for otra in ("qué pasó", "¿qué pasó ayer?", "hubo alguien", "qué pasó con el partido de ayer", "qué hora es"):
            self.assertIsNone(detectar(otra), otra)

    def test_rangos(self):
        import datetime as dt

        ahora = dt.datetime(2026, 12, 5, 22, 0)
        self.assertEqual(F.rango("yesterday", ahora), (dt.datetime(2026, 12, 4), dt.datetime(2026, 12, 5)))
        self.assertEqual(F.rango("last_night", ahora),
                         (dt.datetime(2026, 12, 4, 20), dt.datetime(2026, 12, 5, 7)))
        self.assertEqual(F.rango("last_hours", ahora, 3)[0], dt.datetime(2026, 12, 5, 19))

    def test_resumen(self):
        import datetime as dt

        def evento(hora, etiqueta="person", camara="frente", texto=""):
            momento = dt.datetime(2026, 12, 5, hora, 0).timestamp()
            return {"camera": camara, "label": etiqueta, "start_time": momento, "data": {"description": texto}}

        nombres = {"frente": "la cámara del frente", "salon": "la cámara del salón"}
        texto = F.resumir([evento(8), evento(9, texto="Un hombre deja una caja en la puerta."), evento(10, "car")],
                          nombres, "hoy")
        primera = texto.splitlines()[0]
        self.assertEqual(primera, "Hoy, en la cámara del frente detecté personas 2 veces y un auto "
                                  "(entre las 08:00 y las 10:00).")
        self.assertIn("09:00, la cámara del frente: Un hombre deja una caja en la puerta.", texto)
        self.assertEqual(F.resumir([], nombres, "ayer"),
                         "No hubo detecciones ayer en la cámara del frente y la cámara del salón.")

    def test_sin_frigate(self):
        from jarvis_app import JarvisApp

        host = Mock()
        host.__dict__.pop("_frigate", None)
        self.assertIn("Frigate no está andando", JarvisApp._tool_camera_events(host, "today"))

if __name__ == "__main__":
    unittest.main()
