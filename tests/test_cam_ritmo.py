"""El video de las cámaras a ritmo parejo (jarvis_cam_ritmo), sin cámaras ni red."""

import tempfile
import threading
import time
import unittest
from pathlib import Path

import numpy as np

import jarvis_cam_ritmo as R


class RitmoTests(unittest.TestCase):
    def test_lo_que_llega_a_los_golpes_sale_parejo(self):
        ritmo = R.Ritmo(retraso=0.6)

        def llegar():  # 12 por segundo de promedio: 0,4 s sin nada y después todo junto
            for golpe in range(8):
                for n in range(5):
                    ritmo.poner(golpe * 5 + n)
                time.sleep(5 / R.CUADROS_POR_SEGUNDO)
            ritmo.terminar()

        threading.Thread(target=llegar, daemon=True).start()
        salieron, horas = [], []
        while (n := ritmo.sacar()) is not None:
            salieron.append(n)
            horas.append(time.monotonic())
        self.assertEqual(salieron, list(range(40)))  # todos y en orden
        pausas = [b - a for a, b in zip(horas, horas[1:])]
        self.assertLess(max(pausas), 0.3)
        self.assertGreater(sorted(pausas)[2], 0.03)  # y no de golpe

    def test_espera_a_tener_guardado_el_retraso(self):
        ritmo = R.Ritmo(retraso=0.2)
        ritmo.poner("a")
        self.assertFalse(ritmo.listo())
        inicio = time.monotonic()
        self.assertEqual(ritmo.sacar(), "a")
        self.assertGreaterEqual(time.monotonic() - inicio, 0.15)
        self.assertTrue(ritmo.listo())

    def test_si_se_acumula_salta_a_un_cuadro_completo(self):
        ritmo = R.Ritmo(retraso=1, maximo=3)  # a 12 por segundo: guarda 12, y hasta 36
        for n in range(37):
            ritmo.poner(n, corte=n % 10 == 0)
        self.assertEqual(ritmo._cola[0], (30, True))
        self.assertEqual(ritmo._cola[-1][0], 36)

    def test_terminar(self):
        ritmo = R.Ritmo()
        ritmo.poner("a")
        ritmo.terminar()
        self.assertEqual((ritmo.sacar(), ritmo.sacar()), ("a", None))
        ritmo = R.Ritmo()
        ritmo.poner("a")
        threading.Timer(0.05, ritmo.terminar, kwargs={"descartar": True}).start()
        self.assertIsNone(ritmo.sacar())  # al cerrar la vista no se queda esperando

    def test_separar_jpeg_partido_en_trozos(self):
        pendiente = bytearray(b"--frame\r\n\xff\xd8AAA\xff\xd9\r\n--frame\r\n\xff\xd8BB")
        self.assertEqual(R.separar_jpeg(pendiente), [b"\xff\xd8AAA\xff\xd9"])
        self.assertEqual(R.separar_jpeg(pendiente), [])
        pendiente += b"B\xff\xd9"
        self.assertEqual(R.separar_jpeg(pendiente), [b"\xff\xd8BBB\xff\xd9"])


class CapturaParejaTests(unittest.TestCase):
    def test_lee_un_video_y_termina(self):
        import av

        with tempfile.TemporaryDirectory() as carpeta:
            ruta = str(Path(carpeta) / "v.avi")
            with av.open(ruta, "w") as salida:
                video = salida.add_stream("mpeg4", rate=12)
                video.width, video.height, video.pix_fmt = 64, 48, "yuv420p"
                for n in range(6):
                    cuadro = av.VideoFrame.from_ndarray(np.full((48, 64, 3), 40 * n, np.uint8), format="bgr24")
                    salida.mux(video.encode(cuadro))
                salida.mux(video.encode())
            captura = R.CapturaPareja(ruta)
            self.assertTrue(captura.isOpened())
            cuadros = []
            while (leido := captura.read())[0]:
                cuadros.append(leido[1])
            captura.release()
            self.assertGreaterEqual(len(cuadros), 5)
            self.assertEqual(cuadros[0].shape, (48, 64, 3))

    def test_direccion_que_no_abre(self):
        captura = R.CapturaPareja("no-existe.avi")
        self.assertFalse(captura.isOpened())
        captura.release()


if __name__ == "__main__":
    unittest.main()
