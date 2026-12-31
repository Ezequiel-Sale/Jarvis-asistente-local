"""Docker y Claude se cierran al abrir un juego y vuelven a la bandeja (2026-12-26). Nada real se cierra ni se abre."""

import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import jarvis_docker_claude_juego as d
import jarvis_modo_juego as mj
from jarvis_app_juego import JuegoMixin


def _r(codigo=0, salida="", error=""):
    return SimpleNamespace(returncode=codigo, stdout=salida, stderr=error)


class CerrarTests(unittest.TestCase):
    def setUp(self) -> None:
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.carpeta = Path(carpeta.name)

    def test_the_list(self) -> None:
        self.assertEqual(mj.al_jugar(None), ["docker", "claude"])  # sin nada guardado
        self.assertEqual(mj.al_jugar(""), [])  # la vació a propósito
        self.assertEqual(mj.al_jugar("Docker Desktop, Discord, explorer"), ["docker", "discord"])

    def test_docker_notes_the_containers_before_stopping(self) -> None:
        ordenes = []

        def orden(*args, timeout):
            ordenes.append(args[0])
            return _r(salida="jarvis-stt\njarvis-frigate\n") if args[0] == "ps" else _r()

        self.assertEqual(d.cerrar_docker(abierto=lambda: True, orden=orden), ["jarvis-stt", "jarvis-frigate"])
        self.assertEqual(ordenes, ["ps", "desktop"])
        self.assertTrue(d.jarvis_docker.fue_intencional("jarvis-frigate"))
        self.assertIsNone(d.cerrar_docker(abierto=lambda: False, orden=orden))

    def test_docker_is_left_alone_when_the_list_cannot_be_read(self) -> None:
        orden = Mock(return_value=_r(1, error="daemon"))
        with self.assertRaises(RuntimeError):
            d.cerrar_docker(abierto=lambda: True, orden=orden)
        orden.assert_called_once()  # no llegó a cerrarlo

    def test_a_failure_with_one_does_not_stop_the_other(self) -> None:
        with self.assertLogs(level="ERROR"):
            hechos = d.cerrar(["docker", "claude"], self.carpeta, docker=lambda: ["a"], claude=Mock(side_effect=OSError))
        self.assertEqual(hechos, ["docker"])
        self.assertEqual(d.leer(self.carpeta), {"docker": ["a"]})
        d.guardar(self.carpeta, {})
        self.assertEqual(d.leer(self.carpeta), {})
        (self.carpeta / d.ARCHIVO).write_text("roto", encoding="utf-8")
        self.assertEqual(d.leer(self.carpeta), {})

    def test_only_the_desktop_claude(self) -> None:
        app = SimpleNamespace(info={"name": "claude.exe", "exe": r"C:\Program Files\WindowsApps\Claude_1_x64\app\Claude.exe"})
        terminal = SimpleNamespace(info={"name": "claude.exe", "exe": r"C:\Users\x\.local\bin\claude.exe"})
        with patch("psutil.process_iter", return_value=[app, terminal]):
            self.assertEqual(d.procesos_de_claude(), [app])

    def test_claude_comes_back_to_the_tray(self) -> None:
        lanzar, ocultar = Mock(), Mock()
        d.abrir_claude(abierto=lambda: [], lanzar=lanzar, ocultar=ocultar)
        self.assertIn("Claude", lanzar.call_args.args[0])
        self.assertEqual(ocultar.call_args.args[0], "claude")
        lanzar.reset_mock(), ocultar.reset_mock()
        d.abrir_claude(abierto=lambda: [1], lanzar=lanzar, ocultar=ocultar)  # ya lo abrió el usuario
        lanzar.assert_not_called(), ocultar.assert_not_called()


class _App(JuegoMixin):
    def __init__(self) -> None:
        self.events = Mock()
        self._docker_start_finished = threading.Event()
        self._docker_start_finished.set()
        self._jugando = True
        self.pasos = []

    def _frigate_por_juego(self, jugando, congelar=True):
        self._jugando = jugando
        self.pasos.append(("congelar", jugando, congelar))

    def _levantar_docker(self):
        self.pasos.append("levantar")
        self._docker_start_finished.set()

    def _volver_a_iniciar_frigate(self):
        self.pasos.append("frigate")


class AppTests(unittest.TestCase):
    def setUp(self) -> None:
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.carpeta = Path(carpeta.name)
        self.app = _App()
        for parche in (patch("jarvis_core.APP_DIR", self.carpeta),
                       patch.object(d, "abrir_docker", side_effect=lambda: self.app.pasos.append("abrir docker")),
                       patch.object(d, "abrir_claude", side_effect=lambda: self.app.pasos.append("abrir claude")),
                       patch.object(d, "encender", side_effect=lambda n: self.app.pasos.append(list(n)))):
            parche.start()
            self.addCleanup(parche.stop)

    def _cerrar(self, anotar) -> None:
        def cerrar(nombres, carpeta):
            d.guardar(carpeta, anotar)
            return list(anotar)

        with patch.object(d, "cerrar", side_effect=cerrar):
            self.app._cerrar_por_juego("GTA", ["docker", "claude"])

    def test_the_whole_game(self) -> None:
        self._cerrar({"claude": [], "docker": ["jarvis-stt", "jarvis-frigate", "jarvis-graf"]})
        self.assertTrue(self.app._docker_por_juego)
        self.assertIn("Claude, Docker", self.app.events.put.call_args.args[0][1])
        self.app._jugando = False
        self.app._reabrir_por_juego()
        self.assertEqual(self.app.pasos, ["abrir docker", "levantar", ["jarvis-stt", "jarvis-graf"], "frigate", "abrir claude"])
        self.assertFalse(self.app._docker_por_juego)
        self.assertTrue(self.app._docker_start_finished.is_set())
        self.assertEqual(d.leer(self.carpeta), {})

    def test_vuelve_despues_de_actualizarse(self) -> None:
        """2026-12-31: el instalador de Docker lo cierra y no lo abre."""
        self.app._reabrir_docker_actualizado(["jarvis-tts", "jarvis-frigate"])
        self.assertEqual(self.app.pasos, ["abrir docker", "levantar", ["jarvis-tts"], "frigate"])
        self.assertTrue(self.app._docker_start_finished.is_set())
        self.app.pasos.clear()
        d.guardar(self.carpeta, {"docker": ["jarvis-tts"]})  # lo cerró el modo juego: vuelve al terminar
        self.app._reabrir_docker_actualizado(["jarvis-tts"])
        self.assertEqual(self.app.pasos, [])

    def test_docker_that_does_not_close_freezes_frigate(self) -> None:
        self._cerrar({"claude": []})
        self.assertFalse(self.app._docker_por_juego)
        self.assertEqual(self.app.pasos, [("congelar", True, True)])

    def test_another_game_right_away_keeps_them_closed(self) -> None:
        self._cerrar({"docker": ["jarvis-stt"]})
        self.app._docker_start_finished.clear()
        self.app._reabrir_por_juego()  # _jugando sigue en True
        self.assertEqual(self.app.pasos, [])
        self.assertEqual(d.leer(self.carpeta), {"docker": ["jarvis-stt"]})
        self.assertTrue(self.app._docker_start_finished.is_set())

    def test_game_closed_before_starting_to_close(self) -> None:
        self.app._jugando = False
        with patch.object(d, "cerrar") as cerrar:
            self.app._cerrar_por_juego("GTA", ["docker"])
        cerrar.assert_not_called()

    def test_jarvis_restarted_in_the_middle(self) -> None:
        self.assertFalse(self.app._retomar_cerrados_por_juego())  # nada anotado: arranque normal
        d.guardar(self.carpeta, {"docker": ["jarvis-frigate"], "claude": []})
        with patch("jarvis_games_watch.carpetas_de_juegos", return_value=[]):
            with patch("jarvis_games_watch.juegos_abiertos", return_value={"GTA"}):
                self.assertTrue(self.app._retomar_cerrados_por_juego())
            self.assertTrue(self.app._docker_por_juego)
            self.assertEqual(self.app.pasos, [])
            self.app._jugando = False
            with patch("jarvis_games_watch.juegos_abiertos", return_value=set()):
                self.assertTrue(self.app._retomar_cerrados_por_juego())
        self.assertEqual(self.app.pasos, ["abrir docker", "levantar", [], "abrir claude"])  # Frigate: el arranque

    def test_start_and_stop_do_not_freeze_what_docker_will_close(self) -> None:
        app = self.app
        for nombre in ("_game_actions_if_missing", "_free_gpu_for_game", "_pause_gestures_for_game",
                       "_restore_gpu_after_game", "_announce"):
            setattr(app, nombre, Mock())
        app._game_quiet_enabled = lambda: True
        with patch("threading.Thread") as hilo, patch("jarvis_core.obtener_preferencia", return_value=None):
            app._on_game_started("GTA")
            self.assertEqual(hilo.call_args.kwargs["args"], ("GTA", ["docker", "claude"]))
            d.guardar(self.carpeta, {"docker": []})
            app._on_game_stopped()
        self.assertEqual(app.pasos, [("congelar", True, False), ("congelar", False, False)])
        self.assertFalse(app._docker_start_finished.is_set())  # el resumen hablado espera a la voz


class VigilantesTests(unittest.TestCase):
    def test_closed_on_purpose_is_not_a_failure(self) -> None:
        import jarvis_servicios

        eventos, reparar, pausa = Mock(), Mock(), [True]
        servicio = jarvis_servicios.Servicio("la voz", lambda: False, "", reparar, lambda: pausa[0])
        vigilante = jarvis_servicios.VigilanteServicios(eventos, [servicio])
        for _ in range(4):
            vigilante.revisar_una_vez()
        reparar.assert_not_called()
        eventos.put.assert_not_called()
        pausa[0] = False
        vigilante.revisar_una_vez()
        vigilante.revisar_una_vez()
        reparar.assert_called_once()

    def test_containers_stopped_with_docker_do_not_alert(self) -> None:
        c = d.jarvis_docker.Contenedor
        eventos, pausa = Mock(), [False]
        estados = [[c("jarvis-graf", "i", "running", "", "Up")], [c("jarvis-graf", "i", "exited", "", "Exited (0)")]]
        vigilante = d.jarvis_docker.VigilanteDocker(eventos, listar_=lambda: estados.pop(0), pausado=lambda: pausa[0])
        vigilante.revisar()
        pausa[0] = True
        vigilante.revisar()
        pausa[0] = False
        vigilante.revisar()
        eventos.put.assert_not_called()


if __name__ == "__main__":
    unittest.main()
