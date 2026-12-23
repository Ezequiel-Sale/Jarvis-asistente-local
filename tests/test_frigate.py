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

    def test_detector_yolov9_si_esta_el_modelo(self):
        """2026-12-08: YOLOv9-s si su .onnx está en config/model_cache; si no, el ssdlite de la imagen."""
        import tempfile
        from pathlib import Path

        self.assertEqual(json.loads(F.generar_config(CAMARAS))["model"]["path"], "/openvino-model/ssdlite_mobilenet_v2.xml")
        modelo = json.loads(F.generar_config(CAMARAS, yolo=True))["model"]
        self.assertEqual((modelo["model_type"], modelo["width"], modelo["input_tensor"], modelo["input_dtype"]),
                         ("yolo-generic", 320, "nchw", "float"))
        self.assertEqual(modelo["path"], "/config/model_cache/yolov9-s-320.onnx")
        self.assertEqual(modelo["labelmap_path"], "/labelmap/coco-80.txt")
        carpeta = Path(tempfile.mkdtemp())
        self.assertFalse(F.hay_yolo(carpeta))
        F.escribir_config(CAMARAS, carpeta)
        self.assertIn("ssdlite", (carpeta / "config" / "config.yml").read_text(encoding="utf-8"))
        (carpeta / "config" / "model_cache").mkdir(parents=True)
        (carpeta / "config" / "model_cache" / F.MODELO_YOLO).write_bytes(b"onnx")
        F.escribir_config(CAMARAS, carpeta)
        self.assertIn("yolov9-s-320.onnx", (carpeta / "config" / "config.yml").read_text(encoding="utf-8"))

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
        # 2026-12-08: el reloj y el nombre que imprime la cámara no son movimiento (marcaba el segundero en rojo).
        for nombre in ("frente", "salon"):
            mascaras = config["cameras"][nombre]["motion"]["mask"]
            self.assertEqual(set(mascaras), {"reloj", "nombre"})
            for mascara in mascaras.values():
                numeros = [float(v) for v in mascara["coordinates"].split(",")]
                self.assertEqual(len(numeros), 8)
                self.assertTrue(all(0 <= v <= 1 for v in numeros))
        # Detección (2026-12-07): sin «personas» diminutas (el caño del pasillo) y descripciones en español
        # con permiso para decir «Falsa alarma», a partir de las miniaturas del objeto.
        objetos = config["objects"]
        self.assertEqual(objetos["filters"]["person"]["min_area"], 0.003)
        self.assertFalse(objetos["genai"]["use_snapshot"])
        prompt = objetos["genai"]["object_prompts"]["person"]
        self.assertIn("{camera}", prompt)
        self.assertIn("Falsa alarma: no se ve ninguna persona.", prompt)
        self.assertNotIn("{label}", prompt)
        principal = config["go2rtc"]["streams"]["frente"][0]
        self.assertEqual(principal, "rtsp://10.0.0.7:554/user={FRIGATE_FRENTE_USER}"
                                    "&password={FRIGATE_FRENTE_PASS}&channel=1&stream=0.sdp")
        self.assertNotIn("?", principal)  # Frigate rompe la config de go2rtc con un «?»
        self.assertTrue(config["go2rtc"]["streams"]["frente_sub"][0].endswith("stream=1.sdp"))
        self.assertEqual(config["record"]["continuous"]["days"], 0)
        self.assertEqual(config["record"]["alerts"]["retain"]["days"], 7)
        self.assertFalse(config["mqtt"]["enabled"])
        self.assertTrue(config["cameras"]["frente"]["detect"]["enabled"])  # en 0.18 viene apagada
        # Fija: si Frigate la mide al arrancar y falla, usa 1280×720 y la imagen sale estirada (2026-12-10).
        self.assertEqual((config["cameras"]["frente"]["detect"]["width"], config["cameras"]["frente"]["detect"]["height"]),
                         (640, 720))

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
        with patch.object(F, "cuadro", return_value=b"FOTO") as cuadro:
            App._on_camera_alarm(host, CAMARAS[0], "persona")
            import time
            time.sleep(0.2)  # la foto se saca en un hilo, enseguida
        cuadro.assert_called_once_with("frente", movimiento=True)
        host._avisar_alarma_camara.assert_not_called()  # primero espera a Frigate
        demora, revisar = host.root.after.call_args.args
        revisar()
        args, kwargs = host._avisar_alarma_camara.call_args
        self.assertEqual(args, (CAMARAS[0], "persona"))
        self.assertTrue(kwargs["sin_confirmar"])

    def test_recien_arrancado_la_foto_va_sin_marcas(self):
        # 2026-12-10: a los 40 s de arrancar Frigate, la foto de una alarma salió llena de recuadros rojos.
        host, App = self._host()
        host._frigate_activo.return_value = True
        with patch.object(F, "recien_iniciado", return_value=True), \
                patch.object(F, "cuadro", return_value=b"FOTO") as cuadro:
            App._on_camera_alarm(host, CAMARAS[0], "persona")
            import time
            time.sleep(0.2)
        cuadro.assert_called_once_with("frente", movimiento=False)
        _demora, revisar = host.root.after.call_args.args
        revisar()
        self.assertFalse(host._avisar_alarma_camara.call_args.kwargs["marcas"])

    def test_vision_con_el_mismo_contexto_que_jarvis(self):
        # 2026-12-10: sin num_ctx Ollama cargaba el modelo de visión con 32.768 y la GPU se desbordaba a la RAM.
        import json

        import jarvis_core

        config = F.generar_config(CAMARAS)
        config = json.loads(config) if isinstance(config, str) else config
        opciones = config["genai"]["jarvis"]["provider_options"]
        self.assertEqual(opciones["options"]["num_ctx"], jarvis_core.VISION_NUM_CTX)
        self.assertEqual(opciones["keep_alive"], jarvis_core.VISION_KEEP_ALIVE)
        self.assertEqual(config["genai"]["jarvis"]["model"], jarvis_core.MODEL_VISION)
        self.assertIn("temperature", opciones["options"])  # Frigate reemplaza «options» entero

    def test_calentamiento(self):
        with patch.object(F, "_iniciado_en", None):
            self.assertFalse(F.recien_iniciado(100.0))
        with patch.object(F, "_iniciado_en", 100.0):
            self.assertTrue(F.recien_iniciado(150.0))
            self.assertFalse(F.recien_iniciado(100.0 + F.CALENTAMIENTO))

    def test_con_frigate_la_alarma_no_repite_si_frigate_ya_aviso(self):
        host, App = self._host()
        host._frigate_activo.return_value = True
        with patch("threading.Thread"):
            App._on_camera_alarm(host, CAMARAS[0], "persona")
        _demora, revisar = host.root.after.call_args.args
        with patch("threading.Thread"):
            App._on_frigate_event(host, "frente", "persona", "ev1")  # Frigate avisó mientras esperaba
        revisar()
        host._avisar_alarma_camara.assert_not_called()
        host.root.after.reset_mock()
        with patch("threading.Thread"):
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

    def test_falsas_alarmas_no_cuentan(self):
        import datetime as dt

        def evento(hora, texto):
            return {"camera": "salon", "label": "person", "start_time": dt.datetime(2026, 12, 5, hora).timestamp(),
                    "data": {"description": texto}}

        nombres = {"salon": "la cámara del salón"}
        falsas = [evento(1, "Falsa alarma: no se ve ninguna persona."), evento(2, "«Falsa alarma: no se ve nadie.»")]
        self.assertTrue(all(F.es_falsa_alarma(e) for e in falsas))
        self.assertEqual(F.resumir(falsas, nombres, "anoche"),
                         "No hubo detecciones anoche en la cámara del salón (descarté 2 falsas alarmas: "
                         "la detección no mostraba a nadie).")
        texto = F.resumir([*falsas, evento(3, "Una persona cruza el patio.")], nombres, "anoche")
        self.assertTrue(texto.startswith("Anoche, en la cámara del salón detecté una persona (a las 03:00) "
                                         "(descarté 2 falsas alarmas"))
        self.assertNotIn("Falsa alarma", texto)
        self.assertEqual(len(F.utiles([*falsas, evento(3, "")])), 1)

    def test_perro_o_gato_lo_decide_el_modelo_de_vision(self):
        """2026-12-08: el detector marcó al perro de la casa como gato y la descripción decía «un gato negro»."""
        import datetime as dt
        import tempfile
        from pathlib import Path

        def evento(texto, label="cat"):
            return {"camera": "frente", "label": label, "start_time": dt.datetime(2026, 12, 8, 18).timestamp(),
                    "data": {"description": texto}}

        perro = evento("Perro: Firulais está apoyado en la ventana, mirando hacia afuera.")
        self.assertEqual(F.etiqueta(perro), "perro")
        self.assertEqual(F.descripcion(perro), "Firulais está apoyado en la ventana, mirando hacia afuera.")
        self.assertEqual(F.etiqueta(evento("«Gato: un gato cruza la vereda.")), "gato")
        self.assertEqual(F.etiqueta(evento("Un gato negro se agarra a la reja.")), "gato")  # los de antes
        self.assertEqual(F.etiqueta(evento("Perro: una persona camina.", label="person")), "persona")
        self.assertTrue(F.es_falsa_alarma(evento("Falsa alarma: no se ve ningún animal.")))
        self.assertIn("detecté un perro", F.resumir([perro], {"frente": "la cámara del frente"}, "hoy"))
        # El prompt no le adelanta la respuesta y nombra a las mascotas del archivo local.
        prompt = F.prompt_de("cat", {"Firulais": "perro"})
        self.assertIn("decidí vos qué animal es", prompt)
        self.assertIn("Firulais (un perro)", prompt)
        self.assertNotIn("Firulais", F.prompt_de("person", {"Firulais": "perro"}))
        carpeta = Path(tempfile.mkdtemp())
        self.assertEqual(F.leer_mascotas(carpeta), {})
        (carpeta / F.ARCHIVO_MASCOTAS).write_text('{"Firulais": "Perro", "Nemo": "pez"}', encoding="utf-8")
        self.assertEqual(F.leer_mascotas(carpeta), {"Firulais": "perro"})
        config = json.loads(F.generar_config([], F.leer_mascotas(carpeta)))
        self.assertIn("Firulais", config["objects"]["genai"]["object_prompts"]["dog"])

    def test_sin_frigate(self):
        from jarvis_app import JarvisApp

        host = Mock()
        host.__dict__.pop("_frigate", None)
        self.assertIn("Frigate no está andando", JarvisApp._tool_camera_events(host, "today"))


class CelularTests(unittest.TestCase):
    """La pestaña Cámaras de la app: /api/cameras… con el token del celular."""

    def setUp(self):
        import queue

        import jarvis_mobile as m
        from test_movil import _pedir, _vincular

        self.servicio = Mock()
        self.servicio.lista.return_value = {"frigate": True, "cameras": [{"id": "frente", "name": "Del frente"}]}
        self.servicio.cuadro.return_value = b"JPEG-FRENTE"
        self.servicio.eventos.return_value = [{"id": "1.5-abc", "camera": "frente"}]
        self.servicio.luz.return_value = "Luz prendida por 60 segundos en GEOTEK 77."
        guardado = {}
        self.servidor = m.ServidorMovil(queue.Queue(), m.Vinculacion(guardado.get, guardado.__setitem__),
                                        camaras=self.servicio)
        token = self.token = _vincular(self.servidor)
        self.pedir = lambda metodo, ruta, cuerpo=None, token=token: _pedir(self.servidor, metodo, ruta, cuerpo, token)

    def test_rutas(self):
        self.assertEqual(self.pedir("GET", "/api/cameras")[1]["cameras"][0]["id"], "frente")
        self.assertEqual(self.pedir("GET", "/api/cameras/frame?id=frente&hd=1"), (200, b"JPEG-FRENTE"))
        self.servicio.cuadro.assert_called_with("frente", True)
        self.assertEqual(self.pedir("GET", "/api/cameras/events?period=yesterday")[1]["events"][0]["id"], "1.5-abc")
        estado, datos = self.pedir("POST", "/api/cameras/light", {"id": "frente", "on": True, "seconds": 60})
        self.assertEqual((estado, datos["text"]), (200, "Luz prendida por 60 segundos en GEOTEK 77."))
        self.servicio.luz.assert_called_with("frente", True, 60)

    def test_valida_y_pide_token(self):
        self.assertEqual(self.pedir("GET", "/api/cameras/frame?id=../etc")[0], 400)
        self.assertEqual(self.pedir("GET", "/api/cameras/events?period=siempre")[0], 400)
        self.assertEqual(self.pedir("POST", "/api/cameras/light", {"id": "frente", "on": True, "seconds": 99999})[0], 400)
        self.assertEqual(self.pedir("GET", "/api/cameras", token=None)[0], 401)

    def test_errores(self):
        self.servicio.cuadro.side_effect = LookupError("No existe la cámara «patio».")
        estado, datos = self.pedir("GET", "/api/cameras/frame?id=patio")
        self.assertEqual((estado, datos["error"]), (404, "No existe la cámara «patio»."))
        self.servicio.cuadro.side_effect = OSError("Frigate no responde")
        self.assertEqual(self.pedir("GET", "/api/cameras/frame?id=frente")[0], 503)

    def _clip(self, rango=None, consulta=""):
        import io
        import tempfile
        from pathlib import Path

        archivo = Path(tempfile.mkdtemp()) / "clip.mp4"
        archivo.write_bytes(bytes(range(100)))
        self.servicio.ruta_clip.return_value = archivo
        cabeceras = {"Authorization": f"Bearer {self.token}"}
        if rango:
            cabeceras["Range"] = rango
        respuesta = self.servidor.manejar("GET", f"/api/cameras/event/clip?id=1.5-abc{consulta}", cabeceras, b"",
                                          "100.64.0.5")
        estado, tipo, cuerpo = respuesta[:3]
        salida = io.BytesIO()
        if callable(cuerpo):
            cuerpo(salida)
        return estado, (respuesta[3] if len(respuesta) > 3 else {}), salida.getvalue()

    def test_clip_por_partes_para_el_streaming(self):
        estado, cabeceras, datos = self._clip()
        self.assertEqual((estado, len(datos), cabeceras["Accept-Ranges"], cabeceras["Content-Length"]),
                         (200, 100, "bytes", "100"))
        self.assertNotIn("Content-Disposition", cabeceras)
        estado, cabeceras, datos = self._clip("bytes=10-19")
        self.assertEqual((estado, datos, cabeceras["Content-Range"]), (206, bytes(range(10, 20)), "bytes 10-19/100"))
        self.assertEqual(self._clip("bytes=90-")[2], bytes(range(90, 100)))
        self.assertEqual(self._clip("bytes=-5")[2], bytes(range(95, 100)))
        self.assertEqual(self._clip("bytes=200-")[0], 416)
        self.servicio.ruta_clip.assert_called_with("1.5-abc")

    def test_clip_para_descargar_y_sin_grabacion(self):
        cabeceras = self._clip(consulta="&download=1")[1]
        self.assertIn("attachment", cabeceras["Content-Disposition"])
        self.servicio.ruta_clip.side_effect = LookupError("Esa detección no tiene video.")
        self.assertEqual(self.pedir("GET", "/api/cameras/event/clip?id=1.5-abc"),
                         (404, {"error": "Esa detección no tiene video."}))

    def test_video_en_vivo_se_reenvia_hasta_que_se_corta(self):
        import io

        fuente = Mock()
        fuente.headers = {"Content-Type": "multipart/x-mixed-replace; boundary=frame"}
        fuente.read.side_effect = [b"--frame|", b"JPEG1", b""]
        self.servicio.vivo.return_value = fuente
        self.servidor.activo = lambda: True
        estado, tipo, cuerpo = self.servidor.manejar("GET", "/api/cameras/live?id=frente",
                                                     {"Authorization": f"Bearer {self._token()}"}, b"",
                                                     "100.120.145.38")[:3]
        self.assertEqual((estado, tipo), (200, "multipart/x-mixed-replace; boundary=frame"))
        salida = io.BytesIO()
        cuerpo(salida)
        self.assertEqual(salida.getvalue(), b"--frame|JPEG1")
        fuente.close.assert_called_once()
        self.servicio.vivo.assert_called_with("frente", False)

    def test_en_vivo_manda_la_ultima_imagen_hasta_que_abre_el_video(self):
        import threading

        abre, fuente = threading.Event(), Mock()
        fuente.read1.side_effect = [b"--frame\r\n\xff\xd8VID", b"EO\xff\xd9\r\n", b""]
        fotos = iter([b"F1", b"F1", OSError("Frigate ocupado"), b"F2"])

        def foto():
            valor = next(fotos, b"F2")
            if isinstance(valor, Exception):
                raise valor
            if valor == b"F2":
                abre.set()
            return valor

        with patch.object(F, "PAUSA_PUENTE", 0.01):
            vivo = F.VivoConPuente(lambda: (abre.wait(5), fuente)[1], foto)
            self.assertIn(b"\r\n\r\nF1\r\n", vivo.read())
            self.assertIn(b"\r\n\r\nF2\r\n", vivo.read())  # la repetida no se manda y el error no corta
            self.assertIn(b"Content-Length: 9\r\n\r\n\xff\xd8VIDEO\xff\xd9\r\n", vivo.read())
            self.assertEqual(vivo.read(), b"")
        vivo.close()
        fuente.close.assert_called_once()

    def test_en_vivo_que_no_abre_o_se_cierra_antes(self):
        import threading

        vivo = F.VivoConPuente(Mock(side_effect=TimeoutError()), None)
        with self.assertRaises(OSError):
            vivo.read()
        abre, cerrada, fuente = threading.Event(), threading.Event(), Mock()
        fuente.close.side_effect = cerrada.set
        vivo = F.VivoConPuente(lambda: (abre.wait(5), fuente)[1], lambda: b"F")
        vivo.close()  # el celular cerró la vista mientras abría: la conexión no puede quedar colgada
        abre.set()
        self.assertTrue(cerrada.wait(5))
        self.assertEqual(vivo.read(), b"")

    def _token(self):
        from test_movil import _vincular

        return _vincular(self.servidor)

    def test_servicio_usa_frigate_y_no_la_camara(self):
        from jarvis_app_camaras import CamarasMovil

        app = Mock()
        app._camaras.return_value.camaras = CAMARAS
        app._frigate_activo.return_value = True
        servicio = CamarasMovil(app)
        with patch.object(F, "cuadro", return_value=b"JPEG-FRENTE") as cuadro, patch.object(F, "foto_hd", return_value=b"hd"):
            self.assertEqual(servicio.cuadro("frente"), b"JPEG-FRENTE")
            self.assertEqual(servicio.cuadro("frente", hd=True), b"hd")
        cuadro.assert_called_once_with("frente")
        self.assertEqual(servicio.lista()["cameras"][0], {"id": "frente", "name": "Del frente", "label": "GEOTEK 77"})
        with self.assertRaises(LookupError):
            servicio.cuadro("patio")


class ClipCelularTests(unittest.TestCase):
    """Los clips originales (2304×2592) no los reproducían muchos celulares: se achican una vez y se guardan."""

    def test_achica_una_vez_y_despues_usa_la_cache(self):
        import subprocess
        import tempfile
        from pathlib import Path

        carpeta = Path(tempfile.mkdtemp())
        with patch("shutil.which", return_value="docker"),                 patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, b"MP4", b"")) as correr:
            self.assertEqual(F.clip_para_celular("1796519349.6-abc", carpeta), b"MP4")
            self.assertEqual(F.clip_para_celular("1796519349.6-abc", carpeta), b"MP4")
        self.assertEqual(correr.call_count, 1)
        script = correr.call_args.args[0][-1]
        self.assertIn("scale=720:-2", script)
        self.assertIn("+faststart", script)

    def test_rechaza_ids_raros(self):
        with self.assertRaises(ValueError):
            F.clip_para_celular("x; rm -rf /")

    def test_sin_grabacion_avisa_con_un_mensaje_claro(self):
        import subprocess
        import tempfile
        from pathlib import Path

        carpeta = Path(tempfile.mkdtemp())
        with patch("shutil.which", return_value="docker"),                 patch("subprocess.run", return_value=subprocess.CompletedProcess([], 3, b"", b"HTTP 400")):
            with self.assertRaises(LookupError) as error:
                F.ruta_clip_celular("1796519349.6-abc", carpeta)
        self.assertIn("no tiene video", str(error.exception))
        self.assertEqual(list(carpeta.iterdir()), [])



def _mp4_de_prueba(segundos: float = 1.0) -> bytes:
    """Un MP4 chico (64×64, 10 cuadros por segundo) hecho con PyAV, sin red ni archivos."""
    import io

    import av
    import numpy as np

    salida = io.BytesIO()
    with av.open(salida, "w", format="mp4") as contenedor:
        video = contenedor.add_stream("mpeg4", rate=10)
        video.width = video.height = 64
        video.pix_fmt = "yuv420p"
        for i in range(int(segundos * 10)):
            cuadro = av.VideoFrame.from_ndarray(np.full((64, 64, 3), i * 20 % 255, dtype=np.uint8), format="rgb24")
            for paquete in video.encode(cuadro):
                contenedor.mux(paquete)
        for paquete in video.encode():
            contenedor.mux(paquete)
    return salida.getvalue()


class ReproductorClipTests(unittest.TestCase):
    """Los clips de Frigate en la sección Cámaras de la PC (2026-12-06)."""

    def setUp(self):
        import jarvis_cam_reproductor as R

        parche = patch.object(R.Reproductor, "_abrir_audio", return_value=None)  # sin placa de sonido
        parche.start()
        self.addCleanup(parche.stop)
        self.datos = _mp4_de_prueba(1.0)
        self.r = R.ReproductorClip({"nombre": "frente"}, {"id": "ev1", "start_time": 0},
                                   bajar=lambda _id: self.datos)
        self.r.tamano = (64, 64)
        self.addCleanup(self.r.cerrar)

    def _esperar(self, condicion, segundos=5.0):
        import time

        fin = time.monotonic() + segundos
        while not condicion() and time.monotonic() < fin:
            time.sleep(0.05)
        return condicion()

    def test_reproduce_termina_y_vuelve_a_empezar(self):
        self.r.iniciar()
        self.assertTrue(self._esperar(lambda: self.r.ultimo_cuadro()[1] > 0))
        self.assertAlmostEqual(self.r.duracion, 1.0, delta=0.2)
        self.assertTrue(self._esperar(lambda: self.r.terminado))
        self.assertEqual(self.r.tiempos(), "00:01 / 00:01")
        self.r.alternar_pausa()  # «ver de nuevo»
        self.assertTrue(self._esperar(lambda: not self.r.terminado and self.r.segundo < 0.6))

    def test_descargar_guarda_el_mp4_original(self):
        import tempfile
        from pathlib import Path

        self.r.iniciar()
        self.assertTrue(self._esperar(lambda: self.r.bajada_completa))
        destino = Path(tempfile.mkdtemp()) / "clip.mp4"
        self.assertIn("Descargado", self.r.guardar(destino))
        self.assertEqual(destino.read_bytes(), self.datos)

    def test_la_descripcion_de_la_deteccion_se_ve_entera(self):
        """2026-12-06: en la caja de una línea se cortaba. Ahora es una tarjeta con el texto partido."""
        import time
        import tkinter as tk
        from types import SimpleNamespace

        import jarvis_ui_camaras as u
        from jarvis_ui import JarvisUIMixin

        root = tk.Tk()
        self.addCleanup(root.destroy)
        app = SimpleNamespace()
        app._ui_button = JarvisUIMixin._ui_button.__get__(app)
        camara = {"nombre": "GEOTEK 77", "ip": "x"}
        app._camaras = lambda: SimpleNamespace(camaras=[camara], estado=lambda c: SimpleNamespace(lente="both"))
        g = u.Grabaciones(SimpleNamespace(app=app, en_hilo=lambda *_: None), root)
        g.camara, g.modo = camara, "frigate"
        g._mostrar_lista()
        larga = "El perro, que parece estar echado, se levanta y camina hacia la puerta del fondo de la galería."
        eventos = [{"start_time": time.time(), "label": "dog", "data": {"description": larga}}]
        g.lista_grabaciones = eventos
        g._llenar_detecciones(eventos)
        textos = [h.cget("text") for h in g._filas_det[0].winfo_children()]
        self.assertIn(larga, textos)
        self.assertTrue(any("PERRO" in t for t in textos))

    def test_linea_de_la_lista(self):
        import datetime as dt

        from jarvis_ui_camaras import describir_deteccion

        momento = dt.datetime(2026, 12, 6, 21, 24, 5).timestamp()
        self.assertEqual(describir_deteccion({"start_time": momento, "label": "person",
                                              "data": {"description": "Un hombre se sienta."}}),
                         "21:24:05  Persona  · Un hombre se sienta.")


if __name__ == "__main__":
    unittest.main()
