import datetime as dt
import json
import unittest

import jarvis_cam_alarmas as alarmas
from jarvis_cam_alarmas import VigilanteAlarmas, leer_alarma, tipo_de_evento
from jarvis_camaras import como_se_llama

CAMARA = {"ip": "10.0.0.7", "nombre": "GEOTEK 77", "user": "u", "pass": "p"}


class Reloj:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class EventosTests(unittest.TestCase):
    def test_tipos(self):
        self.assertEqual(tipo_de_evento("HumanDetect"), "persona")
        self.assertEqual(tipo_de_evento("AppEventHumanDetectAlarm"), "persona")
        self.assertEqual(tipo_de_evento("VideoMotion"), "movimiento")
        self.assertIsNone(tipo_de_evento("StorageFailure"))
        self.assertIsNone(tipo_de_evento(""))

    def test_leer_alarma(self):
        carga = (json.dumps({"AlarmInfo": {"Channel": 0, "Event": "HumanDetect", "Status": "Start"},
                             "Name": "AlarmInfo"}) + "\n\x00").encode()
        self.assertEqual(leer_alarma(carga), ("HumanDetect", "Start"))
        self.assertIsNone(leer_alarma(b"basura"))
        self.assertIsNone(leer_alarma(b'{"Name": "KeepAlive"}'))

    def test_nombre_para_el_aviso(self):
        self.assertEqual(como_se_llama(CAMARA), "la cámara del frente")
        self.assertEqual(como_se_llama({"nombre": "GEOTEK 91"}), "la cámara del salón")
        self.assertEqual(como_se_llama({"nombre": "Patio"}), "la cámara Patio")


class VigilanteTests(unittest.TestCase):
    def setUp(self):
        self.eventos = []
        self.reloj = Reloj()
        self.v = VigilanteAlarmas([CAMARA], self.eventos.append, reloj=self.reloj)

    def test_avisa_al_empezar_y_no_repite_enseguida(self):
        self.v.alarma(CAMARA, "HumanDetect", "Start")
        self.v.alarma(CAMARA, "HumanDetect", "Stop")
        self.reloj.t += 30
        self.v.alarma(CAMARA, "VideoMotion", "Start")
        self.assertEqual(self.eventos, [("camera_alarm", CAMARA, "persona")])
        self.reloj.t += alarmas.PAUSA_ALARMA
        self.v.alarma(CAMARA, "VideoMotion", "Start")
        self.assertEqual(self.eventos[-1], ("camera_alarm", CAMARA, "movimiento"))

    def test_evento_desconocido_no_avisa(self):
        self.v.alarma(CAMARA, "StorageFailure", "Start")
        self.assertEqual(self.eventos, [])

    def test_caida_avisa_una_vez_y_la_vuelta_tambien(self):
        self.v.conectada(CAMARA)
        self.v.sin_conexion(CAMARA)
        self.reloj.t += alarmas.CAIDA - 1
        self.v.sin_conexion(CAMARA)
        self.assertEqual(self.eventos, [])
        self.reloj.t += 2
        self.v.sin_conexion(CAMARA)
        self.reloj.t += 60
        self.v.sin_conexion(CAMARA)
        self.assertEqual(self.eventos, [("camera_status", CAMARA, False)])
        self.v.conectada(CAMARA)
        self.v.conectada(CAMARA)
        self.assertEqual(self.eventos[-1], ("camera_status", CAMARA, True))
        self.assertEqual(len(self.eventos), 2)

    def test_un_corte_corto_no_avisa(self):
        self.v.sin_conexion(CAMARA)
        self.reloj.t += 40
        self.v.conectada(CAMARA)
        self.reloj.t += alarmas.CAIDA + 10
        self.v.sin_conexion(CAMARA)  # empieza a contar de nuevo
        self.assertEqual(self.eventos, [])


class MovilFotosTests(unittest.TestCase):
    def test_la_foto_del_aviso_se_pide_por_su_id(self):
        import jarvis_mobile

        servidor = jarvis_mobile.ServidorMovil.__new__(jarvis_mobile.ServidorMovil)
        servidor.registro = jarvis_mobile.RegistroEventos()
        servidor._vivo_abierto = False
        servidor._fotos, servidor._foto_numero = {}, 0
        for i in range(jarvis_mobile.FOTOS + 3):
            servidor.mensaje("assistant", f"aviso {i}", "info", imagen=b"\xff\xd8jpeg%d" % i)
        self.assertEqual(len(servidor._fotos), jarvis_mobile.FOTOS)
        ultimo = servidor.registro.desde(0)[-1]
        self.assertEqual(ultimo["image"], f"f{jarvis_mobile.FOTOS + 3}")


class TrabadaTests(unittest.TestCase):
    def test_horas_de_dia(self):
        d = dt.datetime
        self.assertAlmostEqual(alarmas.horas_de_dia(d(2026, 12, 5, 10, 0), d(2026, 12, 5, 13, 0)), 3.0)
        self.assertAlmostEqual(alarmas.horas_de_dia(d(2026, 12, 4, 21, 0), d(2026, 12, 5, 9, 0)), 2.0)
        self.assertAlmostEqual(alarmas.horas_de_dia(d(2026, 12, 5, 23, 0), d(2026, 12, 6, 7, 0)), 0.0)

    def test_umbral(self):
        base = dt.datetime(2026, 12, 1, 8, 0)
        cada_hora = [base + dt.timedelta(hours=h) for h in range(14)]
        self.assertEqual(alarmas.umbral_trabada(cada_hora), alarmas.UMBRAL_MINIMO)
        con_hueco = cada_hora + [base + dt.timedelta(hours=14 + 5)]  # un hueco de 5 h (8 h, 1 de día)
        self.assertEqual(alarmas.umbral_trabada([base, base + dt.timedelta(hours=5)] + cada_hora[6:]),
                         max(alarmas.UMBRAL_MINIMO, 5 * alarmas.MARGEN))
        self.assertEqual(alarmas.umbral_trabada(cada_hora[:3]), alarmas.UMBRAL_SIN_HISTORIA)
        self.assertLessEqual(alarmas.umbral_trabada(con_hueco), alarmas.UMBRAL_MAXIMO)

    def _vigilante(self, ahora, historia):
        eventos = []
        v = VigilanteAlarmas([CAMARA], eventos.append, detecciones=lambda _c, _dias: historia,
                             ahora=lambda: ahora[0])
        return v, eventos

    def test_avisa_una_vez_si_pasa_lo_normal_de_dia(self):
        ayer = dt.datetime(2026, 12, 4, 8, 0)
        historia = [ayer + dt.timedelta(minutes=30 * i) for i in range(28)]  # cada media hora: umbral 3 h
        ultima = dt.datetime(2026, 12, 5, 10, 48)
        historia.append(ultima)
        ahora = [dt.datetime(2026, 12, 5, 13, 0)]
        v, eventos = self._vigilante(ahora, historia)
        v.revisar_trabada(CAMARA)
        self.assertEqual(eventos, [])
        ahora[0] = dt.datetime(2026, 12, 5, 14, 0)
        v.revisar_trabada(CAMARA)
        v.revisar_trabada(CAMARA)
        self.assertEqual(eventos, [("camera_stuck", CAMARA, ultima)])

    def test_de_noche_no_cuenta(self):
        ayer = dt.datetime(2026, 12, 4, 8, 0)
        historia = [ayer + dt.timedelta(minutes=30 * i) for i in range(28)]
        ahora = [dt.datetime(2026, 12, 5, 7, 30)]  # desde las 21:30 de ayer: media hora de día
        v, eventos = self._vigilante(ahora, historia)
        v.revisar_trabada(CAMARA)
        self.assertEqual(eventos, [])

    def test_una_alarma_por_la_red_cuenta_como_deteccion(self):
        ayer = dt.datetime(2026, 12, 4, 8, 0)
        historia = [ayer + dt.timedelta(minutes=30 * i) for i in range(28)]
        ahora = [dt.datetime(2026, 12, 5, 15, 0)]
        v, eventos = self._vigilante(ahora, historia)
        v._ultima_deteccion[CAMARA["ip"]] = dt.datetime(2026, 12, 5, 14, 0)
        v.revisar_trabada(CAMARA)
        self.assertEqual(eventos, [])


class DisparadorCamaraTests(unittest.TestCase):
    def test_coincide(self):
        from jarvis_routines import camara_coincide

        self.assertTrue(camara_coincide("GEOTEK 77 del frente", "frente"))
        self.assertTrue(camara_coincide("GEOTEK 77 del frente", "la cámara del frente"))
        self.assertTrue(camara_coincide("GEOTEK 77 del frente", "77"))
        self.assertFalse(camara_coincide("GEOTEK 91 del salón", "frente"))
        self.assertTrue(camara_coincide("GEOTEK 91 del salón", "Salón"))

    def test_rutina_por_camara(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import Mock, patch

        import jarvis_core as core
        import jarvis_routines as routines
        from jarvis_tools import crear_registro_herramientas

        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        for parche in (patch.object(core, "DB_PATH", Path(carpeta.name) / "jarvis_memory.db"),
                       patch.object(core, "_database_initialized", False)):
            parche.start()
            self.addCleanup(parche.stop)
        core.inicializar_base_datos()
        registro = crear_registro_herramientas(Mock())
        pasos = json.dumps([{"tool": "set_system_volume", "arguments": {"percentage": 5}}])
        frente = routines.crear_rutina("Frente", "", "", pasos, registro, trigger="camera_detection",
                                       phrases=["frente"])
        cualquiera = routines.crear_rutina("Cualquiera", "", "", pasos, registro, trigger="camera_detection")
        ids = lambda valor: [r.identifier for r in routines.rutinas_para_evento(routines.DISPARADOR_CAMARA, valor)]
        self.assertEqual(ids("GEOTEK 77 del frente"), [frente, cualquiera])
        self.assertEqual(ids("GEOTEK 91 del salón"), [cualquiera])
        self.assertEqual(routines.describir_disparador(routines.DISPARADOR_CAMARA, "", (), ("frente",)),
                         "al detectar a alguien en la cámara frente")


class FrasesTests(unittest.TestCase):
    def test_rutina_por_camara_con_una_frase(self):
        from jarvis_routines import DISPARADOR_CAMARA, detectar_disparador

        self.assertEqual(detectar_disparador("cuando la cámara del frente detecte a alguien, prendé la luz de la "
                                             "cámara del frente"),
                         (DISPARADOR_CAMARA, "frente", "prendé la luz de la cámara del frente", False))
        self.assertEqual(detectar_disparador("Cuando las cámaras detecten movimiento avisame al celular")[:3],
                         (DISPARADOR_CAMARA, "", "avisame al celular"))
        self.assertEqual(detectar_disparador("cuando haya alguien en la cámara del salón: sacale una foto")[:2],
                         (DISPARADOR_CAMARA, "salón"))
        self.assertTrue(detectar_disparador("cuando la cámara 91 detecte a alguien prendé la luz sin preguntar")[3])
        self.assertEqual(detectar_disparador("cuando abra Spotify, poné el volumen al 20")[0], "programa_abierto")

    def test_pausar_y_activar_avisos(self):
        from jarvis_camaras import detectar

        self.assertEqual(detectar("pausá los avisos de las cámaras"), ("camera_alerts", {"enabled": False}))
        self.assertEqual(detectar("Desactivá las alertas de la cámara"), ("camera_alerts", {"enabled": False}))
        self.assertEqual(detectar("activá los avisos de las cámaras"), ("camera_alerts", {"enabled": True}))
        self.assertEqual(detectar("volvé a activar las notificaciones de las cámaras"),
                         ("camera_alerts", {"enabled": True}))


class RutinaConOrdenesTests(unittest.TestCase):
    def test_la_frase_arma_la_rutina_con_la_luz(self):
        from unittest.mock import Mock

        from jarvis_app import JarvisApp

        host = Mock()
        host._chained_orders.return_value = None
        host._direct_tool_for = lambda texto: JarvisApp._direct_tool_for(host, texto)
        pedido = JarvisApp._rutina_de_evento_con_ordenes(
            host, "cuando la cámara del frente detecte a alguien, prendé la luz de la cámara del frente")
        self.assertIsNotNone(pedido)
        self.assertEqual(pedido.trigger, "camera_detection")
        self.assertEqual(pedido.program, "frente")
        self.assertIn("camera_light", pedido.steps_json)


class JugandoTests(unittest.TestCase):
    def test_jugando_el_aviso_de_camara_va_al_celular_con_la_foto(self):
        from unittest.mock import Mock

        from jarvis_app import JarvisApp

        host = Mock(_game_quiet=True, _quiet_backlog=[])
        JarvisApp._announce(host, "Detecté una persona en la cámara del frente.", imagen=b"jpg", movil_jugando=True)
        host._quiet_message.assert_called_once_with("Detecté una persona en la cámara del frente.", aviso="info",
                                                    imagen=b"jpg")
        host2 = Mock(_game_quiet=True, _quiet_backlog=[])
        JarvisApp._announce(host2, "Otro aviso.")
        host2._quiet_message.assert_called_once_with("Otro aviso.")


if __name__ == "__main__":
    unittest.main()
