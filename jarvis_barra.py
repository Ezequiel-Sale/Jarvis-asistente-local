"""Campo para escribirle a Jarvis en la barra de tareas, junto a la bandeja, en todas las pantallas (2026-12-24).

Windows 11 no deja meter nada dentro de su barra: cada campo es una ventanita propia apoyada encima.

- **No es hija ni «propiedad» de la barra**: eso une las colas de entrada de los dos programas y un
  tirón de Jarvis trabaría la barra. Se la vuelve a levantar cuando la barra la tapa (``REVISAR_MS``).
- **Se ve solo donde se ve la barra**: se mira qué ventana hay justo al lado del campo. Con un juego o
  un video en pantalla completa, o la barra oculta, no es la barra, y el campo se esconde.
- **Se corre solo**: donde empieza la bandeja y dónde termina el último ícono se leen por
  accesibilidad en un hilo aparte (tarda ~50 ms por barra); la bandeja principal, además, en cada vuelta.
- **No depende de esa lectura** (2026-12-26: un arranque se quedó sin campo en todas las pantallas porque el hilo
  nunca entregó la primera): a los ``ESPERA_LECTURA`` s sale con las medidas de siempre, y un hilo trabado o
  muerto se reemplaza por otro y deja en el registro dónde estaba.
- **Se mira dónde quedó de verdad** (2026-12-28: al reiniciarse el Explorador, la ventana siguió en el lugar que
  tenía sin los íconos, encima del Wi-Fi y del micrófono, aunque ya se le había dicho que se corriera).
- Antes de mandar la orden, el teclado vuelve a la ventana de antes: «cerrá esta ventana» es la tuya.

Los widgets solo se tocan desde el hilo de Tk; el hilo lector nada más deja números en un diccionario.
"""

import ctypes
import logging
import os
import sys
import threading
import time
import tkinter as tk
import traceback
from ctypes import wintypes

import jarvis_theme
from jarvis_floating import fuente
from jarvis_ui_fantasma import Fantasma
from jarvis_widget_juegos import area_de_trabajo, dpi_en

REVISAR_MS = 50  # ¿la barra tapó el campo? (microsegundos)
ACOMODAR_CADA = 3  # vueltas: lugar, pantallas y pantalla completa
LEER_SEGUNDOS = 5.0
ESPERA_LECTURA = 3.0  # s sin medidas de una barra: el campo sale igual, con lugares por defecto
LECTOR_TRABADO = 20.0  # s sin terminar una vuelta (lo normal: 5); cada reemplazo espera el doble que el anterior
ANCHO, ANCHO_MINIMO, ALTO, MARGEN = 340, 150, 32, 8  # a 96 ppp; el alto es el del buscador de Windows
SIN_BANDEJA = 130  # lugar para el reloj mientras no se pudo leer dónde empieza
TEXTO = "Escribile a Jarvis…"
CLASES = ("Shell_TrayWnd", "Shell_SecondaryTrayWnd")
COLORES = {  # fondo, borde, texto, texto de ayuda (como el buscador de Windows, según su tema)
    False: ("#2d2d2d", "#454545", "#ffffff", "#b4b4b4"),
    True: ("#fbfbfb", "#d0d0d0", "#1a1a1a", "#606060"),
}


def lugar(rect, bandeja: int | None, iconos: int | None, dpi: int) -> tuple[int, int, int, int] | None:
    """(x, y, ancho, alto) del campo en esa barra, o None si no entra."""
    izq, arr, der, abj = rect
    e = dpi / 96
    if der - izq < abj - arr:  # barra vertical
        return None
    fin = (bandeja if bandeja is not None and izq < bandeja <= der else der - round(SIN_BANDEJA * e)) - round(MARGEN * e)
    inicio = (iconos if iconos is not None and izq <= iconos < der else izq) + round(MARGEN * e)
    ancho = min(round(ANCHO * e), fin - inicio)
    if ancho < round(ANCHO_MINIMO * e):
        return None
    alto = min(round(ALTO * e), abj - arr)
    return fin - ancho, arr + (abj - arr - alto) // 2, ancho, alto


class Windows:
    """Lo que se le pregunta a Windows (los tests ponen otro en su lugar)."""

    def __init__(self) -> None:
        u = self.u = ctypes.WinDLL("user32", use_last_error=True)
        u.FindWindowExW.restype = u.WindowFromPoint.restype = u.GetAncestor.restype = wintypes.HWND
        u.GetForegroundWindow.restype = wintypes.HWND
        u.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
        u.WindowFromPoint.argtypes = [wintypes.POINT]
        u.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        u.IsWindowVisible.argtypes = u.SetForegroundWindow.argtypes = u.IsWindow.argtypes = [wintypes.HWND]
        u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]
        u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        u.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]

    def _rect(self, hwnd) -> tuple[int, int, int, int] | None:
        r = wintypes.RECT()
        return (r.left, r.top, r.right, r.bottom) if self.u.GetWindowRect(hwnd, ctypes.byref(r)) else None

    def barras(self) -> dict[int, tuple[int, int, int, int]]:
        """{ventana: rectángulo} de la barra de cada pantalla."""
        encontradas = {}
        for clase in CLASES:
            hwnd = None
            while hwnd := self.u.FindWindowExW(None, hwnd, clase, None):
                if self.u.IsWindowVisible(hwnd) and (rect := self._rect(hwnd)):
                    encontradas[hwnd] = rect
        return encontradas

    def bandeja(self, hwnd: int) -> int | None:
        """Dónde empieza la bandeja (solo la barra principal la tiene como ventana)."""
        hija = self.u.FindWindowExW(hwnd, None, "TrayNotifyWnd", None)
        rect = self._rect(hija) if hija else None
        return rect[0] if rect and rect[2] > rect[0] else None

    def ventana_en(self, x: int, y: int) -> int | None:
        hwnd = self.u.WindowFromPoint(wintypes.POINT(x, y))
        return self.u.GetAncestor(hwnd, 2) if hwnd else None  # GA_ROOT

    def raiz(self, widget: tk.Misc) -> int:
        return self.u.GetAncestor(widget.winfo_id(), 2) or widget.winfo_id()

    def levantar(self, hwnd: int) -> None:
        # HWND_TOPMOST; sin mover, cambiar el tamaño ni activar, y sin esperar a nadie
        self.u.SetWindowPos(hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x4000)

    def donde_esta(self, hwnd: int) -> tuple[int, int, int, int] | None:
        """(x, y, ancho, alto) de la ventana de verdad, no lo último que se le pidió."""
        rect = self._rect(hwnd)
        return (rect[0], rect[1], rect[2] - rect[0], rect[3] - rect[1]) if rect else None

    def mover(self, hwnd: int, sitio: tuple[int, int, int, int]) -> None:
        self.u.SetWindowPos(hwnd, None, *sitio, 0x0004 | 0x0010)  # sin cambiar el orden ni activar

    def activa(self) -> int | None:
        return self.u.GetForegroundWindow()

    def activar(self, hwnd: int) -> None:
        if self.u.IsWindow(hwnd):
            self.u.SetForegroundWindow(hwnd)

    def raton(self) -> tuple[int, int]:
        p = wintypes.POINT()
        self.u.GetCursorPos(ctypes.byref(p))
        return p.x, p.y

    def preparar(self, hwnd: int) -> None:
        """Fuera de Alt+Tab, sin activarse al aparecer y con las esquinas redondeadas de Windows 11."""
        self.u.SetWindowLongW(hwnd, -20, self.u.GetWindowLongW(hwnd, -20) | 0x08000000 | 0x00000080)
        self._dwm(hwnd, 33, 2)

    def borde(self, hwnd: int, color: str) -> None:
        r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
        self._dwm(hwnd, 34, r | g << 8 | b << 16)

    @staticmethod
    def _dwm(hwnd: int, atributo: int, valor: int) -> None:
        try:
            dato = wintypes.DWORD(valor)
            ctypes.WinDLL("dwmapi").DwmSetWindowAttribute(wintypes.HWND(hwnd), atributo, ctypes.byref(dato), 4)
        except (AttributeError, OSError):
            pass

    def tema_claro(self) -> bool:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as clave:
                return bool(winreg.QueryValueEx(clave, "SystemUsesLightTheme")[0])
        except OSError:
            return False

    def leer_barra(self, hwnd: int) -> tuple[int | None, int | None]:
        """(donde empieza la bandeja, donde termina el último ícono) por accesibilidad. Lento: en un hilo."""
        import uiautomation as auto

        bandeja, iconos = [], []

        def recorrer(control, nivel: int) -> None:
            for hijo in control.GetChildren():
                clase = hijo.ClassName or ""
                r = hijo.BoundingRectangle
                if clase.startswith("SystemTray"):
                    if r.right > r.left:
                        bandeja.append(r.left)
                elif clase.startswith("Taskbar.TaskList"):
                    iconos.append(r.right)
                elif nivel < 8:
                    recorrer(hijo, nivel + 1)

        recorrer(auto.ControlFromHandle(hwnd), 0)
        return min(bandeja, default=None), max(iconos, default=None)


class Lector(threading.Thread):
    """Deja en ``medidas`` {ventana de la barra: (bandeja, íconos)} y en ``claro`` el tema de Windows."""

    def __init__(self, windows) -> None:
        super().__init__(name="JarvisCampoBarra", daemon=True)
        self.windows = windows
        self.medidas: dict[int, tuple[int | None, int | None]] = {}
        self.claro = False
        self.ultima = time.monotonic()  # cuándo terminó la última vuelta
        self._fallan: set[int] = set()
        self._parar = threading.Event()

    def leer(self) -> None:
        self.claro = self.windows.tema_claro()
        nuevas = {}
        for hwnd in self.windows.barras():
            try:
                nuevas[hwnd] = self.windows.leer_barra(hwnd)
                self._fallan.discard(hwnd)
            except Exception as error:  # el Explorador se está reiniciando o esa pantalla se apagó
                if hwnd not in self._fallan:  # una vez por racha
                    self._fallan.add(hwnd)
                    logging.warning("No se pudo leer una barra de tareas (%s: %s).", type(error).__name__, error)
                if hwnd in self.medidas:
                    nuevas[hwnd] = self.medidas[hwnd]
        self.medidas = nuevas

    def run(self) -> None:
        import uiautomation as auto

        with auto.UIAutomationInitializerInThread():
            while not self._parar.is_set():
                try:
                    self.leer()
                except Exception:
                    logging.exception("No se pudieron leer las barras de tareas.")
                self.ultima = time.monotonic()
                self._parar.wait(LEER_SEGUNDOS)

    def detener(self) -> None:
        self._parar.set()

    def donde(self) -> str:
        """En qué línea está el hilo (para el registro)."""
        cuadro = sys._current_frames().get(self.ident or 0)
        return "".join(traceback.format_stack(cuadro)[-6:]) if cuadro is not None else "el hilo terminó"


class _Campo:
    """El campo de una barra."""

    def __init__(self, dueno: "CamposBarra") -> None:
        self.dueno = dueno
        self.sitio: tuple | None = None  # (x, y, ancho, alto, dpi) con el que se dibujó
        self.visible = False
        self.sin_barra = 0  # vueltas seguidas sin ver la barra al lado
        self.corrido = 0  # vueltas seguidas en que la ventana no estaba donde se la puso
        self.con_ayuda = False
        self.claro: bool | None = None
        v = self.ventana = tk.Toplevel(dueno.root)
        v.withdraw()
        v.overrideredirect(True)
        v.attributes("-topmost", True)
        self.marco = tk.Frame(v, highlightthickness=1)
        self.marco.pack(fill="both", expand=True)
        self.icono = tk.Label(self.marco, bd=0, cursor="xterm")
        self.entrada = tk.Entry(self.marco, relief="flat", bd=0, highlightthickness=0)
        self.icono.pack(side="left")
        self.entrada.pack(side="left", fill="both", expand=True)
        for w in (self.marco, self.icono, self.entrada):
            w.bind("<Button-1>", lambda _e: self.enfocar(), add="+")
        self.entrada.bind("<FocusIn>", lambda _e: self._foco(True))
        self.entrada.bind("<FocusOut>", lambda _e: self._foco(False))
        self.entrada.bind("<Return>", self._enviar)
        self.entrada.bind("<KP_Enter>", self._enviar)
        self.entrada.bind("<Escape>", self._cancelar)
        self.fantasma = Fantasma(self.entrada, dueno.adivinar, lambda: COLORES[dueno.lector.claro][3],
                                 activo=lambda: not self.con_ayuda, al_entrar=dueno.al_entrar)  # Tab completa
        v.update_idletasks()
        self.hwnd = dueno.windows.raiz(v)
        dueno.windows.preparar(self.hwnd)
        self._poner_ayuda()

    # --- Lo escrito --------------------------------------------------------------

    def texto(self) -> str:
        return "" if self.con_ayuda else self.entrada.get().strip()

    def _poner_ayuda(self) -> None:
        self.entrada.delete(0, "end")
        self.entrada.insert(0, self.dueno.ayuda)
        self.con_ayuda = True
        self._pintar()

    def refrescar_ayuda(self) -> None:
        if self.con_ayuda:
            self._poner_ayuda()

    def escribir(self, texto: str) -> None:
        self.con_ayuda = False
        self.entrada.delete(0, "end")
        self.entrada.insert(0, texto)
        self._pintar()

    def enfocar(self) -> None:
        self.dueno.recordar_ventana()
        self.ventana.focus_force()
        self.entrada.focus_force()

    def _foco(self, tiene: bool) -> None:
        if tiene and self.con_ayuda:
            self.escribir("")
        elif not tiene and not self.entrada.get().strip():
            self._poner_ayuda()
        self._pintar(tiene)

    def _soltar(self) -> None:
        self.dueno.root.focus_set()  # la próxima vez que Jarvis se active, el teclado no queda acá
        self.dueno.volver()
        self._foco(False)

    def _enviar(self, _evento=None) -> str:
        texto = self.texto()
        if texto:
            self.entrada.delete(0, "end")
            self._soltar()
            x, y, ancho, _alto, _dpi = self.sitio or (0, 0, 0, 0, 96)
            # Un momento después, con la ventana de antes ya activa.
            self.ventana.after(80, lambda: self._entregar(texto, (x + ancho // 2, y)))
        return "break"

    def _entregar(self, texto: str, punto: tuple[int, int]) -> None:
        if self.dueno.al_enviar(texto, punto) is False and not self.texto():
            self.escribir(texto)  # no se pudo ahora: lo escrito no se pierde

    def _cancelar(self, _evento=None) -> str:
        self.entrada.delete(0, "end")
        self._soltar()
        return "break"

    # --- Aspecto y lugar -----------------------------------------------------------

    def _pintar(self, activo: bool | None = None) -> None:
        if activo is None:
            activo = self.ventana.focus_get() is self.entrada
        claro = self.dueno.lector.claro
        fondo, borde, letra, ayuda = COLORES[claro]
        borde = jarvis_theme.CYAN if activo else borde
        self.claro = claro
        self.marco.configure(bg=fondo, highlightbackground=borde, highlightcolor=borde)
        self.icono.configure(bg=fondo)
        self.entrada.configure(bg=fondo, fg=ayuda if self.con_ayuda else letra, insertbackground=letra)
        self.dueno.windows.borde(self.hwnd, borde)

    def colocar(self, sitio: tuple[int, int, int, int], dpi: int) -> None:
        if (*sitio, dpi) == self.sitio:
            self._comprobar(sitio)
            return
        self.corrido = 0
        self.sitio = (*sitio, dpi)
        x, y, ancho, alto = sitio
        margen = round(10 * dpi / 96)
        self.entrada.configure(font=fuente(dpi, "Segoe UI", 9))
        imagen = self.dueno.imagen(round(16 * dpi / 96))
        self.icono.configure(image=imagen or "")
        self.icono.pack_configure(padx=(margen, 0))
        self.entrada.pack_configure(padx=(round(8 * dpi / 96), margen))
        self.ventana.geometry(f"{ancho}x{alto}+{x}+{y}")

    def _comprobar(self, sitio: tuple[int, int, int, int]) -> None:
        """Windows puede haberla dejado, o puesto, en otro lado: se la devuelve al suyo."""
        real = self.dueno.windows.donde_esta(self.hwnd) if self.visible else sitio
        if real is None or real == sitio:
            self.corrido = 0
            return
        self.corrido += 1
        if self.corrido == 2:  # la primera puede ser el cambio de recién, todavía sin aplicar
            logging.warning("El campo de la barra estaba en %s y va en %s: lo acomodo.", real, sitio)
        if self.corrido >= 2:
            x, y, ancho, alto = sitio
            self.ventana.geometry(f"{ancho}x{alto}+{x}+{y}")  # Tk también tiene que saberlo
            self.dueno.windows.mover(self.hwnd, sitio)

    def mostrar(self) -> None:
        if not self.visible:
            self.visible = True
            self.ventana.deiconify()
            self.dueno.windows.preparar(self.hwnd)
            self._pintar()
            self.dueno.windows.levantar(self.hwnd)

    def esconder(self) -> None:
        if self.visible:
            self.visible = False
            self.ventana.withdraw()


class CamposBarra:
    """Un campo por barra de tareas. ``al_enviar(texto, punto)`` devuelve False si no pudo recibirlo."""

    def __init__(self, root: tk.Tk, al_enviar, icono=None, windows=None, lector=None, adivinar=None, al_entrar=None) -> None:
        self.root, self.al_enviar = root, al_enviar
        self.adivinar, self.al_entrar = adivinar or (lambda _texto: ""), al_entrar  # lo que falta de lo escrito (jarvis_adivinar)
        self.windows = windows or Windows()
        self.lector = lector or Lector(self.windows)
        self.campos: dict[int, _Campo] = {}
        self.ayuda = TEXTO
        self._icono = icono
        self._imagenes: dict[int, object] = {}
        self._anterior: int | None = None  # la ventana que se usaba antes de escribir
        self._id: str | None = None
        self._avisado = False
        self._vueltas = 0
        self._sin_medir: dict[int, float] = {}  # barra → desde cuándo no hay medidas
        self._paciencia = LECTOR_TRABADO

    def iniciar(self) -> None:
        self.lector.start()
        self._vuelta()

    def cerrar(self) -> None:
        self.lector.detener()
        if self._id is not None:
            try:
                self.root.after_cancel(self._id)
            except tk.TclError:
                pass
            self._id = None
        for campo in self.campos.values():
            campo.ventana.destroy()
        self.campos = {}

    def estado(self, texto: str) -> None:
        """«Procesando…» en lugar de la ayuda; vacío para volver a ella."""
        self.ayuda = texto or TEXTO
        for campo in self.campos.values():
            campo.refrescar_ayuda()

    def imagen(self, lado: int):
        if self._icono is None:
            return None
        if lado not in self._imagenes:
            try:
                from PIL import Image, ImageTk

                with Image.open(self._icono) as original:
                    self._imagenes[lado] = ImageTk.PhotoImage(
                        original.convert("RGBA").resize((lado, lado), Image.LANCZOS), master=self.root)
            except Exception:
                logging.exception("No se pudo cargar el ícono del campo de la barra.")
                self._imagenes[lado] = None
        return self._imagenes[lado]

    # --- Teclado ---------------------------------------------------------------------

    def recordar_ventana(self) -> None:
        activa = self.windows.activa()
        if activa and activa not in self.campos and activa not in {c.hwnd for c in self.campos.values()}:
            self._anterior = activa

    def volver(self) -> None:
        if self._anterior:
            self.windows.activar(self._anterior)

    def enfocar(self) -> bool:
        """Con el atajo: el campo de la pantalla donde está el mouse (o el primero a la vista)."""
        visibles = [c for c in self.campos.values() if c.visible]
        if not visibles:
            return False
        area = area_de_trabajo(*self.windows.raton())
        elegido = next((c for c in visibles if area and area[0] <= c.sitio[0] < area[2]
                        and area[1] <= c.sitio[1] <= area[3] + 2 * c.sitio[3]), visibles[0])
        elegido.enfocar()
        return True

    # --- Cada vuelta -------------------------------------------------------------------

    def _vuelta(self) -> None:
        self._id = None
        try:
            if self._vueltas % ACOMODAR_CADA == 0:
                self.cuidar_lector()
                self.acomodar()
                self._avisado = False
            else:
                self.destapar()
        except Exception:
            if not self._avisado:  # una vez por falla, no seis por segundo
                self._avisado = True
                logging.exception("No se pudo acomodar el campo de la barra de tareas.")
        self._vueltas += 1
        self._id = self.root.after(REVISAR_MS, self._vuelta)

    def cuidar_lector(self) -> None:
        """El hilo que mide las barras se trabó o se murió: otro en su lugar, con lo último que se sabía."""
        viejo = self.lector
        quieto = time.monotonic() - viejo.ultima
        if quieto < self._paciencia:
            return
        self._paciencia *= 2
        logging.warning("La lectura de las barras de tareas lleva %.0f s sin responder; empiezo otra. Estaba en:\n%s",
                        quieto, viejo.donde())
        viejo.detener()
        self.lector = Lector(self.windows)
        self.lector.medidas, self.lector.claro = dict(viejo.medidas), viejo.claro
        self.lector.start()

    def _medidas(self, hwnd: int) -> tuple[int | None, int | None] | None:
        """(bandeja, íconos); None mientras vale la pena esperar la primera lectura."""
        medidas = self.lector.medidas.get(hwnd)
        if medidas is not None:
            self._sin_medir.pop(hwnd, None)
            return medidas
        desde = self._sin_medir.setdefault(hwnd, time.monotonic())
        return (None, None) if time.monotonic() - desde >= ESPERA_LECTURA else None

    def destapar(self) -> None:
        """Al tocar la barra, Windows la pone encima del campo: se lo vuelve a levantar."""
        for hwnd, campo in self.campos.items():
            if campo.visible:
                x, y, ancho, alto, _dpi = campo.sitio
                if self.windows.ventana_en(x + ancho // 2, y + alto // 2) == hwnd:
                    self.windows.levantar(campo.hwnd)

    def acomodar(self) -> None:
        self.recordar_ventana()
        barras = self.windows.barras()
        for hwnd in [h for h in self.campos if h not in barras]:  # se apagó esa pantalla
            self.campos.pop(hwnd).ventana.destroy()
        for hwnd, rect in barras.items():
            medidas = self._medidas(hwnd)
            if medidas is None:  # todavía no se sabe qué lugar hay
                continue
            bandeja, iconos = medidas
            ahora = self.windows.bandeja(hwnd)
            dpi = dpi_en((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2)
            sitio = lugar(rect, bandeja if ahora is None else ahora, iconos, dpi)
            campo = self.campos.get(hwnd)
            if campo is None:
                if sitio is None:
                    continue
                campo = self.campos[hwnd] = _Campo(self)
                logging.info("Campo de la barra de tareas creado (%s).",
                             "con sus medidas" if hwnd in self.lector.medidas else "sin poder medir la barra")
            if sitio is None:
                campo.esconder()
                continue
            x, y, ancho, alto = sitio
            if self.windows.ventana_en(x - round(4 * dpi / 96), y + alto // 2) != hwnd:
                campo.sin_barra += 1
                if campo.sin_barra >= 2:  # un globo de ayuda que pasa por encima no cuenta
                    campo.esconder()
                continue
            campo.sin_barra = 0
            campo.colocar(sitio, dpi)
            campo.mostrar()
            if campo.claro != self.lector.claro:
                campo._pintar()
        self.destapar()


def disponible() -> bool:
    return os.name == "nt"
