# SENTINEL (2026-12-03): copiado de la app de escritorio de cámaras (camera_controls.py, en
# ~/Documents/PROYECTOS/security-camera), que ya está probada con las GEOTEK. Si se cambia el protocolo, revisar
# también esa app y la del celular (PROTOCOLOS.md).
"""Disuasión: luz blanca (Camera.WhiteLight) y sirena por el parlante de la cámara.

Los comandos de alarma probados no hicieron sonar nada (OPNetAlarm: Ret 102;
Alarm.AlarmOut manual: aceptado pero sin sonido), así que la sirena se genera acá
y se transmite por el canal de voz DVRIP, el mismo del talkback.
"""

import logging
import math
import socket
import threading
import time

import numpy as np

from jarvis_cam_dvrip import PACKET_SAMPLES, PORT, SAMPLE_RATE, CameraTalkSession, _encode_alaw
from jarvis_cam_archivos import DvripClient
from jarvis_cam_ptz import PtzPresetClient


log = logging.getLogger(__name__)

LIGHT_CONFIG = "Camera.WhiteLight"
LIGHT_ON_MODE = "KeepOpen"
DEFAULT_LIGHT_MODE = "Intelligent"
SIREN_SECONDS = 10
PACKET_SECONDS = PACKET_SAMPLES / SAMPLE_RATE


class SirenGenerator:
    """Sirena de tono ondulante (450–1350 Hz), en paquetes G.711 A-law."""

    def __init__(self):
        self._sample = 0
        self._phase = 0.0

    def next_samples(self):
        samples = np.zeros(PACKET_SAMPLES, dtype=np.int16)
        for index in range(PACKET_SAMPLES):
            seconds = self._sample / SAMPLE_RATE
            frequency = 900 + 450 * math.sin(2 * math.pi * seconds / 1.6)
            self._phase = (self._phase + 2 * math.pi * frequency / SAMPLE_RATE) % (2 * math.pi)
            samples[index] = int(max(-1.0, min(1.0, math.sin(self._phase) * 1.6)) * 26000)
            self._sample += 1
        return samples

    def next_packet(self):
        return _encode_alaw(self.next_samples())


class CameraSirenSession(CameraTalkSession):
    """Sesión de voz que transmite la sirena en lugar del micrófono."""

    def __init__(self, host, username, password, status_callback, seconds=SIREN_SECONDS):
        super().__init__(host, username, password, status_callback)
        self.seconds = seconds

    def _run(self):
        connection = None
        failure = None
        try:
            self.status_callback("Conectando sirena…")
            connection = socket.create_connection((self.host, PORT), timeout=5.0)
            connection.settimeout(8.0)
            with self._lock:
                self._socket = connection
            if self._stop_event.is_set():
                return
            self._login(connection)
            self._claim_talk_channel(connection)
            self._start_talk(connection)
            self.status_callback("Transmitiendo sirena…")

            generator = SirenGenerator()
            started = time.monotonic()
            sent = 0
            while not self._stop_event.is_set() and sent * PACKET_SECONDS < self.seconds:
                self._send_audio_packet(connection, generator.next_packet())
                sent += 1
                # Mantener el ritmo real: la cámara no acumula audio.
                self._stop_event.wait(max(0.0, started + sent * PACKET_SECONDS - time.monotonic()))
        except Exception as exc:
            if not self._stop_event.is_set():
                failure = str(exc) or type(exc).__name__
        finally:
            if connection is not None:
                with self._lock:
                    talk_started = self._talk_started
                if talk_started:
                    try:
                        self._send_stop(connection)
                    except OSError:
                        pass
                try:
                    connection.close()
                except OSError:
                    pass
            with self._lock:
                self._socket = None
                self._talk_started = False
            self.status_callback(f"Sirena no disponible: {failure}" if failure else "Sirena detenida.")


class PresetManager:
    """Operaciones de posiciones PTZ en segundo plano; la UI lee su estado."""

    def __init__(self, camera):
        self.client = PtzPresetClient(camera)
        self.presets = []
        self.busy = False
        self.status = ""
        self._lock = threading.Lock()
        self._tour_stop = None

    @property
    def touring(self):
        return self._tour_stop is not None and not self._tour_stop.is_set()

    def start_tour(self, seconds):
        """Crucero desde la app: recorre las posiciones guardadas mientras siga abierta.

        La cámara acepta un recorrido ONVIF pero no guarda sus posiciones, por eso
        lo maneja la app.
        """
        presets = list(self.presets)
        if len(presets) < 2 or self.touring:
            return
        stop = threading.Event()
        self._tour_stop = stop

        def loop():
            index = 0
            while not stop.is_set():
                token, name = presets[index % len(presets)]
                self.status = f"Crucero: {name} ({index % len(presets) + 1}/{len(presets)})"
                try:
                    self.client.goto(token)
                except Exception as exc:
                    self.status = f"Crucero detenido: {exc or type(exc).__name__}"
                    stop.set()
                    break
                index += 1
                stop.wait(max(5, seconds))
            if self.status.startswith("Crucero:"):
                self.status = "Crucero detenido"

        threading.Thread(target=loop, name="PtzTour", daemon=True).start()

    def stop_tour(self):
        if self._tour_stop is not None:
            self._tour_stop.set()

    def _run(self, working, done, action):
        with self._lock:
            if self.busy:
                return
            self.busy = True
        self.status = working

        def target():
            try:
                action()
                self.presets = self.client.list()
                self.status = done
            except Exception as exc:
                log.warning("Posiciones PTZ: %s", exc)
                self.status = f"No se pudo: {exc or type(exc).__name__}"
            finally:
                self.busy = False

        threading.Thread(target=target, name="PtzPresets", daemon=True).start()

    def refresh(self):
        self._run("Cargando posiciones…", "", lambda: None)

    def save(self, name):
        self._run("Guardando posición…", f"Guardada: {name}", lambda: self.client.save(name))

    def goto(self, token, name):
        self._run(f"Yendo a {name}…", f"En camino a {name}", lambda: self.client.goto(token))

    def remove(self, token, name):
        self._run("Borrando posición…", f"Borrada: {name}", lambda: self.client.remove(token))


class WhiteLightController:
    """Prende/apaga la luz en un hilo; al apagar vuelve al modo que tenía la cámara."""

    def __init__(self, camera):
        self.camera = camera
        self.on = False
        self.busy = False
        self.error = None
        self._previous_mode = DEFAULT_LIGHT_MODE
        self._lock = threading.Lock()

    def _client(self):
        return DvripClient(self.camera["ip"], self.camera["user"], self.camera.get("pass", ""))

    def _begin(self):
        with self._lock:
            if self.busy:
                return False
            self.busy = True
            self.error = None
            return True

    def refresh(self):
        if self._begin():
            threading.Thread(target=self._read, name="WhiteLightRead", daemon=True).start()

    def toggle(self):
        if self._begin():
            threading.Thread(target=self._toggle, name="WhiteLightSet", daemon=True).start()

    def _read(self):
        try:
            with self._client() as client:
                mode = client.get_config(LIGHT_CONFIG).get("WorkMode")
            self.on = mode == LIGHT_ON_MODE
            if mode and not self.on:
                self._previous_mode = mode
        except Exception as exc:
            log.info("%s: no se pudo leer la luz: %s", self.camera["label"], exc)
        finally:
            self.busy = False

    def _toggle(self):
        try:
            with self._client() as client:
                config = client.get_config(LIGHT_CONFIG)
                mode = config.get("WorkMode")
                turn_on = mode != LIGHT_ON_MODE
                if turn_on and mode:
                    self._previous_mode = mode
                config["WorkMode"] = LIGHT_ON_MODE if turn_on else self._previous_mode
                client.set_config(LIGHT_CONFIG, config)
            self.on = turn_on
        except Exception as exc:
            log.warning("%s: no se pudo cambiar la luz: %s", self.camera["label"], exc)
            self.error = f"Luz: {exc or type(exc).__name__}"
        finally:
            self.busy = False
