"""La misma orden dicha de otra forma: se lleva a la forma que conocen los detectores.

Cada detector reconoce «apaga la luz» y casi siempre «apagá la luz», pero cada uno aceptaba unas conjugaciones y
otras no. Probado el 2026-12-20 con 114 órdenes en seis formas (abre / abrí / abra / abrir / abro / abren): 276 de
684 iban a la IA aunque la orden fuera directa, y Whisper cambia la conjugación a menudo («Extiendo el monitor 3»,
«Desactive el cable»). En vez de agregar formas en cada patrón, ``variantes`` devuelve la frase reescrita y el
enrutador la vuelve a probar: sirve para todos los detectores, también los que se agreguen.

Nada de esto pasa por la IA ni toca lo que la frase nombra: solo cambia el verbo del principio, los rodeos («¿me
podés…?», «quiero que…») y el lugar del «en el monitor 3».
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator

# (infinitivo, tú). Con el «tú» irregular o con cambio de raíz; el resto de las formas sale de las dos raíces.
_VERBOS_IRREGULARES = {
    "cerrar": "cierra", "encender": "enciende", "extender": "extiende", "mover": "mueve", "mostrar": "muestra",
    "probar": "prueba", "volver": "vuelve", "devolver": "devuelve", "encontrar": "encuentra", "contar": "cuenta",
    "recordar": "recuerda", "reproducir": "reproduce", "despertar": "despierta", "empezar": "empieza",
    "poner": "pon", "hacer": "haz", "decir": "di", "salir": "sal", "ir": "ve", "traer": "trae", "leer": "lee",
    "detener": "detén", "seguir": "sigue", "pedir": "pide", "medir": "mide", "repetir": "repite", "atenuar": "atenúa",
    "vaciar": "vacía", "enviar": "envía", "reiniciar": "reinicia", "deshacer": "deshaz", "oír": "oye",
}
_REGULARES = """abrir subir escribir dividir compartir
abrir prender apagar pausar reanudar silenciar desilenciar mutear desmutear activar desactivar minimizar maximizar
restaurar arreglar reparar corregir sacar quitar grabar buscar cambiar bloquear desbloquear suspender recargar cancelar
liberar limpiar actualizar instalar desinstalar duplicar colocar ocultar ordenar dejar navegar agrandar achicar
adelantar retroceder atrasar bajar bajarle pasar llevar mandar ubicar posicionar acomodar enfocar ajustar aumentar
disminuir reducir reproducir tocar parar frenar iniciar arrancar lanzar ejecutar levantar conectar desconectar
habilitar deshabilitar aplicar resetear restablecer guardar borrar eliminar copiar pegar renombrar comprimir anotar
agendar programar listar mirar revisar analizar resumir traducir calcular medir sincronizar regular
presionar apretar pulsar clickear tipear enseñar esconder anclar separar juntar dar""".split()

# Formas que no salen de las reglas.
_OTRAS_FORMAS = {
    "poner": "poné ponga pongan pongo ponen pones pongas ponete ponemos", "hacer": "hacé haga hagan hago hacen hagas",
    "decir": "decí diga digan digo dicen digas", "salir": "salí salga salgan salgo salen salgas",
    "ir": "andá vaya vayan voy van vayas", "traer": "traé traiga traigan traigo traen traigas",
    "leer": "leé lea lean leo leen leas", "detener": "detené detenga detengan detengo detienen detengas deten",
    "seguir": "seguí siga sigan sigo siguen sigas", "pedir": "pedí pida pidan pido piden pidas",
    "medir": "medí mida midan mido miden midas", "repetir": "repetí repita repitan repito repiten repitas",
    "reproducir": "reproducí reproduzca reproduzcan reproduzco reproducen reproduzcas",
    "traducir": "traducí traduzca traduzcan traduzco traducen traduzcas",
    "deshacer": "deshacé deshaga deshagan deshago deshacen deshagas", "dar": "da dale dé den doy dan des",
    "corregir": "corregí corrige corrija corrijan corrijo corrigen corrijas",
    # Como los escribió Whisper.
    "extender": "exquiende extiende estiende", "desactivar": "desactival disactiva", "mutear": "muta mutá mute muten mutar muto",
}


def _sin_tildes(texto: str) -> str:
    texto = unicodedata.normalize("NFD", texto.casefold())
    return "".join(c for c in texto if unicodedata.category(c) != "Mn")


def _suave(raiz: str, vocal: str) -> str:
    """La raíz antes de e/i conservando el sonido: apag-ar → apagu-e, busc-ar → busqu-e, empez-ar → empec-e."""
    if vocal not in "ei":
        return raiz
    for final, cambio in (("gu", "gu"), ("g", "gu"), ("c", "qu"), ("z", "c")):
        if raiz.endswith(final):
            return raiz[:-len(final)] + cambio
    return raiz


def _formas(infinitivo: str, tu: str) -> set[str]:
    """Todas las formas de orden (sin tildes) de un verbo."""
    inf = _sin_tildes(infinitivo)
    base, terminacion = inf[:-2], inf[-2:]
    raiz = _sin_tildes(tu)
    raiz = raiz[:-1] if raiz[-1:] in "ae" else base  # cierra → cierr; «pon» no sirve de raíz
    formas = {inf, _sin_tildes(tu)}
    if terminacion == "ar":
        formas |= {base + "a", raiz + "a", raiz + "as", raiz + "o", raiz + "an", base + "as",
                   *(_suave(r, "e") + fin for r in (raiz, base) for fin in ("e", "es", "en")), base + "ando"}
    else:
        formas |= {base + ("e" if terminacion == "er" else "i"), raiz + "e", raiz + "es", raiz + "o", raiz + "en",
                   *(r + fin for r in (raiz, base) for fin in ("a", "as", "an")), base + "iendo"}
    formas |= {_sin_tildes(f) for f in _OTRAS_FORMAS.get(infinitivo, "").split()}
    return formas


def _tu_regular(infinitivo: str) -> str:
    return infinitivo[:-2] + ("a" if infinitivo.endswith("ar") else "e")


def _tabla() -> dict[str, tuple[str, str]]:
    """forma sin tildes → (infinitivo, tú)."""
    verbos = {v: _tu_regular(v) for v in _REGULARES if v.endswith(("ar", "er", "ir"))}
    verbos.update(_VERBOS_IRREGULARES)
    verbos["dar"] = "dale"
    verbos["corregir"] = "corrige"
    tabla: dict[str, tuple[str, str]] = {}
    for infinitivo, tu in verbos.items():
        for forma in _formas(infinitivo, tu):
            tabla.setdefault(forma, (infinitivo, tu))
    for infinitivo, tu in verbos.items():  # el tú y el infinitivo mandan sobre una coincidencia de otro verbo
        tabla[_sin_tildes(tu)] = tabla[_sin_tildes(infinitivo)] = (infinitivo, tu)
    for ambigua in ("como", "sale", "van", "dan", "des", "den", "dice", "sigo", "voy", "pase", "pasas"):
        tabla.pop(ambigua, None)  # al principio de una frase casi nunca son una orden
    return tabla


TABLA = _tabla()
_VOS = {"poner": "poné", "hacer": "hacé", "decir": "decí", "ir": "andá", "traer": "traé", "leer": "leé"}

# Rodeos: «¿me podés abrir…?», «quiero que abras…», «necesito abrir…», «hacé el favor de…».
_ENTRADA = re.compile(
    r"^(?:(?:hey|ey|oye|che|eh|ah|bueno|dale|ok|okay|listo|entonces|ahora|por\s+favor|porfa(?:vor)?|a\s+ver|mir[aá]"
    r"|pregunta(?=\s*[:,])"  # «Pregunta: ¿el undervolt está activado?» (2026-12-22)
    r"|(?:a?jarvis|jatvis|yarvis|jarbis|jarvi|charvis|llarvis|harvis))(?:\s*[,:;.…]+\s*|\s+))+",
    re.IGNORECASE)
_RODEO = re.compile(
    r"^(?:(?:me|nos)\s+)?(?:(?:pod[eé]s|podr[ií]as|puedes|puede|podr[ií]a|te\s+animas\s+a|ser[ií]as?\s+capaz\s+de)"
    r"(?:\s+por\s+favor)?"
    r"|(?:quiero|quisiera|querr[ií]a|necesito|me\s+gustar[ií]a|te\s+pido|preciso|ten[eé]s|tienes|hay|ten[ií]as)"
    r"(?:\s+que)?(?:\s+(?:me|nos))?"
    r"|(?:hac[eé]|haz)(?:me)?\s+el\s+favor\s+de|(?:vamos|and[aá]|ve|vas)\s+a|a)\s+(?=\S)",
    re.IGNORECASE)
_SALIDA = re.compile(
    r"(?:[\s,]+(?:por\s+favor|porfa(?:vor)?|gracias|muchas\s+gracias|jarvis|dale|ya|ahora(?:\s+mismo)?|de\s+una"
    r"|si\s+pod[eé]s|si\s+puedes|quer[eé]s|che))+[\s.!?…]*$", re.IGNORECASE)
_LUGAR_ADELANTE = re.compile(
    r"^(?P<lugar>(?:en|del?)\s+(?:el\s+|la\s+)?(?:monitor|pantalla|display)\s+(?:n[uú]mero\s+)?(?:\d|uno|dos|tres|cuatro)"
    r"|en\s+(?:la\s+)?(?:tele|tv|smart\s*tv|televisi[oó]n|youtube|spotify|brave)"
    r"|en\s+el\s+televisor)\s*,?\s+(?P<orden>\S.*)$", re.IGNORECASE)
# «abrime», «mostranos»: para quién, no a qué. «ponelo», «cerrala» no se tocan: nombran algo de antes.
_PARA_MI = re.compile(r"(?:me|nos)$")
MAX_PALABRAS_INDICATIVO = 12  # «apago la luz y…» en una charla larga no es una orden


def _partir_verbo(texto: str) -> tuple[str, str, str]:
    """(signos del principio, primera palabra, resto)."""
    m = re.match(r"^([\s¡¿\"«(]*)([^\W\d_]+)(.*)$", texto, re.DOTALL)
    return (m.group(1), m.group(2), m.group(3)) if m else ("", "", texto)


def primera_palabra(texto: str) -> str:
    return _partir_verbo(texto)[1]


def verbo_de(palabra: str) -> tuple[str, str] | None:
    """(infinitivo, tú) de una forma de orden, también con «me» o «nos» pegado."""
    clave = _sin_tildes(palabra)
    if clave in TABLA:
        return TABLA[clave]
    corta = _PARA_MI.sub("", clave)
    if corta != clave and len(corta) > 2:
        return TABLA.get(corta)
    return None


def es_forma_directa(palabra: str) -> bool:
    """¿Ya es el tú o el vos? (las formas para las que están hechos los detectores)"""
    verbo = verbo_de(palabra)
    if verbo is None:
        return True
    clave, (infinitivo, tu) = _sin_tildes(palabra), verbo
    return clave in (_sin_tildes(tu), _sin_tildes(infinitivo)[:-1])  # «apagar» → «apaga», «abrir» → «abri»


def es_indicativo(palabra: str) -> bool:
    """«apago», «apagan»: puede ser Whisper oyendo mal «apagá», pero también alguien contando algo."""
    verbo, clave = verbo_de(palabra), _sin_tildes(palabra)
    return verbo is not None and clave.endswith(("o", "an", "en")) and not es_forma_directa(palabra)


def _conjugaciones(texto: str) -> Iterator[str]:
    signos, palabra, resto = _partir_verbo(texto)
    verbo = verbo_de(palabra) if palabra else None
    if verbo is None:
        return
    infinitivo, tu = verbo
    for forma in (tu, _VOS.get(infinitivo) or _vos(infinitivo), infinitivo):
        if forma != palabra.lower():
            yield f"{signos}{forma}{resto}"


def _vos(infinitivo: str) -> str:
    vocal = {"a": "á", "e": "é", "i": "í", "í": "í"}.get(infinitivo[-2], infinitivo[-2])
    return infinitivo[:-2] + vocal


def sin_rodeos(texto: str) -> str:
    """«Che, ¿me podés abrir la calculadora, por favor?» → «abrir la calculadora»."""
    limpio = texto.strip().strip("¿?¡!").strip()
    limpio = _SALIDA.sub("", limpio).strip(" ,.;")
    anterior = None
    while anterior != limpio:
        anterior = limpio
        limpio = _ENTRADA.sub("", limpio).strip().strip("¿?¡!").strip()
        m = _RODEO.match(limpio)
        if m and verbo_de(_partir_verbo(limpio[m.end():])[1]) is not None:
            limpio = limpio[m.end():]
    return limpio


def _hora_dicha(texto: str) -> str:
    texto = re.sub(r"\b(?:a\s+la\s+)?medianoche\b", "a las 0", re.sub(r"\ba\s+medianoche\b", "a las 0", texto, flags=re.I), flags=re.I)
    texto = re.sub(r"\bal?\s+medio\s*d[ií]a\b", "a las 12 en punto", texto, flags=re.I)
    return re.sub(r"\bpara\s+las?\s+(?=\d)", "a las ", texto, flags=re.I)


def variantes(texto: str, maximo: int = 12) -> list[str]:
    """La frase dicha de otras formas equivalentes, de la más parecida a la más cambiada, sin la original."""
    original = texto.strip()
    if not original or (es_indicativo(primera_palabra(original)) and len(original.split()) > MAX_PALABRAS_INDICATIVO):
        return []
    bases = [original]
    limpio = sin_rodeos(original)
    if limpio and limpio != original:
        bases.append(limpio)
    for base in list(bases):  # «en el monitor 3 poné pantalla completa» → «poné pantalla completa en el monitor 3»
        m = _LUGAR_ADELANTE.match(base)
        if m and verbo_de(_partir_verbo(m.group("orden"))[1]) is not None:
            bases.append(f"{m.group('orden').rstrip(' .')} {m.group('lugar')}")
    for base in list(bases):  # «a medianoche», «para las 6 y media»: la hora como la entienden los demás
        if (con_hora := _hora_dicha(base)) != base:
            bases.append(con_hora)
    vistas, salida = {original}, []
    for base in reversed(bases):
        for candidata in (*_conjugaciones(base), base):
            if candidata not in vistas:
                vistas.add(candidata)
                salida.append(candidata)
    return salida[:maximo]


# --- Preguntas en pasado: «¿apagaste la luz?» no es «apagá la luz» [2026-12-20: la apagaba] -------------------------

_PASADOS = {_sin_tildes(v)[:-2] + fin: v for v in {inf for inf, _tu in TABLA.values()}
            for fin in (("aste", "aron", "aba", "aban", "ado") if v.endswith("ar") else ("iste", "ieron", "ia", "ian", "ido"))}


def es_pasado(texto: str) -> bool:
    """«¿Apagaste la luz?», «cerraron el negocio»: cuenta o pregunta, no manda."""
    return _sin_tildes(primera_palabra(sin_rodeos(texto))) in _PASADOS


def pregunta_de_estado(texto: str) -> str | None:
    """«¿Apagaste la luz del cuarto?» → «está prendida la luz del cuarto» (la consulta que Jarvis sabe contestar)."""
    _signos, palabra, resto = _partir_verbo(sin_rodeos(texto))
    if _PASADOS.get(_sin_tildes(palabra)) not in ("apagar", "prender", "encender"):
        return None
    return f"está prendida{resto}"


# --- Varias cosas con un solo verbo, y pronombres ------------------------------------------------------------------

_NO_ES_COSA = frozenset("no que hay me se te si ya despues luego cuando porque pero como a en".split())
# «todas las luces» es una sola cosa (2026-12-31: por voz, sin comas, quedaba «apagá todas» y apagaba los enchufes).
_DETERMINANTE = re.compile(r"(?<!\btodas)(?<!\btodos)\s+(?=(?:la|el|las|los|todas|todos)\s)", re.IGNORECASE)


def heredar_verbo(texto: str) -> list[str]:
    """«Apagá la luz, la tele y la pc» → una orden por cosa, todas con «apagá»; [] si no hay nada que repartir.

    La voz llega sin comas («apagá la luz la tele y la pc»): si la primera parte nombra varias cosas, también se parte.
    Quien llama comprueba que cada una sea una orden."""
    limpio = sin_rodeos(texto)
    _signos, palabra, resto = _partir_verbo(limpio)
    if verbo_de(palabra) is None:
        return []
    cosas = [c.strip(" ,.;") for c in re.split(r"\s*,\s*(?:y\s+)?|\s+(?:y|e)\s+", resto) if c.strip(" ,.;")]
    if len(cosas) < 2 or es_indicativo(palabra) or any(
            verbo_de(primera_palabra(c)) is not None or con_pronombre(c, "eso") is not None or _sin_tildes(primera_palabra(c)) in _NO_ES_COSA for c in cosas[1:]):
        return []
    return [f"{palabra} {cosa}" for cosa in cosas]


def heredar_verbo_sin_comas(texto: str) -> list[str]:
    partes = heredar_verbo(texto)
    if not partes:
        return []
    verbo, _, primera = partes[0].partition(" ")
    cosas = [c.strip() for c in _DETERMINANTE.split(primera) if c.strip()]
    return [f"{verbo} {c}" for c in cosas] + partes[1:] if len(cosas) > 1 else []


def partir_en_verbos(texto: str) -> list[str]:
    """«Cerrá Discord abrí Steam poné el volumen al 50» (la voz no trae las comas) → tres; [] si hay un solo verbo.

    Parte antes de cada imperativo («abrí», «abre»). Quien llama comprueba que cada parte sea una orden."""
    palabras = texto.split()
    partes: list[list[str]] = [[]]
    for n, palabra in enumerate(palabras):
        limpia = palabra.strip("¿?¡!.,;:")
        if n and partes[-1] and _es_imperativo(limpia):
            if _sin_tildes(partes[-1][-1]).strip(",.;") in ("y", "e", "luego", "despues", "entonces"):
                partes[-1].pop()
            partes.append([])
        partes[-1].append(palabra)
    salida = [" ".join(p).strip(" ,.;") for p in partes]
    return salida if len(salida) >= 2 and all(salida) else []


_TAMBIEN_OTRA_COSA = frozenset("para baja sobre como toca corta marca".split())  # «para la alarma», «la baja»


def _es_imperativo(palabra: str) -> bool:
    verbo = TABLA.get(_sin_tildes(palabra))
    if verbo is None or palabra.casefold() in _TAMBIEN_OTRA_COSA:
        return False
    infinitivo, tu = verbo
    return palabra.casefold() in (tu, _VOS.get(infinitivo) or _vos(infinitivo)) or (
        palabra.casefold().endswith(("á", "é", "í")) and es_forma_directa(palabra))


def tiene_otra_orden(nombre: str) -> bool:
    """¿«discord abri steam» trae otra orden adentro? (la voz no trae las comas)"""
    return any(p not in _TAMBIEN_OTRA_COSA and p in TABLA and es_forma_directa(p) for p in _sin_tildes(nombre).split()[1:])


def con_destinatario(parte: str, objeto: str) -> str | None:
    """«subile el volumen», después de «la tele» o «Spotify» → «subile el volumen a la tele»."""
    _signos, palabra, resto = _partir_verbo(parte)
    clave = _sin_tildes(palabra)
    if not clave.endswith("le") or clave[:-2] not in TABLA or re.search(r"\sa(?:l|\s+(?:la|los|las|el))?\s+\S+$", resto):
        return None
    return f"{parte.rstrip(' .')} a {objeto}"


def con_sustantivo(parte: str, objeto: str) -> str | None:
    """«prendé la del cuarto», «la de la pc azul», después de «la luz de…» → «prendé la luz del cuarto»."""
    sustantivo = re.match(r"^(?:la|el)\s+(luz|foco|l[aá]mpara|enchufe|monitor|volumen)\b", objeto, re.IGNORECASE)
    if sustantivo is None:
        return None
    completa, veces = re.subn(r"\b(la|el)\s+(?=(?:del?|de\s+la)\s)", rf"\1 {sustantivo.group(1)} ", parte, count=1, flags=re.IGNORECASE)
    return completa if veces else None


def con_pronombre(parte: str, objeto: str) -> str | None:
    """«bajala al 30» con «la luz del cuarto» → «baja la luz del cuarto al 30»; None si no hay pronombre."""
    signos, palabra, resto = _partir_verbo(parte)
    m = re.fullmatch(r"(.{3,}?)(?:me)?(?:lo|la|los|las)", _sin_tildes(palabra))
    if m is None or _sin_tildes(palabra) in TABLA or m.group(1) not in TABLA:
        return None
    return f"{signos}{TABLA[m.group(1)][1]} {objeto}{resto}"
