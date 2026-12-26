"""El segundo router (2026-12-26): cuándo se cae, a quién arrastra y por qué parece ser. Sin red real."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import jarvis_cortes as C
import jarvis_homelab as H
import jarvis_router2 as R

CABLE = C.Placa("cable", "10.0.0.50", "10.0.0.1")
CAMARAS = [("Cámara del frente", "10.0.0.77"), ("Cámara del salón", "10.0.0.91")]
MAC, IP = "02-00-00-00-00-02", "10.0.0.100"


class Casa:
    """Una red de mentira: ``muertos`` son las IP que no contestan."""

    def __init__(self, base):
        self.ahora = 1_000_000.0
        base.actualizar_aparatos({"02-00-00-00-00-01": "10.0.0.1", MAC: IP}, {"10.0.0.1": "Router"}, self.ahora,
                                 {"02-00-00-00-00-01": ("", "TP-Link"), MAC: ("", "TP-Link")})
        self.muertos: set[str] = set()
        self.principal, self.placas, self.avisos, self.escanear = True, [CABLE], [], Mock()
        self.macs = {}
        self.vigia = R.VigilanteRouter2(
            base, self.avisos.append, lambda: CAMARAS, escanear=self.escanear, placas=lambda: list(self.placas),
            principal=lambda ip, router: self.principal, eco=lambda ip, origen: ip not in self.muertos,
            mac=lambda ip: self.macs.get(ip, MAC), pagina=lambda ip: True, reloj=lambda: self.ahora)

    def caer(self):
        self.muertos = {IP, *(ip for _n, ip in CAMARAS)}

    def pasar(self, segundos, cada=3.0):
        for _ in range(int(segundos / cada)):
            self.ahora += cada
            self.vigia.revisar()


class VigilanteTests(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.base = H.Base(Path(carpeta.name) / "homelab.db")
        self.casa = Casa(self.base)

    def filas(self):
        return self.base.cortes_detallados(0)

    def test_se_reconoce_solo_y_queda_con_nombre(self):
        self.casa.pasar(3)
        self.assertTrue(self.casa.vigia.anda)
        self.assertEqual({a.mac: a.nombre for a in self.base.aparatos()}[MAC], "Segundo router")
        self.assertEqual((self.filas(), self.casa.avisos), ([], []))

    def test_volvio_junto_con_las_camaras_es_el_cable(self):
        self.casa.pasar(9)
        self.casa.caer()
        self.casa.pasar(21)
        self.assertEqual(self.casa.avisos, [])  # todavía no llega a los 30 s
        self.casa.pasar(21)
        self.assertFalse(self.casa.vigia.anda)
        self.assertIn("Se cayó el segundo router", self.casa.avisos[0])
        self.assertIn("Cámara del frente y Cámara del salón", self.casa.avisos[0])
        self.casa.pasar(198)
        self.assertEqual(len(self.casa.avisos), 1)
        self.casa.muertos = set()
        self.casa.pasar(6)
        inicio, fin, donde, conexiones, _programa, causa = self.filas()[0]
        self.assertEqual((donde, conexiones, causa), ("router2", "Cámara del frente y Cámara del salón", R.ENLACE))
        self.assertEqual(fin - inicio, 240.0)
        self.assertEqual(len(self.casa.avisos), 2)
        self.assertIn("Volvió el segundo router después de 4 min", self.casa.avisos[1])
        self.assertIn("parece el cable", self.casa.avisos[1])
        self.assertEqual(self.base.cortes(0), [])  # internet no se cortó

    def test_las_camaras_tardan_mas_es_un_reinicio(self):
        self.casa.pasar(3)
        self.casa.caer()
        self.casa.pasar(60)
        self.casa.muertos.discard(IP)
        self.casa.pasar(24)
        self.assertEqual(len(self.casa.avisos), 1)  # espera a las cámaras para decir por qué
        self.casa.muertos = set()
        self.casa.pasar(3)
        self.assertEqual(self.filas()[0][5], R.REINICIO)
        self.assertIn("reinicio", self.casa.avisos[1])

    def test_si_las_camaras_no_vuelven_avisa_igual_sin_causa(self):
        self.casa.pasar(3)
        self.casa.caer()
        self.casa.pasar(60)
        self.casa.muertos.discard(IP)
        self.casa.pasar(120)
        self.assertEqual((len(self.casa.avisos), self.filas()[0][5]), (2, ""))

    def test_una_caida_corta_se_anota_sin_avisar(self):
        self.casa.pasar(3)
        self.casa.caer()
        self.casa.pasar(12)
        self.casa.muertos = set()
        self.casa.pasar(6)
        self.assertEqual((len(self.filas()), self.casa.avisos), (1, []))

    def test_un_eco_perdido_no_es_una_caida(self):
        self.casa.pasar(3)
        self.casa.caer()
        self.casa.pasar(3)
        self.casa.muertos = set()
        self.casa.pasar(9)
        self.assertEqual(self.filas(), [])

    def test_la_pc_sin_red_no_culpa_al_segundo_router(self):
        self.casa.pasar(3)
        self.casa.caer()
        self.casa.principal = False
        self.casa.pasar(90)
        self.casa.placas = []
        self.casa.pasar(90)
        self.assertEqual((self.filas(), self.casa.avisos), ([], []))

    def test_no_repite_el_aviso_si_se_cae_seguido(self):
        for _ in range(3):
            self.casa.caer()
            self.casa.pasar(60)
            self.casa.muertos = set()
            self.casa.pasar(30)
        self.assertEqual((len(self.filas()), len(self.casa.avisos)), (3, 2))  # la primera: cayó y volvió

    def test_volvio_con_otra_ip(self):
        self.casa.pasar(3)
        self.casa.macs[IP] = "02-00-00-00-00-99"  # su IP la tiene ahora otro aparato
        self.casa.pasar(75)
        self.casa.escanear.assert_called_once()
        self.base.actualizar_aparatos({MAC: "10.0.0.103"}, {}, self.casa.ahora)
        self.casa.pasar(6)
        self.assertTrue(self.casa.vigia.anda)

    def test_suspender_la_pc_no_alarga_la_caida(self):
        self.casa.pasar(3)
        self.casa.caer()
        self.casa.pasar(60)
        self.casa.muertos = set()
        self.casa.pasar(8 * 3600, cada=8 * 3600)
        self.assertLess(self.filas()[0][1] - self.filas()[0][0], 61)


class ElegirTests(unittest.TestCase):
    @staticmethod
    def aparato(ip, nombre="", fabricante="", ultima=1000.0):
        return H.Aparato(f"02-{ip}", ip, nombre, 0.0, ultima, True, "", fabricante)

    def elegir(self, *aparatos, pagina=lambda ip: True):
        elegido = R.elegir([self.aparato("10.0.0.1", "Router", "TP-Link"), *aparatos], "10.0.0.1", 1000.0, pagina)
        return elegido.ip if elegido else None

    def test_cual_es(self):
        a = self.aparato
        self.assertIsNone(self.elegir())
        self.assertEqual(self.elegir(a("10.0.0.5", "", "TP-Link")), "10.0.0.5")
        self.assertIsNone(self.elegir(a("10.0.0.5", "", "TP-Link"), a("10.0.0.6", "", "Tenda")))  # no adivina
        self.assertIsNone(self.elegir(a("10.0.0.5", "", "TP-Link"), pagina=lambda ip: False))  # un enchufe
        self.assertIsNone(self.elegir(a("10.0.0.5", "Enchufe del living", "TP-Link")))
        self.assertEqual(self.elegir(a("10.0.0.5", "", "TP-Link"), a("10.0.0.6", "Repetidor del patio")), "10.0.0.6")
        self.assertIsNone(self.elegir(a("10.0.0.5", "Segundo router", ultima=1000.0 - 8 * 86400)))


class TextosTests(unittest.TestCase):
    CAIDA = (1000.0, 1240.0, "router2", "Cámara del frente", "", R.ENLACE)

    def test_describir_y_resumir(self):
        detalle = C.describir(self.CAIDA)[1]
        self.assertTrue(detalle.startswith("El segundo router no contestaba · cayeron con él: Cámara del frente · volvió junto"), detalle)
        self.assertEqual(R.resumen([], None), "")
        self.assertIn("No anoté caídas", R.resumen([], True))
        texto = R.resumen([self.CAIDA, (900.0, 960.0, "router", "", "", "")], True)
        self.assertTrue(texto.startswith("El segundo router anda. Se cayó 1 vez en los últimos 7 días, 4 min en total"), texto)

    def test_la_consulta_y_el_celular_lo_cuentan_aparte(self):
        import types

        from jarvis_app import JarvisApp

        host = Mock()
        host.__dict__["homelab_router2"] = Mock(anda=False)
        base = host.__dict__["homelab"] = Mock()
        base.cortes.return_value = base.velocidades.return_value = base.aparatos.return_value = []
        base.cortes_detallados.return_value = [self.CAIDA]
        host._hay_internet.return_value = True
        host._resumen_router2 = types.MethodType(JarvisApp._resumen_router2, host)
        for texto in (JarvisApp._tool_network_status(host), JarvisApp._network_for_mobile(host)["outages"]):
            self.assertIn("Internet no se cortó", texto)
            self.assertIn("El segundo router no contesta. Se cayó 1 vez", texto)
            self.assertNotIn("Dónde falló", texto)


if __name__ == "__main__":
    unittest.main()
