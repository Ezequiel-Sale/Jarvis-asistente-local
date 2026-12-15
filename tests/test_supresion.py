"""Supresión de ruido de AMD: detectar cuándo se traba, avisar y reiniciarla (2026-12-14).

Nunca toca la DLL de AMD, el registro ni los micrófonos reales: todo va con dobles."""

import json
import queue
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import jarvis_app_sonido
import jarvis_core as core
import jarvis_routines as routines
import jarvis_supresion as sup
import jarvis_wakeword
from jarvis_app_sonido import SonidoMixin
from jarvis_tools import crear_registro_herramientas
from jarvis_tool_registry import ToolRisk

BLOQUE = jarvis_wakeword.SEGUNDOS_POR_BLOQUE
SILENCIO = b"\x00\x00" * jarvis_wakeword.BLOQUE


class VigiaTests(unittest.TestCase):
    def test_avisa_una_vez_tras_30_s_de_silencio(self):
        vigia = sup.VigiaSilencio()
        avisos = [vigia.agregar(0.5, BLOQUE) for _ in range(int(60 / BLOQUE))]
        self.assertEqual(avisos.count(True), 1)
        self.assertAlmostEqual(avisos.index(True) * BLOQUE, 30.0, delta=0.2)

    def test_el_ruido_de_amd_funcionando_no_cuenta_y_vuelve_a_armarse(self):
        vigia = sup.VigiaSilencio()
        for _ in range(int(60 / BLOQUE)):  # funcionando, el ruido nunca baja de ~2,3
            self.assertFalse(vigia.agregar(2.3, BLOQUE))
        primera = [vigia.agregar(0, BLOQUE) for _ in range(int(31 / BLOQUE))]
        self.assertIn(True, primera)
        vigia.agregar(50, BLOQUE)  # volvió el sonido
        segunda = [vigia.agregar(0, BLOQUE) for _ in range(int(31 / BLOQUE))]
        self.assertIn(True, segunda)

    def test_es_microfono_amd(self):
        self.assertTrue(sup.es_microfono_amd("Microphone (AMD Streaming Audio"))
        self.assertFalse(sup.es_microfono_amd("Microphone (2- Logitech G533 Ga"))
        self.assertFalse(sup.es_microfono_amd(""))


class _DllFalsa:
    def __init__(self, fallar=None):
        self.llamadas = []
        self.fallar = fallar

    def __getattr__(self, nombre):
        def funcion(*argumentos):
            self.llamadas.append((nombre, *argumentos))
            if nombre == self.fallar:
                return -1
            return 1 if nombre == "StartAudioNoiseSupressionProcess" else 0
        return funcion


class ReiniciarTests(unittest.TestCase):
    ENTRADA = "{0.0.1.00000000}.{abc}"

    def test_misma_secuencia_que_adrenalin(self):
        dll = _DllFalsa()
        esperas = []
        sup.reiniciar(dll=dll, config=(self.ENTRADA, 0), esperar=esperas.append)
        self.assertEqual(dll.llamadas, [
            ("SetAudioNoiseSupressionState", self.ENTRADA, False),
            ("StopAudioNoiseSupression", 0),
            ("SetAudioNoiseSupressionProcessingDevice", 0),
            ("KillAudioNoiseSupressionProcess",),
            ("StartAudioNoiseSupressionProcess",),
            ("SetAudioNoiseSupressionProcessingDevice", 0),
            ("StartAudioNoiseSupression", 0),
            ("SetAudioNoiseSupressionState", self.ENTRADA, True),
        ])
        self.assertEqual(esperas, [sup.ESPERA_APAGADA])

    def test_si_amd_no_responde_es_error(self):
        for paso, texto in (("StartAudioNoiseSupressionProcess", "proceso"), ("StartAudioNoiseSupression", "prenderla")):
            with self.subTest(paso=paso), self.assertRaisesRegex(RuntimeError, texto):
                sup.reiniciar(dll=_DllFalsa(fallar=paso), config=(self.ENTRADA, 0), esperar=lambda _s: None)

    def test_sin_configuracion_de_adrenalin(self):
        with patch.object(sup.winreg, "OpenKey", side_effect=OSError("no existe")), \
                self.assertRaises(sup.SupresionNoDisponible):
            sup.configuracion()


class OrdenTests(unittest.TestCase):
    def test_frases(self):
        for frase in ("Reiniciá la supresión de ruido", "apagá y prendé la supresión de ruido de AMD",
                      "arreglá la supresión del ruido", "Jarvis, reiniciá la supresión de ruido por favor",
                      "apaga y volvé a prender la supresion de ruido"):
            with self.subTest(frase=frase):
                self.assertEqual(sup.detectar(frase), ("restart_noise_suppression", {}))
        for frase in ("reiniciá el router", "bajá el ruido", "reiniciá Frigate"):
            with self.subTest(frase=frase):
                self.assertIsNone(sup.detectar(frase))


class _Stream:
    def read(self, _n, exception_on_overflow=False):
        return SILENCIO


class DetectorTests(unittest.TestCase):
    def _detector(self, amd):
        events = queue.Queue()
        detector = jarvis_wakeword.DetectorPalabraActivacion(events, lambda: True, microfono_actual=lambda: "")
        detector._microfono_amd = amd
        return detector, events

    def test_silencio_en_el_microfono_de_amd_avisa_una_vez(self):
        detector, events = self._detector(True)
        for _ in range(int(70 / BLOQUE)):
            detector._leer(_Stream())
        self.assertEqual(list(events.queue), [("supresion_trabada",)])

    def test_con_otro_microfono_no_avisa(self):
        detector, events = self._detector(False)
        for _ in range(int(40 / BLOQUE)):
            detector._leer(_Stream())
        self.assertTrue(events.empty())


class _App(SonidoMixin):
    def __init__(self):
        self.events = queue.Queue()
        self._announce = Mock()
        self._handle_device_event = Mock()


class _HiloInmediato:
    def __init__(self, target, **_kwargs):
        self.target = target

    def start(self):
        self.target()


class AppTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(jarvis_app_sonido.threading, "Thread", _HiloInmediato)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_avisa_si_los_auriculares_captan_sonido(self):
        app = _App()
        with patch.object(sup, "entrada_con_sonido", return_value=True):
            app._on_supresion_trabada()
        self.assertEqual(list(app.events.queue), [("supresion_confirmada",)])

    def test_brazo_levantado_no_es_la_supresion(self):
        app = _App()
        with patch.object(sup, "entrada_con_sonido", return_value=False):
            app._on_supresion_trabada()
            self.assertTrue(app.events.empty())
            app._on_supresion_trabada()  # no cuenta como aviso: puede volver a revisar
        self.assertTrue(app.events.empty())

    def test_no_insiste_antes_de_10_minutos(self):
        app = _App()
        with patch.object(sup, "entrada_con_sonido", return_value=True):
            app._on_supresion_trabada()
            app._on_supresion_trabada()
        self.assertEqual(app.events.qsize(), 1)

    def test_aviso_y_rutina(self):
        for automatica, texto in ((True, "La apago y la vuelvo a prender"), (False, "Adrenalin")):
            with self.subTest(automatica=automatica):
                app = _App()
                with patch.object(routines, "hay_rutinas_activas", return_value=automatica):
                    app._on_supresion_confirmada()
                self.assertIn(texto, app._announce.call_args.args[0])
                app._handle_device_event.assert_called_once_with(routines.DISPARADOR_SUPRESION_TRABADA)

    def test_herramienta(self):
        app = _App()
        with patch.object(sup, "reiniciar") as reiniciar, patch.object(sup, "esperar_vuelta", return_value=True):
            self.assertIn("volvió a funcionar", app._tool_restart_noise_suppression())
        reiniciar.assert_called_once_with()
        with patch.object(sup, "reiniciar"), patch.object(sup, "esperar_vuelta", return_value=False), \
                self.assertRaisesRegex(RuntimeError, "reiniciá la PC"):
            app._tool_restart_noise_suppression()


class RutinaTests(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        for patcher in (patch.object(core, "DB_PATH", Path(temp_dir.name) / "jarvis_memory.db"),
                        patch.object(core, "_database_initialized", False)):
            patcher.start()
            self.addCleanup(patcher.stop)
        core.inicializar_base_datos()
        self.registry = crear_registro_herramientas(Mock())

    def test_rutina_automatica_al_trabarse(self):
        self.assertIs(self.registry.get("restart_noise_suppression").risk, ToolRisk.LOW)
        routines.crear_rutina(
            "Supresión de ruido trabada", "", "",
            json.dumps([{"tool": "restart_noise_suppression", "arguments": {}}]),
            self.registry, trigger="noise_suppression_stuck", automatic=True)
        [rutina] = routines.rutinas_para_evento(routines.DISPARADOR_SUPRESION_TRABADA)
        self.assertEqual([paso.tool for paso in rutina.steps], ["restart_noise_suppression"])
        self.assertEqual(routines.describir_disparador(routines.DISPARADOR_SUPRESION_TRABADA, "", ()),
                         "al trabarse la supresión de ruido")


if __name__ == "__main__":
    unittest.main()
