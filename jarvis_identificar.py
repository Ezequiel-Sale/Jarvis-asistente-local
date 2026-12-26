"""Quién es cada aparato de la red (2026-12-07, pedido del usuario para HOME LAB).

Sin contraseñas ni configuración: se pregunta a cada aparato por los mecanismos que la red de casa ya usa, y se
toma el primero que responda con un nombre útil, en este orden:

1. **UPnP (SSDP)**: un M-SEARCH a 239.255.255.250:1900; los que responden (teles, consolas, router,
   parlantes) dan la dirección de su descripción XML, de donde sale ``friendlyName`` («TV de Habitación»). Solo
   se lee esa descripción si está en el mismo aparato que respondió y en la red de casa.
2. **NetBIOS** (UDP 137, consulta NBSTAT): el nombre de las PC con Windows y de algunos NAS.
3. **mDNS inverso** (UDP 5353, PTR de la IP): celulares, Mac, impresoras, Chromecast («iPhone-de-…»).
4. **DNS inverso** del router: lo que el router sepa por DHCP (en el TP-Link del usuario, solo el propio router).

Además, el **fabricante** sale del principio de la MAC con la lista pública de prefijos (la del IEEE, tal como la
publica Wireshark en ``manuf``: ~3 MB, incluye los bloques chicos /28 y /36; el servidor del IEEE rechaza
conexiones a menudo). Se descarga sola la primera vez y se renueva cada ``RENOVAR_FABRICANTES`` (decisión del
usuario). Las MAC aleatorias (privacidad de wifi) no tienen fabricante.

Todo es tráfico de la red local, salvo la descarga de esa lista. Nada de esto marca un aparato como
conocido: el nombre ayuda a reconocerlo, pero el usuario decide si es suyo.
"""

from __future__ import annotations

import concurrent.futures
import html
import logging
import re
import socket
import struct
import threading
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger(__name__)

URL_FABRICANTES = "https://www.wireshark.org/download/automated/data/manuf"
RENOVAR_FABRICANTES = 180 * 86400.0
REINTENTO_FABRICANTES = 86400.0  # si la descarga falla, no reintentar en cada escaneo
ESPERA_SSDP = 2.5
ESPERA_SONDEO = 1.0
ESPERA_TOTAL = 6.0
HILOS = 16

# Nombres que no dicen nada («Android», «localhost», «android-3f2a9c…», «ESP_1A2B3C»).
_GENERICO = re.compile(r"(?i)^(?:android|localhost|unknown|none|espressif|esp|host|device|dlna|[0-9a-f]{12})"
                       r"(?:[-_ ][0-9a-f]{4,})?$")
# Docker Desktop anota en el archivo hosts la IP que tenía esta PC; cuando la PC cambia de IP, ese nombre le toca a otro aparato.
_DE_DOCKER = re.compile(r"(?i)\.docker\.internal\.?$")


def nombre_util(nombre: str | None) -> str:
    """Limpia un nombre descubierto: sin «.local»/dominio, sin espacios de más; «» si no dice nada."""
    if not nombre:
        return ""
    nombre = html.unescape(nombre).strip().strip(".")
    nombre = re.sub(r"(?i)\.(?:local|lan|home|localdomain)$", "", nombre)
    nombre = " ".join(nombre.split())[:60]
    if not nombre or _GENERICO.match(nombre) or re.fullmatch(r"[\d.]+", nombre) or nombre.endswith(".arpa") or _DE_DOCKER.search(nombre):
        return ""
    return nombre


# --- UPnP (SSDP) -----------------------------------------------------------------------------------------

_MSEARCH = (b'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\nMX: 2\r\n'
            b"ST: ssdp:all\r\n\r\n")


def ubicaciones_ssdp(red: str, espera: float = ESPERA_SSDP, *, abrir_socket=socket.socket,
                     reloj=time.monotonic) -> dict[str, str]:
    """{ip: URL de la descripción} de los aparatos de ``red`` («192.168.1.») que responden al M-SEARCH."""
    ubicaciones: dict[str, str] = {}
    with abrir_socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(0.3)
        s.sendto(_MSEARCH, ("239.255.255.250", 1900))
        fin = reloj() + espera
        while reloj() < fin:
            try:
                datos, (ip, _puerto) = s.recvfrom(4096)
            except (TimeoutError, socket.timeout):
                continue
            except OSError:
                break
            m = re.search(rb"(?im)^location:\s*(\S+)", datos)
            if ip.startswith(red) and m and ip not in ubicaciones:
                url = m.group(1).decode("latin-1")
                partes = urllib.parse.urlsplit(url)
                if partes.scheme == "http" and partes.hostname == ip:
                    ubicaciones[ip] = url
    return ubicaciones


def nombre_en_descripcion(xml: str) -> str:
    """El ``friendlyName`` de la descripción UPnP (o el modelo si no hay)."""
    for etiqueta in ("friendlyName", "modelName"):
        m = re.search(rf"<{etiqueta}>(.*?)</{etiqueta}>", xml, re.S)
        if m and nombre_util(m.group(1)):
            return nombre_util(m.group(1))
    return ""


def nombre_upnp(url: str, *, abrir=urllib.request.urlopen) -> str:
    try:
        with abrir(urllib.request.Request(url, headers={"User-Agent": "Jarvis"}), timeout=2) as r:
            return nombre_en_descripcion(r.read(65536).decode("utf-8", errors="replace"))
    except Exception:
        return ""


# --- NetBIOS -------------------------------------------------------------------------------------------

def _consulta_nbstat() -> bytes:
    nombre = b"*" + b"\0" * 15
    codificado = bytes(c for b in nombre for c in (0x41 + (b >> 4), 0x41 + (b & 0x0F)))
    return struct.pack(">HHHHHH", 0x4A52, 0, 1, 0, 0, 0) + b"\x20" + codificado + b"\0" + struct.pack(">HH", 0x21, 1)


def leer_nbstat(datos: bytes) -> str:
    """El nombre único de la máquina (sufijo 0x00) de una respuesta NBSTAT."""
    pos = 12 + 34 + 10
    if len(datos) <= pos:
        return ""
    for i in range(datos[pos]):
        entrada = datos[pos + 1 + 18 * i: pos + 1 + 18 * (i + 1)]
        if len(entrada) < 18:
            break
        sufijo, banderas = entrada[15], struct.unpack(">H", entrada[16:18])[0]
        if sufijo == 0 and not banderas & 0x8000:
            return nombre_util(entrada[:15].decode("latin-1").strip())
    return ""


def _preguntar_udp(ip: str, puerto: int, consulta: bytes, espera: float, abrir_socket=socket.socket) -> bytes:
    with abrir_socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(espera)
        s.sendto(consulta, (ip, puerto))
        return s.recvfrom(2048)[0]


def nombre_netbios(ip: str, espera: float = ESPERA_SONDEO, *, preguntar=_preguntar_udp) -> str:
    try:
        return leer_nbstat(preguntar(ip, 137, _consulta_nbstat(), espera))
    except OSError:
        return ""


# --- mDNS inverso --------------------------------------------------------------------------------------

def _nombre_dns(texto: str) -> bytes:
    return b"".join(bytes([len(p)]) + p.encode() for p in texto.split(".")) + b"\0"


def consulta_ptr(ip: str) -> bytes:
    inverso = ".".join(reversed(ip.split("."))) + ".in-addr.arpa"
    return struct.pack(">HHHHHH", 0x4A52, 0, 1, 0, 0, 0) + _nombre_dns(inverso) + struct.pack(">HH", 12, 1)


def _leer_nombre(datos: bytes, pos: int, saltos: int = 0) -> tuple[str, int]:
    """Nombre DNS en ``pos`` (con compresión); devuelve (nombre, posición siguiente)."""
    partes = []
    while True:
        if pos >= len(datos) or saltos > 20:
            raise ValueError("nombre DNS cortado")
        largo = datos[pos]
        if largo == 0:
            return ".".join(partes), pos + 1
        if largo & 0xC0 == 0xC0:
            destino = struct.unpack(">H", datos[pos:pos + 2])[0] & 0x3FFF
            resto, _ = _leer_nombre(datos, destino, saltos + 1)
            return ".".join(partes + ([resto] if resto else [])), pos + 2
        partes.append(datos[pos + 1:pos + 1 + largo].decode("utf-8", errors="replace"))
        pos += 1 + largo


def leer_ptr(datos: bytes) -> str:
    """El primer PTR de la respuesta DNS (``iPhone-de-Ana.local`` → «iPhone-de-Ana»)."""
    try:
        preguntas, respuestas = struct.unpack(">HH", datos[4:8])
        pos = 12
        for _ in range(preguntas):
            pos = _leer_nombre(datos, pos)[1] + 4
        for _ in range(respuestas):
            pos = _leer_nombre(datos, pos)[1]
            tipo, _clase, _ttl, largo = struct.unpack(">HHIH", datos[pos:pos + 10])
            pos += 10
            if tipo == 12:
                return nombre_util(_leer_nombre(datos, pos)[0])
            pos += largo
    except (ValueError, struct.error):
        pass
    return ""


def nombre_mdns(ip: str, espera: float = ESPERA_SONDEO, *, preguntar=_preguntar_udp) -> str:
    try:
        return leer_ptr(preguntar(ip, 5353, consulta_ptr(ip), espera))
    except OSError:
        return ""


def nombre_dns(ip: str) -> str:
    try:
        nombre, otros, _ips = socket.gethostbyaddr(ip)
        propio = socket.gethostname().casefold()  # una IP que fue de esta PC puede seguir dando su nombre
        utiles = (nombre_util(n) for n in (nombre, *otros))
        return next((n for n in utiles if n and n.casefold().split(".")[0] != propio), "")
    except (OSError, UnicodeError):
        return ""


# --- Fabricante por MAC --------------------------------------------------------------------------------

_SOBRA = re.compile(
    r"(?i)\b(?:co|corp|corporation|corporate|inc|incorporated|ltd|limited|llc|gmbh|ag|sa|s\.a|srl|bv|ab|oy|kg|plc|"
    r"pte|pty|company|intl|technologies|technology|tech|electronics|electronic|communications?|telecommunications?|"
    r"digital|interactive|entertainment|international|holdings?|group|manufacturing|industrial|systems?|"
    r"products?|networks?|devices?|mobile|semiconductor)\b\.?")
_CIUDADES = re.compile(r"(?i)^(?:shenzhen|hangzhou|guangdong|guangzhou|beijing|shanghai|zhejiang|dongguan|xiamen|"
                       r"qingdao|chengdu|suzhou|nanjing|wuhan|fujian|jiangsu|tianjin|ningbo)\s+")


def nombre_corto_fabricante(nombre: str) -> str:
    """«Samsung Electronics Co.,Ltd» → «Samsung»; «TP-LINK TECHNOLOGIES CO.,LTD.» → «TP-Link»."""
    texto = re.sub(r"\(.*?(?:\)|$)", " ", nombre)  # «LG Electronics (Mobile Communications)»
    texto = _CIUDADES.sub("", " ".join(texto.replace(",", " ").split()))
    texto = _SOBRA.sub(" ", texto)
    palabras = [p.strip(".-&") for p in texto.split() if p.strip(".-&")][:2]
    corto = " ".join(palabras) or nombre.strip()
    if corto.isupper() and len(corto) > 4:
        corto = corto.title()
    return re.sub(r"(?i)^tp-link\b", "TP-Link", corto)[:30]


_PREFIJO = re.compile(r"^(?P<mac>[0-9A-Fa-f]{2}(?:[:-][0-9A-Fa-f]{2}){2,5})(?:/(?P<bits>\d+))?\s+(?P<corto>\S+)(?:\s+(?P<nombre>.+))?$")


def leer_lista_fabricantes(texto: str) -> dict[str, str]:
    """{prefijo en hex («aabbcc», o 7 y 9 dígitos para los bloques /28 y /36): nombre corto} del ``manuf``
    de Wireshark (``AA:BB:CC<tab>Corto<tab>Nombre completo``)."""
    fabricantes = {}
    for linea in texto.splitlines():
        m = _PREFIJO.match(linea.strip())
        if not m:
            continue
        digitos = re.sub(r"[^0-9a-f]", "", m.group("mac").lower())
        bits = int(m.group("bits") or 24)
        if bits % 4 == 0 and len(digitos) >= bits // 4:
            fabricantes[digitos[:bits // 4]] = nombre_corto_fabricante(m.group("nombre") or m.group("corto"))
    return fabricantes


class Fabricantes:
    """La lista del IEEE en ``ruta`` (junto a Jarvis), descargada a pedido y leída una sola vez."""

    def __init__(self, ruta: Path | None = None, *, descargar: Callable[[], bytes] | None = None,
                 reloj=time.time) -> None:
        self.ruta = ruta or _ruta_fabricantes()
        self._descargar = descargar or _descargar_lista
        self._reloj = reloj
        self._lista: dict[str, str] | None = None
        self._intento = float("-inf")
        self._lock = threading.Lock()

    def _vieja(self) -> bool:
        try:
            return self._reloj() - self.ruta.stat().st_mtime > RENOVAR_FABRICANTES
        except OSError:
            return True

    def _cargar(self) -> dict[str, str]:
        with self._lock:
            if self._lista is not None and (not self._vieja() or self._reloj() - self._intento <= REINTENTO_FABRICANTES):
                return self._lista
            if self._vieja() and self._reloj() - self._intento > REINTENTO_FABRICANTES:
                self._intento = self._reloj()
                try:
                    datos = self._descargar()
                    if len(leer_lista_fabricantes(datos.decode("utf-8", errors="replace"))) < 1000:
                        raise ValueError("la lista vino incompleta")
                    temporal = self.ruta.with_suffix(".tmp")
                    temporal.write_bytes(datos)
                    temporal.replace(self.ruta)
                    log.info("Red: descargué la lista de fabricantes (%d KB).", len(datos) // 1024)
                except Exception as error:
                    log.info("Red: no pude descargar la lista de fabricantes (%s).", error)
            try:
                self._lista = leer_lista_fabricantes(self.ruta.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                self._lista = {}
            return self._lista

    def de(self, mac: str) -> str:
        """Fabricante de la MAC, o «» si no se sabe o es aleatoria (bit de «administrada localmente»)."""
        digitos = re.sub(r"[^0-9a-f]", "", mac.lower())
        if len(digitos) < 12 or int(digitos[:2], 16) & 0x02:
            return ""
        lista = self._cargar()
        return next((lista[digitos[:n]] for n in (9, 7, 6) if digitos[:n] in lista), "")


def _ruta_fabricantes() -> Path:
    import jarvis_core

    return jarvis_core.APP_DIR / "fabricantes_mac.csv"


def _descargar_lista() -> bytes:
    pedido = urllib.request.Request(URL_FABRICANTES, headers={"User-Agent": "Jarvis"})
    with urllib.request.urlopen(pedido, timeout=60) as r:
        return r.read(20_000_000)


# --- Todo junto ----------------------------------------------------------------------------------------

_fabricantes: Fabricantes | None = None


def identificar(vistos: dict[str, str], *, fabricantes: Fabricantes | None = None,
                ssdp: Callable[[str], dict[str, str]] = ubicaciones_ssdp,
                upnp: Callable[[str], str] = nombre_upnp,
                sondas: tuple[Callable[[str], str], ...] = (nombre_netbios, nombre_mdns, nombre_dns),
                espera_total: float = ESPERA_TOTAL) -> dict[str, tuple[str, str]]:
    """{mac: (nombre descubierto, fabricante)} para ``vistos`` ({mac: ip}). Unos 3 s; lo que no responde queda «»."""
    global _fabricantes
    if fabricantes is None:
        _fabricantes = _fabricantes or Fabricantes()
        fabricantes = _fabricantes
    ips = set(vistos.values())
    if not ips:
        return {}
    red = next(iter(ips)).rsplit(".", 1)[0] + "."
    nombres: dict[str, list[str]] = {ip: [""] * (1 + len(sondas)) for ip in ips}
    grupo = concurrent.futures.ThreadPoolExecutor(max_workers=HILOS, thread_name_prefix="JarvisRedNombres")
    try:
        tareas = {grupo.submit(ssdp, red): ("ssdp", "", 0)}
        tareas.update({grupo.submit(sonda, ip): ("sonda", ip, i + 1) for ip in ips for i, sonda in enumerate(sondas)})
        hecho, _pendientes = concurrent.futures.wait(tareas, timeout=espera_total)
        ubicaciones = {}
        for tarea in hecho:
            tipo, ip, i = tareas[tarea]
            try:
                resultado = tarea.result()
            except Exception:
                continue
            if tipo == "ssdp":
                ubicaciones = {k: v for k, v in resultado.items() if k in ips}
            else:
                nombres[ip][i] = resultado or ""
        upnp_tareas = {grupo.submit(upnp, url): ip for ip, url in ubicaciones.items()}
        hecho, _ = concurrent.futures.wait(upnp_tareas, timeout=3)
        for tarea in hecho:
            try:
                nombres[upnp_tareas[tarea]][0] = tarea.result() or ""
            except Exception:
                pass
    finally:
        grupo.shutdown(wait=False, cancel_futures=True)
    resultado = {}
    for mac, ip in vistos.items():
        nombre = next((n for n in nombres.get(ip, ()) if n), "")
        try:
            fabricante = fabricantes.de(mac)
        except Exception:
            fabricante = ""
        resultado[mac] = (nombre, fabricante)
    return resultado
