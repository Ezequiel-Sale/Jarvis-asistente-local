"""Cambiar el ejecutable de un juego (2026-11-30). Carpetas y archivos temporales; nunca los de Jarvis."""

import os
import queue
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import jarvis_system as s
import jarvis_ui_juegos as ui


class _Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        base = Path(carpeta.name)
        self.raiz = base / "Games"
        self.hades = self.raiz / "Hades"
        (self.hades / "bin").mkdir(parents=True)
        self.auto = self.hades / "Hades.exe"
        self.otro = self.hades / "bin" / "HadesVk.exe"
        for exe in (self.auto, self.otro):
            exe.write_bytes(b"MZ")
        (self.raiz / "Vacio").mkdir()
        self.elegidos = base / "juegos_ejecutables.json"
        for parche in (patch.object(s, "ruta_ejecutables_juegos", lambda: self.elegidos),
                       patch.object(s, "ruta_cache_juegos", lambda: base / "juegos_cache.json"),
                       patch.object(s, "carpetas_juegos", lambda: [self.raiz])):
            parche.start()
            self.addCleanup(parche.stop)

    def exe_de(self, juegos, nombre="Hades"):
        return next(j.ejecutable for j in juegos if j.nombre == nombre)


class ElegirTests(_Base):
    def test_chosen_exe_is_used_everywhere_and_survives_refresh(self):
        self.assertEqual(self.exe_de(s.listar_juegos()), self.auto)
        s.elegir_ejecutable(self.hades, self.otro)
        self.assertEqual(self.exe_de(s.listar_juegos()), self.otro)
        self.assertEqual(self.exe_de(s.listar_juegos(usar_cache=False)), self.otro)  # ⟳ ACTUALIZAR
        self.assertEqual(self.exe_de(s.juegos_guardados()), self.otro)
        self.assertEqual(s.localizar_ejecutable_juego("hades"), ("Hades", self.otro))  # por voz y JUGAR
        s.elegir_ejecutable(self.hades, None)
        self.assertEqual(self.exe_de(s.listar_juegos()), self.auto)
        self.assertEqual(s.localizar_ejecutable_juego("hades")[1], self.auto)

    def test_missing_exe_falls_back_to_automatic(self):
        s.elegir_ejecutable(self.hades, self.otro)
        self.otro.unlink()
        self.assertEqual(self.exe_de(s.listar_juegos()), self.auto)

    def test_game_without_a_clear_exe_becomes_playable(self):
        self.assertIsNone(self.exe_de(s.listar_juegos(), "Vacio"))
        s.elegir_ejecutable(self.raiz / "Vacio", self.otro)
        juego = next(j for j in s.listar_juegos() if j.nombre == "Vacio")
        self.assertEqual((juego.ejecutable, juego.problema), (self.otro, None))

    def test_any_existing_file(self):
        for nombre in ("lanzar.bat", "Hades.lnk", "Hades.url", "leeme.txt"):
            archivo = self.hades / nombre
            archivo.write_text("x")
            s.elegir_ejecutable(self.hades, archivo)
            self.assertEqual(self.exe_de(s.listar_juegos()), archivo)
        s.elegir_ejecutable(self.hades, None)
        self.elegidos.unlink()
        with self.assertRaises(FileNotFoundError):
            s.elegir_ejecutable(self.hades, self.hades / "no.exe")
        self.assertFalse(self.elegidos.exists())
        self.elegidos.write_text("{roto", encoding="utf-8")  # archivo roto: se ignora
        self.assertEqual(self.exe_de(s.listar_juegos()), self.auto)


    @unittest.skipUnless(os.name == "nt", "os.startfile es de Windows")
    def test_other_files_open_like_a_double_click(self):
        acceso = self.hades / "Hades.lnk"
        with patch("os.startfile") as abrir, patch("subprocess.Popen") as popen:
            s.iniciar_ejecutable_juego(acceso)
            abrir.assert_called_once_with(str(acceso), cwd=str(self.hades))
            popen.assert_not_called()
            s.iniciar_ejecutable_juego(self.auto)  # los .exe, como siempre
            popen.assert_called_once()
            abrir.assert_called_once()


class MenuTests(_Base):
    def elegir(self, app, juego, archivo, **opciones):
        """Diálogo simulado: corre el hilo y el evento, como el bucle de Jarvis."""
        with patch.object(ui, "elegir_archivo", return_value=archivo) as dialogo:
            ui.cambiar_ejecutable(app, juego, **opciones)
            evento = app.events.get(timeout=5)
        self.assertEqual(evento[0], "ejecutable_juego")
        ui.archivo_elegido(app, *evento[1:])
        self.assertFalse(app._eligiendo_ejecutable)
        return dialogo

    def test_menu_changes_and_restores(self):
        try:
            raiz = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Sin Tk: {error}")
        raiz.withdraw()
        self.addCleanup(raiz.destroy)
        app = SimpleNamespace(root=raiz, _load_games_page=Mock(), events=queue.Queue())
        juego = s.JuegoEncontrado("Hades", self.hades, self.auto)

        def etiquetas(menu):
            return [menu.entrycget(i, "label") for i in range(menu.index("end") + 1) if menu.type(i) == "command"]

        menu = tk.Menu(raiz, tearoff=0)
        ui.agregar_al_menu(menu, app, juego)
        self.assertEqual(etiquetas(menu), ["Cambiar ejecutable… (Hades.exe)"])
        avisar = Mock()
        dialogo = self.elegir(app, juego, "", avisar=avisar)  # cancelado: nada cambia
        app._load_games_page.assert_not_called()
        self.assertEqual(dialogo.call_args.args[1], str(self.hades))
        self.elegir(app, juego, str(self.otro), avisar=avisar)
        self.assertEqual(s.ejecutable_elegido(self.hades), self.otro)
        app._load_games_page.assert_called_once_with()
        avisar.assert_called_once_with("Ahora abre HadesVk.exe.")
        menu = tk.Menu(raiz, tearoff=0)
        ui.agregar_al_menu(menu, app, juego)
        self.assertEqual(etiquetas(menu)[1], "Volver al ejecutable automático")
        ui.ejecutable_automatico(app, juego)
        self.assertIsNone(s.ejecutable_elegido(self.hades))

    def test_error_is_shown(self):
        app = SimpleNamespace(root=None, _load_games_page=Mock(), events=queue.Queue())
        juego = s.JuegoEncontrado("Hades", self.hades, self.auto)
        with patch("tkinter.messagebox.showerror") as error:
            self.elegir(app, juego, str(self.hades / "no.exe"))
        error.assert_called_once()
        app._load_games_page.assert_not_called()


if __name__ == "__main__":
    unittest.main()
