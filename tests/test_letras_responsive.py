"""Letras que siguen al ancho de la ventana (2026-12-11): ``jarvis_ui_kit.factor_letra`` y ``escalar_letras``."""

import tkinter as tk
import unittest

import jarvis_ui_kit as kit


class FactorTests(unittest.TestCase):
    def test_factor_entre_minimo_y_uno(self):
        self.assertEqual(kit.factor_letra(2000, 1500), 1.0)
        self.assertEqual(kit.factor_letra(1500, 1500), 1.0)
        self.assertEqual(kit.factor_letra(1200, 1500), 0.8)
        self.assertEqual(kit.factor_letra(500, 1500), kit.FACTOR_LETRA_MIN)
        self.assertEqual(kit.factor_letra(1210, 1500), 0.8)  # pasos de 0,05
        self.assertEqual(kit.factor_letra(100, 0), 1.0)


class EscalarTests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Sin Tk: {error}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    @staticmethod
    def _tam(widget) -> int:
        return int(widget.tk.splitlist(widget.cget("font"))[1])

    def test_escala_y_vuelve_al_tamano_de_diseno(self):
        marco = tk.Frame(self.root)
        titulo = tk.Label(marco, text="Hola", font=("Arial", 20, "bold"))
        dentro = tk.Frame(marco)
        texto = tk.Label(dentro, text="chico", font=("Arial", 10))
        excluido = tk.Label(marco, text="saludo", font=("Arial", 40))
        lienzo = tk.Canvas(marco)
        kit.escalar_letras(marco, 0.75, excluir=(excluido,))
        self.assertEqual(self._tam(titulo), 15)
        self.assertIn("bold", titulo.tk.splitlist(titulo.cget("font")))
        self.assertEqual(self._tam(texto), 9)  # piso: kit.LETRA_MINIMA
        self.assertEqual(self._tam(excluido), 40)
        kit.escalar_letras(marco, 0.75)  # repetir no achica de nuevo
        self.assertEqual(self._tam(titulo), 15)
        kit.escalar_letras(marco, 1.0)
        self.assertEqual(self._tam(titulo), 20)
        self.assertEqual(self._tam(texto), 10)
        self.assertTrue(lienzo.winfo_exists())

    def test_letra_que_cambia_el_codigo_pasa_a_ser_la_de_diseno(self):
        etiqueta = tk.Label(self.root, text="x", font=("Arial", 20))
        kit.escalar_letras(self.root, 0.5)
        self.assertEqual(self._tam(etiqueta), 10)
        etiqueta.configure(font=("Arial", 12))  # p. ej. el modo angosto
        kit.escalar_letras(self.root, 0.5)
        self.assertEqual(self._tam(etiqueta), 9)  # 6 sería menos que el piso
        kit.escalar_letras(self.root, 1.0)
        self.assertEqual(self._tam(etiqueta), 12)

    def test_una_letra_rara_no_frena_al_resto(self):
        # 2026-12-11: un cget("font") que devolvía un Tcl_Obj cortaba el recorrido de toda la sección.
        class Rara(tk.Label):
            def cget(self, clave):
                return object() if clave == "font" else super().cget(clave)

        Rara(self.root, text="rara")
        normal = tk.Label(self.root, text="normal", font=("Arial", 20))
        kit.escalar_letras(self.root, 0.5)
        self.assertEqual(self._tam(normal), 10)

    def test_lo_que_aparece_despues_toma_la_letra_de_su_vista(self):
        self.root.deiconify()
        self.root.geometry("300x200")
        vista = tk.Frame(self.root)
        vista.pack(fill="both", expand=True)
        kit.escalar_al_mapear(self.root)
        kit.escalar_letras(vista, 0.5)
        nueva = tk.Label(vista, text="fila nueva", font=("Arial", 20))
        afuera = tk.Label(self.root, text="fuera de la vista", font=("Arial", 20))
        nueva.pack()
        afuera.pack()
        self.root.update()
        self.assertEqual(self._tam(nueva), 10)
        self.assertEqual(self._tam(afuera), 20)


class TextoDeslizanteTests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Sin Tk: {error}")
        self.root.geometry("200x60")
        self.addCleanup(self.root.destroy)
        self.texto = kit.TextoDeslizante(self.root, text="corto", font=("Arial", 12), fg="#ffffff", bg="#000000")
        self.texto.pack(fill="x")
        self.root.update()

    def test_como_una_etiqueta(self):
        self.texto.configure(text="otro", fg="#ff0000", bg="#111111")
        self.assertEqual(self.texto.cget("text"), "otro")
        self.assertEqual(self.texto.cget("fg"), "#ff0000")
        self.assertEqual(self.texto.cget("bg"), "#111111")
        self.texto.configure({"foreground": "#00ff00"})  # como lo hace el cambio de tema
        self.assertEqual(self.texto.cget("foreground"), "#00ff00")

    def test_solo_se_mueve_si_no_entra(self):
        self.assertFalse(self.texto.desborda())
        self.assertIsNone(self.texto._tarea)
        self.texto.configure(text="un título larguísimo que no entra de ninguna manera en doscientos píxeles")
        self.root.update()
        self.assertTrue(self.texto.desborda())
        self.assertIsNotNone(self.texto._tarea)
        self.assertEqual(len(self.texto.find_all()), 2)  # el texto y la copia que lo sigue
        self.texto._paso()
        self.assertEqual(self.texto._desplazado, kit.TextoDeslizante.PASO_PX)
        x = self.texto.coords(self.texto.find_all()[0])[0]
        self.assertEqual(x, -kit.TextoDeslizante.PASO_PX)

    def test_vuelve_a_empezar_al_terminar_el_ciclo(self):
        self.texto.configure(text="un título larguísimo que no entra de ninguna manera en doscientos píxeles")
        self.root.update()
        self.texto._desplazado = 10_000
        self.texto._paso()
        self.assertEqual(self.texto._desplazado, 0)

    def test_la_letra_se_escala(self):
        kit.escalar_letras(self.root, 0.5)
        self.assertEqual(int(self.texto.cget("font")[1]), 9)


if __name__ == "__main__":
    unittest.main()
