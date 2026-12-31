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
        with patch.object(w, "_correr", return_value=(0, ACTUALIZACIONES)), \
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
        with patch.object(w, "_correr", return_value=(0, ACTUALIZACIONES)), \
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


class MotivosTests(unittest.TestCase):
    def test_installer_technology_mismatch_is_explained(self):
        texto = w.motivo_fallo("Epic Online Services", 2316632206,
                               "Se encontró una versión más reciente, pero la tecnología de instalación es distinta")
        self.assertIn("otro tipo de instalador", texto)
        self.assertIn("desde su propio programa", texto)
        self.assertIn("código 5", w.motivo_fallo("X", 5, "algo raro"))

    def test_quien_lo_esta_usando(self):
        """2026-12-31: Git no se actualizó y el aviso era la ruta de un archivo; adentro decía qué había que cerrar."""
        import tempfile
        from pathlib import Path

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
