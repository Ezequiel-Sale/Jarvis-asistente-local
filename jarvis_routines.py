import json
import logging
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

import jarvis_core as core
from jarvis_actions import Verificador
from jarvis_commands import normalizar_url_web
from jarvis_tool_registry import ToolDefinition, ToolError, ToolRegistry, ToolRisk

# Disparadores (valores guardados en rutinas.disparador)
DISPARADOR_HORA = "hora"
# Comando personalizado: se ejecuta al decir o escribir una de sus frases.
DISPARADOR_FRASE = "frase"
MAX_PASOS = 15  # con «Esperar» entre pasos, 10 quedaba corto (2026-11-14)
DISPARADOR_AURICULARES_CONECTADOS = "auriculares_conectados"
DISPARADOR_AURICULARES_DESCONECTADOS = "auriculares_desconectados"
# Modo juego automático (jarvis_games_watch): al abrir el primer juego / al cerrar el último.
DISPARADOR_JUEGO_ABIERTO = "juego_abierto"
DISPARADOR_JUEGO_CERRADO = "juego_cerrado"
# 2026-11-19 (jarvis_disparadores): pendrive o disco USB, un programa concreto e internet.
DISPARADOR_USB_CONECTADO = "usb_conectado"
DISPARADOR_USB_DESCONECTADO = "usb_desconectado"
DISPARADOR_PROGRAMA_ABIERTO = "programa_abierto"   # el programa va en «frases» (un solo nombre)
DISPARADOR_PROGRAMA_CERRADO = "programa_cerrado"
DISPARADOR_SIN_INTERNET = "sin_internet"
DISPARADOR_CON_INTERNET = "con_internet"
# 2026-12-05 (SENTINEL): una cámara de seguridad detectó a alguien. En «frases», opcional, qué cámara
# («frente», «91»); vacío = cualquiera.
DISPARADOR_CAMARA = "deteccion_camara"
# 2026-12-09: la tele (jarvis_tv_eventos). En «frases», opcional, qué app («YouTube») o qué entrada
# («HDMI 2»); vacío = cualquiera.
DISPARADOR_TELE_ENCENDIDA = "tele_encendida"
DISPARADOR_TELE_APAGADA = "tele_apagada"
DISPARADOR_TELE_APP_ABIERTA = "tele_app_abierta"
DISPARADOR_TELE_APP_CERRADA = "tele_app_cerrada"
DISPARADOR_TELE_ENTRADA = "tele_entrada"
DISPARADOR_TELE_PROTECTOR = "tele_protector"
# 2026-12-20 (pedido del usuario): la tele solo cuenta como monitor en HDMI 2. Salta cuando deja esa entrada por lo que
# sea (apagarla, una app, el inicio, otra HDMI) y al abrir Jarvis si ya estaba en otra cosa.
DISPARADOR_TELE_SIN_ENTRADA = "tele_sin_entrada"
# 2026-12-14: la supresión de ruido de AMD se trabó (el micrófono entrega silencio total; jarvis_supresion).
DISPARADOR_SUPRESION_TRABADA = "supresion_trabada"
# 2026-12-21 (pedido del usuario): el consumo de un enchufe (jarvis_consumo.Vigia). En «frases», la condición:
# «Cargador · menos de 3 W · 5 min», «Ventilador · más de 100 W · 2 min», «Ventilador · 120 min» (prendido).
DISPARADOR_CONSUMO_BAJO = "consumo_bajo"
DISPARADOR_CONSUMO_ALTO = "consumo_alto"
DISPARADOR_ENCHUFE_PRENDIDO = "enchufe_prendido"
# 2026-12-24 (rutinas sugeridas): al iniciar sesión en Windows, y después de una acción de Jarvis (en «frases», cuál: un
# texto de ACCIONES_PREVIAS).
DISPARADOR_PC_PRENDIDA = "pc_prendida"
DISPARADOR_TRAS_ACCION = "tras_accion"
# «herramienta» o «herramienta:action|device» → cómo se dice. Lo de la tele, los juegos y los programas tiene su propio evento.
ACCIONES_PREVIAS = {
    "configure_display:extend": "extender un monitor",
    "configure_display:disable": "desactivar un monitor",
    "configure_display:duplicate": "duplicar un monitor",
    "configure_display:set_primary": "cambiar el monitor principal",
    "lights_control:on": "prender una luz",
    "lights_control:off": "apagar una luz",
    "plugs_control:on": "prender un enchufe",
    "plugs_control:off": "apagar un enchufe",
    "set_output_device:headphones": "pasar el sonido a los auriculares",
    "set_output_device:speakers": "pasar el sonido a los parlantes",
    "media_control:play": "poner la música",
    "media_control:pause": "pausar la música",
    "show_cameras": "mostrar las cámaras",
    "morning_briefing": "dar el resumen del día",
    "apply_gpu_profile": "aplicar el perfil de la placa de video",
}
DISPARADORES_CONSUMO = frozenset({DISPARADOR_CONSUMO_BAJO, DISPARADOR_CONSUMO_ALTO, DISPARADOR_ENCHUFE_PRENDIDO})
DISPARADORES_TELE_APP = frozenset({DISPARADOR_TELE_APP_ABIERTA, DISPARADOR_TELE_APP_CERRADA})
DISPARADORES_TELE = frozenset({DISPARADOR_TELE_ENCENDIDA, DISPARADOR_TELE_APAGADA, DISPARADOR_TELE_ENTRADA,
                               DISPARADOR_TELE_PROTECTOR, DISPARADOR_TELE_SIN_ENTRADA}) | DISPARADORES_TELE_APP
DISPARADORES_TELE_HDMI = frozenset({DISPARADOR_TELE_ENTRADA, DISPARADOR_TELE_SIN_ENTRADA})
# Los que guardan en «frases» un filtro opcional (una sola entrada).
DISPARADORES_CON_FILTRO = frozenset({DISPARADOR_CAMARA}) | DISPARADORES_TELE_HDMI | DISPARADORES_TELE_APP
DISPARADORES_PROGRAMA = frozenset({DISPARADOR_PROGRAMA_ABIERTO, DISPARADOR_PROGRAMA_CERRADO})
DISPARADORES_EVENTO = frozenset(
    {DISPARADOR_AURICULARES_CONECTADOS, DISPARADOR_AURICULARES_DESCONECTADOS,
     DISPARADOR_JUEGO_ABIERTO, DISPARADOR_JUEGO_CERRADO, DISPARADOR_USB_CONECTADO,
     DISPARADOR_USB_DESCONECTADO, DISPARADOR_SIN_INTERNET, DISPARADOR_CON_INTERNET, DISPARADOR_CAMARA,
     DISPARADOR_SUPRESION_TRABADA, DISPARADOR_PC_PRENDIDA, DISPARADOR_TRAS_ACCION}
    | DISPARADORES_PROGRAMA | DISPARADORES_TELE | DISPARADORES_CONSUMO
)
# Valores que usa la herramienta schedule_routine (en inglés, como el resto de su esquema)
_TRIGGER_FROM_TOOL = {
    "time": DISPARADOR_HORA,
    "headphones_connected": DISPARADOR_AURICULARES_CONECTADOS,
    "headphones_disconnected": DISPARADOR_AURICULARES_DESCONECTADOS,
    "game_started": DISPARADOR_JUEGO_ABIERTO,
    "game_stopped": DISPARADOR_JUEGO_CERRADO,
    "usb_connected": DISPARADOR_USB_CONECTADO,
    "usb_disconnected": DISPARADOR_USB_DESCONECTADO,
    "program_started": DISPARADOR_PROGRAMA_ABIERTO,
    "program_stopped": DISPARADOR_PROGRAMA_CERRADO,
    "internet_lost": DISPARADOR_SIN_INTERNET,
    "internet_restored": DISPARADOR_CON_INTERNET,
    "camera_detection": DISPARADOR_CAMARA,
    "tv_on": DISPARADOR_TELE_ENCENDIDA,
    "tv_off": DISPARADOR_TELE_APAGADA,
    "tv_app_opened": DISPARADOR_TELE_APP_ABIERTA,
    "tv_app_closed": DISPARADOR_TELE_APP_CERRADA,
    "tv_input": DISPARADOR_TELE_ENTRADA,
    "tv_left_input": DISPARADOR_TELE_SIN_ENTRADA,
    "tv_screensaver": DISPARADOR_TELE_PROTECTOR,
    "noise_suppression_stuck": DISPARADOR_SUPRESION_TRABADA,
    "plug_power_below": DISPARADOR_CONSUMO_BAJO,
    "plug_power_above": DISPARADOR_CONSUMO_ALTO,
    "plug_on_for": DISPARADOR_ENCHUFE_PRENDIDO,
    "pc_started": DISPARADOR_PC_PRENDIDA,
    "after_action": DISPARADOR_TRAS_ACCION,
    "phrase": DISPARADOR_FRASE,  # 2026-11-28: la IA también arma rutinas que se activan al decir una frase
}
_TRIGGER_TO_TOOL = {value: key for key, value in _TRIGGER_FROM_TOOL.items()}
_TRIGGER_LABELS = {
    DISPARADOR_AURICULARES_CONECTADOS: "al conectar los auriculares",
    DISPARADOR_AURICULARES_DESCONECTADOS: "al desconectar los auriculares",
    DISPARADOR_JUEGO_ABIERTO: "al abrir un juego",
    DISPARADOR_JUEGO_CERRADO: "al cerrar un juego",
    DISPARADOR_USB_CONECTADO: "al conectar un pendrive o disco USB",
    DISPARADOR_USB_DESCONECTADO: "al desconectar un pendrive o disco USB",
    DISPARADOR_SIN_INTERNET: "al quedarse sin internet",
    DISPARADOR_CON_INTERNET: "al volver internet",
    DISPARADOR_CAMARA: "al detectar a alguien en una cámara",
    DISPARADOR_TELE_ENCENDIDA: "al prender la tele",
    DISPARADOR_TELE_APAGADA: "al apagar la tele",
    DISPARADOR_TELE_APP_ABIERTA: "al abrir una app en la tele",
    DISPARADOR_TELE_APP_CERRADA: "al salir de una app en la tele",
    DISPARADOR_TELE_ENTRADA: "al cambiar la tele a una entrada HDMI",
    DISPARADOR_TELE_SIN_ENTRADA: "cuando la tele no está en una entrada HDMI",
    DISPARADOR_TELE_PROTECTOR: "al activarse el protector de pantalla de la tele",
    DISPARADOR_SUPRESION_TRABADA: "al trabarse la supresión de ruido",
    DISPARADOR_CONSUMO_BAJO: "cuando un enchufe consume poco",
    DISPARADOR_CONSUMO_ALTO: "cuando un enchufe consume mucho",
    DISPARADOR_ENCHUFE_PRENDIDO: "cuando un enchufe lleva mucho rato prendido",
    DISPARADOR_PC_PRENDIDA: "al prender la PC",
    DISPARADOR_TRAS_ACCION: "después de una acción de Jarvis",
}
PERMISO_PREGUNTAR = "preguntar"
PERMISO_AUTOMATICA = "automatica"
_ALL_DAYS = "1,2,3,4,5,6,7"


_WEEKDAY_NAMES = (
    "lunes",
    "martes",
    "miércoles",
    "jueves",
    "viernes",
    "sábado",
    "domingo",
)
_ROUTINE_ALLOWED_TOOLS = frozenset(
    {
        "set_system_volume",
        "set_output_device",
        "restart_noise_suppression",
        "set_jarvis_audio",
        "pause_listening",
        "resume_listening",
        "set_theme",
        "set_voice",
        "video_fullscreen",
        "video_theater",
        "tv_control",
        "lights_control",
        "plugs_control",
        "press_window_button",
        "routine_wait",
        "say_text",
        "notify_phone",
        "close_program",
        "morning_briefing",
        "set_compact_mode",
        "tv_status",
        "list_reminders",
        "open_file",
        "tv_open_app",
        "apply_gpu_profile",
        "reset_gpu_defaults",
        "apply_gpu_fan_curve",
        "open_new_browser_tab",
        "navigate_browser",
        "launch_game",
        "manage_window",
        "window_control",
        "browser_history",
        "browser_tab",
        "search_youtube",
        "media_control",
        "mute_browser_tab",
        "set_app_volume",
        "lock_computer",
        # Riesgo alto: en una rutina no pide aprobación, avisa con cuenta atrás
        # (ver requiere_cuenta_atras y JarvisApp._routine_worker).
        "power_control",
        "cancel_power_action",
        "open_program",
        "open_app",
        "configure_display",
        "fix_display_scaling",
        "move_window",
        "set_reminder",
        "get_current_datetime",
        "get_headset_battery",
        "get_now_playing",
        "get_system_status",
        "get_jarvis_diagnostics",
        "get_weather",
        "windows_setting",
        "open_settings",
        "pc_doctor",
        "replay_recording",
        # Cámaras (2026-12-05): la sirena es de riesgo alto y siempre pide permiso.
        "show_cameras",
        "camera_light",
        "camera_snapshot",
        "camera_siren",
    }
)
_LIST_PATTERN = re.compile(
    r"^(?:jarvis[,:\s]+)?(?:lista|listar|muestra|mostrar)\s+"
    r"(?:mis\s+)?rutinas\s*[?.!]*$",
    re.IGNORECASE,
)
_ROUTINE_ACTION_PATTERN = re.compile(
    r"^(?:jarvis[,:\s]+)?(?P<action>pausa|pausar|desactiva|desactivar|"
    r"reanuda|reanudar|activa|activar|elimina|eliminar|borra|borrar)\s+"
    r"(?:la\s+)?rutina\s+(?P<name>.+?)\s*[?.!]*$",
    re.IGNORECASE,
)
_VERBO_CREAR = r"(?:program(?:a|á|ar|e|o)|agend(?:a|á|ar|e|o)|cre(?:a|á|ar|e|o)(?:me)?|arm(?:a|á|ar|e|o)(?:me)?|hac(?:é|e|er)(?:me)?|haz(?:me)?)"
_CREATE_ROUTINE_INTENT = re.compile(
    r"\b" + _VERBO_CREAR + r"\s+(?:una\s+)?(?:nueva\s+)?rutina\b",
    re.IGNORECASE,
)
_CREATE_ROUTINE_HEADER = re.compile(
    r"\b" + _VERBO_CREAR + r"\s+(?:una\s+)?(?:nueva\s+)?rutina\s+(?:llamada|denominada|de nombre)\s+"
    r"(?P<name>.+?)\s+a\s+las?\s+"
    r"(?P<hour>\d{1,2})"
    # Minutos opcionales: «23:00», «23.30», «23 y 15», «7 y media», «7 y cuarto».
    r"(?:(?:\s*(?::|\.)\s*|\s+y\s+|\s+)(?P<minute>\d{2})\b"
    r"|\s+y\s+(?P<fraction>media|cuarto))?"
    # «23 horas», «11 de la noche», «7 de la mañana», «3 pm».
    r"(?:\s+(?:hs|h|horas|en\s+punto)\b"
    r"|\s+(?:de\s+la\s+)?(?P<period>ma[nñ]ana|tarde|noche|madrugada)\b"
    r"|\s*(?P<ampm>am|pm)\b)?",
    re.IGNORECASE,
)
_DAY_RANGE = re.compile(
    r"\b(?:de\s+)?lunes\s+a\s+viernes\b",
    re.IGNORECASE,
)
_EVERY_DAY = re.compile(
    r"\b(?:todos\s+los\s+d[ií]as|cada\s+d[ií]a)\b",
    re.IGNORECASE,
)
_WEEKDAY = re.compile(
    r"\b(lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bados?|domingos?)\b",
    re.IGNORECASE,
)
_ROUTINE_STEP = re.compile(
    r"(?P<power>(?P<power_verb>apaga|apagar|suspende|suspender|reinicia|reiniciar)"
    r"\s+(?:el\s+|la\s+)?(?:equipo|pc|ordenador|computadora))"
    r"|(?P<lock>bloquea(?:r)?\s+(?:el\s+|la\s+)?"
    r"(?:equipo|pc|ordenador|computadora|pantalla|sesi[oó]n))"
    r"|(?P<media_pause>(?:pausa|pausar|pon\s+pausa\s+a|det[eé]n|detener)\s+(?:la\s+)?"
    r"(?:m[uú]sica|reproducci[oó]n|canci[oó]n))"
    r"|(?P<media_play>(?:reanuda|reanudar|contin[uú]a|continuar)\s+(?:la\s+)?"
    r"(?:m[uú]sica|reproducci[oó]n))"
    r"|(?P<media_next>(?:(?:pasa|salta|pon)\s+(?:a\s+)?(?:la\s+)?)?siguiente\s+canci[oó]n)"
    r"|(?P<volume>"
    r"(?:sube|subir|aumenta|aumentar|baja|bajar|reduce|reducir|"
    r"ajusta|ajustar|establece|establecer|pon|poner)"
    r"\s+(?:el\s+)?volumen(?:\s+del\s+sistema)?\s+(?:al|a|en)\s+"
    r"(?P<percentage>\d{1,3})\s*(?:%|por\s+ciento|porciento))"
    r"|(?P<appvol>(?:pon|poner|baja|bajar|sube|subir|ajusta|ajustar|deja|dejar)"
    r"\s+(?:el\s+)?volumen\s+(?:de|del)\s+(?P<app>[a-z0-9]+)\s+(?:a|al|en)\s+"
    r"(?P<app_percentage>\d{1,3})\s*(?:%|por\s+ciento|porciento)?)"
    r"|(?P<new_tab>"
    r"(?:abre|abrir|abr[ií])\s+(?:una\s+)?(?:nueva\s+)?pesta[nñ]a)"
    r"|(?P<output>"
    r"(?:cambia|cambiar|pon|poner|pasa|pasar|usa|usar)\s+(?:la\s+)?salida"
    r"(?:\s+de\s+(?:audio|sonido))?\s+(?:a|al|en)\s+(?:los\s+|las\s+)?"
    r"(?P<device>auriculares|cascos|aud[ií]fonos|parlantes|altavoces|bocinas))"
    r"|(?P<navigate>"
    r"(?:navega|navegar|ve|ir)\s+(?:a|hacia)\s+"
    r"(?P<url>(?:https?://)?[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?"
    r"(?:/[^\s,;]*)?))",
    re.IGNORECASE,
)
_EVENT_ROUTINE = re.compile(
    r"^\s*(?:jarvis[,:\s]+)?"
    r"(?:(?:crea|crear|programa|programar|agenda|agendar)\s+una\s+"
    r"(?:rutina|automatizaci[oó]n)\s+(?:para\s+que\s+|que\s+)?)?"
    r"cuando\s+(?:yo\s+)?(?:se\s+)?"
    r"(?P<event>conect\w*|enchuf\w*|enciend\w*|desconect\w*|desenchuf\w*|apag\w*|quit\w*)"
    r"\s+(?:los\s+|mis\s+)?(?:auriculares|cascos|aud[ií]fonos|headset)(?:\s+g533)?"
    r"\s*[,:]?\s*(?P<rest>.+)$",
    re.IGNORECASE,
)
# «cuando abra un juego, cambia la salida a auriculares» / «cuando cierre el juego, …»
_GAME_ROUTINE = re.compile(
    r"^\s*(?:jarvis[,:\s]+)?"
    r"(?:(?:crea|crear|programa|programar|agenda|agendar)\s+una\s+"
    r"(?:rutina|automatizaci[oó]n)\s+(?:para\s+que\s+|que\s+)?)?"
    r"cuando\s+(?:yo\s+)?"
    r"(?:(?P<abrir>abra|abro|inicie|inicio|arranque|empiece)\s+(?:un|una|alg[uú]n|el|la|mi)?\s*"
    r"(?:juego|videojuego|partida)"
    r"|(?P<jugar>empiece\s+a\s+jugar|juegue|me\s+ponga\s+a\s+jugar)"
    r"|(?P<cerrar>cierre|cierro|salga\s+del?|termine)\s+(?:un|una|alg[uú]n|el|la|mi)?\s*"
    r"(?:juego|videojuego|partida)"
    r"|(?P<dejar>termine\s+de\s+jugar|deje\s+de\s+jugar))"
    r"\s*[,:]?\s*(?P<rest>.+)$",
    re.IGNORECASE,
)
_CUANDO = (r"^\s*(?:jarvis[,:\s]+)?(?:(?:crea|crear|programa|programar|agenda|agendar)\s+una\s+"
           r"(?:rutina|automatizaci[oó]n)\s+(?:para\s+que\s+|que\s+)?)?cuando\s+(?:yo\s+)?")
# «Cuando prenda la compu, poné el volumen al 30».
_PC_ROUTINE = re.compile(
    _CUANDO + r"(?:prend\w*|encend\w*|enciend\w*|inici\w*|arranc\w*|arranqu\w*)\s+(?:(?:la|el|mi)\s+)?"
    r"(?:pc|compu(?:tadora)?|equipo|ordenador|windows)\b\s*[,:]?\s*(?P<rest>.+)$", re.IGNORECASE)
_USB_ROUTINE = re.compile(
    _CUANDO + r"(?:(?P<sacar>desconect\w*|saqu\w*|quit\w*|desenchuf\w*)|conect\w*|enchuf\w*|meta|meto|ponga|pongo)"
    r"\s+(?:un|una|el|la|mi)?\s*(?:pendrive|pen\s*drive|usb|memoria(?:\s+usb)?|disco(?:\s+(?:externo|usb))?)"
    r"\s*[,:]?\s*(?P<rest>.+)$", re.IGNORECASE)
_PROGRAM_ROUTINE = re.compile(
    _CUANDO + r"(?:(?P<cerrar>cierre|cierro|se\s+cierre)|abra|abro|inicie|inicio|arranque|se\s+abra)\s+"
    r"(?:el\s+programa\s+|la\s+app\s+)?(?P<programa>[\w.+\- ]{2,40}?)\s*[,:]\s*(?P<rest>.+)$", re.IGNORECASE)
_NET_ROUTINE = re.compile(
    _CUANDO + r"(?:(?P<sin>me\s+quede\s+sin|se\s+(?:corte|caiga|vaya)|no\s+haya)\s+(?:el\s+)?internet"
    r"|(?:vuelva|regrese|vuelve)\s+(?:el\s+)?internet)\s*[,:]?\s*(?P<rest>.+)$", re.IGNORECASE)
# «Cuando la cámara del frente detecte a alguien, prendé la luz» / «cuando haya alguien en las cámaras: …»
_CAMERA_ROUTINE = re.compile(
    _CUANDO + r"(?:(?:la|alguna|una|cualquier|las)\s+)?c[aá]maras?(?:\s+de\s+seguridad)?"
    r"(?:\s+(?:del|de\s+la|de\s+el|de)?\s*(?P<programa>(?!detect|vea|registr|capt)[\w]+))?"
    r"\s+(?:detecte|detectan|detecten|vea|vean|registre|capte)\s+"
    r"(?:a\s+alguien|a\s+una\s+persona|una\s+persona|personas|gente|movimiento|algo)"
    r"\s*[,:]?\s*(?P<rest>.+)$"
    r"|" + _CUANDO + r"(?:haya|aparezca|pase|entre)\s+(?:alguien|una\s+persona|gente)\s+(?:en|por|frente\s+a)\s+"
    r"(?:la\s+|las\s+|alguna\s+)?c[aá]maras?(?:\s+de\s+seguridad)?"
    r"(?:\s+(?:del|de\s+la|de)?\s*(?P<programa2>\w+))?\s*[,:]\s*(?P<rest2>.+)$",
    re.IGNORECASE)
# 2026-12-21: «cuando el cargador termine de cargar, apagalo», «avisame cuando el ventilador lleve prendido más de 2 horas»,
# «cuando el ventilador consuma más de 100 W, avisame». Solo si lo nombrado es un enchufe de Jarvis.
_COND_CONSUMO = (r"(?:el\s+|la\s+|mi\s+)?(?:enchufe\s+(?:del?\s+|de\s+la\s+)?)?(?P<enchufe>[\w ]{2,30}?)\s+"
                 r"(?:(?P<cargo>termin[ea]\s+de\s+cargar|se\s+(?:termine\s+de\s+)?cargue|dej[ea]\s+de\s+(?:consumir|gastar|cargar))"
                 r"|(?P<prendido>(?:quede|est[eé]|lleve|siga)\s+(?:prendid[oa]|encendid[oa])\s+(?:(?:m[aá]s\s+de|por)\s+)?"
                 r"(?P<tiempo>(?:\d+(?:[.,]\d+)?|una|media)\s*(?:horas?|minutos?|min|hs?)))"
                 r"|(?:consuma|gaste|use)\s+(?P<comp>m[aá]s|menos)\s+de\s+(?P<vatios>\d+(?:[.,]\d+)?)\s*(?:w|watts?|vatios?)"
                 r"(?:\s+(?:durante|por)\s+(?P<durante>\d+\s*(?:horas?|minutos?|min)))?)")
_CONSUMO_ROUTINE = re.compile(
    _CUANDO + _COND_CONSUMO + r"\s*[,:]?\s*(?P<rest>.+)$"
    r"|^\s*(?:jarvis[,:\s]+)?(?P<aviso>av[ií]same|avis[aá]me|decime|notific[aá]me)\s+(?:cuando|si)\s+"
    + _COND_CONSUMO.replace("(?P<", "(?P<b_") + r"\s*[.!]*$",
    re.IGNORECASE)


def _rutina_de_consumo(m: re.Match[str]) -> tuple[str, str, str, bool] | None:
    """(disparador, condición, pasos, automática) de una frase de consumo; None si no nombra un enchufe de Jarvis."""
    g = {k[2:] if k.startswith("b_") else k: v for k, v in m.groupdict().items() if v is not None}
    import jarvis_enchufes

    try:
        elegidos = jarvis_enchufes.elegir(g["enchufe"].strip(), jarvis_enchufes.cargar())
    except (jarvis_enchufes.EnchufesNoConfigurados, jarvis_enchufes.EnchufeNoEncontrado):
        return None
    if len(elegidos) != 1:
        return None
    nombre = elegidos[0].nombre
    if g.get("prendido"):
        trigger, condicion = DISPARADOR_ENCHUFE_PRENDIDO, f"{nombre}, {g['tiempo']}"
    elif g.get("cargo"):
        trigger, condicion = DISPARADOR_CONSUMO_BAJO, f"{nombre}, 2 W, 3 min"
    else:
        trigger = DISPARADOR_CONSUMO_BAJO if g["comp"].casefold().startswith("men") else DISPARADOR_CONSUMO_ALTO
        condicion = f"{nombre}, {g['vatios']} W" + (f", {g['durante']}" if g.get("durante") else "")
    condicion = texto_condicion(condicion_consumo(condicion, trigger), trigger)
    resto = "avisame" if g.get("aviso") else g["rest"]
    automatica = _AUTOMATIC_WORDS.search(resto) is not None
    return trigger, condicion, _AUTOMATIC_WORDS.sub(" ", resto).strip(" ,.;:"), automatica


_AVISO_CONSUMO = re.compile(r"^(?:y\s+)?(?:av[ií]s[aá]?me|avis[aá]r(?:me)?|avis[aá]|decime|notific[aá]me|mandame\s+un\s+aviso)"
                            r"(?:\s+(?:al\s+celular|al\s+tel[eé]fono|por\s+el\s+celular))?$", re.IGNORECASE)
# Sin tildes antes de comparar: la voz escribe «apágalo», «enciéndelo» (2026-12-22: «apágalo» iba a la IA).
_PRONOMBRE_ENCHUFE = re.compile(r"^(?P<verbo>apag|prend|encend|enciend)\w*?l[oa]$", re.IGNORECASE)


def pasos_de_consumo(trigger: str, condicion: str, resto: str) -> tuple[list[dict[str, object]], list[str]]:
    """De «apagalo y avisame»: (los avisos ya armados, las órdenes que quedan con el enchufe nombrado)."""
    nombre = condicion.split(" · ")[0]
    if trigger == DISPARADOR_ENCHUFE_PRENDIDO:
        mensaje = f"«{nombre}» lleva prendido {condicion.rsplit(' · ', 1)[1]}."
    elif trigger == DISPARADOR_CONSUMO_BAJO and condicion.endswith("menos de 2 W · 3 min"):
        mensaje = f"«{nombre}» terminó de cargar (ya casi no consume)."
    else:
        mensaje = f"«{nombre}» consume {condicion.split(' · ')[1]}."
    avisos: list[dict[str, object]] = []
    ordenes: list[str] = []
    for parte in re.split(r"\s*,\s*|\s+y\s+", resto.strip()):
        if not parte:
            continue
        if _AVISO_CONSUMO.match(parte):
            # «Decir un mensaje» ya avisa en el chat, por voz y al celular: con «Avisar al celular» llegaba dos veces.
            avisos = [{"tool": "say_text", "arguments": {"text": mensaje}}]
            continue
        pronombre = _PRONOMBRE_ENCHUFE.match(normalizar_frase(parte))
        ordenes.append(f"{'apagá' if pronombre.group('verbo').casefold() == 'apag' else 'prendé'} el {nombre}"
                       if pronombre else parte)
    return avisos, ordenes


_AUTOMATIC_WORDS = re.compile(
    r"\b(?:autom[aá]ticamente|de\s+forma\s+autom[aá]tica|sin\s+preguntar(?:me)?|"
    r"sin\s+pedir(?:me)?\s+(?:permiso|confirmaci[oó]n))\b",
    re.IGNORECASE,
)
_ACTION_SEPARATOR = re.compile(
    r"^(?:\s|,|;|[.!?¿¡]|y\b|luego\b|despu[eé]s\b|por\s+favor\b)*$",
    re.IGNORECASE,
)


class RoutineHost(Protocol):
    def _tool_schedule_routine(
        self,
        name: str,
        time: str = "",
        days: str = "1,2,3,4,5,6,7",
        steps_json: str = "",
        trigger: str = "time",
        automatic: bool = False,
        once: bool = False,
    ) -> str: ...


@dataclass(frozen=True, slots=True)
class RoutineStep:
    tool: str
    arguments: dict[str, object]


@dataclass(frozen=True, slots=True)
class Routine:
    identifier: int
    name: str
    time: str
    days: tuple[int, ...]
    steps: tuple[RoutineStep, ...]
    trigger: str = DISPARADOR_HORA
    permission: str = PERMISO_PREGUNTAR
    phrases: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RoutineInfo:
    """Vista completa de una rutina para el panel y los listados."""

    identifier: int
    name: str
    time: str
    days: tuple[int, ...]
    active: bool
    trigger: str
    permission: str
    steps: tuple[RoutineStep, ...]
    phrases: tuple[str, ...] = ()
    once: bool = False


@dataclass(frozen=True, slots=True)
class RoutineCreationRequest:
    name: str
    time: str
    days: str
    steps_json: str
    trigger: str = "time"
    automatic: bool = False
    once: bool = False
    program: str = ""  # disparadores program_started / program_stopped

    def tool_arguments(self) -> dict[str, object]:
        """Argumentos para schedule_routine (solo incluye los no predeterminados)."""
        arguments: dict[str, object] = {
            "name": self.name,
            "days": self.days,
            "steps_json": self.steps_json,
        }
        if self.trigger == "time":
            arguments["time"] = self.time
        else:
            arguments["trigger"] = self.trigger
        if self.automatic:
            arguments["automatic"] = True
        if self.once:
            arguments["once"] = True
        if self.program:
            arguments["program"] = self.program
        return arguments


def _validate_name(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("debe ser texto.")
    name = " ".join(value.split())
    if len(name) < 2 or len(name) > 80:
        raise ValueError("el nombre debe tener entre 2 y 80 caracteres.")
    if any(ord(character) < 32 for character in name):
        raise ValueError("el nombre contiene caracteres no permitidos.")
    return name


def _validate_time(value: object) -> str:
    """HH:MM, o HH:MM:SS para lo programado al segundo («suspende el equipo dentro de 10 minutos»)."""
    if not isinstance(value, str) or re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?", value) is None:
        raise ValueError("usa el formato de 24 horas HH:MM, por ejemplo 08:30.")
    return value


def _parse_days(value: object) -> tuple[int, ...]:
    if not isinstance(value, str) or not value:
        raise ValueError("indica días del 1 al 7, donde 1 es lunes.")
    parts = value.split(",")
    if any(re.fullmatch(r"[1-7]", part) is None for part in parts):
        raise ValueError("usa números del 1 al 7 separados por comas.")
    days = tuple(sorted({int(part) for part in parts}))
    if len(days) != len(parts):
        raise ValueError("no repitas días.")
    return days


def _validate_days(value: object) -> str:
    return ",".join(map(str, _parse_days(value)))


def _validate_steps_json(value: object, registry: ToolRegistry) -> str:
    if not isinstance(value, str):
        raise ValueError("los pasos deben ser una lista JSON.")
    try:
        steps = json.loads(value)
    except json.JSONDecodeError as error:
        raise ValueError("los pasos deben ser una lista JSON válida.") from error
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_PASOS:
        raise ValueError(f"la rutina debe tener entre 1 y {MAX_PASOS} pasos.")

    normalized_steps: list[dict[str, object]] = []
    for index, step in enumerate(steps, start=1):
        if (
            not isinstance(step, dict)
            or set(step) != {"tool", "arguments"}
            or not isinstance(step["tool"], str)
            or not isinstance(step["arguments"], dict)
        ):
            raise ValueError(
                f"el paso {index} debe tener solo tool y arguments."
            )
        name = step["tool"]
        if name not in _ROUTINE_ALLOWED_TOOLS:
            raise ValueError(f"la herramienta {name!r} no se permite en rutinas.")
        try:
            arguments = registry.validate_arguments(name, step["arguments"])
        except (ToolError, ValueError) as error:
            raise ValueError(f"el paso {index} no es válido: {error}") from error
        normalized_steps.append({"tool": name, "arguments": arguments})

    return json.dumps(normalized_steps, ensure_ascii=False, separators=(",", ":"))


def _decode_steps(value: str) -> tuple[RoutineStep, ...]:
    try:
        payload = json.loads(value)
    except json.JSONDecodeError as error:
        raise ValueError("La rutina guardada contiene pasos JSON inválidos.") from error
    if not isinstance(payload, list) or not 1 <= len(payload) <= MAX_PASOS:
        raise ValueError("La rutina guardada no tiene una cantidad válida de pasos.")
    steps: list[RoutineStep] = []
    for index, step in enumerate(payload, start=1):
        if (
            not isinstance(step, dict)
            or set(step) != {"tool", "arguments"}
            or not isinstance(step["tool"], str)
            or not isinstance(step["arguments"], dict)
        ):
            raise ValueError(f"El paso {index} de la rutina guardada es inválido.")
        steps.append(RoutineStep(step["tool"], step["arguments"]))
    return tuple(steps)


def _validate_trigger(value: object) -> str:
    """Acepta el valor de la herramienta (time, headphones_connected…) o el de la BD."""
    if isinstance(value, str):
        if value in _TRIGGER_FROM_TOOL:
            return _TRIGGER_FROM_TOOL[value]
        if value == DISPARADOR_HORA or value in DISPARADORES_EVENTO or value == DISPARADOR_FRASE:
            return value
    raise ValueError("el disparador debe ser uno de: " + ", ".join(sorted(_TRIGGER_FROM_TOOL)) + ".")


def acciones_con_permiso(tool_names: Iterable[str], registry: ToolRegistry) -> list[str]:
    """Acciones que impiden que una rutina sea automática (riesgo medio o alto)."""
    bloqueantes: list[str] = []
    for name in tool_names:
        definition = registry.get(name)
        if definition.risk is not ToolRisk.LOW and definition.display_name not in bloqueantes:
            bloqueantes.append(definition.display_name)
    return bloqueantes


def _error_automatica(bloqueantes: list[str]) -> ValueError:
    return ValueError(
        "Esta rutina no puede ser automática porque "
        + ", ".join(f"«{b}»" for b in bloqueantes)
        + " siempre pide confirmación. Solo las rutinas con acciones de riesgo "
        "bajo (volumen, salida de audio, audio de Jarvis, abrir pestaña, la tele) pueden "
        "ejecutarse sin preguntar."
    )


@dataclass(frozen=True)
class CondicionConsumo:
    """Lo que vigila una rutina de consumo: el enchufe, los vatios y por cuántos minutos seguidos."""

    enchufe: str
    vatios: float
    minutos: int


MINUTOS_CONSUMO = {DISPARADOR_CONSUMO_BAJO: 3, DISPARADOR_CONSUMO_ALTO: 2, DISPARADOR_ENCHUFE_PRENDIDO: 60}
_VATIOS = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:w\b|watts?|vatios?)", re.IGNORECASE)
_MINUTOS = re.compile(r"(\d+(?:[.,]\d+)?|una|media)\s*(?P<unidad>min\w*|h\b|horas?|hs\b)", re.IGNORECASE)


def clave_accion_previa(herramienta: str, argumentos: Mapping[str, object]) -> str | None:
    """La clave de ACCIONES_PREVIAS de esa acción, o None si no puede empezar una rutina."""
    detalle = argumentos.get("action") or argumentos.get("device")
    return next((c for c in (f"{herramienta}:{detalle}", herramienta) if c in ACCIONES_PREVIAS), None)


def buscar_accion_previa(texto: str) -> str | None:
    """«extender un monitor» (o su clave) → «configure_display:extend»."""
    buscado = normalizar_frase(texto)
    return next((c for c, t in ACCIONES_PREVIAS.items() if buscado == normalizar_frase(t) or texto.strip() == c), None)


def condicion_consumo(texto: str, trigger: str) -> CondicionConsumo:
    """«Cargador · menos de 3 W · 5 min», «cargador, 3 W, 5 min», «ventilador 2 horas». ValueError si no se entiende."""
    texto = " ".join(str(texto or "").split())
    nombre = re.split(r"\s*[·,|]\s*|\s+(?=(?:m[aá]s|menos|durante|por)\b)|\s+(?=\d)|\s+(?=(?:una|media)\s+(?:hora|h)\b)",
                      texto, maxsplit=1)[0].strip()
    if len(nombre) < 2:
        raise ValueError("Decí qué enchufe vigilar (por ejemplo: cargador, 3 W, 5 min).")
    resto = texto[len(nombre):]
    vatios = _VATIOS.search(resto)
    if trigger == DISPARADOR_CONSUMO_ALTO and vatios is None:
        raise ValueError("Decí cuántos vatios (por ejemplo: ventilador, 100 W).")
    # «Terminó de cargar» sin más: menos de 2 W (la IA a veces manda solo el enchufe, 2026-12-22).
    minutos = MINUTOS_CONSUMO.get(trigger, 3)
    tiempo = _MINUTOS.search(_VATIOS.sub(" ", resto))
    if tiempo is not None:
        cantidad = {"una": 1.0, "media": 0.5}.get(tiempo.group(1).casefold()) or float(tiempo.group(1).replace(",", "."))
        minutos = round(cantidad * (1 if tiempo.group("unidad").casefold().startswith("m") else 60))
    if not 1 <= minutos <= 24 * 60:
        raise ValueError("El tiempo tiene que ir de 1 minuto a 24 horas.")
    por_defecto = 2.0 if trigger == DISPARADOR_CONSUMO_BAJO else 0.0
    return CondicionConsumo(nombre, float(vatios.group(1).replace(",", ".")) if vatios else por_defecto, minutos)


def texto_condicion(condicion: CondicionConsumo, trigger: str) -> str:
    """Cómo se guarda y se muestra: «Cargador · menos de 3 W · 5 min»."""
    tiempo = (f"{condicion.minutos // 60} h" if condicion.minutos % 60 == 0 and condicion.minutos >= 60
              else f"{condicion.minutos} min")
    if trigger == DISPARADOR_ENCHUFE_PRENDIDO:
        return f"{condicion.enchufe} · {tiempo}"
    vatios = f"{condicion.vatios:g}".replace(".", ",")
    return f"{condicion.enchufe} · {'menos' if trigger == DISPARADOR_CONSUMO_BAJO else 'más'} de {vatios} W · {tiempo}"


def describir_disparador(
    trigger: str, time: str, days: tuple[int, ...], phrases: tuple[str, ...] = ()
) -> str:
    if trigger in DISPARADORES_CONSUMO and phrases:
        try:
            condicion = condicion_consumo(phrases[0], trigger)
        except ValueError:
            return _TRIGGER_LABELS[trigger]
        tiempo = texto_condicion(condicion, trigger).rsplit(" · ", 1)[1]
        if trigger == DISPARADOR_ENCHUFE_PRENDIDO:
            return f"cuando «{condicion.enchufe}» lleva prendido {tiempo}"
        vatios = f"{condicion.vatios:g}".replace(".", ",")
        return (f"cuando «{condicion.enchufe}» consume {'menos' if trigger == DISPARADOR_CONSUMO_BAJO else 'más'} de "
                f"{vatios} W durante {tiempo}")
    if trigger == DISPARADOR_FRASE:
        return "al decir " + " o ".join(f"«{p}»" for p in phrases) if phrases else "al decir su frase"
    if trigger == DISPARADOR_TRAS_ACCION and phrases:
        return f"después de {ACCIONES_PREVIAS.get(buscar_accion_previa(phrases[0]) or '', phrases[0])}"
    if trigger in DISPARADORES_PROGRAMA:
        programa = phrases[0] if phrases else "un programa"
        return f"al {'abrir' if trigger == DISPARADOR_PROGRAMA_ABIERTO else 'cerrar'} {programa}"
    if trigger == DISPARADOR_CAMARA and phrases:
        return f"al detectar a alguien en la cámara {phrases[0]}"
    if trigger in DISPARADORES_TELE_APP and phrases:
        return f"al {'abrir' if trigger == DISPARADOR_TELE_APP_ABIERTA else 'salir de'} {phrases[0]} en la tele"
    if trigger == DISPARADOR_TELE_ENTRADA and phrases:
        return f"al cambiar la tele a {texto_entrada(phrases[0])}"
    if trigger == DISPARADOR_TELE_SIN_ENTRADA and phrases:
        return f"cuando la tele deja {texto_entrada(phrases[0])} (apagada, una app u otra entrada)"
    if trigger in _TRIGGER_LABELS:
        return _TRIGGER_LABELS[trigger]
    return f"a las {time}, {_routine_days_label(days)}"


def _event_routine_name(trigger: str, programa: str = "") -> str:
    base = {
        DISPARADOR_AURICULARES_CONECTADOS: "Al conectar auriculares",
        DISPARADOR_AURICULARES_DESCONECTADOS: "Al desconectar auriculares",
        DISPARADOR_JUEGO_ABIERTO: "Al abrir un juego",
        DISPARADOR_JUEGO_CERRADO: "Al cerrar un juego",
        DISPARADOR_USB_CONECTADO: "Al conectar un USB",
        DISPARADOR_USB_DESCONECTADO: "Al desconectar un USB",
        DISPARADOR_PROGRAMA_ABIERTO: f"Al abrir {programa}",
        DISPARADOR_PROGRAMA_CERRADO: f"Al cerrar {programa}",
        DISPARADOR_SIN_INTERNET: "Sin internet",
        DISPARADOR_CON_INTERNET: "Volvió internet",
        DISPARADOR_CAMARA: "Alguien en una cámara",
        DISPARADOR_TELE_ENCENDIDA: "Al prender la tele",
        DISPARADOR_TELE_APAGADA: "Al apagar la tele",
        DISPARADOR_TELE_APP_ABIERTA: f"Al abrir {programa or 'una app'} en la tele",
        DISPARADOR_TELE_APP_CERRADA: f"Al salir de {programa or 'una app'} en la tele",
        DISPARADOR_TELE_ENTRADA: f"Tele en {texto_entrada(programa) if programa else 'HDMI'}",
        DISPARADOR_TELE_SIN_ENTRADA: f"Tele fuera de {texto_entrada(programa) if programa else 'HDMI'}",
        DISPARADOR_TELE_PROTECTOR: "Protector de la tele",
        DISPARADOR_SUPRESION_TRABADA: "Supresión de ruido trabada",
        DISPARADOR_CONSUMO_BAJO: f"{programa.split(' · ')[0] or 'Enchufe'}: consume poco",
        DISPARADOR_CONSUMO_ALTO: f"{programa.split(' · ')[0] or 'Enchufe'}: consume mucho",
        DISPARADOR_ENCHUFE_PRENDIDO: f"{programa.split(' · ')[0] or 'Enchufe'}: mucho rato prendido",
        DISPARADOR_PC_PRENDIDA: "Al prender la PC",
        DISPARADOR_TRAS_ACCION: f"Después de {programa or 'una acción'}",
    }.get(trigger, "Rutina")
    existentes = {name.casefold() for _, name, _, _, _ in listar_rutinas()}
    if base.casefold() not in existentes:
        return base
    numero = 2
    while f"{base} {numero}".casefold() in existentes:
        numero += 1
    return f"{base} {numero}"


def _parsear_pasos(remainder: str) -> list[dict[str, object]]:
    steps: list[dict[str, object]] = []
    cursor = 0
    for step_match in _ROUTINE_STEP.finditer(remainder):
        gap = remainder[cursor : step_match.start()]
        if _ACTION_SEPARATOR.fullmatch(gap) is None:
            raise ValueError(
                f"No pude interpretar esta parte de la rutina: «{gap.strip()}»."
            )
        if step_match.group("power") is not None:
            verbo = step_match.group("power_verb").casefold()
            accion = "sleep" if verbo.startswith("susp") else "restart" if verbo.startswith("rein") else "shutdown"
            step = {"tool": "power_control", "arguments": {"action": accion}}
        elif step_match.group("lock") is not None:
            step = {"tool": "lock_computer", "arguments": {}}
        elif step_match.group("media_pause") is not None:
            step = {"tool": "media_control", "arguments": {"action": "pause"}}
        elif step_match.group("media_play") is not None:
            step = {"tool": "media_control", "arguments": {"action": "play"}}
        elif step_match.group("media_next") is not None:
            step = {"tool": "media_control", "arguments": {"action": "next"}}
        elif step_match.group("appvol") is not None:
            app = step_match.group("app").casefold()
            percentage = int(step_match.group("app_percentage"))
            if app in {"sistema", "equipo", "windows"}:
                step = {"tool": "set_system_volume", "arguments": {"percentage": percentage}}
            else:
                step = {"tool": "set_app_volume", "arguments": {"app": app, "percentage": percentage}}
            if not 0 <= percentage <= 100:
                raise ValueError("El volumen de la rutina debe estar entre 0 y 100%.")
        elif step_match.group("volume") is not None:
            percentage = int(step_match.group("percentage"))
            if not 0 <= percentage <= 100:
                raise ValueError("El volumen de la rutina debe estar entre 0 y 100%.")
            step = {
                "tool": "set_system_volume",
                "arguments": {"percentage": percentage},
            }
        elif step_match.group("new_tab") is not None:
            step = {"tool": "open_new_browser_tab", "arguments": {}}
        elif step_match.group("output") is not None:
            device_word = step_match.group("device").casefold()
            device = (
                "speakers"
                if device_word in {"parlantes", "altavoces", "bocinas"}
                else "headphones"
            )
            step = {"tool": "set_output_device", "arguments": {"device": device}}
        else:
            destination = step_match.group("url").rstrip(".!?")
            try:
                normalized_url = normalizar_url_web(destination)
            except ValueError as error:
                raise ValueError(f"No pude validar el sitio web de la rutina: {error}") from error
            step = {
                "tool": "navigate_browser",
                "arguments": {"url": normalized_url},
            }
        steps.append(step)
        cursor = step_match.end()

    if not steps:
        raise ValueError(
            "No reconocí acciones compatibles. Puedes pedir ajustar el volumen "
            "(general o de una aplicación), cambiar la salida de audio, pausar, "
            "reanudar o pasar la música, abrir una pestaña, navegar a una web, "
            "bloquear, apagar, reiniciar o suspender el equipo."
        )
    if _ACTION_SEPARATOR.fullmatch(remainder[cursor:]) is None:
        raise ValueError(
            f"No pude interpretar esta parte de la rutina: «{remainder[cursor:].strip()}»."
        )
    return steps


def _parsear_rutina_evento(
    match: re.Match[str],
    registry: ToolRegistry | None,
    trigger: str | None = None,
) -> RoutineCreationRequest:
    event = (match.groupdict().get("event") or "").casefold()
    trigger = trigger or (
        DISPARADOR_AURICULARES_DESCONECTADOS
        if event.startswith(("des", "apag", "quit"))
        else DISPARADOR_AURICULARES_CONECTADOS
    )
    remainder = match.group("rest")
    automatic = _AUTOMATIC_WORDS.search(remainder) is not None
    remainder = _AUTOMATIC_WORDS.sub(" ", remainder)
    steps = _parsear_pasos(remainder)
    if automatic and registry is not None:
        bloqueantes = acciones_con_permiso((s["tool"] for s in steps), registry)
        if bloqueantes:
            raise _error_automatica(bloqueantes)
    programa = (match.groupdict().get("programa") or "").strip() if trigger in DISPARADORES_PROGRAMA else ""
    return RoutineCreationRequest(
        name=_event_routine_name(trigger, programa),
        time="",
        days=_ALL_DAYS,
        steps_json=json.dumps(steps, ensure_ascii=False, separators=(",", ":")),
        trigger=_TRIGGER_TO_TOOL[trigger],
        automatic=automatic,
        program=programa,
    )


# 2026-12-11: «dentro de 3 horas apaga la tele y la pc» iba a la IA: la tele (antes o después del equipo)
# es un paso tv_control power_off antes del apagado, y el plazo puede ir al principio de la frase.
_TELE_EN_ATAJO = r"(?:la\s+|el\s+)?(?:tele|tv|televisor|televisi[oó]n)"
_POWER_SHORTCUT = re.compile(
    r"^\s*(?:(?:oye\s+)?jarvis[,:\s]+)?(?:por\s+favor\s+)?"
    r"(?P<verbo>apaga|apagar|ap[aá]game|suspende|suspender|reinicia|reiniciar)\s+"
    rf"(?:(?P<tele_antes>{_TELE_EN_ATAJO})\s+y\s+)?"
    r"(?:el\s+|la\s+|mi\s+)?(?:equipo|quipo|pc|ordenador|computadora|compu)"
    rf"(?:\s+y\s+(?P<tele_despues>{_TELE_EN_ATAJO}))?\s+(?P<resto>.+?)\s*[.!?]*$",
    re.IGNORECASE,
)
# «dentro de 3 horas apaga …» / «en media hora, apaga …»: el plazo al principio se pasa al final.
_PLAZO_AL_PRINCIPIO = re.compile(
    r"^\s*(?:(?:oye\s+)?jarvis[,:\s]+)?(?:por\s+favor\s+)?"
    r"(?P<plazo>(?:dentro\s+de|en)\s+[^,]+?)[,\s]+"
    r"(?P<orden>(?:apaga|apagar|ap[aá]game|suspende|suspender|reinicia|reiniciar)\s.+?)\s*[.!?]*$",
    re.IGNORECASE,
)


# 2026-12-18: «apaga la luz de pc y el equipo dentro de 15 minutos», en cualquier orden y repitiendo o no el verbo. La
# luz es un paso ``lights_control off`` antes del apagado; sin decir cuál, todas.
_VERBO_APAGAR = r"(?:apaga|apagar|ap[aá]game|apag[aá])"
_EQUIPO_EN_ATAJO = r"(?:el\s+|la\s+|mi\s+)?(?:equipo|quipo|pc|ordenador|computadora|compu)"
_PLAZO_EN_ATAJO = r"(?=\s+(?:en|dentro|a\s+las?|todos|cada|ma[ñn]ana|hoy|esta)\b)"
_LUZ_EN_ATAJO = (r"(?:tod[ao]s\s+)?(?:las?\s+|los?\s+|el\s+)?(?:luz|luces|focos?|l[aá]mparas?)"
                 r"(?:\s+(?:smart|inteligentes?))?(?:\s+(?:de\s+la\s+|del\s+|de\s+)?(?P<luz>(?!y\b|en\b|dentro\b|a\b)\w+(?:\s+(?!y\b|en\b|dentro\b|a\b)\w+)?))?")
_INICIO_ATAJO = r"^\s*(?:(?:oye\s+)?jarvis[,:\s]+)?(?:por\s+favor\s+)?"
_LUZ_Y_EQUIPO = tuple(re.compile(_INICIO_ATAJO + _VERBO_APAGAR + r"\s+" + cuerpo + r"\s+(?P<resto>.+?)\s*[.!?]*$", re.IGNORECASE)
                      for cuerpo in (
    rf"{_LUZ_EN_ATAJO}\s*(?:,|\s+y)\s+(?:{_VERBO_APAGAR}\s+)?{_EQUIPO_EN_ATAJO}{_PLAZO_EN_ATAJO}",
    rf"{_EQUIPO_EN_ATAJO}\s*(?:,|\s+y)\s+(?:{_VERBO_APAGAR}\s+)?{_LUZ_EN_ATAJO}{_PLAZO_EN_ATAJO}"))


def _luz_y_equipo(text: str) -> tuple[str, str] | None:
    """(la orden solo con el equipo, qué luz) si la frase apaga una luz y el equipo a una hora o en un rato."""
    plazo = _PLAZO_AL_PRINCIPIO.match(text)
    for frase in (text, f"{plazo.group('orden')} {plazo.group('plazo')}" if plazo is not None else ""):
        for patron in _LUZ_Y_EQUIPO:
            m = patron.match(frase)
            if m is None:
                continue
            import jarvis_focos

            luz = (m.group("luz") or "todas").strip()
            try:
                jarvis_focos.elegir(luz, jarvis_focos.cargar())
            except (RuntimeError, ValueError):
                return None  # no hay focos, o ninguno se llama así
            return f"apaga el equipo {m.group('resto')}", luz
    return None


def _coincidir_atajo_energia(text: str) -> re.Match[str] | None:
    coincidencia = _POWER_SHORTCUT.match(text)
    if coincidencia is not None:
        return coincidencia
    plazo = _PLAZO_AL_PRINCIPIO.match(text)
    if plazo is None:
        return None
    return _POWER_SHORTCUT.match(f"{plazo.group('orden')} {plazo.group('plazo')}")
_POWER_NAMES = {"shutdown": "Apagado", "restart": "Reinicio", "sleep": "Suspensión"}


def _dias_recurrentes(texto: str) -> tuple[str | None, str]:
    """Días de «todos los días», «de lunes a viernes» o «los martes y jueves».

    Devuelve ``(días, texto sin esas palabras)``; días es None si no hay recurrencia.
    """
    if _DAY_RANGE.search(texto):
        return "1,2,3,4,5", _DAY_RANGE.sub(" ", texto, count=1)
    if _EVERY_DAY.search(texto):
        return _ALL_DAYS, _EVERY_DAY.sub(" ", texto, count=1)
    numeros = {"lunes": 1, "martes": 2, "miercoles": 3, "jueves": 4, "viernes": 5, "sabado": 6, "domingo": 7}
    encontrados = {
        numeros[m.group(1).casefold().replace("é", "e").replace("á", "a").removesuffix("s")
                if m.group(1).casefold().endswith(("bados", "ingos"))
                else m.group(1).casefold().replace("é", "e").replace("á", "a")]
        for m in _WEEKDAY.finditer(texto)
    }
    if encontrados:
        # Quitar solo la expresión de días («los martes y jueves»), no el resto
        # de la frase («a las 4 de la mañana»).
        texto = _FRASE_DIAS.sub(" ", texto)
        return ",".join(map(str, sorted(encontrados))), texto
    return None, texto


_DIA = r"(?:lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bados?|domingos?)"
_FRASE_DIAS = re.compile(
    rf"\b(?:(?:todos\s+)?(?:los|el)\s+|cada\s+)?{_DIA}(?:\s*(?:,|y)\s*(?:(?:los|el)\s+)?{_DIA})*\b",
    re.IGNORECASE,
)


_DIAS_EN_NOMBRE = re.compile(
    rf"[\s.,;:]+(?=(?:de\s+)?lunes\s+a\s+viernes\b|todos\s+los\s+d[ií]as\b|cada\s+d[ií]a\b"
    rf"|(?:(?:todos\s+)?(?:los|el)\s+|cada\s+)?{_DIA}\b)",
    re.IGNORECASE,
)


_DE_FRASE_DIAS = re.compile(r"(?:\b(?:de|a)\s+)?" + _FRASE_DIAS.pattern, re.IGNORECASE)


def _separar_dias_del_nombre(nombre: str) -> tuple[str, str]:
    """(nombre, días) si el nombre termina con una expresión de días; si no, (nombre, "")."""
    m = _DIAS_EN_NOMBRE.search(nombre)
    if m is None or not nombre[:m.start()].strip(" ,.;:"):
        return nombre, ""
    return nombre[:m.start()], nombre[m.end():]


def _nombre_libre(base: str) -> str:
    existentes = {name.casefold() for _, name, _, _, _ in listar_rutinas()}
    if base.casefold() not in existentes:
        return base
    numero = 2
    while f"{base} {numero}".casefold() in existentes:
        numero += 1
    return f"{base} {numero}"


def _parsear_atajo_energia(
    match: re.Match[str], ahora: datetime | None = None, luz: str | None = None
) -> RoutineCreationRequest | None:
    """«apaga el equipo a las 2» (una vez), «… todos los días a las 23:30» o
    «suspende el equipo dentro de 10 minutos» (una vez, a la hora en que se cumplen)."""
    import jarvis_reminders

    verbo = match.group("verbo").casefold()
    accion = "sleep" if verbo.startswith("susp") else "restart" if verbo.startswith("rein") else "shutdown"
    tele = bool(match.group("tele_antes") or match.group("tele_despues"))
    if tele and accion != "shutdown":
        return None  # «reinicia la tele y la pc …»: que lo interprete el modelo
    pasos_lista: list[dict[str, object]] = [{"tool": "tv_control", "arguments": {"action": "power_off"}}] if tele else []
    if luz:
        pasos_lista.append({"tool": "lights_control", "arguments": {"action": "off", "light": luz}})
    pasos_lista.append({"tool": "power_control", "arguments": {"action": accion}})
    tambien = " de tele y PC" if tele else " de luz y PC" if luz else ""
    pasos = json.dumps(pasos_lista, separators=(",", ":"))
    dias, resto = _dias_recurrentes(match.group("resto"))
    normalizado, _ = jarvis_reminders._normalizar_con_mapa(resto)
    ahora = ahora or datetime.now()
    relativo = re.fullmatch(rf"(?:en|dentro\s+de)\s+(?:unos?\s+)?({jarvis_reminders.DURACION})", normalizado.strip())
    if relativo is not None:
        if dias is not None:
            return None  # «todos los días dentro de 10 minutos» no tiene sentido
        segundos = jarvis_reminders.segundos_de(relativo.group(1))
        if segundos <= 0:
            return None
        import jarvis_power

        # Al segundo: la rutina arranca la cuenta atrás de 60 s antes, para que el equipo se
        # apague justo al cumplirse el tiempo pedido (si falta menos, arranca enseguida).
        objetivo = (ahora + timedelta(seconds=segundos)).replace(microsecond=0)
        inicio = max(objetivo - timedelta(seconds=jarvis_power.CUENTA_ATRAS_RUTINA),
                     ahora.replace(microsecond=0) + timedelta(seconds=2))
        objetivo = inicio + timedelta(seconds=jarvis_power.CUENTA_ATRAS_RUTINA)
        return RoutineCreationRequest(
            name=_nombre_libre(f"{_POWER_NAMES[accion]}{tambien} {objetivo:%H:%M:%S}"),
            time=f"{inicio:%H:%M:%S}",
            days=str(inicio.isoweekday()),
            steps_json=pasos,
            once=True,
        )
    cuando = re.search(jarvis_reminders.CUANDO_ABS, normalizado)
    if cuando is None:
        return None
    sobrante = (normalizado[: cuando.start()] + normalizado[cuando.end():]).strip()
    if sobrante:
        return None  # hay más cosas en la frase: que lo interprete el modelo
    una_vez = dias is None
    # «todos los días a las 8» son las 8, aunque ahora falte menos para las 20.
    momento = jarvis_reminders.momento_de(cuando, ahora if una_vez else ahora.replace(hour=0, minute=0, second=0, microsecond=0))
    hora = f"{momento.hour:02d}:{momento.minute:02d}"
    return RoutineCreationRequest(
        name=_nombre_libre(f"{_POWER_NAMES[accion]}{tambien} {hora}"),
        time=hora,
        days=str(momento.isoweekday()) if una_vez else dias,
        steps_json=pasos,
        once=una_vez,
    )


def detectar_disparador(text: str) -> tuple[str, str, str, bool] | None:
    """«Cuando abra Spotify, poné el volumen al 20» → (disparador, programa, resto, automática),
    sin interpretar los pasos (la app los arma con sus órdenes directas, que entienden el voseo)."""
    for patron, elegir in (
        (_PC_ROUTINE, lambda m: DISPARADOR_PC_PRENDIDA),
        (_USB_ROUTINE, lambda m: DISPARADOR_USB_DESCONECTADO if m.group("sacar") else DISPARADOR_USB_CONECTADO),
        (_NET_ROUTINE, lambda m: DISPARADOR_SIN_INTERNET if m.group("sin") else DISPARADOR_CON_INTERNET),
        (_EVENT_ROUTINE, lambda m: DISPARADOR_AURICULARES_DESCONECTADOS
         if (m.group("event") or "").casefold().startswith(("des", "apag", "quit")) else DISPARADOR_AURICULARES_CONECTADOS),
        (_GAME_ROUTINE, lambda m: DISPARADOR_JUEGO_CERRADO if (m.group("cerrar") or m.group("dejar"))
         else DISPARADOR_JUEGO_ABIERTO),
        (_CAMERA_ROUTINE, lambda m: DISPARADOR_CAMARA),
        (_CONSUMO_ROUTINE, lambda m: DISPARADOR_CONSUMO_BAJO),
        (_PROGRAM_ROUTINE, lambda m: DISPARADOR_PROGRAMA_CERRADO if m.group("cerrar") else DISPARADOR_PROGRAMA_ABIERTO),
    ):
        m = patron.search(text)
        if m is None:
            continue
        if patron is _CONSUMO_ROUTINE:
            detectado = _rutina_de_consumo(m)
            if detectado is None:
                continue
            return detectado
        if patron is _CAMERA_ROUTINE:
            camara = (m.group("programa") or m.group("programa2") or "").strip()
            resto = (m.group("rest") or m.group("rest2") or "")
            automatica = _AUTOMATIC_WORDS.search(resto) is not None
            return DISPARADOR_CAMARA, camara, _AUTOMATIC_WORDS.sub(" ", resto).strip(" ,.;:"), automatica
        programa = (m.groupdict().get("programa") or "").strip()
        if patron is _PROGRAM_ROUTINE and re.search(r"\b(?:juego|videojuego|partida)\b", programa, re.IGNORECASE):
            continue
        resto = m.group("rest")
        automatica = _AUTOMATIC_WORDS.search(resto) is not None
        return elegir(m), programa, _AUTOMATIC_WORDS.sub(" ", resto).strip(" ,.;:"), automatica
    return None


_INICIO_DE_RUTINA = re.compile(
    r"^\W*(?:(?:hey\s+|oye\s+)?jarvis\W+)?(?:cuando|cada\s+vez\s+que|siempre\s+que|cada\s+(?:d[ií]a|noche|ma[ñn]ana|hora)"
    r"|todos\s+los|todas\s+las|de\s+lunes\s+a)\b", re.IGNORECASE)


_HAY_PLAZO = re.compile(r"\b(?:en|dentro|a\s+las?|todos|cada|ma[ñn]ana|hoy|esta|medianoche|mediod[ií]a)\b", re.IGNORECASE)


def es_creacion(text: str) -> bool:
    """¿La frase arma una rutina o un apagado para más tarde? Entonces va entera: sus pasos no son órdenes para
    ahora («apagar la pc y apagar la luz dentro de 15 minutos» no es «apagar la pc» ya)."""
    return bool(_CREATE_ROUTINE_INTENT.search(text) or _INICIO_DE_RUTINA.search(text)
                or detectar_disparador(text) is not None or _luz_y_equipo(text) is not None
                # Sin una hora («apagá la pc, la tele y la luz») son órdenes para ahora (2026-12-31: iban a la IA).
                or (_HAY_PLAZO.search(text) is not None and _coincidir_atajo_energia(text) is not None))


def solicitud_de_evento(trigger: str, programa: str, pasos: list[dict[str, object]],
                        automatica: bool = False) -> RoutineCreationRequest:
    return RoutineCreationRequest(
        name=_event_routine_name(trigger, programa), time="", days=_ALL_DAYS,
        steps_json=json.dumps(pasos, ensure_ascii=False, separators=(",", ":")),
        trigger=_TRIGGER_TO_TOOL[trigger], automatic=automatica, program=programa,
    )


def parsear_solicitud_creacion(
    text: str,
    registry: ToolRegistry | None = None,
) -> RoutineCreationRequest | None:
    consumo = _CONSUMO_ROUTINE.search(text)
    if consumo is not None and _rutina_de_consumo(consumo) is not None:
        # Sus pasos («apagalo y avisame») los arma la app con las órdenes directas (_rutina_de_evento_con_ordenes), como
        # los de «cuando abra Spotify…».
        raise ValueError("Los pasos de una rutina de consumo se arman con las órdenes directas.")
    event_match = _EVENT_ROUTINE.search(text)
    if event_match is not None:
        return _parsear_rutina_evento(event_match, registry)
    usb_match = _USB_ROUTINE.search(text)
    if usb_match is not None:
        return _parsear_rutina_evento(
            usb_match, registry, DISPARADOR_USB_DESCONECTADO if usb_match.group("sacar") else DISPARADOR_USB_CONECTADO)
    net_match = _NET_ROUTINE.search(text)
    if net_match is not None:
        return _parsear_rutina_evento(
            net_match, registry, DISPARADOR_SIN_INTERNET if net_match.group("sin") else DISPARADOR_CON_INTERNET)
    game_match = _GAME_ROUTINE.search(text)
    if game_match is None:
        program_match = _PROGRAM_ROUTINE.search(text)
        if program_match is not None and not re.search(r"\b(?:juego|videojuego|partida)\b", program_match.group("programa"),
                                                       re.IGNORECASE):
            return _parsear_rutina_evento(
                program_match, registry,
                DISPARADOR_PROGRAMA_CERRADO if program_match.group("cerrar") else DISPARADOR_PROGRAMA_ABIERTO)
    if game_match is not None:
        return _parsear_rutina_evento(
            game_match, registry,
            DISPARADOR_JUEGO_CERRADO if (game_match.group("cerrar") or game_match.group("dejar"))
            else DISPARADOR_JUEGO_ABIERTO,
        )

    con_luz = _luz_y_equipo(text)
    power_match = _coincidir_atajo_energia(con_luz[0] if con_luz is not None else text)
    if power_match is not None:
        try:
            atajo = _parsear_atajo_energia(power_match, luz=con_luz[1] if con_luz is not None else None)
        except ValueError as error:
            raise ValueError(f"No pude interpretar la hora: {error}") from error
        if atajo is not None:
            return atajo

    if _CREATE_ROUTINE_INTENT.search(text) is None:
        return None

    match = _CREATE_ROUTINE_HEADER.search(text)
    if match is None:
        raise ValueError(
            "Para crear una rutina, indica un nombre y una hora, por ejemplo: "
            "«Programa una rutina llamada Inicio a las 09:00»."
        )

    # «llamada Publicación LinkedIn. Todos los miércoles y los viernes a las 17:00»: los días que quedaron
    # dentro del nombre son días, no nombre (2026-11-25: la rutina salió «todos los días»).
    nombre, dias_en_nombre = _separar_dias_del_nombre(match.group("name"))
    name = _validate_name(nombre.strip(" ,.;:"))
    hour = int(match.group("hour"))
    if match.group("minute"):
        minute = int(match.group("minute"))
    else:
        minute = {"media": 30, "cuarto": 15}.get((match.group("fraction") or "").casefold(), 0)
    periodo = (match.group("period") or match.group("ampm") or "").casefold()
    if periodo in {"tarde", "noche", "pm"} and hour < 12:
        hour += 12
    elif periodo in {"mañana", "manana", "madrugada", "am"} and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
        raise ValueError("La hora debe estar entre 00:00 y 23:59.")
    scheduled_time = f"{hour:02d}:{minute:02d}"

    remainder = dias_en_nombre + " " + text[match.end() :]
    automatic = _AUTOMATIC_WORDS.search(remainder) is not None
    remainder = _AUTOMATIC_WORDS.sub(" ", remainder)
    day_range = _DAY_RANGE.search(remainder)
    every_day = _EVERY_DAY.search(remainder)
    weekday_matches = list(_WEEKDAY.finditer(remainder))
    if day_range is not None:
        days = "1,2,3,4,5"
        remainder = _DAY_RANGE.sub(" ", remainder, count=1)
    elif every_day is not None:
        days = _ALL_DAYS
        remainder = _EVERY_DAY.sub(" ", remainder, count=1)
    elif weekday_matches:
        day_numbers = {
            "lunes": 1,
            "martes": 2,
            "miercoles": 3,
            "jueves": 4,
            "viernes": 5,
            "sabado": 6,
            "domingo": 7,
        }
        selected: set[int] = set()
        for day_match in weekday_matches:
            day_name = (
                day_match.group(1)
                .casefold()
                .replace("é", "e")
                .replace("á", "a")
            )
            if day_name.endswith(("bados", "ingos")):
                day_name = day_name[:-1]  # «los sábados», «los domingos»
            selected.add(day_numbers[day_name])
        days = ",".join(map(str, sorted(selected)))
        # También «los» de «los sábados» y el «de»/«a» que los precede («a las 8 de los lunes»), no
        # todos los «a» de la frase (2026-11-25: «navegar a linkedin.com» perdía el «a»).
        remainder = _DE_FRASE_DIAS.sub(" ", remainder)
    else:
        days = _ALL_DAYS

    steps = _parsear_pasos(remainder)
    if automatic and registry is not None:
        bloqueantes = acciones_con_permiso((s["tool"] for s in steps), registry)
        if bloqueantes:
            raise _error_automatica(bloqueantes)

    return RoutineCreationRequest(
        name=name,
        time=scheduled_time,
        days=days,
        steps_json=json.dumps(steps, ensure_ascii=False, separators=(",", ":")),
        automatic=automatic,
    )


def crear_rutina(
    name: str,
    time: str,
    days: str,
    steps_json: str,
    registry: ToolRegistry,
    *,
    trigger: str = "time",
    automatic: bool = False,
    once: bool = False,
    phrases: Iterable[str] = (),
) -> int:
    """``once``: se desactiva sola tras ejecutarse (p. ej. «apaga el equipo a las 2»).
    ``phrases``: frases que activan una rutina con disparador «frase»."""
    name = _validate_name(name)
    trigger = _validate_trigger(trigger)
    if trigger == DISPARADOR_HORA:
        time = _validate_time(time)
    else:
        time = ""
    frases_json = _validate_phrases(phrases, trigger)
    days = _validate_days(days or _ALL_DAYS)
    steps_json = _validate_steps_json(steps_json, registry)
    if automatic:
        bloqueantes = acciones_con_permiso(
            (step["tool"] for step in json.loads(steps_json)), registry
        )
        if bloqueantes:
            raise _error_automatica(bloqueantes)
    permission = PERMISO_AUTOMATICA if automatic else PERMISO_PREGUNTAR
    with core.conexion_db() as connection:
        existing = connection.execute(
            "SELECT id FROM rutinas WHERE nombre = ? COLLATE NOCASE",
            (name,),
        ).fetchone()
        if existing is not None:
            raise ValueError(f"Ya existe una rutina llamada «{name}».")
        if trigger == DISPARADOR_FRASE:
            _comprobar_frases_libres(connection, frases_json, None)
        cursor = connection.execute(
            "INSERT INTO rutinas (nombre, hora, accion, activa, dias_semana, "
            "disparador, modo_permiso, una_vez, frases) VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?)",
            (name, time, steps_json, days, trigger, permission, int(bool(once)), frases_json),
        )
        return int(cursor.lastrowid)


def actualizar_rutina(
    identifier: int,
    name: str,
    time: str,
    days: str,
    steps_json: str,
    registry: ToolRegistry,
    *,
    trigger: str = "time",
    automatic: bool = False,
    once: bool = False,
    phrases: Iterable[str] = (),
) -> None:
    """Reemplaza la configuración de una rutina (formulario de edición)."""
    name = _validate_name(name)
    trigger = _validate_trigger(trigger)
    time = _validate_time(time) if trigger == DISPARADOR_HORA else ""
    days = _validate_days(days or _ALL_DAYS)
    steps_json = _validate_steps_json(steps_json, registry)
    frases_json = _validate_phrases(phrases, trigger)
    if automatic:
        bloqueantes = acciones_con_permiso((s["tool"] for s in json.loads(steps_json)), registry)
        if bloqueantes:
            raise _error_automatica(bloqueantes)
    with core.conexion_db() as connection:
        otro = connection.execute(
            "SELECT id FROM rutinas WHERE nombre = ? COLLATE NOCASE AND id <> ?",
            (name, identifier),
        ).fetchone()
        if otro is not None:
            raise ValueError(f"Ya existe otra rutina llamada «{name}».")
        if trigger == DISPARADOR_FRASE:
            _comprobar_frases_libres(connection, frases_json, identifier)
        cursor = connection.execute(
            "UPDATE rutinas SET nombre = ?, hora = ?, accion = ?, dias_semana = ?, "
            "disparador = ?, modo_permiso = ?, una_vez = ?, frases = ?, ultima_ejecucion = NULL "
            "WHERE id = ?",
            (
                name, time, steps_json, days, trigger,
                PERMISO_AUTOMATICA if automatic else PERMISO_PREGUNTAR,
                int(bool(once)), frases_json, identifier,
            ),
        )
        if cursor.rowcount != 1:
            raise ValueError("No encontré esa rutina.")


def normalizar_frase(texto: str) -> str:
    """Forma comparable de una frase: sin tildes, signos ni «Hey Jarvis» delante."""
    import unicodedata

    texto = unicodedata.normalize("NFKD", texto.casefold())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = re.sub(r"[^a-z0-9]+", " ", texto).strip()
    return re.sub(r"^(?:(?:hey|oye|ey)\s+)?(?:jarvis\s+)?(?:por\s+favor\s+)?", "", texto).strip()


def _validate_phrases(phrases: Iterable[str], trigger: str) -> str:
    frases: list[str] = []
    vistas: set[str] = set()
    for frase in phrases or ():
        frase = " ".join(str(frase).split())
        if trigger in DISPARADORES_TELE_HDMI and numero_entrada(frase) is not None:
            frase = texto_entrada(frase)  # «2» → «HDMI 2» (y así pasa el mínimo de 3 letras)
        clave = normalizar_frase(frase)
        if not clave:
            continue
        if len(clave) < 3 or len(frase) > 80:
            raise ValueError(f"La frase «{frase}» debe tener entre 3 y 80 caracteres.")
        if clave not in vistas:
            vistas.add(clave)
            frases.append(frase)
    if trigger == DISPARADOR_FRASE and not frases:
        raise ValueError("Indica al menos una frase para activar el comando.")
    if trigger in DISPARADORES_PROGRAMA:
        if not frases:
            raise ValueError("Indica qué programa (por ejemplo, Spotify).")
        frases = frases[:1]
    elif trigger in DISPARADORES_TELE_HDMI:
        if frases and numero_entrada(frases[0]) is None:
            raise ValueError("La entrada de la tele debe ser HDMI 1, 2, 3 o 4.")
        frases = frases[:1]
    elif trigger in DISPARADORES_CONSUMO:
        if not frases:
            raise ValueError("Decí qué enchufe vigilar y cuánto (por ejemplo: cargador, 3 W, 5 min).")
        condicion = condicion_consumo(frases[0], trigger)
        import jarvis_enchufes

        try:  # con el nombre que tiene en Jarvis («cargador» → «Cargador»)
            elegidos = jarvis_enchufes.elegir(condicion.enchufe, jarvis_enchufes.cargar())
        except (jarvis_enchufes.EnchufesNoConfigurados, jarvis_enchufes.EnchufeNoEncontrado) as error:
            raise ValueError(str(error)) from error
        if len(elegidos) != 1:
            raise ValueError(f"«{condicion.enchufe}» nombra a más de un enchufe: decí cuál.")
        condicion = CondicionConsumo(elegidos[0].nombre, condicion.vatios, condicion.minutos)
        frases = [texto_condicion(condicion, trigger)]
    elif trigger == DISPARADOR_TRAS_ACCION:
        clave = buscar_accion_previa(frases[0]) if frases else None
        if clave is None:
            raise ValueError("Elegí después de qué acción: " + ", ".join(ACCIONES_PREVIAS.values()) + ".")
        frases = [ACCIONES_PREVIAS[clave]]
    elif trigger in DISPARADORES_CON_FILTRO:
        frases = frases[:1]  # qué cámara o qué app, opcional
    elif trigger != DISPARADOR_FRASE:
        frases = []
    return json.dumps(frases, ensure_ascii=False)


def _comprobar_frases_libres(connection, frases_json: str, propio: int | None) -> None:
    nuevas = {normalizar_frase(f) for f in json.loads(frases_json)}
    if not nuevas:
        return
    for identifier, name, frases in connection.execute(
        "SELECT id, nombre, frases FROM rutinas WHERE disparador = ?", (DISPARADOR_FRASE,)
    ).fetchall():
        if propio is not None and int(identifier) == propio:
            continue
        usadas = {normalizar_frase(f) for f in _leer_frases(frases)}
        repetidas = nuevas & usadas
        if repetidas:
            raise ValueError(f"La frase «{sorted(repetidas)[0]}» ya la usa la rutina «{name}».")


def _leer_frases(valor: object) -> tuple[str, ...]:
    try:
        datos = json.loads(str(valor or "[]"))
    except json.JSONDecodeError:
        return ()
    return tuple(str(f) for f in datos if isinstance(f, str)) if isinstance(datos, list) else ()


_NUMEROS_VOZ = {
    "0": "cero", "1": "uno", "2": "dos", "3": "tres", "4": "cuatro", "5": "cinco",
    "6": "seis", "7": "siete", "8": "ocho", "9": "nueve", "10": "diez",
}
# Grafías que suenan igual en español: el STT escribe «dosca» por «2K» o junta palabras
# («Modulgaming» por «modo gaming»).
_MISMO_SONIDO = (("qu", "k"), ("c", "k"), ("ka", "k"), ("z", "s"), ("v", "b"), ("h", ""), ("ll", "y"))
PARECIDO_MINIMO = 0.85
MARGEN_PARECIDO = 0.05


def clave_sonido(texto: str) -> str:
    """Forma «por sonido» de una frase: números en letras, sin espacios y con las
    letras que suenan igual unificadas («Modo gaming 2K» ≈ «Modulgaming dosca»)."""
    partes = []
    for palabra in normalizar_frase(texto).split():
        m = re.fullmatch(r"(\d+)([a-z]*)", palabra)
        if m and m.group(1) in _NUMEROS_VOZ:
            palabra = _NUMEROS_VOZ[m.group(1)] + m.group(2)
        partes.append(palabra)
    clave = "".join(partes)
    for antes, despues in _MISMO_SONIDO:
        clave = clave.replace(antes, despues)
    return clave


def elegir_por_frase(texto: str, candidatas: list[tuple[object, tuple[str, ...]]]):
    """La candidata cuya frase coincide con lo dicho: exacta o, si no hay, la única
    que se le parece mucho por sonido (el STT a veces escribe mal la frase)."""
    from difflib import SequenceMatcher

    clave = normalizar_frase(texto)
    if len(clave) < 3:
        return None
    for candidata, frases in candidatas:
        if clave in {normalizar_frase(f) for f in frases}:
            return candidata
    sonido = clave_sonido(texto)
    if len(sonido) < 6:
        return None
    puntajes = []
    for candidata, frases in candidatas:
        mejor = max((SequenceMatcher(None, sonido, clave_sonido(f)).ratio()
                     for f in frases if len(clave_sonido(f)) >= 6), default=0.0)
        puntajes.append((mejor, candidata))
    puntajes.sort(key=lambda par: par[0], reverse=True)
    if not puntajes or puntajes[0][0] < PARECIDO_MINIMO:
        return None
    if len(puntajes) > 1 and puntajes[0][0] - puntajes[1][0] < MARGEN_PARECIDO:
        return None  # dos rutinas se parecen igual: mejor no adivinar
    logging.info("Frase de rutina reconocida por parecido (%.2f).", puntajes[0][0])
    return puntajes[0][1]


_DESHACER = re.compile(
    r"^(?:desactiva|desactivar|desactivame|quita|quitar|quitame|sal|salir|salte|sali|apaga|apagar"
    r"|deshaz|deshacer|termina|terminar|cierra|cerrar|cancela|cancelar|anula|anular)"
    r"\s+(?:(?:de|del|el|la)\s+)?(?P<resto>.+)$"
)


def frase_a_deshacer(texto: str) -> str | None:
    """«Desactiva el modo gaming 2K» → «modo gaming 2k»; None si no es una orden así."""
    m = _DESHACER.fullmatch(normalizar_frase(texto))
    return m.group("resto") if m else None


def buscar_rutina_por_frase(texto: str) -> Routine | None:
    """Rutina activa cuya frase coincide con lo dicho o escrito (ver ``elegir_por_frase``)."""
    if len(normalizar_frase(texto)) < 3:
        return None
    with core.conexion_db() as connection:
        filas = connection.execute(
            "SELECT id, nombre, hora, accion, dias_semana, disparador, modo_permiso, frases "
            "FROM rutinas WHERE activa = 1 AND disparador = ? ORDER BY id",
            (DISPARADOR_FRASE,),
        ).fetchall()
        fila = elegir_por_frase(texto, [(f, _leer_frases(f[7])) for f in filas])
        if fila is None:
            return None
        frases = _leer_frases(fila[7])
        rutina = _routine_from_row(connection, fila[:7])
        if rutina is None:
            return None
        return Routine(
            rutina.identifier, rutina.name, rutina.time, rutina.days,
            rutina.steps, rutina.trigger, rutina.permission, frases,
        )


def frases_de_rutinas() -> list[str]:
    """Las frases de las rutinas activas (pista de vocabulario para el STT)."""
    with core.conexion_db() as connection:
        filas = connection.execute(
            "SELECT frases FROM rutinas WHERE activa = 1 AND disparador = ? ORDER BY id",
            (DISPARADOR_FRASE,),
        ).fetchall()
    return [frase for (valor,) in filas for frase in _leer_frases(valor)]


def _routine_from_row(connection, row) -> Routine | None:
    identifier, name, scheduled_time, actions_json, days_value, trigger, permission = row
    try:
        days = _parse_days(str(days_value))
        steps = _decode_steps(str(actions_json))
    except ValueError:
        logging.exception(
            "Se desactivó la rutina %s porque tiene una configuración inválida.",
            name,
        )
        connection.execute("UPDATE rutinas SET activa = 0 WHERE id = ?", (identifier,))
        return None
    return Routine(
        int(identifier),
        str(name),
        str(scheduled_time),
        days,
        steps,
        str(trigger),
        str(permission),
    )


def rutinas_para_evento(trigger: str, valor: str = "") -> list[Routine]:
    """Rutinas activas asociadas a un evento (p. ej. auriculares conectados). Para los de
    programa, ``valor`` es el proceso que se abrió o cerró («spotify»)."""
    if trigger not in DISPARADORES_EVENTO:
        raise ValueError(f"Evento desconocido: {trigger}")
    routines: list[Routine] = []
    with core.conexion_db() as connection:
        rows = connection.execute(
            "SELECT id, nombre, hora, accion, dias_semana, disparador, modo_permiso, frases "
            "FROM rutinas WHERE activa = 1 AND disparador = ? ORDER BY id",
            (trigger,),
        ).fetchall()
        for row in rows:
            frases = _leer_frases(row[7])
            if trigger in DISPARADORES_PROGRAMA and not any(programa_coincide(valor, f) for f in frases):
                continue
            if trigger == DISPARADOR_CAMARA and frases and not any(camara_coincide(valor, f) for f in frases):
                continue
            if trigger in DISPARADORES_TELE_APP and frases and not any(app_tele_coincide(valor, f) for f in frases):
                continue
            if trigger == DISPARADOR_TELE_ENTRADA and frases and not any(
                    numero_entrada(valor) is not None and numero_entrada(valor) == numero_entrada(f) for f in frases):
                continue
            if trigger == DISPARADOR_TELE_SIN_ENTRADA and not dejo_la_entrada(valor, frases[0] if frases else ""):
                continue
            if trigger == DISPARADOR_TRAS_ACCION and valor not in {buscar_accion_previa(f) for f in frases}:
                continue
            if trigger in DISPARADORES_CONSUMO and not valor.endswith(f"|#{row[0]}"):
                continue  # cada una tiene su propia condición: el vigía dice cuál se cumplió
            routine = _routine_from_row(connection, row[:7])
            if routine is not None:
                routines.append(routine)
    return routines


def dejo_la_entrada(cambio: str, filtro: str) -> bool:
    """``cambio``: «ahora|antes» («|hdmi2»: apagada, en una app o en el inicio, y antes en HDMI 2; antes «?»: no se
    sabía). ``filtro``: la entrada que importa («HDMI 2»; vacío, cualquiera)."""
    ahora, _, antes = cambio.partition("|")
    if not filtro:
        return not ahora and bool(antes)
    entrada = numero_entrada(filtro)
    return numero_entrada(ahora) != entrada and (antes == "?" or numero_entrada(antes) == entrada)


def hay_rutinas_activas(trigger: str) -> bool:
    """¿Alguna rutina activa con ese disparador? (p. ej. para no preguntar la entrada de la tele de más)."""
    with core.conexion_db() as connection:
        return connection.execute(
            "SELECT 1 FROM rutinas WHERE activa = 1 AND disparador = ? LIMIT 1", (trigger,)).fetchone() is not None


def camara_coincide(camara: str, filtro: str) -> bool:
    """``camara``: cómo se describe la que detectó («GEOTEK 77 frente»); ``filtro``: lo que eligió el usuario
    («frente», «la 77», «cámara del frente»)."""
    palabras = set(normalizar_frase(camara).split())
    pedido = [p for p in normalizar_frase(filtro).split()
              if p not in {"la", "el", "de", "del", "camara", "camaras", "en"}]
    return bool(pedido) and all(p in palabras for p in pedido)


def _clave_app(texto: str) -> str:
    return normalizar_frase(texto.replace("+", " plus")).replace(" ", "")


def app_tele_coincide(app: str, filtro: str) -> bool:
    """``app``: la que se abrió o cerró, «Nombre|paquete» («YouTube|com.google.android.youtube.tv»);
    ``filtro``: lo que eligió el usuario («youtube», «Disney Plus»)."""
    clave = _clave_app(filtro)
    if len(clave) < 2:
        return False
    nombre, _, paquete = app.partition("|")
    if _clave_app(nombre) == clave or (len(clave) >= 4 and _clave_app(nombre).startswith(clave)):
        return True
    return paquete.casefold() == filtro.strip().casefold() or (
        len(clave) >= 4 and clave in re.sub(r"[^a-z0-9]", "", paquete.casefold()))


def numero_entrada(texto: str) -> int | None:
    """«HDMI 2», «hdmi2», «2» → 2 (1 a 4); otra cosa, None."""
    numero = re.fullmatch(r"\s*(?:(?:la\s+)?(?:entrada\s+)?hdmi\s*)?([1-4])\s*", str(texto).casefold())
    return int(numero.group(1)) if numero else None


def texto_entrada(texto: str) -> str:
    numero = numero_entrada(texto)
    return f"HDMI {numero}" if numero else str(texto)


def programa_coincide(proceso: str, nombre: str) -> bool:
    """«Spotify.exe» con «Spotify»; «msedge» con «Edge»; «Google Chrome» con «chrome»."""
    tallo = normalizar_frase(proceso).removesuffix(" exe").replace(" ", "")
    clave = normalizar_frase(nombre).replace(" ", "")
    if not tallo or not clave:
        return False
    alias = {"googlechrome": "chrome", "microsoftedge": "msedge", "edge": "msedge", "blocdenotas": "notepad",
             "calculadora": "win32calc", "visualstudiocode": "code", "vscode": "code"}
    clave = alias.get(clave, clave)
    return tallo == clave or (len(clave) >= 4 and (tallo.startswith(clave) or clave.startswith(tallo)))


def programas_vigilados() -> set[str]:
    """Programas con rutinas «al abrir / al cerrar» activas (para no vigilar de más)."""
    with core.conexion_db() as connection:
        filas = connection.execute(
            "SELECT frases FROM rutinas WHERE activa = 1 AND disparador IN (?, ?)",
            tuple(DISPARADORES_PROGRAMA),
        ).fetchall()
    return {f for (valor,) in filas for f in _leer_frases(valor)}


# Margen para una rutina que no se revisó justo a su hora (Jarvis ocupado, la confirmación
# de guardado tardó…). Con 59 s, las de HH:MM salen durante su minuto como siempre y nunca
# después; las de HH:MM:SS, en el minuto siguiente a su segundo.
MARGEN_VENCIDA = timedelta(seconds=59)


def momento_programado(hora: str, ahora: datetime) -> datetime | None:
    """Fecha y hora de hoy (o de ayer, pasada la medianoche) para «HH:MM» o «HH:MM:SS»."""
    try:
        partes = [int(x) for x in hora.split(":")]
        momento = ahora.replace(hour=partes[0], minute=partes[1],
                                second=partes[2] if len(partes) > 2 else 0, microsecond=0)
    except (ValueError, IndexError):
        return None
    if momento - ahora > timedelta(hours=12):  # «23:59:50» revisado a las 00:00:20
        momento -= timedelta(days=1)
    return momento


def reclamar_rutinas_vencidas(ahora: datetime | None = None) -> list[Routine]:
    """Rutinas por hora que vencieron hace menos de ``MARGEN_VENCIDA`` y no corrieron ese día."""
    now = ahora or datetime.now().astimezone()
    minutos = {(now - timedelta(minutes=m)).strftime("%H:%M") for m in range(3)}
    due: list[Routine] = []
    with core.conexion_db() as connection:
        rows = connection.execute(
            "SELECT id, nombre, hora, accion, dias_semana, disparador, modo_permiso, ultima_ejecucion "
            "FROM rutinas WHERE activa = 1 AND disparador = 'hora' AND substr(hora, 1, 5) IN "
            f"({','.join('?' * len(minutos))}) ORDER BY id",
            tuple(sorted(minutos)),
        ).fetchall()
        for *row, ultima in rows:
            momento = momento_programado(str(row[2]), now)
            if momento is None or not timedelta(0) <= now - momento <= MARGEN_VENCIDA:
                continue
            date_key = momento.date().isoformat()
            if ultima == date_key:
                continue
            routine = _routine_from_row(connection, row)
            if routine is None or momento.isoweekday() not in routine.days:
                continue
            cursor = connection.execute(
                "UPDATE rutinas SET ultima_ejecucion = ?, "
                "activa = CASE WHEN una_vez = 1 THEN 0 ELSE activa END "
                "WHERE id = ? AND (ultima_ejecucion IS NULL OR ultima_ejecucion <> ?)",
                (date_key, routine.identifier, date_key),
            )
            if cursor.rowcount == 1:
                due.append(routine)
    return due


def listar_rutinas() -> list[tuple[int, str, str, tuple[int, ...], bool]]:
    with core.conexion_db() as connection:
        rows = connection.execute(
            "SELECT id, nombre, hora, dias_semana, activa FROM rutinas "
            "ORDER BY hora, id"
        ).fetchall()
    routines: list[tuple[int, str, str, tuple[int, ...], bool]] = []
    for identifier, name, time, days, active in rows:
        routines.append(
            (
                int(identifier),
                str(name),
                str(time),
                _parse_days(str(days)),
                bool(active),
            )
        )
    return routines


_DIAS_CORTOS = {1: "lun", 2: "mar", 3: "mié", 4: "jue", 5: "vie", 6: "sáb", 7: "dom"}
_EVENTOS_TEXTO = {
    DISPARADOR_AURICULARES_CONECTADOS: "al conectar los auriculares",
    DISPARADOR_AURICULARES_DESCONECTADOS: "al desconectar los auriculares",
    DISPARADOR_JUEGO_ABIERTO: "al abrir un juego", DISPARADOR_JUEGO_CERRADO: "al cerrar un juego",
    DISPARADOR_USB_CONECTADO: "al conectar un USB", DISPARADOR_USB_DESCONECTADO: "al desconectar un USB",
    DISPARADOR_SIN_INTERNET: "al quedarse sin internet", DISPARADOR_CON_INTERNET: "al volver internet",
    DISPARADOR_CAMARA: "al detectar a alguien en una cámara",
    DISPARADOR_SUPRESION_TRABADA: "al trabarse la supresión de ruido",
    **{d: _TRIGGER_LABELS[d]
       for d in DISPARADORES_TELE | DISPARADORES_CONSUMO | {DISPARADOR_PC_PRENDIDA, DISPARADOR_TRAS_ACCION}},
}


def _cuando(disparador: str, hora: str, dias: str, frases_json: str) -> str:
    try:
        frases = [str(f) for f in json.loads(frases_json or "[]")]
    except (TypeError, ValueError):
        frases = []
    if disparador == DISPARADOR_HORA:
        numeros = _parse_days(dias)
        if len(numeros) == 7:
            cuando = "todos los días"
        elif numeros == (1, 2, 3, 4, 5):
            cuando = "de lunes a viernes"
        else:
            cuando = ", ".join(_DIAS_CORTOS[n] for n in numeros)
        return f"a las {hora}, {cuando}"
    if disparador == DISPARADOR_FRASE:
        return "con la frase " + " / ".join(f"«{f}»" for f in frases[:3]) if frases else "con una frase"
    if disparador in (DISPARADOR_PROGRAMA_ABIERTO, DISPARADOR_PROGRAMA_CERRADO):
        programa = frases[0] if frases else "un programa"
        return f"al {'abrir' if disparador == DISPARADOR_PROGRAMA_ABIERTO else 'cerrar'} {programa}"
    if disparador in DISPARADORES_CON_FILTRO | DISPARADORES_CONSUMO | {DISPARADOR_TRAS_ACCION} and frases:
        return describir_disparador(disparador, hora, (), tuple(frases))
    return _EVENTOS_TEXTO.get(disparador, disparador)


def resumen_rutinas() -> str:
    """La herramienta ``list_routines`` (2026-11-27: la IA intentó listarlas con un script de PowerShell que
    buscaba archivos JSON; las rutinas están en la base)."""
    with core.conexion_db() as connection:
        filas = connection.execute(
            "SELECT nombre, hora, dias_semana, activa, disparador, frases FROM rutinas ORDER BY nombre COLLATE NOCASE"
        ).fetchall()
    if not filas:
        return "No tenés rutinas guardadas. Podés crear una en la sección Rutinas o pidiéndomela."
    activas = sum(1 for f in filas if f[3])
    partes = [f"{i}) «{nombre}»: {_cuando(str(disparador), str(hora), str(dias), str(frases))}"
              + ("" if activa else " (pausada)")
              for i, (nombre, hora, dias, activa, disparador, frases) in enumerate(filas, 1)]
    return f"Tenés {len(filas)} rutinas ({activas} activas): " + "; ".join(partes) + "."


_PIDE_LISTA_RUTINAS = re.compile(
    r"^(?:(?:dame|pasame|mostrame|muestrame|decime|dime|haceme|hazme)\s+(?:una\s+)?(?:lista|listado)\s+de\s+|"
    r"(?:lista|listame|listar|enumera|nombra|nombrame|decime|dime|mostrame|muestrame|cuales\s+son)\s+)?"
    r"(?:las\s+|mis\s+)?rutinas(?:\s+que\s+tengo)?(?:\s+(?:guardadas?|creadas?|programadas?))?$"
    r"|^(?:que|cuales)\s+rutinas\s+(?:tengo|hay)(?:\s+(?:guardadas?|creadas?|programadas?))?$"
    r"|^cuantas\s+rutinas\s+tengo$")


def detectar_lista_rutinas(texto: str) -> tuple[str, dict] | None:
    from jarvis_commands import _normalizar_consulta

    consulta = _normalizar_consulta(texto)
    if consulta in ("rutinas", "las rutinas", "mis rutinas"):
        return None  # «Jarvis rutinas»: abre la sección (detectar_navegacion)
    return ("list_routines", {}) if _PIDE_LISTA_RUTINAS.fullmatch(consulta) else None


_EJECUTAR_RUTINA = re.compile(
    r"^(?:jarvis[,:\s]+)?(?:ejecuta|corre|lanza|inicia|haz)\s+(?:la\s+)?rutina\s+(?P<name>.+?)\s*[?.!]*$", re.IGNORECASE)


def rutina_a_ejecutar(texto: str) -> Routine | None:
    """«Ejecutá la rutina Inicio» → esa rutina, lista para hacerla ahora (2026-12-20: iba a la IA)."""
    m = _EJECUTAR_RUTINA.fullmatch(texto.strip())
    if m is None:
        return None
    identifier = _find_routine_id(m.group("name"))
    info = next((r for r in listar_automatizaciones() if r.identifier == identifier), None) if identifier else None
    if info is None:
        return None
    return Routine(info.identifier, info.name, "", (), tuple(info.steps), DISPARADOR_FRASE)


def _find_routine_id(name_or_id: str) -> int | None:
    candidate = name_or_id.strip().strip("\"'“”‘’")
    if candidate.isdecimal():
        identifier = int(candidate)
        return identifier if identifier > 0 else None
    normalized = normalizar_frase(candidate)  # sin tildes ni signos: la voz no los trae como los escribiste
    nombres = [(identifier, normalizar_frase(name)) for identifier, name, _, _, _ in listar_rutinas()]
    return next((identifier for identifier, name in nombres if name == normalized), None)


def _routine_days_label(days: tuple[int, ...]) -> str:
    if days == (1, 2, 3, 4, 5, 6, 7):
        return "todos los días"
    if days == (1, 2, 3, 4, 5):
        return "de lunes a viernes"
    return ", ".join(_WEEKDAY_NAMES[day - 1] for day in days)


def listar_automatizaciones() -> list[RoutineInfo]:
    """Todas las rutinas con disparador, permiso y pasos (para el panel)."""
    with core.conexion_db() as connection:
        rows = connection.execute(
            "SELECT id, nombre, hora, dias_semana, activa, disparador, modo_permiso, accion, "
            "frases, una_vez FROM rutinas ORDER BY disparador <> 'hora', hora, id"
        ).fetchall()
    routines: list[RoutineInfo] = []
    for identifier, name, time, days, active, trigger, permission, actions, frases, una_vez in rows:
        try:
            steps = _decode_steps(str(actions))
            parsed_days = _parse_days(str(days))
        except ValueError:
            steps, parsed_days = (), (1, 2, 3, 4, 5, 6, 7)
        routines.append(
            RoutineInfo(
                int(identifier),
                str(name),
                str(time),
                parsed_days,
                bool(active),
                str(trigger),
                str(permission),
                steps,
                _leer_frases(frases),
                bool(una_vez),
            )
        )
    return routines


def cambiar_estado_rutina(identifier: int, activa: bool) -> bool:
    """Pausa o reanuda. Devuelve False si ya estaba en ese estado o no existe."""
    with core.conexion_db() as connection:
        cursor = connection.execute(
            "UPDATE rutinas SET activa = ? WHERE id = ? AND activa <> ?",
            (int(activa), identifier, int(activa)),
        )
    if cursor.rowcount == 1:
        logging.info("Rutina %s %s.", identifier, "activada" if activa else "pausada")
    return cursor.rowcount == 1


def eliminar_rutina(identifier: int) -> bool:
    with core.conexion_db() as connection:
        cursor = connection.execute("DELETE FROM rutinas WHERE id = ?", (identifier,))
    return cursor.rowcount == 1


def cambiar_permiso_rutina(identifier: int, automatica: bool, registry: ToolRegistry) -> None:
    """Cambia entre preguntar y automática; rechaza automática si hay acciones de riesgo."""
    with core.conexion_db() as connection:
        row = connection.execute(
            "SELECT accion FROM rutinas WHERE id = ?", (identifier,)
        ).fetchone()
        if row is None:
            raise ValueError("No encontré esa rutina.")
        if automatica:
            steps = _decode_steps(str(row[0]))
            bloqueantes = acciones_con_permiso((step.tool for step in steps), registry)
            if bloqueantes:
                raise _error_automatica(bloqueantes)
        connection.execute(
            "UPDATE rutinas SET modo_permiso = ? WHERE id = ?",
            (PERMISO_AUTOMATICA if automatica else PERMISO_PREGUNTAR, identifier),
        )


def requiere_cuenta_atras(steps) -> bool:
    """Rutinas que apagan, reinician o suspenden: en vez de pedir aprobación
    (nadie suele estar delante), avisan con una cuenta atrás cancelable."""
    return any(
        (step.tool if isinstance(step, RoutineStep) else step.get("tool")) == "power_control"
        for step in steps
    )


def puede_ejecutarse_sin_preguntar(routine: Routine, registry: ToolRegistry) -> bool:
    """Se vuelve a comprobar en cada ejecución por si cambió el riesgo de una herramienta."""
    if routine.permission != PERMISO_AUTOMATICA:
        return False
    try:
        return not acciones_con_permiso((step.tool for step in routine.steps), registry)
    except ToolError:
        return False


def _format_routines(routines: list[RoutineInfo]) -> str:
    if not routines:
        return "Todavía no hay rutinas guardadas."
    def permiso(routine: RoutineInfo) -> str:
        if requiere_cuenta_atras(routine.steps):
            return "avisa con cuenta atrás"
        return "automática" if routine.permission == PERMISO_AUTOMATICA else "pregunta antes"

    lines = [
        f"{routine.identifier}. {routine.name} — "
        f"{describir_disparador(routine.trigger, routine.time, routine.days, routine.phrases)}, "
        f"{permiso(routine)} "
        f"({'activa' if routine.active else 'pausada'})"
        for routine in routines
    ]
    return "Rutinas y automatizaciones:\n" + "\n".join(lines)


def procesar_comando(text: str) -> str | None:
    command = text.strip()
    if _LIST_PATTERN.fullmatch(command):
        return _format_routines(listar_automatizaciones())

    match = _ROUTINE_ACTION_PATTERN.fullmatch(command)
    if match is None:
        return None

    action = match.group("action").casefold()
    identifier = _find_routine_id(match.group("name"))
    if identifier is None:
        return f"No encontré la rutina «{match.group('name').strip()}»."

    if action in {"pausa", "pausar", "desactiva", "desactivar"}:
        return (
            "Rutina pausada."
            if cambiar_estado_rutina(identifier, False)
            else "La rutina ya estaba pausada."
        )
    if action in {"reanuda", "reanudar", "activa", "activar"}:
        return (
            "Rutina reanudada."
            if cambiar_estado_rutina(identifier, True)
            else "La rutina ya estaba activa."
        )
    return "Rutina eliminada." if eliminar_rutina(identifier) else "No encontré esa rutina."


def registrar_herramienta(
    registry: ToolRegistry,
    host: RoutineHost,
    verifier: Verificador | None = None,
) -> None:
    registry.register(
        "schedule_routine",
        (
            f"Guarda una rutina con hasta {MAX_PASOS} herramientas registradas. "
            "trigger indica cuándo se ejecuta: time (a una hora; usa time en formato "
            "HH:MM de 24 horas (o HH:MM:SS) y days con números del 1 (lunes) al 7 (domingo) "
            "separados por comas), headphones_connected (al conectar los auriculares) "
            "headphones_disconnected (al desconectarlos), game_started (al abrir un juego), "
            "game_stopped (al cerrar el último juego), usb_connected / usb_disconnected (pendrive o "
            "disco USB), program_started / program_stopped (al abrir o cerrar el programa de program) "
            "internet_lost / internet_restored, camera_detection (al detectar a alguien en una cámara de "
            "seguridad; en program, opcional, cuál: «frente», «salón»), tv_on / tv_off (al prender o apagar la tele), "
            "tv_app_opened / tv_app_closed (al abrir o salir de una app en la tele; en program, opcional, cuál: "
            "«YouTube»), tv_input (al cambiar la tele a una entrada HDMI; en program, opcional, «HDMI 2»), "
            "tv_left_input (cuando la tele deja esa entrada por lo que sea: se apaga, abre una app u otra HDMI; en "
            "program, «HDMI 2»), "
            "tv_screensaver (al activarse el protector de pantalla de la tele), noise_suppression_stuck (al trabarse "
            "la supresión de ruido de AMD del micrófono), plug_power_below / plug_power_above (cuando un enchufe "
            "consume menos o más de unos vatios durante unos minutos; en program, «cargador, 3 W, 5 min»; «terminó "
            "de cargar» es menos de 2 W durante 3 min), plug_on_for (cuando un enchufe lleva prendido un rato; en "
            "program, «ventilador, 2 horas»), pc_started (al prender la PC), after_action (después de una acción de "
            "Jarvis; en program, cuál: «" + "», «".join(ACCIONES_PREVIAS.values()) + "»), o phrase (al decir una de las frases de phrases, separadas "
            "por comas: «música favorita»; si el usuario no da una hora, usá phrase con el nombre de la rutina). "
            "steps_json debe ser una cadena JSON como "
            "'[{\"tool\":\"set_system_volume\",\"arguments\":{\"percentage\":30}}]'. "
            "automatic=true solo si el usuario pide que se ejecute sin preguntar; "
            "únicamente se permite si todas las acciones son de riesgo bajo. "
            "once=true para que se ejecute una sola vez (una hora concreta, no recurrente). "
            "Si incluye power_control, al llegar la hora avisa con una cuenta atrás "
            "cancelable en vez de pedir aprobación. "
            "Solo se ejecuta mientras Jarvis esté abierto."
        ),
        {
            "type": "object",
            "properties": {
                "name": {"type": "string", "minLength": 2, "maxLength": 80},
                # HH:MM, o HH:MM:SS lo programado al segundo («apaga el equipo dentro de 10 minutos»):
                # con maxLength 5 esas órdenes fallaban con «el parámetro 'time' es demasiado largo».
                "time": {"type": "string", "minLength": 5, "maxLength": 8},
                "days": {"type": "string", "minLength": 1, "maxLength": 13},
                "steps_json": {
                    "type": "string",
                    "minLength": 2,
                    "maxLength": 6000,
                },
                "trigger": {
                    "type": "string",
                    "enum": sorted(_TRIGGER_FROM_TOOL),
                },
                "automatic": {"type": "boolean"},
                "once": {"type": "boolean"},
                "program": {"type": "string", "maxLength": 60},
                "phrases": {"type": "string", "maxLength": 200},
            },
            "required": ["name", "steps_json"],
            "additionalProperties": False,
        },
        host._tool_schedule_routine,
        risk=ToolRisk.MEDIUM,
        requires_confirmation=True,
        argument_validators={
            "name": _validate_name,
            "time": _validate_time,
            "days": _validate_days,
            "steps_json": lambda value: _validate_steps_json(value, registry),
        },
        label="Programar rutina",
        timeout_seconds=10,
        verifier=verifier,
    )


def herramienta_definicion(registry: ToolRegistry, step: RoutineStep) -> ToolDefinition:
    return registry.get(step.tool)
