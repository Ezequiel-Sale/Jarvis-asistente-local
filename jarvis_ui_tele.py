"""Página 📺 TELE, igual que la pestaña «Tele» de la app del celular (2026-12-02, pedido del usuario;
antes, 2026-11-23, era la del lienzo «Vista Televisor de Jarvis»).

Encabezado «CONTROL DE LA TELE» con el botón de encendido redondo (rojo si la tele está prendida: la
apaga; si no, la prende), el estado centrado («● TELE ENCENDIDA» y debajo nombre · app · volumen), la
cruz circular con OK, Atrás/Inicio/Pausa, la píldora [− VOL +] con Silencio, Retroceder/Panel/Adelantar,
ENTRADAS (HDMI 1–4) y APLICACIONES en una grilla de botones del mismo ancho.

Adaptada al escritorio: con la ventana ancha, el control va a la izquierda y entradas y apps a la
derecha; angosta, todo en una columna. Las apps calculan cuántas entran por fila. Las formas
redondeadas y los íconos se dibujan en un ``Canvas`` (Tk no redondea marcos ni muestra los íconos del
celular) y se redibujan con los colores del tema de ese momento, así el cambio de tema
(``recolorear`` o el redibujo) los encuentra. Los botones llaman a ``app._tv_button(accion)``; el
estado lo pinta ``JarvisUIMixin._paint_tv_status`` (que delega en ``app._tv_pintar_estado``) y las apps
llegan por ``app._render_tv_apps(lista)``, igual que antes.
"""

from __future__ import annotations

import math
import tkinter as tk
from tkinter import ttk

import jarvis_theme as t

ANCHO_DOS_COLUMNAS = 900  # px del contenido: menos, y todo va en una columna
ANCHO_CONTROL = 440
ANCHO_APP = 190  # px por app en la grilla
DIAMETRO_CRUZ = 300
RADIO = 12  # esquinas de los botones, como en el celular


def columnas_para(ancho: int, por_columna: int, minimo: int = 1, maximo: int = 6) -> int:
    """Cuántas columnas de ``por_columna`` px entran en ``ancho``."""
    return max(minimo, min(maximo, int(ancho // por_columna)))


def repartir(anchos: list[int], disponible: int, separacion: int = 8) -> list[int]:
    """Fila de cada etiqueta en un acomodo «de corrido»: las que no entran en el ancho que queda pasan
    a la fila siguiente. Ya no se usa en esta página (eran las frases de voz); lo usa el panel de
    Rutinas."""
    filas, fila, usado = [], 0, 0
    for ancho in anchos:
        if usado and usado + separacion + ancho > disponible:
            fila, usado = fila + 1, 0
        usado += (separacion if usado else 0) + ancho
        filas.append(fila)
    return filas


def texto_estado(corto: str, tono: str) -> str:
    """«● TELE ENCENDIDA» / «● TELE APAGADA» / «● SIN CONEXIÓN», como el celular."""
    if tono == "on":
        return "●  TELE ENCENDIDA"
    if corto.casefold() == "apagada":
        return "●  TELE APAGADA"
    return f"●  {corto.upper()}"


def texto_detalle(nombre: str, corto: str, detalle: str, tono: str) -> str:
    """Debajo del estado: «TV de Habitación · YouTube · Volumen 8» con la tele prendida."""
    if tono == "on":
        return " · ".join(p for p in (nombre, detalle) if p)
    if corto.casefold() == "apagada":
        return f"{nombre} en reposo: el botón de encendido la prende."
    return detalle


def puntos_redondeados(x0: float, y0: float, x1: float, y1: float, r: float) -> list[float]:
    """Polígono suave con esquinas redondeadas (``create_polygon(..., smooth=True)``)."""
    r = max(1.0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    return [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
            x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]


def icono(c: tk.Canvas, nombre: str, x: float, y: float, s: float, color: str, grosor: float = 2) -> None:
    """Íconos de línea, como los del celular, centrados en (x, y) con lado ``s``."""
    h = s / 2
    opciones = {"fill": color, "width": grosor, "capstyle": "round", "joinstyle": "round", "tags": ("icono",)}
    if nombre == "atras":  # flecha que vuelve
        c.create_arc(x - h * 0.55, y - h * 0.75, x + h * 0.95, y + h * 0.75, start=-90, extent=180,
                     style="arc", outline=color, width=grosor, tags=("icono",))
        c.create_line(x + h * 0.2, y - h * 0.75, x - h * 0.75, y - h * 0.75, **opciones)
        c.create_line(x - h * 0.35, y - h * 1.1, x - h * 0.75, y - h * 0.75, x - h * 0.35, y - h * 0.4, **opciones)
    elif nombre == "inicio":
        c.create_line(x - h * 0.9, y - h * 0.05, x, y - h * 0.9, x + h * 0.9, y - h * 0.05, **opciones)
        c.create_line(x - h * 0.65, y - h * 0.25, x - h * 0.65, y + h * 0.85, x + h * 0.65, y + h * 0.85,
                      x + h * 0.65, y - h * 0.25, **opciones)
    elif nombre == "play":
        c.create_polygon(x - h * 0.55, y - h * 0.8, x + h * 0.8, y, x - h * 0.55, y + h * 0.8, fill=color,
                         outline=color, joinstyle="round", tags=("icono",))
    elif nombre in ("retroceder", "adelantar"):
        d = -1 if nombre == "retroceder" else 1
        for desplazar in (-0.45, 0.45):
            cx = x + desplazar * h
            c.create_polygon(cx - d * h * 0.45, y - h * 0.6, cx + d * h * 0.45, y, cx - d * h * 0.45, y + h * 0.6,
                             fill="", outline=color, width=grosor, joinstyle="round", tags=("icono",))
    elif nombre == "panel":  # el sol/engranaje del celular
        r = h * 0.38
        c.create_oval(x - r, y - r, x + r, y + r, outline=color, width=grosor, tags=("icono",))
        for i in range(8):
            a = math.radians(i * 45)
            c.create_line(x + math.cos(a) * h * 0.65, y + math.sin(a) * h * 0.65, x + math.cos(a) * h * 0.95,
                          y + math.sin(a) * h * 0.95, **opciones)
    elif nombre == "silencio":
        c.create_polygon(x - h * 0.9, y - h * 0.3, x - h * 0.5, y - h * 0.3, x - h * 0.05, y - h * 0.75,
                         x - h * 0.05, y + h * 0.75, x - h * 0.5, y + h * 0.3, x - h * 0.9, y + h * 0.3,
                         fill="", outline=color, width=grosor, joinstyle="round", tags=("icono",))
        c.create_line(x + h * 0.3, y - h * 0.35, x + h * 0.95, y + h * 0.35, **opciones)
        c.create_line(x + h * 0.3, y + h * 0.35, x + h * 0.95, y - h * 0.35, **opciones)
    elif nombre == "energia":
        c.create_arc(x - h * 0.8, y - h * 0.8, x + h * 0.8, y + h * 0.8, start=55, extent=-290, style="arc",
                     outline=color, width=grosor, tags=("icono",))
        c.create_line(x, y - h * 1.0, x, y - h * 0.1, **opciones)
    elif nombre in ("arriba", "abajo", "izquierda", "derecha"):
        dx, dy = {"arriba": (0, -1), "abajo": (0, 1), "izquierda": (-1, 0), "derecha": (1, 0)}[nombre]
        lx, ly = -dy, dx  # perpendicular
        c.create_line(x - dx * h * 0.3 + lx * h * 0.6, y - dy * h * 0.3 + ly * h * 0.6, x + dx * h * 0.3,
                      y + dy * h * 0.3, x - dx * h * 0.3 - lx * h * 0.6, y - dy * h * 0.3 - ly * h * 0.6,
                      **opciones)


class Boton(tk.Canvas):
    """Botón redondeado dibujado (fondo, borde y contenido) que se redibuja con su ancho y con los
    colores del tema de ese momento. ``dibujar(c, ancho, alto)`` pinta el contenido; ``accion(x)``
    recibe dónde se hizo clic (para la píldora de volumen)."""

    def __init__(self, padre, alto: int, dibujar, accion, *, fondo: str = "PANEL", borde: str = "BORDER",
                 ancho: int = 60, ovalo: bool = False) -> None:
        super().__init__(padre, height=alto, width=ancho, bg=t.BG, highlightthickness=0, bd=0, cursor="hand2")
        self._dibujar, self._accion = dibujar, accion
        self._fondo, self._borde, self._ovalo = fondo, borde, ovalo
        self._encima = False
        self.bind("<Configure>", lambda _e: self.redibujar())
        self.bind("<Enter>", lambda _e: self._resaltar(True))
        self.bind("<Leave>", lambda _e: self._resaltar(False))
        self.bind("<Button-1>", lambda e: self._accion(e.x))
        self.redibujar()  # ya con contenido, aunque la ventana todavía no se vea (sin <Configure>)

    def configurar(self, *, fondo: str | None = None, borde: str | None = None) -> None:
        self._fondo = fondo or self._fondo
        self._borde = borde or self._borde
        self.redibujar()

    def _resaltar(self, encima: bool) -> None:
        self._encima = encima
        self.itemconfigure("fondo", fill=getattr(t, "HOVER") if encima else self._color_fondo())

    def _color_fondo(self) -> str:
        return self._fondo if self._fondo.startswith("#") else getattr(t, self._fondo)

    def redibujar(self) -> None:
        ancho, alto = self.winfo_width(), self.winfo_height()
        if ancho < 4:
            ancho, alto = int(self.cget("width")), int(self.cget("height"))
        self.delete("all")
        self.configure(bg=self.master.cget("bg"))
        borde = self._borde if self._borde.startswith("#") else getattr(t, self._borde)
        fondo = getattr(t, "HOVER") if self._encima else self._color_fondo()
        if self._ovalo:
            self.create_oval(1, 1, ancho - 2, alto - 2, fill=fondo, outline=borde, width=1, tags=("fondo",))
        else:
            self.create_polygon(puntos_redondeados(1, 1, ancho - 2, alto - 2, RADIO * escala(self)), smooth=True,
                                fill=fondo, outline=borde, width=1, tags=("fondo",))
        self._dibujar(self, ancho, alto)


def escala(widget: tk.Misc) -> float:
    """Píxeles del lienzo según el DPI (las fuentes en puntos ya escalan solas)."""
    try:
        return max(1.0, float(widget.winfo_fpixels("1i")) / 96)
    except tk.TclError:
        return 1.0


def construir(app, page: tk.Frame) -> None:
    import jarvis_tv

    e = escala(page)

    def px(valor: float) -> int:
        return round(valor * e)

    # --- Página con scroll ------------------------------------------------------------------
    marco = tk.Frame(page, bg=t.BG)
    marco.pack(fill="both", expand=True)
    lienzo = tk.Canvas(marco, bg=t.BG, highlightthickness=0, bd=0)
    barra = ttk.Scrollbar(marco, orient="vertical", command=lienzo.yview, style="Jarvis.Vertical.TScrollbar")
    lienzo.configure(yscrollcommand=barra.set)
    barra.pack(side="right", fill="y", padx=(0, 4), pady=8)
    lienzo.pack(side="left", fill="both", expand=True)
    cuerpo = tk.Frame(lienzo, bg=t.BG, padx=px(24), pady=px(8))
    ventana = lienzo.create_window((0, 0), window=cuerpo, anchor="nw")
    cuerpo.bind("<Configure>", lambda _e: lienzo.configure(scrollregion=lienzo.bbox("all")))
    lienzo.bind("<Configure>", lambda ev: lienzo.itemconfigure(ventana, width=ev.width))
    cuerpo.jarvis_scroll = lienzo  # rueda del ratón (ver _on_mousewheel)
    lienzo.jarvis_scroll = lienzo

    def enviar(accion: str):
        return lambda _x=None: app._tv_button(accion)

    def rotulo(padre, texto: str) -> tk.Label:
        """Título de sección espaciado, como «ENTRADAS» en el celular."""
        return tk.Label(padre, text=" ".join(texto), bg=t.BG, fg=t.MUTED, font=("Consolas", 10, "bold"))

    # --- Encabezado: título y encendido ---------------------------------------------------
    cabecera = tk.Frame(cuerpo, bg=t.BG)
    cabecera.pack(fill="x", pady=(px(6), 0))
    titulos = tk.Frame(cabecera, bg=t.BG)
    titulos.pack(side="left")
    # El nombre J.A.R.V.I.S. ya está en la barra lateral: acá solo el subtítulo del celular.
    tk.Label(titulos, text=" ".join("CONTROL DE LA TELE"), bg=t.BG, fg=t.MUTED,
             font=("Consolas", 11, "bold")).pack(anchor="w", pady=(px(12), 0))
    estado_tv = {"prendida": None}

    def dibujar_energia(c: tk.Canvas, ancho: int, alto: int) -> None:
        prendida = estado_tv["prendida"] is True
        icono(c, "energia", ancho / 2, alto / 2 + px(1), px(22), t.ERROR if prendida else t.MUTED, px(2.4))

    def alternar_energia(_x=None) -> None:
        app._tv_button("power_off" if estado_tv["prendida"] is True else "power_on")

    energia = Boton(cabecera, px(52), dibujar_energia, alternar_energia, fondo="PANEL_LIGHT",
                    borde="BORDER_STRONG", ancho=px(52), ovalo=True)
    energia.pack(side="right")
    app.tv_power = energia
    app._tv_power_toggle = alternar_energia
    tk.Frame(cuerpo, bg=t.BORDER, height=1).pack(fill="x", pady=(px(14), px(14)))

    # --- Estado centrado ----------------------------------------------------------------------
    app.tv_page_pill = tk.Label(cuerpo, text="●  CONECTANDO…", bg=t.BG, fg=t.MUTED, font=("Consolas", 12, "bold"))
    app.tv_page_pill.pack()
    app.tv_page_detail = tk.Label(cuerpo, text="Conectando con la tele…", bg=t.BG, fg=t.MUTED,
                                  font=("Segoe UI", 11), justify="center")
    app.tv_page_detail.pack(pady=(px(4), px(18)))
    app.tv_page_name = tk.Label(cuerpo, text="La tele")  # el nombre va en el detalle; se guarda acá

    def pintar_estado(nombre: str, corto: str, detalle: str, tono: str) -> None:
        app.tv_page_name.configure(text=nombre)
        color = {"on": t.ORB_BRIGHT, "error": t.ERROR}.get(tono, t.MUTED)
        app.tv_page_pill.configure(text=texto_estado(corto, tono), fg=color)
        app.tv_page_detail.configure(text=texto_detalle(nombre, corto, detalle, tono) or " ")
        prendida = True if tono == "on" else (False if corto.casefold() == "apagada" else None)
        if prendida != estado_tv["prendida"]:
            estado_tv["prendida"] = prendida
            fondo = t.mezclar(t.PANEL, t.ERROR, 0.22) if prendida else "PANEL_LIGHT"
            energia.configurar(fondo=fondo, borde="ERROR" if prendida else "BORDER_STRONG")

    app._tv_pintar_estado = pintar_estado

    # --- Columnas: control | entradas y apps ------------------------------------------------
    columnas = tk.Frame(cuerpo, bg=t.BG)
    columnas.pack(fill="x")
    izquierda = tk.Frame(columnas, bg=t.BG)
    derecha = tk.Frame(columnas, bg=t.BG)

    # Cruz circular
    lado = px(DIAMETRO_CRUZ)
    cruz = tk.Canvas(izquierda, width=lado, height=lado, bg=t.BG, highlightthickness=0, bd=0, cursor="hand2")
    cruz.pack(pady=(0, px(22)))
    flechas = {"up": ("arriba", 90), "down": ("abajo", 270), "left": ("izquierda", 180), "right": ("derecha", 0)}
    resaltada = {"zona": None}

    def zona_en(x: float, y: float) -> str | None:
        c = lado / 2
        distancia = math.hypot(x - c, y - c)
        if distancia <= px(50):
            return "ok"
        if distancia > lado / 2 - px(2):
            return None
        angulo = math.degrees(math.atan2(c - y, x - c)) % 360
        return min(flechas, key=lambda a: min(abs(angulo - flechas[a][1]), 360 - abs(angulo - flechas[a][1])))

    def dibujar_cruz() -> None:
        cruz.delete("all")
        cruz.configure(bg=t.BG)
        c, r = lado / 2, lado / 2 - px(2)
        cruz.create_oval(c - r, c - r, c + r, c + r, fill=t.PANEL, outline=t.BORDER_STRONG, width=1)
        ri = r - px(14)
        cruz.create_oval(c - ri, c - ri, c + ri, c + ri, fill=t.PANEL_LIGHT, outline=t.BORDER, width=1)
        for accion, (nombre, angulo) in flechas.items():
            rad = math.radians(angulo)
            x, y = c + math.cos(rad) * r * 0.66, c - math.sin(rad) * r * 0.66
            color = t.TEXT if resaltada["zona"] == accion else t.ORB_BRIGHT
            icono(cruz, nombre, x, y, px(30), color, px(2.6))
        ok_r = px(50)
        fondo_ok = t.HOVER if resaltada["zona"] == "ok" else t.CYAN_DARK
        cruz.create_oval(c - ok_r, c - ok_r, c + ok_r, c + ok_r, fill=fondo_ok, outline=t.CYAN, width=1)
        cruz.create_text(c, c, text="O K", fill=t.TEXT, font=("Segoe UI", 17, "bold"))

    def mover_cruz(ev) -> None:
        zona = zona_en(ev.x, ev.y)
        if zona != resaltada["zona"]:
            resaltada["zona"] = zona
            dibujar_cruz()

    cruz.bind("<Motion>", mover_cruz)
    cruz.bind("<Leave>", lambda _e: (resaltada.update(zona=None), dibujar_cruz()))
    cruz.bind("<Button-1>", lambda ev: (zona := zona_en(ev.x, ev.y)) and app._tv_button(zona))
    dibujar_cruz()
    app._tv_dibujar_cruz, app._tv_cruz, app._tv_zona_en = dibujar_cruz, cruz, zona_en

    def baldosa(padre, nombre_icono: str, texto: str, accion: str) -> Boton:
        """Ícono arriba y nombre debajo (Atrás, Inicio, Pausa…)."""
        def dibujar(c: tk.Canvas, ancho: int, alto: int) -> None:
            icono(c, nombre_icono, ancho / 2, alto / 2 - px(10), px(20), t.CYAN, px(2.2))
            c.create_text(ancho / 2, alto / 2 + px(16), text=texto, fill=t.TEXT, font=("Segoe UI", 11, "bold"))
        return Boton(padre, px(70), dibujar, enviar(accion))

    def fila(padre, *botones) -> None:
        linea = tk.Frame(padre, bg=t.BG)
        linea.pack(fill="x", pady=(0, px(10)))
        for i, b in enumerate(botones):
            linea.grid_columnconfigure(i, weight=1, uniform="fila")
            b.grid(in_=linea, row=0, column=i, sticky="ew", padx=(0 if i == 0 else px(5), 0 if i == len(botones) - 1
                                                                    else px(5)))
            b.tk.call("raise", b._w, linea._w)  # se crearon antes que la fila: sin esto, la fila los tapa

    controles = tk.Frame(izquierda, bg=t.BG)
    controles.pack(fill="x")
    tk.Frame(izquierda, bg=t.BG, width=px(ANCHO_CONTROL), height=0).pack()  # ancho fijo del control
    fila(controles, baldosa(controles, "atras", "Atrás", "back"), baldosa(controles, "inicio", "Inicio", "home"),
         baldosa(controles, "play", "Pausa", "play_pause"))

    def dibujar_volumen(c: tk.Canvas, ancho: int, alto: int) -> None:
        c.create_text(ancho * 0.18, alto / 2, text="−", fill=t.TEXT, font=("Segoe UI", 18, "bold"))
        c.create_text(ancho / 2, alto / 2, text="V O L", fill=t.MUTED, font=("Consolas", 10, "bold"))
        c.create_text(ancho * 0.82, alto / 2, text="+", fill=t.TEXT, font=("Segoe UI", 18, "bold"))

    volumen = Boton(controles, px(58), dibujar_volumen, lambda x: app._tv_button(
        "volume_down" if x < volumen.winfo_width() / 2 else "volume_up"), borde="BORDER_STRONG")

    def dibujar_silencio(c: tk.Canvas, ancho: int, alto: int) -> None:
        letra = ("Segoe UI", 12, "bold")
        medida = px(10) + (len("Silencio") * px(8))
        x = ancho / 2 - medida / 2
        icono(c, "silencio", x, alto / 2, px(20), t.VIOLET, px(2))
        c.create_text(x + px(18), alto / 2, text="Silencio", fill=t.TEXT, font=letra, anchor="w")

    silencio = Boton(controles, px(58), dibujar_silencio, enviar("mute"), borde="BORDER_STRONG")
    fila(controles, volumen, silencio)
    fila(controles, baldosa(controles, "retroceder", "Retroceder", "rewind"),
         baldosa(controles, "panel", "Panel", "settings"), baldosa(controles, "adelantar", "Adelantar", "forward"))

    # Entradas
    rotulo(derecha, "ENTRADAS").pack(anchor="w", pady=(px(4), px(10)))
    entradas = tk.Frame(derecha, bg=t.BG)
    entradas.pack(fill="x")
    for n in range(1, 5):
        entradas.grid_columnconfigure(n - 1, weight=1, uniform="hdmi")

        def dibujar_hdmi(c: tk.Canvas, ancho: int, alto: int, n=n) -> None:
            c.create_text(ancho / 2, alto / 2, text=f"HDMI {n}", fill=t.ORB_BRIGHT, font=("Segoe UI", 12, "bold"))
        Boton(entradas, px(50), dibujar_hdmi, enviar(f"hdmi{n}")).grid(
            row=0, column=n - 1, sticky="ew", padx=(0 if n == 1 else px(4), 0 if n == 4 else px(4)))

    # Aplicaciones
    rotulo(derecha, "APLICACIONES").pack(anchor="w", pady=(px(22), px(10)))
    rejilla = tk.Frame(derecha, bg=t.BG)
    rejilla.pack(fill="x")
    estado_apps = {"lista": [], "columnas": 0, "dibujadas": None}

    def boton_app(clave: str, nombre: str) -> Boton:
        def dibujar(c: tk.Canvas, ancho: int, alto: int) -> None:
            c.create_text(ancho / 2, alto / 2, text=nombre, fill=t.TEXT, font=("Segoe UI", 11, "bold"),
                          width=max(40, ancho - px(16)), justify="center")
        return Boton(rejilla, px(56), dibujar, enviar(f"app:{clave}"))

    def dibujar_grilla(*_args) -> None:
        if not rejilla.winfo_exists():
            return
        lista = estado_apps["lista"]
        columnas_n = estado_apps["columnas"] or 3
        clave = (tuple(lista), columnas_n)
        if clave == estado_apps["dibujadas"]:
            return
        estado_apps["dibujadas"] = clave
        for hijo in rejilla.winfo_children():
            hijo.destroy()
        for col in range(6):
            rejilla.grid_columnconfigure(col, weight=1 if col < columnas_n else 0,
                                         uniform="app" if col < columnas_n else "")
        for i, (clave_app, nombre) in enumerate(lista):
            columna = i % columnas_n
            boton_app(clave_app, nombre).grid(row=i // columnas_n, column=columna, sticky="ew", pady=(0, px(10)),
                                              padx=(0 if columna == 0 else px(5),
                                                    0 if columna == columnas_n - 1 else px(5)))

    def dibujar_apps(lista) -> None:
        """Lista de apps (fijas + aprendidas): la llama ``_refresh_tv_views``."""
        lista = [tuple(x) for x in lista]
        if lista == estado_apps["lista"] and estado_apps["dibujadas"] is not None:
            return
        estado_apps["lista"] = lista
        app._tv_apps_key = list(lista)
        dibujar_grilla()

    app._tv_apps_grid, app._tv_apps_key = rejilla, None
    app._render_tv_apps = dibujar_apps

    # --- Acomodo según el ancho --------------------------------------------------------------
    estado_ancho = {"modo": None}

    def acomodar(evento=None) -> None:
        ancho = (evento.width if evento is not None else cuerpo.winfo_width()) - px(48)
        if ancho < 200:
            return
        dos = ancho >= px(ANCHO_DOS_COLUMNAS)
        if dos != estado_ancho["modo"]:
            estado_ancho["modo"] = dos
            app._tv_columnas = 2 if dos else 1
            izquierda.grid_forget()
            derecha.grid_forget()
            if dos:
                columnas.grid_columnconfigure(0, weight=0, minsize=px(ANCHO_CONTROL))
                columnas.grid_columnconfigure(1, weight=1)
                izquierda.grid(row=0, column=0, sticky="nw")
                derecha.grid(row=0, column=1, sticky="new", padx=(px(28), 0))
            else:
                columnas.grid_columnconfigure(0, weight=1, minsize=0)
                columnas.grid_columnconfigure(1, weight=0)
                izquierda.grid(row=0, column=0, sticky="n", pady=(0, px(8)))
                derecha.grid(row=1, column=0, sticky="new")
        ancho_derecha = ancho - px(ANCHO_CONTROL) - px(28) if dos else ancho
        estado_apps["columnas"] = columnas_para(ancho_derecha, px(ANCHO_APP), maximo=3 if not dos else 6)
        dibujar_grilla()

    import jarvis_ui_kit

    # Al terminar el arrastre del borde, no con cada píxel (2026-11-24: se trababa).
    cuerpo.bind("<Configure>", lambda ev: jarvis_ui_kit.postergar(cuerpo, lambda: acomodar(ev), clave="acomodar"),
                add="+")

    def redibujar_todo() -> None:
        """Con otro tema: las formas dibujadas se vuelven a pintar con los colores nuevos."""
        if not cruz.winfo_exists():
            return
        if estado_tv["prendida"] is True:  # el rojo del encendido se mezcla con el fondo del tema
            energia.configurar(fondo=t.mezclar(t.PANEL, t.ERROR, 0.22))
        dibujar_cruz()
        pendientes = [page]
        while pendientes:
            w = pendientes.pop()
            pendientes.extend(w.winfo_children())
            if isinstance(w, Boton):
                w.redibujar()

    app._tv_redibujar = redibujar_todo
    dibujar_apps([(clave, nombre) for clave, (nombre, _enlace) in jarvis_tv.APPS.items()])
