"""Focos inteligentes Tuya (AURA, 2026-12-15): prender, apagar, brillo, blanco, color, escenas, efectos,
temporizador, «no molestar» y la sincronización con la música (``jarvis_focos_musica``).

Sin Tkinter. Jarvis le habla a cada foco **dentro de la red de casa** con ``tinytuya`` (protocolo local de
Tuya, sin la nube). Los focos Positivo Casa Inteligente son Tuya; el del cuarto usa el protocolo 3.5 y estos
puntos de datos (DP): 20 encendido, 21 modo (white/colour/scene/music), 22 brillo y 23 temperatura (10-1000),
24 color (HSV en 12 hex), 25 escena, 26 temporizador (segundos hasta apagarse), 28 control en vivo (la música)
y 34 «no molestar» (tras un corte de luz no se prende solo de noche).

Cada foco está en ``focos.json``, junto a Jarvis y fuera de git porque tiene las claves locales:
``{"focos": [{"nombre", "lugar", "id", "ip", "clave", "version"}]}``. Los agrega el usuario desde AURA → Luces
(«Buscar focos nuevos», ``jarvis_focos_nube``) o ``importar_asistente`` con el ``devices.json`` de
``python -m tinytuya wizard``. Si un foco no responde, se lo busca de nuevo en la red por su id (el router pudo
cambiarle la IP) y se guarda la IP nueva.

Las luces de los ventiladores de la PC (``jarvis_ventiladores``, 2026-12-21) son un foco más de ``focos.json``, con id
``ventiladores-pc`` y sin red: ``_dispositivo`` devuelve uno que entiende las mismas órdenes. Se nombran «ventiladores»,
en plural: «la luz de la PC» es otro foco y «el ventilador», un enchufe.

Las órdenes directas («prendé la luz», «luz azul», «poné la luz del cuarto al 30 %», «escena lectura»,
«apagá la luz en 30 minutos», «sincronizá la luz con la música») solo se reconocen si hay focos configurados y
el lugar nombrado es uno de ellos: así «prendé la luz de la cámara 91» sigue yendo a las cámaras y «desactivá
la luz nocturna» a los ajustes de Windows.
"""

from __future__ import annotations

import colorsys
import json
import logging
import re
import threading
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import jarvis_core
import jarvis_lecturas
import jarvis_ventiladores
from jarvis_tuya_avisos import AVISOS, al_dia

ACCIONES = ("on", "off", "toggle", "brightness", "brighter", "dimmer", "color", "white", "scene", "timer",
            "do_not_disturb", "music", "music_add", "music_remove", "game")
PASO_BRILLO = 25  # «subí / bajá la luz»
ESPERA_SEGUNDOS = 4
ESPERA_REINTENTO_S = 0.8
MAX_MINUTOS = 24 * 60
# Categorías de Tuya que son luces: dj (foco), dd (tira), xdd (techo), fwd (ambiente), dc (cadena).
CATEGORIAS_LUZ = frozenset({"dj", "dd", "xdd", "fwd", "dc", "tgq", "tgkg"})

COLORES = {
    "rojo": (255, 0, 0), "verde": (0, 255, 0), "azul": (0, 0, 255), "amarillo": (255, 190, 0),
    "naranja": (255, 90, 0), "violeta": (140, 0, 255), "morado": (140, 0, 255), "lila": (190, 110, 255),
    "rosa": (255, 40, 150), "fucsia": (255, 0, 160), "celeste": (0, 170, 255), "cian": (0, 255, 255),
    "turquesa": (0, 255, 170),
}
# Femeninos y otras formas que se dicen: «luz roja», «luz amarilla».
_FORMAS_COLOR = {"roja": "rojo", "amarilla": "amarillo", "morada": "morado", "rosada": "rosa",
                 "rosado": "rosa", "purpura": "violeta", "magenta": "fucsia",
                 # «Luz a sol» (2026-12-15, Whisper; fue a la IA: 16 s).
                 "a sol": "azul", "asul": "azul"}
# Temperatura del blanco, 0 (cálido) a 100 (frío).
TEMPERATURAS = {"calida": 0, "calido": 0, "neutra": 50, "neutro": 50, "natural": 50, "fria": 100, "frio": 100}

# Escenas de fábrica de los focos Tuya (las de Smart Life), DP 25: número de escena (2 hex) y, por cada paso,
# duración del paso y de la transición (2+2 hex), cambio (00 fijo, 01 salto, 02 degradé), H, S, V (4+4+4 hex,
# 0-360 / 0-1000) y brillo y temperatura del blanco (4+4 hex). «Suave» coincide con la que traía el foco.
ESCENAS = {
    "noche": "000e0d0000000000000000c80000",
    "lectura": "010e0d0000000000000003e801f4",
    "trabajo": "020e0d0000000000000003e803e8",
    "ocio": "030e0d0000000000000001f401f4",
    "suave": "04464602007803e803e800000000464602007803e8000a00000000",
    "colorido": ("05464601000003e803e800000000464601007803e803e80000000046460100f003e803e800000000"
                 "464601003d03e803e80000000046460100ae03e803e800000000464601011303e803e800000000"),
    "deslumbrante": "06464601000003e803e800000000464601007803e803e80000000046460100f003e803e800000000",
    "hermoso": ("07464602000003e803e800000000464602007803e803e80000000046460200f003e803e800000000"
                "464602003d03e803e80000000046460200ae03e803e800000000464602011303e803e800000000"),
}
# Efectos propios de Jarvis (escenas 8 en adelante): cambio (1 salto, 2 degradé) y pasos (H, S, V) o
# ("blanco", brillo, temperatura). «respirar» usa el color que se elija.
EFECTOS: dict[str, tuple[int, tuple]] = {
    "arcoiris": (2, ((0, 1000, 1000), (60, 1000, 1000), (120, 1000, 1000), (180, 1000, 1000), (240, 1000, 1000),
                     (300, 1000, 1000))),
    "fuego": (2, ((0, 1000, 1000), (22, 1000, 750), (35, 1000, 1000), (10, 1000, 550))),
    "oceano": (2, ((180, 1000, 1000), (205, 1000, 650), (225, 1000, 1000), (190, 750, 800))),
    "atardecer": (2, ((15, 1000, 1000), (330, 700, 850), (275, 800, 600), (30, 900, 900))),
    "bosque": (2, ((95, 1000, 800), (130, 900, 1000), (70, 900, 700), (150, 800, 900))),
    "fiesta": (1, ((300, 1000, 1000), (60, 1000, 1000), (180, 1000, 1000), (0, 1000, 1000), (120, 1000, 1000),
                   (240, 1000, 1000))),
    "policia": (1, ((0, 1000, 1000), (240, 1000, 1000))),
    "vela": (2, (("blanco", 650, 0), ("blanco", 380, 0), ("blanco", 800, 80), ("blanco", 450, 0))),
    "respirar": (2, ()),
    # 2026-12-27. Las nuevas van siempre al final: el número de escena sale del orden. Un cuarto valor es cuánto dura ese
    # paso comparado con los demás (el relámpago).
    "aurora": (2, ((150, 1000, 900), (175, 900, 1000), (265, 800, 900), (130, 1000, 500))),
    "lava": (2, ((0, 1000, 1000), (12, 1000, 600), (28, 1000, 1000), (355, 1000, 300))),
    "neon": (2, ((310, 1000, 1000), (270, 1000, 800), (185, 1000, 1000), (230, 1000, 900))),
    "galaxia": (2, ((265, 950, 700), (235, 1000, 300), (300, 800, 1000), (215, 700, 900), (250, 1000, 200))),
    "hielo": (2, ((195, 350, 1000), (205, 900, 750), (185, 150, 1000), (215, 1000, 500))),
    "tormenta": (1, ((225, 900, 280), (210, 80, 1000, 0.1), (225, 900, 120, 0.2), (210, 80, 1000, 0.1), (232, 950, 180))),
    "cometa": (2, ((195, 600, 1000), (205, 1000, 450), (215, 1000, 120), (220, 1000, 20), (220, 1000, 20))),
    "caramelo": (2, ((330, 550, 1000), (190, 450, 1000), (50, 500, 1000), (280, 400, 1000))),
    "tropical": (2, ((325, 1000, 1000), (25, 1000, 1000), (170, 1000, 900))),
    "navidad": (2, ((0, 1000, 1000), (120, 1000, 900), (40, 900, 1000), (120, 1000, 300))),
    "matrix": (2, ((120, 1000, 1000), (125, 1000, 350), (130, 1000, 80), (120, 1000, 30))),
    "argentina": (2, ((195, 750, 1000), (195, 100, 1000), (45, 900, 1000), (195, 100, 1000))),
    "luna": (2, (("blanco", 500, 100), ("blanco", 120, 70))),
}
# Cómo se mueve una escena en un ventilador (en un foco, los pasos van uno tras otro): las que no están acá giran o, si
# son de un solo tono, laten enteras. «sube» y «baja» recorren el aro de una punta a la otra, «chispea» enciende cada LED
# por su cuenta y «late» cambia el ventilador entero.
MOVIMIENTOS = {"aurora": "sube", "lava": "sube", "matrix": "baja", "galaxia": "chispea", "navidad": "chispea",
               "tormenta": "late"}
NOMBRES_ESCENA = {
    "noche": "Noche", "lectura": "Lectura", "trabajo": "Trabajo", "ocio": "Ocio", "suave": "Suave",
    "colorido": "Colorido", "deslumbrante": "Deslumbrante", "hermoso": "Hermoso", "arcoiris": "Arcoíris",
    "fuego": "Fuego", "oceano": "Océano", "atardecer": "Atardecer", "bosque": "Bosque", "fiesta": "Fiesta",
    "policia": "Policía", "vela": "Vela", "respirar": "Respirar",
    "aurora": "Aurora", "lava": "Lava", "neon": "Neón", "galaxia": "Galaxia", "hielo": "Hielo", "tormenta": "Tormenta",
    "cometa": "Cometa", "caramelo": "Caramelo", "tropical": "Tropical", "navidad": "Navidad", "matrix": "Matrix",
    "argentina": "Argentina", "luna": "Luna",
}
TODAS_LAS_ESCENAS = tuple(ESCENAS) + tuple(EFECTOS)
# Formas de nombrar el mismo cuarto.
_SINONIMOS = ({"cuarto", "habitacion", "pieza", "dormitorio", "recamara"},)
_TODAS = {"todas", "todos", "todas las luces", "todos los focos", "las luces", "los focos", "toda la casa"}


class FocosNoConfigurados(RuntimeError):
    pass


class FocoNoEncontrado(ValueError):
    pass


@dataclass
class Foco:
    nombre: str
    id: str
    ip: str
    clave: str
    version: float = 3.5
    lugar: str = ""
    musica: bool = True  # sigue la música cuando no se dice qué luces (2026-12-24)

    @property
    def es_placa(self) -> bool:
        """Las luces de los ventiladores: van por la placa madre, no por la red."""
        return self.id == jarvis_ventiladores.ID


_lock = threading.Lock()
_guardar_una_ip = threading.Lock()
_candados: dict[str, threading.Lock] = {}


def candado(foco_id: str) -> threading.Lock:
    """Uno por foco: el control y la música no le hablan a la vez."""
    with _lock:
        return _candados.setdefault(foco_id, threading.Lock())


def ruta() -> Path:
    return Path(jarvis_core.APP_DIR) / "focos.json"


def _normalizar(texto: str) -> str:
    sin_tildes = "".join(c for c in unicodedata.normalize("NFD", texto.casefold())
                         if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^\w\s%#]", " ", sin_tildes).split())


def cargar(archivo: Path | None = None) -> list[Foco]:
    archivo = archivo or ruta()
    try:
        datos = json.loads(archivo.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        logging.warning("No se pudo leer %s.", archivo.name, exc_info=True)
        return []
    focos = []
    for item in datos.get("focos", []) if isinstance(datos, dict) else []:
        try:
            focos.append(Foco(str(item["nombre"]), str(item["id"]), str(item.get("ip") or ""),
                              str(item["clave"]), float(item.get("version") or 3.5), str(item.get("lugar") or ""),
                              item.get("musica") is not False))
        except (KeyError, TypeError, ValueError):
            logging.warning("Un foco de %s está incompleto: se ignora.", archivo.name)
    return focos


def guardar(focos: list[Foco], archivo: Path | None = None) -> None:
    archivo = archivo or ruta()
    datos = {"focos": [{"nombre": f.nombre, "lugar": f.lugar, "id": f.id, "ip": f.ip, "clave": f.clave,
                        "version": f.version, "musica": f.musica} for f in focos]}
    with _lock:
        temporal = archivo.with_suffix(".tmp")
        temporal.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
        temporal.replace(archivo)


def combinar(encontrados: list[dict], archivo: Path | None = None) -> tuple[list[Foco], list[Foco]]:
    """Suma a ``focos.json`` las luces de una lista de Tuya (``id``, ``key``, ``name``, ``category``, ``ip``,
    ``version``). Devuelve (nuevos, actualizados): a los conocidos solo se les renueva la clave (cambia si el
    foco se vuelve a configurar en la app), la IP y la versión; el nombre y el lugar que puso el usuario quedan."""
    focos = cargar(archivo)
    por_id = {f.id: f for f in focos}
    nuevos, actualizados = [], []
    for item in encontrados:
        if not item.get("key") or not item.get("id"):
            continue
        if item.get("category") and item["category"] not in CATEGORIAS_LUZ:
            continue
        previo = por_id.get(item["id"])
        version = float(item.get("version") or (previo.version if previo else 3.5))
        ip = str(item.get("ip") or (previo.ip if previo else ""))
        if previo is None:
            foco = Foco(str(item.get("name") or item["id"]).strip(), item["id"], ip, item["key"], version)
            focos.append(foco)
            nuevos.append(foco)
        elif (previo.clave, previo.ip, previo.version) != (item["key"], ip, version):
            previo.clave, previo.ip, previo.version = item["key"], ip, version
            actualizados.append(previo)
    if nuevos or actualizados:
        guardar(focos, archivo)
    return nuevos, actualizados


def sumar_placa(archivo: Path | None = None) -> Foco | None:
    """Suma las luces de los ventiladores si la placa madre las maneja y todavía no están. None: nada nuevo."""
    focos = cargar(archivo)
    if any(f.es_placa for f in focos) or not jarvis_ventiladores.presente():
        return None
    foco = Foco(jarvis_ventiladores.NOMBRE, jarvis_ventiladores.ID, "", "usb", 1.0, jarvis_ventiladores.LUGAR)
    guardar([*focos, foco], archivo)
    return foco


def importar_asistente(dispositivos: Path, archivo: Path | None = None) -> list[Foco]:
    """Pasa las luces del ``devices.json`` de ``tinytuya wizard`` a ``focos.json``. Devuelve todos los focos."""
    combinar(json.loads(Path(dispositivos).read_text(encoding="utf-8")), archivo)
    return cargar(archivo)


def editar(foco_id: str, *, nombre: str | None = None, lugar: str | None = None, archivo: Path | None = None) -> Foco:
    focos = cargar(archivo)
    for foco in focos:
        if foco.id == foco_id:
            if nombre is not None:
                if not nombre.strip():
                    raise ValueError("El foco necesita un nombre.")
                foco.nombre = nombre.strip()[:40]
            if lugar is not None:
                foco.lugar = lugar.strip()[:40]
            guardar(focos, archivo)
            return foco
    raise FocoNoEncontrado("Ese foco ya no está en Jarvis.")


def elegir_musica(ids: set[str], archivo: Path | None = None) -> None:
    """Guarda qué luces siguen la música cuando no se dice cuáles."""
    focos = cargar(archivo)
    if {f.id for f in focos if f.musica} != ids:
        for foco in focos:
            foco.musica = foco.id in ids
        guardar(focos, archivo)


def quitar(foco_id: str, archivo: Path | None = None) -> None:
    focos = cargar(archivo)
    restantes = [f for f in focos if f.id != foco_id]
    if len(restantes) == len(focos):
        raise FocoNoEncontrado("Ese foco ya no está en Jarvis.")
    guardar(restantes, archivo)


# --- Elegir focos por nombre ---------------------------------------------------------------------------

def _palabras(texto: str) -> set[str]:
    palabras = set(_normalizar(texto).split())
    for grupo in _SINONIMOS:
        if palabras & grupo:
            palabras |= grupo
    return palabras - {"el", "la", "los", "las", "de", "del", "luz", "luces", "foco", "focos", "lampara"}


_DE_LA_PC = r"(?:pc|equipo|gabinete|torre|compu|computadora)"
_VENTILADORES = re.compile(r"\b(?:ventiladores|coolers)\b(?: (?:(?:de|del|en) )?(?:(?:la|el|mi) )?" + _DE_LA_PC + r"\b)?")
_NOMBRES_DE_LA_PC = {"pc", "equipo", "compu", "computadora"}


def _nombra(foco: Foco, buscadas: set[str], ventiladores: bool) -> bool:
    propias = _palabras(foco.nombre) | _palabras(foco.lugar)
    if foco.es_placa:  # «la luz de la PC» no son los ventiladores, aunque se llamen «Ventiladores PC»
        return ventiladores or bool(buscadas & (propias - _NOMBRES_DE_LA_PC))
    return bool(buscadas & propias)


def elegir(nombre: str | None, focos: list[Foco]) -> list[Foco]:
    """«cuarto» → los focos cuyo nombre o lugar lo dice; «todas» → todos; sin nombre → el único que hay."""
    if not focos:
        raise FocosNoConfigurados("No hay focos configurados en Jarvis todavía.")
    consulta = _normalizar(nombre or "")
    if not consulta or consulta in _TODAS:
        if consulta or len(focos) == 1:
            return list(focos)
        raise FocoNoEncontrado("¿Qué luz? Tengo: " + ", ".join(f.nombre for f in focos) + ".")
    exacto = [f for f in focos if f.id == nombre]
    if exacto:
        return exacto
    ventiladores = any(f.es_placa for f in focos) and _VENTILADORES.search(consulta) is not None
    buscadas = _palabras(_VENTILADORES.sub(" ", consulta) if ventiladores else consulta)
    elegidos = [f for f in focos if _nombra(f, buscadas, ventiladores)]
    if not elegidos:
        raise FocoNoEncontrado(f"No tengo ninguna luz «{nombre}». Tengo: " + ", ".join(f.nombre for f in focos) + ".")
    return elegidos


# --- Hablar con el foco --------------------------------------------------------------------------------

def _dispositivo(foco: Foco):
    if foco.es_placa:
        return jarvis_ventiladores.Dispositivo()
    import tinytuya

    dispositivo = tinytuya.BulbDevice(dev_id=foco.id, address=foco.ip or "0.0.0.0", local_key=foco.clave,
                                      version=foco.version)
    dispositivo.set_socketTimeout(ESPERA_SEGUNDOS)
    dispositivo.set_socketRetryLimit(1)
    return dispositivo


def _error(respuesta) -> str | None:
    if isinstance(respuesta, dict) and "Error" in respuesta:
        return str(respuesta.get("Error"))
    return None


# 2026-12-16: la búsqueda de tinytuya (``find_device``, que escucha los anuncios UDP en 6666, 6667 y 7000) se
# quedaba colgada dentro de Jarvis empaquetado (27 min sin volver, con los puertos tomados) y el enchufe nuevo
# quedaba «sin respuesta». Ahora Jarvis busca solo: los equipos de la red de casa con el puerto local de Tuya
# (6668) abierto y, a cada uno, le prueba la clave del aparato; el que contesta es él. Una búsqueda a la vez.
ESCANEO = threading.Lock()
PUERTO_TUYA = 6668
ESPERAS_PUERTO_S = 1.0, 2.5  # una vuelta con cada una: los aparatos Wi-Fi con poca señal tardan más de 1 s (2026-12-31)


def red_de_casa() -> list[str]:
    """Las 254 direcciones de la red /24 de la PC (la de casa: 192.168.x, 10.x o 172.16-31.x)."""
    import ipaddress
    import socket

    candidatas = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as prueba:
            prueba.connect(("192.168.1.1", 9))  # no manda nada: solo elige la interfaz
            candidatas.append(prueba.getsockname()[0])
    except OSError:
        pass
    try:
        candidatas += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    for ip in candidatas:
        direccion = ipaddress.ip_address(ip)
        if direccion.is_private and not ip.startswith(("100.", "169.254.", "127.")):
            return [str(h) for h in ipaddress.ip_network(f"{ip}/24", strict=False).hosts() if str(h) != ip]
    return []


def con_puerto_tuya(direcciones: list[str], espera: float = ESPERAS_PUERTO_S[0]) -> list[str]:
    """Las direcciones que tienen abierto el puerto local de Tuya (en paralelo, unos 2 a 5 s)."""
    import socket
    from concurrent.futures import ThreadPoolExecutor

    def abierto(ip: str) -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as conexion:
            conexion.settimeout(espera)
            return conexion.connect_ex((ip, PUERTO_TUYA)) == 0

    with ThreadPoolExecutor(max_workers=128) as hilos:
        return [ip for ip, si in zip(direcciones, hilos.map(abierto, direcciones)) if si]


def buscar_en_la_red(probar, *, conocidas: set[str] = frozenset(), nombre: str = "el aparato") -> str | None:
    """La IP de un aparato Tuya de la red de casa: ``probar(ip)`` dice si en esa IP contesta con su clave. Las
    IP de otros aparatos ya conocidos se prueban al final."""
    probadas: set[str] = set()
    with ESCANEO:
        red = red_de_casa()
        for espera in ESPERAS_PUERTO_S:
            candidatas = [ip for ip in con_puerto_tuya([ip for ip in red if ip not in probadas], espera)]
            candidatas.sort(key=lambda ip: ip in conocidas)
            for ip in candidatas:
                probadas.add(ip)
                try:
                    if probar(ip):
                        return ip
                except Exception:
                    logging.debug("Probar %s en %s falló.", nombre, ip, exc_info=True)
    logging.info("No encontré a %s en la red (%d con el puerto de Tuya).", nombre, len(probadas))
    return None


# 2026-12-30: buscar en la red a uno que no contesta lleva unos 12 s, y a una luz cortada de la pared se la buscaba en
# cada lectura. Ahora, después de buscarlo en vano, por un rato se lo prueba una sola vez en su IP de siempre.
ESPERA_OTRA_BUSQUEDA_S = 300
_buscados: dict[str, float] = {}


def callado(aparato_id: str) -> bool:
    """No contestó hace poco y ya se lo buscó en la red (focos y enchufes)."""
    return time.monotonic() - _buscados.get(aparato_id, float("-inf")) < ESPERA_OTRA_BUSQUEDA_S


def anotar_callado(aparato_id: str, si: bool) -> None:
    if si:
        _buscados[aparato_id] = time.monotonic()
    else:
        _buscados.pop(aparato_id, None)


def buscar_de_nuevo() -> None:
    """⟳ o recién abierta la vista: a los callados se los vuelve a buscar ya."""
    _buscados.clear()


def _buscar_ip(foco: Foco) -> str | None:
    avisada = AVISOS.ip_de(foco.id)
    if avisada:  # lo dijo el propio foco hace un momento: no hace falta recorrer la red
        return avisada

    def probar(ip: str) -> bool:
        dispositivo = _dispositivo(Foco(foco.nombre, foco.id, ip, foco.clave, foco.version))
        return _error(dispositivo.status()) is None

    return buscar_en_la_red(probar, conocidas={f.ip for f in cargar() if f.ip}, nombre=f"el foco «{foco.nombre}»")


def _en_la_placa(foco: Foco, operacion):
    """``jarvis_ventiladores`` ya reintenta solo; acá se comprueba que la placa haya aceptado la orden."""
    with candado(foco.id):
        dispositivo = _dispositivo(foco)
        respuesta = operacion(dispositivo)
        problema = _error(respuesta) or _error(dispositivo.status())
    if problema:
        raise RuntimeError(f"Las luces de «{foco.nombre}» no responden: {problema}.")
    return respuesta


def anotar_ip(foco_id: str, ip: str, archivo: Path | None = None) -> str | None:
    """Guarda la IP nueva de un foco. Devuelve su nombre, o None si no es de Jarvis o ya estaba en esa."""
    with _guardar_una_ip:
        todos = cargar(archivo)
        foco = next((f for f in todos if f.id == foco_id and f.ip != ip), None)
        if foco is None:
            return None
        foco.ip = ip
        guardar(todos, archivo)
        return foco.nombre


def _guardar_ip(foco: Foco, ip: str, focos: list[Foco] | None, archivo: Path | None) -> None:
    for otro in (foco, *(focos or ())):
        if otro.id == foco.id:
            otro.ip = ip
    with _guardar_una_ip:  # se leen varios a la vez: cada uno cambia solo la suya
        todos = cargar(archivo)
        for otro in todos:
            if otro.id == foco.id:
                otro.ip = ip
        guardar(todos, archivo)


def _con_reintento(foco: Foco, operacion, *, focos: list[Foco] | None = None, archivo: Path | None = None):
    """Hace ``operacion(dispositivo)``. Si el foco no contesta, lo busca en la red por si cambió de IP."""
    if foco.es_placa:
        return _en_la_placa(foco, operacion)
    with candado(foco.id):
        al_dia(foco)
        try:
            respuesta = operacion(_dispositivo(foco))
            problema = _error(respuesta)
        except (OSError, RuntimeError) as error:
            respuesta, problema = None, str(error)
        if problema is None:
            anotar_callado(foco.id, False)
            return respuesta
        if callado(foco.id):
            raise RuntimeError(_no_responde(foco))
        # Puede estar soltando otra conexión (acepta una sola): un momento y otra vez, antes de buscarlo.
        time.sleep(ESPERA_REINTENTO_S)
        try:
            respuesta = operacion(_dispositivo(foco))
            problema = _error(respuesta)
        except (OSError, RuntimeError) as error:
            respuesta, problema = None, str(error)
        if problema is None:
            return respuesta
        logging.info("El foco «%s» no respondió (%s): lo busco en la red.", foco.nombre, problema)
        ip = _buscar_ip(foco)
        if ip:
            if ip != foco.ip:
                logging.info("El foco «%s» cambió de IP: la actualizo.", foco.nombre)
                _guardar_ip(foco, ip, focos, archivo)
            try:
                respuesta = operacion(_dispositivo(foco))
                if _error(respuesta) is None:
                    return respuesta
            except (OSError, RuntimeError):
                logging.debug("El foco tampoco respondió en la IP encontrada.", exc_info=True)
        anotar_callado(foco.id, True)
    raise RuntimeError(_no_responde(foco))


def _no_responde(foco: Foco) -> str:
    return f"La luz «{foco.nombre}» no responde. ¿Está prendida de la llave de la pared?"


def _dp(dispositivo, clave: str, defecto: str) -> str:
    valor = (getattr(dispositivo, "dpset", None) or {}).get(clave)
    return str(valor) if valor not in (None, True, False) else defecto


def hsv_a_hex(h: float, s: float, v: float) -> str:
    """H 0-360, S y V 0-1000 → «HHHHSSSSVVVV» (formato hsv16 de los focos nuevos)."""
    return "%04x%04x%04x" % (int(h) % 360, max(0, min(1000, int(s))), max(10, min(1000, int(v))))


def rgb_a_hsv(rojo: int, verde: int, azul: int) -> tuple[int, int, int]:
    h, s, v = colorsys.rgb_to_hsv(rojo / 255, verde / 255, azul / 255)
    return round(h * 360) % 360, round(s * 1000), round(v * 1000)


def _hex_a_rgb(hsv_hex: str) -> str | None:
    try:
        h, s, v = int(hsv_hex[0:4], 16), int(hsv_hex[4:8], 16), int(hsv_hex[8:12], 16)
    except (TypeError, ValueError):
        return None
    if not 0 <= h <= 360 or not 0 <= s <= 1000 or not 0 <= v <= 1000:
        return None
    r, g, b = colorsys.hsv_to_rgb(h / 360, s / 1000, 1.0)  # el tono, sin el brillo (ese va aparte)
    return "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255))


def _escena_de(datos: str) -> str | None:
    for nombre, valor in ESCENAS.items():
        if datos == valor:
            return nombre
    try:
        indice = int(str(datos)[:2], 16)
    except ValueError:
        return None
    if indice < len(ESCENAS):
        return tuple(ESCENAS)[indice]
    efectos = tuple(EFECTOS)
    return efectos[indice - len(ESCENAS)] if indice - len(ESCENAS) < len(efectos) else None


def movimiento(datos: str) -> str | None:
    """El de una escena en un aro de LED (``MOVIMIENTOS``), por sus datos; ``None``: el de siempre."""
    return MOVIMIENTOS.get(_escena_de(datos) or "")


def _estado_crudo(dispositivo) -> dict:
    respuesta = dispositivo.status()
    if _error(respuesta) or not isinstance(respuesta, dict) or "dps" not in respuesta:
        return respuesta if _error(respuesta) else {"Error": "el foco no devolvió su estado"}
    if not getattr(dispositivo, "bulb_configured", True):
        dispositivo.detect_bulb(respuesta)
    dps = respuesta["dps"]
    maximo = float((getattr(dispositivo, "dpset", None) or {}).get("value_max") or 1000)
    modo_crudo = str(dps.get(_dp(dispositivo, "mode", "21")) or "white")
    modo = {"colour": "color", "scene": "escena", "music": "musica"}.get(modo_crudo.split("_")[0], "blanco")
    color_hex = str(dps.get(_dp(dispositivo, "colour", "24")) or "")
    brillo = (dps.get(_dp(dispositivo, "brightness", "22")) or 0) / maximo * 100
    if modo == "color" and len(color_hex) >= 12:
        try:  # en color, el brillo es la V del color (el DP de brillo es el del blanco)
            brillo = int(color_hex[8:12], 16) / 10
        except ValueError:
            pass
    if modo == "escena" and not getattr(dispositivo, "brillo_aparte", False):
        try:  # el brillo de una escena está en sus pasos
            brillo = brillo_de_escena(str(dps.get(_dp(dispositivo, "scene", "25")) or ""))
        except ValueError:
            brillo = 100
    temporizador = dps.get(_dp(dispositivo, "timer", "26"))
    escena_datos = str(dps.get(_dp(dispositivo, "scene", "25")) or "") if modo == "escena" else ""
    if escena_datos and not getattr(dispositivo, "brillo_aparte", False):
        try:  # sus colores y su velocidad, sin el brillo (ese va aparte)
            escena_datos = escena_con_brillo(escena_datos, 100)
        except ValueError:
            escena_datos = ""
    return {
        "encendida": bool(dps.get(_dp(dispositivo, "switch", "20"))),
        "modo": modo,
        "brillo": int(round(brillo)),
        "temperatura": int(round((dps.get(_dp(dispositivo, "colourtemp", "23")) or 0) / maximo * 100)),
        "color": _hex_a_rgb(color_hex) if len(color_hex) >= 12 else None,
        "escena": _escena_de(str(dps.get(_dp(dispositivo, "scene", "25")) or "")) if modo == "escena" else None,
        "escena_datos": escena_datos or None,
        "minutos_restantes": int(temporizador) // 60 if isinstance(temporizador, int) and temporizador > 0 else 0,
        "no_molestar": dps.get("34") if "34" in dps else None,
    }


def estado(foco: Foco, **contexto) -> dict:
    import jarvis_focos_musica

    if jarvis_focos_musica.SINCRO.activa_en(foco.id):  # con la música andando no acepta otra conexión
        return jarvis_focos_musica.SINCRO.estado_de(foco.id)
    if jarvis_focos_musica.SINCRO.espera_a(foco.id):  # la música ya lo está reintentando: no se le pelea la conexión
        raise RuntimeError(f"La luz «{foco.nombre}» no responde.")
    return _con_reintento(foco, _estado_crudo, **contexto)


def datos_escena(nombre: str, velocidad: int = 50, color: tuple[int, int, int] | None = None) -> str:
    """El valor del DP 25 de una escena de fábrica o de un efecto de Jarvis. ``velocidad`` 1-100 (solo efectos)."""
    if nombre in ESCENAS:
        return ESCENAS[nombre]
    if nombre not in EFECTOS:
        raise ValueError("No conozco esa escena. Tengo: " + ", ".join(NOMBRES_ESCENA[n] for n in TODAS_LAS_ESCENAS) + ".")
    cambio, pasos = EFECTOS[nombre]
    if nombre == "respirar":
        h, s, _v = rgb_a_hsv(*(color or COLORES["celeste"]))
        pasos = ((h, s, 1000), (h, s, 30))
    duracion = max(5, min(100, 105 - int(velocidad)))
    datos = "%02x" % (len(ESCENAS) + tuple(EFECTOS).index(nombre))
    for paso in pasos:
        dura = max(5, round(duracion * paso[3])) if len(paso) > 3 else duracion
        datos += "%02x%02x%02x" % (dura, dura, cambio)
        if paso[0] == "blanco":
            datos += "000000000000" + "%04x%04x" % (paso[1], paso[2] * 10)
        else:
            datos += hsv_a_hex(*paso[:3]) + "00000000"
    return datos


def _tope_escena(datos: str) -> int:
    """El paso más brillante de una escena (0 a 1000)."""
    pasos = [datos[i:i + 26] for i in range(2, len(datos) - 25, 26)]
    return max((max(int(p[14:18], 16), int(p[18:22], 16)) for p in pasos), default=0)


def brillo_de_escena(datos: str) -> int:
    """El brillo de una escena, en % de como viene de fábrica."""
    if not _tope_escena(datos):
        return 100  # no trae pasos: no hay nada que medir
    nombre = _escena_de(datos)
    original = _tope_escena(datos_escena(nombre)) if nombre else 1000
    return max(1, min(100, round(100 * _tope_escena(datos) / (original or 1000))))


def escena_con_brillo(datos: str, nivel: int) -> str:
    """La misma escena (colores, duraciones) más o menos brillante. [2026-12-21] Cambiarle el brillo a un foco en una escena
    lo pasaba a blanco (así lo hace ``tinytuya``) y la escena se perdía."""
    nivel = max(1, min(100, int(nivel)))
    nombre = _escena_de(datos)
    original = datos_escena(nombre) if nombre else ""
    if len(original) == len(datos):  # los brillos, de la original: moviendo el control mucho, el redondeo se acumulaba
        base, factor = original, nivel / 100
    else:
        base, factor = datos, nivel / brillo_de_escena(datos)
    nuevos = datos[:2]
    for i in range(2, len(datos) - 25, 26):
        paso = datos[i:i + 26]
        valores = [int(base[i + 14:i + 18], 16), int(base[i + 18:i + 22], 16)]
        v, blanco = (max(10, min(1000, round(x * factor))) if x else 0 for x in valores)
        nuevos += paso[:14] + "%04x%04x" % (v, blanco) + paso[22:]
    return nuevos


def _mezcla(a: str, b: str, cuanto: float) -> str:
    ra, ga, ba = (int(a[i:i + 2], 16) for i in (1, 3, 5))
    rb, gb, bb = (int(b[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % (round(ra + (rb - ra) * cuanto), round(ga + (gb - ga) * cuanto),
                              round(ba + (bb - ba) * cuanto))


def colores_escena(nombre: str, color: str | None = None) -> list[str]:
    """Los colores de cada paso de una escena («#rrggbb»), leídos de sus datos: la tira de muestra de su tarjeta
    en la PC y en el celular. Los pasos en blanco van de ámbar (cálido) a blanco frío, más oscuros si el brillo es
    bajo."""
    try:
        datos = datos_escena(nombre, 50, rgb_de(color) if color else None)
    except ValueError:
        return []
    colores = []
    for i in range(2, len(datos) - 25, 26):
        paso = datos[i:i + 26]
        h, s, v = int(paso[6:10], 16), int(paso[10:14], 16), int(paso[14:18], 16)
        brillo, temp = int(paso[18:22], 16), int(paso[22:26], 16)
        if s or v:
            r, g, b = colorsys.hsv_to_rgb(h / 360, s / 1000, max(v, 250) / 1000)
            colores.append("#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255)))
        else:
            base = _mezcla("#ffb45e", "#eef6ff", temp / 1000)
            colores.append(_mezcla("#3a2a18", base, max(0.25, brillo / 1000)))
    return colores


def _brillo(dispositivo, nivel: int):
    nivel = max(1, min(100, nivel))
    if not getattr(dispositivo, "brillo_aparte", False):
        dps = (dispositivo.status() or {}).get("dps") or {}
        datos = str(dps.get(_dp(dispositivo, "scene", "25")) or "")
        if str(dps.get(_dp(dispositivo, "mode", "21"))).split("_")[0] == "scene" and len(datos) >= 28:
            return dispositivo.set_multiple_values({_dp(dispositivo, "mode", "21"): "scene",
                                                    _dp(dispositivo, "scene", "25"): escena_con_brillo(datos, nivel)})
    return dispositivo.set_brightness_percentage(nivel)


def _aplicar(dispositivo, accion: str, nivel: int | None, color: tuple[int, int, int] | None,
             temperatura: int | None, escena: str | None = None, velocidad: int | None = None,
             minutos: int | None = None, activado: bool | None = None):
    if accion == "off":
        return dispositivo.turn_off()
    if accion == "toggle":
        actual = _estado_crudo(dispositivo)
        if _error(actual):
            return actual
        return dispositivo.turn_off() if actual["encendida"] else dispositivo.turn_on()
    if accion == "timer":
        return dispositivo.set_value(_dp(dispositivo, "timer", "26"), max(0, min(MAX_MINUTOS, int(minutos or 0))) * 60)
    if accion == "do_not_disturb":
        return dispositivo.set_value("34", bool(activado))
    respuesta = dispositivo.turn_on()
    if accion == "on" or _error(respuesta):
        return respuesta
    if accion in ("brighter", "dimmer"):
        actual = _estado_crudo(dispositivo)
        if _error(actual):
            return actual
        paso = PASO_BRILLO if accion == "brighter" else -PASO_BRILLO
        return _brillo(dispositivo, actual["brillo"] + paso)
    if accion == "brightness":
        return _brillo(dispositivo, int(nivel or 100))
    if accion == "color":
        h, s, v = rgb_a_hsv(*color)
        if nivel:
            v = max(1, min(100, int(nivel))) * 10
        return dispositivo.set_multiple_values({_dp(dispositivo, "mode", "21"): "colour",
                                                _dp(dispositivo, "colour", "24"): hsv_a_hex(h, s, v)})
    if accion == "white":
        return dispositivo.set_white_percentage(max(1, min(100, int(nivel or 100))),
                                                max(0, min(100, int(50 if temperatura is None else temperatura))))
    if accion == "scene":
        return dispositivo.set_multiple_values({_dp(dispositivo, "mode", "21"): "scene",
                                                _dp(dispositivo, "scene", "25"): datos_escena(escena, velocidad or 50, color)})
    raise ValueError(f"Acción de luces desconocida: {accion}")


def nombre_color(color: str | None) -> str | None:
    if not color:
        return None
    clave = _normalizar(color)
    clave = _FORMAS_COLOR.get(clave, clave)
    if clave in COLORES:
        return clave
    return color.strip().lower() if re.fullmatch(r"#[0-9a-fA-F]{6}", color.strip()) else None


def rgb_de(color: str) -> tuple[int, int, int]:
    """Un nombre de ``COLORES`` o «#rrggbb»."""
    if color in COLORES:
        return COLORES[color]
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def nombre_escena(escena: str | None) -> str | None:
    if not escena:
        return None
    clave = _normalizar(escena).replace(" ", "")
    clave = {"arcoiris": "arcoiris", "oceano": "oceano", "policia": "policia", "velas": "vela",
             "respiracion": "respirar", "auroraboreal": "aurora", "relax": "suave", "lectura": "lectura", "leer": "lectura"}.get(clave, clave)
    return clave if clave in NOMBRES_ESCENA else None


def controlar(accion: str, luz: str | None = None, *, nivel: int | None = None, color: str | None = None,
              temperatura: int | None = None, escena: str | None = None, velocidad: int | None = None,
              minutos: int | None = None, activado: bool | None = None, estilo: str | None = None,
              archivo: Path | None = None) -> str:
    """Ejecuta la acción en los focos elegidos y devuelve el texto para el usuario."""
    if accion not in ACCIONES:
        raise ValueError(f"Acción de luces desconocida: {accion}")
    rgb = None
    if accion == "color" or (accion in ("scene", "music") and color):
        nombre = nombre_color(color)
        if nombre is None:
            raise ValueError("No conozco ese color. Puedo: " + ", ".join(COLORES) + " o un «#rrggbb».")
        color, rgb = nombre, rgb_de(nombre)
    if accion == "scene":
        escena = nombre_escena(escena)
        if escena is None:
            raise ValueError("No conozco esa escena. Tengo: "
                             + ", ".join(NOMBRES_ESCENA[n] for n in TODAS_LAS_ESCENAS) + ".")
    if accion == "brightness" and not nivel:
        accion = "off"
    focos = cargar(archivo)
    if accion == "game":
        import jarvis_focos_juego

        if activado is False:
            return jarvis_focos_juego.VIGIA.detener()
        return jarvis_focos_juego.VIGIA.iniciar()
    import jarvis_focos_musica

    if accion.startswith("music"):
        return _controlar_musica(accion, luz, focos, activado is not False, archivo, estilo=estilo, sensibilidad=nivel, color=rgb)
    elegidos = elegir(luz, focos)

    if accion == "do_not_disturb":  # es para después de un corte de luz: los ventiladores no lo tienen
        elegidos = [f for f in elegidos if not f.es_placa]
        if not elegidos:
            raise ValueError("Los ventiladores no tienen «no molestar».")
    if accion not in ("timer", "do_not_disturb"):
        jarvis_focos_musica.SINCRO.soltar(elegidos)  # una orden a mano corta la música en esos focos

    def aplicar(foco: Foco) -> None:
        if jarvis_focos_musica.SINCRO.activa_en(foco.id):  # por la conexión de la música (no acepta otra)
            valor = {"26": max(0, min(MAX_MINUTOS, int(minutos or 0))) * 60} if accion == "timer" else {"34": bool(activado)}
            jarvis_focos_musica.SINCRO.encargar(foco.id, valor)
            return
        _con_reintento(foco, lambda d: _aplicar(d, accion, nivel, rgb, temperatura, escena, velocidad, minutos,
                                                activado), focos=focos, archivo=archivo)

    # Todos a la vez: antes iba uno por uno y con uno cortado de la pared los que seguían se quedaban sin la orden.
    _hechos, fallas = jarvis_lecturas.en_paralelo(elegidos, aplicar)
    no_responden = " ".join(str(fallas[f.id]) for f in elegidos if f.id in fallas)
    if len(fallas) == len(elegidos):
        raise RuntimeError(no_responden)
    texto = _texto(accion, [f for f in elegidos if f.id not in fallas], nivel=nivel, color=color, temperatura=temperatura,
                   escena=escena, minutos=minutos, activado=activado)
    return f"{texto} {no_responden}" if no_responden else texto


def _controlar_musica(accion: str, luz: str | None, focos: list[Foco], activado: bool, archivo: Path | None, **ajustes) -> str:
    """La música, con las luces que el usuario eligió (2026-12-24, pedido suyo: antes, todas o una). Nombrarlas las deja
    elegidas para la próxima; sin nombrarlas, las que ya siguen (cambiar el estilo) o las elegidas. ``music_add`` y
    ``music_remove`` suman o sacan algunas, también con la música andando y sin cortarla en las demás."""
    from jarvis_focos_musica import SINCRO

    if accion == "music" and not activado:
        return SINCRO.detener()
    if not focos:
        raise FocosNoConfigurados("No hay focos configurados en Jarvis todavía.")
    con_musica = SINCRO.activa and SINCRO.guion is None
    siguen = {f.id for f in SINCRO.focos} if con_musica else {f.id for f in focos if f.musica}
    if accion == "music":
        if luz:
            siguen = {f.id for f in elegir(luz, focos)}
        elif con_musica and not any(ajustes.values()):  # «sincronizá las luces»: también la que se había soltado a mano
            siguen |= {f.id for f in focos if f.musica}
        elegidos = [f for f in focos if f.id in siguen] or focos
        if luz:
            elegir_musica({f.id for f in elegidos}, archivo)
        return SINCRO.iniciar(elegidos, **ajustes)
    nombradas = elegir(luz, focos)
    ids = {f.id for f in nombradas}
    quedan = [f for f in focos if f.id in (siguen | ids if accion == "music_add" else siguen - ids)]
    if not quedan:
        if con_musica:
            return SINCRO.detener()  # era la única: se corta, y queda elegida para la próxima
        raise ValueError("Tiene que quedar al menos una luz para la música.")
    elegir_musica({f.id for f in quedan}, archivo)
    if con_musica:
        SINCRO.cambiar_focos(quedan)
    cuales = _cuales(nombradas)
    n = "n" if len(nombradas) > 1 or nombradas[0].es_placa else ""
    if accion == "music_add":
        verbo = f"ahora sigue{n}" if con_musica else f"va{n} a seguir"
    else:
        verbo = f"ya no sigue{n}" if con_musica else f"no va{n} a seguir"
    return f"{cuales[0].upper()}{cuales[1:]} {verbo} la música."


def _cuales(focos: list[Foco]) -> str:
    if len(focos) == 1:
        return f"{'las luces de' if focos[0].es_placa else 'la luz'} «{focos[0].nombre}»"
    return "las luces " + ", ".join(f"«{f.nombre}»" for f in focos)


def _texto(accion: str, focos: list[Foco], *, nivel, color, temperatura, escena, minutos, activado) -> str:
    cuales = _cuales(focos)
    if accion == "on":
        return f"Prendí {cuales}."
    if accion == "off":
        return f"Apagué {cuales}."
    if accion == "toggle":
        return f"Cambié {cuales}."
    if accion == "brighter":
        return f"Subí el brillo de {cuales}."
    if accion == "dimmer":
        return f"Bajé el brillo de {cuales}."
    if accion == "brightness":
        return f"Puse {cuales} al {nivel} %."
    if accion == "color":
        return f"Puse {cuales} en {color}." if not color.startswith("#") else f"Cambié el color de {cuales}."
    if accion == "scene":
        return f"Puse {cuales} en la escena {NOMBRES_ESCENA[escena]}."
    if accion == "timer":
        if not minutos:
            return f"Cancelé el apagado programado de {cuales}."
        van = "van" if len(focos) > 1 or focos[0].es_placa else "va"
        return f"{cuales[0].upper()}{cuales[1:]} se {van} a apagar en {minutos} minutos."
    if accion == "do_not_disturb":
        return f"{'Activé' if activado else 'Desactivé'} «no molestar» en {cuales}."
    tono = {0: "cálido", 100: "frío"}.get(50 if temperatura is None else temperatura, "neutro")
    return f"Puse {cuales} en blanco {tono}."


def anticipar(estado: dict, argumentos: dict) -> dict:
    """Cómo queda el estado de una luz con esa orden, sin esperar a que conteste: la vista lo pinta en el momento del
    clic y la lectura de después lo confirma o lo corrige."""
    accion, nivel = argumentos.get("action"), argumentos.get("level")
    encendida = bool(estado.get("encendida"))
    if accion == "off" or (accion == "toggle" and encendida) or (accion == "brightness" and not nivel):
        return {**estado, "encendida": False, "minutos_restantes": 0}
    if accion in ("on", "toggle"):
        return {**estado, "encendida": True}
    if accion == "timer":
        return {**estado, "minutos_restantes": int(argumentos.get("minutes") or 0)}
    if accion == "do_not_disturb":
        return {**estado, "no_molestar": bool(argumentos.get("enabled"))}
    nuevo = {**estado, "encendida": True, "brillo": nivel or estado.get("brillo")}
    if accion == "brightness":
        return nuevo
    if accion == "white":
        temperatura = argumentos.get("temperature")
        return {**nuevo, "modo": "blanco", "temperatura": estado.get("temperatura") if temperatura is None else temperatura}
    if accion == "color" and (nombre := nombre_color(argumentos.get("color"))):
        h, s, _v = colorsys.rgb_to_hsv(*(c / 255 for c in rgb_de(nombre)))
        return {**nuevo, "modo": "color", "color": "#%02x%02x%02x" % tuple(round(c * 255) for c in colorsys.hsv_to_rgb(h, s, 1.0))}
    if accion == "scene" and (escena := nombre_escena(argumentos.get("scene"))):
        return {**nuevo, "modo": "escena", "escena": escena, "escena_datos": None}
    return estado


def describir_estado(luz: str | None = None, *, archivo: Path | None = None) -> str:
    focos = cargar(archivo)
    elegidos = elegir(luz or ("todas" if len(focos) > 1 else None), focos)
    import jarvis_focos_musica

    partes = []
    leidos, fallas = jarvis_lecturas.en_paralelo(elegidos, lambda f: estado(f, focos=focos, archivo=archivo))
    for foco in elegidos:
        if foco.id in fallas:
            partes.append(str(fallas[foco.id]))
            continue
        datos = leidos[foco.id]
        fem, esta = ("as", "están") if foco.es_placa else ("a", "está")
        if not datos["encendida"]:
            texto = f"«{foco.nombre}» {esta} apagad{fem}."
        elif jarvis_focos_musica.SINCRO.activa_en(foco.id):
            texto = f"«{foco.nombre}» {esta} siguiendo {jarvis_focos_musica.SINCRO.que_sigue}."
        elif datos["modo"] == "escena" and datos["escena"]:
            texto = f"«{foco.nombre}» {esta} prendid{fem} en la escena {NOMBRES_ESCENA[datos['escena']]}."
        elif datos["modo"] == "color":
            texto = f"«{foco.nombre}» {esta} prendid{fem} en color, al {datos['brillo']} %."
        else:
            texto = f"«{foco.nombre}» {esta} prendid{fem} en blanco, al {datos['brillo']} %."
        if datos["minutos_restantes"]:
            texto += f" Se apaga{'n' if foco.es_placa else ''} en {datos['minutos_restantes']} min."
        partes.append(texto)
    return " ".join(partes)


def comprobar(argumentos: dict, *, archivo: Path | None = None) -> tuple[bool, str]:
    """Relee los focos tras ``lights_control`` y dice si quedaron como se pidió (para el verificador)."""
    accion = argumentos.get("action")
    if accion in ("toggle", "brighter", "dimmer", "music", "music_add", "music_remove", "game", "do_not_disturb"):
        return True, "No hay un estado fijo que comprobar."
    focos = cargar(archivo)
    elegidos = elegir(argumentos.get("light"), focos)
    if len(elegidos) > 1:  # de las que no contestan ya avisó ``controlar``: acá se comprueban las demás
        elegidos = [f for f in elegidos if not callado(f.id)]
    leidos, fallas = jarvis_lecturas.en_paralelo(elegidos, lambda f: estado(f, focos=focos, archivo=archivo))
    if fallas and not leidos:
        raise next(iter(fallas.values()))
    for foco in elegidos:
        if foco.id in fallas:
            continue
        datos = leidos[foco.id]
        if accion == "timer":
            if bool(argumentos.get("minutes")) != bool(datos["minutos_restantes"]) and argumentos.get("minutes", 0) > 1:
                return False, f"«{foco.nombre}» no quedó con el apagado programado."
            continue
        if accion == "off" or (accion == "brightness" and not argumentos.get("level")):
            if datos["encendida"]:
                return False, f"«{foco.nombre}» sigue prendida."
            continue
        if not datos["encendida"]:
            return False, f"«{foco.nombre}» sigue apagada."
        if accion == "color" and datos["modo"] != "color":
            return False, f"«{foco.nombre}» no quedó en color."
        if accion == "white" and datos["modo"] != "blanco":
            return False, f"«{foco.nombre}» no quedó en blanco."
        if accion == "scene" and datos["modo"] != "escena":
            return False, f"«{foco.nombre}» no quedó en la escena."
        if accion == "brightness" and abs(datos["brillo"] - int(argumentos["level"])) > 3:
            return False, f"«{foco.nombre}» quedó al {datos['brillo']} %."
    return True, "Los focos quedaron como se pidió."


# --- Órdenes directas ----------------------------------------------------------------------------------

_LUZ = r"(?:tod[ao]s |amb[ao]s )?(?:la |las |el |los )?(?:dos )?(?:luz|luces|foco|focos|lampara|lamparas)"
_LUGAR = r"(?: (?:del?|de la|de los|de las|en el|en la) (?P<lugar>[a-z0-9 ]+?))?"
_COLOR = r"(?P<color>" + "|".join(sorted(set(COLORES) | set(_FORMAS_COLOR), key=len, reverse=True)) + r")"
_TONO = r"(?P<tono>calida|calido|neutra|neutro|natural|fria|frio)"
_ESCENA = (r"(?P<escena>" + "|".join(sorted({"arco iris", "arcoiris", "oceano", "policia", "velas", "respiracion", "aurora boreal",
                                              *NOMBRES_ESCENA}, key=len, reverse=True)) + r")")
_FIN = r"(?: por favor)?"
_SOLO = r"(?:solo |solamente |nada mas |unicamente )?"
_PONER = r"(?:pone|pon|poneme|coloca|cambia|deja|activa|activame)\w* "
_JUEGO = r"(?:(?:el |este )?juego|(?:el )?gta(?: ?(?:vi|6|seis))?)"
_ORDENES = (
    ("game_off", re.compile(r"(?:para|frena|deten|apaga|desactiva|corta|saca)\w* (?:la )?(?:sincronizacion|sincro|" + _LUZ
                            + r") (?:de|del|con|en) " + _JUEGO + _FIN)),
    ("game", re.compile(r"(?:sincroniza|sincronizame|conecta|pone|pon|activa|que|hace)\w* (?:que )?" + _LUZ
                        + r" (?:con|a|siga|sigan)(?: (?:con|a))? " + _JUEGO + _FIN)),
    ("music_off", re.compile(r"(?:para|frena|deten|apaga|desactiva|corta|saca)\w* (?:la )?(?:sincronizacion|sincro|musica)"
                             r"(?: (?:de|en|con) " + _LUZ + _LUGAR + r")?" + _FIN)),
    # Qué luces la siguen (2026-12-24): sumar o sacar una sin cortarla en las demás.
    ("music_remove", re.compile(r"(?:saca|quita)\w* (?:a )?" + _LUZ + _LUGAR + r" de (?:la )?(?:sincronizacion|sincro|musica)" + _FIN)),
    ("music_remove", re.compile(r"(?:deja|dejes|para)\w* de sincronizar " + _LUZ + _LUGAR + r"(?: con (?:la )?musica)?" + _FIN)),
    ("music_remove", re.compile(r"que " + _LUZ + _LUGAR + r" (?:no siga|deje de seguir|no sigan|dejen de seguir) (?:mas )?(?:la )?musica" + _FIN)),
    ("music_add", re.compile(r"(?:suma|agrega|anade|inclui|incluye|mete)\w* (?:tambien )?(?:a )?" + _LUZ + _LUGAR
                             + r" (?:a|en|con) (?:la )?(?:sincronizacion|sincro|musica)" + _FIN)),
    ("music_add", re.compile(r"que " + _LUZ + _LUGAR + r" tambien (?:siga|sigan) (?:la )?musica" + _FIN)),
    ("music", re.compile(r"(?:sincroniza|sincronizame|conecta)\w* (?:con )?(?:la )?musica (?:con |a |en )?" + _SOLO + _LUZ + _LUGAR + _FIN)),
    ("music", re.compile(r"(?:sincroniza|sincronizame|conecta|pone|pon|activa|que|hace)\w* (?:que )?" + _SOLO + _LUZ + _LUGAR
                         + r" (?:con|a|al ritmo de|siga|sigan|baile|bailen)(?: (?:con|a|al ritmo de))? (?:la )?musica" + _FIN)),
    ("timer", re.compile(r"(?:apaga|apagame)\w* " + _LUZ + _LUGAR + r" (?:en|dentro de) (?P<minutos>\d{1,4}) (?P<unidad>minutos?|min|horas?)" + _FIN)),
    # «Prendé la luz del cuarto en azul» (2026-12-20): prenderla en un color es ponerla de ese color.
    ("color", re.compile(r"(?:prende|enciende|encende)\w* " + _LUZ + _LUGAR + r" (?:en |de |a |al )(?:color )?" + _COLOR + _FIN)),
    ("on", re.compile(r"(?:prende|prendeme|enciende|encende|encendeme|activa|activame)\w* " + _LUZ + _LUGAR + _FIN)),
    ("off", re.compile(r"(?:apaga|apagame|desactiva|desactivame)\w* " + _LUZ + _LUGAR + _FIN)),
    ("brightness", re.compile(r"(?:pone|pon|poneme|deja|dejame|baja|sube|ajusta|cambia|coloca)\w* (?:el brillo (?:de |a |en )?)?" + _LUZ + _LUGAR
                              + r" (?:al|a|en) (?P<nivel>\d{1,3})(?: ?%| por ?ciento)?" + _FIN)),
    ("brightness", re.compile(r"(?:(?:el )?brillo (?:de |a |en )?)?" + _LUZ + _LUGAR + r" (?:al|a) (?P<nivel>\d{1,3})(?: ?%| por ?ciento)?" + _FIN)),
    ("maximo", re.compile(r"(?:(?:pone|pon|deja|sube)\w* )?(?:(?:el )?brillo (?:de |a |en )?)?" + _LUZ + _LUGAR + r" (?:al|a) (?:maximo|tope|full)" + _FIN)),
    ("minimo", re.compile(r"(?:(?:pone|pon|deja|baja)\w* )?(?:(?:el )?brillo (?:de |a |en )?)?" + _LUZ + _LUGAR + r" (?:al|a) minimo" + _FIN)),
    ("brighter", re.compile(r"(?:(?:pone|pon)\w* )?" + _LUZ + _LUGAR + r" mas (?:fuerte|alta|brillante)" + _FIN)),
    ("dimmer", re.compile(r"(?:(?:pone|pon)\w* )?" + _LUZ + _LUGAR + r" mas (?:baja|tenue|suave|bajita)" + _FIN)),
    ("dimmer", re.compile(r"(?:baja|bajale)\w* (?:el brillo (?:de |a )?)?" + _LUZ + _LUGAR + _FIN)),
    ("brighter", re.compile(r"(?:sube|subile|subi)\w* (?:el brillo (?:de |a )?)?" + _LUZ + _LUGAR + _FIN)),
    ("scene", re.compile(r"(?:" + _PONER + r")?" + _LUZ + _LUGAR + r" (?:en |a |al )?(?:(?:la )?escena |(?:el )?efecto |modo )?"
                         + _ESCENA + _FIN)),
    ("scene", re.compile(r"(?:" + _PONER + r")?(?:la )?(?:escena|efecto|modo) " + _ESCENA
                         + r"(?: (?:en|a) " + _LUZ + _LUGAR + r")?" + _FIN)),
    ("color", re.compile(r"(?:" + _PONER + r")?" + _LUZ + _LUGAR + r" (?:en |de |a |al )?(?:color )?" + _COLOR + _FIN)),
    # «Coloca un color azul en la luz de la PC» (2026-12-18, fue a la IA: 14 s): el color antes de la luz.
    ("color", re.compile(_PONER + r"(?:(?:un |el )?color )?" + _COLOR + r" (?:en|a) " + _LUZ + _LUGAR + _FIN)),
    ("white", re.compile(r"(?:" + _PONER + r")?" + _LUZ + _LUGAR + r" (?:en |a |al )?(?:blanc[oa] |color )?" + _TONO + _FIN)),
    ("white", re.compile(r"(?:" + _PONER + r")?" + _LUZ + _LUGAR + r" (?:en |a |al )?(?:color )?(?P<blanco>blanc[oa])" + _FIN)),
)
_ESTADO = re.compile(r"(?:(?:esta|estan) (?:prendid|encendid|apagad)\w*|(?:como|que) (?:esta|estan)) "
                     + _LUZ + _LUGAR)


# «Prendé los ventiladores», «las luces de los ventiladores en azul»: se leen como «la luz de ventiladores». En singular
# no: «apagá el ventilador» es el enchufe que tiene un ventilador.
_LUZ_VENTILADORES = re.compile(r"(?:(?:tod[ao]s )?(?:(?:la|las|el|los) )?(?:luz|luces|leds?|rgb) (?:de |en )(?:(?:los|mis) )?|(?:todos )?(?:los |mis )?)"
                               + _VENTILADORES.pattern)


# «… y la de los ventiladores», «… con la luz del cuarto» → «… y de ventiladores»
_OTRA_LUZ = re.compile(r"(?<!musica) (?:y|e|con) (?:tambien )?(?:(?:con )?(?:la|las|el|los) (?:de )?)?(?:(?:la |las |el )?(?:luz|luces|foco) )?(?:del |de )(?:la |las |el |los )?")


def detectar(texto: str, *, archivo: Path | None = None) -> tuple[str, dict] | None:
    """«Prendé la luz», «apagá todas las luces», «poné la luz del cuarto al 30 %», «luz azul», «luz cálida»,
    «escena lectura», «modo fiesta», «apagá la luz en 30 minutos», «sincronizá la luz con la música»,
    «¿está prendida la luz?». Solo si hay focos y el lugar es uno de ellos (o no se dice ninguno)."""
    consulta = _normalizar(texto)
    consulta = re.sub(r"^(?:jarvis )?(?:por favor )?", "", consulta)
    if "nocturna" in consulta:
        return None
    ventiladores = _VENTILADORES.search(consulta)
    menciona_luz = ventiladores or re.search(r"\b(?:luz|luces|foco|focos|lampara|lamparas)\b", consulta)
    menciona_escena = re.search(r"\b(?:escena|efecto|modo)\b", consulta) and re.search(_ESCENA, consulta)
    menciona_musica = re.search(r"\b(?:sincronizacion|sincro)\b", consulta)
    if not (menciona_luz or menciona_escena or menciona_musica):
        return None
    focos = cargar(archivo)
    if not focos:
        return None
    if ventiladores and any(f.es_placa for f in focos):
        consulta = " ".join(_LUZ_VENTILADORES.sub(" la luz de ventiladores ", consulta).split())
    if "musica" in consulta or "sincro" in consulta:  # «la luz de la PC con la de los ventiladores», «la del cuarto y la de la PC»
        consulta = _OTRA_LUZ.sub(" y de ", consulta)
    coincidencia = _ESTADO.fullmatch(consulta)
    if coincidencia:
        argumentos = _lugar(coincidencia, consulta, focos)
        return None if argumentos is None else ("lights_status", argumentos)
    for accion, patron in _ORDENES:
        coincidencia = patron.fullmatch(consulta)
        if not coincidencia:
            continue
        argumentos = _lugar(coincidencia, consulta, focos)
        if argumentos is None:
            return None
        grupos = coincidencia.groupdict()
        if accion == "music_off" and argumentos.get("light") not in (None, "todas"):
            accion = "music_remove"  # «pará la sincronización de los ventiladores»: las demás siguen
        if accion == "music_remove" and argumentos.get("light") in (None, "todas"):
            accion = "music_off"
        if accion == "music_off":
            argumentos.pop("light", None)
            argumentos.update(action="music", enabled=False)
            return "lights_control", argumentos
        if accion in ("game", "game_off"):
            return "lights_control", {"action": "game", "enabled": accion == "game"}
        if accion in ("maximo", "minimo"):
            argumentos.update(action="brightness", level=100 if accion == "maximo" else 5)
            return "lights_control", argumentos
        argumentos["action"] = accion
        if accion == "music":
            argumentos["enabled"] = True
            if not re.search(r"\b(?:todas|todos|ambas|ambos|dos)\b", consulta) and argumentos.get("light") == "todas":
                del argumentos["light"]  # «las luces»: las que el usuario eligió para la música
        elif accion == "timer":
            minutos = int(grupos["minutos"]) * (60 if grupos["unidad"].startswith("hora") else 1)
            argumentos["minutes"] = max(1, min(MAX_MINUTOS, minutos))
        elif accion == "brightness":
            argumentos["level"] = max(0, min(100, int(grupos["nivel"])))
        elif accion == "color":
            argumentos["color"] = nombre_color(grupos["color"])
        elif accion == "scene":
            argumentos["scene"] = nombre_escena(grupos["escena"])
        elif accion == "white" and grupos.get("tono"):
            argumentos["temperature"] = TEMPERATURAS[grupos["tono"]]
        return "lights_control", argumentos
    return None


_EQUIPO = re.compile(r"(?:(?:el|la|mi) )?(?:pc|equipo|quipo|computadora|compu|ordenador)")


def _solo_focos(lugar: str, focos: list[Foco]) -> bool:
    """¿Todo lo que se nombra son focos? «cuarto y de la pc» sí; «pc y el equipo» no: con un foco llamado «PC», la
    orden «apaga la luz de pc y el equipo dentro de 15 minutos» apagó solo el foco (2026-12-18). Tampoco con palabras de
    más: «apaga la luz del cuarto a las 23:30» la apagaba en el momento."""
    conocidas = {"mi", "ahora", "ya", "smart", "inteligente"}
    for foco in focos:
        conocidas |= _palabras(foco.nombre) | _palabras(foco.lugar) | ({"ventiladores"} if foco.es_placa else set())
    for n, parte in enumerate(re.split(r"\s+(?:y|e)\s+", lugar)):
        if n and _EQUIPO.fullmatch(parte):
            return False  # «… y la pc», sin «de»: es la computadora
        try:
            elegir(parte, focos)
        except (FocoNoEncontrado, FocosNoConfigurados):
            return False
        if _palabras(parte) - conocidas:
            return False
    return True


def _lugar(coincidencia: re.Match, consulta: str, focos: list[Foco]) -> dict | None:
    lugar = (coincidencia.groupdict().get("lugar") or "").strip()
    if lugar and not _solo_focos(lugar, focos):
        return None  # nombra algo más: que lo resuelva quien entienda la frase entera
    if re.search(r"\b(?:todas|todos)\b", consulta):
        return {"light": "todas"}
    if not lugar:
        if re.search(r"\b(?:luces|focos|lamparas)\b", consulta) and len(focos) > 1:
            return {"light": "todas"}
        return {}
    try:
        elegir(lugar, focos)
    except (FocoNoEncontrado, FocosNoConfigurados):
        return None  # «la luz de la cámara 91»: no es un foco, que lo vean los demás detectores
    return {"light": lugar}
