"""Aviso flotante: burbuja pequeña en una esquina cuando Jarvis está en la bandeja.

- Muestra el estado (te escucho / procesando), lo que entendió y la respuesta, y
  se oculta sola unos segundos después.
- **No roba el foco**: ventana sin borde, siempre encima, con WS_EX_NOACTIVATE y
  WS_EX_TOOLWINDOW (no aparece en la barra de tareas ni activa la ventana), así
  no interrumpe juegos ni lo que estés escribiendo.
- Si hay una confirmación pendiente, muestra la pregunta con botones SÍ / NO
  (también vale decir «sí» o «no»).
- Clic en el texto → abre Jarvis.
Solo se usa desde el hilo de Tk.
"""

import ctypes
import os
import tkinter as tk

import jarvis_theme

ANCHO = 380
ANCHO_CON_PASOS = 440
MAX_PASOS = 8
MARGEN = 16
REVISAR_MONITOR_MS = 1000
FUNDIDO_PASOS = 8
FUNDIDO_MS = 20
OPACIDAD = 0.96


def recortar(texto: str, limite: int = 220) -> str:
    texto = " ".join(texto.split())
    return texto if len(texto) <= limite else texto[: limite - 1].rstrip() + "…"


def segundos_visible(texto: str) -> float:
    """Tiempo de lectura: 4 s más ~1 s por cada 15 palabras, como mucho 14 s."""
    return min(14.0, 4.0 + len(texto.split()) / 15)


def area_de_trabajo(root: tk.Misc) -> tuple[int, int, int, int]:
    """Área de trabajo del monitor principal (sin la barra de tareas), en coordenadas de Tk."""
    if os.name == "nt":
        try:
            from ctypes import wintypes

            rect = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):  # SPI_GETWORKAREA
                return rect.left, rect.top, rect.right, rect.bottom
        except (AttributeError, OSError):
            pass
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight() - 48


def dpi_de_avisos(root: tk.Misc) -> int:
    """DPI del monitor principal, donde salen los avisos (96 si no se puede saber)."""
    from jarvis_widget_juegos import dpi_en

    _izq, _arr, der, abj = area_de_trabajo(root)
    return dpi_en(der - 1, abj - 1)


def fuente(dpi: int, familia: str, puntos: int, *estilos: str) -> tuple:
    """Fuente en píxeles para ese DPI. En puntos, Tk usa «tk scaling», que sigue al monitor de la
    ventana de Jarvis (2026-11-30: con Jarvis en la tele al 300 %, los avisos del monitor al 100 %
    salían con la letra enorme)."""
    return (familia, -max(1, round(puntos * dpi / 72)), *estilos)


def _sin_foco(ventana: tk.Toplevel) -> None:
    """WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW: no se activa al mostrarse ni al hacer clic."""
    if os.name != "nt":
        return
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(ventana.winfo_id()) or ventana.winfo_id()
        estilo = user32.GetWindowLongW(hwnd, -20)
        user32.SetWindowLongW(hwnd, -20, estilo | 0x08000000 | 0x00000080)
    except (AttributeError, OSError):
        pass


class AvisoFlotante:
    def __init__(self, root: tk.Tk, al_abrir) -> None:
        self.root = root
        self.al_abrir = al_abrir
        self.punto: tuple[int, int] | None = None  # sale en la pantalla de ese punto (orden de la barra)
        self.ventana: tk.Toplevel | None = None
        self._ocultar_id: str | None = None
        self._vigilar_id: str | None = None
        self._lugar: tuple | None = None  # (DPI, área de trabajo) con los que se dibujó
        self._estado = ""
        self._usuario = ""
        self._respuesta = ""
        self._pregunta: tuple[str, object, object] | None = None
        self._pasos: list[tuple[str, str, str]] = []  # (texto, riesgo, color del tema)
        self._botones = ("SÍ", "NO")
        self._clave: object = None  # de quién es la pregunta que se ve
        self._debajo: list[tuple] = []  # las que esperan: (clave, pregunta, pasos, botones)

    # --- API -------------------------------------------------------------------

    def estado(self, texto: str) -> None:
        """«TE ESCUCHO…», «PROCESANDO…»; vacío para quitarlo."""
        self._estado = texto
        self._mostrar(fijo=bool(texto))

    def usuario(self, texto: str) -> None:
        self._usuario, self._respuesta = recortar(texto, 140), ""
        self._mostrar(fijo=True)

    def respuesta(self, texto: str) -> None:
        self._respuesta = recortar(texto)
        self._estado = ""
        self._mostrar(fijo=False, segundos=segundos_visible(self._respuesta))

    def pregunta(self, texto: str, al_si, al_no, *, pasos=(), si: str = "SÍ", no: str = "NO",
                 clave: object = None) -> None:
        """Confirmación pendiente: queda visible hasta que se responda.

        ``pasos``: (texto, riesgo, color) de cada paso de un plan, para aprobarlo o cancelarlo sin
        abrir Jarvis (2026-11-20, pedido del usuario: con Jarvis minimizado solo se veía la pregunta).
        Si ya había otra (con otra ``clave``), espera debajo y vuelve cuando esta se responda."""
        if self._pregunta is not None and clave is not self._clave:
            self._debajo.append((self._clave, self._pregunta, self._pasos, self._botones))
        self._clave = clave
        self._pregunta = (recortar(texto, 160), al_si, al_no)
        self._pasos = [(recortar(p[0], 120), p[1], p[2]) for p in pasos]
        self._botones = (si, no)
        self._respuesta = ""  # la respuesta anterior ya no viene al caso
        self._mostrar(fijo=True)

    def quitar_pregunta(self, resultado: str = "", clave: object = None) -> None:
        if clave is not None and clave is not self._clave:  # no es la que se ve
            self._debajo = [d for d in self._debajo if d[0] is not clave]
            return
        if self._pregunta is None:
            return
        if self._debajo:
            self._clave, self._pregunta, self._pasos, self._botones = self._debajo.pop()
            self._mostrar(fijo=True)
            return
        self._clave = None
        self._pregunta = None
        self._pasos = []
        self._botones = ("SÍ", "NO")
        if resultado:
            self._respuesta = resultado
        self._mostrar(fijo=False, segundos=3.0)

    def ocultar(self) -> None:
        self._cancelar_ocultado()
        if self.ventana is not None and self.ventana.winfo_exists():
            self._fundir(OPACIDAD, 0.0, al_terminar=self.ventana.withdraw)

    def destruir(self) -> None:
        self._cancelar_ocultado()
        if self._vigilar_id is not None:
            try:
                self.root.after_cancel(self._vigilar_id)
            except tk.TclError:
                pass
            self._vigilar_id = None
        if self.ventana is not None and self.ventana.winfo_exists():
            self.ventana.destroy()
        self.ventana = None

    def visible(self) -> bool:
        return bool(self.ventana is not None and self.ventana.winfo_exists()
                    and self.ventana.state() != "withdrawn")

    # --- Dibujo ----------------------------------------------------------------

    def _crear(self) -> tk.Toplevel:
        ventana = tk.Toplevel(self.root)
        ventana.withdraw()
        ventana.overrideredirect(True)
        ventana.attributes("-topmost", True)
        try:
            ventana.attributes("-alpha", 0.0)
        except tk.TclError:
            pass
        ventana.configure(bg=jarvis_theme.BORDER)
        ventana.update_idletasks()
        _sin_foco(ventana)
        self.ventana = ventana
        return ventana

    def _mostrar(self, *, fijo: bool, segundos: float = 6.0) -> None:
        ventana = self.ventana if self.ventana is not None and self.ventana.winfo_exists() else self._crear()
        self._dibujar(ventana)
        nueva = ventana.state() == "withdrawn"
        if nueva:
            ventana.deiconify()
            _sin_foco(ventana)
            self._fundir(0.0, OPACIDAD)
        else:
            try:
                ventana.attributes("-alpha", OPACIDAD)
            except tk.TclError:
                pass
        ventana.lift()
        if self._vigilar_id is None:
            self._vigilar_id = self.root.after(REVISAR_MONITOR_MS, self._vigilar_monitor)
        self._cancelar_ocultado()
        if not fijo and self._pregunta is None:
            self._ocultar_id = self.root.after(int(segundos * 1000), self._al_vencer)

    def _vigilar_monitor(self) -> None:
        """Con el aviso a la vista: si cambió el monitor principal o su escala, se redibuja ahí."""
        self._vigilar_id = None
        if not self.visible():
            return
        if self._pantalla() != self._lugar:
            self._dibujar(self.ventana)
        self._vigilar_id = self.root.after(REVISAR_MONITOR_MS, self._vigilar_monitor)

    def _pantalla(self) -> tuple[int, tuple[int, int, int, int]]:
        """(DPI, área de trabajo) de donde sale el aviso: el monitor principal, o el de ``punto``."""
        if self.punto is not None:
            import jarvis_widget_juegos

            if area := jarvis_widget_juegos.area_de_trabajo(*self.punto):
                return jarvis_widget_juegos.dpi_en(area[2] - 1, area[3] - 1), area
        return dpi_de_avisos(self.root), area_de_trabajo(self.root)

    def _dibujar(self, ventana: tk.Toplevel) -> None:
        """Contenido, tamaño y posición, con las medidas del monitor principal de este momento."""
        for hijo in ventana.winfo_children():
            hijo.destroy()
        dpi, area = self._lugar = self._pantalla()

        def px(valor: float) -> int:
            return round(valor * dpi / 96)

        t = jarvis_theme
        marco = tk.Frame(ventana, bg=t.PANEL, padx=px(14), pady=px(10))
        marco.pack(fill="both", expand=True, padx=1, pady=1)
        cabecera = tk.Frame(marco, bg=t.PANEL)
        cabecera.pack(fill="x")
        color = t.ERROR if self._pregunta else (t.VIOLET if "PROCES" in self._estado else t.CYAN)
        punto = tk.Canvas(cabecera, width=px(12), height=px(12), bg=t.PANEL, highlightthickness=0)
        punto.create_oval(px(2), px(2), px(11), px(11), fill=color, outline="")
        punto.pack(side="left", padx=(0, px(8)))
        tk.Label(cabecera, text="J.A.R.V.I.S.", bg=t.PANEL, fg=t.CYAN,
                 font=fuente(dpi, "Consolas", 9, "bold")).pack(side="left")
        if self._estado:
            tk.Label(cabecera, text=self._estado, bg=t.PANEL, fg=color,
                     font=fuente(dpi, "Consolas", 8, "bold")).pack(side="left", padx=(px(10), 0))
        cerrar = tk.Label(cabecera, text="✕", bg=t.PANEL, fg=t.MUTED, font=fuente(dpi, "Segoe UI", 9), cursor="hand2")
        cerrar.pack(side="right")
        cerrar.bind("<Button-1>", lambda _e: self.ocultar())
        textos = []
        if self._usuario:
            textos.append(("Tú: " + self._usuario, t.MUTED, fuente(dpi, "Segoe UI", 9)))
        if self._respuesta:
            textos.append((self._respuesta, t.TEXT, fuente(dpi, "Segoe UI", 10)))
        if self._pregunta:
            textos.append((self._pregunta[0], t.TEXT, fuente(dpi, "Segoe UI", 10, "bold")))
        ancho = px(ANCHO_CON_PASOS if self._pregunta and self._pasos else ANCHO)
        for texto, fg, letra in textos:
            etiqueta = tk.Label(marco, text=texto, bg=t.PANEL, fg=fg, font=letra, justify="left",
                                anchor="w", wraplength=ancho - px(30), cursor="hand2")
            etiqueta.pack(fill="x", pady=(px(6), 0))
            etiqueta.bind("<Button-1>", lambda _e: self.al_abrir())
        if self._pregunta and self._pasos:
            lista = tk.Frame(marco, bg=t.PANEL_LIGHT, padx=px(8), pady=px(6))
            lista.pack(fill="x", pady=(px(6), 0))
            for n, (texto, riesgo, color) in enumerate(self._pasos[:MAX_PASOS], start=1):
                fila = tk.Frame(lista, bg=t.PANEL_LIGHT)
                fila.pack(fill="x", pady=px(1))
                tk.Label(fila, text=f"{n}", bg=t.PANEL_LIGHT, fg=t.CYAN, font=fuente(dpi, "Consolas", 9, "bold"),
                         width=2, anchor="nw").pack(side="left", anchor="n")
                if riesgo:
                    tk.Label(fila, text=riesgo, bg=t.PANEL_LIGHT, fg=getattr(t, color, t.MUTED),
                             font=fuente(dpi, "Consolas", 7, "bold")).pack(side="right", anchor="n", padx=(px(6), 0))
                tk.Label(fila, text=texto, bg=t.PANEL_LIGHT, fg=t.TEXT, font=fuente(dpi, "Segoe UI", 9), justify="left",
                         anchor="w", wraplength=ancho - px(150)).pack(side="left", fill="x")
            if len(self._pasos) > MAX_PASOS:
                tk.Label(lista, text=f"… y {len(self._pasos) - MAX_PASOS} pasos más (abrí Jarvis para verlos)",
                         bg=t.PANEL_LIGHT, fg=t.MUTED, font=fuente(dpi, "Segoe UI", 8)).pack(anchor="w", pady=(px(2), 0))
        if self._pregunta:
            _texto, al_si, al_no = self._pregunta
            botones = tk.Frame(marco, bg=t.PANEL)
            botones.pack(fill="x", pady=(px(8), 0))
            estilo = dict(relief="flat", padx=px(12), pady=px(5), font=fuente(dpi, "Consolas", 9, "bold"), cursor="hand2",
                          takefocus=0)
            si, no = self._botones
            tk.Button(botones, text=si, command=al_si, bg=t.CYAN, fg=t.BG, **estilo).pack(side="left")
            tk.Button(botones, text=no, command=al_no, bg=t.PANEL_LIGHT, fg=t.TEXT, **estilo).pack(
                side="left", padx=(px(6), 0))
            tk.Label(botones, text="o di «sí» / «no»", bg=t.PANEL, fg=t.MUTED,
                     font=fuente(dpi, "Segoe UI", 8)).pack(side="left", padx=(px(10), 0))
        ventana.update_idletasks()
        alto = ventana.winfo_reqheight()
        _izq, _arr, der, abj = area
        ventana.geometry(f"{ancho}x{alto}+{der - ancho - px(MARGEN)}+{abj - alto - px(MARGEN)}")

    def _al_vencer(self) -> None:
        self._ocultar_id = None
        self._usuario = self._respuesta = ""
        self.ocultar()

    def _cancelar_ocultado(self) -> None:
        if self._ocultar_id is not None:
            try:
                self.root.after_cancel(self._ocultar_id)
            except tk.TclError:
                pass
            self._ocultar_id = None

    def _fundir(self, desde: float, hasta: float, al_terminar=None) -> None:
        ventana = self.ventana

        def paso(n: int) -> None:
            if ventana is None or not ventana.winfo_exists():
                return
            try:
                ventana.attributes("-alpha", desde + (hasta - desde) * n / FUNDIDO_PASOS)
            except tk.TclError:
                return
            if n < FUNDIDO_PASOS:
                ventana.after(FUNDIDO_MS, paso, n + 1)
            elif al_terminar is not None:
                al_terminar()

        paso(1)
