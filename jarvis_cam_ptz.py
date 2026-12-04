"""Mover las cámaras (PTZ) y sus posiciones guardadas por ONVIF (SENTINEL, 2026-12-03).

SOAP a mano con ``urllib``, igual que la app del celular (``SecurityCamMobile/src/lib/ptz.ts``): así Jarvis
no necesita ``onvif-zeep``. WS-Security con digest y, si la cámara lo rechaza, con la contraseña en texto.
Puertos ONVIF probados en orden: 8899 (GEOTEK), 80, 8000 y 8080.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import logging
import os
import re
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from xml.sax.saxutils import escape

log = logging.getLogger(__name__)

PUERTOS_ONVIF = (8899, 80, 8000, 8080)
TIEMPO_SOAP = 3.0
REFRESCO_MOVIMIENTO = 0.5  # ContinuousMove con Timeout PT1S: se reenvía mientras se mantiene
VELOCIDAD = 0.5
PTZ_WSDL = "http://www.onvif.org/ver20/ptz/wsdl"
PRESETS_RESERVADOS = {"100"}  # preset interno de la cámara: no se muestra ni se borra
RESERVED_PRESET_TOKENS = PRESETS_RESERVADOS
WSSE = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"
WSU = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd"
PERFIL_TOKEN = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0"

# Dirección → (pan, tilt). El pan va invertido a propósito (Izquierda = +1), igual que las otras dos apps.
DIRECCIONES = {"arriba": (0, 1), "abajo": (0, -1), "izquierda": (1, 0), "derecha": (-1, 0)}


def _xml(valor: str) -> str:
    return escape(str(valor), {'"': "&quot;", "'": "&apos;"})


def cabecera_seguridad(usuario: str, clave: str, modo: str, *, nonce: bytes | None = None,
                       creado: str | None = None) -> str:
    if modo == "text":
        return (f'<wsse:Security xmlns:wsse="{WSSE}"><wsse:UsernameToken><wsse:Username>{_xml(usuario)}'
                f'</wsse:Username><wsse:Password Type="{PERFIL_TOKEN}#PasswordText">{_xml(clave)}</wsse:Password>'
                f"</wsse:UsernameToken></wsse:Security>")
    nonce = nonce if nonce is not None else os.urandom(16)
    creado = creado or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    resumen = base64.b64encode(hashlib.sha1(nonce + creado.encode() + clave.encode("utf-8")).digest()).decode()
    return (f'<wsse:Security xmlns:wsse="{WSSE}" xmlns:wsu="{WSU}"><wsse:UsernameToken>'
            f"<wsse:Username>{_xml(usuario)}</wsse:Username>"
            f'<wsse:Password Type="{PERFIL_TOKEN}#PasswordDigest">{resumen}</wsse:Password>'
            f'<wsse:Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-'
            f'security-1.0#Base64Binary">{base64.b64encode(nonce).decode()}</wsse:Nonce>'
            f"<wsu:Created>{creado}</wsu:Created></wsse:UsernameToken></wsse:Security>")


def sobre(cabecera: str, cuerpo: str) -> bytes:
    return ('<?xml version="1.0" encoding="utf-8"?><s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope">'
            f"<s:Header>{cabecera}</s:Header><s:Body>{cuerpo}</s:Body></s:Envelope>").encode("utf-8")


def pedir(url: str, accion: str, cabecera: str, cuerpo: str) -> str:
    nombre = accion.rsplit("/", 1)[-1]
    peticion = urllib.request.Request(url, data=sobre(cabecera, cuerpo), method="POST", headers={
        "Content-Type": "application/soap+xml; charset=utf-8", "SOAPAction": f'"{accion}"'})
    try:
        with urllib.request.urlopen(peticion, timeout=TIEMPO_SOAP) as respuesta:
            xml = respuesta.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        raise ConnectionError(f"ONVIF {nombre} falló ({exc.code})") from exc
    except OSError as exc:
        raise ConnectionError(f"ONVIF {nombre} no respondió") from exc
    if re.search(r"<(?:[\w-]+:)?Fault\b", xml):
        raise ConnectionError(f"ONVIF {nombre} falló")
    return xml


def _primero(xml: str, patron: str) -> str | None:
    m = re.search(patron, xml)
    return m.group(1).strip() if m else None


def perfil_ptz(xml: str) -> str | None:
    """El token del primer perfil de medios que tiene PTZ (o el primero, si ninguno lo dice)."""
    for m in re.finditer(r"<(?:\w+:)?Profiles\b([^>]*)>(.*?)</(?:\w+:)?Profiles>", xml, flags=re.S | re.I):
        if re.search("PTZConfiguration", m.group(2), flags=re.I):
            token = _primero(m.group(1), r'(?:^|\s)token="([^"]+)"')
            if token:
                return token
    return _primero(xml, r'<(?:\w+:)?Profiles?[^>]*token="([^"]+)"')


def presets_de(xml: str) -> list[tuple[str, str]]:
    presets = []
    for m in re.finditer(r"<(?:[\w-]+:)?Preset\b([^>]*)>(.*?)</(?:[\w-]+:)?Preset>", xml, flags=re.S):
        token = _primero(m.group(1), r'\btoken="([^"]+)"')
        if not token or token in PRESETS_RESERVADOS:
            continue
        nombre = _primero(m.group(2), r"<(?:[\w-]+:)?Name>([^<]*)<")
        presets.append((token, _desescapar(nombre) if nombre else f"Posición {token}"))
    return presets


def _desescapar(texto: str) -> str:
    for a, b in (("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&apos;", "'"), ("&amp;", "&")):
        texto = texto.replace(a, b)
    return texto


@dataclass
class SesionPtz:
    url_ptz: str
    perfil: str
    usuario: str
    clave: str
    modo: str

    def cabecera(self) -> str:
        return cabecera_seguridad(self.usuario, self.clave, self.modo)


def conectar(camara: dict) -> SesionPtz:
    ip, usuario, clave = camara["ip"], camara.get("user", ""), camara.get("pass", "")
    ultimo: Exception = ConnectionError("No se encontró ONVIF en la cámara")
    for puerto in PUERTOS_ONVIF:
        servicio = f"http://{ip}:{puerto}/onvif/device_service"
        for modo in ("digest", "text"):
            try:
                capacidades = pedir(
                    servicio, "http://www.onvif.org/ver10/device/wsdl/GetCapabilities",
                    cabecera_seguridad(usuario, clave, modo),
                    '<tds:GetCapabilities xmlns:tds="http://www.onvif.org/ver10/device/wsdl">'
                    "<tds:Category>All</tds:Category></tds:GetCapabilities>")
                medios = _primero(capacidades, r"(?s)<(?:\w+:)?Media>.*?<(?:\w+:)?XAddr>([^<]+)</") \
                    or f"http://{ip}:{puerto}/onvif/media_service"
                url_ptz = _primero(capacidades, r"(?s)<(?:\w+:)?PTZ>.*?<(?:\w+:)?XAddr>([^<]+)</") \
                    or f"http://{ip}:{puerto}/onvif/ptz_service"
                perfiles = pedir(medios, "http://www.onvif.org/ver10/media/wsdl/GetProfiles",
                                 cabecera_seguridad(usuario, clave, modo),
                                 '<trt:GetProfiles xmlns:trt="http://www.onvif.org/ver10/media/wsdl"/>')
                perfil = perfil_ptz(perfiles)
                if not perfil:
                    raise ConnectionError("La cámara no anunció un perfil PTZ")
                return SesionPtz(url_ptz, perfil, usuario, clave, modo)
            except (ConnectionError, OSError) as exc:
                ultimo = exc
    raise ultimo


class PtzPresetClient:
    """Posiciones guardadas en la cámara. Cada llamada abre su sesión (como en la app de escritorio)."""

    def __init__(self, camera: dict) -> None:
        self.camera = camera

    def _pedir(self, operacion: str, campos: str = "") -> str:
        sesion = conectar(self.camera)
        return pedir(sesion.url_ptz, f"{PTZ_WSDL}/{operacion}", sesion.cabecera(),
                     f'<tptz:{operacion} xmlns:tptz="{PTZ_WSDL}"><tptz:ProfileToken>{_xml(sesion.perfil)}'
                     f"</tptz:ProfileToken>{campos}</tptz:{operacion}>")

    def list(self) -> list[tuple[str, str]]:
        return presets_de(self._pedir("GetPresets"))

    def save(self, name: str) -> None:
        self._pedir("SetPreset", f"<tptz:PresetName>{_xml(name)}</tptz:PresetName>")

    def goto(self, token: str) -> None:
        self._pedir("GotoPreset", f"<tptz:PresetToken>{_xml(token)}</tptz:PresetToken>")

    def remove(self, token: str) -> None:
        self._pedir("RemovePreset", f"<tptz:PresetToken>{_xml(token)}</tptz:PresetToken>")


class ControladorPtz:
    """Un hilo por cámara que serializa los comandos: mientras haya una dirección pedida reenvía
    ContinuousMove cada 0,5 s y, al soltar, manda Stop (así un Stop nunca queda detrás de un Move)."""

    def __init__(self, camara: dict, al_estado=lambda _texto: None, *, conectar_fn=conectar,
                 pedir_fn=pedir) -> None:
        self.camara = camara
        self._al_estado = al_estado
        self._conectar = conectar_fn
        self._pedir = pedir_fn
        self._sesion: SesionPtz | None = None
        self._deseado: tuple[float, float] | None = None
        self._enviado: tuple[float, float] | None = None
        self._cambio = threading.Event()
        self._cerrado = False
        self._hilo: threading.Thread | None = None
        self._lock = threading.Lock()

    def mover(self, direccion: str) -> None:
        pan, tilt = DIRECCIONES[direccion]
        self._pedir_velocidad((pan * VELOCIDAD, tilt * VELOCIDAD))

    def parar(self) -> None:
        self._pedir_velocidad(None)

    def cerrar(self) -> None:
        self.parar()
        self._cerrado = True

    def _pedir_velocidad(self, velocidad) -> None:
        with self._lock:
            self._deseado = velocidad
            self._cambio.set()
            if self._hilo is None or not self._hilo.is_alive():
                self._hilo = threading.Thread(target=self._bucle, name="JarvisCamaraPtz", daemon=True)
                self._hilo.start()

    def _bucle(self) -> None:
        while True:
            self._cambio.clear()
            objetivo = self._deseado
            if objetivo is None:
                if self._enviado is not None:
                    self._enviado = None
                    self._enviar_stop()
                if self._deseado is None:
                    return
                continue
            if self._cerrado:
                return
            if not self._enviar_movimiento(objetivo):
                self._deseado = self._enviado = None
                return
            self._enviado = objetivo
            if self._deseado == objetivo:
                self._cambio.wait(REFRESCO_MOVIMIENTO)

    def _sesion_lista(self) -> SesionPtz:
        if self._sesion is None:
            self._al_estado("Conectando el control PTZ…")
            self._sesion = self._conectar(self.camara)
        return self._sesion

    def _enviar_movimiento(self, velocidad) -> bool:
        pan, tilt = velocidad
        try:
            sesion = self._sesion_lista()
            self._pedir(sesion.url_ptz, f"{PTZ_WSDL}/ContinuousMove", sesion.cabecera(),
                        f'<tptz:ContinuousMove xmlns:tptz="{PTZ_WSDL}" xmlns:tt="http://www.onvif.org/ver10/schema">'
                        f"<tptz:ProfileToken>{_xml(sesion.perfil)}</tptz:ProfileToken><tptz:Velocity>"
                        f'<tt:PanTilt x="{pan}" y="{tilt}"/></tptz:Velocity><tptz:Timeout>PT1S</tptz:Timeout>'
                        "</tptz:ContinuousMove>")
            if self._enviado is None:
                self._al_estado("")
            return True
        except Exception as exc:
            self._sesion = None
            log.info("%s: PTZ no disponible: %s", self.camara.get("label", "cámara"), exc)
            self._al_estado(f"No se pudo mover: {exc}")
            return False

    def _enviar_stop(self) -> None:
        sesion = self._sesion
        if sesion is None:
            return
        try:
            self._pedir(sesion.url_ptz, f"{PTZ_WSDL}/Stop", sesion.cabecera(),
                        f'<tptz:Stop xmlns:tptz="{PTZ_WSDL}"><tptz:ProfileToken>{_xml(sesion.perfil)}'
                        "</tptz:ProfileToken><tptz:PanTilt>true</tptz:PanTilt><tptz:Zoom>false</tptz:Zoom>"
                        "</tptz:Stop>")
        except Exception:
            self._sesion = None
