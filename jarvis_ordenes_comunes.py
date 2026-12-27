"""Órdenes de todos los días que no tenían dueño e iban a la IA (2026-12-20), y qué abrir con «abrí X».

``detectar`` va último en el enrutador: solo mira lo que ningún otro detector reconoció. Los patrones esperan la forma
de «tú» sin tildes; las demás conjugaciones las resuelve ``jarvis_frases``.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

Orden = tuple[str, dict[str, object]]


def _normal(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto.casefold())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9%.+]+", " ", texto).strip(" .").split())


_TEMA = r"(?:cancion|tema|pista|video|musica)"
_SIGUIENTE = re.compile(
    rf"^(?:(?:pon|pasa|cambia|salta|ve|avanza|dame)\s+)?(?:a\s+|al\s+|de\s+)?(?:la\s+|el\s+)?(?:(?:siguiente|proxim[ao]|otr[ao])\s+{_TEMA}"
    rf"|{_TEMA}\s+(?:siguiente|que\s+sigue)|que\s+sigue)$")
_ANTERIOR = re.compile(rf"^(?:(?:pon|pasa|cambia|ve|vuelve|regresa)\s+)?(?:a\s+|al\s+)?(?:la\s+|el\s+)?(?:{_TEMA}\s+anterior|anterior\s+{_TEMA})$")
_SALIDA_AUDIO = re.compile(
    r"^(?:pasa|pon|cambia|manda|saca|lleva)\s+(?:la\s+salida\s+(?:de\s+)?)?(?:el\s+|la\s+)?(?:sonido|audio|musica)\s+(?:a|al|en|por|hacia)\s+"
    r"(?:los\s+|las\s+|la\s+|el\s+)?(?P<a>parlantes|altavoces|auriculares|auris|cascos|tele|tv|televisor)$"
    r"|^cambia\s+(?:la\s+)?salida(?:\s+de\s+(?:audio|sonido))?\s+(?:a|al)\s+(?:los\s+|la\s+|el\s+)?(?P<b>parlantes|altavoces|auriculares|auris|cascos|tele|tv|televisor)$")
_DISPOSITIVOS = {"parlantes": "speakers", "altavoces": "speakers", "auriculares": "headphones", "auris": "headphones",
                 "cascos": "headphones", "tele": "tv", "tv": "tv", "televisor": "tv"}

# Atajos de teclado que se piden por lo que hacen.
_TECLAS = (
    (r"copia(?:\s+(?:esto|eso|el\s+texto|lo\s+seleccionado))?", "ctrl+c"), (r"corta(?:\s+(?:esto|eso|el\s+texto))", "ctrl+x"),
    (r"pega(?:\s+(?:esto|eso|aca|aqui|lo))?", "ctrl+v"), (r"selecciona\s+todo(?:\s+el\s+texto)?", "ctrl+a"),
    (r"guarda(?:\s+(?:esto|eso|el\s+archivo|los\s+cambios|el\s+documento))?", "ctrl+s"),
    (r"(?:hace\s+|haz\s+|aumenta\s+el\s+|acerca\s+el\s+)zoom", "ctrl+plus"), (r"(?:aleja|reduce|quita|baja)\s+el\s+zoom", "ctrl+minus"),
    (r"(?:cambia\s+de\s+ventana|(?:vuelve\s+a\s+la\s+|ve\s+a\s+la\s+)?ventana\s+anterior)", "alt+tab"),
    (r"(?:baja|desplazate\s+(?:hacia\s+|para\s+)?abajo|scrollea|scroll)(?:\s+(?:en|por))?\s*(?:la\s+pagina|para\s+abajo|hacia\s+abajo|abajo)", "pagedown"),
    (r"(?:sube|scrollea|scroll)(?:\s+(?:en|por))?\s*(?:la\s+pagina|para\s+arriba|hacia\s+arriba|arriba)", "pageup"),
    (r"(?:ve|sube|anda)\s+(?:al\s+principio|al\s+inicio|arriba\s+de\s+todo)(?:\s+de\s+la\s+pagina)?", "ctrl+home"),
    (r"(?:ve|baja|anda)\s+(?:al\s+final|abajo\s+de\s+todo)(?:\s+de\s+la\s+pagina)?", "ctrl+end"),
)
_TECLAS_RE = tuple((re.compile(rf"^{patron}$"), teclas) for patron, teclas in _TECLAS)

_TELE = r"(?:la\s+)?(?:tele|tv|televisor|television)"
_TELE_PRENDIDA = re.compile(rf"^(?:esta\s+(?:prendida|encendida|apagada)\s+{_TELE}|{_TELE}\s+esta\s+(?:prendida|encendida|apagada))$")
_VOLUMEN_AHORA = re.compile(
    r"^(?:(?:que|cuanto)\s+volumen\s+(?:hay|tiene|tengo|esta)(?:\s+(?:la\s+pc|el\s+equipo|puesto))?|a\s+cuanto\s+(?:esta|tengo)\s+el\s+volumen"
    r"|(?:cuanto|como)\s+esta\s+el\s+volumen|en\s+cuanto\s+esta\s+el\s+volumen)$")
_MONITORES_AHORA = re.compile(
    r"^(?:cuantos\s+(?:monitores|pantallas)\s+(?:tengo|hay)(?:\s+\w+)?|(?:que|cual)\s+(?:monitor\s+)?es\s+(?:el\s+)?(?:monitor\s+)?principal"
    r"|que\s+monitor\s+es\s+el\s+principal|cual\s+es\s+el\s+monitor\s+principal|que\s+monitores\s+(?:tengo|hay)(?:\s+\w+)?"
    r"|que\s+(?:resolucion|escala|escalado)\s+(?:tiene|tengo\s+en)\s+(?:el\s+)?(?:monitor|pantalla)(?:\s+\d)?|como\s+estan\s+los\s+monitores)$")
_IP = re.compile(r"^(?:cual\s+es\s+(?:mi|la)\s+(?:direccion\s+)?ip(?:\s+(?:local|de\s+la\s+pc|de\s+esta\s+pc|del\s+equipo))?|(?:dime\s+)?mi\s+ip)$")
_TEMPERATURA = re.compile(
    r"^(?:que\s+temperatura\s+tiene|a\s+(?:cuantos\s+grados|que\s+temperatura)\s+esta|como\s+esta\s+la\s+temperatura\s+de|temperatura\s+de|cuan\s+caliente\s+esta)\s+"
    r"(?:el|la|del|de\s+la)?\s*(?:placa(?:\s+de\s+video)?|gpu|cpu|procesador|micro|pc|equipo|compu|computadora)$"
    r"|^(?:que\s+temperaturas?\s+hay|temperaturas?(?:\s+del\s+equipo)?)$")
_MEMORIA = re.compile(r"^(?:que|quien)\s+(?:me\s+|esta\s+)?(?:consume|consumiendo|usa|usando|gasta|ocupa|come|comiendo)\s+(?:tanta\s+)?(?:la\s+)?(?P<que>memoria|ram|cpu|procesador)$")
_ALARMA = re.compile(r"^(?:saca|quita|apaga|cancela|borra|elimina|desactiva)\s+(?:la|mi|el)\s+(?P<tipo>alarma|temporizador|recordatorio)(?:\s+(?:de|del|para)\s+.+)?$")
_CUANTO_FALTA = re.compile(r"^cuanto\s+(?:falta|queda)\s+(?:para|de|del)\s+(?:la\s+|el\s+)?(?:alarma|recordatorio|temporizador)$|^a\s+que\s+hora\s+(?:es|suena|tengo)\s+la\s+alarma$")
_WINDOWS_UPDATE = re.compile(r"^(?:actualiza\s+windows|(?:busca|fijate\s+si\s+hay|hay)\s+actualizaciones(?:\s+(?:de|para)\s+windows)?|abre\s+windows\s+update)$")
_RED = re.compile(r"^(?:(?:anda|hay|tengo|funciona)\s+(?:el\s+)?internet|(?:el\s+)?internet\s+(?:anda|esta|va)\s+(?:muy\s+)?(?:mal|lento|lenta|caido|caida)"
                  r"|(?:esta|anda)\s+(?:mal|lento|lenta|caido)\s+(?:el\s+)?internet)$")
_FOTO_CAMARA = re.compile(r"^(?:saca|toma)\s+(?:una\s+)?foto\s+(?:con|de|desde|a)\s+(?:la|las)\s+camaras?$")
_OTRO_MONITOR = re.compile(r"^(?:pasa|mueve|manda|lleva|pon)\s+(?:a\s+)?(?P<app>.+?)\s+(?:al|a\s+la|en\s+el|en\s+la)\s+(?:otro|otra)\s+(?:monitor|pantalla)$")
_PARAR_LUCES = re.compile(r"^(?:para|frena|deten|corta)\s+(?:las\s+luces|la\s+luz)$")
_INCOGNITO = re.compile(r"^abre\s+(?:una\s+)?(?:nueva\s+)?(?:pestana|ventana)\s+(?:nueva\s+)?(?:de\s+|en\s+(?:modo\s+)?)?(?:incognito|privada)$")
_GOOGLE = re.compile(r"^(?:googlea|busca\s+en\s+google)\s+(?P<que>.{2,150})$")
_LUZ_CAMARAS = re.compile(r"^(?P<v>prende|enciende|activa|apaga|desactiva)\s+(?:las\s+luces|la\s+luz)\s+de\s+(?:todas\s+)?(?:las\s+)?camaras$")
_VIDEO_COMPLETO = re.compile(r"^pon\s+(?:el\s+video|la\s+peli(?:cula)?|la\s+serie|youtube|twitch|netflix)\s+(?:en|a)\s+pantalla\s+completa$")
_MOUSE = re.compile(r"^(?:mueve|pon|lleva|manda|trae|pasa)\s+(?:el\s+)?(?:mouse|raton|cursor)\s+(?:al|en\s+el|a\s+la|en\s+la)\s+(?:monitor|pantalla)\s+(?P<n>\d)$")
_FOTO_PANTALLA = re.compile(r"^(?:saca|sacale|toma|tomale)\s+(?:una\s+)?(?:foto|captura)\s+(?:a|de)\s+(?:la\s+)?pantalla$")
_HAY_AVISOS = re.compile(r"^(?:tengo|hay)\s+(?:alguna?\s+|algun\s+)?(?:alarmas?|recordatorios?|temporizador(?:es)?)(?:\s+(?:puest[ao]s?|pendientes?))?$")
_CORREOS = re.compile(r"^(?:lee|leeme|dime|mira|revisa)\s+(?:los\s+|mis\s+)?(?:correos|mails|emails)(?:\s+nuevos)?$")
_AGENDA = re.compile(r"^que\s+(?:tengo\s+que\s+hacer|hay\s+en\s+(?:la|mi)\s+agenda|tengo\s+agendado)(?P<cuando>\s+(?:hoy|manana))?$")
_QUIEN_RED = re.compile(r"^(?:quien|quienes|que\s+aparatos?)\s+(?:esta|estan|hay)\s+conectad[oa]s?\s+(?:al?|en)\s+(?:el\s+|la\s+)?(?:wifi|wi\s+fi|red|internet)$")
_DORMIR = re.compile(r"^(?:pon\s+(?:a\s+)?(?:la\s+)?(?:pc|compu|computadora)\s+a\s+dormir|duerme\s+la\s+(?:pc|compu)|hiberna(?:\s+la\s+(?:pc|compu))?|hibernar)$")
_MIS_JUEGOS = re.compile(r"^que\s+juegos\s+tengo(?:\s+(?:instalados|en\s+la\s+pc))?$")
_ESCONDETE = re.compile(r"^(?:minimizate|escondete|ocultate)$")
_MOSTRATE = re.compile(r"^(?:mostrate|muestrate|aparece|veni|ven\s+aca)$")
_PON_SITIO = re.compile(r"^(?:pon|abre)\s+(?P<que>youtube|netflix|twitch|spotify|disney(?:\s+plus)?|prime(?:\s+video)?|max|crunchyroll|kick)$")
_ESTA_VENTANA = re.compile(r"^(?P<v>maximiza|minimiza|restaura|agranda)\s+(?:(?:esta|esa|la)\s+ventana(?:\s+activa)?|esto|eso)$")
_MOSTRAR_APP = re.compile(r"^(?:muestra|muestrame|ensename|trae|traeme)\s+(?:a\s+)?(?P<app>[a-z0-9]+(?:\s+[a-z0-9]+)?)$")
_ULTIMA_PESTANA = re.compile(r"^(?:abre|recupera|reabre|restaura)\s+(?:la\s+)?(?:ultima\s+pestana(?:\s+(?:cerrada|que\s+cerre))?|pestana\s+cerrada)$")
_MINIMIZA_MENOS = re.compile(r"^minimiza\s+(?:todo|todas(?:\s+las\s+ventanas)?)\s+(?:menos|excepto|salvo)\s+(?:a\s+)?(?P<app>.+)$")
_REINICIAR_JARVIS = re.compile(r"^(?:reinicia|reiniciate|reinicia\s+a)(?:\s+jarvis)?$")
_SALIR_JARVIS = re.compile(r"^(?:sal|salte|cierrate|termina)\s*(?:de\s+)?(?:jarvis)?$")
_YOUTUBE = re.compile(
    r"^(?:pon|reproduce|toca|quiero\s+escuchar|escucha)\s+(?:(?:una?|la|el|algun|alguna|algo|las|los|unos|unas)\s+)?"
    r"(?:(?:mejores\s+|ultim[ao]s?\s+)?(?:canci[oó]n(?:es)?|temas?|m[uú]sica|discos?|[aá]lbum)\s+)?(?:de|del)\s+(?P<que>.{2,80})$", re.IGNORECASE)
# «Pon música YouTube», sin el «en» (2026-12-26: Whisper escribió «Bon» y «Bone»). Con «de YouTube» se buscaba «YouTube».
_MUSICA_YOUTUBE = re.compile(r"^(?:pon|bone?|reproduce|toca)\s+(?:algo\s+de\s+)?musica\s+(?:(?:en|de|por|desde)\s+)?youtube$")
_NO_ES_MUSICA = re.compile(r"\b(?:temporizador|alarma|volumen|luz|luces|monitor|pantalla|tele|fondo|modo|escena|ventana|pestana|timer)\b")
# «escribí hola mundo»: texto tal cual. «escribí un mail / sobre … / una carta»: que lo redacte la IA.
_ESCRIBIR = re.compile(r"^\W*(?:escribe|escrib[ií]|tipe[aá]|teclea)\s+(?!(?:un|una|unos|unas|el|la|los|las|me|algo|sobre|c[oó]digo|texto|que|como|a|en|al)\b)(?P<texto>\S.*?)\s*$",
                       re.IGNORECASE | re.DOTALL)
_CALLAR = re.compile(r"^(?:callate|calla|silencio|basta|shh+|para\s+de\s+hablar|deja\s+de\s+hablar|no\s+hables(?:\s+mas)?|cortala|ya\s+esta|cancela|cancelalo|olvidalo|dejalo)$")


def quiere_silencio(texto: str) -> bool:
    """«Callate», «basta», «cancelá»: cortar lo que está diciendo o haciendo."""
    consulta = re.sub(r"^(?:hey\s+|oye\s+)?jarvis\s+|\s+jarvis$", "", _normal(texto))
    return _CALLAR.fullmatch(consulta) is not None


def evento_propio(texto: str) -> tuple | None:
    """Órdenes que no son una herramienta: las secciones y la ventana de Jarvis, y abrir un sitio con «poné»."""
    consulta = re.sub(r"^(?:hey\s+|oye\s+)?jarvis\s+|\s+jarvis$", "", _normal(texto))
    if _MIS_JUEGOS.fullmatch(consulta):
        return ("navigate", "juegos")
    if _ESCONDETE.fullmatch(consulta):
        return ("window_action", "minimize")
    if _MOSTRATE.fullmatch(consulta):
        return ("system_query", "window_control", {"app": "jarvis", "action": "window_focus"})
    if (m := _PON_SITIO.fullmatch(consulta)) is not None:
        return ("game_action", m.group("que"))
    return None


def mover_puntero(monitor: int) -> str:
    """Handler de ``move_pointer``: el mouse, al centro de ese monitor."""
    import jarvis_screen_actions
    import jarvis_vision

    destino = jarvis_vision.elegir_monitor(jarvis_vision.listar_monitores(), monitor)
    jarvis_screen_actions.mover_puntero(destino.x + destino.ancho // 2, destino.y + destino.alto // 2)
    return f"Llevé el mouse al monitor {monitor}."


def quiere_salir(texto: str) -> bool:
    """«Salí de Jarvis», «cerrate, Jarvis»."""
    return "jarvis" in _normal(texto) and _SALIR_JARVIS.fullmatch(_normal(texto)) is not None


def detectar_youtube(texto: str) -> tuple[str, int] | None:
    """«Poné una canción de La Renga», «poné algo de cuarteto» → (búsqueda, 1: reproducir el primero)."""
    limpio = texto.strip().strip("¿?¡!.").strip()
    if _MUSICA_YOUTUBE.fullmatch(_normal(limpio)):
        return "música", 1
    m = _YOUTUBE.match(limpio)
    if m is None or _NO_ES_MUSICA.search(_normal(limpio)) or not re.search(
            r"\b(?:cancion(?:es)?|tema|temas|musica|algo|disco|discos|album)\b", _normal(limpio)):
        return None
    return m.group("que").strip(), 1


def atajo_de(texto: str) -> str | None:
    """«Copiá esto» → «ctrl+c», «seleccioná todo» → «ctrl+a»…"""
    consulta = _normal(texto)
    return next((teclas for patron, teclas in _TECLAS_RE if patron.fullmatch(consulta)), None)


def detectar(texto: str) -> Orden | None:
    consulta = re.sub(r"^(?:hey\s+|oye\s+)?jarvis\s+", "", _normal(texto))
    if not consulta:
        return None
    if _SIGUIENTE.fullmatch(consulta):
        return "media_control", {"action": "next"}
    if _ANTERIOR.fullmatch(consulta):
        return "media_control", {"action": "previous"}
    if (m := _SALIDA_AUDIO.fullmatch(consulta)) is not None:
        return "set_output_device", {"device": _DISPOSITIVOS[m.group("a") or m.group("b")]}
    if (teclas := atajo_de(consulta)) is not None:
        return "press_keys", {"keys": teclas}
    if _TELE_PRENDIDA.fullmatch(consulta):
        return "tv_status", {}
    for patron, que in ((_VOLUMEN_AHORA, "volume"), (_MONITORES_AHORA, "displays"), (_IP, "ip")):
        if patron.fullmatch(consulta):
            return "pc_details", {"what": que}
    if _TEMPERATURA.fullmatch(consulta):
        return "get_system_status", {}
    if (m := _MEMORIA.fullmatch(consulta)) is not None:
        return "list_top_processes", {"sort_by": "cpu" if m.group("que") in ("cpu", "procesador") else "memory"}
    if (m := _ALARMA.fullmatch(consulta)) is not None:
        return "cancel_reminder", {"kind": {"alarma": "alarm", "temporizador": "timer", "recordatorio": "reminder"}[m.group("tipo")]}
    if _CUANTO_FALTA.fullmatch(consulta):
        return "list_reminders", {}
    if (m := _ESTA_VENTANA.fullmatch(consulta)) is not None:
        accion = {"minimiza": "window_minimize", "restaura": "window_restore"}.get(m.group("v"), "window_maximize")
        return "window_control", {"app": "esto", "action": accion}
    if (m := _MOSTRAR_APP.fullmatch(consulta)) is not None:
        from jarvis_windows import ALIAS

        if m.group("app") in ALIAS and "video" not in m.group("app"):  # «mostrame Brave»: solo programas conocidos
            return "window_control", {"app": m.group("app"), "action": "window_focus"}
    if _INCOGNITO.fullmatch(consulta):
        return "open_new_browser_tab", {"window": True, "private": True}
    if (m := _GOOGLE.fullmatch(consulta)) is not None:
        from urllib.parse import quote_plus

        original = re.split(r"\s+", texto.strip().strip("¿?¡!."))[-len(m.group("que").split()):]  # con sus tildes
        return "navigate_browser", {"url": f"https://www.google.com/search?q={quote_plus(' '.join(original))}", "new_tab": True}
    if (m := _LUZ_CAMARAS.fullmatch(consulta)) is not None:
        return "camera_light", {"on": m.group("v") in ("prende", "enciende", "activa")}
    if _VIDEO_COMPLETO.fullmatch(consulta):
        return "video_fullscreen", {"enabled": True}
    if (m := _MOUSE.fullmatch(consulta)) is not None:
        return "move_pointer", {"monitor": int(m.group("n"))}
    if _FOTO_PANTALLA.fullmatch(consulta):
        return "screenshot", {}
    if _HAY_AVISOS.fullmatch(consulta):
        return "list_reminders", {}
    if _CORREOS.fullmatch(consulta):
        return "email_unread", {}
    if (m := _AGENDA.fullmatch(consulta)) is not None:
        return "calendar_events", {"days": 2 if "manana" in (m.group("cuando") or "") else 1}
    if _QUIEN_RED.fullmatch(consulta):
        return "network_devices", {}
    if _DORMIR.fullmatch(consulta):
        return "power_control", {"action": "sleep"}
    if _RED.fullmatch(consulta):
        return "network_status", {}
    if _FOTO_CAMARA.fullmatch(consulta):
        return "camera_snapshot", {}
    if (m := _OTRO_MONITOR.fullmatch(consulta)) is not None:
        return "move_window", {"app": m.group("app"), "screen_name": "otro"}
    if _PARAR_LUCES.fullmatch(consulta):
        return "lights_control", {"action": "music", "enabled": False}
    if _WINDOWS_UPDATE.fullmatch(consulta):
        return "open_settings", {"page": "windows_update"}
    if _ULTIMA_PESTANA.fullmatch(consulta):
        return "browser_tab", {"action": "reopen"}
    if (m := _MINIMIZA_MENOS.fullmatch(consulta)) is not None:
        return "window_control", {"app": f"todo menos {m.group('app')}", "action": "window_minimize"}
    if _REINICIAR_JARVIS.fullmatch(consulta) and "jarvis" in _normal(texto):
        return "restart_jarvis", {}
    if (m := _ESCRIBIR.match(texto)) is not None:
        return "type_text", {"text": m.group("texto").strip(" «»\"“”")[:2000]}
    return None


# --- «Abrí X» ------------------------------------------------------------------------------------------------

_EN_MONITOR = re.compile(
    r"\s+(?:en|al|a|para)\s+(?:el\s+|la\s+)?(?:(?P<tv>tele|tv|televisor|televisi[oó]n|smart\s+tv)"
    r"|(?:monitor|pantalla)\s+(?:n[uú]mero\s+)?(?P<n>\d|uno|dos|tres|cuatro))\s*[.!?]*$", re.IGNORECASE)
_NUMEROS = {"uno": 1, "dos": 2, "tres": 3, "cuatro": 4}
_CARPETAS = {"descargas": "descargas", "downloads": "descargas", "documentos": "documentos", "escritorio": "Desktop",
             "imagenes": "Pictures", "fotos": "Pictures", "videos": "Videos", "musica": "Music", "capturas": "Pictures/Jarvis"}
# Programas de Windows que no siempre están en el menú Inicio con ese nombre.
_DE_WINDOWS = {
    "administrador de tareas": "System32/Taskmgr.exe", "taskmanager": "System32/Taskmgr.exe", "task manager": "System32/Taskmgr.exe",
    "panel de control": "System32/control.exe", "explorador": "explorer.exe", "explorador de archivos": "explorer.exe",
    "explorador de windows": "explorer.exe", "archivos": "explorer.exe", "mis archivos": "explorer.exe",
    "bloc de notas": "System32/notepad.exe", "block de notas": "System32/notepad.exe", "notepad": "System32/notepad.exe",
    "calculadora": "System32/calc.exe", "terminal": "System32/WindowsPowerShell/v1.0/powershell.exe",
    "powershell": "System32/WindowsPowerShell/v1.0/powershell.exe", "consola": "System32/cmd.exe", "cmd": "System32/cmd.exe",
    "simbolo del sistema": "System32/cmd.exe", "administrador de dispositivos": "System32/devmgmt.msc",
    "visor de eventos": "System32/eventvwr.msc", "servicios": "System32/services.msc", "teclado en pantalla": "System32/osk.exe",
    "lupa": "System32/Magnify.exe",
}
_PAGINAS = {
    "pantalla": "display", "monitores": "display", "luz nocturna": "night_light", "sonido": "sound", "audio": "sound",
    "bluetooth": "bluetooth", "wifi": "wifi", "wi fi": "wifi", "red": "network", "internet": "network",
    "notificaciones": "notifications", "no molestar": "focus", "aplicaciones predeterminadas": "default_apps",
    "programas predeterminados": "default_apps", "inicio": "startup_apps", "aplicaciones": "apps", "programas": "apps",
    "fondo de pantalla": "background", "fondo": "background", "colores": "colors", "windows update": "windows_update",
    "actualizaciones": "windows_update", "energia": "power", "bateria": "battery", "almacenamiento": "storage",
    "mouse": "mouse", "raton": "mouse", "teclado": "keyboard", "privacidad": "privacy", "cuentas": "accounts",
    "fecha y hora": "time", "hora": "time", "idioma": "language", "impresoras": "printers", "modo avion": "airplane_mode",
    "vpn": "vpn", "juegos": "gaming", "modo juego": "gaming", "modo de juego": "gaming", "sistema": "about", "windows": "home", "": "home",
    "pc": "home", "equipo": "home",
}
_SITIOS_EXTRA = {"instagram": "instagram.com", "facebook": "facebook.com", "twitter": "x.com", "x": "x.com", "linkedin": "linkedin.com",
                 "reddit": "reddit.com", "gemini": "gemini.google.com", "drive": "drive.google.com", "google drive": "drive.google.com",
                 "maps": "maps.google.com", "google maps": "maps.google.com", "mercado libre": "mercadolibre.com.ar",
                 "traductor": "translate.google.com", "calendar": "calendar.google.com", "wikipedia": "es.wikipedia.org",
                 "amazon": "amazon.com", "tiktok": "tiktok.com", "outlook": "outlook.com", "hotmail": "outlook.com"}


def separar_monitor(nombre: str) -> tuple[str, dict[str, object]]:
    """«Discord en el monitor 2» → («Discord», {"monitor": 2})."""
    m = _EN_MONITOR.search(nombre)
    if m is None:
        return nombre.strip(), {}
    donde = {"screen_name": "tv"} if m.group("tv") else {
        "monitor": int(m.group("n")) if m.group("n").isdigit() else _NUMEROS[m.group("n").lower()]}
    return nombre[:m.start()].strip(), donde


def sitio_conocido(clave: str) -> str | None:
    from jarvis_commands import SITIOS_CONOCIDOS

    return SITIOS_CONOCIDOS.get(clave.replace(" ", "")) or _SITIOS_EXTRA.get(clave)


def ruta_de_carpeta(clave: str) -> Path | None:
    destino = _CARPETAS.get(clave)
    if destino is None:
        return None
    if destino in ("descargas", "documentos"):
        import jarvis_archivos

        return jarvis_archivos.carpeta(destino)
    return Path.home() / destino


def que_abrir(nombre: str, *, es_juego, es_app) -> list[Orden] | None:
    """Los pasos para «abrí ``nombre``», o None si no hay nada que se llame así.

    ``es_juego(nombre)`` y ``es_app(nombre)`` dicen si está instalado. Lo que se abre en un monitor se lleva
    después (``move_window`` espera a que aparezca la ventana)."""
    import os

    nombre, donde = separar_monitor(nombre.strip().strip("«»\"“”"))
    clave = re.sub(r"^(?:una?|el|la|los|las|mi|mis)\s+", "", _normal(nombre))
    if not clave:
        return None

    def en_monitor(paso: Orden, ventana: str) -> list[Orden]:
        return [paso, ("move_window", {"app": ventana, **donde})] if donde else [paso]

    m = re.fullmatch(r"(?:configuracion|ajustes|opciones)(?:\s+(?:de|del|de\s+la)\s+(?P<que>.+))?", clave)
    if m is not None and (pagina := _PAGINAS.get(re.sub(r"^(?:el|la|las|los)\s+", "", m.group("que") or ""))) is not None:
        return en_monitor(("open_settings", {"page": pagina}), "configuracion")
    m = re.fullmatch(r"carpeta\s+(?:de\s+)?(?:las?\s+|los\s+|mis\s+)?(?P<que>.+)", clave)
    if m is not None and (ruta := ruta_de_carpeta(m.group("que"))) is not None:
        return en_monitor(("open_program", {"target": str(ruta)}), ruta.name)
    if re.fullmatch(r"(?:https?://)?[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/\S*)?", nombre.strip().casefold()):
        return [("navigate_browser", {"url": nombre.strip(), "new_tab": True, **donde})]
    if es_juego(nombre):
        return [("launch_game", {"name": nombre})]
    if clave in _DE_WINDOWS and not es_app(clave):
        ruta = Path(os.environ.get("SystemRoot", r"C:\Windows")) / _DE_WINDOWS[clave]
        return en_monitor(("open_program", {"target": str(ruta)}), "explorador" if ruta.name == "explorer.exe" else clave)
    if clave in ("navegador", "internet"):
        return en_monitor(("open_app", {"name": "Brave"}), "brave")
    if clave == "google":  # si no, gana «Google Chrome», que empieza igual
        return [("navigate_browser", {"url": "google.com", "new_tab": True, **donde})]
    if es_app(nombre):
        return en_monitor(("open_app", {"name": nombre}), nombre)
    if (ruta := ruta_de_carpeta(clave)) is not None:
        return en_monitor(("open_program", {"target": str(ruta)}), ruta.name)
    if (sitio := sitio_conocido(clave)) is not None:
        return [("navigate_browser", {"url": sitio, "new_tab": True, **donde})]
    return None


# --- Consultas cortas de la PC ---------------------------------------------------------------------------

def detalles(what: str) -> str:
    """Handler de ``pc_details``."""
    if what == "volume":
        from jarvis_audio_devices import obtener_volumen_sistema, salida_predeterminada

        return f"El volumen está al {obtener_volumen_sistema()} %, por {salida_predeterminada() or 'la salida predeterminada'}."
    if what == "ip":
        import socket

        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))  # no manda nada: solo hace que Windows elija la placa
            return f"La IP de esta PC en la red de casa es {s.getsockname()[0]}."
    if what == "displays":
        import jarvis_core as core
        import jarvis_displays
        import jarvis_vision

        mapa = jarvis_displays.cargar_mapa(core.obtener_preferencia)
        tamanos = {m.numero: m for m in jarvis_vision.listar_monitores()}
        partes = []
        for p in jarvis_displays.listar_pantallas(mapa)[0]:
            m = tamanos.get(p.numero)
            if not p.activa or m is None:
                partes.append(f"el {p.numero} ({p.nombre}) está apagado")
                continue
            partes.append(f"el {p.numero} ({p.nombre}) está a {m.ancho}×{m.alto}, al {jarvis_displays.leer_escala(p).actual} %"
                          + (", y es el principal" if m.principal else ""))
        return f"Tenés {len(partes)} monitores: " + "; ".join(partes) + "."
    raise ValueError(f"Consulta desconocida: {what}.")
