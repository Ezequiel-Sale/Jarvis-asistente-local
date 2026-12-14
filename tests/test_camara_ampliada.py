"""Vista ampliada de una cámara (2026-12-14, opción A del lienzo): cruz redonda, barra de detecciones,
miniaturas de las otras cámaras y posiciones guardadas. Sin cámaras, red ni Frigate reales."""

import tkinter as tk
import types
import unittest
from unittest import mock

import jarvis_camaras
import jarvis_iconos
import jarvis_theme as t
import jarvis_ui_camaras as u


class FuncionesTests(unittest.TestCase):
    def test_direccion_de_la_cruz(self):
        self.assertEqual(u.direccion_cruz(0, -30), "arriba")
        self.assertEqual(u.direccion_cruz(0, 30), "abajo")
        self.assertEqual(u.direccion_cruz(-30, 5), "izquierda")
        self.assertEqual(u.direccion_cruz(30, -5), "derecha")

    def test_marcas_de_detecciones(self):
        eventos = [
            {"label": "person", "start_time": 1000, "end_time": 1360},
            {"label": "car", "start_time": 2800, "end_time": None},  # sigue pasando: hasta el final
            {"label": "person", "start_time": 500, "end_time": 1100},  # empezó antes de la ventana
        ]
        marcas = u.marcas_detecciones(eventos, 1000, 4600)
        self.assertEqual(marcas[0], (0.0, 0.1, "persona"))
        self.assertEqual(marcas[1], (0.5, 1.0, "auto"))
        self.assertEqual(marcas[2][0], 0.0)

    def test_colores(self):
        self.assertEqual(u.color_deteccion("persona"), t.VIOLET)
        self.assertEqual(u.color_deteccion("auto"), t.CYAN)
        self.assertEqual(u.color_deteccion("perro"), u.COLOR_ANIMAL)

    def test_nombre_de_posicion_nueva(self):
        self.assertEqual(u.nombre_posicion_nueva([]), "Posición 1")
        self.assertEqual(u.nombre_posicion_nueva(["Posición 1", "Portón", "Posición 3"]), "Posición 2")

    def test_iconos_nuevos(self):
        for nombre in ("luz", "foto", "lentes", "sirena"):
            imagen = jarvis_iconos.imagen(nombre, "#3D8BFF", 20)
            self.assertEqual(imagen.size, (20, 20))
            self.assertGreater(sum(imagen.getchannel("A").histogram()[1:]), 20, nombre)

    def test_central_guarda_posicion_y_relee(self):
        central = jarvis_camaras.Central([{"ip": "10.0.0.1", "nombre": "A"}])
        cliente = mock.Mock()
        cliente.list.return_value = [("1", "Posición 1")]
        with mock.patch("jarvis_cam_ptz.PtzPresetClient", return_value=cliente):
            lista = central.guardar_preset(central.camaras[0], "Posición 1")
        cliente.save.assert_called_once_with("Posición 1")
        self.assertEqual(lista, [("1", "Posición 1")])


class ZoomTests(unittest.TestCase):
    def test_recorte_del_zoom(self):
        import numpy as np
        from jarvis_cam_video import zoom_center, zoom_frame

        cuadro = np.arange(100 * 200).reshape(100, 200)
        self.assertIs(zoom_frame(cuadro, 1.0, 0.5, 0.5), cuadro)
        recorte = zoom_frame(cuadro, 2.0, 0.5, 0.5)
        self.assertEqual(recorte.shape, (50, 100))
        self.assertEqual(recorte[0, 0], cuadro[25, 50])
        esquina = zoom_frame(cuadro, 2.0, 0.0, 1.0)  # el centro se corre para no salirse del cuadro
        self.assertEqual(esquina[0, 0], cuadro[50, 0])
        self.assertEqual(zoom_center(4.0, 0.0, 1.0), (0.125, 0.875))

    def test_punto_bajo_el_mouse(self):
        # Cuadro 1600×900 en un video de 800×600: bandas de 75 px arriba y abajo.
        self.assertEqual(u.punto_en_cuadro(400, 300, 800, 600, (1600, 900), u.SIN_ZOOM), (0.5, 0.5))
        self.assertEqual(u.punto_en_cuadro(0, 75, 800, 600, (1600, 900), u.SIN_ZOOM), (0.0, 0.0))
        # Con zoom 2× centrado en (0.25, 0.25), el centro del video es ese punto.
        x, y = u.punto_en_cuadro(400, 300, 800, 600, (1600, 900), (2.0, 0.25, 0.25))
        self.assertAlmostEqual(x, 0.25)
        self.assertAlmostEqual(y, 0.25)

    def test_rueda_deja_quieto_el_punto(self):
        zoom = u.zoom_con_rueda(u.SIN_ZOOM, (0.5, 0.5), acercar=True)
        self.assertEqual(zoom, (u.PASO_RUEDA, 0.5, 0.5))
        self.assertEqual(u.zoom_con_rueda((1.2, 0.5, 0.5), (0.5, 0.5), acercar=False), u.SIN_ZOOM)
        factor = u.ZOOM_MAXIMO
        for _ in range(3):
            factor = u.zoom_con_rueda((factor, 0.5, 0.5), (0.5, 0.5), acercar=True)[0]
        self.assertEqual(factor, u.ZOOM_MAXIMO)
        # El punto bajo el mouse queda en el mismo lugar de la pantalla: (p - c) * factor se mantiene.
        f2, cx, cy = u.zoom_con_rueda((2.0, 0.5, 0.5), (0.6, 0.55), acercar=True)
        self.assertAlmostEqual((0.6 - cx) * f2, (0.6 - 0.5) * 2.0)


class _Worker:
    phase = types.SimpleNamespace(value="live")
    quality = "main"
    retry_in_seconds = None
    zoom = (1.0, 0.5, 0.5)
    source_size = (1600, 900)

    def set_target_size(self, ancho, alto):
        pass

    def latest_frame(self):
        return None, 0


class _Central:
    def __init__(self):
        self.camaras = [{"ip": "1", "nombre": "Geotek 77"}, {"ip": "2", "nombre": "Cámara 91"}]
        self.estados = {c["ip"]: jarvis_camaras.EstadoCamara(c) for c in self.camaras}
        self.ptz_ = mock.Mock()
        self.calidades = {}

    def estado(self, camara):
        return self.estados[camara["ip"]]

    def video(self, camara, calidad="sub"):
        self.calidades[camara["ip"]] = calidad
        self.workers = getattr(self, "workers", {})
        return self.workers.setdefault(camara["ip"], _Worker())

    def transmitiendo(self):
        return None

    def ptz(self, camara):
        return self.ptz_

    def presets(self, camara):
        return []


class AmpliadaTests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Sin Tk: {error}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        import jarvis_iconos as ic

        self.central = _Central()
        iconos = ic.Iconos(self.root)
        app = types.SimpleNamespace(
            _camaras=lambda: self.central, _iconos=lambda: iconos, _tam_icono=lambda base: base, root=self.root,
            _ui_button=lambda padre, texto, comando, fg=None: tk.Button(padre, text=texto, command=comando))
        self.vista = mock.Mock()
        self.vista.app = app
        self.vista.en_hilo = lambda trabajo, hecho: hecho(trabajo())

    def _ampliada(self):
        ampliada = u.Ampliada(self.vista, self.root, self.central.camaras[0])
        ampliada.marco.pack(fill="both", expand=True)
        self.root.geometry("1200x800")
        self.root.deiconify()
        self.root.update()
        return ampliada

    def test_arma_y_actualiza(self):
        ampliada = self._ampliada()
        ampliada.actualizar()
        self.assertEqual(self.central.calidades, {"1": "main", "2": "sub"})  # la grande en HD, la otra en SD
        self.assertEqual(len(ampliada.miniaturas), 1)
        self.assertIsInstance(ampliada._detecciones, RuntimeError)  # sin Frigate
        self.assertIn("no hay posiciones", ampliada.presets.winfo_children()[0].cget("text"))
        self.assertTrue(str(ampliada._botones["sirena"].cget("image")))

    def test_ventana_angosta_no_se_pisan(self):
        ampliada = self._ampliada()
        self.root.geometry("560x800")
        self.root.update()
        ampliada._acomodar_lateral()
        self.root.update()
        ampliada._acomodar_encima()
        self.root.update()
        self.assertEqual(ampliada._ancho_lateral, 210)
        self.assertEqual(ampliada._volver.cget("text"), u.VOLVER_CORTO)
        barra, lienzo = ampliada._barra, ampliada.pantalla.lienzo
        self.assertLessEqual(barra.winfo_x() + barra.winfo_width(), lienzo.winfo_width())
        self.assertIs(ampliada.cruz.master, ampliada._lateral)  # la cruz va en la columna, no sobre el video
        self.assertTrue(ampliada.cruz.winfo_ismapped())
        self.root.geometry("1600x900")
        self.root.update()
        ampliada._acomodar_lateral()
        self.root.update()
        ampliada._acomodar_encima()
        self.root.update()
        self.assertEqual(ampliada._volver.cget("text"), u.VOLVER_LARGO)
        self.assertAlmostEqual(barra.winfo_x(), (lienzo.winfo_width() - barra.winfo_reqwidth()) // 2, delta=2)  # centrada

    def test_doble_clic_acerca_y_vuelve(self):
        ampliada = self._ampliada()
        ampliada.actualizar()
        video = ampliada.pantalla.video
        evento = types.SimpleNamespace(x=video.winfo_width() // 2, y=video.winfo_height() // 2)
        ampliada._doble_clic(evento)
        self.assertEqual(ampliada.zoom[0], u.ZOOM_DOBLE_CLIC)
        ampliada.actualizar()
        self.assertEqual(self.central.workers["1"].zoom, ampliada.zoom)  # la grande recibe el zoom
        self.assertEqual(self.central.workers["2"].zoom, u.SIN_ZOOM)  # la miniatura no
        self.assertIn("ZOOM 2,5×", ampliada.pastilla.cget("text"))
        ampliada._arrastre = (evento.x, evento.y)
        ampliada._arrastrar(types.SimpleNamespace(x=evento.x - 40, y=evento.y))
        self.assertGreater(ampliada.zoom[1], 0.5)  # arrastrar a la izquierda muestra lo de la derecha
        ampliada._doble_clic(evento)
        self.assertEqual(ampliada.zoom, u.SIN_ZOOM)

    def test_cruz_mueve_y_frena(self):
        ampliada = self._ampliada()
        lado = int(ampliada.cruz.cget("width"))
        ampliada._apretar_cruz(types.SimpleNamespace(x=lado / 2, y=lado * 0.1))
        self.central.ptz_.mover.assert_called_once_with("arriba")
        ampliada._soltar_cruz()
        self.central.ptz_.parar.assert_called_once()
        ampliada._apretar_cruz(types.SimpleNamespace(x=lado / 2, y=lado / 2))  # el centro frena
        self.assertEqual(self.central.ptz_.parar.call_count, 2)

    def test_sirena_pide_dos_clics(self):
        ampliada = self._ampliada()
        self.central.sirena = mock.Mock(return_value="Sirena.")
        ampliada._sirena()
        self.central.sirena.assert_not_called()
        ampliada.actualizar()
        self.assertIn("SEGURO", ampliada.pista.cget("text"))
        ampliada._sirena()
        self.central.sirena.assert_called_once()

    def test_miniatura_amplia_otra_camara(self):
        ampliada = self._ampliada()
        ampliada.miniaturas[0].pantalla.video.event_generate("<Button-1>")
        self.vista.ampliar.assert_called_once_with(self.central.camaras[1])

    def test_detecciones_dibujan_marcas(self):
        ampliada = self._ampliada()
        ampliada._detecciones = (0.0, 3600.0, [{"label": "person", "start_time": 1800, "end_time": 1900}])
        ampliada._det_version += 1
        ampliada._det_cuando = 1e18  # no volver a leer
        self.root.update_idletasks()
        ampliada._dibujar_detecciones()
        rectangulos = ampliada.barra_det.find_withtag("all")
        self.assertGreaterEqual(len(rectangulos), 2)  # la marca y la línea de «ahora»
        self.assertIn("1 ·", ampliada.det_estado.cget("text"))


if __name__ == "__main__":
    unittest.main()
