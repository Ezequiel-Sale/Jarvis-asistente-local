"""Fase 6: modo juego automático (detección de juegos y disparadores de rutinas)."""

import queue
import unittest.mock
import tempfile
import unittest
from pathlib import Path

import jarvis_games_watch as g
import jarvis_routine_form as form
import jarvis_routines as r

RAICES = [Path(r"C:\Program Files (x86)\Steam\steamapps\common"), Path(r"C:\Games")]


class GameDetectionTests(unittest.TestCase):
    def test_game_is_the_folder_under_a_game_root(self) -> None:
        self.assertEqual(g.juego_de(r"C:\Program Files (x86)\Steam\steamapps\common\ProjectZomboid\ProjectZomboid64.exe", RAICES),
                         "ProjectZomboid")
        self.assertEqual(g.juego_de(r"c:\games\Sekiro\sekiro.exe", RAICES), "Sekiro")

    def test_non_games_are_ignored(self) -> None:
        for ruta in (
            r"C:\Program Files (x86)\Steam\steamapps\common\wallpaper_engine\wallpaper64.exe",
            r"C:\Program Files (x86)\Steam\steamapps\common\ProjectZomboid\UnityCrashHandler64.exe",
            r"C:\Games\Elden Ring\EasyAntiCheat\EasyAntiCheat_EOS_Setup.exe",
            r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
            r"C:\Program Files (x86)\Steam\steamapps\common\DSX\Main_v3_Beta\DSX.exe",
            r"D:\Epic Games\Launcher\Portal\EpicGamesLauncher.exe",
            r"C:\Games\suelto.exe",  # directamente en la raíz: no es la carpeta de un juego
            "",
        ):
            with self.subTest(ruta=ruta):
                self.assertIsNone(g.juego_de(ruta, RAICES))

    def test_steam_libraries_are_read(self) -> None:
        with tempfile.TemporaryDirectory() as carpeta:
            steam = Path(carpeta)
            (steam / "steamapps").mkdir()
            (steam / "steamapps" / "libraryfolders.vdf").write_text(
                '"libraryfolders" { "0" { "path" "D:\\\\SteamLibrary" } }', encoding="utf-8")
            rutas = {str(p) for p in g.bibliotecas_steam(steam)}
        self.assertIn(str(Path(r"D:\SteamLibrary") / "steamapps" / "common"), rutas)
        self.assertIn(str(steam / "steamapps" / "common"), rutas)


class WindowTests(unittest.TestCase):
    """2026-12-27: DSX quedó en la bandeja después del PES y Jarvis siguió en modo juego toda la noche."""

    def setUp(self) -> None:
        self.procesos, self.ventanas, self.ahora = {}, set(), 0.0
        self.leer = g.LectorJuegos([], procesos=lambda _r: self.procesos, ventanas=lambda: self.ventanas,
                                   reloj=lambda: self.ahora)

    def test_a_program_in_the_tray_is_not_a_game(self) -> None:
        self.procesos = {"Herramienta": {7}}
        self.assertEqual(self.leer(), set())
        self.procesos, self.ventanas = {"Herramienta": {7}, "PES": {8, 9}}, {9}
        self.assertEqual(self.leer(), {"PES"})
        self.procesos = {"Herramienta": {7}}
        self.assertEqual(self.leer(), set())  # al cerrarse el juego, enseguida

    def test_a_game_may_lose_its_window_for_a_while(self) -> None:
        self.procesos, self.ventanas = {"PES": {8}}, {8}
        self.assertEqual(self.leer(), {"PES"})
        self.ventanas, self.ahora = set(), 40.0
        self.assertEqual(self.leer(), {"PES"})
        self.ahora = 61.0
        self.assertEqual(self.leer(), set())
        self.ventanas = {8}
        self.assertEqual(self.leer(), {"PES"})

    def test_one_reading(self) -> None:
        with unittest.mock.patch.object(g, "juegos_en_procesos", return_value={"A": {1}, "B": {2}}), \
                unittest.mock.patch.object(g, "procesos_con_ventana", return_value={2}):
            self.assertEqual(g.juegos_abiertos([]), {"B"})


class _Proceso:
    def __init__(self, pid, exe, padre=None, *, memoria=6_000_000_000, empezo=1.0):
        self.info, self._padre, self._memoria, self._empezo = {"pid": pid, "exe": exe}, padre, memoria, empezo

    def exe(self):
        if self.info["exe"] is None:
            raise g.psutil.AccessDenied(self.info["pid"])
        return self.info["exe"]

    def parent(self):
        return self._padre

    def create_time(self):
        return self._empezo

    def memory_info(self):
        return unittest.mock.Mock(rss=self._memoria)


class LauncherTests(unittest.TestCase):
    """2026-12-29: el lanzador del GTA VI empezó a correr el juego desde AppData, con otro nombre, y Jarvis no lo vio."""

    AFUERA = r"C:\Users\Alguien\AppData\Local\motor\motor.exe"

    def setUp(self) -> None:
        self.afuera = g.JuegosDeAfuera()
        self.lanzador = _Proceso(1, r"C:\Games\Un Juego\UnJuegoLauncher.exe")
        self.consola = _Proceso(2, r"C:\Windows\System32\cmd.exe", self.lanzador)

    def _leer(self, *procesos, ventanas=()) -> dict:
        with unittest.mock.patch.object(g, "AFUERA", self.afuera), \
                unittest.mock.patch.object(g, "procesos_con_ventana", return_value=set(ventanas)), \
                unittest.mock.patch.object(g.psutil, "process_iter", return_value=list(procesos)):
            return g.juegos_en_procesos(RAICES)

    def test_what_the_launcher_opened_is_the_game(self) -> None:
        juego = _Proceso(3, self.AFUERA, self.consola)
        self.assertEqual(self._leer(self.lanzador, self.consola, ventanas={1}), {})  # solo el lanzador: no se juega
        self.assertEqual(self._leer(self.lanzador, self.consola, juego, ventanas={1, 3}), {"Un Juego": {3}})
        self.assertEqual(self._leer(self.lanzador, self.consola, juego, ventanas={1}), {"Un Juego": {3}})  # cargando
        protegido = _Proceso(4, None, self.lanzador)
        self.assertEqual(self._leer(_Proceso(5, self.AFUERA, protegido), ventanas={5}), {"Un Juego": {5}})

    def test_other_things_a_launcher_opens_are_not_the_game(self) -> None:
        for exe in (r"C:\Program Files\BraveSoftware\brave.exe", r"C:\Windows\System32\msinfo32.exe",
                    r"C:\Users\Alguien\AppData\Local\motor\motor-launcher.exe", r"C:\x\CrashReporter.exe", ""):
            with self.subTest(exe=exe):
                self.assertEqual(self._leer(_Proceso(3, exe, self.lanzador), ventanas={3}), {})
        suelto = _Proceso(3, self.AFUERA, _Proceso(9, r"C:\Windows\explorer.exe"))
        self.assertEqual(self._leer(suelto, ventanas={3}), {})
        de_wallpaper = _Proceso(3, self.AFUERA, _Proceso(9, str(RAICES[0] / "wallpaper_engine" / "wallpaper64.exe")))
        self.assertEqual(self._leer(de_wallpaper, ventanas={3}), {})

    def test_a_reused_process_number_is_looked_up_again(self) -> None:
        chico = {"memoria": 1_000_000}
        self.assertEqual(self._leer(_Proceso(3, self.AFUERA, self.consola, **chico), ventanas={3}), {"Un Juego": {3}})
        self.assertEqual(self._leer(_Proceso(3, r"C:\x\otro.exe", None, empezo=2.0), ventanas={3}), {})
        self.assertEqual(self._leer(_Proceso(7, self.AFUERA, None, **chico), ventanas={7}), {})  # chico: no se recordó

    def test_the_game_is_remembered_without_its_launcher(self) -> None:
        with tempfile.TemporaryDirectory() as carpeta:
            archivo = Path(carpeta) / "juegos_afuera.json"
            self.afuera.configurar(archivo)
            self._leer(_Proceso(3, self.AFUERA, self.consola), ventanas={3})
            self.afuera = g.JuegosDeAfuera()  # Jarvis se reinició y el lanzador ya no está
            self.afuera.configurar(archivo)
            self.assertEqual(self._leer(_Proceso(8, self.AFUERA.upper()), ventanas={8}), {"Un Juego": {8}})
            archivo.write_text("[roto", encoding="utf-8")
            with self.assertLogs(level="WARNING"):
                g.JuegosDeAfuera().configurar(archivo)


class WatcherTests(unittest.TestCase):
    def _vigilante(self, lecturas):
        eventos: queue.Queue = queue.Queue()
        datos = iter(lecturas)
        return g.VigilanteJuegos(eventos, leer=lambda: next(datos)), eventos

    def test_open_and_close_need_two_readings(self) -> None:
        vigilante, eventos = self._vigilante([set(), {"Sekiro"}, {"Sekiro"}, {"Sekiro"}, set(), set()])
        for _ in range(6):
            vigilante.revisar_una_vez()
        self.assertEqual(eventos.get_nowait(), ("game_started", "Sekiro"))
        self.assertEqual(eventos.get_nowait(), ("game_stopped", "Sekiro"))
        self.assertTrue(eventos.empty())

    def test_short_lived_process_does_not_fire(self) -> None:
        vigilante, eventos = self._vigilante([set(), {"Launcher"}, set(), set()])
        for _ in range(4):
            vigilante.revisar_una_vez()
        self.assertTrue(eventos.empty())

    def test_game_already_open_at_startup_does_not_fire(self) -> None:
        vigilante, eventos = self._vigilante([{"Sekiro"}, {"Sekiro"}, {"Sekiro", "GTA"}])
        for _ in range(3):
            vigilante.revisar_una_vez()
        self.assertTrue(eventos.empty())
        self.assertEqual(vigilante.jugando, {"Sekiro", "GTA"})


class RoutineTriggerTests(unittest.TestCase):
    def test_triggers_are_known_everywhere(self) -> None:
        self.assertEqual(r._validate_trigger("game_started"), r.DISPARADOR_JUEGO_ABIERTO)
        self.assertEqual(r._validate_trigger("juego_cerrado"), r.DISPARADOR_JUEGO_CERRADO)
        self.assertIn(r.DISPARADOR_JUEGO_ABIERTO, r.DISPARADORES_EVENTO)
        self.assertEqual(r.describir_disparador(r.DISPARADOR_JUEGO_ABIERTO, "", ()), "al abrir un juego")
        self.assertEqual(form._DB_A_FORM[r.DISPARADOR_JUEGO_CERRADO], "game_stopped")
        self.assertIn("game_started", dict(form.DISPARADORES))

    def test_voice_phrases_create_game_routines(self) -> None:
        casos = {
            "cuando abra un juego, cambia la salida a auriculares": ("game_started", "set_output_device"),
            "cuando cierre el juego cambia la salida a altavoces": ("game_stopped", "set_output_device"),
            "cuando deje de jugar reanuda la música": ("game_stopped", "media_control"),
        }
        with unittest.mock.patch.object(r, "listar_rutinas", return_value=[]):
            for texto, (disparador, herramienta) in casos.items():
                with self.subTest(texto=texto):
                    pedido = r.parsear_solicitud_creacion(texto)
                    self.assertEqual(pedido.trigger, disparador)
                    self.assertIn(herramienta, pedido.steps_json)
            self.assertIsNone(r.parsear_solicitud_creacion("cuando abra Brave pon el volumen al 20"))


if __name__ == "__main__":
    unittest.main()
