"""Focos inteligentes Tuya y la sección AURA (2026-12-15).

Nunca habla con focos, con la red ni con la nube reales: el dispositivo de tinytuya es un doble, ``focos.json``
y ``tuya_nube.json`` van en una carpeta temporal y la música se prueba con muestras sintéticas."""

import json
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

import jarvis_enchufes as enchufes
import jarvis_focos as focos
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
        self.addCleanup(musica.SINCRO.detener, False)
        for objetivo in (focos, musica):
            parche = patch.object(objetivo, "ESPERA_REINTENTO_S", 0)
            parche.start()
            self.addCleanup(parche.stop)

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


class MusicaVariosFocosTests(Base):
    """2026-12-17 (pedido del usuario): los dos focos siguen la música a la vez."""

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
                      "sincroniza ambos focos con la música", "sincroniza las luces con la música"):
            with self.subTest(frase=frase):
                self.assertEqual(focos.detectar(frase),
                                 ("lights_control", {"light": "todas", "action": "music", "enabled": True}))


class FocoDeMusica(FocoFalso):
    demora = 0.0

    def set_value(self, dp, valor, nowait=False):
        time.sleep(self.demora)
        return super().set_value(dp, valor, nowait)

    def set_multiple_values(self, valores, nowait=False):
        return super().set_multiple_values(valores)

    def set_socketPersistent(self, _persistente):
        pass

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
                                         "musica": {"activa": False, "focos": [], "estilo": "ritmo", "error": None}}
        datos = JarvisApp._lights_for_mobile(host)
        self.assertEqual(datos["lights"][0]["name"], "Cuarto")
        self.assertEqual(len(datos["scenes"]), len(focos.TODAS_LAS_ESCENAS))
        self.assertEqual(datos["scenes"][0]["colors"], focos.colores_escena("noche"))
        self.assertEqual([e["key"] for e in datos["music"]["styles"]], list(musica.ESTILOS))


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
        self.assertIn("●", vista.tarjetas_escena["fuego"][2].cget("text"))
        textos = [w.cget("text") for w in vista.tarjetas.winfo_children()[0].winfo_children() if isinstance(w, tk.Label)]
        self.assertIn("TODA LA CASA", " ".join(textos) + " ".join(
            w.cget("text") for f in vista.tarjetas.winfo_children()[0].winfo_children() for w in f.winfo_children()
            if isinstance(w, tk.Label)))
        vista._escena("oceano")
        app._luces_ejecutar.assert_called_with({"action": "scene", "scene": "oceano", "speed": 50, "light": "a"})
        vista._elegir("todas")
        vista._ejecutar({"action": "timer", "minutes": 30})
        app._luces_ejecutar.assert_called_with({"action": "timer", "minutes": 30, "light": "todas"})
        for modo in ("blanco", "color", "escenas"):
            vista._mostrar_pestana(modo)
            self.root.update()
        self.assertEqual(jarvis_ui_luces.colores_escena("policia"), ["#ff0000", "#0000ff"])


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
