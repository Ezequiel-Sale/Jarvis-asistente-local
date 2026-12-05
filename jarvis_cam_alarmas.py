"""SENTINEL, alarmas de las cámaras (2026-12-05, pedido del usuario): las GEOTEK ya detectan personas y
movimiento por su cuenta. Jarvis se suscribe a esas alarmas por DVRIP (el protocolo que ya usa para la voz y
las grabaciones), y además se entera si una cámara deja de responder.

Por cámara, un hilo:
1. Conecta al puerto 34567, inicia sesión y pide las alarmas (``GUARD``, comando 1500).
2. La cámara manda ``AlarmInfo`` (comando 1504) con ``Event`` y ``Status`` («Start»/«Stop»). Se avisa al
   empezar, como mucho cada ``PAUSA_ALARMA`` segundos por cámara (una persona que se queda en el patio no
   dispara cien avisos).
3. Cada ``KEEPALIVE`` segundos manda el «sigo acá» que la cámara espera; si no llega nada en
   ``SIN_RESPUESTA`` segundos, la conexión se da por perdida y se reconecta.
4. Si una cámara no se puede usar durante ``CAIDA`` segundos seguidos, avisa una vez («dejó de responder») y
   otra cuando vuelve.

Los eventos van a la cola de Jarvis (``camera_alarm`` y ``camera_status``); el aviso, la foto y el celular
los arma ``jarvis_app_camaras``.
"""

from __future__ import annotations

import json
import logging
import socket
import struct
import threading
import time
from collections.abc import Callable

import jarvis_cam_dvrip as dvrip

log = logging.getLogger(__name__)

CMD_GUARD = 1500
CMD_KEEPALIVE = 1006
KEEPALIVE = 20.0
SIN_RESPUESTA = 75.0  # tres «sigo acá» sin nada de vuelta
PAUSA_ALARMA = 120.0
CAIDA = 180.0
REINTENTO = (5.0, 15.0, 30.0, 60.0)

# Event de AlarmInfo → qué se dice. Lo que no está acá se anota en el registro y no se avisa.
EVENTOS = {
    "humandetect": "persona",
    "appeventhumandetectalarm": "persona",
    "humandetection": "persona",
    "pedestriandetect": "persona",
    "facedetection": "persona",
    "videomotion": "movimiento",
    "motiondetect": "movimiento",
    "cardetect": "auto",
    "vehicledetect": "auto",
}
TEXTOS = {"persona": "Detecté una persona", "movimiento": "Detecté movimiento", "auto": "Detecté un auto"}


def tipo_de_evento(evento: str) -> str | None:
    clave = "".join(c for c in (evento or "").casefold() if c.isalnum())
    if clave in EVENTOS:
        return EVENTOS[clave]
    if "human" in clave or "person" in clave or "pedestrian" in clave:
        return "persona"
    if "motion" in clave:
        return "movimiento"
    return None


def leer_alarma(carga: bytes) -> tuple[str, str] | None:
    """(Event, Status) de un AlarmInfo, o None si no se entiende."""
    try:
        datos = json.loads(carga.decode("utf-8", "replace").rstrip("\x00\n\r "))
    except ValueError:
        return None
    info = datos.get("AlarmInfo") if isinstance(datos, dict) else None
    if not isinstance(info, dict):
        return None
    return str(info.get("Event", "")), str(info.get("Status", ""))


class _Sesion(dvrip.CameraTalkSession):
    """Una sesión DVRIP que solo inicia sesión y escucha (reusa el login y las tramas de la voz)."""


class VigilanteAlarmas:
    def __init__(self, camaras: list[dict], publicar: Callable[[tuple], None], *,
                 reloj: Callable[[], float] = time.monotonic) -> None:
        self.camaras = camaras
        self._publicar = publicar
        self._reloj = reloj
        self._detener = threading.Event()
        self._hilos: list[threading.Thread] = []
        self._ultima_alarma: dict[str, float] = {}
        self._caida_desde: dict[str, float | None] = {}
        self._avisada_caida: dict[str, bool] = {}
        self.conectadas: set[str] = set()

    # --- Arranque y cierre ------------------------------------------------------------------------
    def iniciar(self) -> None:
        for camara in self.camaras:
            hilo = threading.Thread(target=self._bucle, args=(camara,), name=f"JarvisAlarmas-{camara['nombre']}",
                                    daemon=True)
            self._hilos.append(hilo)
            hilo.start()

    def detener(self) -> None:
        self._detener.set()

    # --- Lógica pura (probada sin red) -------------------------------------------------------------
    def alarma(self, camara: dict, evento: str, estado: str) -> None:
        if estado.casefold() != "start":
            return
        tipo = tipo_de_evento(evento)
        if tipo is None:
            log.info("Cámara %s: alarma «%s» sin aviso.", camara["nombre"], evento)
            return
        ahora = self._reloj()
        ultima = self._ultima_alarma.get(camara["ip"])
        if ultima is not None and ahora - ultima < PAUSA_ALARMA:
            return
        self._ultima_alarma[camara["ip"]] = ahora
        log.info("Cámara %s: %s (%s).", camara["nombre"], tipo, evento)
        self._publicar(("camera_alarm", camara, tipo))

    def conectada(self, camara: dict) -> None:
        ip = camara["ip"]
        self.conectadas.add(ip)
        self._caida_desde[ip] = None
        if self._avisada_caida.pop(ip, False):
            log.info("Cámara %s: volvió a responder.", camara["nombre"])
            self._publicar(("camera_status", camara, True))

    def sin_conexion(self, camara: dict) -> None:
        ip = camara["ip"]
        self.conectadas.discard(ip)
        ahora = self._reloj()
        desde = self._caida_desde.get(ip)
        if desde is None:
            self._caida_desde[ip] = desde = ahora
        if ahora - desde >= CAIDA and not self._avisada_caida.get(ip):
            self._avisada_caida[ip] = True
            log.warning("Cámara %s: no responde hace %d s.", camara["nombre"], ahora - desde)
            self._publicar(("camera_status", camara, False))

    # --- Red ----------------------------------------------------------------------------------------
    def _bucle(self, camara: dict) -> None:
        intento = 0
        while not self._detener.is_set():
            try:
                self._escuchar(camara)
                intento = 0
            except (OSError, ConnectionError, PermissionError, ValueError) as error:
                log.debug("Cámara %s: sin conexión de alarmas (%s).", camara["nombre"], error)
            except Exception:
                log.exception("Cámara %s: falló la escucha de alarmas.", camara["nombre"])
            if self._detener.is_set():
                return
            self.sin_conexion(camara)
            espera = REINTENTO[min(intento, len(REINTENTO) - 1)]
            intento += 1
            # sin esperar de más para notar la caída: se revisa al menos cada 30 s
            self._detener.wait(min(espera, 30.0))

    def _escuchar(self, camara: dict) -> None:
        sesion = _Sesion(camara["ip"], camara["user"], camara["pass"], lambda _estado: None)
        with socket.create_connection((camara["ip"], dvrip.PORT), timeout=8.0) as conexion:
            conexion.settimeout(8.0)
            sesion._login(conexion)
            sid = sesion._format_session_id()
            sesion._send_json(conexion, CMD_GUARD, {"Name": "", "SessionID": sid})
            self.conectada(camara)
            conexion.settimeout(1.0)
            ultimo_envio = ultimo_dato = self._reloj()
            while not self._detener.is_set():
                ahora = self._reloj()
                if ahora - ultimo_envio >= KEEPALIVE:
                    sesion._send_json(conexion, CMD_KEEPALIVE, {"Name": "KeepAlive", "SessionID": sid})
                    ultimo_envio = ahora
                if ahora - ultimo_dato >= SIN_RESPUESTA:
                    raise ConnectionError("la cámara dejó de contestar")
                try:
                    cabecera = dvrip._recv_exactly(conexion, dvrip.HEADER_SIZE)
                except socket.timeout:
                    continue
                if cabecera[0] != 0xFF:
                    raise ConnectionError("trama DVRIP no válida")
                comando = struct.unpack_from("<H", cabecera, 14)[0]
                largo = struct.unpack_from("<I", cabecera, 16)[0]
                if largo > dvrip.MAX_REPLY_SIZE:
                    raise ConnectionError("trama DVRIP demasiado grande")
                conexion.settimeout(8.0)
                carga = dvrip._recv_exactly(conexion, largo) if largo else b""
                conexion.settimeout(1.0)
                ultimo_dato = self._reloj()
                if comando == dvrip.CMD_ALARM_INFO:
                    alarma = leer_alarma(carga)
                    if alarma is not None:
                        self.alarma(camara, *alarma)
                    else:  # para entender formatos nuevos (no tiene datos personales: tipo y hora)
                        log.info("Cámara %s: alarma que no entiendo: %s", camara["nombre"],
                                 carga[:300].decode("utf-8", "replace").strip("\x00\n "))
                elif comando not in (CMD_KEEPALIVE + 1, CMD_GUARD + 1):
                    log.info("Cámara %s: mensaje DVRIP %d sin usar.", camara["nombre"], comando)
