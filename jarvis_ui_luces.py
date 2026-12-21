"""AURA → Luces (2026-12-15, pedido del usuario): los focos inteligentes con todo lo que permiten.

Diseño «A · Consola» (2026-12-21), elegido por el usuario entre tres del lienzo de diseño. Reemplaza a «B · Habitaciones»,
que tenía tarjetas grandes casi vacías, las escenas fuera de la vista y los controles lejos de la luz que manejaban. A la
izquierda, una fila por luz (``Fila``: su aro, nombre, cómo está e interruptor), más «Todas las luces» si hay varias,
«Buscar focos nuevos» y la música (un ecualizador de lo que suena, los estilos y, en «⋯», la sensibilidad y si las luces
siguen el juego). A la derecha, todo lo de la luz elegida: un aro grande que muestra en vivo lo que hace (``Aro``), su
brillo, un selector Blanco · Color · Escenas y «apagar en»; ⚙ abre nombre, lugar, «no molestar» y quitar. Las filas y las
tarjetas se arman una vez y después solo se actualizan. Con poco ancho, el panel pasa abajo de la lista.

«Buscar focos nuevos» usa la nube de Tuya para traer la clave de cada foco (``jarvis_focos_nube``) y «Cuenta de
Tuya» guarda el Access ID, el Secret y la región, que pega el usuario. Así suma focos solo: los agrega en Smart
Life y toca el botón.

Todo lo que cambia un foco va por el registro de herramientas (``lights_control``, origen «control») en otro
hilo, a través de ``FocosMixin`` (``_luces_*``); los datos vuelven como eventos ``luces_*`` y los pinta
``pintar``. Los deslizadores y la rueda mandan el cambio 250 ms después del último movimiento.
"""

from __future__ import annotations

import colorsys
import math
import time
import tkinter as tk
from tkinter import ttk

import jarvis_focos as focos
import jarvis_core as core
import jarvis_focos_juego as luces_juego
import jarvis_focos_musica as musica
import jarvis_ventiladores
import jarvis_theme as t
import jarvis_ui_kit as kit

ESPERA_ESCRITURA_MS = 250
DIAMETRO_RUEDA = 138
MINUTOS_RAPIDOS = (15, 30, 60, 120)
TONOS_BLANCO = (("Cálida", 0), ("Neutra", 50), ("Fría", 100))


def _mezclar(a: str, b: str, cuanto: float) -> str:
    ra, ga, ba = (int(a[i:i + 2], 16) for i in (1, 3, 5))
    rb, gb, bb = (int(b[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % (round(ra + (rb - ra) * cuanto), round(ga + (gb - ga) * cuanto),
                              round(ba + (bb - ba) * cuanto))


def color_de_estado(estado: dict | None) -> str:
    """El color con que se pinta el foco en su tarjeta."""
    if not estado or not estado.get("encendida"):
        return t.BORDER_STRONG
    if estado.get("modo") in ("color", "musica") and estado.get("color"):
        return estado["color"]
    if estado.get("modo") == "escena":
        return t.VIOLET
    return _mezclar("#ffc777", "#e8f3ff", (estado.get("temperatura") or 0) / 100)


class Deslizador:
    """Barra horizontal dibujada (pista con degradado opcional y perilla). ``al_cambiar(valor)`` mientras se
    arrastra; el valor va de ``minimo`` a ``maximo``."""

    def __init__(self, padre: tk.Misc, e: float, al_cambiar, *, minimo: int = 1, maximo: int = 100,
                 degradado: tuple[str, str] | None = None, sufijo: str = " %") -> None:
        self.e, self.al_cambiar = e, al_cambiar
        self.minimo, self.maximo, self.degradado, self.sufijo = minimo, maximo, degradado, sufijo
        self.valor = maximo
        self.lienzo = tk.Canvas(padre, bg=t.PANEL, highlightthickness=0, bd=0, height=round(34 * e),
                                cursor="sb_h_double_arrow")
        self.lienzo.bind("<Configure>", lambda _e: self.dibujar())
        self.lienzo.bind("<ButtonPress-1>", self._mover)
        self.lienzo.bind("<B1-Motion>", self._mover)
        self.lienzo.bind("<MouseWheel>", self._ruedita)
        self.lienzo.jarvis_colores_propios = bool(degradado)  # el degradé de la temperatura no es del tema

    def poner(self, valor: int) -> None:
        self.valor = max(self.minimo, min(self.maximo, int(valor)))
        self.dibujar()

    def _x(self) -> tuple[float, float]:
        margen = 12 * self.e
        return margen, max(margen + 1, self.lienzo.winfo_width() - 74 * self.e)

    def _mover(self, evento) -> None:
        x0, x1 = self._x()
        fraccion = min(1.0, max(0.0, (evento.x - x0) / (x1 - x0)))
        self.poner(round(self.minimo + fraccion * (self.maximo - self.minimo)))
        self.al_cambiar(self.valor)

    def _ruedita(self, evento) -> None:
        self.poner(self.valor + (5 if evento.delta > 0 else -5))
        self.al_cambiar(self.valor)

    def dibujar(self) -> None:
        c, e = self.lienzo, self.e
        c.delete("all")
        x0, x1 = self._x()
        y = c.winfo_height() / 2 or 17 * e
        alto = 8 * e
        if self.degradado:
            pasos = 40
            for i in range(pasos):
                xa = x0 + (x1 - x0) * i / pasos
                xb = x0 + (x1 - x0) * (i + 1) / pasos + 1
                c.create_rectangle(xa, y - alto / 2, xb, y + alto / 2, outline="",
                                   fill=_mezclar(*self.degradado, i / (pasos - 1)))
        else:
            c.create_rectangle(x0, y - alto / 2, x1, y + alto / 2, outline="", fill=t.BORDER_STRONG)
        fraccion = (self.valor - self.minimo) / ((self.maximo - self.minimo) or 1)
        xv = x0 + (x1 - x0) * fraccion
        if not self.degradado:
            c.create_rectangle(x0, y - alto / 2, xv, y + alto / 2, outline="", fill=t.CYAN)
        r = 10 * e
        c.create_oval(xv - r, y - r, xv + r, y + r, fill=t.TEXT, outline=t.CYAN, width=max(1, round(2 * e)))
        c.create_text(c.winfo_width() - 4 * e, y, text=f"{self.valor}{self.sufijo}", fill=t.ORB_BRIGHT, anchor="e",
                      font=("Consolas", 11, "bold"))


class RuedaColor:
    """Disco de color (tono alrededor, saturación hacia el borde) hecho con Pillow; clic o arrastre eligen."""

    def __init__(self, padre: tk.Misc, e: float, al_elegir) -> None:
        self.e, self.al_elegir = e, al_elegir
        self.diametro = round(DIAMETRO_RUEDA * e)
        self.h, self.s = 200.0, 1.0
        self.lienzo = tk.Canvas(padre, width=self.diametro + 8, height=self.diametro + 8, bg=t.PANEL,
                                highlightthickness=0, bd=0, cursor="crosshair")
        self.lienzo.jarvis_colores_propios = True  # la marca blanca y negra sobre la rueda
        self._foto = self._imagen()
        self.lienzo.create_image(4, 4, image=self._foto, anchor="nw")
        self.lienzo.bind("<ButtonPress-1>", self._elegir)
        self.lienzo.bind("<B1-Motion>", self._elegir)
        self._marca()

    def _imagen(self):
        import numpy as np
        from PIL import Image, ImageTk

        d = self.diametro
        yy, xx = np.mgrid[0:d, 0:d].astype(np.float32)
        dx, dy = xx - d / 2, yy - d / 2
        radio = np.sqrt(dx * dx + dy * dy) / (d / 2)
        tono = (np.degrees(np.arctan2(dy, dx)) + 360) % 360 / 360
        sat = np.clip(radio, 0, 1)
        i = np.floor(tono * 6).astype(int) % 6
        f = tono * 6 - np.floor(tono * 6)
        p, q, tt = 1 - sat, 1 - f * sat, 1 - (1 - f) * sat
        v = np.ones_like(sat)
        r = np.choose(i, [v, q, p, p, tt, v])
        g = np.choose(i, [tt, v, v, q, p, p])
        b = np.choose(i, [p, p, tt, v, v, q])
        fondo = [int(t.PANEL[k:k + 2], 16) / 255 for k in (1, 3, 5)]
        dentro = radio <= 1
        canales = [np.where(dentro, c, fondo[n]) for n, c in enumerate((r, g, b))]
        imagen = Image.fromarray((np.dstack(canales) * 255).astype("uint8"), "RGB")
        return ImageTk.PhotoImage(imagen)

    def poner_rgb(self, color: str | None) -> None:
        if not color:
            return
        h, s, _v = colorsys.rgb_to_hsv(*(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)))
        self.h, self.s = h * 360, s
        self._marca()

    def rgb(self) -> str:
        r, g, b = colorsys.hsv_to_rgb(self.h / 360, self.s, 1)
        return "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255))

    def _elegir(self, evento) -> None:
        centro = self.diametro / 2 + 4
        dx, dy = evento.x - centro, evento.y - centro
        self.h = (math.degrees(math.atan2(dy, dx)) + 360) % 360
        self.s = min(1.0, math.hypot(dx, dy) / (self.diametro / 2))
        self._marca()
        self.al_elegir(self.rgb())

    def _marca(self) -> None:
        c = self.lienzo
        c.delete("marca")
        centro, radio = self.diametro / 2 + 4, self.diametro / 2
        x = centro + math.cos(math.radians(self.h)) * radio * self.s
        y = centro + math.sin(math.radians(self.h)) * radio * self.s
        r = 9 * self.e
        c.create_oval(x - r, y - r, x + r, y + r, outline="#ffffff", width=max(2, round(3 * self.e)), tags="marca")
        c.create_oval(x - r + 3, y - r + 3, x + r - 3, y + r - 3, outline="#000000", width=1, tags="marca")


def _hex(h: float, s: float, v: float) -> str:
    r, g, b = colorsys.hsv_to_rgb((h % 360) / 360, max(0.0, min(1.0, s)), max(0.0, min(1.0, v)))
    return "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255))


def colores_escena(nombre: str, color: str | None = None) -> list[str]:
    """Los colores de cada paso de una escena (``jarvis_focos.colores_escena``)."""
    return focos.colores_escena(nombre, color) or [t.BORDER_STRONG]


def detalle_foco(estado: dict | None, error: str | None, con_musica: bool, juego: str | None = None, *,
                 corto: bool = False) -> str:
    """«Blanco cálido · 70 % · se apaga en 25 min»; ``corto``, para la lista: sin el temporizador."""
    if error:
        return "No responde" if corto else "No responde: ¿está prendido de la pared?"
    if not estado:
        return "Leyendo…"
    if not estado["encendida"]:
        partes = ["Apagada"]
    elif con_musica:
        partes = [f"Siguiendo {juego or 'la música'}"]
    elif estado["modo"] == "escena":
        escena = focos.NOMBRES_ESCENA.get(estado.get("escena") or "", "")
        partes = [(escena or "Escena") if corto else f"Escena {escena}".strip(), f"{estado['brillo']} %"]
    elif estado["modo"] == "color":
        partes = ["Color", f"{estado['brillo']} %"]
    else:
        tono = "cálido" if estado["temperatura"] < 34 else ("frío" if estado["temperatura"] > 66 else "neutro")
        partes = [f"Blanco {tono}", f"{estado['brillo']} %"]
    if estado.get("minutos_restantes") and not corto:
        partes.append(f"se apaga en {estado['minutos_restantes']} min")
    return " · ".join(partes)


MODOS = (("blanco", "Blanco"), ("color", "Color"), ("escenas", "Escenas"))
SENSIBILIDADES = (("baja", 35), ("media", 60), ("alta", 90))
ANCHO_LISTA, ANCHO_PANEL = 240, 340  # con menos lugar que los dos juntos, el panel pasa abajo de la lista
SEPARACION = 14
BARRAS_MUSICA = musica.Espectro.BANDAS
CUADRO_MS = 33
CUADRO_ESCENA_MS = 70  # una escena que gira despacio no necesita más
CAIDA_POR_SEGUNDO = 2.4  # las barras tardan ~0,4 s en bajar del todo
ALTO_REPOSO = 3  # px: sin sonido, una línea


def _rgb(color: str) -> tuple[int, int, int]:
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


class Aro:
    """Un anillo de segmentos con el color de la luz, como el de los ventiladores. Se dibuja con bordes suaves (cada
    segmento tiene su máscara, calculada una sola vez por tamaño): pintar un cuadro es mezclar colores, sin redibujar."""

    _mascaras: dict = {}

    def __init__(self, padre: tk.Misc, lado: int, segmentos: int, *, fondo: str = "PANEL") -> None:
        self.lado, self.segmentos, self.fondo = lado, segmentos, fondo
        self.lienzo = tk.Canvas(padre, width=lado, height=lado, bg=getattr(t, fondo), highlightthickness=0, bd=0)
        self.lienzo.jarvis_colores_propios = True  # el color real de la luz
        self._foto = self._pintado = None

    @classmethod
    def _mascara(cls, lado: int, segmentos: int):
        """(píxeles, segmentos + 1): cuánto de cada píxel es de cada segmento; la última columna, del fondo."""
        import numpy as np

        if (lado, segmentos) not in cls._mascaras:
            fino = 4
            eje = (np.arange(lado * fino) + 0.5) / (lado * fino) * 2 - 1
            x, y = np.meshgrid(eje, eje)
            radio, paso = np.hypot(x, y), 360 / segmentos
            angulo = np.degrees(np.arctan2(x, -y)) % 360  # desde arriba, como un reloj
            cual = np.where((radio <= 0.98) & (radio >= 0.7) & (angulo % paso < paso * 0.8), angulo // paso, segmentos)
            cls._mascaras[lado, segmentos] = np.stack(
                [(cual == n).reshape(lado, fino, lado, fino).mean(axis=(1, 3)).ravel() for n in range(segmentos + 1)],
                axis=1).astype(np.float32)
        return cls._mascaras[lado, segmentos]

    def pintar(self, colores: list[tuple[int, int, int]], fondo: str | None = None) -> None:
        self.fondo = fondo or self.fondo
        base, n = getattr(t, self.fondo), self.segmentos
        cuadro = (base, *(tuple(colores[i * len(colores) // n]) for i in range(n)))
        if cuadro == self._pintado:
            return
        import numpy as np
        from PIL import Image, ImageTk

        self._pintado = cuadro
        paleta = np.array([*cuadro[1:], _rgb(base)], dtype=np.float32)
        pixeles = (self._mascara(self.lado, n) @ paleta).round().astype(np.uint8).reshape(self.lado, self.lado, 3)
        imagen = Image.fromarray(pixeles)
        if self._foto is None:
            self._foto = ImageTk.PhotoImage(imagen, master=self.lienzo)
            self.lienzo.create_image(0, 0, image=self._foto, anchor="nw", tags="aro")
            self.lienzo.tag_lower("aro")
        else:
            self._foto.paste(imagen)
        self.lienzo.configure(bg=base)


class Fila:
    """Una luz en la lista: su aro, el nombre, cómo está y el interruptor. Se arma una vez y después solo se actualiza."""

    def __init__(self, vista: "VistaLuces", clave: str) -> None:
        e, self.vista, self.clave = vista.e, vista, clave
        self.fondo = "PANEL"
        self.marco = tk.Frame(vista.lista, bg=t.PANEL, highlightthickness=1, highlightbackground=t.BORDER,
                              padx=round(10 * e), pady=round(8 * e), cursor="hand2")
        self.marco.pack(fill="x", pady=(0, round(6 * e)))
        self.aro = Aro(self.marco, round(38 * e), 8)
        self.aro.lienzo.pack(side="left")
        self.caja_interruptor = tk.Frame(self.marco, bg=t.PANEL)
        self.caja_interruptor.pack(side="right", padx=(round(8 * e), 0))
        self.textos = tk.Frame(self.marco, bg=t.PANEL)
        self.textos.pack(side="left", fill="x", expand=True, padx=(round(10 * e), 0))
        self.nombre = kit.TextoDeslizante(self.textos, bg=t.PANEL, fg=t.TEXT, font=("Segoe UI", 11, "bold"))
        self.nombre.pack(fill="x")
        self.detalle = kit.TextoDeslizante(self.textos, bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 9))
        self.detalle.pack(fill="x")
        for widget in (self.marco, self.aro.lienzo, self.textos, self.nombre, self.detalle):
            widget.bind("<Button-1>", lambda _e: vista._elegir(clave))
        self._puesto = None

    def poner(self, nombre: str, detalle: str, encendida: bool | None, elegida: bool) -> None:
        self.nombre.configure(text=nombre)
        self.detalle.configure(text=detalle)
        if (encendida, elegida) == self._puesto:
            return
        self._puesto = encendida, elegida
        self.fondo = "PANEL_LIGHT" if elegida else "PANEL"
        color = getattr(t, self.fondo)
        self.marco.configure(bg=color, highlightbackground=t.CYAN if elegida else t.BORDER)
        for widget in (self.textos, self.nombre, self.detalle, self.caja_interruptor):
            widget.configure(bg=color)
        for hijo in self.caja_interruptor.winfo_children():
            hijo.destroy()
        accion = {"action": "off" if encendida else "on"}
        self.interruptor = kit.interruptor(self.caja_interruptor, encendida,
                                           lambda: self.vista._ejecutar(accion, luz=self.clave), fondo=self.fondo)
        self.interruptor.pack()


class VistaLuces:
    """Diseño «A · Consola» (elegido por el usuario entre tres del lienzo de diseño, 2026-12-21)."""

    def __init__(self, app, page: tk.Frame) -> None:
        self.app, self.page = app, page
        self.e = e = kit.escala(page)
        self.datos: dict = {"focos": [], "musica": {}, "nube": False}
        self.seleccion: str | None = None
        self.pestana = "escenas"
        self.estilo, self.sensibilidad = "ritmo", 60
        self._pendiente = None
        self._ultimo: dict = {}
        self._niveles = [0.0] * BARRAS_MUSICA
        self._animando = False  # la música está activa
        self._cuadro: str | None = None  # el próximo paso de la animación
        self._cuadro_antes = 0.0
        self._escenas: dict = {}
        self.filas: dict[str, Fila] = {}

        # Entra entera en la ventana de siempre; con una más baja se desplaza con la rueda.
        self.lienzo = tk.Canvas(page, bg=t.BG, highlightthickness=0, bd=0)
        desplazar = ttk.Scrollbar(page, orient="vertical", command=self.lienzo.yview,
                                  style="Jarvis.Vertical.TScrollbar")
        self.lienzo.configure(yscrollcommand=desplazar.set)
        desplazar.pack(side="right", fill="y", padx=(0, 6), pady=8)
        self.lienzo.pack(side="left", fill="both", expand=True)
        marco = tk.Frame(self.lienzo, bg=t.BG, padx=28, pady=6)
        ventana = self.lienzo.create_window((0, 0), window=marco, anchor="nw")
        marco.bind("<Configure>", lambda _e: self.lienzo.configure(scrollregion=self.lienzo.bbox("all")))
        self.lienzo.bind("<Configure>", lambda ev: self.lienzo.itemconfigure(ventana, width=ev.width))
        marco.jarvis_scroll = self.lienzo
        self.lienzo.jarvis_scroll = self.lienzo

        cabecera = tk.Frame(marco, bg=t.BG)
        cabecera.pack(fill="x", pady=(0, round(8 * e)))
        app._ui_button(cabecera, "☁  CUENTA DE TUYA", self._cuenta, fg=t.MUTED).pack(side="right", padx=(8, 0))
        app._ui_button(cabecera, "⟳", self.entrar, fg=t.MUTED).pack(side="right")
        textos = tk.Frame(cabecera, bg=t.BG)
        textos.pack(side="left", fill="x", expand=True, padx=(0, 12))
        self.resumen = tk.Label(textos, text="", bg=t.BG, fg=t.MUTED, font=("Consolas", 9, "bold"), anchor="w")
        self.resumen.pack(fill="x")
        self.estado = kit.nota(textos, "", fondo="BG")
        self.estado.pack(fill="x")

        self.cuerpo = tk.Frame(marco, bg=t.BG)
        self.cuerpo.pack(fill="both", expand=True)
        self.caja_lista = tk.Frame(self.cuerpo, bg=t.BG)
        self.panel = tk.Frame(self.cuerpo, bg=t.PANEL, highlightthickness=1, highlightbackground=t.BORDER,
                              padx=round(18 * e), pady=round(16 * e))
        self._armar_lista(self.caja_lista)
        self._armar_musica(self.cuerpo)
        self._abajo: bool | None = None
        self.cuerpo.bind("<Configure>", lambda ev: self._acomodar(ev.width))
        self._acomodar(ANCHO_LISTA * 3 * e)
        self._armar_panel(self.panel)
        self._mostrar_pestana(self.pestana)
        self._pintar_filas()
        self._pintar_controles()

    # --- Armado ----------------------------------------------------------------------------------------
    def _acomodar(self, ancho: float) -> None:
        e = self.e
        abajo = ancho < (ANCHO_LISTA + SEPARACION + ANCHO_PANEL) * e
        if abajo == self._abajo:
            return
        self._abajo = abajo
        separacion = round(SEPARACION * e)
        self.cuerpo.grid_columnconfigure(0, weight=1 if abajo else 0, minsize=0 if abajo else round(ANCHO_LISTA * e))
        self.cuerpo.grid_columnconfigure(1, weight=0 if abajo else 1)
        self.cuerpo.grid_rowconfigure(1, weight=0 if abajo else 1)
        self.caja_lista.grid(row=0, column=0, sticky="nsew")
        if abajo:
            self.panel.grid(row=1, column=0, rowspan=1, sticky="nsew", padx=0, pady=(0, separacion))
            self.caja_musica.grid(row=2, column=0, sticky="nsew")
        else:
            self.panel.grid(row=0, column=1, rowspan=2, sticky="nsew", padx=(separacion, 0), pady=0)
            self.caja_musica.grid(row=1, column=0, sticky="nsew")

    def _etiqueta(self, padre: tk.Misc, texto: str) -> tk.Label:
        etiqueta = tk.Label(padre, text=texto, bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 10), width=9, anchor="w", padx=0, bd=0)
        etiqueta.pack(side="left")
        return etiqueta

    def _armar_lista(self, padre: tk.Frame) -> None:
        e = self.e
        self.lista = tk.Frame(padre, bg=t.BG)
        self.lista.pack(fill="x")
        nuevo = kit.boton(padre, "＋  Buscar focos nuevos", self._buscar, fondo="PANEL", pady=round(9 * e), anchor="w",
                          font=("Segoe UI", 10))
        nuevo.pack(fill="x", pady=(0, round(10 * e)))

    def _armar_musica(self, padre: tk.Frame) -> None:
        e = self.e
        caja = tk.Frame(padre, bg=t.PANEL, highlightthickness=1, highlightbackground=t.BORDER, padx=round(12 * e),
                        pady=round(12 * e))
        self.caja_musica = caja
        arriba = tk.Frame(caja, bg=t.PANEL)
        arriba.pack(fill="x")
        self.titulo_musica = tk.Label(arriba, text="Música", bg=t.PANEL, fg=t.TEXT, font=("Segoe UI", 11, "bold"))
        self.titulo_musica.pack(side="left")
        self.luces_musica = kit.TextoDeslizante(arriba, bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 9))
        self.luces_musica.pack(side="left", fill="x", expand=True, padx=(round(12 * e), 0))
        abajo = tk.Frame(caja, bg=t.PANEL)
        abajo.pack(fill="x", side="bottom", pady=(round(8 * e), 0))
        self._armar_opciones(abajo)
        self.boton_musica = kit.boton(abajo, "▶  SINCRONIZAR", self._alternar_musica, primario=True, pady=round(8 * e))
        self.boton_musica.pack(side="left", fill="x", expand=True)
        estilos = tk.Frame(caja, bg=t.PANEL)
        estilos.pack(fill="x", side="bottom", pady=(round(8 * e), 0))
        self.botones_estilo: dict[str, tk.Button] = {}
        for i, estilo in enumerate(musica.ESTILOS):
            boton = kit.boton(estilos, musica.NOMBRES_ESTILO[estilo], lambda s=estilo: self._elegir_estilo(s),
                              pady=round(5 * e))
            boton.grid(row=i // 2, column=i % 2, sticky="ew", padx=(0, 0 if i % 2 else 4), pady=(4 if i > 1 else 0, 0))
            self.botones_estilo[estilo] = boton
        for columna in (0, 1):
            estilos.grid_columnconfigure(columna, weight=1, uniform="estilo")
        self.barras = tk.Canvas(caja, height=round(64 * e), width=1, bg=t.PANEL, highlightthickness=0, bd=0)
        self.barras.jarvis_colores_propios = True  # con la música, el color que se manda a la luz
        self.barras.pack(fill="both", expand=True, pady=(round(8 * e), 0))
        self.barras.bind("<Configure>", lambda _e: self._dibujar_barras())

    def _armar_opciones(self, padre: tk.Frame) -> None:
        """La sensibilidad y si las luces siguen el juego."""
        boton = tk.Menubutton(padre, text="⋯", bg=t.PANEL_LIGHT, fg=t.ORB_BRIGHT, activebackground=t.HOVER,
                              activeforeground=t.TEXT, relief="flat", font=("Segoe UI", 11, "bold"),
                              padx=round(10 * self.e), pady=round(5 * self.e), cursor="hand2")
        self.menu = menu = tk.Menu(boton, tearoff=False, bg=t.PANEL, fg=t.TEXT, activebackground=t.HOVER,
                                   activeforeground=t.CYAN, selectcolor=t.CYAN)
        self._var_sensibilidad = tk.IntVar(master=self.page, value=self.sensibilidad)
        for nombre, valor in SENSIBILIDADES:
            menu.add_radiobutton(label=f"Sensibilidad {nombre}", value=valor, variable=self._var_sensibilidad,
                                 command=lambda v=valor: self._elegir_sensibilidad(v))
        menu.add_separator()
        menu.add_command(command=self._alternar_juego)
        self._pintar_juego()
        boton.configure(menu=menu)
        boton.pack(side="right", fill="y", padx=(round(6 * self.e), 0))

    def _pintar_juego(self) -> None:
        """Con palabras: la tilde del menú, negra sobre el fondo oscuro, no se veía y el usuario lo apagó creyendo que lo
        prendía (2026-12-18)."""
        sigue = luces_juego.VIGIA.querido
        self.menu.entryconfigure("end", label="Al jugar GTA VI: " + ("ACTIVADO  (tocá para apagarlo)" if sigue
                                                                     else "APAGADO  (tocá para activarlo)"),
                                 foreground=t.CYAN if sigue else t.ERROR)

    def _armar_panel(self, panel: tk.Frame) -> None:
        e = self.e
        arriba = tk.Frame(panel, bg=t.PANEL)
        arriba.pack(fill="x")
        lado = round(116 * e)
        self.aro = Aro(arriba, lado, 16)
        self.aro.lienzo.pack(side="left")
        self.numero = self.aro.lienzo.create_text(lado / 2, lado / 2, text="", fill=t.TEXT, font=("Segoe UI", 20, "bold"))
        self.ajustes = tk.Label(arriba, text="⚙", bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 14), cursor="hand2")
        self.ajustes.pack(side="right", anchor="n")
        self.ajustes.bind("<Button-1>", lambda _e: self._abrir_ajustes())
        textos = tk.Frame(arriba, bg=t.PANEL)
        textos.pack(side="left", fill="x", expand=True, padx=(round(18 * e), round(8 * e)))
        self.lugar = tk.Label(textos, text="", bg=t.PANEL, fg=t.VIOLET, font=("Consolas", 9, "bold"), anchor="w", padx=0, bd=0)
        self.lugar.pack(fill="x")
        self.nombre = kit.TextoDeslizante(textos, bg=t.PANEL, fg=t.TEXT, font=("Segoe UI", 18, "bold"))
        self.nombre.pack(fill="x")
        self.detalle = kit.nota(textos, "")
        self.detalle.configure(padx=0, bd=0)
        self.detalle.pack(fill="x")

        fila = tk.Frame(panel, bg=t.PANEL)
        fila.pack(fill="x", pady=(round(12 * e), round(8 * e)))
        self._etiqueta(fila, "Brillo")
        self.brillo = Deslizador(fila, e, lambda v: self._luego({"action": "brightness", "level": v}))
        self.brillo.lienzo.pack(side="left", fill="x", expand=True)

        segmentos = tk.Frame(panel, bg=t.BG, highlightthickness=1, highlightbackground=t.BORDER)
        segmentos.pack(fill="x", pady=(0, round(12 * e)))
        self.botones_modo: dict[str, tk.Label] = {}
        for columna, (clave, texto) in enumerate(MODOS):
            boton = tk.Label(segmentos, text=texto, bg=t.BG, fg=t.MUTED, font=("Segoe UI", 10, "bold"),
                             pady=round(8 * e), cursor="hand2")
            boton.grid(row=0, column=columna, sticky="ew")
            segmentos.grid_columnconfigure(columna, weight=1, uniform="modo")
            boton.bind("<Button-1>", lambda _e, c=clave: self._mostrar_pestana(c))
            self.botones_modo[clave] = boton

        self._armar_minutos(panel)
        # Se ve una página por vez, en un marco con el alto de la más larga (``_fijar_alto``): el panel no salta al
        # cambiar. Apiladas en la misma celda de una grilla, Tk se quedaba acomodándolas para siempre al cambiar la escala
        # (la ventana en la tele al 300 %) y se colgaba.
        self.contenido = tk.Frame(panel, bg=t.PANEL, height=round(340 * e))
        self.contenido.pack_propagate(False)
        self.contenido.pack(fill="both", expand=True)
        self._altos: dict[str, int] = {}
        self.paginas: dict[str, tk.Frame] = {}
        for clave, _ in MODOS:
            self.paginas[clave] = tk.Frame(self.contenido, bg=t.PANEL)
        self.contenido.bind("<Configure>", self._reacomodado)
        self._armar_color(self.paginas["color"])
        self._armar_blanco(self.paginas["blanco"])
        self._armar_escenas(self.paginas["escenas"])

    def _muestra(self, rejilla: kit.Rejilla, texto: str, alto: int, al_tocar) -> tuple[tk.Frame, tk.Canvas, tk.Label]:
        """Una tarjeta chica: la tira con el color arriba y el nombre abajo."""
        tarjeta = tk.Frame(rejilla, bg=t.PANEL_LIGHT, highlightthickness=1, highlightbackground=t.BORDER, cursor="hand2")
        tira = tk.Canvas(tarjeta, height=round(alto * self.e), width=1, bg=t.PANEL_LIGHT, highlightthickness=0, bd=0)
        tira.jarvis_colores_propios = True
        tira.pack(fill="x")
        nombre = tk.Label(tarjeta, text=texto, bg=t.PANEL_LIGHT, fg=t.TEXT, font=("Segoe UI", 9), anchor="w",
                          padx=round(8 * self.e), pady=round(5 * self.e))
        nombre.pack(fill="x")
        for widget in (tarjeta, tira, nombre):
            widget.bind("<Button-1>", lambda _e: al_tocar())
        rejilla.agregar(tarjeta)
        return tarjeta, tira, nombre

    def _armar_escenas(self, pagina: tk.Frame) -> None:
        self.rejilla_escenas = kit.Rejilla(pagina, 92, separacion=7, max_columnas=6, fondo="PANEL")
        self.rejilla_escenas.pack(fill="x")
        self.rejilla_escenas.bind("<Configure>", self._reacomodado, add="+")
        self.tarjetas_escena: dict[str, tuple[tk.Frame, tk.Canvas, tk.Label]] = {}
        for nombre in focos.TODAS_LAS_ESCENAS:
            piezas = self._muestra(self.rejilla_escenas, focos.NOMBRES_ESCENA[nombre], 14, lambda n=nombre: self._escena(n))
            piezas[1].bind("<Configure>", lambda _e, n=nombre: self._pintar_muestra(n))
            self.tarjetas_escena[nombre] = piezas
        fila = tk.Frame(pagina, bg=t.PANEL)
        fila.pack(fill="x", side="bottom")
        self._etiqueta(fila, "Velocidad")
        self.velocidad = Deslizador(fila, self.e, self._velocidad_movida, sufijo="")
        self.velocidad.poner(50)
        self.velocidad.lienzo.pack(side="left", fill="x", expand=True)

    def _pintar_muestra(self, nombre: str) -> None:
        _tarjeta, c, _texto = self.tarjetas_escena[nombre]
        c.delete("all")
        ancho, alto = max(1, c.winfo_width()), max(1, c.winfo_height())
        colores = colores_escena(nombre, self.rueda.rgb() if nombre == "respirar" else None)
        if len(colores) == 1:
            colores = colores * 2
        pasos = 48
        for i in range(pasos):  # degradé entre los colores de los pasos, como se ve el efecto
            posicion = i / (pasos - 1) * (len(colores) - 1)
            a = colores[min(int(posicion), len(colores) - 1)]
            b = colores[min(int(posicion) + 1, len(colores) - 1)]
            x0, x1 = ancho * i / pasos, ancho * (i + 1) / pasos + 1
            c.create_rectangle(x0, 0, x1, alto, outline="", fill=_mezclar(a, b, posicion - int(posicion)))

    def _armar_color(self, pagina: tk.Frame) -> None:
        self.rueda = RuedaColor(pagina, self.e, self._color_elegido)
        self.rueda.lienzo.pack(side="left", anchor="n")
        rapidos = kit.Rejilla(pagina, 70, separacion=7, max_columnas=6, fondo="PANEL")
        rapidos.pack(side="left", fill="x", expand=True, anchor="n", padx=(round(10 * self.e), 0))
        rapidos.bind("<Configure>", self._reacomodado, add="+")
        vistos = set()
        for nombre, rgb in focos.COLORES.items():
            if rgb in vistos:  # «violeta» y «morado» son el mismo
                continue
            vistos.add(rgb)
            hexa = "#%02x%02x%02x" % rgb
            _tarjeta, tira, _nombre = self._muestra(rapidos, nombre.capitalize(), 20, lambda h=hexa: (
                self.rueda.poner_rgb(h), self._color_elegido(h, ya=True)))
            tira.create_rectangle(0, 0, 4000, 1000, outline="", fill=hexa)

    def _armar_blanco(self, pagina: tk.Frame) -> None:
        fila = tk.Frame(pagina, bg=t.PANEL)
        fila.pack(fill="x", pady=(0, round(12 * self.e)))
        self._etiqueta(fila, "Temperatura").configure(width=11)
        self.temp = Deslizador(fila, self.e, lambda v: self._luego({"action": "white", "temperature": v,
                                                                    "level": self.brillo.valor}),
                               minimo=0, degradado=("#ffb45e", "#dcecff"))
        self.temp.lienzo.pack(side="left", fill="x", expand=True)
        tonos = kit.Rejilla(pagina, 90, separacion=7, max_columnas=3, fondo="PANEL")
        tonos.pack(fill="x")
        tonos.bind("<Configure>", self._reacomodado, add="+")
        for texto, valor in TONOS_BLANCO:
            _tarjeta, tira, _nombre = self._muestra(tonos, texto, 70, lambda v=valor: (self.temp.poner(v), self._ejecutar(
                {"action": "white", "temperature": v, "level": self.brillo.valor})))
            tira.create_rectangle(0, 0, 4000, 1000, outline="", fill=_mezclar("#ffb45e", "#dcecff", valor / 100))

    def _armar_minutos(self, panel: tk.Frame) -> None:
        e = self.e
        fila = tk.Frame(panel, bg=t.PANEL)
        fila.pack(fill="x", side="bottom", pady=(round(12 * e), 0))
        self._etiqueta(fila, "Apagar en")
        self.chips_minutos: dict[int, tk.Button] = {}
        for minutos in (*MINUTOS_RAPIDOS, 0):
            texto = "✕" if not minutos else (f"{minutos}′" if minutos < 60 else f"{minutos // 60} h")
            chip = kit.boton(fila, texto, lambda m=minutos: self._ejecutar({"action": "timer", "minutes": m}),
                             fg="ERROR" if not minutos else None, padx=round(6 * e), pady=round(6 * e))
            chip.pack(side="left", fill="x", expand=True, padx=(0 if minutos == MINUTOS_RAPIDOS[0] else round(6 * e), 0))
            self.chips_minutos[minutos] = chip

    def _mostrar_pestana(self, clave: str) -> None:
        self._escribir_pendiente()
        self.pestana = clave
        for pagina in self.paginas.values():
            pagina.pack_forget()
        self.paginas[clave].pack(fill="both", expand=True)
        self._reacomodado()
        for nombre, boton in self.botones_modo.items():
            activo = nombre == clave
            boton.configure(fg=t.TEXT if activo else t.MUTED, bg=t.BORDER if activo else t.BG)

    def _reacomodado(self, _evento=None) -> None:
        kit.postergar(self.contenido, self._fijar_alto, 30, clave="alto")

    def _fijar_alto(self) -> None:
        """El de la página más larga de las que ya se vieron con este ancho."""
        if not self.contenido.winfo_exists() or self.contenido.winfo_width() <= 1:
            return
        ancho = self.contenido.winfo_width()
        if ancho != self._altos.get("ancho"):
            self._altos = {"ancho": ancho}
        self._altos[self.pestana] = self.paginas[self.pestana].winfo_reqheight()
        alto = max(v for k, v in self._altos.items() if k != "ancho")
        if abs(alto - int(str(self.contenido.cget("height")))) > 1:
            self.contenido.configure(height=alto)

    # --- La lista --------------------------------------------------------------------------------------
    def _pintar_filas(self) -> None:
        lista = self.datos.get("focos") or []
        datos_musica = self.datos.get("musica") or {}
        activos = set(datos_musica.get("focos") or [])
        claves = (["todas"] if len(lista) > 1 else []) + [f["id"] for f in lista]
        if claves != list(self.filas):
            for fila in self.filas.values():
                fila.marco.destroy()
            self.filas = {clave: Fila(self, clave) for clave in claves}
        prendidas = sum(bool((f.get("estado") or {}).get("encendida")) for f in lista)
        if "todas" in self.filas:
            self.filas["todas"].poner("Todas las luces", f"{prendidas} de {len(lista)} prendidas", bool(prendidas),
                                      self.seleccion == "todas")
        for item in lista:
            estado = item.get("estado")
            self.filas[item["id"]].poner(
                item["nombre"], detalle_foco(estado, item.get("error"), item["id"] in activos, datos_musica.get("juego"),
                                             corto=True),
                (estado or {}).get("encendida") if not item.get("error") else None, item["id"] == self.seleccion)
        self.resumen.configure(text=f"{prendidas} DE {len(lista)} PRENDIDA{'S' if len(lista) != 1 else ''}"
                               if lista else "TODAVÍA NO HAY LUCES")
        self._pintar_musica(datos_musica)

    def _pintar_musica(self, datos: dict) -> None:
        activa = bool(datos.get("activa"))
        juego = datos.get("juego") if activa else None
        self.titulo_musica.configure(text=juego or "Música")
        self.luces_musica.configure(text=self._nombre_musica(activa))
        self.caja_musica.configure(highlightbackground=t.CYAN if activa else t.BORDER)
        self.boton_musica.configure(text="■  DETENER" if activa else "▶  SINCRONIZAR",
                                    bg=t.PANEL_LIGHT if activa else t.CYAN, fg=t.TEXT if activa else t.BG)
        self._pintar_estilos()
        self._pintar_juego()
        self._arrancar_animacion(activa)

    def _pintar_estilos(self) -> None:
        for estilo, boton in self.botones_estilo.items():
            elegido = estilo == self.estilo
            boton.configure(bg=t.BORDER if elegido else t.PANEL_LIGHT, fg=t.CYAN if elegido else t.MUTED)

    def _luz_musica(self) -> str:
        """Con la música andando, cambiar el estilo o la sensibilidad es para los focos que ya la siguen (no para la luz
        elegida: con los dos sincronizados, dejaba a uno afuera)."""
        siguen = (self.datos.get("musica") or {}).get("focos") or []
        return siguen[0] if len(siguen) == 1 else "todas" if siguen else self._luz()

    def _nombre_musica(self, activa: bool) -> str:
        luz = self._luz_musica() if activa else self._luz()
        nombre = next((f["nombre"] for f in self.datos.get("focos") or [] if f["id"] == luz), "")
        return "Todas las luces" if luz == "todas" else nombre

    def _alternar_juego(self) -> None:
        """Que los focos sigan GTA VI al abrirlo (2026-12-18). Se guarda y rige ya."""
        querido = not luces_juego.VIGIA.querido
        luces_juego.VIGIA.querido = querido
        core.guardar_preferencia(luces_juego.PREF_LUCES, "1" if querido else "0")
        self._ejecutar({"action": "game", "enabled": querido})
        self._pintar_juego()

    # --- Lo que se mueve: las barras y los aros -----------------------------------------------------------
    def _dibujar_barras(self) -> None:
        """Las barras se crean una vez y después solo se mueven: borrarlas y dibujarlas de nuevo parpadeaba."""
        c = self.barras
        if not c.winfo_exists():
            return
        ancho, alto = c.winfo_width(), c.winfo_height()
        piezas = c.find_withtag("barra")
        if len(piezas) != len(self._niveles):
            c.delete("all")
            piezas = [c.create_rectangle(0, 0, 0, 0, outline="", tags="barra") for _ in self._niveles]
        paso, tono = ancho / len(piezas), (musica.SINCRO.ultimo or (200, 1000, 1000))[0]
        for i, (pieza, nivel) in enumerate(zip(piezas, self._niveles)):
            x0 = round(i * paso) + 2
            c.coords(pieza, x0, alto - max(ALTO_REPOSO, (alto - 1) * nivel), round((i + 1) * paso) - 2, alto)
            c.itemconfigure(pieza, fill=_hex(tono + i * 8, 0.8, 1.0) if self._animando
                            else _mezclar(t.CYAN, t.VIOLET, i / (len(piezas) - 1)))

    def _colores(self, item: dict, ahora: float) -> list[tuple[int, int, int]]:
        """Los colores del aro de una luz: lo que está haciendo ahora, más oscuro con menos brillo."""
        estado = item.get("estado") or {}
        if item.get("error") or not estado.get("encendida"):
            return [_rgb(t.BORDER_STRONG if item["id"] == self.seleccion else t.BORDER)]
        sincro = musica.SINCRO
        if sincro.activa_en(item["id"]):
            tono, _s, v = sincro.ultimos.get(item["id"]) or sincro.ultimo or (200, 1000, 500)
            if sincro.guion is None and sincro.estilo != "pulso":
                return jarvis_ventiladores.ecualizador(tuple(self._niveles), tono, sincro.estilo)
            return [_rgb(_hex(tono, 1, max(0.25, v / 1000)))]
        vivo = 0.3 + 0.7 * (estado.get("brillo") or 0) / 100
        if estado.get("modo") == "escena" and estado.get("escena"):
            colores = self._escena_dibujada(estado["escena"]).cuadro(ahora)
        else:
            colores = [_rgb(color_de_estado(estado))]
        return [tuple(round(c * vivo) for c in color) for color in colores]

    def _escena_dibujada(self, nombre: str) -> "jarvis_ventiladores.Escena":
        color = self.rueda.rgb() if nombre == "respirar" else None
        clave = (nombre, self.velocidad.valor, color)
        if clave not in self._escenas:
            if len(self._escenas) > 40:
                self._escenas.clear()
            self._escenas[clave] = jarvis_ventiladores.Escena(
                focos.datos_escena(nombre, self.velocidad.valor, _rgb(color) if color else None))
        return self._escenas[clave]

    def _pintar_aros(self) -> None:
        ahora = time.monotonic()
        lista = self.datos.get("focos") or []
        colores = {item["id"]: self._colores(item, ahora) for item in lista}
        if lista:  # «Todas»: una porción por luz
            colores["todas"] = [suyos[i * len(suyos) // 16] for suyos in list(colores.values()) for i in range(16)]
        for clave, fila in self.filas.items():
            fila.aro.pintar(colores[clave], fila.fondo)
        self.aro.pintar(colores.get(self.seleccion or "") or [_rgb(t.BORDER)])

    def _se_mueve(self) -> bool:
        for item in self.datos.get("focos") or []:
            estado = item.get("estado") or {}
            if (not item.get("error") and estado.get("encendida") and estado.get("modo") == "escena"
                    and estado.get("escena") and not self._escena_dibujada(estado["escena"]).quieta):
                return True
        return False

    def _animar(self) -> None:
        """Con la música activa, cada barra es un rango de lo que suena, de grave a agudo: sube de golpe y baja parejo.
        Va por tiempo transcurrido, así se mueve igual aunque la ventana se atrase. Los aros siguen lo mismo o giran con
        su escena. Con la vista tapada no se dibuja nada."""
        self._cuadro = None
        if not self.page.winfo_exists() or not self.barras.winfo_exists():
            return
        ahora = time.monotonic()
        baja, self._cuadro_antes = CAIDA_POR_SEGUNDO * min(0.25, ahora - self._cuadro_antes), ahora
        if self._animando:
            self._niveles = [max(suena, nivel - baja) for suena, nivel in zip(musica.SINCRO.niveles(), self._niveles)]
        a_la_vista = self.barras.winfo_viewable()
        if a_la_vista:
            if self._animando:
                self._dibujar_barras()
            self._pintar_aros()
        if self._animando or self._se_mueve():
            self._cuadro = self.page.after((CUADRO_MS if self._animando else CUADRO_ESCENA_MS) if a_la_vista else 250,
                                           self._animar)

    def _arrancar_animacion(self, con_musica: bool) -> None:
        """Una sola animación a la vez: se repinta seguido y cada vez quedaba otra andando."""
        if self._cuadro is not None:
            self.page.after_cancel(self._cuadro)
            self._cuadro = None
        self._animando = con_musica
        if con_musica:
            self._cuadro_antes = time.monotonic()
        else:
            self._niveles = [0.0] * BARRAS_MUSICA
            self._dibujar_barras()
        self._pintar_aros()
        if con_musica or self._se_mueve():
            self._animar()

    # --- Datos -----------------------------------------------------------------------------------------
    def entrar(self) -> None:
        self.app._luces_cargar()

    def _elegido(self) -> dict | None:
        lista = self.datos.get("focos") or []
        if self.seleccion == "todas":
            return next((f for f in lista if (f.get("estado") or {}).get("encendida")), lista[0] if lista else None)
        return next((item for item in lista if item["id"] == self.seleccion), None)

    def _luz(self) -> str:
        return "todas" if self.seleccion == "todas" else (self.seleccion or "")

    def pintar(self, datos: dict) -> None:
        if not self.page.winfo_exists():
            return
        self.datos = datos
        lista = datos.get("focos") or []
        ids = [f["id"] for f in lista]
        if self.seleccion not in ids and not (self.seleccion == "todas" and len(lista) > 1):
            self.seleccion = ids[0] if ids else None
        self._pintar_filas()
        self._pintar_controles()

    def _elegir(self, clave: str) -> None:
        self._escribir_pendiente()
        self.seleccion = clave
        self._pintar_filas()
        self._pintar_controles()

    def _abrir_ajustes(self) -> None:
        if self.seleccion and self.seleccion != "todas":
            DialogoFoco(self.page, self, self.seleccion)

    def _pintar_cabecera(self) -> None:
        lista = self.datos.get("focos") or []
        item = self._elegido()
        if item is None:
            lugar, nombre = "", "Sin luces todavía"
            detalle, brillos = "Sumá un foco en la app Smart Life y tocá «Buscar focos nuevos».", []
        else:
            suyas = lista if self.seleccion == "todas" else [item]
            lugar, nombre = (("TODA LA CASA", "Todas las luces") if self.seleccion == "todas"
                             else ((item.get("lugar") or "Sin lugar").upper(), item["nombre"]))
            datos_musica = self.datos.get("musica") or {}
            detalle = (self.filas["todas"].detalle.cget("text") if self.seleccion == "todas" else detalle_foco(
                item.get("estado"), item.get("error"), item["id"] in (datos_musica.get("focos") or []), datos_musica.get("juego")))
            brillos = [f["estado"].get("brillo") or 0 for f in suyas
                       if not f.get("error") and (f.get("estado") or {}).get("encendida")]
        self.lugar.configure(text=lugar)
        self.nombre.configure(text=nombre)
        self.detalle.configure(text=detalle)
        self.ajustes.configure(text="⚙" if item is not None and self.seleccion != "todas" else "")
        brillo = round(sum(brillos) / len(brillos)) if brillos else None
        self.aro.lienzo.itemconfigure(self.numero, text="" if brillo is None else str(brillo))
        if brillo is not None and self._pendiente is None:  # no pisar lo que el usuario está arrastrando
            self.brillo.poner(brillo)

    def _pintar_controles(self) -> None:
        self._pintar_cabecera()
        estado = (self._elegido() or {}).get("estado") or {}
        if self._pendiente is None:
            if estado.get("modo") == "blanco":
                self.temp.poner(estado.get("temperatura") or 0)
            elif estado.get("modo") == "color":
                self.rueda.poner_rgb(estado.get("color"))
        actual = estado.get("escena") if estado.get("encendida") and estado.get("modo") == "escena" else None
        for nombre, (tarjeta, _muestra, texto) in self.tarjetas_escena.items():
            elegida = nombre == actual
            tarjeta.configure(highlightbackground=t.CYAN if elegida else t.BORDER)
            texto.configure(text=focos.NOMBRES_ESCENA[nombre] + ("  ●" if elegida else ""), fg=t.CYAN if elegida else t.TEXT)
        restantes = estado.get("minutos_restantes") or 0
        for minutos, chip in self.chips_minutos.items():
            activo = bool(minutos) and restantes and abs(restantes - minutos) < minutos * 0.5 and \
                minutos == min((m for m in MINUTOS_RAPIDOS if m >= restantes), default=0)
            chip.configure(bg=t.CYAN if activo else t.PANEL_LIGHT,
                           fg=t.BG if activo else (t.ERROR if not minutos else t.ORB_BRIGHT))
        error = (self.datos.get("musica") or {}).get("error")
        if error and not (self.datos.get("musica") or {}).get("activa"):
            self.mostrar_error(f"La música se cortó: {error}")

    # --- Acciones --------------------------------------------------------------------------------------
    def _ejecutar(self, argumentos: dict, *, luz: str | None = None) -> None:
        if self._pendiente is not None:
            self.page.after_cancel(self._pendiente)
            self._pendiente = None
        argumentos = dict(argumentos)
        argumentos.setdefault("light", luz or self._luz())
        if not argumentos["light"]:
            self.mostrar_error("Primero sumá un foco con «Buscar focos nuevos».")
            return
        self.estado.configure(text="Ajustando…", fg=t.MUTED)
        self.app._luces_ejecutar(argumentos)

    def _luego(self, argumentos: dict) -> None:
        """Deslizadores y rueda: el cambio sale 250 ms después del último movimiento."""
        if self._pendiente is not None:
            self.page.after_cancel(self._pendiente)
        self._ultimo = argumentos
        self._pendiente = self.page.after(ESPERA_ESCRITURA_MS, self._escribir)

    def _escribir(self) -> None:
        self._pendiente = None
        self._ejecutar(self._ultimo)

    def _escribir_pendiente(self) -> None:
        if self._pendiente is not None:
            self.page.after_cancel(self._pendiente)
            self._escribir()

    def _color_elegido(self, rgb: str, ya: bool = False) -> None:
        argumentos = {"action": "color", "color": rgb, "level": self.brillo.valor}
        self._ejecutar(argumentos) if ya else self._luego(argumentos)
        if "respirar" in self.tarjetas_escena:
            self._pintar_muestra("respirar")

    def _escena(self, nombre: str) -> None:
        argumentos = {"action": "scene", "scene": nombre, "speed": self.velocidad.valor}
        if nombre == "respirar":
            argumentos["color"] = self.rueda.rgb()
        self._ejecutar(argumentos)

    def _velocidad_movida(self, _valor: int) -> None:
        """La velocidad vale para los efectos de Jarvis: si hay uno puesto, se vuelve a mandar con la nueva."""
        estado = ((self._elegido() or {}).get("estado") or {})
        escena = estado.get("escena")
        if estado.get("modo") == "escena" and escena in focos.EFECTOS:
            argumentos = {"action": "scene", "scene": escena, "speed": self.velocidad.valor}
            if escena == "respirar":
                argumentos["color"] = self.rueda.rgb()
            self._luego(argumentos)

    def _musica_andando(self) -> bool:
        datos = self.datos.get("musica") or {}
        return bool(datos.get("activa")) and not datos.get("juego")

    def _elegir_estilo(self, estilo: str) -> None:
        self.estilo = estilo
        self._pintar_estilos()
        if self._musica_andando():
            self._alternar_musica(reiniciar=True)

    def _elegir_sensibilidad(self, valor: int) -> None:
        """Como el estilo: con la música andando se aplica ya (2026-12-17: antes recién al volver a sincronizar)."""
        self.sensibilidad = valor
        if self._musica_andando():
            self._alternar_musica(reiniciar=True)

    def _alternar_musica(self, reiniciar: bool = False) -> None:
        if (self.datos.get("musica") or {}).get("activa") and not reiniciar:
            self._ejecutar({"action": "music", "enabled": False})
        else:
            self._ejecutar({"action": "music", "enabled": True, "style": self.estilo, "level": self.sensibilidad,
                            "color": self.rueda.rgb()}, luz=self._luz_musica() if reiniciar else None)

    def _buscar(self) -> None:
        if not self.datos.get("nube"):
            self._cuenta()
            return
        self.estado.configure(text="Buscando focos en tu cuenta de Tuya y en la red… (unos 20 s)", fg=t.MUTED)
        self.app._luces_buscar()

    def _cuenta(self) -> None:
        DialogoCuenta(self.page, self.app, self.e)

    def mostrar(self, texto: str) -> None:
        if self.page.winfo_exists():
            self.estado.configure(text=texto, fg=t.CYAN)

    def mostrar_error(self, texto: str) -> None:
        if self.page.winfo_exists():
            self.estado.configure(text=texto, fg=t.ERROR)


class DialogoFoco:
    """⚙ de una tarjeta: nombre, lugar, «no molestar» y quitar el foco de Jarvis."""

    def __init__(self, padre: tk.Misc, vista: VistaLuces, foco_id: str) -> None:
        item = next((f for f in vista.datos.get("focos") or [] if f["id"] == foco_id), None)
        if item is None:
            return
        self.vista, self.item = vista, item
        e = vista.e
        v = self.ventana = tk.Toplevel(padre)
        v.title(f"Ajustes de «{item['nombre']}»")
        v.configure(bg=t.PANEL, padx=round(22 * e), pady=round(18 * e))
        v.transient(padre.winfo_toplevel())
        v.resizable(False, False)
        self.campos = {}
        for clave, texto, valor in (("nombre", "NOMBRE", item["nombre"]), ("lugar", "LUGAR (PARA LA VOZ)",
                                                                           item.get("lugar") or "")):
            tk.Label(v, text=texto, bg=t.PANEL, fg=t.MUTED, font=("Consolas", 9, "bold"), anchor="w").pack(fill="x")
            campo = tk.Entry(v, bg=t.PANEL_LIGHT, fg=t.TEXT, insertbackground=t.TEXT, relief="flat",
                             font=("Segoe UI", 10), width=36)
            campo.insert(0, valor)
            campo.pack(fill="x", ipady=4, pady=(2, 10))
            self.campos[clave] = campo
        self.es_placa = item["id"] == jarvis_ventiladores.ID
        kit.nota(v, "Para la voz son «los ventiladores». Si dejan de hacer caso, apretá «On M/B» en el control remoto de la "
                    "controladora." if self.es_placa else
                 "Con el lugar «cuarto», «apagá la luz del cuarto» apaga todos los focos de ese lugar.").pack(fill="x")
        fila = tk.Frame(v, bg=t.PANEL)
        if not self.es_placa:  # «no molestar» es para después de un corte de luz
            fila.pack(fill="x", pady=(12, 0))
        no_molestar = (item.get("estado") or {}).get("no_molestar")
        self.no_molestar = no_molestar
        kit.interruptor(fila, no_molestar, self._alternar_no_molestar).pack(side="left")
        textos = tk.Frame(fila, bg=t.PANEL)
        textos.pack(side="left", fill="x", expand=True, padx=(12, 0))
        tk.Label(textos, text="No molestar", bg=t.PANEL, fg=t.TEXT, font=("Segoe UI", 10, "bold"), anchor="w").pack(fill="x")
        kit.nota(textos, "Si vuelve la luz tras un corte de noche, el foco no se prende solo.").pack(fill="x")
        botones = tk.Frame(v, bg=t.PANEL)
        botones.pack(fill="x", pady=(16, 0))
        kit.boton(botones, "GUARDAR", self._guardar, primario=True).pack(side="right")
        kit.boton(botones, "CANCELAR", v.destroy).pack(side="right", padx=(0, 8))
        kit.boton(botones, "QUITAR DE JARVIS", self._quitar, fg="ERROR").pack(side="left")

    def _alternar_no_molestar(self) -> None:
        self.vista._ejecutar({"action": "do_not_disturb", "enabled": not self.no_molestar}, luz=self.item["id"])
        self.ventana.destroy()

    def _guardar(self) -> None:
        self.vista.app._luces_editar(self.item["id"], self.campos["nombre"].get(), self.campos["lugar"].get())
        self.ventana.destroy()

    def _quitar(self) -> None:
        from tkinter import messagebox

        sigue = "" if self.es_placa else "El foco sigue en Smart Life; "
        volver = "lo podés volver a sumar con «Buscar focos nuevos»."
        if messagebox.askyesno("Quitar foco", f"¿Quitar «{self.item['nombre']}» de Jarvis? "
                               + (sigue + volver if sigue else volver.capitalize()), parent=self.ventana):
            self.vista.app._luces_quitar(self.item["id"])
            self.ventana.destroy()


class DialogoCuenta:
    """Access ID, Access Secret y región de Tuya. Los escribe el usuario; Jarvis guarda el Secret cifrado."""

    def __init__(self, padre: tk.Misc, app, e: float) -> None:
        import jarvis_focos_nube as nube

        self.app = app
        v = self.ventana = tk.Toplevel(padre)
        v.title("Cuenta de Tuya")
        v.configure(bg=t.PANEL, padx=round(22 * e), pady=round(18 * e))
        v.transient(padre.winfo_toplevel())
        v.resizable(False, False)
        kit.titulo_seccion(v, "CUENTA DE TUYA").pack(anchor="w")
        kit.nota(v, "En platform.tuya.com → Cloud → tu proyecto → Overview copiá el Access ID y el Access Secret. "
                 "El proyecto tiene que estar vinculado a la app Smart Life (Devices → Link App Account). El Secret "
                 "se guarda cifrado: solo tu usuario de Windows lo puede leer.").pack(fill="x", pady=(6, 10))
        self.campos = {}
        for clave, texto, oculto in (("id", "ACCESS ID / CLIENT ID", False), ("secreto", "ACCESS SECRET / CLIENT SECRET", True)):
            tk.Label(v, text=texto, bg=t.PANEL, fg=t.MUTED, font=("Consolas", 9, "bold"), anchor="w").pack(fill="x")
            campo = tk.Entry(v, bg=t.PANEL_LIGHT, fg=t.TEXT, insertbackground=t.TEXT, relief="flat",
                             font=("Consolas", 10), width=42, show="•" if oculto else "")
            campo.pack(fill="x", ipady=4, pady=(2, 10))
            self.campos[clave] = campo
        tk.Label(v, text="CENTRO DE DATOS", bg=t.PANEL, fg=t.MUTED, font=("Consolas", 9, "bold"), anchor="w").pack(fill="x")
        actual = nube.credenciales() or {}
        if actual.get("access_id"):
            self.campos["id"].insert(0, actual["access_id"])
        self.region = tk.StringVar(value=actual.get("region") or "us")
        regiones = tk.Frame(v, bg=t.PANEL)
        regiones.pack(fill="x", pady=(2, 12))
        for i, (codigo, nombre) in enumerate(nube.REGIONES.items()):
            tk.Radiobutton(regiones, text=nombre, value=codigo, variable=self.region, bg=t.PANEL, fg=t.TEXT,
                           selectcolor=t.PANEL_LIGHT, activebackground=t.PANEL, activeforeground=t.CYAN,
                           font=("Segoe UI", 9), anchor="w").grid(row=i // 2, column=i % 2, sticky="w")
        self.aviso = kit.nota(v, "Argentina y Brasil: América (oeste).")
        self.aviso.pack(fill="x")
        botones = tk.Frame(v, bg=t.PANEL)
        botones.pack(fill="x", pady=(12, 0))
        kit.boton(botones, "GUARDAR Y BUSCAR FOCOS", self._guardar, primario=True).pack(side="right")
        kit.boton(botones, "CANCELAR", v.destroy).pack(side="right", padx=(0, 8))
        if actual:
            kit.boton(botones, "OLVIDAR CUENTA", self._olvidar, fg="ERROR").pack(side="left")
        self.campos["secreto" if actual.get("access_id") else "id"].focus_set()

    def _guardar(self) -> None:
        try:
            self.app._luces_guardar_cuenta(self.campos["id"].get(), self.campos["secreto"].get(), self.region.get())
        except (ValueError, OSError) as error:
            self.aviso.configure(text=str(error), fg=t.ERROR)
            return
        self.ventana.destroy()

    def _olvidar(self) -> None:
        import jarvis_focos_nube as nube

        nube.olvidar()
        self.ventana.destroy()
        self.app._luces_cargar()


def construir(app, page: tk.Frame) -> None:
    app._vista_luces = VistaLuces(app, page)
