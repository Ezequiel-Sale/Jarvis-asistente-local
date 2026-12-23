# SENTINEL (2026-12-03): copiado de la app de escritorio de cámaras (camera_state y config_manager.py, en
# ~/Documents/PROYECTOS/security-camera), que ya está probada con las GEOTEK. Si se cambia el protocolo, revisar
# también esa app y la del celular (PROTOCOLOS.md).
"""Estado de cada cámara y captura de video en segundo plano.

Este módulo no conoce Tkinter: la UI solo lee el estado y el último cuadro ya
preparado (redimensionado y en RGB) por el hilo de captura.
"""

import logging
import threading
import time
from dataclasses import dataclass, field
from enum import Enum

import cv2
import numpy as np

import jarvis_cam_ritmo

from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit
import os


RESTREAM_PORT = 8554  # el retransmisor de Frigate (jarvis_frigate): «/frente» y «/frente_sub»


def _rtsp_quality_urls(url):
    parts = urlsplit(url)
    if parts.hostname in ("127.0.0.1", "localhost") and parts.port == RESTREAM_PORT:
        base = parts.path.strip("/").removesuffix("_sub")
        return [urlunsplit(parts._replace(path=f"/{base}_sub")), urlunsplit(parts._replace(path=f"/{base}"))]
    if parts.path.rstrip("/").lower() != "/cam/realmonitor":
        return [url]

    query = parse_qsl(parts.query, keep_blank_values=True)
    if not any(key.lower() == "subtype" for key, _ in query):
        query.append(("subtype", "0"))

    urls = []
    for subtype in ("1", "0"):
        quality_query = [
            (key, subtype if key.lower() == "subtype" else value)
            for key, value in query
        ]
        urls.append(urlunsplit(parts._replace(query=urlencode(quality_query))))
    return list(dict.fromkeys(urls))


def _open_rtsp_stream(url, timeout_ms=10000):
    if f":{RESTREAM_PORT}/" in url:  # las GEOTEK por Frigate: llega a los golpes, se muestra parejo
        return jarvis_cam_ritmo.CapturaPareja(url, timeout_ms / 1000)
    os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"
    return cv2.VideoCapture(
        url,
        cv2.CAP_FFMPEG,
        [
            cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, timeout_ms,
            cv2.CAP_PROP_READ_TIMEOUT_MSEC, timeout_ms,
        ],
    )


def _strip_url_credentials(url):
    parts = urlsplit(url)
    if not parts.hostname or "@" not in parts.netloc:
        return url
    host = parts.netloc.rsplit("@", 1)[1]
    return urlunsplit(parts._replace(netloc=host))


def _with_url_credentials(url, user, password):
    parts = urlsplit(url)
    if not parts.hostname or "@" in parts.netloc or not user:
        return url
    userinfo = quote(user, safe="")
    if password:
        userinfo += ":" + quote(password, safe="")
    return urlunsplit(parts._replace(netloc=f"{userinfo}@{parts.netloc}"))


log = logging.getLogger(__name__)

BASE_RETRY_SECONDS = 1.0
MAX_RETRY_SECONDS = 30.0
OPEN_TIMEOUT_MS = 5000
BRIDGE_SECONDS = 0.2


class StreamPhase(Enum):
    CONNECTING = "connecting"
    LIVE = "live"
    RECONNECTING = "reconnecting"
    STOPPED = "stopped"


@dataclass
class AudioState:
    listening: bool = False
    status: str = "Audio desactivado"
    volume: int = 70


@dataclass
class TalkState:
    status: str = "Transmisión de voz desactivada."
    connecting: bool = False
    active: bool = False
    stopping: bool = False


@dataclass
class PtzState:
    direction: str = "Centro"
    status: str = "Mantén pulsada una dirección"


def quality_of(url):
    """'sub' / 'main' según el parámetro subtype de las URLs ICSee, o None."""
    lowered = url.lower()
    if f":{RESTREAM_PORT}/" in lowered:
        return "sub" if lowered.rstrip("/").endswith("_sub") else "main"
    if "subtype=1" in lowered:
        return "sub"
    if "subtype=0" in lowered:
        return "main"
    return None


def ordered_urls(url, prefer="sub"):
    """URLs a probar en orden: primero la calidad preferida y después la otra."""
    urls = _rtsp_quality_urls(url)  # [sub, main] para ICSee; [url] si no
    if prefer == "main":
        urls = list(reversed(urls))
    return urls


# Cómo mostrar el video de dos lentes, que la cámara manda apiladas.
LENS_MODES = {"both": "Apiladas", "side": "Lado a lado", "top": "Lente de arriba", "bottom": "Lente de abajo"}


def split_lenses(frame, lens):
    """Recorta o reacomoda las dos lentes apiladas. No toca videos de una sola lente."""
    height, width = frame.shape[:2]
    if lens == "both" or height < width * 0.9:
        return frame
    half = height // 2
    top, bottom = frame[:half], frame[half:half * 2]
    if lens == "top":
        return top
    if lens == "bottom":
        return bottom
    return np.hstack((top, bottom))


@dataclass
class _Frame:
    image: object = None  # ndarray RGB ya redimensionado
    frame_id: int = 0
    size: tuple = (0, 0)


class CaptureWorker:
    """Hilo que mantiene abierta la conexión RTSP de una cámara.

    - Prueba las URLs en orden (substream/main) y cae a la otra si falla.
    - Si fallan todas, reintenta con espera exponencial (1 s … 30 s).
    - Redimensiona al tamaño pedido por la UI y convierte a RGB fuera del
      hilo de Tkinter, para que la interfaz solo cree la imagen.
    """

    def __init__(self, url, label, prefer="sub"):
        self.label = label
        self._url = url
        self._prefer = prefer
        self._urls = ordered_urls(url, prefer)
        self._lock = threading.Lock()
        self._frame = _Frame()
        self._target_size = (0, 0)
        self._stop = threading.Event()
        self._restart = threading.Event()
        self._thread = None
        self.phase = StreamPhase.CONNECTING
        self.quality = None
        self.using_fallback = False
        self.retry_at = None  # time.monotonic() del próximo reintento
        self.still = None  # función que da la última imagen (JPEG) al instante, para no esperar en negro
        self.lens = "both"
        # Zoom digital de Jarvis (2026-12-14): (factor, centro x, centro y), el centro como fracción del cuadro
        # (ya separadas las lentes). Se recorta el cuadro original antes de escalar, para perder lo menos posible.
        self.zoom = (1.0, 0.5, 0.5)
        self.source_size = None  # (ancho, alto) del último cuadro, ya separadas las lentes

    # --- API para la UI -------------------------------------------------

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(
                target=self._run, name=f"Capture-{self.label}", daemon=True
            )
            self._thread.start()

    def stop(self):
        self._stop.set()
        self._restart.set()
        self.phase = StreamPhase.STOPPED

    def set_quality(self, prefer):
        """Cambia la calidad preferida ('sub' en grilla, 'main' maximizada)."""
        if prefer == self._prefer:
            return
        self._prefer = prefer
        self._urls = ordered_urls(self._url, prefer)
        self.retry_now()

    def retry_now(self):
        self._restart.set()

    def set_target_size(self, width, height):
        self._target_size = (max(0, int(width)), max(0, int(height)))

    def latest_frame(self):
        with self._lock:
            return self._frame.image, self._frame.frame_id

    @property
    def retry_in_seconds(self):
        if self.retry_at is None:
            return None
        return max(0, int(round(self.retry_at - time.monotonic())))

    # --- Hilo ------------------------------------------------------------

    def _run(self):
        attempt = 0
        while not self._stop.is_set():
            self._restart.clear()
            urls = list(self._urls)
            got_frames = False
            for index, url in enumerate(urls):
                if self._stop.is_set() or self._restart.is_set():
                    break
                self.phase = StreamPhase.CONNECTING
                self.quality = quality_of(url)
                self.using_fallback = index > 0
                got_frames = self._play(url) or got_frames
                if got_frames:
                    # El stream andaba y se cortó: volver a empezar por la preferida.
                    break

            if self._stop.is_set():
                break
            if self._restart.is_set():
                attempt = 0
                continue
            if got_frames:
                attempt = 0
                delay = BASE_RETRY_SECONDS
            else:
                delay = min(MAX_RETRY_SECONDS, BASE_RETRY_SECONDS * 2 ** attempt)
                attempt += 1
            self.phase = StreamPhase.RECONNECTING
            self.retry_at = time.monotonic() + delay
            log.info("%s: sin señal, reintento en %.0f s", self.label, delay)
            self._restart.wait(delay)
            self.retry_at = None

    def _play(self, url):
        """Reproduce `url` hasta que falle. Devuelve True si llegó a mostrar video."""
        cap = None
        got_frames = False
        opened = threading.Event()
        try:
            if self.still is not None:
                threading.Thread(target=self._bridge, args=(opened,), name=f"Bridge-{self.label}", daemon=True).start()
            cap = _open_rtsp_stream(url, timeout_ms=OPEN_TIMEOUT_MS)
            if not cap.isOpened():
                log.info("%s: no se pudo abrir %s", self.label, self.quality or "stream")
                return False
            while not self._stop.is_set() and not self._restart.is_set():
                ok, frame = cap.read()
                if not ok or frame is None or frame.size == 0:
                    if got_frames:
                        log.info("%s: stream interrumpido", self.label)
                    return got_frames
                opened.set()
                self._publish(frame)
                if not got_frames:
                    got_frames = True
                    self.phase = StreamPhase.LIVE
                    log.info("%s: en vivo (%s)", self.label, self.quality or "stream")
        except Exception:
            log.exception("%s: error de captura", self.label)
        finally:
            opened.set()
            if cap is not None:
                cap.release()
        return got_frames

    def _bridge(self, opened):
        """Mientras se abre el video (4–6 s: hay que esperar el próximo cuadro completo de la cámara), muestra la
        última imagen que ya tiene Frigate, unas 5 por segundo (2026-12-23)."""
        last = None
        while not (opened.is_set() or self._stop.is_set()):
            try:
                data = self.still()
                if data and data != last:
                    last = data
                    frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
                    if frame is not None and not opened.is_set():
                        self._publish(frame)
            except Exception as error:
                log.debug("%s: sin imagen inmediata (%s)", self.label, error)
            opened.wait(BRIDGE_SECONDS)

    def _publish(self, frame):
        frame = split_lenses(frame, self.lens)
        self.source_size = (frame.shape[1], frame.shape[0])
        frame = zoom_frame(frame, *self.zoom)
        width, height = self._target_size
        if width >= 2 and height >= 2:
            frame = fit_frame(frame, width, height)
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        with self._lock:
            self._frame = _Frame(rgb, self._frame.frame_id + 1, (width, height))


def zoom_center(factor, cx, cy):
    """El centro más cercano a (cx, cy) con el que el recorte de un zoom ``factor`` no se sale del cuadro."""
    if factor <= 1:
        return 0.5, 0.5
    half = 0.5 / factor
    return min(max(cx, half), 1 - half), min(max(cy, half), 1 - half)


def zoom_frame(frame, factor, cx, cy):
    """El pedazo del cuadro que se ve con un zoom ``factor`` centrado en (cx, cy) (fracciones del cuadro)."""
    if factor <= 1:
        return frame
    height, width = frame.shape[:2]
    crop_width, crop_height = max(1, round(width / factor)), max(1, round(height / factor))
    cx, cy = zoom_center(factor, cx, cy)
    left = min(max(0, round(cx * width - crop_width / 2)), width - crop_width)
    top = min(max(0, round(cy * height - crop_height / 2)), height - crop_height)
    return frame[top:top + crop_height, left:left + crop_width]


def fit_frame(frame, width, height):
    """Escala manteniendo proporción y rellena con negro hasta width×height."""
    source_height, source_width = frame.shape[:2]
    scale = min(width / source_width, height / source_height)
    resized_width = max(1, round(source_width * scale))
    resized_height = max(1, round(source_height * scale))
    interpolation = cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
    resized = cv2.resize(frame, (resized_width, resized_height), interpolation=interpolation)
    left = (width - resized_width) // 2
    top = (height - resized_height) // 2
    return cv2.copyMakeBorder(
        resized,
        top,
        height - resized_height - top,
        left,
        width - resized_width - left,
        cv2.BORDER_CONSTANT,
        value=(0, 0, 0),
    )


@dataclass
class TalkCoordinator:
    """Una sola cámara puede transmitir voz a la vez (equivale a TalkContext del móvil).

    Trabaja con objetos que tengan `talk` (TalkState), `audio` (AudioState),
    `audio_player` y `talk_session`.
    """

    lock: threading.Lock = field(default_factory=threading.Lock)
    owner: object = None
    session: object = None  # sesión activa: voz o sirena

    def toggle(self, tile, all_tiles, session=None):
        with self.lock:
            if self.owner is tile:
                if tile.talk.stopping:
                    return
                tile.talk.stopping = True
                tile.talk.status = "Deteniendo transmisión…"
                self.session.stop()
                return
            if self.owner is not None:
                tile.talk.status = "Detén la transmisión activa antes de cambiar de cámara."
                return
            self.owner = tile
            self.session = session or tile.talk_session
            active_session = self.session
            tile.talk.connecting = True
            tile.talk.status = "Conectando con la cámara…"

        # Evitar eco: dejar de escuchar todas las cámaras.
        for other in all_tiles:
            other.audio_player.stop()
            other.audio.listening = False
            other.audio.status = "Audio detenido."
        try:
            active_session.start()
        except RuntimeError as exc:
            self.set_status(tile, f"Talkback no disponible: {exc}")

    def start(self, tile, all_tiles):
        """Para pulsar-para-hablar: solo inicia si nadie transmite."""
        with self.lock:
            busy = self.owner is not None
        if not busy:
            self.toggle(tile, all_tiles)

    def stop(self, tile):
        with self.lock:
            if self.owner is not tile or tile.talk.stopping:
                return
            tile.talk.stopping = True
            tile.talk.status = "Deteniendo transmisión…"
            active_session = self.session
        active_session.stop()

    def set_status(self, tile, status):
        """Callback de CameraTalkSession (desde su hilo)."""
        with self.lock:
            tile.talk.status = status
            tile.talk.connecting = status.startswith("Conectando")
            tile.talk.active = status.startswith("Transmitiendo")
            if not tile.talk.connecting and not tile.talk.active:
                tile.talk.stopping = False
                if self.owner is tile:
                    self.owner = None
                    self.session = None
