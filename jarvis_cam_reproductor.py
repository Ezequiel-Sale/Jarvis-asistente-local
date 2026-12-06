"""Grabaciones de la SD como stream (SENTINEL, 2026-12-03, pedido del usuario).

La grabación se baja por DVRIP **a memoria** y se reproduce mientras llega: el contenedor XM se separa a
medida que entran los bytes (``LectorXm``), el video H.264 se decodifica cuadro a cuadro con PyAV al ritmo
de la cámara y el audio A-law sale por los parlantes. Nada se escribe en disco salvo que se pida
``guardar`` (pasa a MP4 sin recodificar el video). Sin Tkinter: la vista lee ``ultimo_cuadro`` y el estado.
"""

from __future__ import annotations

import logging
import queue
import struct
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

PRECARGA_SEGUNDOS = 1.0  # antes de empezar (y al quedarse sin cuadros) se junta esto
FPS_POR_DEFECTO = 12
AUDIO_ALAW = 0x0E
SALIDA_HZ = 48000  # el A-law viene a 8 kHz: se repite ×6 (muchas placas no abren 8 kHz)


@dataclass
class Cuadro:
    datos: bytes
    clave: bool  # I-frame: desde acá se puede empezar a decodificar


class LectorXm:
    """Separa el XM de a pedazos. ``agregar`` devuelve cuántos cuadros nuevos hay."""

    def __init__(self) -> None:
        self._pendiente = bytearray()
        self.cuadros: list[Cuadro] = []
        self.audio: list[tuple[int, bytes]] = []  # (índice del cuadro de video en que llegó, A-law)
        self.fps = 0

    def agregar(self, datos: bytes) -> int:
        antes = len(self.cuadros)
        b = self._pendiente
        b += datos
        pos = 0
        while pos + 8 <= len(b):
            if b[pos:pos + 3] != b"\x00\x00\x01" or b[pos + 3] not in (0xFC, 0xFD, 0xFA, 0xF9):
                siguiente = b.find(b"\x00\x00\x01", pos + 1)
                if siguiente < 0:
                    pos = max(pos, len(b) - 3)  # puede quedar un marcador partido al final
                    break
                pos = siguiente
                continue
            tipo = b[pos + 3]
            if tipo == 0xFC:
                if pos + 16 > len(b):
                    break
                largo, inicio = struct.unpack_from("<I", b, pos + 12)[0], pos + 16
            elif tipo == 0xFD:
                largo, inicio = struct.unpack_from("<I", b, pos + 4)[0], pos + 8
            else:
                largo, inicio = struct.unpack_from("<H", b, pos + 6)[0], pos + 8
            if inicio + largo > len(b):
                break  # el bloque todavía no llegó entero
            bloque = bytes(b[inicio:inicio + largo])
            if tipo == 0xFC:
                fps = b[pos + 5]
                if 0 < fps <= 60 and not self.fps:
                    self.fps = fps
                self.cuadros.append(Cuadro(bloque, True))
            elif tipo == 0xFD:
                self.cuadros.append(Cuadro(bloque, False))
            elif tipo == 0xFA and b[pos + 4] == AUDIO_ALAW:
                self.audio.append((len(self.cuadros), bloque))
            pos = inicio + largo
        del b[:pos]
        return len(self.cuadros) - antes


def clave_anterior(cuadros: list[Cuadro], indice: int) -> int:
    for i in range(min(indice, len(cuadros) - 1), -1, -1):
        if cuadros[i].clave:
            return i
    return 0


def formato_tiempo(segundos: float) -> str:
    segundos = max(0, int(segundos))
    return f"{segundos // 60:02d}:{segundos % 60:02d}"


class Reproductor:
    """Una grabación: la baja (``iniciar``), la reproduce y permite pausar, saltar y guardar."""

    def __init__(self, camara: dict, grabacion, *, cliente=None) -> None:
        self.camara = camara
        self.grabacion = grabacion
        self._cliente = cliente  # para los tests: fábrica de DvripClient
        self.lector = LectorXm()
        self._crudo = bytearray()
        self._lock = threading.Lock()
        self._parar = threading.Event()
        self._cambio = threading.Event()
        self.recibido = 0
        self.bajada_completa = False
        self.error: str | None = None
        self.pausado = False
        self.terminado = False
        self.esperando = True  # juntando cuadros
        self.posicion = 0  # índice del próximo cuadro a mostrar
        self._salto: int | None = None
        self.con_sonido = True
        self.tamano = (0, 0)
        self.lente = "both"
        self._cuadro = (None, 0)
        self._audio: queue.Queue = queue.Queue(maxsize=400)
        self._audio_hasta = 0  # bloques de audio ya enviados
        self._guardar_en: Path | None = None
        self.aviso = ""

    # --- API ---------------------------------------------------------------------------------------

    def iniciar(self) -> None:
        threading.Thread(target=self._bajar, name="JarvisGrabacionBajar", daemon=True).start()
        threading.Thread(target=self._reproducir, name="JarvisGrabacionVer", daemon=True).start()

    def cerrar(self) -> None:
        self._parar.set()
        self._cambio.set()

    def alternar_pausa(self) -> None:
        if self.terminado:
            self.saltar(0)
            self.pausado = False
        else:
            self.pausado = not self.pausado
        self._cambio.set()

    def saltar(self, fraccion_o_indice: float | int) -> None:
        """A un cuadro (int) o a una fracción del total (float); como mucho hasta lo ya bajado."""
        total = self.total_estimado()
        indice = int(fraccion_o_indice * total) if isinstance(fraccion_o_indice, float) else fraccion_o_indice
        indice = max(0, min(indice, len(self.lector.cuadros) - 1))
        self._salto = indice
        self.terminado = False
        self._cambio.set()

    def ultimo_cuadro(self):
        return self._cuadro

    @property
    def fps(self) -> int:
        return self.lector.fps or FPS_POR_DEFECTO

    def total_estimado(self) -> int:
        por_duracion = int(self.grabacion.duration_seconds * self.fps)
        return max(1, len(self.lector.cuadros), 0 if self.bajada_completa else por_duracion)

    def fraccion_bajada(self) -> float:
        if self.bajada_completa:
            return 1.0
        return min(1.0, self.recibido / max(1, self.grabacion.size_bytes))

    def fraccion_vista(self) -> float:
        return min(1.0, self.posicion / self.total_estimado())

    def tiempos(self) -> str:
        total = self.total_estimado() / self.fps if self.bajada_completa else self.grabacion.duration_seconds
        return f"{formato_tiempo(self.posicion / self.fps)} / {formato_tiempo(total)}"

    def guardar(self, destino: Path) -> str:
        """MP4 en ``destino``: ya, si terminó de bajar; si no, apenas termine."""
        if self.bajada_completa:
            threading.Thread(target=self._escribir_mp4, args=(destino,), daemon=True).start()
            return "Guardando…"
        self._guardar_en = destino
        return "Se guarda apenas termine de bajar."

    # --- Hilos ---------------------------------------------------------------------------------------

    def write(self, datos: bytes) -> int:  # salida de DvripClient.download
        with self._lock:
            self._crudo += datos
            self.recibido += len(datos)
            if self.lector.agregar(datos):
                self._cambio.set()
        return len(datos)

    def _bajar(self) -> None:
        import jarvis_cam_archivos

        fabrica = self._cliente or (lambda: jarvis_cam_archivos.DvripClient(
            self.camara["ip"], self.camara["user"], self.camara["pass"]))
        try:
            with fabrica() as cliente:
                cliente.download(self.grabacion, self, None, self._parar)
            self.bajada_completa = True
            log.info("Grabación bajada a memoria (%s KB).", len(self._crudo) // 1024)
            if self._guardar_en is not None:
                self._escribir_mp4(self._guardar_en)
        except jarvis_cam_archivos.DownloadCancelled:
            pass
        except Exception as exc:
            if not self._parar.is_set():
                log.warning("No se pudo bajar la grabación: %s", exc)
                self.error = f"No se pudo bajar: {exc}"
                self.bajada_completa = bool(self.lector.cuadros)  # se puede ver lo que llegó
        finally:
            self._cambio.set()

    def _escribir_mp4(self, destino: Path) -> None:
        import jarvis_cam_xm

        try:
            jarvis_cam_xm.xm_to_mp4(bytes(self._crudo), destino)
            self.aviso = f"Descargada en Vídeos\\Jarvis\\Cámaras: {destino.name}"
        except Exception as exc:
            destino.unlink(missing_ok=True)
            log.warning("No se pudo guardar la grabación: %s", exc)
            self.aviso = f"No se pudo guardar: {exc}"

    def _decodificador(self):
        import av

        return av.CodecContext.create("h264", "r")

    def _decodificar(self, codec, cuadro: Cuadro):
        imagen = None
        for paquete in codec.parse(cuadro.datos):
            for frame in codec.decode(paquete):
                imagen = frame
        return imagen

    def _publicar(self, frame) -> None:
        import cv2

        import jarvis_cam_video

        rgb = frame.to_ndarray(format="rgb24")
        rgb = jarvis_cam_video.split_lenses(rgb, self.lente)
        ancho, alto = self.tamano
        if ancho >= 2 and alto >= 2:
            fuente_alto, fuente_ancho = rgb.shape[:2]
            escala = min(ancho / fuente_ancho, alto / fuente_alto)
            rgb = cv2.resize(rgb, (max(1, round(fuente_ancho * escala)), max(1, round(fuente_alto * escala))),
                             interpolation=cv2.INTER_AREA if escala < 1 else cv2.INTER_LINEAR)
        self._cuadro = (rgb, self._cuadro[1] + 1)

    def _reproducir(self) -> None:
        codec = None
        inicio = 0.0  # time.monotonic() del cuadro ``base``
        base = 0
        salida = self._abrir_audio()
        try:
            while not self._parar.is_set():
                if self._salto is not None:
                    destino, self._salto = self._salto, None
                    codec = self._decodificador()
                    cuadros = self.lector.cuadros
                    for i in range(clave_anterior(cuadros, destino), destino):
                        self._decodificar(codec, cuadros[i])  # hasta el anterior, sin mostrar
                    self.posicion = destino
                    self._vaciar_audio(destino)
                    base, inicio = destino, time.monotonic()
                    if self.pausado:  # que se vea dónde quedó
                        if destino < len(cuadros) and (f := self._decodificar(codec, cuadros[destino])) is not None:
                            self._publicar(f)
                            self.posicion = destino + 1
                        continue
                disponibles = len(self.lector.cuadros)
                if self.pausado:
                    self._cambio.wait(0.1)
                    self._cambio.clear()
                    base, inicio = self.posicion, time.monotonic()
                    continue
                if self.posicion >= disponibles:
                    if self.bajada_completa:
                        self.terminado = self.pausado = True
                        self.esperando = False
                    else:
                        self.esperando = True
                    self._cambio.wait(0.1)
                    self._cambio.clear()
                    base, inicio = self.posicion, time.monotonic()
                    continue
                if self.esperando and not self.bajada_completa and \
                        disponibles - self.posicion < self.fps * PRECARGA_SEGUNDOS:
                    self._cambio.wait(0.1)
                    self._cambio.clear()
                    base, inicio = self.posicion, time.monotonic()
                    continue
                self.esperando = False
                if codec is None:
                    codec = self._decodificador()
                    if not self.lector.cuadros[self.posicion].clave:  # empezar en un I-frame
                        self._salto = self.posicion
                        continue
                frame = self._decodificar(codec, self.lector.cuadros[self.posicion])
                if frame is not None:
                    self._publicar(frame)
                self._mandar_audio(self.posicion)
                self.posicion += 1
                espera = inicio + (self.posicion - base) / self.fps - time.monotonic()
                if espera > 0:
                    self._cambio.wait(espera)
                    self._cambio.clear()
                elif espera < -1.0:  # muy atrasado (decodificar es lento): no acumular
                    base, inicio = self.posicion, time.monotonic()
        except Exception:
            log.exception("Error al reproducir la grabación.")
            self.error = "No se pudo reproducir la grabación."
        finally:
            if salida is not None:
                try:
                    salida.stop()
                    salida.close()
                except Exception:
                    pass

    # --- Audio ---------------------------------------------------------------------------------------

    def _abrir_audio(self):
        try:
            import sounddevice as sd
        except Exception:
            return None
        pendiente = {"datos": np.zeros(0, dtype=np.float32)}

        def llenar(salida, cuadros, _tiempo, _estado):
            salida.fill(0)
            escrito = 0
            while escrito < cuadros:
                datos = pendiente["datos"]
                if not datos.size:
                    try:
                        datos = self._audio.get_nowait()
                    except queue.Empty:
                        break
                n = min(cuadros - escrito, datos.size)
                salida[escrito:escrito + n, 0] = datos[:n]
                pendiente["datos"] = datos[n:]
                escrito += n

        try:
            salida = sd.OutputStream(samplerate=SALIDA_HZ, channels=1, dtype="float32", blocksize=960,
                                     callback=llenar)
            salida.start()
            return salida
        except Exception:
            log.info("La grabación se reproduce sin sonido (no se pudo abrir la salida de audio).", exc_info=True)
            return None

    def _mandar_audio(self, indice: int) -> None:
        import jarvis_cam_xm

        bloques = self.lector.audio
        while self._audio_hasta < len(bloques) and bloques[self._audio_hasta][0] <= indice:
            _cuadro, alaw = bloques[self._audio_hasta]
            self._audio_hasta += 1
            if not self.con_sonido:
                continue
            pcm = jarvis_cam_xm.decode_alaw(alaw).astype(np.float32) / 32768.0
            try:
                self._audio.put_nowait(np.repeat(pcm, SALIDA_HZ // 8000))
            except queue.Full:
                pass

    def _vaciar_audio(self, indice: int) -> None:
        while True:
            try:
                self._audio.get_nowait()
            except queue.Empty:
                break
        bloques = self.lector.audio
        self._audio_hasta = next((i for i, (c, _a) in enumerate(bloques) if c >= indice), len(bloques))



class ReproductorClip(Reproductor):
    """Un clip de un evento de Frigate (MP4 con H.264 y AAC) con los mismos controles que las grabaciones de la
    SD (2026-12-06, pedido del usuario: los clips también en Jarvis, en streaming y con descarga). El clip se baja
    a memoria (desde Frigate en la PC: menos de un segundo) y se reproduce con PyAV; «DESCARGAR» guarda el MP4
    original, en alta."""

    def __init__(self, camara: dict, evento: dict, *, bajar=None) -> None:
        super().__init__(camara, evento)
        self.evento = evento
        self._bajar_clip = bajar
        self._datos: bytes | None = None
        self.duracion = 0.0
        self.segundo = 0.0
        self._salto_s: float | None = None

    # --- API (la misma que Reproductor) ------------------------------------------------------------

    def saltar(self, fraccion_o_indice: float | int) -> None:
        fraccion = float(fraccion_o_indice) if isinstance(fraccion_o_indice, float) else 0.0
        self._salto_s = max(0.0, min(1.0, fraccion)) * self.duracion
        self.terminado = False
        self._cambio.set()

    def total_estimado(self) -> int:
        return max(1, round(self.duracion * self.fps))

    def fraccion_bajada(self) -> float:
        return 1.0 if self._datos is not None else 0.0

    def fraccion_vista(self) -> float:
        return min(1.0, self.segundo / self.duracion) if self.duracion else 0.0

    def tiempos(self) -> str:
        return f"{formato_tiempo(self.segundo)} / {formato_tiempo(self.duracion)}"

    def guardar(self, destino: Path) -> str:
        if self._datos is None:
            return "Todavía se está bajando el clip."
        try:
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_bytes(self._datos)
            return f"Descargado en Vídeos\\Jarvis\\Cámaras: {destino.name}"
        except OSError as exc:
            return f"No se pudo guardar: {exc}"

    # --- Hilos ---------------------------------------------------------------------------------------

    def _bajar(self) -> None:
        import io

        import av

        try:
            bajar = self._bajar_clip
            if bajar is None:
                import jarvis_frigate

                bajar = jarvis_frigate.clip_evento
            datos = bajar(str(self.evento["id"]))
            with av.open(io.BytesIO(datos)) as contenedor:
                video = contenedor.streams.video[0]
                if video.duration and video.time_base:
                    self.duracion = float(video.duration * video.time_base)
                elif contenedor.duration:
                    self.duracion = contenedor.duration / 1_000_000
            self._datos = datos
            self.bajada_completa = True
            log.info("Clip de Frigate bajado a memoria (%s KB, %.1f s).", len(datos) // 1024, self.duracion)
        except Exception as exc:
            if not self._parar.is_set():
                log.warning("No se pudo bajar el clip: %s", exc)
                self.error = f"No se pudo bajar el clip: {exc}"
        finally:
            self._cambio.set()

    def _reproducir(self) -> None:
        import io

        import av

        while self._datos is None and not self._parar.is_set() and self.error is None:
            self._cambio.wait(0.1)
            self._cambio.clear()
        if self._datos is None:
            return
        salida = self._abrir_audio()
        try:
            with av.open(io.BytesIO(self._datos)) as contenedor:
                video = contenedor.streams.video[0]
                sonidos = contenedor.streams.audio
                audio = sonidos[0] if sonidos else None
                remuestreo = av.AudioResampler(format="flt", layout="mono", rate=SALIDA_HZ) if audio else None
                self.esperando = False
                while not self._parar.is_set():
                    desde = self._salto_s or 0.0
                    self._salto_s = None
                    contenedor.seek(int(desde / video.time_base), stream=video, backward=True, any_frame=False)
                    self._vaciar_audio_clip()
                    inicio, base = time.monotonic(), desde
                    mostrar_al_llegar = self.pausado  # tras saltar en pausa, que se vea dónde quedó
                    for paquete in contenedor.demux(*(s for s in (video, audio) if s is not None)):
                        if self._parar.is_set() or self._salto_s is not None:
                            break
                        for frame in paquete.decode():
                            if frame.pts is None:
                                continue
                            segundo = float(frame.pts * frame.time_base)
                            if paquete.stream is audio:
                                if self.con_sonido and segundo >= desde and remuestreo is not None:
                                    for pcm in remuestreo.resample(frame):
                                        try:
                                            self._audio.put_nowait(pcm.to_ndarray().reshape(-1).astype(np.float32))
                                        except queue.Full:
                                            pass
                                continue
                            if segundo < desde:
                                continue  # desde el I-frame anterior hasta el punto pedido, sin mostrar
                            while self.pausado and not self._parar.is_set() and self._salto_s is None \
                                    and not mostrar_al_llegar:
                                self._cambio.wait(0.1)
                                self._cambio.clear()
                                inicio, base = time.monotonic(), segundo
                            if self._parar.is_set() or self._salto_s is not None:
                                break
                            espera = inicio + (segundo - base) - time.monotonic()
                            if espera > 0 and not mostrar_al_llegar:
                                self._cambio.wait(espera)
                                self._cambio.clear()
                            elif espera < -1.0:  # atrasado: no acumular
                                inicio, base = time.monotonic(), segundo
                            self._publicar(frame)
                            self.segundo = segundo
                            mostrar_al_llegar = False
                    if self._parar.is_set():
                        break
                    if self._salto_s is None:  # terminó: espera «ver de nuevo» o un salto
                        self.segundo = self.duracion or self.segundo
                        self.terminado = self.pausado = True
                        while self._salto_s is None and not self._parar.is_set():
                            self._cambio.wait(0.2)
                            self._cambio.clear()
        except Exception:
            log.exception("Error al reproducir el clip.")
            self.error = "No se pudo reproducir el clip."
        finally:
            if salida is not None:
                try:
                    salida.stop()
                    salida.close()
                except Exception:
                    pass

    def _vaciar_audio_clip(self) -> None:
        while True:
            try:
                self._audio.get_nowait()
            except queue.Empty:
                break
