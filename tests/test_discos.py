"""Discos (2026-12-24): medir, sugerencias, borrado y vista.

Nunca mide, borra ni manda a la Papelera nada real: las carpetas son temporales y la Papelera, Steam, la hibernación y la
limpieza son falsas."""

import json
import os
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import jarvis_app_discos
import jarvis_discos as d
import jarvis_gestor_archivos as gestor

GB = d.GB


def nodo(nombre, gb, *hijos, **mas):
    return {"n": nombre, "b": int(gb * GB), **({"k": list(hijos)} if hijos else {}), **mas}


ARBOL = nodo("X:", 100, nodo("Games", 60, nodo("Uno", 40), nodo("Dos", 15)), nodo("Users", 20, nodo("yo", 20, nodo("AppData", 12))),
             nodo("pagefile.sys", 10, a=1))


class MedirTests(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.raiz = Path(carpeta.name)

    def _archivo(self, ruta, bytes_):
        ruta = self.raiz / ruta
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_bytes(b"x" * bytes_)

    def test_suma_todo_y_guarda_solo_lo_grande(self):
        self._archivo("a/b/grande.bin", 5000)
        self._archivo("a/chico.txt", 10)
        self._archivo("c/chico.txt", 20)
        for hilos in (1, 4):
            arbol = d.recorrer_disco(str(self.raiz), hilos=hilos, minimo=1000)
            self.assertEqual(arbol["b"], 5030)
            self.assertEqual([h["n"] for h in arbol["k"]], ["a"])  # «c» es chica
            self.assertEqual(d.nodo_en(arbol, ["a", "b", "grande.bin"]), {"n": "grande.bin", "b": 5000, "a": 1})

    def test_no_sigue_enlaces(self):
        self._archivo("real/datos.bin", 3000)
        try:
            import _winapi

            _winapi.CreateJunction(str(self.raiz / "real"), str(self.raiz / "enlace"))
        except (ImportError, OSError):
            self.skipTest("Sin uniones de carpetas.")
        self.assertEqual(d.recorrer(str(self.raiz), minimo=1)["b"], 3000)

    def test_se_corta_por_tiempo_y_lo_dice(self):
        self._archivo("a/x.bin", 100)
        self.assertTrue(d.recorrer(str(self.raiz), minimo=1, limite=time.monotonic() - 1)["cortado"])

    def test_el_proceso_escribe_el_arbol(self):
        salida = self.raiz / "salida.json"
        with patch.object(d, "recorrer_disco", return_value=ARBOL) as recorrer, patch.object(d, "_terminar_con"):
            self.assertEqual(d.proceso(["Jarvis.exe", d.ARGUMENTO, str(salida), "X:", "8", "0"]), 0)
        self.assertEqual((recorrer.call_args.args, recorrer.call_args.kwargs["hilos"]), (("X:\\",), 8))
        self.assertEqual(json.loads(salida.read_text(encoding="utf-8")), ARBOL)

    def test_medir_lanza_un_proceso_por_disco_y_guarda(self):
        def lanzar(orden, **_k):
            unidad = orden[orden.index(d.ARGUMENTO) + 2]
            if unidad != "Z:":  # Z: falla: los demás sirven igual
                Path(orden[orden.index(d.ARGUMENTO) + 1]).write_text(json.dumps(nodo(unidad, 1)), encoding="utf-8")
            return Mock(returncode=0 if unidad != "Z:" else 1)

        cache = self.raiz / "discos_cache.json"
        discos = [{"unidad": u} for u in ("X:", "Y:", "Z:")]
        with patch.object(d, "discos", return_value=discos), patch.object(d, "_es_ssd", return_value=False), \
                patch.object(d.subprocess, "Popen", side_effect=lanzar):
            datos = d.medir(cache)
        self.assertEqual(sorted(datos["arboles"]), ["X:", "Y:"])
        self.assertEqual(d.leer_cache(cache), datos)
        cache.write_text("{roto", encoding="utf-8")
        self.assertIsNone(d.leer_cache(cache))


class ArbolTests(unittest.TestCase):
    def test_filas_con_otros_y_nombres_en_castellano(self):
        filas = d.filas(ARBOL, [], usado=105 * GB)
        self.assertEqual([(f["nombre"], f["bytes"] // GB, f["clase"], f["entra"]) for f in filas],
                         [("Games", 60, d.JUEGOS, True), ("Usuarios", 20, d.PERSONAL, True), ("Memoria virtual", 10, d.WINDOWS, False),
                          ("Otros", 15, d.PERSONAL, False)])
        self.assertEqual([f["nombre"] for f in d.filas(ARBOL, ["Games"])], ["Uno", "Dos", "Otros"])
        self.assertEqual(d.filas(ARBOL, ["No existe"]), [])

    def test_clases(self):
        for ruta, clase in (("Windows/System32", d.WINDOWS), ("Users/yo/AppData/Local/AMD/DxcCache", d.CACHE), ("SteamLibrary", d.JUEGOS),
                            ("Program Files (x86)/Steam/steamapps", d.JUEGOS), ("Program Files/Algo", d.PROGRAMAS),
                            ("Users/yo/AppData", d.PROGRAMAS), ("Users/yo/Documents", d.PERSONAL)):
            self.assertEqual(d.clase(ruta.split("/")), clase, ruta)

    def test_textos(self):
        self.assertEqual([d.texto_gb(x * GB) for x in (83.7, 4.2, 0.28)], ["84 GB", "4,2 GB", "287 MB"])


class ConCarpetas(unittest.TestCase):
    """Un «disco» falso en una carpeta temporal: el árbol cuelga de la ruta real."""

    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.raiz = Path(carpeta.name).resolve()
        self.unidad = self.raiz.drive
        for parche in (patch.object(d, "_sombreadores", return_value=[]), patch.object(d, "_hibernacion", return_value=[]),
                       patch.object(d, "_de_limpieza", return_value=[]), patch.object(d, "_bibliotecas_steam", return_value=set()),
                       patch.object(d, "limite_papelera", return_value=25 * GB), patch.object(d, "_ocupado_papelera", return_value=0)):
            parche.start()
            self.addCleanup(parche.stop)

    def arboles(self, *hijos):
        arbol = nodo(self.raiz.name, 200, *hijos)
        for parte in reversed(self.raiz.parts[1:-1]):
            arbol = nodo(parte, 200, arbol)
        return {self.unidad: nodo(self.unidad, 200, arbol)}


class SugerenciasTests(ConCarpetas):
    def test_copia_que_entra_en_la_papelera(self):
        (self.raiz / "Juego - copia" / "Saves").mkdir(parents=True)
        with patch.object(d, "clase", return_value=d.PERSONAL):  # la carpeta temporal está en AppData
            s, = d.sugerencias(self.arboles(nodo("Juego - copia", 4.2)))
        self.assertEqual((s.nombre, s.como), ("Juego - copia", d.A_PAPELERA))
        self.assertIn("Tiene partidas guardadas", s.motivo)

    def test_lo_que_no_entra_en_la_papelera_se_dice(self):
        (self.raiz / "Fotos (copia)").mkdir()
        with patch.object(d, "clase", return_value=d.PERSONAL):
            s, = d.sugerencias(self.arboles(nodo("Fotos (copia)", 84)))
        self.assertEqual(s.como, d.PARA_SIEMPRE)
        self.assertIn("No entra en la Papelera", s.motivo)

    def test_las_copias_de_los_programas_no_se_sugieren(self):
        (self.raiz / "Cosa - copia").mkdir()
        with patch.object(d, "clase", return_value=d.PROGRAMAS):
            self.assertEqual(d.sugerencias(self.arboles(nodo("Cosa - copia", 4))), [])
        for nombre in ("Fotocopia", "copia", "Copiadora", "Mi copia de seguridad"):
            self.assertIsNone(d._COPIA.search(nombre), nombre)

    def test_biblioteca_de_steam_suelta(self):
        ruta = self.raiz / "SteamLibrary"
        (ruta / "steamapps").mkdir(parents=True)
        (ruta / "steamapps" / "appmanifest_1.acf").write_text("x")
        arboles = {self.unidad: nodo(self.unidad, 90, nodo("SteamLibrary", 84, nodo("steamapps", 84)))}
        with patch.object(d, "Path", side_effect=lambda *p: ruta if p[-1] == "SteamLibrary" else Path(*p)):
            s, = d._steam_sueltas(arboles)
            self.assertEqual((s.rutas, s.bytes), ([ruta], 84 * GB))
            d._bibliotecas_steam.return_value = {d._norma(ruta)}  # Steam la usa
            self.assertEqual(d._steam_sueltas(arboles), [])
            d._bibliotecas_steam.return_value = None  # no se pudo leer: no se arriesga
            self.assertEqual(d._steam_sueltas(arboles), [])

    def test_compilaciones_solo_con_las_marcas_de_cargo(self):
        ruta = self.raiz / "miapp" / "src-tauri" / "target"
        ruta.mkdir(parents=True)
        arboles = self.arboles(nodo("miapp", 14, nodo("src-tauri", 14, nodo("target", 14))))
        self.assertEqual(d.sugerencias(arboles), [])
        (ruta / ".rustc_info.json").write_text("{}")
        (ruta / "CACHEDIR.TAG").write_text("x")
        s, = d.sugerencias(arboles)
        self.assertEqual((s.nombre, s.como), ("Compilaciones de miapp", d.SE_REGENERA))

    def test_si_un_detector_falla_los_demas_siguen(self):
        otra = d.Sugerencia("temporales", "Temporales", "", GB, d.SE_REGENERA, "C:")
        with patch.object(d, "_copias", side_effect=OSError), patch.object(d, "_de_limpieza", return_value=[otra]), \
                self.assertLogs(level="WARNING"):
            self.assertEqual(d.sugerencias({}), [otra])


class LiberarTests(ConCarpetas):
    def _sugerencia(self, clave, como, *rutas, bytes_=GB):
        return d.Sugerencia(clave, clave, "", bytes_, como, "X:", list(rutas))

    def test_borra_para_siempre_incluso_lo_de_solo_lectura(self):
        ruta = self.raiz / "vieja"
        (ruta / "sub").mkdir(parents=True)
        archivo = ruta / "sub" / "fijo.txt"
        archivo.write_text("x")
        os.chmod(archivo, 0o444)
        with patch.object(d, "sugerencias", return_value=[self._sugerencia("steam:x", d.PARA_SIEMPRE, ruta)]):
            resultado = d.liberar([("steam:x", d.PARA_SIEMPRE)], {})
        self.assertFalse(ruta.exists())
        self.assertIn("Liberé **1,0 GB**", d.describir(resultado))

    def test_no_toca_nada_si_cambio_desde_que_lo_vio(self):
        ruta = self.raiz / "copia"
        ruta.mkdir()
        with patch.object(d, "sugerencias", return_value=[self._sugerencia("copia:x", d.PARA_SIEMPRE, ruta)]), \
                patch.object(gestor, "_a_la_papelera") as papelera, self.assertLogs(level="WARNING"):
            resultado = d.liberar([("copia:x", d.A_PAPELERA), ("copia:otra", d.A_PAPELERA)], {})
        papelera.assert_not_called()
        self.assertTrue(ruta.exists())
        self.assertEqual([r[3] is None for r in resultado], [False, False])
        self.assertTrue(d.describir(resultado).startswith("No borré nada."))

    def test_la_papelera_se_vacia_antes_de_mandarle_cosas(self):
        ruta, orden = self.raiz / "copia", []
        ruta.mkdir()
        lista = [self._sugerencia("copia:x", d.A_PAPELERA, ruta), self._sugerencia("papelera", d.PARA_SIEMPRE)]

        def tirar(r):
            orden.append("tirar")
            r.rmdir()

        with patch.object(d, "sugerencias", return_value=lista), patch.object(gestor, "_a_la_papelera", side_effect=tirar), \
                patch.object(d.jarvis_cleanup, "vaciar_papelera", side_effect=lambda: orden.append("vaciar") or GB):
            resultado = d.liberar([("copia:x", d.A_PAPELERA), ("papelera", d.PARA_SIEMPRE)], {})
        self.assertEqual(orden, ["vaciar", "tirar"])
        self.assertIn("a la Papelera: el lugar se libera al vaciarla", d.describir(resultado))

    def test_nunca_un_enlace(self):
        real, enlace = self.raiz / "real", self.raiz / "enlace"
        real.mkdir()
        (real / "a.txt").write_text("x")
        try:
            import _winapi

            _winapi.CreateJunction(str(real), str(enlace))
        except (ImportError, OSError):
            self.skipTest("Sin uniones de carpetas.")
        with self.assertRaises(OSError):
            d._borrar_carpeta(enlace)
        self.assertTrue((real / "a.txt").exists())

    def test_la_orden_de_tirar_archivos_avisa_si_no_entra(self):
        archivo = self.raiz / "pesado.bin"
        archivo.write_bytes(b"x" * 100)
        with patch.object(d, "limite_papelera", return_value=50), self.assertRaises(gestor.ErrorArchivo) as error:
            gestor._a_la_papelera(archivo)
        self.assertIn("no entra en la Papelera", str(error.exception))
        self.assertTrue(archivo.exists())


class VozTests(unittest.TestCase):
    def test_frases(self):
        for frase, argumentos in (("¿Qué ocupa espacio en el disco D?", {"disk": "D"}), ("que ocupa más lugar en C", {"disk": "C"}),
                                  ("¿Qué está ocupando espacio?", {}), ("¿Qué ocupa más en el disco E?", {"disk": "E"}),
                                  ("qué me está llenando el disco D", {"disk": "D"}), ("¿Qué puedo borrar?", {"cleanup": True}),
                                  ("qué conviene borrar del disco D", {"cleanup": True, "disk": "D"})):
            self.assertEqual(d.detectar(frase), ("disk_space_report", argumentos), frase)
        for frase in ("¿Qué ocupa?", "¿Qué puedo borrar de la lista de compras?", "¿qué ocupa más memoria?", "borrá el disco D",
                      "¿qué disco me recomendás?"):
            self.assertIsNone(d.detectar(frase), frase)

    def test_informe(self):
        discos = [{"unidad": "X:", "titulo": "X:", "libre": 30 * GB, "total": 130 * GB}]
        revisar = [d.Sugerencia("a", "Biblioteca vieja", "", 84 * GB, d.PARA_SIEMPRE, "X:")]
        texto = d.informe({"X:": ARBOL}, "x", False, lista_discos=discos, revisar=revisar)
        self.assertIn("En X: quedan 30 GB. Lo que más ocupa: Uno (40 GB), Usuarios (20 GB), Dos (15 GB).", texto)
        self.assertIn("Para revisar hay 84 GB", texto)
        self.assertIn("Biblioteca vieja (84 GB)", d.informe({}, None, True, lista_discos=discos, revisar=revisar))
        self.assertIn("No encuentro el disco Q:", d.informe({}, "Q", False, lista_discos=discos))


class AppTests(unittest.TestCase):
    def test_la_herramienta_borra_lo_que_se_vio_y_vuelve_a_medir(self):
        app = type("App", (jarvis_app_discos.DiscosMixin,), {})()
        app.events, app.busy, app._pending_plan_reply = Mock(), False, None
        app._start_direct_tool_action = Mock()
        s = d.Sugerencia("copia:X:\\Juego - copia", "Juego - copia", "", GB, d.A_PAPELERA, "X:")
        app._discos_liberar([s])
        argumentos = app._start_direct_tool_action.call_args.args[1]
        with patch.object(d, "leer_cache", return_value={"momento": 1, "arboles": {"X:": ARBOL}}), \
                patch.object(d, "liberar", return_value=[(s.nombre, s.como, GB, None)]) as liberar:
            app._tool_free_disk_items(**argumentos)
        self.assertEqual(liberar.call_args.args[0], [(s.id, d.A_PAPELERA)])
        app._vista_discos, app._discos_cargar = Mock(), Mock()
        app._on_discos_evento(app.events.put.call_args.args[0])
        app._vista_discos.al_liberar.assert_called_once()
        app._discos_cargar.assert_called_once_with(medir=True)


class VistaTests(unittest.TestCase):
    def setUp(self):
        import jarvis_ui_discos as vista

        try:
            self.raiz = tk.Tk()
        except tk.TclError:
            self.skipTest("Sin pantalla para Tk.")
        self.addCleanup(self.raiz.destroy)
        self.raiz.withdraw()
        self.app = Mock()
        self.app._ui_button.side_effect = lambda padre, texto, comando, **_k: tk.Button(padre, text=texto, command=comando)
        pagina = tk.Frame(self.raiz)
        pagina.pack(fill="both", expand=True)
        vista.construir(self.app, pagina)
        self.v = self.app._vista_discos
        self.revisar = [d.Sugerencia("a", "Biblioteca vieja", "Motivo.", 84 * GB, d.PARA_SIEMPRE, "X:"),
                        d.Sugerencia("b", "Juego - copia", "Motivo.", 4 * GB, d.A_PAPELERA, "X:")]
        self.datos = {"discos": [{"unidad": "X:", "titulo": "X:", "libre": 5 * GB, "total": 105 * GB}], "arboles": {"X:": ARBOL},
                      "momento": 1_700_000_000, "revisar": self.revisar}

    def textos(self):
        pendientes, textos = [self.v.contenido], []
        while pendientes:
            w = pendientes.pop()
            pendientes += w.winfo_children()
            try:
                textos.append(str(w.cget("text")))
            except tk.TclError:
                pass
        return " | ".join(textos)

    def test_se_entra_en_las_carpetas_y_se_vuelve(self):
        self.v.pintar(self.datos)
        self.assertEqual(self.v.seleccion, "X:")
        self.assertIn("Usuarios", self.textos())
        self.v._ir(["Games"])
        self.assertIn("Disco X: › Games", self.textos())
        self.assertIn("Uno", self.textos())
        self.v.pintar({**self.datos, "arboles": {"X:": nodo("X:", 40)}})  # la carpeta ya no está
        self.assertEqual(self.v.ruta, [])

    def test_nada_marcado_y_pregunta_antes_de_borrar(self):
        self.v.pintar(self.datos)
        self.v._elegir("revisar")
        self.assertIn("Nada marcado", self.textos())
        self.v._borrar()
        self.app._discos_liberar.assert_not_called()
        self.v._marcar("a")
        self.v._borrar()
        self.app._discos_liberar.assert_not_called()  # primero pregunta y dice qué no se recupera
        self.assertIn("No se va a poder recuperar: Biblioteca vieja.", self.textos())
        self.v._marcar("b")  # cambió lo marcado: vuelve a preguntar
        self.assertFalse(self.v.confirmando)
        self.v._borrar()
        self.v._borrar()
        self.app._discos_liberar.assert_called_once_with(self.revisar)

    def test_las_sugerencias_de_antes_quedan_hasta_que_llegan_las_nuevas(self):
        self.v.pintar(self.datos)
        self.v.pintar({**self.datos, "revisar": None})
        self.assertEqual(self.v.datos["revisar"], self.revisar)
        self.v._marcar("a")
        self.v.pintar({**self.datos, "revisar": self.revisar[1:]})
        self.assertEqual(self.v.marcadas, set())


if __name__ == "__main__":
    unittest.main()
