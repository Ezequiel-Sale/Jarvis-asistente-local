"""HOME LAB (2026-12-06): cortes de internet, velocidad y aparatos de la red. Sin red real."""

import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import jarvis_homelab as H

ARP = """
Interfaz: 10.0.0.101 --- 0x3
  Dirección de Internet          Dirección física      Tipo
  10.0.0.1              aa-bb-cc-00-00-01     dinámico
  10.0.0.77             aa-bb-cc-00-00-77     dinámico
  10.0.0.150            de-ad-be-ef-00-01     dinámico
  10.0.0.255            ff-ff-ff-ff-ff-ff     estático
  224.0.0.22            01-00-5e-00-00-16     estático
Interfaz: 172.20.0.1 --- 0x9
  172.20.0.5            aa-aa-aa-aa-aa-aa     dinámico
"""


class BaseTests(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.base = H.Base(Path(carpeta.name) / "homelab.db")

    def test_leer_arp_solo_la_red_de_casa(self):
        vistos = H.leer_arp(ARP, "10.0.0.")
        self.assertEqual(vistos, {"aa-bb-cc-00-00-01": "10.0.0.1", "aa-bb-cc-00-00-77": "10.0.0.77",
                                  "de-ad-be-ef-00-01": "10.0.0.150"})

    def test_primera_vez_todo_conocido_despues_avisa_lo_nuevo(self):
        nombres = {"10.0.0.1": "Router"}
        self.assertEqual(self.base.actualizar_aparatos({"aa-bb-cc-00-00-01": "10.0.0.1",
                                                        "aa-bb-cc-00-00-77": "10.0.0.77"}, nombres, 100.0), [])
        nuevos = self.base.actualizar_aparatos({"aa-bb-cc-00-00-01": "10.0.0.1", "de-ad-be-ef-00-01": "10.0.0.150"},
                                               nombres, 200.0)
        self.assertEqual([a.ip for a in nuevos], ["10.0.0.150"])
        self.assertEqual(self.base.actualizar_aparatos({"de-ad-be-ef-00-01": "10.0.0.150"}, nombres, 300.0), [])
        aparatos = {a.mac: a for a in self.base.aparatos()}
        self.assertEqual(aparatos["aa-bb-cc-00-00-01"].nombre, "Router")
        self.assertFalse(aparatos["de-ad-be-ef-00-01"].conocido)
        self.assertEqual(aparatos["de-ad-be-ef-00-01"].ultima, 300.0)

    def test_un_aparato_que_jarvis_ya_conoce_no_es_nuevo(self):
        self.base.actualizar_aparatos({"aa-bb-cc-00-00-01": "10.0.0.1"}, {}, 100.0)
        nuevos = self.base.actualizar_aparatos({"aa-bb-cc-00-00-77": "10.0.0.77"}, {"10.0.0.77": "Cámara del frente"})
        self.assertEqual(nuevos, [])

    def test_nombre_por_mac_en_cualquier_formato(self):
        self.base.actualizar_aparatos({"aa-bb-cc-00-00-01": "10.0.0.1"}, {}, 100.0)
        self.base.actualizar_aparatos({"aa-bb-cc-00-01-00": "10.0.0.100"}, {}, 200.0)  # visto sin nombre
        self.base.actualizar_aparatos({"aa-bb-cc-00-01-00": "10.0.0.100"}, {"AA:BB:CC:00:01:00": "Tele"}, 300.0)
        tele = next(a for a in self.base.aparatos() if a.mac == "aa-bb-cc-00-01-00")
        self.assertEqual(tele.nombre, "Tele")

    def test_la_tele_se_reconoce_solo_por_su_mac(self):
        """2026-12-26: el enchufe, un foco y el celular figuraban como «Tele» por haber tomado una IP que fue de ella."""
        from types import SimpleNamespace

        from jarvis_app import JarvisApp

        tele, enchufe, celular, pc_wifi = "aa-bb-cc-00-01-00", "00-bb-cc-00-01-01", "02-bb-cc-00-01-02", "00-bb-cc-00-01-03"
        self.base.actualizar_aparatos({tele: "10.0.0.4", enchufe: "10.0.0.5", celular: "10.0.0.6", pc_wifi: "10.0.0.7"},
                                      {"10.0.0.4": "Tele", "10.0.0.5": "Tele", "10.0.0.6": "Tele"}, 100.0,
                                      {celular: ("MI-PC", ""), pc_wifi: ("MI-PC", "")})
        self.assertEqual(self.base.limpiar_nombres_por_ip([], "mi-pc"), [])  # sin saber cuál es la tele, nada
        self.assertCountEqual(self.base.limpiar_nombres_por_ip(["AA:BB:CC:00:01:00"], "mi-pc"), [enchufe, celular])
        self.assertEqual({a.mac: (a.nombre, a.descubierto) for a in self.base.aparatos()},
                         {tele: ("Tele", ""), enchufe: ("", ""), celular: ("", ""), pc_wifi: ("", "MI-PC")})
        self.base.nombrar(enchufe, "Tele")  # si lo pone el usuario, se respeta
        self.assertEqual(self.base.limpiar_nombres_por_ip(["AA:BB:CC:00:01:00"], "mi-pc"), [])
        app = SimpleNamespace(tv=SimpleNamespace(macs=lambda: ["AA:BB:CC:00:01:00"], estado=SimpleNamespace(host="10.0.0.5")),
                              _camaras=lambda: SimpleNamespace(camaras=[]))
        with patch.object(H, "ip_local", return_value=None):
            self.assertEqual(JarvisApp._nombres_de_la_red(app), {"AA:BB:CC:00:01:00": "Tele"})

    def test_nombrar_conocer_y_olvidar(self):
        self.base.actualizar_aparatos({"aa-bb-cc-00-00-01": "10.0.0.1"}, {}, 100.0)
        self.base.actualizar_aparatos({"de-ad-be-ef-00-01": "10.0.0.150"}, {}, 200.0)
        self.base.nombrar("de-ad-be-ef-00-01", "Celular de Eze")
        aparato = next(a for a in self.base.aparatos() if a.mac == "de-ad-be-ef-00-01")
        self.assertEqual((aparato.nombre, aparato.conocido), ("Celular de Eze", True))
        self.base.olvidar("de-ad-be-ef-00-01")
        self.assertEqual(len(self.base.aparatos()), 1)

    def test_cortes_de_internet(self):
        self.base.registrar_corte(1000.0)
        self.base.registrar_corte(1010.0)  # sigue el mismo corte
        self.assertEqual(self.base.registrar_vuelta(1300.0), 300.0)
        self.assertIsNone(self.base.registrar_vuelta(1400.0))
        texto = H.resumen_cortes(self.base.cortes(0), 2000.0)
        self.assertIn("se cortó 1 vez, 5 min en total", texto)
        self.base.registrar_corte(1900.0)
        self.assertIn("Ahora no hay internet (desde hace 2 min)", H.resumen_cortes(self.base.cortes(0), 2000.0))
        self.assertEqual(H.resumen_cortes([], 0), "Internet no se cortó en los últimos 7 días.")

    def test_mac_aleatoria(self):
        self.assertTrue(H.Aparato("da-11-22-33-44-55", "10.0.0.5", "", 0, 0, False).aleatoria)
        self.assertFalse(H.Aparato("d8-11-22-33-44-55", "10.0.0.5", "", 0, 0, False).aleatoria)
        self.assertIn("privacidad de wifi", H.describir_aparato(H.Aparato("da-11-22-33-44-55", "10.0.0.5", "", 0, 0, False)))


class VigilanteTests(unittest.TestCase):
    def test_publica_los_nuevos(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        base = H.Base(Path(carpeta.name) / "h.db")
        base.actualizar_aparatos({"aa": "10.0.0.1"}, {}, 1.0)
        eventos = []
        escaneos = iter([{"aa": "10.0.0.1", "bb": "10.0.0.9"}, {}])
        v = H.VigilanteAparatos(base, eventos.append, lambda: {}, escanear_=lambda: next(escaneos))
        v.revisar()
        self.assertEqual([(e[0], e[1].ip) for e in eventos], [("red_aparato_nuevo", "10.0.0.9")])
        self.assertEqual(v.revisar(), [])  # un escaneo vacío (sin red) no cambia nada


class VelocidadTests(unittest.TestCase):
    def test_mide_bajada_subida_y_latencia(self):
        reloj = iter([0, 0.02, 1, 1.01, 2, 2.03, 10, 12, 20, 24])

        class Respuesta(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def abrir(pedido, timeout=0):
            if "bytes=0" in pedido.full_url:
                return Respuesta(b"")
            if "__down" in pedido.full_url:
                return Respuesta(b"x" * 1000)
            return Respuesta(b"ok")

        with patch.object(H, "BAJADA_BYTES", 1000), patch.object(H, "SUBIDA_BYTES", 500):
            bajada, subida, latencia = H.medir_velocidad(abrir=abrir, reloj=lambda: next(reloj))
        self.assertAlmostEqual(latencia, 10.0)
        self.assertAlmostEqual(bajada, 1000 * 8 / 2 / 1_000_000)
        self.assertAlmostEqual(subida, 500 * 8 / 4 / 1_000_000)
        self.assertEqual(H.texto_velocidad(95.4, 20.2, 12.4), "Bajada 95 Mbit/s, subida 20 Mbit/s, latencia 12 ms.")


class FrasesTests(unittest.TestCase):
    def test_frases(self):
        self.assertEqual(H.detectar("¿Qué velocidad tiene internet?"), ("internet_speed", {}))
        self.assertEqual(H.detectar("hacé un test de velocidad"), ("internet_speed", {}))
        self.assertEqual(H.detectar("¿qué aparatos hay conectados a la red?"), ("network_devices", {}))
        self.assertEqual(H.detectar("¿cuántas veces se cortó internet esta semana?"), ("network_status", {}))
        self.assertEqual(H.detectar("¿cómo está la red?"), ("network_status", {}))
        for otra in ("abrí internet", "buscá en internet el clima", "activá el wifi"):
            self.assertIsNone(H.detectar(otra), otra)

    def test_navegar_a_la_seccion(self):
        from jarvis_commands import detectar_navegacion

        self.assertEqual(detectar_navegacion("abrí la sección red"), "red")


class CelularTests(unittest.TestCase):
    def test_estado_y_medir(self):
        import queue

        import jarvis_mobile as m
        from test_movil import _pedir, _vincular

        guardado = {}
        estado = {"internet": True, "outages": "", "speed": "", "devices": []}
        servidor = m.ServidorMovil(queue.Queue(), m.Vinculacion(guardado.get, guardado.__setitem__),
                                   red=(lambda: estado, lambda: "Bajada 95 Mbit/s."))
        token = _vincular(servidor)
        self.assertEqual(_pedir(servidor, "GET", "/api/network", None, token), (200, estado))
        codigo, datos = _pedir(servidor, "POST", "/api/network/speed", {}, token)
        self.assertEqual((codigo, datos["text"]), (200, "Bajada 95 Mbit/s."))
        self.assertEqual(_pedir(servidor, "GET", "/api/network", None, None)[0], 401)


class AppTests(unittest.TestCase):
    def test_cortes_desde_los_disparadores(self):
        from jarvis_app import JarvisApp

        host = Mock()
        base = host.__dict__["homelab"] = Mock()
        JarvisApp._registrar_internet(host, "sin_internet")
        JarvisApp._registrar_internet(host, "con_internet")
        base.registrar_corte.assert_called_once()
        base.registrar_vuelta.assert_called_once()

    def test_velocidad_se_guarda(self):
        from jarvis_app import JarvisApp

        host = Mock()
        base = host.__dict__["homelab"] = Mock()
        with patch.object(H, "medir_velocidad", return_value=(95.0, 20.0, 12.0)):
            texto = JarvisApp._tool_internet_speed(host)
        base.guardar_velocidad.assert_called_once_with(95.0, 20.0, 12.0)
        self.assertEqual(texto, "Bajada 95 Mbit/s, subida 20 Mbit/s, latencia 12 ms.")


if __name__ == "__main__":
    unittest.main()
