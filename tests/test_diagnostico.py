import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import jarvis_app
import jarvis_diagnostico


class DiagnosticoTests(unittest.TestCase):
    def test_dice_que_hilo_gasta_y_en_que_funcion(self):
        fin = threading.Event()
        self.addCleanup(fin.set)

        def cuenta_sin_parar():
            while not fin.is_set():
                sum(range(2000))

        threading.Thread(target=cuenta_sin_parar, name="JarvisGloton", daemon=True).start()
        threading.Thread(target=fin.wait, name="JarvisQuieto", daemon=True).start()
        informe = jarvis_diagnostico.medir(1.0)
        primero = informe.splitlines()[2]
        self.assertIn("JarvisGloton", primero)
        self.assertGreater(float(primero.split("%")[0]), 30)
        self.assertIn("cuenta_sin_parar", informe)

    def test_se_pide_con_un_archivo(self):
        with tempfile.TemporaryDirectory() as carpeta, patch.object(jarvis_app.core, "APP_DIR", Path(carpeta)), \
                patch.object(jarvis_diagnostico, "SEGUNDOS", 0.1), \
                patch.object(jarvis_diagnostico, "medir", return_value="informe"):
            host = SimpleNamespace(SOLICITUD_DIAGNOSTICO=jarvis_app.JarvisApp.SOLICITUD_DIAGNOSTICO)
            solicitud = Path(carpeta) / host.SOLICITUD_DIAGNOSTICO
            destino = Path(carpeta) / "logs" / "diagnostico.txt"
            jarvis_app.JarvisApp._check_diagnostic_request(host)
            self.assertFalse(destino.exists())
            solicitud.touch()
            jarvis_app.JarvisApp._check_diagnostic_request(host)
            limite = time.monotonic() + 5
            while not (destino.exists() and destino.read_text(encoding="utf-8")) and time.monotonic() < limite:
                time.sleep(0.02)
            self.assertIn("informe", destino.read_text(encoding="utf-8"))
            self.assertFalse(solicitud.exists())


if __name__ == "__main__":
    unittest.main()
