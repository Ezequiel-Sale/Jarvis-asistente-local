"""Campana de notificaciones (2026-12-07): bandeja, contador, caja y avisos de cámaras."""

import io
import json
import tempfile
import tkinter as tk
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import jarvis_notificaciones as N


def _jpeg() -> bytes:
    from PIL import Image

    salida = io.BytesIO()
    Image.new("RGB", (64, 48), (40, 90, 140)).save(salida, "JPEG")
    return salida.getvalue()


class BandejaTests(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.archivo = Path(carpeta.name) / "notificaciones.json"

    def test_contador_leidas_y_guardado_sin_fotos(self):
        cambios = []
        bandeja = N.Bandeja(self.archivo, al_cambiar=lambda: cambios.append(1))
        bandeja.agregar("Detecté una persona en la cámara del frente.", imagen=b"jpeg")
        bandeja.agregar("La cámara del salón dejó de responder.", alarma=True)
        self.assertEqual(bandeja.no_leidas, 2)
        self.assertEqual([n.texto for n in bandeja.lista()][0], "La cámara del salón dejó de responder.")
        nuevas = bandeja.marcar_leidas()
        self.assertEqual(len(nuevas), 2)
        self.assertEqual(bandeja.no_leidas, 0)
        self.assertEqual(bandeja.marcar_leidas(), set())  # sin nuevas no guarda ni avisa
        self.assertEqual(len(cambios), 3)
        guardado = json.loads(self.archivo.read_text(encoding="utf-8"))
        self.assertNotIn("imagen", guardado[0])
        otra = N.Bandeja(self.archivo)
        self.assertEqual([(n.texto, n.alarma, n.leida) for n in otra.lista()][0],
                         ("La cámara del salón dejó de responder.", True, True))
        # La foto sobrevive a reiniciar Jarvis (va en notificaciones_fotos/<id>.jpg).
        self.assertEqual([n.imagen for n in otra.lista()], [None, b"jpeg"])
        otra.borrar_todas()
        self.assertEqual(list((self.archivo.parent / N.CARPETA_FOTOS).glob("*.jpg")), [])
        self.assertEqual(otra.agregar("x").id, 3)

    def test_maximo_fotos_en_memoria_y_borrar(self):
        bandeja = N.Bandeja(None)
        for i in range(N.MAXIMO + 5):
            bandeja.agregar(f"aviso {i}", imagen=b"j")
        lista = bandeja.lista()
        self.assertEqual(len(lista), N.MAXIMO)
        self.assertEqual(sum(1 for n in lista if n.imagen), N.FOTOS_EN_MEMORIA)
        self.assertIsNotNone(lista[0].imagen)
        bandeja.borrar_todas()
        self.assertEqual((bandeja.lista(), bandeja.no_leidas), ([], 0))

    def test_solo_quedan_en_disco_las_ultimas_fotos(self):
        bandeja = N.Bandeja(self.archivo)
        for i in range(N.FOTOS_EN_MEMORIA + 3):
            bandeja.agregar(f"aviso {i}", imagen=b"j")
        self.assertEqual(len(list((self.archivo.parent / N.CARPETA_FOTOS).glob("*.jpg"))), N.FOTOS_EN_MEMORIA)

    def test_archivo_roto(self):
        self.archivo.write_text("{roto", encoding="utf-8")
        self.assertEqual(N.Bandeja(self.archivo).lista(), [])

    def test_hora(self):
        ahora = datetime(2026, 12, 7, 15, 0).timestamp()
        self.assertEqual(N.hora(datetime(2026, 12, 7, 14, 22).timestamp(), ahora), "hoy 14:22")
        self.assertEqual(N.hora(datetime(2026, 12, 6, 9, 5).timestamp(), ahora), "ayer 09:05")
        self.assertEqual(N.hora(datetime(2026, 12, 4, 18, 30).timestamp(), ahora), "04/12 18:30")


class CampanaTests(unittest.TestCase):
    def setUp(self):
        import jarvis_ui_notificaciones as U

        self.U = U
        self.root = tk.Tk()
        self.root.geometry("900x700")
        self.addCleanup(self.root.destroy)
        self.bandeja = N.Bandeja(None)
        campanas = []
        self.app = SimpleNamespace(root=self.root, _caja_notificaciones=None,
                                   _bandeja_notificaciones=lambda: self.bandeja,
                                   _registrar_campana=campanas.append)
        self.bandeja.al_cambiar = lambda: [c.pintar() for c in campanas]
        cabecera = tk.Frame(self.root)
        cabecera.pack(fill="x")
        self.campana = U.Campana(cabecera, self.app, escala=1.0).pack(side="right")
        self.otra = U.Campana(cabecera, self.app, escala=1.0).pack(side="left")
        self.root.update()

    def test_contador_en_todas_las_campanas_y_al_abrir_se_reinicia(self):
        self.assertFalse(self.campana.contador.winfo_ismapped())
        for i in range(12):
            self.bandeja.agregar(f"aviso {i}", imagen=_jpeg() if i == 11 else None)
        self.root.update()
        self.assertEqual(self.campana.contador.cget("text"), "9+")
        self.assertEqual(self.otra.contador.cget("text"), "9+")
        self.campana.boton.invoke()
        self.root.update()
        caja = self.app._caja_notificaciones
        self.assertTrue(caja.abierta)
        self.assertEqual(self.bandeja.no_leidas, 0)
        self.assertFalse(self.campana.contador.winfo_ismapped())
        self.assertFalse(self.otra.contador.winfo_ismapped())
        self.assertEqual(len(caja._fotos), 1)  # la miniatura de la foto
        textos = [w.cget("text") for w in _todos(caja.marco) if isinstance(w, tk.Label)]
        self.assertIn("aviso 11", textos)
        self.assertIn("NOTIFICACIONES", textos)

    def test_se_cierra_con_la_campana_o_con_un_clic_afuera(self):
        self.campana.boton.invoke()
        caja = self.app._caja_notificaciones
        caja._clic_afuera(SimpleNamespace(widget=self.campana.boton))  # el clic en la campana no la cierra…
        self.assertTrue(caja.abierta)
        self.campana.boton.invoke()  # …la cierra su propio botón
        self.assertFalse(caja.abierta)
        self.campana.boton.invoke()
        caja = self.app._caja_notificaciones
        caja._clic_afuera(SimpleNamespace(widget=self.root))
        self.assertFalse(caja.abierta)
        self.assertIsNone(self.app._caja_notificaciones)

    def test_vacia_y_borrar_todo(self):
        self.campana.boton.invoke()
        textos = [w.cget("text") for w in _todos(self.app._caja_notificaciones.marco) if isinstance(w, tk.Label)]
        self.assertTrue(any("No hay notificaciones" in x for x in textos))
        self.app._caja_notificaciones.cerrar()
        self.bandeja.agregar("algo")
        self.campana.boton.invoke()
        self.app._caja_notificaciones._borrar_todo()
        self.assertEqual(self.bandeja.lista(), [])

    def test_sin_bandeja_de_la_app(self):
        app = SimpleNamespace(root=self.root, _bandeja_notificaciones=lambda: None, _registrar_campana=lambda c: None)
        campana = self.U.Campana(self.root, app, escala=1.0)
        self.assertEqual(self.U.bandeja_de(app).no_leidas, 0)
        campana.pintar()

    def test_la_foto_se_agranda_con_la_ventana(self):
        # 2026-12-10: al agrandar la ventana de la foto, la foto quedaba del mismo tamaño.
        self.bandeja.agregar("foto", imagen=_jpeg())
        self.campana.boton.invoke()
        self.app._caja_notificaciones._ver_foto(_jpeg(), "La cámara del frente dio alarma.")
        self.root.update()
        ventana = next(w for w in self.root.winfo_children() if isinstance(w, tk.Toplevel))
        self.addCleanup(ventana.destroy)
        etiqueta = next(w for w in ventana.winfo_children() if isinstance(w, tk.Label) and w.cget("cursor") == "hand2")

        def medir(geometria: str) -> int:
            ventana.geometry(geometria)
            self.root.update()
            self.root.after(120)
            self.root.update()
            return etiqueta.image.width()

        antes = medir("400x400")
        self.assertLessEqual(antes, 400)
        self.assertGreater(medir("1000x900"), antes)
        self.assertGreater(etiqueta.image.width(), antes)
        self.assertAlmostEqual(etiqueta.image.width() / etiqueta.image.height(), 64 / 48, places=1)

    def test_medida_sin_deformar(self):
        self.assertEqual(self.U.medida_foto((640, 720), 1280, 900), (800, 900))
        self.assertEqual(self.U.medida_foto((640, 720), 1280, 900, agrandar=False), (640, 720))
        self.assertEqual(self.U.medida_foto((640, 720), 320, 900), (320, 360))


def _todos(widget):
    for hijo in widget.winfo_children():
        yield hijo
        yield from _todos(hijo)


class AvisosTests(unittest.TestCase):
    def _host(self, jugando=False):
        from jarvis_app import JarvisApp

        host = Mock()
        host._game_quiet = jugando
        host._quiet_backlog = []
        host.audio_enabled = False
        host._announce = lambda *a, **k: JarvisApp._announce(host, *a, **k)
        return host, JarvisApp

    def test_los_avisos_de_camara_van_a_la_campana_y_no_al_chat(self):
        host, JarvisApp = self._host()
        JarvisApp._avisar_camara(host, "Detecté una persona en la cámara del frente.", b"foto")
        host._a_la_campana.assert_called_once_with("Detecté una persona en la cámara del frente.", "info", b"foto")
        host._add_message.assert_not_called()

    def test_jugando_igual_llega_a_la_campana_y_al_celular(self):
        host, JarvisApp = self._host(jugando=True)
        JarvisApp._avisar_camara(host, "Detecté una persona.", None)
        host._a_la_campana.assert_called_once_with("Detecté una persona.", "info", None)
        host._quiet_message.assert_not_called()
        self.assertEqual(host._quiet_backlog, ["Detecté una persona."])

    def test_a_la_campana_avisa_al_celular(self):
        from jarvis_ui_notificaciones import NotificacionesMixin

        host = Mock()
        bandeja = N.Bandeja(None)
        host._bandeja_notificaciones.return_value = bandeja
        NotificacionesMixin._a_la_campana(host, "Cámara caída.", "alarm", None)
        self.assertTrue(bandeja.lista()[0].alarma)
        host._notify_mobile.assert_called_once_with("assistant", "Cámara caída.", "alarm", None, camara=True)

    def test_otros_avisos_siguen_en_el_chat(self):
        host, JarvisApp = self._host()
        JarvisApp._announce(host, "Disco casi lleno.")
        host._add_message.assert_called_once()
        host._a_la_campana.assert_not_called()


class CelularTests(unittest.TestCase):
    """La vista de detecciones de la app: /api/notifications… y el evento del contador (2026-12-07)."""

    def setUp(self):
        import queue

        import jarvis_mobile as m
        from test_movil import _pedir, _vincular

        self.bandeja = N.Bandeja(None)
        self.leidas = Mock(side_effect=self.bandeja.marcar_leidas)
        guardado = {}
        self.servidor = m.ServidorMovil(queue.Queue(), m.Vinculacion(guardado.get, guardado.__setitem__),
                                        notificaciones=(lambda: self.bandeja, self.leidas))
        token = _vincular(self.servidor)
        self.pedir = lambda metodo, ruta, cuerpo=None, token=token: _pedir(self.servidor, metodo, ruta, cuerpo, token)

    def test_lista_foto_y_leidas(self):
        self.bandeja.agregar("Detecté una persona en la cámara del frente.", imagen=b"JPEG")
        self.bandeja.agregar("La cámara del salón dejó de responder.", alarma=True)
        estado, datos = self.pedir("GET", "/api/notifications")
        self.assertEqual((estado, datos["unread"]), (200, 2))
        self.assertEqual([(i["id"], i["alarm"], i["image"]) for i in datos["items"]], [(2, True, False), (1, False, True)])
        self.assertEqual(self.pedir("GET", "/api/notifications/image?id=1"), (200, b"JPEG"))
        self.assertEqual(self.pedir("GET", "/api/notifications/image?id=2")[0], 404)
        self.assertEqual(self.pedir("POST", "/api/notifications/read", {})[0], 200)
        self.leidas.assert_called_once()
        self.assertEqual(self.pedir("GET", "/api/notifications")[1]["unread"], 0)
        self.assertEqual(self.pedir("GET", "/api/notifications", token=None)[0], 401)

    def test_avisos_de_camara_y_contador(self):
        self.servidor.mensaje("assistant", "Detecté una persona.", "info", camara=True)
        self.servidor.mensaje("assistant", "Hola.")
        self.servidor.contador_notificaciones(3)
        self.servidor.contador_notificaciones(4)
        eventos = self.servidor.registro.desde(-1)
        self.assertEqual([e.get("camera") for e in eventos if e["type"] == "assistant"], [True, None])
        self.assertEqual([e["unread"] for e in eventos if e["type"] == "notifications"], [4])  # solo el último


if __name__ == "__main__":
    unittest.main()
