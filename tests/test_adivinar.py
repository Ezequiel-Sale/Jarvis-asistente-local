"""Completar lo que se escribe (2026-12-31): qué adivina y el texto gris. Los clics y teclas en la ventana real, en test_clics_ventana."""

import tkinter as tk
import unittest
from tkinter import font as tkfont
from unittest.mock import Mock, patch

import jarvis_adivinar as a
from jarvis_ui_fantasma import Fantasma

HISTORIAL = [("Acomodá las ventanas.", 1.0), ("acomoda las ventanas", 3.0), ("Hey Jarvis, subí el volumen al 40", 2.0), ("subí el volumen al 40", 5.0),
             ("Bajá el volumen", 1.0), ("bajá el volumen", 9.0), ("¿Qué hora es?", 1.0), ("que hora es", 8.0), ("prendé la luz del cuarto", 80.0), ("prendé la luz del cuarto", 81.0),
             ("prendé la tele", 1.0), ("prendé la tele", 2.0), ("acomodaestu fronk", 0.1), ("mandale a Ana que llego tarde", 0.1), ("mandale a Ana que llego tarde", 0.2),
             ("mi clave es perro", 0.1), ("mi clave es perro", 0.1), ("anotá 4512345678", 0.1), ("anotá 4512345678", 0.1)]


class AdivinoTests(unittest.TestCase):
    def setUp(self):
        self.a = a.Adivino()
        self.a.cargar(HISTORIAL, ["modo cine"], ["Activá la luz nocturna", "Prendé el bluetooth"])

    def test_la_frase_entera(self):
        for escrito, falta in (("acomo", "dá las ventanas"), ("ACOMO", "dá las ventanas"), ("Acomodá l", "as ventanas"), ("subi el v", "olumen al 40"), ("¿que", " hora es"),
                               ("jarvis, acomo", "dá las ventanas"), ("Hey Jarvis acomo", "dá las ventanas"), ("mod", "o cine"), ("activa la", " luz nocturna"),
                               ("prend", "é la tele"), ("prendé la l", "uz del cuarto"), ("acomodá las ventanas", ""), ("a", ""), ("", ""), ("xyz", "")):
            self.assertEqual(self.a.completar(escrito), falta, escrito)

    def test_la_ultima_orden_y_la_palabra(self):
        self.assertEqual(self.a.completar("prendé la tele y acomo"), "dá las ventanas")
        self.assertEqual(self.a.completar("prendé la tele, después baj"), "á el volumen")
        self.assertEqual(self.a.completar("poneme más alto el volu"), "men")
        self.assertEqual(self.a.completar("hola que tal, ven"), "tanas")
        self.assertEqual(self.a.completar("acomo\nalgo"), "")

    def test_lo_que_no_aparece_solo(self):
        for escrito in ("manda", "mandale a A", "mi cla", "anot", "acomodae"):  # privado, o una transcripción errada
            self.assertEqual(self.a.completar(escrito), "", escrito)
        for texto in ("recordá que cierro a las 8", "mi contraseña", "escribile a juan@x.com", "https://x.com/a", "sí", "x" * 200, "123 4"):
            self.assertFalse(a.sirve(texto), texto)

    def test_aprende_lo_recien_escrito(self):
        self.assertEqual(self.a.completar("grabá la p"), "")
        self.a.aprender("Grabá la pantalla")
        self.a.aprender("mi clave es gato")
        self.assertEqual(self.a.completar("graba la p"), "antalla")
        self.assertEqual(self.a.completar("mi clave"), "")
        self.a.cargar([])  # se borró el historial: no queda nada
        self.assertEqual((self.a.completar("graba la p"), self.a.completar("acomo")), ("", ""))

    def test_el_largo_no_cambia_al_quitar_tildes(self):
        for texto in ("ñandú ÁÉÍ üß ŉ", "İstanbul ﬁn", "abre ⏯ el"):
            self.assertEqual(len(a.plano(texto)), len(texto))

    def test_las_fuentes(self):
        self.assertGreater(len(a.de_la_guia()), 100)
        self.assertFalse([f for f in a.de_la_guia() if "…" in f or "F9" in f or "(" in f])
        def sin_base():
            raise OSError("sin base")
        with patch.object(a, "del_historial", sin_base), patch.object(a, "de_las_rutinas", return_value=["modo cine"]), self.assertLogs(level="ERROR"):
            a.cargar_todo(self.a)
        self.assertEqual(self.a.completar("modo c"), "ine")


class FantasmaTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Sin Tk: {error}")
        self.addCleanup(self.root.destroy)
        self.root.geometry("420x120+0+0")
        self.falta = Mock(side_effect=lambda t: "dá las ventanas"[len(t) - 5:] if "acomodá las ventanas".startswith(t) and len(t) >= 5 else "")

    def poner(self, clase, **opciones):
        campo = clase(self.root, font=("Segoe UI", 11), **opciones)
        campo.pack(fill="both", expand=True)
        f = Fantasma(campo, self.falta, lambda: "#888888")
        foco = patch.object(campo, "focus_get", return_value=campo)  # el escritorio de los tests puede no dar el teclado
        foco.start()
        self.addCleanup(foco.stop)
        self.root.update()
        return campo, f

    def escribir(self, campo, texto):
        campo.insert("insert", texto)
        self.root.update()

    def test_se_ve_y_tab_lo_escribe(self):
        for clase, opciones, leer in ((tk.Text, {"height": 3, "padx": 14, "pady": 12}, lambda c: c.get("1.0", "end-1c")), (tk.Entry, {}, lambda c: c.get())):
            with self.subTest(clase=clase.__name__):
                campo, f = self.poner(clase, **opciones)
                self.escribir(campo, "aco")
                self.assertFalse(f.cartel.winfo_ismapped())
                self.escribir(campo, "mo")
                self.assertTrue(f.cartel.winfo_ismapped())
                self.assertEqual((f.cartel.cget("text"), leer(campo)), ("dá las ventanas", "acomo"))  # no es parte del campo
                escrito = tkfont.Font(root=campo, font=campo.cget("font")).measure("acomo")  # empieza donde termina lo escrito
                self.assertTrue(escrito <= f.cartel.winfo_x() - int(opciones.get("padx", 0)) <= escrito + 6, f.cartel.winfo_x())
                if clase is tk.Text:
                    self.assertEqual(f.cartel.winfo_y(), campo.bbox("end-1c")[1])  # en el mismo renglón
                self.assertEqual(f._tab(), "break")
                self.root.update()
                self.assertEqual((leer(campo), f.falta, f.cartel.winfo_ismapped()), ("acomodá las ventanas", "", 0))
                self.assertEqual(f._tab(), "break")  # sin sugerencia no agrega nada
                self.assertEqual(leer(campo), "acomodá las ventanas")
                campo.destroy()

    def test_cuando_no_se_ve(self):
        campo, f = self.poner(tk.Text, height=3)
        self.escribir(campo, "acomo")
        campo.mark_set("insert", "1.2")  # corrigiendo en el medio
        f.actualizar()
        self.assertEqual(f.falta, "")
        self.assertIsNone(f._derecha())
        campo.mark_set("insert", "end-1c")
        f.actualizar()
        self.assertEqual(f._descartar(), "break")  # Esc
        f.actualizar()
        self.assertEqual((f.falta, f._descartar()), ("", None))
        self.escribir(campo, "d")
        self.assertEqual(f.falta, "á las ventanas")
        self.assertEqual(f._derecha(), "break")
        campo.delete("1.0", "end")  # se mandó con el botón
        self.root.update()
        self.assertEqual((f.falta, f.cartel.winfo_ismapped()), ("", 0))
        self.escribir(campo, "acomo")
        campo.configure(state="disabled")
        f.actualizar()
        self.assertEqual(f.falta, "")

    def test_en_un_lugar_angosto(self):
        campo, f = self.poner(tk.Entry)
        for ancho, corta in ((420, False), (130, True), (62, None)):
            campo.pack_forget()
            campo.place(x=0, y=0, width=ancho)
            self.root.update()
            campo.delete(0, "end")
            self.escribir(campo, "acomo")
            texto = str(f.cartel.cget("text")) if f.falta else None
            self.assertEqual(None if texto is None else texto.endswith("…"), corta, (ancho, texto))
            if texto:
                self.assertLessEqual(f.cartel.winfo_x() + f.cartel.winfo_reqwidth(), campo.winfo_width() + 1)

    def test_un_error_no_molesta_al_escribir(self):
        self.falta.side_effect = RuntimeError("roto")
        campo, f = self.poner(tk.Entry)
        with self.assertLogs(level="ERROR"):
            self.escribir(campo, "acomo")
        self.assertEqual((campo.get(), f.falta), ("acomo", ""))


if __name__ == "__main__":
    unittest.main()
