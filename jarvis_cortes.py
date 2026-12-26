"""Cortes cortos de la red (2026-12-23, pedido del usuario): cuándo, cuánto y dónde falla.

``jarvis_disparadores.hay_internet`` solo dice si la PC está conectada a una red: con el router trabado sigue
diciendo que sí, y los cortes de un minuto no quedaban anotados. ``VigilanteCortes`` pregunta de verdad:

- Cada ``INTERVALO`` segundos, por **cada placa** con salida (cable y Wi-Fi), abre una conexión a internet y le
  pide un nombre al DNS del router. Son dos consultas chicas: algunos routers bloquean a quien pregunta mucho.
- Dos lecturas malas seguidas = corte. Recién ahí averigua dónde: ¿contesta el router?, ¿y otro aparato de casa?
  Durante el corte repite cada ``INTERVALO_CORTE``.
- Junto al corte guarda el programa con más puertos UDP y si Windows avisó de una IP repetida o de que se quedó
  sin puertos (eventos de Tcpip).

Qué falló (``donde``, de menor a mayor; un corte guarda lo peor que se vio):
``placa`` una conexión falla y la otra anda · ``dns`` hay internet pero el router no resuelve nombres ·
``internet`` el router contesta pero no da internet · ``router`` el router no contesta y otros aparatos sí ·
``red`` no contesta nada. Se guarda en ``homelab.db`` (tabla ``cortes``).
"""

from __future__ import annotations

import contextlib
import ctypes
import logging
import re
import socket
import struct
import subprocess
import threading
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)
INTERVALO = 10.0
INTERVALO_CORTE = 3.0
PRIMERA_ESPERA = 45.0
CADA_PLACAS = 60.0
# Un salto mayor entre dos lecturas es la PC suspendida, no un corte.
SALTO_SUSPENSION = 60.0
DESTINOS = (("1.1.1.1", 443), ("8.8.8.8", 443))
GRAVEDAD = ("placa", "dns", "internet", "router", "red")
_WIFI = re.compile(r"wi-?fi|wlan|inal[aá]mbric", re.I)


@dataclass(frozen=True)
class Placa:
    nombre: str  # «cable» o «Wi-Fi»
    ip: str
    router: str


@dataclass
class Lectura:
    """Lo que se vio en una vuelta. ``fallan``: nombres de las placas sin internet."""
    placas: tuple[str, ...]
    fallan: tuple[str, ...] = ()
    donde: str = ""  # vacío = todo bien


@dataclass
class _Corte:
    inicio: float
    donde: str
    fallan: set[str] = field(default_factory=set)
    programa: str = ""


# --- Preguntas a la red ------------------------------------------------------------------------------------

def leer_rutas(salida: str, nombres: dict[str, str]) -> list[Placa]:
    """Las placas con salida a internet según ``route print 0.0.0.0``; ``nombres``: {ip: nombre de Windows}."""
    placas: dict[str, Placa] = {}
    for linea in salida.splitlines():
        partes = linea.split()
        if len(partes) == 5 and partes[0] == partes[1] == "0.0.0.0" and re.fullmatch(r"[\d.]+", partes[2]):
            router, ip = partes[2], partes[3]
            if ip in nombres:
                placas.setdefault(ip, Placa("Wi-Fi" if _WIFI.search(nombres[ip]) else "cable", ip, router))
    return list(placas.values())


def placas_activas() -> list[Placa]:
    import psutil

    nombres = {d.address: placa for placa, direcciones in psutil.net_if_addrs().items() for d in direcciones
               if d.family == socket.AF_INET}
    r = subprocess.run(["route", "print", "0.0.0.0"], capture_output=True, text=True, encoding="cp850",
                       errors="replace", timeout=10, creationflags=SIN_VENTANA, check=False)
    return leer_rutas(r.stdout, nombres)


def llega_a_internet(ip: str, espera: float = 2.0) -> bool:
    for destino in DESTINOS:
        try:
            with socket.create_connection(destino, espera, (ip, 0)):
                return True
        except OSError:
            continue
    return False


def dns_responde(ip: str, router: str, espera: float = 2.0) -> bool:
    pregunta = struct.pack(">6H", 0x4A56, 0x0100, 1, 0, 0, 0) + b"\x06google\x03com\x00\x00\x01\x00\x01"
    for _ in range(2):
        with contextlib.suppress(OSError), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(espera)
            s.bind((ip, 0))
            s.sendto(pregunta, (router, 53))
            if s.recvfrom(512)[0][:2] == pregunta[:2]:
                return True
    return False


def ping(destino: str, origen: str, espera_ms: int = 1000) -> bool:
    """Un eco ICMP saliendo por ``origen``, sin abrir un proceso. «Destino inaccesible» no cuenta como respuesta."""
    api = ctypes.WinDLL("iphlpapi")
    api.IcmpCreateFile.restype = ctypes.c_void_p
    api.IcmpCloseHandle.argtypes = [ctypes.c_void_p]
    api.IcmpSendEcho2Ex.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                    ctypes.c_uint32, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_ushort,
                                    ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32]
    canal = api.IcmpCreateFile()
    if canal is None or canal == ctypes.c_void_p(-1).value:
        return False
    try:
        def numero(ip: str) -> int:
            return struct.unpack("<I", socket.inet_aton(ip))[0]

        respuesta = ctypes.create_string_buffer(256)
        cuantas = api.IcmpSendEcho2Ex(canal, None, None, None, numero(origen), numero(destino), b"jarvis", 6, None,
                                      respuesta, len(respuesta), espera_ms)
        return cuantas > 0 and struct.unpack_from("<I", respuesta.raw, 4)[0] == 0  # Status 0 = IP_SUCCESS
    finally:
        api.IcmpCloseHandle(canal)


def router_responde(ip: str, router: str) -> bool:
    if ping(router, ip):
        return True
    try:
        with socket.create_connection((router, 80), 1.5, (ip, 0)):
            return True
    except ConnectionRefusedError:
        return True  # contestó, aunque no tenga página
    except OSError:
        return False


def programa_con_mas_puertos() -> str:
    """«steam (120 de 340 puertos UDP)»: el que más puertos UDP tiene abiertos y el total."""
    import psutil

    por_programa: Counter[str] = Counter()
    nombres: dict[int, str] = {}
    for conexion in psutil.net_connections(kind="udp"):
        pid = conexion.pid or 0
        if pid not in nombres:
            try:
                nombres[pid] = psutil.Process(pid).name().removesuffix(".exe")
            except psutil.Error:
                nombres[pid] = "?"
        por_programa[nombres[pid]] += 1
    if not por_programa:
        return ""
    nombre, cuantos = por_programa.most_common(1)[0]
    return f"{nombre} ({cuantos} de {sum(por_programa.values())} puertos UDP)"


def avisos_de_windows(segundos: float) -> str:
    """Lo que anotó Tcpip en ese rato: IP repetida (4199) o sin puertos libres (4231 y 4266)."""
    consulta = ("*[System[Provider[@Name='Tcpip'] and (EventID=4199 or EventID=4231 or EventID=4266) and "
                f"TimeCreated[timediff(@SystemTime) <= {int(segundos * 1000)}]]]")
    r = subprocess.run(["wevtutil", "qe", "System", f"/q:{consulta}", "/c:20", "/rd:true", "/f:xml"],
                       capture_output=True, text=True, errors="replace", timeout=15, creationflags=SIN_VENTANA,
                       check=False)
    return leer_avisos(r.stdout)


def leer_avisos(xml: str) -> str:
    numeros = set(re.findall(r"<EventID[^>]*>(\d+)</EventID>", xml))
    partes = []
    if "4199" in numeros:
        partes.append("IP repetida")
    if numeros & {"4231", "4266"}:
        partes.append("la PC se quedó sin puertos")
    return ", ".join(partes)


# --- El vigilante ------------------------------------------------------------------------------------------

class VigilanteCortes:
    """``base``: ``jarvis_homelab.Base``; ``vecinos``: IP de otros aparatos de casa vistos hace poco."""

    def __init__(self, base, vecinos: Callable[[], list[str]] = lambda: [], *,
                 placas: Callable[[], list[Placa]] = placas_activas,
                 internet: Callable[[str], bool] = llega_a_internet,
                 dns: Callable[[str, str], bool] = dns_responde,
                 router: Callable[[str, str], bool] = router_responde,
                 eco: Callable[[str, str], bool] = ping,
                 programa: Callable[[], str] = programa_con_mas_puertos,
                 avisos: Callable[[float], str] = avisos_de_windows,
                 reloj: Callable[[], float] = time.time) -> None:
        self.base = base
        self._vecinos, self._leer_placas, self._internet, self._dns = vecinos, placas, internet, dns
        self._router, self._eco, self._programa, self._avisos, self._reloj = router, eco, programa, avisos, reloj
        self._detener = threading.Event()
        self._placas: list[Placa] = []
        self._placas_leidas = 0.0
        self._dns_anduvo: set[str] = set()  # routers que alguna vez resolvieron nombres
        self._sospecha: tuple[float, Lectura] | None = None
        self._corte: _Corte | None = None
        self._ultima: float | None = None
        self.hay_internet: bool | None = None  # None hasta la primera lectura

    def iniciar(self) -> None:
        self.base.cerrar_cortes_abiertos()
        threading.Thread(target=self._bucle, name="JarvisCortes", daemon=True).start()

    def detener(self) -> None:
        self._detener.set()

    def _bucle(self) -> None:
        espera = PRIMERA_ESPERA
        while not self._detener.wait(espera):
            try:
                self.revisar()
            except Exception:
                log.debug("Cortes: no pude revisar la red.", exc_info=True)
            espera = INTERVALO_CORTE if self._corte or self._sospecha else INTERVALO

    # Una vuelta

    def leer(self) -> Lectura:
        ahora = self._reloj()
        if not self._placas or ahora - self._placas_leidas >= CADA_PLACAS or self._sospecha or self._corte:
            self._placas, self._placas_leidas = self._leer_placas(), ahora
        placas = self._placas
        nombres = tuple(p.nombre for p in placas)
        if not placas:
            return Lectura((), (), "red")
        with ThreadPoolExecutor(max_workers=max(2, len(placas)), thread_name_prefix="JarvisCortes") as hilos:
            con_internet = list(hilos.map(lambda p: self._internet(p.ip), placas))
            fallan = [p for p, ok in zip(placas, con_internet, strict=True) if not ok]
            if not fallan:
                return self._leer_dns(placas, nombres)
            caidas = tuple(p.nombre for p in fallan)
            if len(fallan) < len(placas):
                return Lectura(nombres, caidas, "placa")
            if any(hilos.map(lambda p: self._router(p.ip, p.router), placas)):
                return Lectura(nombres, caidas, "internet")
        routers = {p.router for p in placas} | {p.ip for p in placas}
        vecinos = [ip for ip in self._vecinos() if ip not in routers][:6]
        if vecinos:
            with ThreadPoolExecutor(max_workers=6, thread_name_prefix="JarvisCortes") as hilos:
                if any(hilos.map(lambda ip: self._eco(ip, placas[0].ip), vecinos)):
                    return Lectura(nombres, caidas, "router")
        return Lectura(nombres, caidas, "red")

    def _leer_dns(self, placas: list[Placa], nombres: tuple[str, ...]) -> Lectura:
        """Con internet: ¿el router resuelve nombres? Uno que nunca lo hizo (DNS propio en la PC) no cuenta."""
        placa = placas[0]
        if self._dns(placa.ip, placa.router):
            self._dns_anduvo.add(placa.router)
        elif placa.router in self._dns_anduvo:
            return Lectura(nombres, nombres, "dns")
        return Lectura(nombres)

    def revisar(self) -> None:
        antes = self._ultima
        inicio = self._reloj()
        if antes is not None and inicio - antes > SALTO_SUSPENSION:
            # La PC estuvo suspendida: lo que estaba abierto termina donde se lo vio por última vez.
            self._cerrar(antes)
            self._sospecha = None
            self._placas = []
        lectura = self.leer()
        self._ultima = ahora = self._reloj()
        if not lectura.donde:
            self.hay_internet = True
            self._sospecha = None
            self._cerrar(ahora)
            return
        if self._corte is None:
            if self._sospecha is None:
                self._sospecha = (inicio, lectura)  # espera una segunda lectura mala
                return
            empezo, primera = self._sospecha
            self._sospecha = None
            self._abrir(empezo, max(primera, lectura, key=lambda x: GRAVEDAD.index(x.donde)))
        self._seguir(ahora, lectura)

    def _abrir(self, inicio: float, lectura: Lectura) -> None:
        try:
            programa = self._programa()
        except Exception:
            programa = ""
        self._corte = _Corte(inicio, lectura.donde, set(lectura.fallan), programa)
        log.warning("Corte de red: %s%s.", DONDE[lectura.donde],
                    f" (falla: {', '.join(lectura.fallan)})" if lectura.fallan else "")

    def _seguir(self, ahora: float, lectura: Lectura) -> None:
        corte = self._corte
        corte.fallan |= set(lectura.fallan)
        corte.donde = max(corte.donde, lectura.donde, key=GRAVEDAD.index)
        self.hay_internet = lectura.donde == "placa"
        self.base.guardar_corte(corte.inicio, None, ahora, corte.donde, " y ".join(sorted(corte.fallan)),
                                corte.programa, "")

    def _cerrar(self, fin: float) -> None:
        corte, self._corte = self._corte, None
        if corte is None:
            return
        try:
            avisos = self._avisos(self._reloj() - corte.inicio + 120)
        except Exception:
            avisos = ""
        self.base.guardar_corte(corte.inicio, fin, fin, corte.donde, " y ".join(sorted(corte.fallan)),
                                corte.programa, avisos)
        log.warning("Volvió la red: el corte duró %d s (%s). Más puertos: %s. Windows: %s.", fin - corte.inicio,
                    DONDE[corte.donde], corte.programa or "sin datos", avisos or "sin avisos")


# --- Textos ------------------------------------------------------------------------------------------------

DONDE = {
    "placa": "falló una sola conexión de la PC",
    "dns": "el router no resolvía nombres",
    "internet": "el router andaba, pero sin internet",
    "router": "el router no contestaba y el resto de la red sí",
    "red": "la PC no llegaba a nada de la red",
    "router2": "el segundo router no contestaba",  # lo anota jarvis_router2
    "": "la PC se quedó sin conexión",
}


def describir(corte) -> tuple[str, str]:
    """(título, detalle) de una fila de ``Base.cortes_detallados`` para la sección Red."""
    from jarvis_homelab import duracion

    inicio, fin, donde, conexiones, programa, avisos = corte
    titulo = time.strftime("%d/%m a las %H:%M:%S", time.localtime(inicio))
    titulo += f" · {duracion(fin - inicio)}" if fin is not None else " · sigue ahora"
    detalle = DONDE.get(donde, donde)
    if donde == "router2":  # ``conexiones``: los que cayeron con él; ``avisos``: por qué parece ser
        detalle += (f" · cayeron con él: {conexiones}" if conexiones else "") + (f" · {avisos}" if avisos else "")
        return titulo, detalle[:1].upper() + detalle[1:]
    if conexiones:
        detalle += f" · falló: {conexiones}"
    if avisos:
        detalle += f" · Windows avisó: {avisos}"
    if programa:
        detalle += f" · más puertos: {programa}"
    return titulo, detalle[:1].upper() + detalle[1:]


def resumen_causas(cortes: list) -> str:
    """«Dónde falló: 3 veces el router no contestaba…; 1 vez…» (vacío si no hay nada que contar)."""
    cuenta = Counter(c[2] for c in cortes if c[2])
    if not cuenta:
        return ""
    return "Dónde falló: " + "; ".join(
        f"{n} {'vez' if n == 1 else 'veces'} {DONDE.get(donde, donde)}" for donde, n in cuenta.most_common()) + "."
