"""Nombres y fabricantes de los aparatos de la red (2026-12-07). Sin red real."""

import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import jarvis_homelab as H
import jarvis_identificar as I

OUI = ("# Lista de prueba con el formato de «manuf» de Wireshark\n"
       + "".join(f"{n >> 16:02X}:{(n >> 8) & 255:02X}:{n & 255:02X}\tRelleno\tRelleno {n}\n" for n in range(1200))
       + "A4:00:01\tSamsungElec\tSamsung Electronics Co.,Ltd\n"
       + "C4:E9:84         \tTpLinkTechno\tTP-LINK TECHNOLOGIES CO.,LTD.\n"
       + "70:B3:D5:00:00/36\tChico\tBloque Chico SA\n"
       + "70:B3:D6\tSoloCorto\n")


def _respuesta_ptr(ip: str, objetivo: str) -> bytes:
    """Respuesta DNS con la pregunta y un PTR comprimido («objetivo» + puntero a «local»)."""
    pregunta = I.consulta_ptr(ip)[12:]
    cabecera = struct.pack(">HHHHHH", 0x4A52, 0x8400, 1, 1, 0, 0)
    etiqueta, _, _dominio = objetivo.partition(".")
    # «local» va escrito una vez en un registro previo ficticio: lo ponemos dentro del rdata y apuntamos a él.
    rdata = bytes([len(etiqueta)]) + etiqueta.encode() + b"\x05local\x00"
    respuesta = b"\xc0\x0c" + struct.pack(">HHIH", 12, 1, 120, len(rdata)) + rdata
    return cabecera + pregunta + respuesta


class NombresTests(unittest.TestCase):
    def test_nombre_util(self):
        self.assertEqual(I.nombre_util("iPhone-de-Ana.local."), "iPhone-de-Ana")
        self.assertEqual(I.nombre_util("TV de Habitaci&#243;n"), "TV de Habitación")
        for vacio in ("Android", "android-3f2a9c11", "localhost", "10.0.0.5", "", None, "ESP_1A2B3C",
                      "host.docker.internal", "gateway.docker.internal"):
            self.assertEqual(I.nombre_util(vacio), "", vacio)

    def test_el_nombre_que_deja_docker_en_hosts_no_vale(self):
        """2026-12-26: cada aparato que tomaba una IP vieja de la PC aparecía como «host.docker.internal»."""
        docker = ("host.docker.internal", ["gateway.docker.internal"], ["10.0.0.7"])
        with patch.object(I.socket, "gethostbyaddr", return_value=docker):
            self.assertEqual(I.nombre_dns("10.0.0.7"), "")
        with patch.object(I.socket, "gethostbyaddr", return_value=(docker[0], ["impresora.lan"], docker[2])):
            self.assertEqual(I.nombre_dns("10.0.0.7"), "impresora")

    def test_el_nombre_de_esta_pc_no_es_de_otro(self):
        with patch.object(I.socket, "gethostname", return_value="PC-DE-PRUEBA"), \
                patch.object(I.socket, "gethostbyaddr", return_value=("pc-de-prueba.lan", [], [])):
            self.assertEqual(I.nombre_dns("10.0.0.7"), "")

    def test_se_borra_de_los_ya_guardados(self):
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / "homelab.db"
            macs = {"02-00-00-00-00-01": "10.0.0.7", "02-00-00-00-00-02": "10.0.0.8"}
            H.Base(ruta).actualizar_aparatos(macs, {"10.0.0.8": "Tele"}, 1000.0, {
                "02-00-00-00-00-01": ("host.docker.internal", "Marca"), "02-00-00-00-00-02": ("TV-sala", "")})
            aparatos = {a.ip: a for a in H.Base(ruta).aparatos()}
        self.assertEqual(H.nombre_aparato(aparatos["10.0.0.7"]), "Aparato Marca")
        self.assertEqual((aparatos["10.0.0.8"].nombre, aparatos["10.0.0.8"].descubierto), ("Tele", "TV-sala"))

    def test_ptr_mdns_con_compresion(self):
        self.assertEqual(I.leer_ptr(_respuesta_ptr("10.0.0.7", "Galaxy-S23.local")), "Galaxy-S23")
        self.assertEqual(I.leer_ptr(b"\x00" * 5), "")

    def test_puntero_a_la_pregunta(self):
        # El rdata apunta al nombre de la pregunta (offset 12): queda «7.0.0.10.in-addr.arpa» → no sirve.
        pregunta = I.consulta_ptr("10.0.0.7")
        datos = (struct.pack(">HHHHHH", 1, 0x8400, 1, 1, 0, 0) + pregunta[12:]
                 + b"\xc0\x0c" + struct.pack(">HHIH", 12, 1, 120, 2) + b"\xc0\x0c")
        self.assertEqual(I.leer_ptr(datos), "")

    def test_nbstat(self):
        entradas = [(b"WORKGROUP", 0x00, 0x8400), (b"PC-ESTUDIO", 0x20, 0x0400), (b"PC-ESTUDIO", 0x00, 0x0400)]
        datos = b"\0" * 56 + bytes([len(entradas)]) + b"".join(
            n.ljust(15) + bytes([s]) + struct.pack(">H", f) for n, s, f in entradas)
        self.assertEqual(I.leer_nbstat(datos), "PC-ESTUDIO")
        self.assertEqual(I.leer_nbstat(b"\0" * 20), "")

    def test_descripcion_upnp(self):
        xml = "<root><device><friendlyName>TV de Habitación</friendlyName><modelName>Smart TV</modelName></device></root>"
        self.assertEqual(I.nombre_en_descripcion(xml), "TV de Habitación")
        self.assertEqual(I.nombre_en_descripcion("<modelName>Archer</modelName>"), "Archer")

    def test_ssdp_solo_descripciones_del_mismo_aparato(self):
        respuestas = [
            (b"HTTP/1.1 200 OK\r\nLOCATION: http://10.0.0.5:8080/desc.xml\r\n\r\n", ("10.0.0.5", 1900)),
            (b"HTTP/1.1 200 OK\r\nLOCATION: http://8.8.8.8/x.xml\r\n\r\n", ("10.0.0.6", 1900)),
            (b"HTTP/1.1 200 OK\r\nLOCATION: http://172.16.0.1/x.xml\r\n\r\n", ("172.16.0.1", 1900)),
        ]

        class Socket:
            def __init__(self, *_):
                self.enviado = []

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def settimeout(self, _):
                pass

            def sendto(self, datos, destino):
                self.enviado.append(destino)

            def recvfrom(self, _):
                if respuestas:
                    return respuestas.pop(0)
                raise TimeoutError

        tiempos = iter([0, 0, 0, 0, 0, 0, 0, 9])
        self.assertEqual(I.ubicaciones_ssdp("10.0.0.", 1, abrir_socket=Socket, reloj=lambda: next(tiempos)),
                         {"10.0.0.5": "http://10.0.0.5:8080/desc.xml"})


class FabricantesTests(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.ruta = Path(carpeta.name) / "fabricantes_mac.csv"
        self.descargas = 0

    def _descargar(self):
        self.descargas += 1
        return OUI.encode()

    def test_nombres_cortos(self):
        self.assertEqual(I.nombre_corto_fabricante("Samsung Electronics Co.,Ltd"), "Samsung")
        self.assertEqual(I.nombre_corto_fabricante("TP-LINK TECHNOLOGIES CO.,LTD."), "TP-Link")
        self.assertEqual(I.nombre_corto_fabricante("Hangzhou Hikvision Digital Technology Co.,Ltd."), "Hikvision")
        self.assertEqual(I.nombre_corto_fabricante("Apple, Inc."), "Apple")
        self.assertEqual(I.nombre_corto_fabricante("Sony Interactive Entertainment Inc."), "Sony")
        self.assertEqual(I.nombre_corto_fabricante("Micro-Star INTL CO., LTD."), "Micro-Star")
        self.assertEqual(I.nombre_corto_fabricante("LG Electronics (Mobile Communications)"), "LG")
        self.assertEqual(I.nombre_corto_fabricante("Tp-Link Technologies Co.,Ltd."), "TP-Link")

    def test_descarga_una_vez_y_busca(self):
        f = I.Fabricantes(self.ruta, descargar=self._descargar)
        self.assertEqual(f.de("a4-00-01-11-22-33"), "Samsung")
        self.assertEqual(f.de("C4:E9:84:00:00:01"), "TP-Link")
        self.assertEqual(f.de("a6-00-01-11-22-33"), "")  # aleatoria
        self.assertEqual(f.de("70-b3-d5-00-00-0a"), "Bloque Chico")
        self.assertEqual(f.de("70-b3-d5-00-10-0a"), "")
        self.assertEqual(f.de("70-b3-d6-00-01-0a"), "SoloCorto")
        self.assertEqual(f.de("00-11-22-33-44-55"), "")
        self.assertEqual(self.descargas, 1)
        self.assertTrue(self.ruta.exists())
        # Otro arranque con la lista fresca: no descarga.
        self.assertEqual(I.Fabricantes(self.ruta, descargar=self._descargar).de("a4-00-01-00-00-00"), "Samsung")
        self.assertEqual(self.descargas, 1)

    def test_descarga_fallida_no_reintenta_en_cada_aparato(self):
        def falla():
            self.descargas += 1
            raise OSError("sin internet")

        f = I.Fabricantes(self.ruta, descargar=falla)
        for _ in range(5):
            self.assertEqual(f.de("a4-00-01-11-22-33"), "")
        self.assertEqual(self.descargas, 1)

    def test_lista_incompleta_no_pisa(self):
        f = I.Fabricantes(self.ruta, descargar=lambda: b"<html>error</html>")
        self.assertEqual(f.de("a4-00-01-11-22-33"), "")
        self.assertFalse(self.ruta.exists())


class IdentificarTests(unittest.TestCase):
    def test_orden_de_prioridad_y_fabricante(self):
        class Fab:
            def de(self, mac):
                return {"m1": "Samsung"}.get(mac, "")

        vistos = {"m1": "10.0.0.5", "m2": "10.0.0.6", "m3": "10.0.0.7"}
        resultado = I.identificar(
            vistos, fabricantes=Fab(),
            ssdp=lambda red: {"10.0.0.5": "http://10.0.0.5/d.xml", "192.168.0.9": "http://192.168.0.9/d.xml"},
            upnp=lambda url: "TV de Habitación",
            sondas=(lambda ip: {"10.0.0.6": "PC-ESTUDIO"}.get(ip, ""),
                    lambda ip: {"10.0.0.5": "Android-TV", "10.0.0.6": "otro"}.get(ip, "")))
        self.assertEqual(resultado, {"m1": ("TV de Habitación", "Samsung"), "m2": ("PC-ESTUDIO", ""),
                                     "m3": ("", "")})

    def test_una_sonda_que_falla_no_corta(self):
        def rota(_ip):
            raise OSError

        resultado = I.identificar({"m1": "10.0.0.5"}, fabricantes=type("F", (), {"de": lambda s, m: ""})(),
                                  ssdp=lambda red: {}, sondas=(rota, lambda ip: "Galaxy"))
        self.assertEqual(resultado, {"m1": ("Galaxy", "")})


class HomelabConIdentidadesTests(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.ruta = Path(carpeta.name) / "homelab.db"

    def test_base_vieja_se_migra(self):
        import sqlite3

        db = sqlite3.connect(self.ruta)
        with db:
            db.execute("CREATE TABLE aparatos (mac TEXT PRIMARY KEY, ip TEXT, nombre TEXT, primera REAL, "
                       "ultima REAL, conocido INTEGER)")
            db.execute("INSERT INTO aparatos VALUES ('m1', '10.0.0.5', 'Tele', 1, 1, 1)")
        db.close()
        base = H.Base(self.ruta)
        self.assertEqual(base.aparatos()[0], H.Aparato("m1", "10.0.0.5", "Tele", 1, 1, True, "", ""))

    def test_aviso_de_nuevo_con_nombre_y_lo_vacio_no_borra(self):
        base = H.Base(self.ruta)
        base.actualizar_aparatos({"m0": "10.0.0.1"}, {})
        identidades = iter([{"m0": ("Archer", "TP-Link"), "d8-00-00-00-00-01": ("Galaxy-S23", "Samsung")},
                            {"m0": ("", ""), "d8-00-00-00-00-01": ("", "Samsung")}])
        eventos = []
        vistos = {"m0": "10.0.0.1", "d8-00-00-00-00-01": "10.0.0.9"}
        v = H.VigilanteAparatos(base, eventos.append, lambda: {"10.0.0.1": "Router"}, escanear_=lambda: vistos,
                                identificar=lambda _v: next(identidades))
        v.revisar()
        self.assertEqual(H.describir_aparato(eventos[0][1]), "Galaxy-S23 (Samsung) · 10.0.0.9")
        v.revisar()
        aparatos = {a.mac: a for a in base.aparatos()}
        self.assertEqual(aparatos["m0"].descubierto, "Archer")
        self.assertEqual(H.nombre_aparato(aparatos["m0"]), "Router (TP-Link)")  # el nombre de Jarvis manda
        self.assertFalse(aparatos["d8-00-00-00-00-01"].conocido)  # un nombre descubierto no lo vuelve «mío»

    def test_nombres_para_mostrar(self):
        A = H.Aparato
        self.assertEqual(H.nombre_aparato(A("m", "1", "Router", 0, 0, True, "Archer_C6", "TP-Link")),
                         "Router (TP-Link)")
        self.assertEqual(H.nombre_aparato(A("m", "1", "", 0, 0, True, "Galaxy-S23", "Samsung")), "Galaxy-S23 (Samsung)")
        self.assertEqual(H.nombre_aparato(A("m", "1", "", 0, 0, True, "Samsung TV", "Samsung")), "Samsung TV")
        self.assertEqual(H.nombre_aparato(A("m", "1", "", 0, 0, True, "", "Hikvision")), "Aparato Hikvision")
        self.assertEqual(H.nombre_aparato(A("da-11-22-33-44-55", "1", "", 0, 0, True), corto=True),
                         "Sin nombre (celular o notebook)")


if __name__ == "__main__":
    unittest.main()
