"""El orbe reacciona a la voz (2026-12-14): nivel del micrófono de la escucha y cómo se dibuja. Sin micrófono
real: bloques de audio armados a mano."""

import queue
import struct
import unittest

import jarvis_orbe
import jarvis_wakeword as ww


def bloque(amplitud: int) -> bytes:
    """Un bloque de 80 ms con una onda cuadrada (su energía es ``amplitud``)."""
    return struct.pack(f"<{ww.BLOQUE}h", *[amplitud if i % 2 else -amplitud for i in range(ww.BLOQUE)])


class NivelTests(unittest.TestCase):
    def test_nivel_de_voz(self):
        self.assertEqual(ww.nivel_voz(0, 0), 0.0)
        self.assertEqual(ww.nivel_voz(60, 20), 0.0)  # el fondo no mueve el orbe
        self.assertGreater(ww.nivel_voz(200, 20), 0.3)  # voz normal con el G533 (umbral 80)
        self.assertEqual(ww.nivel_voz(5000, 20), 1.0)
        self.assertEqual(ww.nivel_voz(200, 100), 0.0)  # con un ventilador el umbral sube

    def test_el_detector_publica_el_nivel_de_cada_bloque(self):
        detector = ww.DetectorPalabraActivacion(queue.Queue(), lambda: True)

        class Stream:
            def __init__(self, bloques):
                self.bloques = list(bloques)

            def read(self, _n, exception_on_overflow=False):
                return self.bloques.pop(0)

        stream = Stream([bloque(15)] * 30 + [bloque(400), bloque(0)])
        for _ in range(30):
            detector._leer(stream)
        self.assertEqual(detector.nivel, 0.0)  # solo fondo
        detector._leer(stream)
        self.assertGreater(detector.nivel, 0.9)  # voz
        detector._leer(stream)
        self.assertEqual(detector.nivel, 0.0)


class DibujoTests(unittest.TestCase):
    def test_sube_de_golpe_y_baja_suave(self):
        voz = jarvis_orbe.orbe_voz(0.0, 0.8)
        self.assertEqual(voz, 0.8)
        siguientes = []
        for _ in range(30):
            voz = jarvis_orbe.orbe_voz(voz, 0.0)
            siguientes.append(voz)
        self.assertTrue(all(a > b for a, b in zip(siguientes, siguientes[1:]) if a))
        self.assertGreater(siguientes[0], 0.6)
        self.assertEqual(siguientes[-1], 0.0)  # en ~1 s vuelve a quieto

    def test_las_marcas_se_encienden_desde_arriba(self):
        encendidas = lambda voz: [i for i in range(72) if jarvis_orbe.marca_encendida(i, voz)]
        self.assertEqual(encendidas(0.0), [])
        self.assertEqual(encendidas(0.01), [])
        arriba = encendidas(0.1)  # 54 es arriba (270°): crece hacia los dos lados por igual
        self.assertIn(54, arriba)
        self.assertEqual(len(arriba), 7)
        self.assertNotIn(18, arriba)  # abajo
        self.assertEqual(len(encendidas(1.0)), 72)


if __name__ == "__main__":
    unittest.main()
