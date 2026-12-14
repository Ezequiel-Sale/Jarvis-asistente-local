"""La IA fuera de la placa de video (2026-12-13).

Cuando la memoria de la placa se llena un momento (Frigate, la búsqueda de documentos, un video), Windows saca
parte del modelo de chat a la memoria compartida (la RAM) y no lo devuelve aunque después haya lugar. Medido ese
día: 4,7 GB del modelo afuera, el prompt a ~100 tokens/s en vez de ~1.100 (120 s una consulta) y la RAM al 97 %.
Recargarlo lo devuelve entero a la placa (8,2 GB adentro, 0,1 afuera).

``VigilanteVRAM`` mira cada pocos minutos cuánto del modelo quedó afuera (contadores «GPU Process Memory» de
Windows, por PDH) y, si es mucho y Jarvis está libre, lo recarga.
"""

from __future__ import annotations

import ctypes
import logging
import threading
import time
from collections.abc import Callable
from ctypes import wintypes

import requests

import jarvis_core as core

GB = 1024 ** 3
# Del modelo afuera de la placa. Recién cargado ya deja ~1,8 GB afuera y anda bien (medido 2026-12-13);
# lento eran 4,7 GB.
UMBRAL_COMPARTIDA = 3.0 * GB
INTERVALO = 120.0  # s entre revisiones
ESPERA_INICIAL = 180.0  # s: al arrancar el modelo puede estar cargándose
PAUSA_TRAS_RECARGA = 1800.0  # s: si vuelve a salir enseguida, no recargar en bucle

_PDH_FMT_LARGE = 0x00000400
_PDH_MORE_DATA = 0x800007D2


class _Valor(ctypes.Structure):
    _fields_ = [("CStatus", wintypes.DWORD), ("largeValue", ctypes.c_longlong)]


class _Item(ctypes.Structure):
    _fields_ = [("szName", ctypes.c_wchar_p), ("FmtValue", _Valor)]


def _leer_contador(ruta: str) -> dict[str, int]:
    """Instancia → valor de un contador con comodín de Windows (PDH, nombres en inglés)."""
    pdh = ctypes.WinDLL("pdh.dll")
    consulta, contador = wintypes.HANDLE(), wintypes.HANDLE()
    if pdh.PdhOpenQueryW(None, None, ctypes.byref(consulta)) != 0:
        return {}
    try:
        if pdh.PdhAddEnglishCounterW(consulta, ruta, None, ctypes.byref(contador)) != 0:
            return {}
        if pdh.PdhCollectQueryData(consulta) != 0:
            return {}
        tamano, cuantos = wintypes.DWORD(0), wintypes.DWORD(0)
        estado = pdh.PdhGetFormattedCounterArrayW(contador, _PDH_FMT_LARGE, ctypes.byref(tamano),
                                                  ctypes.byref(cuantos), None)
        if estado & 0xFFFFFFFF != _PDH_MORE_DATA:
            return {}
        memoria = ctypes.create_string_buffer(tamano.value)
        if pdh.PdhGetFormattedCounterArrayW(contador, _PDH_FMT_LARGE, ctypes.byref(tamano),
                                            ctypes.byref(cuantos), memoria) != 0:
            return {}
        items = ctypes.cast(memoria, ctypes.POINTER(_Item * cuantos.value)).contents
        return {item.szName: int(item.FmtValue.largeValue) for item in items}
    finally:
        pdh.PdhCloseQuery(consulta)


def memoria_gpu(pid: int) -> tuple[int, int]:
    """(dedicada, compartida) en bytes del proceso ``pid`` en la placa de video."""
    marca = f"pid_{pid}_"
    dedicada = sum(v for k, v in _leer_contador(r"\GPU Process Memory(*)\Dedicated Usage").items() if marca in k)
    compartida = sum(v for k, v in _leer_contador(r"\GPU Process Memory(*)\Shared Usage").items() if marca in k)
    return dedicada, compartida


def _archivos_del_modelo(modelo: str) -> list[str]:
    """Los archivos que carga Ollama para ``modelo`` (líneas FROM de su modelfile)."""
    respuesta = requests.post(core.LLM_URL.rsplit("/api/", 1)[0] + "/api/show", json={"model": modelo}, timeout=5)
    respuesta.raise_for_status()
    return [linea[5:].strip().casefold() for linea in respuesta.json().get("modelfile", "").splitlines()
            if linea.startswith("FROM ") and ("\\" in linea or "/" in linea)]


def pid_del_modelo(modelo: str) -> int | None:
    """El proceso ``llama-server`` que tiene cargado ``modelo``, o None."""
    import psutil

    archivos = _archivos_del_modelo(modelo)
    if not archivos:
        return None
    for proceso in psutil.process_iter(["name", "cmdline"]):
        if not (proceso.info.get("name") or "").casefold().startswith("llama-server"):
            continue
        linea = " ".join(proceso.info.get("cmdline") or []).casefold()
        if any(archivo in linea for archivo in archivos):
            return proceso.pid
    return None


def memoria_del_modelo(modelo: str | None = None) -> tuple[int, int] | None:
    """(dedicada, compartida) del modelo de chat; None si no está cargado o no se pudo leer."""
    try:
        pid = pid_del_modelo(modelo or core.MODEL_LLM)
        return memoria_gpu(pid) if pid is not None else None
    except Exception:
        logging.debug("No pude leer la memoria de video del modelo.", exc_info=True)
        return None


def recargar_modelo(modelo: str | None = None) -> bool:
    import jarvis_agent

    modelo = modelo or core.MODEL_LLM
    jarvis_agent.descargar_modelo([modelo])
    time.sleep(2)  # Windows libera la memoria del proceso que se cerró
    return jarvis_agent.precargar_modelo()


class VigilanteVRAM:
    """Recarga el modelo de chat si Windows sacó mucho de él a la memoria compartida y Jarvis está libre."""

    def __init__(
        self,
        libre: Callable[[], bool],
        *,
        modelo: str | None = None,
        leer: Callable[[str], tuple[int, int] | None] = memoria_del_modelo,
        recargar: Callable[[str], bool] = recargar_modelo,
        intervalo: float = INTERVALO,
        espera_inicial: float = ESPERA_INICIAL,
        reloj: Callable[[], float] = time.monotonic,
    ) -> None:
        self._libre, self._leer, self._recargar, self._reloj = libre, leer, recargar, reloj
        self._modelo = modelo or core.MODEL_LLM
        self._intervalo, self._espera_inicial = intervalo, espera_inicial
        self._no_antes_de = 0.0
        self._parar = threading.Event()
        self._hilo = threading.Thread(target=self._bucle, name="JarvisVRAM", daemon=True)

    def start(self) -> None:
        self._hilo.start()

    def stop(self) -> None:
        self._parar.set()

    def _bucle(self) -> None:
        if self._parar.wait(self._espera_inicial):
            return
        while not self._parar.is_set():
            try:
                self.revisar()
            except Exception:
                logging.exception("Falló la revisión de la memoria de video de la IA.")
            if self._parar.wait(self._intervalo):
                return

    def revisar(self) -> str | None:
        """Una revisión: «recargada» si recargó el modelo; None si no hizo nada."""
        if self._reloj() < self._no_antes_de or not self._libre():
            return None
        medida = self._leer(self._modelo)
        if medida is None:
            return None
        dedicada, compartida = medida
        if compartida < UMBRAL_COMPARTIDA:
            return None
        logging.warning("La IA quedó con %.1f GB fuera de la placa de video (%.1f GB adentro): la recargo.",
                        compartida / GB, dedicada / GB)
        self._no_antes_de = self._reloj() + PAUSA_TRAS_RECARGA
        if not self._recargar(self._modelo):
            logging.warning("No pude recargar la IA en la placa de video.")
            return None
        despues = self._leer(self._modelo)
        if despues is not None:
            logging.info("IA recargada: %.1f GB en la placa de video, %.1f GB afuera.",
                         despues[0] / GB, despues[1] / GB)
        return "recargada"
