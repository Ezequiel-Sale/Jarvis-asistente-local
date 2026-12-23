"""openwakeword y MediaPipe se cargan sin sklearn, scipy ni matplotlib (2026-12-23)."""

import re
import subprocess
import sys
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PRUEBA = """
import sys
import jarvis_livianas as L
L.preparar(); L.preparar()
assert sum(type(b).__name__ == "_Vacios" for b in sys.meta_path) == 1
from openwakeword.model import Model
import mediapipe as mp
from mediapipe.tasks.python import BaseOptions, vision
assert vision.HandLandmarkerOptions and vision.HandLandmarker and vision.RunningMode.VIDEO and mp.Image
print(sorted({m.split(".")[0] for m in sys.modules} & set(L.SOBRAN)))
"""


class LivianasTests(unittest.TestCase):
    def test_voz_y_gestos_cargan_sin_lo_que_sobra(self):
        r = subprocess.run([sys.executable, "-c", PRUEBA], cwd=RAIZ, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertEqual(r.stdout.strip(), "[]")

    def test_jarvis_no_usa_nada_de_lo_que_se_saca(self):
        import jarvis_livianas

        usa = re.compile(rf"^\s*(?:import|from)\s+(?:{'|'.join(jarvis_livianas.SOBRAN)})\b", re.M)
        for archivo in (*RAIZ.glob("*.py"), *(RAIZ / "plugins").glob("*.py")):
            self.assertIsNone(usa.search(archivo.read_text(encoding="utf-8")), archivo.name)

    def test_google_que_se_empaqueta_es_el_que_se_usa(self):
        usadas = set(re.findall(r'build\("(\w+)", "(\w+)"', (RAIZ / "jarvis_correo.py").read_text(encoding="utf-8")))
        spec = (RAIZ / "Jarvis.spec").read_text(encoding="utf-8")
        self.assertTrue(usadas)
        for api, version in usadas:
            self.assertIn(f"'{api}.{version}.json'", spec)


if __name__ == "__main__":
    unittest.main()
