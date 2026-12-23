"""Video de las cámaras a ritmo parejo (2026-12-23, pedido del usuario: «anda a saltos»).

Las GEOTEK mandan un cuadro completo cada ~4 s y ahí se frenan más de 1 s; después llega todo junto. No se pierde
nada: llega tarde. ``Ritmo`` guarda ``RETRASO`` segundos de video y lo entrega a la velocidad a la que en promedio
llega, un poco más lento si se está vaciando y un poco más rápido si se llena. No depende de la hora de cada cuadro,
así que sirve para el MJPEG del celular (que no la trae) y para los paquetes H.264 de la PC.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque

RETRASO = 2.0  # segundos guardados: tapa las pausas de 1,2 s de cada cuadro completo
MAXIMO = 6.0  # más que esto (celular con mala señal, PC ocupada) y se salta a lo nuevo
CUADROS_POR_SEGUNDO = 12.0  # el de las GEOTEK, hasta medir el real
VENTANA = 12.0  # segundos de llegadas con los que se mide: tres cuadros completos

log = logging.getLogger(__name__)


class Ritmo:
    """Una cola entre el hilo que recibe (``poner``) y el que muestra (``sacar``)."""

    def __init__(self, retraso: float = RETRASO, maximo: float = MAXIMO) -> None:
        self.retraso, self.maximo = retraso, maximo
        self._cola: deque = deque()  # (cosa, ¿se puede empezar a ver desde acá?)
        self._llegadas: deque = deque()
        self._cambio = threading.Condition()
        self._fin = False
        self._andando = False
        self._proximo = 0.0
        self._nivel = retraso  # segundos guardados, suavizado: las llegadas a los golpes no cambian la velocidad

    def poner(self, cosa, corte: bool = True) -> None:
        """``corte``: se puede empezar a ver desde ``cosa`` (un JPEG siempre; en H.264, solo un cuadro completo)."""
        ahora = time.monotonic()
        with self._cambio:
            self._cola.append((cosa, corte))
            self._llegadas.append(ahora)
            while ahora - self._llegadas[0] > VENTANA:
                self._llegadas.popleft()
            if len(self._cola) > self.maximo * self._velocidad():
                self._saltar()
            self._cambio.notify_all()

    def terminar(self, descartar: bool = False) -> None:
        """No llega más: ``sacar`` entrega lo que queda (o nada, con ``descartar``) y después None."""
        with self._cambio:
            self._fin = True
            if descartar:
                self._cola.clear()
            self._cambio.notify_all()

    def listo(self) -> bool:
        """Ya hay ``retraso`` segundos guardados (o no va a llegar más)."""
        with self._cambio:
            return self._lleno()

    def sacar(self):
        """La próxima cosa, cuando toca mostrarla. None si terminó."""
        with self._cambio:
            while not self._lleno():
                self._cambio.wait(0.1)
            while True:
                if not self._cola:
                    if self._fin:
                        return None
                    self._cambio.wait()
                    continue
                falta = self._proximo - time.monotonic()
                if falta <= 0:
                    break
                self._cambio.wait(falta)
            ahora = time.monotonic()
            velocidad = self._velocidad()
            pausa = 1 / velocidad
            self._nivel += (len(self._cola) / velocidad - self._nivel) * min(1.0, pausa / 2)  # promedio de ~2 s
            pausa *= min(1.4, max(0.75, 1 + 0.5 * (self.retraso - self._nivel) / self.retraso))
            # Desde la hora prevista, para no sumar los atrasos de cada espera; si hubo una pausa, desde ahora.
            self._proximo = max(self._proximo, ahora - pausa) + pausa
            return self._cola.popleft()[0]

    def _lleno(self) -> bool:
        if not self._andando:
            self._andando = self._fin or bool(
                self._cola and time.monotonic() - self._llegadas[0] >= self.retraso)
        return self._andando

    def _velocidad(self) -> float:
        tiempo = self._llegadas[-1] - self._llegadas[0] if self._llegadas else 0
        if tiempo < 4:
            return CUADROS_POR_SEGUNDO
        return min(30.0, max(3.0, (len(self._llegadas) - 1) / tiempo))

    def _saltar(self) -> None:
        """Se acumuló demasiado: se tira lo más viejo hasta un lugar desde el que se pueda seguir."""
        desde = max(0, len(self._cola) - int(self.retraso * self._velocidad()))
        for i in range(desde, len(self._cola)):
            if self._cola[i][1]:
                for _ in range(i):
                    self._cola.popleft()
                self._nivel = self.retraso
                return


class CapturaPareja:
    """Como ``cv2.VideoCapture`` (``isOpened``, ``read`` y ``release``) para una dirección RTSP, a ritmo parejo.

    Se guardan los paquetes comprimidos, no las imágenes: 2 s del video principal sin comprimir serían 400 MB."""

    def __init__(self, url: str, espera: float = 5.0) -> None:
        import av

        self._ritmo = Ritmo()
        self._cerrar = threading.Event()
        self._imagenes: deque = deque()
        self._video = None
        try:
            self._entrada = av.open(url, timeout=(espera, espera), options={"rtsp_transport": "tcp"})
        except (av.error.FFmpegError, OSError) as error:
            log.debug("No se pudo abrir el video: %s", type(error).__name__)
            self._entrada = None
            return
        if not self._entrada.streams.video:
            self._entrada.close()
            self._entrada = None
            return
        self._video = self._entrada.streams.video[0]
        self._video.thread_type = "SLICE"  # por cuadros, el decodificador guardaría varios antes de dar el primero
        self._decodificador = self._video.codec_context
        threading.Thread(target=self._recibir, name="JarvisCamaraRitmo", daemon=True).start()

    def isOpened(self) -> bool:  # noqa: N802 (el nombre de OpenCV)
        return self._entrada is not None

    def _recibir(self) -> None:
        empezo = False
        try:
            for paquete in self._entrada.demux(self._video):
                if self._cerrar.is_set():
                    break
                empezo = empezo or paquete.is_keyframe
                if paquete.size and empezo:
                    self._ritmo.poner(paquete, paquete.is_keyframe)
        except Exception as error:
            log.debug("El video se cortó: %s", type(error).__name__)
        finally:
            self._ritmo.terminar()
            self._entrada.close()  # acá y no en release: cerrarla mientras este hilo lee rompe el proceso

    def read(self):
        import av

        while not self._imagenes:
            paquete = self._ritmo.sacar()
            if paquete is None:
                return False, None
            try:
                self._imagenes.extend(self._decodificador.decode(paquete))
            except av.error.FFmpegError:
                continue  # un paquete roto: se sigue con el próximo
        return True, self._imagenes.popleft().to_ndarray(format="bgr24")

    def release(self) -> None:
        self._cerrar.set()
        self._ritmo.terminar(descartar=True)


def separar_jpeg(pendiente: bytearray) -> list[bytes]:
    """Los JPEG completos (de FFD8 a FFD9) que hay en un flujo MJPEG; los saca de ``pendiente``."""
    salen = []
    while (inicio := pendiente.find(b"\xff\xd8")) >= 0:
        fin = pendiente.find(b"\xff\xd9", inicio + 2)
        if fin < 0:
            break
        salen.append(bytes(pendiente[inicio:fin + 2]))
        del pendiente[:fin + 2]
    return salen
