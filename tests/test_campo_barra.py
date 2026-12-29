"""El campo para escribirle a Jarvis en la barra de tareas (2026-12-24). Con un Windows de mentira: ni la barra ni las
ventanas de verdad se tocan; las del campo se abren lejos de cualquier pantalla."""

import threading
import time
import tkinter as tk
import types
import unittest
from unittest.mock import Mock, patch

import jarvis_app
import jarvis_barra as b
import jarvis_floating

LEJOS = -20_000  # fuera de todas las pantallas (negativo: tests/correr.py respeta el lugar pedido)
UNA = (LEJOS, 1392, LEJOS + 2560, 1440)
OTRA = (LEJOS + 3000, 1032, LEJOS + 4920, 1080)


class LugarTests(unittest.TestCase):
    def test_junto_a_la_bandeja(self):
        self.assertEqual(b.lugar((0, 1392, 2560, 1440), 2242, 807, 96), (1894, 1400, 340, 32))
        self.assertEqual(b.lugar((-1920, 1032, 0, 1080), -106, -1113, 96), (-454, 1040, 340, 32))

    def test_se_achica_y_despues_se_esconde_con_muchos_programas(self):
        self.assertEqual(b.lugar((0, 1392, 2560, 1440), 2242, 2000, 96)[:3], (2008, 1400, 226))
        self.assertIsNone(b.lugar((0, 1392, 2560, 1440), 2242, 2150, 96))

    def test_escala_y_sin_datos_de_la_bandeja(self):
        x, y, ancho, alto = b.lugar((0, 2016, 3840, 2160), 3000, 900, 288)  # la tele al 300 %
        self.assertEqual((x + ancho, ancho, alto, y), (3000 - 24, 1020, 96, 2040))
        x, _y, ancho, _alto = b.lugar((0, 1392, 2560, 1440), None, None, 96)
        self.assertEqual(x + ancho, 2560 - b.SIN_BANDEJA - b.MARGEN)

    def test_barra_vertical(self):
        self.assertIsNone(b.lugar((0, 0, 48, 1440), None, None, 96))


class _Windows:
    """Dos barras; ``tapadas``: las que tienen un juego o un video encima."""

    def __init__(self):
        self.lista = {101: UNA, 102: OTRA}
        self.tapadas, self.sobre_el_campo = set(), set()
        self.activadas, self.levantadas = [], []
        self.frente = 555

    def barras(self):
        return dict(self.lista)

    def bandeja(self, hwnd):
        return UNA[0] + 2242 if hwnd == 101 else None

    def ventana_en(self, x, y):
        for hwnd, (izq, arr, der, abj) in self.lista.items():
            if izq <= x < der and arr <= y < abj:
                if hwnd in self.tapadas:
                    return 999
                sitio = b.lugar(self.lista[hwnd], *self.medida(hwnd), 96)
                dentro = sitio[0] <= x < sitio[0] + sitio[2]
                return hwnd if not dentro or hwnd in self.sobre_el_campo else 7000
        return None

    @staticmethod
    def medida(hwnd):
        return (UNA[0] + 2242, UNA[0] + 807) if hwnd == 101 else (OTRA[0] + 1814, OTRA[0] + 807)

    raiz = staticmethod(lambda widget: widget.winfo_id())
    raton = staticmethod(lambda: (0, 0))
    preparar = borde = staticmethod(lambda *_a: None)

    # Las ventanas del campo sí son de verdad (lejos de las pantallas): se miden y se mueven con el código real.
    real = b.Windows()

    def donde_esta(self, hwnd):
        return self.real.donde_esta(hwnd)

    def mover(self, hwnd, sitio):
        self.real.mover(hwnd, sitio)

    def levantar(self, hwnd):
        self.levantadas.append(hwnd)

    def activa(self):
        return self.frente

    def activar(self, hwnd):
        self.activadas.append(hwnd)


class _ConCampos(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Sin Tk: {error}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        parche = patch.object(b, "dpi_en", return_value=96)
        parche.start()
        self.addCleanup(parche.stop)
        self.w = _Windows()
        self.lector = types.SimpleNamespace(medidas={h: self.w.medida(h) for h in self.w.lista}, claro=False,
                                            start=Mock(), detener=Mock(), ultima=float("inf"))
        self.enviado = Mock(return_value=True)
        self.c = b.CamposBarra(self.root, self.enviado, windows=self.w, lector=self.lector)
        self.addCleanup(self.c.cerrar)

    def visibles(self):
        return {h for h, campo in self.c.campos.items() if campo.visible}

    def pasar(self, ms=150):
        listo = tk.BooleanVar(self.root)
        self.root.after(ms, lambda: listo.set(True))
        self.root.wait_variable(listo)


class CamposTests(_ConCampos):
    def test_uno_por_pantalla_y_se_va_con_ella(self):
        self.c.acomodar()
        self.assertEqual(self.visibles(), {101, 102})
        self.assertEqual(self.c.campos[101].sitio[:2], (UNA[0] + 1894, 1400))
        del self.w.lista[102]  # se apagó el monitor
        self.c.acomodar()
        self.assertEqual(set(self.c.campos), {101})

    def test_vuelve_a_su_lugar_si_windows_lo_dejo_en_otro(self):
        """2026-12-28: tras reiniciarse el Explorador quedó encima de los íconos de la bandeja."""
        self.c.acomodar()
        self.pasar()
        campo = self.c.campos[101]
        bien = campo.sitio[:4]
        self.assertEqual(self.w.real.donde_esta(campo.hwnd), bien)
        self.w.real.mover(campo.hwnd, (bien[0] + 188, *bien[1:]))  # sin que Tk ni Jarvis se lo hayan pedido
        self.assertNotEqual(self.w.real.donde_esta(campo.hwnd), bien)
        with self.assertLogs(level="WARNING") as registro:
            for _ in range(3):
                self.c.acomodar()
                self.pasar(20)
        self.assertEqual(self.w.real.donde_esta(campo.hwnd), bien)
        self.assertEqual(len(registro.output), 1)
        self.assertEqual(campo.corrido, 0)

    def test_se_corre_cuando_vuelven_los_iconos_de_la_bandeja(self):
        self.w.bandeja = lambda _h: UNA[0] + 2430  # el Explorador recién volvió: solo está el reloj
        self.c.acomodar()
        self.pasar(20)
        self.w.bandeja = lambda _h: UNA[0] + 2242
        with self.assertNoLogs(level="WARNING"):
            for _ in range(3):
                self.c.acomodar()
                self.pasar(20)
        x, _y, ancho, _alto = self.w.real.donde_esta(self.c.campos[101].hwnd)
        self.assertEqual(x + ancho, UNA[0] + 2242 - b.MARGEN)

    def test_pantalla_completa_lo_esconde_solo_ahi(self):
        self.c.acomodar()
        self.w.tapadas = {101}
        self.c.acomodar()
        self.assertEqual(self.visibles(), {101, 102})  # una vuelta sola puede ser un globo de ayuda
        self.c.acomodar()
        self.assertEqual(self.visibles(), {102})
        self.w.tapadas = set()
        self.c.acomodar()
        self.assertEqual(self.visibles(), {101, 102})

    def test_si_la_barra_lo_tapa_vuelve_arriba(self):
        self.c.acomodar()
        self.w.levantadas.clear()
        self.c.acomodar()
        self.assertEqual(self.w.levantadas, [])  # a la vista: no se toca
        self.w.sobre_el_campo = {101}
        self.c.acomodar()
        self.assertEqual(self.w.levantadas, [self.c.campos[101].hwnd])
        self.c.destapar()  # entre una vuelta completa y otra
        self.assertEqual(self.w.levantadas, [self.c.campos[101].hwnd] * 2)

    def test_sin_lugar_se_esconde(self):
        self.c.acomodar()
        self.lector.medidas[101] = (UNA[0] + 2242, UNA[0] + 2200)
        self.c.acomodar()
        self.assertEqual(self.visibles(), {102})

    def test_enter_devuelve_el_teclado_y_manda_la_orden(self):
        self.c.acomodar()
        campo = self.c.campos[101]
        self.assertEqual((campo.entrada.get(), campo.texto()), (b.TEXTO, ""))
        campo._enviar()  # la ayuda no es una orden
        campo._foco(True)
        self.assertEqual(campo.entrada.get(), "")
        campo.entrada.insert(0, "  prendé la luz ")
        campo._enviar()
        self.assertEqual(self.w.activadas, [555])
        self.enviado.assert_not_called()  # recién con la otra ventana activa
        self.pasar()
        self.enviado.assert_called_once_with("prendé la luz", (UNA[0] + 1894 + 170, 1400))
        self.assertEqual(campo.entrada.get(), b.TEXTO)

    def test_lo_que_no_se_pudo_mandar_no_se_pierde(self):
        self.c.acomodar()
        self.enviado.return_value = False
        campo = self.c.campos[102]
        campo.escribir("contame un cuento")
        campo._enviar()
        self.pasar()
        self.assertEqual(campo.texto(), "contame un cuento")

    def test_escape_borra_y_suelta(self):
        self.c.acomodar()
        campo = self.c.campos[101]
        campo.escribir("no, nada")
        campo._cancelar()
        self.assertEqual((campo.texto(), self.w.activadas), ("", [555]))
        self.enviado.assert_not_called()

    def test_estado_y_tema_claro(self):
        self.c.acomodar()
        campo = self.c.campos[101]
        self.c.estado("Procesando…")
        self.assertEqual((campo.entrada.get(), campo.texto()), ("Procesando…", ""))
        self.c.campos[102].escribir("a medias")
        self.c.estado("")
        self.assertEqual((campo.entrada.get(), self.c.campos[102].texto()), (b.TEXTO, "a medias"))
        self.lector.claro = True
        self.c.acomodar()
        self.assertEqual(str(campo.entrada.cget("bg")), b.COLORES[True][0])

    def test_una_falla_no_corta_las_vueltas(self):
        with patch.object(self.c, "acomodar", side_effect=OSError("explorador reiniciándose")), \
                self.assertLogs(level="ERROR") as registro:
            for _ in range(2 * b.ACOMODAR_CADA):
                self.root.after_cancel(self.c._id) if self.c._id else None
                self.c._vuelta()
        self.assertEqual(len(registro.records), 1)
        self.assertIsNotNone(self.c._id)


class SinLecturaTests(_ConCampos):
    """2026-12-26: Jarvis arrancó y el campo no salió en ninguna pantalla: el hilo que mide las barras no contestó."""

    def test_sale_igual_aunque_nunca_se_pueda_medir(self):
        self.lector.medidas = {}
        self.c.acomodar()
        self.assertEqual(self.visibles(), set())  # un momento se espera
        with patch.object(b, "ESPERA_LECTURA", 0), patch.object(self.w, "medida", lambda h: (
                UNA[0] + 2242 if h == 101 else None, None)):
            self.c.acomodar()
            self.assertEqual(self.visibles(), {101, 102})
        self.lector.medidas = {h: self.w.medida(h) for h in self.w.lista}  # al fin contestó: se acomoda
        self.c.acomodar()
        self.assertEqual(self.c.campos[102].sitio[0], b.lugar(OTRA, *self.w.medida(102), 96)[0])

    def test_un_lector_trabado_se_reemplaza(self):
        soltar = threading.Event()
        self.addCleanup(soltar.set)
        self.w.tema_claro = lambda: False
        self.w.leer_barra = lambda _hwnd: soltar.wait(20)  # la primera lectura no vuelve nunca
        trabado = self.c.lector = b.Lector(self.w)
        trabado.start()
        time.sleep(0.3)
        self.w.leer_barra = self.w.medida
        self.c._paciencia = 0.1
        with self.assertLogs(level="WARNING") as registro:
            self.c.cuidar_lector()
        self.assertIn("soltar.wait", registro.output[0])  # dice dónde estaba
        self.assertIsNot(self.c.lector, trabado)
        hasta = time.monotonic() + 10
        while not self.c.lector.medidas and time.monotonic() < hasta:
            time.sleep(0.05)
        self.c.acomodar()
        self.assertEqual(self.visibles(), {101, 102})
        self.c._paciencia = 60
        otro = self.c.lector
        self.c.cuidar_lector()
        self.assertIs(self.c.lector, otro)  # el que anda no se toca


class LectorTests(unittest.TestCase):
    def test_una_barra_que_falla_conserva_lo_ultimo(self):
        w = Mock(tema_claro=Mock(return_value=True), barras=Mock(return_value={1: UNA, 2: OTRA}))
        w.leer_barra.side_effect = [(10, 5), (20, 6), OSError("se fue"), (21, 6)]
        lector = b.Lector(w)
        lector.leer()
        lector.leer()
        self.assertEqual((lector.medidas, lector.claro), ({1: (10, 5), 2: (21, 6)}, True))


class OrdenTests(_ConCampos):
    """Lo escrito llega como en el chat y la respuesta sale en el aviso de esa pantalla."""

    def setUp(self):
        super().setUp()
        self.app = app = types.SimpleNamespace(
            root=self.root, campo_barra=self.c, busy=False, recorder=None, _pending_plan_reply=None, _closing=False,
            _pending_approval_kind=None, _barra_vigila=None, REVISAR_BARRA_MS=10, _pending_power_action=None,
            floating=jarvis_floating.AvisoFlotante(self.root, Mock()), _floating_enabled=False,
            _APPROVAL_PHRASES=jarvis_app.JarvisApp._APPROVAL_PHRASES)
        self.addCleanup(app.floating.destruir)
        for nombre in ("_send_text_as_typed", "_anotar_para_despues", "_add_message", "_resolve_plan_approval", "_set_status"):
            setattr(app, nombre, Mock())
        for nombre in ("_on_texto_barra", "_empezar_orden_barra", "_vigilar_orden_barra",
                       "_approval_decision", "_approval_hint", "_floating_active"):
            setattr(app, nombre, types.MethodType(getattr(jarvis_app.JarvisApp, nombre), app))
        # El aviso no se dibuja: saldría en una pantalla de verdad.
        app.floating._mostrar = Mock()

    def test_orden_y_aviso_en_esa_pantalla(self):
        self.root.state = lambda: "normal"  # Jarvis abierto, detrás de otra ventana
        self.assertFalse(self.app._floating_active())
        self.assertTrue(self.app._on_texto_barra("prendé la luz", (30, 40)))
        self.app._send_text_as_typed.assert_called_once_with("prendé la luz")
        self.assertEqual(self.app.floating.punto, (30, 40))
        self.assertTrue(self.app._floating_active())
        self.w.frente = self.w.raiz(self.root)  # Jarvis activo en otra pantalla: la respuesta sale igual
        self.assertTrue(self.app._floating_active())
        self.pasar(120)  # terminó y el aviso se fue
        self.assertFalse(self.app._orden_de_barra)
        self.assertIsNone(self.app.floating.punto)

    def test_el_aviso_no_vuelve_mientras_trabaja(self):
        self.app.busy = True
        self.app._anotar_para_despues.return_value = True
        self.assertTrue(self.app._on_texto_barra("apagá la luz", (0, 0)))
        self.app._send_text_as_typed.assert_not_called()
        self.pasar(120)
        self.assertTrue(self.app._orden_de_barra)
        self.app._anotar_para_despues.return_value = False
        self.assertFalse(self.app._on_texto_barra("contame un cuento", (0, 0)))  # el texto vuelve al campo
        self.app.busy = False
        self.pasar(120)

    def test_si_y_no_contestan_la_pregunta(self):
        self.app.busy, self.app._pending_plan_reply, self.app._pending_approval_kind = True, Mock(), "power"
        self.app._pending_power_action = "shutdown"
        self.assertFalse(self.app._on_texto_barra("qué hora es", (0, 0)))
        self.app._resolve_plan_approval.assert_not_called()
        self.assertTrue(self.app._on_texto_barra("no", (0, 0)))
        self.app._resolve_plan_approval.assert_called_once_with(False)
        self.assertTrue(self.app._on_texto_barra("sí", (0, 0)))
        self.app._resolve_plan_approval.assert_called_with(True)
        self.app._closing = True


if __name__ == "__main__":
    unittest.main()
