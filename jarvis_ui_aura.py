"""Sección AURA (2026-12-15, pedido del usuario): todo lo de los aparatos de la casa en un solo lugar.

AURA está siempre a la vista, como Jarvis (2026-12-15, pedido del usuario): una insignia (``Insignia``: bombita
con el color de las luces, «AURA» y cuántas hay prendidas) a la izquierda del título de cada sección y, en Inicio,
al lado del orbe de J.A.R.V.I.S.; ya no está en la barra lateral ni en la barra de abajo de Inicio (TELE y CÁMARAS
tampoco: están adentro). SONIDO es el audio de la PC: sigue siendo una sección propia (pedido del usuario). Tocarla abre AURA en la última pestaña que se vio. Arriba de la sección, pestañas: HABITACIÓN (la habitación en 3D, ``jarvis_ui_habitacion``, 2026-12-16), LUCES (``jarvis_ui_luces``), ENCHUFES (``jarvis_ui_enchufes``, 2026-12-16), ENERGÍA (``jarvis_ui_energia``, 2026-12-22), TELE (``jarvis_ui_tele``) y CÁMARAS (``jarvis_ui_camaras``). Cada pestaña sigue siendo su propia página (``_pages``): así la navegación por voz
(«ve a las cámaras»), el rearmado por DPI y los eventos de cada una no cambian. El botón de AURA abre la última
pestaña que se vio.
"""

from __future__ import annotations

import tkinter as tk

import jarvis_theme as t
import jarvis_ui_kit as kit

PESTANAS = (("habitacion", "HABITACIÓN"), ("luces", "LUCES"), ("enchufes", "ENCHUFES"), ("energia", "ENERGÍA"), ("tele", "TELE"),
            ("camaras", "CÁMARAS"))
PAGINAS = frozenset(clave for clave, _ in PESTANAS)


def boton_de(pagina: str) -> str:
    """El botón de la barra lateral que se marca con esa página."""
    return "aura" if pagina in PAGINAS else "sistema" if pagina == "discos" else pagina


class Barra(kit.FilaFluida):
    """Las pestañas de AURA; si no entran, siguen en otra línea."""

    def __init__(self, padre: tk.Misc, app) -> None:
        super().__init__(padre, separacion=4)
        self.app = app
        self.botones: dict[str, tk.Label] = {}
        self.rayas: dict[str, tk.Frame] = {}
        for clave, texto in PESTANAS:
            celda = tk.Frame(self, bg=t.BG)
            self.agregar(celda)
            boton = tk.Label(celda, text=texto, bg=t.BG, fg=t.MUTED, font=("Consolas", 10, "bold"), padx=14, pady=7,
                             cursor="hand2")
            boton.pack()
            raya = tk.Frame(celda, bg=t.BG, height=2)
            raya.pack(fill="x")
            for widget in (celda, boton):
                widget.bind("<Button-1>", lambda _e, c=clave: app._show_page(c))
            self.botones[clave], self.rayas[clave] = boton, raya

    def marcar(self, pagina: str) -> None:
        for clave, boton in self.botones.items():
            activo = clave == pagina
            boton.configure(fg=t.CYAN if activo else t.MUTED, bg=t.BG)
            self.rayas[clave].configure(bg=t.CYAN if activo else t.BG)


def mostrar(app, pagina: str) -> None:
    """Muestra (y marca) la barra de pestañas en las páginas de AURA; en las demás la esconde."""
    for insignia in list(app.__dict__.get("_aura_insignias") or []):
        try:
            insignia.marcar(pagina in PAGINAS)
        except tk.TclError:
            app._aura_insignias.remove(insignia)
    barra = app.__dict__.get("_aura_barra")
    if barra is None:
        return
    if pagina in PAGINAS:
        app._ultima_aura = pagina
        barra.marcar(pagina)
        if not barra.winfo_ismapped():
            barra.grid()
    else:
        barra.grid_remove()


def _mezclar(a: str, b: str, cuanto: float) -> str:
    ra, ga, ba = (int(a[i:i + 2], 16) for i in (1, 3, 5))
    rb, gb, bb = (int(b[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % (round(ra + (rb - ra) * cuanto), round(ga + (gb - ga) * cuanto),
                              round(ba + (bb - ba) * cuanto))


class Insignia(tk.Frame):
    """«AURA» siempre a la vista: bombita con el halo del color de las luces, el nombre y cuántas están prendidas.
    Un clic abre AURA. ``app._aura_insignias`` las guarda a todas para pintarlas juntas (``pintar_insignias``).
    ``chica``: la de la barra lateral, al lado de «J.A.R.V.I.S.» (2027-01-02): ocupa el lugar que le
    dan y, si el texto no entra, se desliza como el título de «Sonando ahora» (pedido del usuario)."""

    def __init__(self, padre: tk.Misc, app, *, fuente: tuple = ("Segoe UI", 15, "bold"), fondo: str | None = None,
                 chica: bool = False) -> None:
        self.fondo = fondo or t.BG
        super().__init__(padre, bg=self.fondo, cursor="hand2")
        self.app = app
        self.chica = chica
        e = kit.escala(padre)
        self.lado = round((24 if chica else 34) * e)
        self.bombita = tk.Canvas(self, width=self.lado, height=self.lado, bg=self.fondo, highlightthickness=0)
        self.bombita.jarvis_colores_propios = True  # el halo lleva el color real de las luces
        self.bombita.pack(side="left")
        textos = tk.Frame(self, bg=self.fondo)
        textos.pack(side="left", fill="x", expand=chica, padx=(round((3 if chica else 6) * e), 0))
        self.nombre = tk.Label(textos, text="AURA", bg=self.fondo, fg=t.VIOLET, font=fuente, anchor="w")
        self.nombre.pack(anchor="w")
        if chica:  # la letra como texto: así la reconoce ``_refrescar_fuentes`` al cambiar de monitor
            self.detalle = kit.TextoDeslizante(textos, text="LUCES", bg=self.fondo, fg=t.MUTED, font="Consolas 7 bold")
            self.detalle.pack(fill="x")
        else:
            self.detalle = tk.Label(textos, text="LUCES", bg=self.fondo, fg=t.MUTED, font=("Consolas", 7, "bold"),
                                    anchor="w")
            self.detalle.pack(anchor="w")
        for widget in (self, self.bombita, textos, self.nombre, self.detalle):
            widget.bind("<Button-1>", lambda _e: app._show_page("aura"))
            widget.bind("<Enter>", lambda _e: self.nombre.configure(fg=t.ORB_BRIGHT_ALT), add="+")
            widget.bind("<Leave>", lambda _e: self._pintar_nombre(), add="+")
        self.activa = False
        self.datos = app.__dict__.get("_aura_resumen") or (0, 0, None)
        app.__dict__.setdefault("_aura_insignias", []).append(self)
        self.pintar(*self.datos)

    def _pintar_nombre(self) -> None:
        self.nombre.configure(fg=t.CYAN if self.activa else t.VIOLET)

    def marcar(self, activa: bool) -> None:
        self.activa = activa
        self._pintar_nombre()

    def pintar(self, prendidas: int, total: int, color: str | None) -> None:
        """``color``: el de la primera luz prendida (None: ninguna)."""
        if not self.winfo_exists():
            return
        self.datos = (prendidas, total, color)
        c, lado = self.bombita, round((24 if self.chica else 34) * kit.escala(self))
        if lado != self.lado:  # la ventana pasó a un monitor con otra escala
            self.lado = lado
            c.configure(width=lado, height=lado)
        c.delete("all")
        if prendidas and color:
            for i in range(7, 0, -1):
                r = lado / 2 * i / 7
                c.create_oval(lado / 2 - r, lado / 2 - r, lado / 2 + r, lado / 2 + r, outline="",
                              fill=_mezclar(self.fondo, color, 0.15 + 0.85 * (1 - i / 7) ** 1.5))
        else:
            r = lado * 0.2
            c.create_oval(lado / 2 - r, lado / 2 - r, lado / 2 + r, lado / 2 + r, outline=t.VIOLET,
                          width=max(1, round(lado / 17)))
        if not total:
            texto = "LUCES · TELE · CÁMARAS"
        elif prendidas:
            texto = f"{prendidas} LUZ PRENDIDA" if prendidas == 1 else f"{prendidas} LUCES PRENDIDAS"
        else:
            texto = "LUCES APAGADAS"
        if texto != self.detalle.cget("text"):  # igual: que no vuelva a empezar el deslizamiento
            self.detalle.configure(text=texto)


def pintar_insignias(app, focos: list[dict]) -> None:
    """Con los datos de las luces (``luces_datos``): todas las insignias de AURA a la vez."""
    from jarvis_ui_luces import color_de_estado

    prendidas = [f for f in focos if (f.get("estado") or {}).get("encendida")]
    color = color_de_estado(prendidas[0].get("estado")) if prendidas else None
    app._aura_resumen = (len(prendidas), len(focos), color)
    for insignia in list(app.__dict__.get("_aura_insignias") or []):
        try:
            insignia.pintar(*app._aura_resumen)
        except tk.TclError:
            app._aura_insignias.remove(insignia)
