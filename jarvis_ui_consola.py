"""El diseño «Consola» de AURA (2026-12-21, elegido por el usuario para Luces y para Enchufes): lo que las dos vistas
comparten.

A la izquierda, una lista (``Fila``: un aro, el nombre, cómo está y el interruptor) y una caja debajo; a la derecha, el
panel de lo elegido. ``Consola`` arma el marco (cabecera con ⟳ y «Cuenta de Tuya», el mensaje y las tres piezas) y lo
acomoda: con poco ancho el panel pasa abajo de la lista, y con una ventana baja se desplaza con la rueda. Cada vista arma
lo suyo en ``_armar_lista``, ``_armar_pie`` y ``_armar_panel``.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

import jarvis_theme as t
import jarvis_ui_kit as kit

ANCHO_LISTA, ANCHO_PANEL = 240, 340  # con menos lugar que los dos juntos, el panel pasa abajo de la lista
SEPARACION = 14
LADO_ARO = 38


def rgb(color: str) -> tuple[int, int, int]:
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


class Fila:
    """Una cosa de la lista. Se arma una vez y después solo se actualiza (``poner``). Cada vista pone su aro
    (``_crear_aro``) y qué hace el interruptor (``_alternar``)."""

    def __init__(self, vista: "Consola", clave: str) -> None:
        e, self.vista, self.clave = vista.e, vista, clave
        self.fondo = "PANEL"
        self.marco = tk.Frame(vista.lista, bg=t.PANEL, highlightthickness=1, highlightbackground=t.BORDER,
                              padx=round(10 * e), pady=round(8 * e), cursor="hand2")
        self.marco.pack(fill="x", pady=(0, round(6 * e)))
        self.aro = self._crear_aro(round(LADO_ARO * e))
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

    def _crear_aro(self, lado: int):
        raise NotImplementedError

    def _alternar(self, encendida: bool) -> None:
        raise NotImplementedError

    def poner(self, nombre: str, detalle: str, encendida: bool | None, elegida: bool) -> None:
        """``encendida=None``: no contesta (el interruptor queda gris)."""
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
        self.interruptor = kit.interruptor(self.caja_interruptor, encendida, lambda: self._alternar(bool(encendida)),
                                           fondo=self.fondo)
        self.interruptor.pack()


class Consola:
    texto_buscar: str | None = "＋  Buscar aparatos nuevos"  # None: sin ese botón (AURA → Energía)
    pie_estirado = True  # la caja de abajo a la izquierda llega hasta donde termina el panel
    con_cuenta = True  # «☁ CUENTA DE TUYA» en la cabecera

    def __init__(self, app, page: tk.Frame) -> None:
        self.app, self.page = app, page
        self.e = e = kit.escala(page)
        self.seleccion: str | None = None
        self.filas: dict[str, Fila] = {}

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
        if self.con_cuenta:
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
        self.lista = tk.Frame(self.caja_lista, bg=t.BG)
        self.lista.pack(fill="x")
        if self.texto_buscar:
            kit.boton(self.caja_lista, self.texto_buscar, self._buscar, fondo="PANEL", pady=round(9 * e), anchor="w",
                      font=("Segoe UI", 10)).pack(fill="x", pady=(0, round(10 * e)))
        self.panel = tk.Frame(self.cuerpo, bg=t.PANEL, highlightthickness=1, highlightbackground=t.BORDER,
                              padx=round(18 * e), pady=round(16 * e))
        self.pie = tk.Frame(self.cuerpo, bg=t.PANEL, highlightthickness=1, highlightbackground=t.BORDER,
                            padx=round(12 * e), pady=round(12 * e))
        self._armar_pie(self.pie)
        self._abajo: bool | None = None
        self.cuerpo.bind("<Configure>", lambda ev: self._acomodar(ev.width))
        self._acomodar((ANCHO_LISTA + SEPARACION + ANCHO_PANEL) * e)
        self._armar_panel(self.panel)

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
            self.pie.grid(row=2, column=0, sticky="nsew")
        else:
            self.panel.grid(row=0, column=1, rowspan=2, sticky="nsew", padx=(separacion, 0), pady=0)
            self.pie.grid(row=1, column=0, sticky="nsew" if self.pie_estirado else "new")

    def _etiqueta(self, padre: tk.Misc, texto: str) -> tk.Label:
        etiqueta = tk.Label(padre, text=texto, bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 10), width=9, anchor="w",
                            padx=0, bd=0)
        etiqueta.pack(side="left")
        return etiqueta

    def _armar_titulo(self, padre: tk.Frame, dibujo: tk.Canvas) -> None:
        """Arriba del panel: el dibujo grande, el lugar, el nombre, cómo está y ⚙."""
        e = self.e
        dibujo.pack(side="left")
        self.ajustes = tk.Label(padre, text="⚙", bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 14), cursor="hand2")
        self.ajustes.pack(side="right", anchor="n")
        self.ajustes.bind("<Button-1>", lambda _e: self._abrir_ajustes())
        textos = tk.Frame(padre, bg=t.PANEL)
        textos.pack(side="left", fill="x", expand=True, padx=(round(18 * e), round(8 * e)))
        self.lugar = tk.Label(textos, text="", bg=t.PANEL, fg=t.VIOLET, font=("Consolas", 9, "bold"), anchor="w", padx=0, bd=0)
        self.lugar.pack(fill="x")
        self.nombre = kit.TextoDeslizante(textos, bg=t.PANEL, fg=t.TEXT, font=("Segoe UI", 18, "bold"))
        self.nombre.pack(fill="x")
        self.detalle = kit.nota(textos, "")
        self.detalle.configure(padx=0, bd=0)
        self.detalle.pack(fill="x")

    def _armar_minutos(self, panel: tk.Frame, rapidos: tuple[int, ...], al_elegir, *, al_pie: bool = True) -> None:
        """«Apagar en»: 15′ · 30′ · 1 h · 2 h · ✕, al pie del panel o donde se lo llame."""
        e = self.e
        fila = tk.Frame(panel, bg=t.PANEL)
        if al_pie:
            fila.pack(fill="x", side="bottom", pady=(round(12 * e), 0))
        else:
            fila.pack(fill="x", pady=(0, round(12 * e)))
        self._etiqueta(fila, "Apagar en")
        self.chips_minutos: dict[int, tk.Button] = {}
        for minutos in (*rapidos, 0):
            texto = "✕" if not minutos else (f"{minutos}′" if minutos < 60 else f"{minutos // 60} h")
            chip = kit.boton(fila, texto, lambda m=minutos: al_elegir(m), fg="ERROR" if not minutos else None,
                             padx=round(6 * e), pady=round(6 * e))
            chip.pack(side="left", fill="x", expand=True, padx=(0 if minutos == rapidos[0] else round(6 * e), 0))
            self.chips_minutos[minutos] = chip

    def _pintar_minutos(self, restantes: int) -> None:
        """Resalta el que corresponde a lo que falta para que se apague."""
        rapidos = [m for m in self.chips_minutos if m]
        for minutos, chip in self.chips_minutos.items():
            activo = bool(minutos) and restantes and abs(restantes - minutos) < minutos * 0.5 and \
                minutos == min((m for m in rapidos if m >= restantes), default=0)
            chip.configure(bg=t.CYAN if activo else t.PANEL_LIGHT,
                           fg=t.BG if activo else (t.ERROR if not minutos else t.ORB_BRIGHT))

    def _rehacer_filas(self, claves: list[str], clase) -> None:
        """Las filas solo se arman de nuevo si cambió qué hay en la lista."""
        if claves != list(self.filas):
            for fila in self.filas.values():
                fila.marco.destroy()
            self.filas = {clave: clase(self, clave) for clave in claves}

    def mostrar(self, texto: str) -> None:
        if self.page.winfo_exists():
            self.estado.configure(text=texto, fg=t.CYAN)

    def mostrar_error(self, texto: str) -> None:
        if self.page.winfo_exists():
            self.estado.configure(text=texto, fg=t.ERROR)

    # --- Lo que pone cada vista ---
    def _armar_pie(self, caja: tk.Frame) -> None:
        raise NotImplementedError

    def _armar_panel(self, panel: tk.Frame) -> None:
        raise NotImplementedError

    def _elegir(self, clave: str) -> None:
        raise NotImplementedError

    def _abrir_ajustes(self) -> None:
        raise NotImplementedError

    def _buscar(self) -> None:
        raise NotImplementedError

    def _cuenta(self) -> None:
        raise NotImplementedError

    def entrar(self) -> None:
        raise NotImplementedError
