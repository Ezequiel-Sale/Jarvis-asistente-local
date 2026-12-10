"""Campana de notificaciones 🔔 (2026-12-07, pedido del usuario).

Va arriba a la derecha en todas las vistas: en la cabecera común (``jarvis_ui``) y en la propia de Inicio
(``jarvis_ui_inicio``). Las dos muestran la misma ``jarvis_notificaciones.Bandeja``. El número rojo cuenta las
sin leer; al abrir la caja se marcan como leídas y el contador vuelve a cero (las que eran nuevas se ven
resaltadas esa vez). La caja es un marco dentro de la ventana (``place``), no una ventana aparte: así se
cierra con un clic en cualquier otro lado, con Esc o con la misma campana.
"""

from __future__ import annotations

import io
import logging
import tkinter as tk

import jarvis_notificaciones
import jarvis_theme as t

ANCHO = 400
ALTO_MAXIMO = 470
MINIATURA = 88


def _escala(widget: tk.Misc) -> float:
    try:
        return max(1.0, float(widget.winfo_fpixels("1i")) / 96)
    except tk.TclError:
        return 1.0


def _foto_tk(datos: bytes, ancho: int, alto: int | None = None):
    from PIL import Image, ImageTk

    with Image.open(io.BytesIO(datos)) as imagen:
        imagen = imagen.convert("RGB")
        imagen.thumbnail((ancho, alto or ancho * 3))
        return ImageTk.PhotoImage(imagen)


def medida_foto(tamano: tuple[int, int], ancho_max: int, alto_max: int, *, agrandar: bool = True) -> tuple[int, int]:
    """El tamaño para que la foto entre en ``ancho_max`` × ``alto_max`` sin deformarse. Con ``agrandar`` puede
    quedar más grande que la original (la ventana de la foto, al agrandarla)."""
    ancho, alto = tamano
    escala = min(ancho_max / ancho, alto_max / alto)
    if not agrandar:
        escala = min(escala, 1.0)
    return max(1, round(ancho * escala)), max(1, round(alto * escala))


def bandeja_de(app) -> jarvis_notificaciones.Bandeja:
    """La bandeja de la app; si no tiene (anfitriones de prueba), una vacía propia."""
    bandeja = app._bandeja_notificaciones()
    if isinstance(bandeja, jarvis_notificaciones.Bandeja):
        return bandeja
    propia = getattr(app, "_bandeja_vacia", None)
    if not isinstance(propia, jarvis_notificaciones.Bandeja):
        propia = jarvis_notificaciones.Bandeja()
        try:
            app._bandeja_vacia = propia
        except AttributeError:
            pass
    return propia


class Campana:
    """El botón 🔔 con su contador. ``app`` es la JarvisApp (usa ``_bandeja_notificaciones``)."""

    def __init__(self, padre: tk.Misc, app, *, escala: float | None = None) -> None:
        self.app = app
        self.e = escala or _escala(padre)
        self.marco = tk.Frame(padre, bg=t.BG)
        self.boton = tk.Button(
            self.marco, text="🔔", command=self.alternar, bg=t.PANEL_LIGHT, fg=t.CYAN,
            activebackground=t.HOVER, activeforeground=t.TEXT, relief="flat", bd=0, cursor="hand2",
            padx=round(11 * self.e), pady=round(2 * self.e), font=("Segoe UI Emoji", 11))
        self.boton.pack(padx=(0, round(6 * self.e)), pady=(round(5 * self.e), 0))
        self.contador = tk.Label(self.marco, text="", bg=t.ERROR, fg=t.TEXT, font=("Consolas", 7, "bold"),
                                 padx=round(4 * self.e), pady=0)
        self.boton._campana = self  # el clic en la campana no cierra la caja desde afuera
        self.contador._campana = self
        self.contador.bind("<Button-1>", lambda _e: self.alternar())
        app._registrar_campana(self)
        self.pintar()

    def pack(self, **opciones) -> Campana:
        self.marco.pack(**opciones)
        return self

    def pintar(self) -> None:
        if not self.marco.winfo_exists():
            return
        cantidad = bandeja_de(self.app).no_leidas
        if cantidad:
            self.contador.configure(text="9+" if cantidad > 9 else str(cantidad))
            self.contador.place(relx=1.0, x=0, y=0, anchor="ne")
            self.contador.lift()
        else:
            self.contador.place_forget()

    def alternar(self) -> None:
        caja = vars(self.app).get("_caja_notificaciones")
        if caja is not None and caja.abierta:
            caja.cerrar()
            if caja.campana is self:
                return
        CajaNotificaciones(self.app, self).abrir()


class CajaNotificaciones:
    """La lista desplegada debajo de la campana."""

    def __init__(self, app, campana: Campana) -> None:
        self.app = app
        self.campana = campana
        self.e = campana.e
        self.root = app.root
        self.abierta = False
        self.marco: tk.Frame | None = None
        self._fotos: list = []
        self._enlaces: list[tuple[str, str]] = []

    # --- abrir / cerrar ------------------------------------------------------------------------------------

    def abrir(self) -> None:
        bandeja = bandeja_de(self.app)
        nuevas = bandeja.marcar_leidas()
        self.abierta = True
        self.app._caja_notificaciones = self
        self.marco = tk.Frame(self.root, bg=t.PANEL, highlightthickness=1, highlightbackground=t.BORDER_STRONG)
        self._construir(bandeja.lista(), nuevas)
        self._ubicar()
        self._enlaces = [("<Button-1>", self.root.bind("<Button-1>", self._clic_afuera, add="+")),
                         ("<Escape>", self.root.bind("<Escape>", lambda _e: self.cerrar(), add="+")),
                         ("<Configure>", self.root.bind("<Configure>", self._al_cambiar_tamano, add="+"))]

    def cerrar(self) -> None:
        if not self.abierta:
            return
        self.abierta = False
        for evento, funcion in self._enlaces:
            try:
                self.root.unbind(evento, funcion)
            except tk.TclError:
                pass
        self._enlaces = []
        if self.marco is not None and self.marco.winfo_exists():
            self.marco.destroy()
        self.marco = None
        self._fotos = []
        if vars(self.app).get("_caja_notificaciones") is self:
            self.app._caja_notificaciones = None

    def _dentro(self, widget) -> bool:
        while widget is not None:
            if widget is self.marco or getattr(widget, "_campana", None) is not None:
                return True
            widget = getattr(widget, "master", None)
        return False

    def _clic_afuera(self, evento) -> None:
        if not self._dentro(evento.widget):
            self.cerrar()

    def _al_cambiar_tamano(self, evento) -> None:
        if evento.widget is self.root and self.abierta:
            self._ubicar()

    def _ubicar(self) -> None:
        if self.marco is None:
            return
        boton = self.campana.boton
        self.root.update_idletasks()
        ancho = round(ANCHO * self.e)
        derecha = boton.winfo_rootx() - self.root.winfo_rootx() + boton.winfo_width()
        x = max(round(8 * self.e), derecha - ancho)
        y = boton.winfo_rooty() - self.root.winfo_rooty() + boton.winfo_height() + round(6 * self.e)
        self.marco.place(x=x, y=y, width=ancho)
        self.marco.lift()

    # --- contenido -----------------------------------------------------------------------------------------

    def _construir(self, notificaciones: list, nuevas: set[int]) -> None:
        e = self.e
        arriba = tk.Frame(self.marco, bg=t.PANEL, padx=round(14 * e), pady=round(10 * e))
        arriba.pack(fill="x")
        tk.Label(arriba, text="NOTIFICACIONES", bg=t.PANEL, fg=t.CYAN, font=("Consolas", 9, "bold")).pack(side="left")
        if notificaciones:
            borrar = tk.Label(arriba, text="BORRAR TODO", bg=t.PANEL, fg=t.MUTED, font=("Consolas", 8, "bold"),
                              cursor="hand2")
            borrar.pack(side="right")
            borrar.bind("<Button-1>", lambda _e: self._borrar_todo())
        tk.Frame(self.marco, bg=t.BORDER, height=1).pack(fill="x")
        if not notificaciones:
            tk.Label(self.marco, text="No hay notificaciones.\nAcá van a aparecer los avisos de las cámaras.",
                     bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 10), justify="center",
                     pady=round(26 * e)).pack(fill="x")
            return
        alto = min(round(ALTO_MAXIMO * e), self.root.winfo_height() - round(140 * e))
        lienzo = tk.Canvas(self.marco, bg=t.PANEL, highlightthickness=0, bd=0, height=max(round(120 * e), alto))
        from tkinter import ttk

        barra = ttk.Scrollbar(self.marco, orient="vertical", command=lienzo.yview, style="Jarvis.Vertical.TScrollbar")
        lienzo.configure(yscrollcommand=barra.set)
        lienzo.pack(side="left", fill="both", expand=True)
        lista = tk.Frame(lienzo, bg=t.PANEL)
        ventana = lienzo.create_window(0, 0, window=lista, anchor="nw")
        lista.bind("<Configure>", lambda _e: lienzo.configure(scrollregion=lienzo.bbox("all")))
        lienzo.bind("<Configure>", lambda ev: lienzo.itemconfigure(ventana, width=ev.width))

        def rueda(evento) -> str:
            lienzo.yview_scroll(-1 if evento.delta > 0 else 1, "units")
            return "break"

        for n in notificaciones:
            self._fila(lista, n, n.id in nuevas, rueda)
        lienzo.bind("<MouseWheel>", rueda)
        lista.bind("<MouseWheel>", rueda)
        self.marco.update_idletasks()
        limite = max(round(120 * e), alto)
        lienzo.configure(height=min(lista.winfo_reqheight(), limite))
        if lista.winfo_reqheight() > limite:  # la barra, solo si no entra todo
            barra.pack(side="right", fill="y", before=lienzo)

    def _fila(self, lista: tk.Frame, n, nueva: bool, rueda) -> None:
        e = self.e
        fondo = t.PANEL_LIGHT if nueva else t.PANEL
        fila = tk.Frame(lista, bg=fondo, padx=round(14 * e), pady=round(9 * e))
        fila.pack(fill="x")
        tk.Frame(lista, bg=t.BORDER, height=1).pack(fill="x")
        texto = tk.Frame(fila, bg=fondo)
        texto.pack(side="left", fill="x", expand=True)
        cabecera = tk.Frame(texto, bg=fondo)
        cabecera.pack(anchor="w", fill="x")
        if nueva:
            tk.Label(cabecera, text="●", bg=fondo, fg=t.CYAN, font=("Segoe UI", 8)).pack(side="left", padx=(0, 4))
        tk.Label(cabecera, text=jarvis_notificaciones.hora(n.momento).upper(), bg=fondo,
                 fg=t.ERROR if n.alarma else t.MUTED, font=("Consolas", 8, "bold")).pack(side="left")
        ancho_texto = round((ANCHO - 60 - (MINIATURA + 12 if n.imagen else 0)) * e)
        tk.Label(texto, text=n.texto, bg=fondo, fg=t.TEXT, font=("Segoe UI", 10), justify="left", anchor="w",
                 wraplength=ancho_texto).pack(anchor="w", fill="x", pady=(round(3 * e), 0))
        if n.imagen:
            try:
                foto = _foto_tk(n.imagen, round(MINIATURA * e), round(MINIATURA * e))
            except Exception:
                logging.debug("No se pudo leer la foto de la notificación %s.", n.id, exc_info=True)
            else:
                self._fotos.append(foto)
                miniatura = tk.Label(fila, image=foto, bg=fondo, cursor="hand2")
                miniatura.pack(side="right", padx=(round(10 * e), 0))
                miniatura.bind("<Button-1>", lambda _e, datos=n.imagen, txt=n.texto: self._ver_foto(datos, txt))
        for widget in (fila, texto, cabecera, *fila.winfo_children(), *texto.winfo_children(),
                       *cabecera.winfo_children()):
            widget.bind("<MouseWheel>", rueda, add="+")

    def _borrar_todo(self) -> None:
        bandeja_de(self.app).borrar_todas()
        self.cerrar()

    def _ver_foto(self, datos: bytes, texto: str) -> None:
        """La foto en grande, en una ventana aparte (clic o Esc la cierra). 2026-12-10: al agrandar la ventana
        la foto se agranda con ella (antes quedaba del tamaño con que se abrió)."""
        from PIL import Image

        ventana = tk.Toplevel(self.root, bg=t.BG)
        ventana.title("J.A.R.V.I.S. | Foto de la cámara")
        ventana.transient(self.root)
        try:
            with Image.open(io.BytesIO(datos)) as abierta:
                original = abierta.convert("RGB")
        except Exception:
            logging.exception("No se pudo abrir la foto de la notificación.")
            ventana.destroy()
            return
        ancho, alto = medida_foto(original.size, round(self.root.winfo_screenwidth() * 0.7),
                                  round(self.root.winfo_screenheight() * 0.75))
        nota = tk.Label(ventana, text=texto, bg=t.BG, fg=t.TEXT, font=("Segoe UI", 10), wraplength=max(200, ancho),
                        pady=8)
        nota.pack(side="bottom", fill="x")
        etiqueta = tk.Label(ventana, bg=t.BG, cursor="hand2")
        etiqueta.pack(fill="both", expand=True)
        estado = {"medida": None, "pendiente": None}

        def pintar(ancho_max: int, alto_max: int) -> None:
            medida = medida_foto(original.size, ancho_max, alto_max)
            if medida == estado["medida"] or min(medida) < 2:
                return
            from PIL import ImageTk

            estado["medida"] = medida
            foto = ImageTk.PhotoImage(original.resize(medida, Image.LANCZOS))
            etiqueta.configure(image=foto)
            etiqueta.image = foto

        def al_cambiar(_evento=None) -> None:
            if estado["pendiente"] is not None:
                ventana.after_cancel(estado["pendiente"])

            def ahora() -> None:
                estado["pendiente"] = None
                if ventana.winfo_exists():
                    nota.configure(wraplength=max(200, ventana.winfo_width() - 40))
                    pintar(etiqueta.winfo_width(), etiqueta.winfo_height())

            estado["pendiente"] = ventana.after(60, ahora)  # al arrastrar el borde llegan muchos: se pinta una vez

        pintar(ancho, alto)
        # Tamaño fijo desde el principio: si no, la ventana sigue a la foto y al repintarla podría ir cambiando sola.
        ventana.update_idletasks()
        ventana.geometry(f"{ventana.winfo_reqwidth()}x{ventana.winfo_reqheight()}")
        etiqueta.bind("<Configure>", al_cambiar)
        for evento in ("<Button-1>", "<Escape>"):
            ventana.bind(evento, lambda _e: ventana.destroy())
        ventana.focus_force()
        self.cerrar()


class NotificacionesMixin:
    """Métodos de la app para la campana (``JarvisApp`` hereda de este mixin)."""

    def _bandeja_notificaciones(self) -> jarvis_notificaciones.Bandeja:
        bandeja = self.__dict__.get("notificaciones")
        if bandeja is None:
            import jarvis_core

            bandeja = jarvis_notificaciones.Bandeja(jarvis_core.APP_DIR / "notificaciones.json",
                                                    al_cambiar=self._pintar_campanas)
            self.__dict__["notificaciones"] = bandeja
        return bandeja

    def _registrar_campana(self, campana: Campana) -> None:
        self.__dict__.setdefault("_campanas", []).append(campana)

    def _pintar_campanas(self) -> None:
        movil = self.__dict__.get("mobile")
        if movil is not None:  # el contador de la app del celular (2026-12-07)
            try:
                if movil.activo():
                    movil.contador_notificaciones(self._bandeja_notificaciones().no_leidas)
            except Exception:
                logging.exception("No se pudo mandar el contador de notificaciones al celular.")
        vivas = []
        for campana in self.__dict__.get("_campanas", []):
            try:
                if campana.marco.winfo_exists():
                    campana.pintar()
                    vivas.append(campana)
            except tk.TclError:
                pass
        self.__dict__["_campanas"] = vivas

    def _a_la_campana(self, texto: str, aviso: str | None, imagen: bytes | None) -> None:
        """Hilo de Tk: el aviso va a la campana (no al chat) y, como antes, al celular."""
        self._bandeja_notificaciones().agregar(texto, alarma=aviso == "alarm", imagen=imagen)
        try:
            self._notify_mobile("assistant", texto, aviso, imagen, camara=True)
        except Exception:
            logging.exception("No se pudo mandar la notificación al celular.")
