"""Enchufes inteligentes Tuya (AURA → Enchufes, 2026-12-16): prender, apagar, apagar en N minutos y el consumo.

Sin Tkinter. Igual que los focos (``jarvis_focos``), Jarvis le habla a cada enchufe **dentro de la red de casa**
con ``tinytuya`` (``OutletDevice``, sin la nube). Los tomacorrientes TBCin con medidor son Tuya (categoría «cz»)
y usan los DP estándar: 1 encendido, 9 temporizador (segundos hasta cambiar), 18 corriente (mA), 19 potencia
(W × 10) y 20 tensión (V × 10). Si la nube de Tuya trae el mapa de DP del enchufe (``mapping``), se usan los de
ese mapa con su escala.

Cada enchufe está en ``enchufes.json``, junto a Jarvis y fuera de git porque tiene las claves locales:
``{"enchufes": [{"nombre", "lugar", "id", "ip", "clave", "version", "dps", "escalas"}]}``. Se suman solos con
«Buscar aparatos nuevos» (``jarvis_focos_nube.buscar_nuevos``), igual que los focos.

**Cuidado** (plan de AURA): apagar un enchufe corta la corriente de lo que tenga conectado; no se usan con la PC
ni con el router.

Las órdenes directas («prendé el enchufe», «apagá el ventilador», «apagá el enchufe en 30 minutos», «¿cuánto
consume el enchufe?») solo se reconocen si hay enchufes y lo nombrado es un enchufe («enchufe», «tomacorriente»)
o el nombre o lugar de uno de ellos: así «apagá la tele» o «apagá la PC» siguen yendo a donde iban.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import jarvis_core
import jarvis_lecturas
from jarvis_focos import _normalizar, anotar_callado, callado
from jarvis_tuya_avisos import AVISOS, al_dia

ACCIONES = ("on", "off", "toggle", "timer")
ESPERA_SEGUNDOS = 4
ESPERA_REINTENTO_S = 0.8
MAX_MINUTOS = 24 * 60
CATEGORIAS_ENCHUFE = frozenset({"cz", "pc"})  # tomacorriente y zapatilla

# Código del DP (como lo nombra Tuya) → número de DP y escala por defecto (valor real = crudo / 10**escala).
DPS_ESTANDAR = {"switch_1": 1, "countdown_1": 9, "cur_current": 18, "cur_power": 19, "cur_voltage": 20,
                "relay_status": 38}  # 38: cómo queda al volver la luz («off», «on» o «memory»)
AL_VOLVER_LA_LUZ = ("on", "off", "memory")
ESCALAS_ESTANDAR = {"cur_current": 0, "cur_power": 1, "cur_voltage": 1}
_SINONIMOS_CODIGO = {"switch": "switch_1", "countdown": "countdown_1"}

_PALABRAS_ENCHUFE = {"enchufe", "enchufes", "tomacorriente", "tomacorrientes", "toma", "tomas", "zapatilla"}
_TODOS = {"todos", "todas", "todos los enchufes", "los enchufes", "todos los tomacorrientes"}


class EnchufesNoConfigurados(RuntimeError):
    pass


class EnchufeNoEncontrado(ValueError):
    pass


@dataclass
class Enchufe:
    nombre: str
    id: str
    ip: str
    clave: str
    version: float = 3.5
    lugar: str = ""
    dps: dict[str, int] = field(default_factory=lambda: dict(DPS_ESTANDAR))
    escalas: dict[str, int] = field(default_factory=lambda: dict(ESCALAS_ESTANDAR))
    # Solo para medir (2026-12-22, el de la tele): Jarvis nunca lo apaga, ni por voz, ni con «todos», ni en una
    # rutina; cortarle la corriente a la tele la deja sin poder prenderse por la red.
    solo_medir: bool = False
    aparato: str = ""  # «tele»: su consumo reemplaza la estimación de la tele en AURA → Energía

    def dp(self, codigo: str) -> str:
        return str(self.dps.get(codigo) or DPS_ESTANDAR[codigo])

    def escala(self, codigo: str) -> int:
        return int(self.escalas.get(codigo, ESCALAS_ESTANDAR.get(codigo, 0)))


_lock = threading.Lock()
_guardar_una_ip = threading.Lock()
_candados: dict[str, threading.Lock] = {}


def candado(enchufe_id: str) -> threading.Lock:
    """Uno por enchufe: acepta una conexión a la vez."""
    with _lock:
        return _candados.setdefault(enchufe_id, threading.Lock())


def ruta() -> Path:
    return Path(jarvis_core.APP_DIR) / "enchufes.json"


# --- Archivo -------------------------------------------------------------------------------------------

def cargar(archivo: Path | None = None) -> list[Enchufe]:
    archivo = archivo or ruta()
    try:
        datos = json.loads(archivo.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        logging.warning("No se pudo leer %s.", archivo.name, exc_info=True)
        return []
    enchufes = []
    for item in datos.get("enchufes", []) if isinstance(datos, dict) else []:
        try:
            dps = {str(k): int(v) for k, v in (item.get("dps") or {}).items()} or dict(DPS_ESTANDAR)
            escalas = {str(k): int(v) for k, v in (item.get("escalas") or {}).items()} or dict(ESCALAS_ESTANDAR)
            enchufes.append(Enchufe(str(item["nombre"]), str(item["id"]), str(item.get("ip") or ""),
                                    str(item["clave"]), float(item.get("version") or 3.5),
                                    str(item.get("lugar") or ""), dps, escalas, bool(item.get("solo_medir")),
                                    str(item.get("aparato") or "")))
        except (KeyError, TypeError, ValueError, AttributeError):
            logging.warning("Un enchufe de %s está incompleto: se ignora.", archivo.name)
    return enchufes


def guardar(enchufes: list[Enchufe], archivo: Path | None = None) -> None:
    archivo = archivo or ruta()
    datos = {"enchufes": [{"nombre": e.nombre, "lugar": e.lugar, "id": e.id, "ip": e.ip, "clave": e.clave,
                           "version": e.version, "dps": e.dps, "escalas": e.escalas, "solo_medir": e.solo_medir,
                           "aparato": e.aparato} for e in enchufes]}
    with _lock:
        temporal = archivo.with_suffix(".tmp")
        temporal.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
        temporal.replace(archivo)


def mapa_de_dps(mapping: dict | None) -> tuple[dict[str, int], dict[str, int]]:
    """Del ``mapping`` de la nube de Tuya ({"1": {"code": "switch_1", "values": {"scale": 0}}}) saca los DP que
    usa Jarvis y sus escalas; lo que falte queda con los estándar."""
    dps, escalas = dict(DPS_ESTANDAR), dict(ESCALAS_ESTANDAR)
    for numero, datos in (mapping or {}).items():
        if not isinstance(datos, dict):
            continue
        codigo = _SINONIMOS_CODIGO.get(str(datos.get("code")), str(datos.get("code")))
        if codigo not in DPS_ESTANDAR:
            continue
        try:
            dps[codigo] = int(numero)
        except (TypeError, ValueError):
            continue
        valores = datos.get("values")
        if isinstance(valores, str):
            try:
                valores = json.loads(valores)
            except ValueError:
                valores = {}
        if isinstance(valores, dict) and codigo in ESCALAS_ESTANDAR and "scale" in valores:
            try:
                escalas[codigo] = int(valores["scale"])
            except (TypeError, ValueError):
                pass
    return dps, escalas


def combinar(encontrados: list[dict], archivo: Path | None = None) -> tuple[list[Enchufe], list[Enchufe]]:
    """Suma a ``enchufes.json`` los enchufes de una lista de Tuya (``id``, ``key``, ``name``, ``category``,
    ``ip``, ``version``, ``mapping``). Devuelve (nuevos, actualizados): a los conocidos solo se les renueva la
    clave, la IP, la versión y el mapa de DP; el nombre y el lugar que puso el usuario quedan."""
    enchufes = cargar(archivo)
    por_id = {e.id: e for e in enchufes}
    nuevos, actualizados = [], []
    for item in encontrados:
        if not item.get("key") or not item.get("id") or item.get("category") not in CATEGORIAS_ENCHUFE:
            continue
        previo = por_id.get(item["id"])
        version = float(item.get("version") or (previo.version if previo else 3.5))
        ip = str(item.get("ip") or (previo.ip if previo else ""))
        if item.get("mapping"):
            dps, escalas = mapa_de_dps(item["mapping"])
        else:
            dps, escalas = (previo.dps, previo.escalas) if previo else (dict(DPS_ESTANDAR), dict(ESCALAS_ESTANDAR))
        if previo is None:
            enchufe = Enchufe(str(item.get("name") or item["id"]).strip(), item["id"], ip, item["key"], version,
                              "", dps, escalas)
            enchufes.append(enchufe)
            nuevos.append(enchufe)
        elif (previo.clave, previo.ip, previo.version, previo.dps, previo.escalas) != (item["key"], ip, version, dps,
                                                                                       escalas):
            previo.clave, previo.ip, previo.version, previo.dps, previo.escalas = item["key"], ip, version, dps, escalas
            actualizados.append(previo)
    if nuevos or actualizados:
        guardar(enchufes, archivo)
    return nuevos, actualizados


def editar(enchufe_id: str, *, nombre: str | None = None, lugar: str | None = None, solo_medir: bool | None = None,
           aparato: str | None = None, archivo: Path | None = None) -> Enchufe:
    enchufes = cargar(archivo)
    for enchufe in enchufes:
        if enchufe.id == enchufe_id:
            if nombre is not None:
                if not nombre.strip():
                    raise ValueError("El enchufe necesita un nombre.")
                enchufe.nombre = nombre.strip()[:40]
            if lugar is not None:
                enchufe.lugar = lugar.strip()[:40]
            if solo_medir is not None:
                enchufe.solo_medir = bool(solo_medir)
            if aparato is not None:
                if aparato not in ("", "tele"):
                    raise ValueError("Ese aparato no se puede medir con un enchufe.")
                enchufe.aparato = aparato
                if aparato:  # el enchufe de la tele siempre es solo para medir
                    enchufe.solo_medir = True
            guardar(enchufes, archivo)
            return enchufe
    raise EnchufeNoEncontrado("Ese enchufe ya no está en Jarvis.")


def quitar(enchufe_id: str, archivo: Path | None = None) -> None:
    enchufes = cargar(archivo)
    restantes = [e for e in enchufes if e.id != enchufe_id]
    if len(restantes) == len(enchufes):
        raise EnchufeNoEncontrado("Ese enchufe ya no está en Jarvis.")
    guardar(restantes, archivo)


# --- Elegir enchufes por nombre ------------------------------------------------------------------------

def _palabras(texto: str) -> set[str]:
    return set(_normalizar(texto).split()) - {"el", "la", "los", "las", "de", "del"} - _PALABRAS_ENCHUFE


def elegir(nombre: str | None, enchufes: list[Enchufe]) -> list[Enchufe]:
    """«ventilador» → los enchufes cuyo nombre o lugar lo dice; «todos» → todos; sin nombre → el único."""
    if not enchufes:
        raise EnchufesNoConfigurados("No hay enchufes configurados en Jarvis todavía.")
    consulta = _normalizar(nombre or "")
    if not consulta or consulta in _TODOS or consulta in _PALABRAS_ENCHUFE:
        if consulta in _TODOS or len(enchufes) == 1:
            return list(enchufes)
        raise EnchufeNoEncontrado("¿Qué enchufe? Tengo: " + ", ".join(e.nombre for e in enchufes) + ".")
    exacto = [e for e in enchufes if e.id == nombre]
    if exacto:
        return exacto
    buscadas = _palabras(consulta)
    elegidos = [e for e in enchufes if buscadas and buscadas <= (_palabras(e.nombre) | _palabras(e.lugar))]
    if not elegidos:
        elegidos = [e for e in enchufes if buscadas and buscadas & (_palabras(e.nombre) | _palabras(e.lugar))]
    if not elegidos:
        raise EnchufeNoEncontrado(f"No tengo ningún enchufe «{nombre}». Tengo: "
                                  + ", ".join(e.nombre for e in enchufes) + ".")
    return elegidos


# --- Hablar con el enchufe -----------------------------------------------------------------------------

def _dispositivo(enchufe: Enchufe):
    import tinytuya

    dispositivo = tinytuya.OutletDevice(dev_id=enchufe.id, address=enchufe.ip, local_key=enchufe.clave,
                                        version=enchufe.version)
    dispositivo.set_socketTimeout(ESPERA_SEGUNDOS)
    dispositivo.set_socketRetryLimit(1)
    return dispositivo


def _error(respuesta) -> str | None:
    if isinstance(respuesta, dict) and "Error" in respuesta:
        return str(respuesta.get("Error"))
    return None


def _buscar_ip(enchufe: Enchufe) -> str | None:
    """Busca el enchufe en la red de casa probándole su clave a cada equipo con el puerto de Tuya."""
    import jarvis_focos

    avisada = AVISOS.ip_de(enchufe.id)
    if avisada:
        return avisada

    def probar(ip: str) -> bool:
        respuesta = _dispositivo(Enchufe(enchufe.nombre, enchufe.id, ip, enchufe.clave, enchufe.version)).status()
        return _error(respuesta) is None and isinstance(respuesta, dict) and "dps" in respuesta

    conocidas = {e.ip for e in cargar() if e.ip and e.id != enchufe.id} | {f.ip for f in jarvis_focos.cargar() if f.ip}
    return jarvis_focos.buscar_en_la_red(probar, conocidas=conocidas, nombre=f"el enchufe «{enchufe.nombre}»")


def anotar_ip(enchufe_id: str, ip: str, archivo: Path | None = None) -> str | None:
    """Guarda la IP nueva de un enchufe. Devuelve su nombre, o None si no es de Jarvis o ya estaba en esa."""
    with _guardar_una_ip:
        todos = cargar(archivo)
        enchufe = next((e for e in todos if e.id == enchufe_id and e.ip != ip), None)
        if enchufe is None:
            return None
        enchufe.ip = ip
        guardar(todos, archivo)
        return enchufe.nombre


def _guardar_ip(enchufe: Enchufe, ip: str, enchufes: list[Enchufe] | None, archivo: Path | None) -> None:
    logging.info("El enchufe «%s» está en otra IP: la guardo.", enchufe.nombre)
    for otro in (enchufe, *(enchufes or ())):
        if otro.id == enchufe.id:
            otro.ip = ip
    with _guardar_una_ip:  # se leen varios a la vez: cada uno cambia solo la suya
        todos = cargar(archivo)
        for otro in todos:
            if otro.id == enchufe.id:
                otro.ip = ip
        guardar(todos, archivo)


def _intentar(enchufe: Enchufe, operacion):
    try:
        respuesta = operacion(_dispositivo(enchufe))
        return respuesta, _error(respuesta)
    except (OSError, RuntimeError) as error:
        return None, str(error)


def _con_reintento(enchufe: Enchufe, operacion, *, enchufes: list[Enchufe] | None = None,
                   archivo: Path | None = None):
    """Hace ``operacion(dispositivo)``. Si el enchufe no contesta, otra vez y después lo busca en la red."""
    with candado(enchufe.id):
        al_dia(enchufe)
        if not enchufe.ip:  # sin IP (no se lo vio al sumarlo): buscarlo antes, sin el modo automático de tinytuya
            ip = None if callado(enchufe.id) else _buscar_ip(enchufe)
            if not ip:
                if not callado(enchufe.id):
                    anotar_callado(enchufe.id, True)
                raise RuntimeError(f"No encuentro el enchufe «{enchufe.nombre}» en la red. ¿Está enchufado?")
            _guardar_ip(enchufe, ip, enchufes, archivo)
        respuesta, problema = _intentar(enchufe, operacion)
        if problema is None:
            anotar_callado(enchufe.id, False)
            return respuesta
        if callado(enchufe.id):  # ya se lo buscó hace poco (``jarvis_focos.ESPERA_OTRA_BUSQUEDA_S``)
            raise RuntimeError(_no_responde(enchufe))
        time.sleep(ESPERA_REINTENTO_S)
        respuesta, problema = _intentar(enchufe, operacion)
        if problema is None:
            return respuesta
        logging.info("El enchufe «%s» no respondió (%s): lo busco en la red.", enchufe.nombre, problema)
        ip = _buscar_ip(enchufe)
        if ip:
            if ip != enchufe.ip:
                _guardar_ip(enchufe, ip, enchufes, archivo)
            respuesta, problema = _intentar(enchufe, operacion)
            if problema is None:
                return respuesta
        anotar_callado(enchufe.id, True)
    raise RuntimeError(_no_responde(enchufe))


def _no_responde(enchufe: Enchufe) -> str:
    return f"El enchufe «{enchufe.nombre}» no responde. ¿Está enchufado a la pared?"


def _medida(dps: dict, enchufe: Enchufe, codigo: str) -> float | None:
    valor = dps.get(enchufe.dp(codigo))
    if not isinstance(valor, (int, float)) or isinstance(valor, bool):
        return None
    return round(valor / 10 ** enchufe.escala(codigo), 3)


def _estado_crudo(enchufe: Enchufe):
    def leer(dispositivo) -> dict:
        respuesta = dispositivo.status()
        # El medidor refresca potencia, tensión y corriente cuando se le pide; se pide sin esperar respuesta
        # (2026-12-16: esperarla tardaba los 4 s del tiempo máximo en cada lectura, porque el enchufe no
        # contesta ese pedido) y los valores nuevos llegan en la lectura siguiente.
        try:
            dispositivo.set_sendWait(0)
            dispositivo.updatedps([int(enchufe.dp(c)) for c in ("cur_current", "cur_power", "cur_voltage")],
                                  nowait=True)
        except Exception:
            logging.debug("El enchufe no aceptó el pedido de refrescar el consumo.", exc_info=True)
        if _error(respuesta):
            return respuesta
        if not isinstance(respuesta, dict) or "dps" not in respuesta:
            return {"Error": "el enchufe no devolvió su estado"}
        dps = respuesta["dps"]
        temporizador = dps.get(enchufe.dp("countdown_1"))
        corriente = _medida(dps, enchufe, "cur_current")
        return {
            "encendido": bool(dps.get(enchufe.dp("switch_1"))),
            "potencia": _medida(dps, enchufe, "cur_power"),  # W
            "tension": _medida(dps, enchufe, "cur_voltage"),  # V
            "corriente": None if corriente is None else round(corriente / 1000, 3),  # mA → A
            "minutos_restantes": (int(temporizador) + 59) // 60
            if isinstance(temporizador, int) and not isinstance(temporizador, bool) and temporizador > 0 else 0,
            "al_volver_la_luz": dps.get(enchufe.dp("relay_status")) if dps.get(enchufe.dp("relay_status")) in AL_VOLVER_LA_LUZ else None,
        }

    return leer


def estado(enchufe: Enchufe, **contexto) -> dict:
    """{"encendido", "potencia" (W), "tension" (V), "corriente" (A), "minutos_restantes"}; las medidas son
    None si el enchufe no tiene medidor."""
    return _con_reintento(enchufe, _estado_crudo(enchufe), **contexto)


def estado_rapido(enchufe: Enchufe) -> dict | None:
    """El estado con un solo intento y sin buscarlo en la red; None si no contesta. Para la lectura de cada minuto
    (``jarvis_consumo``): con un enchufe desenchufado, ``estado`` recorrería la red entera todos los minutos."""
    if not enchufe.ip:
        return None
    with candado(enchufe.id):
        respuesta, problema = _intentar(enchufe, _estado_crudo(enchufe))
    return None if problema or not respuesta else respuesta


def _aplicar(enchufe: Enchufe, accion: str, minutos: int | None):
    def aplicar(dispositivo):
        switch = int(enchufe.dp("switch_1"))
        if accion == "on":
            return dispositivo.set_value(switch, True)
        if accion == "off":
            respuesta = dispositivo.set_value(switch, False)
            if _error(respuesta) is None:  # el temporizador invierte el estado: uno pendiente lo volvía a prender
                datos = dispositivo.status()
                pendiente = ((datos or {}).get("dps") or {}).get(enchufe.dp("countdown_1"))
                if isinstance(pendiente, int) and not isinstance(pendiente, bool) and pendiente > 0:
                    dispositivo.set_value(int(enchufe.dp("countdown_1")), 0)
            return respuesta
        if accion == "toggle":
            respuesta = dispositivo.status()
            if _error(respuesta):
                return respuesta
            actual = bool((respuesta or {}).get("dps", {}).get(str(switch)))
            return dispositivo.set_value(switch, not actual)
        segundos = max(0, min(MAX_MINUTOS, int(minutos or 0))) * 60
        return dispositivo.set_value(int(enchufe.dp("countdown_1")), segundos)

    return aplicar


def controlar(accion: str, enchufe: str | None = None, *, minutos: int | None = None,
              archivo: Path | None = None) -> str:
    """Ejecuta la acción en los enchufes elegidos y devuelve el texto para el usuario. ``timer``: en
    ``minutos`` el enchufe se apaga; 0 cancela. El aparato en realidad **cambia** de estado: a uno que ya está apagado
    no se le programa nada, porque lo prendería [2026-12-21]."""
    if accion not in ACCIONES:
        raise ValueError(f"Acción de enchufes desconocida: {accion}")
    enchufes = cargar(archivo)
    elegidos = elegir(enchufe, enchufes)
    protegidos = [item for item in elegidos if item.solo_medir] if corta(accion, minutos) else []
    if protegidos and len(protegidos) == len(elegidos):
        raise RuntimeError(f"{_cuales(protegidos)[0].upper()}{_cuales(protegidos)[1:]} "
                           + ("es solo para medir" if len(protegidos) == 1 else "son solo para medir")
                           + ": Jarvis no lo apaga, porque le cortaría la corriente a lo que tiene conectado. "
                           "Si de verdad hace falta, sacale «Solo para medir» en ⚙ de AURA → Enchufes.")
    elegidos = [item for item in elegidos if item not in protegidos]
    if accion == "timer" and minutos:
        leidos, fallas = jarvis_lecturas.en_paralelo(elegidos, lambda e: estado(e, enchufes=enchufes, archivo=archivo))
        if not leidos:
            raise next(iter(fallas.values()))
        prendidos = [item for item in elegidos if item.id in fallas or leidos[item.id]["encendido"]]
        if not any(item.id in leidos for item in prendidos):
            cuales = _cuales(elegidos)
            return (f"{cuales[0].upper()}{cuales[1:]} ya " + ("está apagado." if len(elegidos) == 1 else "están apagados."))
        elegidos = prendidos
    # Todos a la vez: uno que no contesta no deja a los demás sin la orden (como las luces, 2026-12-30).
    _hechos, fallas = jarvis_lecturas.en_paralelo(
        elegidos, lambda e: _con_reintento(e, _aplicar(e, accion, minutos), enchufes=enchufes, archivo=archivo))
    no_responden = " ".join(str(fallas[e.id]) for e in elegidos if e.id in fallas)
    if len(fallas) == len(elegidos):
        raise RuntimeError(no_responden)
    texto = _texto(accion, [e for e in elegidos if e.id not in fallas], protegidos, minutos)
    return f"{texto} {no_responden}" if no_responden else texto


def _texto(accion: str, elegidos: list[Enchufe], protegidos: list[Enchufe], minutos: int | None) -> str:
    cuales = _cuales(elegidos)
    salvo = (" (" + ", ".join(f"«{e.nombre}»" for e in protegidos) + " no: es solo para medir)") if protegidos else ""
    if accion == "on":
        return f"Prendí {cuales}."
    if accion == "off":
        return f"Apagué {cuales}{salvo}."
    if accion == "toggle":
        return f"Cambié {cuales}{salvo}."
    if not minutos:
        return "Cancelé el apagado programado " + ("del" + cuales[2:] if cuales.startswith("el ") else "de " + cuales) + "."
    return f"{cuales[0].upper()}{cuales[1:]} se va a apagar en {minutos} minutos{salvo}."


def corta(accion: str, minutos: int | None = None) -> bool:
    """¿Esta orden puede dejarlo apagado? (Prender o cancelar el apagado, no.)"""
    return accion in ("off", "toggle") or (accion == "timer" and bool(minutos))


def al_volver_la_luz(enchufe_id: str, modo: str = "on", *, archivo: Path | None = None) -> str:
    """Cómo queda el enchufe cuando vuelve la luz después de un corte («on»: prendido)."""
    if modo not in AL_VOLVER_LA_LUZ:
        raise ValueError("Modo no válido.")
    enchufes = cargar(archivo)
    enchufe = next((e for e in enchufes if e.id == enchufe_id), None)
    if enchufe is None:
        raise EnchufeNoEncontrado("Ese enchufe ya no está en Jarvis.")
    _con_reintento(enchufe, lambda d: d.set_value(int(enchufe.dp("relay_status")), modo), enchufes=enchufes, archivo=archivo)
    return f"«{enchufe.nombre}» va a quedar {'prendido' if modo == 'on' else 'apagado' if modo == 'off' else 'como estaba'} al volver la luz."


def _cuales(enchufes: list[Enchufe]) -> str:
    if len(enchufes) == 1:
        return f"el enchufe «{enchufes[0].nombre}»"
    return "los enchufes " + ", ".join(f"«{e.nombre}»" for e in enchufes)


def texto_consumo(datos: dict) -> str:
    """«45 W · 221 V · 0,21 A» (lo que haya)."""
    partes = []
    if datos.get("potencia") is not None:
        partes.append(f"{datos['potencia']:.1f} W".replace(".0 W", " W").replace(".", ","))
    if datos.get("tension") is not None:
        partes.append(f"{datos['tension']:.0f} V")
    if datos.get("corriente") is not None:
        partes.append(f"{datos['corriente']:.2f} A".replace(".", ","))
    return " · ".join(partes)


def anticipar(estado: dict, argumentos: dict, *, solo_medir: bool = False) -> dict:
    """Cómo queda un enchufe con esa orden, sin esperar a que conteste (la vista lo pinta en el momento del clic)."""
    accion = argumentos.get("action")
    if solo_medir and corta(accion, argumentos.get("minutes")):
        return estado  # no se lo apaga
    if accion == "timer":
        return {**estado, "minutos_restantes": int(argumentos.get("minutes") or 0) if estado.get("encendido") else 0}
    if accion == "on" or (accion == "toggle" and not estado.get("encendido")):
        return {**estado, "encendido": True}
    if accion in ("off", "toggle"):
        return {**estado, "encendido": False, "potencia": 0, "corriente": 0, "minutos_restantes": 0}
    return estado


def describir_estado(enchufe: str | None = None, *, archivo: Path | None = None) -> str:
    enchufes = cargar(archivo)
    elegidos = elegir(enchufe or ("todos" if len(enchufes) > 1 else None), enchufes)
    partes = []
    leidos, fallas = jarvis_lecturas.en_paralelo(elegidos, lambda e: estado(e, enchufes=enchufes, archivo=archivo))
    for item in elegidos:
        if item.id in fallas:
            partes.append(str(fallas[item.id]))
            continue
        datos = leidos[item.id]
        if not datos["encendido"]:
            texto = f"«{item.nombre}» está apagado."
        else:
            consumo = texto_consumo(datos)
            texto = f"«{item.nombre}» está prendido" + (f", consumiendo {consumo}." if consumo else ".")
        if datos["minutos_restantes"]:
            texto += f" Se apaga en {datos['minutos_restantes']} min."
        partes.append(texto)
    return " ".join(partes)


def comprobar(argumentos: dict, *, archivo: Path | None = None) -> tuple[bool, str]:
    """Relee los enchufes tras ``plugs_control`` y dice si quedaron como se pidió (para el verificador)."""
    accion = argumentos.get("action")
    if accion == "toggle":
        return True, "No hay un estado fijo que comprobar."
    enchufes = cargar(archivo)
    # Los «solo para medir» no se tocaron a propósito; de los que no contestan ya avisó ``controlar``.
    elegidos = [e for e in elegir(argumentos.get("plug"), enchufes)
                if not (e.solo_medir and corta(accion, argumentos.get("minutes")))]
    if len(elegidos) > 1:
        elegidos = [e for e in elegidos if not callado(e.id)]
    leidos, fallas = jarvis_lecturas.en_paralelo(elegidos, lambda e: estado(e, enchufes=enchufes, archivo=archivo))
    if fallas and not leidos:
        raise next(iter(fallas.values()))
    for item in elegidos:
        if item.id in fallas:
            continue
        datos = leidos[item.id]
        if accion == "timer":
            if argumentos.get("minutes", 0) > 1 and datos["encendido"] and not datos["minutos_restantes"]:
                return False, f"«{item.nombre}» no quedó con el apagado programado."
        elif accion == "on" and not datos["encendido"]:
            return False, f"«{item.nombre}» sigue apagado."
        elif accion == "off" and datos["encendido"]:
            return False, f"«{item.nombre}» sigue prendido."
    return True, "Los enchufes quedaron como se pidió."


# --- Órdenes directas ----------------------------------------------------------------------------------

_ART = r"(?:el |la |los |las )?"
_OBJETO = r"(?P<objeto>[a-z0-9 ]+?)"
_FIN = r"(?: por favor)?"
_ORDENES = (
    ("timer", re.compile(r"(?:apaga|apagame)\w* " + _ART + _OBJETO
                         + r" (?:en|dentro de) (?P<minutos>\d{1,4}) (?P<unidad>minutos?|min|horas?)" + _FIN)),
    ("on", re.compile(r"(?:prende|prendeme|enciende|encende|encendeme)\w* " + _ART + _OBJETO + _FIN)),
    ("off", re.compile(r"(?:apaga|apagame)\w* " + _ART + _OBJETO + _FIN)),
)
_ESTADO = re.compile(r"(?:cuanto (?:esta )?(?:consume|consumiendo|gasta|gastando)|que consumo tiene|"
                     r"(?:esta|estan) (?:prendid|encendid|apagad)\w*|como esta) " + _ART + _OBJETO + r"\??")


def _objeto(objeto: str, enchufes: list[Enchufe]) -> dict | None:
    """«enchufe del ventilador» / «ventilador» / «enchufes» → {"plug": …}; None si no es un enchufe."""
    objeto = objeto.strip()
    if objeto in _TODOS:
        return {"plug": "todos"}
    resto = re.sub(r"^(?:enchufes?|tomacorrientes?|tomas?|zapatilla)(?: (?:del?|de la|de los|de las))? ?", "", objeto)
    if resto != objeto and not resto:  # «el enchufe» (el único) / «los enchufes» (todos)
        return {"plug": "todos"} if objeto.split()[0].endswith("s") and objeto != "toma" else {}
    if resto in _TODOS:
        return {"plug": "todos"}
    buscadas = _palabras(resto)
    for enchufe in enchufes:  # el nombre o el lugar entero, para no robarle órdenes a la tele o a la PC
        if buscadas and (buscadas == _palabras(enchufe.nombre) or buscadas == _palabras(enchufe.lugar)):
            return {"plug": resto}
    return None


def detectar(texto: str, *, archivo: Path | None = None) -> tuple[str, dict] | None:
    """«Prendé el enchufe», «apagá el ventilador», «apagá el enchufe en 30 minutos», «¿cuánto consume el
    enchufe?». Solo si hay enchufes y lo nombrado es un enchufe (o el nombre o lugar entero de uno)."""
    consulta = _normalizar(texto)
    consulta = re.sub(r"^(?:jarvis )?(?:por favor )?", "", consulta)
    enchufes = cargar(archivo)
    if not enchufes:
        return None
    coincidencia = _ESTADO.fullmatch(consulta)
    if coincidencia:
        argumentos = _objeto(coincidencia["objeto"], enchufes)
        return None if argumentos is None else ("plugs_status", argumentos)
    for accion, patron in _ORDENES:
        coincidencia = patron.fullmatch(consulta)
        if not coincidencia:
            continue
        argumentos = _objeto(coincidencia["objeto"], enchufes)
        if argumentos is None:
            continue
        argumentos["action"] = accion
        if accion == "timer":
            minutos = int(coincidencia["minutos"]) * (60 if coincidencia["unidad"].startswith("hora") else 1)
            argumentos["minutes"] = max(1, min(MAX_MINUTOS, minutos))
        return "plugs_control", argumentos
    return None
