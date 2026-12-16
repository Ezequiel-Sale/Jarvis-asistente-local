"""Supresión de ruido de AMD (Adrenalin): detectar cuándo se traba y reiniciarla.

AMD filtra el micrófono de los auriculares (``ANRAudioInputDevice``, el G533) y entrega el resultado por el
micrófono virtual «AMD Streaming Audio», que es el predeterminado de Windows y el que usa la escucha.

A veces se traba (2026-12-14, dos veces en un día): ese micrófono entrega silencio digital (RMS 0 a 0,5)
aunque los auriculares sí captan sonido, y Jarvis deja de escuchar. Funcionando, el ruido que deja pasar
nunca baja de RMS ~2,3 (medido 30 s: mediana 4,4).

Apagarla y prenderla en Adrenalin lo arreglaba. Adrenalin lo hace con ``ANR-bgproc-Lib.dll`` (System32), cuyas
funciones hablan con ``AMDNoiseSuppression.exe`` por memoria compartida; la secuencia y los argumentos salen
del visor de eventos (fuente ``AMD_ANR_BG_PROC``) y de leer el código de la DLL:

- apagar: ``SetAudioNoiseSupressionState(dispositivo, False)``, ``StopAudioNoiseSupression(0)``,
  ``SetAudioNoiseSupressionProcessingDevice(n)`` y ``KillAudioNoiseSupressionProcess()``;
- prender: ``StartAudioNoiseSupressionProcess()``, ``SetAudioNoiseSupressionProcessingDevice(n)``,
  ``StartAudioNoiseSupression(0)`` y ``SetAudioNoiseSupressionState(dispositivo, True)``.

Cerrar solo ``AMDNoiseSuppression.exe`` no alcanza (AMD lo relanza, pero sigue en silencio). Una vez ni
Adrenalin pudo prenderla de nuevo (el micrófono virtual no volvió) y hubo que reiniciar la PC.
"""

import contextlib
import ctypes
import gc
import logging
import os
import re
import time
import unicodedata
import warnings
import winreg

DLL = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "ANR-bgproc-Lib.dll")
CLAVE = r"Software\AMD\CN\Audio"
NOMBRE_MICROFONO = "amd streaming audio"

UMBRAL_SILENCIO = 1.0  # RMS por bloque: trabada da 0 a 0,5; funcionando, nunca menos de ~2,3
SEGUNDOS_TRABADA = 30.0  # de silencio digital seguido para darla por trabada
ESPERA_APAGADA = 3.0  # s entre apagar y prender (lo que tarda AMD en cerrar el proceso)
ESPERA_VUELTA = 20.0  # s máximos para que el micrófono virtual vuelva a dar sonido
PICO_MINIMO = 1e-4  # medidor de pico de Windows (0 a 1): por encima, el micrófono entrega algo


class SupresionNoDisponible(RuntimeError):
    """No está la supresión de ruido de AMD (otra placa, Adrenalin sin instalar o nunca configurada)."""


def es_microfono_amd(nombre: str) -> bool:
    return NOMBRE_MICROFONO in (nombre or "").casefold()


class VigiaSilencio:
    """Cuenta el silencio digital seguido del micrófono de AMD. ``agregar`` devuelve True una sola vez por
    episodio (al llegar a ``segundos``); vuelve a armarse cuando llega sonido. Así, si reiniciarla no lo
    arregla, no se repite el aviso cada 30 s."""

    def __init__(self, segundos: float = SEGUNDOS_TRABADA, umbral: float = UMBRAL_SILENCIO) -> None:
        self.segundos = segundos
        self.umbral = umbral
        self.silencio = 0.0
        self._avisado = False

    def agregar(self, energia: float, segundos: float) -> bool:
        if energia >= self.umbral:
            self.silencio = 0.0
            self._avisado = False
            return False
        self.silencio += segundos
        if self.silencio >= self.segundos and not self._avisado:
            self._avisado = True
            return True
        return False


def configuracion() -> tuple[str, int]:
    """(endpoint de entrada que filtra AMD, dispositivo de procesamiento) según lo que guardó Adrenalin."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CLAVE) as clave:
            entrada = str(winreg.QueryValueEx(clave, "ANRAudioInputDevice")[0] or "")
            try:
                proceso = int(winreg.QueryValueEx(clave, "ANRAudioProcessingLocation")[0])
            except (OSError, ValueError):
                proceso = 0
    except OSError as error:
        raise SupresionNoDisponible("no encontré la configuración de la supresión de ruido de AMD.") from error
    if not entrada:
        raise SupresionNoDisponible("la supresión de ruido de AMD no tiene un micrófono elegido en Adrenalin.")
    return entrada, proceso


def _dll():
    if not os.path.isfile(DLL):
        raise SupresionNoDisponible("no está la supresión de ruido de AMD (falta ANR-bgproc-Lib.dll).")
    dll = ctypes.CDLL(DLL)
    dll.SetAudioNoiseSupressionState.argtypes = [ctypes.c_wchar_p, ctypes.c_bool]
    for nombre in ("SetAudioNoiseSupressionProcessingDevice", "StartAudioNoiseSupression",
                   "StopAudioNoiseSupression"):
        getattr(dll, nombre).argtypes = [ctypes.c_int]
    for nombre in ("SetAudioNoiseSupressionState", "SetAudioNoiseSupressionProcessingDevice",
                   "StartAudioNoiseSupression", "StopAudioNoiseSupression", "KillAudioNoiseSupressionProcess",
                   "StartAudioNoiseSupressionProcess"):
        getattr(dll, nombre).restype = ctypes.c_int
    return dll


def reiniciar(*, dll=None, config=None, esperar=time.sleep) -> None:
    """Apaga y prende la supresión como Adrenalin. -1 en cualquier paso = AMD no respondió."""
    dll = dll if dll is not None else _dll()
    entrada, proceso = config if config is not None else configuracion()
    logging.info("Supresión de ruido de AMD: la apago y la vuelvo a prender.")
    dll.SetAudioNoiseSupressionState(entrada, False)
    dll.StopAudioNoiseSupression(0)
    dll.SetAudioNoiseSupressionProcessingDevice(proceso)
    dll.KillAudioNoiseSupressionProcess()
    esperar(ESPERA_APAGADA)
    if dll.StartAudioNoiseSupressionProcess() < 0:
        raise RuntimeError("AMD no volvió a abrir el proceso de la supresión de ruido.")
    pasos = (
        ("elegir dónde se procesa", lambda: dll.SetAudioNoiseSupressionProcessingDevice(proceso)),
        ("prenderla", lambda: dll.StartAudioNoiseSupression(0)),
        ("activarla en el micrófono", lambda: dll.SetAudioNoiseSupressionState(entrada, True)),
    )
    for nombre, paso in pasos:
        if paso() < 0:
            raise RuntimeError(f"AMD no respondió al {nombre}.")


def _medidores() -> dict[str, object]:
    """Medidor de pico de cada micrófono conectado, por id de endpoint en minúsculas.

    2026-12-16: Jarvis se cerraba solo (access violation en _ctypes.pyd, 15/12 y dos veces el 16/12) unos
    segundos después de medir: ``cast`` hacía un segundo puntero COM sin AddRef y los dos llamaban a Release al
    liberarse. ``QueryInterface`` suma su propia referencia."""
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import AudioUtilities, IAudioMeterInformation

    coleccion = AudioUtilities.GetDeviceEnumerator().EnumAudioEndpoints(1, 1)  # eCapture, activos
    medidores = {}
    with warnings.catch_warnings():  # pycaw avisa de propiedades que el micrófono virtual de AMD no tiene
        warnings.simplefilter("ignore")
        for indice in range(coleccion.GetCount()):
            dispositivo = coleccion.Item(indice)
            medidor = dispositivo.Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None)
            medidores[str(dispositivo.GetId()).casefold()] = (
                AudioUtilities.CreateDevice(dispositivo).FriendlyName, medidor.QueryInterface(IAudioMeterInformation))
    return medidores


@contextlib.contextmanager
def _com():
    """COM iniciado en este hilo mientras se mide (los hilos de Jarvis no lo tienen); lo que se creó adentro
    tiene que liberarse antes de salir."""
    import comtypes

    try:
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        iniciado = True
    except OSError:  # el hilo ya tenía COM en otro modo: se usa ese
        iniciado = False
    try:
        yield
    finally:
        gc.collect()  # que ningún puntero COM de la medición quede vivo después de cerrar COM
        if iniciado:
            comtypes.CoUninitialize()


def _pico(medidor, segundos: float) -> float:
    pico = 0.0
    fin = time.monotonic() + segundos
    while time.monotonic() < fin:
        pico = max(pico, float(medidor.GetPeakValue()))
        time.sleep(0.05)
    return pico


def entrada_con_sonido(segundos: float = 1.5) -> bool | None:
    """¿El micrófono de los auriculares (antes del filtro de AMD) capta algo? None si no se pudo medir.
    Con el brazo levantado o los auriculares apagados también da 0: ahí no es la supresión."""
    entrada, _ = configuracion()
    with _com():
        medidor = _medidores().get(entrada.casefold())
        if medidor is None:
            return None
        resultado = _pico(medidor[1], segundos) > PICO_MINIMO
        del medidor
    return resultado


def microfono_amd_con_sonido(segundos: float = 1.5) -> bool:
    with _com():
        medidores = _medidores()
        resultado = next((_pico(medidor, segundos) > PICO_MINIMO for nombre, medidor in medidores.values()
                          if es_microfono_amd(nombre)), False)
        del medidores
    return resultado


def esperar_vuelta(maximo: float = ESPERA_VUELTA) -> bool:
    """Tras reiniciarla: ¿el micrófono de AMD vuelve a entregar sonido? (necesita que alguien lo esté
    grabando, la escucha de Jarvis, que se reabre sola al volver el micrófono)."""
    fin = time.monotonic() + maximo
    while time.monotonic() < fin:
        try:
            if microfono_amd_con_sonido():
                return True
        except Exception:
            logging.debug("No se pudo medir el micrófono de AMD.", exc_info=True)
        time.sleep(0.5)  # también si todavía no apareció el micrófono virtual
    return False


_ORDEN = re.compile(
    r"(?:jarvis )?(?:por favor )?"
    r"(?:reinicia\w*|resetea\w*|arregla\w*|destraba\w*|"
    r"apaga\w* y (?:volve\w* a )?(?:prende\w*|encende\w*|activa\w*))"
    r" (?:la )?(?:supresion|cancelacion|reduccion) de(?:l)? ruido(?: de (?:amd|adrenalin))?"
    r"(?: por favor)?")


def detectar(texto: str) -> tuple[str, dict] | None:
    """«Reiniciá la supresión de ruido», «apagá y prendé la supresión de ruido», «arreglá la supresión de
    ruido de AMD»."""
    sin_tildes = "".join(c for c in unicodedata.normalize("NFD", texto.casefold())
                         if unicodedata.category(c) != "Mn")
    consulta = " ".join(re.sub(r"[^\w\s]", " ", sin_tildes).split())
    if _ORDEN.fullmatch(consulta):
        return "restart_noise_suppression", {}
    return None
