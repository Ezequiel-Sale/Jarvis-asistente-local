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


if __name__ == "__main__":
    unittest.main()
