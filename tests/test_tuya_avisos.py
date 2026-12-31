"""Los avisos con los que un foco dice su IP (2026-12-31). Sin red: los paquetes van por 127.0.0.1 a un puerto cualquiera."""

import json
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import tinytuya

import jarvis_enchufes
import jarvis_focos
import jarvis_tuya_avisos as avisos


def paquete(aparato_id, ip):
    return tinytuya.encrypt(json.dumps({"gwId": aparato_id, "ip": ip, "version": "3.5"}).encode(), tinytuya.udpkey)


class AvisosTests(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.focos, self.enchufes = Path(carpeta.name) / "focos.json", Path(carpeta.name) / "enchufes.json"
        for modulo, archivo in ((jarvis_focos, self.focos), (jarvis_enchufes, self.enchufes)):
            parche = patch.object(modulo, "ruta", return_value=archivo)
            parche.start()
            self.addCleanup(parche.stop)
        jarvis_focos.guardar([jarvis_focos.Foco("PC", "f1", "10.0.0.5", "k", "3.5"), jarvis_focos.Foco("Techo", "f2", "10.0.0.6", "k", "3.5")])
        jarvis_enchufes.guardar([jarvis_enchufes.Enchufe("Tele", "e1", "10.0.0.7", "k", "3.4")])
        self.avisos = avisos.Avisos()
        for modulo in (jarvis_focos, jarvis_enchufes):
            parche = patch.object(modulo, "AVISOS", self.avisos)
            parche.start()
            self.addCleanup(parche.stop)
        parche = patch.object(avisos, "AVISOS", self.avisos)
        parche.start()
        self.addCleanup(parche.stop)
        self.addCleanup(jarvis_focos.buscar_de_nuevo)

    def test_un_foco_que_cambio_de_ip_se_guarda_apenas_avisa(self):
        jarvis_focos.anotar_callado("f1", True)
        self.avisos.anotar(paquete("f1", "10.0.0.30"), "10.0.0.30")
        self.assertEqual({f.nombre: f.ip for f in jarvis_focos.cargar()}, {"PC": "10.0.0.30", "Techo": "10.0.0.6"})
        self.assertFalse(jarvis_focos.callado("f1"))  # no hay que esperar 5 minutos para volver a hablarle
        self.avisos.anotar(paquete("e1", "10.0.0.31"), "10.0.0.31")
        self.assertEqual(jarvis_enchufes.cargar()[0].ip, "10.0.0.31")
        self.assertEqual(jarvis_focos.cargar()[0].clave, "k")

    def test_no_escribe_si_no_cambio(self):
        with patch.object(jarvis_focos, "guardar") as guardar:
            for _ in range(3):
                self.avisos.anotar(paquete("f1", "10.0.0.5"), "10.0.0.5")
                self.avisos.anotar(paquete("de-otro", "10.0.0.40"), "10.0.0.40")
        guardar.assert_not_called()

    def test_lo_que_no_es_un_aviso_no_cambia_nada(self):
        for datos, desde in ((b"", "10.0.0.9"), (b"hola", "10.0.0.9"), (b"\x00\x00\x55\xaa" * 8, "10.0.0.9"), (b"[1]", "10.0.0.9"),
                             (tinytuya.encrypt(b"[1, 2]", tinytuya.udpkey), "10.0.0.9"), (tinytuya.encrypt(b'{"gwId": 3}', tinytuya.udpkey), "10.0.0.9"),
                             (paquete("f1", "10.0.0.66"), "10.0.0.9")):  # dice una IP y viene de otra
            self.avisos.anotar(datos, desde)
        self.assertEqual(jarvis_focos.cargar()[0].ip, "10.0.0.5")
        self.assertIsNone(self.avisos.ip_de("f1"))

    def test_la_orden_va_a_la_ip_avisada_sin_recorrer_la_red(self):
        """2026-12-31: el foco «PC» no respondía desde Jarvis y sí desde la app."""
        viejo = jarvis_focos.cargar()[0]  # cargado antes del aviso
        self.avisos.anotar(paquete("f1", "10.0.0.30"), "10.0.0.30")
        hablados = []

        class Falso:
            def __init__(self, foco):
                self.ip = foco.ip

            def status(self):
                hablados.append(self.ip)
                return {"dps": {"20": True}} if self.ip == "10.0.0.30" else {"Error": "Network Error: Device Unreachable"}

        with patch.object(jarvis_focos, "_dispositivo", side_effect=Falso), \
                patch.object(jarvis_focos, "buscar_en_la_red", side_effect=AssertionError("no hace falta buscarlo")):
            self.assertEqual(jarvis_focos._con_reintento(viejo, lambda d: d.status()), {"dps": {"20": True}})
        self.assertEqual(hablados, ["10.0.0.30"])

    def test_si_avisa_mientras_se_le_habla_a_la_vieja_tampoco_se_recorre(self):
        with patch.object(jarvis_focos, "ESPERA_REINTENTO_S", 0), \
                patch.object(jarvis_focos, "buscar_en_la_red", side_effect=AssertionError("no hace falta buscarlo")):
            def hablar(dispositivo):
                if dispositivo == "10.0.0.30":
                    return {"dps": {}}
                self.avisos.anotar(paquete("f1", "10.0.0.30"), "10.0.0.30")
                raise OSError("no contesta")

            with patch.object(jarvis_focos, "_dispositivo", side_effect=lambda foco: foco.ip):
                self.assertEqual(jarvis_focos._con_reintento(jarvis_focos.cargar()[0], hablar), {"dps": {}})

    def test_un_aviso_viejo_no_vale(self):
        self.avisos.anotar(paquete("f1", "10.0.0.30"), "10.0.0.30")
        self.assertEqual(self.avisos.ip_de("f1"), "10.0.0.30")
        with patch.object(avisos.time, "monotonic", return_value=time.monotonic() + avisos.VIGENTE_S + 1):
            self.assertIsNone(self.avisos.ip_de("f1"))
        foco = jarvis_focos.Foco("Techo", "f2", "10.0.0.6", "k")
        avisos.al_dia(foco)
        self.assertEqual(foco.ip, "10.0.0.6")

    def test_escucha_de_verdad_y_suelta_los_puertos_en_pausa(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as libre:
            libre.bind(("127.0.0.1", 0))
            puerto = libre.getsockname()[1]
        with patch.object(avisos, "PUERTOS", (puerto,)), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as foco:
            def llega(aparato_id):
                hasta = time.monotonic() + 30
                while self.avisos.ip_de(aparato_id) is None and time.monotonic() < hasta:
                    foco.sendto(b"basura", ("127.0.0.1", puerto))
                    foco.sendto(paquete(aparato_id, "127.0.0.1"), ("127.0.0.1", puerto))
                    time.sleep(0.05)
                return self.avisos.ip_de(aparato_id)

            self.avisos.vigilar()
            hilo = self.avisos._hilo
            self.addCleanup(hilo.join, 30)
            self.addCleanup(self.avisos.apagar)
            self.assertEqual(llega("f1"), "127.0.0.1")
            with self.avisos.en_pausa(), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as otro:
                otro.bind(("", puerto))  # sin compartir: solo se puede si de verdad lo soltó
            self.assertEqual(llega("f2"), "127.0.0.1")
            self.avisos.vigilar()
            self.assertIs(self.avisos._hilo, hilo)  # uno solo
            self.avisos.apagar()
            hilo.join(30)
            self.assertFalse(hilo.is_alive())

    def test_con_los_puertos_tomados_no_molesta(self):
        with patch.object(avisos.Avisos, "_escuchar", side_effect=OSError("tomado")), patch.object(avisos, "REINTENTO_S", 0.01), \
                self.assertLogs(level="WARNING") as registro:
            parar = threading.Event()
            threading.Timer(0.3, parar.set).start()
            self.avisos._correr(parar)
        self.assertEqual(len(registro.output), 1)


if __name__ == "__main__":
    unittest.main()
