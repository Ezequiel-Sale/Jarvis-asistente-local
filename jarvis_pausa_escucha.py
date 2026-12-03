"""Pausar la escucha del micrófono (2026-12-02, pedido del usuario: al grabar un audio de WhatsApp,
Jarvis lo escuchaba y lo transcribía).

Dos formas, que se suman:

- **Por tiempo** (``PausaEscucha``): «no me escuches 30 segundos», la herramienta ``pause_listening`` o
  un paso de rutina. Al terminar vuelve sola; «volvé a escuchar» (por texto o con F9) la corta antes.
- **Mientras otro programa graba del micrófono** (``VigilanteMicrofono``): las sesiones de audio del
  micrófono predeterminado dicen qué proceso está grabando (COM a mano con ctypes; con pycaw se cerraba). Si es uno de la lista (por defecto
  WhatsApp; también cuenta si graba un proceso hijo suyo, como su «msedgewebview2.exe»), Jarvis no
  escucha hasta que deja de grabar.

En pausa, el detector de «Hey Jarvis» sigue con el micrófono abierto pero descarta el audio (no se
graba ni se transcribe nada). F9 sigue funcionando: lo aprieta el usuario a propósito.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable

PREFERENCIA_AUTO = "pausa_mic_auto"  # "1" (por defecto) o "0"
PREFERENCIA_PROGRAMAS = "pausa_mic_programas"
PROGRAMAS_POR_DEFECTO = "WhatsApp"
MAX_SEGUNDOS = 3600
POR_DEFECTO = 60
INTERVALO = 0.5  # una frase que empezó antes de la pausa se descarta igual (ver jarvis_wakeword)


class PausaEscucha:
    """Pausa por tiempo. Se lee desde el hilo del detector: solo números, sin Tk."""

    def __init__(self, reloj: Callable[[], float] = time.monotonic) -> None:
        self._reloj = reloj
        self._hasta = 0.0

    def pausar(self, segundos: float) -> None:
        self._hasta = self._reloj() + max(1.0, min(float(segundos), MAX_SEGUNDOS))

    def reanudar(self) -> bool:
        """True si estaba en pausa."""
        estaba = self.activa()
        self._hasta = 0.0
        return estaba

    def activa(self) -> bool:
        return self._reloj() < self._hasta

    def restante(self) -> int:
        return max(0, round(self._hasta - self._reloj())) if self.activa() else 0


def lista_programas(texto: str | None) -> list[str]:
    return [p.strip() for p in (texto or "").split(",") if p.strip()]


def coincide(clave: str, programas: list[str]) -> str | None:
    """El programa de la lista que nombra esa clave (sin importar mayúsculas), o None."""
    normal = clave.casefold().replace(" ", "")
    for programa in programas:
        if programa.casefold().replace(" ", "") in normal:
            return programa
    return None


def _nombres_de(pid: int) -> list[str]:
    """El proceso y sus padres: WhatsApp graba desde un «msedgewebview2.exe» hijo suyo."""
    import psutil

    nombres = []
    try:
        proceso = psutil.Process(pid)
        for _ in range(4):
            if proceso is None:
                break
            nombres.append(proceso.name())
            proceso = proceso.parent()
    except Exception:
        pass
    return nombres


def _sesiones_activas_del_microfono() -> list[int]:
    """PID de cada sesión de grabación ACTIVA del micrófono predeterminado.

    COM a mano con ctypes (como ``jarvis_audio_devices``), sin pycaw/comtypes: con comtypes en este hilo
    Jarvis.exe se cerró de golpe cuatro veces (2026-12-02, acceso inválido en ``_ctypes.pyd``). Cada objeto
    se libera acá mismo y COM se abre y cierra en cada llamada."""
    import ctypes
    import uuid
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                    ("Data4", ctypes.c_ubyte * 8)]

    def guid(valor: str) -> GUID:
        return GUID.from_buffer_copy(uuid.UUID(valor).bytes_le)

    def metodo(objeto: ctypes.c_void_p, indice: int, *tipos):
        tabla = ctypes.cast(objeto, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *tipos)(tabla[indice])

    def soltar(objeto: ctypes.c_void_p) -> None:
        if objeto:
            ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(
                ctypes.cast(objeto, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents[2])(objeto)

    def revisar(resultado: int, que: str) -> None:
        if resultado < 0:
            raise OSError(f"{que} falló con HRESULT 0x{resultado & 0xFFFFFFFF:08X}.")

    ole32 = ctypes.WinDLL("ole32")
    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoUninitialize.argtypes = []
    ole32.CoUninitialize.restype = None
    ole32.CoCreateInstance.argtypes = [ctypes.POINTER(GUID), ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(GUID),
                                       ctypes.POINTER(ctypes.c_void_p)]
    ole32.CoCreateInstance.restype = ctypes.c_long
    enumerador, dispositivo, gestor, sesiones = (ctypes.c_void_p() for _ in range(4))
    pids: list[int] = []
    resultado = ole32.CoInitializeEx(None, 0)  # multihilo: este hilo no tiene bucle de mensajes
    iniciado = resultado in (0, 1)
    try:
        revisar(ole32.CoCreateInstance(ctypes.byref(guid("BCDE0395-E52F-467C-8E3D-C4579291692E")), None, 23,
                                       ctypes.byref(guid("A95664D2-9614-4F35-A746-DE8DB63617E6")),
                                       ctypes.byref(enumerador)), "Crear el enumerador de audio")
        # IMMDeviceEnumerator::GetDefaultAudioEndpoint(eCapture = 1, eConsole = 0)
        if metodo(enumerador, 4, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(
                enumerador, 1, 0, ctypes.byref(dispositivo)) < 0:
            return []  # sin micrófono
        # IMMDevice::Activate(IID_IAudioSessionManager2, CLSCTX_ALL)
        revisar(metodo(dispositivo, 3, ctypes.POINTER(GUID), wintypes.DWORD, ctypes.c_void_p,
                       ctypes.POINTER(ctypes.c_void_p))(
            dispositivo, ctypes.byref(guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F")), 23, None,
            ctypes.byref(gestor)), "Abrir las sesiones del micrófono")
        # IAudioSessionManager2::GetSessionEnumerator
        revisar(metodo(gestor, 5, ctypes.POINTER(ctypes.c_void_p))(gestor, ctypes.byref(sesiones)),
                "Listar las sesiones del micrófono")
        cuantas = ctypes.c_int()
        revisar(metodo(sesiones, 3, ctypes.POINTER(ctypes.c_int))(sesiones, ctypes.byref(cuantas)), "Contar sesiones")
        iid_control2 = guid("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D")
        for indice in range(cuantas.value):
            control, control2 = ctypes.c_void_p(), ctypes.c_void_p()
            try:
                if metodo(sesiones, 4, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(
                        sesiones, indice, ctypes.byref(control)) < 0:
                    continue
                if metodo(control, 0, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p))(
                        control, ctypes.byref(iid_control2), ctypes.byref(control2)) < 0:
                    continue
                estado, pid = ctypes.c_int(), wintypes.DWORD()
                # IAudioSessionControl::GetState (3) e IAudioSessionControl2::GetProcessId (14)
                if metodo(control2, 3, ctypes.POINTER(ctypes.c_int))(control2, ctypes.byref(estado)) < 0:
                    continue
                if estado.value == 1 and metodo(control2, 14, ctypes.POINTER(wintypes.DWORD))(
                        control2, ctypes.byref(pid)) >= 0:  # 1 = AudioSessionStateActive
                    pids.append(int(pid.value))
            finally:
                soltar(control2)
                soltar(control)
    finally:
        for objeto in (sesiones, gestor, dispositivo, enumerador):
            soltar(objeto)
        if iniciado:
            ole32.CoUninitialize()
    return pids


def _grabando_ahora() -> list[list[str]]:
    """Por cada sesión de grabación ACTIVA del micrófono predeterminado, los nombres de su proceso y
    sus padres. (El registro de Windows, ``ConsentStore``, no se actualizaba al grabar: medido el
    2026-12-02; las sesiones de audio sí, en el momento.)"""
    return [_nombres_de(pid) for pid in _sesiones_activas_del_microfono()]


def programa_usando_microfono(programas: list[str], leer: Callable[[], list[list[str]]] | None = None) -> str | None:
    """El primero de ``programas`` que está grabando del micrófono ahora, o None. Nunca Jarvis mismo."""
    if not programas:
        return None
    try:
        sesiones = (leer or _grabando_ahora)()
    except Exception:
        logging.debug("No se pudo leer quién usa el micrófono.", exc_info=True)
        return None
    for nombres in sesiones:
        if not nombres or "jarvis" in nombres[0].casefold():
            continue
        for nombre in nombres:
            programa = coincide(nombre, programas)
            if programa is not None:
                return programa
    return None


class VigilanteMicrofono(threading.Thread):
    """Cada ``INTERVALO`` s mira si un programa de la lista usa el micrófono. ``ocupado`` (el nombre, o
    None) lo lee el detector; los cambios se publican como ``("mic_paused_by", nombre | None)``."""

    def __init__(self, events, programas: Callable[[], list[str]], activo: Callable[[], bool], *,
                 leer: Callable[[], list[str]] | None = None, intervalo: float = INTERVALO) -> None:
        super().__init__(name="JarvisPausaMicrofono", daemon=True)
        self.events, self.programas, self.activo = events, programas, activo
        self.leer, self.intervalo = leer, intervalo
        self.ocupado: str | None = None
        self._parar = threading.Event()

    def stop(self) -> None:
        self._parar.set()

    def revisar(self) -> None:
        ahora = programa_usando_microfono(self.programas(), self.leer) if self.activo() else None
        if ahora != self.ocupado:
            self.ocupado = ahora
            if ahora:
                logging.info("%s usa el micrófono: Jarvis deja de escuchar hasta que lo suelte.", ahora)
            else:
                logging.info("El micrófono quedó libre: Jarvis vuelve a escuchar.")
            self.events.put(("mic_paused_by", ahora))

    def run(self) -> None:
        while not self._parar.is_set():
            inicio = time.monotonic()
            try:
                self.revisar()
            except Exception:
                logging.exception("Falló la revisión de quién usa el micrófono.")
            if time.monotonic() - inicio > 3:
                logging.warning("Revisar quién usa el micrófono tardó %.1f s.", time.monotonic() - inicio)
            self._parar.wait(self.intervalo)


# --- Frases ------------------------------------------------------------------------------------

_NUMEROS = {"un": 1, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7,
            "ocho": 8, "nueve": 9, "diez": 10, "quince": 15, "veinte": 20, "treinta": 30, "cuarenta": 40,
            "cuarenta y cinco": 45, "medio": 0.5}
_CANTIDAD = r"(?P<n>\d{1,4}|un|uno|una|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|quince|veinte|treinta|" \
            r"cuarenta(?:\s+y\s+cinco)?|medio)\s*(?P<u>segundos?|seg|s|minutos?|min|m)\b"
_PAUSAR = re.compile(
    r"^(?:jarvis\s+)?(?:"
    r"no\s+(?:me\s+)?(?:escuches|escuchas|oigas)"
    r"|(?:deja|dejá|dejar|para|pará|parar|deten|detene)\s+de\s+(?:escuchar(?:me)?|oir(?:me)?)"
    r"|(?:pausa|pausar|silencia|silenciar|apaga|apagar|desactiva|desactivar|mutea|mutear)\s+(?:el\s+)?"
    r"(?:micro(?:fono)?|mic|la\s+escucha)"
    r"|(?:tapate|tapa)\s+los\s+oidos"
    r")(?:\s+(?:por|durante|unos?|en))*\s+" + _CANTIDAD + r"(?:\s+(?:por\s+favor))?$")
_PAUSAR_SIN_TIEMPO = re.compile(
    r"^(?:jarvis\s+)?(?:pausa|pausar|silencia|silenciar|mutea|mutear)\s+(?:el\s+)?(?:micro(?:fono)?|mic|la\s+escucha)"
    r"(?:\s+por\s+favor)?$")
_REANUDAR = re.compile(
    r"^(?:jarvis\s+)?(?:volve|vuelve|volver)\s+a\s+(?:escuchar(?:me)?|oir(?:me)?)$"
    # «activa/reactiva la escucha» ya es encender «Hey Jarvis» (jarvis_commands): acá solo el micrófono.
    r"|^(?:reanuda|reanudar)\s+(?:el\s+)?(?:micro(?:fono)?|mic|la\s+escucha)$"
    r"|^(?:reactiva|reactivar|activa|activar|enciende|encender)\s+(?:el\s+)?(?:micro(?:fono)?|mic)$"
    r"|^ya\s+(?:podes|puedes)\s+escuchar(?:me)?$")


def _segundos(cantidad: str, unidad: str) -> int:
    valor = float(cantidad) if cantidad.isdigit() else float(_NUMEROS.get(" ".join(cantidad.split()), 1))
    if unidad.startswith("m"):
        valor *= 60
    return int(max(1, min(valor, MAX_SEGUNDOS)))


def detectar(texto: str) -> tuple[str, dict] | None:
    """«no me escuches 30 segundos» → ("pause_listening", {"seconds": 30}); «volvé a escuchar» →
    ("resume_listening", {}). «Dejá de escucharme» sin tiempo sigue siendo apagar «Hey Jarvis»."""
    from jarvis_commands import _normalizar_consulta

    consulta = _normalizar_consulta(texto)
    if (m := _PAUSAR.fullmatch(consulta)) is not None:
        return "pause_listening", {"seconds": _segundos(m.group("n"), m.group("u"))}
    if _PAUSAR_SIN_TIEMPO.fullmatch(consulta):
        return "pause_listening", {"seconds": POR_DEFECTO}
    if _REANUDAR.fullmatch(consulta):
        return "resume_listening", {}
    return None


def describir_tiempo(segundos: int) -> str:
    if segundos >= 60 and segundos % 60 == 0:
        minutos = segundos // 60
        return f"{minutos} minuto{'s' if minutos != 1 else ''}"
    return f"{segundos} segundo{'s' if segundos != 1 else ''}"
