"""Focos inteligentes Tuya (AURA, 2026-12-15): prender, apagar, brillo, color y blanco cálido o frío.

Sin Tkinter. Jarvis le habla a cada foco **dentro de la red de casa** con ``tinytuya`` (protocolo local de
Tuya, sin la nube). Los focos Positivo Casa Inteligente son Tuya; el del cuarto usa el protocolo 3.5.

Cada foco está en ``focos.json``, junto a Jarvis y fuera de git porque tiene las claves locales:
``{"focos": [{"nombre", "id", "ip", "clave", "version"}]}``. Se arma con ``importar_asistente`` a partir del
``devices.json`` que deja ``python -m tinytuya wizard``. Si un foco no responde, se lo busca de nuevo en la red
por su id (el router pudo cambiarle la IP) y se guarda la IP nueva.

Las órdenes directas («prendé la luz», «luz azul», «poné la luz del cuarto al 30 %») solo se reconocen si
hay focos configurados y el lugar nombrado es uno de ellos: así «prendé la luz de la cámara 91» sigue
yendo a las cámaras y «desactivá la luz nocturna» a los ajustes de Windows.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import jarvis_core

ACCIONES = ("on", "off", "toggle", "brightness", "brighter", "dimmer", "color", "white")
PASO_BRILLO = 25  # «subí / bajá la luz»
ESPERA_SEGUNDOS = 4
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
                 "rosado": "rosa", "purpura": "violeta", "magenta": "fucsia"}
# Temperatura del blanco, 0 (cálido) a 100 (frío).
TEMPERATURAS = {"calida": 0, "calido": 0, "neutra": 50, "neutro": 50, "natural": 50, "fria": 100, "frio": 100}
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


_lock = threading.Lock()


def ruta() -> Path:
    return Path(jarvis_core.APP_DIR) / "focos.json"


def _normalizar(texto: str) -> str:
    sin_tildes = "".join(c for c in unicodedata.normalize("NFD", texto.casefold())
                         if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^\w\s%]", " ", sin_tildes).split())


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
                              str(item["clave"]), float(item.get("version") or 3.5)))
        except (KeyError, TypeError, ValueError):
            logging.warning("Un foco de %s está incompleto: se ignora.", archivo.name)
    return focos


def guardar(focos: list[Foco], archivo: Path | None = None) -> None:
    archivo = archivo or ruta()
    datos = {"focos": [{"nombre": f.nombre, "id": f.id, "ip": f.ip, "clave": f.clave, "version": f.version}
                       for f in focos]}
    with _lock:
        temporal = archivo.with_suffix(".tmp")
        temporal.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
        temporal.replace(archivo)


def importar_asistente(dispositivos: Path, archivo: Path | None = None) -> list[Foco]:
    """Pasa las luces del ``devices.json`` de ``tinytuya wizard`` a ``focos.json`` (conserva las IP ya
    conocidas). Devuelve los focos guardados."""
    datos = json.loads(Path(dispositivos).read_text(encoding="utf-8"))
    anteriores = {f.id: f for f in cargar(archivo)}
    focos = []
    for item in datos:
        if not item.get("key") or not item.get("id"):
            continue
        if item.get("category") and item["category"] not in CATEGORIAS_LUZ:
            continue
        previo = anteriores.get(item["id"])
        version = item.get("version") or (previo.version if previo else 3.5)
        focos.append(Foco(str(item.get("name") or item["id"]).strip(), item["id"],
                          str(item.get("ip") or (previo.ip if previo else "")), item["key"], float(version)))
    guardar(focos, archivo)
    return focos


# --- Elegir focos por nombre ---------------------------------------------------------------------------

def _palabras(texto: str) -> set[str]:
    palabras = set(_normalizar(texto).split())
    for grupo in _SINONIMOS:
        if palabras & grupo:
            palabras |= grupo
    return palabras - {"el", "la", "los", "las", "de", "del", "luz", "luces", "foco", "focos", "lampara"}


def elegir(nombre: str | None, focos: list[Foco]) -> list[Foco]:
    """«cuarto» → el foco cuyo nombre lo dice; «todas» → todos; sin nombre → el único que hay."""
    if not focos:
        raise FocosNoConfigurados("No hay focos configurados en Jarvis todavía.")
    consulta = _normalizar(nombre or "")
    if not consulta or consulta in _TODAS:
        if consulta or len(focos) == 1:
            return list(focos)
        raise FocoNoEncontrado("¿Qué luz? Tengo: " + ", ".join(f.nombre for f in focos) + ".")
    buscadas = _palabras(consulta)
    elegidos = [f for f in focos if buscadas and buscadas & _palabras(f.nombre)]
    if not elegidos:
        raise FocoNoEncontrado(f"No tengo ninguna luz «{nombre}». Tengo: " + ", ".join(f.nombre for f in focos) + ".")
    return elegidos


# --- Hablar con el foco --------------------------------------------------------------------------------

def _dispositivo(foco: Foco):
    import tinytuya

    dispositivo = tinytuya.BulbDevice(dev_id=foco.id, address=foco.ip or "Auto", local_key=foco.clave,
                                      version=foco.version)
    dispositivo.set_socketTimeout(ESPERA_SEGUNDOS)
    dispositivo.set_socketRetryLimit(1)
    return dispositivo


def _error(respuesta) -> str | None:
    if isinstance(respuesta, dict) and "Error" in respuesta:
        return str(respuesta.get("Error"))
    return None


def _buscar_ip(foco: Foco) -> str | None:
    import tinytuya

    try:
        hallado = tinytuya.find_device(dev_id=foco.id)
    except Exception:
        logging.debug("No se pudo buscar el foco en la red.", exc_info=True)
        return None
    return (hallado or {}).get("ip") or None


def _con_reintento(foco: Foco, operacion, *, focos: list[Foco] | None = None, archivo: Path | None = None):
    """Hace ``operacion(dispositivo)``. Si el foco no contesta, lo busca en la red por si cambió de IP."""
    try:
        respuesta = operacion(_dispositivo(foco))
        problema = _error(respuesta)
    except (OSError, RuntimeError) as error:
        respuesta, problema = None, str(error)
    if problema is None:
        return respuesta
    logging.info("El foco «%s» no respondió (%s): lo busco en la red.", foco.nombre, problema)
    ip = _buscar_ip(foco)
    if ip and ip != foco.ip:
        logging.info("El foco «%s» cambió de IP: la actualizo.", foco.nombre)
        foco.ip = ip
        todos = focos if focos is not None else cargar(archivo)
        for otro in todos:
            if otro.id == foco.id:
                otro.ip = ip
        guardar(todos, archivo)
        try:
            respuesta = operacion(_dispositivo(foco))
            if _error(respuesta) is None:
                return respuesta
        except (OSError, RuntimeError):
            logging.debug("El foco tampoco respondió en la IP nueva.", exc_info=True)
    raise RuntimeError(f"La luz «{foco.nombre}» no responde. ¿Está prendida de la llave de la pared?")


def _estado_crudo(dispositivo) -> dict:
    estado = dispositivo.state()
    if _error(estado):
        return estado
    maximo = float((getattr(dispositivo, "dpset", None) or {}).get("value_max") or 1000)
    modo = "color" if estado.get("mode") == "colour" else "blanco"
    brillo = (estado.get("brightness") or 0) / maximo * 100
    if modo == "color" and estado.get("colour"):
        try:  # en color, el brillo es la V del color (el DP de brillo es el del blanco)
            brillo = float(dispositivo.colour_hsv(estado)[2]) * 100
        except (TypeError, ValueError, IndexError, RuntimeError):
            logging.debug("No se pudo leer el color del foco.", exc_info=True)
    return {
        "encendida": bool(estado.get("is_on")),
        "modo": modo,
        "brillo": int(round(brillo)),
        "temperatura": int(round((estado.get("colourtemp") or 0) / maximo * 100)),
    }


def estado(foco: Foco, **contexto) -> dict:
    return _con_reintento(foco, _estado_crudo, **contexto)


def _aplicar(dispositivo, accion: str, nivel: int | None, color: str | None, temperatura: int | None):
    if accion == "off":
        return dispositivo.turn_off()
    if accion == "toggle":
        actual = _estado_crudo(dispositivo)
        if _error(actual):
            return actual
        return dispositivo.turn_off() if actual["encendida"] else dispositivo.turn_on()
    respuesta = dispositivo.turn_on()
    if accion == "on" or _error(respuesta):
        return respuesta
    if accion in ("brighter", "dimmer"):
        actual = _estado_crudo(dispositivo)
        if _error(actual):
            return actual
        paso = PASO_BRILLO if accion == "brighter" else -PASO_BRILLO
        return dispositivo.set_brightness_percentage(max(1, min(100, actual["brillo"] + paso)))
    if accion == "brightness":
        return dispositivo.set_brightness_percentage(max(1, min(100, int(nivel or 100))))
    if accion == "color":
        rojo, verde, azul = COLORES[color]
        respuesta = dispositivo.set_colour(rojo, verde, azul)
        if nivel and _error(respuesta) is None:
            respuesta = dispositivo.set_brightness_percentage(max(1, min(100, int(nivel))))
        return respuesta
    if accion == "white":
        return dispositivo.set_white_percentage(max(1, min(100, int(nivel or 100))),
                                                max(0, min(100, int(50 if temperatura is None else temperatura))))
    raise ValueError(f"Acción de luces desconocida: {accion}")


def nombre_color(color: str | None) -> str | None:
    if not color:
        return None
    clave = _normalizar(color)
    clave = _FORMAS_COLOR.get(clave, clave)
    return clave if clave in COLORES else None


def controlar(accion: str, luz: str | None = None, *, nivel: int | None = None, color: str | None = None,
              temperatura: int | None = None, archivo: Path | None = None) -> str:
    """Ejecuta la acción en los focos elegidos y devuelve el texto para el usuario."""
    if accion not in ACCIONES:
        raise ValueError(f"Acción de luces desconocida: {accion}")
    if accion == "color":
        color = nombre_color(color)
        if color is None:
            raise ValueError("No conozco ese color. Puedo: " + ", ".join(COLORES) + ".")
    if accion == "brightness" and not nivel:
        accion = "off"
    focos = cargar(archivo)
    elegidos = elegir(luz, focos)
    for foco in elegidos:
        _con_reintento(foco, lambda d: _aplicar(d, accion, nivel, color, temperatura), focos=focos, archivo=archivo)
    return _texto(accion, elegidos, nivel=nivel, color=color, temperatura=temperatura)


def _cuales(focos: list[Foco]) -> str:
    if len(focos) == 1:
        return f"la luz «{focos[0].nombre}»"
    return "las luces " + ", ".join(f"«{f.nombre}»" for f in focos)


def _texto(accion: str, focos: list[Foco], *, nivel, color, temperatura) -> str:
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
        return f"Puse {cuales} en {color}."
    tono = {0: "cálido", 100: "frío"}.get(50 if temperatura is None else temperatura, "neutro")
    return f"Puse {cuales} en blanco {tono}."


def describir_estado(luz: str | None = None, *, archivo: Path | None = None) -> str:
    focos = cargar(archivo)
    elegidos = elegir(luz or ("todas" if len(focos) > 1 else None), focos)
    partes = []
    for foco in elegidos:
        try:
            datos = estado(foco, focos=focos, archivo=archivo)
        except RuntimeError as error:
            partes.append(str(error))
            continue
        if not datos["encendida"]:
            partes.append(f"«{foco.nombre}» está apagada.")
        elif datos["modo"] == "color":
            partes.append(f"«{foco.nombre}» está prendida en color, al {datos['brillo']} %.")
        else:
            partes.append(f"«{foco.nombre}» está prendida en blanco, al {datos['brillo']} %.")
    return " ".join(partes)


def comprobar(argumentos: dict, *, archivo: Path | None = None) -> tuple[bool, str]:
    """Relee los focos tras ``lights_control`` y dice si quedaron como se pidió (para el verificador)."""
    accion = argumentos.get("action")
    if accion in ("toggle", "brighter", "dimmer"):
        return True, "No hay un estado fijo que comprobar."
    focos = cargar(archivo)
    for foco in elegir(argumentos.get("light"), focos):
        datos = estado(foco, focos=focos, archivo=archivo)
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
        if accion == "brightness" and abs(datos["brillo"] - int(argumentos["level"])) > 3:
            return False, f"«{foco.nombre}» quedó al {datos['brillo']} %."
    return True, "Los focos quedaron como se pidió."


# --- Órdenes directas ----------------------------------------------------------------------------------

_LUZ = r"(?:tod[ao]s )?(?:la |las |el |los )?(?:luz|luces|foco|focos|lampara|lamparas)"
_LUGAR = r"(?: (?:del?|de la|de los|de las|en el|en la) (?P<lugar>[a-z0-9 ]+?))?"
_COLOR = r"(?P<color>" + "|".join(sorted(set(COLORES) | set(_FORMAS_COLOR), key=len, reverse=True)) + r")"
_TONO = r"(?P<tono>calida|calido|neutra|neutro|natural|fria|frio)"
_FIN = r"(?: por favor)?"
_ORDENES = (
    ("on", re.compile(r"(?:prende|prendeme|enciende|encende|encendeme|activa|activame)\w* " + _LUZ + _LUGAR + _FIN)),
    ("off", re.compile(r"(?:apaga|apagame|desactiva|desactivame)\w* " + _LUZ + _LUGAR + _FIN)),
    ("brightness", re.compile(r"(?:pone|pon|poneme|deja|dejame|baja|sube|ajusta)\w* " + _LUZ + _LUGAR
                              + r" (?:al|a|en) (?P<nivel>\d{1,3})(?: ?%| por ?ciento)?" + _FIN)),
    ("dimmer", re.compile(r"(?:baja|bajale)\w* (?:el brillo (?:de |a )?)?" + _LUZ + _LUGAR + _FIN)),
    ("brighter", re.compile(r"(?:sube|subile|subi)\w* (?:el brillo (?:de |a )?)?" + _LUZ + _LUGAR + _FIN)),
    ("color", re.compile(r"(?:(?:pone|pon|poneme|cambia|deja)\w* )?" + _LUZ + _LUGAR
                         + r" (?:en |de |a |al )?(?:color )?" + _COLOR + _FIN)),
    ("white", re.compile(r"(?:(?:pone|pon|poneme|cambia|deja)\w* )?" + _LUZ + _LUGAR
                         + r" (?:en |a |al )?(?:blanc[oa] |color )?" + _TONO + _FIN)),
    ("white", re.compile(r"(?:(?:pone|pon|poneme|cambia|deja)\w* )?" + _LUZ + _LUGAR
                         + r" (?:en |a |al )?(?:color )?(?P<blanco>blanc[oa])" + _FIN)),
)
_ESTADO = re.compile(r"(?:(?:esta|estan) (?:prendid|encendid|apagad)\w*|(?:como|que) (?:esta|estan)) "
                     + _LUZ + _LUGAR)


def detectar(texto: str, *, archivo: Path | None = None) -> tuple[str, dict] | None:
    """«Prendé la luz», «apagá todas las luces», «poné la luz del cuarto al 30 %», «luz azul», «luz cálida»,
    «¿está prendida la luz?». Solo si hay focos y el lugar es uno de ellos (o no se dice ninguno)."""
    consulta = _normalizar(texto)
    consulta = re.sub(r"^(?:jarvis )?(?:por favor )?", "", consulta)
    if "nocturna" in consulta or not re.search(r"\b(?:luz|luces|foco|focos|lampara|lamparas)\b", consulta):
        return None
    focos = cargar(archivo)
    if not focos:
        return None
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
        argumentos["action"] = accion
        grupos = coincidencia.groupdict()
        if accion == "brightness":
            argumentos["level"] = max(0, min(100, int(grupos["nivel"])))
        elif accion == "color":
            argumentos["color"] = nombre_color(grupos["color"])
        elif accion == "white" and grupos.get("tono"):
            argumentos["temperature"] = TEMPERATURAS[grupos["tono"]]
        return "lights_control", argumentos
    return None


def _lugar(coincidencia: re.Match, consulta: str, focos: list[Foco]) -> dict | None:
    lugar = (coincidencia.groupdict().get("lugar") or "").strip()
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
