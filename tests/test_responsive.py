"""Nada queda oculto ni cortado (2026-12-18, pedido del usuario): al sumar AURA al encabezado, los botones de la
derecha quedaron fuera de la ventana. Se arma la ventana de verdad y se revisa cada sección en varios tamaños."""

import queue
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import jarvis_core as core
import jarvis_costumbres
import jarvis_system
import jarvis_ui_aura
import jarvis_ui_kit as kit
from jarvis_tools import crear_registro_herramientas
from recortes import recortes
from test_ventana_unica import _Vista

ESTADO = {"encendida": True, "modo": "escena", "brillo": 70, "temperatura": 0, "color": None, "escena": "fuego",
          "minutos_restantes": 25, "no_molestar": True}
FOCOS = [{"id": "a", "nombre": "Cuarto", "lugar": "techo", "estado": ESTADO, "error": None},
         {"id": "b", "nombre": "Smart Lâmpada Wi-Fi del escritorio 2", "lugar": "pc", "estado": ESTADO, "error": None}]
ENCHUFES = [{"id": "e", "nombre": "Smart Plug del velador y el cargador 2", "lugar": "mesa de luz", "error": None,
             "estado": {"encendido": True, "potencia": 45.2, "minutos_restantes": 0}}]

SUGERIDA = jarvis_costumbres.Sugerencia(
    "tras_accion", ("cambiar el monitor principal",), "lights_control", {"action": "scene"},
    "poner la luz «Smart Lâmpada Wi-Fi del escritorio 2» en modo «deslumbrante»", "Después de cambiar el monitor principal", 14, 17, 12)


class ConVentana(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Sin Tk: {error}")
        self.root.withdraw()
        self.root.maxsize(4000, 4000)  # la pantalla de GitHub es de 1024×768 y Windows no dejaba pasar de ahí
        self.addCleanup(self.root.destroy)

    def esperar(self, segundos):
        fin = time.monotonic() + segundos
        while time.monotonic() < fin:
            self.root.update()
            time.sleep(0.005)

    def hasta_que_entre(self, raiz, segundos=2.5):
        """Las vistas se acomodan con una demora corta: se espera a que no quede nada cortado."""
        fin = time.monotonic() + segundos
        self.esperar(0.15)
        while (quedan := recortes(raiz)) and time.monotonic() < fin:
            self.esperar(0.1)
        return quedan


class VentanaTests(ConVentana):
    def setUp(self):
        super().setUp()
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        for parche in (patch.object(core, "DB_PATH", Path(carpeta.name) / "jarvis_memory.db"),
                       patch.object(core, "_database_initialized", False),
                       patch.object(jarvis_system, "juegos_guardados", return_value=None),
                       patch.object(jarvis_system, "listar_juegos", return_value=[]),
                       patch.object(jarvis_costumbres, "sugerencias", return_value=[SUGERIDA, SUGERIDA])):
            parche.start()
            self.addCleanup(parche.stop)
        core.inicializar_base_datos()
        self.vista = _Vista(self.root, crear_registro_herramientas(Mock()))
        self.vista.events = queue.Queue()
        jarvis_ui_aura.pintar_insignias(self.vista, FOCOS)
        self.vista._vista_luces.pintar({"focos": FOCOS, "nube": True, "musica": {"activa": False, "focos": []}})
        self.vista._vista_enchufes.pintar({"enchufes": ENCHUFES, "nube": True})
        aparato = lambda id_, nombre, tipo, w: {"id": id_, "nombre": nombre, "tipo": tipo, "ahora": w, "hoy": 12.345, "mes": 312.5,
                                                "horas": [0.2] * 24, "dias7": [3.0] * 7, "dias30": [3.0] * 30}
        self.vista._vista_energia.pintar({"aparatos": [aparato("pc", "PC", "medido + estimado", 486.0),
                                                        aparato("e1", "Luz del escritorio grande", "estimado", 9.0)],
                                          "ahora": 495.0, "hoy": 24.69, "mes": 625.0, "dia_del_mes": 22, "dias": ["2026-12-22"] * 30,
                                          "analisis": [{"titulo": "Contra la semana pasada", "texto": "un 18 % más"},
                                                       {"titulo": "A este ritmo, un mes", "texto": "1.312 kWh ($ 308.845)"}],
                                          "precio_kwh": 235.4})  # «$ 147.125» y «235 $/kWh» tienen que entrar

        import jarvis_discos

        gb = jarvis_discos.GB
        self.vista._vista_discos.pintar({
            "discos": [{"unidad": u, "titulo": u, "libre": 79 * gb, "total": 927 * gb} for u in ("C:", "D:", "E:")],
            "arboles": {"C:": {"n": "C:", "b": 800 * gb, "k": [{"n": f"Una carpeta con un nombre bastante largo {n}", "b": 60 * gb}
                                                                for n in range(12)]}},
            "momento": 1_700_000_000,
            "revisar": [jarvis_discos.Sugerencia(str(n), "Biblioteca vieja de Steam (SteamLibrary)", "Steam no la tiene en su lista de "
                                                 "bibliotecas. Último cambio: mayo de 2025. No entra en la Papelera de ese disco.", 84 * gb,
                                                 jarvis_discos.PARA_SIEMPRE, "D:") for n in range(5)]})

    def test_discos_para_revisar_no_se_corta(self):
        vista = self.vista._vista_discos
        vista._elegir("revisar")
        vista._marcar("1")
        for confirmando in (False, True):
            vista.confirmando = confirmando
            vista._pintar_panel()
            for tamano in ((940, 640), (958, 996), (1500, 900)):
                self._revisar(*tamano, ("discos",))

    def _revisar(self, ancho, alto, paginas):
        self.root.geometry(f"{ancho}x{alto}+0+0")
        self.root.deiconify()
        self.esperar(0.3)
        for pagina in paginas:
            self.vista._show_page(pagina)
            with self.subTest(pagina=pagina, tamano=f"{ancho}x{alto}"):
                self.assertEqual(self.hasta_que_entre(self.root), [])

    def test_ninguna_seccion_se_corta(self):
        for tamano in ((940, 640), (958, 996), (1500, 900)):  # el mínimo, media pantalla y ancha
            self._revisar(*tamano, self.vista._pages)

    def test_lo_que_se_agregue_al_encabezado_no_empuja_al_resto(self):
        fila = self.vista.header_actions
        for n in range(4):
            fila.agregar(self.vista._ui_button(fila, f"★  BOTÓN NUEVO {n}", lambda: None))
        self._revisar(958, 996, ("chat", "rutinas", "luces"))
        self._revisar(940, 640, ("chat", "rutinas"))

    def test_los_botones_vuelven_enteros_al_agrandar(self):
        self._revisar(958, 996, ("chat",))
        self.assertEqual(self.vista.conversations_button.cget("text"), "☰  CHATS")
        self._revisar(1500, 900, ("chat",))
        self.assertEqual(self.vista.conversations_button.cget("text"), "☰  CONVERSACIONES")
        self.vista._show_page("luces")
        self.esperar(0.2)
        self.assertFalse(self.vista.conversations_button.winfo_ismapped())


class FilaFluidaTests(ConVentana):
    def _fila(self, ancho, cuantos=3, **opciones):
        marco = tk.Frame(self.root, width=ancho, height=900)
        marco.pack_propagate(False)
        marco.pack()
        fila = kit.FilaFluida(marco, **opciones)
        fila.pack(fill="x")
        botones = [fila.agregar(tk.Button(fila, text=f"BOTÓN LARGO {n}"), (f"BOTÓN LARGO {n}", f"B{n}"))
                   for n in range(cuantos)]
        self.root.geometry(f"{max(ancho, 300)}x920+0+0")
        self.root.deiconify()
        self.esperar(0.2)
        return marco, fila, botones

    def test_abrevia_antes_de_bajar_de_linea(self):
        _marco, _fila, botones = self._fila(250)
        self.assertEqual(len({b.winfo_rooty() for b in botones}), 1)
        self.assertIn("B0", [b.cget("text") for b in botones])

    def test_si_ni_abreviado_entra_sigue_abajo(self):
        marco, _fila, botones = self._fila(220, cuantos=12)
        self.assertGreater(len({b.winfo_rooty() for b in botones}), 1)
        self.assertEqual(recortes(marco), [])

    def test_se_acomoda_si_cambia_un_texto(self):
        marco, fila, _botones = self._fila(330, cuantos=0)
        uno, dos = (fila.agregar(tk.Button(fila, text="CORTO")) for _ in range(2))
        self.esperar(0.15)
        self.assertEqual(uno.winfo_rooty(), dos.winfo_rooty())
        dos.configure(text="AHORA ESTE BOTÓN DICE ALGO MUCHO MÁS LARGO")
        self.esperar(0.25)
        self.assertGreater(dos.winfo_rooty(), uno.winfo_rooty())
        self.assertEqual(recortes(marco), [])

    def test_recortes_encuentra_lo_que_se_sale(self):
        marco = tk.Frame(self.root, width=120, height=60)
        marco.pack_propagate(False)
        marco.pack()
        for n in range(3):
            tk.Button(marco, text=f"BOTÓN LARGO {n}").pack(side="left")
        self.root.geometry("300x200+0+0")
        self.root.deiconify()
        self.esperar(0.2)
        self.assertGreaterEqual(len(recortes(marco)), 2)


if __name__ == "__main__":
    unittest.main()
