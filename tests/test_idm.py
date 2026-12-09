"""Botones flotantes de IDM (sin tocar ventanas reales)."""

import unittest
from unittest.mock import Mock

import jarvis_idm as I


class FrasesTests(unittest.TestCase):
    def test_ordenes(self) -> None:
        for frase in ("Cerrá los botones de IDM", "quitá los íconos del Internet Download Manager",
                      "cierra esos iconos del internet download manager", "Cierra los iconos de I D M.",
                      "Cerrar los botones del IDM", "Cerrar los botones del IDM del monitor 3",
                      "quitá los botones de idm de la pantalla",
                      "monitor 3 cerrar los botones",  # 2026-12-07, fue a la IA
                      "en el monitor 2 cerrá los botones de IDM", "cerrá los botones del monitor 3"):
            with self.subTest(frase=frase):
                self.assertEqual(I.detectar(frase), ("close_idm_buttons", {}))
        for frase in ("cierra idm", "cerrá los botones", "abrí internet download manager",
                      "monitor 3 cerrá los iconos", "monitor 3 cierra brave"):
            with self.subTest(frase=frase):
                self.assertIsNone(I.detectar(frase))  # «cierra IDM» cierra el programa, no los botones


class BotonesTests(unittest.TestCase):
    def test_que_ventanas_son_botones(self) -> None:
        # Medido 2026-12-07: ventanas hijas de la de Brave, con esta clase.
        self.assertTrue(I.es_boton("IDM Download Button class", True))
        self.assertFalse(I.es_boton("IDM Download Button class", False))  # oculto: ya cerrado
        self.assertFalse(I.es_boton("Chrome_WidgetWin_1", True))

    def test_la_x_esta_a_la_derecha(self) -> None:
        self.assertEqual(I.punto_de_la_x(42, 18), (32, 9))

    def test_clic_en_la_x_y_oculta_los_que_quedan(self) -> None:
        a, b = I.Boton(11, 100, 100, 42, 18), I.Boton(22, 300, 80, 42, 18)
        listas = [[a, b], [b]]  # después del clic, «b» siguió a la vista
        user32 = Mock()
        user32.GetClientRect.return_value = 1
        texto = I.cerrar_botones(listar=lambda: listas.pop(0), user32=user32, dormir=lambda _s: None)
        self.assertEqual(texto, "Listo, cerré 2 botones de IDM.")
        mensajes = [(c.args[0], c.args[1]) for c in user32.PostMessageW.call_args_list]
        self.assertEqual(mensajes, [(11, I.WM_LBUTTONDOWN), (11, I.WM_LBUTTONUP),
                                    (22, I.WM_LBUTTONDOWN), (22, I.WM_LBUTTONUP)])
        user32.ShowWindow.assert_called_once_with(22, I.SW_HIDE)

    def test_sin_botones(self) -> None:
        user32 = Mock()
        self.assertEqual(I.cerrar_botones(listar=list, user32=user32), "No hay botones de IDM en la pantalla.")
        user32.PostMessageW.assert_not_called()

    def test_verificador(self) -> None:
        from jarvis_verifiers import verificar_botones_idm

        self.assertTrue(verificar_botones_idm({}, "", listar=list).ok)
        self.assertFalse(verificar_botones_idm({}, "", listar=lambda: [I.Boton(1, 0, 0, 42, 18)]).ok)


if __name__ == "__main__":
    unittest.main()
