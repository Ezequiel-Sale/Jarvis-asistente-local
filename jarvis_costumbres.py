"""Rutinas sugeridas (2026-12-24, pedido del usuario): Jarvis se fija en lo que se repite y propone automatizarlo.

Anota (tabla ``costumbres``, solo en esta PC, 60 días) qué acción se hizo, cuándo y quién la pidió, y los eventos de la casa y
la PC (se prendió la tele, se conectaron los auriculares, se prendió la PC). Con eso busca dos clases de costumbre: «después de
X, casi siempre pedís Y» y «todos los días a tal hora pedís Y».

Reglas acordadas con el usuario: se propone lo que pasó en 5 días distintos o más y al menos 6 de cada 10 veces; **nada se crea
solo**; nunca se sugiere borrar, apagar la PC ni nada de riesgo alto; «Ahora no» vuelve al mes y «Nunca» no vuelve más. Además
la costumbre tiene que seguir vigente: el reajuste del escalado de la tele se repitió semanas y dejó de hacer falta el
2026-12-20, cuando pasó a arreglarse solo.

De las acciones que no se pueden sugerir se guarda solo el nombre, sin argumentos (podrían llevar búsquedas o mensajes).
"""

from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

import jarvis_core as core
import jarvis_routines as rutinas

DIAS_GUARDADOS = 60
DIAS_MINIMOS = 5
PROPORCION_MINIMA = 0.6
ULTIMAS, ULTIMAS_MINIMAS = 5, 3  # de las últimas 5 veces, al menos 3: si dejaste de hacerlo, ya no es costumbre
DIAS_VIGENTE = 10
VENTANA = timedelta(minutes=5)
VENTANA_INICIO = timedelta(minutes=10)  # al prender la PC, lo que se pide mientras termina de arrancar
FRANJA = 60  # minutos: a la misma hora, media hora antes o después
DIAS_AHORA_NO = 30

# Quién pidió la acción: con estos fue el usuario. Lo de rutinas, vigilantes, gestos y juegos sale solo.
ORIGENES_USUARIO = frozenset({"control", "directo", "agente", "celular", "comando"})
PREFERENCIA_AVISO = "sugerencias_ultimo_aviso"
PREFERENCIA_SEMBRADO = "costumbres_sembradas"
# Los eventos que no provoca una persona (o que se repiten solos) no son el comienzo de una costumbre.
EVENTOS = {
    rutinas.DISPARADOR_PC_PRENDIDA: "prendés la PC",
    rutinas.DISPARADOR_AURICULARES_CONECTADOS: "conectás los auriculares",
    rutinas.DISPARADOR_AURICULARES_DESCONECTADOS: "desconectás los auriculares",
    rutinas.DISPARADOR_JUEGO_ABIERTO: "abrís un juego",
    rutinas.DISPARADOR_JUEGO_CERRADO: "cerrás un juego",
    rutinas.DISPARADOR_USB_CONECTADO: "conectás un USB",
    rutinas.DISPARADOR_USB_DESCONECTADO: "desconectás un USB",
    rutinas.DISPARADOR_TELE_ENCENDIDA: "prendés la tele",
    rutinas.DISPARADOR_TELE_APAGADA: "apagás la tele",
    rutinas.DISPARADOR_TELE_APP_ABIERTA: "abrís {} en la tele",
    rutinas.DISPARADOR_TELE_APP_CERRADA: "salís de {} en la tele",
    rutinas.DISPARADOR_TELE_ENTRADA: "pasás la tele a {}",
}
# Lo que ya dice el evento, o lo deshace: «cuando prendés la tele, prendés la tele» no es una costumbre.
_REDUNDANTE = {
    rutinas.DISPARADOR_TELE_ENCENDIDA: ("tv_control:power_on", "tv_control:power_off"),
    rutinas.DISPARADOR_TELE_APAGADA: ("tv_control", "tv_open_app"),
    rutinas.DISPARADOR_TELE_APP_ABIERTA: ("tv_control", "tv_open_app"),
    rutinas.DISPARADOR_TELE_APP_CERRADA: ("tv_control", "tv_open_app"),
    rutinas.DISPARADOR_TELE_ENTRADA: ("tv_control:hdmi", "tv_control:power", "tv_open_app"),
}


@dataclass(frozen=True, slots=True)
class Fila:
    momento: datetime
    tipo: str  # «accion» o «evento»
    nombre: str
    argumentos: Mapping[str, object]
    manual: bool


@dataclass(frozen=True, slots=True)
class Sugerencia:
    """``trigger``, ``frases``, ``hora`` y ``dias``: como en la tabla ``rutinas``."""

    trigger: str
    frases: tuple[str, ...]
    herramienta: str
    argumentos: Mapping[str, object]
    accion: str  # «prender la tele»
    cuando: str  # «Cuando prendés la PC»
    veces: int
    de: int
    dias_vistos: int
    hora: str = ""
    dias: str = "1,2,3,4,5,6,7"
    automatica: bool = True

    @property
    def clave_accion(self) -> str:
        return _clave(self.herramienta, self.argumentos)

    @property
    def clave(self) -> str:
        # La hora no entra: si la costumbre se corre 5 minutos, un «Nunca» tiene que seguir valiendo.
        return "|".join((self.trigger, ",".join(self.frases).casefold(), self.clave_accion))

    @property
    def texto(self) -> str:
        pregunta = "¿Lo hago solo?" if self.automatica else "¿Te lo propongo cada vez?"
        return f"{self.cuando}, casi siempre me pedís {self.accion}. {pregunta}"

    @property
    def motivo(self) -> str:
        if self.hora:
            return f"Pasó {self.veces} de los últimos {self.de} días"
        return f"Pasó {self.veces} de las últimas {self.de} veces, en {self.dias_vistos} días distintos"

    @property
    def nombre(self) -> str:
        return f"{self.accion[:1].upper()}{self.accion[1:]}"[:70]


# --- Qué acciones se pueden sugerir ------------------------------------------------------------------------

def _corto(valor: object) -> str:
    return " ".join(str(valor or "").split())[:50]


def _texto_tele(a: Mapping[str, object]) -> str | None:
    accion = str(a.get("action"))
    if re.fullmatch(r"hdmi[1-4]", accion):
        return f"pasar la tele a HDMI {accion[-1]}"
    if accion == "set_volume" and a.get("level") is not None:
        return f"poner el volumen de la tele en {a['level']}"
    return {"power_on": "prender la tele", "power_off": "apagar la tele"}.get(accion)


def _texto_luces(a: Mapping[str, object]) -> str | None:
    accion, luz = str(a.get("action")), _corto(a.get("light"))
    cual = f"la luz «{luz}»" if luz else "las luces"
    if accion in ("on", "off"):
        return f"{'prender' if accion == 'on' else 'apagar'} {cual}"
    if accion == "scene" and a.get("scene"):
        return f"poner {cual} en modo «{_corto(a['scene'])}»"
    if accion == "brightness" and a.get("level") is not None:
        return f"poner {cual} al {a['level']} %"
    if accion == "color" and a.get("color"):
        return f"poner {cual} en color {_corto(a['color'])}"
    return None


def _texto_enchufe(a: Mapping[str, object]) -> str | None:
    accion, enchufe = str(a.get("action")), _corto(a.get("plug"))
    if accion not in ("on", "off") or not enchufe:
        return None
    return f"{'prender' if accion == 'on' else 'apagar'} «{enchufe}»"


def _texto_volumen(a: Mapping[str, object]) -> str | None:
    if a.get("percentage") is not None:
        return f"poner el volumen al {a['percentage']} %"
    if a.get("mute") is not None:
        return "silenciar la PC" if a["mute"] else "devolverle el sonido a la PC"
    return None  # «subilo un poco»: depende de cómo estaba


def _texto_volumen_app(a: Mapping[str, object]) -> str | None:
    app = _corto(a.get("app"))
    if not app or a.get("percentage") is None:
        return None
    return f"poner el volumen de {app} al {a['percentage']} %"


def _texto_salida(a: Mapping[str, object]) -> str | None:
    salida = _corto(a.get("device"))
    return {"headphones": "pasar el sonido a los auriculares", "speakers": "pasar el sonido a los parlantes",
            "": None}.get(salida, f"pasar el sonido a «{salida}»")


def _texto_windows(a: Mapping[str, object]) -> str | None:
    ajuste = {"night_light": "la luz nocturna", "dark_mode": "el modo oscuro",
              "bluetooth": "el Bluetooth"}.get(str(a.get("setting")))  # el Wi-Fi no: se quedaría sin internet
    estado = {"on": "activar", "off": "desactivar"}.get(str(a.get("state")))
    return f"{estado} {ajuste}" if ajuste and estado else None


# Las únicas que se sugieren. Afuera: todo lo de riesgo alto, lo que depende del momento (subir un poco, siguiente canción,
# flechas del control) y lo que lleva texto propio (búsquedas, mensajes, recordatorios).
_TEXTOS = {
    "tv_control": _texto_tele,
    "tv_open_app": lambda a: f"abrir {_corto(a['app'])} en la tele" if _corto(a.get("app")) else None,
    "lights_control": _texto_luces,
    "plugs_control": _texto_enchufe,
    "set_system_volume": _texto_volumen,
    "set_app_volume": _texto_volumen_app,
    "set_output_device": _texto_salida,
    "media_control": lambda a: {"play": "poner la música", "pause": "pausar la música"}.get(str(a.get("action"))),
    "set_compact_mode": lambda a: ("pasar a la ventana compacta" if a.get("enabled") else "salir de la ventana compacta"),
    "show_cameras": lambda a: f"mostrar la cámara «{_corto(a['camera'])}»" if a.get("camera") else "mostrar las cámaras",
    "morning_briefing": lambda a: "darte el resumen del día" if not a else None,
    "open_program": lambda a: f"abrir {_corto(a['target'])}" if _corto(a.get("target")) else None,
    "open_app": lambda a: f"abrir {_corto(a['name'])}" if _corto(a.get("name")) else None,
    "windows_setting": _texto_windows,
}


def texto_accion(herramienta: str, argumentos: Mapping[str, object]) -> str | None:
    """«prender la tele», o None si esa acción no se sugiere."""
    funcion = _TEXTOS.get(herramienta)
    return funcion(argumentos) if funcion is not None else None


def _limpios(argumentos: Mapping[str, object]) -> dict[str, object]:
    return {k: v for k, v in argumentos.items() if v is not None and v != ""}


def _clave(herramienta: str, argumentos: Mapping[str, object]) -> str:
    detalle = json.dumps(_limpios(argumentos), ensure_ascii=False, sort_keys=True, default=str).casefold()
    accion = str(argumentos.get("action") or "")
    return f"{herramienta}:{accion}:{detalle}"


# --- Anotar -----------------------------------------------------------------------------------------------

def _guardar(connection, momento: datetime, tipo: str, nombre: str, argumentos: Mapping[str, object], manual: bool) -> None:
    connection.execute(
        "INSERT INTO costumbres (momento, tipo, nombre, argumentos, manual) VALUES (?, ?, ?, ?, ?)",
        (momento.isoformat(sep=" ", timespec="seconds"), tipo, nombre,
         json.dumps(argumentos, ensure_ascii=False, sort_keys=True, default=str), int(manual)))


def _argumentos_a_guardar(herramienta: str, argumentos: Mapping[str, object]) -> dict[str, object]:
    limpios = _limpios(argumentos)
    if texto_accion(herramienta, limpios) is not None:
        return limpios
    # De las demás, solo lo que hace falta para reconocer «después de extender un monitor».
    return {"action": limpios["action"]} if rutinas.clave_accion_previa(herramienta, limpios) and "action" in limpios else {}


def anotar_accion(connection, herramienta: str, origen: str, argumentos: Mapping[str, object],
                  momento: datetime | None = None) -> None:
    """Una acción que salió bien (la llama ``jarvis_actions.guardar_accion`` con su conexión)."""
    momento = momento or datetime.now()
    _guardar(connection, momento, "accion", herramienta, _argumentos_a_guardar(herramienta, argumentos),
             origen in ORIGENES_USUARIO)
    connection.execute("DELETE FROM costumbres WHERE momento < ?",
                       ((momento - timedelta(days=DIAS_GUARDADOS)).isoformat(sep=" ", timespec="seconds"),))


def anotar_evento(trigger: str, detalle: str = "") -> None:
    if trigger not in EVENTOS:
        return
    # Las apps de la tele llegan como «Nombre|paquete». El juego no se guarda: la rutina vale para cualquiera.
    con_detalle = trigger in rutinas.DISPARADORES_CON_FILTRO
    argumentos = {"detalle": _corto(detalle.split("|")[0])} if con_detalle and detalle else {}
    with core.conexion_db() as connection:
        _guardar(connection, datetime.now(), "evento", trigger, argumentos, True)


def sembrar() -> int:
    """Una sola vez: empieza con las últimas acciones que ya había en el registro, para no arrancar de cero."""
    if core.obtener_preferencia(PREFERENCIA_SEMBRADO):
        return 0
    cuantas = 0
    with core.conexion_db() as connection:
        primera = connection.execute("SELECT MIN(momento) FROM costumbres WHERE tipo = 'accion'").fetchone()[0]
        for herramienta, origen, crudo, creado in connection.execute(
                "SELECT herramienta, origen, argumentos, datetime(creado, 'localtime') FROM acciones "
                "WHERE estado = 'exito' ORDER BY id").fetchall():
            if primera and creado >= primera:
                break  # desde acá ya se anotaron solas
            try:
                argumentos = json.loads(crudo or "{}")
            except json.JSONDecodeError:  # argumentos largos, guardados recortados
                argumentos = {}
            anotar_accion(connection, herramienta, origen, argumentos if isinstance(argumentos, dict) else {},
                          datetime.fromisoformat(creado))
            cuantas += 1
    core.guardar_preferencia(PREFERENCIA_SEMBRADO, "1")
    return cuantas


# --- Buscar costumbres (sin base ni interfaz) ----------------------------------------------------------------

def _antecedente(fila: Fila) -> tuple[str, tuple[str, ...]] | None:
    """(disparador, frases) de la rutina que empezaría con esto, o None si no puede empezar ninguna."""
    if fila.tipo == "evento":
        if fila.nombre not in EVENTOS:
            return None
        detalle = str(fila.argumentos.get("detalle") or "")
        if "{}" in EVENTOS[fila.nombre] and not detalle:
            return None
        return fila.nombre, (detalle,) if detalle else ()
    clave = rutinas.clave_accion_previa(fila.nombre, fila.argumentos)
    return (rutinas.DISPARADOR_TRAS_ACCION, (rutinas.ACCIONES_PREVIAS[clave],)) if clave else None


def _cuando(trigger: str, frases: tuple[str, ...]) -> str:
    if trigger == rutinas.DISPARADOR_TRAS_ACCION:
        return f"Después de {frases[0]}"
    return "Cuando " + EVENTOS[trigger].format(*frases)


def _sirve(trigger: str, frases: tuple[str, ...], fila: Fila) -> bool:
    if trigger == rutinas.DISPARADOR_TRAS_ACCION:
        previa = rutinas.buscar_accion_previa(frases[0]) or ""
        return previa.split(":")[0] != fila.nombre  # prender y después apagar la luz: uso normal
    return not _clave(fila.nombre, fila.argumentos).startswith(_REDUNDANTE.get(trigger, ("\0",)))


def _cumple(aciertos: list[bool], dias: set, ultimo: datetime, ahora: datetime) -> bool:
    return (len(dias) >= DIAS_MINIMOS and sum(aciertos) / len(aciertos) >= PROPORCION_MINIMA
            and sum(aciertos[-ULTIMAS:]) >= ULTIMAS_MINIMAS and ahora - ultimo <= timedelta(days=DIAS_VIGENTE))


def _tras_algo(filas: list[Fila], ahora: datetime) -> list[Sugerencia]:
    episodios: dict[tuple, list[int]] = defaultdict(list)
    ventanas: dict[tuple, timedelta] = {}
    for i, fila in enumerate(filas):
        clave = _antecedente(fila)
        if clave is None:
            continue
        ventana = ventanas.setdefault(
            clave, VENTANA_INICIO if clave[0] == rutinas.DISPARADOR_PC_PRENDIDA else VENTANA)
        previos = episodios[clave]
        if previos and fila.momento - filas[previos[-1]].momento <= ventana:
            continue  # la misma vez (extender dos monitores seguidos)
        if ahora - fila.momento > ventana:  # si recién pasó, todavía no se sabe
            previos.append(i)
    salida = []
    for clave, indices in episodios.items():
        if len(indices) < DIAS_MINIMOS:
            continue
        trigger, frases = clave
        vistos: list[dict[str, Fila]] = []
        for i in indices:
            despues: dict[str, Fila] = {}
            for fila in filas[i + 1:]:
                if fila.momento - filas[i].momento > ventanas[clave]:
                    break
                if fila.tipo == "accion" and fila.manual and texto_accion(fila.nombre, fila.argumentos) \
                        and _sirve(trigger, frases, fila):
                    despues[_clave(fila.nombre, fila.argumentos)] = fila
            vistos.append(despues)
        for consecuente in sorted({c for v in vistos for c in v}):
            # Se cuenta desde la primera vez: antes de tener esa luz o esa app no podía pasar.
            primera = next(n for n, v in enumerate(vistos) if consecuente in v)
            aciertos = [consecuente in v for v in vistos[primera:]]
            hechas = [v[consecuente] for v in vistos if consecuente in v]
            dias = {f.momento.date() for f in hechas}
            if _cumple(aciertos, dias, hechas[-1].momento, ahora):
                ejemplo = hechas[-1]
                salida.append(Sugerencia(
                    trigger, frases, ejemplo.nombre, dict(ejemplo.argumentos),
                    str(texto_accion(ejemplo.nombre, ejemplo.argumentos)), _cuando(trigger, frases),
                    sum(aciertos), len(aciertos), len(dias)))
    return salida


def _a_una_hora(filas: list[Fila], ahora: datetime) -> list[Sugerencia]:
    por_accion: dict[str, list[Fila]] = defaultdict(list)
    for fila in filas:
        if fila.tipo == "accion" and fila.manual and texto_accion(fila.nombre, fila.argumentos):
            por_accion[_clave(fila.nombre, fila.argumentos)].append(fila)
    con_uso = {f.momento.date() for f in filas if f.momento.date() < ahora.date()}  # hoy no terminó
    salida = []
    for hechas in por_accion.values():
        if len({f.momento.date() for f in hechas}) < DIAS_MINIMOS:
            continue
        mejor: list[Fila] = []
        for inicio in range(0, 24 * 60, 5):
            en_franja = [f for f in hechas
                         if 0 <= f.momento.hour * 60 + f.momento.minute - inicio < FRANJA]
            if len({f.momento.date() for f in en_franja}) > len({f.momento.date() for f in mejor}):
                mejor = en_franja
        dias = {f.momento.date() for f in mejor}
        if len(dias) < DIAS_MINIMOS:
            continue
        laborables = all(d.isoweekday() <= 5 for d in dias) and any(
            d.isoweekday() > 5 for d in con_uso if d >= min(dias))
        posibles = sorted(d for d in con_uso | dias if d >= min(dias) and (not laborables or d.isoweekday() <= 5))
        aciertos = [d in dias for d in posibles]
        if not _cumple(aciertos, dias, mejor[-1].momento, ahora):
            continue
        minutos = sorted(f.momento.hour * 60 + f.momento.minute for f in mejor)
        minuto = min(minutos[len(minutos) // 2] // 5 * 5, 23 * 60 + 55)
        hora = f"{minuto // 60:02d}:{minuto % 60:02d}"
        ejemplo = mejor[-1]
        salida.append(Sugerencia(
            rutinas.DISPARADOR_HORA, (), ejemplo.nombre, dict(ejemplo.argumentos),
            str(texto_accion(ejemplo.nombre, ejemplo.argumentos)),
            f"{'De lunes a viernes' if laborables else 'Todos los días'}, cerca de las {hora}",
            sum(aciertos), len(aciertos), len(dias), hora=hora,
            dias="1,2,3,4,5" if laborables else "1,2,3,4,5,6,7"))
    return salida


def buscar(filas: Iterable[Fila], ahora: datetime) -> list[Sugerencia]:
    """Las costumbres, de la más clara a la menos; una sola por acción (si la tele se prende y a los 2 s cambia de entrada,
    lo que se pide después cumple con las dos)."""
    ordenadas = sorted(filas, key=lambda f: f.momento)
    por_accion: dict[str, Sugerencia] = {}
    puntaje = lambda s: (not s.hora, s.veces / s.de, s.veces)
    for s in sorted(_tras_algo(ordenadas, ahora) + _a_una_hora(ordenadas, ahora), key=puntaje, reverse=True):
        por_accion.setdefault(s.clave_accion, s)
    return list(por_accion.values())


def ya_existe(s: Sugerencia, existentes: Iterable[rutinas.RoutineInfo]) -> bool:
    """¿Hay una rutina (aunque esté pausada: la pausaste vos) que ya hace esto en ese momento?"""
    for rutina in existentes:
        if rutina.trigger != s.trigger or all(_clave(p.tool, p.arguments) != s.clave_accion for p in rutina.steps):
            continue
        if s.trigger == rutinas.DISPARADOR_HORA:
            return True
        if not rutina.phrases or {f.casefold() for f in rutina.phrases} & {f.casefold() for f in s.frases}:
            return True
    return False


# --- Sugerencias con lo que contestó el usuario ---------------------------------------------------------------

def leer_filas() -> list[Fila]:
    with core.conexion_db() as connection:
        crudas = connection.execute(
            "SELECT momento, tipo, nombre, argumentos, manual FROM costumbres ORDER BY momento, id").fetchall()
    filas = []
    for momento, tipo, nombre, argumentos, manual in crudas:
        try:
            filas.append(Fila(datetime.fromisoformat(momento), tipo, nombre, json.loads(argumentos), bool(manual)))
        except ValueError:
            logging.debug("Costumbre ilegible, se saltea.")
    return filas


def sugerencias(registry, ahora: datetime | None = None) -> list[Sugerencia]:
    """Lo que se le puede proponer hoy al usuario."""
    ahora = ahora or datetime.now()
    sembrar()
    encontradas = buscar(leer_filas(), ahora)
    if not encontradas:
        return []
    with core.conexion_db() as connection:
        respuestas = connection.execute("SELECT clave, accion, respuesta, hasta FROM sugerencias").fetchall()
    momento = ahora.isoformat(sep=" ", timespec="seconds")
    nunca = {clave for clave, _a, respuesta, _h in respuestas if respuesta == "nunca"}
    # Mientras dura el plazo tampoco se propone la misma acción por otro camino.
    en_pausa = {accion for _c, accion, _r, hasta in respuestas if hasta and hasta > momento}
    existentes = rutinas.listar_automatizaciones()
    salida = []
    for s in encontradas:
        if s.clave in nunca or s.clave_accion in en_pausa or ya_existe(s, existentes):
            continue
        try:
            registry.validate_arguments(s.herramienta, dict(s.argumentos))
            bloqueantes = rutinas.acciones_con_permiso([s.herramienta], registry)
        except Exception:
            logging.info("Costumbre descartada: %s ya no admite esos datos.", s.herramienta)
            continue
        salida.append(replace(s, automatica=not bloqueantes))
    return salida


def responder(s: Sugerencia, respuesta: str, ahora: datetime | None = None) -> None:
    """``respuesta``: «ahora_no» (vuelve al mes) o «nunca» (esta, no vuelve)."""
    if respuesta not in ("ahora_no", "nunca"):
        raise ValueError(f"Respuesta desconocida: {respuesta}")
    hasta = (ahora or datetime.now()) + timedelta(days=DIAS_AHORA_NO)
    with core.conexion_db() as connection:
        connection.execute(
            "INSERT INTO sugerencias (clave, accion, respuesta, hasta) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(clave) DO UPDATE SET respuesta = excluded.respuesta, hasta = excluded.hasta",
            (s.clave, s.clave_accion, respuesta, hasta.isoformat(sep=" ", timespec="seconds")))
    logging.info("Rutina sugerida: el usuario contestó «%s».", respuesta)


def crear(s: Sugerencia, registry) -> str:
    """La rutina sugerida, creada. Devuelve su nombre."""
    nombre = rutinas._nombre_libre(s.nombre)
    rutinas.crear_rutina(
        nombre, s.hora, s.dias,
        json.dumps([{"tool": s.herramienta, "arguments": dict(s.argumentos)}], ensure_ascii=False), registry,
        trigger=s.trigger, automatic=s.automatica, phrases=s.frases)
    logging.info("Rutina sugerida: creada.")
    return nombre


def resumen(encontradas: list[Sugerencia]) -> str:
    if not encontradas:
        return ("Todavía no encontré ninguna costumbre clara. Te propongo una rutina cuando algo se repite en 5 días distintos "
                "y al menos 6 de cada 10 veces.")
    if len(encontradas) == 1:
        s = encontradas[0]
        return f"{s.texto} {s.motivo}. Podés decir «creá la rutina sugerida», «ahora no a la sugerencia» o «no me la sugieras más»."
    partes = " ".join(f"{i}) {s.cuando}, {s.accion}." for i, s in enumerate(encontradas, 1))
    return f"Tengo {len(encontradas)} para proponerte: {partes} Decí «creá la rutina sugerida 1» o elegilas en Rutinas."


def elegida(encontradas: list[Sugerencia], numero: int | None) -> Sugerencia:
    if not encontradas:
        raise ValueError("Ahora no tengo ninguna rutina para sugerirte.")
    if numero is None and len(encontradas) > 1:
        raise ValueError(f"Hay {len(encontradas)} sugerencias: decime cuál, por ejemplo «creá la rutina sugerida 1».")
    if not 1 <= (numero or 1) <= len(encontradas):
        raise ValueError(f"No hay una sugerencia {numero}: tengo {len(encontradas)}.")
    return encontradas[(numero or 1) - 1]


_NUMEROS = {"primera": 1, "uno": 1, "una": 1, "segunda": 2, "dos": 2, "tercera": 3, "tres": 3, "cuarta": 4, "cuatro": 4}
_N = r"(?:\s+(?:numero\s+)?(?P<n>\d+|uno|dos|tres|cuatro))?"
_ORDINAL = r"(?:(?P<o>primera|segunda|tercera|cuarta)\s+)?"
_LISTAR = re.compile(
    r"^(?:que|cuales)\s+rutinas?\s+(?:me\s+)?(?:sugieres|sugeris|sugeririas|recomiendas|recomendas|propones|proponeis)$"
    r"|^(?:que|cual(?:es)?)\s+(?:son\s+)?(?:las\s+)?(?:rutinas?\s+sugeridas?|sugerencias?\s+de\s+rutinas?)(?:\s+(?:hay|tienes|tenes))?$"
    r"|^(?:tienes|tenes|hay)\s+(?:alguna\s+)?(?:rutinas?\s+(?:sugeridas?|para\s+sugerirme)|sugerencias?\s+de\s+rutinas?)$"
    r"|^(?:(?:dime|decime|muestrame|mostrame|muestra|lista)\s+)?(?:las\s+|mis\s+)?(?:rutinas\s+sugeridas|sugerencias\s+de\s+rutinas)$"
    r"|^(?:sugiere|sugiereme|sugerime|sugeri|recomienda|recomiendame|recomendame)\s+(?:una\s+|alguna\s+|unas\s+)?rutinas?$")
_CREAR = re.compile(
    rf"^(?:crea|crear|creala|acepta|acepto|guarda|activa|haz|hace)\s+(?:la\s+)?{_ORDINAL}(?:rutina\s+sugerida|sugerencia(?:\s+de\s+rutina)?|"
    rf"rutina\s+que\s+(?:me\s+)?(?:sugeriste|propusiste)){_N}$")
_AHORA_NO = re.compile(
    rf"^(?:ahora\s+no|por\s+ahora\s+no|despues|posterga|deja\s+para\s+despues)\s+(?:a\s+|con\s+)?(?:la\s+)?{_ORDINAL}"
    rf"(?:rutina\s+sugerida|sugerencia(?:\s+de\s+rutina)?){_N}$")
_NUNCA = re.compile(
    rf"^(?:(?:nunca|jamas|no)\s+me\s+(?:vuelvas\s+a\s+)?(?:la\s+)?(?:sugieras|sugerir|propongas|proponer)(?:\s+mas)?(?:\s+(?:esa|esta)\s+rutina|"
    rf"\s+la\s+rutina)?(?:\s+(?:mas|nunca))?|(?:descarta|rechaza|borra|olvida)\s+(?:la\s+)?{_ORDINAL}"
    rf"(?:rutina\s+sugerida|sugerencia(?:\s+de\s+rutina)?)){_N}$")


def detectar(texto: str) -> tuple[str, dict] | None:
    """«¿Qué rutinas me sugerís?», «creá la rutina sugerida 2», «no me la sugieras más»."""
    from jarvis_commands import _normalizar_consulta

    consulta = _normalizar_consulta(texto)
    if _LISTAR.fullmatch(consulta):
        return "suggested_routines", {}
    for patron, respuesta in ((_CREAR, "create"), (_AHORA_NO, "later"), (_NUNCA, "never")):
        if m := patron.fullmatch(consulta):
            crudo = m.group("n") or m.group("o")
            numero = (int(crudo) if crudo.isdigit() else _NUMEROS[crudo]) if crudo else None
            return "answer_suggested_routine", {"answer": respuesta, **({"number": numero} if numero else {})}
    return None
