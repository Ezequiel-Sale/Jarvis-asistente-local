import subprocess
import tempfile
import unittest
from pathlib import Path

import jarvis_actualizar
from jarvis_actualizar import actualizar, detectar


class DetectarTests(unittest.TestCase):
    def test_frases(self):
        for frase in ("compila e instala la nueva actualizacion de jarvis", "Compilá e instalá Jarvis",
                      "compila e instala lo nuevo que se agrego", "Jarvis, instalá los cambios",
                      "actualizá Jarvis", "actualizate", "instala la nueva versión de Jarvis por favor"):
            self.assertEqual(detectar(frase), ("update_jarvis", {}), frase)

    def test_no_confunde(self):
        for frase in ("instalá Spotify", "actualizá Chrome", "compilá el proyecto de la facu", "qué es jarvis",
                      "actualizá los drivers de la placa de video"):
            self.assertIsNone(detectar(frase), frase)


class ActualizarTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.proyecto = Path(self._tmp.name) / "JARVIS"
        scripts = self.proyecto / ".venv313" / "Scripts"
        scripts.mkdir(parents=True)
        (scripts / "python.exe").write_bytes(b"")
        (scripts / "pyinstaller.exe").write_bytes(b"")
        self.destino = Path(self._tmp.name) / "Desktop" / "Jarvis"
        self.llamadas, self.lanzado = [], []

    def tearDown(self):
        self._tmp.cleanup()

    def _correr(self, tests_ok=True, compila=True):
        def correr(comando, **kw):
            self.llamadas.append(comando)
            if "tests/correr_todo.py" in comando:
                salida = "12 tests en 9 s: " + ("todo bien." if tests_ok else "FALLARON 1 archivos: test_x.py")
                return subprocess.CompletedProcess(comando, 0 if tests_ok else 1, salida, "")
            if compila:
                dist = self.proyecto / "dist" / "Jarvis"
                dist.mkdir(parents=True, exist_ok=True)
                (dist / "Jarvis.exe").write_bytes(b"x")
            return subprocess.CompletedProcess(comando, 0 if compila else 1, "", "")
        return correr

    def _actualizar(self, **kw):
        return actualizar(proyecto=self.proyecto, destino=self.destino, lanzar=lambda o, d: self.lanzado.append((o, d)),
                          **kw)

    def test_todo_bien_lanza_el_instalador(self):
        texto = self._actualizar(correr=self._correr())
        self.assertIn("12 tests OK", texto)
        self.assertEqual(len(self.llamadas), 2)
        self.assertEqual(self.lanzado, [(self.proyecto / "dist" / "Jarvis", self.destino)])

    def test_fallan_los_tests_no_compila(self):
        texto = self._actualizar(correr=self._correr(tests_ok=False))
        self.assertIn("fallan los tests", texto)
        self.assertIn("test_x.py", texto)
        self.assertEqual(len(self.llamadas), 1)
        self.assertEqual(self.lanzado, [])

    def test_falla_la_compilacion_no_instala(self):
        texto = self._actualizar(correr=self._correr(compila=False))
        self.assertIn("compilación falló", texto)
        self.assertEqual(self.lanzado, [])

    def test_con_un_juego_abierto_no_hace_nada(self):
        texto = self._actualizar(correr=self._correr(), juego_abierto=lambda: True)
        self.assertIn("juego abierto", texto)
        self.assertEqual(self.llamadas, [])

    def test_desde_el_codigo_no_instala(self):
        texto = actualizar(proyecto=self.proyecto, destino=None, correr=self._correr(), lanzar=lambda o, d: None)
        self.assertIn("desde el código", texto)
        self.assertEqual(self.llamadas, [])

    def test_sin_proyecto(self):
        texto = actualizar(proyecto=Path(self._tmp.name) / "otro", destino=self.destino, correr=self._correr())
        self.assertIn("No encontré el proyecto", texto)

    def test_el_script_espera_el_cierre_y_reabre(self):
        self.assertIn("cerrar.solicitud", jarvis_actualizar.SCRIPT)
        self.assertIn("schtasks /Run /TN Jarvis", jarvis_actualizar.SCRIPT)


class PendienteTests(unittest.TestCase):
    """Con un juego abierto no se compila: queda pendiente y arranca al cerrarlo."""

    def test_con_juego_queda_pendiente_y_arranca_al_cerrar(self):
        from unittest import mock

        import jarvis_app_claude
        import jarvis_app_juego

        class Falso(jarvis_app_claude.ClaudeMixin, jarvis_app_juego.JuegoMixin):
            def __init__(self):
                self.acciones = []

            def _claude(self):
                return mock.Mock(ocupado=lambda: False)

            def _start_direct_tool_action(self, nombre, args, texto):
                self.acciones.append(nombre)

            def _restore_gpu_after_game(self):
                pass

            def _pause_gestures_for_game(self, pausar):
                pass

            def _frigate_por_juego(self, jugando, congelar=True):
                pass

        app = Falso()
        with (mock.patch("jarvis_games_watch.juegos_abiertos", return_value={"GTA"}),
              mock.patch("jarvis_games_watch.carpetas_de_juegos", return_value=[]),
              mock.patch.object(jarvis_actualizar, "actualizar") as actualizar_):
            self.assertIn("apenas lo cierres", app._tool_update_jarvis())
            actualizar_.assert_not_called()
        app._on_game_stopped()
        self.assertEqual(app.acciones, ["update_jarvis"])
        app._on_game_stopped()  # una sola vez
        self.assertEqual(app.acciones, ["update_jarvis"])


if __name__ == "__main__":
    unittest.main()
