"""El cierre no se puede trabar por un servicio que no vuelve (2026-12-19: casi tres horas a medio cerrar)."""

import tempfile
import threading
import time
import unittest
from pathlib import Path

import jarvis_cierre as c


class CierreTests(unittest.TestCase):
    def test_a_stuck_service_does_not_block_the_rest(self) -> None:
        soltar, hechos = threading.Event(), []
        self.addCleanup(soltar.set)

        def roto():
            raise RuntimeError("falló")

        inicio = time.monotonic()
        with self.assertLogs(level="WARNING"):
            trabados = c.detener_en_paralelo(
                [("trabado", soltar.wait), ("roto", roto), ("bien", lambda: hechos.append(1))], tope=0.3)
        self.assertLess(time.monotonic() - inicio, 2)
        self.assertEqual((trabados, hechos), (["trabado"], [1]))

    def test_watchdog_ends_the_process_and_says_where(self) -> None:
        with tempfile.TemporaryDirectory() as carpeta:
            terminado, destino = threading.Event(), Path(carpeta) / "logs" / "cierre.txt"
            with self.assertLogs(level="ERROR"):
                c.vigilar(destino, terminado.set, 0.05)
                self.assertTrue(terminado.wait(3))
            self.assertIn("Cierre trabado", destino.read_text(encoding="utf-8"))

    def test_watchdog_does_nothing_if_it_closed(self) -> None:
        terminado = threading.Event()
        c.vigilar(Path("no-se-escribe"), terminado.set, 0.1).set()
        self.assertFalse(terminado.wait(0.4))


if __name__ == "__main__":
    unittest.main()
