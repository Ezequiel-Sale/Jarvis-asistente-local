"""AURA → Luces (2026-12-15, pedido del usuario): los focos inteligentes con todo lo que permiten.

Diseño «B · Habitaciones», elegido por el usuario entre tres del lienzo de diseño. Arriba, una tarjeta por foco
(su lugar, nombre, estado, interruptor, el resplandor de su color y una barra con el brillo; ⚙ abre nombre,
lugar, «no molestar» y quitar), más «Todas las luces» si hay varios, «＋ Nuevo foco» y la tarjeta MÚSICA
(sincronizar con lo que suena en la PC: estilo y sensibilidad en su menú; las barras son un ecualizador de lo
que suena, del color que se manda al foco). Debajo, un selector Blanco · Color · Escenas: la galería de las 8 escenas de fábrica y los efectos de
Jarvis, cada una con una tira de sus colores; la rueda de color con su brillo y colores rápidos; o el brillo y la
temperatura del blanco. Abajo, una barra fija con el foco elegido, la velocidad de los efectos y «apagar en».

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
DIAMETRO_RUEDA = 230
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


def detalle_foco(estado: dict | None, error: str | None, con_musica: bool, juego: str | None = None) -> str:
    """«Blanco cálido · 70 % · se apaga en 25 min»."""
    if error:
        return "No responde: ¿está prendido de la pared?"
    if not estado:
        return "Leyendo…"
    if not estado["encendida"]:
        partes = ["Apagada"]
    elif con_musica:
        partes = [f"Siguiendo {juego or 'la música'}"]
    elif estado["modo"] == "escena":
        partes = ["Escena " + focos.NOMBRES_ESCENA.get(estado.get("escena") or "", "")]
    elif estado["modo"] == "color":
        partes = ["Color", f"{estado['brillo']} %"]
    else:
        tono = "cálido" if estado["temperatura"] < 34 else ("frío" if estado["temperatura"] > 66 else "neutro")
        partes = [f"Blanco {tono}", f"{estado['brillo']} %"]
    if estado.get("minutos_restantes"):
        partes.append(f"se apaga en {estado['minutos_restantes']} min")
    return " · ".join(partes)


MODOS = (("blanco", "Blanco"), ("color", "Color"), ("escenas", "Escenas"))
SENSIBILIDADES = (("baja", 35), ("media", 60), ("alta", 90))
ANCHO_TARJETA = 300
ALTO_TARJETA = 178
BARRAS_MUSICA = musica.Espectro.BANDAS
CUADRO_MS = 33
CAIDA_POR_SEGUNDO = 2.4  # las barras tardan ~0,4 s en bajar del todo
ALTO_REPOSO = 3  # px: sin sonido, una línea


class VistaLuces:
    """Diseño «B · Habitaciones» (elegido por el usuario entre tres del lienzo de diseño, 2026-12-15)."""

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
        self._animando = False
        self._cuadro: str | None = None  # el próximo paso de la animación
        self._cuadro_antes = 0.0

        # La barra de abajo queda fija; lo demás se desplaza con la rueda si no entra (17 escenas en 3 filas).
        self.barra = tk.Frame(page, bg=t.PANEL, highlightthickness=1, highlightbackground=t.BORDER,
                              padx=28, pady=round(10 * e))
        self.barra.pack(fill="x", side="bottom")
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
        cabecera.pack(fill="x")
        tk.Label(cabecera, text="Tus luces", bg=t.BG, fg=t.TEXT, font=("Segoe UI", 18, "bold")).pack(side="left")
        self.resumen = tk.Label(cabecera, text="", bg=t.BG, fg=t.MUTED, font=("Consolas", 9, "bold"))
        self.resumen.pack(side="left", padx=(14, 0), pady=(6, 0))
        app._ui_button(cabecera, "☁  CUENTA DE TUYA", self._cuenta, fg=t.MUTED).pack(side="right", padx=(8, 0))
        app._ui_button(cabecera, "⟳", self.entrar, fg=t.MUTED).pack(side="right")
        self.estado = kit.nota(marco, "", fondo="BG")
        self.estado.pack(fill="x", pady=(4, 0))

        self.tarjetas = kit.Rejilla(marco, ANCHO_TARJETA, separacion=14, max_columnas=4)
        self.tarjetas.pack(fill="x", pady=(8, 0))

        fila = tk.Frame(marco, bg=t.BG)
        fila.pack(fill="x", pady=(16, 8))
        self.titulo_modo = tk.Label(fila, text="Escenas y efectos", bg=t.BG, fg=t.TEXT, font=("Segoe UI", 13, "bold"))
        self.titulo_modo.pack(side="left")
        segmentos = tk.Frame(fila, bg=t.PANEL, highlightthickness=1, highlightbackground=t.BORDER, padx=3, pady=3)
        segmentos.pack(side="right")
        self.botones_modo: dict[str, tk.Label] = {}
        for clave, texto in MODOS:
            boton = tk.Label(segmentos, text=texto, bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 10, "bold"),
                             padx=round(14 * e), pady=round(5 * e), cursor="hand2")
            boton.pack(side="left")
            boton.bind("<Button-1>", lambda _e, c=clave: self._mostrar_pestana(c))
            self.botones_modo[clave] = boton

        self.contenido = tk.Frame(marco, bg=t.BG)
        self.contenido.pack(fill="both", expand=True)
        self.paginas = {clave: tk.Frame(self.contenido, bg=t.BG) for clave, _ in MODOS}
        self._armar_escenas(self.paginas["escenas"])
        self._armar_color(self.paginas["color"])
        self._armar_blanco(self.paginas["blanco"])

        self._armar_barra(self.barra)
        self._mostrar_pestana(self.pestana)
        self._pintar_tarjetas()

    # --- Armado ----------------------------------------------------------------------------------------
    def _etiqueta(self, padre: tk.Misc, texto: str, fondo: str = "PANEL") -> tk.Label:
        etiqueta = kit.titulo_seccion(padre, texto, fondo=fondo)
        etiqueta.pack(anchor="w", pady=(round(8 * self.e), round(2 * self.e)))
        return etiqueta

    def _armar_escenas(self, pagina: tk.Frame) -> None:
        self.rejilla_escenas = kit.Rejilla(pagina, 140, separacion=10, max_columnas=8)
        self.rejilla_escenas.pack(fill="x")
        self.tarjetas_escena: dict[str, tuple[tk.Frame, tk.Canvas, tk.Label]] = {}
        for nombre in focos.TODAS_LAS_ESCENAS:
            tarjeta = tk.Frame(self.rejilla_escenas, bg=t.PANEL, highlightthickness=1, highlightbackground=t.BORDER,
                               cursor="hand2")
            muestra = tk.Canvas(tarjeta, height=round(46 * self.e), bg=t.PANEL, highlightthickness=0, bd=0)
            muestra.jarvis_colores_propios = True  # los colores de la escena
            muestra.pack(fill="x")
            muestra.bind("<Configure>", lambda _e, n=nombre: self._pintar_muestra(n))
            texto = tk.Label(tarjeta, text=focos.NOMBRES_ESCENA[nombre], bg=t.PANEL, fg=t.TEXT,
                             font=("Segoe UI", 10, "bold"), anchor="w", padx=10, pady=round(6 * self.e))
            texto.pack(fill="x")
            for widget in (tarjeta, muestra, texto):
                widget.bind("<Button-1>", lambda _e, n=nombre: self._escena(n))
            self.rejilla_escenas.agregar(tarjeta)
            self.tarjetas_escena[nombre] = (tarjeta, muestra, texto)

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
        caja = tk.Frame(pagina, bg=t.PANEL, highlightthickness=1, highlightbackground=t.BORDER, padx=18, pady=14)
        caja.pack(fill="x")
        self.rueda = RuedaColor(caja, self.e, self._color_elegido)
        self.rueda.lienzo.pack(side="left", anchor="n")
        derecha = tk.Frame(caja, bg=t.PANEL)
        derecha.pack(side="left", fill="both", expand=True, padx=(round(18 * self.e), 0))
        self._etiqueta(derecha, "BRILLO DEL COLOR")
        self.brillo_color = Deslizador(derecha, self.e, lambda v: self._luego(
            {"action": "color", "color": self.rueda.rgb(), "level": v}))
        self.brillo_color.lienzo.pack(fill="x")
        self._etiqueta(derecha, "COLORES RÁPIDOS")
        muestras = tk.Frame(derecha, bg=t.PANEL)
        muestras.pack(fill="x", pady=(round(4 * self.e), 0))
        lado = round(32 * self.e)
        unicos = list(dict.fromkeys(focos.COLORES.values()))
        for i, rgb in enumerate(unicos):
            hexa = "#%02x%02x%02x" % rgb
            muestra = tk.Canvas(muestras, width=lado, height=lado, bg=t.PANEL, highlightthickness=0, cursor="hand2")
            muestra.jarvis_colores_propios = True
            muestra.create_oval(2, 2, lado - 2, lado - 2, fill=hexa, outline=t.BORDER_STRONG)
            muestra.grid(row=i // 7, column=i % 7, padx=3, pady=3)
            muestra.bind("<Button-1>", lambda _e, h=hexa: (self.rueda.poner_rgb(h), self._color_elegido(h, ya=True)))

    def _armar_blanco(self, pagina: tk.Frame) -> None:
        caja = tk.Frame(pagina, bg=t.PANEL, highlightthickness=1, highlightbackground=t.BORDER, padx=18, pady=10)
        caja.pack(fill="x")
        self._etiqueta(caja, "BRILLO")
        self.brillo_blanco = Deslizador(caja, self.e, lambda v: self._luego({"action": "white", "level": v,
                                                                             "temperature": self.temp.valor}))
        self.brillo_blanco.lienzo.pack(fill="x")
        self._etiqueta(caja, "TEMPERATURA · CÁLIDA → FRÍA")
        self.temp = Deslizador(caja, self.e, lambda v: self._luego({"action": "white", "temperature": v,
                                                                    "level": self.brillo_blanco.valor}),
                               minimo=0, degradado=("#ffb45e", "#dcecff"))
        self.temp.lienzo.pack(fill="x")
        tonos = tk.Frame(caja, bg=t.PANEL)
        tonos.pack(fill="x", pady=(round(10 * self.e), 0))
        for texto, valor in TONOS_BLANCO:
            kit.boton(tonos, texto, lambda v=valor: (self.temp.poner(v), self._ejecutar(
                {"action": "white", "temperature": v, "level": self.brillo_blanco.valor}))).pack(
                side="left", padx=(0, 8))

    def _armar_barra(self, barra: tk.Frame) -> None:
        e = self.e
        izquierda = tk.Frame(barra, bg=t.PANEL)
        self.nombre_barra = tk.Label(izquierda, text="", bg=t.PANEL, fg=t.TEXT, font=("Segoe UI", 11, "bold"),
                                     width=14, anchor="w")
        self.nombre_barra.pack(side="left")
        self.caja_velocidad = tk.Frame(izquierda, bg=t.PANEL)
        self.caja_velocidad.pack(side="left", fill="x", expand=True, padx=(10, 20))
        tk.Label(self.caja_velocidad, text="VELOCIDAD", bg=t.PANEL, fg=t.MUTED, font=("Consolas", 8, "bold")).pack(
            side="left")
        self.velocidad = Deslizador(self.caja_velocidad, e, self._velocidad_movida, sufijo="")
        self.velocidad.poner(50)
        self.velocidad.lienzo.configure(height=round(28 * e))
        self.velocidad.lienzo.pack(side="left", fill="x", expand=True)
        derecha = kit.FilaFluida(barra, separacion=4, fondo="PANEL", sola=False)
        derecha.agregar(tk.Label(derecha, text="APAGAR EN", bg=t.PANEL, fg=t.MUTED, font=("Consolas", 8, "bold")))
        self.chips_minutos: dict[int, tk.Button] = {}
        for minutos in (*MINUTOS_RAPIDOS, 0):
            texto = "✕" if not minutos else (f"{minutos}′" if minutos < 60 else f"{minutos // 60} h")
            chip = kit.boton(derecha, texto, lambda m=minutos: self._ejecutar({"action": "timer", "minutes": m}),
                             fg="ERROR" if not minutos else None, padx=round(10 * e), pady=round(4 * e))
            self.chips_minutos[minutos] = derecha.agregar(chip)
        kit.lado_a_lado(barra, izquierda, derecha, minimo=360)

    def _mostrar_pestana(self, clave: str) -> None:
        self._escribir_pendiente()
        self.pestana = clave
        for pagina in self.paginas.values():
            pagina.pack_forget()
        self.paginas[clave].pack(fill="both", expand=True)
        for nombre, boton in self.botones_modo.items():
            activo = nombre == clave
            boton.configure(fg=t.CYAN if activo else t.MUTED, bg=t.PANEL_LIGHT if activo else t.PANEL)
        self.titulo_modo.configure(text={"escenas": "Escenas y efectos", "color": "Color",
                                         "blanco": "Blanco"}[clave])
        if clave == "escenas":
            self.caja_velocidad.pack(side="left", fill="x", expand=True, padx=(10, 20), after=self.nombre_barra)
        else:
            self.caja_velocidad.pack_forget()

    # --- Tarjetas --------------------------------------------------------------------------------------
    def _pintar_tarjetas(self) -> None:
        for hijo in self.tarjetas.winfo_children():
            hijo.destroy()
        self.tarjetas._hijos.clear()
        lista = self.datos.get("focos") or []
        musica_datos = self.datos.get("musica") or {}
        activos = set(musica_datos.get("focos") or [])
        if len(lista) > 1:
            prendidas = [f for f in lista if (f.get("estado") or {}).get("encendida")]
            self._tarjeta("todas", "TODA LA CASA", "Todas las luces", f"{len(prendidas)} de {len(lista)} prendidas",
                          t.CYAN, bool(prendidas), 100 if prendidas else 0)
        for item in lista:
            estado = item.get("estado")
            encendida = (estado or {}).get("encendida") if not item.get("error") else None
            self._tarjeta(item["id"], (item.get("lugar") or "Sin lugar").upper(), item["nombre"],
                          detalle_foco(estado, item.get("error"), item["id"] in activos, musica_datos.get("juego")), color_de_estado(estado),
                          encendida, (estado or {}).get("brillo") or 0)
        self._tarjeta_nuevo()
        self._tarjeta_musica(bool(musica_datos.get("activa")))
        prendidas = sum(1 for f in lista if (f.get("estado") or {}).get("encendida"))
        self.resumen.configure(text=f"{prendidas} DE {len(lista)} PRENDIDA{'S' if len(lista) != 1 else ''}"
                               if lista else "")

    def _caja(self, elegida: bool = False, punteada: bool = False) -> tk.Frame:
        caja = tk.Frame(self.tarjetas, bg=t.PANEL, height=round(ALTO_TARJETA * self.e), highlightthickness=1,
                        highlightbackground=t.CYAN if elegida else (t.BORDER_STRONG if punteada else t.BORDER),
                        padx=round(16 * self.e), pady=round(14 * self.e))
        caja.pack_propagate(False)
        self.tarjetas.agregar(caja)
        return caja

    def _tarjeta(self, clave: str, lugar: str, nombre: str, detalle: str, color: str, encendida: bool | None,
                 brillo: int) -> None:
        e = self.e
        caja = self._caja(elegida=clave == self.seleccion)
        caja.configure(cursor="hand2")
        arriba = tk.Frame(caja, bg=t.PANEL)
        arriba.pack(fill="x")
        tk.Label(arriba, text=lugar, bg=t.PANEL, fg=t.VIOLET, font=("Consolas", 8, "bold")).pack(side="left")
        accion = {"action": "off" if encendida else "on"}
        kit.interruptor(arriba, encendida, lambda: self._ejecutar(accion, luz=clave)).pack(side="right")
        if clave != "todas":
            ajustes = tk.Label(arriba, text="⚙", bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 11), cursor="hand2")
            ajustes.pack(side="right", padx=(0, 10))
            ajustes.bind("<Button-1>", lambda _e: DialogoFoco(self.page, self, clave))
        fila = tk.Frame(caja, bg=t.PANEL)
        fila.pack(fill="x", pady=(round(8 * e), 0))
        lado = round(46 * e)
        bombita = tk.Canvas(fila, width=lado, height=lado, bg=t.PANEL, highlightthickness=0)
        bombita.jarvis_colores_propios = True  # el halo con el color real del foco
        bombita.pack(side="right")
        if encendida:  # el resplandor del foco, con su color
            for i in range(7, 0, -1):
                r = lado / 2 * i / 7
                bombita.create_oval(lado / 2 - r, lado / 2 - r, lado / 2 + r, lado / 2 + r, outline="",
                                    fill=_mezclar(t.PANEL, color, 0.2 + 0.8 * (1 - i / 7) ** 1.5))
        else:
            r = lado * 0.22
            bombita.create_oval(lado / 2 - r, lado / 2 - r, lado / 2 + r, lado / 2 + r, outline=t.BORDER_STRONG,
                                width=2)
        titulo = kit.TextoDeslizante(fila, text=nombre, bg=t.PANEL, fg=t.TEXT, font=("Segoe UI", 17, "bold"))
        titulo.pack(side="left", fill="x", expand=True)
        texto = tk.Label(caja, text=detalle, bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 9), anchor="w", justify="left",
                         wraplength=round((ANCHO_TARJETA - 40) * e))
        texto.pack(fill="x")
        pista = tk.Canvas(caja, height=round(6 * e), bg=t.BORDER, highlightthickness=0, bd=0)
        pista.jarvis_colores_propios = True
        pista.pack(fill="x", side="bottom")
        pista.bind("<Configure>", lambda ev: (pista.delete("all"), pista.create_rectangle(
            0, 0, ev.width * (brillo / 100 if encendida else 0), ev.height, outline="", fill=color)))
        for widget in (caja, fila, titulo, texto, bombita):
            widget.bind("<Button-1>", lambda _e, c=clave: self._elegir(c))

    def _tarjeta_nuevo(self) -> None:
        caja = self._caja(punteada=True)
        tk.Label(caja, text="＋ Nuevo foco", bg=t.PANEL, fg=t.ORB_BRIGHT, font=("Segoe UI", 13, "bold"),
                 anchor="w").pack(fill="x")
        kit.nota(caja, "Sumalo en la app Smart Life y Jarvis lo trae solo, con su clave.").pack(fill="x", pady=(4, 0))
        kit.boton(caja, "BUSCAR FOCOS NUEVOS", self._buscar).pack(side="bottom", anchor="w")

    def _tarjeta_musica(self, activa: bool) -> None:
        e = self.e
        caja = self._caja(elegida=activa)
        juego = (self.datos.get("musica") or {}).get("juego") if activa else None
        tk.Label(caja, text=f"JUEGO · {juego}" if juego else f"MÚSICA · {self._nombre_musica(activa)}", bg=t.PANEL, fg=t.VIOLET, font=("Consolas", 8, "bold"), anchor="w").pack(fill="x")
        self.barras = tk.Canvas(caja, height=round(52 * e), bg=t.PANEL, highlightthickness=0, bd=0)
        self.barras.jarvis_colores_propios = True  # con la música, el color que se manda al foco
        self.barras.pack(fill="x", pady=(round(8 * e), 0))
        self.barras.bind("<Configure>", lambda _e: self._dibujar_barras())
        abajo = tk.Frame(caja, bg=t.PANEL)
        abajo.pack(fill="x", side="bottom")
        kit.boton(abajo, "■  DETENER" if activa else "▶  SINCRONIZAR", self._alternar_musica, primario=True,
                  pady=round(6 * e)).pack(side="left", fill="x", expand=True)
        menu_boton = tk.Menubutton(abajo, text=musica.NOMBRES_ESTILO[self.estilo] + " ▾", bg=t.PANEL_LIGHT,
                                   fg=t.ORB_BRIGHT, activebackground=t.HOVER, activeforeground=t.TEXT, relief="flat",
                                   font=("Segoe UI", 9, "bold"), padx=10, pady=round(5 * e), cursor="hand2")
        menu = tk.Menu(menu_boton, tearoff=False, bg=t.PANEL, fg=t.TEXT, activebackground=t.HOVER,
                       activeforeground=t.CYAN, selectcolor=t.CYAN)
        for estilo in musica.ESTILOS:
            menu.add_radiobutton(label=musica.NOMBRES_ESTILO[estilo], value=estilo,
                                 variable=self._variable_estilo(), command=lambda s=estilo: self._elegir_estilo(s))
        menu.add_separator()
        for nombre, valor in SENSIBILIDADES:
            menu.add_radiobutton(label=f"Sensibilidad {nombre}", value=valor, variable=self._variable_sensibilidad(),
                                 command=lambda v=valor: self._elegir_sensibilidad(v))
        menu.add_separator()
        # Con palabras: la tilde del menú, negra sobre el fondo oscuro, no se veía y el usuario lo apagó creyendo que
        # lo prendía (2026-12-18).
        sigue = luces_juego.VIGIA.querido
        menu.add_command(label="Al jugar GTA VI: " + ("ACTIVADO  (tocá para apagarlo)" if sigue else "APAGADO  (tocá para activarlo)"),
                         foreground=t.CYAN if sigue else t.ERROR, command=self._alternar_juego)
        menu_boton.configure(menu=menu)
        menu_boton.pack(side="left", padx=(8, 0))
        self._arrancar_barras(activa)

    def _luz_musica(self) -> str:
        """Con la música andando, cambiar el estilo o la sensibilidad es para los focos que ya la siguen (no para la
        tarjeta elegida: con los dos sincronizados, dejaba a uno afuera)."""
        siguen = (self.datos.get("musica") or {}).get("focos") or []
        return siguen[0] if len(siguen) == 1 else "todas" if siguen else self._luz()

    def _nombre_musica(self, activa: bool) -> str:
        luz = self._luz_musica() if activa else self._luz()
        nombre = next((f["nombre"] for f in self.datos.get("focos") or [] if f["id"] == luz), "")
        return ("todas las luces" if luz == "todas" else nombre).upper()

    def _variable_estilo(self) -> tk.StringVar:
        if not hasattr(self, "_var_estilo"):
            self._var_estilo = tk.StringVar(master=self.page, value=self.estilo)
        return self._var_estilo

    def _alternar_juego(self) -> None:
        """Que los focos sigan GTA VI al abrirlo (2026-12-18). Se guarda y rige ya."""
        querido = not luces_juego.VIGIA.querido
        luces_juego.VIGIA.querido = querido
        core.guardar_preferencia(luces_juego.PREF_LUCES, "1" if querido else "0")
        self._ejecutar({"action": "game", "enabled": querido})
        self._repintar_tras_el_menu()

    def _repintar_tras_el_menu(self) -> None:
        """Redibujar las tarjetas destruye el menú: hacerlo desde su propio clic cerraba el programa (2026-12-18)."""
        self.page.after(50, lambda: self.page.winfo_exists() and self._pintar_tarjetas())

    def _variable_sensibilidad(self) -> tk.IntVar:
        if not hasattr(self, "_var_sensibilidad"):
            self._var_sensibilidad = tk.IntVar(master=self.page, value=self.sensibilidad)
        return self._var_sensibilidad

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
            c.itemconfigure(pieza, fill=_hex(tono + i * 8, 0.8, 1.0) if self._animando else (t.CYAN if i % 3 else t.VIOLET))

    def _animar(self) -> None:
        """Con la música activa, cada barra es un rango de lo que suena, de grave a agudo: sube de golpe y baja parejo.
        Va por tiempo transcurrido, así se mueve igual aunque la ventana se atrase."""
        self._cuadro = None
        if not self._animando or not self.page.winfo_exists() or not self.barras.winfo_exists():
            return
        ahora = time.monotonic()
        baja, self._cuadro_antes = CAIDA_POR_SEGUNDO * min(0.25, ahora - self._cuadro_antes), ahora
        self._niveles = [max(suena, nivel - baja) for suena, nivel in zip(musica.SINCRO.niveles(), self._niveles)]
        a_la_vista = self.barras.winfo_viewable()
        if a_la_vista:
            self._dibujar_barras()
        self._cuadro = self.page.after(CUADRO_MS if a_la_vista else 250, self._animar)

    def _arrancar_barras(self, activa: bool) -> None:
        """Una sola animación a la vez: la tarjeta se rearma seguido y cada vez quedaba otra andando."""
        if self._cuadro is not None:
            self.page.after_cancel(self._cuadro)
            self._cuadro = None
        self._animando = activa
        if activa:
            self._cuadro_antes = time.monotonic()
            self._animar()
        else:
            self._niveles = [0.0] * BARRAS_MUSICA
            self._dibujar_barras()

    # --- Datos -----------------------------------------------------------------------------------------
    def entrar(self) -> None:
        self.app._luces_cargar()

    def _elegido(self) -> dict | None:
        lista = self.datos.get("focos") or []
        if self.seleccion == "todas":
            return lista[0] if lista else None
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
        self._pintar_tarjetas()
        self._pintar_controles()

    def _elegir(self, clave: str) -> None:
        self._escribir_pendiente()
        self.seleccion = clave
        self._pintar_tarjetas()
        self._pintar_controles()

    def _pintar_controles(self) -> None:
        item = self._elegido()
        hay = item is not None
        self.nombre_barra.configure(text=("Todas las luces" if self.seleccion == "todas" else item["nombre"]) if hay
                                    else "Sin focos")
        estado = (item or {}).get("estado") or {}
        if self._pendiente is None:  # no pisar lo que el usuario está arrastrando
            if estado.get("modo") == "blanco":
                self.brillo_blanco.poner(estado.get("brillo") or 100)
                self.temp.poner(estado.get("temperatura") or 0)
            elif estado.get("modo") == "color":
                self.brillo_color.poner(estado.get("brillo") or 100)
                self.rueda.poner_rgb(estado.get("color"))
        actual = estado.get("escena") if estado.get("encendida") and estado.get("modo") == "escena" else None
        for nombre, (tarjeta, _muestra, texto) in self.tarjetas_escena.items():
            elegida = nombre == actual
            tarjeta.configure(highlightbackground=t.CYAN if elegida else t.BORDER,
                              highlightthickness=2 if elegida else 1)
            texto.configure(text=focos.NOMBRES_ESCENA[nombre] + ("  ●" if elegida else ""))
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
        argumentos = {"action": "color", "color": rgb, "level": self.brillo_color.valor}
        self._ejecutar(argumentos) if ya else self._luego(argumentos)
        if "respirar" in self.tarjetas_escena:
            self._pintar_muestra("respirar")

    def _escena(self, nombre: str) -> None:
        self._escena_actual = nombre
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
        if self._musica_andando():
            self._alternar_musica(reiniciar=True)
        else:
            self._repintar_tras_el_menu()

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
