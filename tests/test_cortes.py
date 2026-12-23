"""Cortes cortos de la red (2026-12-23): dónde falla y cuánto dura. Sin red real."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import jarvis_cortes as C
import jarvis_homelab as H

CABLE = C.Placa("cable", "10.0.0.50", "10.0.0.1")
WIFI = C.Placa("Wi-Fi", "10.0.0.51", "10.0.0.1")
RUTAS = """
Rutas activas:
Destino de red        Máscara de red   Puerta de enlace   Interfaz  Métrica
          0.0.0.0          0.0.0.0         10.0.0.1       10.0.0.50     36
          0.0.0.0          0.0.0.0         10.0.0.1       10.0.0.51     36
          0.0.0.0          0.0.0.0       100.64.0.1      100.64.0.9      5
Rutas persistentes:
          0.0.0.0          0.0.0.0         10.0.0.1  Predeterminada
"""


class Red:
    """Una red de mentira: cada parte se corta y se arregla desde el test."""

    def __init__(self, base, placas=(CABLE, WIFI)):
        self.ahora = 1000.0
        self.placas = list(placas)
        self.sin_internet: set[str] = set()
        self.router = self.vecino = self.dns = True
        self.programa = Mock(return_value="steam (120 de 340 puertos UDP)")
        self.avisos = Mock(return_value="")
        self.vigia = C.VigilanteCortes(
            base, lambda: ["10.0.0.1", "10.0.0.50", "10.0.0.77"], placas=lambda: list(self.placas),
            internet=lambda ip: ip not in self.sin_internet, dns=lambda ip, router: self.dns,
            router=lambda ip, router: self.router, eco=self._eco, programa=self.programa, avisos=self.avisos,
            reloj=lambda: self.ahora)
        self.ecos = []

    def _eco(self, destino, origen):
        self.ecos.append(destino)
        return self.vecino

    def cortar(self, *ips):
        self.sin_internet = set(ips or ("10.0.0.50", "10.0.0.51"))

    def pasar(self, veces=1, cada=3.0):
        for _ in range(veces):
            self.ahora += cada
            self.vigia.revisar()


class VigilanteTests(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.base = H.Base(Path(carpeta.name) / "homelab.db")
        self.red = Red(self.base)

    def filas(self):
        return self.base.cortes_detallados(0)

    def test_sin_fallas_no_anota_nada_ni_busca_culpables(self):
        self.red.pasar(20)
        self.assertEqual(self.filas(), [])
        self.assertTrue(self.red.vigia.hay_internet)
        self.red.programa.assert_not_called()
        self.assertEqual(self.red.ecos, [])

    def test_una_sola_lectura_mala_no_es_un_corte(self):
        self.red.pasar()
        self.red.cortar()
        self.red.pasar()
        self.red.sin_internet = set()
        self.red.pasar(3)
        self.assertEqual(self.filas(), [])

    def test_router_trabado(self):
        self.red.pasar()
        self.red.cortar()
        self.red.router = False
        self.red.avisos.return_value = "IP repetida"
        self.red.pasar(5)
        self.assertFalse(self.red.vigia.hay_internet)
        inicio, fin, donde, conexiones, programa, _ = self.filas()[0]
        self.assertEqual((inicio, fin, donde, conexiones), (1006.0, None, "router", "Wi-Fi y cable"))
        self.assertIn("steam", programa)
        self.assertEqual(set(self.red.ecos), {"10.0.0.77"})  # ni el router ni esta PC cuentan como vecinos
        self.red.sin_internet = set()
        self.red.pasar()
        self.assertEqual(len(self.filas()), 1)
        self.assertEqual((self.filas()[0][1], self.filas()[0][5]), (1021.0, "IP repetida"))
        self.assertTrue(self.red.vigia.hay_internet)

    def test_donde_falla(self):
        casos = (((True, True), "internet"), ((False, True), "router"), ((False, False), "red"))
        for (router, vecino), esperado in casos:
            with self.subTest(esperado):
                self.red.cortar()
                self.red.router, self.red.vecino = router, vecino
                self.red.pasar(2)
                self.assertEqual(self.filas()[0][2], esperado)
                self.red.sin_internet = set()
                self.red.pasar()

    def test_falla_solo_el_cable_y_no_cuenta_como_quedarse_sin_internet(self):
        self.red.cortar("10.0.0.50")
        self.red.pasar(3)
        self.assertEqual(self.filas()[0][2:4], ("placa", "cable"))
        self.assertTrue(self.red.vigia.hay_internet)
        self.assertEqual(self.base.cortes(0), [])

    def test_guarda_lo_peor_que_se_vio(self):
        self.red.cortar("10.0.0.50")
        self.red.pasar(2)
        self.red.cortar()
        self.red.router = False
        self.red.pasar()
        self.red.router = True
        self.red.pasar()
        self.assertEqual(self.filas()[0][2:4], ("router", "Wi-Fi y cable"))

    def test_dns_solo_cuenta_si_alguna_vez_anduvo(self):
        self.red.dns = False
        self.red.pasar(4)
        self.assertEqual(self.filas(), [])
        self.red.dns = True
        self.red.pasar()
        self.red.dns = False
        self.red.pasar(2)
        self.assertEqual(self.filas()[0][2], "dns")

    def test_sin_ninguna_placa(self):
        self.red.placas = []
        self.red.pasar(2)
        self.assertEqual(self.filas()[0][2], "red")

    def test_suspender_la_pc_no_alarga_el_corte(self):
        self.red.cortar()
        self.red.pasar(3)
        self.red.sin_internet = set()
        self.red.pasar(1, cada=8 * 3600)
        self.assertEqual(self.filas()[0][:2], (1003.0, 1009.0))

    def test_un_corte_abierto_se_cierra_al_arrancar(self):
        self.red.cortar()
        self.red.pasar(4)
        self.assertIsNone(self.filas()[0][1])
        self.base.cerrar_cortes_abiertos()
        self.assertEqual(self.filas()[0][1], 1012.0)

    def test_si_falla_la_busqueda_del_programa_igual_se_anota(self):
        self.red.programa.side_effect = OSError
        self.red.avisos.side_effect = OSError
        self.red.cortar()
        self.red.pasar(2)
        self.red.sin_internet = set()
        self.red.pasar()
        self.assertIsNotNone(self.filas()[0][1])


class LecturasTests(unittest.TestCase):
    def test_placas_de_route_print(self):
        nombres = {"10.0.0.50": "Ethernet", "10.0.0.51": "Wi-Fi"}
        self.assertEqual(C.leer_rutas(RUTAS, nombres), [CABLE, WIFI])

    def test_avisos_de_windows(self):
        self.assertEqual(C.leer_avisos("<EventID Qualifiers='49152'>4199</EventID><EventID>4266</EventID>"),
                         "IP repetida, la PC se quedó sin puertos")
        self.assertEqual(C.leer_avisos(""), "")

    def test_router_que_rechaza_la_conexion_esta_vivo(self):
        with patch.object(C, "ping", return_value=False), patch.object(C.socket, "create_connection") as abrir:
            abrir.side_effect = ConnectionRefusedError
            self.assertTrue(C.router_responde("10.0.0.50", "10.0.0.1"))
            abrir.side_effect = TimeoutError
            self.assertFalse(C.router_responde("10.0.0.50", "10.0.0.1"))


class TextosYAppTests(unittest.TestCase):
    CORTE = (1000.0, 1060.0, "router", "cable", "steam (120 de 340 puertos UDP)", "IP repetida")

    def test_describir_y_resumir(self):
        titulo, detalle = C.describir(self.CORTE)
        self.assertTrue(titulo.endswith("· 60 s"), titulo)
        for parte in ("El router no contestaba", "falló: cable", "IP repetida", "steam"):
            self.assertIn(parte, detalle)
        self.assertTrue(C.describir((1000.0, None, "", "", "", ""))[0].endswith("sigue ahora"))
        self.assertIn("2 veces el router", C.resumen_causas([self.CORTE, self.CORTE]))
        self.assertEqual(C.resumen_causas([]), "")

    def test_estado_de_la_red_cuenta_las_causas(self):
        from jarvis_app import JarvisApp

        host = Mock()
        base = host.__dict__["homelab"] = Mock()
        base.cortes.return_value = [(1000.0, 1060.0)]
        base.cortes_detallados.return_value = [self.CORTE]
        base.velocidades.return_value = base.aparatos.return_value = []
        host._hay_internet.return_value = True
        texto = JarvisApp._tool_network_status(host)
        self.assertIn("Internet anda.", texto)
        self.assertIn("1 vez el router no contestaba", texto)

    def test_con_la_vigilancia_los_disparadores_no_anotan(self):
        from jarvis_app import JarvisApp

        host = Mock()
        base = host.__dict__["homelab"] = Mock()
        host.__dict__["homelab_cortes"] = Mock(hay_internet=False)
        JarvisApp._registrar_internet(host, "sin_internet")
        base.registrar_corte.assert_not_called()
        self.assertFalse(JarvisApp._hay_internet(host))

    def test_frases(self):
        for frase in ("¿por qué se corta internet?", "mostrame los cortes de la red", "decime los cortes de internet"):
            self.assertEqual(H.detectar(frase), ("network_status", {}), frase)


if __name__ == "__main__":
    unittest.main()
