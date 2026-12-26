"""HOME LAB (2026-12-06, pedido del usuario): la red de la casa en un solo lugar.

Decisiones del usuario: una sección nueva «Red» que junta lo que ya había (internet, cámaras, Docker, servicios
de Jarvis) con lo nuevo; la velocidad de internet solo cuando la pide; los aparatos nuevos en el wifi se avisan
en la PC y en el celular.

- **Cortes de internet**: los detecta ``jarvis_cortes`` (2026-12-23), que pregunta de verdad a internet por cada
  placa y anota dónde falló (``guardar_corte``). Sin esa vigilancia los avisa ``jarvis_disparadores``
  (``registrar_corte`` / ``registrar_vuelta``), que solo ve la PC desconectada.
- **Velocidad** (``medir_velocidad``): baja y sube datos de prueba de Cloudflare (``speed.cloudflare.com``; no
  se manda nada del usuario) y mide la latencia. Solo a pedido.
- **Aparatos** (``VigilanteAparatos``): cada ``INTERVALO_ESCANEO`` manda un datagrama a cada dirección de la red
  de casa (/24) para que Windows pregunte por ARP quién es, y lee la tabla con ``arp -a``. Un aparato es su MAC.
  La primera vez todos quedan como conocidos (sin avisos); después, uno que nunca se vio → ``red_aparato_nuevo``.
  Las cámaras, la tele, el router y esta PC se nombran solos. Las MAC «aleatorias» (bit local) suelen ser
  celulares o notebooks con la privacidad de wifi activada. En cada escaneo ``jarvis_identificar`` pregunta a
  cada aparato su nombre (UPnP, NetBIOS, mDNS, DNS) y busca el fabricante de la MAC (2026-12-07): van en
  ``descubierto`` y ``fabricante``, aparte del ``nombre`` que pone el usuario o Jarvis (que manda).
Todo se guarda en ``homelab.db`` (junto a Jarvis, en .gitignore).
"""

from __future__ import annotations

import contextlib
import logging
import re
import socket
import sqlite3
import subprocess
import threading
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)
INTERVALO_ESCANEO = 10 * 60.0
PRIMER_ESCANEO = 90.0
BAJADA_BYTES = 20_000_000
SUBIDA_BYTES = 5_000_000
URL_VELOCIDAD = "https://speed.cloudflare.com"
_MAC = re.compile(r"(?P<ip>\d+\.\d+\.\d+\.\d+)\s+(?P<mac>(?:[0-9a-f]{2}-){5}[0-9a-f]{2})\s+(?P<tipo>\S+)", re.I)


def ruta_db() -> Path:
    import jarvis_core

    return jarvis_core.APP_DIR / "homelab.db"


@dataclass(frozen=True)
class Aparato:
    mac: str
    ip: str
    nombre: str
    primera: float
    ultima: float
    conocido: bool
    descubierto: str = ""
    fabricante: str = ""

    @property
    def aleatoria(self) -> bool:
        """MAC con el bit de «administrada localmente»: privacidad de wifi (celulares, notebooks)."""
        try:
            return bool(int(self.mac[:2], 16) & 0x02)
        except ValueError:
            return False

    def en_linea(self, ahora: float, margen: float = INTERVALO_ESCANEO * 1.6) -> bool:
        return ahora - self.ultima <= margen


class Base:
    def __init__(self, ruta: Path | None = None) -> None:
        self.ruta = ruta or ruta_db()
        self._lock = threading.Lock()
        with self._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS aparatos (mac TEXT PRIMARY KEY, ip TEXT, nombre TEXT, primera REAL,
                                                     ultima REAL, conocido INTEGER);
                CREATE TABLE IF NOT EXISTS cortes (inicio REAL PRIMARY KEY, fin REAL);
                CREATE TABLE IF NOT EXISTS velocidades (momento REAL PRIMARY KEY, bajada REAL, subida REAL,
                                                        latencia REAL);
            """)
            columnas = {fila[1] for fila in db.execute("PRAGMA table_info(aparatos)")}
            for columna in ("descubierto", "fabricante"):
                if columna not in columnas:
                    db.execute(f"ALTER TABLE aparatos ADD COLUMN {columna} TEXT")
            # Nombre falso guardado hasta el 2026-12-26 (ver ``jarvis_identificar._DE_DOCKER``); el del usuario no se toca.
            db.execute("UPDATE aparatos SET descubierto = '' WHERE descubierto LIKE '%.docker.internal'")
            columnas = {fila[1] for fila in db.execute("PRAGMA table_info(cortes)")}
            for columna, tipo in (("visto", "REAL"), ("donde", "TEXT"), ("conexiones", "TEXT"),
                                  ("programa", "TEXT"), ("avisos", "TEXT")):
                if columna not in columnas:
                    db.execute(f"ALTER TABLE cortes ADD COLUMN {columna} {tipo}")

    @contextlib.contextmanager
    def _db(self):
        conexion = sqlite3.connect(self.ruta, timeout=10)
        try:
            with conexion:
                yield conexion
        finally:
            conexion.close()

    # --- Cortes de internet --------------------------------------------------------------------------

    def registrar_corte(self, momento: float | None = None) -> None:
        with self._lock, self._db() as db:
            abierto = db.execute("SELECT inicio FROM cortes WHERE fin IS NULL").fetchone()
            if abierto is None:
                db.execute("INSERT INTO cortes (inicio, fin) VALUES (?, NULL)", (momento or time.time(),))

    def registrar_vuelta(self, momento: float | None = None) -> float | None:
        """Cierra el corte abierto; devuelve cuántos segundos duró (o None si no había)."""
        momento = momento or time.time()
        with self._lock, self._db() as db:
            abierto = db.execute("SELECT inicio FROM cortes WHERE fin IS NULL").fetchone()
            if abierto is None:
                return None
            db.execute("UPDATE cortes SET fin = ? WHERE inicio = ?", (momento, abierto[0]))
            return momento - abierto[0]

    def guardar_corte(self, inicio: float, fin: float | None, visto: float, donde: str, conexiones: str,
                      programa: str, avisos: str) -> None:
        """Un corte de ``jarvis_cortes``: se reescribe mientras dura (``visto``: la última lectura mala)."""
        with self._lock, self._db() as db:
            db.execute("INSERT OR REPLACE INTO cortes (inicio, fin, visto, donde, conexiones, programa, avisos) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?)", (inicio, fin, visto, donde, conexiones, programa, avisos))

    def cerrar_cortes_abiertos(self) -> None:
        """Al arrancar: un corte que quedó abierto (Jarvis se cerró en el medio) termina donde se lo vio."""
        with self._lock, self._db() as db:
            db.execute("UPDATE cortes SET fin = COALESCE(visto, inicio) WHERE fin IS NULL")

    def cortes(self, desde: float) -> list[tuple[float, float | None]]:
        """Los que dejaron a la PC sin internet (no los de una sola placa con la otra andando ni los del segundo router)."""
        with self._db() as db:
            return db.execute("SELECT inicio, fin FROM cortes WHERE (inicio >= ? OR fin IS NULL) "
                              "AND COALESCE(donde, '') NOT IN ('placa', 'router2') ORDER BY inicio", (desde,)).fetchall()

    def cortes_detallados(self, desde: float) -> list[tuple[float, float | None, str, str, str, str]]:
        """(inicio, fin, dónde, conexiones, programa, avisos) de todos, el más nuevo primero."""
        with self._db() as db:
            return db.execute("SELECT inicio, fin, COALESCE(donde, ''), COALESCE(conexiones, ''), "
                              "COALESCE(programa, ''), COALESCE(avisos, '') FROM cortes "
                              "WHERE inicio >= ? OR fin IS NULL ORDER BY inicio DESC", (desde,)).fetchall()

    # --- Velocidad -----------------------------------------------------------------------------------

    def guardar_velocidad(self, bajada: float, subida: float | None, latencia: float | None,
                          momento: float | None = None) -> None:
        with self._lock, self._db() as db:
            db.execute("INSERT OR REPLACE INTO velocidades VALUES (?, ?, ?, ?)",
                       (momento or time.time(), bajada, subida, latencia))

    def velocidades(self, cuantas: int = 10) -> list[tuple[float, float, float | None, float | None]]:
        with self._db() as db:
            return db.execute("SELECT momento, bajada, subida, latencia FROM velocidades ORDER BY momento DESC "
                              "LIMIT ?", (cuantas,)).fetchall()

    # --- Aparatos ------------------------------------------------------------------------------------

    def aparatos(self) -> list[Aparato]:
        with self._db() as db:
            filas = db.execute("SELECT mac, ip, nombre, primera, ultima, conocido, descubierto, fabricante "
                               "FROM aparatos").fetchall()
        return sorted((Aparato(m, i, n or "", p, u, bool(c), d or "", f or "") for m, i, n, p, u, c, d, f in filas),
                      key=lambda a: (a.conocido, tuple(int(x) for x in a.ip.split(".")) if a.ip else ()))

    def actualizar_aparatos(self, vistos: dict[str, str], nombres: dict[str, str], momento: float | None = None,
                            identidades: dict[str, tuple[str, str]] | None = None) -> list[Aparato]:
        """``vistos``: {mac: ip} de este escaneo; ``nombres``: {ip o mac: nombre} de lo que Jarvis ya conoce
        (cámaras, tele, router, esta PC; la MAC en cualquier formato); ``identidades``: {mac: (nombre descubierto,
        fabricante)} de ``jarvis_identificar`` (lo vacío no borra lo que ya se sabía). Devuelve los aparatos nunca
        vistos (vacío la primera vez: todo queda conocido)."""
        identidades = identidades or {}
        momento = momento or time.time()
        nombres = {normalizar_mac(k) if _ES_MAC.match(k) else k: n for k, n in nombres.items()}
        nuevos = []
        with self._lock, self._db() as db:
            primera_vez = db.execute("SELECT COUNT(*) FROM aparatos").fetchone()[0] == 0
            for mac, ip in vistos.items():
                fila = db.execute("SELECT nombre, descubierto, fabricante FROM aparatos WHERE mac = ?",
                                  (mac,)).fetchone()
                nombre_auto = nombres.get(normalizar_mac(mac)) or nombres.get(ip, "")
                descubierto, fabricante = identidades.get(mac, ("", ""))
                if fila is None:
                    conocido = primera_vez or bool(nombre_auto)
                    db.execute("INSERT INTO aparatos (mac, ip, nombre, primera, ultima, conocido, descubierto, "
                               "fabricante) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                               (mac, ip, nombre_auto, momento, momento, int(conocido), descubierto, fabricante))
                    if not conocido:
                        nuevos.append(Aparato(mac, ip, nombre_auto, momento, momento, False, descubierto, fabricante))
                else:
                    db.execute("UPDATE aparatos SET ip = ?, ultima = ?, nombre = ?, descubierto = ?, fabricante = ? "
                               "WHERE mac = ?", (ip, momento, fila[0] or nombre_auto, descubierto or fila[1] or "",
                                                 fabricante or fila[2] or "", mac))
        return nuevos

    def nombrar(self, mac: str, nombre: str) -> None:
        with self._lock, self._db() as db:
            db.execute("UPDATE aparatos SET nombre = ?, conocido = 1 WHERE mac = ?", (nombre.strip()[:60], mac))

    def limpiar_nombres_por_ip(self, macs_tele: list[str], esta_pc: str) -> list[str]:
        """Una sola vez (2026-12-26). La tele cambia mucho de IP y se la nombraba también por la IP guardada: quedaban como
        «Tele» un enchufe, un foco y el celular del usuario. Y los de MAC privada que tomaron una IP que fue de esta PC quedaron
        con el nombre de la PC. Devuelve las MAC corregidas. Sin las MAC de la tele no toca nada (se prueba al otro arranque)."""
        if not macs_tele:
            return []
        teles = {normalizar_mac(m) for m in macs_tele}
        corregidos = []
        with self._lock, self._db() as db:
            if db.execute("PRAGMA user_version").fetchone()[0] >= 1:
                return []
            for mac, nombre, descubierto in db.execute("SELECT mac, nombre, descubierto FROM aparatos").fetchall():
                privada = bool(int(mac[:2], 16) & 0x02)
                nuevo = "" if nombre == "Tele" and mac not in teles else nombre
                visto = "" if privada and (descubierto or "").casefold() == esta_pc.casefold() else descubierto
                if (nuevo, visto) != (nombre, descubierto):
                    db.execute("UPDATE aparatos SET nombre = ?, descubierto = ? WHERE mac = ?", (nuevo, visto, mac))
                    corregidos.append(mac)
            db.execute("PRAGMA user_version = 1")
        return corregidos

    def marcar_conocido(self, mac: str) -> None:
        with self._lock, self._db() as db:
            db.execute("UPDATE aparatos SET conocido = 1 WHERE mac = ?", (mac,))

    def olvidar(self, mac: str) -> None:
        with self._lock, self._db() as db:
            db.execute("DELETE FROM aparatos WHERE mac = ?", (mac,))


_ES_MAC = re.compile(r"^[0-9a-fA-F]{2}([-:][0-9a-fA-F]{2}){5}$")


def normalizar_mac(mac: str) -> str:
    """«AA:BB:CC:00:00:10» → «aa-bb-cc-00-00-10» (el formato de ``arp -a``)."""
    return mac.strip().lower().replace(":", "-")


# --- Escaneo de la red -------------------------------------------------------------------------------------

def ip_local() -> str | None:
    """La IP de esta PC en la red que sale a internet (no manda nada: un socket UDP «conectado»)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("1.1.1.1", 80))
            return s.getsockname()[0]
    except OSError:
        return None


def leer_arp(salida: str, red: str) -> dict[str, str]:
    """{mac: ip} de la tabla ARP (``arp -a``) para las IP de ``red`` («192.168.1.»), sin difusión ni multicast."""
    vistos = {}
    for m in _MAC.finditer(salida):
        ip, mac = m.group("ip"), m.group("mac").lower()
        if not ip.startswith(red) or ip.endswith(".255") or mac in ("ff-ff-ff-ff-ff-ff",) or mac.startswith("01-00-5e"):
            continue
        vistos[mac] = ip
    return vistos


def escanear(ip: str | None = None, espera: float = 1.5) -> dict[str, str]:
    """Despierta la tabla ARP de toda la /24 y la lee: {mac: ip}. Unos 2 s, sin abrir procesos por dirección."""
    ip = ip or ip_local()
    if not ip:
        return {}
    red = ip.rsplit(".", 1)[0] + "."
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setblocking(False)
        for n in range(1, 255):
            try:
                s.sendto(b"", (f"{red}{n}", 9))  # puerto «discard»: alcanza con que Windows resuelva la MAC
            except OSError:
                pass
    time.sleep(espera)
    r = subprocess.run(["arp", "-a"], capture_output=True, text=True, encoding="cp850", errors="replace",
                       timeout=15, creationflags=SIN_VENTANA, check=False)
    vistos = leer_arp(r.stdout, red)
    return vistos


def puerta_de_enlace(ip: str | None) -> str | None:
    """El router suele ser .1 de la red; se confirma con ``route print`` si se puede."""
    if not ip:
        return None
    try:
        r = subprocess.run(["route", "print", "0.0.0.0"], capture_output=True, text=True, encoding="cp850",
                           errors="replace", timeout=10, creationflags=SIN_VENTANA, check=False)
        red = ip.rsplit(".", 1)[0] + "."
        for linea in r.stdout.splitlines():
            partes = linea.split()
            if len(partes) >= 3 and partes[0] == "0.0.0.0" and partes[2].startswith(red):
                return partes[2]
    except (OSError, subprocess.TimeoutExpired):
        pass
    return ip.rsplit(".", 1)[0] + ".1"


class VigilanteAparatos:
    """Cada ``INTERVALO_ESCANEO`` escanea la red y publica ``("red_aparato_nuevo", Aparato)`` por cada nuevo."""

    def __init__(self, base: Base, publicar: Callable[[tuple], None], nombres: Callable[[], dict[str, str]],
                 *, escanear_: Callable[[], dict[str, str]] = escanear, libre: Callable[[], bool] = lambda: True,
                 identificar: Callable[[dict[str, str]], dict[str, tuple[str, str]]] = lambda _vistos: {}) -> None:
        self.base = base
        self._publicar = publicar
        self._nombres = nombres
        self._escanear = escanear_
        self._libre = libre
        self._identificar = identificar
        self._detener = threading.Event()
        self._ahora = threading.Event()
        self.ultimo: float | None = None

    def revisar(self) -> list[Aparato]:
        vistos = self._escanear()
        if not vistos:
            return []
        try:
            identidades = self._identificar(vistos)
        except Exception:
            log.debug("Red: no pude identificar los aparatos.", exc_info=True)
            identidades = {}
        nuevos = self.base.actualizar_aparatos(vistos, self._nombres(), identidades=identidades)
        self.ultimo = time.time()
        for aparato in nuevos:
            log.info("Red: aparato nuevo en %s.", aparato.ip)
            self._publicar(("red_aparato_nuevo", aparato))
        return nuevos

    def iniciar(self) -> None:
        threading.Thread(target=self._bucle, name="JarvisRedAparatos", daemon=True).start()

    def escanear_ya(self) -> None:
        self._ahora.set()

    def detener(self) -> None:
        self._detener.set()
        self._ahora.set()

    def _bucle(self) -> None:
        espera = PRIMER_ESCANEO
        while not self._detener.is_set():
            self._ahora.wait(espera)
            self._ahora.clear()
            if self._detener.is_set():
                return
            espera = INTERVALO_ESCANEO
            if not self._libre():
                continue
            try:
                self.revisar()
            except Exception:
                log.debug("Red: no se pudo escanear.", exc_info=True)


# --- Velocidad de internet (a pedido) ----------------------------------------------------------------------

def medir_velocidad(*, abrir=urllib.request.urlopen, reloj=time.monotonic) -> tuple[float, float | None, float]:
    """(bajada en Mbit/s, subida en Mbit/s o None si falló, latencia en ms). Bloquea unos 10–30 s."""
    pedido = urllib.request.Request(f"{URL_VELOCIDAD}/__down?bytes=0", headers={"User-Agent": "Jarvis"})
    latencias = []
    for _ in range(3):
        inicio = reloj()
        with abrir(pedido, timeout=10) as r:
            r.read()
        latencias.append((reloj() - inicio) * 1000)
    latencia = min(latencias)
    pedido = urllib.request.Request(f"{URL_VELOCIDAD}/__down?bytes={BAJADA_BYTES}", headers={"User-Agent": "Jarvis"})
    inicio = reloj()
    total = 0
    with abrir(pedido, timeout=60) as r:
        while True:
            bloque = r.read(256 * 1024)
            if not bloque:
                break
            total += len(bloque)
    bajada = total * 8 / max(0.001, reloj() - inicio) / 1_000_000
    subida = None
    try:
        datos = b"0" * SUBIDA_BYTES
        pedido = urllib.request.Request(f"{URL_VELOCIDAD}/__up", data=datos, method="POST",
                                        headers={"User-Agent": "Jarvis", "Content-Type": "application/octet-stream"})
        inicio = reloj()
        with abrir(pedido, timeout=60) as r:
            r.read()
        subida = len(datos) * 8 / max(0.001, reloj() - inicio) / 1_000_000
    except Exception as error:
        log.info("Velocidad: no pude medir la subida (%s).", error)
    return bajada, subida, latencia


# --- Textos para el usuario --------------------------------------------------------------------------------

def duracion(segundos: float) -> str:
    segundos = int(segundos)
    if segundos < 90:
        return f"{segundos} s"
    if segundos < 3600:
        return f"{round(segundos / 60)} min"
    horas, resto = divmod(segundos, 3600)
    return f"{horas} h {round(resto / 60)} min" if resto >= 60 else f"{horas} h"


def resumen_cortes(cortes: list[tuple[float, float | None]], ahora: float, dias: int = 7) -> str:
    if not cortes:
        return f"Internet no se cortó en los últimos {dias} días."
    abiertos = [c for c in cortes if c[1] is None]
    cerrados = [c for c in cortes if c[1] is not None]
    total = sum(fin - inicio for inicio, fin in cerrados)
    partes = []
    if cerrados:
        ultimo = cerrados[-1]
        partes.append(f"En los últimos {dias} días internet se cortó {len(cerrados)} "
                      f"{'vez' if len(cerrados) == 1 else 'veces'}, {duracion(total)} en total. El último, el "
                      f"{time.strftime('%d/%m a las %H:%M', time.localtime(ultimo[0]))}, duró {duracion(ultimo[1] - ultimo[0])}.")
    if abiertos:
        partes.append(f"Ahora no hay internet (desde hace {duracion(ahora - abiertos[0][0])}).")
    return " ".join(partes)


def texto_velocidad(bajada: float, subida: float | None, latencia: float | None) -> str:
    texto = f"Bajada {bajada:.0f} Mbit/s"
    if subida is not None:
        texto += f", subida {subida:.0f} Mbit/s"
    if latencia is not None:
        texto += f", latencia {latencia:.0f} ms"
    return texto + "."


def nombre_aparato(a: Aparato, *, corto: bool = False) -> str:
    """El nombre del usuario o de Jarvis, si no el descubierto, con el fabricante si suma («Router (TP-Link)»)."""
    nombre = a.nombre or a.descubierto
    if nombre:
        if a.fabricante and a.fabricante.split()[0].casefold() not in nombre.casefold():
            return f"{nombre} ({a.fabricante})"
        return nombre
    if a.fabricante:
        return f"Aparato {a.fabricante}"
    if a.aleatoria:
        return "Sin nombre (celular o notebook)" if corto else "Aparato sin nombre (privacidad de wifi: celular o notebook)"
    return "Sin nombre" if corto else "Aparato sin nombre"


def describir_aparato(a: Aparato) -> str:
    return f"{nombre_aparato(a)} · {a.ip}"


# --- Órdenes directas ---------------------------------------------------------------------------------------

def _normal(texto: str) -> str:
    import unicodedata

    texto = unicodedata.normalize("NFKD", (texto or "").casefold())
    return " ".join("".join(c for c in texto if not unicodedata.combining(c)).split())


_VELOCIDAD = re.compile(r"^(?:jarvis\s+)?(?:que\s+velocidad\s+(?:tiene|hay\s+de|de)\s+(?:el\s+)?internet|"
                        r"medi(?:me)?\s+(?:la\s+)?velocidad\s+(?:de(?:l)?\s+)?internet|(?:hace|haceme)\s+un\s+test\s+de\s+"
                        r"velocidad|test\s+de\s+velocidad|cuanto\s+(?:me\s+)?anda\s+internet)$")
_APARATOS = re.compile(r"^(?:jarvis\s+)?(?:que|cuantos)\s+(?:aparatos|dispositivos|equipos)\s+(?:hay\s+)?"
                       r"(?:estan\s+)?(?:conectados?\s+)?(?:a|en)\s+(?:la\s+red|el\s+wifi|el\s+wi\s+fi|internet)$")
_CORTES = re.compile(r"^(?:jarvis\s+)?(?:cuantas\s+veces\s+se\s+(?:corto|cayo)\s+(?:el\s+)?internet"
                     r"(?:\s+esta\s+semana)?|se\s+(?:corto|cayo)\s+(?:el\s+)?internet(?:\s+(?:hoy|esta\s+semana|anoche))?"
                     r"|como\s+(?:anda|esta)\s+(?:el\s+)?internet|como\s+esta\s+la\s+red"
                     r"|por\s+que\s+se\s+(?:corta|corto|cae|cayo)\s+(?:el\s+)?internet"
                     r"|(?:como\s+(?:anda|esta)|anda|se\s+(?:cayo|corto)|cuantas\s+veces\s+se\s+(?:cayo|corto))\s+el\s+"
                     r"(?:segundo|otro)\s+router(?:\s+(?:hoy|esta\s+semana|anoche))?"
                     r"|(?:mostra(?:me)?|muestra(?:me)?|decime|dime)\s+los\s+cortes\s+(?:de\s+(?:la\s+)?(?:red|internet)))$")


def detectar(texto: str) -> tuple[str, dict] | None:
    consulta = " ".join(re.sub(r"[^\w\s]", " ", _normal(texto)).split())
    if _VELOCIDAD.fullmatch(consulta):
        return "internet_speed", {}
    if _APARATOS.fullmatch(consulta):
        return "network_devices", {}
    if _CORTES.fullmatch(consulta):
        return "network_status", {}
    return None
