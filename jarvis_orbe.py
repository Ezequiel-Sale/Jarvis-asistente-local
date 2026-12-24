"""El orbe de la barra lateral y de la ventana compacta (sacado de ``jarvis_ui.py`` el 2026-12-14, pedido del
usuario): ``OrbeMixin`` lo dibuja (``_draw_orb``, cada 40 ms con ``_animate_orb``), atiende el clic y muestra el
estado (``_update_orb_mode``: escuchando, procesando o en reposo). ``JarvisUIMixin`` hereda de él. Los lienzos
(``orb_canvas``, ``compact_canvas``) los arma ``jarvis_ui`` con la barra lateral y el modo compacto.

Reacciona a la voz (2026-12-14, pedido del usuario: «así como está no sé si me escucha o no»).

``DetectorPalabraActivacion.nivel`` (0 a 1, ``jarvis_wakeword.nivel_voz``) da cuánta voz hay en el último bloque
del micrófono de la escucha. Al hablar, el orbe crece un poco y las marcas del anillo se encienden desde arriba
hacia los dos lados, como un vúmetro: si no se mueve, el micrófono no está recibiendo la voz.

Orbe chico de Inicio (2026-12-15, junto a «J.A.R.V.I.S.»): el lienzo de Tk no suaviza, y en 52 px el orbe se veía
pixelado. ``imagen_orbe_mini`` lo dibuja con Pillow a 4 veces el tamaño y lo reduce con suavizado, con menos
piezas (borde, 24 marcas, dos arcos y el núcleo); ``_draw_orb_mini`` lo pega en ``home_orb_canvas``.
"""

from __future__ import annotations

import math
import time
import tkinter as tk

from PIL import Image, ImageDraw

import jarvis_theme
from jarvis_theme import (
    CYAN, MUTED, ORB_ARC_B, ORB_ARC_C, ORB_ARC_IDLE, ORB_BRIGHT, ORB_BRIGHT_ALT, ORB_CORE, ORB_CORE_LINE, ORB_IDLE, ORB_RING_A, ORB_RING_B, ORB_RING_C, ORB_RING_D, ORB_TICK, TEXT, VIOLET,
)

UMBRAL_ENCENDIDO = 0.02
SOBREMUESTREO = 4  # el mini se dibuja 4 veces más grande y se reduce: bordes suaves
MARCAS_MINI = 24


def orbe_voz(anterior: float, nivel: float) -> float:
    """El nivel que se dibuja: sube de golpe con la voz y baja suave (25 cuadros por segundo)."""
    valor = max(nivel, anterior * 0.82)
    return round(valor, 3) if valor > 0.01 else 0.0


def marca_encendida(indice: int, voz: float, marcas: int = 72) -> bool:
    """¿La marca ``indice`` del anillo va encendida? Desde arriba hacia los dos lados; con todo el nivel, el
    anillo entero."""
    if voz <= UMBRAL_ENCENDIDO:
        return False
    grados = (indice * 360 / marcas - 270) % 360  # 270° es arriba en el lienzo (y crece hacia abajo)
    return min(grados, 360 - grados) <= 180 * voz


def _rgb(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    if len(color) == 3:
        color = "".join(c * 2 for c in color)
    try:
        return int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)
    except ValueError:
        return 0, 0, 0


def _mezcla(color: str, fondo: str, cuanto: float) -> tuple[int, int, int]:
    """``color`` con ``cuanto`` de opacidad sobre ``fondo`` (para brillos tenues sin canal alfa)."""
    a, b = _rgb(color), _rgb(fondo)
    return tuple(round(x * cuanto + y * (1 - cuanto)) for x, y in zip(a, b))


def imagen_orbe_mini(lado: int, fase: float, voz: float, modo: str, fondo: str) -> Image.Image:
    """El orbe chico, nítido: dibujado a ``SOBREMUESTREO`` veces y reducido con suavizado (Tk no suaviza).
    Mismos colores y gestos que el grande: arcos que giran, marcas que se encienden desde arriba con la voz y
    el núcleo del tema (hexagonal en «Nébula»)."""
    s = SOBREMUESTREO
    grande = lado * s
    imagen = Image.new("RGB", (grande, grande), _rgb(fondo))
    dibujo = ImageDraw.Draw(imagen)
    c = grande / 2
    activo = modo == "listening"
    procesando = modo == "processing"
    acento = VIOLET if procesando else CYAN
    radio = grande * 0.46 * (1 + voz * 0.04)

    def circulo(r: float, **kwargs) -> None:
        dibujo.ellipse((c - r, c - r, c + r, c + r), **kwargs)

    # Halo tenue y borde fino en el acento.
    circulo(radio, fill=_mezcla(acento, fondo, 0.10 + 0.12 * voz))
    circulo(radio, outline=_mezcla(acento, fondo, 0.85), width=max(1, round(s * 1.1)))

    # Marcas: apagadas en un tono medio; con voz se encienden desde arriba y se alargan.
    for indice in range(MARCAS_MINI):
        angulo = math.radians(indice * 360 / MARCAS_MINI - 90 + fase * (0.22 if activo else 0.04))
        encendida = marca_encendida(indice, voz, MARCAS_MINI)
        adentro = radio * 0.80
        afuera = radio * (0.90 + (0.08 * voz if encendida else 0))
        dibujo.line((c + math.cos(angulo) * adentro, c + math.sin(angulo) * adentro,
                     c + math.cos(angulo) * afuera, c + math.sin(angulo) * afuera),
                    fill=_rgb(ORB_BRIGHT) if encendida else _mezcla(ORB_ARC_IDLE, fondo, 0.9),
                    width=max(1, round(s * (1.3 if encendida else 1.0))))

    # Dos arcos que giran en sentidos opuestos (más vivos escuchando, procesando o con voz).
    vivos = activo or procesando or voz > 0.1
    for proporcion, tramo, hueco, sentido, color in ((0.66, 70, 50, 1, acento),
                                                    (0.54, 50, 40, -1, ORB_ARC_C if not procesando else VIOLET)):
        r = radio * proporcion
        giro = fase * sentido * (2.0 if activo else 1.0)
        for tramo_i in range(3):
            inicio = giro + tramo_i * (tramo + hueco)
            dibujo.arc((c - r, c - r, c + r, c + r), inicio, inicio + tramo,
                       fill=_rgb(color) if vivos else _mezcla(color, fondo, 0.6), width=max(1, round(s * 1.6)))

    # Núcleo.
    nucleo = radio * 0.38
    if jarvis_theme.estilo("nucleo") == "hexagonal":
        puntos = [(c + math.cos(math.radians(-90 + 60 * k)) * nucleo * 1.08,
                   c + math.sin(math.radians(-90 + 60 * k)) * nucleo * 1.08) for k in range(6)]
        dibujo.polygon(puntos, fill=_rgb(ORB_CORE), outline=_mezcla(acento, fondo, 0.7), width=max(1, s))
        punto = nucleo * 0.18
        dibujo.ellipse((c - punto, c + nucleo * 0.45 - punto, c + punto, c + nucleo * 0.45 + punto), fill=_rgb(VIOLET))
    else:
        circulo(nucleo, fill=_rgb(ORB_CORE), outline=_mezcla(acento, fondo, 0.7), width=max(1, s))
        circulo(nucleo * 0.35 * (1 + voz * 0.6), fill=_mezcla(acento, fondo, 0.35 + 0.5 * voz))
    return imagen.resize((lado, lado), Image.LANCZOS)


class OrbeMixin:
    """Métodos del orbe para la app (hilo de Tk). Usa ``_orb_mode``, ``_orb_phase`` y ``_orb_pulse_started``
    (``JarvisApp.__init__``), ``recorder``, ``busy``, ``orb_status`` y, si están, ``compact_status``,
    ``mobile``, ``floating`` y ``wakeword_detector``."""

    def _on_orb_click(self, _event=None) -> str:
        self._orb_pulse_started = time.perf_counter()
        self._toggle_recording()
        return "break"

    def _animate_orb(self) -> None:
        if not self.root.winfo_exists():
            return
        self._orb_phase = (self._orb_phase + (5 if self._orb_mode == "listening" else 1.2)) % 360
        # Voz (2026-12-14, jarvis_orbe): el nivel del micrófono de la escucha; sube enseguida y baja suave.
        detector = self.__dict__.get("wakeword_detector")
        nivel = float(getattr(detector, "nivel", 0.0) or 0.0) if detector is not None else 0.0
        self._orb_voz = orbe_voz(self.__dict__.get("_orb_voz", 0.0), nivel)
        self._draw_orb()
        self.root.after(40, self._animate_orb)

    def _draw_orb(self, _event=None) -> None:
        for lienzo in (getattr(self, "orb_canvas", None), getattr(self, "compact_canvas", None)):
            try:
                if lienzo is not None and lienzo.winfo_exists() and lienzo.winfo_ismapped():
                    self._draw_orb_on(lienzo)
            except tk.TclError:
                continue
        mini = getattr(self, "home_orb_canvas", None)
        try:
            if mini is not None and mini.winfo_exists() and mini.winfo_ismapped():
                self._draw_orb_mini(mini)
        except tk.TclError:
            pass

    def _draw_orb_mini(self, canvas: tk.Canvas) -> None:
        from PIL import ImageTk

        lado = min(canvas.winfo_width(), canvas.winfo_height())
        if lado < 16:
            return
        imagen = imagen_orbe_mini(lado, self._orb_phase, self.__dict__.get("_orb_voz", 0.0), self._orb_mode,
                                  str(canvas.cget("bg")))
        foto = getattr(canvas, "_foto_orbe", None)
        if foto is None or foto.width() != lado:
            canvas._foto_orbe = ImageTk.PhotoImage(imagen)  # la referencia evita que Tk la pierda
            canvas.delete("orb")
            canvas.create_image(lado // 2, lado // 2, image=canvas._foto_orbe, tags="orb")
        else:
            foto.paste(imagen)

    def _draw_orb_on(self, canvas: tk.Canvas) -> None:
        width = canvas.winfo_width()
        height = canvas.winfo_height()
        if width < 40 or height < 40:
            return

        canvas.delete("orb")
        center_x = width / 2
        center_y = height / 2
        base_radius = min(width, height) * 0.43
        active = self._orb_mode == "listening"
        processing = self._orb_mode == "processing"
        glow = CYAN if active else VIOLET if processing else ORB_IDLE
        bright = ORB_BRIGHT if active else ORB_BRIGHT_ALT if processing else CYAN

        pulse = 0.0
        if self._orb_pulse_started:
            elapsed = time.perf_counter() - self._orb_pulse_started
            if elapsed < 0.5:
                pulse = math.sin(elapsed * math.pi * 2) * (1 - elapsed / 0.5)
            else:
                self._orb_pulse_started = 0.0
        breathe = 0.018 * math.sin(math.radians(self._orb_phase * 2))
        voz = self.__dict__.get("_orb_voz", 0.0)
        scale = 1 + pulse * 0.09 + (breathe if active else breathe * 0.25) + voz * 0.05
        radius = base_radius * scale

        for inset, color, line_width in (
            (0, ORB_RING_A, 1),
            (0.055, ORB_RING_B, 1),
            (0.22, ORB_RING_C, 1),
            (0.38, ORB_RING_D, 1),
        ):
            ring_radius = radius * (1 - inset)
            canvas.create_oval(
                center_x - ring_radius,
                center_y - ring_radius,
                center_x + ring_radius,
                center_y + ring_radius,
                outline=color,
                width=line_width,
                tags="orb",
            )

        for index in range(72):
            angle = math.radians(index * 5 + self._orb_phase * (0.22 if active else 0.04))
            outer = radius * (0.93 if index % 6 else 0.96)
            inner = radius * (0.88 if index % 6 else 0.84)
            color = glow if active and index % 3 == 0 else ORB_TICK
            if marca_encendida(index, voz):  # con voz, se encienden desde arriba y se alargan
                color = ORB_BRIGHT
                outer += radius * (0.03 + 0.06 * voz)
            canvas.create_line(
                center_x + math.cos(angle) * inner,
                center_y + math.sin(angle) * inner,
                center_x + math.cos(angle) * outer,
                center_y + math.sin(angle) * outer,
                fill=color,
                width=2 if index % 6 == 0 else 1,
                tags="orb",
            )

        rings = (
            (0.78, 64, 34, 1, CYAN),
            (0.68, 42, 24, -1, ORB_ARC_B),
            (0.56, 76, 44, 1, VIOLET if processing else ORB_ARC_C),
        )
        for ring_index, (ratio, extent, gap, direction, color) in enumerate(rings):
            ring_radius = radius * ratio
            rotation = self._orb_phase * direction * (1 + ring_index * 0.35)
            for segment in range(4):
                start = rotation + segment * (extent + gap)
                canvas.create_arc(
                    center_x - ring_radius,
                    center_y - ring_radius,
                    center_x + ring_radius,
                    center_y + ring_radius,
                    start=start,
                    extent=extent,
                    style=tk.ARC,
                    outline=color if active or processing or voz > 0.1 else ORB_ARC_IDLE,
                    width=3 if ring_index == 0 else 2,
                    tags="orb",
                )

        core_radius = radius * 0.43
        if jarvis_theme.estilo("nucleo") == "hexagonal":
            # «Nébula»: núcleo hexagonal con un hexágono interior que gira despacio y un punto
            # magenta en el centro (diseño del lienzo «Tema futurista de Jarvis»).
            def hexagono(r: float, giro: float) -> list[float]:
                puntos: list[float] = []
                for k in range(6):
                    angulo = math.radians(-90 + 60 * k + giro)
                    puntos += [center_x + math.cos(angulo) * r, center_y + math.sin(angulo) * r]
                return puntos

            canvas.create_polygon(hexagono(core_radius * 1.08, 0), fill=ORB_CORE, outline=ORB_CORE_LINE,
                                  width=2, tags="orb")
            canvas.create_polygon(hexagono(core_radius * 0.82, self._orb_phase * (0.6 if active else 0.1)),
                                  fill="", outline=glow, width=2, tags="orb")
            punto = core_radius * 0.09
            canvas.create_oval(center_x - punto, center_y + core_radius * 0.55 - punto,
                               center_x + punto, center_y + core_radius * 0.55 + punto,
                               fill=VIOLET, outline="", tags="orb")
        else:
            canvas.create_oval(
                center_x - core_radius,
                center_y - core_radius,
                center_x + core_radius,
                center_y + core_radius,
                fill=ORB_CORE,
                outline=glow,
                width=2,
                tags="orb",
            )
            canvas.create_oval(
                center_x - core_radius * 0.83,
                center_y - core_radius * 0.83,
                center_x + core_radius * 0.83,
                center_y + core_radius * 0.83,
                outline=ORB_CORE_LINE,
                width=1,
                tags="orb",
            )
        center_label = "J.A.R.V.I.S."
        action_label = "TOCA PARA DETENER" if active else "TOCA PARA HABLAR"
        # Orbe compacto de la barra lateral: solo el nombre (el estado va debajo).
        compacto = radius < 130
        canvas.create_text(
            center_x,
            center_y if compacto else center_y - core_radius * 0.2,
            text=center_label,
            fill=TEXT,
            font=("Segoe UI", 8 if compacto else max(12, int(radius * 0.075)), "bold"),
            tags="orb",
        )
        if compacto:
            return
        canvas.create_text(
            center_x,
            center_y + core_radius * 0.34,
            text=action_label,
            fill=bright,
            font=("Consolas", max(7, int(radius * 0.028)), "bold"),
            tags="orb",
        )

    def _update_orb_mode(self) -> None:
        if self.recorder is not None:
            self._orb_mode = "listening"
            self.orb_status.configure(
                text="ESCUCHANDO  ·  PULSA EL NÚCLEO O F9 PARA DETENER",
                fg=CYAN,
            )
        elif self.busy:
            self._orb_mode = "processing"
            self.orb_status.configure(text="PROCESANDO SOLICITUD", fg=VIOLET)
        else:
            self._orb_mode = "idle"
            self.orb_status.configure(
                text="PULSA EL NÚCLEO O F9 PARA HABLAR",
                fg=MUTED,
            )
        estado_compacto = getattr(self, "compact_status", None)
        if estado_compacto is not None and estado_compacto.winfo_exists():
            estado_compacto.configure(
                text={"listening": "TE ESCUCHO…", "processing": "PROCESANDO…"}.get(self._orb_mode, "LISTO"),
                fg={"listening": CYAN, "processing": VIOLET}.get(self._orb_mode, MUTED),
            )
        if self._orb_mode != getattr(self, "_floating_mode", "idle"):
            self._floating_mode = self._orb_mode
            campo = getattr(self, "campo_barra", None)
            if campo is not None:
                campo.estado({"listening": "Te escucho…", "processing": "Procesando…"}.get(self._orb_mode, ""))
            movil = getattr(self, "mobile", None)
            if movil is not None and movil.activo():
                movil.estado(self._orb_mode)
            if self._floating_active():
                self.floating.estado(
                    {"listening": "TE ESCUCHO…", "processing": "PROCESANDO…"}.get(self._orb_mode, "")
                )
        self._draw_orb()
