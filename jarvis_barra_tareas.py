"""Barra de tareas mal dibujada: cómo se reconoce y quién la arregla sola.

Windows 11 a veces deja la barra de un monitor con escala alta (la tele, al 300 %) con la ventana en su sitio
(144 px) pero con el contenido dibujado a otra escala (48 px) y levantado. 2026-12-20: quedó así más de media
hora porque Jarvis solo arreglaba un monitor que *aparecía* mientras estaba abierto, y la posición de la ventana
daba «bien». Ahora se compara la ventana con lo que hay dibujado adentro (``TaskbarFrame``, por accesibilidad),
así que no importa cuándo ni por qué se rompió: se ve, se arregla y se comprueba que quedó bien.
"""

import ctypes
import logging
import threading
import time
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import dataclass

import jarvis_displays

Rect = tuple[int, int, int, int]

TOLERANCIA = 4  # px: redondeos entre la ventana y su contenido
ALTO_BARRA = 48  # px a escala 100 %
CLASES_BARRA = ("Shell_TrayWnd", "Shell_SecondaryTrayWnd")
CLASES_ESCRITORIO = frozenset({"Progman", "WorkerW", *CLASES_BARRA})
ESCALA_ALTA = 200  # %: a un monitor así (la tele) se le cuida también la escala, no solo la barra
SIN_SESION, JUEGO_EXCLUSIVO, PRESENTACION = 1, 3, 4  # SHQueryUserNotificationState


@dataclass(frozen=True)
class Barra:
    rect: Rect
    contenido: Rect | None = None  # lo dibujado (TaskbarFrame); None si no se pudo leer
    lista: Rect | None = None  # la lista de botones de siempre (Win32): respaldo si no hay accesibilidad


@dataclass(frozen=True)
class MonitorBarra:
    numero: int
    rect: Rect
    escala: int | None = None  # %
    recomendada: int | None = None  # % que recomienda Windows para ese monitor


@dataclass(frozen=True)
class Problema:
    numero: int | None  # None: la barra no está en ningún monitor
    motivo: str


# --- Reconocer -------------------------------------------------------------------------------------------

def _monitor_de(rect: Rect, monitores: list[MonitorBarra]) -> MonitorBarra | None:
    cx, cy = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
    for monitor in monitores:
        l, t, r, b = monitor.rect
        if l <= cx < r and t <= cy < b:
            return monitor
    return None


def problema_de(barra: Barra, monitores: list[MonitorBarra], alto_normal: float = ALTO_BARRA) -> Problema | None:
    """Qué tiene de malo una barra, o None si está bien (o no hay con qué saberlo)."""
    monitor = _monitor_de(barra.rect, monitores)
    numero = monitor.numero if monitor else None
    if not jarvis_displays.barra_bien_ubicada(barra.rect, [m.rect for m in monitores]):
        return Problema(numero, "está fuera de su sitio")
    alto = barra.rect[3] - barra.rect[1]
    if monitor is not None and monitor.escala:
        esperado = alto_normal * monitor.escala / 100
        if not 0.7 <= alto / esperado <= 1.4:
            return Problema(numero, f"mide {alto} px y al {monitor.escala} % tendría que medir {esperado:.0f}")
    if barra.contenido is not None:
        if max(abs(a - b) for a, b in zip(barra.contenido, barra.rect)) > TOLERANCIA:
            dentro = barra.contenido[3] - barra.contenido[1]
            return Problema(numero, f"su contenido mide {dentro} px en una barra de {alto} px")
        return None
    if barra.lista is not None:
        l, t, r, b = barra.lista
        if t < barra.rect[1] - TOLERANCIA or b > barra.rect[3] + TOLERANCIA:
            return Problema(numero, "sus botones quedaron fuera de la barra")
    return None


def diagnosticar(barras: list[Barra], monitores: list[MonitorBarra]) -> list[Problema]:
    """Los problemas de todas las barras. Si todas miden distinto de lo normal en la misma proporción (barra
    chica elegida por el usuario), esa es la medida normal."""
    altos = []
    for barra in barras:
        monitor = _monitor_de(barra.rect, monitores)
        if monitor is not None and monitor.escala:
            altos.append((barra.rect[3] - barra.rect[1]) * 100 / monitor.escala)
    normal = float(ALTO_BARRA)
    if len(altos) > 1 and max(altos) <= 1.1 * min(altos) and min(altos) > 0:
        normal = sum(altos) / len(altos)
    return [p for barra in barras if (p := problema_de(barra, monitores, normal)) is not None]


def fuera_de_escala(monitor: MonitorBarra) -> Problema | None:
    """2026-11-24: al prenderse, Windows dejó la tele al 175 % en vez de 300 %."""
    if not monitor.escala or not monitor.recomendada or monitor.recomendada < ESCALA_ALTA \
            or monitor.escala == monitor.recomendada:
        return None
    return Problema(monitor.numero, f"quedó al {monitor.escala} % y lo recomendado es {monitor.recomendada} %")


def a_ciegas(barras: list[Barra]) -> bool:
    """No se pudo ver el contenido de ninguna barra (Windows cambió por dentro o la accesibilidad no anda)."""
    return bool(barras) and all(b.contenido is None and b.lista is None for b in barras)


# --- Leer Windows ------------------------------------------------------------------------------------------

def _user32():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.FindWindowExW.restype = wintypes.HWND
    user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    return user32


ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def _rect(user32, hwnd) -> Rect | None:
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return rect.left, rect.top, rect.right, rect.bottom


def _clase(user32, hwnd) -> str:
    texto = ctypes.create_unicode_buffer(128)
    user32.GetClassNameW(hwnd, texto, 128)
    return texto.value


def _lista_de_botones(user32, hwnd) -> Rect | None:
    encontrados: list[Rect] = []

    def mirar(hijo, _dato):
        if _clase(user32, hijo) == "MSTaskListWClass" and (rect := _rect(user32, hijo)) is not None:
            encontrados.append(rect)
            return False
        return True

    funcion = ENUM(mirar)
    user32.EnumChildWindows(wintypes.HWND(hwnd), funcion, 0)
    if not encontrados or encontrados[0][3] - encontrados[0][1] <= 0:
        return None
    return encontrados[0]


def _contenidos(ventanas: list[int]) -> dict[int, Rect]:
    """El rectángulo de ``TaskbarFrame`` de cada barra, por accesibilidad. {} si no se puede."""
    import uiautomation as auto

    resultado: dict[int, Rect] = {}
    with auto.UIAutomationInitializerInThread():
        cliente = auto.uiautomation._AutomationClient.instance().IUIAutomation
        condicion = cliente.CreatePropertyCondition(30011, "TaskbarFrame")  # UIA_AutomationIdPropertyId
        for hwnd in ventanas:
            try:
                marco = cliente.ElementFromHandle(hwnd).FindFirst(4, condicion)  # TreeScope_Descendants
                if marco:
                    r = marco.CurrentBoundingRectangle
                    if r.right > r.left and r.bottom > r.top:
                        resultado[hwnd] = (r.left, r.top, r.right, r.bottom)
            except Exception:
                logging.debug("No se pudo leer el contenido de una barra de tareas.", exc_info=True)
    return resultado


def leer_barras() -> list[Barra]:
    user32 = _user32()
    anterior = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    try:
        ventanas: dict[int, tuple[Rect, Rect | None]] = {}
        for clase in CLASES_BARRA:
            hwnd = None
            while hwnd := user32.FindWindowExW(None, hwnd, clase, None):
                if user32.IsWindowVisible(hwnd) and (rect := _rect(user32, hwnd)) is not None:
                    ventanas[hwnd] = (rect, _lista_de_botones(user32, hwnd))
        try:
            contenidos = _contenidos(list(ventanas)) if ventanas else {}
        except Exception:
            logging.debug("La accesibilidad de la barra de tareas no respondió.", exc_info=True)
            contenidos = {}
        return [Barra(rect, contenidos.get(hwnd), lista) for hwnd, (rect, lista) in ventanas.items()]
    finally:
        if anterior:
            user32.SetThreadDpiAwarenessContext(anterior)


def leer_monitores() -> list[MonitorBarra]:
    """Los monitores activos con su número fijo y la escala que Windows dice que tienen."""
    import jarvis_vision

    escalas: dict[int, tuple[int, int]] = {}
    try:
        for pantalla in jarvis_displays.listar_pantallas()[0]:
            if pantalla.activa and pantalla.gdi is not None:
                escala = jarvis_displays.leer_escala(pantalla)
                escalas[jarvis_vision.numero_fijo(pantalla.gdi)] = (escala.actual, escala.recomendada)
    except Exception:
        logging.debug("No se pudo leer la escala de los monitores.", exc_info=True)
    return [MonitorBarra(m.numero, (m.x, m.y, m.x + m.ancho, m.y + m.alto), *escalas.get(m.numero, (None, None)))
            for m in jarvis_vision.listar_monitores()]


def firma_pantallas() -> tuple:
    """Lo que cambia cuando se toca algo de los monitores (cuántos, dónde y a qué escala). Muy barato."""
    user32 = _user32()
    shcore = ctypes.WinDLL("shcore")
    anterior = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    vistos: list[tuple] = []

    def mirar(hmonitor, _hdc, rect, _dato):
        x, y = wintypes.UINT(), wintypes.UINT()
        shcore.GetDpiForMonitor(wintypes.HMONITOR(hmonitor), 0, ctypes.byref(x), ctypes.byref(y))
        r = rect.contents
        vistos.append((r.left, r.top, r.right, r.bottom, x.value))
        return True

    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                               wintypes.LPARAM)
    funcion = proto(mirar)
    try:
        user32.EnumDisplayMonitors(None, None, funcion, 0)
        barra = user32.FindWindowExW(None, None, "Shell_TrayWnd", None)  # otra: se reinició el Explorador
    finally:
        if anterior:
            user32.SetThreadDpiAwarenessContext(anterior)
    return tuple(sorted(vistos)), barra


def monitor_tapado(rect: Rect) -> bool:
    """Hay algo a pantalla completa en ese monitor (un juego, un video): la barra no se ve y cambiarle la
    escala molestaría. Se mira de arriba hacia abajo: si la barra está por encima, no está tapado."""
    user32 = _user32()
    anterior = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    dwmapi = ctypes.WinDLL("dwmapi")
    tapado = False

    def mirar(hwnd, _dato):
        nonlocal tapado
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        r = _rect(user32, hwnd)
        if r is None:
            return True
        clase = _clase(user32, hwnd)
        if clase in CLASES_BARRA:
            cx, cy = (r[0] + r[2]) // 2, (r[1] + r[3]) // 2
            return not (rect[0] <= cx < rect[2] and rect[1] <= cy < rect[3])  # la de este monitor: se termina
        if clase in CLASES_ESCRITORIO or not (r[0] <= rect[0] and r[1] <= rect[1] and r[2] >= rect[2]
                                              and r[3] >= rect[3]):
            return True
        estilo = user32.GetWindowLongW(hwnd, -20)
        if estilo & (0x20 | 0x80 | 0x08000000):  # transparente al clic, de herramienta o sin foco: un adorno
            return True
        oculta = wintypes.DWORD()
        dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(oculta), 4)  # DWMWA_CLOAKED
        if oculta.value:
            return True
        tapado = True
        return False

    funcion = ENUM(mirar)
    try:
        user32.EnumWindows(funcion, 0)
    finally:
        if anterior:
            user32.SetThreadDpiAwarenessContext(anterior)
    return tapado


def sesion_ocupada() -> bool:
    """Sesión bloqueada, juego en pantalla completa exclusiva o modo presentación. El valor 2 («algo a pantalla
    completa») no sirve: en esta PC está siempre puesto."""
    estado = ctypes.c_int()
    if ctypes.WinDLL("shell32").SHQueryUserNotificationState(ctypes.byref(estado)) != 0:
        return False
    return estado.value in (SIN_SESION, JUEGO_EXCLUSIVO, PRESENTACION)


@dataclass(frozen=True)
class Revision:
    problemas: list[Problema]
    ciegas: bool
    monitores: list[MonitorBarra]


def revisar() -> Revision:
    if jarvis_displays.barra_autoocultable():  # su posición fuera de la pantalla es normal
        return Revision([], False, [])
    monitores, barras = leer_monitores(), leer_barras()
    return Revision(diagnosticar(barras, monitores), a_ciegas(barras), monitores)


def barra_sana(numero: int | None) -> bool | None:
    """True: la barra de ese monitor está bien. False: sigue mal. None: no hay forma de verlo."""
    revision = revisar()
    if revision.ciegas:
        return None
    return not any(numero is None or p.numero in (numero, None) for p in revision.problemas)


def monitores_con_problemas() -> list[int]:
    return sorted({p.numero for p in revisar().problemas if p.numero is not None})


# --- Arreglar sola -------------------------------------------------------------------------------------------

class VigilanteBarras:
    """Hilo que mira las barras cada ``intervalo`` s (y enseguida si cambió algo de los monitores).

    - Una barra mal en dos miradas seguidas se arregla con ``arreglar(numero)``, que devuelve si quedó bien.
      No importa si se rompió antes de abrir Jarvis, al despertar la PC o al reiniciarse el Explorador.
    - Si no se puede ahora (``puede()``: un cambio de monitores esperando confirmación; un juego o un video a
      pantalla completa ahí; la sesión bloqueada), se deja para la próxima mirada: nunca se descarta.
    - Si el arreglo no alcanza, se reintenta cada vez más espaciado (``PAUSAS``). Cuando se acaban, se avisa una
      vez (``rendirse``) y se espera a que cambie algo, para no hacer parpadear la pantalla para siempre.
    - La escala de la tele se revisa cuando aparece (y al abrir Jarvis) hasta verla en la recomendada; si después
      la cambia el usuario, se respeta.
    - Si no se puede ver el contenido de las barras, un monitor recién aparecido se reajusta por las dudas.
    """

    PAUSAS = (0.0, 20.0, 60.0, 300.0, 900.0)
    ASENTAR = 3.0  # s que Windows tarda en acomodar todo tras un cambio

    def __init__(self, arreglar: Callable[[int | None, str], bool], activo: Callable[[], bool], *,
                 puede: Callable[[], bool] = lambda: True,
                 rendirse: Callable[[int | None, str], None] | None = None,
                 intervalo: float = 10.0, paso: float = 2.0,
                 revisar: Callable[[], Revision] = revisar,
                 firma: Callable[[], tuple] = firma_pantallas,
                 tapado: Callable[[Rect], bool] = monitor_tapado,
                 ocupada: Callable[[], bool] = sesion_ocupada,
                 reloj: Callable[[], float] = time.monotonic) -> None:
        self._arreglar, self._activo, self._puede, self._rendirse = arreglar, activo, puede, rendirse
        self._intervalo, self._paso = intervalo, paso
        self._revisar, self._firma, self._tapado, self._ocupada, self._reloj = revisar, firma, tapado, ocupada, reloj
        self._parar, self._despertar = threading.Event(), threading.Event()
        self._sospechas: set[int | None] = set()
        self._intentos: dict[int | None, tuple[int, float]] = {}  # número → (cuántos, cuándo fue el último)
        self._rendidos: set[int | None] = set()
        self._aplazados: set[int | None] = set()
        self._conocidos: set[int] | None = None
        self._escala_vista: set[int] = set()  # monitores que ya se vieron en su escala recomendada
        self._ultima_firma: tuple | None = None
        self._hilo = threading.Thread(target=self._bucle, name="JarvisBarrasTareas", daemon=True)

    def start(self) -> None:
        self._hilo.start()

    def stop(self) -> None:
        self._parar.set()
        self._despertar.set()

    def despertar(self) -> None:
        """Revisar enseguida (tras un cambio de monitores)."""
        self._despertar.set()

    def _olvidar(self) -> None:
        self._sospechas.clear()
        self._intentos.clear()
        self._rendidos.clear()

    def _aplazar(self, numero: int | None, porque: str) -> None:
        if numero not in self._aplazados:
            self._aplazados.add(numero)
            logging.info("Barra de tareas mal en el monitor %s, pero %s: la arreglo apenas se pueda.", numero, porque)

    def cambio_algo(self) -> bool:
        """Cambió la cantidad, el lugar o la escala de los monitores (o se reinició el Explorador)."""
        try:
            firma = self._firma()
        except Exception:
            logging.debug("No se pudo leer la firma de los monitores.", exc_info=True)
            return False
        anterior, self._ultima_firma = self._ultima_firma, firma
        return anterior is not None and firma != anterior

    def revisar_una_vez(self) -> bool:
        """Una mirada. Devuelve True si hay algo a confirmar enseguida (mal por primera vez)."""
        if not self._activo():
            self._olvidar()
            self._conocidos = None
            self._escala_vista.clear()
            return False
        try:
            revision = self._revisar()
        except Exception:
            logging.debug("No se pudieron revisar las barras de tareas.", exc_info=True)
            return False
        numeros = {m.numero for m in revision.monitores}
        nuevos = numeros - self._conocidos if self._conocidos is not None else set()
        if numeros:
            self._conocidos = numeros
        self._escala_vista &= numeros
        self._escala_vista |= {m.numero for m in revision.monitores if m.escala and m.escala == m.recomendada}
        problemas = {m.numero: p for m in revision.monitores
                     if m.numero not in self._escala_vista and (p := fuera_de_escala(m)) is not None}
        problemas.update({p.numero: p for p in revision.problemas})
        for numero in set(self._intentos) - set(problemas):
            del self._intentos[numero]  # quedó bien: la próxima vez empieza de cero
        self._rendidos &= set(problemas)
        self._aplazados &= set(problemas)
        if revision.ciegas and nuevos:
            numero = max(nuevos)
            logging.info("Se encendió el monitor %s y no puedo ver su barra: lo reajusto por las dudas.", numero)
            self._arreglar(numero, "recién encendido")
            return False
        confirmados = [p for n, p in problemas.items() if n in self._sospechas]
        pendientes = set(problemas) - self._sospechas
        self._sospechas = set(problemas)
        for problema in confirmados:
            self._intentar(problema, revision.monitores)
        return bool(pendientes)

    def _intentar(self, problema: Problema, monitores: list[MonitorBarra]) -> None:
        numero = problema.numero
        if numero in self._rendidos:
            return
        cuantos, ultimo = self._intentos.get(numero, (0, -float("inf")))
        if cuantos >= len(self.PAUSAS):
            self._rendidos.add(numero)
            logging.warning("La barra del monitor %s sigue mal tras %d intentos (%s): espero a que cambie algo.",
                            numero, cuantos, problema.motivo)
            if self._rendirse is not None:
                self._rendirse(numero, problema.motivo)
            return
        if self._reloj() - ultimo < self.PAUSAS[cuantos]:
            return
        if not self._puede():
            return self._aplazar(numero, "hay otro cambio de monitores en curso")
        if self._ocupada():
            return self._aplazar(numero, "hay un juego a pantalla completa o la sesión está bloqueada")
        rect = next((m.rect for m in monitores if m.numero == numero), None)
        if rect is not None and self._tapado(rect):
            return self._aplazar(numero, "hay algo a pantalla completa")
        self._aplazados.discard(numero)
        logging.info("Barra de tareas mal en el monitor %s (%s): la arreglo.", numero, problema.motivo)
        try:
            bien = self._arreglar(numero, problema.motivo)
        except Exception:
            logging.exception("Falló el arreglo automático de la barra de tareas.")
            bien = False
        if bien:
            self._intentos.pop(numero, None)
            self._sospechas.discard(numero)
        else:
            self._intentos[numero] = (cuantos + 1, self._reloj())

    def _bucle(self) -> None:
        proxima = self._reloj()  # al arrancar también se mira: pudo quedar mal antes de abrir Jarvis
        self.cambio_algo()
        while not self._parar.is_set():
            despertado = self._despertar.wait(self._paso)
            if self._parar.is_set():
                return
            try:
                self._despertar.clear()
                if self.cambio_algo() or despertado:
                    self._olvidar()
                    self._parar.wait(self.ASENTAR)
                    proxima = self._reloj()
                if self._reloj() < proxima:
                    continue
                confirmar = self.revisar_una_vez()
                self._ultima_firma = self._firma()  # el propio arreglo cambia la escala: no es una novedad
                proxima = self._reloj() + (self._paso if confirmar else self._intervalo)
            except Exception:
                logging.exception("Falló la revisión de las barras de tareas; sigo.")
                proxima = self._reloj() + self._intervalo
