"""Sección «Cámaras» (SENTINEL, 2026-12-03): las cámaras de seguridad dentro de Jarvis.

Dos vistas:
- **En vivo:** una tarjeta por cámara (video del canal secundario) con escuchar, hablar, luz, sirena,
  lentes, foto y ampliar. Ampliada: una sola cámara en HD con el control PTZ y las posiciones guardadas.
- **Grabaciones:** las de la tarjeta SD de cada cámara por día, en un reproductor en streaming
  (``jarvis_cam_reproductor``): se bajan a memoria y se ven mientras llegan; «DESCARGAR» las guarda en
  Vídeos\\Jarvis\\Cámaras.

Todo lo lento (video, DVRIP, ONVIF) corre en hilos de ``jarvis_camaras.Central``; acá solo se dibuja y un
reloj de Tk (``_tick``) copia el último cuadro y los estados. El video solo corre con la sección a la vista.
"""

from __future__ import annotations

import datetime as dt
import logging
import queue
import threading
import tkinter as tk

import jarvis_theme as t
import jarvis_ui_kit as kit

CUADRO_MS = 66  # ~15 cuadros por segundo: las cámaras mandan ~13
LENTES = {"both": "APILADAS", "side": "LADO A LADO", "top": "ARRIBA", "bottom": "ABAJO"}


def columnas_para(ancho: int, cantidad: int, escala: float = 1.0) -> int:
    """Dos columnas si cada tarjeta queda de al menos 420 px (a escala); si no, una."""
    if cantidad <= 1:
        return 1
    return 2 if ancho >= 2 * 420 * escala else 1


def texto_pastilla(fase: str, calidad: str | None, reintento: int | None) -> tuple[str, str]:
    """(texto, color) de la pastilla de estado del video."""
    if fase == "live":
        return f"●  EN VIVO · {'HD' if calidad == 'main' else 'SD'}", "CYAN"
    if fase == "reconnecting":
        return (f"●  SIN SEÑAL · REINTENTO EN {reintento} S" if reintento is not None else "●  SIN SEÑAL"), "ERROR"
    return "●  CONECTANDO…", "MUTED"


def describir_grabacion(grabacion) -> str:
    duracion = grabacion.duration_seconds
    mb = grabacion.size_bytes / 1_048_576
    return (f"{grabacion.begin:%H:%M:%S}  →  {grabacion.end:%H:%M:%S}    {duracion // 60:02d}:{duracion % 60:02d}"
            f"    {grabacion.kind.upper():<10}  {mb:5.1f} MB")


class Tarjeta:
    """Una cámara en la grilla (o ampliada)."""

    def __init__(self, vista: "VistaCamaras", padre: tk.Misc, camara: dict, ampliada: bool) -> None:
        self.vista = vista
        self.camara = camara
        self.ampliada = ampliada
        app = vista.app
        self._ultimo = -1
        self._foto = None
        self._sirena_armada = False

        self.marco = tk.Frame(padre, bg=t.PANEL, highlightthickness=1, highlightbackground=t.BORDER)
        cabecera = tk.Frame(self.marco, bg=t.PANEL, padx=12, pady=8)
        cabecera.pack(fill="x")
        tk.Label(cabecera, text=camara["nombre"], bg=t.PANEL, fg=t.TEXT, font=("Segoe UI", 11, "bold")).pack(
            side="left")
        self.pastilla = tk.Label(cabecera, text="●  CONECTANDO…", bg=t.PANEL, fg=t.MUTED,
                                 font=("Consolas", 8, "bold"))
        self.pastilla.pack(side="left", padx=(12, 0))
        app._ui_button(cabecera, "⤡  VOLVER A LA GRILLA" if ampliada else "⤢  AMPLIAR",
                       lambda: vista.ampliar(None if ampliada else camara)).pack(side="right")

        cuerpo = tk.Frame(self.marco, bg=t.PANEL)
        cuerpo.pack(fill="both", expand=True)
        self.lienzo = tk.Frame(cuerpo, bg=t.BG)
        self.lienzo.pack(side="left", fill="both", expand=True)
        self.lienzo.pack_propagate(False)
        self.video = tk.Label(self.lienzo, bg=t.BG, fg=t.MUTED, text="", font=("Segoe UI", 10),
                              cursor="hand2")
        self.video.place(x=0, y=0, relwidth=1, relheight=1)
        self.video.bind("<Double-Button-1>", lambda _e: vista.ampliar(None if ampliada else camara))
        if ampliada:
            self._panel_ptz(cuerpo)

        self.estado = tk.Label(self.marco, text="", bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 9), anchor="w",
                               padx=12)
        self.estado.pack(fill="x", pady=(6, 0))
        botones = tk.Frame(self.marco, bg=t.PANEL, padx=10, pady=8)
        botones.pack(fill="x")
        self.b_escuchar = app._ui_button(botones, "🔊  ESCUCHAR", self._escuchar)
        self.b_hablar = app._ui_button(botones, "🎙  HABLAR", self._hablar)
        self.b_luz = app._ui_button(botones, "💡  LUZ", self._luz)
        self.b_sirena = app._ui_button(botones, "🚨  SIRENA", self._sirena, fg=t.ERROR)
        self.b_lentes = app._ui_button(botones, "◫  " + LENTES[self._central().estado(camara).lente], self._lentes,
                                       fg=t.MUTED)
        self.b_foto = app._ui_button(botones, "📷  FOTO", self._foto_ahora, fg=t.MUTED)
        for i, boton in enumerate((self.b_escuchar, self.b_hablar, self.b_luz, self.b_sirena, self.b_lentes,
                                   self.b_foto)):
            botones.grid_columnconfigure(i, weight=1, uniform="b")
            boton.grid(row=0, column=i, sticky="ew", padx=3)

    def _central(self):
        return self.vista.app._camaras()

    # --- PTZ (solo ampliada) ---------------------------------------------------------------------

    def _panel_ptz(self, padre: tk.Misc) -> None:
        app = self.vista.app
        # Ancho fijo: con ``kit.nota`` (que se ajusta al ancho de su padre) el panel se encogía y los textos
        # quedaban de una sílaba por renglón (2026-12-03).
        e = kit.escala(padre)
        self._ancho_panel = round(220 * e)
        panel = tk.Frame(padre, bg=t.PANEL, padx=14, pady=10, width=self._ancho_panel)
        panel.pack(side="right", fill="y")
        panel.pack_propagate(False)
        kit.titulo_seccion(panel, "MOVER LA CÁMARA").pack(anchor="w")
        cruz = tk.Frame(panel, bg=t.PANEL)
        cruz.pack(pady=(8, 12))
        for direccion, texto, fila, col in (("arriba", "▲", 0, 1), ("izquierda", "◀", 1, 0),
                                            ("derecha", "▶", 1, 2), ("abajo", "▼", 2, 1)):
            boton = tk.Button(cruz, text=texto, width=4, bg=t.PANEL_LIGHT, fg=t.CYAN, relief="flat",
                              activebackground=t.HOVER, font=("Segoe UI", 14, "bold"), cursor="hand2")
            boton.grid(row=fila, column=col, padx=3, pady=3)
            boton.bind("<ButtonPress-1>", lambda _e, d=direccion: self._central().ptz(self.camara).mover(d))
            boton.bind("<ButtonRelease-1>", lambda _e: self._central().ptz(self.camara).parar())
        tk.Label(cruz, text="■", bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 12)).grid(row=1, column=1)
        self._texto_panel(panel, "Mantené apretada una flecha.").pack(anchor="w")
        kit.titulo_seccion(panel, "POSICIONES GUARDADAS").pack(anchor="w", pady=(14, 4))
        self.presets = tk.Frame(panel, bg=t.PANEL)
        self.presets.pack(fill="x")
        app._ui_button(panel, "↻  ACTUALIZAR", self._cargar_presets, fg=t.MUTED).pack(anchor="w", pady=(6, 0))
        self._cargar_presets()

    def _texto_panel(self, padre: tk.Misc, texto: str) -> tk.Label:
        return tk.Label(padre, text=texto, bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 9), anchor="w", justify="left",
                        wraplength=self._ancho_panel - 30)

    def _cargar_presets(self) -> None:
        def trabajo():
            try:
                return self._central().presets(self.camara)
            except Exception as exc:
                logging.info("%s: no se pudieron leer las posiciones: %s", self.camara["nombre"], exc)
                return exc

        self.vista.en_hilo(trabajo, self._mostrar_presets)

    def _mostrar_presets(self, lista) -> None:
        if not self.presets.winfo_exists():
            return
        for hijo in self.presets.winfo_children():
            hijo.destroy()
        if isinstance(lista, Exception) or not lista:
            texto = "No se pudieron leer." if isinstance(lista, Exception) else "La cámara no tiene posiciones."
            self._texto_panel(self.presets, texto).pack(anchor="w")
            return
        for token, nombre in lista:
            self.vista.app._ui_button(self.presets, f"⌖  {nombre}", lambda tk_=token, n=nombre: self._ir(tk_, n)).pack(
                fill="x", pady=2)

    def _ir(self, token: str, nombre: str) -> None:
        self.vista.en_hilo(lambda: self._central().ir_a_preset(self.camara, token),
                           lambda r: self._aviso(f"Yendo a «{nombre}»." if not isinstance(r, Exception)
                                                 else f"No se pudo ir a «{nombre}»."))

    # --- Botones ----------------------------------------------------------------------------------

    def _aviso(self, texto: str) -> None:
        self._central().estado(self.camara).aviso = texto

    def _escuchar(self) -> None:
        self._central().escuchar(self.camara)

    def _hablar(self) -> None:
        self._aviso(self._central().hablar(self.camara))

    def _luz(self) -> None:
        def hecho(r):
            self._aviso(f"Luz {'prendida' if r is True else 'apagada'}." if not isinstance(r, Exception)
                        else f"No se pudo cambiar la luz: {r}")
        self.vista.en_hilo(lambda: self._central().luz(self.camara), hecho)

    def _sirena(self) -> None:
        if not self._sirena_armada:  # dos clics: la sirena se escucha en toda la cuadra
            self._sirena_armada = True
            self.b_sirena.configure(text="🚨  ¿SEGURO? CLIC")
            self.marco.after(3000, self._desarmar_sirena)
            return
        self._desarmar_sirena()
        self._aviso(self._central().sirena(self.camara))

    def _desarmar_sirena(self) -> None:
        self._sirena_armada = False
        if self.b_sirena.winfo_exists():
            self.b_sirena.configure(text="🚨  SIRENA")

    def _lentes(self) -> None:
        lente = self._central().cambiar_lente(self.camara)
        self.b_lentes.configure(text="◫  " + LENTES[lente])

    def _foto_ahora(self) -> None:
        def hecho(r):
            if isinstance(r, Exception):
                self._aviso(f"No se pudo sacar la foto: {r}")
            else:
                self._aviso(f"Foto guardada en Imágenes\\Jarvis\\Cámaras ({r.name}).")
        self.vista.en_hilo(lambda: self._central().foto(self.camara), hecho)

    # --- Cada cuadro --------------------------------------------------------------------------------

    def actualizar(self) -> None:
        from PIL import Image, ImageTk

        central = self._central()
        worker = central.video(self.camara, "main" if self.ampliada else "sub")
        ancho, alto = self.lienzo.winfo_width(), self.lienzo.winfo_height()
        if ancho > 2 and alto > 2:
            worker.set_target_size(ancho, alto)
        imagen, numero = worker.latest_frame()
        if imagen is not None and numero != self._ultimo:
            self._ultimo = numero
            self._foto = ImageTk.PhotoImage(Image.fromarray(imagen), master=self.video)
            self.video.configure(image=self._foto, text="")
        texto, color = texto_pastilla(worker.phase.value, worker.quality, worker.retry_in_seconds)
        _poner(self.pastilla, text=texto, fg=kit.color(color))
        estado = central.estado(self.camara)
        hablando_aca = central.transmitiendo() == self.camara["ip"]
        _poner(self.b_escuchar, text="🔇  NO ESCUCHAR" if estado.escuchando else "🔊  ESCUCHAR",
               fg=t.VIOLET if estado.escuchando else t.CYAN)
        _poner(self.b_hablar, text="■  CORTAR" if hablando_aca else "🎙  HABLAR",
               fg=t.ERROR if hablando_aca else t.CYAN)
        _poner(self.b_luz, text="💡  LUZ: SÍ" if estado.luz else "💡  LUZ", fg=t.VIOLET if estado.luz else t.CYAN)
        partes = [p for p in (estado.voz, estado.audio if estado.escuchando or "no" in estado.audio.lower() else "",
                              estado.ptz, estado.aviso) if p]
        _poner(self.estado, text="   ·   ".join(partes))


def _poner(widget: tk.Widget, **opciones) -> None:
    """``configure`` solo si algo cambió (15 veces por segundo, en cada tarjeta)."""
    cambios = {k: v for k, v in opciones.items() if str(widget.cget(k)) != str(v)}
    if cambios:
        widget.configure(**cambios)


class VistaCamaras:
    def __init__(self, app, page: tk.Frame) -> None:
        self.app = app
        self.page = page
        self.tarjetas: list[Tarjeta] = []
        self.ampliada: dict | None = None
        self._reloj = None
        self._resultados: queue.Queue = queue.Queue()
        self._columnas = 0

        marco = tk.Frame(page, bg=t.BG, padx=28, pady=14)
        marco.pack(fill="both", expand=True)
        cabecera = tk.Frame(marco, bg=t.BG)
        cabecera.pack(fill="x")
        kit.nota(cabecera, "Tus cámaras en vivo. Doble clic en un video para ampliarlo y moverlo. "
                 "Por voz: «mostrame la cámara 91», «prendé la luz de la cámara 77», «sacale una foto a la "
                 "cámara».", fondo="BG").pack(side="left", fill="x", expand=True)
        self.b_modo = app._ui_button(cabecera, "🎞  GRABACIONES", self.alternar_grabaciones)
        self.b_modo.pack(side="right", padx=(16, 0))
        self.b_avisos = app._ui_button(cabecera, "🔔  AVISOS", app._alternar_avisos_camaras)
        self.b_avisos.pack(side="right", padx=(16, 0))
        app._ui_button(cabecera, "🛡  FRIGATE", app._abrir_frigate).pack(side="right", padx=(16, 0))
        self.pintar_avisos(app._avisos_camaras_activos())
        self.cuerpo = tk.Frame(marco, bg=t.BG)
        self.cuerpo.pack(fill="both", expand=True, pady=(12, 0))
        self.vivo = tk.Frame(self.cuerpo, bg=t.BG)
        self.grabaciones = Grabaciones(self, self.cuerpo)
        self.vivo.pack(fill="both", expand=True)
        self.vivo.bind("<Configure>", lambda e: kit.postergar(self.vivo, self._acomodar, clave="cols"))
        self._en_grabaciones = False

    def pintar_avisos(self, activos: bool) -> None:
        """«🔔 AVISOS» / «🔕 AVISOS EN PAUSA»: si Jarvis avisa cuando una cámara detecta a alguien."""
        if self.b_avisos.winfo_exists():
            self.b_avisos.configure(text="🔔  AVISOS ACTIVOS" if activos else "🔕  AVISOS EN PAUSA",
                                    fg=t.CYAN if activos else t.MUTED)

    # Hilos → Tk
    def en_hilo(self, trabajo, al_terminar) -> None:
        def correr():
            try:
                resultado = trabajo()
            except Exception as exc:
                resultado = exc
            self._resultados.put((al_terminar, resultado))

        threading.Thread(target=correr, name="JarvisCamarasTrabajo", daemon=True).start()

    def _vaciar_resultados(self) -> None:
        while True:
            try:
                funcion, resultado = self._resultados.get_nowait()
            except queue.Empty:
                return
            try:
                funcion(resultado)
            except Exception:
                logging.exception("Error al mostrar un resultado de las cámaras.")

    # Armado
    def armar(self) -> None:
        for tarjeta in self.tarjetas:
            tarjeta.marco.destroy()
        self.tarjetas = []
        for hijo in self.vivo.winfo_children():
            hijo.destroy()
        camaras = self.app._camaras().camaras
        if not camaras:
            kit.nota(self.vivo, "No encontré cámaras. Jarvis las toma de la app de escritorio de cámaras "
                     "(config_cameras.json) la primera vez; agregalas ahí y volvé a abrir esta sección.",
                     fondo="BG").pack(anchor="w")
            return
        mostrar = [self.ampliada] if self.ampliada else camaras
        for camara in mostrar:
            self.tarjetas.append(Tarjeta(self, self.vivo, camara, ampliada=self.ampliada is not None))
        self._columnas = 0
        self._acomodar()

    def _acomodar(self) -> None:
        if not self.tarjetas:
            return
        ancho = self.vivo.winfo_width()
        columnas = columnas_para(ancho, len(self.tarjetas), kit.escala(self.vivo))
        if columnas == self._columnas:
            return
        self._columnas = columnas
        filas = (len(self.tarjetas) + columnas - 1) // columnas
        for i in range(4):
            self.vivo.grid_columnconfigure(i, weight=1 if i < columnas else 0, uniform="c" if i < columnas else "")
            self.vivo.grid_rowconfigure(i, weight=1 if i < filas else 0, uniform="f" if i < filas else "")
        for i, tarjeta in enumerate(self.tarjetas):
            tarjeta.marco.grid(row=i // columnas, column=i % columnas, sticky="nsew", padx=6, pady=6)

    def ampliar(self, camara: dict | None) -> None:
        if self.ampliada is not None:
            self.app._camaras().ptz(self.ampliada).parar()
        self.ampliada = camara
        if camara is None:
            self.app._camaras().detener_video()  # la ampliada iba en HD: la grilla vuelve a SD
        else:
            for otra in self.app._camaras().camaras:
                if otra["ip"] != camara["ip"]:
                    self.app._camaras().detener_video(otra)
        self.armar()

    def alternar_grabaciones(self, mostrar: bool | None = None) -> None:
        self._en_grabaciones = not self._en_grabaciones if mostrar is None else mostrar
        if self._en_grabaciones:
            self.app._camaras().detener_video()
            self.vivo.pack_forget()
            self.grabaciones.marco.pack(fill="both", expand=True)
            self.grabaciones.al_mostrar()
            self.b_modo.configure(text="◉  EN VIVO")
        else:
            self.grabaciones.cerrar_reproductor()
            self.grabaciones.marco.pack_forget()
            self.vivo.pack(fill="both", expand=True)
            self.b_modo.configure(text="🎞  GRABACIONES")

    # Reloj
    def entrar(self) -> None:
        if not self.tarjetas:
            self.armar()
        if self._reloj is None:
            self._tick()

    def salir(self) -> None:
        if self._reloj is not None:
            self.page.after_cancel(self._reloj)
            self._reloj = None
        self.grabaciones.cerrar_reproductor()
        central = self.app.__dict__.get("_central_camaras")
        if central is not None:
            central.detener_video()
            for camara in central.camaras:
                central.escuchar(camara, False)
                central.ptz(camara).parar()

    def _tick(self) -> None:
        self._reloj = None
        if not self.page.winfo_exists():
            return
        self._vaciar_resultados()
        visible = self.app.root.state() not in ("withdrawn", "iconic")
        if not visible:
            self.app._camaras().detener_video()  # en la bandeja no se decodifica nada
            for tarjeta in self.tarjetas:
                tarjeta._ultimo = -1
        elif self._en_grabaciones:
            try:
                self.grabaciones.actualizar()
            except tk.TclError:
                pass
        else:
            for tarjeta in self.tarjetas:
                try:
                    tarjeta.actualizar()
                except tk.TclError:
                    pass
        self._reloj = self.page.after(CUADRO_MS if visible else 500, self._tick)


class Grabaciones:
    """Las grabaciones de la SD por cámara y día, con un reproductor en streaming (2026-12-03, pedido del
    usuario): al elegir una se baja a memoria y se reproduce mientras llega; solo «DESCARGAR» la guarda.

    Con «🛡 DETECCIONES» (2026-12-06, pedido del usuario) la lista son los eventos de Frigate de ese día
    (hora, qué y su descripción) y el reproductor es ``ReproductorClip``: mismos controles; «DESCARGAR» guarda
    el clip original en alta."""

    def __init__(self, vista: VistaCamaras, padre: tk.Misc) -> None:
        self.vista = vista
        app = vista.app
        self.camara: dict | None = None
        self.dia = dt.date.today()
        self.lista_grabaciones: list = []
        self.reproductor = None
        self._foto = None
        self._ultimo = -1
        self.modo = "sd"  # "sd": grabaciones de la tarjeta; "frigate": detecciones de Frigate
        e = kit.escala(padre)

        self.marco = tk.Frame(padre, bg=t.BG)
        barra = tk.Frame(self.marco, bg=t.BG)
        barra.pack(fill="x")
        self.chips = tk.Frame(barra, bg=t.BG)
        self.chips.pack(side="left")
        dias = tk.Frame(barra, bg=t.BG)
        dias.pack(side="right")
        app._ui_button(dias, "◀", lambda: self._mover_dia(-1), fg=t.MUTED).pack(side="left")
        self.etiqueta_dia = tk.Label(dias, text="", bg=t.BG, fg=t.TEXT, font=("Consolas", 10, "bold"), padx=12)
        self.etiqueta_dia.pack(side="left")
        app._ui_button(dias, "▶", lambda: self._mover_dia(1), fg=t.MUTED).pack(side="left")
        app._ui_button(dias, "HOY", self._hoy, fg=t.MUTED).pack(side="left", padx=(8, 0))
        app._ui_button(dias, "↻", self.cargar, fg=t.MUTED).pack(side="left", padx=(8, 0))
        self.b_fuente = app._ui_button(barra, "🛡  DETECCIONES", self._alternar_fuente)
        self.b_fuente.pack(side="right", padx=(0, 16))

        cuerpo = tk.Frame(self.marco, bg=t.BG)
        cuerpo.pack(fill="both", expand=True, pady=(12, 0))
        # Izquierda: la lista (ancho fijo); derecha: el reproductor.
        caja = tk.Frame(cuerpo, bg=t.PANEL, highlightthickness=1, highlightbackground=t.BORDER,
                        width=round(360 * e))
        caja.pack(side="left", fill="y")
        caja.pack_propagate(False)
        self.lista = tk.Listbox(caja, bg=t.PANEL, fg=t.TEXT, selectbackground=t.CYAN_DARK, selectforeground=t.TEXT,
                                relief="flat", bd=0, highlightthickness=0, font=("Consolas", 10), activestyle="none",
                                exportselection=False)
        barra_scroll = tk.Scrollbar(caja, orient="vertical", command=self.lista.yview)
        self.lista.configure(yscrollcommand=barra_scroll.set)
        barra_scroll.pack(side="right", fill="y")
        self.lista.pack(side="left", fill="both", expand=True, padx=8, pady=8)
        self.lista.bind("<<ListboxSelect>>", lambda _e: self.reproducir())
        self._lista_sd = (self.lista, barra_scroll)
        # Detecciones (2026-12-06): tarjetas con la descripción entera en varias líneas (en la caja de una línea
        # de las grabaciones se cortaba).
        self.caja_det = tk.Frame(caja, bg=t.PANEL)
        self.lienzo_det = tk.Canvas(self.caja_det, bg=t.PANEL, highlightthickness=0, bd=0)
        barra_det = tk.Scrollbar(self.caja_det, orient="vertical", command=self.lienzo_det.yview)
        self.lienzo_det.configure(yscrollcommand=barra_det.set)
        barra_det.pack(side="right", fill="y")
        self.lienzo_det.pack(side="left", fill="both", expand=True)
        self.lista_det = tk.Frame(self.lienzo_det, bg=t.PANEL)
        self.lista_det.jarvis_scroll = self.lienzo_det
        self._item_det = self.lienzo_det.create_window((0, 0), window=self.lista_det, anchor="nw")
        self.lienzo_det.bind("<Configure>", lambda ev: self.lienzo_det.itemconfigure(self._item_det, width=ev.width))
        self.lista_det.bind("<Configure>", lambda _e: self.lienzo_det.configure(
            scrollregion=self.lienzo_det.bbox("all")))
        self._filas_det: list[tk.Frame] = []
        self._elegida_det: int | None = None

        reproductor = tk.Frame(cuerpo, bg=t.PANEL, highlightthickness=1, highlightbackground=t.BORDER)
        reproductor.pack(side="left", fill="both", expand=True, padx=(12, 0))
        self.titulo = tk.Label(reproductor, text="Elegí una grabación de la lista: se reproduce sin guardarse.",
                               bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 10, "bold"), anchor="w", padx=12, pady=8)
        self.titulo.pack(fill="x")
        self.lienzo = tk.Frame(reproductor, bg=t.BG)
        self.lienzo.pack(fill="both", expand=True)
        self.lienzo.pack_propagate(False)
        self.video = tk.Label(self.lienzo, bg=t.BG, fg=t.MUTED, font=("Segoe UI", 11))
        self.video.place(x=0, y=0, relwidth=1, relheight=1)
        self.video.bind("<Button-1>", lambda _e: self._pausa())

        self.barra = tk.Canvas(reproductor, bg=t.PANEL, height=round(14 * e), highlightthickness=0, cursor="hand2")
        self.barra.pack(fill="x", padx=12, pady=(10, 0))
        self.barra.bind("<Button-1>", self._clic_barra)
        controles = tk.Frame(reproductor, bg=t.PANEL, padx=12, pady=8)
        controles.pack(fill="x")
        self.b_pausa = app._ui_button(controles, "⏸  PAUSA", self._pausa)
        self.b_pausa.pack(side="left")
        self.b_sonido = app._ui_button(controles, "🔊  SONIDO", self._sonido, fg=t.MUTED)
        self.b_sonido.pack(side="left", padx=(8, 0))
        self.tiempo = tk.Label(controles, text="", bg=t.PANEL, fg=t.TEXT, font=("Consolas", 10, "bold"), padx=12)
        self.tiempo.pack(side="left")
        app._ui_button(controles, "⬇  DESCARGAR", self._descargar).pack(side="right")
        self.estado = tk.Label(controles, text="", bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 9), anchor="e")
        self.estado.pack(side="right", fill="x", expand=True, padx=(0, 12))

    def al_mostrar(self) -> None:
        camaras = self.vista.app._camaras().camaras
        for hijo in self.chips.winfo_children():
            hijo.destroy()
        if self.camara is None and camaras:
            self.camara = camaras[0]
        for camara in camaras:
            activa = self.camara is not None and camara["ip"] == self.camara["ip"]
            kit.boton(self.chips, camara["nombre"], lambda c=camara: self._elegir(c), primario=activa,
                      fondo="BG").pack(side="left", padx=(0, 6))
        self.cargar()

    def _alternar_fuente(self) -> None:
        self.cerrar_reproductor()
        self.modo = "frigate" if self.modo == "sd" else "sd"
        self.b_fuente.configure(text="💾  GRABACIONES DE LA SD" if self.modo == "frigate" else "🛡  DETECCIONES")
        self._mostrar_lista()
        self.titulo.configure(text="Elegí una detección: se reproduce sin guardarse." if self.modo == "frigate"
                              else "Elegí una grabación de la lista: se reproduce sin guardarse.", fg=t.MUTED)
        self.video.configure(image="", text="")
        self.cargar()

    def _mostrar_lista(self) -> None:
        """La caja de una línea para las grabaciones de la SD; las tarjetas para las detecciones."""
        lista, barra = self._lista_sd
        if self.modo == "frigate":
            lista.pack_forget()
            barra.pack_forget()
            self.caja_det.pack(fill="both", expand=True, padx=(8, 0), pady=8)
        else:
            self.caja_det.pack_forget()
            barra.pack(side="right", fill="y")
            lista.pack(side="left", fill="both", expand=True, padx=8, pady=8)

    def _llenar_detecciones(self, eventos: list[dict]) -> None:
        import jarvis_frigate

        for fila in self._filas_det:
            fila.destroy()
        self._filas_det, self._elegida_det = [], None
        ancho = max(200, self.lienzo_det.winfo_width() - 24)
        for indice, evento in enumerate(eventos):
            fila = tk.Frame(self.lista_det, bg=t.PANEL_LIGHT, padx=10, pady=8, cursor="hand2", highlightthickness=1,
                            highlightbackground=t.BORDER)
            fila.pack(fill="x", pady=(0, 6), padx=(0, 6))
            cuando = dt.datetime.fromtimestamp(evento["start_time"])
            que = (jarvis_frigate.etiqueta(evento) or "algo").capitalize()
            arriba = tk.Label(fila, text=f"{cuando:%H:%M:%S}  ·  {que.upper()}", bg=t.PANEL_LIGHT, fg=t.CYAN,
                              font=("Consolas", 9, "bold"), anchor="w")
            arriba.pack(fill="x")
            texto = jarvis_frigate.descripcion(evento) or "Sin descripción todavía."
            abajo = tk.Label(fila, text=texto, bg=t.PANEL_LIGHT, fg=t.TEXT if jarvis_frigate.descripcion(evento) else t.MUTED,
                             font=("Segoe UI", 9), anchor="w", justify="left", wraplength=ancho)
            abajo.pack(fill="x", pady=(2, 0))
            abajo.bind("<Configure>", lambda e, etiqueta=abajo: e.width > 50 and kit.postergar(
                etiqueta, lambda: etiqueta.configure(wraplength=e.width - 4), clave="ancho"))
            for widget in (fila, arriba, abajo):
                widget.bind("<Button-1>", lambda _e, i=indice: self._elegir_deteccion(i))
            self._filas_det.append(fila)
        self.lienzo_det.yview_moveto(0)

    def _elegir_deteccion(self, indice: int) -> None:
        if not 0 <= indice < len(self.lista_grabaciones):
            return
        for i, fila in enumerate(self._filas_det):
            color = t.CYAN_DARK if i == indice else t.PANEL_LIGHT
            fila.configure(bg=color, highlightbackground=t.CYAN if i == indice else t.BORDER)
            for hijo in fila.winfo_children():
                hijo.configure(bg=color)
        self._elegida_det = indice
        evento = self.lista_grabaciones[indice]
        if self.reproductor is not None and self.reproductor.grabacion == evento:
            return
        self.cerrar_reproductor()
        self._reproducir_deteccion(evento)

    def _elegir(self, camara: dict) -> None:
        self.cerrar_reproductor()
        self.camara = camara
        self.al_mostrar()

    def _mover_dia(self, dias: int) -> None:
        nuevo = self.dia + dt.timedelta(days=dias)
        if nuevo <= dt.date.today():
            self.dia = nuevo
            self.cargar()

    def _hoy(self) -> None:
        self.dia = dt.date.today()
        self.cargar()

    def cargar(self) -> None:
        import jarvis_cam_archivos

        self.etiqueta_dia.configure(text="HOY" if self.dia == dt.date.today() else f"{self.dia:%d/%m/%Y}")
        self.lista.delete(0, "end")
        self.lista_grabaciones = []
        self._llenar_detecciones([])
        camara = self.camara
        if camara is None:
            return
        if self.modo == "frigate":
            self._cargar_detecciones(camara)
            return
        self.estado.configure(text=f"Buscando grabaciones de {camara['nombre']}…")
        dia = self.dia

        def trabajo():
            with jarvis_cam_archivos.DvripClient(camara["ip"], camara["user"], camara["pass"]) as cliente:
                return cliente.list_recordings(*jarvis_cam_archivos.day_range(dia))

        def hecho(resultado):
            if camara is not self.camara or dia != self.dia:
                return
            if isinstance(resultado, Exception):
                self.estado.configure(text=f"No se pudo leer la SD: {resultado}")
                return
            self.lista_grabaciones = list(reversed(resultado))  # las más recientes primero
            for grabacion in self.lista_grabaciones:
                self.lista.insert("end", describir_grabacion(grabacion))
            self.estado.configure(text=f"{len(resultado)} grabaciones." if resultado else "No hay grabaciones ese día.")

        self.vista.en_hilo(trabajo, hecho)

    def _cargar_detecciones(self, camara: dict) -> None:
        import jarvis_frigate

        if self.vista.app.__dict__.get("_frigate") is None:
            self.estado.configure(text="Frigate no está andando: no hay detecciones para ver.")
            return
        self.estado.configure(text=f"Buscando detecciones de {camara['nombre']}…")
        dia = self.dia
        nombre = jarvis_frigate.nombre_frigate(camara)

        def trabajo():
            desde = dt.datetime.combine(dia, dt.time())
            eventos = jarvis_frigate.eventos_entre(desde.timestamp(), (desde + dt.timedelta(days=1)).timestamp(),
                                                   [nombre])
            return [e for e in jarvis_frigate.utiles(eventos) if e.get("has_clip")]

        def hecho(resultado):
            if camara is not self.camara or dia != self.dia or self.modo != "frigate":
                return
            if isinstance(resultado, Exception):
                self.estado.configure(text=f"No se pudo leer Frigate: {resultado}")
                return
            self.lista_grabaciones = list(reversed(resultado))  # las más recientes primero
            self._llenar_detecciones(self.lista_grabaciones)
            self.estado.configure(text=f"{len(resultado)} detecciones con clip." if resultado
                                  else "No hay detecciones ese día.")

        self.vista.en_hilo(trabajo, hecho)

    # --- Reproductor ------------------------------------------------------------------------------

    def cerrar_reproductor(self) -> None:
        if self.reproductor is not None:
            self.reproductor.cerrar()
            self.reproductor = None

    def reproducir(self) -> None:
        import jarvis_cam_reproductor

        seleccion = self.lista.curselection()
        if not seleccion or self.camara is None:
            return
        grabacion = self.lista_grabaciones[seleccion[0]]
        if self.reproductor is not None and self.reproductor.grabacion == grabacion:
            return
        self.cerrar_reproductor()
        if self.modo == "frigate":
            self._reproducir_deteccion(grabacion)
            return
        self.reproductor = jarvis_cam_reproductor.Reproductor(self.camara, grabacion)
        self.reproductor.lente = self.vista.app._camaras().estado(self.camara).lente
        self.reproductor.iniciar()
        self._ultimo = -1
        self._foto = None
        self.video.configure(image="", text="Cargando…")
        self.titulo.configure(text=f"{self.camara['nombre']}  ·  {grabacion.begin:%d/%m %H:%M:%S}  ·  "
                                   f"{grabacion.kind}", fg=t.TEXT)

    def _reproducir_deteccion(self, evento: dict) -> None:
        import jarvis_cam_reproductor
        import jarvis_frigate

        self.reproductor = jarvis_cam_reproductor.ReproductorClip(self.camara, evento)
        self.reproductor.lente = self.vista.app._camaras().estado(self.camara).lente
        self.reproductor.iniciar()
        self._ultimo = -1
        self._foto = None
        self.video.configure(image="", text="Cargando…")
        cuando = dt.datetime.fromtimestamp(evento["start_time"])
        que = (jarvis_frigate.etiqueta(evento) or "algo").capitalize()
        self.titulo.configure(text=f"{self.camara['nombre']}  ·  {cuando:%d/%m %H:%M:%S}  ·  {que} (Frigate)",
                              fg=t.TEXT)

    def _pausa(self) -> None:
        if self.reproductor is not None:
            self.reproductor.alternar_pausa()

    def _sonido(self) -> None:
        if self.reproductor is not None:
            self.reproductor.con_sonido = not self.reproductor.con_sonido

    def _clic_barra(self, evento) -> None:
        if self.reproductor is not None and self.barra.winfo_width() > 1:
            self.reproductor.saltar(min(1.0, max(0.0, evento.x / self.barra.winfo_width())))

    def _descargar(self) -> None:
        import jarvis_camaras

        if self.reproductor is None:
            self.estado.configure(text="Elegí una grabación de la lista.")
            return
        r = self.reproductor
        evento = getattr(r, "evento", None)
        cuando = dt.datetime.fromtimestamp(evento["start_time"]) if evento else r.grabacion.begin
        ruta = jarvis_camaras.carpeta_videos() / jarvis_camaras.nombre_archivo(self.camara, cuando, "mp4")
        r.aviso = r.guardar(ruta)

    def actualizar(self) -> None:
        from PIL import Image, ImageTk

        r = self.reproductor
        if r is None:
            _poner(self.tiempo, text="")
            self.barra.delete("all")
            return
        ancho, alto = self.lienzo.winfo_width(), self.lienzo.winfo_height()
        if ancho > 2 and alto > 2:
            r.tamano = (ancho, alto)
        imagen, numero = r.ultimo_cuadro()
        if imagen is not None and numero != self._ultimo:
            self._ultimo = numero
            self._foto = ImageTk.PhotoImage(Image.fromarray(imagen), master=self.video)
            self.video.configure(image=self._foto, text="")
        _poner(self.b_pausa, text="▶  VER DE NUEVO" if r.terminado else ("▶  SEGUIR" if r.pausado else "⏸  PAUSA"))
        _poner(self.b_sonido, text="🔊  SONIDO" if r.con_sonido else "🔇  SIN SONIDO",
               fg=t.MUTED if r.con_sonido else t.ERROR)
        _poner(self.tiempo, text=r.tiempos())
        if r.error:
            texto = r.error
        elif r.aviso:
            texto = r.aviso
        elif r.esperando and not r.pausado:
            texto = f"Cargando… {round(r.fraccion_bajada() * 100)} %"
        elif not r.bajada_completa:
            texto = f"Precargado {round(r.fraccion_bajada() * 100)} %"
        else:
            texto = "Lista (no se guardó: «DESCARGAR» para quedártela)."
        _poner(self.estado, text=texto)
        self._dibujar_barra(r)

    def _dibujar_barra(self, r) -> None:
        ancho, alto = self.barra.winfo_width(), self.barra.winfo_height()
        clave = (ancho, round(r.fraccion_bajada(), 3), round(r.fraccion_vista(), 3))
        if getattr(self, "_barra_clave", None) == clave:
            return
        self._barra_clave = clave
        c = self.barra
        c.delete("all")
        medio, grosor = alto / 2, max(3, alto // 3)
        c.create_line(2, medio, ancho - 2, medio, fill=t.BORDER, width=grosor, capstyle="round")
        c.create_line(2, medio, max(2, ancho * clave[1]), medio, fill=t.MUTED, width=grosor, capstyle="round")
        x = max(2, ancho * clave[2])
        c.create_line(2, medio, x, medio, fill=t.CYAN, width=grosor, capstyle="round")
        c.create_oval(x - alto / 2 + 1, 1, x + alto / 2 - 1, alto - 1, fill=t.CYAN, outline="")


def describir_deteccion(evento: dict) -> str:
    """«21:24:05  Persona  · Un hombre se sienta en la mesa…» para la lista de detecciones."""
    import jarvis_frigate

    cuando = dt.datetime.fromtimestamp(evento["start_time"])
    que = (jarvis_frigate.etiqueta(evento) or "algo").capitalize()
    texto = jarvis_frigate.descripcion(evento)
    linea = f"{cuando:%H:%M:%S}  {que}"
    return f"{linea}  · {texto[:70]}{'…' if len(texto) > 70 else ''}" if texto else linea


def construir(app, page: tk.Frame) -> None:
    app._vista_camaras = VistaCamaras(app, page)


def construir_ajustes_descripciones(app, cuerpo: tk.Frame) -> None:
    """⚙ Ajustes → Juegos y rendimiento: en qué horario Frigate describe lo que ve (2026-12-10)."""
    marco = tk.Frame(cuerpo, bg=t.PANEL, padx=18, pady=14, highlightthickness=1, highlightbackground=t.BORDER)
    marco.pack(fill="x", pady=(0, 10))
    tk.Label(marco, text="Descripciones de las cámaras (IA)", bg=t.PANEL, fg=t.TEXT,
             font=("Segoe UI", 11, "bold"), anchor="w").pack(fill="x")
    detalle = tk.Label(marco, text="Frigate le pide al modelo de visión que describa a quién vio. Ocupa unos 4 GB de "
                       "la tarjeta y, con el resto cargado, la llenaba (la PC se ponía lenta y los videos a los tirones). "
                       "Fuera de este horario las descripciones se pausan: Frigate sigue detectando, grabando y "
                       "avisando. El mismo inicio y fin = todo el día.", bg=t.PANEL, fg=t.MUTED, justify="left",
                       anchor="w", wraplength=540, font=("Segoe UI", 9))
    detalle.pack(fill="x", pady=(2, 10))
    detalle.bind("<Configure>", lambda e: detalle.configure(wraplength=max(200, e.width - 10)))
    fila = tk.Frame(marco, bg=t.PANEL)
    fila.pack(fill="x")
    import jarvis_frigate

    desde, hasta = app._horario_descripciones() or jarvis_frigate.HORARIO_DESCRIPCIONES
    entradas = []
    for texto, valor in (("De", desde), ("a", hasta)):
        tk.Label(fila, text=texto, bg=t.PANEL, fg=t.TEXT, font=("Segoe UI", 10)).pack(side="left", padx=(0, 6))
        entrada = tk.Entry(fila, width=6, bg=t.PANEL_LIGHT, fg=t.TEXT, insertbackground=t.CYAN, relief="flat",
                           font=("Segoe UI", 10), justify="center", highlightthickness=1,
                           highlightbackground=t.BORDER, highlightcolor=t.CYAN)
        entrada.insert(0, valor)
        entrada.pack(side="left", ipady=5, padx=(0, 10))
        entrada.bind("<Return>", lambda _e: app._guardar_horario_desde_ajustes())
        entradas.append(entrada)
    app.frigate_desde_entry, app.frigate_hasta_entry = entradas
    app._ui_button(fila, "GUARDAR", app._guardar_horario_desde_ajustes).pack(side="left")
    app.frigate_horario_estado = tk.Label(marco, text="", bg=t.PANEL, fg=t.CYAN, font=("Segoe UI", 9), anchor="w")
    app.frigate_horario_estado.pack(fill="x", pady=(8, 0))
    app._pintar_horario_descripciones()
