import ipaddress
import json
import re
import time
import unicodedata
from urllib.parse import quote_plus, urlsplit

import requests

VOLUME_COMMAND_PATTERN = re.compile(
    r"^\s*(?:(?:jarvis|por favor|puedes|podr[ií]as|quiero)\s+)*"
    r"(?:sube|subir|aumenta|aumentar|baja|bajar|reduce|reducir|"
    r"ajusta|ajuste|ajustar|establece|establecer|configura|configurar|pon|"
    r"coloca|colocar)\s+"
    r"(?:el\s+)?volumen(?:\s+(?:de\s+windows|del\s+sistema|del\s+equipo))?\s+"
    r"(?:a|al|en)\s+(\d{1,3})\s*(?:%|por\s+ciento|porciento)?\s*[.!?]*\s*$",
    re.IGNORECASE,
)

OUTPUT_DEVICE_COMMAND_PATTERN = re.compile(
    r"^(?:(?:jarvis|por favor|puedes|podrias|quiero)\s+)*(?:que\s+)?"
    r"(?:(?:cambia|cambie|cambies|cambiar|pon|ponme|poner|usa|usar|"
    r"selecciona|seleccione|seleccionar)\s+"
    r"(?:(?:la|el)\s+)?"
    r"(?:(?:(?:salida|dispositivo|audio|sonido)"
    r"(?:\s+(?:de\s+(?:salida|audio|sonido)))?\s+(?:a|por|en)\s+)|a\s+)?"
    r")?(?:los\s+)?(altavoces|parlantes|auriculares|auris)"
    r"(?:\s+por favor)?$",
    re.IGNORECASE,
)

AUDIO_TOGGLE_COMMAND_PATTERN = re.compile(
    r"^(?:(?:jarvis|por favor|puedes|podr[ií]as|quiero)\s+)*"
    r"(?P<action>pausa(?:r)?|silencia(?:r)?|desactiva(?:r)?|"
    r"activa(?:r)?|enciende(?:r)?|habilita(?:r)?|reanuda(?:r)?)\s+"
    r"(?:el\s+)?(?:sonido|audio)(?:\s+de\s+jarvis)?[.!?]*$",
    re.IGNORECASE,
)

GAME_LAUNCH_COMMAND_PATTERN = re.compile(
    # «Ajarvis abre el navegador»: así quedó «Ah, Jarvis…» en la voz (2026-11-25).
    r"^\s*(?:(?:(?:a\s*)?jarvis(?:\s*[,;:]\s*|\s+)|"
    r"(?:por favor|puedes|podrias|quiero)(?:\s*[,;:]\s*|\s+)))*"
    # 2026-11-17: también en voseo («abrí», «iniciá», que con tilde no coincidían) y «jugá al …».
    r"(?:abre|abri|abrí|abrir|abrime|inicia|iniciá|iniciar"
    r"|juega\s+(?:al?|el)|jugá\s+(?:al?|el)|(?:quiero|vamos\s+a)\s+jugar(?:\s+(?:al?|el))?)\s+"
    r"(?:(?:el|la|al)\s+)?(?:juego\s+)?(.+?)\s*[.!?]*\s*$",
    re.IGNORECASE,
)

WINDOW_ACTION_PATTERNS = {
    "brave_minimize": re.compile(
        r"(?:(?:jarvis|por favor|puedes|podrias|quiero)\s+)*"
        r"(?:minimiza(?:r)?|minimice)"
        r"(?:\s+(?:(?:la|el|esta)\s+)?(?:ventana(?:\s+(?:de|del))?\s+)?)"
        r"(?:brave|breve|navegador)(?:\s+por favor)?"
    ),
    "brave_maximize": re.compile(
        r"(?:(?:jarvis|por favor|puedes|podrias|quiero)\s+)*"
        r"(?:maximiza(?:r)?|maximice)"
        r"(?:\s+(?:(?:la|el|esta)\s+)?(?:ventana(?:\s+(?:de|del))?\s+)?)"
        r"(?:brave|breve|navegador)(?:\s+por favor)?"  # «maximice breve» (voz, 2026-11-25)
    ),
    "minimize": re.compile(
        r"(?:(?:jarvis|por favor|puedes|podrias|quiero)\s+)*"
        r"minimiza(?:r)?(?:\s+(?:la|esta)\s+)?(?:app|aplicacion|ventana)?"
        r"(?:\s+por favor)?"
    ),
    "maximize": re.compile(
        r"(?:(?:jarvis|por favor|puedes|podrias|quiero)\s+)*"
        r"maximiza(?:r)?(?:\s+(?:la|esta)\s+)?(?:app|aplicacion|ventana)?"
        r"(?:\s+por favor)?"
    ),
    "close": re.compile(
        r"(?:(?:jarvis|por favor|puedes|podrias|quiero)\s+)*"
        r"(?:cierra|cerrar|cierre|salir|termina|terminar)"
        r"(?:\s+(?:(?:la|esta)\s+)?(?:app|aplicacion|ventana|jarvis))?"
        r"(?:\s+por favor)?"
    ),
}

BROWSER_NEW_TAB_PATTERN = re.compile(
    r"^(?:a[\s,]+)?(?:(?:jarvis|por favor|puedes|podrias|quiero)[,\s]+)*"
    r"(?:(?:abre|abri|abrir|abro|abra|crea|crear)\s+)?"  # «abro»: como lo transcribe la voz (2026-11-24)
    r"(?:(?:una|la)\s+)?(?:nueva\s+)?pesta(?:na|ña)"
    r"(?:\s+nueva)?(?:\s+(?:en\s+)?brave)?(?:\s+por favor)?$",
    re.IGNORECASE,
)

# 2026-11-20: «abrí una ventana nueva de Brave», «abro una nueva ventana» (así lo transcribe la voz),
# «ventana de incógnito». Hace falta «nueva», «otra», «brave» o «incógnito/privada»: «ventana» sola no.
BROWSER_NEW_WINDOW_PATTERN = re.compile(
    r"^(?:a[\s,]+)?(?:(?:jarvis|por favor|puedes|podrias|quiero)[,\s]+)*"
    r"(?:(?:abre|abri|abrime|abro|abrir|crea|crear)\s+)?"
    r"(?:(?:una|la|otra)\s+)?(?:nueva\s+)?ventana(?:\s+nueva)?"
    r"(?:\s+(?:de|en)\s+brave)?(?:\s+(?:de\s+|en\s+(?:modo\s+)?)?(?P<privada>incognito|privada))?"
    r"(?:\s+(?:de|en)\s+brave)?(?:\s+por favor)?$",
    re.IGNORECASE,
)

BROWSER_NAVIGATION_PATTERN = re.compile(
    r"^(?:(?:jarvis|por favor|puedes|podr[ií]as|quiero)[,\s]+)*"
    r"(?:ir|ve|anda|navega|dir[ií]gete|dirigirme)\s+a\s+(.+?)\s*$",
    re.IGNORECASE,
)

PLAN_APPROVAL_DECISION_PATTERNS = {
    True: re.compile(
        r"^(?:jarvis\s+)?(?:ejecutar|ejecuta|aprobar|aprueba|aceptar|acepta)"
        r"\s+(?:el\s+)?plan$",
        re.IGNORECASE,
    ),
    False: re.compile(
        r"^(?:jarvis\s+)?(?:no\s+(?:ejecutar|ejecutes|aprobar|apruebes|"
        r"aceptar|aceptes)\s+(?:el\s+)?plan|cancelar\s+(?:el\s+)?plan|"
        r"cancela\s+(?:el\s+)?plan)$",
        re.IGNORECASE,
    ),
}

YOUTUBE_ORDINAL_PATTERN = (
    r"(?:n[uú]mero\s+)?(?:\d{1,2}(?:\s*(?:º|°|er|ra|ro|do|da|to|ta|vo|va|mo|ma))?|"
    r"primer(?:o|a)?|segund[oa]|tercer(?:o|a)?|cuart[oa]|quint[oa]|"
    r"sext[oa]|s[eé]ptim[oa]|octav[oa]|noven[oa]|d[eé]cim[oa])"
)

YOUTUBE_PLAY_RESULT_SUFFIX = re.compile(
    r"\s+(?:y\s+)?(?:reproduc[eií]|reproduzca|reproducir|reproduc[eií]me|"
    r"pon|pon[eé]|ponga|poner|abr[eií]|dale\s+play(?:\s+a|\s+al)?)\s+"
    r"(?:(?:el|la)\s+)?(?P<ordinal>" + YOUTUBE_ORDINAL_PATTERN + r")"
    r"(?:\s+(?:canci[oó]n|tema|resultado|video|v[ií]deo))?"
    r"(?:\s+por favor)?\s*[.!?]*$",
    re.IGNORECASE,
)

YOUTUBE_PLAY_RESULT_COMMAND = re.compile(
    r"^\s*(?:(?:jarvis|por favor|puedes|podr[ií]as|quiero)[,\s]+)*"
    r"(?:reproduc[eií]|reproduzca|reproducir|reproduc[eií]me|pon|pon[eé]|ponga|poner)\s+"
    r"(?:(?:el|la)\s+)?(?P<ordinal>" + YOUTUBE_ORDINAL_PATTERN + r")"
    r"(?:\s+(?:canci[oó]n|tema|resultado|video|v[ií]deo))?"
    r"(?:\s+(?:de\s+)?youtube)?(?:\s+por favor)?\s*[.!?]*$",
    re.IGNORECASE,
)

YOUTUBE_SEARCH_PREFIXES = (
    re.compile(
        r"^(?:abre|abrir)\s+brave\s+(?:y\s+)?(?:en\s+)?youtube\s+"
        r"(?:busca|busque|buscar)\s*(?:[,;:]\s*|\s+)(.+)$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:busca|busque|buscar)\s+(?:en\s+)?youtube"
        r"(?:\s*[,;:]\s*|\s+)(.+)$",
        re.IGNORECASE,
    ),
    re.compile(r"^youtube\s+(?:busca|busque|buscar)\s+(.+)$", re.IGNORECASE),
)

YOUTUBE_PLAY_PREFIXES = (
    re.compile(
        r"^(?:reproduce|reproduzca|reproducir|reproduceme|"
        r"pon|ponga|poner)\s+(.+?)(?:\s+en\s+youtube)?\s*[.!?]*$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:youtube\s+)?(?:reproduce|reproduzca|reproducir|"
        r"reproduceme|pon|ponga|poner)\s+(.+?)\s+en\s+youtube\s*[.!?]*$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^youtube\s+(?:reproduce|reproduzca|reproducir|"
        r"reproduceme|pon|ponga|poner)\s+(.+?)\s*[.!?]*$",
        re.IGNORECASE,
    ),
)

def _convertir_ordinal_youtube(ordinal: str) -> int | None:
    normalizado = unicodedata.normalize("NFKD", ordinal)
    normalizado = normalizado.encode("ascii", "ignore").decode("ascii").lower()
    numero = re.match(r"\d+", normalizado)
    if numero is not None:
        indice = int(numero.group())
        return indice if indice > 0 else None
    ordinales = {
        "primer": 1,
        "primero": 1,
        "primera": 1,
        "segundo": 2,
        "segunda": 2,
        "tercer": 3,
        "tercero": 3,
        "tercera": 3,
        "cuarto": 4,
        "cuarta": 4,
        "quinto": 5,
        "quinta": 5,
        "sexto": 6,
        "sexta": 6,
        "septimo": 7,
        "septima": 7,
        "octavo": 8,
        "octava": 8,
        "noveno": 9,
        "novena": 9,
        "decimo": 10,
        "decima": 10,
    }
    return ordinales.get(normalizado.removeprefix("numero "))

def detectar_reproduccion_ordinal_youtube(texto: str) -> int | None:
    coincidencia = YOUTUBE_PLAY_RESULT_COMMAND.fullmatch(texto.strip())
    if coincidencia is None:
        return None
    return _convertir_ordinal_youtube(coincidencia.group("ordinal"))

def detectar_busqueda_youtube(texto: str) -> tuple[str, int | None] | None:
    comando = texto.strip()
    comando = re.sub(
        r"^(?:(?:jarvis|por favor|puedes|podr[ií]as|quiero)[,\s]+)+",
        "",
        comando,
        flags=re.IGNORECASE,
    )
    misma_ventana = re.match(
        r"^en\s+la\s+misma\s+ventana[,\s]+",
        comando,
        flags=re.IGNORECASE,
    ) is not None
    comando = re.sub(
        r"^en\s+la\s+misma\s+ventana[,\s]+",
        "",
        comando,
        flags=re.IGNORECASE,
    )
    comando = comando.strip(" \t.,!?¿¡")

    reproducir_indice = None
    coincidencia_ordinal = YOUTUBE_PLAY_RESULT_SUFFIX.search(comando)
    if coincidencia_ordinal is not None:
        reproducir_indice = _convertir_ordinal_youtube(
            coincidencia_ordinal.group("ordinal")
        )
        comando = YOUTUBE_PLAY_RESULT_SUFFIX.sub("", comando).strip(" \t.,!?¿¡")

    coincidencia = None
    if reproducir_indice is None or coincidencia_ordinal is not None:
        patrones_reproduccion = (
            YOUTUBE_PLAY_PREFIXES
            if misma_ventana
            else YOUTUBE_PLAY_PREFIXES[1:]
        )
        for patron in patrones_reproduccion:
            coincidencia = patron.fullmatch(comando)
            if coincidencia is not None:
                if reproducir_indice is None:
                    reproducir_indice = 1
                break

    if coincidencia is None:
        for patron in YOUTUBE_SEARCH_PREFIXES:
            coincidencia = patron.fullmatch(comando)
            if coincidencia is not None:
                break

    if coincidencia is None:
        return None

    consulta = coincidencia.group(1).strip(" \t.,!?¿¡")
    consulta = re.sub(
        r"^(?:(?:la|el)\s+)?(?:canci[oó]n|tema)\s+",
        "",
        consulta,
        flags=re.IGNORECASE,
    )
    return (consulta, reproducir_indice) if consulta else None

def obtener_primer_video_youtube(consulta: str, indice: int = 1) -> str:
    if indice < 1:
        raise ValueError("El número de resultado debe ser mayor que cero.")
    url = f"https://www.youtube.com/results?search_query={quote_plus(consulta)}"
    # 2026-11-28: a veces YouTube responde otra página (consentimiento, prueba de robot) sin ytInitialData:
    # se reintenta con encabezados de navegador y la cookie de consentimiento.
    encabezados = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                      "Chrome/130.0 Safari/537.36",
        "Accept-Language": "es-AR,es;q=0.9,en;q=0.8",
    }
    match = None
    for intento in range(3):
        response = requests.get(url, headers=encabezados, cookies={"CONSENT": "YES+1", "SOCS": "CAI"}, timeout=15)
        response.raise_for_status()
        match = re.search(r"(?:var\s+)?ytInitialData\s*=\s*", response.text)
        if match is not None:
            break
        time.sleep(0.4 * (intento + 1))
    if match is None:
        raise ValueError("YouTube no devolvió los datos de resultados esperados.")
    initial_data, _ = json.JSONDecoder().raw_decode(response.text, match.end())

    pending = [initial_data]
    videos_encontrados = 0
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            renderer = item.get("videoRenderer")
            if isinstance(renderer, dict):
                video_id = renderer.get("videoId")
                if isinstance(video_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
                    videos_encontrados += 1
                    if videos_encontrados == indice:
                        return video_id
            pending.extend(reversed(list(item.values())))
        elif isinstance(item, list):
            pending.extend(reversed(item))
    if videos_encontrados == 0:
        raise ValueError(f"YouTube no encontró videos para «{consulta}».")
    raise ValueError(
        f"YouTube solo devolvió {videos_encontrados} resultados para «{consulta}»; "
        f"no existe el resultado número {indice}."
    )

def detectar_accion_ventana(texto: str) -> str | None:
    normalizado = unicodedata.normalize("NFKD", texto)
    normalizado = normalizado.encode("ascii", "ignore").decode("ascii").lower()
    normalizado = re.sub(r"[¿?¡!,.;:]", " ", normalizado)
    normalizado = " ".join(normalizado.split())
    if re.search(r"\b(?:esta|esa)\s+ventana\b|\bla\s+ventana\s+activa\b", normalizado):
        return None  # «maximizá esta ventana»: la que estás usando, no la de Jarvis (2026-12-20)
    for accion, patron in WINDOW_ACTION_PATTERNS.items():
        if patron.fullmatch(normalizado):
            return accion
    return None

def detectar_comando_nueva_pestana(texto: str) -> bool:
    normalizado = unicodedata.normalize("NFKD", texto.strip())
    normalizado = normalizado.encode("ascii", "ignore").decode("ascii").lower()
    normalizado = re.sub(r"[.!?¿¡]+$", "", normalizado).strip()
    return BROWSER_NEW_TAB_PATTERN.fullmatch(normalizado) is not None

def detectar_comando_nueva_ventana(texto: str) -> dict | None:
    """Argumentos de ``open_new_browser_tab`` para una ventana nueva de Brave, o None."""
    normalizado = unicodedata.normalize("NFKD", texto.strip())
    normalizado = normalizado.encode("ascii", "ignore").decode("ascii").lower()
    normalizado = " ".join(re.sub(r"[.!?¿¡,]+", " ", normalizado).split())
    coincidencia = BROWSER_NEW_WINDOW_PATTERN.fullmatch(normalizado)
    if coincidencia is None or not re.search(r"\b(?:nueva|otra|brave|incognito|privada)\b", normalizado):
        return None
    return {"window": True, "private": True} if coincidencia.group("privada") else {"window": True}


def detectar_comando_navegacion_web(texto: str) -> str | None:
    coincidencia = BROWSER_NAVIGATION_PATTERN.fullmatch(texto.strip())
    if coincidencia is None:
        return None
    destino = coincidencia.group(1).strip(" \t,;!?¿¡")
    return destino or None


# «Navega a Twitch en el monitor 1» (2026-11-24: iba entero como dirección y fallaba «no puede contener espacios»).
_NAVEGAR_MONITOR = re.compile(
    r"^(?P<destino>.+?)\s+(?:en|al|a|para)\s+(?:el\s+|la\s+)?(?:(?P<tv>tele|televisor|television|tv|smart\s+tv)"
    r"|(?:monitor|pantalla)\s+(?:numero\s+|n[uú]mero\s+)?(?P<n>\d|uno|dos|tres|cuatro))$", re.IGNORECASE)
# Sitios que se nombran sin dominio. Lo demás de una palabra sin punto → «nombre.com».
SITIOS_CONOCIDOS = {
    "twitch": "twitch.tv", "youtube": "youtube.com", "netflix": "netflix.com", "crunchyroll": "crunchyroll.com",
    "gmail": "mail.google.com", "google": "google.com", "whatsapp": "web.whatsapp.com",
    "spotify": "open.spotify.com", "github": "github.com", "mercadolibre": "mercadolibre.com.ar",
    "kick": "kick.com", "disney": "disneyplus.com", "disneyplus": "disneyplus.com", "max": "max.com",
    "primevideo": "primevideo.com", "chatgpt": "chatgpt.com", "claude": "claude.ai",
}
_NUM_PALABRA = {"uno": 1, "dos": 2, "tres": 3, "cuatro": 4}


def _sitio(destino: str) -> bool:
    """¿«Mercado Libre», «prime video»… es un sitio conocido?"""
    clave = unicodedata.normalize("NFKD", destino.casefold())
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in clave if not unicodedata.combining(c))) in SITIOS_CONOCIDOS


def direccion_de_sitio(destino: str) -> str:
    """«Twitch» → twitch.tv, «Mercado Libre» → mercadolibre.com.ar, «google.com» queda igual."""
    if "." in destino or "/" in destino:
        return destino
    clave = unicodedata.normalize("NFKD", destino.casefold())
    clave = re.sub(r"[^a-z0-9]", "", "".join(c for c in clave if not unicodedata.combining(c)))
    if not clave:
        return destino
    return SITIOS_CONOCIDOS.get(clave, f"{clave}.com")


# El monitor en cualquier lugar de la frase («En el monitor 1 abre…», «… en la tele»).
_EN_MONITOR = re.compile(
    r"(?:^|\s)(?:en|al|a|para)\s+(?:el\s+|la\s+)?(?:(?P<tv>tele|televisor|televisi[oó]n|tv|smart\s+tv)"
    r"|(?:monitor|pantalla)\s+(?:n[uú]mero\s+)?(?P<n>\d|uno|dos|tres|cuatro))(?=$|[\s,.;!?])", re.IGNORECASE)
# «abre una nueva pestaña y luego navega Twitch.tv» (2026-11-24: la IA abrió una ventana nueva).
_PESTANA_Y_NAVEGA = re.compile(
    r"^(?:abr[eiíoa]r?|crea|cre[aá])\s+(?:una\s+)?(?:nueva\s+pesta[nñ]a|pesta[nñ]a\s+nueva|otra\s+pesta[nñ]a)"
    r"[\s,]+(?:y\s+)?(?:luego\s+|despu[eé]s\s+|entonces\s+)?(?P<resto>.+)$", re.IGNORECASE)
_NAVEGA = re.compile(
    r"^(?:(?:jarvis|por favor|puedes|podr[ií]as|quiero)[,\s]+)*"
    r"(?:(?:ir|ve|anda|and[aá]|naveg[aá]|dir[ií]gete|dirigirme)\s+a|naveg[aá]|naveg[aá]\s+en)\s+(?P<destino>.+?)$",
    re.IGNORECASE)


def detectar_navegacion_web(texto: str) -> tuple[str, dict[str, object]] | None:
    """``("navigate_browser", {"url", "monitor"?/"screen_name"?, "new_tab"?})`` para «navega a X (en el monitor
    N)» y «(en el monitor N) abre una nueva pestaña y luego navega X»."""
    frase = texto.strip().rstrip(".!?¡¿ ")
    argumentos: dict[str, object] = {}
    m = _EN_MONITOR.search(frase)
    if m is not None:
        if m.group("tv"):
            argumentos["screen_name"] = "tv"
        else:
            valor = m.group("n").lower()
            argumentos["monitor"] = int(valor) if valor.isdigit() else _NUM_PALABRA[valor]
        frase = (frase[:m.start()] + " " + frase[m.end():]).strip(" ,")
    p = _PESTANA_Y_NAVEGA.fullmatch(frase)
    if p is not None:
        argumentos["new_tab"] = True
        frase = p.group("resto").strip()
    n = _NAVEGA.fullmatch(frase)
    if n is None:
        return None
    destino = n.group("destino").strip(" \t,;!?¿¡")
    if not destino or (len(destino.split()) > 1 and "." not in destino and not _sitio(destino)):
        return None  # «¿va a llover mañana?» abría llovermanana.com (2026-12-20)
    if "." not in destino and not re.search(r"\bnaveg", frase, re.IGNORECASE) and not _sitio(destino):
        return None  # «andá a dormir» no es dormir.com
    return "navigate_browser", {"url": direccion_de_sitio(destino), **argumentos}

def normalizar_url_web(destino: str) -> str:
    if any(ord(character) < 32 or ord(character) == 127 for character in destino):
        raise ValueError("La dirección contiene caracteres no válidos.")
    if any(character.isspace() for character in destino):
        raise ValueError("La dirección web no puede contener espacios.")
    url = destino if "://" in destino else f"https://{destino}"
    partes = urlsplit(url)
    if partes.scheme.lower() not in {"http", "https"} or not partes.hostname:
        raise ValueError("Usa una dirección web válida, como twitch.tv o google.com.ar.")
    if partes.username is not None or partes.password is not None:
        raise ValueError("No se permiten credenciales dentro de la dirección web.")
    try:
        puerto = partes.port
    except ValueError as error:
        raise ValueError("La dirección web contiene un puerto no válido.") from error
    if puerto is not None and not 1 <= puerto <= 65535:
        raise ValueError("La dirección web contiene un puerto no válido.")
    if "\\" in partes.netloc:
        raise ValueError("La dirección web contiene caracteres no válidos.")
    hostname = partes.hostname
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        try:
            hostname_ascii = hostname.encode("idna").decode("ascii")
        except UnicodeError as error:
            raise ValueError("La dirección web contiene un nombre de host no válido.") from error
        labels = hostname_ascii.rstrip(".").split(".")
        if (
            len(hostname_ascii) > 253
            or not labels
            or any(
                not re.fullmatch(
                    r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?",
                    label,
                    re.IGNORECASE,
                )
                for label in labels
            )
        ):
            raise ValueError("La dirección web contiene un nombre de host no válido.")
    return url

def normalizar_nombre_juego(texto: str) -> str:
    normalizado = unicodedata.normalize("NFKD", texto)
    normalizado = normalizado.encode("ascii", "ignore").decode("ascii").lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", normalizado).split())


def detectar_decision_aprobacion_plan(texto: str) -> bool | None:
    normalizado = unicodedata.normalize("NFKD", texto.casefold())
    normalizado = "".join(
        caracter
        for caracter in normalizado
        if not unicodedata.combining(caracter)
    )
    palabras = re.findall(r"[a-z0-9]+", normalizado)
    while palabras and palabras[0] in {
        "jarvis",
        "si",
        "claro",
        "confirmo",
        "confirmacion",
        "por",
        "favor",
    }:
        if palabras[0] == "por":
            if len(palabras) < 2 or palabras[1] not in {"favor", "voz"}:
                break
            del palabras[:2]
        else:
            palabras.pop(0)
    while palabras and palabras[-1] in {"ahora", "por", "favor"}:
        if palabras[-1] == "favor" and len(palabras) > 1 and palabras[-2] == "por":
            del palabras[-2:]
        else:
            palabras.pop()

    rechazo = {
        ("no", "ejecutar", "plan"),
        ("no", "ejecutar", "el", "plan"),
        ("no", "no", "ejecutar", "plan"),
        ("no", "no", "ejecutar", "el", "plan"),
        ("no", "ejecutes", "el", "plan"),
        ("no", "aprobar", "el", "plan"),
        ("no", "aceptar", "el", "plan"),
        ("cancelar", "plan"),
        ("cancelar", "el", "plan"),
        ("cancela", "el", "plan"),
    }
    if tuple(palabras) in rechazo:
        return False
    aprobacion = {
        ("ejecutar", "plan"),
        ("ejecutar", "el", "plan"),
        ("ejecuta", "plan"),
        ("ejecuta", "el", "plan"),
        ("aprobar", "plan"),
        ("aprobar", "el", "plan"),
        ("aprueba", "el", "plan"),
        ("aceptar", "plan"),
        ("aceptar", "el", "plan"),
        ("acepta", "el", "plan"),
    }
    if tuple(palabras) in aprobacion:
        return True
    return None


def detectar_decision_guardar_rutina(texto: str) -> bool | None:
    normalizado = unicodedata.normalize("NFKD", texto.casefold())
    normalizado = "".join(
        caracter
        for caracter in normalizado
        if not unicodedata.combining(caracter)
    )
    palabras = re.findall(r"[a-z0-9]+", normalizado)
    while palabras and palabras[0] in {
        "jarvis",
        "si",
        "claro",
        "confirmo",
        "confirmacion",
        "por",
        "favor",
    }:
        if palabras[0] == "por":
            if len(palabras) < 2 or palabras[1] not in {"favor", "voz"}:
                break
            del palabras[:2]
        else:
            palabras.pop(0)
    while palabras and palabras[-1] in {"ahora", "por", "favor"}:
        if palabras[-1] == "favor" and len(palabras) > 1 and palabras[-2] == "por":
            del palabras[-2:]
        else:
            palabras.pop()

    rechazo = {
        ("no", "guardar", "rutina"),
        ("no", "guardar", "la", "rutina"),
        ("no", "no", "guardar", "rutina"),
        ("no", "no", "guardar", "la", "rutina"),
        ("no", "guardes", "la", "rutina"),
        ("cancelar", "rutina"),
        ("cancelar", "la", "rutina"),
        ("cancela", "la", "rutina"),
    }
    if tuple(palabras) in rechazo:
        return False
    aprobacion = {
        ("guardar", "rutina"),
        ("guardar", "la", "rutina"),
        ("guarda", "rutina"),
        ("guarda", "la", "rutina"),
    }
    if tuple(palabras) in aprobacion:
        return True
    return None


def detectar_comando_juego(texto: str) -> str | None:
    # «¡Abre WhatsApp!»: con los signos de apertura no coincidía y la orden iba al modelo.
    coincidencia = GAME_LAUNCH_COMMAND_PATTERN.fullmatch(texto.strip().lstrip("¡¿").strip())
    if coincidencia is None:
        return None
    nombre = coincidencia.group(1).strip(" \t,;:")
    if _OTRA_ORDEN_DESPUES.search(nombre):
        return None  # «abre Discord y pon el volumen al 30»: son dos órdenes, no el nombre de una app
    return nombre or None


# 2026-11-17: «Abre Discord y pon el volumen al 30» abría Discord (el buscador lo encontraba igual)
# y se perdía el volumen. Un verbo de orden después de «y / luego / después / ,» corta el nombre.
_OTRA_ORDEN_DESPUES = re.compile(
    r"(?:\s+(?:y|e|luego|despu[eé]s|entonces)|\s*,)\s+(?:(?:luego|despu[eé]s|a\s+continuaci[oó]n)\s+)?"
    r"(?:pon|sub|baj|mov|muev|cerr|cierr|maximiz|minimiz|abr|inici|lanz|paus|reanud|activ|desactiv"
    r"|silenci|mand|llev|coloc|dej|cambi|busc|entr|and[aá]\b|ve\b|tra[eé]|apag|prend|encend|escrib"
    r"|reproduc)",
    re.IGNORECASE,
)

def detectar_comando_volumen(texto: str) -> int | None:
    texto = limpiar_transcripcion_voz(texto)
    coincidencia = VOLUME_COMMAND_PATTERN.fullmatch(texto)
    if coincidencia is None:
        return None
    porcentaje = int(coincidencia.group(1))
    if not 0 <= porcentaje <= 100:
        return None
    return porcentaje

# «Subí el volumen», «bajalo un poco», «volumen al máximo» (2026-12-20: las más comunes iban a la IA, porque solo
# se entendía «al 30 por ciento»).
VOLUMEN_PASO = 10
_DECENAS = {"cero": 0, "cinco": 5, "diez": 10, "quince": 15, "veinte": 20, "veinticinco": 25, "treinta": 30,
            "cuarenta": 40, "cincuenta": 50, "sesenta": 60, "setenta": 70, "ochenta": 80, "noventa": 90, "cien": 100}
_NUMERO_VOLUMEN = r"(?P<{0}>\d{{1,3}}|" + "|".join(_DECENAS) + r")(?:\s*%|\s+por\s+ciento|\s+porciento|\s+puntos)?"
_EL_VOLUMEN = (r"(?:(?:el|al)\s+)?volumen(?:\s+(?:de\s+windows|general|del?\s+(?:la\s+)?(?:sistema|equipo|pc|computadora|compu)))?")
_VOLUMEN_FIJO = re.compile(
    rf"^(?:(?:pon|pone|ponle|ponele|deja|ajusta|establece|configura|coloca|sube|subi|baja|lleva|cambia)\s+)?{_EL_VOLUMEN}\s+"
    rf"(?:a|al|en)?\s*(?:(?:el|la)\s+)?(?:{_NUMERO_VOLUMEN.format('n')}|(?P<max>maximo|tope|palo|mango)|(?P<min>minimo)|(?P<mitad>mitad))$")
_VOLUMEN_RELATIVO = re.compile(
    rf"^(?P<verbo>sube|subi|subile|subele|aumenta|aumentale|baja|bajale|bajele|reduce|disminuye)\s+"
    rf"(?:(?:un\s+(?P<poco>poco|poquito|toque)|(?P<mucho>mucho|bastante)|{_NUMERO_VOLUMEN.format('antes')})\s+(?:mas\s+)?)?"
    rf"{_EL_VOLUMEN}(?:\s+(?:a\s+la\s+(?:pc|compu|computadora)))?"
    rf"(?:\s+(?:(?:en\s+)?{_NUMERO_VOLUMEN.format('n')}|un\s+(?P<poco2>poco|poquito|toque)(?:\s+mas)?|(?P<mucho2>mucho|bastante)|mas))?$")
_VOLUMEN_PALABRA = re.compile(r"^(?:(?:mas|un\s+poco\s+mas)\s+(?P<sube>fuerte|alto|volumen)|(?:mas|un\s+poco\s+mas)\s+(?P<baja>bajo|bajito|despacio)"
                              r"|menos\s+(?P<menos>volumen))$")
_SILENCIO_EQUIPO = re.compile(
    r"^(?P<verbo>silencia|mutea|calla|desmutea|desilencia|quita\s+(?:el\s+)?(?:silencio|mute)(?:\s+(?:a|de))?"
    r"|(?:activa|devuelve(?:le)?)\s+(?:el\s+)?(?:sonido|audio)\s+(?:a|de))"
    r"(?:\s*(?:el\s+|la\s+|al\s+|del?\s+(?:la\s+)?)?(?P<que>volumen|pc|equipo|computadora|compu|sistema|windows|todo))?$")


def detectar_volumen_equipo(texto: str) -> tuple[str, dict[str, object]] | None:
    """El volumen de la PC sin número exacto, sin «por ciento» o en palabras → ``set_system_volume``."""
    consulta = _normalizar_consulta(texto)

    def numero(valor: str) -> int:
        return int(valor) if valor.isdigit() else _DECENAS[valor]

    if (m := _VOLUMEN_RELATIVO.fullmatch(consulta)) is not None:
        dicho = m.group("antes") or m.group("n")
        cuanto = numero(dicho) if dicho else 5 if (m.group("poco") or m.group("poco2")) else \
            25 if (m.group("mucho") or m.group("mucho2")) else VOLUMEN_PASO
        if not 0 < cuanto <= 100:
            return None
        return "set_system_volume", {"change": cuanto if m.group("verbo").startswith(("sub", "aum")) else -cuanto}
    if (m := _VOLUMEN_FIJO.fullmatch(consulta)) is not None:
        nivel = 100 if m.group("max") else 0 if m.group("min") else 50 if m.group("mitad") else numero(m.group("n"))
        return ("set_system_volume", {"percentage": nivel}) if nivel <= 100 else None
    if (m := _VOLUMEN_PALABRA.fullmatch(consulta)) is not None:
        return "set_system_volume", {"change": VOLUMEN_PASO if m.group("sube") else -VOLUMEN_PASO}
    if (m := _SILENCIO_EQUIPO.fullmatch(consulta)) is not None:
        callar = m.group("verbo").startswith(("silencia", "mutea", "calla"))
        if not m.group("que") and (callar or not m.group("verbo").startswith("quita")):
            return None  # «silenciá» a secas es el video; «activá el sonido», la voz de Jarvis
        return "set_system_volume", {"mute": callar}
    return None


def detectar_comando_audio(texto: str) -> bool | None:
    normalizado = unicodedata.normalize("NFKD", texto.strip())
    normalizado = normalizado.encode("ascii", "ignore").decode("ascii").lower()
    coincidencia = AUDIO_TOGGLE_COMMAND_PATTERN.fullmatch(normalizado)
    if coincidencia is None:
        return None
    accion = coincidencia.group("action")
    return accion.startswith(("activa", "enciende", "habilita", "reanuda"))

def detectar_comando_dispositivo_salida(texto: str) -> str | None:
    normalizado = unicodedata.normalize("NFKD", texto)
    normalizado = normalizado.encode("ascii", "ignore").decode("ascii").lower()
    normalizado = re.sub(r"[^\w\s]", " ", normalizado)
    normalizado = " ".join(normalizado.split())
    coincidencia = OUTPUT_DEVICE_COMMAND_PATTERN.fullmatch(normalizado)
    if coincidencia is None:
        return None
    palabra = coincidencia.group(1)
    return "speakers" if palabra in {"altavoces", "parlantes"} else "headphones"

# Errores de Whisper vistos con las órdenes de Jarvis (palabras enteras, sin
# distinguir mayúsculas). Solo frases que no tienen otro sentido en una orden.
_CORRECCIONES_VOZ = (
    (r"\by\s+ya\s+anuda\b", "y reanuda"),  # «pausa X y ya anuda Y» (2026-11-06)
    (r"\b(?:ya|re|rea)\s+anuda\b", "reanuda"),
    (r"\brea\s+nuda\b", "reanuda"),
    (r"\bre\s+anudar?\b", "reanuda"),
    (r"\bvaos\s+al\s+(v[ií]deo)\b", r"pausa el \1"),
    # «desmuntea Twitch» (2026-11-24): no se reconocía y la IA lo tomó por «desmontar» y cerró la pestaña.
    (r"\bdes(?:hutea|\s+mutea|mutia|mute\s+a|muntea|montea|\s+muntea|mutie|mutee)\b", "desmutea"),
    (r"\bmute\s+a\s+(la|el)\b", r"mutea \1"),
    (r"\bmutia\b", "mutea"),
    (r"\bspot(?:icia|ifai|ifay|ifi)\b", "Spotify"),
    (r"\b(?:jarbis|yarvis|harvis|yarbis)\b", "Jarvis"),
    (r"\bhable\s+el\s+navegador\b", "abre el navegador"),  # «… y luego hable el navegador» (2026-12-18)
    (r"^(?:initial|inicial|inissia)\b", "inicia"),  # «Inicia WhatsApp» → «Initial WhatsApp» (2026-11-11)
    (r"\bpesta[nñ]a\s+de\s+you\s+tube\b", "pestaña de YouTube"),
    (r"\byou\s+tube\b", "YouTube"),
    (r"\ben\s+la\s+tel(?:ena|eta|el)\b", "en la tele"),  # «Abre triplay en la telena» (2026-11-13)
    (r"\bpanta(?:ja|ya|lia|la|da)\b", "pantalla"),  # «Pantaja completa» (2026-11-16)
    # «Abre CloudCode» iba a «Abrir juego» (2026-11-17); «cierra Claude Coder» (2026-11-27).
    (r"\b(?:cloud|claude)\s*coder?\b", "Claude Code"),
    # «Busca la obra del partido entre Argentina y Costa Rica» (2026-11-16)
    (r"\b(la|a\s+qu[eé])\s+obra\s+(del?\s+(?:partido|juego|evento|show|concierto|recital|vuelo|"
     r"pel[ií]cula|estreno|clase|reuni[oó]n|turno|cita|carrera|pelea|final))\b", r"\1 hora \2"),
    (r"^(?:aranda|agrandar?a)\b", "agranda"),
    (r"^tres\s+(.+?)\s+al\s+frente\b", r"trae \1 al frente"),  # «Tres Jarvis al frente» (2026-11-15)  # «Agrandá Jarvis» → «Aranda Jarvis» (2026-11-14)
    # Vistos al comparar modelos con 84 órdenes sintetizadas (2026-11-13); sirven sobre todo
    # al jugar, cuando la voz vuelve al modelo «small» en el procesador.
    (r"^con\s+el\s+(v[ií]deo|volumen)\b", r"Pon el \1"),  # «Con el vídeo en pantalla completa»
    (r"^ausa\s+(el|la)\b", r"Pausa \1"),
    # «Prende la luz de la PC» → «Entre la luz de la PC» (2026-12-22, iba a la IA y no la prendía).
    (r"^entre\s+(?=(?:la\s+luz|las\s+luces)(?:\s+del?\s|[\s.!]*$))(?!.*\sy\s)", "Prende "),
    # «Desactiva el cable de Internet» → «… el cable de tu menú» (2026-12-24, 14 s en la IA y no hizo nada).
    (r"\bcable\s+de\s+tu\s+men[uú](?!\w)", "cable de Internet"),
    # «Abre 7DS» → «Ávren si te deseo» (2026-12-27, la IA consultó la guía y no abrió nada).
    (r"^(?:[aá]vren?|abr(?:e[ns]?|[ií]r?|a|o))\s+(?:si\s*te|siete)\s+(?:deseos?|d\.?\s*s\b\.?)(?=[\s.!]*$)", "Abre 7DS"),
    # «Qué está ocupando más memoria RAM» → «Ya está ocupando…» (2026-12-30, 48 s en la IA).
    (r"^ya\s+(?=est[aá]\s+(?:ocupando|consumiendo|usando|gastando)\s+m[aá]s\s+(?:memoria|ram|cpu|procesador)\b(?:\s+ram)?[\s.!?]*$)",
     "Qué "),
    (r"\branuda\b", "reanuda"),
    (r"\bsupendele\s+tipo\b", "suspende el equipo"),
    (r"\bsupende\b", "suspende"),
    (r"^(?:se\s+)?(?:arela|regla|[aá]rguela|arregla)\s+(?:el|al)\s+escalado\b", "Arregla el escalado"),
    (r"\bdiscorda\b", "Discord"),
    # «El minimista WhatsApp» y «Se activa los gestos» (2026-12-09/10, iban a la IA).
    (r"^(?:el\s+)?minimista\b", "minimiza"),
    (r"^se\s+(activa|desactiva)\s+(los\s+gestos)\b", r"\1 \2"),
    (r"\b(minimiza|maximiza|restaura|cierra)\s+disco\b", r"\1 Discord"),
    (r"\bdespoticida\b", "de Spotify"),
    (r"\bvodo\s*gamin", "modo gamin"),
    (r"\bmodo\s*[gck]aming?\s*[dt]os[ck]a\b", "modo gaming 2K"),  # «Modo gamintosca»
    (r"\bmodo\s*(?:gaming|gamin|gamil|camin|kamin)\b", "modo gaming"),
    (r"\b(modo\s+gaming)\s*(?:2\s*k|dos\s*k|[dt]os[ck]a)\b", r"\1 2K"),
    (r"\b(modo\s+gaming)(?:[dt]os[ck]a)\b", r"\1 2K"),
    (r"\b(volumen\s+de\s+\w+)\s+el\s+(\d)", r"\1 al \2"),  # «… de Spotify el 30 %»
    (r"(\d)\s*%", r"\1 por ciento"),  # Whisper escribe «30%»
)


_SEPARADOR_ORDENES = re.compile(
    r"\s*[,.;]?\s*\b(?:y\s+)?(?:luego|despues|después|entonces|a\s+continuacion|a\s+continuación)\b\s*[,]?\s*",
    re.IGNORECASE,
)


_CORTESIA = {"gracias", "muchas gracias", "gracias jarvis", "mil gracias", "por favor", "porfa", "ok", "okay",
             "listo", "perfecto", "genial", "bueno", "dale", "bien", "buenisimo", "de nada", "joya", "barbaro"}


def dividir_oraciones(texto: str) -> list[str]:
    """«Desactiva los gestos. Gracias. ¿Qué clima hace?» → ["Desactiva los gestos", "¿Qué clima hace?"].

    Parte por fin de oración (. ! ?) y antes de «¿»/«¡», y quita las de pura cortesía («gracias»,
    «por favor», «ok»). Quien llama decide si conviene hacerlas por separado.
    """
    partes = re.split(r"(?<=[.!?])\s+|\s+(?=[¿¡])", (texto or "").strip())
    utiles = []
    for parte in partes:
        limpia = parte.strip(" ,;")
        if not limpia:
            continue
        if _normalizar_consulta(limpia) in _CORTESIA:
            continue
        utiles.append(limpia.rstrip("."))
    return utiles


def dividir_por_y(texto: str) -> list[str]:
    """«Mueve Brave al monitor 3 y pon pantalla completa» → las dos partes; [] si no hay «y».

    Solo sirve si cada parte resulta ser una orden directa (lo comprueba quien llama): «pausa
    el vídeo y el audio» no se divide porque «el audio» no es una orden.
    """
    partes = [p.strip(" ,.;") for p in re.split(r"\s*,?\s+y\s+", texto.strip(), flags=re.IGNORECASE)]
    partes = [p for p in partes if p]
    return partes if len(partes) >= 2 else []


def dividir_ordenes(texto: str) -> list[str]:
    """«Trae a Jarvis al frente luego en el monitor 2 coloca…» → las dos órdenes; [] si es una sola."""
    partes = [p.strip(" ,.;") for p in _SEPARADOR_ORDENES.split(texto.strip()) if p.strip(" ,.;")]
    return partes if len(partes) >= 2 else []


def limpiar_transcripcion_voz(texto: str) -> str:
    texto = re.sub(r"\s+", " ", texto.replace(",", " ")).strip()
    for patron, reemplazo in _CORRECCIONES_VOZ:
        texto = re.sub(patron, reemplazo, texto, flags=re.IGNORECASE)
    return texto


# --- Consultas de sistema de solo lectura (roadmap punto 2) ---------------------

_SYSTEM_QUERY_START = re.compile(
    r"^(?:que|cuales|cual|lista|listar|listame|muestra|muestrame|mostrar|dime|"
    r"ensename|como|cuanta|cuanto|quien|hay)\b"
)
_SYSTEM_QUERY_FORBIDDEN = re.compile(
    r"\b(?:cierra|cerrar|cierres|mata|matar|finaliza|finalizar|termina|terminar|"
    r"detén|deten|detener|elimina|eliminar|abre|abrir|inicia|iniciar)\b"
)
_APPS_WORD = re.compile(r"\b(?:aplicaciones|apps|programas|ventanas)\b")
_OPEN_WORD = re.compile(r"\babiert[oa]s?\b")
_TITLES_WORD = re.compile(r"\btitulos?\b")
_PROCESS_RESOURCE = re.compile(r"\b(?:memoria|ram|cpu|procesador)\b")
_PROCESS_CONSUME = re.compile(
    r"\b(?:consume|consumen|consumiendo|usa|usan|usando|gasta|gastan|gastando|"
    r"ocupa|ocupan|ocupando)\b"
)
_STATUS_PATTERNS = (
    re.compile(
        r"^(?:como|que tal)\s+(?:esta|va|anda)\s+(?:el|la|mi)\s+"
        r"(?:equipo|compu|pc|ordenador|computador|computadora|sistema)$"
    ),
    re.compile(r"\bestado\s+del?\s+(?:equipo|pc|ordenador|sistema|computador|computadora)\b"),
    re.compile(r"\b(?:cuanta|cuanto)\s+(?:ram|memoria)\b"),
    re.compile(r"^cuanto\s+(?:espacio|lugar)\s+(?:tengo|queda|me\s+queda|hay)(?:\s+libre)?$"),
    re.compile(r"\buso\s+de\s+(?:la\s+)?(?:cpu|ram|memoria|disco|procesador)\b"),
    re.compile(r"\b(?:cuanto|que)\s+espacio\b.*\bdisco\b"),
    re.compile(r"\bespacio\s+libre\b"),
    re.compile(r"\b(?:cuanta|que)\s+bateria\b"),
    re.compile(r"\bcuanto\s+(?:tiempo\s+)?lleva\s+encendid[oa]\b"),
)


_DIAGNOSTIC_PATTERNS = (
    re.compile(r"^(?:haz\s+(?:un\s+)?)?diagnostico(?:\s+de\s+jarvis)?$"),
    re.compile(r"\bdiagnostico\s+de\s+jarvis\b"),
    re.compile(r"\bestado\s+de\s+(?:jarvis|los\s+servicios)\b"),
    re.compile(r"^(?:funciona|esta\s+funcionando|anda|responde)\s+ollama$"),
)


def unir_continuacion(anterior: str, texto: str) -> str:
    """Une una frase cortada con lo que siguió. Si lo nuevo repite lo anterior (la dijiste de nuevo
    porque Jarvis no respondía), o lo anterior ya contiene lo nuevo, queda una sola."""
    a, b = _normalizar_consulta(anterior).strip(" .,"), _normalizar_consulta(texto).strip(" .,")
    if not a:
        return texto
    if not b or b in a:
        return anterior
    if a in b:
        return texto
    # «X X» dentro de lo anterior (Whisper ya juntó las dos veces): la mitad
    unido = f"{anterior} {texto}"
    return quitar_repeticion(unido)


def quitar_repeticion(texto: str) -> str:
    """«Prendé la luz Prendé la luz» → «Prendé la luz»: la misma frase dos veces seguidas."""
    palabras = texto.split()
    mitad = len(palabras) // 2
    if mitad >= 3 and len(palabras) % 2 == 0 and             _normalizar_consulta(" ".join(palabras[:mitad])).strip(" .,") ==             _normalizar_consulta(" ".join(palabras[mitad:])).strip(" .,"):
        return " ".join(palabras[:mitad])
    return texto


def _normalizar_consulta(texto: str) -> str:
    descompuesto = unicodedata.normalize("NFKD", texto.casefold())
    sin_tildes = "".join(c for c in descompuesto if not unicodedata.combining(c))
    limpio = re.sub(r"[^a-z0-9%]+", " ", sin_tildes).strip()
    limpio = re.sub(r"^(?:jarvis|oye jarvis|por favor)\s+", "", limpio)
    return _VOSEO_ORDEN.sub(lambda m: m.group(1) + _VOSEO[m.group(2)], limpio)


# Imperativos en voseo que, sin la tilde, no coinciden con la forma de «tú» de los patrones
# (2026-11-17: «mové Discord al monitor 2», «poné Brave a la izquierda» y «cerrá esto» iban a la
# IA). Los regulares ya coinciden («pasá» → «pasa»); estos cambian la raíz o la terminación.
# Solo al empezar la orden o después de «y / luego / después / entonces».
_VOSEO = {
    "move": "mueve", "movelo": "muevelo", "movela": "muevela", "movelos": "muevelos", "movelas": "muevelas",
    "pone": "pon", "ponelo": "ponlo", "ponela": "ponla", "ponele": "ponle", "poneme": "ponme",
    "cerra": "cierra", "cerralo": "cierralo", "cerrala": "cierrala", "cerralos": "cierralos",
    "encende": "enciende", "encendelo": "enciendelo", "encendela": "enciendela",
    "volve": "vuelve", "mostra": "muestra", "mostrame": "muestrame", "decime": "dime",
    "abri": "abre", "abrime": "abreme", "abrilo": "abrelo", "subi": "sube", "subime": "subeme",
    "subilo": "subelo", "escribi": "escribe", "reproduci": "reproduce", "segui": "sigue",
}
_VOSEO_ORDEN = re.compile(r"(^|\b(?:y|luego|despues|entonces)\s+)(" + "|".join(_VOSEO) + r")\b")


def detectar_consulta_sistema(texto: str) -> tuple[str, dict[str, object]] | None:
    """Reconoce preguntas de solo lectura sobre el equipo.

    Devuelve ``(herramienta, argumentos)`` o None. Las frases que piden cerrar,
    abrir o detener algo se dejan al agente: estas consultas nunca actúan.
    """
    consulta = _normalizar_consulta(texto)
    if not consulta or _SYSTEM_QUERY_FORBIDDEN.search(consulta):
        return None
    pregunta = _SYSTEM_QUERY_START.match(consulta) is not None

    if pregunta and (
        re.search(r"\bprocesos\b", consulta)
        or (re.search(r"\bmas\b", consulta) and _PROCESS_RESOURCE.search(consulta)
            and _PROCESS_CONSUME.search(consulta))
    ):
        criterio = "cpu" if re.search(r"\b(?:cpu|procesador)\b", consulta) else "memory"
        return "list_top_processes", {"sort_by": criterio}

    if pregunta and _APPS_WORD.search(consulta) and (
        _OPEN_WORD.search(consulta) or re.search(r"\bventanas\b", consulta)
    ):
        return "list_open_applications", {
            "include_titles": _TITLES_WORD.search(consulta) is not None
        }

    if any(pattern.search(consulta) for pattern in _DIAGNOSTIC_PATTERNS):
        return "get_jarvis_diagnostics", {}
    if any(pattern.search(consulta) for pattern in _STATUS_PATTERNS):
        return "get_system_status", {}
    return None


_CLEAR_HISTORY_PATTERN = re.compile(
    r"^(?:borra|borrar|elimina|eliminar|vacia|vaciar|limpia|limpiar)\s+"
    r"(?:todo\s+)?(?:el\s+|mi\s+)?historial"
    r"(?:\s+de\s+(?:las\s+)?(?:conversaciones|conversacion|chats?|mensajes))?$"
)


def detectar_borrado_historial(texto: str) -> bool:
    """«Borra el historial de conversaciones» (siempre se pide confirmación)."""
    return _CLEAR_HISTORY_PATTERN.fullmatch(_normalizar_consulta(texto)) is not None


# --- Visión de pantalla (roadmap punto 6) ----------------------------------------

_NUMEROS_MONITOR = {
    "uno": 1, "primero": 1, "primer": 1, "principal": None,
    "dos": 2, "segundo": 2, "tres": 3, "tercero": 3, "tercer": 3,
    "cuatro": 4, "cuarto": 4,
}
_VISION_PATTERN = re.compile(
    r"^(?:(?:puedes|podrias)\s+)?"
    r"(?:mira|mirar|miras|analiza|analizar|revisa|revisar|captura|capturar|observa|"
    r"fijate\s+en|que\s+ves\s+en|que\s+hay\s+en|que\s+se\s+ve\s+en|que\s+sale\s+en|"
    r"que\s+dice)\s+"
    r"(?:a\s+)?(?:mi\s+|la\s+|el\s+|esta\s+|este\s+)?(?P<objeto>pantalla|monitor)"
    r"(?:\s+(?:numero\s+)?(?P<numero>\d|uno|dos|tres|cuatro|principal|primero|primer|"
    r"segundo|tercero|tercer|cuarto))?"
    r"(?:\s+(?:y\s+)?(?P<pregunta>.+))?$"
)


def detectar_vision(texto: str) -> tuple[int | None, str] | None:
    """«Mira el monitor 2 y dime qué error sale» → (2, «dime qué error sale»).

    Devuelve (número de monitor o None para el principal, pregunta) o None.
    La captura siempre pasa por la vista previa antes de analizarse.
    """
    consulta = _normalizar_consulta(texto)
    match = _VISION_PATTERN.fullmatch(consulta)
    if match is None:
        return None
    valor = match.group("numero")
    numero = None
    if valor is not None:
        numero = int(valor) if valor.isdigit() else _NUMEROS_MONITOR[valor]
    return numero, _pregunta_original(texto, match.group("pregunta") or "")


def _pregunta_original(texto: str, pregunta_normalizada: str) -> str:
    """Recupera la pregunta con sus tildes y mayúsculas a partir del texto original."""
    objetivo = pregunta_normalizada.split()
    if not objetivo:
        return ""
    palabras = texto.split()
    normalizadas = [_normalizar_consulta(p) for p in palabras]
    for inicio in range(len(palabras)):
        cola = " ".join(n for n in normalizadas[inicio:] if n).split()
        if cola == objetivo:
            return " ".join(palabras[inicio:]).strip(" ¿?¡!.,")
    return pregunta_normalizada


def detectar_decision_vision(texto: str) -> bool | None:
    """Decisión por voz en la vista previa de la captura: analizar o cancelar."""
    palabras = re.findall(r"[a-z0-9]+", _normalizar_consulta(texto))
    if not palabras:
        return None
    frase = " ".join(palabras)
    if re.fullmatch(
        r"(?:si\s+)?(?:no|cancela|cancelar|descarta|descartar|no\s+analices|no\s+analizar|"
        r"no\s+la\s+envies|no\s+enviar)(?:\s+la\s+captura)?",
        frase,
    ):
        return False
    if re.fullmatch(
        r"(?:si\s+)?(?:analiza|analizar|analizala|envia|enviar|enviala|adelante|"
        r"si\s+analiza|si)(?:\s+la\s+captura)?(?:\s+por\s+favor)?",
        frase,
    ):
        return True
    return None


# --- Configuración de monitores ----------------------------------------------------

_NUM_MONITOR = r"(\d|uno|dos|tres|cuatro|cinco|seis)"
_MONITOR = r"(?:el\s+|la\s+)?(?:monitor|pantalla)\s+(?:numero\s+)?"
_DISABLE_MONITOR = re.compile(
    r"^(?:desactiva|desactivar|apaga|apagar|deshabilita|deshabilitar|desconecta|desconectar)\s+"
    + _MONITOR + _NUM_MONITOR + r"$"
)
_EXTEND_MONITOR = re.compile(
    # «extiendo»/«extienda»: así lo transcribe Whisper (2026-11-27: fue a la IA, que tardó 20 s y no hizo nada).
    # «Extienden monitor 2» (2026-12-13, fue a la IA: 19 s sin hacer nada). «Exquiende» (2026-12-15).
    r"^(?:extiende|exquiende|extienden|extender|extiendo|extienda|activa|activar|enciende|encender|prende|conecta|habilita|habilitar|reactiva|reactivar)"
    r"(?:\s+(?:el\s+escritorio|la\s+pantalla))?\s+(?:a\s+|al\s+|en\s+)?"
    + r"(?:el\s+|la\s+)?(?:monitor|pantalla)\s+(?:numero\s+)?" + _NUM_MONITOR + r"$"
)
_DUPLICATE_MONITORS = re.compile(
    r"^(?:duplica|duplicar|clona|clonar|espeja|espejar)\s+"
    r"(?:(?:los|las)\s+)?(?:(?:monitores|pantallas|el\s+monitor|la\s+pantalla|monitor|pantalla)\s+)?"
    + _NUM_MONITOR
    + r"\s+(?:y|con|en)\s+(?:el\s+|la\s+)?(?:(?:monitor|pantalla)\s+)?" + _NUM_MONITOR + r"$"
)


_PRIMARY_MONITOR = (
    re.compile(
        r"^(?:pon|poner|establece|establecer|configura|configurar|haz|hacer|define|definir|"
        r"usa|usar|deja|dejar)\s+(?:a\s+)?" + _MONITOR + _NUM_MONITOR
        + r"\s+(?:como\s+)?(?:el\s+|la\s+)?(?:(?:monitor|pantalla)\s+)?principal$"
    ),
    re.compile(
        r"^(?:haz|hacer|pon|poner)\s+(?:como\s+)?principal\s+(?:al\s+|a\s+la\s+|el\s+|la\s+)?"
        r"(?:monitor|pantalla)\s+(?:numero\s+)?" + _NUM_MONITOR + r"$"
    ),
    re.compile(
        r"^(?:cambia|cambiar|pasa|pasar)\s+(?:el\s+|la\s+)?(?:monitor|pantalla)\s+principal\s+"
        r"(?:al|a\s+la|a)\s+(?:(?:monitor|pantalla)\s+)?(?:numero\s+)?" + _NUM_MONITOR + r"$"
    ),
    re.compile(
        r"^(?:que\s+)?" + _MONITOR + _NUM_MONITOR
        + r"\s+(?:sea|pase\s+a\s+ser)\s+(?:el\s+|la\s+)?(?:(?:monitor|pantalla)\s+)?principal$"
    ),
    # «Monitor 1 como principal» (2026-11-27: la IA contestó sin cambiar nada).
    re.compile(r"^" + _MONITOR + _NUM_MONITOR + r"\s+(?:como|de)\s+(?:el\s+|la\s+)?(?:(?:monitor|pantalla)\s+)?principal$"),
)


def _numero_monitor(valor: str) -> int:
    return int(valor) if valor.isdigit() else {
        "uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6,
    }[valor]


_FIX_ESCALADO = re.compile(
    r"^(?:arregla|arreglar|arreglame|arregle|arreglo|corrige|corregir|corrija|repara|reparar|repare|reajusta|reajustar|"
    r"resetea|resetear|reinicia|reiniciar|soluciona|solucionar|acomoda|acomodar)\s+"
    # «escalador»: así lo transcribe Whisper a veces (2026-11-16: fue a la IA, que inventó haberlo hecho).
    # «esclado»: escrito así el 2026-12-26; la IA acomodó las ventanas.
    r"(?:el\s+|la\s+)?(?:escalado|escalador|esclado|escala|barra(?:\s+de\s+tareas)?)"
    r"(?:\s+(?:del|de\s+la|en\s+el|en\s+la)\s+(?:monitor|pantalla)\s+(?:numero\s+)?"
    + _NUM_MONITOR + r")?$"
)


# «Arreglá el escalado de Jarvis» (2026-12-03): Jarvis mismo, no el de Windows (``_FIX_ESCALADO``).
_REESCALAR_JARVIS = re.compile(
    r"^(?:arregla|arreglar|arreglame|corrige|corregir|repara|reparar|reajusta|reajustar|reacomoda|reacomodar|"
    r"acomoda|acomodar|resetea|resetear|restablece|restablecer|recupera|recuperar|soluciona|solucionar)\s+"
    r"(?:el\s+|la\s+|los\s+|las\s+)?(?:escalado|escalador|escala|tamano(?:\s+de\s+(?:la\s+|las\s+)?letras?)?|"
    r"letras?|textos?|zoom)\s+(?:de\s+)?(?:la\s+ventana\s+de\s+)?jarvis$"
    r"|^(?:reescala|reescalar|reajusta|reajustar)\s+(?:a\s+)?jarvis$"
    # «Jarvis se ve muy chico»: la normalización quita el «Jarvis» del principio.
    r"|^(?:(?:la\s+letra\s+de\s+)?jarvis\s+)?se\s+ve\s+(?:muy\s+)?(?:chic[oa]|chiquit[oa]|grande|enorme|gigante|"
    r"diminut[oa]|mal)$"
)


def detectar_reescalar_jarvis(texto: str) -> tuple[str, dict] | None:
    if _REESCALAR_JARVIS.fullmatch(_normalizar_consulta(texto)):
        return "fix_jarvis_scaling", {}
    return None


_PANTALLA_TV = r"(?:la\s+|el\s+)?(?:smart\s+)?(?:tv|tele|televisor|television)"
_MOVER_VENTANA = re.compile(
    # 2026-11-23: también en infinitivo («Mover Brave al monitor 1» iba a la IA, que tardó 52 s y
    # contestó sin mover nada).
    r"^(?:manda|mandame|mueve|muevelo|movela|move|pasa|pasame|lleva|llevame|pon|ponme|envia|tira|trae|traeme"
    r"|mover|mandar|pasar|llevar|poner|enviar|tirar|traer)\s+"
    r"(?:a\s+)?(?:(?:el|la|los|las)\s+)?(?:ventanas?\s+(?:de\s+(?:la\s+|el\s+)?)?)?(?P<app>.+?)\s+"
    r"(?:al|a\s+la|a\s+el|en\s+el|en\s+la|hacia\s+el|hacia\s+la|a|para\s+el|para\s+la)\s+"
    r"(?:(?P<tv>" + _PANTALLA_TV + r")|(?:monitor|pantalla)\s+(?:numero\s+)?" + _NUM_MONITOR + r")$"
)


_POSICION_DICHA = {
    "arriba a la izquierda": "top_left", "arriba a la derecha": "top_right",
    "abajo a la izquierda": "bottom_left", "abajo a la derecha": "bottom_right",
    "izquierda": "left", "derecha": "right", "arriba": "top", "abajo": "bottom",
    "centro": "center", "medio": "center", "pantalla completa": "full", "toda la pantalla": "full",
}
_POSICION_RE = "|".join(sorted(map(re.escape, _POSICION_DICHA), key=len, reverse=True))
_ITEM_ACOMODAR = re.compile(
    r"^(?:(?:el|la|los|las)\s+)?(?:ventanas?\s+(?:de\s+(?:la\s+|el\s+)?|del\s+)?)?(?P<app>.+?)\s+"
    r"(?:(?:a|en|hacia|ocupando)\s+(?:(?:la|el)\s+)?(?:(?:mitad|parte|lado)\s+(?:de\s+)?(?:(?:la|el)\s+)?)?)?"
    r"(?P<pos>" + _POSICION_RE + r")$"
)
_DONDE_MONITOR = (r"(?:en|sobre|de|del)\s+(?:el\s+|la\s+)?(?:(?P<tv>" + _PANTALLA_TV + r")|"
                  r"(?:monitor|pantalla)\s+(?:numero\s+)?(?P<num>" + _NUM_MONITOR.strip("()") + r"))")
_ACOMODAR = re.compile(
    r"^(?:" + _DONDE_MONITOR.replace("?P<tv>", "?P<tv1>").replace("?P<num>", "?P<num1>") + r"\s+)?"
    r"(?:coloca|colocame|pon|ponme|acomoda|acomodame|ubica|ubicame|mueve|manda|lleva|deja|organiza|"
    r"posiciona|posicioname|situa|situame|alinea|tira|pasa|"
    # Infinitivos: «Mover WhatsApp a la izquierda del monitor 2» iba a la IA (2026-11-27).
    r"colocar|poner|acomodar|ubicar|mover|mandar|llevar|dejar|posicionar|situar|alinear|pasar)\s+"
    r"(?P<cuerpo>.+?)(?:\s+" + _DONDE_MONITOR.replace("?P<tv>", "?P<tv2>").replace("?P<num>", "?P<num2>")
    + r")?$"
)
_DIVIDIR = re.compile(
    r"^(?:divide|dividi|parte|reparte|comparte)\s+(?:el\s+|la\s+)?(?:(?P<tv>" + _PANTALLA_TV
    + r")|(?:monitor|pantalla)(?:\s+(?:numero\s+)?(?P<num>" + _NUM_MONITOR.strip("()") + r"))?)\s+entre\s+"
    r"(?P<a>.+?)\s+y\s+(?P<b>.+)$"
)


def detectar_acomodar_ventanas(texto: str) -> tuple[str, dict[str, object]] | None:
    """«en el monitor 2 coloca Jarvis a la izquierda y Claude a la derecha», «pon Brave a la
    derecha», «divide el monitor 2 entre Jarvis y Claude» → acomodar ventanas."""
    consulta = _normalizar_consulta(texto)

    def monitor(tv, num) -> dict[str, object]:
        if tv:
            return {"screen_name": "tv"}
        return {"monitor": _numero_monitor(num)} if num else {}

    if (match := _DIVIDIR.fullmatch(consulta)) is not None:
        ventanas = [{"app": re.sub(r"^a\s+", "", match.group("a").strip()), "position": "left"},
                    {"app": re.sub(r"^a\s+", "", match.group("b").strip()), "position": "right"}]
        return "arrange_windows", {"windows": ventanas, **monitor(match.group("tv"), match.group("num"))}
    match = _ACOMODAR.fullmatch(consulta)
    if match is None:
        return None
    cuerpo = match.group("cuerpo")
    # «mueve Jarvis al monitor 2 a la izquierda»: el monitor en el medio (2026-11-16).
    medio = re.search(r"\s+(?:al|a\s+la|en\s+el|en\s+la)\s+(?:monitor|pantalla)\s+(?:numero\s+)?"
                      + _NUM_MONITOR + r"(?=\s)", cuerpo)
    numero_medio = None
    if medio is not None:
        numero_medio = medio.group(1)
        cuerpo = (cuerpo[:medio.start()] + cuerpo[medio.end():]).strip()
    ventanas = []
    for parte in re.split(r"\s*,\s*|\s+y\s+", cuerpo):
        item = _ITEM_ACOMODAR.fullmatch(parte.strip())
        if item is None:
            return None  # una parte no dice dónde va: no es esta orden
        app = re.sub(r"^a\s+", "", item.group("app").strip())  # «coloca a Claude…»
        if _ENCADENADA.search(app):
            return None
        if not app or re.fullmatch(r"(?:el\s+|la\s+)?(?:monitor|pantalla|escritorio|volumen|video|peli|pelicula|serie|camara)(?:\s+.*)?", app):
            return None
        ventanas.append({"app": app, "position": _POSICION_DICHA[item.group("pos")]})
    donde = monitor(match.group("tv1") or match.group("tv2"),
                    match.group("num1") or match.group("num2") or numero_medio)
    return "arrange_windows", {"windows": ventanas, **donde}


def detectar_mover_ventana(texto: str) -> tuple[str, dict[str, object]] | None:
    """«manda Brave a la TV», «pon Discord en el monitor 2», «trae todo al monitor 1»."""
    match = _MOVER_VENTANA.fullmatch(_normalizar_consulta(texto))
    if match is None:
        return None
    app = re.sub(r"^(?:ventanas?\s+(?:de\s+)?|a\s+)", "", match.group("app")).strip()
    if _ENCADENADA.search(app):
        return None
    if not app or re.fullmatch(r"(?:el\s+|la\s+)?(?:monitor|pantalla|escritorio)(?:\s+.*)?", app):
        return None
    # «mueve Brave del monitor 2 al monitor 3» (2026-11-26): solo la ventana que está en el 2.
    origen: dict[str, object] = {}
    if (de := _DESDE_MONITOR.fullmatch(app)) is not None:
        app = de.group("app").strip()
        origen = {"from_monitor": _numero_monitor(de.group("n"))}
        if app in _NAVEGADOR:
            app = "brave"
    import jarvis_pestanas

    # «mueve la pestaña número 3 al monitor 2» (2026-11-24): la pestaña sola, no la ventana de Brave.
    pestana = jarvis_pestanas.pestana_a_mover(app)
    if pestana is not None:
        donde = {"screen_name": "tv"} if match.group("tv") else {"monitor": _numero_monitor(match.group(3))}
        return "browser_tab", {**pestana, **donde}
    if re.fullmatch(r"(?:el\s+|la\s+)?(?:sonido|audio|musica|volumen|salida(?:\s+de\s+(?:audio|sonido))?"
                    r"|mouse|raton|puntero|cursor)", app):
        return None  # «poné el sonido en la tele» es la salida de audio; «el mouse», el puntero: no son ventanas
    if match.group("tv"):
        return "move_window", {"app": app, "screen_name": "tv", **origen}
    return "move_window", {"app": app, "monitor": _numero_monitor(match.group(3)), **origen}


_DESDE_MONITOR = re.compile(
    r"^(?P<app>.+?)\s+(?:del|de\s+la|que\s+esta\s+en\s+el|que\s+esta\s+en\s+la)\s+(?:monitor|pantalla)\s+"
    r"(?:numero\s+)?(?P<n>\d|uno|dos|tres|cuatro)$"
)


# «… en el monitor 1» (2026-12-02: «Vuelven a página atrás en el monitor 1», 13 s en la IA).
_DONDE_NAVEGADOR = (r"(?:\s+(?:en|de)\s+(?:brave|el\s+navegador))?"
                    r"(?:\s+(?:en\s+el|en\s+la|del|de\s+la)\s+(?:monitor|pantalla)\s+(?:numero\s+)?"
                    r"(?P<n>\d|uno|dos|tres|cuatro))?")
_HISTORIAL = {
    "back": re.compile(
        r"^(?:(?:vuelve|vuelven|vuelva|volver|regresa|regresar|ve|ir|anda|vamos)\s+(?:a\s+(?:la\s+)?|para\s+|hacia\s+|una\s+)?"
        r"(?:pagina\s+)?"
        r"(?:atras|anterior)(?:\s+en\s+la\s+pagina)?|(?:pagina|web)\s+anterior|atras)" + _DONDE_NAVEGADOR + r"$"),
    "forward": re.compile(
        r"^(?:(?:ve|ir|anda|avanza|avanzar|vamos)\s+(?:a\s+la\s+|una\s+)?(?:pagina\s+)?(?:adelante|siguiente)|"
        r"(?:pagina|web)\s+siguiente)" + _DONDE_NAVEGADOR + r"$"),
    "reload": re.compile(
        r"^(?:(?:p?recarga|recargar|refresca|refrescar|actualiza|actualizar)\s+(?:la\s+|esta\s+)?"
        r"(?:pagina|pestana|web)|"
        # «Recarga la pantalla», «Recargue el navegador» (2026-11-28, hasta 10 s en la IA). Sin
        # «actualiza»: «actualiza el navegador» es instalar la versión nueva (winget).
        r"(?:p?recarga|recargue|recargo|recargar|refresca|refresque|refresco|refrescar)\s+"
        r"(?:(?:la|esta|el)\s+)?(?:pagina|pestana|web|pantalla|navegador|brave)|"
        r"recarga|refresca|(?:(?:pulsa|aprieta|presiona|dale)\s+(?:a\s+)?)?f5)"
        + _DONDE_NAVEGADOR + r"$"),
}
# Verbos inequívocos: «muestra», «ve a» o «agranda» se confundían con otras órdenes
# («muestra la hora», «ve a youtube.com», «agranda la letra»).
_VERBO_VENTANA = {
    "window_minimize": r"minimiza|minimizar|minimizame|esconde",
    # «agranda» / «amplía»: Whisper a veces oye «minimiza» cuando se dice «maximiza» (2026-11-14);
    # estas suenan muy distinto. «agranda la letra» no cuenta (``_VENTANA_EXCLUIDAS``).
    "window_maximize": r"maximiza|maximizar|maximizame|agranda|agrandame|agrandar|amplia|ampliame|ampliar",
    "window_restore": r"restaura|restaurar|desminimiza",
    "window_focus": r"enfoca|enfocar",
}
_VENTANA = re.compile(
    r"^(?P<verbo>" + "|".join(_VERBO_VENTANA.values()) + r")\s+(?:(?:la|el|las|los)\s+)?"
    r"(?:ventanas?\s+(?:de\s+(?:la\s+|el\s+)?|del\s+)?)?(?P<app>.+?)(?:\s+(?:al\s+frente|adelante))?$"
)
# «cierra el navegador del monitor 3», «minimiza Discord en el monitor 2» (2026-11-24: la IA minimizó Brave).
_VERBO_CERRAR = r"cierra|cerra|cerrar"
_VENTANA_EN_MONITOR = re.compile(
    r"^(?P<verbo>" + "|".join([_VERBO_CERRAR, *_VERBO_VENTANA.values()]) + r")\s+(?:(?:la|el|las|los)\s+)?"
    r"(?:ventanas?\s+(?:de\s+(?:la\s+|el\s+)?|del\s+)?)?(?P<app>.+?)\s+"
    r"(?:del|de\s+la|en\s+el|en\s+la|que\s+esta\s+en\s+el)\s+(?:monitor|pantalla)\s+(?:numero\s+)?"
    r"(?P<n>\d|uno|dos|tres|cuatro)$"
)
_CAMBIA_A_VENTANA = re.compile(
    r"^(?:cambia|cambiate|pasa|pasate|ve|ir|vamos)\s+a\s+la\s+ventana\s+(?:de\s+(?:la\s+|el\s+)?|del\s+)?(?P<app>.+)$"
)
_AL_FRENTE = re.compile(
    # «traer»/«poner»: «Traer WhatsApp al frente» iba a la IA, que tardó 20 s (2026-11-27).
    r"^(?:trae|traeme|traer|pon|ponme|poner)\s+(?:(?:la|el)\s+)?(?:ventana\s+(?:de\s+(?:la\s+|el\s+)?|del\s+)?)?"
    r"(?P<app>.+?)\s+(?:al\s+frente|adelante|encima|en\s+primer\s+plano)$"
)
# «Trae al frente a Claude Code» (2026-12-15, fue a la IA: 10 s): el «al frente» antes de la app.
_AL_FRENTE_ANTES = re.compile(
    r"^(?:trae|traeme|traer|pon|ponme|poner)\s+(?:al\s+frente|adelante|en\s+primer\s+plano)\s+"
    r"(?:(?:a\s+)?(?:la|el)\s+)?(?:ventana\s+(?:de\s+(?:la\s+|el\s+)?|del\s+)?)?(?P<app>.+?)$"
)
# Traer al frente sí vale para el navegador (no tiene frase propia para eso): «pon Brave al frente»
# iba a la IA, que hizo tres pasos (2026-11-16).
_NAVEGADOR = {"brave", "navegador", "el navegador"}
# Brave ya tiene sus frases («minimiza Brave») y «minimiza la ventana» es la de Jarvis. «Jarvis» sí
# pasa (desde 2026-11-14): «maximiza Jarvis» iba a la IA, que no sabía qué hacer.
_VENTANA_EXCLUIDAS = {"letra", "la letra", "las letras", "el texto", "la fuente", "el zoom", "la imagen",
                      "la foto", "el video", "brave", "navegador", "app", "aplicacion", "ventana", "la ventana",
                      "esta ventana", "pantalla", "musica", "cancion", "video", "volumen"}


# «… y luego …», «… y después …», «… y muévelo…»: otra orden pegada, no parte del nombre del programa.
_ENCADENADA = re.compile(
    r"\b(?:luego|despues|tambien|entonces)\b|\sy\s+(?:mueve\w*|pon\w*|manda\w*|lleva\w*|pasa\w*|"
    r"minimiza\w*|maximiza\w*|restaura\w*|cierra\w*|abre\w*|trae\w*|muestra\w*|mostra\w*|sube\w*|baja\w*|apaga\w*|prende\w*|"
    r"activa\w*|desactiva\w*|silencia\w*|pausa\w*|reanuda\w*|busca\w*)"
)
_EN_GRANDE = re.compile(r"^(?:pon|pone|ponme|deja|dejame)\s+(?:(?:la|el)\s+)?(?:ventana\s+(?:de\s+)?)?"
                        r"(?P<app>.+?)\s+(?:en\s+grande|grande|maximizad[oa])$")


def detectar_comando_ventanas(texto: str) -> tuple[str, dict[str, object]] | None:
    """«página anterior», «recarga la página», «F5», «minimiza Discord», «maximiza Spotify»,
    «trae el explorador al frente», «muestra el escritorio» (= minimizar todo)."""
    consulta = _normalizar_consulta(texto)
    # Whisper parte el verbo: «minimiza Claude» → «Mini Mesa Claude».
    consulta = re.sub(r"^mini\s*m[ie][sz]{1,2}a\b", "minimiza", consulta)
    consulta = re.sub(r"^maxi\s*m[ie][sz]{1,2}a\b", "maximiza", consulta)
    for accion, patron in _HISTORIAL.items():
        if (match := patron.fullmatch(consulta)) is not None:
            if match.group("n"):
                return "browser_history", {"action": accion, "monitor": _numero_monitor(match.group("n"))}
            return "browser_history", {"action": accion}
    if (match := _VENTANA_EN_MONITOR.fullmatch(consulta)) is not None:
        app = match.group("app").strip()
        if app in _NAVEGADOR:
            app = "brave"
        if app and not _ENCADENADA.search(app) and app not in ("monitor", "pantalla", "escritorio"):
            verbo = match.group("verbo")
            accion = "window_close" if re.fullmatch(_VERBO_CERRAR, verbo) else next(
                a for a, patron in _VERBO_VENTANA.items() if re.fullmatch(patron, verbo))
            return "window_control", {"app": app, "action": accion, "monitor": _numero_monitor(match.group("n"))}
    if consulta in ("muestra el escritorio", "mostrar el escritorio", "minimiza todo",
                    "minimiza todas las ventanas", "ver el escritorio"):
        return "window_control", {"app": "todo", "action": "window_minimize"}
    if (match := _AL_FRENTE.fullmatch(consulta) or _AL_FRENTE_ANTES.fullmatch(consulta)
            or _CAMBIA_A_VENTANA.fullmatch(consulta)) is not None:
        app = re.sub(r"^a\s+", "", match.group("app").strip())  # «trae a Jarvis…»
        if app in _NAVEGADOR:
            return "window_control", {"app": "brave", "action": "window_focus"}
        if app and app not in _VENTANA_EXCLUIDAS:
            return "window_control", {"app": app, "action": "window_focus"}
        return None
    if (match := _EN_GRANDE.fullmatch(consulta)) is not None:
        app = re.sub(r"^a\s+", "", match.group("app").strip())  # «trae a Jarvis…»
        if app and app not in _VENTANA_EXCLUIDAS and not _ENCADENADA.search(app):
            return "window_control", {"app": app, "action": "window_maximize"}
        return None
    match = _VENTANA.fullmatch(consulta)
    if match is None:
        return None
    app = re.sub(r"^a\s+", "", match.group("app").strip())
    if not app or app in _VENTANA_EXCLUIDAS or app.startswith(("el monitor", "la pantalla", "el escritorio")):
        return None
    if _ENCADENADA.search(app):
        return None  # «minimiza Jarvis y luego muévelo al monitor 2»: son dos órdenes, no un programa
    verbo = match.group("verbo")
    accion = next(a for a, patron in _VERBO_VENTANA.items() if re.fullmatch(patron, verbo))
    return "window_control", {"app": app, "action": accion}


def detectar_comando_monitores(texto: str) -> tuple[str, dict[str, object]] | None:
    """«desactiva el monitor 3», «extiende el monitor 3», «duplica los monitores 1 y 3»,
    «arregla el escalado del monitor 3»."""
    consulta = _normalizar_consulta(texto)
    if (match := _FIX_ESCALADO.fullmatch(consulta)) is not None:
        return "fix_display_scaling", (
            {"monitor": _numero_monitor(match.group(1))} if match.group(1) else {}
        )
    for patron in _PRIMARY_MONITOR:
        if (match := patron.fullmatch(consulta)) is not None:
            return "configure_display", {
                "action": "set_primary",
                "monitor": _numero_monitor(match.group(1)),
            }
    if (match := _DISABLE_MONITOR.fullmatch(consulta)) is not None:
        return "configure_display", {"action": "disable", "monitor": _numero_monitor(match.group(1))}
    if (match := _EXTEND_MONITOR.fullmatch(consulta)) is not None:
        return "configure_display", {"action": "extend", "monitor": _numero_monitor(match.group(1))}
    if (acomodo := detectar_acomodar_ventanas(texto)) is not None:
        return acomodo
    if (movimiento := detectar_mover_ventana(texto)) is not None:
        return movimiento
    if (match := _DUPLICATE_MONITORS.fullmatch(consulta)) is not None:
        return "configure_display", {
            "action": "duplicate",
            "monitor": _numero_monitor(match.group(1)),
            "second_monitor": _numero_monitor(match.group(2)),
        }
    return None


_EQUIPO = (
    r"(?:el\s+|la\s+|mi\s+|este\s+|esta\s+)?"
    r"(?:equipo|pc|ordenador|computadora|computador|compu|maquina|sistema|windows)"
)
_ACCIONES_ENERGIA_DIRECTAS = (
    (
        re.compile(r"^(?:apaga|apagar|apagame|apagues)\s+" + _EQUIPO + r"(?:\s+ahora)?$"),
        "power_control",
        {"action": "shutdown"},
    ),
    (
        re.compile(
            r"^(?:reinicia|reiniciar|reiniciame|reinicies|resetea|resetear)\s+"
            + _EQUIPO + r"(?:\s+ahora)?$"
        ),
        "power_control",
        {"action": "restart"},
    ),
    (
        re.compile(
            r"^(?:(?:suspende|suspender|suspendeme|duerme|dormir)\s+" + _EQUIPO
            + r"|(?:pon|poner|manda|mandar|deja|dejar)\s+" + _EQUIPO
            + r"\s+(?:en|a)\s+(?:suspension|suspender|reposo|modo\s+(?:suspension|reposo)))$"
        ),
        "power_control",
        {"action": "sleep"},
    ),
    (
        re.compile(
            r"^(?:(?:bloquea|bloquear|bloqueame)\s+(?:" + _EQUIPO
            + r"|(?:la\s+)?(?:sesion|pantalla))"
            + r"|(?:bloqueo|bloqueo\s+de)\s+(?:la\s+)?(?:sesion|pantalla))$"
        ),
        "lock_computer",
        {},
    ),
    (
        re.compile(
            r"^(?:cancela|cancelar|anula|anular|deten|detener|para|parar|aborta|abortar)\s+"
            r"(?:el\s+)?(?:apagado|reinicio)(?:\s+(?:del?\s+)?" + _EQUIPO + r")?$"
            r"|^no\s+(?:lo\s+)?(?:apagues|reinicies)(?:\s+" + _EQUIPO + r")?$"
        ),
        "cancel_power_action",
        {},
    ),
)


def detectar_comando_energia(texto: str) -> tuple[str, dict[str, object]] | None:
    """«apaga el equipo», «reinicia la pc», «suspende el equipo», «bloquea la pc»,
    «cancela el apagado». Solo frases completas, para no confundir «apaga el
    monitor 3» con apagar el equipo."""
    consulta = _normalizar_consulta(texto)
    for patron, herramienta, argumentos in _ACCIONES_ENERGIA_DIRECTAS:
        if patron.fullmatch(consulta):
            return herramienta, dict(argumentos)
    return None


_VERBOS_ENERGIA = {
    "shutdown": r"apaga|apagalo|apagala|apagar|apagarlo",
    "restart": r"reinicia|reinicialo|reiniciala|reiniciar|reiniciarlo",
    "sleep": r"suspende|suspendelo|suspendela|suspender|suspenderlo",
}


def detectar_decision_monitores(texto: str) -> bool | None:
    """Respuesta por voz a «¿Mantener esta configuración de pantallas?».

    Además del «sí»/«no» de siempre acepta «mantener», «mantenla», «déjala así»,
    «revierte» o «vuelve atrás».
    """
    frase = " ".join(re.findall(r"[a-z0-9]+", _normalizar_consulta(texto)))
    if re.fullmatch(
        r"(?:si\s+)?(?:mantener|mantenla|mantenlo|mantenerla|manten(?:la|lo)?|"
        r"dejala(?:\s+asi)?|dejalo(?:\s+asi)?|asi\s+esta\s+bien|esta\s+bien|perfecto)"
        r"(?:\s+(?:la\s+)?configuracion)?(?:\s+por\s+favor)?",
        frase,
    ):
        return True
    if re.fullmatch(
        r"(?:no\s+)?(?:revierte|revertir|revertila|revertilo|deshaz|deshazlo|"
        r"vuelve\s+(?:atras|como\s+estaba)|como\s+estaba)(?:\s+.*)?",
        frase,
    ):
        return False
    return detectar_decision_energia(texto, "")


# 2026-12-24: el botón dice «AUTORIZAR» y decirlo no valía. Y un «sí» suelto, sin nada alrededor, Whisper lo escribe
# «Sil», «Cid», «Sip»; «sí, autorizar» le sale «sí, autorizado», «sí, autodiza» (medido con cuatro voces y ventilador).
_SI_GENERAL = re.compile(
    r"(?:y\s+)?(?:si\s+){0,3}(?:"
    r"si|sip|sii+|sil|cid|sid|"
    r"si\s+(?:senor|claro|jarvis)|si\s+auto\w*|"
    r"auto(?:riz|rit|ris)\w*|acepto|aceptar|aceptado|apruebo|aprobar|aprobado|confirmar|confirma|"
    r"permitir|permito|permitilo|permitelo|hacerlo|liberar\s+espacio"
    r")(?:\s+(?:la\s+accion|esta\s+accion|esa\s+accion|si))?(?:\s+(?:ya|ahora))?(?:\s+jarvis)?(?:\s+por\s+favor)?"
)


def detectar_si_general(texto: str) -> bool | None:
    """«Autorizar», «sí, autorizo», «acepto», «sí, Jarvis»…: el sí de cualquier confirmación, con la frase entera.
    Solo dice True o None: el «no» lo deciden antes los otros detectores."""
    frase = " ".join(re.findall(r"[a-z0-9]+", _normalizar_consulta(texto)))
    return True if _SI_GENERAL.fullmatch(frase) else None


def detectar_decision_energia(texto: str, accion: str) -> bool | None:
    """Respuesta por voz a «¿Apago/Reinicio/Suspendo el equipo?».

    Acepta «sí», «confirmo», «adelante», «hazlo» o el verbo de la acción pedida
    («apágalo» si se preguntó por apagar; «reinícialo» no aprueba un apagado).
    Cualquier respuesta que empiece por «no», «cancela» o «mejor no» rechaza.
    """
    frase = " ".join(re.findall(r"[a-z0-9]+", _normalizar_consulta(texto)))
    if not frase:
        return None
    if re.fullmatch(
        r"(?:mejor\s+)?(?:no|nop|cancela|cancelar|cancelalo|deja|dejalo|para|espera|olvidalo)"
        r"(?:\s+.*)?",
        frase,
    ):
        return False
    verbos = _VERBOS_ENERGIA.get(accion)
    nucleo = r"si|confirmo|confirmado|adelante|hazlo|dale|de\s+acuerdo|ok|okay|vale"
    if verbos:
        nucleo += "|" + verbos
    if re.fullmatch(
        r"(?:si\s+)?(?:" + nucleo + r")"
        r"(?:\s+(?:" + (verbos or "si") + r"))?"
        r"(?:\s+(?:el\s+|la\s+)?(?:equipo|pc|ordenador|computadora))?"
        r"(?:\s+(?:ya|ahora))?(?:\s+por\s+favor)?",
        frase,
    ):
        return True
    return None


_ESCUCHA = (
    r"(?:la\s+)?(?:palabra\s+(?:de\s+)?(?:activacion|clave)|escucha(?:\s+continua)?"
    r"|activacion\s+por\s+voz|hey\s+jarvis|oye\s+jarvis)"
)
_ESCUCHA_ON = re.compile(
    r"^(?:activa|activar|enciende|encender|habilita|habilitar|reactiva|reactivar)\s+"
    + _ESCUCHA + r"$|^(?:escuchame|escucha)\s+(?:siempre|todo\s+el\s+tiempo)$"
)
_ESCUCHA_OFF = re.compile(
    r"^(?:desactiva|desactivar|apaga|apagar|deshabilita|deshabilitar|quita|quitar)\s+"
    + _ESCUCHA + r"$|^(?:deja|dejar)\s+de\s+escuchar(?:me)?(?:\s+siempre)?$"
)


def detectar_comando_escucha(texto: str) -> bool | None:
    """«activa la palabra de activación» → True; «deja de escucharme» → False."""
    consulta = _normalizar_consulta(texto)
    if _ESCUCHA_ON.fullmatch(consulta):
        return True
    if _ESCUCHA_OFF.fullmatch(consulta):
        return False
    return None


# --- Escucha continua [2026-11-16] ---------------------------------------------

# «escucha continua», «escucha activa», «modo de escucha permanente», «escucha siempre activa»…
_CONTINUA = (r"(?:(?:el\s+)?modo\s+(?:de\s+)?)?(?:la\s+)?escucha\s+"
             r"(?:continua|continuada|activa|permanente|constante|siempre(?:\s+activa)?|todo\s+el\s+tiempo)")
_SIEMPRE = r"(?:siempre|todo\s+el\s+tiempo|todo\s+el\s+rato|en\s+todo\s+momento|sin\s+parar|constantemente)"
_CONTINUA_ON = re.compile(
    r"^(?:(?:quiero|necesito)\s+que\s+)?(?:me\s+)?(?:activa|activar|actives|actives|enciende|encender|"
    r"prende|prender|habilita|habilitar|pon|poner|pone|pasa\s+a|cambia\s+a|usa|usar)\s+(?:la\s+|el\s+)?"
    + _CONTINUA + r"$"
    r"|^(?:(?:quiero|necesito)\s+que\s+)?(?:escuchame|escucha|escuchame|me\s+escuches|escuchar(?:me)?)\s+"
    + _SIEMPRE + r"$"
)
_CONTINUA_OFF = re.compile(
    r"^(?:desactiva|desactivar|apaga|apagar|deshabilita|deshabilitar|quita|quitar|saca|sacar)\s+"
    r"(?:la\s+|el\s+)?" + _CONTINUA + r"$"
    r"|^(?:deja|dejar)\s+de\s+escuchar(?:me)?\s+" + _SIEMPRE + r"$"
    r"|^(?:vuelve|volve|volver)\s+a\s+(?:usar\s+)?(?:la\s+palabra\s+de\s+activacion|hey\s+jarvis)$"
    r"|^(?:usa|usar)\s+(?:la\s+palabra\s+de\s+activacion|hey\s+jarvis)$"
)
_SALUDO_JARVIS = re.compile(r"^(?:(?:hey|oye|ey|ok)\s+)?(?:jarvis\s+)?(?:por\s+favor\s+)?|\s+(?:por\s+favor|jarvis)$")


def detectar_modo_continuo(texto: str) -> bool | None:
    """«activa la escucha continua/activa» / «escúchame siempre» → True;
    «desactiva la escucha continua» / «vuelve a usar Hey Jarvis» → False."""
    normalizada = _normalizar_consulta(texto)
    for consulta in (normalizada, _SALUDO_JARVIS.sub("", normalizada).strip()):
        if _CONTINUA_ON.fullmatch(consulta):
            return True
        if _CONTINUA_OFF.fullmatch(consulta):
            return False
    return None


# --- Gestos con la mano [2026-11-16] ------------------------------------------------

_GESTOS = (r"(?:(?:los|el|la)\s+)?(?:gestos(?:\s+(?:con|de)\s+la\s+mano)?|modo\s+(?:de\s+)?gestos|"
           r"control\s+(?:por|con)\s+gestos|camara\s+de\s+(?:los\s+)?gestos)")
_GESTOS_ON = re.compile(r"^(?:activa|activar|enciende|encender|prende|prender|habilita|habilitar|pon|usa|usar)\s+"
                        + _GESTOS + r"$")
_GESTOS_OFF = re.compile(r"^(?:desactiva|desactivar|apaga|apagar|deshabilita|deshabilitar|quita|quitar|para)\s+"
                         + _GESTOS + r"$")
_GESTOS_VISTA = re.compile(
    r"^(?:muestrame|muestra|mostrame|abre|ensename|quiero\s+ver)\s+(?:la\s+)?(?:camara|vista\s+de\s+(?:la\s+)?camara)"
    r"(?:\s+de\s+(?:los\s+)?gestos)?$"
)


_GESTOS_MONITOR = re.compile(
    r"^(?:(?:pon|usa|lleva|manda|cambia|pasa)\s+(?:el\s+)?puntero\s+(?:de\s+(?:los\s+)?gestos\s+)?(?:al|en\s+el|a\s+el|de|del)"
    r"|(?:el\s+)?puntero(?:\s+de\s+(?:los\s+)?gestos)?(?:\s+(?:en\s+el|al|de|del))?"
    r"|(?:usa|pon)\s+(?:los\s+)?gestos\s+en\s+el)\s+(?:monitor|pantalla)\s+" + _NUM_MONITOR + r"$"
)


def detectar_comando_gestos(texto: str) -> str | int | None:
    """«activa los gestos» → "on"; «desactiva los gestos» → "off"; «muéstrame la cámara» → "vista";
    «puntero en el monitor 3» → 3 (el monitor que recorre el puntero con la mano)."""
    consulta = re.sub(r"^(?:(?:hey|oye)\s+)?jarvis\s+", "", _normalizar_consulta(texto))
    if (m := _GESTOS_MONITOR.fullmatch(consulta)) is not None:
        return _numero_monitor(m.group(1))
    if _GESTOS_ON.fullmatch(consulta):
        return "on"
    if _GESTOS_OFF.fullmatch(consulta):
        return "off"
    if _GESTOS_VISTA.fullmatch(consulta):
        return "vista"
    return None


# --- Navegar por las secciones de la app por voz [2026-11-16] -------------------------

SECCIONES = {
    "inicio": ("inicio", "home", "panel", "panel principal", "pantalla principal", "principal", "resumen",
               "pagina principal", "tablero"),
    "chat": ("chat", "conversacion", "la conversacion", "mensajes", "charla"),
    "rutinas": ("rutinas", "rutina", "automatizaciones", "tareas programadas"),
    "juegos": ("juegos", "biblioteca de juegos", "mis juegos"),
    "habitacion": ("habitacion", "mi habitacion", "la habitacion", "habitacion 3d", "aura", "aura 3d", "el cuarto en 3d"),
    "luces": ("luces", "focos", "mis luces", "las luces de la casa"),
    "enchufes": ("enchufes", "tomacorrientes", "mis enchufes", "los enchufes"),
    "energia": ("energia", "la energia", "consumo", "el consumo", "mi consumo", "consumo de energia", "consumo electrico",
                "consumo de la casa", "gasto de luz"),
    "tele": ("tele", "television", "televisor", "tv", "control de la tele", "control remoto"),
    "camaras": ("camaras", "camara", "camaras de seguridad", "seguridad", "sentinel"),
    "sonido": ("sonido", "ecualizador", "ecualizacion", "equalizer", "equalizer apo"),
    "ajustes": ("ajustes", "configuracion", "opciones", "preferencias", "settings"),
    "sistema": ("sistema", "salud de la pc", "estado de la pc", "doctor", "ajustes de windows"),
    "programas": ("programas", "actualizaciones", "aplicaciones", "programas de inicio"),
    "mensajeria": ("correo", "correos", "bandeja", "mensajeria", "agenda", "calendario", "correo y calendario"),
    "tareas": ("tareas", "tareas grabadas", "grabaciones", "portapapeles"),
    "discos": ("discos", "mis discos", "espacio en disco", "espacio en los discos", "espacio de los discos", "uso de los discos"),
    "red": ("red", "la red", "red de casa", "home lab", "homelab", "aparatos de la red"),
    "comandos": ("comandos", "lista de comandos", "comandos de voz", "ayuda", "guia de comandos"),
}
_NOMBRE_SECCION = {nombre: clave for clave, nombres in SECCIONES.items() for nombre in nombres}
_SECCION_RE = "|".join(sorted(map(re.escape, _NOMBRE_SECCION), key=len, reverse=True))
_NAVEGAR = re.compile(
    r"^(?:(?:hey|oye|ey|ok)\s+)?(?:jarvis\s+)?(?:por\s+favor\s+)?"
    r"(?:(?:ve|ir|anda|vamos|vuelve|volve|volver|regresa|pasa|cambia|salta|llevame|lleva|muestrame|muestra|"
    r"mostrame|ensename|abre|abri|abrime|entra|entrar)\s+(?:a\s+|al\s+|en\s+)?)?"
    r"(?:(?:la|el|los|las|mi|mis)\s+)?(?:(?:pagina|seccion|pestana|parte|vista|menu)\s+(?:de\s+|del\s+)?"
    r"(?:(?:la|el|los|las)\s+)?)?(?P<seccion>" + _SECCION_RE + r")(?:\s+(?:de\s+)?jarvis)?$"
)


def detectar_navegacion(texto: str) -> str | None:
    """«Jarvis rutinas», «ve a ajustes», «muéstrame la tele», «vuelve al inicio» → la sección
    («inicio», «chat», «rutinas», «juegos», «luces», «tele», «ajustes» o «comandos»), o None."""
    match = _NAVEGAR.fullmatch(_normalizar_consulta(texto))
    return _NOMBRE_SECCION[match.group("seccion")] if match else None


# Lo que Whisper «oye» en el ruido o en un silencio (aprendido de subtítulos de vídeos).
# 2026-12-04: «amara» (de «Amara.org») como palabra suelta; antes atrapaba «cámaras» y toda frase con
# cámaras se tiraba como ruido («quiero ver las cámaras» no hacía nada).
_ALUCINACIONES = re.compile(
    r"\bamara\b|subtitulos? (?:realizados|hechos|por)|suscribete|suscribanse|gracias por ver"
    r"|gracias por mirar|nos vemos en el proximo|hasta la proxima|dale like|\bwww\b|^musica$"
)
_MULETILLAS = {
    "eh", "ehm", "em", "mm", "mmm", "hm", "hmm", "ah", "aja", "uh", "oh", "ay", "bueno", "ok", "okay",
    "vale", "si", "no", "gracias", "chau", "hola", "dale", "ya", "a ver", "que", "jarvis", "hey jarvis",
    "oye", "listo", "claro", "bien", "jaja", "jajaja",
}
_CALLAR = re.compile(
    r"^(?:(?:hey|oye|ey)\s+)?(?:jarvis\s+)?(?:para|parate|basta|callate|silencio|detente|stop|"
    r"cancela|cancelalo|ya\s+esta|suficiente|deja\s+de\s+hablar|no\s+hables\s+mas)(?:\s+jarvis)?$"
)
_PREFIJO_JARVIS = re.compile(r"^\s*(?:(?:hey|oye|ey|ok)[\s,]+)?jarvis\b[\s,.:;!?]*", re.IGNORECASE)


# Palabras con las que una frase no termina: si la grabación acaba en una, fue una pausa
# a mitad de frase («… la selección argentina de» + «fútbol», 2026-11-16).
_FINALES_COLGADOS = {
    "de", "del", "la", "el", "los", "las", "lo", "en", "y", "e", "o", "u", "ni", "que", "a", "al",
    "con", "para", "por", "un", "una", "unos", "unas", "mi", "mis", "tu", "tus", "su", "sus", "como",
    "cuando", "donde", "cual", "sobre", "entre", "hasta", "desde", "sin", "pero", "si", "este", "esta",
    "ese", "esa", "muy", "mas", "menos", "hacia", "segun", "tras", "le", "les", "se", "me", "te",
}


def frase_incompleta(texto: str) -> bool:
    palabras = _normalizar_consulta(texto).split()
    return len(palabras) >= 2 and palabras[-1] in _FINALES_COLGADOS


CARACTERES_POR_SEGUNDO_VOZ = 50  # holgado: se habla ~15–25 por segundo de voz
CARACTERES_EXTRA = 40


def es_alucinacion(texto: str, segundos_voz: float | None = None) -> bool:
    """Texto que Whisper inventa sin voz real (2026-11-16: 0,4 s de un ruido → 456 caracteres:
    «Rápido Brave YouTube Discord Facebook Instagram Instagram Instagram…»).

    - Más texto del que cabe en la voz que hubo (con mucho margen).
    - Una misma palabra repetida 4 veces seguidas, o muy pocas palabras distintas en un texto largo.
    """
    palabras = _normalizar_consulta(texto).split()
    if segundos_voz is not None and len(texto) > CARACTERES_EXTRA + CARACTERES_POR_SEGUNDO_VOZ * segundos_voz:
        return True
    seguidas = 1
    for anterior, actual in zip(palabras, palabras[1:]):
        seguidas = seguidas + 1 if actual == anterior else 1
        if seguidas >= 4:
            return True
    return len(palabras) >= 12 and len(set(palabras)) / len(palabras) < 0.4


def frase_continua(texto: str, hablando: bool = False,
                   segundos_voz: float | None = None) -> tuple[str, str] | None:
    """Decide qué hacer con una frase de la escucha continua.

    ``("orden", texto)``: procesarla como una orden de voz (sin «Hey Jarvis» delante);
    ``("callar", "")``: «para», «cállate»… mientras Jarvis habla; None: ignorarla (ruido
    que Whisper convierte en «Gracias por ver» o en una lista de palabras repetidas, una
    muletilla, o charla mientras habla).
    """
    consulta = _normalizar_consulta(texto)
    if not consulta or _ALUCINACIONES.search(consulta) or es_alucinacion(texto, segundos_voz):
        return None
    if _CALLAR.fullmatch(consulta):
        return ("callar", "") if hablando else None
    if consulta in _MULETILLAS or re.sub(r"^(?:hey|oye|ey)\s+", "", consulta) in _MULETILLAS:
        return None
    if hablando and not _PREFIJO_JARVIS.match(texto):
        # Mientras habla solo cuenta lo dirigido a él: «Jarvis, …» o «para».
        return None
    orden = _PREFIJO_JARVIS.sub("", texto).strip(" ,.")
    if len(re.sub(r"[^a-záéíóúñü]", "", orden.casefold())) < 3:
        return None
    return ("orden", orden)


_CON_WINDOWS = (
    r"(?:con|al\s+(?:iniciar|arrancar|encender|prender)|junto\s+con)\s+"
    r"(?:windows|la\s+pc|el\s+pc|el\s+equipo|la\s+computadora|el\s+ordenador)"
)
_INICIO_WINDOWS = rf"(?:el\s+)?(?:inicio|arranque)(?:\s+automatico)?(?:\s+{_CON_WINDOWS}|\s+de\s+windows)"
_INICIO_ON = re.compile(
    rf"^(?:activa|activar|habilita|habilitar|enciende|encender|pon|poner)\s+{_INICIO_WINDOWS}$"
    rf"|^(?:iniciate|inicia|arranca|arrancate|abrete|ejecutate)\s+(?:siempre\s+)?{_CON_WINDOWS}$"
    rf"|^(?:quiero\s+)?que\s+(?:jarvis\s+)?(?:se\s+)?(?:inicie|arranque|abra)\s+(?:siempre\s+)?{_CON_WINDOWS}$"
)
_INICIO_OFF = re.compile(
    rf"^(?:desactiva|desactivar|deshabilita|deshabilitar|quita|quitar|apaga|apagar)\s+{_INICIO_WINDOWS}$"
    rf"|^no\s+(?:te\s+)?(?:inicies|arranques|abras|ejecutes)\s+(?:mas\s+)?{_CON_WINDOWS}$"
    rf"|^(?:quiero\s+)?que\s+(?:jarvis\s+)?no\s+(?:se\s+)?(?:inicie|arranque|abra)\s+(?:mas\s+)?{_CON_WINDOWS}$"
)


def detectar_comando_inicio_windows(texto: str) -> bool | None:
    """«inicia con Windows» → True; «desactiva el inicio con Windows» → False."""
    consulta = _normalizar_consulta(texto)
    if _INICIO_ON.fullmatch(consulta):
        return True
    if _INICIO_OFF.fullmatch(consulta):
        return False
    return None


_PIDE = r"(?:(?:me\s+)?(?:dices|decis|das|puedes\s+decir|podes\s+decir)\s+|dime\s+|decime\s+|sabes\s+)?"
_FECHA_HORA = (
    (re.compile(
        r"^" + _PIDE + r"(?:que\s+(?:dia|fecha)\s+y\s+(?:que\s+)?hora\s+es(?:\s+hoy)?"
        r"|la\s+fecha\s+y\s+(?:la\s+)?hora)$"
    ), "both"),
    (re.compile(
        r"^" + _PIDE + r"(?:que\s+hora\s+(?:es|tenemos|son)(?:\s+ahora)?|la\s+hora)$"
    ), "time"),
    (re.compile(
        r"^" + _PIDE + r"(?:(?:que|en\s+que|a\s+que)\s+(?:dia|fecha)\s+(?:es|estamos)(?:\s+hoy)?"
        r"|que\s+dia\s+de\s+la\s+semana\s+es(?:\s+hoy)?|la\s+fecha(?:\s+de\s+hoy)?)$"
    ), "date"),
)


def detectar_consulta_fecha_hora(texto: str) -> tuple[str, dict[str, object]] | None:
    """«¿qué hora es?», «¿qué día es hoy?», «dime la fecha y la hora»."""
    consulta = _normalizar_consulta(texto)
    for patron, que in _FECHA_HORA:
        if patron.fullmatch(consulta):
            return "get_current_datetime", {"what": que}
    return None


_BATERIA_AURICULARES = re.compile(
    r"^(?:(?:cuanta|que|cual\s+es\s+la|como\s+esta\s+la|como\s+anda\s+la|dime\s+la|decime\s+la)\s+)?"
    r"bateria\s+(?:(?:les\s+queda\s+a|tienen|tiene|queda\s+en|hay\s+en|del|de)\s+)?"
    r"(?:los\s+|mis\s+|el\s+)?(?:auriculares|cascos|audifonos|headset|g533)(?:\s+g533)?$"
    r"|^(?:cuanta|que)\s+bateria\s+(?:les\s+)?queda\s+(?:a\s+)?(?:los\s+|mis\s+)?"
    r"(?:auriculares|cascos|audifonos)$"
)


def detectar_consulta_bateria(texto: str) -> tuple[str, dict[str, object]] | None:
    """«¿cuánta batería tienen los auriculares?», «batería de los auriculares»."""
    if _BATERIA_AURICULARES.fullmatch(_normalizar_consulta(texto)):
        return "get_headset_battery", {}
    return None


def detectar_comando_multimedia(texto: str) -> tuple[str, dict[str, object]] | None:
    """«pausa la música», «siguiente canción», «¿qué está sonando?»,
    «pon el volumen de Spotify al 30», «silencia Discord» (ver jarvis_media)."""
    import jarvis_media

    return jarvis_media.detectar_comando(_normalizar_consulta(texto))


_NOMBRES_TEMA = {
    "cian": "cian", "celeste": "cian", "azul": "cian", "oscuro": "cian", "normal": "cian",
    "original": "cian", "por defecto": "cian",
    "mark": "mark", "rojo": "mark", "dorado": "mark", "rojo y dorado": "mark",
    "iron man": "mark", "ironman": "mark",
    "claro": "claro", "blanco": "claro",
    # 2026-11-23: tema futurista negro, azul y magenta.
    "nebula": "nebula", "futurista": "nebula", "neon": "nebula", "magenta": "nebula",
}
_TEMA = "(" + "|".join(sorted(map(re.escape, _NOMBRES_TEMA), key=len, reverse=True)) + ")"
_CAMBIA_TEMA = re.compile(
    r"^(?:cambia|cambiar|pon|poner|ponme|usa|usar|activa|activar|pasa|pasar|elige)\s+"
    r"(?:(?:el\s+)?(?:tema|modo|estilo|color(?:es)?)\s+(?:a\s+|al\s+|en\s+)?(?:(?:el\s+)?(?:tema|modo)\s+)?"
    r"|(?:a|al)\s+(?:(?:el\s+)?(?:tema|modo)\s+)?)" + _TEMA + r"$"
)


def detectar_comando_tema(texto: str) -> tuple[str, dict[str, object]] | None:
    """«cambia al tema rojo», «pon el modo claro», «usa el tema cian»."""
    if (match := _CAMBIA_TEMA.fullmatch(_normalizar_consulta(texto))) is not None:
        return "set_theme", {"theme": _NOMBRES_TEMA[match.group(1)]}
    return None


_COMPACTO_ON = re.compile(
    r"^(?:(?:activa|activar|pon|ponte|ponme|pasa|pasate|cambia|cambiate|usa)\s+(?:a(?:l)?\s+|en\s+)?)?"
    r"(?:el\s+)?modo\s+(?:compacto|mini|minimo|pequeno)$"
    r"|^(?:hazte|ponte)\s+(?:pequeno|chiquito|compacto)$"
)
_COMPACTO_OFF = re.compile(
    r"^(?:(?:quita|quitar|desactiva|desactivar|sal|salir)\s+(?:del?\s+)?(?:el\s+)?modo\s+(?:compacto|mini)"
    r"|(?:vuelve|volve|pasa|cambia)\s+(?:a(?:l)?\s+)?(?:la\s+)?(?:ventana|modo)\s+(?:completa|completo|normal|grande)"
    r"|(?:abre|muestra)\s+(?:la\s+)?ventana\s+(?:completa|grande))$"
)


def detectar_comando_compacto(texto: str) -> tuple[str, dict[str, object]] | None:
    """«modo compacto», «ponte en modo mini» / «vuelve a la ventana completa»."""
    consulta = _normalizar_consulta(texto)
    if _COMPACTO_ON.fullmatch(consulta):
        return "set_compact_mode", {"enabled": True}
    if _COMPACTO_OFF.fullmatch(consulta):
        return "set_compact_mode", {"enabled": False}
    return None


_WIDGET_JUEGOS = r"(?:el\s+)?widget\s+(?:de\s+)?(?:los\s+)?juegos(?:\s+(?:en|del)\s+(?:el\s+)?escritorio)?"
_WIDGET_JUEGOS_ON = re.compile(
    r"^(?:muestra|muestrame|abre|abreme|pon|ponme|activa|activar|saca|mostrar|abrir|poner|deja)\s+"
    + _WIDGET_JUEGOS + r"$"
)
_WIDGET_JUEGOS_OFF = re.compile(
    r"^(?:oculta|ocultar|ocultame|esconde|esconder|cierra|cerrar|quita|quitar|desactiva|desactivar)\s+"
    + _WIDGET_JUEGOS + r"$"
)


def detectar_comando_widget_juegos(texto: str) -> tuple[str, dict[str, object]] | None:
    """«mostrá el widget de juegos» / «ocultá el widget de juegos» (2026-11-23)."""
    consulta = _normalizar_consulta(texto)
    if _WIDGET_JUEGOS_OFF.fullmatch(consulta):
        return "games_widget", {"visible": False}
    if _WIDGET_JUEGOS_ON.fullmatch(consulta):
        return "games_widget", {"visible": True}
    return None


# «Cerrá WhatsApp», «cierra Discord y Spotify» (2026-11-24: iba a la IA, que a veces contestaba «no
# estaba abierto» sin intentarlo). Lo que no es un programa queda afuera: pestañas, ventanas, «esto»,
# pantalla completa, sesión, modos… (de eso se ocupan las otras órdenes o la IA).
_CERRAR_PROGRAMA = re.compile(
    r"^(?:cierra|cerrar|cierrame|cierre|termina|terminar|mata|matar|sal\s+de|salir\s+de)\s+"
    r"(?:(?:el|la|los|las)\s+)?(?:(?:programa|programas|app|aplicacion|aplicaciones)\s+(?:de\s+)?)?"
    r"(?P<nombre>[a-z0-9][a-z0-9 .+-]{1,40})$"
)
_NO_ES_PROGRAMA = re.compile(
    r"^(?:que|el\s+que|lo\s+que)\b|\b(?:en|dentro)\s+(?:de\s+)?(?:\d+|un|una|media)\b|"  # «el programa que más consume», «en 10 min»
    r"\b(?:pestana|pestanas|tab|tabs|ventana|ventanas|esto|eso|esta|esa|este|ese|todo|todas|todos|sesion|"
    r"pantalla|modo|chat|conversacion|jarvis|monitor|tele|televisor|puerta|ojos|boca|aviso|plan|mano|"
    r"menu|dialogo|carpeta|archivo|grabacion|video|juego|"
    # Sitios: son pestañas del navegador; cerrar el «programa» cerraría Brave entero.
    r"youtube|twitch|netflix|crunchyroll|kick|prime|disney|gmail|facebook|instagram|twitter|reddit)\b"
)


def detectar_cerrar_programa(texto: str) -> tuple[str, dict[str, object]] | None:
    """«cerrá WhatsApp» → close_program {"names": "whatsapp"}; «cerrá Discord y Spotify» → los dos."""
    m = _CERRAR_PROGRAMA.fullmatch(_normalizar_consulta(texto))
    if m is None:
        return None
    # Las comas se miran en la frase original: «cerrá Discord, Spotify y Steam» (la normalización las saca).
    por_comas = [_normalizar_consulta(t) for t in texto.split(",")]
    if len(por_comas) > 1 and por_comas[0] and (primera := _CERRAR_PROGRAMA.fullmatch(por_comas[0])) is not None:
        nombres = [n.strip() for t in (primera.group("nombre"), *por_comas[1:]) for n in re.split(r"(?:^|\s+)y\s+", t) if n.strip()]
    else:
        nombres = [n.strip() for n in re.split(r"\s+y\s+", m.group("nombre")) if n.strip()]
    if not nombres or len(nombres) > 4 or any(_NO_ES_PROGRAMA.search(n) or len(n.split()) > 3 for n in nombres):
        return None
    import jarvis_frases

    if any(jarvis_frases.tiene_otra_orden(n) for n in nombres):
        return None  # «cerrá Discord abrí Steam»: son dos órdenes
    return "close_program", {"names": ", ".join(nombres)}


_LIMPIEZA = re.compile(
    r"^(?:libera|liberar|liberame|haz|hace|hacer|haceme|limpia|limpiar|limpiame)\s+"
    r"(?:(?:un\s+poco\s+de\s+|algo\s+de\s+)?espacio(?:\s+(?:en|del)\s+(?:el\s+)?disco)?"
    r"|(?:una\s+)?limpieza(?:\s+(?:del|de)\s+(?:el\s+)?(?:disco|equipo|pc))?"
    r"|(?:el\s+|la\s+)?(?:disco|equipo|pc|compu|computadora))$"
)
_LIMPIEZA_SOLO = (
    (re.compile(r"^(?:vacia|vaciar|vaciame|limpia|limpiar)\s+(?:la\s+)?papelera(?:\s+de\s+reciclaje)?$"), "papelera"),
    (re.compile(r"^(?:borra|borrar|limpia|limpiar|elimina)\s+(?:los\s+)?(?:archivos\s+)?temporales$"), "temporales"),
    (re.compile(r"^(?:borra|borrar|limpia|limpiar)\s+(?:la\s+)?(?:cache|cach)\s+(?:de|del)\s+(?:brave|navegador)$"),
     "cache_brave"),
)


def detectar_comando_limpieza(texto: str) -> dict[str, object] | None:
    """«libera espacio», «haz una limpieza del disco», «vacía la papelera»… → {"solo": clave|None}."""
    consulta = _normalizar_consulta(texto)
    if _LIMPIEZA.fullmatch(consulta):
        return {"solo": None}
    for patron, clave in _LIMPIEZA_SOLO:
        if patron.fullmatch(consulta):
            return {"solo": clave}
    return None


_CAMBIA_VOZ = re.compile(
    r"^(?:cambia|cambiar|cambiame|pon|poner|ponme|usa|usar|elige|habla\s+con)\s+"
    r"(?:(?:tu|la|de)\s+)?voz\s+(?:a|por|de|en)?\s*(?:la\s+|el\s+)?(?:voz\s+)?(?:de\s+)?(?P<voz>.+)$"
    r"|^(?:habla|hablame)\s+(?:con\s+)?(?:la\s+)?voz\s+(?:de\s+)?(?P<voz2>.+)$"
)


def detectar_comando_voz(texto: str) -> tuple[str, dict[str, object]] | None:
    """«cambia tu voz a la argentina», «usa la voz de Daniela», «pon la voz sharvard mujer»."""
    import jarvis_voices

    match = _CAMBIA_VOZ.fullmatch(_normalizar_consulta(texto))
    if match is None:
        return None
    voz = jarvis_voices.buscar(match.group("voz") or match.group("voz2") or "")
    return ("set_voice", {"voice": voz.clave}) if voz is not None else None


_UNDERVOLT = r"(?:el\s+|mi\s+)?(?:w?[ua]nder\s?[vb]ol(?:t|d)?|perfil\s+de\s+la\s+(?:gpu|grafica|placa(?:\s+de\s+video)?))"
# «Aplica el underworld» (2026-12-26, jugando): con «aplica» no hay otra cosa que suene a «under…».
_APLICA_PARECIDO = re.compile(r"^(?:re)?apl?ica(?:r|me)?\s+(?:el\s+|en\s+|mi\s+)?w?h?[uao]nder\s?\w{2,8}$")
_APLICA_UNDERVOLT = re.compile(
    rf"^(?:aplica|aplicar|aplicame|pon|poner|carga|cargar|activa|activar|reaplica|reaplicar|restaura|restaurar)\s+"
    rf"{_UNDERVOLT}(?:\s+(?:de|a|en)\s+la\s+(?:gpu|grafica|placa(?:\s+de\s+video)?))?$"
)
_PLACA = r"(?:la\s+|mi\s+)?(?:placa(?:\s+de\s+video)?|tarjeta(?:\s+(?:de\s+video|grafica))?|grafica|gpu)"
_DE_FABRICA = r"(?:predeterminad[oa]s?|por\s+defecto|de\s+fabrica|originales?|normales?)"
# «Colocá los valores predeterminados de la placa de video», «quitá el undervolt» (2026-12-22).
_FABRICA_GPU = re.compile(
    rf"^(?:pon|poner|coloca|colocar|deja|dejar|vuelve|volver|restablece|restablecer|restaura|restaurar|resetea|resetear|"
    rf"carga|cargar|aplica|aplicar)\s+(?:a\s+)?(?:los\s+|la\s+|el\s+)?(?:valores|ajustes|configuracion|perfil)\s+{_DE_FABRICA}"
    rf"\s+(?:de|a|en)\s+{_PLACA}$"
    rf"|^(?:pon|poner|deja|dejar|vuelve|volver|resetea|resetear|restablece|restablecer|restaura|restaurar)\s+{_PLACA}"
    rf"(?:\s+(?:a|en|con))?\s+(?:(?:los\s+)?(?:valores|ajustes|configuracion)\s+)?{_DE_FABRICA}$"
    rf"|^(?:quita|quitar|saca|sacar|desactiva|desactivar|borra|borrar)\s+{_UNDERVOLT}"
    rf"(?:\s+(?:de|a|en)\s+{_PLACA})?$"
)
_ESTADO_UNDERVOLT = re.compile(
    rf"^(?:(?:esta|sigue)\s+(?:aplicado|puesto|activo|activado|cargado)\s+{_UNDERVOLT}"
    rf"|(?:como\s+esta|estado\s+de(?:l)?|revisa|revisar|comprueba|comprobar|verifica|verificar)\s+{_UNDERVOLT}"
    rf"|{_UNDERVOLT}\s+(?:esta|sigue)\s+(?:aplicado|puesto|activo|activado|cargado))$"
)


# «Aplicá solo la curva de ventiladores» (2026-12-26). Con «curva» o «perfil»: «los ventiladores» a secas son sus luces.
_CURVA = (r"(?:(?:solo|solamente|unicamente)\s+)?(?:la\s+|el\s+|mi\s+)?(?:(?:configuracion|perfil)\s+de\s+(?:la\s+)?)?"
          r"(?:curva|perfil)\s+(?:de\s+)?(?:los\s+|mis\s+)?(?:ventiladores|ventilador|ventilacion)"
          rf"(?:\s+(?:de|a|en)\s+{_PLACA})?(?:\s+(?:solo|solamente|unicamente|nada\s+mas))?")
_APLICA_CURVA = re.compile(
    rf"^(?:apl?ica|aplicar|aplicame|pon|poner|coloca|colocar|carga|cargar|activa|activar|usa|usar|reaplica|restaura)\s+{_CURVA}$")
_ESTADO_CURVA = re.compile(rf"^(?:(?:esta|sigue)\s+(?:aplicad[oa]|puest[oa]|activ[oa]|activad[oa]|cargad[oa])\s+{_CURVA}"
                           rf"|(?:como\s+esta|revisa|comprueba|verifica)\s+{_CURVA}"
                           rf"|{_CURVA}\s+(?:esta|sigue)\s+(?:aplicad[oa]|puest[oa]|activ[oa]|activad[oa]|cargad[oa]))$")


def detectar_comando_gpu(texto: str) -> tuple[str, dict[str, object]] | None:
    """«aplica el undervolt» / «¿está aplicado el undervolt?» / «poné la placa de video de fábrica»."""
    consulta = _normalizar_consulta(texto)
    if _FABRICA_GPU.fullmatch(consulta):
        return "reset_gpu_defaults", {}
    if _APLICA_UNDERVOLT.fullmatch(consulta) or _APLICA_PARECIDO.fullmatch(consulta):
        return "apply_gpu_profile", {}
    if _APLICA_CURVA.fullmatch(consulta):
        return "apply_gpu_fan_curve", {}
    if _ESTADO_UNDERVOLT.fullmatch(consulta) or _ESTADO_CURVA.fullmatch(consulta):
        return "get_gpu_profile_status", {}
    return None
