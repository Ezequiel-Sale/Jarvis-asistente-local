"""Undervolt de la GPU: perfil de Adrenalin, comparación y vigilante (sin tocar el driver)."""

import queue
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import jarvis_gpu_tuning as g
from jarvis_commands import detectar_comando_gpu

XML = """<?xml version="1.0" encoding="UTF-8"?>
<SYSTEM>
  <GPU DevID="7550" RevID="C0">
    <FEATURE ID="3" Enabled="True"><STATES>
      <STATE ID="0" Enabled="True" Value="-10"/><STATE ID="1" Enabled="True" Value="0"/></STATES></FEATURE>
    <FEATURE ID="12" Enabled="False"><STATES><STATE ID="0" Enabled="False" Value="-80"/></STATES></FEATURE>
    <FEATURE ID="5" Enabled="True"><STATES>
      <STATE ID="0" Enabled="False" Value="2718"/><STATE ID="1" Enabled="False" Value="0"/></STATES></FEATURE>
    <FEATURE ID="22" Enabled="True"><STATES>
      <STATE ID="0" Value="30"/><STATE ID="1" Value="37"/><STATE ID="2" Value="37"/><STATE ID="3" Value="45"/>
      <STATE ID="4" Value="43"/><STATE ID="5" Value="52"/><STATE ID="6" Value="49"/><STATE ID="7" Value="61"/>
      <STATE ID="8" Value="59"/><STATE ID="9" Value="74"/><STATE ID="10" Value="0"/></STATES></FEATURE>
  </GPU>
</SYSTEM>"""
CURVA = [30, 37, 37, 45, 43, 52, 49, 61, 59, 74]


def _estado(voltaje=-80, vram=2718, energia=-10, curva=CURVA, cero_rpm=0):
    """Estado como lo informa el driver (límites reales de la RX 9070 XT)."""
    estado = {i: g.Ajuste(0, 0, 0, 0) for i in range(g.OD8_COUNT)}
    estado[g.OD8_OD_VOLTAGE] = g.Ajuste(-200, 0, 0, voltaje)
    estado[g.OD8_UCLK_FMAX] = g.Ajuste(2518, 3000, 2518, vram)
    estado[g.OD8_POWER_PERCENTAGE] = g.Ajuste(-30, 10, 0, energia)
    estado[g.OD8_FAN_ZERORPM] = g.Ajuste(0, 1, 1, cero_rpm)
    for n, valor in enumerate(curva):
        estado[g.OD8_FAN_CURVE_INICIO + n] = g.Ajuste(25, 100, 50, valor)
    return estado


FABRICA = dict(voltaje=0, vram=2518, energia=0, curva=[30, 30, 50, 44, 59, 58, 68, 72, 76, 100], cero_rpm=1)


class ProfileTests(unittest.TestCase):
    def setUp(self) -> None:
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.ruta = Path(carpeta.name) / "undervolt.xml"
        self.ruta.write_text(XML, encoding="utf-8")

    def test_xml_maps_to_driver_settings(self) -> None:
        perfil, dev = g.perfil_desde_xml(self.ruta)
        self.assertEqual(dev, "7550")
        self.assertEqual(perfil[g.OD8_OD_VOLTAGE], -80)
        self.assertEqual(perfil[g.OD8_UCLK_FMAX], 2718)
        self.assertEqual(perfil[g.OD8_POWER_PERCENTAGE], -10)
        self.assertEqual([perfil[g.OD8_FAN_CURVE_INICIO + i] for i in range(10)], CURVA)
        self.assertEqual(len(perfil), 13)
        self.assertEqual(g.describir(perfil), "voltaje -80 mV, VRAM 2718 MHz, energía -10 %, curva de ventiladores")

    def test_bad_files_are_rejected(self) -> None:
        with self.assertRaises(g.ErrorGPU):
            g.perfil_desde_xml(self.ruta.with_name("no_existe.xml"))
        self.ruta.write_text("<SYSTEM><CPU/></SYSTEM>", encoding="utf-8")
        with self.assertRaises(g.ErrorGPU):
            g.perfil_desde_xml(self.ruta)
        self.ruta.write_text("esto no es xml", encoding="utf-8")
        with self.assertRaises(g.ErrorGPU):
            g.perfil_desde_xml(self.ruta)

    def test_differences_and_range_validation(self) -> None:
        perfil, _ = g.perfil_desde_xml(self.ruta)
        self.assertEqual(g.diferencias(perfil, _estado()), {})
        perdidas = g.diferencias(perfil, _estado(**FABRICA))
        self.assertEqual(perdidas[g.OD8_OD_VOLTAGE], (0, -80))
        g.validar(perfil, _estado(**FABRICA))
        with self.assertRaises(g.ErrorGPU):
            g.validar({g.OD8_OD_VOLTAGE: -250}, _estado())  # fuera del límite del driver
        with self.assertRaises(g.ErrorGPU):
            g.validar({70: 1}, {})  # ajuste que la GPU no informa

    def test_fmin_only_sent_when_the_gpu_has_it(self) -> None:
        perfil = {g.OD8_UCLK_FMAX: 2718}
        self.assertNotIn(g.OD8_UCLK_FMIN, g.pedido_completo(perfil, _estado()))
        estado = _estado()
        estado[g.OD8_UCLK_FMIN] = g.Ajuste(500, 2000, 500, 700)
        self.assertEqual(g.pedido_completo(perfil, estado)[g.OD8_UCLK_FMIN], 700)

    def test_struct_sizes_match_the_sdk(self) -> None:
        import ctypes

        self.assertEqual(g.OD8_COUNT, 77)
        self.assertEqual(ctypes.sizeof(g._Pedidos), 4 + 77 * 12)
        self.assertEqual(ctypes.sizeof(g._Actuales), 4 + 77 * 4)


class WatcherTests(unittest.TestCase):
    def setUp(self) -> None:
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        ruta = Path(carpeta.name) / "undervolt.xml"
        ruta.write_text(XML, encoding="utf-8")
        self.prefs = {g.PREFERENCIA_RUTA: str(ruta)}
        self.eventos: queue.Queue = queue.Queue()
        self.estado = _estado()
        self.escrituras: list[dict] = []
        self.reloj = 0.0
        self.activo = True

        def escribir(perfil, dev):
            self.escrituras.append(dict(perfil))
            self.estado = _estado()  # el driver acepta el perfil
            return {}

        self.vigilante = g.VigilanteGPU(
            self.eventos, lambda: self.activo, self.prefs.get, self.prefs.__setitem__,
            leer=lambda: (self.estado, "7550", "AMD Radeon RX 9070 XT"), escribir=escribir,
            reloj=lambda: self.reloj,
        )

    def test_applied_profile_is_left_alone_and_zero_rpm_is_remembered(self) -> None:
        self.vigilante.revisar_una_vez()
        self.assertEqual(self.vigilante.ultimo_estado, "aplicado")
        self.assertEqual(self.escrituras, [])
        self.assertEqual(self.prefs[g.PREFERENCIA_EXTRAS], '{"15": 0}')

    def test_lost_profile_is_reapplied_after_two_readings(self) -> None:
        self.vigilante.revisar_una_vez()  # aplicado: recuerda cero RPM = 0
        self.estado = _estado(**FABRICA)  # pantallazo: el driver volvió a fábrica
        self.vigilante.revisar_una_vez()
        self.assertEqual(self.escrituras, [])  # primera lectura: solo sospecha
        self.vigilante.revisar_una_vez()
        self.assertEqual(len(self.escrituras), 1)
        self.assertEqual(self.escrituras[0][g.OD8_OD_VOLTAGE], -80)
        self.assertEqual(self.escrituras[0][g.OD8_FAN_ZERORPM], 0)  # el extra recordado
        self.assertEqual(self.eventos.get_nowait()[0], "gpu_profile_applied")
        self.assertEqual(self.vigilante.ultimo_estado, "aplicado")

    def test_stops_after_three_losses_in_an_hour(self) -> None:
        for _ in range(g.MAX_REAPLICACIONES):
            self.estado = _estado(**FABRICA)
            self.vigilante.revisar_una_vez()
            self.vigilante.revisar_una_vez()
            self.reloj += 300
        self.assertEqual(len(self.escrituras), 3)
        self.estado = _estado(**FABRICA)  # cuarta pérdida
        self.vigilante.revisar_una_vez()
        self.vigilante.revisar_una_vez()
        self.vigilante.revisar_una_vez()
        self.assertEqual(len(self.escrituras), 3)  # ya no reaplica
        self.assertTrue(self.vigilante.bloqueado)
        tipos = [self.eventos.get_nowait()[0] for _ in range(self.eventos.qsize())]
        self.assertEqual(tipos.count("gpu_profile_warning"), 1)
        self.vigilante.desbloquear()  # «aplica el undervolt» o reactivar en Ajustes
        self.vigilante.revisar_una_vez()
        self.vigilante.revisar_una_vez()
        self.assertEqual(len(self.escrituras), 4)

    def test_old_losses_do_not_count(self) -> None:
        for _ in range(5):
            self.estado = _estado(**FABRICA)
            self.vigilante.revisar_una_vez()
            self.vigilante.revisar_una_vez()
            self.reloj += g.VENTANA_REAPLICACIONES / 2 + 1  # dos por hora como mucho
        self.assertEqual(len(self.escrituras), 5)
        self.assertFalse(self.vigilante.bloqueado)

    def test_disabled_or_unreadable_does_nothing(self) -> None:
        self.activo = False
        self.estado = _estado(**FABRICA)
        self.vigilante.revisar_una_vez()
        self.vigilante.revisar_una_vez()
        self.assertEqual(self.escrituras, [])
        self.activo = True
        self.prefs[g.PREFERENCIA_RUTA] = "Z:/no/existe.xml"
        self.vigilante.revisar_una_vez()
        self.vigilante.revisar_una_vez()
        self.assertEqual(self.escrituras, [])
        self.assertIn("No pude leer el perfil", self.vigilante.ultimo_estado)

    def test_driver_rejection_warns_and_stops(self) -> None:
        def falla(perfil, dev):
            raise g.ErrorGPU("El driver de AMD rechazó el ajuste (código -1).")

        self.vigilante._escribir = falla
        self.estado = _estado(**FABRICA)
        self.vigilante.revisar_una_vez()
        self.vigilante.revisar_una_vez()
        self.assertEqual(self.eventos.get_nowait()[0], "gpu_profile_warning")
        self.assertTrue(self.vigilante.bloqueado)


class SoloVentiladoresTests(unittest.TestCase):
    """2026-12-26: la curva del perfil sin el undervolt. Driver de mentira."""

    SOLO = dict(voltaje=0, vram=2518, energia=0, cero_rpm=0)

    def setUp(self) -> None:
        from jarvis_app_herramientas import HerramientasMixin

        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        ruta = Path(carpeta.name) / "undervolt.xml"
        ruta.write_text(XML, encoding="utf-8")
        self.prefs = {g.PREFERENCIA_RUTA: str(ruta), g.PREFERENCIA_EXTRAS: '{"15": 0}', g.PREFERENCIA_ACTIVO: "0"}
        self.estado = _estado()  # con el undervolt puesto
        self.escrito = []
        for parche in (unittest.mock.patch.object(g, "leer_estado", lambda: (self.estado, "7550", "RX")),
                       unittest.mock.patch.object(g, "aplicar", self.aplicar),
                       unittest.mock.patch("jarvis_core.guardar_preferencia", self.prefs.__setitem__),
                       unittest.mock.patch("jarvis_core.obtener_preferencia", self.prefs.get)):
            parche.start()
            self.addCleanup(parche.stop)
        self.app = unittest.mock.Mock(_gpu_profile_enabled=False, events=queue.Queue())
        self.app.gpu_watcher = g.VigilanteGPU(self.app.events, lambda: self.app._gpu_profile_enabled, self.prefs.get,
                                              self.prefs.__setitem__, leer=lambda: g.leer_estado(),
                                              escribir=lambda perfil, dev: g.aplicar(perfil, dev))
        self.poner = lambda: HerramientasMixin._tool_apply_gpu_fan_curve(self.app)
        self.estado_dicho = lambda: HerramientasMixin._tool_gpu_profile_status(self.app)
        self.undervolt = lambda: HerramientasMixin._tool_apply_gpu_profile(self.app)

    def aplicar(self, perfil, dev=""):
        g.validar(perfil, self.estado)
        self.escrito.append(dict(perfil))
        self.estado = {i: g.Ajuste(a.minimo, a.maximo, a.defecto, perfil.get(i, a.actual)) for i, a in self.estado.items()}
        return g.diferencias(perfil, self.estado)

    def test_pone_la_curva_y_saca_el_undervolt(self) -> None:
        from jarvis_verifiers import verificar_curva_gpu

        texto = self.poner()
        self.assertEqual({i: a.actual for i, a in self.estado.items()}, {i: a.actual for i, a in _estado(**self.SOLO).items()})
        self.assertIn("37 % a 30 °C", texto)
        self.assertIn("74 % desde los 59 °C", texto)
        self.assertTrue(verificar_curva_gpu(self.app.gpu_watcher.perfil()[0]).ok)
        self.assertIn("solo tu curva de ventiladores", self.estado_dicho())
        self.assertTrue(self.app._gpu_profile_enabled)

    def test_el_vigilante_la_mantiene_sin_undervolt(self) -> None:
        self.poner()
        self.app.gpu_watcher.revisar_una_vez()
        self.assertEqual((len(self.escrito), self.app.gpu_watcher.ultimo_estado), (1, "aplicado"))
        for perdida in (FABRICA, {}):  # volvió a fábrica, o Adrenalin repuso el undervolt
            self.estado = _estado(**perdida)
            self.app.gpu_watcher.revisar_una_vez()
            self.app.gpu_watcher.revisar_una_vez()
            self.assertEqual(self.estado[g.OD8_OD_VOLTAGE].actual, 0)
            self.assertEqual(self.estado[g.OD8_FAN_CURVE_FIN].actual, 74)
        self.assertIn("curva de ventiladores", [e for e in list(self.app.events.queue) if e[0] == "gpu_profile_applied"][0][1])

    def test_aplicar_el_undervolt_vuelve_al_perfil_completo(self) -> None:
        self.poner()
        self.undervolt()
        self.assertFalse(self.app.gpu_watcher.solo_ventiladores)
        self.app.gpu_watcher.revisar_una_vez()
        self.app.gpu_watcher.revisar_una_vez()
        self.assertEqual(self.estado[g.OD8_OD_VOLTAGE].actual, -80)

    def test_perfil_sin_curva(self) -> None:
        with self.assertRaisesRegex(g.ErrorGPU, "curva"):
            g.solo_ventiladores({g.OD8_OD_VOLTAGE: -80}, self.estado)

    def test_los_ventiladores_a_secas_no_son_la_placa(self) -> None:
        for frase in ("poné los ventiladores en rojo", "apagá los ventiladores", "aplica el perfil azul"):
            self.assertIsNone(detectar_comando_gpu(frase), frase)


class PhraseTests(unittest.TestCase):
    def test_phrases(self) -> None:
        self.assertEqual(detectar_comando_gpu("Aplica el undervolt."), ("apply_gpu_profile", {}))
        self.assertEqual(detectar_comando_gpu("reaplica el undervolt de la gpu"), ("apply_gpu_profile", {}))
        self.assertEqual(detectar_comando_gpu("¿Está aplicado el undervolt?"), ("get_gpu_profile_status", {}))
        self.assertEqual(detectar_comando_gpu("revisa el undervolt"), ("get_gpu_profile_status", {}))
        self.assertIsNone(detectar_comando_gpu("aplica el tema rojo"))
        for frase in ("Coloca los valores predeterminados de la placa de video.", "poné la placa de video de fábrica",
                      "restablecé la configuración predeterminada de la gpu", "volvé la placa a los valores de fábrica",
                      "quitá el undervolt", "pon la tarjeta gráfica en valores por defecto"):
            with self.subTest(frase=frase):
                self.assertEqual(detectar_comando_gpu(frase), ("reset_gpu_defaults", {}))
        self.assertIsNone(detectar_comando_gpu("poné los valores predeterminados"))  # ¿de qué?


class FabricaTests(unittest.TestCase):
    """«Colocá los valores predeterminados de la placa de video» (2026-12-22), con un driver de mentira."""

    def test_valores_de_fabrica_son_los_del_driver(self) -> None:
        valores = g.valores_de_fabrica(_estado())
        self.assertEqual(valores[g.OD8_OD_VOLTAGE], 0)
        self.assertEqual(valores[g.OD8_UCLK_FMAX], 2518)
        self.assertEqual(valores[g.OD8_POWER_PERCENTAGE], 0)
        self.assertEqual(valores[g.OD8_FAN_ZERORPM], 1)
        self.assertEqual(set(valores), set(g.TOCADOS_POR_EL_PERFIL))
        self.assertFalse(g.en_fabrica(_estado()))
        self.assertTrue(g.en_fabrica(_estado(voltaje=0, vram=2518, energia=0, curva=[50] * 10, cero_rpm=1)))

    def test_restablecer_escribe_y_relee(self) -> None:
        escrito = {}

        class Sesion:
            nombre = "RX de prueba"

            def __init__(self):
                self.estado = _estado()

            def leer(self):
                return self.estado

            def escribir(self, valores):
                escrito.update(valores)
                self.estado = _estado(voltaje=0, vram=2518, energia=0, curva=[50] * 10, cero_rpm=1)

            def cerrar(self):
                pass

        with unittest.mock.patch.object(g, "_Sesion", Sesion), unittest.mock.patch.object(g.time, "sleep"):
            nombre, pendientes = g.restablecer()
        self.assertEqual((nombre, pendientes), ("RX de prueba", {}))
        self.assertEqual(escrito[g.OD8_OD_VOLTAGE], 0)
        self.assertEqual(escrito[g.OD8_UCLK_FMAX], 2518)

    def test_verificador(self) -> None:
        from jarvis_verifiers import verificar_gpu_de_fabrica

        fabrica = _estado(voltaje=0, vram=2518, energia=0, curva=[50] * 10, cero_rpm=1)
        self.assertTrue(verificar_gpu_de_fabrica({}, "", leer=lambda: (fabrica, "7550", "RX")).ok)
        self.assertFalse(verificar_gpu_de_fabrica({}, "", leer=lambda: (_estado(), "7550", "RX")).ok)

    def test_la_herramienta_apaga_el_vigilante_y_pide_permiso(self) -> None:
        from jarvis_app_herramientas import HerramientasMixin
        from jarvis_tool_registry import ToolRisk

        import jarvis_core as core

        app = unittest.mock.Mock(_gpu_profile_enabled=True, events=queue.Queue())
        with unittest.mock.patch.object(core, "guardar_preferencia") as guardar, \
                unittest.mock.patch.object(g, "restablecer", return_value=("RX", {})):
            texto = HerramientasMixin._tool_reset_gpu_defaults(app)
        self.assertFalse(app._gpu_profile_enabled)
        guardar.assert_called_once_with(g.PREFERENCIA_ACTIVO, "0")
        self.assertEqual(app.events.get_nowait(), ("gpu_profile_button",))
        self.assertIn("valores de fábrica", texto)
        from jarvis_tools import crear_registro_herramientas

        self.assertEqual(crear_registro_herramientas(unittest.mock.Mock()).get("reset_gpu_defaults").risk, ToolRisk.HIGH)


if __name__ == "__main__":
    unittest.main()
