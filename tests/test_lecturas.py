"""``jarvis_lecturas``: varios aparatos a la vez, sin que uno que no contesta frene a los demás ni una lectura vieja pise lo
que se acaba de tocar."""

import threading
import time
import unittest
from types import SimpleNamespace

from jarvis_lecturas import SIN_LEER, Lecturas, completar, en_paralelo, fusionar


class LecturasTests(unittest.TestCase):
    def setUp(self):
        self.lecturas = Lecturas("Prueba")
        self.soltar = threading.Event()
        self.addCleanup(self.soltar.set)
        self.veces = []

    def _leer(self, clave):
        self.veces.append(clave)
        if clave == "lento":
            self.soltar.wait(5)
        return clave.upper()

    def test_avisa_de_cada_uno_y_no_espera_al_lento(self):
        avisos = []
        empezo = time.monotonic()
        leidas = self.lecturas.leer(["lento", "a", "b"], self._leer, al_leer=lambda c, _v, dato: avisos.append((c, dato)), espera=0.3)
        self.assertLess(time.monotonic() - empezo, 2)
        self.assertEqual(sorted(avisos), [("a", "A"), ("b", "B")])
        self.assertEqual(set(leidas), {"a", "b"})
        empezo = time.monotonic()
        self.assertEqual(set(self.lecturas.leer(["lento", "a"], self._leer, espera=5, sin_esperar=["lento"])), {"a"})
        self.assertLess(time.monotonic() - empezo, 2)

    def test_la_lectura_que_todavia_sirve_se_reusa(self):
        for _ in range(3):
            self.lecturas.leer(["lento"], self._leer, espera=0.05)
        self.assertEqual(self.veces, ["lento"])
        self.lecturas.invalidar(["lento"])  # cambió: la que está andando ya no sirve
        self.lecturas.leer(["lento"], self._leer, espera=0.05)
        self.assertEqual(self.veces, ["lento", "lento"])

    def test_lo_leido_antes_o_durante_una_orden_no_vale(self):
        [(antes, _)] = self.lecturas.leer(["a"], self._leer).values()
        self.assertTrue(self.lecturas.vigente("a", antes))
        self.lecturas.ordenar(["a"])
        [(durante, _)] = self.lecturas.leer(["a"], self._leer).values()
        self.assertFalse(self.lecturas.vigente("a", antes) or self.lecturas.vigente("a", durante))
        self.lecturas.ordenar(["a"])  # dos clics seguidos: hasta que terminen los dos
        self.lecturas.terminar(["a"])
        [(medio, _)] = self.lecturas.leer(["a"], self._leer).values()
        self.assertFalse(self.lecturas.vigente("a", medio))
        self.lecturas.terminar(["a"])
        [(despues, _)] = self.lecturas.leer(["a"], self._leer).values()
        self.assertFalse(self.lecturas.vigente("a", medio))
        self.assertTrue(self.lecturas.vigente("a", despues))
        self.assertFalse(self.lecturas.vigente("a", SIN_LEER))

    def test_fusionar_y_completar(self):
        previos = [{"id": "a", "estado": 1, "error": None}, {"id": "b", "estado": 2, "error": None}]
        items = [{"id": "a", "estado": 9, "error": None, "version": 0}, {"id": "b", "estado": None, "error": None, "version": SIN_LEER},
                 {"id": "c", "estado": None, "error": None, "version": SIN_LEER}]
        completos = [dict(i) for i in items]
        fusionar(items, previos, self.lecturas)
        self.assertEqual([(i["estado"], i["error"]) for i in items], [(9, None), (2, None), (None, None)])
        completar(completos, previos)
        self.assertEqual([(i["estado"], i["error"]) for i in completos], [(9, None), (2, None), (None, "Todavía no contesta.")])

    def test_en_paralelo(self):
        def trabajo(aparato):
            if aparato.id == "mudo":
                raise RuntimeError("no responde")
            if aparato.id == "raro":
                raise ValueError("no existe")
            return aparato.id * 2

        aparato = lambda i: SimpleNamespace(id=i)
        hechos, fallas = en_paralelo([aparato("a"), aparato("mudo"), aparato("b")], trabajo)
        self.assertEqual((hechos, {i: str(e) for i, e in fallas.items()}), ({"a": "aa", "b": "bb"}, {"mudo": "no responde"}))
        with self.assertRaises(ValueError):
            en_paralelo([aparato("a"), aparato("raro")], trabajo)
        self.assertEqual(en_paralelo([], trabajo), ({}, {}))


if __name__ == "__main__":
    unittest.main()
