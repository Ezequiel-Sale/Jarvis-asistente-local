"""Horario de las descripciones de Frigate (2026-12-10): fuera del horario se pausan por el websocket de Frigate.
Sin red: la conexión es falsa."""

import datetime as dt
import json
import queue
import unittest
from unittest.mock import Mock, patch

import jarvis_frigate as F


def _leer_tramas(datos: bytes) -> list[dict]:
    """Desenmascara las tramas de texto que mandó el cliente."""
    mensajes, i = [], 0
    while i < len(datos):
        opcode, largo = datos[i] & 0x0F, datos[i + 1] & 0x7F
        i += 2
        if largo == 126:
            largo, i = int.from_bytes(datos[i:i + 2], "big"), i + 2
        mascara, i = datos[i:i + 4], i + 4
        carga = bytes(b ^ mascara[j % 4] for j, b in enumerate(datos[i:i + largo]))
        i += largo
        if opcode == 1:
            mensajes.append(json.loads(carga))
    return mensajes


class ConexionFalsa:
    def __init__(self, respuesta=b"HTTP/1.1 101 Switching Protocols\r\n\r\n"):
        self.respuesta, self.enviado = respuesta, b""

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def sendall(self, datos):
        self.enviado += datos

    def recv(self, _n):
        respuesta, self.respuesta = self.respuesta, b""
        return respuesta


class HorarioTests(unittest.TestCase):
    def test_en_horario(self):
        self.assertTrue(F.en_horario(dt.time(0, 0), "00:00", "07:00"))
        self.assertTrue(F.en_horario(dt.time(6, 59), "00:00", "07:00"))
        self.assertFalse(F.en_horario(dt.time(7, 0), "00:00", "07:00"))
        self.assertFalse(F.en_horario(dt.time(15, 0), "00:00", "07:00"))
        # Cruza la medianoche.
        self.assertTrue(F.en_horario(dt.time(23, 30), "22:00", "07:00"))
        self.assertTrue(F.en_horario(dt.time(3, 0), "22:00", "07:00"))
        self.assertFalse(F.en_horario(dt.time(12, 0), "22:00", "07:00"))
        self.assertTrue(F.en_horario(dt.time(12, 0), "08:00", "08:00"))  # todo el día

    def test_leer_hora(self):
        self.assertEqual(F.leer_hora("7:05"), (7, 5))
        self.assertEqual(F.leer_hora(" 23.59 "), (23, 59))
        for mala in ("24:00", "7", "07:60", "siete"):
            with self.assertRaisesRegex(ValueError, "no es una hora"):
                F.leer_hora(mala)

    def test_manda_una_orden_por_camara(self):
        conexion = ConexionFalsa()
        F.descripciones(False, ["frente", "salon"], conectar=lambda *_a, **_k: conexion)
        self.assertTrue(conexion.enviado.startswith(b"GET /ws HTTP/1.1"))
        tramas = conexion.enviado.split(b"\r\n\r\n", 1)[1]
        self.assertEqual(_leer_tramas(tramas), [{"topic": "frente/object_descriptions/set", "payload": "OFF"},
                                                {"topic": "salon/object_descriptions/set", "payload": "OFF"}])

    def test_sin_websocket_es_un_error(self):
        conexion = ConexionFalsa(b"HTTP/1.1 404 Not Found\r\n\r\n")
        with self.assertRaises(OSError):
            F.descripciones(True, ["frente"], conectar=lambda *_a, **_k: conexion)

    def test_trama_larga(self):
        datos = b"x" * 300
        self.assertEqual(F._trama_ws(datos, b"\0\0\0\0")[:4], bytes([0x81, 0xFE]) + (300).to_bytes(2, "big"))


class HiloInmediato:
    def __init__(self, target, **_):
        self.target = target

    def start(self):
        self.target()


class AppTests(unittest.TestCase):
    def _host(self, activo=True, horario="00:00-07:00"):
        import jarvis_app_camaras as C

        class Host(C.CamarasMixin):
            pass

        host = Host()
        host.root = Mock()
        host.events = queue.Queue()
        host._frigate_activo = lambda: activo
        host._camaras = lambda: Mock(camaras=[{"nombre": "GEOTEK 77"}, {"nombre": "GEOTEK 91"}])
        self.preferencias = {C.PREF_HORARIO_DESCRIPCIONES: horario}
        for parche in (patch.object(C.core, "obtener_preferencia", side_effect=self.preferencias.get),
                       patch.object(C.core, "guardar_preferencia", side_effect=self.preferencias.__setitem__),
                       patch.object(C.threading, "Thread", HiloInmediato),
                       patch.object(C.jarvis_frigate, "nombre_frigate", side_effect=lambda c: c["nombre"][-2:])):
            parche.start()
            self.addCleanup(parche.stop)
        return host, C

    def test_fuera_de_horario_las_pausa_una_sola_vez(self):
        host, C = self._host()
        with patch.object(C.jarvis_frigate, "descripciones") as enviar, \
                patch.object(C.jarvis_frigate, "en_horario", return_value=False):
            host._revisar_descripciones()
            host._revisar_descripciones()
        enviar.assert_called_once_with(False, ["77", "91"])
        self.assertEqual(host.root.after.call_args.args[0], C.REVISAR_DESCRIPCIONES_MS)

    def test_sin_frigate_no_manda_nada_y_reintenta(self):
        host, C = self._host(activo=False)
        with patch.object(C.jarvis_frigate, "descripciones") as enviar:
            host._revisar_descripciones()
        enviar.assert_not_called()
        host.root.after.assert_called_once()

    def test_si_falla_reintenta_al_minuto(self):
        host, C = self._host()
        with patch.object(C.jarvis_frigate, "descripciones", side_effect=[OSError("no"), None]) as enviar, \
                patch.object(C.jarvis_frigate, "en_horario", return_value=True):
            host._revisar_descripciones()
            host._revisar_descripciones()
        self.assertEqual(enviar.call_count, 2)
        self.assertTrue(host._descripciones_aplicadas)

    def test_guardar_horario(self):
        host, C = self._host()
        with patch.object(C.jarvis_frigate, "descripciones"):
            texto = host._guardar_horario_descripciones("22:00", "7:00")
        self.assertIn("22:00 a 07:00", texto)
        self.assertEqual(self.preferencias[C.PREF_HORARIO_DESCRIPCIONES], "22:00-07:00")
        self.assertEqual(host._horario_descripciones(), ("22:00", "07:00"))
        with self.assertRaises(ValueError):
            host._guardar_horario_descripciones("25:00", "07:00")
        self.preferencias[C.PREF_HORARIO_DESCRIPCIONES] = "basura"
        self.assertEqual(host._horario_descripciones(), F.HORARIO_DESCRIPCIONES)


if __name__ == "__main__":
    unittest.main()
