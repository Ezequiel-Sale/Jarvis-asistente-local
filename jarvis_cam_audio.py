# SENTINEL (2026-12-03): copiado de la app de escritorio de cámaras (audio_player.py, en
# ~/Documents/PROYECTOS/security-camera), que ya está probada con las GEOTEK. Si se cambia el protocolo, revisar
# también esa app y la del celular (PROTOCOLOS.md).
import queue
import threading

import av
import numpy as np
import sounddevice as sd


SAMPLE_RATE = 48000
CHANNELS = 2
BLOCK_SIZE = 960
AUDIO_QUEUE_BLOCKS = 20


class CameraAudioPlayer:
    def __init__(self, stream_url, status_callback):
        self.stream_url = stream_url
        self.status_callback = status_callback
        self.volume = 0.7
        self._lock = threading.Lock()
        self._generation = 0
        self._stop_event = threading.Event()
        self._thread = None

    def set_volume(self, volume):
        with self._lock:
            self.volume = max(0.0, min(1.0, float(volume)))

    def start(self):
        with self._lock:
            previous_thread = self._thread
            previous_stop_event = self._stop_event
            previous_stop_event.set()

            self._generation += 1
            generation = self._generation
            stop_event = threading.Event()
            self._stop_event = stop_event
            self._thread = threading.Thread(
                target=self._wait_and_play,
                args=(previous_thread, stop_event, generation),
                daemon=True,
            )
            self._thread.start()

    def stop(self):
        with self._lock:
            self._stop_event.set()

    def close(self):
        self.stop()

    def _wait_and_play(self, previous_thread, stop_event, generation):
        if previous_thread is not None and previous_thread.is_alive():
            previous_thread.join(timeout=5)

        if stop_event.is_set():
            return
        self._play(stop_event, generation)

    def _play(self, stop_event, generation):
        audio_queue = queue.Queue(maxsize=AUDIO_QUEUE_BLOCKS)
        pending_audio = {"frames": None, "offset": 0}
        container = None
        terminal_status = None
        try:
            self._set_status(generation, "Conectando audio...")
            container = av.open(
                self.stream_url,
                mode="r",
                timeout=(5.0, 2.0),
                options={
                    "rtsp_transport": "tcp",
                    "fflags": "nobuffer",
                    "flags": "low_delay",
                },
            )
            if stop_event.is_set():
                return
            audio_streams = container.streams.audio
            if not audio_streams:
                terminal_status = "Este stream no ofrece audio."
                self._set_status(generation, terminal_status)
                return

            audio_stream = audio_streams[0]
            audio_stream.thread_type = "AUTO"
            output_info = sd.query_devices(kind="output")
            output_channels = min(CHANNELS, output_info["max_output_channels"])
            if output_channels < 1:
                raise RuntimeError("No hay una salida de audio disponible.")
            resampler = av.AudioResampler(
                format="flt",
                layout="stereo" if output_channels == 2 else "mono",
                rate=SAMPLE_RATE,
            )

            def output_callback(outdata, frames, _time_info, _status):
                outdata.fill(0)
                if stop_event.is_set():
                    raise sd.CallbackStop

                written = 0
                while written < frames:
                    buffered = pending_audio["frames"]
                    offset = pending_audio["offset"]
                    if buffered is None or offset >= len(buffered):
                        try:
                            buffered = audio_queue.get_nowait()
                        except queue.Empty:
                            break
                        pending_audio["frames"] = buffered
                        pending_audio["offset"] = 0
                        offset = 0

                    count = min(frames - written, len(buffered) - offset)
                    outdata[written:written + count] = buffered[offset:offset + count]
                    pending_audio["offset"] += count
                    written += count

                with self._lock:
                    volume = self.volume
                outdata *= volume

            with sd.OutputStream(
                samplerate=SAMPLE_RATE,
                channels=output_channels,
                dtype="float32",
                blocksize=BLOCK_SIZE,
                callback=output_callback,
            ):
                self._set_status(generation, "Escuchando cámara")
                for packet in container.demux(audio_stream):
                    if stop_event.is_set():
                        break
                    for audio_frame in packet.decode():
                        for resampled_frame in resampler.resample(audio_frame):
                            samples = resampled_frame.to_ndarray()
                            samples = np.ascontiguousarray(
                                samples.reshape(-1, output_channels),
                                dtype=np.float32,
                            )
                            if not samples.size:
                                continue
                            try:
                                audio_queue.put_nowait(samples)
                            except queue.Full:
                                try:
                                    audio_queue.get_nowait()
                                except queue.Empty:
                                    pass
                                audio_queue.put_nowait(samples)
        except Exception as exc:
            if not stop_event.is_set():
                if isinstance(exc, av.error.FFmpegError):
                    terminal_status = (
                        f"No se pudo recibir audio RTSP ({type(exc).__name__})."
                    )
                else:
                    terminal_status = f"Audio no disponible ({type(exc).__name__})."
                self._set_status(generation, terminal_status)
        finally:
            if container is not None:
                container.close()
            if not stop_event.is_set() and terminal_status is None:
                self._set_status(generation, "Audio detenido.")

    def _set_status(self, generation, status):
        with self._lock:
            if generation != self._generation:
                return
        self.status_callback(status)
