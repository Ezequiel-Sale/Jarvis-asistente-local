"""Focos inteligentes Tuya (AURA, 2026-12-15).

Nunca habla con focos ni con la red reales: el dispositivo de tinytuya es un doble y ``focos.json`` va en una
carpeta temporal."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import jarvis_focos as focos
from jarvis_tools import crear_registro_herramientas
from jarvis_tool_registry import ToolRisk


class FocoFalso:
    """Imita ``tinytuya.BulbDevice``: guarda las órdenes y responde como un foco con brillo 10-1000."""

    def __init__(self, ip="10.0.0.5", responde=True):
        self.ip, self.responde = ip, responde
        self.ordenes = []
        self.dpset = {"value_max": 1000}
        self.dps = {"is_on": False, "mode": "white", "brightness": 1000, "colourtemp": 0, "colour": None}

    def _respuesta(self, orden):
        self.ordenes.append(orden)
        return {"dps": {}} if self.responde else {"Error": "Network Error: Device Unreachable"}

    def turn_on(self):
        self.dps["is_on"] = True
        return self._respuesta(("on",))

    def turn_off(self):
        self.dps["is_on"] = False
        return self._respuesta(("off",))

    def set_brightness_percentage(self, porcentaje):
        self.dps["brightness"] = porcentaje * 10
        return self._respuesta(("brillo", porcentaje))

    def set_colour(self, r, g, b):
        self.dps["mode"] = "colour"
        self.dps["colour"] = "x"
        return self._respuesta(("color", r, g, b))

    def set_white_percentage(self, brillo, temperatura):
        self.dps.update(mode="white", brightness=brillo * 10, colourtemp=temperatura * 10)
        return self._respuesta(("blanco", brillo, temperatura))

    def colour_hsv(self, _estado):
        return (0.6, 1.0, self.dps["brightness"] / 1000)

    def state(self):
        if not self.responde:
            return {"Error": "Network Error: Device Unreachable"}
        return dict(self.dps)


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.archivo = Path(carpeta.name) / "focos.json"
        parche = patch.object(focos, "ruta", return_value=self.archivo)
        parche.start()
        self.addCleanup(parche.stop)

    def escribir(self, *nombres):
        focos.guardar([focos.Foco(n, f"id{i}", f"10.0.0.{i + 5}", "clave", 3.5) for i, n in enumerate(nombres)])


class ArchivoTests(Base):
    def test_importa_solo_las_luces_del_asistente(self):
        dispositivos = self.archivo.with_name("devices.json")
        dispositivos.write_text(json.dumps([
            {"name": "Foco Cuarto", "id": "abc", "key": "k1", "ip": "10.0.0.9", "version": "3.5", "category": "dj"},
            {"name": "Enchufe", "id": "def", "key": "k2", "category": "cz"},
            {"name": "Sin clave", "id": "ghi", "key": "", "category": "dj"},
        ]), encoding="utf-8")
        guardados = focos.importar_asistente(dispositivos)
        self.assertEqual([(f.nombre, f.id, f.ip, f.version) for f in guardados], [("Foco Cuarto", "abc", "10.0.0.9", 3.5)])
        self.assertEqual(focos.cargar()[0].clave, "k1")

    def test_sin_archivo_o_roto_no_hay_focos(self):
        self.assertEqual(focos.cargar(), [])
        self.archivo.write_text("{roto", encoding="utf-8")
        self.assertEqual(focos.cargar(), [])


class ElegirTests(Base):
    def test_por_lugar_con_sinonimos_y_todas(self):
        lista = [focos.Foco("Foco Cuarto", "a", "", "k"), focos.Foco("Escritorio", "b", "", "k")]
        self.assertEqual([f.id for f in focos.elegir("la habitación", lista)], ["a"])
        self.assertEqual([f.id for f in focos.elegir("escritorio", lista)], ["b"])
        self.assertEqual(len(focos.elegir("todas", lista)), 2)
        with self.assertRaises(focos.FocoNoEncontrado):
            focos.elegir(None, lista)  # con varios hay que decir cuál
        with self.assertRaises(focos.FocoNoEncontrado):
            focos.elegir("cocina", lista)
        self.assertEqual(len(focos.elegir(None, lista[:1])), 1)
        with self.assertRaises(focos.FocosNoConfigurados):
            focos.elegir("cuarto", [])


class DetectarTests(Base):
    def test_ordenes_con_un_foco(self):
        self.escribir("Foco Cuarto")
        casos = {
            "Prendé la luz": ("lights_control", {"action": "on"}),
            "Jarvis, apagá la luz del cuarto.": ("lights_control", {"action": "off", "light": "cuarto"}),
            "Apagá todas las luces": ("lights_control", {"action": "off", "light": "todas"}),
            "Poné la luz de la habitación al 30 %": ("lights_control", {"action": "brightness", "light": "la habitacion", "level": 30}),
            "poné la luz al 80%": ("lights_control", {"action": "brightness", "level": 80}),
            "Bajá la luz": ("lights_control", {"action": "dimmer"}),
            "subí la luz": ("lights_control", {"action": "brighter"}),
            "Luz azul": ("lights_control", {"action": "color", "color": "azul"}),
            "poné la luz en roja": ("lights_control", {"action": "color", "color": "rojo"}),
            "Luz cálida": ("lights_control", {"action": "white", "temperature": 0}),
            "poné la luz blanca": ("lights_control", {"action": "white"}),
            "¿Está prendida la luz?": ("lights_status", {}),
        }
        for frase, esperado in casos.items():
            with self.subTest(frase=frase):
                self.assertEqual(focos.detectar(frase), esperado)

    def test_no_se_mete_con_camaras_ni_luz_nocturna_ni_sin_focos(self):
        for frase in ("prendé la luz", "apagá la luz"):
            self.assertIsNone(focos.detectar(frase))  # sin focos.json
        self.escribir("Foco Cuarto")
        for frase in ("prendé la luz de la cámara 91", "desactivá la luz nocturna", "apagá la luz del patio",
                      "abrí el explorador", "¿qué hora es?"):
            with self.subTest(frase=frase):
                self.assertIsNone(focos.detectar(frase))


class ControlarTests(Base):
    def setUp(self):
        super().setUp()
        self.escribir("Foco Cuarto")
        self.foco = FocoFalso()
        parche = patch.object(focos, "_dispositivo", side_effect=lambda f: self.foco)
        parche.start()
        self.addCleanup(parche.stop)

    def test_acciones_y_textos(self):
        self.assertEqual(focos.controlar("on"), "Prendí la luz «Foco Cuarto».")
        self.assertEqual(focos.controlar("brightness", "cuarto", nivel=30), "Puse la luz «Foco Cuarto» al 30 %.")
        self.assertIn(("brillo", 30), self.foco.ordenes)
        self.assertEqual(focos.controlar("color", color="roja"), "Puse la luz «Foco Cuarto» en rojo.")
        self.assertIn(("color", 255, 0, 0), self.foco.ordenes)
        self.assertEqual(focos.controlar("white", temperatura=100), "Puse la luz «Foco Cuarto» en blanco frío.")
        self.assertEqual(self.foco.ordenes[-1], ("blanco", 100, 100))
        self.assertEqual(focos.controlar("brightness", nivel=0), "Apagué la luz «Foco Cuarto».")
        self.assertFalse(self.foco.dps["is_on"])

    def test_subir_y_bajar_parten_del_brillo_actual(self):
        self.foco.dps["brightness"] = 500
        focos.controlar("brighter")
        self.assertEqual(self.foco.ordenes[-1], ("brillo", 75))
        focos.controlar("dimmer")
        focos.controlar("dimmer")
        focos.controlar("dimmer")
        focos.controlar("dimmer")
        self.assertEqual(self.foco.ordenes[-1], ("brillo", 1))  # nunca baja a 0 (eso sería apagar)

    def test_color_desconocido(self):
        with self.assertRaises(ValueError):
            focos.controlar("color", color="marrón")

    def test_estado_y_comprobacion(self):
        self.assertEqual(focos.describir_estado(), "«Foco Cuarto» está apagada.")
        focos.controlar("brightness", nivel=40)
        self.assertEqual(focos.describir_estado(), "«Foco Cuarto» está prendida en blanco, al 40 %.")
        self.assertEqual(focos.comprobar({"action": "brightness", "level": 40})[0], True)
        self.assertEqual(focos.comprobar({"action": "off"}), (False, "«Foco Cuarto» sigue prendida."))
        focos.controlar("color", color="azul")
        self.assertTrue(focos.comprobar({"action": "color", "color": "azul"})[0])
        self.assertFalse(focos.comprobar({"action": "white"})[0])

    def test_si_no_responde_lo_busca_y_guarda_la_ip_nueva(self):
        viejo, nuevo = FocoFalso(responde=False), FocoFalso()
        with patch.object(focos, "_dispositivo", side_effect=lambda f: nuevo if f.ip == "10.0.0.77" else viejo), \
                patch.object(focos, "_buscar_ip", return_value="10.0.0.77"):
            self.assertEqual(focos.controlar("on"), "Prendí la luz «Foco Cuarto».")
        self.assertEqual(focos.cargar()[0].ip, "10.0.0.77")
        self.assertEqual(nuevo.ordenes, [("on",)])

    def test_si_sigue_sin_responder_avisa_en_espanol(self):
        self.foco.responde = False
        with patch.object(focos, "_buscar_ip", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "no responde"):
                focos.controlar("off")


class RegistroTests(unittest.TestCase):
    def test_herramientas_registradas(self):
        class Host:
            def __getattr__(self, nombre):
                return lambda *a, **k: nombre

        registro = crear_registro_herramientas(Host())
        for nombre in ("lights_control", "lights_status"):
            herramienta = registro.get(nombre)
            self.assertEqual(herramienta.risk, ToolRisk.LOW)
            self.assertTrue(herramienta.label)
            self.assertTrue(herramienta.timeout_seconds)


if __name__ == "__main__":
    unittest.main()
