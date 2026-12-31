"""Vistas nuevas de la barra lateral (jarvis_ui_vistas): se dibujan con datos de ejemplo, sin leer el sistema."""

import queue
import tkinter as tk
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

import jarvis_grabador
import jarvis_ui_vistas as v
from jarvis_commands import detectar_navegacion
from jarvis_ui import JarvisUIMixin


class Host(v.VistasMixin, JarvisUIMixin):
    def __init__(self, root):
        self.root = root
        self.events = queue.Queue()
        self.busy = False
        self._current_page = "programas"
        self._start_direct_tool_action = Mock()
        self._set_status = Mock()
        self._manejar_grabacion = Mock()


def todos(widget) -> list:
    salida = []
    for hijo in widget.winfo_children():
        salida += [hijo, *todos(hijo)]
    return salida


def textos(widget) -> list[str]:
    salida = []
    for hijo in widget.winfo_children():
        try:
            salida.append(hijo.cget("text"))
        except tk.TclError:
            pass
        salida += textos(hijo)
    return salida


class VistasTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Sin Tk: {error}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.host = Host(self.root)
        self.paginas = {n: tk.Frame(self.root) for n in v.VISTAS}
        self.host._build_vistas(self.paginas)

    def render(self, nombre, datos):
        self.host._render_vista(nombre, datos)
        return " | ".join(textos(self.host._vista_cuerpos[nombre]))

    def test_system_view(self):
        texto = self.render("sistema", {"ajustes": {"night_light": False, "dark_mode": True, "wifi": None, "bluetooth": True},
                                        "red": [("Ethernet", True, True), ("Wi-Fi", True, False)],
                                        "encendido": ["Desactivá el inicio rápido."], "errores": []})
        self.assertIn("Luz nocturna", texto)
        self.assertIn("desactivado", texto)
        self.assertIn("no se pudo leer", texto)
        self.assertIn("●  Ethernet", texto)
        self.assertIn("CAÍDAS\nÚltimos 7 días", texto)
        # Los interruptores: clic en el de la luz nocturna (apagada) la prende con la herramienta de siempre.
        interruptores = [w for w in todos(self.host._vista_cuerpos["sistema"]) if hasattr(w, "jarvis_encendido")]
        self.assertEqual([w.jarvis_encendido for w in interruptores], [False, True, None, True])
        interruptores[0].jarvis_alternar()
        self.host._start_direct_tool_action.assert_called_once_with(
            "windows_setting", {"setting": "night_light", "state": "on"}, "Luz nocturna: on")

    def test_messages_view(self):
        texto = self.render("mensajeria", {"cuentas": ["google"], "correos": [("Ana", "Factura")],
                                           "eventos": [(datetime(2026, 11, 21, 10, 0), "Dentista", False)], "errores": []})
        self.assertIn("conectada", texto)
        self.assertIn("CONECTAR", texto)  # Outlook sin conectar
        self.assertIn("Factura", texto)
        self.assertIn("1.  Ana", texto)
        self.assertIn("Dentista", texto)
        self.assertIn("REVISAR", texto)

    def test_tasks_view(self):
        pasos = [jarvis_grabador.Paso("click", "brave", "ButtonControl", "YouTube", etiqueta="Brave")]
        texto = self.render("tareas", {"grabaciones": [("Abrir YouTube", pasos, Path("x.json"))], "copiados": ["hola mundo"]})
        self.assertIn("TAREAS GRABADAS (1)", texto)
        self.assertIn("▶ REPETIR", texto)
        self.assertIn("hola mundo", texto)

    def test_error_and_busy(self):
        self.assertIn("NO PUDE LEER", self.render("sistema", {"error": "algo"}))
        self.host.busy = True
        self.host._accion_vista("windows_setting", {}, "x")
        self.host._start_direct_tool_action.assert_not_called()


class NavegacionTests(unittest.TestCase):
    def test_voice_navigation_to_the_new_views(self):
        self.assertEqual(detectar_navegacion("Jarvis, abrí los programas"), "programas")
        self.assertEqual(detectar_navegacion("mostrame las actualizaciones"), "programas")
        self.assertEqual(detectar_navegacion("andá a sistema"), "sistema")
        self.assertEqual(detectar_navegacion("abrí el calendario"), "mensajeria")
        self.assertEqual(detectar_navegacion("abrí las tareas grabadas"), "tareas")
        self.assertEqual(detectar_navegacion("ve a ajustes"), "ajustes")

    def test_data_readers_survive_errors(self):
        with patch("jarvis_winget.actualizaciones", side_effect=FileNotFoundError("sin winget")), \
                patch("jarvis_ajustes.listar_inicio", return_value=[]), patch("jarvis_ui_programas.recientes", return_value=[]), \
                patch("jarvis_iconos_programas.instalados", return_value=[]):
            datos = v.datos_programas()
            self.assertEqual(datos["error_winget"], "sin winget")
            self.assertEqual(v.datos_programas(True)["error_winget"], "")  # solo el inicio: ni le pregunta a winget
        with patch("jarvis_correo.conectadas", return_value=[]):
            self.assertEqual(v.datos_mensajeria()["cuentas"], [])


if __name__ == "__main__":
    unittest.main()


class PlacaVistaTests(unittest.TestCase):
    def test_adapter_buttons(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Sin Tk: {error}")
        root.withdraw()
        self.addCleanup(root.destroy)
        host = Host(root)
        host._build_vistas({n: tk.Frame(root) for n in v.VISTAS})
        host._render_vista("sistema", {"ajustes": {}, "red": [("Ethernet", True, True), ("Wi-Fi", False, False)],
                                       "encendido": [], "errores": []})
        texto = " | ".join(textos(host._vista_cuerpos["sistema"]))
        self.assertIn("DESHABILITAR", texto)
        self.assertIn("HABILITAR", texto)
        self.assertIn("deshabilitada", texto)
