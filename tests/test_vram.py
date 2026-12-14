"""La IA fuera de la placa de video (2026-12-13): el vigilante la recarga cuando Jarvis está libre. Sin GPU ni
Ollama reales: lectura y recarga falsas."""

import unittest
from unittest.mock import patch

import jarvis_vram as v

GB = v.GB


class _Reloj:
    def __init__(self) -> None:
        self.ahora = 1000.0

    def __call__(self) -> float:
        return self.ahora


class VigilanteTests(unittest.TestCase):
    def _vigilante(self, medidas, libre=True):
        self.recargas = []
        self.reloj = _Reloj()
        medidas = list(medidas)
        return v.VigilanteVRAM(lambda: libre, modelo="m",
                               leer=lambda _m: medidas.pop(0) if medidas else (8 * GB, 1 * GB),
                               recargar=lambda m: self.recargas.append(m) or True, reloj=self.reloj)

    def test_recarga_si_quedo_mucho_afuera(self):
        vigilante = self._vigilante([(5.4 * GB, 4.7 * GB), (8.2 * GB, 1.8 * GB)])
        with self.assertLogs(level="INFO") as registro:
            self.assertEqual(vigilante.revisar(), "recargada")
        self.assertEqual(self.recargas, ["m"])
        self.assertTrue(any("4.7 GB fuera" in linea for linea in registro.output))

    def test_lo_normal_no_se_toca(self):
        vigilante = self._vigilante([(8.2 * GB, 1.8 * GB)])  # recién cargado ya deja ~1,8 GB afuera
        self.assertIsNone(vigilante.revisar())
        self.assertEqual(self.recargas, [])

    def test_ocupado_o_sin_modelo_no_hace_nada(self):
        self.assertIsNone(self._vigilante([(5 * GB, 5 * GB)], libre=False).revisar())
        self.assertIsNone(self._vigilante([None]).revisar())
        self.assertEqual(self.recargas, [])

    def test_no_recarga_en_bucle(self):
        vigilante = self._vigilante([(5 * GB, 5 * GB), (5 * GB, 5 * GB), (5 * GB, 5 * GB), (5 * GB, 5 * GB)])
        with self.assertLogs(level="INFO"):
            vigilante.revisar()
        self.assertIsNone(vigilante.revisar())  # sigue afuera, pero recién se recargó
        self.reloj.ahora += v.PAUSA_TRAS_RECARGA + 1
        with self.assertLogs(level="INFO"):
            self.assertEqual(vigilante.revisar(), "recargada")
        self.assertEqual(len(self.recargas), 2)


class IdentificarProcesoTests(unittest.TestCase):
    def test_elige_el_llama_server_del_modelo(self):
        class _Proceso:
            def __init__(self, pid, nombre, linea):
                self.pid, self.info = pid, {"name": nombre, "cmdline": linea.split()}

        procesos = [_Proceso(1, "llama-server.exe", r"x --model C:\blobs\sha256-otro -c 2048"),
                    _Proceso(2, "llama-server.exe", r"x --model C:\blobs\sha256-AAA -c 16384"),
                    _Proceso(3, "brave.exe", r"--model C:\blobs\sha256-AAA")]
        with patch.object(v, "_archivos_del_modelo", return_value=[r"c:\blobs\sha256-aaa"]), \
                patch("psutil.process_iter", return_value=procesos):
            self.assertEqual(v.pid_del_modelo("m"), 2)
        with patch.object(v, "_archivos_del_modelo", return_value=[]):
            self.assertIsNone(v.pid_del_modelo("m"))


if __name__ == "__main__":
    unittest.main()
