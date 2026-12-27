"""Mover ventanas de un monitor a otro («manda Brave a la TV», «trae todo al monitor 1»).

- Las ventanas se buscan por programa (nombre del ejecutable o alias) o por título.
- «todo» mueve todas las ventanas visibles salvo las de Jarvis.
- «esta ventana» es la ventana activa (si es Jarvis, la siguiente en primer plano).
- Una ventana maximizada se restaura, se mueve y se vuelve a maximizar; una
  normal conserva su posición relativa y su tamaño (ajustado si no cabe).
- Los números de monitor son los fijos (``jarvis_vision.listar_monitores``).
- Coordenadas físicas: el hilo usa reconocimiento de DPI por monitor (v2).
"""

import ctypes
import logging
import os
import re
import unicodedata
from ctypes import wintypes
from dataclasses import dataclass

ALIAS = {
    "brave": ("brave",), "navegador": ("brave", "chrome", "msedge", "firefox"),
    "chrome": ("chrome",), "edge": ("msedge",), "firefox": ("firefox",),
    "discord": ("discord",), "spotify": ("spotify",), "steam": ("steamwebhelper", "steam"),
    "whatsapp": ("whatsapp", "whatsapp.root"), "explorador": ("explorer",),
    "explorador de archivos": ("explorer",), "carpeta": ("explorer",),
    # «pasá el video a la tele»: donde se esté viendo
    **{v: ("vlc", "mpc-hc64", "brave") for v in ("video", "el video", "peli", "la peli", "pelicula", "la pelicula", "serie", "la serie")},
    "visual studio code": ("code",), "vscode": ("code",), "code": ("code",),
    "obs": ("obs64", "obs"), "terminal": ("windowsterminal",), "notepad": ("notepad",),
    "bloc de notas": ("notepad",),
    # 2026-11-20: la app de escritorio de Claude (con Claude Code adentro) es claude.exe.
    "claude": ("claude",), "claude code": ("claude",), "claude desktop": ("claude",),
}
TODO = {"todo", "todas", "todas las ventanas", "todo lo abierto"}
# «esto / eso»: la ventana bajo el puntero si se apuntó con el dedo hace poco (fase 7 de gestos,
# ``jarvis_apuntar``); si no, la activa.
ACTIVA = {"esta ventana", "la ventana activa", "ventana activa", "esta", "esto", "eso", "esa ventana", "esa"}

SW_MAXIMIZE, SW_RESTORE = 3, 9
SWP_NOZORDER, SWP_NOACTIVATE = 0x0004, 0x0010
GWL_EXSTYLE, WS_EX_TOOLWINDOW = -20, 0x00000080
DWMWA_CLOAKED = 14
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class ErrorVentana(Exception):
    pass


@dataclass(frozen=True)
class Ventana:
    hwnd: int
    titulo: str
    programa: str  # ejecutable sin «.exe», en minúsculas
    pid: int


def normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto.lower())
    return "".join(c for c in texto if not unicodedata.combining(c)).strip()


def nombre_app(app: str) -> str:
    """Nombre de programa normalizado, sin la «a» personal: «trae a Jarvis al frente», «coloca a
    Claude a la derecha» (2026-11-15: fallaba con «no encontré ventanas de «a jarvis»»)."""
    return re.sub(r"^a\s+", "", normalizar(app))


PROPIAS = {"jarvis", "j.a.r.v.i.s.", "j.a.r.v.i.s", "el asistente", "ti", "vos", "tu ventana"}


def varios_programas(app: str) -> list[str]:
    """«discord y spotify» → los dos; «todo menos discord y spotify» o un solo nombre, tal cual."""
    import re

    if normalizar(app).startswith("todo"):
        return [app]
    return [p.strip() for p in re.split(r"\s+(?:y|e)\s+|\s*,\s*", app) if p.strip()]


def elegir(ventanas: list[Ventana], app: str, propio_pid: int) -> list[Ventana]:
    """Ventanas que corresponden a ``app``. Las de Jarvis solo si se lo nombra («mueve Jarvis al
    monitor 2»): «todo» y los demás nombres no las arrastran."""
    clave = nombre_app(app)
    if clave in PROPIAS:
        propias = [v for v in ventanas if v.pid == propio_pid]
        principal = [v for v in propias if "j.a.r.v.i.s" in normalizar(v.titulo)]
        return principal[:1] or propias[:1]
    ajenas = [v for v in ventanas if v.pid != propio_pid]
    if clave in TODO:
        return ajenas
    if clave.startswith("todo menos "):  # «minimizá todo menos Brave»
        quedan = {v.hwnd for uno in varios_programas(clave.removeprefix("todo menos "))
                  for v in elegir(ventanas, uno, propio_pid)}
        return [v for v in ajenas if v.hwnd not in quedan]
    programas = ALIAS.get(clave, (clave.replace(" ", ""),))
    por_programa = [v for v in ajenas if v.programa in programas]
    if por_programa:
        return por_programa
    por_titulo = [v for v in ajenas if clave and clave in normalizar(v.titulo)]
    if por_titulo:
        return por_titulo
    parecido = programa_parecido(clave, {v.programa for v in ajenas if v.programa})
    return [v for v in ajenas if v.programa == parecido] if parecido else []


def clave_fonetica(texto: str) -> str:
    """Forma simplificada para comparar nombres mal transcritos.

    Whisper escribe en español lo que oye de un nombre en inglés: «Claude» →
    «Cloudy», «clau de», «Clouder», «Cláudel». Sin espacios, con «ou/ow/aw» → «au»,
    «y» → «i», letras que suenan igual unificadas y sin la terminación débil
    (-e, -i, -er, -el), todas quedan «claud».
    """
    import re

    clave = re.sub(r"[^a-z]", "", normalizar(texto))
    for viejo, nuevo in (("gua", "wa"), ("hua", "wa"), ("ou", "au"), ("ow", "au"), ("aw", "au"), ("y", "i"),
                         ("z", "s"), ("v", "b"),
                         ("ck", "c"), ("k", "c"), ("qu", "c"), ("ph", "f"), ("h", "")):
        clave = clave.replace(viejo, nuevo)
    clave = re.sub(r"(.)\1+", r"\1", clave)  # letras dobles
    return re.sub(r"(?:er|el|e|i)$", "", clave) if len(clave) > 4 else clave


def programa_parecido(nombre: str, programas: set[str], minimo: float = 0.8) -> str | None:
    """El programa abierto que más se parece a ``nombre`` (si hay uno claro), o None."""
    from difflib import SequenceMatcher

    buscado = clave_fonetica(nombre)
    if len(buscado) < 3:
        return None
    puntajes = sorted(((SequenceMatcher(None, buscado, clave_fonetica(p)).ratio(), p) for p in programas),
                      reverse=True)
    if not puntajes or puntajes[0][0] < minimo:
        return None
    if len(puntajes) > 1 and puntajes[1][0] >= puntajes[0][0] - 0.05:
        return None  # dos parecidos por igual: mejor no adivinar
    logging.info("«%s» se tomó como la ventana de %s (nombre parecido).", nombre, puntajes[0][1])
    return puntajes[0][1]


def nombres_para_voz(ventanas: list[Ventana], propio_pid: int) -> list[str]:
    """Nombres de los programas abiertos para la pista de Whisper («Claude», «Discord»…)."""
    import jarvis_system_info

    nombres = []
    for ventana in ventanas:
        if ventana.pid == propio_pid or not ventana.programa:
            continue
        nombre = jarvis_system_info.nombre_aplicacion(ventana.programa + ".exe", ventana.titulo)
        if nombre and len(nombre) <= 24 and nombre not in nombres:
            nombres.append(nombre)
    return nombres


def nuevo_rect(
    ventana: tuple[int, int, int, int],
    origen: tuple[int, int, int, int],
    destino: tuple[int, int, int, int],
) -> tuple[int, int, int, int]:
    """Misma posición relativa en el área de trabajo de destino; tamaño ajustado si no cabe."""
    l, t, r, b = ventana
    ol, ot, or_, ob = origen
    dl, dt, dr, db = destino
    ancho, alto = min(r - l, dr - dl), min(b - t, db - dt)
    fx = (l - ol) / max(1, (or_ - ol) - (r - l)) if (or_ - ol) > (r - l) else 0.0
    fy = (t - ot) / max(1, (ob - ot) - (b - t)) if (ob - ot) > (b - t) else 0.0
    fx, fy = min(max(fx, 0.0), 1.0), min(max(fy, 0.0), 1.0)
    x = dl + round(fx * ((dr - dl) - ancho))
    y = dt + round(fy * ((db - dt) - alto))
    return x, y, x + ancho, y + alto


# Posiciones dentro de un monitor (fracciones del área de trabajo: x, y, ancho, alto).
POSICIONES = {
    "left": (0, 0, 0.5, 1), "right": (0.5, 0, 0.5, 1), "top": (0, 0, 1, 0.5), "bottom": (0, 0.5, 1, 0.5),
    "top_left": (0, 0, 0.5, 0.5), "top_right": (0.5, 0, 0.5, 0.5),
    "bottom_left": (0, 0.5, 0.5, 0.5), "bottom_right": (0.5, 0.5, 0.5, 0.5),
    "center": (0.15, 0.1, 0.7, 0.8), "full": (0, 0, 1, 1),
}
NOMBRES_POSICION = {
    "left": "a la izquierda", "right": "a la derecha", "top": "arriba", "bottom": "abajo",
    "top_left": "arriba a la izquierda", "top_right": "arriba a la derecha",
    "bottom_left": "abajo a la izquierda", "bottom_right": "abajo a la derecha",
    "center": "en el centro", "full": "en pantalla completa",
}


def rect_posicion(area: tuple[int, int, int, int], posicion: str,
                  bordes: tuple[int, int, int, int] = (0, 0, 0, 0)) -> tuple[int, int, int, int]:
    """Rectángulo de ``posicion`` dentro del área de trabajo. ``bordes`` (izq, arriba, der, abajo)
    son los bordes invisibles de Windows 10/11: se suman para que la parte visible quede justa,
    sin huecos entre dos ventanas lado a lado."""
    if posicion not in POSICIONES:
        raise ErrorVentana(f"Posición desconocida: {posicion}.")
    l, t, r, b = area
    fx, fy, fa, fh = POSICIONES[posicion]
    x0, y0 = l + round(fx * (r - l)), t + round(fy * (b - t))
    x1, y1 = l + round((fx + fa) * (r - l)), t + round((fy + fh) * (b - t))
    bi, ba, bd, bb = bordes
    return x0 - bi, y0 - ba, x1 + bd, y1 + bb


def _bordes_invisibles(user32, hwnd) -> tuple[int, int, int, int]:
    """Diferencia entre GetWindowRect y lo que se ve (DWMWA_EXTENDED_FRAME_BOUNDS)."""
    rect, visible = wintypes.RECT(), wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    if ctypes.WinDLL("dwmapi").DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(visible),
                                                     ctypes.sizeof(visible)) != 0:
        return 0, 0, 0, 0
    return (max(0, visible.left - rect.left), max(0, visible.top - rect.top),
            max(0, rect.right - visible.right), max(0, rect.bottom - visible.bottom))


# --- Windows -------------------------------------------------------------------

class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


class _WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [("length", wintypes.UINT), ("flags", wintypes.UINT), ("showCmd", wintypes.UINT),
                ("ptMinPosition", wintypes.POINT), ("ptMaxPosition", wintypes.POINT),
                ("rcNormalPosition", wintypes.RECT)]


def _user32():
    if os.name != "nt":
        raise ErrorVentana("Mover ventanas solo está disponible en Windows.")
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    user32.MonitorFromWindow.restype = wintypes.HMONITOR
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.MonitorFromPoint.restype = wintypes.HMONITOR
    user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    user32.GetWindowLongW.restype = ctypes.c_long
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindow.restype = wintypes.HWND
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    return user32


def _programa(pid: int) -> str:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buffer = ctypes.create_unicode_buffer(1024)
        tam = wintypes.DWORD(len(buffer))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(tam)):
            return os.path.splitext(os.path.basename(buffer.value))[0].lower()
        return ""
    finally:
        kernel32.CloseHandle(handle)


def _es_ventana_de_usuario(user32, hwnd) -> bool:
    if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, 4):  # GW_OWNER
        return False
    if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
        return False
    if user32.GetWindowTextLengthW(hwnd) == 0:
        return False
    oculta = wintypes.DWORD()
    dwm = ctypes.WinDLL("dwmapi")
    if dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_CLOAKED, ctypes.byref(oculta),
                                 ctypes.sizeof(oculta)) == 0 and oculta.value:
        return False  # ventanas de otros escritorios virtuales o apps suspendidas
    return True


def listar_ventanas() -> list[Ventana]:
    user32 = _user32()
    encontradas: list[Ventana] = []
    callback_t = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def recolectar(hwnd, _lparam):
        try:
            if _es_ventana_de_usuario(user32, hwnd):
                largo = user32.GetWindowTextLengthW(hwnd)
                titulo = ctypes.create_unicode_buffer(largo + 1)
                user32.GetWindowTextW(hwnd, titulo, largo + 1)
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                encontradas.append(Ventana(int(hwnd), titulo.value, _programa(pid.value), pid.value))
        except Exception:
            logging.debug("No se pudo leer una ventana.", exc_info=True)
        return True

    user32.EnumWindows(callback_t(recolectar), 0)
    return encontradas


WS_CAPTION = 0x00C00000
SW_SHOW_OCULTA = 5


def listar_ocultas() -> list[Ventana]:
    """Ventanas principales ocultas con su ícono en la bandeja (WhatsApp, Discord, Steam… al tocar la X).

    Solo las que tienen barra de título, nombre y un tamaño de ventana real: las ocultas sin título
    son ventanas internas de los programas."""
    user32 = _user32()
    encontradas: list[Ventana] = []
    callback_t = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def recolectar(hwnd, _lparam):
        try:
            if user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, 4):  # GW_OWNER
                return True
            if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
                return True
            if (user32.GetWindowLongW(hwnd, -16) & WS_CAPTION) != WS_CAPTION:  # GWL_STYLE
                return True
            r = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            if r.right - r.left < 200 or r.bottom - r.top < 150:
                return True
            largo = user32.GetWindowTextLengthW(hwnd)
            if not largo:
                return True
            titulo = ctypes.create_unicode_buffer(largo + 1)
            user32.GetWindowTextW(hwnd, titulo, largo + 1)
            if titulo.value.lower().endswith(".exe"):  # consolas ocultas (ollama, wslhost…)
                return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            encontradas.append(Ventana(int(hwnd), titulo.value, _programa(pid.value), pid.value))
        except Exception:
            logging.debug("No se pudo leer una ventana oculta.", exc_info=True)
        return True

    user32.EnumWindows(callback_t(recolectar), 0)
    return encontradas


def sacar_de_la_bandeja(app: str, *, ocultas=None, mostrar=None) -> list[Ventana]:
    """Si ``app`` no tiene ventana a la vista pero sí una oculta en la bandeja, la muestra.

    2026-11-20: «traé WhatsApp al frente» decía «No encontré ninguna ventana abierta» porque
    WhatsApp estaba en la bandeja (oculto). Devuelve las ventanas que mostró."""
    if nombre_app(app) in ACTIVA:
        return []
    elegidas = elegir(listar_ocultas() if ocultas is None else ocultas, app, os.getpid())[:1]
    mostrar = mostrar or (lambda hwnd: _user32().ShowWindow(hwnd, SW_SHOW_OCULTA))
    for ventana in elegidas:
        mostrar(ventana.hwnd)
        logging.info("Saqué de la bandeja la ventana de %s.", ventana.programa or ventana.titulo)
    return elegidas


def _elegir_o_de_la_bandeja(app: str) -> tuple[list[Ventana], list[Ventana]]:
    """(ventanas, elegidas) de ``app``; si no hay ninguna a la vista, la busca en la bandeja."""
    import time

    ventanas = listar_ventanas()
    propio = os.getpid()
    elegidas = ventana_activa(ventanas, propio) if nombre_app(app) in ACTIVA else elegir(ventanas, app, propio)
    if not elegidas and sacar_de_la_bandeja(app):
        time.sleep(0.3)
        ventanas = listar_ventanas()
        elegidas = elegir(ventanas, app, propio)
    return ventanas, elegidas


_abierto_hace_poco: dict[str, float] = {}
ESPERA_VENTANA_ABIERTA = 15.0


def anotar_apertura(app: str) -> None:
    """Jarvis acaba de abrir ``app``: su ventana puede tardar unos segundos en aparecer."""
    import time

    _abierto_hace_poco[nombre_app(app)] = time.monotonic()


def esperar_ventana(app: str, *, listar=None, dormir=None, reloj=None) -> bool:
    """«Abrí Discord en el monitor 2» (2026-12-20): si Jarvis la abrió recién, espera a que aparezca la ventana.

    Si no la abrió hace poco no espera: «mové Discord» con Discord cerrado tiene que contestar enseguida."""
    import time

    listar, dormir, reloj = listar or listar_ventanas, dormir or time.sleep, reloj or time.monotonic
    cuando = _abierto_hace_poco.get(nombre_app(app))
    if cuando is None or reloj() - cuando > 30.0:
        return True
    limite = cuando + ESPERA_VENTANA_ABIERTA
    while not elegir(listar(), app, os.getpid()):
        if reloj() >= limite:
            return False
        dormir(0.4)
    _abierto_hace_poco.pop(nombre_app(app), None)
    dormir(0.6)  # que termine de acomodarse: algunas se recolocan solas al abrir
    return True


def ventana_activa(ventanas: list[Ventana], propio_pid: int) -> list[Ventana]:
    """La ventana bajo el dedo si se apuntó hace poco (también Jarvis, si se lo señala); si no, la
    de primer plano y, si es Jarvis, la siguiente (EnumWindows va en orden Z)."""
    import jarvis_apuntar

    user32 = _user32()
    punto = jarvis_apuntar.apuntado()
    if punto is not None:
        raiz = _ventana_en_punto(user32, punto)
        for v in ventanas:
            if v.hwnd == raiz:
                logging.info("«Esto» es la ventana bajo el puntero (%s).", v.programa or "sin programa")
                return [v]
    activa = user32.GetForegroundWindow()
    for v in ventanas:
        if v.hwnd == activa and v.pid != propio_pid:
            return [v]
    ajenas = [v for v in ventanas if v.pid != propio_pid]
    return ajenas[:1]


def _ventana_en_punto(user32, punto: tuple[int, int]) -> int | None:
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.GetAncestor.restype = wintypes.HWND
    anterior = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    try:
        hwnd = user32.WindowFromPoint(wintypes.POINT(*punto))
        return int(user32.GetAncestor(hwnd, 2) or hwnd) if hwnd else None  # 2 = GA_ROOT
    finally:
        if anterior:
            user32.SetThreadDpiAwarenessContext(anterior)


def _area_trabajo(user32, hmonitor) -> tuple[int, int, int, int]:
    info = _MONITORINFO()
    info.cbSize = ctypes.sizeof(info)
    if not user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
        raise ErrorVentana("No pude leer el área del monitor.")
    r = info.rcWork
    return r.left, r.top, r.right, r.bottom


def _monitor_destino(user32, monitor) -> int:
    centro = wintypes.POINT(monitor.x + monitor.ancho // 2, monitor.y + monitor.alto // 2)
    return user32.MonitorFromPoint(centro, 2)  # MONITOR_DEFAULTTONEAREST


def mover(ventana: Ventana, monitor) -> bool:
    """Mueve una ventana al monitor (``jarvis_vision.Monitor``). True si quedó allí."""
    user32 = _user32()
    anterior = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    try:
        destino_h = _monitor_destino(user32, monitor)
        if user32.MonitorFromWindow(ventana.hwnd, 2) == destino_h:
            return True  # ya estaba
        colocacion = _WINDOWPLACEMENT()
        colocacion.length = ctypes.sizeof(colocacion)
        user32.GetWindowPlacement(ventana.hwnd, ctypes.byref(colocacion))
        maximizada = colocacion.showCmd == SW_MAXIMIZE
        if maximizada or user32.IsIconic(ventana.hwnd):
            user32.ShowWindow(ventana.hwnd, SW_RESTORE)
        rect = wintypes.RECT()
        user32.GetWindowRect(ventana.hwnd, ctypes.byref(rect))
        origen = _area_trabajo(user32, user32.MonitorFromWindow(ventana.hwnd, 2))
        x0, y0, x1, y1 = nuevo_rect(
            (rect.left, rect.top, rect.right, rect.bottom), origen, _area_trabajo(user32, destino_h)
        )
        user32.SetWindowPos(ventana.hwnd, None, x0, y0, x1 - x0, y1 - y0, SWP_NOZORDER | SWP_NOACTIVATE)
        if maximizada:
            user32.ShowWindow(ventana.hwnd, SW_MAXIMIZE)
        return user32.MonitorFromWindow(ventana.hwnd, 2) == destino_h
    finally:
        if anterior:
            user32.SetThreadDpiAwarenessContext(anterior)


def colocar(ventana: Ventana, posicion: str, monitor=None) -> bool:
    """Pone la ventana en ``posicion`` del monitor (``jarvis_vision.Monitor``; None = el suyo)."""
    user32 = _user32()
    anterior = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    try:
        destino = (_monitor_destino(user32, monitor) if monitor is not None
                   else user32.MonitorFromWindow(ventana.hwnd, 2))
        if user32.IsIconic(ventana.hwnd) or user32.IsZoomed(ventana.hwnd):
            user32.ShowWindow(ventana.hwnd, SW_RESTORE)
        area = _area_trabajo(user32, destino)
        bordes = (0, 0, 0, 0) if posicion == "full" else _bordes_invisibles(user32, ventana.hwnd)
        x0, y0, x1, y1 = rect_posicion(area, "full" if posicion == "full" else posicion, bordes)
        user32.SetWindowPos(ventana.hwnd, None, x0, y0, x1 - x0, y1 - y0, SWP_NOZORDER | SWP_NOACTIVATE)
        if posicion == "full":
            user32.ShowWindow(ventana.hwnd, SW_MAXIMIZE)
        return user32.MonitorFromWindow(ventana.hwnd, 2) == destino
    finally:
        if anterior:
            user32.SetThreadDpiAwarenessContext(anterior)


def colocar_ventana(app: str, posicion: str, monitor=None) -> str:
    """La primera ventana de ``app`` (la de más arriba) en ``posicion``; devuelve su programa."""
    _ventanas, elegidas = _elegir_o_de_la_bandeja(app)
    if not elegidas:
        raise ErrorVentana(f"No encontré ninguna ventana abierta de «{app}».")
    ventana = elegidas[0]
    if not colocar(ventana, posicion, monitor):
        raise ErrorVentana(f"Windows no dejó acomodar la ventana de «{app}».")
    return ventana.programa or ventana.titulo


def mover_ventanas(app: str, monitor, desde=None, desde_numero: int | None = None) -> tuple[int, int, list[str]]:
    """(movidas, total, programas) de las ventanas de ``app`` hacia ``monitor``.

    ``desde`` (``jarvis_vision.Monitor``): solo las que están en ese monitor (2026-11-26: «mueve Brave del
    monitor 2 al monitor 3» con una ventana de Brave en el 1 y otra en el 2)."""
    _ventanas, elegidas = _elegir_o_de_la_bandeja(app)
    if not elegidas:
        raise ErrorVentana(f"No encontré ninguna ventana abierta de «{app}».")
    if desde is not None:
        user32 = _user32()
        origen = _monitor_destino(user32, desde)
        elegidas = [v for v in elegidas if user32.MonitorFromWindow(v.hwnd, 2) == origen]
        if not elegidas:
            raise ErrorVentana(f"No encontré ninguna ventana de «{app}» en el monitor {desde_numero}.")
    movidas = 0
    for ventana in elegidas:
        try:
            movidas += mover(ventana, monitor)
        except Exception:
            logging.exception("No se pudo mover la ventana de %s.", ventana.programa)
    programas = sorted({v.programa or v.titulo for v in elegidas})
    return movidas, len(elegidas), programas


def otro_monitor(app: str) -> int:
    """El monitor siguiente al de la ventana de ``app`` (con dos, el otro)."""
    import jarvis_vision

    _ventanas, elegidas = _elegir_o_de_la_bandeja(app)
    if not elegidas:
        raise ErrorVentana(f"No encontré ninguna ventana abierta de «{app}».")
    monitores = jarvis_vision.listar_monitores()
    if len(monitores) < 2:
        raise ErrorVentana("Hay un solo monitor encendido.")
    user32 = _user32()
    actual = user32.MonitorFromWindow(elegidas[0].hwnd, 2)
    lugar = next((i for i, m in enumerate(monitores) if _monitor_destino(user32, m) == actual), 0)
    return monitores[(lugar + 1) % len(monitores)].numero


def ventanas_en_monitor(app: str, monitor) -> tuple[int, int]:
    """Para verificar: (cuántas de ``app`` están en ``monitor``, cuántas hay)."""
    user32 = _user32()
    anterior = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    try:
        destino = _monitor_destino(user32, monitor)
        ventanas = listar_ventanas()
        propio = os.getpid()
        elegidas = ventana_activa(ventanas, propio) if nombre_app(app) in ACTIVA else elegir(ventanas, app, propio)
        return sum(user32.MonitorFromWindow(v.hwnd, 2) == destino for v in elegidas), len(elegidas)
    finally:
        if anterior:
            user32.SetThreadDpiAwarenessContext(anterior)


# --- Minimizar, maximizar, restaurar y traer al frente («minimiza Discord») -------------

SW_MINIMIZE = 6
ACCIONES_ESTADO = {
    "window_minimize": ("minimicé", SW_MINIMIZE),
    "window_maximize": ("maximicé", SW_MAXIMIZE),
    "window_restore": ("restauré", SW_RESTORE),
    "window_focus": ("traje al frente", None),
    # Como la X de la ventana (WM_CLOSE): el programa puede preguntar si guardar. Solo «cerrá esto».
    "window_close": ("cerré", "cerrar"),
}
WM_CLOSE = 0x0010
# 2026-11-17: «maximizá Brave» la maximizaba detrás de la ventana que estaba al frente (Windows no
# deja que un programa de fondo active otra ventana con ShowWindow) y parecía que no hacía nada.
AL_FRENTE_TAMBIEN = (SW_MAXIMIZE, SW_RESTORE)
VK_MENU, KEYEVENTF_KEYUP = 0x12, 0x0002


def enfocar(hwnd: int, user32=None) -> bool:
    """Trae una ventana al frente (la restaura si estaba minimizada).

    Windows solo deja cambiar el foco a la app que lo tiene; pulsar y soltar Alt
    antes de ``SetForegroundWindow`` es el truco habitual para que lo permita aunque
    la orden llegue por voz con Jarvis de fondo.
    """
    user32 = user32 or _user32()
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    user32.keybd_event(VK_MENU, 0, 0, 0)
    user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
    return bool(user32.SetForegroundWindow(hwnd))


def enfocar_y_esperar(hwnd: int, user32=None, *, limite: float = 1.0, asentar: float = 0.3, dormir=None) -> bool:
    """``enfocar`` y esperar a que quede al frente (``asentar``: que el programa se entere). True si quedó."""
    import time

    dormir = dormir or time.sleep
    user32 = user32 or _user32()
    if user32.GetForegroundWindow() != hwnd:
        enfocar(hwnd, user32)
        for _ in range(max(1, round(limite / 0.05))):
            if user32.GetForegroundWindow() == hwnd:
                break
            dormir(0.05)
        else:
            return False
    dormir(asentar)
    return user32.GetForegroundWindow() == hwnd


def titulo_de(hwnd: int, user32=None) -> str:
    user32 = user32 or _user32()
    largo = user32.GetWindowTextLengthW(hwnd)
    texto = ctypes.create_unicode_buffer(largo + 1)
    user32.GetWindowTextW(hwnd, texto, largo + 1)
    return texto.value


def esperar_pagina(hwnd: int, antes: str, url: str, user32=None, *, limite: float = 5.0, titulo=None,
                   dormir=None) -> bool:
    """True si el título de la ventana de Brave cambió (o ya era el de ese sitio) tras navegar a ``url``."""
    import time
    from urllib.parse import urlsplit

    titulo, dormir = titulo or (lambda: titulo_de(hwnd, user32)), dormir or time.sleep
    partes = [p for p in (urlsplit(url).hostname or "").casefold().split(".") if p != "www"]
    sitio = partes[0] if partes else ""
    for _ in range(max(1, round(limite / 0.2))):
        actual = titulo()
        if actual != antes or (sitio and sitio in actual.casefold()):
            return True
        dormir(0.2)
    return False


def cambiar_estado(app: str, accion: str, *, ventanas: list[Ventana] | None = None,
                   propio_pid: int | None = None, mostrar=None, en_monitor=None,
                   monitor: int | None = None) -> tuple[int, list[str]]:
    """Aplica ``accion`` a las ventanas de ``app``; devuelve (cuántas, programas).

    «traer al frente» usa solo la primera (la de más arriba); el resto, todas.
    """
    if accion not in ACCIONES_ESTADO:
        raise ErrorVentana(f"Acción de ventana no válida: {accion}.")
    reales = ventanas is None  # las pruebas pasan sus ventanas: ahí no se mira la bandeja
    ventanas = listar_ventanas() if ventanas is None else ventanas
    propio = os.getpid() if propio_pid is None else propio_pid
    clave = nombre_app(app)
    if clave in ACTIVA:
        elegidas = ventana_activa(ventanas, propio)
    else:
        elegidas = elegir(ventanas, app, propio)
    if not elegidas and accion in ("window_focus", "window_restore", "window_maximize") and reales:
        # Oculta en la bandeja (WhatsApp, Discord… al tocar la X): se muestra y sigue la acción.
        if sacar_de_la_bandeja(app):
            import time

            time.sleep(0.3)
            elegidas = elegir(listar_ventanas(), app, propio)
    if en_monitor is not None:  # «cierra el navegador del monitor 3» (2026-11-24)
        elegidas = [v for v in elegidas if en_monitor(v)]
        if not elegidas:
            raise ErrorVentana(f"No encontré ninguna ventana de «{app}» en el monitor {monitor}.")
    if not elegidas:
        raise ErrorVentana(f"No encontré ninguna ventana abierta de «{app}».")
    if accion == "window_focus":
        elegidas = elegidas[:1]
    if accion == "window_close" and en_monitor is not None:
        if any(v.pid == propio for v in elegidas):
            raise ErrorVentana("A mí no me cierro así: usá la X de mi ventana o el menú de la bandeja.")
    elif accion == "window_close":
        if clave not in ACTIVA:
            raise ErrorVentana("Por nombre cierro programas enteros («cerrá Discord»); una sola ventana, "
                               "señalándola: «cerrá esto».")
        if len(elegidas) > 1:
            raise ErrorVentana("Cierro de a una ventana: señalala y decí «cerrá esto».")
        if elegidas[0].pid == propio:
            raise ErrorVentana("A mí no me cierro así: usá la X de mi ventana o el menú de la bandeja.")
    if mostrar is None:
        user32 = _user32()

        def mostrar(ventana: Ventana, comando: int | None) -> bool:
            if comando is None:
                return enfocar(ventana.hwnd, user32)
            if comando == "cerrar":
                return bool(user32.PostMessageW(ventana.hwnd, WM_CLOSE, 0, 0))
            user32.ShowWindow(ventana.hwnd, comando)
            if comando in AL_FRENTE_TAMBIEN:
                enfocar(ventana.hwnd, user32)
            return True

    hechas = 0
    for ventana in elegidas:
        try:
            hechas += bool(mostrar(ventana, ACCIONES_ESTADO[accion][1]))
        except Exception:
            logging.exception("No se pudo cambiar la ventana de %s.", ventana.programa)
    return hechas, sorted({v.programa or v.titulo for v in elegidas})


# --- Página anterior, siguiente y recargar en Brave ------------------------------------

TECLAS_NAVEGADOR = {
    "back": (("tecla", 0x12, 0, 0), ("tecla", 0x25, 0, 0), ("tecla", 0x25, 0, 2), ("tecla", 0x12, 0, 2)),
    "forward": (("tecla", 0x12, 0, 0), ("tecla", 0x27, 0, 0), ("tecla", 0x27, 0, 2), ("tecla", 0x12, 0, 2)),
    "reload": (("tecla", 0x74, 0, 0), ("tecla", 0x74, 0, 2)),  # F5
}


def ventana_brave(ventanas: list[Ventana], activa: int | None) -> Ventana | None:
    """La de Brave en primer plano o, si no, la última usada (la más arriba en orden Z)."""
    de_brave = [v for v in ventanas if v.programa == "brave"]
    for ventana in de_brave:
        if ventana.hwnd == activa:
            return ventana
    return de_brave[0] if de_brave else None


def navegar_historial(accion: str, *, monitor: int | None = None, enviar=None, esperar: float = 0.25) -> str:
    """Alt+← (atrás), Alt+→ (adelante) o F5 (recargar) en la ventana de Brave.

    Con ``monitor``, en la ventana de Brave que está en ese monitor (2026-12-02: «Vuelve a la página
    atrás en el monitor 1» iba a la IA)."""
    import time

    if accion not in TECLAS_NAVEGADOR:
        raise ErrorVentana(f"Acción del navegador no válida: {accion}.")
    user32 = _user32()
    ventanas = listar_ventanas()
    if monitor is not None:
        import jarvis_vision

        destino = jarvis_vision.elegir_monitor(jarvis_vision.listar_monitores(), monitor)
        objetivo = _monitor_destino(user32, destino)
        ventanas = [v for v in ventanas if user32.MonitorFromWindow(v.hwnd, 2) == objetivo]
    ventana = ventana_brave(ventanas, user32.GetForegroundWindow())
    if ventana is None:
        raise ErrorVentana(f"No encontré ninguna ventana de Brave en el monitor {monitor}." if monitor
                           else "No encontré ninguna ventana abierta de Brave.")
    if ventana.hwnd != user32.GetForegroundWindow():
        enfocar(ventana.hwnd, user32)
        time.sleep(esperar)  # que Brave tenga el foco antes de las teclas
    if enviar is None:
        import jarvis_input

        enviar = jarvis_input._send_input
    enviar(list(TECLAS_NAVEGADOR[accion]))
    return {"back": "Volví a la página anterior en Brave.",
            "forward": "Fui a la página siguiente en Brave.",
            "reload": "Recargué la página en Brave (F5)."}[accion]


WM_CLOSE = 0x0010


def ocultar_docker_desktop(*, esperar: float = 25.0, listar=None, cerrar=None, dormir=None) -> int:
    return ocultar_en_bandeja("docker desktop", "Docker Desktop", esperar=esperar, listar=listar, cerrar=cerrar,
                              dormir=dormir)


def ocultar_en_bandeja(programa: str, nombre: str, *, esperar: float = 25.0, listar=None, cerrar=None,
                       dormir=None) -> int:
    """Cierra la ventana de un programa que sigue corriendo en la bandeja, como al tocar la X (Docker, Claude).

    2026-11-20, pedido del usuario: cuando Docker arranca y los contenedores de Jarvis están
    listos, que la ventana no quede abierta. La ventana puede aparecer un poco después de que los
    contenedores respondan, así que se espera hasta ``esperar`` segundos. Devuelve cuántas cerró."""
    import time

    listar = listar or listar_ventanas
    cerrar = cerrar or (lambda hwnd: ctypes.windll.user32.PostMessageW(hwnd, WM_CLOSE, 0, 0))
    dormir = dormir or time.sleep
    fin = time.monotonic() + esperar
    while True:
        ventanas = [v for v in listar() if v.programa == programa]
        for ventana in ventanas:
            cerrar(ventana.hwnd)
        if ventanas:
            logging.info("Cerré la ventana de %s: queda en la bandeja.", nombre)
            return len(ventanas)
        if time.monotonic() >= fin:
            return 0
        dormir(1.0)
