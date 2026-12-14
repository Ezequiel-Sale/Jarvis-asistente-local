"""Ecualizador de Equalizer APO (2026-12-09, pedido del usuario): la ganancia (Preamp) y las 15 bandas del
ecualizador gráfico de los auriculares, el micrófono y los parlantes, desde Jarvis (sección «Sonido» y por voz).

Equalizer APO lee ``config.txt`` de su carpeta de configuración y lo vuelve a leer solo cuando cambia. Jarvis lo
deja así (decisión del usuario: cada dispositivo arranca con lo que tenía; el original queda en
``config.txt.jarvis-respaldo``):

    Device: Logitech G533 Gaming Headset Speakers
    Include: jarvis-auriculares.txt
    Device: Logitech G533 Gaming Headset Microphone
    Include: jarvis-microfono.txt
    Device: High Definition Audio Device Speakers
    Include: jarvis-parlantes.txt
    Device: all

``Device`` elige el dispositivo por palabras de su nombre y su conexión. Cada ``jarvis-*.txt`` tiene una línea
``Preamp``, las líneas que ya hubiera (p. ej. ``Include: example.txt``) y un ``GraphicEQ`` de 15 bandas: se puede
seguir editando con el Editor de Equalizer APO. Si alguien reescribe ``config.txt`` sin la marca de Jarvis, Jarvis
no lo pisa (``ConfigAjena``) hasta que se lo pida («usar los ajustes de Jarvis»).

Equalizer APO solo actúa en los dispositivos donde se instaló con su configurador (``DeviceSelector.exe``,
como administrador y reiniciando): ``Equipo.con_apo``.

Dispositivos nuevos (2026-12-14, pedido del usuario): además de los tres fijos, cada dispositivo donde se instaló
Equalizer APO (la clave «Child APOs» de Equalizer APO en el registro) suma su ``Definicion`` (``extras``): su pestaña en
Sonido, su ``jarvis-<clave>.txt`` (en plano) y su ``Device``/``Include`` en ``config.txt``, que se agregan solos
la próxima vez que Jarvis lee el ecualizador. Si está desconectado, sus ajustes quedan guardados.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

BANDAS = (25, 40, 63, 100, 160, 250, 400, 630, 1000, 1600, 2500, 4000, 6300, 10000, 16000)
GANANCIA_MIN, GANANCIA_MAX = -30.0, 30.0
BANDA_MIN, BANDA_MAX = -15.0, 15.0
PASO_ZONA = 3.0  # «subí los graves» sin decir cuánto
PASO_GANANCIA = 3.0

MARCA = "# Jarvis:"
RESPALDO = "config.txt.jarvis-respaldo"
CLAVE_REGISTRO = r"SOFTWARE\EqualizerAPO"


@dataclass(frozen=True)
class Definicion:
    clave: str
    nombre: str          # para el usuario
    flujo: str           # «Render» (salida) o «Capture» (entrada), como en el registro de Windows
    adaptador: str       # parte del nombre del aparato, en minúsculas (igual que jarvis_audio_devices)
    conexion: str        # nombre de la conexión en Windows por defecto
    archivo: str
    guid: str = ""       # los que se suman solos: el dispositivo exacto
    patron: str = ""     # y su «Device:» en config.txt («Lenovo LP40 Speakers»)


DISPOSITIVOS = (
    Definicion("auriculares", "Auriculares", "Render", "g533 gaming headset", "Speakers", "jarvis-auriculares.txt"),
    Definicion("microfono", "Micrófono", "Capture", "g533 gaming headset", "Microphone", "jarvis-microfono.txt"),
    Definicion("parlantes", "Parlantes", "Render", "high definition audio device", "Speakers", "jarvis-parlantes.txt"),
)
POR_CLAVE = {d.clave: d for d in DISPOSITIVOS}

ZONAS = {
    "graves": (25, 40, 63, 100, 160),
    "medios": (250, 400, 630, 1000, 1600, 2500),
    "agudos": (4000, 6300, 10000, 16000),
    "todo": BANDAS,
}
# Ajustes listos (2026-12-09, pedido del usuario: «más opciones de ecualización, en un desplegable»). No hay valores
# estándar publicados para 15 bandas: las curvas siguen el carácter de cada estilo en los reproductores conocidos
# (rock = graves y agudos arriba, medios abajo; loudness = graves y agudos arriba, medios un poco abajo; voz = sin
# graves, medios altos arriba), moderadas (hasta ±6 dB, salvo los cortes del micrófono). No tocan la ganancia.
#            25   40   63  100  160  250  400  630   1k 1.6k 2.5k   4k 6.3k  10k  16k
PRESETS = {
    "plano": (0,) * 15,
    "mas_graves": (6, 5, 4, 3, 1.5, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
    "menos_graves": (-6, -5, -4, -3, -1.5, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
    "mas_agudos": (0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 4),
    "menos_agudos": (0, 0, 0, 0, 0, 0, 0, 0, 0, 0, -1, -2, -3, -4, -5),
    "loudness": (6, 5, 4, 2.5, 1, 0, -1, -1.5, -1, 0, 1, 2, 3, 3.5, 4),
    "noche": (-6, -4, -2, 0, 0, 0, 0, 0, 0, 0, 0, -1, -2, -4, -6),
    "voz_clara": (-8, -7, -5, -3, -1, 0, 0, 0, 1, 2, 3, 3, 2, 0, -2),
    "rock": (5, 4.5, 3.5, 2, 0.5, -1, -2, -1.5, 0, 1.5, 3, 4, 4.5, 5, 4.5),
    "pop": (-1, -0.5, 0, 1, 2, 3, 3.5, 3, 2, 1, 0, -0.5, 0.5, 1, 1.5),
    "electronica": (6, 6, 5, 3, 1, 0, -1.5, -2, -1, 0, 1, 2.5, 3.5, 4, 4.5),
    "hip_hop": (6, 6, 5.5, 4, 2, 0, -1, -1.5, -0.5, 1, 2, 1, 1.5, 2, 2),
    "latina": (4, 4, 3.5, 2.5, 1, 0, -0.5, 0, 1, 2, 2.5, 3, 2.5, 2, 1.5),
    "jazz": (2, 2, 2.5, 2, 1, 0, -1, -1, 0, 1, 2, 2.5, 3, 3, 2.5),
    "clasica": (1, 1, 1, 0.5, 0, 0, 0, 0, 0, 0, 0, -1, -2, -3, -3.5),
    "acustica": (2, 2, 2, 1.5, 1, 0.5, 0, 0.5, 1, 1.5, 2, 2.5, 2, 1.5, 1),
    "juegos": (-3, -2, -1, 0, 0, 0, 0, 0.5, 1, 2.5, 4, 4.5, 3, 1, 0),
    "peliculas": (5, 4.5, 4, 3, 1, 0, 0, 0.5, 1.5, 2.5, 2.5, 2, 1.5, 1, 0.5),
    "parlantes_chicos": (-6, -4, -1, 3, 4, 3, 1, 0, 0, 0, 1, 1.5, 1, 0, -1),
    "sin_zumbido": (-12, -10, -8, -5, -1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
    "voz_de_radio": (-10, -8, -4, 0, 2, 2, 0, -1, 0, 1.5, 3, 3.5, 2, 0, -3),
}
NOMBRES_PRESET = {
    "plano": "Plano", "mas_graves": "Más graves", "menos_graves": "Menos graves", "mas_agudos": "Más agudos",
    "menos_agudos": "Menos agudos", "loudness": "Loudness (volumen bajo)", "noche": "Noche (sin picos)",
    "voz_clara": "Voz clara", "rock": "Rock", "pop": "Pop", "electronica": "Electrónica", "hip_hop": "Hip-hop",
    "latina": "Latina / cumbia", "jazz": "Jazz", "clasica": "Clásica", "acustica": "Acústica",
    "juegos": "Juegos (pasos y disparos)", "peliculas": "Películas", "parlantes_chicos": "Parlantes chicos",
    "sin_zumbido": "Sin zumbido grave", "voz_de_radio": "Voz de radio",
}
# Una línea de cómo suena cada uno (las tarjetas del selector de la sección Sonido).
DESCRIPCION_PRESET = {
    "plano": "Todo en 0: el sonido tal cual", "mas_graves": "Más cuerpo en los graves",
    "menos_graves": "Menos retumbe en los graves", "mas_agudos": "Más brillo y detalle",
    "menos_agudos": "Agudos suaves, menos sibilancia", "loudness": "Para escuchar a volumen bajo",
    "noche": "Sin graves ni agudos fuertes", "voz_clara": "Voces al frente, sin graves",
    "rock": "Graves y agudos arriba, medios atrás", "pop": "Voces al frente, medios cálidos",
    "electronica": "Sub-graves fuertes y brillo", "hip_hop": "Graves profundos, voces claras",
    "latina": "Bajo marcado y percusión brillante", "jazz": "Cálido, con aire en los agudos",
    "clasica": "Natural, agudos suaves", "acustica": "Instrumentos y voces abiertas",
    "juegos": "Realza pasos y disparos", "peliculas": "Graves de cine y diálogos claros",
    "parlantes_chicos": "Más cuerpo sin forzar el sub-grave", "sin_zumbido": "Corta el zumbido y los golpes graves",
    "voz_de_radio": "Voz con presencia, como en la radio",
}
GRUPOS_PRESET = (
    ("General", ("plano", "mas_graves", "menos_graves", "mas_agudos", "menos_agudos", "loudness", "noche",
                 "voz_clara")),
    ("Música", ("rock", "pop", "electronica", "hip_hop", "latina", "jazz", "clasica", "acustica")),
    ("Uso", ("juegos", "peliculas", "parlantes_chicos")),
    ("Micrófono", ("sin_zumbido", "voz_de_radio")),
)


class ErrorEcualizador(RuntimeError):
    pass


class ConfigAjena(ErrorEcualizador):
    """``config.txt`` no es el de Jarvis (lo cambió el Editor u otro programa)."""


@dataclass
class Equipo:
    """Un dispositivo de Windows encontrado para una ``Definicion``."""
    guid: str
    adaptador: str       # «Logitech G533 Gaming Headset»
    conexion: str        # «Speakers», «Microphone»
    con_apo: bool        # Equalizer APO instalado en él


@dataclass
class Ajuste:
    ganancia: float = 0.0
    bandas: list[float] = field(default_factory=lambda: [0.0] * len(BANDAS))
    extra: list[str] = field(default_factory=list)  # otras órdenes de Equalizer APO, tal cual

    def copia(self) -> "Ajuste":
        return Ajuste(self.ganancia, list(self.bandas), list(self.extra))


# --- Archivos ------------------------------------------------------------------------------------

def _numero(texto: str) -> float:
    return float(texto.replace(",", "."))


def leer_ajuste(texto: str) -> Ajuste:
    """Preamp (sumados, como hace Equalizer APO), GraphicEQ (las 15 bandas; otras frecuencias se ignoran) y el
    resto de las órdenes sin tocar. Los comentarios y las líneas vacías se descartan."""
    ajuste = Ajuste()
    for linea in texto.splitlines():
        limpia = linea.strip()
        if not limpia or limpia.startswith("#"):
            continue
        orden, _, resto = limpia.partition(":")
        orden = orden.strip().lower()
        if orden == "preamp":
            encontrado = re.search(r"-?\d+(?:[.,]\d+)?", resto)
            if encontrado:
                ajuste.ganancia += _numero(encontrado.group())
        elif orden == "graphiceq":
            valores = {}
            for par in resto.split(";"):
                partes = par.split()
                if len(partes) == 2:
                    try:
                        valores[round(_numero(partes[0]))] = _numero(partes[1])
                    except ValueError:
                        continue
            ajuste.bandas = [valores.get(f, 0.0) for f in BANDAS]
        else:
            ajuste.extra.append(limpia)
    return ajuste


def _db(valor: float) -> str:
    return f"{valor:g}"


def texto_ajuste(ajuste: Ajuste, definicion: Definicion) -> str:
    # Solo ASCII: Equalizer APO no siempre lee los acentos y los comentarios no hacen falta con ellos.
    lineas = [f"{MARCA} {definicion.clave} (se cambia en la seccion Sonido de Jarvis o aca mismo)",
              f"Preamp: {_db(ajuste.ganancia)} dB", *ajuste.extra,
              "GraphicEQ: " + "; ".join(f"{f} {_db(g)}" for f, g in zip(BANDAS, ajuste.bandas))]
    return "\n".join(lineas) + "\n"


def texto_config(equipos: dict[str, Equipo | None], definiciones=DISPOSITIVOS) -> str:
    lineas = [f"{MARCA} un ajuste por dispositivo (seccion Sonido de Jarvis).",
              f"# Lo que habia antes quedo en {RESPALDO}."]
    for definicion in definiciones:
        equipo = equipos.get(definicion.clave)
        if definicion.patron:
            patron = definicion.patron
        else:
            patron = (f"{equipo.adaptador} {equipo.conexion}" if equipo
                      else f"{definicion.adaptador.title()} {definicion.conexion}")
        lineas += [f"Device: {patron}", f"Include: {definicion.archivo}"]
    lineas.append("Device: all")
    return "\n".join(lineas) + "\n"


REINTENTOS_ESCRITURA = 5


def _escribir(ruta: Path, texto: str, *, esperar=None) -> None:
    """Escritura directa sobre el archivo (2026-12-09: con un temporal y ``os.replace``, Windows daba «acceso
    denegado»: Equalizer APO tiene abiertos los archivos que incluye y no deja reemplazarlos, aunque sí
    escribirlos). Si justo lo está leyendo, se reintenta un momento después."""
    import time

    esperar = esperar or time.sleep
    viejo = ruta.with_suffix(ruta.suffix + ".tmp")  # de la versión que usaba un temporal
    if viejo.exists():
        try:
            viejo.unlink()
        except OSError:
            pass
    for intento in range(REINTENTOS_ESCRITURA):
        try:
            with open(ruta, "w", encoding="utf-8", newline="\r\n") as archivo:
                archivo.write(texto)
            return
        except PermissionError as error:
            if intento == REINTENTOS_ESCRITURA - 1:
                raise ErrorEcualizador(f"Windows no me deja escribir {ruta.name} en la carpeta de Equalizer APO "
                                       f"({error.strerror or error}).") from error
            esperar(0.1)


# --- Windows -----------------------------------------------------------------------------------------

def carpeta_config() -> Path | None:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, CLAVE_REGISTRO) as clave:
            ruta = Path(winreg.QueryValueEx(clave, "ConfigPath")[0])
    except OSError:
        return None
    return ruta if ruta.is_dir() else None


def carpeta_programa() -> Path | None:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, CLAVE_REGISTRO) as clave:
            return Path(winreg.QueryValueEx(clave, "InstallPath")[0])
    except OSError:
        return None


@dataclass(frozen=True)
class Dispositivo:
    """Un dispositivo de audio de Windows (registro MMDevices), conectado o no."""
    guid: str
    flujo: str           # «Render» o «Capture»
    adaptador: str       # «Lenovo LP40»
    conexion: str        # «Speakers»
    activo: bool         # DeviceState 1 (conectado y habilitado)


def leer_registro() -> tuple[list[Dispositivo], set[str]]:
    """Todos los dispositivos de audio de Windows y los GUID (en minúsculas) donde está Equalizer APO."""
    import winreg

    con_apo: set[str] = set()
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, CLAVE_REGISTRO + r"\Child APOs") as clave:
            i = 0
            while True:
                try:
                    con_apo.add(winreg.EnumKey(clave, i).lower())
                except OSError:
                    break
                i += 1
    except OSError:
        pass
    dispositivos: list[Dispositivo] = []
    base = r"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio"
    for flujo in ("Render", "Capture"):
        try:
            raiz = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, f"{base}\\{flujo}")
        except OSError:
            continue
        with raiz:
            i = 0
            while True:
                try:
                    guid = winreg.EnumKey(raiz, i)
                except OSError:
                    break
                i += 1
                try:
                    with winreg.OpenKey(raiz, guid) as equipo:
                        estado = winreg.QueryValueEx(equipo, "DeviceState")[0]
                    with winreg.OpenKey(raiz, guid + r"\Properties") as props:
                        conexion = str(winreg.QueryValueEx(props, "{a45c254e-df1c-4efd-8020-67d146a850e0},2")[0])
                        adaptador = str(winreg.QueryValueEx(props, "{b3f8fa53-0004-438e-9003-51a46e139bfc},6")[0])
                except OSError:
                    continue
                dispositivos.append(Dispositivo(guid, flujo, adaptador, conexion, estado == 1))
    return dispositivos, con_apo


def _es_fijo(dispositivo: Dispositivo) -> bool:
    """¿Lo cubre uno de los tres fijos? (mismo tipo, nombre y conexión: el G533 aparece varias veces)."""
    return any(d.flujo == dispositivo.flujo and d.adaptador in dispositivo.adaptador.lower()
               and d.conexion.lower() == dispositivo.conexion.lower() for d in DISPOSITIVOS)


def _clave_de(texto: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", _normalizar(texto)).strip("-") or "dispositivo"


def extras(dispositivos: list[Dispositivo], con_apo: set[str]) -> list[Definicion]:
    """Una ``Definicion`` por cada dispositivo con Equalizer APO que no es uno de los tres fijos."""
    usadas = {d.clave for d in DISPOSITIVOS}
    nuevas = []
    for dispositivo in sorted(dispositivos, key=lambda d: (d.flujo != "Render", d.adaptador.lower(), d.guid)):
        if dispositivo.guid.lower() not in con_apo or _es_fijo(dispositivo):
            continue
        entrada = dispositivo.flujo == "Capture"
        clave = base = _clave_de(dispositivo.adaptador + (" microfono" if entrada else ""))
        n = 2
        while clave in usadas:
            clave, n = f"{base}-{n}", n + 1
        usadas.add(clave)
        nuevas.append(Definicion(clave, dispositivo.adaptador + (" · micrófono" if entrada else ""), dispositivo.flujo,
                                 dispositivo.adaptador.lower(), dispositivo.conexion, f"jarvis-{clave}.txt",
                                 guid=dispositivo.guid, patron=f"{dispositivo.adaptador} {dispositivo.conexion}"))
    return nuevas


def equipos_para(definiciones, dispositivos: list[Dispositivo], con_apo: set[str]) -> dict[str, Equipo | None]:
    """El dispositivo conectado de cada ``Definicion`` (None si no está)."""
    encontrados: dict[str, Equipo | None] = {}
    for definicion in definiciones:
        encontrados[definicion.clave] = None
        for dispositivo in dispositivos:
            if not dispositivo.activo or dispositivo.flujo != definicion.flujo:
                continue
            if definicion.guid:
                coincide = dispositivo.guid.lower() == definicion.guid.lower()
            else:
                coincide = definicion.adaptador in dispositivo.adaptador.lower()
            if coincide:
                encontrados[definicion.clave] = Equipo(dispositivo.guid, dispositivo.adaptador, dispositivo.conexion,
                                                       dispositivo.guid.lower() in con_apo)
                break
    return encontrados


def buscar_equipos() -> dict[str, Equipo | None]:
    """Los dispositivos activos de Windows (registro MMDevices) para cada ``Definicion``, y si tienen APO."""
    import winreg

    con_apo: set[str] = set()
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, CLAVE_REGISTRO + r"\Child APOs") as clave:
            i = 0
            while True:
                try:
                    con_apo.add(winreg.EnumKey(clave, i).lower())
                except OSError:
                    break
                i += 1
    except OSError:
        pass
    encontrados: dict[str, Equipo | None] = {}
    base = r"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio"
    for definicion in DISPOSITIVOS:
        encontrados[definicion.clave] = None
        try:
            raiz = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, f"{base}\\{definicion.flujo}")
        except OSError:
            continue
        with raiz:
            i = 0
            while True:
                try:
                    guid = winreg.EnumKey(raiz, i)
                except OSError:
                    break
                i += 1
                try:
                    with winreg.OpenKey(raiz, guid) as equipo:
                        if winreg.QueryValueEx(equipo, "DeviceState")[0] != 1:
                            continue
                    with winreg.OpenKey(raiz, guid + r"\Properties") as props:
                        conexion = str(winreg.QueryValueEx(props, "{a45c254e-df1c-4efd-8020-67d146a850e0},2")[0])
                        adaptador = str(winreg.QueryValueEx(props, "{b3f8fa53-0004-438e-9003-51a46e139bfc},6")[0])
                except OSError:
                    continue
                if definicion.adaptador in adaptador.lower():
                    encontrados[definicion.clave] = Equipo(guid, adaptador, conexion, guid.lower() in con_apo)
                    break
    return encontrados


# --- El ecualizador ---------------------------------------------------------------------------------

class Ecualizador:
    def __init__(self, carpeta: Path | None = None, *, equipos=None, registro=leer_registro) -> None:
        """``equipos``: solo los tres fijos, de esa función (pruebas). Si no, del ``registro`` de Windows, con los
        dispositivos que se suman solos."""
        self._carpeta = carpeta
        self._buscar = equipos
        self._registro = registro
        self._equipos: dict[str, Equipo | None] | None = None
        self._definiciones: tuple[Definicion, ...] = DISPOSITIVOS
        self._cerrojo = threading.Lock()
        self.ultimo: dict[str, Ajuste] = {}  # lo último que escribió Jarvis (para el verificador)

    @property
    def carpeta(self) -> Path:
        carpeta = self._carpeta or carpeta_config()
        if carpeta is None:
            raise ErrorEcualizador("No encuentro Equalizer APO instalado en esta PC.")
        return carpeta

    def equipos(self, *, refrescar: bool = False) -> dict[str, Equipo | None]:
        if self._equipos is None or refrescar:
            try:
                if self._buscar is not None:
                    self._equipos = self._buscar()
                else:
                    dispositivos, con_apo = self._registro()
                    nuevas = tuple(extras(dispositivos, con_apo))
                    antes = {d.clave for d in self._definiciones}
                    self._definiciones = (*DISPOSITIVOS, *nuevas)
                    if self._equipos is not None and {d.clave for d in self._definiciones} - antes:
                        log.info("Equalizer APO: dispositivos nuevos: %s.",
                                 ", ".join(d.nombre for d in self._definiciones if d.clave not in antes))
                    self._equipos = equipos_para(self._definiciones, dispositivos, con_apo)
            except Exception as error:  # el registro de Windows no se pudo leer
                log.info("No pude leer los dispositivos de audio (%s).", error)
                self._equipos = {d.clave: None for d in self._definiciones}
        return self._equipos

    def definiciones(self) -> tuple[Definicion, ...]:
        """Los tres fijos y los que se sumaron solos, en el orden de las pestañas."""
        self.equipos()
        return self._definiciones

    def definicion(self, clave: str) -> Definicion:
        for definicion in self.definiciones():
            if definicion.clave == clave:
                return definicion
        raise ErrorEcualizador(f"No conozco el dispositivo «{clave}».")

    def resolver(self, dicho: str) -> str:
        """La clave de lo que se dijo: una clave, «auriculares», «auriculares lenovo», «parlantes edifier»."""
        claves = {d.clave for d in self.definiciones()}
        if dicho in claves:
            return dicho
        palabras = _normalizar(dicho).split()
        tipo = next((_DISPOSITIVO_DICHO[p] for p in palabras if p in _DISPOSITIVO_DICHO), None)
        resto = [p for p in palabras if p not in _DISPOSITIVO_DICHO and p not in ("de", "del", "los", "las", "el", "la")]
        if not resto:
            if tipo:
                return tipo
            raise ErrorEcualizador(f"No conozco el dispositivo «{dicho}».")
        equipos = self.equipos()

        def palabras_de(d: Definicion) -> str:  # con el nombre completo de Windows («Logitech G533…»)
            equipo = equipos.get(d.clave)
            return _normalizar(f"{d.nombre} {d.adaptador} {d.clave} {equipo.adaptador if equipo else ''}")

        candidatos = [d for d in self.definiciones()
                      if all(p in palabras_de(d).replace("-", " ").split() for p in resto)]
        if tipo == "microfono":
            candidatos = [d for d in candidatos if d.flujo == "Capture"]
        elif tipo is not None:
            candidatos = [d for d in candidatos if d.flujo == "Render"]
        if candidatos:
            return candidatos[0].clave
        nombres = ", ".join(d.nombre for d in self.definiciones())
        raise ErrorEcualizador(f"No encuentro «{dicho}» entre los dispositivos con Equalizer APO ({nombres}).")

    def _sumar_nuevos(self, carpeta: Path, config: Path) -> None:
        """``config.txt`` ya es de Jarvis: si hay dispositivos nuevos con Equalizer APO, les agrega su archivo (en
        plano: no tenían nada) y su ``Include``. Con la lista igual no se escribe (Equalizer APO lo relee)."""
        texto = config.read_text(encoding="utf-8", errors="replace")
        incluidos = {m.lower() for m in re.findall(r"(?im)^\s*include\s*:\s*(\S+)", texto)}
        definiciones = self.definiciones()
        faltan = [d for d in definiciones if d.archivo.lower() not in incluidos]
        if not faltan:
            return
        for definicion in faltan:
            archivo = carpeta / definicion.archivo
            if not archivo.exists():
                _escribir(archivo, texto_ajuste(Ajuste(), definicion))
        _escribir(config, texto_config(self.equipos(), definiciones))
        log.info("Equalizer APO: sumé %s a config.txt.", ", ".join(d.nombre for d in faltan))

    def es_de_jarvis(self) -> bool:
        ruta = self.carpeta / "config.txt"
        return ruta.is_file() and ruta.read_text(encoding="utf-8", errors="replace").lstrip().startswith(MARCA)

    def preparar(self, *, tomar_control: bool = False) -> None:
        """Deja ``config.txt`` con un ``Include`` por dispositivo. La primera vez, cada dispositivo con Equalizer
        APO arranca con lo que había (los que no lo tienen, en plano: si después se instala no suena distinto
        de golpe) y el original queda en el respaldo."""
        with self._cerrojo:
            carpeta = self.carpeta
            config = carpeta / "config.txt"
            if self.es_de_jarvis():
                self._sumar_nuevos(carpeta, config)
                return
            respaldo = carpeta / RESPALDO
            if respaldo.exists() and not tomar_control:
                raise ConfigAjena("Equalizer APO tiene otra configuración (se cambió desde su Editor). Decime "
                                  "«usá los ajustes de Jarvis en el ecualizador» y la vuelvo a tomar.")
            original = config.read_text(encoding="utf-8", errors="replace") if config.is_file() else ""
            if not respaldo.exists():
                respaldo.write_text(original, encoding="utf-8")
            base = leer_ajuste(original) if not re.search(r"(?im)^\s*device\s*:", original) else Ajuste()
            equipos = self.equipos(refrescar=True)
            for definicion in self.definiciones():
                archivo = carpeta / definicion.archivo
                if archivo.exists():
                    continue  # ya existía (de una vez anterior): se conserva
                equipo = equipos.get(definicion.clave)
                inicial = base.copia() if equipo is not None and equipo.con_apo else Ajuste()
                _escribir(archivo, texto_ajuste(inicial, definicion))
            _escribir(config, texto_config(equipos, self.definiciones()))
            log.info("Equalizer APO: config.txt con un ajuste por dispositivo (respaldo en %s).", RESPALDO)

    def ajuste(self, clave: str) -> Ajuste:
        definicion = self.definicion(clave)
        self.preparar()
        archivo = self.carpeta / definicion.archivo
        return leer_ajuste(archivo.read_text(encoding="utf-8", errors="replace")) if archivo.is_file() else Ajuste()

    def guardar(self, clave: str, ajuste: Ajuste) -> Ajuste:
        definicion = self.definicion(clave)
        ajuste = Ajuste(_limitar(ajuste.ganancia, GANANCIA_MIN, GANANCIA_MAX),
                        [_limitar(g, BANDA_MIN, BANDA_MAX) for g in ajuste.bandas], list(ajuste.extra))
        self.preparar()
        with self._cerrojo:
            _escribir(self.carpeta / definicion.archivo, texto_ajuste(ajuste, definicion))
            self.ultimo[clave] = ajuste.copia()
        return ajuste

    def aplicar(self, clave: str, accion: str, *, preset: str | None = None, zona: str | None = None,
                db: float | None = None, ganancia: float | None = None,
                bandas: list[float] | None = None) -> Ajuste:
        """``preset``: uno de ``PRESETS``. ``adjust``: suma ``db`` a la ``zona`` (o a la ganancia). ``set``: pone
        la ``zona`` (o la ganancia) en ``db``, o la ``ganancia`` y las ``bandas`` dadas."""
        actual = self.ajuste(clave)
        nuevo = actual.copia()
        if accion == "preset":
            if preset not in PRESETS:
                raise ErrorEcualizador(f"No conozco el ajuste «{preset}».")
            nuevo.bandas = [float(v) for v in PRESETS[preset]]
        elif accion in ("adjust", "set"):
            if bandas is not None:
                if len(bandas) != len(BANDAS):
                    raise ErrorEcualizador(f"Hacen falta {len(BANDAS)} bandas.")
                nuevo.bandas = [float(v) for v in bandas]
            if ganancia is not None:
                nuevo.ganancia = float(ganancia)
            if zona is not None:
                cuanto = float(db if db is not None else (PASO_GANANCIA if zona == "ganancia" else PASO_ZONA))
                if zona == "ganancia":
                    nuevo.ganancia = nuevo.ganancia + cuanto if accion == "adjust" else cuanto
                elif zona in ZONAS:
                    for i, frecuencia in enumerate(BANDAS):
                        if frecuencia in ZONAS[zona]:
                            nuevo.bandas[i] = nuevo.bandas[i] + cuanto if accion == "adjust" else cuanto
                else:
                    raise ErrorEcualizador(f"No conozco la zona «{zona}».")
            elif bandas is None and ganancia is None:
                raise ErrorEcualizador("Decime qué cambiar: graves, medios, agudos o la ganancia.")
        elif accion == "sin_saturar":
            # La ganancia justa para que el refuerzo más alto quede en 0 dB, y sin el refuerzo de graves de ejemplo
            # de Equalizer APO (``example.txt``, que viene en su configuración inicial).
            nuevo.extra = [linea for linea in nuevo.extra if linea.replace(" ", "").lower() != "include:example.txt"]
            nuevo.ganancia = -(max(0.0, max(nuevo.bandas)) + self.refuerzo_incluido(nuevo))
        elif accion != "status":
            raise ErrorEcualizador(f"Acción desconocida: {accion}.")
        return self.guardar(clave, nuevo) if accion != "status" else actual

    # --- Saturación (2026-12-09, pedido del usuario: «siento un ruido, como de saturación») ---------------

    def refuerzo_incluido(self, ajuste: Ajuste) -> float:
        """El refuerzo más alto de los filtros de otros archivos que incluye (p. ej. ``example.txt``: +4 dB)."""
        maximo = 0.0
        for linea in ajuste.extra:
            orden, _, nombre = linea.partition(":")
            if orden.strip().lower() != "include":
                continue
            try:
                texto = (self.carpeta / nombre.strip()).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for filtro in re.finditer(r"(?im)^\s*filter[^:]*:\s*on\b.*?gain\s+(-?\d+(?:[.,]\d+)?)\s*db", texto):
                maximo = max(maximo, _numero(filtro.group(1)))
        return maximo

    def pico(self, ajuste: Ajuste) -> float:
        """Cuánto puede subir la señal en el punto más reforzado: ganancia + banda más alta + filtros incluidos.
        Por encima de 0 dB, lo que suena fuerte se recorta (saturación digital)."""
        return ajuste.ganancia + max(0.0, max(ajuste.bandas)) + self.refuerzo_incluido(ajuste)

    def abrir_editor(self) -> None:
        self._abrir("Editor.exe")

    def abrir_configurador(self) -> None:
        self._abrir("DeviceSelector.exe")

    def _abrir(self, programa: str) -> None:
        carpeta = carpeta_programa()
        ruta = carpeta / programa if carpeta else None
        if ruta is None or not ruta.is_file():
            raise ErrorEcualizador(f"No encuentro {programa} de Equalizer APO.")
        # Con la carpeta del programa como carpeta de trabajo: el editor busca sus plugins de Qt en «qt\» relativo
        # a ella, y abierto desde la de Jarvis fallaba con «no Qt platform plugin could be initialized» (2026-12-11).
        os.startfile(str(ruta), cwd=str(carpeta))  # noqa: S606 (programa de Equalizer APO, ruta del registro)


def validar_bandas(valor: object) -> list[float]:
    """Para el registro de herramientas: 15 números entre ``BANDA_MIN`` y ``BANDA_MAX``."""
    if not isinstance(valor, list) or len(valor) != len(BANDAS):
        raise ValueError(f"hacen falta {len(BANDAS)} bandas")
    bandas = []
    for item in valor:
        if isinstance(item, bool) or not isinstance(item, (int, float)) or not BANDA_MIN <= item <= BANDA_MAX:
            raise ValueError(f"cada banda va de {BANDA_MIN:g} a {BANDA_MAX:g} dB")
        bandas.append(float(item))
    return bandas


def _definicion(clave: str) -> Definicion:
    if clave not in POR_CLAVE:
        raise ErrorEcualizador(f"No conozco el dispositivo «{clave}».")
    return POR_CLAVE[clave]


def _limitar(valor: float, minimo: float, maximo: float) -> float:
    return round(min(maximo, max(minimo, float(valor))) * 2) / 2  # medios dB, como los controles


def _signo(valor: float) -> str:
    return f"{valor:+g}".replace(".", ",") if valor else "0"


def resumen(clave: str, ajuste: Ajuste, equipo: Equipo | None, pico: float | None = None,
            definicion: Definicion | None = None) -> str:
    """«Auriculares: ganancia +20 dB; graves +3, medios 0, agudos −1,5 dB (promedios).» Con ``pico`` por encima de
    0 dB, el aviso de que puede saturar. ``definicion``: la de un dispositivo que se sumó solo."""
    definicion = definicion or _definicion(clave)
    partes = []
    for zona in ("graves", "medios", "agudos"):
        valores = [g for f, g in zip(BANDAS, ajuste.bandas) if f in ZONAS[zona]]
        partes.append(f"{zona} {_signo(round(sum(valores) / len(valores) * 2) / 2)}")
    texto = f"{definicion.nombre}: ganancia {_signo(ajuste.ganancia)} dB; {', '.join(partes)} dB."
    if pico is not None and pico > 0:
        texto += (f" Puede saturar (hasta {_signo(pico)} dB por encima del máximo): decime «evitá la saturación» o "
                  "bajá la ganancia y subí el volumen de Windows.")
    if equipo is None:
        texto += (" No está conectado ahora: el ajuste queda guardado para cuando lo conectes." if definicion.guid
                  else " No encuentro ese dispositivo conectado.")
    elif not equipo.con_apo:
        texto += (" Ojo: Equalizer APO no está activado en ese dispositivo, así que no se nota hasta activarlo "
                  "(sección Sonido → ACTIVAR, y reiniciar la PC).")
    return texto


# --- Por voz --------------------------------------------------------------------------------------------

def _normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto.casefold())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = re.sub(r"[¿?¡!.,;:«»\"']", " ", texto)
    return " ".join(texto.split())


_DISPOSITIVO_DICHO = {
    "auriculares": "auriculares", "auricular": "auriculares", "cascos": "auriculares", "headset": "auriculares",
    "vinchas": "auriculares", "microfono": "microfono", "mic": "microfono", "micro": "microfono",
    "parlantes": "parlantes", "parlante": "parlantes", "altavoces": "parlantes", "bocinas": "parlantes",
}
_DISP_RE = "|".join(sorted(map(re.escape, _DISPOSITIVO_DICHO), key=len, reverse=True))
# Con una palabra más, la marca de un dispositivo que se sumó solo (2026-12-14): «de los auriculares lenovo».
_NO_MARCA = r"(?:en|a|al|hasta|como|modo|un|poco|mas|menos|ahora|por|favor|y|que|db)\b"
_DE_DISP = (rf"(?:\s+(?:de|del|a|al|en|para)\s+(?:(?:los|las|el|la|mis|mi)\s+)?(?P<disp>{_DISP_RE})"
            rf"(?:\s+(?P<marca>(?!{_NO_MARCA})[a-z][a-z0-9]*))?)?")
_CUANTO = r"(?:\s+(?P<modo>en|a|hasta)?\s*(?P<n>\d+(?:[.,]\d+)?)\s*(?:db|decibeles|decibelios|decibel)?)?"
_ZONA_DICHA = {"graves": "graves", "bajos": "graves", "agudos": "agudos", "medios": "medios", "ganancia": "ganancia",
               "preamp": "ganancia", "preamplificador": "ganancia", "preamplificacion": "ganancia"}
_ZONA_RE = "|".join(sorted(_ZONA_DICHA, key=len, reverse=True))
_SUBIR = r"subi|sube|subir|subime|subile|aumenta|aumentale|aumenta|levanta|mas"
_BAJAR = r"baja|bajale|bajame|bajar|disminui|disminuye|reduci|reduce|menos|saca|sacale"
_AJUSTE = re.compile(rf"^(?P<verbo>{_SUBIR}|{_BAJAR})\s+(?:(?:los|las|el|la|un\s+poco\s+(?:los|las|la|el)?)\s*)?"
                     rf"(?P<zona>{_ZONA_RE}){_DE_DISP}{_CUANTO}$")
_PONER_GANANCIA = re.compile(rf"^(?:pon|pone|ponme|deja|dejame|cambia)\s+(?:la\s+)?(?P<zona>ganancia|preamp){_DE_DISP}"
                             r"\s+(?:en|a)\s+(?P<menos>menos\s+)?(?P<n>\d+(?:[.,]\d+)?)\s*(?:db|decibeles|decibelios)?$")
_PRESET_DICHO = {"plano": "plano", "normal": "plano", "neutro": "plano", "graves": "mas_graves",
                 "mas graves": "mas_graves", "bajos": "mas_graves", "menos graves": "menos_graves",
                 "agudos": "mas_agudos", "mas agudos": "mas_agudos", "menos agudos": "menos_agudos",
                 "loudness": "loudness", "noche": "noche", "nocturno": "noche", "voz": "voz_clara",
                 "voz clara": "voz_clara", "rock": "rock", "pop": "pop", "electronica": "electronica",
                 "electronico": "electronica", "hip hop": "hip_hop", "hiphop": "hip_hop", "rap": "hip_hop",
                 "trap": "hip_hop", "latina": "latina", "latino": "latina", "cumbia": "latina",
                 "reggaeton": "latina", "jazz": "jazz", "clasica": "clasica", "clasico": "clasica",
                 "acustica": "acustica", "acustico": "acustica", "juegos": "juegos", "juego": "juegos",
                 "gaming": "juegos", "peliculas": "peliculas", "pelicula": "peliculas", "cine": "peliculas",
                 "parlantes chicos": "parlantes_chicos", "sin zumbido": "sin_zumbido",
                 "voz de radio": "voz_de_radio", "radio": "voz_de_radio"}
_PRESET_RE = "|".join(sorted(map(re.escape, _PRESET_DICHO), key=len, reverse=True))
_PRESET = re.compile(rf"^(?:pon|pone|ponme|deja|dejame|activa|cambia|configura)\s+(?:el\s+)?(?:ecualizador|eq|sonido)"
                     rf"{_DE_DISP}\s+(?:en|a|al|como)\s+(?:modo\s+)?(?P<preset>{_PRESET_RE})$")
_REINICIAR = (re.compile(rf"^(?:resetea|reinicia|restablece|limpia|aplana)\s+(?:el\s+)?(?:ecualizador|eq){_DE_DISP}$"),
              re.compile(rf"^ecualizador\s+(?:plano|en\s+plano){_DE_DISP}$"))
_ESTADO = (re.compile(rf"^(?:como\s+esta|como\s+tengo|que\s+tiene|que\s+tengo\s+en)\s+(?:el\s+)?(?:ecualizador|eq)"
                      rf"{_DE_DISP}$"),
           re.compile(rf"^(?:cual\s+es|como\s+esta)\s+la\s+ganancia{_DE_DISP}$"))
_TOMAR = re.compile(r"^(?:usa|volve\s+a\s+usar|recupera)\s+(?:los\s+)?ajustes\s+de\s+jarvis\s+en\s+el\s+ecualizador$")
# «Evitá la saturación de los auriculares», «sacá la saturación», «que no sature el sonido» (2026-12-09).
_SIN_SATURAR = re.compile(rf"^(?:(?:evita|evitar|saca|sacale|saca|quita|quitale|corregi|arregla)\s+(?:la\s+)?"
                          rf"saturacion|que\s+no\s+sature(?:\s+el\s+sonido)?|no\s+satures){_DE_DISP}$")


def _disp(m: re.Match) -> str:
    """«auriculares», «auriculares lenovo» (lo resuelve ``Ecualizador.resolver``) o «actual»."""
    dicho = _DISPOSITIVO_DICHO.get(m.group("disp") or "", "actual")
    marca = m.groupdict().get("marca")
    return f"{dicho} {marca}" if marca and dicho != "actual" else dicho


def detectar(texto: str) -> tuple[str, dict[str, object]] | None:
    """«Subí los graves de los auriculares», «bajá los agudos 2 dB», «subí la ganancia del micrófono a 10»,
    «poné el ecualizador de los parlantes en plano», «¿cómo está el ecualizador del micrófono?»,
    «evitá la saturación de los auriculares»."""
    consulta = _normalizar(texto)
    if (m := _SIN_SATURAR.fullmatch(consulta)) is not None:
        return "audio_equalizer", {"device": _disp(m),
                                   "action": "sin_saturar"}
    if not re.search(rf"\b(?:{_ZONA_RE}|ecualizador|eq)\b", consulta):
        return None
    if _TOMAR.fullmatch(consulta):
        return "audio_equalizer", {"device": "actual", "action": "status", "take_control": True}
    if (m := _AJUSTE.fullmatch(consulta)) is not None:
        zona = _ZONA_DICHA[m.group("zona")]
        if zona == "ganancia" and m.group("disp") is None and m.group("verbo") in ("mas", "menos"):
            return None  # «más ganancia» sola es ambigua
        argumentos: dict[str, object] = {"device": _disp(m),
                                         "zone": zona}
        bajar = re.fullmatch(_BAJAR, m.group("verbo")) is not None
        if m.group("n") is not None:
            cuanto = _numero(m.group("n"))
            if m.group("modo") in ("a", "hasta"):  # «subí la ganancia a 10»: el valor final
                argumentos.update(action="set", db=-cuanto if bajar and zona != "ganancia" else cuanto)
                return "audio_equalizer", argumentos
            argumentos.update(action="adjust", db=-cuanto if bajar else cuanto)
        else:
            argumentos.update(action="adjust", db=-(PASO_GANANCIA if zona == "ganancia" else PASO_ZONA) if bajar
                              else (PASO_GANANCIA if zona == "ganancia" else PASO_ZONA))
        return "audio_equalizer", argumentos
    if (m := _PONER_GANANCIA.fullmatch(consulta)) is not None:
        valor = _numero(m.group("n")) * (-1 if m.group("menos") else 1)
        return "audio_equalizer", {"device": _disp(m),
                                   "action": "set", "zone": "ganancia", "db": valor}
    if (m := _PRESET.fullmatch(consulta)) is not None:
        return "audio_equalizer", {"device": _disp(m),
                                   "action": "preset", "preset": _PRESET_DICHO[m.group("preset")]}
    for patrones, extra in ((_REINICIAR, {"action": "preset", "preset": "plano"}), (_ESTADO, {"action": "status"})):
        for patron in patrones:
            if (m := patron.fullmatch(consulta)) is not None:
                return "audio_equalizer", {"device": _disp(m), **extra}
    return None
