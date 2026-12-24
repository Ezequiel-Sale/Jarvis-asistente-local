"""Dos confirmaciones a la vez en el celular (2026-12-24).

Al poner la huella para manejar el mouse saltó la confirmación de una rutina: la PC guardaba una sola pregunta, así que la del
mouse quedó sin respuesta posible, su tarjeta seguía abierta y los pedidos siguientes se ignoraban sin avisar."""

import queue
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import jarvis_floating
import jarvis_mobile
import test_clics_ventana
from test_movil import _pedir, _vincular


class ServidorTests(unittest.TestCase):
    def setUp(self) -> None:
        guardado: dict[str, str] = {}
        self.eventos: queue.Queue = queue.Queue()
        self.servidor = jarvis_mobile.ServidorMovil(
            self.eventos, jarvis_mobile.Vinculacion(guardado.get, guardado.__setitem__),
            ocupado=lambda: True, control_permitido=lambda: True)
        self.token = _vincular(self.servidor)
        self.eventos.get_nowait()

    def pedir(self, metodo, ruta, cuerpo=None):
        return _pedir(self.servidor, metodo, ruta, cuerpo, token=self.token)

    def abiertas(self):
        return [p["qid"] for p in self.pedir("GET", "/api/events?since=-1")[1]["questions"]]

    def test_las_dos_se_pueden_responder(self) -> None:
        self.servidor.pregunta("mouse", "¿Control?", "PERMITIR", "NO", alto_riesgo=True, imagen=b"a")
        self.servidor.pregunta("rutina", "¿Ejecuto?", "SÍ", "NO", imagen=b"b")
        self.assertEqual(self.abiertas(), ["mouse", "rutina"])
        self.assertEqual(self.pedir("GET", "/api/question/mouse/image")[1], b"a")
        self.assertEqual(self.pedir("POST", "/api/answer", {"qid": "mouse", "approve": True})[0], 200)
        self.servidor.pregunta_resuelta("rutina", "✕")
        datos = self.pedir("GET", "/api/events?since=-1")[1]
        self.assertEqual(datos["pending"], "mouse")  # la app anterior vuelve a la que queda
        self.servidor.pregunta_resuelta("mouse", "✓")
        self.assertEqual(self.abiertas(), [])
        self.assertEqual(self.pedir("POST", "/api/answer", {"qid": "mouse", "approve": True})[0], 409)

    def test_se_puede_pedir_el_control_con_otra_pregunta_abierta(self) -> None:
        self.servidor.pregunta("rutina", "¿Ejecuto?", "SÍ", "NO")
        self.assertTrue(self.pedir("POST", "/api/control", {"on": True})[1]["pending"])
        self.assertEqual(self.eventos.get_nowait(), ("mobile_control_request",))

    def test_una_que_nadie_cerro_no_queda_para_siempre(self) -> None:
        self.servidor.pregunta("q", "¿?", "SÍ", "NO")
        ahora = time.monotonic()
        self.assertEqual(len(self.servidor.preguntas_abiertas(ahora + 300)), 1)
        self.assertEqual(self.servidor.preguntas_abiertas(ahora + 311), [])

    def test_repetir_despierta_al_celular(self) -> None:
        self.servidor.pregunta("q", "¿?", "SÍ", "NO", alto_riesgo=True)
        antes = self.servidor.registro.ultimo
        self.assertTrue(self.servidor.repetir_pregunta("q"))
        self.assertEqual([e["qid"] for e in self.servidor.registro.desde(antes)], ["q"])
        self.assertFalse(self.servidor.repetir_pregunta("otra"))


class AvisoTests(unittest.TestCase):
    def test_la_tapada_vuelve_al_aviso(self) -> None:
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Sin Tk: {error}")
        root.withdraw()
        self.addCleanup(root.destroy)
        aviso = jarvis_floating.AvisoFlotante(root, Mock())
        a, b = object(), object()
        aviso.pregunta("¿Primera?", Mock(), Mock(), si="PERMITIR", clave=a)
        aviso.pregunta("¿Segunda?", Mock(), Mock(), clave=b)
        aviso.quitar_pregunta("✓", clave=b)
        self.assertEqual((aviso._pregunta[0], aviso._botones[0]), ("¿Primera?", "PERMITIR"))
        aviso.pregunta("¿Tercera?", Mock(), Mock(), clave=b)
        aviso.quitar_pregunta("✓", clave=a)  # la de abajo: la que se ve no cambia
        self.assertEqual(aviso._pregunta[0], "¿Tercera?")
        aviso.quitar_pregunta("✓", clave=b)
        self.assertIsNone(aviso._pregunta)


class VentanaTests(unittest.TestCase):
    """La ventana real de Jarvis con el servidor real del celular (sin red)."""

    setUp_ventana = test_clics_ventana.ClicsTests.setUp
    maxDiff = None

    def setUp(self) -> None:
        self.setUp_ventana()
        a = self.app
        guardado: dict[str, str] = {}
        a.mobile = jarvis_mobile.ServidorMovil(
            a.events, jarvis_mobile.Vinculacion(guardado.get, guardado.__setitem__), control_permitido=lambda: True)
        a.mobile.activo = lambda: True
        a._mobile_control_enabled = True
        a._mobile_callbacks = {}
        a._control_card = None
        a._pending_plan_reply = a._plan_dialog = a._pending_approval_kind = a._pending_power_action = None
        a._recording_for_plan_approval = a._mobile_enabled = a._mobile_screen_enabled = False
        a._screen_badge = None
        a._plan_approve_button = a._plan_reject_button = a._plan_voice_button = None
        self.usadas = []

        def ejecutar(nombre, argumentos, **_k):
            self.usadas.append((nombre, argumentos))
            a.mobile.activar_control(argumentos["enable"])
        parche = patch.object(a, "tool_registry", SimpleNamespace(execute=ejecutar, get=a.tool_registry.get))
        parche.start()
        self.addCleanup(parche.stop)
        self.token = _vincular(a.mobile)
        a.events.get_nowait()  # «celular vinculado»

    def pedir(self, metodo, ruta, cuerpo=None):
        return _pedir(self.app.mobile, metodo, ruta, cuerpo, token=self.token)

    def abiertas(self):
        return self.app.mobile.preguntas_abiertas()

    def esperar(self, condicion, segundos=5.0):
        limite = time.monotonic() + segundos
        while not condicion() and time.monotonic() < limite:
            self.root.update()
            time.sleep(0.01)
        self.assertTrue(condicion())

    def pedir_control(self):
        self.pedir("POST", "/api/control", {"on": True})
        self.esperar(lambda: any("control" in p["text"] for p in self.abiertas()))
        return next(p["qid"] for p in self.abiertas() if "control" in p["text"])

    def rutina(self):
        reply: queue.Queue = queue.Queue(maxsize=1)
        self.app._show_plan_confirmation("Rutina de prueba", [], reply)
        return reply, self.abiertas()[-1]["qid"]

    def test_la_rutina_salta_mientras_se_pone_la_huella(self) -> None:
        mouse = self.pedir_control()
        reply, rutina = self.rutina()
        self.assertEqual(self.pedir("POST", "/api/answer", {"qid": mouse, "approve": True})[0], 200)
        self.esperar(self.app.mobile.control_activo)
        self.assertEqual(self.usadas, [("mobile_remote_control", {"enable": True})])
        self.assertTrue(reply.empty())  # la rutina sigue esperando su propia respuesta
        self.pedir("POST", "/api/answer", {"qid": rutina, "approve": False})
        self.esperar(lambda: not reply.empty())
        self.assertFalse(reply.get_nowait())
        self.assertEqual(self.abiertas(), [])

    def test_el_mouse_se_pide_con_la_rutina_ya_preguntando(self) -> None:
        reply, _rutina = self.rutina()
        boton = self.app._plan_approve_button
        mouse = self.pedir_control()
        self.assertIs(self.app._plan_approve_button, boton)  # los botones del plan siguen siendo los suyos
        self.pedir("POST", "/api/answer", {"qid": mouse, "approve": True})
        self.esperar(self.app.mobile.control_activo)
        self.app._resolve_plan_approval(True)  # «sí» por voz
        self.assertTrue(reply.get_nowait())

    def test_volver_a_tocar_el_mouse_repite_la_misma_pregunta(self) -> None:
        mouse = self.pedir_control()
        antes = self.app.mobile.registro.ultimo
        self.pedir("POST", "/api/control", {"on": True})
        self.esperar(lambda: self.app.mobile.registro.ultimo > antes)
        self.assertEqual([p["qid"] for p in self.abiertas()], [mouse])

    def test_un_pedido_sin_respuesta_vence_y_se_puede_pedir_otro(self) -> None:
        self.app.CONTROL_REQUEST_SECONDS = 0
        self.pedir("POST", "/api/control", {"on": True})
        self.esperar(lambda: any("Venció" in e.get("text", "") for e in self.app.mobile.registro.desde(-1)))
        self.assertIsNone(self.app._control_card)
        self.app.CONTROL_REQUEST_SECONDS = 120
        mouse = self.pedir_control()
        self.pedir("POST", "/api/answer", {"qid": mouse, "approve": True})
        self.esperar(self.app.mobile.control_activo)

    def test_una_respuesta_tarde_no_aprueba_el_plan_siguiente(self) -> None:
        _reply, vieja = self.rutina()
        self.app._pending_plan_reply = None  # quedó huérfana
        nueva, _ = self.rutina()
        self.pedir("POST", "/api/answer", {"qid": vieja, "approve": True})
        self.esperar(lambda: all(p["qid"] != vieja for p in self.abiertas()))
        self.assertTrue(nueva.empty())


if __name__ == "__main__":
    unittest.main()
