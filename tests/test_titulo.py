"""La barra del título de las ventanas (2026-12-26, pedido del usuario)."""

import tkinter as tk
import unittest
from unittest.mock import patch

import jarvis_titulo


class BarraDelTituloTests(unittest.TestCase):
    def setUp(self):
        try:
            self.raiz = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Sin Tk: {error}")
        self.addCleanup(self.raiz.destroy)
        self.puestos = {}
        parche = patch.object(jarvis_titulo, "_poner", lambda hwnd, que, valor: self.puestos.setdefault(hwnd, {}).update({que: valor}))
        parche.start()
        self.addCleanup(parche.stop)

    def test_la_principal_y_las_que_se_abren_despues(self):
        jarvis_titulo.pintar_todas(self.raiz)
        self.raiz.update()
        colores = {20: 1, 35: 0x312D2B, 36: 0xFFFFFF}  # Windows los pide azul-verde-rojo
        self.assertEqual(self.puestos.get(int(self.raiz.wm_frame(), 16)), colores)
        self.puestos.clear()
        otra = tk.Toplevel(self.raiz)
        tk.Label(otra, text="algo adentro").pack()
        self.raiz.update()
        self.assertEqual(self.puestos, {int(otra.wm_frame(), 16): colores})
        self.puestos.clear()
        sin_barra = tk.Toplevel(self.raiz)
        sin_barra.overrideredirect(True)
        self.raiz.update()
        self.assertEqual(self.puestos, {})

    def test_si_windows_no_lo_permite_sigue_igual(self):
        with patch.object(jarvis_titulo, "_poner", side_effect=OSError("no está")):
            jarvis_titulo.pintar_todas(self.raiz)
            self.raiz.update()
        self.assertTrue(self.raiz.winfo_exists())


if __name__ == "__main__":
    unittest.main()
