"""Programas con winget (jarvis_winget): salidas de winget simuladas, sin correrlo."""

import banco_de_frases
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import jarvis_temas
import jarvis_winget as w
from jarvis_tool_registry import ToolRisk
from jarvis_tools import crear_registro_herramientas

BUSQUEDA = """   -    \\    |
Nombre                     Id                         Versión     Coincidencia Origen
-------------------------------------------------------------------------------------
VLC media player           VideoLAN.VLC               3.0.24      Moniker: vlc winget
VLC media player (Nightly) VideoLAN.VLC.Nightly       4.0.0       Tag: vlc     winget
pympress                   Cimbali.pympress           1.8.6       Tag: vlc     winget
"""

ACTUALIZACIONES = """Nombre        Id               Versión   Disponible Origen
----------------------------------------------------------------
Git           Git.Git          2.55.0.5  2.56.0.4   winget
Radmin VPN    Famatech.Radmin  2.0.4899  2.1.4952   winget
2 actualizaciones disponibles.
"""


class SinWingetReal(unittest.TestCase):
    """2026-11-20: los tests llegaron a correr el winget de verdad (al cambiar la función de instalar).
    Desde entonces, cualquier intento de lanzar un proceso desde estos tests falla en vez de ejecutarse."""

    def setUp(self):
        for objetivo in ("Popen", "run"):
            parche = patch.object(w.subprocess, objetivo, side_effect=AssertionError("un test quiso correr winget"))
            parche.start()
            self.addCleanup(parche.stop)


class TablaTests(SinWingetReal):
    def test_parse_search_ignoring_progress(self):
        paquetes = w._paquetes(w.tabla(w.limpiar(BUSQUEDA)))
        self.assertEqual([p.id for p in paquetes], ["VideoLAN.VLC", "VideoLAN.VLC.Nightly", "Cimbali.pympress"])
        self.assertEqual(paquetes[0].coincidencia, "Moniker: vlc")

    def test_parse_upgrades(self):
        paquetes = w._paquetes(w.tabla(ACTUALIZACIONES))
        self.assertEqual([(p.nombre, p.version, p.disponible) for p in paquetes],
                         [("Git", "2.55.0.5", "2.56.0.4"), ("Radmin VPN", "2.0.4899", "2.1.4952")])

    def test_choose_moniker_or_stable(self):
        paquetes = w._paquetes(w.tabla(BUSQUEDA))
        self.assertEqual(w.elegir(paquetes, "vlc").id, "VideoLAN.VLC")
        self.assertEqual(w.elegir(paquetes, "VideoLAN.VLC.Nightly").id, "VideoLAN.VLC.Nightly")
        sin_moniker = [w.Paquete("Foo", "A.Foo"), w.Paquete("Foo Beta", "A.Foo.Beta")]
        self.assertEqual(w.elegir(sin_moniker, "fo").id, "A.Foo")
        with self.assertRaisesRegex(LookupError, "varios parecidos"):
            w.elegir([w.Paquete("Bar uno", "X.A"), w.Paquete("Bar dos", "X.B")], "bar")
        with self.assertRaisesRegex(LookupError, "No encontré"):
            w.elegir([], "nada")


class AccionesTests(SinWingetReal):
    def test_install_uses_only_the_winget_source(self):
        with patch.object(w, "_correr", return_value=(0, BUSQUEDA)), \
                patch.object(w, "_correr_con_progreso", return_value=(0, "Instalado correctamente")) as correr:
            self.assertEqual(w.instalar("vlc"), "Instalé VLC media player (3.0.24).")
        argumentos = correr.call_args.args[0]
        self.assertEqual(argumentos[:4], ["install", "--id", "VideoLAN.VLC", "--exact"])
        self.assertIn("winget", argumentos[argumentos.index("--source") + 1])
        self.assertNotIn("msstore", argumentos)
        self.assertNotIn("--accept-source-agreements", argumentos)

    def test_install_failure_is_reported(self):
        with patch.object(w, "_correr", return_value=(0, BUSQUEDA)), \
                patch.object(w, "_correr_con_progreso", return_value=(1, "algo\nEl instalador falló con el código 1603")):
            with self.assertRaisesRegex(RuntimeError, "1603"):
                w.instalar("vlc")

    def test_update_all_reports_failures(self):
        with patch.object(w, "_correr", return_value=(0, ACTUALIZACIONES)), patch.object(w, "version_instalada", return_value="nueva"), \
                patch.object(w, "_correr_con_progreso", side_effect=[(0, ""), (1, "")]):
            texto = w.actualizar("all")
        self.assertIn("Actualicé 1: Git", texto)
        self.assertIn("Fallaron: Radmin VPN", texto)


    def test_update_one_only_looks_at_that_program(self):
        # 2026-12-10: «actualiza Claude» respondía «hay varios parecidos a claude: Git; Radmin…».
        instalado = """Nombre Id               Versión       Origen
--------------------------------------------------
Claude Anthropic.Claude 18.57950.2.0  winget
"""
        with patch.object(w, "_correr", side_effect=[(0, ACTUALIZACIONES), (0, instalado)]), \
                patch.object(w, "_correr_con_progreso") as actualizar:
            self.assertEqual(w.actualizar("Claude"), "Claude ya está en la última versión (18.57950.2.0).")
        actualizar.assert_not_called()
        with patch.object(w, "_correr", side_effect=[(0, ACTUALIZACIONES), (0, "")]):
            with self.assertRaisesRegex(LookupError, "No encontré «nada» entre los programas instalados"):
                w.actualizar("nada")
        with patch.object(w, "_correr", return_value=(0, ACTUALIZACIONES)), patch.object(w, "version_instalada", return_value="2.1.4952"), \
                patch.object(w, "_correr_con_progreso", return_value=(0, "")) as actualizar:
            self.assertEqual(w.actualizar("radmin"), "Actualicé Radmin VPN a la 2.1.4952.")
        self.assertEqual(actualizar.call_args.args[0][:3], ["upgrade", "--id", "Famatech.Radmin"])


class FrasesYRegistroTests(SinWingetReal):
    def test_phrases(self):
        casos = {
            "Instalá VLC": ("install_program", {"name": "vlc"}),
            "Desinstalá el programa VLC": ("uninstall_program", {"name": "vlc"}),
            "¿Qué programas tienen actualizaciones?": ("list_program_updates", {}),
            "Actualizá todos los programas": ("update_programs", {"name": "all"}),
            "Actualizá Discord": ("update_programs", {"name": "discord"}),
        }
        for texto, esperado in casos.items():
            with self.subTest(texto=texto):
                self.assertEqual(w.detectar(texto), esperado)
        for texto in ("Instalá las actualizaciones de Windows", "Actualizá la página", "Poné música"):
            self.assertIsNone(w.detectar(texto), texto)

    def test_risky_tools_always_ask_and_are_offered_by_topic(self):
        registry = crear_registro_herramientas(Mock())
        for nombre in ("install_program", "uninstall_program", "update_programs"):
            self.assertIs(registry.get(nombre).risk, ToolRisk.HIGH, nombre)
        nombres = lambda t: {x["function"]["name"] for x in t}  # noqa: E731
        self.assertIn("install_program", nombres(jarvis_temas.elegir(registry.ollama_tools(), "instalame el 7zip")))
        self.assertNotIn("install_program", nombres(jarvis_temas.elegir(registry.ollama_tools(), "¿qué hora es?")))

    def test_routed_for_text_and_voice(self):
        with banco_de_frases.aparatos_inventados():  # lo escrito y lo dicho pasan por el mismo enrutador
            self.assertEqual(banco_de_frases.ruta_de("instalá VLC").herramienta, "install_program")


if __name__ == "__main__":
    unittest.main()


class ProgresoTests(unittest.TestCase):
    """2026-11-20: barra de progreso en la vista PROGRAMAS."""

    def test_progress_lines(self):
        self.assertEqual(w.interpretar_progreso("  ██████▒▒▒▒  12.3 MB / 45.0 MB")[:2], ("descargando", 12.3 / 45.0))
        self.assertEqual(w.interpretar_progreso("  ██████▒▒▒▒  40%")[:2], ("descargando", 0.4))
        self.assertEqual(w.interpretar_progreso("Iniciando la instalación del paquete...")[:2], ("instalando", None))
        self.assertIsNone(w.interpretar_progreso("Encontrado Git [Git.Git] Versión 2.56"))

    def test_streamed_output_reports_progress_once_per_percent(self):
        salida = ("Encontrado Git\r\nDescargando https://x/git.exe\r\n  ██▒▒  1.0 MB / 4.0 MB\r  ██▒▒  1.0 MB / 4.0 MB"
                  "\r  ████  4.0 MB / 4.0 MB\r\nIniciando la instalación del paquete...\r\nInstalado correctamente\r\n")
        proceso = Mock(returncode=0)
        trozos = [salida[:40].encode(), salida[40:].encode(), b""]
        proceso.stdout.read1.side_effect = lambda _n: trozos.pop(0)
        proceso.poll.return_value = 0
        eventos = []
        with patch.object(w.subprocess, "Popen", return_value=proceso), patch.object(w, "ruta_winget", return_value="winget"), \
                patch.object(w, "al_progreso", eventos.append):
            codigo, texto = w._correr_con_progreso(["upgrade"], 60, "Git", 2, 5)
        self.assertEqual(codigo, 0)
        self.assertIn("Instalado correctamente", texto)
        fases = [(e["fase"], None if e["fraccion"] is None else round(e["fraccion"], 2)) for e in eventos]
        self.assertEqual(fases, [("preparando", None), ("descargando", 0.0), ("descargando", 0.25),
                                 ("descargando", 1.0), ("instalando", None), ("terminado", 1.0)])
        self.assertTrue(all((e["paquete"], e["indice"], e["cantidad"]) == ("Git", 2, 5) for e in eventos))

    def test_una_falla_al_instalar_no_habla_de_actualizar(self):
        for orden, palabra in (("install", "instalar"), ("upgrade", "actualizar")):
            proceso, eventos, trozos = Mock(returncode=5), [], [b"algo raro\r\n", b""]
            proceso.stdout.read1.side_effect = lambda _n, t=trozos: t.pop(0)
            proceso.poll.return_value = 5
            with patch.object(w.subprocess, "Popen", return_value=proceso), patch.object(w, "ruta_winget", return_value="winget"), \
                    patch.object(w, "al_progreso", eventos.append):
                w._correr_con_progreso([orden], 60, "VLC")
            self.assertEqual((eventos[-1]["fase"], eventos[-1]["instalar"]), ("error", orden == "install"))
            self.assertIn(f"no pudo {palabra} VLC", eventos[-1]["detalle"])


class MotivosTests(unittest.TestCase):
    def test_installer_technology_mismatch_is_explained(self):
        texto = w.motivo_fallo("Epic Online Services", 2316632206,
                               "Se encontró una versión más reciente, pero la tecnología de instalación es distinta")
        self.assertIn("otro tipo de instalador", texto)
        self.assertIn("desde su propio programa", texto)
        self.assertIn("código 5", w.motivo_fallo("X", 5, "algo raro"))

    def test_obs_se_actualiza_aunque_ollama_tenga_su_gancho(self):
        """2026-12-31: «código de salida 6» con OBS cerrado: Ollama tenía cargado graphics-hook64.dll desde el arranque."""
        import jarvis_agent
        import jarvis_ollama_gpu

        obs = w.Paquete("OBS Studio", "OBSProject.OBSStudio", "33.0.3", "33.1.0")
        for usan, reinicia in ((["ollama.exe"], True), ([], False), (["juego.exe"], False)):
            orden = []
            with self.subTest(usan=usan), patch.object(w, "programas_con", return_value=usan), patch.object(w, "actualizaciones", return_value=[obs]), \
                    patch.object(jarvis_ollama_gpu, "reiniciar_ollama", side_effect=lambda: orden.append("ollama") or True), \
                    patch.object(jarvis_agent, "precargar_modelo"), \
                    patch.object(w, "version_instalada", return_value="33.1.0"), \
                    patch.object(w, "_correr_con_progreso", side_effect=lambda *_a: orden.append("winget") or (0, "")):
                self.assertEqual(w.actualizar("OBSProject.OBSStudio"), "Actualicé OBS Studio a la 33.1.0.")
                self.assertEqual(orden, ["ollama", "winget"] if reinicia else ["winget"])
        otro = w.Paquete("Git", "Git.Git", "1", "2")
        with patch.object(w, "programas_con", side_effect=AssertionError("solo OBS")), patch.object(w, "actualizaciones", return_value=[otro]), \
                patch.object(w, "version_instalada", return_value="2"), patch.object(w, "_correr_con_progreso", return_value=(0, "")):
            w.actualizar("all")
        with patch.object(w, "programas_con", return_value=["juego.exe"]):
            self.assertEqual(w.motivo_fallo("OBS Studio", 2316632337, "Error del instalador con el código de salida: 6"),
                             "No pude actualizar OBS Studio: lo está usando juego.exe. Cerralo y probá de nuevo.")
        self.assertIn("otro programa usa sus archivos", w.motivo_fallo("Otra cosa", 2316632337, ""))
        self.assertIn("Ollama", w.aviso_propio("OBSProject.OBSStudio"))
        self.assertEqual(w.aviso_propio("Git.Git"), "")

    def test_docker_vuelve_a_abrirse(self):
        """2026-12-31: su instalador lo cierra y no lo abre."""
        import jarvis_docker
        import jarvis_docker_claude_juego as d

        docker = w.Paquete("Docker Desktop", "Docker.DockerDesktop", "4.102.0", "4.103.0")
        for abierto, codigo, espera in (([True, False], 0, [["frigate", "jarvis-stt"]]), ([True, False], 1, [["frigate", "jarvis-stt"]]),
                                        ([True, True], 0, []), ([False], 0, [])):
            abiertos = []
            with self.subTest(abierto=abierto, codigo=codigo), patch.object(d, "docker_abierto", side_effect=abierto), \
                    patch.object(jarvis_docker, "_docker", return_value=Mock(stdout="frigate\njarvis-stt\n")), patch.object(w, "reabrir_docker", abiertos.append), \
                    patch.object(w, "version_instalada", return_value="4.103.0"), patch.object(w, "_correr_con_progreso", return_value=(codigo, "")):
                w._actualizar_uno(docker)
            self.assertEqual(abiertos, espera)
        self.assertIn("lo vuelvo a abrir", w.aviso_propio("Docker.DockerDesktop"))

    def _actualizar(self, paquete, versiones, nombre=None):
        """Con winget que siempre termina «bien»; ``versiones``: lo que Windows dice en cada lectura."""
        eventos, reloj = [], iter(range(0, 100_000, 5))
        with patch.object(w, "actualizaciones", return_value=[paquete]), patch.object(w, "_correr_con_progreso", return_value=(0, "")), \
                patch.object(w, "version_instalada", side_effect=versiones), patch.object(w, "al_progreso", eventos.append), \
                patch.object(w.time, "sleep"), patch.object(w.time, "monotonic", side_effect=lambda: next(reloj)):
            try:
                return w.actualizar(nombre or paquete.id), eventos
            except RuntimeError as error:
                return str(error), eventos

    def test_listo_solo_si_cambio_la_version(self):
        """2026-12-31: G HUB se descargaba, decía «Listo» y volvía a aparecer en la lista."""
        import itertools

        algo = w.Paquete("Algo", "Casa.Algo", "1.0", "2.0")
        texto, eventos = self._actualizar(algo, ["1.0", "2.0"])  # tarda un poco en anotarse
        self.assertEqual((texto, eventos[-1]["fase"]), ("Actualicé Algo a la 2.0.", "terminado"))
        with patch.object(w, "al_actualizar") as anotar:  # lo que muestra PROGRAMAS como lo último que se actualizó
            self._actualizar(algo, ["2.0.1"])
            anotar.assert_called_once_with("Algo", "1.0", "2.0.1")
            self._actualizar(algo, itertools.repeat("1.0"))
            anotar.assert_called_once()
        texto, eventos = self._actualizar(algo, itertools.repeat("1.0"))
        self.assertIn("terminó sin errores, pero sigue la versión 1.0", texto)
        self.assertEqual((eventos[-1]["fase"], eventos[-1]["detalle"]), ("error", texto))
        self.assertNotIn("terminado", [e["fase"] for e in eventos])
        self.assertIn("Fallaron: Algo", self._actualizar(algo, itertools.repeat("1.0"), "all")[0])
        self.assertIn("Actualicé Algo", self._actualizar(algo, itertools.repeat(""))[0])  # no se pudo leer: no se inventa una falla

    def test_ghub_se_abre_para_terminar_y_su_servicio_queda_como_estaba(self):
        """2026-12-31: con el servicio prendido bajaba en 30 s, pero la versión nueva se instala recién al abrir G HUB."""
        import itertools

        import jarvis_sistema_avanzado as sistema

        ghub = w.Paquete("Logitech G HUB", "Logitech.GHUB", "2026.7", "2026.8")
        # Sin bajar, sin bajar, bajada (se abre), desinstalada un momento, nueva.
        for bajado, versiones, espera in (([False, False, True], ["2026.7"] * 4 + ["", "2026.8.105"], "Actualicé Logitech G HUB a la 2026.8.105. Quedó abierto"),
                                          (itertools.repeat(False), itertools.repeat("2026.7"), "terminó sin errores, pero sigue la versión 2026.7")):
            orden = []
            with self.subTest(espera=espera), patch.object(w, "_servicio_ghub_desactivado", return_value=True), \
                    patch.object(sistema, "_powershell", side_effect=lambda o, _t: orden.append(o.split(" ")[0])), \
                    patch.object(w, "_ghub_descargado", side_effect=bajado), patch.object(w, "_abrir_ghub", side_effect=lambda: orden.append("abrir")):
                texto, eventos = self._actualizar(ghub, versiones)
            self.assertIn(espera, texto)
            self.assertEqual(orden, ["Set-Service", *(["abrir"] if "105" in texto else []), "Set-Service", "Stop-Service"])  # prende, abre una vez, apaga
            self.assertEqual(eventos[-1]["fase"], "terminado" if "105" in texto else "error")
        with patch.object(w, "_servicio_ghub_desactivado", return_value=False), patch.object(sistema, "_powershell") as ps:
            self._actualizar(ghub, ["2026.8"])
            ps.assert_not_called()  # no lo tenía desactivado: no se toca
            self.assertNotIn("desactivado", w.aviso_propio("Logitech.GHUB"))
        with patch.object(w, "_servicio_ghub_desactivado", return_value=True), patch.object(w, "_pendientes_vistos", ["Logitech.GHUB", "OBSProject.OBSStudio"]):
            self.assertIn("lo vuelve a desactivar", w.aviso_propio("Logitech.GHUB"))
            self.assertTrue(all(x in w.aviso_propio("all") for x in ("Ollama", "G HUB")))

    def test_ghub_bajado_entero(self):
        import json
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as carpeta, patch.object(w, "PROXIMA_GHUB", Path(carpeta) / "next.json"):
            self.assertFalse(w._ghub_descargado())
            for datos, espera in (({"version": "", "depots": []}, False), ({"version": "2", "depots": [{"state": "PRESENT"}, {"state": "MISSING"}]}, False),
                                  ({"version": "2", "depots": [{"state": "PRESENT"}] * 2}, True)):
                w.PROXIMA_GHUB.write_text(json.dumps(datos), encoding="utf-8")
                self.assertIs(w._ghub_descargado(), espera, datos)
            w.PROXIMA_GHUB.write_text('{"version": "2", ', encoding="utf-8")  # a medio escribir
            self.assertFalse(w._ghub_descargado())

    def test_ollama_reiniciado_no_carga_el_gancho_de_obs(self):
        import jarvis_ollama_gpu

        with patch("psutil.process_iter", return_value=[]), patch.object(jarvis_ollama_gpu.time, "sleep"), \
                patch.object(jarvis_ollama_gpu.subprocess, "Popen") as abrir:
            self.assertTrue(jarvis_ollama_gpu.reiniciar_ollama(responde=lambda: True))
        self.assertEqual(abrir.call_args.kwargs["env"]["DISABLE_VULKAN_OBS_CAPTURE"], "1")
        # Instalado (PyInstaller): sin la carpeta de DLL de Jarvis mientras se abre, y de vuelta después.
        import ctypes

        carpetas = []
        with patch.object(jarvis_ollama_gpu.sys, "_MEIPASS", r"C:\Jarvis\_internal", create=True), \
                patch.object(ctypes.windll.kernel32, "SetDllDirectoryW", side_effect=lambda c: carpetas.append(getattr(c, "value", c)), create=True):
            with jarvis_ollama_gpu._sin_las_dll_de_jarvis():
                self.assertEqual(carpetas, [None])
        self.assertEqual(carpetas, [None, r"C:\Jarvis\_internal"])

    def test_quien_lo_esta_usando(self):
        """2026-12-31: Git no se actualizó y el aviso era la ruta de un archivo; adentro decía qué había que cerrar."""
        import tempfile

        with tempfile.TemporaryDirectory() as carpeta:
            registro = Path(carpeta) / "Git.Git.log"
            registro.write_text("2026-12-31 13:52:22.649   Defaulting to Cancel for suppressed message box (Retry/Cancel):\n"
                                "                          The following process(es) use Git for Windows:\n\n"
                                "                          bash.exe (PID 26928)\n                          sleep.exe (PID 27976)\n"
                                "                          bash.exe (PID 3)\n", encoding="utf-8")
            texto = f"Error\nEl registro del instalador está disponible en: {registro}"
            self.assertEqual(w.quien_lo_usa(texto), ["bash.exe", "sleep.exe"])
            self.assertEqual(w.motivo_fallo("Git", 2316632070, texto), "No pude actualizar Git: lo están usando bash.exe y sleep.exe. Cerralos y probá de nuevo.")
            registro.write_text("nada", encoding="utf-8")
            otro = w.motivo_fallo("Git", 2316632070, texto)
        self.assertIn("su instalador falló", otro)
        self.assertNotIn("Git.Git.log", otro)
        self.assertEqual(w.quien_lo_usa(texto), [])  # el registro ya no está
