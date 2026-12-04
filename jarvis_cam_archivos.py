# SENTINEL (2026-12-03): copiado de la app de escritorio de cámaras (dvrip_files.py, en
# ~/Documents/PROYECTOS/security-camera), que ya está probada con las GEOTEK. Si se cambia el protocolo, revisar
# también esa app y la del celular (PROTOCOLOS.md).
"""Grabaciones de la tarjeta SD por DVRIP (protocolo Sofia/XM, TCP 34567).

Verificado contra las cámaras GEOTEK/ICSee:
- Listar: OPFileQuery (1440), máx. 64 archivos por respuesta → se pagina.
- Descargar: OPPlayBack Claim (1424) + DownloadStart (1420); el archivo llega
  en tramas 1426 y una 1426 vacía marca el final.
"""

import datetime as dt
import logging
import re
import socket
import struct
from dataclasses import dataclass

from jarvis_cam_dvrip import HEADER_SIZE, PORT, CameraTalkSession, _recv_exactly


log = logging.getLogger(__name__)

CMD_FILE_QUERY = 1440
CMD_PLAYBACK = 1420
CMD_PLAYBACK_CLAIM = 1424
CMD_FILE_DATA = 1426
CMD_CONFIG_SET = 1040
CMD_SNAPSHOT = 1560
CMD_CONFIG_GET = 1042
PAGE_SIZE = 64
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
DOWNLOAD_TIMEOUT = 30.0

# Letra entre corchetes en el nombre del archivo → tipo de grabación.
RECORD_KINDS = {"M": "Movimiento", "R": "Continua", "A": "Alarma", "H": "Manual", "V": "Video"}


class DownloadCancelled(Exception):
    pass


@dataclass(frozen=True)
class Recording:
    file_name: str
    begin: dt.datetime
    end: dt.datetime
    size_bytes: int

    @property
    def duration_seconds(self):
        return max(0, int((self.end - self.begin).total_seconds()))

    @property
    def kind(self):
        match = re.search(r"\[([A-Z])\]", self.file_name)
        return RECORD_KINDS.get(match.group(1), match.group(1)) if match else "?"

    @property
    def motion(self):
        return "[M]" in self.file_name

    def to_query(self):
        return {"BeginTime": self.begin.strftime(TIME_FORMAT), "EndTime": self.end.strftime(TIME_FORMAT)}


def _parse_recording(item):
    try:
        begin = dt.datetime.strptime(item["BeginTime"], TIME_FORMAT)
        end = dt.datetime.strptime(item["EndTime"], TIME_FORMAT)
        size_kb = int(str(item.get("FileLength", "0")), 16)
    except (KeyError, ValueError):
        return None
    return Recording(item["FileName"], begin, end, size_kb * 1024)


class DvripClient:
    """Conexión DVRIP con sesión iniciada. Usar con `with`."""

    def __init__(self, host, user, password, timeout=6.0):
        self._session = CameraTalkSession(host, user, password, lambda _status: None)
        self._host = host
        self._timeout = timeout
        self._connection = None

    def __enter__(self):
        self._connection = socket.create_connection((self._host, PORT), timeout=self._timeout)
        self._connection.settimeout(12.0)
        self._session._login(self._connection)
        return self

    def __exit__(self, *_exc):
        try:
            self._connection.close()
        finally:
            self._connection = None

    def _request(self, command, name, body):
        session = self._session
        session._send_json(self._connection, command, {"Name": name, "SessionID": session._format_session_id(), name: body})
        reply = session._read_json_reply(self._connection, command)
        session._require_success(reply, name)
        return reply

    def get_config(self, name):
        session = self._session
        session._send_json(self._connection, CMD_CONFIG_GET, {"Name": name, "SessionID": session._format_session_id()})
        reply = session._read_json_reply(self._connection, CMD_CONFIG_GET)
        session._require_success(reply, name)
        return reply[name]

    def get_info(self, name, command=1020):
        session = self._session
        session._send_json(self._connection, command, {"Name": name, "SessionID": session._format_session_id()})
        reply = session._read_json_reply(self._connection, command)
        session._require_success(reply, name)
        return reply.get(name)

    def snapshot(self):
        """Foto JPEG del momento (OPSNAP 1560 → respuesta 1561). Trae las dos lentes apiladas."""
        session = self._session
        session._send_json(self._connection, CMD_SNAPSHOT, {"Name": "OPSNAP", "SessionID": session._format_session_id(), "OPSNAP": {"Channel": 0}})
        for _ in range(10):
            header = _recv_exactly(self._connection, HEADER_SIZE)
            command = struct.unpack_from("<H", header, 14)[0]
            length = struct.unpack_from("<I", header, 16)[0]
            payload = _recv_exactly(self._connection, length) if length else b""
            if command == CMD_SNAPSHOT + 1:
                start = payload.find(b"\xff\xd8")
                if start < 0:
                    raise ConnectionError("La cámara no devolvió una foto.")
                return payload[start:]
        raise ConnectionError("La cámara no respondió a la foto.")

    def set_config(self, name, value):
        self._request(CMD_CONFIG_SET, name, value)

    def list_recordings(self, begin, end, kind="h264"):
        """Grabaciones entre `begin` y `end` (datetimes), ordenadas por inicio."""
        found = {}
        cursor = begin
        while cursor < end:
            reply = self._request(
                CMD_FILE_QUERY,
                "OPFileQuery",
                {
                    "BeginTime": cursor.strftime(TIME_FORMAT),
                    "EndTime": end.strftime(TIME_FORMAT),
                    "Channel": 0,
                    "DriverTypeMask": "0x0000FFFF",
                    "Event": "*",
                    "Type": kind,
                },
            )
            page = [rec for rec in map(_parse_recording, reply.get("OPFileQuery") or []) if rec]
            for recording in page:
                found[recording.file_name] = recording
            if len(page) < PAGE_SIZE:
                break
            last_end = max(recording.end for recording in page)
            if last_end <= cursor:
                break  # la cámara no avanzó: evitar bucle infinito
            cursor = last_end
        return sorted(found.values(), key=lambda recording: recording.begin)

    def download(self, recording, output, progress=None, cancel=None):
        """Escribe el archivo crudo (contenedor XM) en `output` (archivo binario abierto)."""
        parameter = {
            "PlayMode": "ByName",
            "FileName": recording.file_name,
            "StreamType": 0,
            "Value": 0,
            "TransMode": "TCP",
            "IntelligentPlayBackEvent": "",
            "IntelligentPlayBackSpeed": 0,
        }
        body = {"Action": "Claim", "Parameter": parameter, **_times(recording)}
        self._request(CMD_PLAYBACK_CLAIM, "OPPlayBack", body)
        session = self._session
        session._send_json(
            self._connection,
            CMD_PLAYBACK,
            {
                "Name": "OPPlayBack",
                "SessionID": session._format_session_id(),
                "OPPlayBack": {"Action": "DownloadStart", "Parameter": parameter, **_times(recording)},
            },
        )
        # Algunas cámaras (Wi-Fi débil) hacen pausas largas entre bloques.
        self._connection.settimeout(DOWNLOAD_TIMEOUT)
        received = 0
        while True:
            if cancel is not None and cancel.is_set():
                raise DownloadCancelled()
            header = _recv_exactly(self._connection, HEADER_SIZE)
            command = struct.unpack_from("<H", header, 14)[0]
            length = struct.unpack_from("<I", header, 16)[0]
            payload = _recv_exactly(self._connection, length) if length else b""
            if command == CMD_FILE_DATA:
                if not length:
                    break  # fin del archivo
                output.write(payload)
                received += length
                if progress is not None:
                    progress(received, recording.size_bytes)
            elif command == CMD_PLAYBACK + 1 and payload:
                log.debug("Respuesta de playback: %s", payload[:200])
        return received


def _times(recording):
    return {"StartTime": recording.begin.strftime(TIME_FORMAT), "EndTime": recording.end.strftime(TIME_FORMAT)}


def day_range(day):
    begin = dt.datetime.combine(day, dt.time.min)
    return begin, begin + dt.timedelta(days=1) - dt.timedelta(seconds=1)
