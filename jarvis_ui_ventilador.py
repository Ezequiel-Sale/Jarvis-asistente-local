"""Un ventilador RGB de PC dibujado y andando: la tarjeta de cada escena de AURA → Luces (2026-12-27, pedido del usuario).

``cuadros`` no usa Tk: recibe los colores del aro de cada escena (los mismos que se les mandan a los ventiladores de
verdad, ``jarvis_ventiladores.Escena.cuadro``) y devuelve una imagen por ventilador. El dibujo se calcula una sola vez por
tamaño, como cuánto aporta cada LED a cada píxel; pintar un cuadro es una multiplicación para todos juntos. Las aspas giran
con ``FASES`` posiciones ya calculadas.

``Ventiladores`` son las tarjetas: solo se pintan las que están a la vista, y no gastan nada con la vista tapada.
"""

from __future__ import annotations

import threading
import time
import tkinter as tk
from functools import lru_cache


LEDS = 16
ASPAS = 7
FASES = 10  # posiciones entre un aspa y la siguiente
ASPAS_POR_SEGUNDO = 2.6
CUADRO_MS = 66
CARGA_MAXIMA = 0.15  # del tiempo del hilo de la ventana: si pintar cuesta más, se hacen menos cuadros
_armando = threading.Lock()


@lru_cache(maxsize=4)
def _dibujo(lado: int):
    """(fijo, luz de cada LED en cada fase de las aspas, brillo del tubo, cuánto es marco)."""
    import numpy as np

    fino = 3
    eje = (np.arange(lado * fino, dtype=np.float32) + 0.5) / (lado * fino) * 2 - 1
    x, y = np.meshgrid(eje, eje)
    radio, angulo = np.hypot(x, y), np.degrees(np.arctan2(x, -y)) % 360  # desde arriba, como un reloj
    borde = 1.5 / (lado * fino) * 2

    def lleno(distancia):  # 1 adentro (distancia negativa), 0 afuera, con el borde suave
        return np.clip(0.5 - distancia / borde, 0, 1)

    def achicar(m):
        return m.reshape(lado, fino, lado, fino).mean(axis=(1, 3)).reshape(-1, 1).astype(np.float32)

    # El marco: un cuadrado de esquinas redondas, un poco más claro arriba, con los cuatro tornillos.
    esquina, medio = 0.17, 0.985
    qx, qy = np.abs(x) - (medio - esquina), np.abs(y) - (medio - esquina)
    marco = lleno(np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - esquina)
    gris = 37 - 9 * y
    tornillo = np.hypot(np.abs(x) - 0.82, np.abs(y) - 0.82)
    gris = np.where(tornillo < 0.1, np.where(tornillo < 0.055, 8, 66), gris)
    # El hueco, los brazos en X y el centro.
    hueco = lleno(radio - 0.93)
    brazo = np.minimum(np.abs(x - y), np.abs(x + y)) / np.sqrt(2)
    brazos = lleno(brazo - 0.06) * (1 - lleno(radio - 0.3)) * lleno(radio - 0.96)
    aro = lleno(radio - 0.9) * (1 - lleno(radio - 0.755)) * (1 - brazos)
    centro = lleno(radio - 0.335) * (1 - lleno(radio - 0.255)) * (1 - brazos)
    tapa = lleno(radio - 0.255)
    zona_aspas = lleno(radio - 0.735) * (1 - lleno(radio - 0.335)) * (1 - brazos)

    gris = gris * (1 - hueco) + 9 * hueco
    gris = gris * (1 - brazos) + (30 - 6 * y + 10 * lleno(brazo - 0.02)) * brazos
    gris = gris * (1 - tapa) + 11 * tapa
    base = achicar(gris * marco) * np.array([1, 1, 1.12], dtype=np.float32)

    # Cuánto de cada LED: pasa de uno a otro sin escalones; en las aspas, la luz llega mezclada de los vecinos. Cambia
    # tan de a poco que alcanza con un valor por píxel.
    eje = (np.arange(lado, dtype=np.float32) + 0.5) / lado * 2 - 1
    px, py = np.meshgrid(eje, eje)
    lugar = (np.degrees(np.arctan2(px, -py)) % 360 / 360 * LEDS).reshape(-1, 1)
    lejos = np.abs((lugar - np.arange(LEDS, dtype=np.float32) + LEDS / 2) % LEDS - LEDS / 2)
    cerca = np.clip(1 - lejos, 0, 1)
    difuso = np.exp(-(lejos / 2.2) ** 2)
    difuso /= difuso.sum(axis=1, keepdims=True)
    tubo = aro * (0.72 + 0.28 * np.cos(np.clip((radio - 0.828) / 0.08, -1, 1) * np.pi / 2))
    resplandor = np.exp(-np.clip(radio - 0.9, 0, None) / 0.07) * (radio > 0.9) * 0.42 * marco * (1 - brazos)
    luz = cerca * achicar(tubo + centro) + difuso * achicar(resplandor + brazos * 0.10 + tapa * 0.05)

    # Las aspas: curvas, cada una con un borde claro que se apaga hacia atrás.
    fases, vuelta = [], 360 / ASPAS
    for fase in range(FASES):
        lugar_aspa = ((angulo - 58 * radio - fase * vuelta / FASES) % vuelta) / vuelta
        sombra = 0.34 + 0.66 * lugar_aspa ** 1.3
        sombra = np.where(lugar_aspa > 0.9, sombra * (1 - (lugar_aspa - 0.9) / 0.1 * 0.75), sombra)
        fases.append((luz + difuso * achicar(zona_aspas * (0.5 + 0.3 * radio) * sombra)).astype(np.float32))
    return base, fases, achicar(aro * np.exp(-((radio - 0.828) / 0.03) ** 2)) * 0.38, achicar(marco)


def cuadros(lado: int, aros: list[list[tuple[int, int, int]]], giro: float, fondo: tuple[int, int, int]) -> list:
    """Una imagen (alto, ancho, 3) por ventilador. ``giro``: cuántas aspas pasaron (la parte entera no importa)."""
    import numpy as np

    base, fases, brillo, marco = _dibujo(lado)
    colores = np.array([[aro[i * len(aro) // LEDS] for i in range(LEDS)] for aro in aros], dtype=np.float32)
    juntos = colores.transpose(1, 0, 2).reshape(LEDS, -1)  # (LED, ventilador × canal)
    pixeles = (fases[int(giro * FASES) % FASES] @ juntos).reshape(lado * lado, len(aros), 3)
    # El centro del tubo de luz se ve casi blanco, según cuánta luz haya.
    pixeles += (pixeles.max(axis=2) * brillo)[:, :, None]
    pixeles += (base + (1 - marco) * np.array(fondo, dtype=np.float32))[:, None, :]
    pixeles = np.minimum(pixeles, 255, out=pixeles).astype(np.uint8)
    return [np.ascontiguousarray(pixeles[:, n]).reshape(lado, lado, 3) for n in range(len(aros))]


class Ventiladores:
    """Las imágenes de los ventiladores, una por lienzo, y su animación. ``colores(clave, ahora)`` da los del aro;
    ``quieto()`` es verdadero cuando no hay que gastar (un juego abierto): quedan parados donde estaban. ``en_cada_paso()``
    se llama antes de pintar, solo con la vista abierta."""

    def __init__(self, marco: tk.Misc, desplazable: tk.Misc, colores, quieto=lambda: False,
                 en_cada_paso=lambda: None) -> None:
        self.en_cada_paso = en_cada_paso
        self.marco, self.desplazable, self.colores, self.quieto = marco, desplazable, colores, quieto
        self.lado = 0
        self.lienzos: dict[str, tk.Canvas] = {}
        self._fotos: dict[str, object] = {}
        self._proximo: str | None = None
        marco.bind("<Destroy>", self._destruido, add="+")

    def agregar(self, clave: str, lienzo: tk.Canvas) -> None:
        lienzo.jarvis_colores_propios = True  # el color real de la escena
        self.lienzos[clave] = lienzo
        lienzo.bind("<Configure>", lambda e: lienzo.coords("ventilador", e.width // 2, e.height // 2), add="+")

    def medir(self, lado: int) -> None:
        """Otro tamaño: se prepara el dibujo en otro hilo (hasta ~0,3 s con la escala de la tele) y después se pinta."""
        if lado == self.lado:
            return
        self.lado = lado
        for lienzo in self.lienzos.values():
            lienzo.configure(height=lado)
        threading.Thread(target=self._preparar, args=(lado,), name="ventiladores-dibujo", daemon=True).start()
        self._programar(20)

    @staticmethod
    def _preparar(lado: int) -> None:
        with _armando:
            _dibujo(lado)

    def _destruido(self, evento) -> None:
        if evento.widget is self.marco and self._proximo is not None:
            self.marco.after_cancel(self._proximo)
            self._proximo = None

    def _programar(self, ms: int) -> None:
        if self._proximo is not None:
            self.marco.after_cancel(self._proximo)
        self._proximo = self.marco.after(ms, self._paso)

    def a_la_vista(self) -> list[str]:
        """Las que se ven: la vista está abierta y la tarjeta no quedó fuera al desplazar."""
        if not self.marco.winfo_viewable():
            return []
        arriba = self.desplazable.winfo_rooty()
        abajo = arriba + self.desplazable.winfo_height()
        vistas = []
        for clave, lienzo in self.lienzos.items():
            y = lienzo.winfo_rooty()
            if y < abajo and y + self.lado > arriba:
                vistas.append(clave)
        return vistas

    def _paso(self) -> None:
        self._proximo = None
        if not self.marco.winfo_exists():
            return
        if _armando.locked():
            self._programar(30)
            return
        if self.marco.winfo_viewable():
            self.en_cada_paso()
        vistas = self.a_la_vista()
        if self.quieto():
            vistas = [clave for clave in vistas if clave not in self._fotos]  # las nuevas, una vez
        if not vistas:
            self._programar(300)
            return
        inicio = time.perf_counter()
        self.pintar(vistas, time.monotonic())
        costo = (time.perf_counter() - inicio) * 1000
        self._programar(max(CUADRO_MS - round(costo), round(costo / CARGA_MAXIMA - costo), 1))

    def pintar(self, claves: list[str], ahora: float) -> None:
        from PIL import Image, ImageTk

        fondo = self.lienzos[claves[0]].cget("bg")
        fondo = tuple(int(fondo[i:i + 2], 16) for i in (1, 3, 5)) if len(fondo) == 7 else (0, 0, 0)
        imagenes = cuadros(self.lado, [self.colores(clave, ahora) for clave in claves], ahora * ASPAS_POR_SEGUNDO, fondo)
        for clave, pixeles in zip(claves, imagenes):
            imagen, foto = Image.fromarray(pixeles), self._fotos.get(clave)
            if foto is not None and foto.width() == self.lado:
                foto.paste(imagen)
                continue
            lienzo = self.lienzos[clave]
            self._fotos[clave] = foto = ImageTk.PhotoImage(imagen, master=lienzo)
            lienzo.delete("ventilador")
            lienzo.create_image(lienzo.winfo_width() // 2, lienzo.winfo_height() // 2, image=foto, tags="ventilador")
