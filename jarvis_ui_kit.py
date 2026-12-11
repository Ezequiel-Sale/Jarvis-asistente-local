"""Piezas de interfaz compartidas por las vistas rediseñadas (2026-11-24, diseño en el lienzo «Vistas Sistema,
Programas, Mensajes, Tareas y Ajustes»): interruptor, tarjeta, títulos de sección, botones y una rejilla que
pone tantas columnas como entren.

Los colores se leen de ``jarvis_theme`` por nombre de token en el momento de dibujar (``color``), así un cambio
de tema no deja colores viejos en lo que se dibuja después.
"""

from __future__ import annotations

import logging
import tkinter as tk

import jarvis_theme


def color(token: str) -> str:
    return getattr(jarvis_theme, token)


DEMORA_AJUSTE_MS = 90

FACTOR_LETRA_MIN = 0.75
LETRA_MINIMA = 9  # pt: al achicar, ninguna letra baja de acá (las de 9 o menos quedan como están)


def factor_letra(ancho: int, ancho_diseno: float, minimo: float = FACTOR_LETRA_MIN) -> float:
    """Cuánto achicar las letras para ``ancho`` px si el diseño pide ``ancho_diseno``: de ``minimo`` a 1, en
    pasos de 0,05 (así arrastrar el borde no rehace las letras por cada píxel)."""
    if ancho_diseno <= 0:
        return 1.0
    return round(max(minimo, min(1.0, ancho / ancho_diseno)) * 20) / 20


def escalar_letras(raiz: tk.Misc, factor: float, *, excluir: tuple[tk.Misc, ...] = ()) -> None:
    """Las letras de ``raiz`` y de todo lo que tiene adentro, al ``factor`` de su tamaño de diseño (2026-12-11).
    El tamaño de diseño es el que tenía cada una la primera vez, o el que le puso el código después. ``raiz``
    guarda el factor: lo que aparezca más tarde adentro lo toma al mostrarse (``escalar_al_mapear``)."""
    for widget in excluir:
        widget.__dict__["_jarvis_sin_escalar"] = True
    raiz.__dict__["_jarvis_factor"] = factor
    pendientes: list[tk.Misc] = [raiz]
    while pendientes:
        widget = pendientes.pop()
        pendientes.extend(widget.winfo_children())
        try:
            _escalar_uno(widget, factor)
        except (tk.TclError, TypeError, ValueError):
            logging.debug("No pude escalar la letra de %s.", widget, exc_info=True)  # una no frena al resto


def _escalar_uno(widget: tk.Misc, factor: float) -> None:
    if widget.__dict__.get("_jarvis_sin_escalar"):
        return
    try:
        actual = widget.cget("font")
    except tk.TclError:
        return  # marcos, lienzos: sin letra propia
    partes = _partes(widget, actual)
    try:
        tam = int(partes[1])
    except (IndexError, ValueError):
        return  # fuente con nombre o vacía
    if tam <= 0:
        return  # tamaño en píxeles (p. ej. los botones con «Nébula»): no es del diseño
    guardado = widget.__dict__.get("_jarvis_letra")
    if guardado is None or guardado[1] != partes:
        guardado = ((partes[0], tam, partes[2:]), partes)  # primera vez, o el código le cambió la letra
    (familia, base, estilo), _ = guardado
    nuevo = max(round(base * factor), min(base, LETRA_MINIMA))
    if nuevo != tam:
        widget.configure(font=(familia, nuevo, *estilo))
        partes = _partes(widget, widget.cget("font"))
    widget.__dict__["_jarvis_letra"] = ((familia, base, estilo), partes)


def _partes(widget: tk.Misc, fuente) -> tuple[str, ...]:
    # cget puede devolver texto, una tupla o un Tcl_Obj (2026-12-11: un Tcl_Obj cortaba el recorrido entero).
    secuencia = fuente if isinstance(fuente, (tuple, list)) else widget.tk.splitlist(str(fuente))
    return tuple(str(p) for p in secuencia)


def factor_de(widget: tk.Misc) -> float | None:
    """El factor de letra de la vista que contiene a ``widget`` (el de ``escalar_letras``), o None."""
    actual: tk.Misc | None = widget
    while actual is not None:
        factor = actual.__dict__.get("_jarvis_factor")
        if factor is not None:
            return factor
        actual = actual.master
    return None


_CLASES_CON_LETRA = ("Label", "Button", "Checkbutton", "Radiobutton", "Entry", "Text", "Message", "Spinbox",
                     "Listbox")


def escalar_al_mapear(raiz: tk.Misc) -> None:
    """Lo que se crea después de escalar una vista (filas nuevas, mensajes, tarjetas) toma su letra al
    mostrarse, sin recorrer la vista entera otra vez."""
    if raiz.__dict__.get("_jarvis_escalado_al_mapear"):
        return
    raiz.__dict__["_jarvis_escalado_al_mapear"] = True

    def al_mapear(evento: tk.Event) -> None:
        widget = evento.widget
        if isinstance(widget, tk.Misc):
            factor = factor_de(widget)
            if factor is not None:
                try:
                    _escalar_uno(widget, factor)
                except (tk.TclError, TypeError, ValueError):
                    logging.debug("No pude escalar la letra de %s.", widget, exc_info=True)

    for clase in _CLASES_CON_LETRA:
        raiz.bind_class(clase, "<Map>", al_mapear, add="+")


class TextoDeslizante(tk.Canvas):
    """Una línea de texto (2026-12-11, título de «Sonando ahora»): si no entra, después de una pausa se
    desliza de derecha a izquierda hasta mostrar lo oculto y vuelve a empezar, con una copia detrás para que
    no quede un hueco. Se usa como una etiqueta: ``configure``/``cget`` aceptan ``text``, ``font`` y ``fg``."""

    PAUSA_MS = 2500
    PASO_MS = 30
    PASO_PX = 1
    SEPARACION = "      •      "

    def __init__(self, padre: tk.Misc, *, text: str = "", font=("Segoe UI", 12), fg: str = "#ffffff",
                 bg: str = "#000000") -> None:
        super().__init__(padre, width=1, height=1, bg=bg, highlightthickness=0, bd=0)
        self._texto, self._fuente, self._fg = text, font, fg
        self._desplazado = 0
        self._tarea: str | None = None
        self._medidor = None
        self._ajustar_alto()
        self.bind("<Configure>", lambda _e: self._reiniciar(), add="+")

    # --- Como una etiqueta ---

    def configure(self, cnf=None, **kw):
        opciones = {**(cnf or {}), **kw}
        cambio = False
        if "text" in opciones:
            texto = str(opciones.pop("text"))
            cambio = cambio or texto != self._texto
            self._texto = texto
        if "font" in opciones:
            self._fuente = opciones.pop("font")
            self._medidor = None
            self._ajustar_alto()
            cambio = True
        for clave in ("fg", "foreground"):
            if clave in opciones:
                self._fg = opciones.pop(clave)
                cambio = True
        resultado = super().configure(opciones) if opciones else None
        if cambio:
            self._reiniciar()
        return resultado

    config = configure

    def cget(self, clave: str):
        if clave == "text":
            return self._texto
        if clave == "font":
            return self._fuente
        if clave in ("fg", "foreground"):
            return self._fg
        return super().cget(clave)

    # --- Dibujo ---

    def _medir(self):
        if self._medidor is None:
            import tkinter.font as tkfont

            self._medidor = tkfont.Font(root=self, font=self._fuente)
        return self._medidor

    def _ajustar_alto(self) -> None:
        super().configure(height=self._medir().metrics("linespace") + 2)

    def desborda(self) -> bool:
        return self._medir().measure(self._texto) > self.winfo_width()

    def _dibujar(self) -> None:
        self.delete("all")
        medio = self.winfo_height() / 2
        x = -self._desplazado
        self.create_text(x, medio, text=self._texto, font=self._fuente, fill=self._fg, anchor="w")
        if self.desborda():
            siguiente = x + self._medir().measure(self._texto + self.SEPARACION)
            self.create_text(siguiente, medio, text=self._texto, font=self._fuente, fill=self._fg, anchor="w")

    def _reiniciar(self) -> None:
        if self._tarea is not None:
            self.after_cancel(self._tarea)
            self._tarea = None
        self._desplazado = 0
        self._dibujar()
        if self.desborda():
            self._tarea = self.after(self.PAUSA_MS, self._paso)

    def _paso(self) -> None:
        self._tarea = None
        if not self.winfo_exists():
            return
        if not self.winfo_viewable():
            self._tarea = self.after(1000, self._paso)  # oculto: no gasta en animar
            return
        if not self.desborda():
            self._reiniciar()
            return
        ciclo = self._medir().measure(self._texto + self.SEPARACION)
        self._desplazado += self.PASO_PX
        if self._desplazado >= ciclo:
            self._desplazado = 0
            self._dibujar()
            self._tarea = self.after(self.PAUSA_MS, self._paso)
            return
        self._dibujar()
        self._tarea = self.after(self.PASO_MS, self._paso)

    def destroy(self) -> None:
        if self._tarea is not None:
            try:
                self.after_cancel(self._tarea)
            except tk.TclError:
                pass
            self._tarea = None
        super().destroy()


def postergar(widget: tk.Misc, funcion, ms: int = DEMORA_AJUSTE_MS, *, clave: str = "general") -> None:
    """Corre ``funcion`` cuando dejan de llegar pedidos (``ms`` sin otro con la misma ``clave``): al arrastrar el
    borde de la ventana llega un <Configure> por píxel y rearmar todo en cada uno la trababa (2026-11-24)."""
    pendientes = widget.__dict__.setdefault("_jarvis_postergados", {})
    anterior = pendientes.pop(clave, None)
    if anterior is not None:
        try:
            widget.after_cancel(anterior)
        except tk.TclError:
            pass

    def correr() -> None:
        pendientes.pop(clave, None)
        try:
            if widget.winfo_exists():
                funcion()
        except tk.TclError:
            pass

    try:
        pendientes[clave] = widget.after(ms, correr)
    except tk.TclError:
        pass


def tarjeta(padre: tk.Misc, *, fondo: str = "PANEL", borde: str = "BORDER", padx: int = 16, pady: int = 14) -> tk.Frame:
    return tk.Frame(padre, bg=color(fondo), padx=padx, pady=pady, highlightthickness=1,
                    highlightbackground=color(borde))


def titulo_seccion(padre: tk.Misc, texto: str, *, fondo: str = "PANEL") -> tk.Label:
    return tk.Label(padre, text=texto, bg=color(fondo), fg=color("VIOLET"), font=("Segoe UI", 9, "bold"), anchor="w")


def nota(padre: tk.Misc, texto: str, *, fondo: str = "PANEL", fg: str = "MUTED") -> tk.Label:
    etiqueta = tk.Label(padre, text=texto, bg=color(fondo), fg=color(fg), font=("Segoe UI", 9), anchor="w",
                        justify="left", wraplength=520)
    # El ancho real (con la ventana angosta el texto se cortaba a la derecha).
    etiqueta.bind("<Configure>", lambda e: e.width > 50 and postergar(
        etiqueta, lambda: etiqueta.configure(wraplength=e.width - 8), clave="ancho"))
    return etiqueta


def boton(padre: tk.Misc, texto: str, comando, *, primario: bool = False, fondo: str = "PANEL_LIGHT",
          fg: str | None = None, **opciones) -> tk.Button:
    """Primario: relleno del color de acento; si no, discreto sobre ``fondo``."""
    return tk.Button(
        padre, text=texto, command=comando, relief="flat", bd=0, cursor="hand2",
        bg=color("CYAN") if primario else color(fondo),
        fg=color(fg) if fg else (color("BG") if primario else color("ORB_BRIGHT")),
        activebackground=color("ORB_BRIGHT") if primario else color("HOVER"),
        activeforeground=color("BG") if primario else color("TEXT"),
        font=opciones.pop("font", ("Segoe UI", 9, "bold")), padx=opciones.pop("padx", 12),
        pady=opciones.pop("pady", 5), **opciones)


def ficha(padre: tk.Misc, texto: str, *, fondo: str = "CYAN_DARK", fg: str = "ORB_BRIGHT") -> tk.Label:
    return tk.Label(padre, text=texto, bg=color(fondo), fg=color(fg), font=("Segoe UI", 8, "bold"), padx=8, pady=2)


ANCHO_INTERRUPTOR, ALTO_INTERRUPTOR = 46, 26


def interruptor(padre: tk.Misc, encendido: bool | None, comando, *, fondo: str = "PANEL") -> tk.Canvas:
    """Un interruptor redondeado; ``encendido=None``: estado desconocido (gris, sin acción)."""
    lienzo = tk.Canvas(padre, width=ANCHO_INTERRUPTOR, height=ALTO_INTERRUPTOR, bg=color(fondo), highlightthickness=0,
                       bd=0, cursor="hand2" if encendido is not None else "")
    lienzo.jarvis_encendido = encendido
    pista = color("CYAN") if encendido else color("BORDER_STRONG")
    alto = ALTO_INTERRUPTOR - 2
    lienzo.create_oval(1, 1, alto + 1, alto + 1, fill=pista, outline=pista)
    lienzo.create_oval(ANCHO_INTERRUPTOR - alto - 1, 1, ANCHO_INTERRUPTOR - 1, alto + 1, fill=pista, outline=pista)
    lienzo.create_rectangle(alto // 2 + 1, 1, ANCHO_INTERRUPTOR - alto // 2 - 1, alto + 1, fill=pista, outline=pista)
    x = ANCHO_INTERRUPTOR - alto + 2 if encendido else 4
    perilla = color("TEXT") if encendido is not None else color("MUTED")
    lienzo.create_oval(x, 4, x + alto - 6, alto - 2, fill=perilla, outline=perilla)
    lienzo.jarvis_alternar = comando if encendido is not None else None  # lo mismo que el clic
    if lienzo.jarvis_alternar is not None:
        lienzo.bind("<Button-1>", lambda _e: comando())
    return lienzo


def escala(widget: tk.Misc) -> float:
    """Cuánto más grande se dibuja todo en el monitor de la ventana (1 = 100 %, 3 = 300 %). Las medidas en
    píxeles (anchos de tarjetas, portadas) se multiplican por esto: las letras ya crecen solas con la
    escala de Tk (``_aplicar_dpi``), y si los anchos no, al 300 % las tarjetas se desbordaban."""
    try:
        return max(1.0, float(widget.winfo_fpixels("1i")) / 96)
    except (tk.TclError, AttributeError):  # sin ventana (vistas de prueba)
        return 1.0


class Rejilla(tk.Frame):
    """Hijos en tantas columnas como entren (``ancho_minimo`` cada una, hasta ``max_columnas``); se
    reacomoda al cambiar el ancho. Se agregan con ``agregar(widget)`` (hijos de la rejilla)."""

    def __init__(self, padre: tk.Misc, ancho_minimo: int, *, separacion: int = 12, max_columnas: int = 6,
                 fondo: str = "BG") -> None:
        super().__init__(padre, bg=color(fondo))
        self.ancho_minimo, self.separacion, self.max_columnas = ancho_minimo, separacion, max_columnas
        self.columnas = 1
        self._hijos: list[tk.Widget] = []
        self.grid_columnconfigure(0, weight=1, uniform="rejilla")
        if hasattr(padre, "jarvis_scroll"):
            self.jarvis_scroll = padre.jarvis_scroll
        self.bind("<Configure>", self._al_cambiar_ancho, add="+")

    @staticmethod
    def columnas_para(ancho: int, ancho_minimo: int, separacion: int, max_columnas: int) -> int:
        return max(1, min(max_columnas, (ancho + separacion) // (ancho_minimo + separacion)))

    def agregar(self, widget: tk.Widget) -> tk.Widget:
        self._hijos.append(widget)
        self._ubicar(widget, len(self._hijos) - 1)
        return widget

    def _ubicar(self, widget: tk.Widget, indice: int) -> None:
        fila, columna = divmod(indice, self.columnas)
        widget.grid(row=fila, column=columna, sticky="nsew",
                    padx=(0, self.separacion if columna < self.columnas - 1 else 0), pady=(0, self.separacion))

    def _al_cambiar_ancho(self, evento) -> None:
        e = escala(self)
        columnas = self.columnas_para(evento.width, round(self.ancho_minimo * e), round(self.separacion * e),
                                      self.max_columnas)
        if columnas == self.columnas:
            return
        for anterior in range(self.columnas):
            self.grid_columnconfigure(anterior, weight=0, uniform="")
        self.columnas = columnas
        for columna in range(columnas):
            self.grid_columnconfigure(columna, weight=1, uniform="rejilla")
        for indice, widget in enumerate(self._hijos):
            self._ubicar(widget, indice)
