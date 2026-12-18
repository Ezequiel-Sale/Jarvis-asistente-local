import unittest

from correr import mover_geometria


class MoverGeometriaTests(unittest.TestCase):
    def test_posicion_en_pantalla_pasa_al_secundario(self):
        self.assertEqual(mover_geometria("800x600+300+200", (-1920, 0)), "800x600+-1620+200")
        self.assertEqual(mover_geometria("+10+20", (1920, 0)), "+1930+20")

    def test_sin_posicion_o_fuera_de_pantalla_queda_igual(self):
        self.assertEqual(mover_geometria("1000x780", (-1920, 0)), "1000x780")
        self.assertEqual(mover_geometria("1180x800+-4000+-4000", (-1920, 0)), "1180x800+-4000+-4000")

    def test_una_posicion_mas_alla_del_secundario_queda_adentro(self):
        # 2026-12-17: con el principal de 2560 y el secundario de 1920 a la izquierda, «+2000» volvía al principal.
        self.assertEqual(mover_geometria("300x200+2400+1200", (-1920, 0, 1920, 1040)), "300x200+-200+840")
        self.assertEqual(mover_geometria("300x200+300+200", (-1920, 0, 1920, 1040)), "300x200+-1620+200")


if __name__ == "__main__":
    unittest.main()
