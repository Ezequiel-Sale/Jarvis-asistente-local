"""La vista PROGRAMAS en tarjetas (2026-12-31): que nada se corte ni se pise, sus íconos y lo que recuerda. Los clics, en
test_clics_ventana."""

import struct
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import jarvis_iconos_programas as i
import jarvis_ui_programas as p
import jarvis_winget as w

AVISO = ("Se descargan las versiones nuevas de winget y aceptás sus licencias; cerrá esos programas antes. Para OBS, reinicia unos segundos la "
         "IA (Ollama), que tiene tomado un archivo suyo.")
LISTA = [("Git", "Git.Git", "2.56.1", "2.56.1.2"), ("Docker Desktop", "Docker.DockerDesktop", "4.102.0", "4.103.0"),
         ("Microsoft Visual C++ v14 Redistributable (x64) - 14.50.35719", "Microsoft.VCRedist.2015+.x64", "14.50.35719.0", "14.51.36231.0"),
         ("OBS Studio", "OBSProject.OBSStudio", "33.0.3", "33.1.0"), ("Programa sin versión", "X.Y", "", "2.0"),
         ("Logitech G HUB", "Logitech.GHUB", "2026.7.1032458", "2026.8.1050084"), ("Otro", "Otro.Otro", "Unknown", "1.2.3.4-beta.5")]
INICIO = [("Steam", True), ("nefarius_VirtualPad_Updater", False), ("IDMan", True), ("SecurityHealth", False), ("Docker Desktop", True), ("OneDrive", False)]


class DatosTests(unittest.TestCase):
    def test_lo_que_cambia_de_la_version(self):
        for antes, ahora, espera in (("4.102.0", "4.103.0", ("4.", "103.0")), ("2.56.1", "2.56.1.2", ("2.56.1.", "2")), ("9.9.5", "9.9.6", ("9.9.", "6")),
                                     ("", "2.0", ("", "2.0")), ("1", "2", ("", "2")), ("1.0", "1.0", ("1.0", ""))):
            self.assertEqual(p.partir_version(antes, ahora), espera)
            self.assertEqual("".join(p.partir_version(antes, ahora)), ahora)

    def test_lo_ultimo_que_se_actualizo(self):
        guardado = {}
        with patch("jarvis_core.obtener_preferencia", side_effect=guardado.get), patch("jarvis_core.guardar_preferencia", side_effect=guardado.__setitem__):
            self.assertEqual(p.recientes(), [])
            for n in range(9):
                p.anotar(f"Programa {n}", "1", "2")
            p.anotar("Programa 5", "2", "3")
            self.assertEqual(p.recientes()[0], ("Programa 5", "2", "3"))
            self.assertEqual(len(p.recientes()), p.CUANTOS_RECIENTES)
            self.assertEqual(len({r[0] for r in p.recientes()}), p.CUANTOS_RECIENTES)
            guardado[p.RECIENTES] = "roto"
            self.assertEqual(p.recientes(), [])

    def test_buscar_para_instalar(self):
        P = w.Paquete
        salida = [P("VLC Nightly", "VideoLAN.VLC.Nightly", "4", ""), P("Algo para VLC", "Algo.VLC", "1", ""), P("VLC media player", "VideoLAN.VLC", "3", "", "Moniker: vlc"), P("VLC Skin", "Skin", "1", "")]
        with patch.object(w, "buscar", return_value=salida), patch.object(i, "instalados", return_value=[{"nombre": "VLC media player", "icono": "", "carpeta": ""}]):
            datos = p.buscar_para_instalar("VLC")
        self.assertEqual([(r[1], r[3]) for r in datos["resultados"]], [("VideoLAN.VLC", True), ("Skin", False), ("Algo.VLC", False), ("VideoLAN.VLC.Nightly", False)])

    def test_las_frases_que_sugiere_se_entienden(self):
        import jarvis_ajustes

        for frase in p.FRASES:
            self.assertIsNotNone(w.detectar(frase) or jarvis_ajustes.detectar(frase), frase)


class IconosTests(unittest.TestCase):
    def test_los_nombres(self):
        for largo, corto in (("CrystalDiskInfo 9.9.5", "CrystalDiskInfo"), ("Grok Build (User)", "Grok Build"), ("7-Zip 25.01 (x64)", "7-Zip"), ("Notepad++ (64-bit x64)", "Notepad++"),
                             ("Git", "Git"), ("Ollama version 0.40.26", "Ollama"), ("OBS Studio", "OBS Studio")):
            self.assertEqual(i.sin_version(largo), corto)
        self.assertEqual([i.nombre_de_inicio(n) for n in ("IDMan", "nefarius_HidHide_Updater", "Steam", "Docker Desktop")],
                         ["Internet Download Manager", "HidHide (actualizador)", "Steam", "Docker Desktop"])

    def test_el_instalado_que_corresponde(self):
        lista = [{"nombre": n, "icono": "", "carpeta": ""} for n in ("GitHub Desktop", "Git", "Ollama version 0.40.26", "Git LFS version 3.7")]
        self.assertEqual(i.buscar_instalado("Git", lista)["nombre"], "Git")
        self.assertEqual(i.buscar_instalado("Ollama", lista, exacto=True)["nombre"], "Ollama version 0.40.26")
        self.assertIsNone(i.buscar_instalado("Git LFS", [lista[1]], exacto=True))
        self.assertIsNone(i.buscar_instalado("GitHub CLI", lista))

    def test_el_ejecutable_de_un_comando(self):
        self.assertEqual(i.ejecutable_de(r'"C:\Mis juegos\Steam\steam.exe" -silent'), r"C:\Mis juegos\Steam\steam.exe")
        self.assertEqual(i.ejecutable_de(r"C:\Program Files (x86)\Uno Dos\IDMan.exe /onboot"), r"C:\Program Files (x86)\Uno Dos\IDMan.exe")
        with tempfile.TemporaryDirectory() as carpeta:
            programa = Path(carpeta) / "app-1.2" / "Discord.exe"
            programa.parent.mkdir()
            programa.touch()
            self.assertEqual(i.ejecutable_de(f'"{carpeta}\\Update.exe" --processStart Discord.exe --process-start-args "-x"'), str(programa))

    def test_a_que_apunta_un_acceso_directo(self):
        ruta = r"C:\Programas\Ño\uno.exe"
        base = ruta.encode("mbcs") + b"\0"
        info = struct.pack("<IIIIIII", 28 + len(base), 28, 1, 0, 28, 0, 0) + base
        cabecera = b"L\0\0\0" + bytes(16) + struct.pack("<I", 3) + bytes(0x4C - 24)
        with tempfile.TemporaryDirectory() as carpeta:
            acceso = Path(carpeta) / "Uno.lnk"
            acceso.write_bytes(cabecera + struct.pack("<H", 4) + b"abcd" + info)
            self.assertEqual(i.destino_de_acceso(str(acceso)), ruta)
            acceso.write_bytes(b"no es un acceso")
            self.assertEqual(i.destino_de_acceso(str(acceso)), "")
            self.assertEqual(i.destino_de_acceso(str(acceso) + "x"), "")

    def test_saca_el_icono_de_un_ejecutable(self):
        imagen = i.extraer(r"C:\Windows\explorer.exe")
        self.assertEqual((imagen.size, imagen.mode), ((i.LADO, i.LADO), "RGBA"))
        self.assertIsNone(i.extraer(r"C:\no\existe.exe"))
        self.assertEqual(i.de_inicio([SimpleNamespace(nombre="X", comando=r"C:\no\existe.exe")]), {"X": None})


class VistaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as error:
            raise unittest.SkipTest(f"Sin Tk: {error}")
        cls.root.geometry("710x1010+0+0")
        cls.app = Mock(busy=False)
        pagina = tk.Frame(cls.root)
        pagina.pack(fill="both", expand=True)
        cls.vista = cls.app._vista_programas = p.construir(cls.app, pagina)
        cls.root.update()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    TAMANOS = (710, 936), (690, 560), (950, 820), (1116, 630), (1650, 930), (2310, 1300), (750, 1700), (3500, 1900)  # sin la barra lateral

    def revisar(self, nombre):
        v, c = self.vista, self.vista.lienzo
        for ancho, alto in self.TAMANOS:
            with self.subTest(caso=nombre, ancho=ancho, alto=alto), patch.object(c, "winfo_width", return_value=ancho), \
                    patch.object(c, "winfo_height", return_value=alto), self.assertNoLogs(level="ERROR"):
                v.dibujar_todo()
                largo, zonas = v.H * v.s, list(v.zonas.values())
                for n, z in enumerate(zonas):
                    self.assertTrue(-1 <= z.x and z.x + z.w <= ancho + 1 and z.y + z.h <= largo + 1, z.nombre)
                    for otra in zonas[n + 1:]:
                        pisa = min(z.x + z.w, otra.x + otra.w) - max(z.x, otra.x) > 2 and min(z.y + z.h, otra.y + otra.h) - max(z.y, otra.y) > 2
                        self.assertFalse(pisa, (z.nombre, otra.nombre))
                textos = [(c.itemcget(t, "text"), c.bbox(t)) for t in c.find_withtag("dib") if c.type(t) == "text"]
                for n, (texto, (x0, y0, x1, y1)) in enumerate(textos):
                    self.assertFalse(texto.endswith("…") and texto not in ("…", "En curso…", "Leyendo…", "Revisando…", "Preparando…"), texto)
                    self.assertTrue(-1 <= x0 and x1 <= ancho + 1, texto)
                    for otro, (a0, b0, a1, b1) in textos[n + 1:]:
                        self.assertFalse(min(x1, a1) - max(x0, a0) > 3 and min(y1, b1) - max(y0, b0) > 6 * max(1, v.s), (texto, otro))

    def test_nada_se_corta_ni_se_pisa(self):
        v = self.vista
        datos = {"actualizaciones": LISTA, "inicio": INICIO, "error_winget": "", "recientes": [(n, a, b) for n, _i, a, b in LISTA[:4]]}
        v._cambiar(**vars(p.Estado()))
        self.revisar("leyendo")
        v.poner(datos)
        v.progreso({"paquete": "Docker Desktop", "fase": "descargando", "fraccion": 0.42, "detalle": "210.5 MB de 500.1 MB", "indice": 2, "cantidad": 14})
        v.progreso({"paquete": "Git", "fase": "preparando", "fraccion": None, "detalle": "Preparando…"})
        v.progreso({"paquete": "OBS Studio", "fase": "error", "detalle": "No pude actualizar OBS Studio: lo están usando obs64.exe y ollama.exe. Cerralos y probá de nuevo."})
        v.progreso({"paquete": "VLC media player", "fase": "error", "detalle": "No pude instalar VLC media player: está abierto. Cerralo y probá de nuevo.", "instalar": True})
        self.assertIn("descartar VLC media player", v.zonas or {"descartar VLC media player": 1})
        self.revisar("lista")
        for clave in ("programa Logitech.GHUB", "todo", "programa que ya no está"):
            v.preguntar(clave, "Actualizar algo a la 3.2.1", AVISO, None)
            self.revisar(f"pregunta {clave}")
            self.assertIn("si", v.zonas)
        v.quitar_pregunta(True)
        self.revisar("en curso")
        v._cambiar(busqueda="vlc", resultados=None)
        self.revisar("buscando")
        v.encontrados("vlc", {"resultados": [("VLC media player", "VideoLAN.VLC", "3.0.24", False), ("Git", "Git.Git", "", True), ("Docker Desktop", "Docker.DockerDesktop", "4", False)]})
        v.preguntar("instalar VideoLAN.VLC", "Instalar VLC", AVISO, None)
        self.revisar("instalar")
        v.quitar_pregunta(False)
        v.encontrados("vlc", {"resultados": []})
        self.revisar("sin resultados")
        v.cerrar_busqueda()
        v._cambiar(progresos={}, fallas={})
        v.poner({**datos, "actualizaciones": []})
        self.revisar("al día")
        v.poner({**datos, "actualizaciones": [], "recientes": []})
        self.revisar("al día, sin nada anotado")
        v.poner({**datos, "actualizaciones": [], "error_winget": "[WinError 2] El sistema no puede encontrar el archivo especificado"})
        self.revisar("sin winget")

    def test_lo_que_queda_despues_de_volver_a_leer(self):
        v = self.vista
        v._cambiar(**vars(p.Estado()))
        datos = {"actualizaciones": LISTA, "inicio": INICIO, "error_winget": ""}
        v.poner(datos)
        for nombre, instalar in (("Git", False), ("Otro", False), ("VLC", True)):
            v.progreso({"paquete": nombre, "fase": "error", "detalle": "x", "instalar": instalar})
        v.progreso({"paquete": "OBS Studio", "fase": "terminado", "fraccion": 1.0, "detalle": "Listo"})
        v.poner({**datos, "actualizaciones": LISTA[1:]})  # Git se actualizó por otro lado
        self.assertEqual((set(v.m.fallas), v.m.progresos), ({"Otro", "VLC"}, {}))
        v._descartar("VLC")
        v.poner({"actualizaciones": [], "inicio": [("Steam", False)], "parcial": True})  # solo el inicio
        self.assertEqual((set(v.m.fallas), len(v.m.actualizaciones), v.m.inicio), ({"Otro"}, len(LISTA) - 1, (("Steam", False),)))
        v.poner({"error": "no se pudo"})
        self.assertEqual((v.m.error, v.m.leyendo), ("no se pudo", False))


if __name__ == "__main__":
    unittest.main()
