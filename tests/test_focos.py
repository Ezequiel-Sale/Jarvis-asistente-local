"""Focos inteligentes Tuya y la sección AURA (2026-12-15).

Nunca habla con focos, con la red ni con la nube reales: el dispositivo de tinytuya es un doble, ``focos.json``
y ``tuya_nube.json`` van en una carpeta temporal y la música se prueba con muestras sintéticas."""

import json
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

import jarvis_enchufes as enchufes
import jarvis_focos as focos
import jarvis_focos_juego as juego
import jarvis_focos_musica as musica
import jarvis_focos_nube as nube
from jarvis_tools import crear_registro_herramientas
from jarvis_tool_registry import ToolRisk


class FocoFalso:
    """Imita ``tinytuya.BulbDevice`` de un foco tipo B (DP 20-26 y 34), con brillo 10-1000 y color hsv16."""

    def __init__(self, responde=True):
        self.responde = responde
        self.ordenes = []
        self.bulb_configured = True
        self.dpset = {"switch": "20", "mode": "21", "brightness": "22", "colourtemp": "23", "colour": "24",
                      "scene": "25", "scene_data": "25", "timer": "26", "music": 28, "value_max": 1000}
        self.dps = {"20": False, "21": "white", "22": 1000, "23": 0, "24": "00f003e803e8",
                    "25": focos.ESCENAS["suave"], "26": 0, "34": True}

    def _respuesta(self, orden):
        self.ordenes.append(orden)
        return {"dps": {}} if self.responde else {"Error": "Network Error: Device Unreachable"}

    def status(self):
        if not self.responde:
            return {"Error": "Network Error: Device Unreachable"}
        return {"dps": dict(self.dps)}

    def turn_on(self):
        self.dps["20"] = True
        return self._respuesta(("on",))

    def turn_off(self):
        self.dps["20"] = False
        return self._respuesta(("off",))

    def set_value(self, dp, valor, nowait=False):
        self.dps[str(dp)] = valor
        return self._respuesta(("dp", str(dp), valor))

    def set_multiple_values(self, valores):
        self.dps.update({str(k): v for k, v in valores.items()})
        return self._respuesta(("varios", dict(valores)))

    def set_brightness_percentage(self, porcentaje):
        if self.dps["21"] == "colour":
            self.dps["24"] = self.dps["24"][:8] + "%04x" % (porcentaje * 10)
        else:
            self.dps["22"] = porcentaje * 10
        return self._respuesta(("brillo", porcentaje))

    def set_white_percentage(self, brillo, temperatura):
        self.dps.update({"21": "white", "22": brillo * 10, "23": temperatura * 10})
        return self._respuesta(("blanco", brillo, temperatura))


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.carpeta = Path(carpeta.name)
        self.archivo = self.carpeta / "focos.json"
        for objetivo, ruta in ((focos, self.archivo), (nube, self.carpeta / "tuya_nube.json"),
                               (enchufes, self.carpeta / "enchufes.json")):
            parche = patch.object(objetivo, "ruta", return_value=ruta)
            parche.start()
            self.addCleanup(parche.stop)
        parche = patch("jarvis_ventiladores.presente", return_value=False)  # nunca la placa madre de verdad
        parche.start()
        self.addCleanup(parche.stop)
        self.addCleanup(musica.SINCRO.detener, False)
        for objetivo in (focos, musica):
            parche = patch.object(objetivo, "ESPERA_REINTENTO_S", 0)
            parche.start()
            self.addCleanup(parche.stop)

        focos.buscar_de_nuevo()  # los que no contestaron en otra prueba

    def escribir(self, *nombres, lugar=""):
        focos.guardar([focos.Foco(n, f"id{i}", f"10.0.0.{i + 5}", "clave", 3.5, lugar) for i, n in enumerate(nombres)])


class ArchivoTests(Base):
    def test_importa_solo_las_luces_del_asistente(self):
        dispositivos = self.carpeta / "devices.json"
        dispositivos.write_text(json.dumps([
            {"name": "Foco Cuarto", "id": "abc", "key": "k1", "ip": "10.0.0.9", "version": "3.5", "category": "dj"},
            {"name": "Enchufe", "id": "def", "key": "k2", "category": "cz"},
            {"name": "Sin clave", "id": "ghi", "key": "", "category": "dj"},
        ]), encoding="utf-8")
        guardados = focos.importar_asistente(dispositivos)
        self.assertEqual([(f.nombre, f.id, f.ip, f.version) for f in guardados], [("Foco Cuarto", "abc", "10.0.0.9", 3.5)])
        self.assertEqual(focos.cargar()[0].clave, "k1")

    def test_combinar_suma_nuevos_y_renueva_la_clave_sin_tocar_nombre_ni_lugar(self):
        focos.guardar([focos.Foco("Cuarto", "abc", "10.0.0.9", "vieja", 3.5, "habitación")])
        nuevos, actualizados = focos.combinar([
            {"name": "Smart Lâmpada", "id": "abc", "key": "nueva", "ip": "10.0.0.9", "version": 3.5, "category": "dj"},
            {"name": "Living", "id": "xyz", "key": "k3", "category": "dj"},
        ])
        self.assertEqual([f.id for f in nuevos], ["xyz"])
        self.assertEqual([f.id for f in actualizados], ["abc"])
        cuarto = focos.cargar()[0]
        self.assertEqual((cuarto.nombre, cuarto.lugar, cuarto.clave), ("Cuarto", "habitación", "nueva"))

    def test_editar_y_quitar(self):
        self.escribir("Foco")
        focos.editar("id0", nombre="Velador", lugar="cuarto")
        self.assertEqual((focos.cargar()[0].nombre, focos.cargar()[0].lugar), ("Velador", "cuarto"))
        with self.assertRaises(ValueError):
            focos.editar("id0", nombre="  ")
        focos.quitar("id0")
        self.assertEqual(focos.cargar(), [])

    def test_sin_archivo_o_roto_no_hay_focos(self):
        self.assertEqual(focos.cargar(), [])
        self.archivo.write_text("{roto", encoding="utf-8")
        self.assertEqual(focos.cargar(), [])


class ElegirTests(Base):
    def test_por_lugar_con_sinonimos_id_y_todas(self):
        lista = [focos.Foco("Velador", "a", "", "k", lugar="Cuarto"), focos.Foco("Escritorio", "b", "", "k")]
        self.assertEqual([f.id for f in focos.elegir("la habitación", lista)], ["a"])
        self.assertEqual([f.id for f in focos.elegir("escritorio", lista)], ["b"])
        self.assertEqual([f.id for f in focos.elegir("b", lista)], ["b"])
        self.assertEqual(len(focos.elegir("todas", lista)), 2)
        with self.assertRaises(focos.FocoNoEncontrado):
            focos.elegir(None, lista)  # con varios hay que decir cuál
        with self.assertRaises(focos.FocoNoEncontrado):
            focos.elegir("cocina", lista)
        with self.assertRaises(focos.FocosNoConfigurados):
            focos.elegir("cuarto", [])


class EscenasTests(unittest.TestCase):
    def test_escenas_de_fabrica_y_efectos(self):
        self.assertEqual(focos.datos_escena("suave"), "04464602007803e803e800000000464602007803e8000a00000000")
        fiesta = focos.datos_escena("fiesta", velocidad=100)
        self.assertEqual(fiesta[:2], "%02x" % (8 + list(focos.EFECTOS).index("fiesta")))
        self.assertEqual(len(fiesta), 2 + 26 * len(focos.EFECTOS["fiesta"][1]))
        self.assertEqual(fiesta[2:8], "050501")  # paso corto y salto
        lenta = focos.datos_escena("fiesta", velocidad=1)
        self.assertEqual(lenta[2:6], "6464")
        respirar = focos.datos_escena("respirar", color=(255, 0, 0))
        self.assertEqual(respirar[8:20], "000003e803e8")  # rojo pleno, después casi apagado
        vela = focos.datos_escena("vela")
        self.assertEqual(vela[8:20], "000000000000")  # pasos en blanco: sin HSV
        for nombre in focos.TODAS_LAS_ESCENAS:
            self.assertEqual(focos._escena_de(focos.datos_escena(nombre)), nombre)
            self.assertLessEqual(len(focos.datos_escena(nombre)), 2 + 26 * 8)  # más de 8 pasos, el foco no los acepta
        # Los números que ya tienen guardados los focos no se corren (2026-12-27: se sumaron escenas al final).
        self.assertEqual((focos.datos_escena("arcoiris")[:2], focos.datos_escena("respirar")[:2]), ("08", "10"))
        tormenta = focos.datos_escena("tormenta")
        self.assertEqual((tormenta[2:4], tormenta[28:30]), ("37", "06"))  # el relámpago dura una décima
        with self.assertRaises(ValueError):
            focos.datos_escena("disco")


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
            "Poné la escena lectura": ("lights_control", {"action": "scene", "scene": "lectura"}),
            "Poné la luz en aurora boreal": ("lights_control", {"action": "scene", "scene": "aurora"}),
            "Escena neón": ("lights_control", {"action": "scene", "scene": "neon"}),
            "Modo navidad": ("lights_control", {"action": "scene", "scene": "navidad"}),
            "Poné las luces en modo tormenta": ("lights_control", {"action": "scene", "scene": "tormenta"}),
            "Efecto Matrix": ("lights_control", {"action": "scene", "scene": "matrix"}),
            "modo fiesta": ("lights_control", {"action": "scene", "scene": "fiesta"}),
            "poné la luz en modo arcoíris": ("lights_control", {"action": "scene", "scene": "arcoiris"}),
            "efecto fuego en la luz del cuarto": ("lights_control", {"action": "scene", "scene": "fuego", "light": "cuarto"}),
            "Apagá la luz en 30 minutos": ("lights_control", {"action": "timer", "minutes": 30}),
            "apagá la luz en 2 horas": ("lights_control", {"action": "timer", "minutes": 120}),
            "Sincronizá la luz con la música": ("lights_control", {"action": "music", "enabled": True}),
            "pará la sincronización": ("lights_control", {"action": "music", "enabled": False}),
        }
        for frase, esperado in casos.items():
            with self.subTest(frase=frase):
                self.assertEqual(focos.detectar(frase), esperado)

    def test_no_se_mete_con_camaras_ni_luz_nocturna_ni_sin_focos(self):
        for frase in ("prendé la luz", "apagá la luz", "modo fiesta"):
            self.assertIsNone(focos.detectar(frase))  # sin focos.json
        self.escribir("Foco Cuarto")
        for frase in ("prendé la luz de la cámara 91", "desactivá la luz nocturna", "apagá la luz del patio",
                      "abrí el explorador", "¿qué hora es?", "poné modo oscuro", "pausá la música"):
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
        self.assertEqual(self.foco.dps["24"], "000003e803e8")
        self.assertEqual(focos.controlar("color", color="#00ff00", nivel=50), "Cambié el color de la luz «Foco Cuarto».")
        self.assertEqual(self.foco.dps["24"], "007803e801f4")
        self.assertEqual(focos.controlar("white", temperatura=100), "Puse la luz «Foco Cuarto» en blanco frío.")
        self.assertEqual(self.foco.ordenes[-1], ("blanco", 100, 100))
        self.assertEqual(focos.controlar("scene", escena="Lectura"), "Puse la luz «Foco Cuarto» en la escena Lectura.")
        self.assertEqual((self.foco.dps["21"], self.foco.dps["25"]), ("scene", focos.ESCENAS["lectura"]))
        self.assertEqual(focos.controlar("timer", minutos=30), "La luz «Foco Cuarto» se va a apagar en 30 minutos.")
        self.assertEqual(self.foco.dps["26"], 1800)
        self.assertEqual(focos.controlar("timer", minutos=0), "Cancelé el apagado programado de la luz «Foco Cuarto».")
        self.assertEqual(focos.controlar("do_not_disturb", activado=False), "Desactivé «no molestar» en la luz «Foco Cuarto».")
        self.assertIs(self.foco.dps["34"], False)
        self.assertEqual(focos.controlar("brightness", nivel=0), "Apagué la luz «Foco Cuarto».")
        self.assertFalse(self.foco.dps["20"])

    def test_subir_y_bajar_parten_del_brillo_actual(self):
        self.foco.dps["22"] = 500
        focos.controlar("brighter")
        self.assertEqual(self.foco.ordenes[-1], ("brillo", 75))
        for _ in range(4):
            focos.controlar("dimmer")
        self.assertEqual(self.foco.ordenes[-1], ("brillo", 1))  # nunca baja a 0 (eso sería apagar)

    def test_el_brillo_de_una_escena_no_la_corta(self):
        """2026-12-21: cambiarle el brillo a un foco en una escena lo pasaba a blanco."""
        focos.controlar("scene", "cuarto", escena="fuego", velocidad=80)
        antes = self.foco.dps["25"]
        self.assertEqual(focos.controlar("brightness", "cuarto", nivel=40), "Puse la luz «Foco Cuarto» al 40 %.")
        self.assertEqual(self.foco.dps["21"], "scene")
        estado = focos.estado(focos.cargar()[0])
        self.assertEqual((estado["modo"], estado["escena"], estado["brillo"]), ("escena", "fuego", 40))
        self.assertTrue(focos.comprobar({"action": "brightness", "light": "cuarto", "level": 40})[0])
        self.assertEqual(self.foco.dps["25"][:14], antes[:14])  # mismas duraciones y color
        focos.controlar("brighter", "cuarto")
        self.assertEqual(focos.estado(focos.cargar()[0])["brillo"], 65)
        focos.controlar("brightness", "cuarto", nivel=100)
        self.assertEqual(self.foco.dps["25"], antes)  # ida y vuelta: queda igual
        for nombre in focos.TODAS_LAS_ESCENAS:
            datos = focos.datos_escena(nombre)
            self.assertEqual(focos.brillo_de_escena(datos), 100, nombre)
            self.assertAlmostEqual(focos.brillo_de_escena(focos.escena_con_brillo(datos, 30)), 30, delta=2, msg=nombre)

    def test_color_o_escena_desconocidos(self):
        with self.assertRaises(ValueError):
            focos.controlar("color", color="marrón")
        with self.assertRaises(ValueError):
            focos.controlar("scene", escena="disco")

    def test_estado_y_comprobacion(self):
        self.assertEqual(focos.describir_estado(), "«Foco Cuarto» está apagada.")
        focos.controlar("brightness", nivel=40)
        self.assertEqual(focos.describir_estado(), "«Foco Cuarto» está prendida en blanco, al 40 %.")
        self.assertTrue(focos.comprobar({"action": "brightness", "level": 40})[0])
        self.assertEqual(focos.comprobar({"action": "off"}), (False, "«Foco Cuarto» sigue prendida."))
        focos.controlar("color", color="azul", nivel=60)
        estado = focos.estado(focos.cargar()[0])
        self.assertEqual((estado["modo"], estado["brillo"], estado["color"]), ("color", 60, "#0000ff"))
        self.assertFalse(focos.comprobar({"action": "white"})[0])
        focos.controlar("scene", escena="fuego")
        focos.controlar("timer", minutos=25)
        self.assertEqual(focos.describir_estado(), "«Foco Cuarto» está prendida en la escena Fuego. Se apaga en 25 min.")
        self.assertTrue(focos.comprobar({"action": "scene", "scene": "fuego"})[0])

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

    def test_al_que_no_contesta_no_se_lo_busca_en_cada_lectura(self):
        self.foco.responde = False
        foco = focos.cargar()[0]
        with patch.object(focos, "_buscar_ip", return_value=None) as buscar:
            for _ in range(3):
                with self.assertRaisesRegex(RuntimeError, "no responde"):
                    focos.estado(foco)
            self.assertEqual(buscar.call_count, 1)
            focos.buscar_de_nuevo()  # ⟳
            with self.assertRaises(RuntimeError):
                focos.estado(foco)
            self.assertEqual(buscar.call_count, 2)
            self.foco.responde = True  # volvió la luz
            self.assertFalse(focos.estado(foco)["encendida"])
            self.foco.responde = False
            with self.assertRaises(RuntimeError):
                focos.estado(foco)
            self.assertEqual(buscar.call_count, 3)

    def test_una_que_no_contesta_no_deja_a_las_demas_sin_la_orden(self):
        """2026-12-30: «Todas las luces» se cortaba en la primera que no respondía."""
        self.escribir("Cama", "PC", "Techo")
        falsos = {"id0": FocoFalso(), "id1": FocoFalso(responde=False), "id2": FocoFalso()}
        with patch.object(focos, "_dispositivo", side_effect=lambda f: falsos[f.id]), patch.object(focos, "_buscar_ip", return_value=None):
            texto = focos.controlar("on", "todas")
            self.assertEqual(texto, "Prendí las luces «Cama», «Techo». La luz «PC» no responde. ¿Está prendida de la llave de la pared?")
            self.assertEqual([falsos[i].dps["20"] for i in ("id0", "id2")], [True, True])
            self.assertEqual(focos.comprobar({"action": "on", "light": "todas"})[0], True)
            falsos["id2"].dps["20"] = False
            self.assertEqual(focos.comprobar({"action": "on", "light": "todas"}), (False, "«Techo» sigue apagada."))
            self.assertIn("«PC» no responde", focos.describir_estado())
            for foco in falsos.values():
                foco.responde = False
            with self.assertRaisesRegex(RuntimeError, "«Cama» no responde.*«Techo» no responde"):
                focos.controlar("off", "todas")

    def test_anticipar_coincide_con_lo_que_despues_se_lee(self):
        """Lo que la vista pinta en el clic es lo que la luz termina haciendo."""
        foco = focos.cargar()[0]
        focos.controlar("on")
        for argumentos in ({"action": "off"}, {"action": "toggle"}, {"action": "toggle"}, {"action": "on"}, {"action": "brightness", "level": 40},
                           {"action": "color", "color": "#0000ff", "level": 60}, {"action": "white", "temperature": 100, "level": 30},
                           {"action": "scene", "scene": "fuego"}, {"action": "timer", "minutes": 25}, {"action": "brightness", "level": 0}):
            with self.subTest(argumentos=argumentos):
                antes = focos.estado(foco)
                focos.controlar(argumentos["action"], nivel=argumentos.get("level"), color=argumentos.get("color"),
                                temperatura=argumentos.get("temperature"), escena=argumentos.get("scene"), minutos=argumentos.get("minutes"))
                queda, previsto = focos.estado(foco), focos.anticipar(antes, argumentos)
                claves = ["encendida"] + (["modo", "brillo"] if queda["encendida"] and argumentos["action"] != "scene" else ["modo"])
                claves += {"color": ["color"], "white": ["temperatura"], "scene": ["escena"], "timer": ["minutos_restantes"]}.get(argumentos["action"], [])
                self.assertEqual({c: previsto[c] for c in claves}, {c: queda[c] for c in claves})

    def test_la_musica_se_delega_y_una_orden_a_mano_la_corta(self):
        with patch.object(musica.SINCRO, "iniciar", return_value="sigue") as iniciar:
            self.assertEqual(focos.controlar("music", activado=True, estilo="pulso", nivel=80, color="rojo"), "sigue")
        self.assertEqual(iniciar.call_args.kwargs, {"estilo": "pulso", "sensibilidad": 80, "color": (255, 0, 0)})
        with patch.object(musica.SINCRO, "soltar") as soltar:
            focos.controlar("on")
        soltar.assert_called_once()


class MusicaConexionTests(Base):
    """2026-12-15: con la música andando, leer el estado abría otra conexión y el foco (acepta una sola) la
    rechazaba: Jarvis lo daba por perdido. Ahora el estado sale de lo que se manda y los encargos van por la
    conexión de la música."""

    def setUp(self):
        super().setUp()
        self.escribir("Foco Cuarto")
        self.foco = FocoFalso()
        parche = patch.object(focos, "_dispositivo", side_effect=lambda f: self.fail("abrió otra conexión"))
        parche.start()
        self.addCleanup(parche.stop)
        parche = patch.object(musica.SincroMusica, "activa_en", return_value=True)
        parche.start()
        self.addCleanup(parche.stop)
        musica.SINCRO.ultimo = (240, 1000, 700)
        musica.SINCRO._anteriores = {"id0": {"34": True, "26": 0}}
        musica.SINCRO._extras = {}

    def test_estado_sin_abrir_otra_conexion(self):
        estado = focos.estado(focos.cargar()[0])
        self.assertEqual((estado["modo"], estado["brillo"], estado["color"], estado["no_molestar"]),
                         ("musica", 70, "#0000ff", True))

    def test_temporizador_y_no_molestar_por_la_conexion_de_la_musica(self):
        musica.SINCRO._encargos = __import__("queue").Queue()
        focos.controlar("timer", minutos=30)
        focos.controlar("do_not_disturb", activado=False)
        self.assertEqual(musica.SINCRO._encargos.get_nowait(), ("id0", {"26": 1800}))
        self.assertEqual(musica.SINCRO._encargos.get_nowait(), ("id0", {"34": False}))
        estado = focos.estado(focos.cargar()[0])
        self.assertEqual((estado["minutos_restantes"], estado["no_molestar"]), (29, False))

    def test_otro_estilo_no_reinicia_la_conexion(self):
        musica.SINCRO.focos = focos.cargar()
        with patch.object(musica.SincroMusica, "activa", new=True), \
                patch.object(musica.SINCRO, "detener") as detener:
            texto = musica.SINCRO.iniciar(focos.cargar(), estilo="suave")
        detener.assert_not_called()
        self.assertEqual(texto, "Ahora la música usa el estilo suave (sensibilidad 60).")
        self.assertTrue(musica.SINCRO._cambio)
        musica.SINCRO._cambio = False


class MusicaTests(unittest.TestCase):
    def test_valor_del_dp_28(self):
        self.assertEqual(musica.valor_control(120, 1000, 500, 0), "0007803e801f400000000")

    def test_ritmo_cambia_de_color_con_los_golpes_y_el_silencio_atenua(self):
        frecuencia = 48000
        analizador = musica.Analizador(frecuencia, "ritmo", 60)
        t = np.arange(int(frecuencia * musica.VENTANA_S)) / frecuencia
        bajo = (0.02 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
        golpe = (0.6 * np.sin(2 * np.pi * 60 * t)).astype(np.float32)
        tonos = []
        ahora = 0.0
        for i in range(30):
            ahora += 0.1
            h, s, v, transicion = analizador.procesar(golpe if i % 5 == 4 else bajo, ahora)
            tonos.append(h)
            self.assertEqual(transicion, 0)
            self.assertTrue(10 <= v <= 1000)
        self.assertGreaterEqual(len(set(tonos)), 4)  # un color nuevo por golpe
        silencio = np.zeros_like(bajo)
        for _ in range(40):
            ahora += 0.1
            _h, _s, v, _t = analizador.procesar(silencio, ahora)
        self.assertLessEqual(v, 100)

    @staticmethod
    def _cancion(frecuencia, fuerza_golpe, segundos=4.0, bpm=120):
        """Bloques de 20 ms: un fondo agudo constante y un bombo corto (60 Hz, 60 ms) en cada tiempo."""
        bloque = int(frecuencia * 0.02)
        t = np.arange(int(frecuencia * segundos)) / frecuencia
        audio = 0.1 * np.sin(2 * np.pi * 900 * t) + 0.04 * np.sin(2 * np.pi * 120 * t)
        periodo = 60 / bpm
        fase = (t + periodo / 2) % periodo  # el primer bombo a los 0,25 s
        audio += fuerza_golpe * np.sin(2 * np.pi * 60 * t) * (fase < 0.06) * np.exp(-fase / 0.03)
        return [audio[i:i + bloque].astype(np.float32) for i in range(0, len(audio) - bloque, bloque)]

    def _golpes(self, sensibilidad, fuerza):
        frecuencia = 48000
        analizador = musica.Analizador(frecuencia, "ritmo", sensibilidad)
        necesarias = int(frecuencia * musica.VENTANA_S)
        acumulado, golpes = np.zeros(0, dtype=np.float32), 0
        for i, bloque in enumerate(self._cancion(frecuencia, fuerza)):
            acumulado = np.concatenate((acumulado, bloque))[-necesarias:]
            if len(acumulado) >= necesarias:
                golpes += analizador.escuchar(acumulado, i * 0.02)
        return golpes

    def test_cada_bombo_cuenta_aunque_caiga_entre_envios(self):
        # 4 s a 120 bpm: 8 bombos. Se escucha cada 20 ms, así que ninguno se pierde.
        self.assertEqual(self._golpes(60, 0.5), 8)

    def test_la_sensibilidad_cambia_que_cuenta_como_golpe(self):
        # Un bombo apenas por encima del bajo: con sensibilidad alta se ve; con baja, no.
        self.assertEqual(self._golpes(90, 0.045), 8)
        self.assertEqual(self._golpes(35, 0.045), 0)

    def test_el_brillo_late_con_el_golpe(self):
        analizador = musica.Analizador(48000, "pulso", 60)
        analizador.latido, analizador.antes, analizador.silencio_desde = 1.0, 0.0, None
        alto = analizador.color(0.0)[2]
        t = np.arange(1920) / 48000
        analizador.prom_graves = 1.0
        analizador.escuchar((0.1 * np.sin(2 * np.pi * 900 * t)).astype(np.float32), 0.3)
        self.assertGreater(alto, 900)
        self.assertLess(analizador.color(0.3)[2], 400)

    def test_pulso_mantiene_el_color_elegido(self):
        analizador = musica.Analizador(48000, "pulso", color=(255, 0, 0))
        muestras = np.random.default_rng(1).normal(0, 0.1, 1920).astype(np.float32)
        self.assertEqual(analizador.procesar(muestras, 1.0)[0], 0)


class _ConMusica(Base):
    def setUp(self):
        super().setUp()
        self.escribir("Cuarto", "PC")
        self.focos_falsos = {"id0": FocoDeMusica(), "id1": FocoDeMusica()}
        for objetivo, atributo, valor in (
                (focos, "_dispositivo", lambda f: self.focos_falsos[f.id]),
                (musica, "REINTENTO_FOCO_S", 0.05),
                (__import__("jarvis_audio_movil"), "capturar", self._capturar)):
            parche = patch.object(objetivo, atributo, valor)
            parche.start()
            self.addCleanup(parche.stop)
        musica.SINCRO.error = None

    @staticmethod
    def _capturar(detener):
        """Un bombo cada medio segundo, en tiempo real, hasta que se detiene."""
        yield (48000).to_bytes(4, "big") + (1).to_bytes(2, "big")
        t = np.arange(960) / 48000
        fondo, bombo = 0.05 * np.sin(2 * np.pi * 900 * t), 0.6 * np.sin(2 * np.pi * 60 * t)
        for i in range(10 ** 6):
            if detener.wait(0.02):
                return
            yield ((bombo if i % 25 < 3 else fondo) * 32767).astype(np.int16).tobytes()

    def _colores(self, foco_id):
        return [o[2] for o in list(self.focos_falsos[foco_id].ordenes) if o[:2] == ("dp", "28")]

    def _esperar(self, condicion, que):
        limite = time.monotonic() + 5
        while not condicion():
            self.assertLess(time.monotonic(), limite, que)
            time.sleep(0.01)


class MusicaVariosFocosTests(_ConMusica):
    """2026-12-17 (pedido del usuario): los dos focos siguen la música a la vez."""

    def test_los_dos_reciben_los_mismos_colores_y_vuelven_como_estaban(self):
        self.focos_falsos["id1"].dps["20"] = True
        texto = focos.controlar("music", "todas", activado=True, estilo="ritmo")
        self.assertIn("siguen la música", texto)
        self._esperar(lambda: min(len(self._colores(i)) for i in ("id0", "id1")) > 12, "no llegaron colores a los dos")
        a, b = set(self._colores("id0")), set(self._colores("id1"))
        self.assertGreater(len(a & b) / len(a | b), 0.7)
        focos.controlar("music", activado=False)  # sin decir qué luz, aunque haya dos
        self.assertFalse(musica.SINCRO.activa)
        self.assertEqual([self.focos_falsos[i].dps["20"] for i in ("id0", "id1")], [False, True])
        self.assertEqual([self.focos_falsos[i].dps["21"] for i in ("id0", "id1")], ["white", "white"])

    def test_vuelve_a_la_escena_sin_pasar_por_blanco(self):
        antes = {"20": True, "21": "scene", "22": 1000, "23": 500, "24": "00f003e803e8", "25": "07464602"}
        self.assertEqual(musica.valores_de_antes(antes), {"21": "scene", "25": "07464602"})
        self.assertEqual(musica.valores_de_antes({**antes, "21": "white"}), {"21": "white", "22": 1000, "23": 500})
        self.assertEqual(musica.valores_de_antes({**antes, "21": "colour"}), {"21": "colour", "24": "00f003e803e8"})

    def test_uno_lento_no_frena_al_otro(self):
        self.focos_falsos["id0"].demora = 0.4
        focos.controlar("music", activado=True)
        self._esperar(lambda: len(self._colores("id1")) > 15, "el foco lento frenó al otro")
        self.assertLess(len(self._colores("id0")), 8)

    def test_uno_sin_respuesta_no_corta_la_musica_y_se_suma_al_volver(self):
        self.focos_falsos["id0"].responde = False
        focos.controlar("music", activado=True)
        self._esperar(lambda: len(self._colores("id1")) > 3 and musica.SINCRO.espera_a("id0"), "se cortó la música")
        self.assertFalse(musica.SINCRO.activa_en("id0"))
        with self.assertRaisesRegex(RuntimeError, "no responde"):
            focos.estado(focos.cargar()[0])
        self.focos_falsos["id0"].responde = True
        self._esperar(lambda: self._colores("id0"), "no volvió a sumarse")
        self.assertTrue(musica.SINCRO.activa_en("id0"))

    def test_si_se_corta_a_mitad_se_reconecta(self):
        focos.controlar("music", activado=True)
        self._esperar(lambda: self._colores("id0"), "no arrancó")
        self.focos_falsos["id0"].responde = False
        self._esperar(lambda: musica.SINCRO.espera_a("id0"), "no notó el corte")
        self.focos_falsos["id0"].responde = True
        self._esperar(lambda: musica.SINCRO.activa_en("id0"), "no se reconectó")

    def test_ninguno_responde(self):
        for foco in self.focos_falsos.values():
            foco.responde = False
        focos.controlar("music", activado=True)
        self._esperar(lambda: not musica.SINCRO.activa, "siguió sin focos")
        self.assertIn("no responde", musica.SINCRO.error)

    def test_frases_para_los_dos(self):
        for frase in ("sincroniza los dos focos con la música", "que las dos luces sigan la música",
                      "sincroniza ambos focos con la música", "sincroniza todas las luces con la música"):
            with self.subTest(frase=frase):
                self.assertEqual(focos.detectar(frase),
                                 ("lights_control", {"light": "todas", "action": "music", "enabled": True}))
        self.assertEqual(focos.detectar("sincroniza las luces con la música"),  # las que eligió el usuario
                         ("lights_control", {"action": "music", "enabled": True}))


class ElegirLasDeLaMusicaTests(_ConMusica):
    """2026-12-24 (pedido del usuario): elegir qué luces siguen la música, p. ej. la de la PC y los ventiladores."""

    def setUp(self):
        super().setUp()
        focos.guardar([*focos.cargar(), focos.Foco("Living", "id2", "", "clave")])
        self.focos_falsos["id2"] = FocoDeMusica()
        self.addCleanup(setattr, musica.SINCRO, "sensibilidad", musica.SINCRO.sensibilidad)
        self.addCleanup(musica.SINCRO.detener)

    def _siguen(self):
        return {f.id for f in musica.SINCRO.focos} if musica.SINCRO.activa else set()

    def _elegidas(self):
        return {f.id for f in focos.cargar() if f.musica}

    def test_nombrarlas_las_deja_elegidas(self):
        self.assertIn("«PC», «Living»", focos.controlar("music", "pc y living", activado=True))
        self.assertEqual((self._siguen(), self._elegidas()), ({"id1", "id2"}, {"id1", "id2"}))
        focos.controlar("music", activado=False)
        focos.controlar("music", activado=True, estilo="pulso")  # sin decir cuáles: las mismas
        self.assertEqual(self._siguen(), {"id1", "id2"})
        self._esperar(lambda: self._colores("id1") and self._colores("id2"), "no llegaron los colores")
        self.assertEqual(self.focos_falsos["id0"].ordenes, [])

    def test_sumar_y_sacar_sin_cortar_a_las_demas(self):
        self.focos_falsos["id0"].dps.update({"20": True, "21": "white"})
        focos.controlar("music", "cuarto y pc", activado=True)
        self._esperar(lambda: self._colores("id0") and self._colores("id1"), "no arrancó")
        hilo = musica.SINCRO._hilo
        emisor = musica.SINCRO._emisores["id1"]
        self.assertEqual(focos.controlar("music_remove", "cuarto"), "La luz «Cuarto» ya no sigue la música.")
        self.assertEqual((self._siguen(), self._elegidas()), ({"id1"}, {"id1"}))
        self.assertEqual(self.focos_falsos["id0"].dps["21"], "white")  # volvió a como estaba
        cuantos = len(self._colores("id0"))
        self.assertEqual(focos.controlar("music_add", "living"), "La luz «Living» ahora sigue la música.")
        self._esperar(lambda: len(self._colores("id2")) > 3, "la nueva no recibe colores")
        self.assertEqual(len(self._colores("id0")), cuantos)
        self.assertIs(musica.SINCRO._hilo, hilo)
        self.assertIs(musica.SINCRO._emisores["id1"], emisor)  # la que ya la seguía no se cortó
        self.assertEqual(focos.controlar("music", activado=True, estilo="suave", nivel=90).split()[0], "Ahora")
        self.assertEqual(self._siguen(), {"id1", "id2"})

    def test_sin_musica_solo_se_elige_y_queda_al_menos_una(self):
        self.assertEqual(focos.controlar("music_remove", "cuarto"), "La luz «Cuarto» no va a seguir la música.")
        focos.controlar("music_remove", "pc")
        with self.assertRaisesRegex(ValueError, "al menos una"):
            focos.controlar("music_remove", "living")
        self.assertEqual((self._elegidas(), musica.SINCRO.activa), ({"id2"}, False))
        focos.controlar("music", activado=True)
        self.assertEqual(self._siguen(), {"id2"})
        self.assertEqual(focos.controlar("music_remove", "living"), "Las luces dejaron de seguir la música.")
        self.assertEqual((self._elegidas(), musica.SINCRO.activa), ({"id2"}, False))

    def test_una_orden_a_mano_suelta_solo_esa(self):
        focos.controlar("music", "todas", activado=True)
        self._esperar(lambda: all(self._colores(i) for i in ("id0", "id1", "id2")), "no arrancó")
        focos.controlar("off", "cuarto")
        self.assertEqual(self._siguen(), {"id1", "id2"})
        self.assertFalse(self.focos_falsos["id0"].dps["20"])
        self.assertEqual(self._elegidas(), {"id0", "id1", "id2"})  # para la próxima sigue elegida

    def test_el_color_de_cada_momento_para_la_habitacion(self):
        self.assertEqual(musica.SINCRO.en_vivo(), {})
        focos.controlar("music", "pc", activado=True)
        self._esperar(lambda: self._colores("id1"), "no arrancó")
        vivo = musica.SINCRO.en_vivo()
        self.assertEqual(set(vivo), {"id1"})
        self.assertRegex(vivo["id1"]["color"], "^#[0-9a-f]{6}$")

    def test_frases(self):
        for frase, accion, nombres in (
                ("sincronizá la luz de la PC con la del living con la música", "music", ["PC", "Living"]),
                ("sincronizá la luz del cuarto y la de la PC con la música", "music", ["Cuarto", "PC"]),
                ("sincronizá con la música la luz de la PC y del living", "music", ["PC", "Living"]),
                ("sincronizá solo la luz de la PC con la música", "music", ["PC"]),
                ("sacá la luz del cuarto de la música", "music_remove", ["Cuarto"]),
                ("dejá de sincronizar la luz de la PC", "music_remove", ["PC"]),
                ("que la luz del cuarto no siga la música", "music_remove", ["Cuarto"]),
                ("sumá la luz del cuarto a la música", "music_add", ["Cuarto"]),
                ("que la luz del living también siga la música", "music_add", ["Living"])):
            with self.subTest(frase=frase):
                herramienta, argumentos = focos.detectar(frase)
                self.assertEqual((herramienta, argumentos["action"]), ("lights_control", accion))
                self.assertEqual([f.nombre for f in focos.elegir(argumentos["light"], focos.cargar())], nombres)
        for frase in ("dejá de sincronizar las luces", "pará la sincronización"):
            self.assertEqual(focos.detectar(frase), ("lights_control", {"action": "music", "enabled": False}))


class OrdenesConAlgoMasTests(Base):
    """2026-12-18 (lo notó el usuario): «apaga la luz de pc y el quipo dentro de 15 minutos» le puso el temporizador al
    foco «PC» y no apagó la computadora, sin avisar."""

    def setUp(self):
        super().setUp()
        focos.guardar([focos.Foco("Cuarto", "id0", "", "k", 3.5, "Cama"), focos.Foco("PC", "id1", "", "k", 3.5, "pc")])

    def test_el_foco_no_se_queda_con_el_resto_de_la_frase(self):
        for frase in ("apaga la luz de pc y el quipo dentro de 15 minutos", "apaga la luz del cuarto y la pc en 10 minutos",
                      "prende la luz de la pc y pausa la musica", "apaga la luz de la pc y el equipo",
                      "apaga la luz del cuarto a las 23:30"):
            with self.subTest(frase=frase):
                self.assertIsNone(focos.detectar(frase))

    def test_lo_que_si_son_focos_sigue_igual(self):
        casos = {"apaga la luz de la pc": ("la pc", "off"), "apaga la luz del cuarto y de la pc": ("cuarto y de la pc", "off"),
                 "apaga la luz de la pc en 15 minutos": ("la pc", "timer"), "prende la luz de la cama": ("la cama", "on"),
                 "apaga la luz del cuarto ahora": ("cuarto ahora", "off")}
        for frase, (luz, accion) in casos.items():
            with self.subTest(frase=frase):
                _herramienta, argumentos = focos.detectar(frase)
                self.assertEqual((argumentos["light"], argumentos["action"]), (luz, accion))
        self.assertEqual(len(focos.elegir("cuarto y de la pc", focos.cargar())), 2)

    def test_luz_y_equipo_se_programan_juntos(self):
        import jarvis_routines

        casos = {"apaga la luz de pc y el quipo dentro de 15 minutos": "pc",
                 "apagar la pc y apagar la luz pc dentro de 15 minutos": "pc",
                 "apagar la pc y el foco de la pc dentro de 15 minutos": "pc",
                 "apagar la pc y apagar la luz smart dentro de 15 minutos": "todas",
                 "dentro de 1 hora apaga las luces y la pc": "todas",
                 "apagá la luz del cuarto y la pc a las 23:30": "cuarto"}
        with patch.object(jarvis_routines, "listar_rutinas", return_value=[]):
            for frase, luz in casos.items():
                with self.subTest(frase=frase):
                    self.assertIsNone(focos.detectar(frase))
                    rutina = jarvis_routines.parsear_solicitud_creacion(frase)
                    self.assertTrue(rutina.once)
                    self.assertEqual(json.loads(rutina.steps_json), [
                        {"tool": "lights_control", "arguments": {"action": "off", "light": luz}},
                        {"tool": "power_control", "arguments": {"action": "shutdown"}}])
            solo = jarvis_routines.parsear_solicitud_creacion("apaga la pc en 15 minutos")
            self.assertEqual(len(json.loads(solo.steps_json)), 1)
            self.assertIsNone(jarvis_routines.parsear_solicitud_creacion("apaga la luz del baño y la pc en 10 minutos"))


class JuegoTests(Base):
    """2026-12-18 (pedido del usuario): la vida de GTA VI en el foco del techo y los golpes en el de la PC."""

    @staticmethod
    def _pantalla(vida, *, fondo=(255, 255, 255), rojo=0.0, fila=37, largo=311):
        """La esquina de la ventana con la barra como la dibuja el juego (medida en la grabación del 2026-12-18)."""
        imagen = np.zeros((130, 480, 3), dtype=np.uint8)
        imagen[:] = fondo
        if vida is None:
            return imagen
        imagen[fila:fila + 20, 84:86 + largo + 2] = (57, 55, 76)
        imagen[fila + 2:fila + 18, 86:86 + largo] = (241, 197, 212)
        lleno, golpe = round(largo * vida), round(largo * rojo)
        imagen[fila + 2:fila + 18, 86:86 + lleno] = 255
        if golpe:
            imagen[fila + 2:fila + 18, 86 + lleno:88 + lleno] = (57, 55, 76)
            imagen[fila + 2:fila + 18, 88 + lleno:88 + lleno + golpe] = (255, 92, 113)
        for y in range(fila + 2, fila + 18, 6):  # la marca punteada
            imagen[y:y + 3, 326:328] = (57, 55, 76)
        return imagen

    def test_lee_la_vida(self):
        lector = juego.LectorVida(juego.GTA6)
        for vida in (1.0, 0.94, 0.77, 0.5, 0.2, 0.05, 0.0):
            for fondo in ((255, 255, 255), (20, 18, 25), (90, 140, 200)):
                with self.subTest(vida=vida, fondo=fondo):
                    self.assertAlmostEqual(lector.leer(self._pantalla(vida, fondo=fondo)), vida, delta=0.015)
        self.assertAlmostEqual(lector.leer(self._pantalla(0.4, rojo=0.12)), 0.4, delta=0.015)

    def test_sin_barra_no_inventa(self):
        lector = juego.LectorVida(juego.GTA6)
        for fondo in ((255, 255, 255), (0, 0, 0), (241, 197, 212), (90, 140, 200)):
            self.assertIsNone(lector.leer(self._pantalla(None, fondo=fondo)))
        lila = self._pantalla(None, fondo=(120, 170, 230))  # la de concentración, sola
        lila[49:69, 84:243], lila[51:67, 86:241] = (57, 55, 76), (253, 236, 254)
        for _ in range(11):
            self.assertIsNone(lector.leer(lila))

    def test_la_barra_puede_correrse_o_alargarse(self):
        lector = juego.LectorVida(juego.GTA6)
        leidas = [lector.leer(self._pantalla(0.6, fila=61)) for _ in range(11)]
        self.assertAlmostEqual(leidas[-1], 0.6, delta=0.015)
        lector = juego.LectorVida(juego.GTA6)
        for _ in range(5):
            lector.leer(self._pantalla(1.0, largo=370))
        self.assertAlmostEqual(lector.leer(self._pantalla(0.5, largo=370)), 0.5, delta=0.02)

    # --- El diseño de diciembre de 2026 (medido en la grabación del usuario del 2026-12-21) ---
    @staticmethod
    def _rosa(vida, *, antes=None, fondo=(70, 80, 100), critica=False, claro=True, aparece=False, segunda=None,
              ancho=242, icono=False, zona=480):
        """La barra nueva: ``antes`` es la vida de antes del golpe (lo recién perdido va en rojo vivo). ``ancho``: el largo total."""
        imagen = np.zeros((160, zona, 3), dtype=np.uint8)
        imagen[:] = fondo
        marco = (39, 38, 56)
        if vida is not None:
            if icono:
                y, x = np.mgrid[0:160, 0:zona]
                distancia = np.hypot(y - 48, x - 60)
                imagen[distancia <= 17.5], imagen[distancia <= 15.5], imagen[distancia <= 7] = marco, (76, 76, 76), (255, 231, 255)
            queda = (255, 48, 64) if critica and claro else (156, 18, 18) if critica else (
                217, 159, 179) if aparece else (254, 223, 255)
            falta = (156, 18, 18) if critica else (178, 145, 156)
            imagen[37:59, 82:86 + ancho], fin = marco, 84 + round(ancho * vida)
            imagen[39:57, 84:84 + ancho], imagen[39:57, 84:fin] = falta, queda
            if antes is not None:
                hasta = 84 + round(ancho * antes)
                imagen[39:57, fin + 1:hasta] = (255, 79, 89)
                imagen[39:57, hasta:hasta + 1] = marco
            if vida < 0.99:
                imagen[39:57, fin:fin + 2] = marco
            medio = 84 + ancho // 2
            imagen[39:57, medio - 3:medio + 3], imagen[39:57, medio - 1:medio + 1] = marco, (251, 244, 248)
        if segunda:
            imagen[77:99, 82:256], imagen[79:97, 84:254] = marco, segunda
        return imagen

    def test_barra_nueva(self):
        lector = juego.LectorRosa()
        for fondo in ((70, 80, 100), (20, 18, 25), (225, 228, 235), (140, 60, 70)):
            for vida in (1.0, 0.89, 0.72, 0.54, 0.46, 0.28, 0.19):
                with self.subTest(vida=vida, fondo=fondo):
                    self.assertAlmostEqual(lector.leer(self._rosa(vida, fondo=fondo)), vida, delta=0.012)
                    self.assertFalse(lector.rojo)
            self.assertAlmostEqual(lector.leer(self._rosa(0.72, antes=0.8, fondo=fondo)), 0.72, delta=0.012)
            self.assertTrue(lector.rojo)
            self.assertIsNone(lector.leer(self._rosa(None, fondo=fondo)))
            self.assertIsNone(lector.leer(self._rosa(0.0, fondo=fondo)))  # toda «perdida» y quieta: está apareciendo
            self.assertEqual(lector.leer(self._rosa(0.0, antes=0.4, fondo=fondo)), 0.0)  # un golpe que se llevó lo que quedaba

    def test_con_poca_vida_late_y_la_vida_no_cambia(self):
        lector = juego.LectorRosa()
        for vida in (0.14, 0.045):
            for claro in (True, False):  # lo que queda, igual de oscuro que lo perdido: solo la raya lo separa
                self.assertAlmostEqual(lector.leer(self._rosa(vida, critica=True, claro=claro, fondo=(140, 40, 50))), vida, delta=0.01)
                self.assertTrue(lector.critica)

    def test_una_pelea_entera_con_la_barra_nueva(self):
        """2026-12-21: 45 minutos de juego y ni un golpe, porque la barra cambió de diseño."""
        ojo, marcador, ahora, golpes = juego.Ojo(juego.GTA6), juego.Marcador(), 0.0, 0
        cuadros = [self._rosa(None)] * 20 + [self._rosa(1.0, aparece=True)] + [self._rosa(1.0)] * 10
        antes = 1.0
        for vida in (0.89, 0.8, 0.72, 0.6, 0.46, 0.28):
            cuadros += [self._rosa(vida, antes=antes)] * 6 + [self._rosa(vida)] * 12
            antes = vida
        for vida in (0.14, 0.045):
            cuadros += [self._rosa(vida, critica=True, claro=i % 6 < 3) for i in range(24)]
        for imagen in cuadros:
            vista = ojo.leer(imagen, 1440)
            golpes += marcador.anotar(vista.vida, ahora, vista.combate, vista.rojo) > 0
            ahora += 0.05
        self.assertEqual(golpes, 8)
        self.assertAlmostEqual(marcador.vida, 0.045, delta=0.01)
        self.assertTrue(marcador.en_combate(ahora))
        for _ in range(60):  # la barra se va unos segundos después del último golpe
            marcador.anotar(ojo.leer(self._rosa(None), 1440).vida, ahora)
            ahora += 0.05
        self.assertTrue(marcador.muerto)

    def test_reconoce_cada_diseno_y_no_se_confunde_cuando_aparece(self):
        ojo = juego.Ojo(juego.GTA6)
        self.assertIsNone(ojo.leer(self._rosa(1.0, aparece=True), 1440).vida)  # el lector viejo leía «vida 0»
        self.assertIsNone(ojo._conocido)
        for _ in range(3):
            vista = ojo.leer(self._rosa(0.72), 1440)
        self.assertAlmostEqual(vista.vida, 0.72, delta=0.012)
        vieja = np.zeros((164, 490, 3), dtype=np.uint8) + 255
        vieja[:130, :480] = self._pantalla(0.5)
        ojo = juego.Ojo(juego.GTA6)
        for _ in range(juego.Ojo.PARA_RECONOCER_LA_VIEJA + 1):
            vista = ojo.leer(vieja, 1409)
        self.assertAlmostEqual(vista.vida, 0.5, delta=0.015)

    def test_corriendo_no_se_vuelve_al_diseno_viejo(self):
        """2026-12-26: jugando, después de un rato sin la barra de vida se adoptó el lector viejo, que tomaba otra barra por una
        vida vacía: los ventiladores se apagaban 4 s como si hubiera muerto, 19 veces en 13 minutos."""
        otra = np.zeros((164, 490, 3), dtype=np.uint8) + 255
        otra[:130, :480] = self._pantalla(0.0)
        for conocida in (True, False):  # habiendo visto ya la barra nueva, y sin haberla visto
            with self.subTest(conocida=conocida):
                ojo, marcador, ahora = juego.Ojo(juego.GTA6), juego.Marcador(), 0.0
                cuadros = [(self._rosa(1.0), 1440)] * 5 if conocida else []
                cuadros += [(self._rosa(None), 1440)] * 220 + ([(otra, 1409)] * 30 + [(self._rosa(None), 1440)] * 40) * 3
                for imagen, alto in cuadros:
                    vista = ojo.leer(imagen, alto)
                    marcador.anotar(vista.vida, ahora, vista.combate, vista.rojo)
                    self.assertFalse(marcador.muerto, ahora)
                    ahora += 0.05
                for _ in range(4):
                    vista = ojo.leer(self._rosa(0.6), 1440)
                self.assertAlmostEqual(vista.vida, 0.6, delta=0.012)

    def test_la_barra_llena_apareciendo_de_a_poco_no_es_una_muerte(self):
        """2026-12-26: a medio aparecer sobre algo oscuro, el rosa de la vida queda del color de lo perdido: «vida 0» y luces
        apagadas 4 s, con el personaje vivo."""
        for fondo in ((8, 8, 12), (30, 30, 40), (70, 80, 100)):
            for vida in (1.0, 0.5):
                nada, barra = self._rosa(None, fondo=fondo).astype(float), self._rosa(vida, fondo=fondo).astype(float)
                ojo, marcador, ahora = juego.Ojo(juego.GTA6), juego.Marcador(), 0.0
                for _ in range(5):
                    marcador.anotar(ojo.leer(self._rosa(1.0), 1440).vida, ahora)
                    ahora += 0.05
                for cuanto in (0, 0.2, 0.4, 0.45, 0.5, 0.55, 0.6, 0.65, 0.7, 0.8, 0.9, 1, 0.8, 0.7, 0.65, 0.6, 0.55, 0.5, 0.4, 0):
                    for _ in range(3):
                        vista = ojo.leer((nada + (barra - nada) * cuanto).astype(np.uint8), 1440)
                        marcador.anotar(vista.vida, ahora, vista.combate, vista.rojo)
                        self.assertFalse(marcador.muerto, (fondo, vida, cuanto))
                        ahora += 0.05
                for _ in range(80):  # y después de que se va, tampoco
                    marcador.anotar(None, ahora)
                    self.assertFalse(marcador.muerto, (fondo, vida, ahora))
                    ahora += 0.05

    def test_una_muerte_dudosa_deja_la_imagen(self):
        import jarvis_core as core

        guion = juego.GuionJuego(juego.GTA6, {"a": "vida"})
        ojo = juego.Ojo(juego.GTA6)
        ojo.leer(self._rosa(0.05, critica=True), 1440)
        with tempfile.TemporaryDirectory() as carpeta, patch.object(core, "APP_DIR", Path(carpeta)):
            foto = Path(carpeta) / "logs" / "juego_muerte_dudosa.png"
            for con_pantalla in (True, False):
                guion.marcador.muerto = True
                guion.revisar_muerte(ojo, con_pantalla)
                guion.marcador.muerto = False
                guion.revisar_muerte(ojo, False)
                self.assertEqual(foto.exists(), not con_pantalla)

    def test_la_barra_nueva_reemplaza_a_la_vieja(self):
        vieja = np.zeros((164, 490, 3), dtype=np.uint8) + 255
        vieja[:130, :480] = self._pantalla(0.5)
        ojo = juego.Ojo(juego.GTA6)
        for _ in range(juego.Ojo.PARA_RECONOCER_LA_VIEJA + 1):
            ojo.leer(vieja, 1409)
        self.assertIsInstance(ojo._conocido, juego.LectorVida)
        for _ in range(4):
            vista = ojo.leer(self._rosa(0.3), 1440)
        self.assertIsInstance(ojo._conocido, juego.LectorRosa)
        self.assertAlmostEqual(vista.vida, 0.3, delta=0.012)

    def test_la_barra_nueva_en_otra_resolucion(self):
        from PIL import Image

        ojo, grande = juego.Ojo(juego.GTA6), self._rosa(0.6)
        chica = np.asarray(Image.fromarray(grande).resize((360, 120), Image.Resampling.BILINEAR))  # 1080 px de alto
        for _ in range(4):
            vista = ojo.leer(chica, 1080)
        self.assertAlmostEqual(vista.vida, 0.6, delta=0.02)

    def test_la_pantalla_de_muerte(self):
        rng = np.random.default_rng(3)
        gris = rng.integers(20, 220, (72, 2560, 1)).astype(np.float32)
        muerte = (gris * (1.0, 0.12, 0.16) + (30, 0, 0)).clip(0, 255).astype(np.uint8)
        muerte[20:40, 900:1400] = 255  # algo blanco encima no la esconde
        self.assertTrue(juego.pantalla_de_muerte(muerte))
        poca_vida = (gris * (0.9, 0.75, 0.7)).astype(np.uint8)  # teñido, no rojo
        poca_vida[:, :600] = muerte[:, :600]  # los bordes, sí
        calle = rng.integers(0, 255, (72, 2560, 3)).astype(np.uint8)
        for otra in (poca_vida, calle, np.zeros_like(calle), np.full_like(calle, 250)):
            self.assertFalse(juego.pantalla_de_muerte(otra))

    def test_morir_de_un_tiro_con_media_vida(self):
        """2026-12-21: la barra se va sin mostrar el golpe final; con más del 35 % no se enteraba."""
        m = juego.Marcador()
        for i, vida in enumerate([0.6] * 20 + [None] * 40):
            m.anotar(vida, i * 0.05)
        self.assertFalse(m.muerto)  # se escondió: no dice nada
        m.anotar(None, 3.0, muerte=True)
        self.assertTrue(m.muerto)
        self.assertEqual(juego.color_vida(m.vida, m.muerto), (0, 1000, juego.BRILLO_MINIMO))
        for i in range(300):  # el cartel y la pantalla negra: muerto todo ese rato
            m.anotar(None, 3.0 + i * 0.05, muerte=True)
            self.assertTrue(m.muerto)
        m.anotar(None, 18.0)  # se ve el juego otra vez: reapareció
        self.assertEqual((m.muerto, m.vida), (False, 1.0))
        for i in range(1000):  # si la pantalla se quedara así, el foco no queda apagado para siempre ni titila
            m.anotar(None, 20.0 + i * 0.05, muerte=True)
            self.assertEqual(m.muerto, i * 0.05 <= juego.ESPERA_TRAS_MORIR_S)
        nuevo = juego.Marcador()  # en el menú, antes de ver la barra, una pantalla roja no es una muerte
        nuevo.anotar(None, 0.0, muerte=True)
        self.assertFalse(nuevo.muerto)

    def test_la_muerte_se_nota_apenas_se_va_la_barra(self):
        """2026-12-21: hasta que salía el cartel (~2 s) el techo seguía en el color de la vida (amarillo)."""
        gris = np.random.default_rng(3).integers(20, 220, (72, 2560, 1)).astype(np.float32)
        destenida = (gris * (1.0, 0.7, 0.75)).astype(np.uint8)
        roja = (gris * (1.0, 0.12, 0.16) + (30, 0, 0)).clip(0, 255).astype(np.uint8)
        calle = np.random.default_rng(4).integers(0, 255, (72, 2560, 3)).astype(np.uint8)
        negra = np.zeros_like(calle)
        reloj = [0.0]

        def ver(pantalla, franja, segundos, sin_barra=1.0):
            visto = []
            for _ in range(round(segundos / 0.1)):
                reloj[0] += 0.1
                visto.append(pantalla.anotar(franja if isinstance(franja, list) else [franja] * 2, sin_barra, reloj[0]))
            return visto

        pantalla = juego.PantallaMuerte()
        self.assertFalse(any(ver(pantalla, destenida, 1, sin_barra=60)))  # sin barra hace rato: un atardecer
        self.assertFalse(any(ver(pantalla, [destenida, calle], 1)))  # solo la mitad
        self.assertEqual(ver(pantalla, destenida, 0.3), [False, False, True])
        # Lo que pasó de verdad: a los 0,7 s la imagen deja de parecer desteñida y recién a los 2 s llega el rojo.
        for franja, segundos in ((calle, 1.5), (roja, 4), (calle, 0.5), (roja, 0.3), (negra, 8)):
            self.assertTrue(all(ver(pantalla, franja, segundos)))
        self.assertFalse(pantalla.barra(reloj[0]))  # un cuadro suelto leído como barra no la termina
        self.assertTrue(all(ver(pantalla, calle, 0.9)))
        self.assertFalse(ver(pantalla, calle, 0.5)[-1])
        self.assertFalse(any(ver(pantalla, roja, 5)))  # ni empieza otra apenas reaparece
        self.assertTrue(pantalla.barra(reloj[0]))  # con la barra a la vista, sí se puede volver a morir
        self.assertTrue(ver(pantalla, roja, 2, sin_barra=90)[-1])  # el rojo pleno que dura vale siempre
        self.assertFalse(pantalla.barra(reloj[0]))
        self.assertTrue(pantalla.barra(reloj[0] + 1))  # la barra que sigue ahí: reapareció
        ver(pantalla, destenida, 0.5)
        self.assertFalse(ver(pantalla, calle, 6)[-1])  # nunca llegó el rojo: no era una muerte

    def test_un_destello_rojo_no_es_una_muerte(self):
        """2026-12-30, 22:19: algo rojo llenó la pantalla menos de 1 s y los ventiladores se apagaron con el personaje vivo."""
        gris = np.random.default_rng(3).integers(20, 220, (72, 2560, 1)).astype(np.float32)
        roja = (gris * (1.0, 0.12, 0.16) + (30, 0, 0)).clip(0, 255).astype(np.uint8)
        calle = np.random.default_rng(4).integers(0, 255, (72, 2560, 3)).astype(np.uint8)
        for cada in (0.1, 0.2):  # se mira más seguido apenas se va la barra
            for sin_barra in (1.0, 60.0):
                pantalla, ahora = juego.PantallaMuerte(), 0.0
                for franja, segundos in ((calle, 1), (roja, 1.2), (calle, 3), (roja, 1.2), (calle, 3)):
                    for _ in range(round(segundos / cada)):
                        ahora += cada
                        self.assertFalse(pantalla.anotar([franja] * 2, sin_barra, ahora), (cada, sin_barra, ahora))
                visto = [pantalla.anotar([roja] * 2, sin_barra, ahora + i * cada) for i in range(1, round(3.3 / cada))]
                self.assertTrue(visto[-1])  # las de verdad: rojo más de 3 s

    def test_la_barra_mide_distinto_segun_la_partida(self):
        """2026-12-30: con una barra de 184 px se leía 37 % con la mitad de la vida (naranja) y de día no se veía nunca."""
        for ancho in (150, 184, 242, 270, 340, 420, 560, 680):
            for fondo in ((4, 2, 1), (70, 80, 100), (225, 228, 235)):
                lector = juego.LectorRosa()
                for vida in (1.0, 0.8, 0.6, 0.3):
                    with self.subTest(ancho=ancho, fondo=fondo, vida=vida):
                        self.assertAlmostEqual(lector.leer(self._rosa(vida, ancho=ancho, fondo=fondo, zona=800)), vida, delta=0.02)
                self.assertAlmostEqual(lector.leer(self._rosa(0.1, ancho=ancho, critica=True, fondo=fondo, zona=800)), 0.1, delta=0.02)
        self.assertEqual(juego.color_vida(1.0)[0], juego.VERDE)

    def test_cambiar_de_personaje_cambia_el_largo_de_la_barra(self):
        ojo, marcador, ahora = juego.Ojo(juego.GTA6), juego.Marcador(), 0.0
        for ancho in (242, 184, 270, 184):
            for _ in range(10):
                vista = ojo.leer(self._rosa(1.0, ancho=ancho, icono=True), 1440)
                self.assertEqual(marcador.anotar(vista.vida, ahora, vista.combate, vista.rojo, hay_barra=vista.hay_barra), 0)
                self.assertFalse(marcador.muerto)
                ahora += 0.05
            self.assertEqual((vista.vida, marcador.vida), (1.0, 1.0))

    def test_cambiar_de_protagonista_no_es_un_golpe(self):
        """2026-12-30: el juego tiene dos protagonistas, cada uno con su barra, que además se extiende."""
        nada = self._rosa(None)
        for escondida in (0, 60):
            ojo, marcador, reloj = juego.Ojo(juego.GTA6), juego.Marcador(), [0.0]

            def ver(imagen, veces):
                golpes = 0
                for _ in range(veces):
                    v = ojo.leer(imagen, 1440)
                    golpes += marcador.anotar(v.vida, reloj[0], v.combate, v.rojo, hay_barra=v.hay_barra, otra_barra=v.otra_barra) > 0
                    self.assertFalse(marcador.muerto)
                    reloj[0] += 0.05
                return golpes

            for ancho, vida in ((242, 1.0), (184, 0.6), (242, 0.9), (184, 0.3), (270, 0.3), (270, 0.3)):
                with self.subTest(escondida=escondida, ancho=ancho, vida=vida):
                    self.assertEqual(ver(nada, escondida) + ver(self._rosa(vida, ancho=ancho, icono=True), 20), 0)
                    self.assertAlmostEqual(marcador.vida, vida, delta=0.02)
            self.assertEqual(ver(self._rosa(0.2, ancho=270, icono=True), 20), 1)  # y un golpe de verdad se sigue contando
        ojo = juego.Ojo(juego.GTA6)  # la barra del corazón: tampoco es combate
        ojo.lectores[1]._reloj = lambda: 0.0
        with patch.object(juego, "_guardar_imagen"):
            for largo, vida in ((269, 1.0), (200, 0.6)):
                for _ in range(20):
                    vista = ojo.leer(self._corazon(vida, largo=largo), 1440)
                    self.assertFalse(vista.combate)
                self.assertAlmostEqual(vista.vida, vida, delta=0.02)

    def test_la_barra_a_la_vista_no_es_una_muerte_aunque_no_se_entienda(self):
        """2026-12-30: con poca vida y una barra que dejaba de leerse, se suponía una muerte: 6 apagados en una hora."""
        rara = self._rosa(0.5, icono=True)
        rara[39:57, 84:326] = (90, 200, 40)
        ojo, marcador, ahora = juego.Ojo(juego.GTA6), juego.Marcador(), 0.0
        for imagen, veces in ((self._rosa(0.08, critica=True, icono=True), 20), (rara, 200)):
            for _ in range(veces):
                with patch.object(juego, "_guardar_imagen"):
                    vista = ojo.leer(imagen, 1440)
                self.assertTrue(vista.hay_barra)
                marcador.anotar(vista.vida, ahora, vista.combate, vista.rojo, hay_barra=vista.hay_barra)
                self.assertFalse(marcador.muerto, ahora)
                ahora += 0.05
        self.assertIsNone(vista.vida)
        self.assertFalse(ojo.leer(self._rosa(None), 1440).hay_barra)

    def test_la_barra_que_se_va_a_negro_no_es_una_muerte(self):
        """Un menú o una carga con poca vida: pantalla negra sin pasar por el rojo."""
        for negra in (True, False):
            m = juego.Marcador()
            for i in range(20):
                m.anotar(0.09, i * 0.05)
            for i in range(20, 60):
                m.anotar(None, i * 0.05, negra=negra and 24 <= i < 40)
            self.assertEqual(m.muerto, not negra)
            m.anotar(None, 3.1, muerte=True)
            self.assertTrue(m.muerto)  # la pantalla de «MORISTE» vale igual

    def test_la_barra_de_concentracion_sola_se_conoce(self):
        imagen = self._rosa(None)
        imagen[49:71, 82:270], imagen[51:69, 84:268] = (39, 38, 56), (208, 172, 255)
        self.assertTrue(juego.LectorRosa().en_combate(imagen, None))
        self.assertFalse(juego.barra_desconocida(imagen))

    def test_correr_no_es_combate(self):
        lector = juego.LectorRosa()
        energia, concentracion = (150, 255, 255), (208, 172, 255)
        self.assertFalse(lector.en_combate(self._rosa(1.0, segunda=energia), 1.0))
        self.assertTrue(lector.en_combate(self._rosa(0.8, segunda=concentracion), 0.8))
        self.assertTrue(lector.en_combate(self._rosa(0.8), 0.8))
        self.assertFalse(lector.en_combate(self._rosa(None), None))

    # --- El diseño del 2026-12-30 (medido en las imágenes que guardó Jarvis mientras el usuario jugaba) ---
    @staticmethod
    def _corazon(vida, *, recien=0.0, fondo=(107, 98, 84), falta=(137, 110, 120), critica=False, concentracion=1.0, largo=269,
                 barras=("energia", "concentracion")):
        """``barras``: las que se ven además de la vida, en orden. ``vida=None``: solo ellas (la primera, a la altura de apuntar)."""
        imagen = np.zeros((160, 480, 3), dtype=np.uint8)
        imagen[:] = fondo
        marco, y, x = (32, 32, 44), *np.mgrid[0:160, 0:480]
        otras = {"energia": (198, 1.0, (111, 228, 207), (118, 234, 214)), "concentracion": (212, concentracion, (159, 130, 249), (165, 136, 255))}
        dibujar = [] if vida is None else [(38, largo, vida, (238, 167, 192), (244, 173, 198))]
        dibujar += [(fila, *otras[b]) for fila, b in zip((50,) if vida is None else (78, 118), barras)]
        for fila, total, cuanto, color, dibujo in dibujar:
            distancia = np.hypot(y - fila - 10, x - 60)
            imagen[distancia <= 17.5], imagen[distancia <= 15.5], imagen[distancia <= 7] = marco, (58, 58, 58), dibujo
            imagen[fila - 1:fila + 21, 83:85 + total + 2] = marco
            de_vida = fila == 38
            queda, resto = ((200, 30, 34), (156, 18, 18)) if critica and de_vida else (color, falta if de_vida else (60, 60, 70))
            fin = 85 + round(total * cuanto)
            imagen[fila + 1:fila + 19, 85:85 + total], imagen[fila + 1:fila + 19, 85:fin] = resto, queda
            if de_vida:
                imagen[fila + 1:fila + 19, fin:fin + round(total * recien)] = (255, 60, 70)
                if critica:
                    imagen[fila + 1:fila + 19, fin:fin + 2] = marco
                medio = 84 + (total + 1) // 2
                imagen[fila + 1:fila + 19, medio - 2:medio + 3], imagen[fila + 1:fila + 19, medio - 1:medio + 1] = marco, (246, 243, 244)
        return imagen

    def test_la_barra_del_corazon(self):
        for falta in ((120, 84, 96), (30, 30, 40), (178, 145, 156), (90, 20, 25), (240, 240, 240), (107, 98, 84)):
            for fondo in ((107, 98, 84), (20, 18, 25), (225, 228, 235)):
                lector = juego.LectorCorazon()
                for vida in (1.0, 0.93, 0.8, 0.6, 0.5, 0.4, 0.2, 0.06):
                    with self.subTest(falta=falta, fondo=fondo, vida=vida):
                        self.assertAlmostEqual(lector.leer(self._corazon(vida, falta=falta, fondo=fondo)), vida, delta=0.025)
                        self.assertFalse(lector.rojo)
                self.assertAlmostEqual(lector.leer(self._corazon(0.6, recien=0.1, falta=falta, fondo=fondo)), 0.6, delta=0.02)
                self.assertTrue(lector.rojo)
                self.assertIsNone(lector.leer(self._corazon(None, fondo=fondo, barras=())))
        lector = juego.LectorCorazon()
        for vida in (0.15, 0.05):
            self.assertAlmostEqual(lector.leer(self._corazon(vida, critica=True)), vida, delta=0.02)
            self.assertTrue(lector.critica)

    def test_una_pelea_entera_con_la_barra_del_corazon(self):
        """2026-12-30: con un juego recién instalado las luces quedaban en verde, sin seguir la vida ni los golpes."""
        with patch.object(juego, "_guardar_imagen") as guardar:
            reloj = [0.0]
            ojo, marcador, golpes = juego.Ojo(juego.GTA6), juego.Marcador(), 0
            ojo.lectores[1]._reloj = lambda: reloj[0]

            def ver(imagen, veces):
                nonlocal golpes
                for _ in range(veces):
                    vista = ojo.leer(imagen, 1440)
                    golpes += marcador.anotar(vista.vida, reloj[0], vista.combate, vista.rojo) > 0
                    reloj[0] += 0.05

            ver(self._corazon(1.0), 400)  # corriendo 20 s con las tres barras a la vista
            self.assertIsInstance(ojo._conocido, juego.LectorCorazon)
            self.assertEqual((golpes, marcador.vida, marcador.en_combate(reloj[0])), (0, 1.0, False))
            for i, vida in enumerate((0.9, 0.75, 0.6, 0.45, 0.3)):
                ver(self._corazon(vida, recien=0.1 if i % 2 else 0), 20)  # con y sin el tramo rojo
                self.assertEqual(golpes, i + 1)
                self.assertAlmostEqual(marcador.vida, vida, delta=0.02)
                self.assertTrue(marcador.en_combate(reloj[0]))
            ver(self._corazon(0.1, critica=True), 20)
            self.assertEqual((golpes, marcador.muerto), (6, False))
            ver(self._corazon(1.0), 300)  # se curó
            self.assertEqual((golpes, marcador.vida, marcador.en_combate(reloj[0])), (6, 1.0, False))
            ver(self._corazon(1.0, concentracion=0.8), 3)  # apunta con la concentración
            self.assertTrue(marcador.en_combate(reloj[0]))
            self.assertLessEqual(guardar.call_count, juego.Ojo.ESTADOS_GUARDADOS)
            self.assertGreaterEqual(guardar.call_count, 2)

    def test_la_barra_del_corazon_apareciendo_no_es_un_golpe(self):
        for fondo in ((8, 8, 12), (107, 98, 84), (240, 240, 240)):
            nada, barra = self._corazon(None, fondo=fondo, barras=()).astype(float), self._corazon(1.0, fondo=fondo).astype(float)
            barra_sobre = nada.copy()
            barra_sobre[:, 200:] = 255 - nada[:, 200:]  # un fondo de dos colores se trasluce distinto en cada mitad
            for base in (nada, barra_sobre):
                ojo, marcador, ahora = juego.Ojo(juego.GTA6), juego.Marcador(), 0.0
                for cuanto in [1] * 5 + [0.95, 0.9, 0.8, 0.6, 0.4, 0.2, 0, 0.2, 0.4, 0.6, 0.8, 0.9, 0.95, 1]:
                    for _ in range(3):
                        with patch.object(juego, "_guardar_imagen"):
                            vista = ojo.leer((base + (barra - base) * cuanto).astype(np.uint8), 1440)
                        self.assertEqual(marcador.anotar(vista.vida, ahora, vista.combate, vista.rojo), 0, (fondo, cuanto))
                        self.assertFalse(marcador.muerto)
                        ahora += 0.05

    def test_apuntar_o_pelear_es_combate_y_correr_no(self):
        """2026-12-30, pedido del usuario: con el diseño del corazón, la luz de la PC también se pone amarilla al apuntar."""
        for color in ("brillante", "apagado"):  # el mismo juego, con otro brillo
            tono = (lambda i: i) if color == "brillante" else lambda i: np.where(i > 100, i * 0.9, i).astype(np.uint8)
            for vida, barras, esperado in ((1.0, (), True), (0.6, ("concentracion",), True), (None, ("concentracion",), True),
                                           (1.0, ("energia",), False), (1.0, ("energia", "concentracion"), False),
                                           (None, ("energia",), False), (None, (), False)):
                for fondo in ((107, 98, 84), (20, 18, 25), (200, 205, 215)):
                    with self.subTest(vida=vida, barras=barras, fondo=fondo, color=color):
                        imagen = tono(self._corazon(vida, barras=barras, fondo=fondo))
                        self.assertEqual(juego.LectorCorazon().en_combate(imagen, vida), esperado)
                        self.assertFalse(vida is None and juego.barra_desconocida(imagen))  # sola también se conoce
        ojo = juego.Ojo(juego.GTA6)
        with patch.object(juego, "_guardar_imagen") as guardar:
            for _ in range(5):
                ojo.leer(self._corazon(1.0), 1440)
            guardar.reset_mock()
            for _ in range(200):  # apuntando un rato largo
                self.assertTrue(ojo.leer(self._corazon(None, barras=("concentracion",)), 1440).combate)
            guardar.assert_not_called()

    def test_la_barra_del_corazon_puede_medir_distinto(self):
        lector = juego.LectorCorazon()
        for _ in range(4):
            lector.leer(self._corazon(1.0, largo=300))
        self.assertAlmostEqual(lector.leer(self._corazon(0.5, largo=300)), 0.5, delta=0.02)
        for _ in range(10):
            lector.leer(self._corazon(0.5, largo=300, fondo=(20, 18, 25)))  # de noche no se ve dónde termina: queda la medida
        self.assertAlmostEqual(lector.leer(self._corazon(0.5, largo=300)), 0.5, delta=0.02)

    def test_empezar_con_poca_vida_no_deja_el_lector_equivocado(self):
        """Toda roja, la barra es igual en los dos diseños: se corrige cuando se ve el rosa."""
        for con_poca, rosa, esperado in ((self._corazon(0.1, critica=True), self._corazon(0.7), juego.LectorCorazon),
                                         (self._rosa(0.1, critica=True), self._rosa(0.7), juego.LectorRosa)):
            ojo = juego.Ojo(juego.GTA6)
            with patch.object(juego, "_guardar_imagen"):
                for _ in range(5):
                    self.assertLess(ojo.leer(con_poca, 1440).vida or 0, 0.2)
                for _ in range(25):
                    vista = ojo.leer(rosa, 1440)
            self.assertIsInstance(ojo._conocido, esperado)
            self.assertAlmostEqual(vista.vida, 0.7, delta=0.02)

    def test_una_barra_desconocida_se_guarda_una_vez(self):
        otra = np.zeros((160, 480, 3), dtype=np.uint8) + 90
        otra[37:59, 82:360], otra[39:57, 84:358] = (30, 30, 40), (120, 240, 120)
        ojo = juego.Ojo(juego.GTA6)
        guardadas = []
        with patch.object(juego.Ojo, "_guardar", lambda self, _i: (guardadas.append(1), setattr(self, "_guardada", True))):
            for _ in range(200):
                ojo.leer(otra, 1440)
            self.assertEqual(len(guardadas), 1)
            ojo = juego.Ojo(juego.GTA6)
            for _ in range(200):
                ojo.leer(self._rosa(None), 1440)
        self.assertEqual(len(guardadas), 1)

    def test_colores_de_la_vida(self):
        self.assertEqual([juego.color_vida(v)[0] for v in (1.0, 0.75, 0.5, 0.1, 0.0)], [120, 82, 45, 0, 0])
        self.assertEqual(juego.color_vida(0.3, muerto=True), (0, 1000, juego.BRILLO_MINIMO))

    def test_el_latido_es_un_pulso_que_se_apaga(self):
        brillos = [b for _t, b in juego.pasos_latido(0.2)]
        self.assertEqual(brillos[0], 1000)
        self.assertEqual(brillos, sorted(set(brillos), reverse=True))  # solo baja: un pulso por golpe
        self.assertLess(brillos[-1], 60)
        self.assertLess(juego.pasos_latido(0.2)[-1][0], juego.DURACION_LATIDO_S)

    def test_reconoce_la_barra_de_concentracion(self):
        lector = juego.LectorVida(juego.GTA6)
        for fondo in ((255, 255, 255), (20, 18, 25), (120, 170, 230)):
            for fila in (49, 75):  # sola, o debajo de la de vida
                with self.subTest(fondo=fondo, fila=fila):
                    imagen = self._pantalla(0.8 if fila == 75 else None, fondo=fondo)
                    self.assertFalse(lector.concentracion(imagen))
                    imagen[fila:fila + 20, 84:243], imagen[fila + 2:fila + 18, 86:241] = (57, 55, 76), (253, 236, 254)
                    self.assertTrue(lector.concentracion(imagen))

    def test_la_vida_es_sobre_la_barra_entera_y_sigue_debajo_de_la_division(self):
        """2026-12-18 (lo notó el usuario): la barra tiene dos partes y el total son las dos. Con la parte vacía sin
        reconocer, lo blanco que quedaba pasaba por una barra llena y debajo de la división no había golpes."""
        for vacio in ((241, 197, 212), (90, 80, 95), (150, 130, 140), (30, 28, 35), (200, 225, 240)):
            for fondo in ((255, 255, 255), (20, 18, 25), (120, 170, 230)):
                lector, marcador = juego.LectorVida(juego.GTA6), juego.Marcador()
                golpes, ahora = [], 0.0
                for vida in (1.0, 239 / 311, 0.7, 0.55, 0.4, 0.25, 0.1, 0.04):
                    imagen = self._pantalla(vida, fondo=fondo)
                    lleno = round(311 * vida)
                    imagen[39:55, 86 + lleno:397] = vacio
                    if lleno < 239:
                        imagen[39:55, 326:328] = 255  # sobre la parte vacía, la división se ve blanca
                    for _ in range(20):
                        leida = lector.leer(imagen)
                        with self.subTest(vacio=vacio, fondo=fondo, vida=round(vida, 2)):
                            self.assertAlmostEqual(leida, vida, delta=0.01)
                        golpes.append(marcador.anotar(leida, ahora) > 0)
                        ahora += 0.05
                self.assertEqual(sum(golpes), 7)

    def test_justo_debajo_de_la_division(self):
        lector = juego.LectorVida(juego.GTA6)
        for px in range(225, 239):
            imagen = self._pantalla(px / 311)
            imagen[39:55, 326:328] = 255
            self.assertAlmostEqual(lector.leer(imagen) * 311, px, delta=3)

    def test_golpes(self):
        marcador = juego.Marcador()
        golpes = [marcador.anotar(v, i * 0.05) for i, v in enumerate((1.0, 1.0, 0.9, 0.9, 0.9, 1.0, None, None, 0.8, 0.8))]
        self.assertEqual([round(g, 2) for g in golpes], [0, 0, 0, 0.1, 0, 0, 0, 0, 0, 0.2])
        marcador = juego.Marcador()  # una lectura suelta equivocada no es un golpe
        self.assertEqual(sum(marcador.anotar(v, i * 0.05) for i, v in enumerate((1.0, 0.4, 1.0, 1.0))), 0)
        self.assertEqual(marcador.vida, 1.0)

    def test_un_pulso_por_golpe_aunque_la_barra_se_deslice(self):
        """2026-12-18 (pedido del usuario): un disparo contaba dos o tres veces mientras bajaba la barra."""
        def golpes(*tiros, segundos=2.0):
            marcador, vida, cantidad = juego.Marcador(), 1.0, 0
            for i in range(int(segundos / 0.05)):
                ahora = i * 0.05
                objetivo = 1.0 - sum(saca for cuando, saca in tiros if ahora >= cuando)
                vida = objetivo + (vida - objetivo) * 0.6  # se desliza cada vez más lento
                cantidad += marcador.anotar(round(vida * 239) / 239, ahora) > 0
            self.assertAlmostEqual(marcador.vida, objetivo, delta=0.02)
            return cantidad

        for saca in (0.05, 0.1, 0.3, 0.6):
            with self.subTest(saca=saca):
                self.assertEqual(golpes((0.5, saca)), 1)
        self.assertEqual(golpes((0.5, 0.1), (1.1, 0.1)), 2)
        self.assertEqual(golpes((0.5, 0.1), (0.75, 0.15)), 2)  # otro tiro antes de que termine de bajar
        self.assertEqual(golpes((0.5, 0.06), (0.9, 0.06), (1.3, 0.06), (1.7, 0.06), segundos=3), 4)

    def test_al_morir_vuelve_a_verde(self):
        marcador = juego.Marcador()
        for i in range(3):
            marcador.anotar(0.0, i * 0.05)
        self.assertTrue(marcador.muerto)
        marcador.anotar(None, 1.0)
        self.assertTrue(marcador.muerto)
        marcador.anotar(None, 1.0 + juego.ESPERA_TRAS_MORIR_S + 0.1)
        self.assertEqual((marcador.vida, marcador.muerto), (1.0, False))
        self.assertEqual(marcador.anotar(0.6, 20) + marcador.anotar(0.6, 20.05), 0)  # era una suposición, no un golpe
        self.assertEqual(marcador.vida, 0.6)

    def test_muere_si_la_barra_desaparece_tras_un_golpe_con_poca_vida(self):
        def jugar(vida, espera):
            marcador = juego.Marcador()
            for i, v in enumerate((1.0, 1.0, vida, vida)):
                marcador.anotar(v, i * 0.05)
            for i in range(20):
                marcador.anotar(vida, 0.2 + i * espera / 20)
            for i in range(20):
                marcador.anotar(None, 0.2 + espera + i * 0.05)
            return marcador.muerto

        self.assertTrue(jugar(0.2, 0.5))
        self.assertFalse(jugar(0.2, 5))  # se escondió sola, no por un golpe
        self.assertFalse(jugar(0.8, 0.5))

    def test_combate(self):
        marcador = juego.Marcador()
        marcador.anotar(None, 0.0)
        self.assertFalse(marcador.en_combate(0.0))
        marcador.anotar(None, 0.05, combate=True)
        self.assertFalse(marcador.en_combate(0.05))  # una lectura suelta no alcanza
        marcador.anotar(None, 0.1, combate=True)
        self.assertTrue(marcador.en_combate(0.1))
        marcador.anotar(None, 0.15)
        self.assertTrue(marcador.en_combate(4))
        self.assertFalse(marcador.en_combate(0.1 + juego.COMBATE_S + 0.1))

    def test_reparto(self):
        techo, pc = focos.Foco("Cuarto", "a", "", "k", 3.5, "techo"), focos.Foco("PC", "b", "", "k", 3.5, "pc")
        self.assertEqual(juego.repartir([pc, techo]), {"a": "vida", "b": "golpe"})
        self.assertEqual(juego.repartir([techo]), {"a": "vida"})
        self.assertEqual(juego.repartir([]), {})

    def test_solo_gta_vi(self):
        for texto in ("Grand Theft Auto VI", "GRAND THEFT AUTO 6 - ventana", "GTA 6"):
            self.assertIs(juego.perfil_de(texto), juego.GTA6)
        for texto in ("Grand Theft Auto V", "7dsgb", "", None):
            self.assertIsNone(juego.perfil_de(texto))

    def test_frases(self):
        self.escribir("Cuarto", "PC")
        for frase, si in (("sincroniza las luces con el juego", True), ("que las luces sigan el gta 6", True),
                          ("para las luces del juego", False)):
            with self.subTest(frase=frase):
                self.assertEqual(focos.detectar(frase), ("lights_control", {"action": "game", "enabled": si}))

    def _con_focos(self):
        """Los dos focos, un «juego» que se abre y se cierra y lo que se ve en su pantalla."""
        focos.guardar([focos.Foco("Cuarto", "id0", "", "k", 3.5, "techo"), focos.Foco("PC", "id1", "", "k", 3.5, "pc")])
        falsos = {"id0": FocoDeMusica(), "id1": FocoDeMusica()}
        falsos["id1"].dps.update({"20": True, "21": "scene"})
        mundo = {"abierto": False, "vista": juego.Mirada()}
        for objetivo, atributo, valor in (
                (focos, "_dispositivo", lambda f: falsos[f.id]), (juego, "REVISAR_PROGRAMAS_S", 0.05),
                (juego, "COMBATE_S", 0.3), (juego, "juego_abierto", lambda _p: mundo["abierto"]),
                (juego.Ojo, "mirar", lambda _ojo: mundo["vista"]), (juego, "VIGIA", juego.Vigia())):
            parche = patch.object(objetivo, atributo, valor)
            parche.start()
            self.addCleanup(parche.stop)
        self.addCleanup(juego.VIGIA.apagar)
        return falsos, mundo

    @staticmethod
    def _color(foco):
        return foco.dps.get("28", "")[:5]

    def test_de_punta_a_punta(self):
        falsos, mundo = self._con_focos()
        escena = falsos["id1"].dps["25"]
        juego.VIGIA.vigilar()
        time.sleep(0.3)
        self.assertFalse(musica.SINCRO.activa)
        mundo["abierto"] = True  # apenas se abre, sin esperar la barra de vida: los dos en verde
        self._hasta(lambda: self._color(falsos["id0"]) == self._color(falsos["id1"]) == "10078")
        self.assertEqual(int(falsos["id0"].dps["28"][9:13], 16), 400)  # la vida, al 40 % de brillo
        self.assertIn("siguiendo GTA VI", focos.describir_estado("cuarto"))
        mundo["vista"] = juego.Mirada(True, 1.0)
        self._hasta(lambda: self._color(falsos["id1"]) == "1002d")  # combate: amarillo en la PC
        mundo["vista"] = juego.Mirada(True)
        self._hasta(lambda: self._color(falsos["id1"]) == "10078")  # sin peligro: verde
        mundo["vista"] = juego.Mirada(True, 0.5, True)
        self._hasta(lambda: self._color(falsos["id1"]) == "00000")  # latido rojo
        self._hasta(lambda: self._color(falsos["id0"]) == "1002d")  # amarillo (45°) en el techo
        self._hasta(lambda: self._color(falsos["id1"]) == "1002d")  # y vuelve al amarillo del combate
        rojos = [int(o[2][9:13], 16) for o in falsos["id1"].ordenes if o[:2] == ("dp", "28") and o[2].startswith("00000")]
        self.assertGreaterEqual(rojos[0], 990)
        self.assertLess(rojos[-1], 60)  # se desvaneció
        mundo["vista"] = juego.Mirada(True, 0.0)
        self._hasta(lambda: falsos["id0"].dps["20"] is False)  # murió: el techo se apaga, sin mandarle más colores
        cuantas = len(falsos["id0"].ordenes)
        time.sleep(0.3)
        self.assertFalse([o for o in falsos["id0"].ordenes[cuantas:] if o[0] == "dp"])
        self.assertTrue(falsos["id1"].dps["20"])
        mundo["vista"] = juego.Mirada(True, 1.0)
        self._hasta(lambda: falsos["id0"].dps["20"] is True)  # reapareció: se prende ya en verde, al 40 %
        self.assertEqual(falsos["id0"].dps["24"], focos.hsv_a_hex(120, 1000, 400))
        self._hasta(lambda: self._color(falsos["id0"]) == "10078")
        mundo["vista"] = juego.Mirada(True, 0.0)
        self._hasta(lambda: falsos["id0"].dps["20"] is False)
        mundo["abierto"] = False  # cerrar el juego estando muerto: vuelven igual a como estaban
        self._hasta(lambda: not musica.SINCRO.activa)
        self.assertEqual((falsos["id0"].dps["20"], falsos["id0"].dps["21"]), (False, "white"))
        self.assertEqual((falsos["id1"].dps["20"], falsos["id1"].dps["21"], falsos["id1"].dps["25"]), (True, "scene", escena))

    def _emisor(self, falso):
        foco = focos.Foco("Techo", "id0", "", "k", 3.5, "techo")
        sincro = SimpleNamespace(_anteriores={}, _sin_respuesta=set(), _avisar=lambda: None)
        for objetivo, atributo, valor in ((focos, "_dispositivo", lambda _f: falso), (musica, "COMPROBAR_S", 0.03),
                                          (musica, "REPASO_S", 0.1)):
            parche = patch.object(objetivo, atributo, valor)
            parche.start()
            self.addCleanup(parche.stop)
        emisor = musica._Emisor(sincro, foco)
        self.addCleanup(lambda: (emisor.cerrar(), emisor.join(3)))
        emisor.start()
        self._hasta(lambda: emisor.conectado)
        return emisor

    def test_el_vigilante_insiste_hasta_que_el_foco_hace_caso(self):
        falso, verde = FocoDeMusica(), musica.valor_control(120, 1000, 400, 1)
        emisor = self._emisor(falso)
        emisor.mandar(musica.valor_control(45, 1000, 400, 1))
        self._hasta(lambda: falso.dps.get("28", "").startswith("1002d"))
        falso.sordo = 2  # las dos primeras órdenes de apagar se pierden
        with self.assertLogs(level="INFO") as registro:
            emisor.a_oscuras(True, verde)
            self._hasta(lambda: falso.dps["20"] is False)
            self._hasta(lambda: any("quedó apagado" in linea for linea in registro.output))
        self.assertTrue(any("no lo está; repito la orden" in linea for linea in registro.output))
        self.assertEqual(falso.dps["28"], "0" + focos.hsv_a_hex(120, 1000, 10) + "0" * 8)  # ya no le queda el amarillo
        falso.dps["20"] = True  # alguien (o el propio foco) lo prende en medio de la muerte
        self._hasta(lambda: falso.dps["20"] is False)
        falso.sordo = 1
        emisor.mandar(verde)
        emisor.a_oscuras(False, verde)
        self._hasta(lambda: falso.dps["20"] is True and falso.dps["24"] == focos.hsv_a_hex(120, 1000, 400))
        self._hasta(lambda: falso.dps["28"] == verde)

    def test_si_se_reconecta_a_oscuras_no_se_prende(self):
        falso = FocoDeMusica()
        emisor = self._emisor(falso)
        emisor.a_oscuras(True, musica.valor_control(120, 1000, 400, 1))
        self._hasta(lambda: falso.dps["20"] is False)
        cuantas = len(falso.ordenes)
        with patch.object(musica, "_vaciar", side_effect=[False] + [True] * 10_000):  # el foco cerró la conexión
            time.sleep(1.3)
        self.assertTrue(emisor.conectado)
        self.assertFalse([o for o in falso.ordenes[cuantas:] if o[0] == "varios" and o[1].get("20")])
        self.assertIs(falso.dps["20"], False)

    def test_una_orden_a_mano_lo_corta_hasta_que_se_abre_de_nuevo(self):
        falsos, mundo = self._con_focos()
        mundo["abierto"] = True
        juego.VIGIA.vigilar()
        self._hasta(lambda: self._color(falsos["id1"]) == "10078")
        focos.controlar("off", "pc")
        time.sleep(0.3)
        self.assertFalse(musica.SINCRO.activa)
        self.assertEqual((falsos["id0"].dps["20"], falsos["id1"].dps["20"]), (False, False))
        mundo["abierto"] = False
        time.sleep(0.2)
        mundo["abierto"] = True
        self._hasta(lambda: musica.SINCRO.activa and falsos["id1"].dps["20"])
        focos.controlar("game", activado=False)
        time.sleep(0.3)
        self.assertFalse(musica.SINCRO.activa)
        self.assertIn("siguen GTA VI", focos.controlar("game", activado=True))
        self._hasta(lambda: musica.SINCRO.activa)

    def test_apagar_mientras_arranca_no_lo_deja_andando(self):
        """2026-12-18: el hilo ya había decidido empezar cuando se lo apagaba."""
        for _ in range(8):
            _falsos, mundo = self._con_focos()
            mundo["abierto"] = True
            vigia = juego.VIGIA
            original = juego.repartir
            with patch.object(juego, "repartir", side_effect=lambda f: (time.sleep(0.03), original(f))[1]):
                vigia.vigilar()
                time.sleep(0.015)  # en medio del arranque
                vigia.apagar()
                vigia._hilo.join(2)
            self.assertFalse(musica.SINCRO.activa)

    def test_con_la_casilla_apagada_no_toca_los_focos(self):
        falsos, mundo = self._con_focos()
        mundo["abierto"], juego.VIGIA.querido = True, False
        juego.VIGIA.vigilar()
        time.sleep(0.3)
        self.assertFalse(musica.SINCRO.activa)
        self.assertEqual(falsos["id1"].ordenes, [])

    def test_si_el_foco_cierra_la_conexion_se_vuelve_a_abrir(self):
        """2026-12-18: callado ~30 s el foco cierra la conexión y lo siguiente se perdía: las luces quedaban quietas."""
        falsos, mundo = self._con_focos()
        conexiones = []
        with patch.object(focos, "_dispositivo", lambda f: conexiones.append(f.id) or falsos[f.id]):
            mundo["abierto"] = True
            juego.VIGIA.vigilar()
            self._hasta(lambda: self._color(falsos["id0"]) == "10078")
            antes = conexiones.count("id0")
            falsos["id0"].socket = Mock(recv=Mock(return_value=b""))
            self._hasta(lambda: conexiones.count("id0") > antes)
            falsos["id0"].socket = None
            falsos["id0"].dps["28"] = ""
            self._hasta(lambda: self._color(falsos["id0"]) == "10078")  # y recibe de nuevo su color

    def test_repite_el_ultimo_color_y_avisa_que_sigue_ahi(self):
        falsos, mundo = self._con_focos()
        mundo["abierto"] = True
        with patch.object(musica, "REPASO_S", 0.1):
            juego.VIGIA.vigilar()
            self._hasta(lambda: self._color(falsos["id0"]) == "10078")
            falsos["id0"].dps["28"] = ""  # se perdió en el camino
            self._hasta(lambda: self._color(falsos["id0"]) == "10078")

    def test_dano_de_cualquier_tipo(self):
        marcador = juego.Marcador()
        for i in range(4):
            marcador.anotar(0.5, i * 0.05)
        marcador.anotar(None, 1.0)  # se curó con la barra escondida y después se cayó: queda mejor que lo último visto
        self.assertGreater(marcador.anotar(0.8, 30.0, rojo=True), 0)
        self.assertEqual(marcador.anotar(0.79, 30.05, rojo=True), 0)  # el mismo golpe
        self.assertEqual(marcador.anotar(0.79, 30.5), 0)
        self.assertGreater(marcador.anotar(0.785, 31.0, rojo=True), 0)  # uno chiquito también
        self.assertTrue(marcador.en_combate(31.1))

    def test_ve_el_tramo_rojo(self):
        lector = juego.LectorVida(juego.GTA6)
        lector.leer(self._pantalla(0.6, rojo=0.1))
        self.assertTrue(lector.rojo)
        lector.leer(self._pantalla(0.6))
        self.assertFalse(lector.rojo)

    def test_reconoce_el_programa_y_no_el_lanzador(self):
        for nombre in ("victory-amd.exe", "victory.exe", "GTA6.exe", "GTAVI_Enhanced.exe"):
            self.assertTrue(juego.GTA6.programa.match(nombre), nombre)
        for nombre in ("LanzadorDelJuego.exe", "GTA5.exe", "Jarvis.exe", "brave.exe"):
            self.assertFalse(juego.GTA6.programa.match(nombre), nombre)

    def test_reconoce_el_juego_que_abrio_su_lanzador(self):
        """2026-12-29: el programa y el título cambiaron con una actualización del lanzador."""
        with patch.object(juego, "_raices", []), patch.object(
                juego.jarvis_games_watch, "juegos_en_procesos",
                return_value={"Grand Theft Auto VI": {41, 42}, "Elden Ring": {7}}) as leer:
            self.assertEqual(juego._procesos_del_juego(juego.GTA6), {41, 42})
            ventana = juego.Ventana(juego.GTA6)
            self.assertEqual(ventana._del_juego(), {41, 42})
            ventana._del_juego()
            self.assertEqual(leer.call_count, 2)  # la ventana no lo busca en cada lectura

    def _hasta(self, condicion, segundos=4):
        limite = time.monotonic() + segundos
        while not condicion():
            self.assertLess(time.monotonic(), limite)
            time.sleep(0.005)


class FocoDeMusica(FocoFalso):
    demora = 0.0

    def set_value(self, dp, valor, nowait=False):
        time.sleep(self.demora)
        return super().set_value(dp, valor, nowait)

    sordo = 0  # cuántas órdenes de prender o apagar se pierden en el camino

    def set_multiple_values(self, valores, nowait=False):
        if self.sordo and "20" in valores:
            self.sordo -= 1
            return None
        return super().set_multiple_values(valores)

    socket = None

    def set_socketPersistent(self, _persistente):
        pass

    def heartbeat(self, nowait=True):
        self.ordenes.append(("aviso",))

    def close(self):
        pass


class NubeTests(Base):
    def test_credenciales_cifradas_y_busqueda(self):
        nube.guardar_credenciales("a" * 20, "secreto-de-prueba-123", "us")
        guardado = (self.carpeta / "tuya_nube.json").read_text(encoding="utf-8")
        self.assertNotIn("secreto-de-prueba-123", guardado)  # cifrado con DPAPI
        self.assertEqual(nube.credenciales()["secreto"], "secreto-de-prueba-123")
        aparatos = [{"name": "Living", "id": "xyz", "key": "k", "category": "dj"},
                    {"name": "Enchufe", "id": "p1", "key": "k", "category": "cz"}]
        with patch.object(nube, "_aparatos_de_la_nube", return_value=aparatos), \
                patch.object(nube, "_en_la_red", return_value={"xyz": {"ip": "10.0.0.20", "version": "3.5"}}):
            self.assertEqual(nube.buscar_nuevos(), "Agregué «Living», «Enchufe». No encontré en la red a Enchufe: "
                                                   "revisá que esté prendido.")
            self.assertEqual(nube.buscar_nuevos(), "No hay aparatos nuevos: ya tengo todos los de tu cuenta.")
        self.assertEqual([(f.nombre, f.ip) for f in focos.cargar()], [("Living", "10.0.0.20")])
        self.assertEqual([e.nombre for e in enchufes.cargar()], ["Enchufe"])  # el enchufe va a enchufes.json
        with self.assertRaises(ValueError):
            nube.guardar_credenciales("corto", "x", "us")

    def test_sin_cuenta_pide_cargarla(self):
        with self.assertRaises(nube.NubeNoConfigurada):
            nube.buscar_nuevos()


class MovilTests(Base):
    """``/api/lights``: la pestaña AURA → Luces de la app del celular."""

    def setUp(self):
        super().setUp()
        import queue

        import jarvis_mobile as m
        from test_movil import _pedir, _vincular

        self.ordenes = []

        def ordenar(argumentos):
            self.ordenes.append(argumentos)
            if argumentos["action"] == "scene":
                raise ValueError("No conozco esa escena.")
            return "hecho"

        guardado = {}
        self.servidor = m.ServidorMovil(queue.Queue(), m.Vinculacion(guardado.get, guardado.__setitem__),
                                        luces=(lambda: {"lights": []}, ordenar))
        self.token = _vincular(self.servidor)
        self.pedir = lambda metodo, cuerpo=None, token=self.token: _pedir(self.servidor, metodo, "/api/lights",
                                                                          cuerpo, token=token)

    def test_estado_ordenes_y_errores(self):
        self.assertEqual(self.pedir("GET"), (200, {"lights": []}))
        estado, datos = self.pedir("POST", {"action": "color", "color": "#00ff00", "light": "a", "otra": "x",
                                            "level": None})
        self.assertEqual((estado, datos["text"]), (200, "hecho"))
        self.assertEqual(self.ordenes[-1], {"action": "color", "color": "#00ff00", "light": "a"})
        estado, datos = self.pedir("POST", {"action": "scene", "scene": "disco"})
        self.assertEqual((estado, datos["error"]), (409, "No conozco esa escena."))
        self.assertEqual(self.pedir("POST", {"action": "rm -rf"})[0], 400)
        self.assertEqual(self.pedir("GET", token=None)[0], 401)

    def test_datos_para_el_celular(self):
        from jarvis_app import JarvisApp

        host = Mock()
        host._luces_leer.return_value = {"focos": [{"id": "a", "nombre": "Cuarto", "lugar": "", "estado": None,
                                                    "error": None}], "nube": True,
                                         "musica": {"activa": False, "focos": [], "elegidas": ["a"], "estilo": "ritmo", "error": None}}
        datos = JarvisApp._lights_for_mobile(host)
        self.assertEqual(datos["lights"][0]["name"], "Cuarto")
        self.assertEqual(len(datos["scenes"]), len(focos.TODAS_LAS_ESCENAS))
        self.assertEqual(datos["scenes"][0]["colors"], focos.colores_escena("noche"))
        # Cada escena lleva lo que la app necesita para mover su ventilador igual que en la PC (2026-12-28).
        import jarvis_ventiladores

        json.dumps(datos)
        for escena in datos["scenes"]:
            with self.subTest(escena=escena["key"]):
                fan = escena["fan"]
                de_verdad = jarvis_ventiladores.Escena(focos.datos_escena(escena["key"]))
                self.assertEqual(len(fan["steps"]), len(fan["until"]))
                self.assertEqual((fan["until"][-1], fan["jumps"]), (1, de_verdad.salta))
                self.assertGreaterEqual(fan["lap"][0], fan["lap"][1])
                recorrido = datos["routes"][fan["route"]]
                self.assertEqual(len(recorrido), len(de_verdad.recorrido))
                for (rapidez, corrido), (real, real_corrido) in zip(recorrido, de_verdad.recorrido):
                    self.assertEqual(rapidez, real)
                    self.assertAlmostEqual(corrido, real_corrido, 3)
        self.assertEqual([e["key"] for e in datos["music"]["styles"]], list(musica.ESTILOS))
        self.assertEqual(datos["music"]["chosen"], ["a"])


class RegistroTests(unittest.TestCase):
    def test_herramientas_registradas(self):
        class Host:
            def __getattr__(self, nombre):
                return lambda *a, **k: nombre

        registro = crear_registro_herramientas(Host())
        for nombre in ("lights_control", "lights_status", "lights_discover"):
            herramienta = registro.get(nombre)
            self.assertEqual(herramienta.risk, ToolRisk.LOW)
            self.assertTrue(herramienta.label)
            self.assertTrue(herramienta.timeout_seconds)


class EspectroTests(unittest.TestCase):
    @staticmethod
    def _oir(muestras, frecuencia=48_000):
        espectro, bloque = musica.Espectro(frecuencia), frecuencia // 50
        for i in range(0, len(muestras), bloque):
            niveles = espectro.escuchar(muestras[i:i + bloque], 0.02)
        return niveles

    def test_cada_tono_mueve_su_barra(self):
        cls = musica.Espectro
        bordes = np.geomspace(cls.DESDE_HZ, cls.HASTA_HZ, cls.BANDAS + 1)
        for frecuencia in (44_100, 48_000, 192_000):
            t = np.arange(frecuencia // 2) / frecuencia
            for i, tono in enumerate(np.sqrt(bordes[:-1] * bordes[1:])):
                for volumen in (0.5, 0.02):  # se ve igual con el volumen bajo
                    niveles = self._oir((volumen * np.sin(2 * np.pi * tono * t)).astype(np.float32), frecuencia)
                    self.assertEqual(niveles[i], 1.0)
                    self.assertLess(max(n for j, n in enumerate(niveles) if j != i), 0.6)

    def test_en_silencio_todas_en_cero(self):
        self.assertEqual(self._oir(np.zeros(48_000, dtype=np.float32)), (0.0,) * 12)
        sincro = musica.SincroMusica()
        sincro.bandas = ((1.0,) * 12, time.monotonic())
        with patch.object(musica.SincroMusica, "activa", True):
            self.assertEqual(sincro.niveles(), (1.0,) * 12)
            sincro.bandas = ((1.0,) * 12, time.monotonic() - 1)  # sin sonido la captura no entrega nada
            self.assertEqual(sincro.niveles(), (0.0,) * 12)
        self.assertEqual(sincro.niveles(), (0.0,) * 12)


class VistaTests(Base):
    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Sin Tk: {error}")
        self.addCleanup(self.root.destroy)

    def test_pinta_focos_escenas_y_manda_por_el_registro(self):
        import jarvis_ui_luces

        app = Mock()
        app._ui_button = lambda padre, texto, comando, fg=None: tk.Button(padre, text=texto, command=comando)
        pagina = tk.Frame(self.root)
        pagina.pack(fill="both", expand=True)
        jarvis_ui_luces.construir(app, pagina)
        vista = app._vista_luces
        estado = {"encendida": True, "modo": "escena", "brillo": 70, "temperatura": 0, "color": None,
                  "escena": "fuego", "minutos_restantes": 25, "no_molestar": True}
        vista.pintar({"focos": [{"id": "a", "nombre": "Cuarto", "lugar": "Habitación", "estado": estado, "error": None},
                                {"id": "b", "nombre": "Living", "lugar": "", "estado": None, "error": "No responde"}],
                      "nube": True, "musica": {"activa": False, "focos": []}})
        self.root.update()
        self.assertEqual(vista.seleccion, "a")
        marcadas = [n for n, piezas in vista.tarjetas_escena.items() if piezas[2].cget("fg") == jarvis_ui_luces.t.CYAN]
        self.assertEqual(marcadas, ["fuego"])
        self.assertEqual({c: (f.nombre.cget("text"), f.detalle.cget("text")) for c, f in vista.filas.items()},
                         {"todas": ("Todas las luces", "1 de 2 prendidas"), "a": ("Cuarto", "Fuego · 70 %"),
                          "b": ("Living", "No responde")})
        self.assertEqual((vista.lugar.cget("text"), vista.nombre.cget("text"), vista.detalle.cget("text")),
                         ("HABITACIÓN", "Cuarto", "Escena Fuego · 70 % · se apaga en 25 min"))
        self.assertEqual((vista.brillo.valor, vista.aro.lienzo.itemcget(vista.numero, "text")), (70, "70"))
        vista._escena("oceano")
        app._luces_ejecutar.assert_called_with({"action": "scene", "scene": "oceano", "speed": 50, "light": "a"})
        vista.filas["a"].interruptor.jarvis_alternar()
        app._luces_ejecutar.assert_called_with({"action": "off", "light": "a"})
        self.assertIsNone(vista.filas["b"].interruptor.jarvis_alternar)  # no contesta: no hay qué alternar
        vista.brillo.al_cambiar(35)  # el brillo es de lo que esté haciendo la luz, también de una escena
        vista._escribir_pendiente()
        app._luces_ejecutar.assert_called_with({"action": "brightness", "level": 35, "light": "a"})
        vista._elegir("todas")
        self.assertEqual((vista.nombre.cget("text"), vista.ajustes.cget("text")), ("Todas las luces", ""))
        vista._ejecutar({"action": "timer", "minutes": 30})
        app._luces_ejecutar.assert_called_with({"action": "timer", "minutes": 30, "light": "todas"})
        for modo in ("blanco", "color", "escenas"):
            vista._mostrar_pestana(modo)
            self.root.update()
        self.assertEqual(jarvis_ui_luces.colores_escena("policia"), ["#ff0000", "#0000ff"])

    def test_las_barras_de_la_musica(self):
        """2026-12-21: salían de a dos o de a tres: eran el historial del brillo, con una animación más por cada vez que
        se redibujaba la tarjeta. Ahora cada una es un rango del sonido."""
        import jarvis_ui_luces

        app = Mock()
        app._ui_button = lambda padre, texto, comando, fg=None: tk.Button(padre, text=texto, command=comando)
        pagina = tk.Frame(self.root)
        pagina.pack(fill="both", expand=True)
        jarvis_ui_luces.construir(app, pagina)
        vista = app._vista_luces

        def pintar(activa):
            vista.pintar({"focos": [{"id": "a", "nombre": "PC", "lugar": "", "estado": None, "error": None}], "nube": True,
                          "musica": {"activa": activa, "focos": ["a"] if activa else []}})

        def alturas():
            c = vista.barras
            return [round(y1 - y0) for _x0, y0, _x1, y1 in (c.coords(p) for p in c.find_withtag("barra"))]

        pintar(False)
        self._repintada()
        self.assertEqual(alturas(), [jarvis_ui_luces.ALTO_REPOSO] * 12)  # sin sincronizar no inventa un dibujo
        suena = tuple(i / 11 for i in range(12))
        pasos = []
        with patch.object(musica.SincroMusica, "niveles", lambda _s: pasos.append(1) or suena):
            fila = vista.filas["a"]
            for _ in range(8):
                pintar(True)
            self.assertIs(vista.filas["a"], fila)  # las filas se actualizan, no se rearman
            pasos.clear()
            inicio = time.monotonic()
            self._repintada()
            self.assertLessEqual(len(pasos), (time.monotonic() - inicio) / 0.033 + 2)  # una sola animación
            vista._animar()
            vista._dibujar_barras()
            self.assertEqual(vista._niveles, list(suena))
            self.assertEqual(alturas(), sorted(alturas()))
            self.assertGreaterEqual(len(set(alturas())), 11)  # cada una con su altura
        limite = time.monotonic() + 3
        while max(vista._niveles) > 0 and time.monotonic() < limite:  # dejó de sonar: bajan todas
            self.root.update()
            time.sleep(0.01)
        self.assertEqual(vista._niveles, [0.0] * 12)
        pintar(False)
        self.assertIsNone(vista._cuadro)

    def test_el_menu_dice_si_las_luces_siguen_el_juego(self):
        """2026-12-18: la tilde no se veía sobre el fondo oscuro y el usuario lo apagó creyendo que lo prendía."""
        import jarvis_ui_luces

        def menu(raiz):
            for w in raiz.winfo_children():
                if isinstance(w, tk.Menu):
                    return w
                if (encontrado := menu(w)) is not None:
                    return encontrado
            return None

        app = Mock()
        app._ui_button = lambda padre, texto, comando, fg=None: tk.Button(padre, text=texto, command=comando)
        pagina = tk.Frame(self.root)
        pagina.pack(fill="both", expand=True)
        guardadas = {}
        with patch.object(juego, "VIGIA", juego.Vigia()), \
                patch.object(jarvis_ui_luces.core, "guardar_preferencia", guardadas.__setitem__):
            jarvis_ui_luces.construir(app, pagina)
            vista = app._vista_luces
            vista.pintar({"focos": [{"id": "a", "nombre": "PC", "lugar": "", "estado": None, "error": None}],
                          "nube": True, "musica": {"activa": False, "focos": []}})
            self.assertIn("ACTIVADO", menu(vista.caja_musica).entrycget("end", "label"))
            menu(vista.caja_musica).invoke("end")
            self._repintada()
            self.assertIn("APAGADO", menu(vista.caja_musica).entrycget("end", "label"))
            self.assertEqual((guardadas, juego.VIGIA.querido), ({"juego_luces": "0"}, False))
            app._luces_ejecutar.assert_called_with({"action": "game", "enabled": False, "light": "a"})
            menu(vista.caja_musica).invoke("end")
            self._repintada()
            self.assertEqual((guardadas, juego.VIGIA.querido), ({"juego_luces": "1"}, True))
            vista.botones_estilo[musica.ESTILOS[1]].invoke()
            self.assertEqual(vista.estilo, musica.ESTILOS[1])
            menu(vista.caja_musica).invoke(2)
            self.assertEqual(vista.sensibilidad, 90)

    def test_los_aros_muestran_lo_que_hace_cada_luz(self):
        import jarvis_ui_luces

        app = Mock()
        app._ui_button = lambda padre, texto, comando, fg=None: tk.Button(padre, text=texto, command=comando)
        pagina = tk.Frame(self.root)
        pagina.pack(fill="both", expand=True)
        jarvis_ui_luces.construir(app, pagina)
        vista = app._vista_luces

        def luz(id_, **estado):
            return {"id": id_, "nombre": id_, "lugar": "", "error": None, "estado": {
                "encendida": True, "modo": "color", "brillo": 100, "temperatura": 0, "color": "#ff0000", "escena": None,
                "minutos_restantes": 0, "no_molestar": None, **estado}}

        def pintar(*luces):
            vista.pintar({"focos": list(luces), "nube": True, "musica": {"activa": False, "focos": []}})

        def segmentos(aro):
            return aro._pintado[1:]

        pintar(luz("roja"), luz("tenue", brillo=10), luz("apagada", encendida=False))
        self.assertEqual(set(segmentos(vista.filas["roja"].aro)), {(255, 0, 0)})
        self.assertLess(segmentos(vista.filas["tenue"].aro)[0][0], 110)  # con menos brillo, más oscuro
        self.assertEqual(len(set(segmentos(vista.filas["todas"].aro))), 3)  # una porción por luz
        self.assertIsNone(vista._cuadro)  # nada se mueve: no se gasta en animar
        pintar(luz("gira", modo="escena", escena="arcoiris"))
        self.assertIsNotNone(vista._cuadro)
        self.assertGreater(len(set(segmentos(vista.aro))), 8)
        antes = segmentos(vista.aro)
        with patch.object(jarvis_ui_luces.time, "monotonic", return_value=time.monotonic() + 2):
            vista._pintar_aros()
        self.assertNotEqual(segmentos(vista.aro), antes)
        pintar(luz("quieta", modo="escena", escena="lectura"))
        self.assertIsNone(vista._cuadro)

    def test_las_escenas_son_ventiladores_andando(self):
        """2026-12-27, pedido del usuario: cada tarjeta es un ventilador RGB con la animación de su escena."""
        import jarvis_ui_luces

        app = Mock()
        app._ui_button = lambda padre, texto, comando, fg=None: tk.Button(padre, text=texto, command=comando)
        self.root.geometry("680x700")
        pagina = tk.Frame(self.root)
        pagina.pack(fill="both", expand=True)
        jarvis_ui_luces.construir(app, pagina)
        vista = app._vista_luces
        vista.pintar({"focos": [{"id": "a", "nombre": "PC", "lugar": "", "estado": None, "error": None}], "nube": True,
                      "musica": {"activa": False, "focos": []}})
        v = vista.ventiladores
        pintados = []
        original = v.pintar
        v.pintar = lambda claves, ahora: (pintados.append(claves), original(claves, ahora))

        def hasta(que):
            # Con margen: en una PC lenta (GitHub, 2026-12-31) la animación se frena sola para no cargarla (CARGA_MAXIMA)
            # y cuatro cuadros no entraban en 8 s. Si anda, sale apenas se cumple.
            limite = time.monotonic() + 40
            while not que() and time.monotonic() < limite:
                self.root.update()
                time.sleep(0.01)
            return que()

        self.assertTrue(hasta(lambda: len(pintados) > 2))
        self.assertEqual(set(v.lienzos), set(focos.TODAS_LAS_ESCENAS))
        self.assertIn("noche", pintados[-1])
        self.assertNotIn("luna", pintados[-1])  # quedó abajo, fuera de la vista: no se pinta
        self.assertTrue(hasta(lambda: vista.lienzo.yview_moveto(1) or "luna" in pintados[-1] and "noche" not in pintados[-1]))
        app._jugando = True  # con un juego abierto quedan quietos
        self.assertTrue(hasta(lambda: v._proximo is not None and v.quieto()))
        self._repintada()
        antes = len(pintados)
        self._repintada()
        self.assertEqual(len(pintados), antes)
        app._jugando = False
        self.assertTrue(hasta(lambda: len(pintados) > antes))
        vista.contenido.configure(height=200)  # quedó corto sin que ningún evento avise: se corrige solo
        self.assertTrue(hasta(lambda: vista.contenido.winfo_height() >= vista.paginas["escenas"].winfo_reqheight() > 200))
        vista._mostrar_pestana("color")
        self._repintada()
        self.assertEqual(v.a_la_vista(), [])

    def test_el_ventilador_dibujado(self):
        import jarvis_ui_ventilador as ventilador

        rojo, azul = ventilador.cuadros(48, [[(255, 0, 0)], [(0, 0, 0)] * 8 + [(0, 0, 255)] * 8], 0.0, (1, 2, 3))
        self.assertEqual((rojo.shape, tuple(rojo[0, 0])), ((48, 48, 3), (1, 2, 3)))  # la esquina, del color de la tarjeta
        self.assertGreater(rojo[24, 4, 0], 200)  # el aro, a la izquierda
        self.assertGreater(int(azul[24, 4, 2]), int(azul[24, 43, 2]) + 150)  # solo la mitad izquierda prendida
        self.assertLess(rojo[24, 24].max(), 60)  # el centro, negro
        girado, = ventilador.cuadros(48, [[(255, 0, 0)]], 0.5, (1, 2, 3))
        self.assertTrue((girado != rojo).any())  # las aspas se movieron

    def _repintada(self):
        limite = time.monotonic() + 0.2
        while time.monotonic() < limite:
            self.root.update()
            time.sleep(0.01)


class InsigniaTests(unittest.TestCase):
    """La insignia de AURA, siempre a la vista (2026-12-15); Sonido no es parte de AURA (audio de la PC)."""

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Sin Tk: {error}")
        self.addCleanup(self.root.destroy)

    def test_pinta_las_luces_y_abre_aura(self):
        import jarvis_ui_aura

        app = Mock()
        app.__dict__["_aura_insignias"] = []
        insignia = jarvis_ui_aura.Insignia(self.root, app)
        insignia.pack()
        self.assertEqual(insignia.detalle.cget("text"), "LUCES · TELE · CÁMARAS")
        jarvis_ui_aura.pintar_insignias(app, [{"estado": {"encendida": True, "modo": "blanco", "temperatura": 0}},
                                              {"estado": {"encendida": True, "modo": "color", "color": "#ff0000"}}])
        self.assertEqual(insignia.detalle.cget("text"), "2 LUCES PRENDIDAS")
        jarvis_ui_aura.pintar_insignias(app, [{"estado": {"encendida": False}}])
        self.assertEqual(insignia.detalle.cget("text"), "LUCES APAGADAS")
        self.root.update()
        insignia.nombre.event_generate("<Button-1>", x=2, y=2)
        self.root.update()
        app._show_page.assert_called_with("aura")
        self.assertNotIn("sonido", jarvis_ui_aura.PAGINAS)
        self.assertEqual(jarvis_ui_aura.boton_de("sonido"), "sonido")
        self.assertEqual(jarvis_ui_aura.boton_de("tele"), "aura")


if __name__ == "__main__":
    unittest.main()
