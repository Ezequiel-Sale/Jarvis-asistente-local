import unittest

from correr import mover_geometria


class MoverGeometriaTests(unittest.TestCase):
    def test_posicion_en_pantalla_pasa_al_secundario(self):
        self.assertEqual(mover_geometria("800x600+300+200", (-1920, 0)), "800x600+-1620+200")
        self.assertEqual(mover_geometria("+10+20", (1920, 0)), "+1930+20")

    def test_sin_posicion_o_fuera_de_pantalla_queda_igual(self):
        self.assertEqual(mover_geometria("1000x780", (-1920, 0)), "1000x780")
        self.assertEqual(mover_geometria("1180x800+-4000+-4000", (-1920, 0)), "1180x800+-4000+-4000")


if __name__ == "__main__":
    unittest.main()
