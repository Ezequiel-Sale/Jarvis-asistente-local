"""Comprobaciones posteriores de las herramientas de Jarvis.

Cada verificador recibe los argumentos validados y el resultado del handler y
devuelve una ``Verificacion``. Solo se conectan en la app real
(``crear_verificadores``); los tests usan registros sin verificadores para no
tocar el sistema.

Sin verificador a propósito:
- ``set_output_device``: el handler ya comprueba la salida predeterminada.
- ``restart_noise_suppression``: el handler ya espera a que el micrófono de AMD vuelva a dar sonido.
- ``lights_discover``: el handler devuelve qué focos sumó a ``focos.json``; no hay otro estado que releer.
- ``launch_game``: muchos juegos arrancan mediante lanzadores que terminan
  enseguida, así que comprobar el proceso daría falsos negativos.
- ``manage_window``: depende del estado de Tk o de ventanas ajenas.
- ``window_action``: el handler comprueba el texto escrito; el piloto compara la ventana tras cada paso.
- ``type_text`` y ``press_keys``: la ventana de destino no siempre expone qué recibió.
- ``power_control``, ``cancel_power_action`` y ``lock_computer``: el handler ya
  comprueba el código de Windows, y después de apagar, suspender o bloquear
  no hay nada que Jarvis pueda comprobar.
"""

import re
import time
from collections.abc import Callable, Mapping
from typing import Protocol

import jarvis_barra_tareas
import jarvis_media
import jarvis_reminders
import jarvis_routines
from jarvis_actions import Verificacion, Verificador
from jarvis_audio_devices import obtener_volumen_sistema
from jarvis_system import encontrar_brave, obtener_ventanas_brave

TOLERANCIA_VOLUMEN = 1
ESPERA_VENTANA_BRAVE = 5.0


def verificar_botones_idm(_arguments: Mapping[str, object], _result: object, *, listar=None) -> Verificacion:
    """Después de cerrarlos no queda ningún botón flotante de IDM a la vista."""
    import jarvis_idm

    try:
        quedan = (listar or jarvis_idm.listar_botones)()
    except OSError:
        return Verificacion(None, "No pude revisar las ventanas de IDM.")
    if quedan:
        return Verificacion(False, f"quedan {len(quedan)} botones de IDM a la vista.")
    return Verificacion(True, "No quedan botones de IDM en la pantalla.")


def verificar_barras_de_tareas(
    _arguments: Mapping[str, object],
    _result: object,
    *,
    espera: float = 1.5,
) -> Verificacion:
    """Tras reajustar el escalado, cada barra debe estar en su borde y con el contenido a su medida."""
    time.sleep(espera)  # Explorer recoloca la barra unos instantes después
    try:
        revision = jarvis_barra_tareas.revisar()
    except Exception:
        return Verificacion(None, "No pude leer las barras de tareas.")
    if revision.problemas:
        return Verificacion(False, "; ".join(
            f"la barra del monitor {p.numero} {p.motivo}" if p.numero else f"una barra {p.motivo}"
            for p in revision.problemas) + ".")
    if revision.ciegas or not revision.monitores:
        return Verificacion(None, "No pude ver el contenido de las barras de tareas.")
    return Verificacion(True, "Todas las barras de tareas se ven bien.")


class VerifierHost(Protocol):
    audio_enabled: bool


def verificar_volumen(
    arguments: Mapping[str, object],
    result: object,
    *,
    leer_volumen: Callable[[], int] = obtener_volumen_sistema,
) -> Verificacion:
    dicho = re.search(r"(\d+)%", str(result))  # «subí el volumen»: el nivel lo calculó la herramienta
    esperado = arguments.get("percentage", int(dicho.group(1)) if dicho else None)
    if esperado is None:
        return Verificacion(None, "No hay un nivel que comprobar.")
    esperado = int(esperado)  # type: ignore[call-overload]
    actual = leer_volumen()
    if abs(actual - esperado) <= TOLERANCIA_VOLUMEN:
        return Verificacion(True, f"Windows reporta el volumen en {actual}%.")
    return Verificacion(False, f"se pidió {esperado}%, pero Windows reporta {actual}%.")


def verificar_ventana_brave(
    _arguments: Mapping[str, object],
    _result: object,
    *,
    espera: float = ESPERA_VENTANA_BRAVE,
) -> Verificacion:
    """Comprobación básica: Brave tiene al menos una ventana visible."""
    brave = encontrar_brave()
    if brave is None:
        return Verificacion(None, "No encontré Brave para comprobar la ventana.")
    deadline = time.monotonic() + espera
    while True:
        ventanas = obtener_ventanas_brave(brave)
        if ventanas:
            return Verificacion(True, f"Brave tiene {len(ventanas)} ventana(s) abierta(s).")
        if time.monotonic() >= deadline:
            return Verificacion(False, "no encontré ninguna ventana de Brave abierta.")
        time.sleep(0.5)


def verificar_rutina_guardada(arguments: Mapping[str, object], _result: object) -> Verificacion:
    nombre = str(arguments["name"]).casefold()
    for identifier, name, time_value, _days, active in jarvis_routines.listar_rutinas():
        if name.casefold() == nombre:
            estado = "activa" if active else "pausada"
            cuando = f"a las {time_value}" if time_value else "para su evento"
            return Verificacion(
                True,
                f"La rutina {identifier} quedó guardada {cuando} ({estado}).",
            )
    return Verificacion(False, "la rutina no aparece en la base de datos.")


def verificar_aviso_guardado(_arguments: Mapping[str, object], _result: object) -> Verificacion:
    """El aviso recién creado aparece como pendiente en la base de datos."""
    from datetime import datetime, timedelta

    hace_poco = datetime.now() - timedelta(seconds=30)
    for aviso in jarvis_reminders.pendientes():
        if aviso.creado is not None and aviso.creado >= hace_poco:
            return Verificacion(True, f"El aviso {aviso.id} quedó guardado como pendiente.")
    return Verificacion(False, "el aviso no aparece como pendiente en la base de datos.")


def verificar_reproduccion(
    arguments: Mapping[str, object],
    _result: object,
    *,
    leer: Callable[[], object] = jarvis_media.sesion_actual,
    espera: float = 1.0,
) -> Verificacion:
    """Tras pausar o reanudar, Windows debe informar ese estado."""
    esperado = {"pause": "pausado", "play": "reproduciendo"}.get(str(arguments.get("action")))
    if esperado is None:
        return Verificacion(None, "No se comprueba el salto de pista.")
    deadline = time.monotonic() + espera
    while True:
        sesion = leer()
        if sesion is None:
            return Verificacion(None, "No hay sesión multimedia para comprobar.")
        if sesion.estado == esperado:
            return Verificacion(True, f"{sesion.app} está {esperado}.")
        if time.monotonic() >= deadline:
            return Verificacion(False, f"{sesion.app} sigue {sesion.estado}.")
        time.sleep(0.2)


def verificar_volumen_app(
    arguments: Mapping[str, object],
    result: object,
    *,
    leer: Callable[[str], int | None] = jarvis_media.leer_volumen_aplicacion,
) -> Verificacion:
    if arguments.get("percentage") is None or str(result).startswith("No encuentro"):
        return Verificacion(None, "Nada que comprobar.")
    esperado = int(arguments["percentage"])  # type: ignore[arg-type]
    actual = leer(str(arguments["app"]))
    if actual is None:
        return Verificacion(None, "La aplicación ya no tiene audio.")
    if abs(actual - esperado) <= TOLERANCIA_VOLUMEN:
        return Verificacion(True, f"Windows reporta el volumen de la aplicación en {actual}%.")
    return Verificacion(False, f"se pidió {esperado}%, pero Windows reporta {actual}%.")


def verificar_ajuste(arguments: Mapping[str, object], _result: object, *, leer=None) -> Verificacion:
    """Tras cambiar un ajuste de Windows, se vuelve a leer su estado."""
    import jarvis_ajustes

    leer = leer or jarvis_ajustes.estado
    esperado = arguments["state"] == "on"
    if leer(str(arguments["setting"])) == esperado:
        return Verificacion(True, "Windows informa el ajuste " + ("activado." if esperado else "desactivado."))
    return Verificacion(False, "Windows sigue informando el estado anterior.")


def verificar_inicio(arguments: Mapping[str, object], _result: object, *, leer=None) -> Verificacion:
    """Tras activar o desactivar un programa de inicio, su marca de Windows debe coincidir."""
    import jarvis_ajustes

    if arguments.get("action") not in ("enable", "disable"):
        return Verificacion(True, "Solo se listaron los programas.")
    leer = leer or jarvis_ajustes.inicio_activo
    esperado = arguments["action"] == "enable"
    if leer(str(arguments.get("name", ""))) == esperado:
        return Verificacion(True, "Windows lo tiene " + ("activado" if esperado else "desactivado") + " al iniciar.")
    return Verificacion(False, "la marca de inicio de Windows no cambió.")


def verificar_gpu_de_fabrica(_arguments: Mapping[str, object], _result: object, *, leer=None) -> Verificacion:
    """La GPU, leída de nuevo, tiene los valores de fábrica en todo lo que toca el undervolt."""
    import jarvis_gpu_tuning

    estado, _dev, nombre = (leer or jarvis_gpu_tuning.leer_estado)()
    if jarvis_gpu_tuning.en_fabrica(estado):
        return Verificacion(True, f"La {nombre} informa los valores de fábrica.")
    return Verificacion(False, "la GPU sigue informando valores distintos de los de fábrica.")


def verificar_curva_gpu(perfil: Mapping[int, int], *, leer=None) -> Verificacion:
    """La GPU, leída de nuevo, tiene la curva del perfil y lo demás de fábrica."""
    import jarvis_gpu_tuning

    estado, _dev, nombre = (leer or jarvis_gpu_tuning.leer_estado)()
    if jarvis_gpu_tuning.diferencias(jarvis_gpu_tuning.solo_ventiladores(dict(perfil), estado), estado):
        return Verificacion(False, "la GPU no informa la curva de ventiladores del perfil.")
    return Verificacion(True, f"La {nombre} informa tu curva de ventiladores y lo demás de fábrica.")


def crear_verificadores(host: VerifierHost) -> dict[str, Verificador]:
    def verificar_audio_jarvis(arguments: Mapping[str, object], _result: object) -> Verificacion:
        esperado = bool(arguments["enabled"])
        if host.audio_enabled == esperado:
            return Verificacion(
                True,
                "El audio de Jarvis está " + ("activado." if esperado else "silenciado."),
            )
        return Verificacion(False, "el estado del audio de Jarvis no cambió.")

    def verificar_pausa_escucha(_arguments: Mapping[str, object], _result: object) -> Verificacion:
        pausa = vars(host).get("_pausa_escucha_estado")
        if pausa is not None and pausa.activa():
            return Verificacion(True, f"La escucha está en pausa ({pausa.restante()} s más).")
        return Verificacion(False, "la escucha no quedó en pausa.")

    def verificar_tema(arguments: Mapping[str, object], _result: object) -> Verificacion:
        import jarvis_theme

        if jarvis_theme.tema_actual() == arguments["theme"]:
            return Verificacion(True, f"Tema activo: {jarvis_theme.ETIQUETAS[jarvis_theme.tema_actual()]}.")
        return Verificacion(False, "el tema no cambió.")

    def verificar_widget_juegos(arguments: Mapping[str, object], _result: object) -> Verificacion:
        visible = bool(vars(host).get("_games_widget_shown", False))  # se anota en el hilo de Tk
        if visible == bool(arguments["visible"]):
            return Verificacion(True, "El widget de juegos está en el escritorio." if visible else
                                "El widget de juegos está oculto.")
        return Verificacion(False, "el widget de juegos no cambió.")

    def verificar_ecualizador(arguments: Mapping[str, object], _result: object) -> Verificacion:
        """El archivo de Equalizer APO del dispositivo tiene lo que Jarvis acaba de escribir."""
        ecualizador, clave = vars(host).get("_eq"), vars(host).get("_eq_ultima_clave")
        esperado = ecualizador.ultimo.get(clave) if ecualizador is not None and clave else None
        if arguments.get("action") == "status" or esperado is None:
            return Verificacion(True, "Solo se leyó el ecualizador.")
        leido = ecualizador.ajuste(clave)
        if leido.ganancia == esperado.ganancia and leido.bandas == esperado.bandas:
            return Verificacion(True, "Equalizer APO tiene el ajuste nuevo.")
        return Verificacion(False, "el archivo de Equalizer APO no quedó con el ajuste nuevo.")

    def verificar_luces(arguments: Mapping[str, object], _result: object) -> Verificacion:
        """Relee los focos: prendidos o apagados, en color o en blanco, y el brillo pedido."""
        import jarvis_focos

        try:
            bien, motivo = jarvis_focos.comprobar(dict(arguments))
        except (RuntimeError, ValueError) as error:
            return Verificacion(False, str(error))
        return Verificacion(bien, motivo)

    def verificar_enchufes(arguments: Mapping[str, object], _result: object) -> Verificacion:
        """Relee los enchufes: prendidos, apagados o con el apagado programado."""
        import jarvis_enchufes

        try:
            bien, motivo = jarvis_enchufes.comprobar(dict(arguments))
        except (RuntimeError, ValueError) as error:
            return Verificacion(False, str(error))
        return Verificacion(bien, motivo)

    return {
        "lights_control": verificar_luces,
        "plugs_control": verificar_enchufes,
        "audio_equalizer": verificar_ecualizador,
        "games_widget": verificar_widget_juegos,
        "set_theme": verificar_tema,
        "set_system_volume": verificar_volumen,
        "set_jarvis_audio": verificar_audio_jarvis,
        "pause_listening": verificar_pausa_escucha,
        "open_new_browser_tab": verificar_ventana_brave,
        "navigate_browser": verificar_ventana_brave,
        "search_youtube": verificar_ventana_brave,
        "schedule_routine": verificar_rutina_guardada,
        "set_reminder": verificar_aviso_guardado,
        "media_control": verificar_reproduccion,
        "set_app_volume": verificar_volumen_app,
        "fix_display_scaling": verificar_barras_de_tareas,
        "close_idm_buttons": verificar_botones_idm,
        "windows_setting": verificar_ajuste,
        "startup_apps": verificar_inicio,
        "reset_gpu_defaults": verificar_gpu_de_fabrica,
        "apply_gpu_fan_curve": lambda _arguments, _result: verificar_curva_gpu(host.gpu_watcher.perfil()[0]),
    }
