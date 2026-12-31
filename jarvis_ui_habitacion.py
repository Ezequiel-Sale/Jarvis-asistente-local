"""AURA → HABITACIÓN (2026-12-16, pedido del usuario): la habitación en 3D dentro de la ventana de Jarvis.

Tk no dibuja 3D: la página three.js (``aura3d/``, servida por ``jarvis_aura3d.Servidor``) va en un WebView2 (el
motor de Edge que trae Windows) incrustado en un marco de Tk por su HWND, con los DLL que trae pywebview.

Reglas que salieron de la prueba (fase 1):
- WebView2 pide el hilo de la ventana en STA de COM (el de Tk lo está; si no, se avisa en la vista).
- NINGÚN evento de .NET se suscribe desde Python: si WebView2 llamara a Python mientras el bucle de Tk soltó el
  GIL, Python aborta. Las tareas de .NET se revisan con ``after`` y los toques llegan por HTTP local.

Se prepara en segundo plano al entrar a cualquier pestaña de AURA (``precargar``) y se muestra recién cuando la
escena ya está dibujada (``window.aura.lista``); se cierra 10 minutos después de salir, para no dejar los procesos
de WebView2 (~300 MB) ocupando memoria. Al salir no se oculta con ``IsVisible`` (la pestaña oculta ya la tapa):
2026-12-16, en Jarvis la vista no volvía a aparecer al regresar a la pestaña. Quieta no usa la placa de video: la
página dibuja solo cuando algo cambia.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import tkinter as tk
from pathlib import Path

import jarvis_core
import jarvis_theme as t
import jarvis_ui_kit as kit

CIERRE_DIFERIDO_MS = 600_000
ESPERA_LISTA_S = 25
ESPERA_TAREA_MS = 30
RPC_E_CHANGED_MODE = 0x80010106


def carpeta_webview2() -> tuple[Path, Path]:
    """(carpeta de Microsoft.Web.WebView2.Core.dll, carpeta de WebView2Loader.dll)."""
    if getattr(sys, "frozen", False):
        base = Path(sys._MEIPASS) / "webview2"
        return base, base
    import webview

    lib = Path(webview.__file__).resolve().parent / "lib"
    return lib, lib / "runtimes" / "win-x64" / "native"


_cargador_listo = False


def configurar_cargador(entorno, carpeta: Path) -> None:
    """Dónde está WebView2Loader.dll: se dice una sola vez por arranque, antes de crear el primer entorno.
    2026-12-17: se repetía al reabrir la vista (cerrada a los 10 min sin uso) y WebView2 lo rechazaba: la
    habitación no volvía a abrirse hasta reiniciar Jarvis."""
    global _cargador_listo
    if not _cargador_listo:
        entorno.SetLoaderDllFolderPath(str(carpeta))
        _cargador_listo = True


class Habitacion3D:
    def __init__(self, app, page: tk.Frame) -> None:
        self.app, self.page = app, page
        # Tamaño pedido propio: el 3D es una ventana de Edge, no un widget de Tk, y sin esto la pestaña pedía 1×1
        # y Tk, al volver a ella, a veces no la mostraba (2026-12-16; lo cubre también ``_vigilar``).
        self.marco = tk.Frame(page, bg=t.BG, width=640, height=480)
        self.marco.pack_propagate(False)
        self.marco.pack(fill="both", expand=True)
        self.aviso = kit.nota(self.marco, "", fondo="BG")
        self.controlador = None
        self._tareas: dict[str, object] = {}
        self._cierre = None
        self._visible = False
        self._lista = False
        self.error = ""
        self.marco.bind("<Configure>", lambda _e: self._ajustar())

    # --- Ciclo de vida --------------------------------------------------------------------------------
    def precargar(self) -> None:
        """En otra pestaña de AURA: se va armando sin mostrarse, para que HABITACIÓN aparezca al instante."""
        if self.controlador is None and not self._tareas and not self.error:
            self._crear()
        self._programar_cierre()

    def entrar(self) -> None:
        self._visible = True
        if self._cierre is not None:
            self.page.after_cancel(self._cierre)
            self._cierre = None
        if self.controlador is not None:
            self.marco.update_idletasks()
            self._ajustar()
            try:
                self.controlador.NotifyParentWindowPositionChanged()
            except Exception:
                logging.debug("WebView2 no aceptó el aviso de posición.", exc_info=True)
            if self._lista:
                self.controlador.IsVisible = True
            self.ejecutar("window.aura ? (window.aura.dibujar(), 'ok') : 'sin escena'")
            logging.info("AURA 3D: de vuelta en la habitación (%dx%d).", self.marco.winfo_width(), self.marco.winfo_height())
            self._vigilar()
            return
        if not self._tareas:
            self._crear()

    def _vigilar(self) -> None:
        """Mientras la pestaña está a la vista, cada 300 ms: si Windows ocultó su ventana o la del marco (con el
        WebView2 adentro), se vuelven a mostrar. 2026-12-16: en Jarvis, al volver a HABITACIÓN, Windows dejaba
        ocultas esas dos ventanas aunque Tk las diera por mostradas (a los 60 y 600 ms estaban bien; se ocultaban
        después) y la pestaña quedaba vacía; en una prueba aparte no pasaba. El registro anota cuándo pasa."""
        if self.__dict__.get("_vigia") is not None:
            return
        import time

        self._vuelta = time.perf_counter()

        def revisar() -> None:
            self._vigia = None
            if not self._visible or not self.page.winfo_exists():
                return
            user32 = ctypes.windll.user32
            for nombre, widget in (("la ventana de la pestaña", self.page), ("la ventana del 3D", self.marco)):
                hwnd = widget.winfo_id()
                if not user32.IsWindowVisible(hwnd):
                    user32.ShowWindow(hwnd, 8)  # SW_SHOWNA: sin robar el foco
                    logging.warning("AURA 3D: %s quedó oculta %.1f s después de volver (Tk: mapeada=%s, "
                                    "visible=%s): la muestro.", nombre, time.perf_counter() - self._vuelta,
                                    widget.winfo_ismapped(), widget.winfo_viewable())
                    self._ajustar()
            self._vigia = self.page.after(300, revisar)

        self._vigia = self.page.after(60, revisar)

    def salir(self) -> None:
        self._visible = False
        self._programar_cierre()

    def _programar_cierre(self) -> None:
        if self._cierre is None and not self._visible:
            self._cierre = self.page.after(CIERRE_DIFERIDO_MS, self.cerrar)

    def cerrar(self) -> None:
        self._cierre = None
        if self.controlador is not None:
            try:
                self.controlador.Close()
            except Exception:
                logging.debug("No se pudo cerrar el WebView2 de la habitación.", exc_info=True)
            self.controlador = None
            self._lista = False
            logging.info("AURA 3D: cerré la vista 3D (sin usarla hace 10 min).")

    def _mostrar_aviso(self, texto: str) -> None:
        self.aviso.configure(text=texto, fg=t.ERROR if self.error else t.MUTED)
        self.aviso.place(relx=0.5, rely=0.5, relwidth=0.8, anchor="center")  # con ancho: si no, queda en columna

    def _crear(self) -> None:
        import time

        self._inicio = time.perf_counter()
        self.error = ""
        self._mostrar_aviso("Cargando tu habitación en 3D…")
        resultado = ctypes.windll.ole32.CoInitializeEx(None, 2) & 0xFFFFFFFF
        if resultado == RPC_E_CHANGED_MODE:
            self.error = "La vista 3D no puede abrirse en este hilo de Jarvis (COM en modo multihilo)."
            self._mostrar_aviso(self.error)
            logging.warning("AURA 3D: %s", self.error)
            return
        try:
            import clr

            nucleo, cargador = carpeta_webview2()
            clr.AddReference(str(nucleo / "Microsoft.Web.WebView2.Core.dll"))
            from Microsoft.Web.WebView2.Core import CoreWebView2Environment

            configurar_cargador(CoreWebView2Environment, cargador)
            datos = Path(jarvis_core.APP_DIR) / "cache" / "webview2"
            datos.mkdir(parents=True, exist_ok=True)
            self._tareas["entorno"] = CoreWebView2Environment.CreateAsync(None, str(datos), None)
        except Exception as error:  # sin WebView2 Runtime, sin los DLL o sin pythonnet
            logging.debug("WebView2 no abrió.", exc_info=True)
            self._fallar(f"No pude abrir la vista 3D: {(str(error).splitlines() or ['sin detalle'])[0]}")
            return
        self.page.after(ESPERA_TAREA_MS, self._esperar_entorno)

    def _fallar(self, texto: str) -> None:
        self.error = texto
        self._tareas.clear()
        logging.warning("AURA 3D: %s", texto)
        self._mostrar_aviso(texto + " Las pestañas de arriba siguen andando.")

    def _esperar_entorno(self) -> None:
        tarea = self._tareas.get("entorno")
        if tarea is None:
            return
        if not tarea.IsCompleted:
            self.page.after(ESPERA_TAREA_MS, self._esperar_entorno)
            return
        del self._tareas["entorno"]
        if tarea.IsFaulted:
            self._fallar(f"WebView2 no arrancó ({tarea.Exception.InnerException.Message}).")
            return
        from System import IntPtr

        self._tareas["control"] = tarea.Result.CreateCoreWebView2ControllerAsync(IntPtr(self.marco.winfo_id()))
        self.page.after(ESPERA_TAREA_MS, self._esperar_control)

    def _esperar_control(self) -> None:
        tarea = self._tareas.get("control")
        if tarea is None:
            return
        if not tarea.IsCompleted:
            self.page.after(ESPERA_TAREA_MS, self._esperar_control)
            return
        del self._tareas["control"]
        if tarea.IsFaulted:
            self._fallar(f"WebView2 no arrancó ({tarea.Exception.InnerException.Message}).")
            return
        self.controlador = c = tarea.Result
        ajustes = c.CoreWebView2.Settings
        ajustes.AreDevToolsEnabled = False
        ajustes.AreDefaultContextMenusEnabled = False
        ajustes.IsZoomControlEnabled = False
        ajustes.IsStatusBarEnabled = False
        try:  # al cambiar de ambiente la página se vuelve a cargar: sin esto parpadeaba en blanco
            from System.Drawing import Color

            c.DefaultBackgroundColor = Color.FromArgb(255, 7, 17, 28)
        except Exception:
            logging.debug("WebView2 no aceptó el color de fondo.", exc_info=True)
        c.IsVisible = False  # hasta que la escena esté dibujada (si no, se ve un rectángulo vacío)
        c.CoreWebView2.Navigate(self.app._aura3d_servidor().url)
        self._ajustar()
        self._esperar_escena(0)

    def _esperar_escena(self, intentos: int) -> None:
        """Pregunta a la página si ya dibujó la habitación (sin que .NET llame a Python)."""
        import time

        if self.controlador is None:
            return
        if intentos * 0.15 > ESPERA_LISTA_S:
            self._fallar("La habitación 3D no terminó de cargar.")
            return
        tarea = self.controlador.CoreWebView2.ExecuteScriptAsync("window.aura && window.aura.lista ? 'si' : 'no'")

        def revisar() -> None:
            if not tarea.IsCompleted:
                self.page.after(ESPERA_TAREA_MS, revisar)
                return
            if tarea.IsFaulted or "si" not in (tarea.Result or ""):
                self.page.after(150, lambda: self._esperar_escena(intentos + 1))
                return
            self._lista = True
            self.aviso.place_forget()
            self.controlador.IsVisible = True
            self._ajustar()
            logging.info("AURA 3D: habitación dibujada en %.1f s.", time.perf_counter() - self._inicio)
            if self._visible:
                self._vigilar()
            self.app._habitacion_pintar_estado()

        self.page.after(ESPERA_TAREA_MS, revisar)

    def _ajustar(self) -> None:
        if self.controlador is None:
            return
        from System.Drawing import Rectangle

        self.controlador.Bounds = Rectangle(0, 0, max(1, self.marco.winfo_width()), max(1, self.marco.winfo_height()))

    # --- Estado ----------------------------------------------------------------------------------------
    def ejecutar(self, script: str, reintentos: int = 20) -> None:
        """Corre JavaScript en la página (sin respuesta: nada de .NET llama a Python). Si la escena todavía no
        cargó (responde «sin escena»), lo reintenta cada medio segundo."""
        if self.controlador is None:
            return
        tarea = self.controlador.CoreWebView2.ExecuteScriptAsync(script)

        def revisar() -> None:
            if not tarea.IsCompleted:
                self.page.after(ESPERA_TAREA_MS, revisar)
                return
            if (tarea.IsFaulted or "sin escena" in (tarea.Result or "")) and reintentos > 0:
                self.page.after(500, lambda: self.ejecutar(script, reintentos - 1))

        self.page.after(ESPERA_TAREA_MS, revisar)


def construir(app, page: tk.Frame) -> None:
    app._vista_habitacion = Habitacion3D(app, page)
