"""Piper y los signos raros (2026-12-13): «…» seguido de un cierre («…, …»») hacía fallar la voz de la respuesta
entera con «# channels not specified». Sin servidor de voz: uno falso por socket."""

import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import jarvis_core as core


def _evento(tipo: str, datos: dict | None = None, payload: bytes = b"") -> bytes:
    cuerpo = json.dumps(datos or {}).encode()
    cabecera = {"type": tipo, "data_length": len(cuerpo)}
    if payload:
        cabecera["payload_length"] = len(payload)
    return json.dumps(cabecera).encode() + b"\n" + cuerpo + payload


class _Servidor:
    """Contesta con error si el texto tiene «…» o «»», y con audio si no."""

    def __init__(self) -> None:
        self.textos: list[str] = []

    def conectar(self, *_a, **_k):
        servidor = self

        class _Cliente:
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def settimeout(self, _t):
                pass

            def sendall(self, datos: bytes):
                texto = json.loads(datos.split(b"\n", 1)[1])["text"]
                servidor.textos.append(texto)
                if "…" in texto or "»" in texto:
                    self._respuesta = _evento("error", {"text": "# channels not specified"})
                else:
                    self._respuesta = (_evento("audio-start", {"rate": 22050, "width": 2, "channels": 1})
                                       + _evento("audio-chunk", {}, b"\x00\x00" * 10) + _evento("audio-stop"))

            def makefile(self, _modo):
                cliente = self

                class _Lector:  # se pide antes de mandar el texto: la respuesta se lee después
                    def __init__(self):
                        self._datos = None

                    def _flujo(self):
                        if self._datos is None:
                            self._datos = io.BytesIO(cliente._respuesta)
                        return self._datos

                    def readline(self):
                        return self._flujo().readline()

                    def read(self, n):
                        return self._flujo().read(n)

                    def close(self):
                        pass

                return _Lector()

        return _Cliente()


class TextoParaPiperTests(unittest.TestCase):
    def test_puntos_suspensivos_y_texto_simple(self):
        self.assertEqual(core.texto_para_piper("«hola, …»"), "«hola, ...»")
        self.assertEqual(core.texto_para_piper("- «Muéstrame la cámara, …»", simple=True).strip(),
                         "- Muéstrame la cámara, ...")
        self.assertEqual(core.texto_para_piper("50 % ¿sí? ¡ok!", simple=True), "50 % ¿sí? ¡ok!")


class ReintentoTests(unittest.TestCase):
    def setUp(self) -> None:
        self.carpeta = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.carpeta, True)
        self.servidor = _Servidor()

    def _generar(self, texto: str) -> str:
        with patch.object(core, "RESPONSES_DIR", self.carpeta), \
                patch.object(core.socket, "create_connection", self.servidor.conectar), \
                patch.object(core, "registrar_latencia"):
            return core.generar_audio_tts(texto, "r")

    def test_reintenta_con_el_texto_simplificado(self):
        with self.assertLogs(level="WARNING"):
            ruta = self._generar("Probá decir «traé Jarvis al frente, …»")
        self.assertTrue(Path(ruta).is_file())
        self.assertEqual(len(self.servidor.textos), 2)
        self.assertNotIn("»", self.servidor.textos[1])

    def test_sin_nada_que_decir_no_reintenta(self):
        self.servidor.textos.clear()
        with self.assertLogs(level="ERROR"), self.assertRaises(RuntimeError):
            self._generar("»")
        self.assertEqual(len(self.servidor.textos), 1)


if __name__ == "__main__":
    unittest.main()
