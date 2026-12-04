# SENTINEL (2026-12-03): copiado de la app de escritorio de cámaras (camera_talk.py, en
# ~/Documents/PROYECTOS/security-camera), que ya está probada con las GEOTEK. Si se cambia el protocolo, revisar
# también esa app y la del celular (PROTOCOLOS.md).
import hashlib
import json
import queue
import socket
import struct
import threading

import numpy as np
import sounddevice as sd


PORT = 34567
SAMPLE_RATE = 8000
PACKET_SAMPLES = 320
HEADER_SIZE = 20
MEDIA_HEADER_SIZE = 8
MAX_REPLY_SIZE = 1_048_576
MAX_UNEXPECTED_FRAMES = 5
CMD_LOGIN = 1000
CMD_ALARM_INFO = 1504
CMD_TALK_START = 1430
CMD_TALK_DATA = 1432
CMD_TALK_CLAIM = 1434
RET_OK = 100
SEGMENT_ENDS = (0x1F, 0x3F, 0x7F, 0xFF, 0x1FF, 0x3FF, 0x7FF, 0xFFF)
ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


def _sofia_hash(password):
    digest = hashlib.md5(password.encode("utf-8")).digest()
    return "".join(
        ALPHABET[(digest[index] + digest[index + 1]) % len(ALPHABET)]
        for index in range(0, len(digest), 2)
    )


def _encode_alaw_sample(sample):
    value = int(sample)
    if value >= 0:
        mask = 0xD5
    else:
        mask = 0x55
        value = -value - 1

    value = min(value >> 3, 0xFFF)
    segment = 0
    while segment < len(SEGMENT_ENDS) and value > SEGMENT_ENDS[segment]:
        segment += 1
    if segment >= len(SEGMENT_ENDS):
        encoded = 0x7F
    else:
        quantized = value >> 1 if segment < 2 else value >> segment
        encoded = (segment << 4) | (quantized & 0x0F)
    return encoded ^ mask


def _encode_alaw(samples):
    return bytes(_encode_alaw_sample(sample) for sample in samples)


def _pack_frame(session_id, sequence, command, payload):
    header = bytearray(HEADER_SIZE)
    header[0] = 0xFF
    struct.pack_into("<I", header, 4, session_id & 0xFFFFFFFF)
    struct.pack_into("<I", header, 8, sequence & 0xFFFFFFFF)
    struct.pack_into("<H", header, 14, command)
    struct.pack_into("<I", header, 16, len(payload))
    return bytes(header) + payload


def _recv_exactly(connection, size):
    data = bytearray()
    while len(data) < size:
        chunk = connection.recv(size - len(data))
        if not chunk:
            raise ConnectionError("La cámara cerró la conexión DVRIP.")
        data.extend(chunk)
    return bytes(data)


def list_input_devices():
    devices = sd.query_devices()
    host_apis = sd.query_hostapis()
    inputs = []
    default_input = sd.default.device[0]
    for index, device in enumerate(devices):
        if device["max_input_channels"] < 1:
            continue
        host_api = host_apis[device["hostapi"]]["name"]
        inputs.append(
            {
                "index": index,
                "name": device["name"],
                "host_api": host_api,
                "sample_rate": int(round(device["default_samplerate"])),
            }
        )

    if not inputs:
        return []

    default_device = next(
        (device for device in inputs if device["index"] == default_input),
        inputs[0],
    )
    matching_wasapi = next(
        (
            device for device in inputs
            if device["host_api"] == "Windows WASAPI"
            and (
                device["name"] == default_device["name"]
                or device["name"].startswith(default_device["name"])
                or default_device["name"].startswith(device["name"])
            )
        ),
        None,
    )
    preferred = matching_wasapi or default_device
    for device in inputs:
        device["label"] = (
            f'{device["name"]} — {device["host_api"]} [{device["index"]}]'
        )
        device["preferred"] = device is preferred
    return inputs


def _resample_to_packet(samples, source_rate, channels=1):
    samples = np.asarray(samples, dtype=np.int16)
    if channels > 1:
        samples = samples.reshape(-1, channels).astype(np.int32).mean(axis=1)
    else:
        samples = samples.reshape(-1)
    if samples.size == 0:
        return b""
    if source_rate == SAMPLE_RATE and samples.size == PACKET_SAMPLES:
        return _encode_alaw(samples)

    source_positions = np.arange(samples.size, dtype=np.float64)
    target_positions = np.linspace(
        0,
        samples.size - 1,
        num=PACKET_SAMPLES,
        dtype=np.float64,
    )
    resampled = np.interp(target_positions, source_positions, samples)
    return _encode_alaw(np.clip(np.rint(resampled), -32768, 32767).astype(np.int16))


def test_login(host, username, password, timeout=5.0):
    """Solo conecta e inicia sesión DVRIP (para "Probar conexión"). Lanza si falla."""
    session = CameraTalkSession(host, username, password, lambda _status: None)
    with socket.create_connection((host, PORT), timeout=timeout) as connection:
        connection.settimeout(8.0)
        session._login(connection)


class CameraTalkSession:
    def __init__(
        self,
        host,
        username,
        password,
        status_callback,
        input_device=None,
        input_sample_rate=None,
        input_device_name=None,
    ):
        self.host = host
        self.username = username
        self.password = password
        self.status_callback = status_callback
        self.input_device = input_device
        self.input_sample_rate = input_sample_rate
        self.input_device_name = input_device_name
        self._stop_event = threading.Event()
        self._audio_queue = queue.Queue(maxsize=20)
        self._lock = threading.Lock()
        self._output_lock = threading.Lock()
        self._socket = None
        self._thread = None
        self._session_id = 0
        self._sequence = 0
        self._talk_started = False
        self._capture_error = None

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            raise RuntimeError("Ya hay una transmisión de voz activa.")
        self._session_id = 0
        self._sequence = 0
        self._talk_started = False
        self._capture_error = None
        while True:
            try:
                self._audio_queue.get_nowait()
            except queue.Empty:
                break
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="CameraTalkSession",
            daemon=True,
        )
        self._thread.start()

    def stop(self):
        self._stop_event.set()
        with self._lock:
            connection = self._socket
            talk_started = self._talk_started
        if connection is not None and not talk_started:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            connection.close()

    def close(self):
        self.stop()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)

    def _run(self):
        connection = None
        failure = None
        try:
            if not self.host.strip():
                raise ValueError("La cámara no tiene una dirección IP válida.")
            if not self.username.strip():
                raise ValueError("El usuario de la cámara está vacío.")

            if self.input_device is None or self.input_sample_rate is None:
                raise RuntimeError("Selecciona un micrófono disponible.")

            self.status_callback(
                f'Conectando con la cámara · {self.input_device_name or "micrófono"}…'
            )
            connection = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            with self._lock:
                self._socket = connection
                if self._stop_event.is_set():
                    connection.close()
                    self._socket = None
                    return

            connection.settimeout(5.0)
            connection.connect((self.host, PORT))
            connection.settimeout(8.0)
            self._login(connection)
            self._claim_talk_channel(connection)
            self._start_talk(connection)

            with sd.RawInputStream(
                device=self.input_device,
                samplerate=self.input_sample_rate,
                channels=1,
                dtype="int16",
                blocksize=round(self.input_sample_rate * PACKET_SAMPLES / SAMPLE_RATE),
                callback=self._capture_audio,
            ):
                if self._stop_event.is_set():
                    return
                self.status_callback(
                    f'Transmitiendo voz desde {self.input_device_name or "micrófono"}. '
                    "Pulsa para detener."
                )
                pending_audio = bytearray()
                while not self._stop_event.is_set():
                    if self._capture_error is not None:
                        raise RuntimeError(
                            f"Error leyendo el micrófono: {self._capture_error}"
                        )
                    try:
                        samples = self._audio_queue.get(timeout=0.1)
                    except queue.Empty:
                        continue
                    pending_audio.extend(samples)
                    while len(pending_audio) >= PACKET_SAMPLES:
                        packet = bytes(pending_audio[:PACKET_SAMPLES])
                        del pending_audio[:PACKET_SAMPLES]
                        self._send_audio_packet(connection, packet)
        except Exception as exc:
            if not self._stop_event.is_set() or self._capture_error is not None:
                failure = str(exc) or type(exc).__name__
        finally:
            if connection is not None:
                with self._lock:
                    talk_started = self._talk_started
                if talk_started:
                    try:
                        self._send_stop(connection)
                    except OSError as exc:
                        if failure is None:
                            failure = f"No se pudo cerrar el canal de voz: {exc}"
                try:
                    connection.close()
                except OSError as exc:
                    if failure is None and not self._stop_event.is_set():
                        failure = f"No se pudo cerrar la conexión DVRIP: {exc}"
            with self._lock:
                self._socket = None
                self._talk_started = False
            if failure:
                self.status_callback(f"Talkback no disponible: {failure}")
            else:
                self.status_callback("Transmisión de voz detenida.")

    def _capture_audio(self, indata, *callback_args):
        if self._stop_event.is_set():
            return
        status = callback_args[-1]
        if status:
            self._capture_error = status
            self._stop_event.set()
            return
        try:
            samples = np.frombuffer(indata, dtype=np.int16)
            encoded = _resample_to_packet(
                samples,
                self.input_sample_rate,
            )
            if not encoded:
                return
            try:
                self._audio_queue.put_nowait(encoded)
            except queue.Full:
                try:
                    self._audio_queue.get_nowait()
                except queue.Empty:
                    pass
                self._audio_queue.put_nowait(encoded)
        except Exception as exc:
            self._capture_error = status or exc
            self._stop_event.set()

    def _login(self, connection):
        self._send_json(
            connection,
            CMD_LOGIN,
            {
                "EncryptType": "MD5",
                "LoginType": "DVRIP-Web",
                "PassWord": _sofia_hash(self.password),
                "UserName": self.username,
            },
        )
        reply = self._read_json_reply(connection, CMD_LOGIN)
        self._require_success(reply, "inicio de sesión")
        session_id = reply.get("SessionID")
        if session_id is None:
            raise ConnectionError("La cámara no devolvió un identificador DVRIP.")
        normalized = str(session_id).removeprefix("0x").removeprefix("0X")
        try:
            self._session_id = int(normalized, 16)
        except ValueError as exc:
            raise ConnectionError(
                "La cámara no devolvió un identificador DVRIP válido."
            ) from exc
        if self._session_id == 0:
            raise ConnectionError("La cámara no devolvió un identificador DVRIP válido.")

    def _claim_talk_channel(self, connection):
        self._send_json(
            connection,
            CMD_TALK_CLAIM,
            {
                "Name": "OPTalk",
                "SessionID": self._format_session_id(),
                "OPTalk": {
                    "Action": "Claim",
                    "AudioFormat": {"EncodeType": "G711_ALAW"},
                },
            },
        )
        self._require_success(
            self._read_json_reply(connection, CMD_TALK_CLAIM),
            "reserva del canal de voz",
        )

    def _start_talk(self, connection):
        self._send_talk_action(connection, "Start")
        with self._lock:
            self._talk_started = True

    def _send_stop(self, connection):
        self._send_talk_action(connection, "Stop")

    def _send_talk_action(self, connection, action):
        self._send_json(
            connection,
            CMD_TALK_START,
            {
                "Name": "OPTalk",
                "SessionID": self._format_session_id(),
                "OPTalk": {
                    "Action": action,
                    "AudioFormat": {"EncodeType": "G711_ALAW"},
                },
            },
        )

    def _send_json(self, connection, command, body):
        payload = (json.dumps(body, separators=(",", ":")) + "\n\u0000").encode(
            "utf-8"
        )
        self._send_frame(connection, command, payload)

    def _send_frame(self, connection, command, payload):
        with self._output_lock:
            frame = _pack_frame(
                self._session_id,
                self._sequence,
                command,
                payload,
            )
            self._sequence += 1
            connection.sendall(frame)

    def _send_audio_packet(self, connection, audio):
        payload = bytearray(MEDIA_HEADER_SIZE + len(audio))
        payload[2:6] = bytes((0x01, 0xFA, 14, 2))
        struct.pack_into("<H", payload, 6, len(audio))
        payload[MEDIA_HEADER_SIZE:] = audio
        self._send_frame(connection, CMD_TALK_DATA, payload)

    def _read_json_reply(self, connection, expected_command):
        for _ in range(MAX_UNEXPECTED_FRAMES):
            header = _recv_exactly(connection, HEADER_SIZE)
            if header[0] != 0xFF:
                raise ConnectionError("La cámara envió una trama DVRIP no válida.")
            response_session_id = struct.unpack_from("<I", header, 4)[0]
            if response_session_id:
                self._session_id = response_session_id
            command = struct.unpack_from("<H", header, 14)[0]
            length = struct.unpack_from("<I", header, 16)[0]
            if length > MAX_REPLY_SIZE:
                raise ConnectionError("La respuesta DVRIP de la cámara es demasiado grande.")
            payload = _recv_exactly(connection, length) if length else b""
            if command in (expected_command, expected_command + 1):
                try:
                    return json.loads(payload.decode("utf-8").rstrip("\u0000\n\r"))
                except json.JSONDecodeError as exc:
                    raise ConnectionError(
                        "La cámara respondió con un mensaje DVRIP no válido."
                    ) from exc
            if command != CMD_ALARM_INFO:
                raise ConnectionError(f"Respuesta DVRIP inesperada (comando {command}).")
        raise ConnectionError("La cámara no respondió al comando DVRIP.")

    @staticmethod
    def _require_success(reply, operation):
        try:
            result = int(reply.get("Ret", -1))
        except (TypeError, ValueError):
            result = -1
        if result == RET_OK:
            return
        reasons = {
            106: "usuario o contraseña incorrectos",
            203: "usuario o contraseña incorrectos",
            103: "función no permitida o no compatible",
            605: "función no permitida o no compatible",
            107: "el usuario no tiene permisos suficientes",
            205: "cuenta bloqueada por intentos fallidos",
        }
        reason = reasons.get(result, f"código DVRIP {result}")
        raise PermissionError(f"La cámara rechazó {operation}: {reason}.")

    def _format_session_id(self):
        return f"0x{self._session_id & 0xFFFFFFFF:08X}"
