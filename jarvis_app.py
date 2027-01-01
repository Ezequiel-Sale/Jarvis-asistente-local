import json
import logging
import queue
import sys

if __name__ == "__main__" and "--medir-discos" in sys.argv:  # el proceso que mide los discos: sin cargar el resto de Jarvis
    import jarvis_discos

    sys.exit(jarvis_discos.proceso(sys.argv))

import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox

import jarvis_agent
import jarvis_core as core
import jarvis_health
import jarvis_ajustes
import jarvis_brave
import jarvis_red
import jarvis_windows
import jarvis_ui_programas
import jarvis_winget
import jarvis_power
import jarvis_deshacer
import jarvis_disparadores
import jarvis_gestor_archivos
import jarvis_servicios
import jarvis_barra_tareas
import jarvis_cierre
import jarvis_displays
import jarvis_docker
from jarvis_ui_notificaciones import NotificacionesMixin
import jarvis_metricas
import jarvis_oraculo
import jarvis_ollama_gpu
import jarvis_aprendizaje
import jarvis_autostart
import jarvis_reminders
import jarvis_wakeword
import jarvis_vision
import jarvis_memory
import jarvis_mobile
import jarvis_video_movil
import jarvis_system_info
import jarvis_fps
import jarvis_archivos
import jarvis_encendido
import jarvis_input
import jarvis_audio_movil
import jarvis_media
import psutil
import jarvis_audio_devices
import jarvis_dashboard
import jarvis_floating
import jarvis_games_watch
import jarvis_gpu_tuning
import jarvis_voices
import jarvis_hardware
import jarvis_routines
import jarvis_system
import jarvis_theme
import jarvis_adb
import jarvis_app_tv
import jarvis_routine_form
import jarvis_tv
from jarvis_actions import CancellationToken
from audio_capture import GrabadorAudio
import pystray
from PIL import Image

from jarvis_events import HeadphonesWatcher, HeadsetBatteryWatcher
from jarvis_integraciones import cargar_integraciones
from jarvis_mcp import GestorMCP, HerramientaMCP
from jarvis_plugins import GestorPlugins
from jarvis_hotkeys import GlobalHotkeyListener
from jarvis_routines_panel import RoutinesPanel
from jarvis_logging import capturar_errores_tk, configurar_registro
from jarvis_single_instance import SingleInstance
from jarvis_theme import BG, CYAN, ERROR, MUTED
from jarvis_ui import JarvisUIMixin
from jarvis_ui_vistas import VistasMixin
from jarvis_app_claude import ClaudeMixin
from jarvis_app_camaras import CamarasMixin, CamarasMovil
from jarvis_app_sonido import SonidoMixin
from jarvis_app_ordenes import RUTAS_DE_ORDENES, OrdenesMixin
from jarvis_app_voz import VozMixin
from jarvis_app_confirmaciones import ConfirmacionesMixin
from jarvis_app_rutinas import RutinasMixin
from jarvis_app_monitores import MonitoresMixin
from jarvis_app_pantalla import PantallaMixin
from jarvis_app_movil import MovilMixin
from jarvis_app_adivinar import AdivinarMixin
from jarvis_app_ajustes import AjustesMixin
from jarvis_app_barra import BarraMixin
from jarvis_app_juego import JuegoMixin
from jarvis_app_tv import TvMixin
from jarvis_app_enchufes import EnchufesMixin
from jarvis_app_discos import DiscosMixin
from jarvis_app_energia import EnergiaMixin
from jarvis_app_habitacion import HabitacionMixin
from jarvis_app_focos import FocosMixin
from jarvis_app_herramientas import HerramientasMixin
from jarvis_app_gestos import GestosMixin
from jarvis_player import AudioPlayerMixin
from jarvis_tool_registry import ToolRisk
from jarvis_tools import crear_registro_herramientas
from jarvis_tuya_avisos import AVISOS
from jarvis_verifiers import crear_verificadores


def _numeracion_fija_monitores() -> dict[int, int]:
    """{DISPLAYN: número fijo} para que visión, clic y vídeo numeren como los monitores."""
    mapa = jarvis_displays.cargar_mapa(core.obtener_preferencia)
    equivalencias, nuevo = jarvis_displays.numeros_por_gdi(mapa)
    if nuevo != mapa:
        jarvis_displays.guardar_mapa(core.guardar_preferencia, nuevo)
    return equivalencias


# Orígenes cuyas acciones exitosas no dejan tarjeta en el chat (solo los errores).
ORIGENES_SIN_TARJETA = ("celular", "gestos", "control", "vigilante")


class JarvisApp(
    OrdenesMixin,
    VozMixin,
    AdivinarMixin,
    ConfirmacionesMixin,
    RutinasMixin,
    MonitoresMixin,
    PantallaMixin,
    MovilMixin,
    AjustesMixin,
    BarraMixin,
    JuegoMixin,
    TvMixin,
    FocosMixin,
    EnchufesMixin,
    DiscosMixin,
    EnergiaMixin,
    HabitacionMixin,
    HerramientasMixin,
    GestosMixin,
    VistasMixin,
    ClaudeMixin,
    CamarasMixin,
    SonidoMixin,
    NotificacionesMixin,
    JarvisUIMixin,
    AudioPlayerMixin,
):
    def __init__(self, root: tk.Tk, icon_path: Path) -> None:
        self.root = root
        self._icon_path = icon_path
        self.root.title("J.A.R.V.I.S. | Asistente local")
        self.root.geometry("1020x760")
        self.root.minsize(760, 580)
        self.root.configure(bg=BG)

        self.events: queue.Queue[tuple] = queue.Queue()
        self._pending_routines: queue.Queue[jarvis_routines.Routine] = queue.Queue()
        self._routine_active = False
        self._routine_scheduler_error_reported = False
        self.recorder: GrabadorAudio | None = None
        self._recording_for_plan_approval = False
        self._pending_plan_reply: queue.Queue[bool] | None = None
        self._pending_approval_kind: str | None = None
        self._pending_power_action: str | None = None
        self._free_approval_busy = False  # transcribiendo una respuesta sin «Hey Jarvis»
        self._spoken_audio: set[str] = set()  # respuestas que ya se dijeron en vivo
        self._live_row = None
        self._live_label = None
        self._live_text = ""
        self._plan_dialog: tk.Toplevel | None = None
        self._last_action_cards: dict[str, tk.Frame] = {}
        self._plan_voice_button: tk.Button | None = None
        self._plan_approve_button: tk.Button | None = None
        self._plan_reject_button: tk.Button | None = None
        self.busy = False
        self._oferta_piloto: tuple[str, str, str] | None = None  # tarjeta del piloto tras la respuesta
        self.cancel_token = CancellationToken()
        self.player_thread: threading.Thread | None = None
        self.player_stop: threading.Event | None = None
        self.player_resume: threading.Event | None = None
        self.player_token = 0
        self.player_path: str | None = None
        self.player_duration = 0.0
        self.player_paused = False
        self.audio_enabled = True
        self._chat_following = True
        self._orb_mode = "idle"
        self._orb_phase = 0.0
        self._orb_pulse_started = 0.0
        self._last_youtube_query: str | None = None
        self._closing = False
        self._closing_finished = False
        self._docker_start_finished = threading.Event()
        with Image.open(icon_path) as icon_image:
            tray_image = icon_image.convert("RGBA")
        self.tray_icon = pystray.Icon(
            "jarvis",
            tray_image,
            "J.A.R.V.I.S. | Asistente local",
            menu=pystray.Menu(
                pystray.MenuItem("Abrir Jarvis", self._request_tray_show, default=True),
                pystray.MenuItem(
                    "Iniciar con Windows",
                    self._request_tray_autostart,
                    checked=lambda _item: self._autostart_wanted,
                ),
                pystray.MenuItem("Modo compacto", self._request_tray_compact),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Salir de Jarvis", self._request_tray_exit),
            ),
        )
        core.inicializar_base_datos()
        self._autostart_wanted = self._autostart_preferido()
        try:
            jarvis_autostart.sincronizar(self._autostart_wanted)
        except OSError:
            logging.exception("No se pudo actualizar el inicio con Windows.")
        self.conversation_id = core.obtener_conversacion_actual()
        historial = core.obtener_historial_con_fecha(self.conversation_id)

        try:
            jarvis_theme.activar(jarvis_theme.nombre_valido(core.obtener_preferencia(jarvis_theme.PREFERENCIA)))
        except Exception:
            logging.exception("No se pudo cargar el tema guardado.")
        self.root.configure(bg=BG)
        try:
            self._animations = core.obtener_preferencia(self._PREFERENCIA_ANIMACIONES) != "0"
        except Exception:
            self._animations = True
        try:
            voz = jarvis_voices.por_clave(core.obtener_preferencia(jarvis_voices.PREFERENCIA))
            if not jarvis_voices.instalada(voz):
                voz = jarvis_voices.por_clave(jarvis_voices.POR_DEFECTO)
            jarvis_voices.aplicar(voz)
            self._voice_key = voz.clave
        except Exception:
            logging.exception("No se pudo cargar la voz guardada.")
            self._voice_key = jarvis_voices.POR_DEFECTO
        try:
            self._floating_enabled = core.obtener_preferencia(self._PREFERENCIA_AVISO) != "0"
        except Exception:
            self._floating_enabled = True
        self._configure_styles()
        self._build_layout()
        self._aplicar_estilo_tema()  # íconos, bordes y núcleo del tema guardado («Nébula»)
        self.root.after(2500, self._restore_games_widget)  # el widget del escritorio, si quedó abierto
        try:  # palabras mal entendidas que ya confirmaste («desmuntea» → «desmutea»)
            import jarvis_correcciones

            self._correcciones_aprendidas = jarvis_correcciones.cargar(core.obtener_preferencia)
        except Exception:
            logging.exception("No se pudieron leer las palabras corregidas.")
            self._correcciones_aprendidas = {}
        self._refresh_correcciones()
        self._refresh_animations_button()
        self._refresh_morning_brief_button()
        self.floating =jarvis_floating.AvisoFlotante(self.root, self._show_from_tray)
        self._mobile_callbacks: dict[str, tuple] = {}
        self.mobile = jarvis_mobile.ServidorMovil(
            self.events,
            jarvis_mobile.Vinculacion(core.obtener_preferencia, core.guardar_preferencia),
            ocupado=lambda: bool(self.busy),
            pantallas=jarvis_vision.pantallas_para_movil,
            captura=jarvis_vision.captura_para_movil,
            video=jarvis_video_movil.transmitir,
            pantalla_permitida=lambda: self._mobile_screen_enabled,
            carpeta_app=core.APP_DIR / "movil",
            tts=self._tts_for_mobile,
            musica=self._media_for_mobile,
            portada=jarvis_media.portada_actual,
            accion=self._action_from_mobile,
            estado_equipo=self._status_for_mobile,
            cursor=jarvis_vision.cursor_para_movil,
            audio=jarvis_audio_movil.capturar,
            entrada=jarvis_input.aplicar,
            control_permitido=lambda: self._mobile_control_enabled,
            carpetas=jarvis_archivos.carpeta,
            raices=jarvis_archivos.raices,
            encendido=jarvis_encendido.diagnostico,
            abrir_link=self._open_link_from_mobile,
            portapapeles=(jarvis_archivos.leer_portapapeles, jarvis_archivos.escribir_portapapeles),
            tele=self._tv_for_mobile,
            tele_accion=self._tv_action_from_mobile,
            luces=(self._lights_for_mobile, self._lights_action_from_mobile),
            enchufes=(self._plugs_for_mobile, self._plugs_action_from_mobile),
            energia=self._energy_for_mobile,
            aura3d=self._aura3d_for_mobile,
            atajos=self._shortcuts_for_mobile,
            atajo_accion=self._shortcut_from_mobile,
            comandos=self._commands_for_mobile,
            camaras=CamarasMovil(self),
            notificaciones=(self._bandeja_notificaciones,
                            lambda: self.events.put(("notifications_read",))),
            historial=self._history_for_mobile,
            red=(self._network_for_mobile,
                 lambda: str(self.tool_registry.execute("internet_speed", {}, confirmed=True, origin="celular"))),
            docker=(lambda: [c.para_celular() for c in jarvis_docker.listar()],
                    lambda nombre, accion: self._docker_from_mobile(nombre, accion)),
        )
        self.fps_meter = jarvis_fps.MedidorFPS()
        self._stt_vocabulary_cache: tuple[float, list[str]] = (0.0, [])
        core.configurar_vocabulario_stt(self._stt_vocabulary)
        # La lista de apps del menú Inicio tarda ~0,4 s: se lee de fondo para que «abre X» responda enseguida.
        threading.Thread(target=jarvis_system.apps_instaladas, name="JarvisApps", daemon=True).start()
        try:
            self._mobile_enabled = core.obtener_preferencia(jarvis_mobile.PREFERENCIA_ACTIVO) == "1"
        except Exception:
            self._mobile_enabled = False
        try:  # ver la pantalla desde el celular: activado salvo que se apague en Ajustes
            self._mobile_screen_enabled = core.obtener_preferencia(jarvis_mobile.PREFERENCIA_PANTALLA) != "0"
        except Exception:
            self._mobile_screen_enabled = True
        try:  # controlar mouse y teclado desde el celular: apagado salvo que se active en Ajustes
            self._mobile_control_enabled = core.obtener_preferencia(jarvis_mobile.PREFERENCIA_CONTROL) == "1"
        except Exception:
            self._mobile_control_enabled = False
        self._control_card = None
        self._screen_badge: tk.Toplevel | None = None
        self._ensure_mobile_server()
        try:
            self._interrupt_enabled = core.obtener_preferencia(self._PREFERENCIA_INTERRUMPIR) != "0"
        except Exception:
            self._interrupt_enabled = True
        self._refresh_interrupt_button()
        self.compact_window = None
        self._refresh_floating_button()
        self.tool_registry = crear_registro_herramientas(
            self,
            recorder=self._record_action,
            verificadores=crear_verificadores(self),
        )
        # «Deshaz lo último»: cada acción reversible anota cómo volver atrás.
        # Televisor (Google TV): certificado y configuración en APP_DIR/tv.
        self.tv = jarvis_tv.ControlTV(core.APP_DIR / "tv", al_cambiar=lambda: self.events.put(("tv_state",)),
                                      nombrar=jarvis_app_tv.nombre_app, adb=jarvis_adb.ADB())
        # Las apps aprendidas de la tele también se ofrecen en el formulario de rutinas.
        jarvis_routine_form.SUGERENCIAS["tv_open_app"] = lambda: {n: c for c, n in self.tv.apps()}
        self.deshacer = jarvis_deshacer.Historial({
            "volumen": jarvis_audio_devices.obtener_volumen_sistema,
            "volumen_app": jarvis_media.leer_volumen_aplicacion,
            "salida": lambda: jarvis_audio_devices.clave_salida(jarvis_audio_devices.salida_predeterminada()),
            "tema": jarvis_theme.tema_actual,
            "monitores": jarvis_displays.guardar_configuracion,
            "restaurar_monitores": jarvis_displays.restaurar_configuracion,
            "ajuste": jarvis_ajustes.estado,
            "inicio": jarvis_ajustes.inicio_activo,
            "placa": jarvis_red.placa_habilitada,
        })
        self.tool_registry.antes_de_ejecutar = self.deshacer.capturar
        self.tool_registry.tras_exito = self.deshacer.anotar
        # Archivos: cada movimiento, renombre o envío a la papelera queda para «deshacé».
        jarvis_gestor_archivos.anotar_deshacer = lambda descripcion, funcion: self.deshacer.anotar(
            jarvis_deshacer.Deshacer(descripcion, accion=funcion, momento=time.monotonic()))
        self.portapapeles = jarvis_gestor_archivos.HistorialPortapapeles()
        threading.Thread(target=self.portapapeles.vigilar, args=(threading.Event(),), daemon=True,
                         name="JarvisPortapapeles").start()
        self.tool_registry.register(
            "mobile_remote_control",
            "Activa o corta el control del mouse y el teclado de la PC desde la app del celular.",
            {"type": "object", "properties": {"enable": {"type": "boolean"}}, "required": ["enable"]},
            self._tool_mobile_remote_control,
            risk=ToolRisk.HIGH,
            requires_confirmation=True,
            label="Control remoto desde el celular",
            timeout_seconds=10,
            exposed=False,  # solo tras la tarjeta de confirmación; el modelo no la ve
        )
        self.tool_registry.register(
            "send_file_to_phone",
            "Manda al celular del usuario un archivo (ruta completa) de Descargas, Documentos o de los otros "
            "discos o de la carpeta personal (sin archivos ocultos). Le llega como notificación para descargarlo.",
            {"type": "object", "properties": {"path": {"type": "string", "description": "Ruta completa del archivo."}},
             "required": ["path"]},
            self._tool_send_file_to_phone,
            risk=ToolRisk.LOW,
            label="Mandar archivo al celular",
            timeout_seconds=10,
        )
        self.tool_registry.register(
            "send_clipboard_to_phone",
            "Manda al celular el texto que el usuario copió en la PC («manda lo que copié al celular»).",
            {"type": "object", "properties": {}},
            self._tool_send_clipboard_to_phone,
            risk=ToolRisk.LOW,
            label="Mandar portapapeles al celular",
            timeout_seconds=10,
            record_result=False,  # el texto copiado puede ser privado
        )
        self.integraciones = cargar_integraciones()
        self.plugins = GestorPlugins()
        self.plugins.cargar(self.integraciones.plugins, self.tool_registry)
        self.mcp = GestorMCP(self.integraciones.servidores_mcp, core.APP_DIR / "logs")
        jarvis_health.registrar_proveedor(self._integration_checks)
        if historial:
            for role, content, momento in historial:
                self._add_message(role, content, momento=momento)
        else:
            self._add_message(
                "assistant",
                "Sistema en línea. Escribe una consulta o usa el botón de micrófono para hablar.",
            )
        self.root.protocol("WM_DELETE_WINDOW", self._hide_to_tray)
        self.root.bind("<Unmap>", self._on_window_unmapped, add="+")
        try:
            self.tray_icon.run_detached()
        except Exception as error:
            logging.exception("No se pudo iniciar el icono de bandeja.")
            self.events.put(("tray_error", str(error)))
        self.global_hotkey_listener = GlobalHotkeyListener(self.events)
        self.global_hotkey_listener.start()
        self.root.after(1_500, self._iniciar_campo_barra)  # jarvis_app_barra
        self.root.after(3_000, self._iniciar_adivino)  # jarvis_app_adivinar
        self.headphones_watcher = HeadphonesWatcher(self.events)
        self.headphones_watcher.start()
        # Rutinas «al conectar un pendrive», «al abrir Spotify», «al quedarme sin internet».
        self.disparadores = jarvis_disparadores.VigilanteDisparadores(self.events)
        self.disparadores.start()
        # Control profundo de Brave: puente local para la extensión «Jarvis para Brave».
        self.puente_brave = jarvis_brave.iniciar()
        # Antes de apagar o suspender (por Jarvis o por Windows), dejar la PC por cable para poder
        # encenderla desde el celular (pedido del 2026-11-20).
        jarvis_power.antes_de_apagar = jarvis_red.preparar_sin_fallar
        # Barras de progreso de winget en la vista PROGRAMAS, y lo último que se actualizó.
        jarvis_winget.al_progreso = lambda evento: self.events.put(("winget_progreso", evento))
        jarvis_winget.al_actualizar = jarvis_ui_programas.anotar
        jarvis_winget.reabrir_docker = lambda contenedores: threading.Thread(
            target=self._reabrir_docker_actualizado, args=(contenedores,), name="JarvisReabreDocker", daemon=True).start()
        jarvis_red.VigilanteApagado().start()
        self.battery_watcher = HeadsetBatteryWatcher(self.events)
        self.battery_watcher.start()
        self.reminder_watcher = jarvis_reminders.VigilanteRecordatorios(self.events)
        self.reminder_watcher.start()
        self.health_watcher = jarvis_hardware.VigilanteSalud(
            self.events, discos=jarvis_system_info.listar_discos,
            memoria=lambda: psutil.virtual_memory().percent,
        )
        self.health_watcher.start()
        self._iniciar_homelab()  # HOME LAB (2026-12-06): cortes de internet, aparatos de la red
        try:  # ORACLE (2026-12-06): la memoria de documentos y proyectos, indexada con la PC libre
            self.oraculo = jarvis_oraculo.Indice()
            self.oraculo_indexador = jarvis_oraculo.Indexador(self.oraculo, self._oraculo_libre)
            self.oraculo_indexador.iniciar()
        except Exception:
            logging.exception("No se pudo abrir la memoria de documentos.")
            self.oraculo = None
        try:  # NEXUS (2026-12-06): un promedio por minuto en metricas.db para los gráficos
            self.metricas = jarvis_metricas.Historial()
            self.metricas_registrador = jarvis_metricas.Registrador(self.metricas, self.health_watcher)
            self.metricas_registrador.iniciar()
        except Exception:
            logging.exception("No se pudo abrir el historial del equipo.")
            self.metricas = None
        self._iniciar_consumo()  # jarvis_app_enchufes
        self._iniciar_energia()  # jarvis_app_energia: PC, monitores, tele y focos
        jarvis_games_watch.AFUERA.configurar(core.APP_DIR / "juegos_afuera.json")
        self.games_watcher = jarvis_games_watch.VigilanteJuegos(self.events)
        self.games_watcher.start()
        core.configurar_ia_en_pausa(lambda: self.games_watcher.jugando)
        self.root.after(1_000, self._restaurar_ventiladores)  # jarvis_app_focos
        self.root.after(2_000, AVISOS.vigilar)  # dónde está cada foco y enchufe de la red
        self.root.after(5_000, self._vigilar_luces_de_juegos)
        threading.Thread(target=self._iniciar_alarmas_camaras, name="JarvisAlarmasInicio", daemon=True).start()
        reiniciar_docker = lambda: core.iniciar_servicios_docker(espera=120)  # noqa: E731
        sin_docker = lambda: self.__dict__.get("_docker_por_juego") is True  # noqa: E731
        self.services_watcher = jarvis_servicios.VigilanteServicios(self.events, [
            jarvis_servicios.Servicio(
                "la voz a texto",
                lambda: jarvis_health.comprobar_puerto("STT", "127.0.0.1", jarvis_health.STT_PORT).ok,
                "Mientras tanto, si la tarjeta gráfica está libre, sigo entendiéndote con ella.",
                reiniciar_docker, sin_docker),
            jarvis_servicios.Servicio(
                "la voz de Jarvis",
                lambda: jarvis_health.comprobar_puerto("TTS", core.TTS_HOST, core.TTS_PORT).ok,
                "Respondo solo por escrito hasta que vuelva; revisa que Docker Desktop esté abierto.",
                reiniciar_docker, sin_docker),
            jarvis_servicios.Servicio(
                "Ollama (la IA)",
                lambda: jarvis_health.comprobar_ollama().ok,
                "Las órdenes directas funcionan igual; abre la aplicación de Ollama para las preguntas."),
        ])
        self.services_watcher.start()
        # Avisos de Docker (2026-12-06): un contenedor que se cae solo avisa en la PC y el celular.
        self.docker_watcher = jarvis_docker.VigilanteDocker(self.events, pausado=sin_docker)
        self.docker_watcher.start()
        self._gpu_profile_enabled = self._gpu_profile_preferido()
        self.gpu_watcher = jarvis_gpu_tuning.VigilanteGPU(
            self.events, lambda: self._gpu_profile_enabled, core.obtener_preferencia, core.guardar_preferencia
        )
        self.gpu_watcher.start()
        self._refresh_gpu_profile_button()
        # La IA fuera de la placa de video (2026-12-13): si Windows sacó mucho del modelo a la RAM, se recarga
        # cuando Jarvis está libre (sin consulta, grabación, confirmación ni juego abierto).
        import jarvis_vram

        self.vram_watcher = jarvis_vram.VigilanteVRAM(
            lambda: (not self.busy and self.recorder is None and self._pending_plan_reply is None
                     and not getattr(self.__dict__.get("games_watcher"), "jugando", False))
        )
        self.vram_watcher.start()
        self._barra_auto = self._barra_auto_preferida()
        self.taskbar_watcher = jarvis_barra_tareas.VigilanteBarras(
            self._arreglar_barra, lambda: self._barra_auto, puede=self._puede_arreglar_barra,
            rendirse=lambda numero, motivo: self.events.put(("taskbar_unfixable", numero, motivo)),
        )
        self.taskbar_watcher.start()
        self._refresh_taskbar_button()
        self._start_mic_watcher()  # 2026-12-02: no escuchar mientras WhatsApp graba un audio
        self._refresh_pausa_auto_button()
        self.wakeword_detector: jarvis_wakeword.DetectorPalabraActivacion | None = None
        self._continuous_enabled = self._continuous_preferred()
        self._init_speaker_filter()
        self._refresh_speaker_buttons()
        # Antes de los gestos: el puntero elige su monitor al arrancar y sin esto usaba los
        # DISPLAYN de Windows (2026-11-20: «No existe el monitor 1. Monitores disponibles: 7, 8»).
        jarvis_vision.configurar_numeracion(_numeracion_fija_monitores)
        self._init_gestures()
        self._refresh_gesture_indicator()
        if not self._audio_preferido():
            self._set_audio_enabled(False)
        self._continuous_transcribing = False
        if self._wakeword_preferida():
            self._start_wakeword()
        self._refresh_wakeword_indicator()
        self._refresh_autostart_button()
        self._refresh_settings_info()
        if jarvis_autostart.arrancado_con_windows():
            # Al encender la PC: directo a la bandeja, sin abrir ventanas.
            self._hide_to_tray()
        self._routines_panel: RoutinesPanel | None = None
        self._vision: dict | None = None
        self.root.after(100, self._poll_events)
        self.root.after(5000, self._check_scheduled_routines)
        self._learning_running = False
        self._vectors_synced = False
        self.root.after(30000, self._check_learning)
        self.root.after(20000, self._check_morning_brief)
        self.root.after(240000, self._check_energy_week)  # jarvis_app_energia
        self.root.after(45000, self._check_pc_started)  # jarvis_app_rutinas, con la tele y los focos ya conectados
        self.root.after(300000, self._check_suggestions)
        self.root.after(60000, self._check_tv_connection)
        self.root.after(self._TV_ESPERA_SIN_CONEXION_MS, self._tv_sin_conexion)
        self.root.after(8000, self._check_lights)  # la insignia de AURA (jarvis_app_focos)
        try:
            # Un aviso de cierre que quedó de antes (Jarvis ya estaba cerrado) no cuenta.
            (core.APP_DIR / self.SOLICITUD_CIERRE).unlink(missing_ok=True)
        except OSError:
            logging.exception("No se pudo borrar una solicitud de cierre antigua.")
        self.root.after(2000, self._check_close_request)
        self._dashboard_running = False
        self.root.after(1500, self._schedule_dashboard)
        self._set_status("INICIANDO SERVICIOS DOCKER…", CYAN)
        threading.Thread(
            target=self._docker_start_worker,
            name="JarvisDockerStartup",
            daemon=True,
        ).start()
        threading.Thread(
            target=self._ollama_gpu_worker,
            name="JarvisOllamaGPU",
            daemon=True,
        ).start()
        threading.Thread(
            target=self._startup_checks_worker,
            name="JarvisStartupChecks",
            daemon=True,
        ).start()
        if self.integraciones.error:
            self.events.put(("integrations_error", self.integraciones.error))
        try:
            self.mcp.iniciar(self._on_mcp_connected)
        except Exception:
            logging.exception("No se pudieron iniciar los servidores MCP.")

        try:
            core.iniciar_metricas()
        except OSError as error:
            logging.warning("Métricas no disponibles en el puerto 8000: %s", error)

    def _request_tray_show(self, _icon, _item) -> None:
        self.events.put(("tray_show",))

    def _request_tray_exit(self, _icon, _item) -> None:
        self.events.put(("tray_exit",))

    def _request_tray_compact(self, _icon, _item) -> None:
        self.events.put(("compact_toggle",))

    # Jarvis corre como administrador y no se puede cerrar desde fuera sin
    # elevar. Para instalar una versión nueva basta con crear este archivo en
    # su carpeta: Jarvis lo borra y se cierra limpiamente (como «Salir»).
    SOLICITUD_CIERRE = "cerrar.solicitud"
    SOLICITUD_DIAGNOSTICO = "diagnostico.solicitud"  # qué hilo gasta procesador: queda en logs/diagnostico.txt

    DASHBOARD_MS = 5000

    def _refresh_home_now(self) -> None:
        """Lee los datos del panel en un hilo (si la página está a la vista)."""
        if self._closing or getattr(self, "_dashboard_running", False):
            return
        try:
            if self._current_page != "inicio" or self.root.state() in ("withdrawn", "iconic"):
                return
        except tk.TclError:
            return
        self._dashboard_running = True
        vigilante = getattr(self, "health_watcher", None)
        salud = vigilante.ultimo if vigilante is not None else None

        def recolectar() -> None:
            try:
                datos = jarvis_dashboard.recolectar(salud)
            except Exception:
                logging.exception("No se pudieron reunir los datos del panel de inicio.")
                datos = jarvis_dashboard.DatosPanel()
            self.events.put(("dashboard_data", datos))

        threading.Thread(target=recolectar, name="JarvisPanel", daemon=True).start()

    def _schedule_dashboard(self) -> None:
        if self._closing:
            return
        self._refresh_home_now()
        self.root.after(self.DASHBOARD_MS, self._schedule_dashboard)

    def _check_close_request(self) -> None:
        if self._closing:
            return
        solicitud = core.APP_DIR / self.SOLICITUD_CIERRE
        try:
            if solicitud.exists():
                solicitud.unlink()
                logging.info("Cierre solicitado con %s; Jarvis se cierra.", self.SOLICITUD_CIERRE)
                self._close()
                return
        except OSError:
            logging.exception("No se pudo leer la solicitud de cierre.")
        self._check_diagnostic_request()
        self.root.after(2000, self._check_close_request)

    def _check_diagnostic_request(self) -> None:
        solicitud = core.APP_DIR / self.SOLICITUD_DIAGNOSTICO
        try:
            if not solicitud.exists():
                return
            solicitud.unlink()
        except OSError:
            logging.exception("No se pudo leer la solicitud de diagnóstico.")
            return

        def correr() -> None:
            import jarvis_diagnostico

            try:
                jarvis_diagnostico.escribir(core.APP_DIR / "logs" / "diagnostico.txt")
                logging.info("Diagnóstico de los hilos escrito en logs/diagnostico.txt.")
            except Exception:
                logging.exception("No se pudo hacer el diagnóstico de los hilos.")

        threading.Thread(target=correr, name="JarvisDiagnostico", daemon=True).start()

    def _request_tray_autostart(self, _icon, _item) -> None:
        activar = not self._autostart_wanted
        self.events.put((
            "autostart_toggle",
            activar,
            "Bandeja: activar el inicio con Windows" if activar else "Bandeja: desactivar el inicio con Windows",
            False,
        ))

    def _hide_to_tray(self) -> None:
        if self._closing:
            return
        self.chat_window.withdraw()
        self.root.withdraw()
        self._set_status("EJECUTÁNDOSE EN SEGUNDO PLANO", CYAN)

    def _on_window_unmapped(self, _event) -> None:
        if not self._closing and self.root.state() == "iconic":
            self.root.after_idle(self._hide_to_tray)

    def _show_from_tray(self) -> None:
        if self._closing:
            return
        aviso = getattr(self, "floating", None)
        if aviso is not None:
            aviso.ocultar()
        if getattr(self, "compact_window", None) is not None:
            self._close_compact_window()
        self.root.deiconify()
        if self.root.state() == "iconic":
            self.root.state("normal")
        self.root.lift()
        self.root.focus_force()

    def _announce(self, text: str, *, alarm: bool = False, imagen: bytes | None = None,
                  movil_jugando: bool = False, campana: bool = False) -> None:
        """Aviso que no responde a una orden: chat, notificación de Windows,
        sonido opcional y voz. No cambia el estado ocupado/libre de la app.
        ``campana`` (2026-12-07, avisos de cámaras): va a la campana 🔔 de la cabecera en lugar del chat.

        Jugando (modo juego con silencio), los avisos no urgentes solo quedan en el chat y se
        resumen al cerrar el juego; las alarmas y los de temperatura suenan igual."""
        if getattr(self, "_game_quiet", False) is True and not alarm:
            # movil_jugando (cámaras, 2026-12-05): sin voz ni burbuja sobre el juego, pero el celular avisa.
            if campana:
                self._a_la_campana(text, "info" if movil_jugando else None, imagen)
            elif movil_jugando:
                self._quiet_message(text, aviso="info", imagen=imagen)
            else:
                self._quiet_message(text)
            self._quiet_backlog = [*getattr(self, "_quiet_backlog", []), text]
            return
        if campana:
            self._a_la_campana(text, "alarm" if alarm else "info", imagen)
        elif imagen:
            self._add_message("assistant", text, aviso="alarm" if alarm else "info", imagen=imagen)
        else:
            self._add_message("assistant", text, aviso="alarm" if alarm else "info")
        self._set_status("⏰ " + text[:60].upper() if alarm else text[:60].upper(), CYAN)
        try:
            self.tray_icon.notify(text, "J.A.R.V.I.S.")
        except Exception:
            logging.debug("No se pudo mostrar la notificación de Windows.", exc_info=True)

        def sonar_y_hablar() -> None:
            if alarm:
                try:
                    jarvis_reminders.reproducir_alarma()
                except Exception:
                    logging.exception("No se pudo reproducir la alarma.")
            if not self.audio_enabled:
                return
            # Al arrancar, los avisos (p. ej. disco casi lleno) llegaban antes de que el servidor
            # de voz estuviera listo y fallaban: se espera a que termine de iniciar.
            listo = getattr(self, "_docker_start_finished", None)
            if listo is not None:
                listo.wait(timeout=120)
            try:
                audio = core.generar_audio_tts(text)
            except Exception:
                logging.exception("No se pudo generar el audio del aviso.")
                return
            self.events.put(("announce_audio", audio))

        threading.Thread(target=sonar_y_hablar, name="JarvisAviso", daemon=True).start()

    # --- Resumen «Buenos días» ----------------------------------------------

    # --- Archivos por voz ---------------------------------------------------------

    # --- Aprendizaje automático ---------------------------------------------

    _LEARNING_INTERVAL_MS = 60000

    def _check_learning(self) -> None:
        """Cada minuto: si hay conversaciones inactivas sin revisar, aprende de ellas.

        Con un juego abierto espera: revisarlas cargaría el modelo en la GPU (~9 GB, 2 h) en plena
        partida (2026-11-17). Quedan pendientes y se revisan al cerrar el juego."""
        if self._closing:
            return
        self.root.after(self._LEARNING_INTERVAL_MS, self._check_learning)
        if self._learning_running or self.busy:
            return
        vigilante = getattr(self, "games_watcher", None)
        if vigilante is not None and vigilante.jugando:
            return
        self._learning_running = True
        threading.Thread(target=self._learning_worker, name="JarvisAprendizaje", daemon=True).start()

    def _learning_worker(self) -> None:
        try:
            if not self._vectors_synced:
                jarvis_memory.sincronizar_vectores()
                self._vectors_synced = True
            avisos = jarvis_aprendizaje.procesar_pendientes()
        except Exception:
            logging.exception("Falló el aprendizaje automático.")
            avisos = []
        finally:
            self._learning_running = False
        if avisos:
            self.events.put(("learned", avisos))

    def _ollama_gpu_worker(self) -> None:
        """Si Ollama arrancó sin la tarjeta gráfica, lo reinicia (ver jarvis_ollama_gpu)."""
        try:
            aviso = jarvis_ollama_gpu.asegurar_gpu()
        except Exception:
            logging.exception("No se pudo comprobar si Ollama usa la tarjeta gráfica.")
            return
        if aviso:
            self.events.put(("ollama_gpu_notice", aviso))

    def _docker_start_worker(self) -> None:
        if self._retomar_cerrados_por_juego():  # jarvis_app_juego: Jarvis se abrió en medio de un juego
            self._docker_start_finished.set()
            return
        self._levantar_docker()

    def _levantar_docker(self) -> None:
        try:
            # Al encender la PC, Docker Desktop también está arrancando: más margen.
            core.iniciar_servicios_docker(
                espera=300 if jarvis_autostart.arrancado_con_windows() else 120
            )
        except (OSError, RuntimeError, ValueError) as error:
            logging.exception("No se pudieron iniciar los servicios Docker.")
            self.events.put(("docker_services_error", str(error)))
        else:
            self.events.put(("docker_services_ready",))
            try:
                jarvis_windows.ocultar_docker_desktop()  # pedido del usuario: Docker a la bandeja
            except Exception:
                logging.exception("No se pudo cerrar la ventana de Docker Desktop.")
            core.precalentar_stt()  # respaldo si la voz en la GPU no está disponible
        finally:
            self._docker_start_finished.set()

    def _startup_checks_worker(self) -> None:
        """Comprueba Ollama y limpia respuestas antiguas sin bloquear el arranque."""
        try:
            ollama = jarvis_health.comprobar_ollama()
            if not ollama.ok:
                logging.warning("Ollama no disponible al iniciar: %s", ollama.detalle)
                self.events.put(("ollama_unavailable", ollama.detalle))
            else:
                jarvis_agent.configurar_calentamiento(lambda: (self.tool_registry, self.conversation_id))
                self._preload_llm("arranque")
        except Exception:
            logging.exception("No se pudo comprobar Ollama al iniciar.")
        try:
            import jarvis_stt_gpu

            if jarvis_games_watch.juegos_abiertos(jarvis_games_watch.carpetas_de_juegos()):
                # Jarvis arrancó con un juego abierto (el vigilante no avisa «al abrir»): la
                # memoria de video queda para el juego hasta que se cierre.
                jarvis_stt_gpu.liberar()
                self._game_quiet = self._game_quiet_enabled()
            else:
                jarvis_stt_gpu.cargar(core.CARPETA_STT_GPU)  # ~3 s; así la primera orden no espera
        except Exception:
            logging.exception("No se pudo preparar la voz a texto en la GPU.")
        try:
            self.tv.conectar()  # si está vinculada; se reconecta sola si la tele se apaga
        except Exception:
            logging.exception("No se pudo conectar con la tele.")
        try:
            core.limpiar_respuestas()
        except Exception:
            logging.exception("No se pudieron limpiar las respuestas antiguas.")
        try:
            import jarvis_respaldo

            jarvis_respaldo.respaldar(Path(core.DB_PATH))
        except Exception:
            logging.exception("No se pudo respaldar la memoria de Jarvis.")
        try:
            mapa = jarvis_displays.cargar_mapa(core.obtener_preferencia)
            _pantallas, mapa = jarvis_displays.listar_pantallas(mapa)
            jarvis_displays.guardar_mapa(core.guardar_preferencia, mapa)
        except Exception:
            logging.exception("No se pudo actualizar el mapa de monitores.")
        jarvis_vision.configurar_numeracion(_numeracion_fija_monitores)

    # --- Modo juego -------------------------------------------------------------

    _PREFERENCIA_AVISOS_DISCO = "avisos_disco"

    def _first_disk_alert_today(self, clave: str) -> bool:
        """El vigilante avisa de cada disco una vez al día, pero lo olvidaba al reiniciar Jarvis
        (el aviso salía en cada arranque): se recuerda el día en las preferencias."""
        if not clave:
            return True
        hoy = datetime.now().date().isoformat()
        try:
            avisados = json.loads(core.obtener_preferencia(self._PREFERENCIA_AVISOS_DISCO) or "{}")
            if not isinstance(avisados, dict):
                avisados = {}
            if avisados.get(clave) == hoy:
                return False
            avisados = {k: v for k, v in avisados.items() if v == hoy}
            avisados[clave] = hoy
            core.guardar_preferencia(self._PREFERENCIA_AVISOS_DISCO, json.dumps(avisados))
        except Exception:
            logging.exception("No se pudo recordar el aviso de disco.")
        return True

    def _on_mcp_connected(self, servidor: str, herramientas: list[HerramientaMCP]) -> None:
        """Se llama desde el hilo MCP; el registro de herramientas es seguro entre hilos."""
        nombres = self.mcp.registrar_herramientas(self.tool_registry, servidor, herramientas)
        self.events.put(("mcp_connected", servidor, len(nombres)))

        def releer() -> None:  # cambiaron las herramientas: que la IA las lea antes de la primera pregunta
            if jarvis_agent.modelo_cargado():
                jarvis_agent.calentar(esperar=True)

        threading.Thread(target=releer, name="JarvisCalentarIA", daemon=True).start()  # tarda: no frena al hilo de MCP

    def _integration_checks(self) -> list[jarvis_health.Comprobacion]:
        checks = [
            jarvis_health.Comprobacion(f"Plugin {plugin.nombre}", True, plugin.descripcion)
            for plugin in self.plugins.cargados
        ]
        checks += [
            jarvis_health.Comprobacion(f"Plugin {nombre}", False, error)
            for nombre, error in self.plugins.errores.items()
        ]
        for servidor, estado in self.mcp.estado.items():
            checks.append(
                jarvis_health.Comprobacion(
                    f"MCP {servidor}", estado.startswith("conectado"), estado
                )
            )
        if self.integraciones.error:
            checks.append(
                jarvis_health.Comprobacion("Integraciones", False, self.integraciones.error)
            )
        return checks

    def _docker_shutdown_worker(self) -> None:
        try:
            self.mcp.detener()
        except Exception:
            logging.exception("No se pudieron detener los servidores MCP.")
        if not self._docker_start_finished.wait(timeout=15):
            logging.warning("Docker todavía estaba arrancando al cerrar: no lo espero.")
        if self.__dict__.get("_docker_por_juego") is True:  # ya está cerrado
            self.events.put(("docker_shutdown_done",))
            return
        try:
            core.detener_servicios_docker()
        except (OSError, RuntimeError, ValueError) as error:
            logging.exception("No se pudieron detener los servicios Docker.")
            self.events.put(("docker_shutdown_error", str(error)))
            return
        self.events.put(("docker_shutdown_done",))

    # --- Respuesta en vivo (texto y voz mientras el modelo escribe) -------------

    # --- Clic y escritura en pantalla ------------------------------------------

    # --- Comandos personalizados (rutinas con disparador «frase») -----------

    def _poll_events(self) -> None:
        try:
            while True:
                event = self.events.get_nowait()
                try:
                    if event[0] == "transcript":
                        self._add_message("user", event[1])
                        self._set_status("GENERANDO RESPUESTA…", CYAN)
                    elif event[0] == "tool_confirmation":
                        _, name, description, risk, arguments, reply = event
                        if not self._closing and self._pending_plan_reply is None:
                            self._show_tool_confirmation(name, description, risk, arguments, reply)
                            continue
                        if self._closing:
                            approved = False
                        else:
                            if self.root.state() == "withdrawn":
                                self._show_from_tray()
                            approved = messagebox.askyesno(
                                "Confirmar acción de Jarvis",
                                (
                                    f"¿Autorizas esta acción?\n\n"
                                    f"Herramienta: {name}\n"
                                    f"Riesgo: {risk}\n"
                                    f"Acción: {description}\n"
                                    f"Parámetros:\n"
                                    f"{json.dumps(arguments, ensure_ascii=False, indent=2)}"
                                ),
                                parent=self.root,
                                icon="warning" if risk == "high" else "question",
                            )
                        reply.put(approved)
                    elif event[0] == "power_countdown":
                        _, nombre, accion, reply = event
                        self._show_power_countdown(nombre, accion, reply)
                    elif event[0] == "power_confirmation":
                        _, action, reply = event
                        if self.root.state() == "withdrawn":
                            self._show_from_tray()
                        self._show_power_confirmation(action, reply)
                    elif event[0] == "plan_confirmation":
                        _, goal, actions, reply = event
                        if self.root.state() == "withdrawn" and not self._closing:
                            self._show_from_tray()
                        self._show_plan_confirmation(goal, actions, reply)
                    elif event[0] == "routine_save_confirmation":
                        _, goal, actions, reply = event
                        if self.root.state() == "withdrawn" and not self._closing:
                            self._show_from_tray()
                        self._show_plan_confirmation(
                            goal,
                            actions,
                            reply,
                            kind="routine_save",
                        )
                    elif event[0] == "mcp_connected":
                        _, servidor, cantidad = event
                        logging.info("Integración MCP %s lista (%s herramientas).", servidor, cantidad)
                        if not self.busy and self.recorder is None:
                            self._set_status(f"INTEGRACIÓN {servidor.upper()} LISTA", CYAN)
                    elif event[0] == "integrations_error":
                        self._add_message(
                            "assistant",
                            f"Aviso: no activé las integraciones porque {event[1]}",
                        )
                    elif event[0] == "compact_toggle":
                        if self._compact_mode_active():
                            self._exit_compact_mode()
                        else:
                            self._enter_compact_mode()
                    elif event[0] == "cleanup_preview":
                        self._show_cleanup_preview(*event[1:])
                    elif event[0] == "cleanup_decision":
                        self._on_cleanup_decision(*event[1:])
                    elif event[0] == "voice_sample":
                        self._play_audio(event[1])
                    elif event[0] == "voice_sample_error":
                        self._set_status("NO PUDE PROBAR LA VOZ", ERROR)
                        self._add_message("assistant", event[1])
                    elif event[0] == "mobile_text":
                        self._on_mobile_text(event[1])
                    elif event[0] == "mobile_audio":
                        self._on_wakeword_command(event[1], verificar_voz=False)
                    elif event[0] == "mobile_answer":
                        respuestas = self._mobile_callbacks.pop(event[1], None)
                        if respuestas is not None:
                            respuestas[0 if event[2] else 1]()
                    elif event[0] == "mobile_cancel":
                        self._cancel_current_operation()
                    elif event[0] == "games_list":
                        self._render_games(event[1])
                    elif event[0] == "portada_juego":
                        self._portada_juego_lista(event[1])
                    elif event[0] == "mobile_screen":
                        self._show_screen_badge()
                    elif event[0] == "mobile_control_request":
                        self._on_mobile_control_request()
                    elif event[0] == "mobile_control_changed":
                        self._refresh_screen_badge()
                    elif event[0] == "mobile_file_received":
                        self._add_message("assistant", f"📥 Recibí «{event[1]}» del celular "
                                          f"({jarvis_archivos.tamano_legible(event[2])}). Está en Descargas.")
                    elif event[0] == "mobile_shared":
                        if event[1] == "link":
                            self._add_message("assistant", f"🔗 Abrí en la PC el link que compartiste: {event[2]}")
                        else:
                            self._add_message("assistant", "📋 Copié en el portapapeles de la PC el texto que "
                                                           "compartiste desde el celular.")
                    elif event[0] == "mobile_vision":
                        self._start_mobile_vision(event[1], event[2], event[3])
                    elif event[0] == "mobile_paired":
                        self.mobile_code.configure(text="✓ Celular vinculado")
                        self._refresh_mobile_settings()
                    elif event[0] == "gpu_profile_applied":
                        self._add_message("assistant", "🛠 " + event[1])
                    elif event[0] == "gpu_profile_button":
                        self._refresh_gpu_profile_button()
                    elif event[0] == "gpu_profile_warning":
                        self._announce(event[1], alarm=True)
                    elif event[0] == "health_alert":
                        self._announce(event[1], alarm=True)
                    elif event[0] == "disk_alert":
                        if self._first_disk_alert_today(event[2] if len(event) > 2 else ""):
                            self._announce(event[1])
                    elif event[0] in ("health_notice", "service_alert", "service_recovered"):
                        self._announce(event[1])
                    elif event[0] == "taskbar_unfixable":
                        self._on_taskbar_unfixable(event[1], event[2])
                    elif event[0] == "display_keep":
                        _, descripcion, reply = event
                        if self._closing:
                            reply.put(False)
                        else:
                            self._show_display_keep_dialog(descripcion, reply)
                    elif event[0] == "gesture_monitor":
                        self._set_status(f"✋ PUNTERO EN EL MONITOR {event[1]}", CYAN)
                    elif event[0] == "vision_cancelled":
                        self._add_message(
                            "assistant", "Descarté la captura; no se envió nada al modelo."
                        )
                        self._set_status("CAPTURA DESCARTADA", MUTED)
                        self._set_idle()
                    elif event[0] in RUTAS_DE_ORDENES:  # una orden dicha (o de la bandeja)
                        if event[0] != "autostart_toggle" or event[3]:
                            self._set_idle()  # la voz dejó a Jarvis «ocupado» transcribiendo
                        OrdenesMixin._ejecutar_ruta(self, event)
                        self._soltar_cartel()
                    elif event[0] == "cancelled":
                        self._clear_live_answer()
                        self._add_message("assistant", event[1])
                        self._set_status("OPERACIÓN CANCELADA", MUTED)
                        self._set_idle()
                    elif event[0] == "ollama_unavailable":
                        self._add_message(
                            "assistant",
                            f"Aviso: Ollama {event[1]} Las órdenes directas (volumen, "
                            "YouTube, consultas del equipo…) funcionan igual; las preguntas "
                            "al asistente fallarán hasta que Ollama esté disponible.",
                        )
                        if not self.busy:
                            self._set_status("OLLAMA NO DISPONIBLE", ERROR)
                    elif event[0] == "device_event":
                        self._registrar_internet(event[1])
                        self._handle_device_event(*event[1:3])
                    elif event[0] == "vista_recargar":
                        self._cargar_vista(event[1], forzar=True)
                    elif event[0] == "red_aparato_nuevo":
                        self._on_red_aparato_nuevo(event[1])
                    elif event[0] == "router2_aviso":  # 2026-12-26: se cayó o volvió el segundo router
                        self._announce(event[1], movil_jugando=True, campana=True)
                    elif event[0] == "routines_changed":  # se activó o pausó una desde el celular
                        panel = self._routines_panel
                        if panel is not None and panel.is_open():
                            panel.refresh()
                    elif event[0] == "mobile_run_routine":
                        self._run_routine_from_mobile(event[1])
                    elif event[0] == "routine_say":
                        self._announce(event[1])
                    elif event[0] == "tv_state":
                        self._refresh_tv_views()
                        self._tv_eventos()
                    elif event[0] == "tv_entrada":
                        self._on_tv_entrada(event[1], event[2])
                    elif event[0] in ("sonido_refrescar", "sonido_datos", "sonido_error"):
                        self._on_sonido_evento(event)
                    elif event[0] in ("luces_refrescar", "luces_lista", "luces_foco", "luces_datos", "luces_leidas", "luces_info",
                                      "luces_error"):
                        self._on_luces_evento(event)
                    elif event[0] in ("enchufes_refrescar", "enchufes_lista", "enchufes_uno", "enchufes_datos", "enchufes_leidos",
                                      "enchufes_info", "enchufes_error"):
                        self._on_enchufes_evento(event)
                    elif event[0] in ("energia_datos", "energia_info", "energia_error", "energia_refrescar"):
                        self._on_energia_evento(event)
                    elif event[0] in ("discos_datos", "discos_info", "discos_error", "discos_liberado"):
                        self._on_discos_evento(event)
                    elif event[0] == "aura3d_abrir":
                        self._on_aura3d_abrir(event[1], event[2])
                    elif event[0] == "aura3d_alternar":
                        self._on_aura3d_alternar(event[1], event[2])
                    elif event[0] == "supresion_trabada":
                        self._on_supresion_trabada()
                    elif event[0] == "supresion_confirmada":
                        self._on_supresion_confirmada()
                    elif event[0] in ("tv_info", "tv_error"):
                        self._refresh_tv_views()
                        self._set_status(event[1][:70].upper(), ERROR if event[0] == "tv_error" else CYAN)
                        estado = getattr(self, "tv_settings_hint", None)
                        if estado is not None:
                            estado.configure(text=event[1], fg=ERROR if event[0] == "tv_error" else MUTED)
                    elif event[0] == "game_mode_info":
                        self._quiet_message(event[1])
                    elif event[0] == "show_commands_help":
                        self._open_commands_help(event[1])
                    elif event[0] == "close_commands_help":
                        self._close_commands_help()
                    elif event[0] == "notifications_read":
                        self._bandeja_notificaciones().marcar_leidas()
                    elif event[0] == "camera_alarm":
                        self._on_camera_alarm(event[1], event[2])
                    elif event[0] == "camera_alarm_ready":
                        self._avisar_camara(event[1], event[2])
                    elif event[0] == "camera_status":
                        self._on_camera_status(event[1], event[2])
                    elif event[0] == "historial_equipo":
                        self._pintar_historial(event[1], event[2])
                    elif event[0] == "frigate_event":
                        self._on_frigate_event(event[1], event[2], event[3])
                    elif event[0] == "camera_stuck":
                        self._on_camera_stuck(event[1], event[2])
                    elif event[0] in ("game_started", "game_stopped"):
                        if event[0] == "game_started":
                            self._on_game_started(event[1])
                        else:
                            self._on_game_stopped()
                        self._refresh_games_widget()  # la marca «ABIERTO»
                        self._handle_device_event(
                            jarvis_routines.DISPARADOR_JUEGO_ABIERTO if event[0] == "game_started"
                            else jarvis_routines.DISPARADOR_JUEGO_CERRADO,
                            detalle=event[1],
                        )
                    elif event[0] == "routine_due":
                        self._pending_routines.put(event[1])
                    elif event[0] == "routine_result":
                        _, routine, succeeded, result = event
                        self._routine_active = False
                        automatica = (
                            getattr(routine, "permission", "") == jarvis_routines.PERMISO_AUTOMATICA
                        )
                        if succeeded:
                            status = (
                                f"Rutina «{routine.name}» completada"
                                + (" automáticamente" if automatica else "")
                                + (f": {result}" if result else ".")
                            )
                        else:
                            status = f"Rutina «{routine.name}» no completada: {result}"
                        try:
                            core.guardar_turno(
                                self.conversation_id,
                                f"Ejecutar rutina programada: {routine.name}",
                                status,
                            )
                        except Exception:
                            logging.exception(
                                "No se pudo guardar el resultado de la rutina %s.",
                                routine.name,
                            )
                        self._add_message("assistant", status)
                        self._set_status(
                            "RUTINA COMPLETADA" if succeeded else "RUTINA INTERRUMPIDA",
                            CYAN if succeeded else ERROR,
                        )
                        self._set_idle()
                    elif event[0] == "frigate_horario":  # Frigate arrancó: empieza el horario de las descripciones
                        if self.__dict__.get("_descripciones_vigilando"):
                            self._aplicar_descripciones()
                        else:
                            self._revisar_descripciones()
                    elif event[0] == "frigate_horario_pintar":
                        self._pintar_horario_descripciones()
                    elif event[0] == "routine_skipped":  # todo lo que hace ya estaba hecho: sin preguntar ni avisar
                        self._routine_active = False
                        self._set_idle()
                    elif event[0] == "routine_scheduler_error":
                        self._add_message(
                            "assistant",
                            f"No pude revisar las rutinas programadas: {event[1]}",
                        )
                        self._set_status("ERROR DEL PLANIFICADOR", ERROR)
                    elif event[0] == "plan_voice_decision":
                        _, decision, transcript = event
                        approval_kind = self._pending_approval_kind or "plan"
                        if self._pending_plan_reply is None:
                            continue
                        self._add_message("user", f"Confirmación por voz: {transcript}")
                        if decision is None:
                            self._set_plan_voice_controls(recording=False)
                            self.mic_button.configure(state="normal", text=self._texto_mic(), fg=CYAN)
                            self._set_status(
                                f"NO RECONOCÍ «{transcript[:36]}»; "
                                + self._approval_hint(approval_kind),
                                ERROR,
                            )
                        else:
                            self._resolve_plan_approval(decision)
                            self._set_status(
                                {
                                    "routine_save": (
                                        "GUARDADO DE RUTINA CANCELADO POR VOZ",
                                        "RUTINA AUTORIZADA PARA GUARDAR POR VOZ",
                                    ),
                                    "vision": (
                                        "CAPTURA DESCARTADA POR VOZ",
                                        "ANALIZANDO LA CAPTURA…",
                                    ),
                                    "power": (
                                        "CANCELADO POR VOZ",
                                        "CONFIRMADO POR VOZ",
                                    ),
                                    "screen": (
                                        "CANCELADO POR VOZ",
                                        "CONFIRMADO POR VOZ",
                                    ),
                                }.get(
                                    approval_kind,
                                    ("PLAN RECHAZADO POR VOZ", "PLAN APROBADO POR VOZ"),
                                )[bool(decision)],
                                CYAN if decision else MUTED,
                            )
                    elif event[0] == "plan_voice_unrecognized":
                        if self._pending_plan_reply is None:
                            continue
                        approval_kind = self._pending_approval_kind or "plan"
                        self._set_plan_voice_controls(recording=False)
                        self.mic_button.configure(state="normal", text=self._texto_mic(), fg=CYAN)
                        self._set_status(
                            "NO RECONOCÍ LA DECISIÓN; " + self._approval_hint(approval_kind),
                            ERROR,
                        )
                    elif event[0] == "plan_voice_error":
                        if self._pending_plan_reply is None:
                            continue
                        logging.error("No se pudo reconocer la aprobación por voz: %s", event[1])
                        self._set_plan_voice_controls(recording=False)
                        self.mic_button.configure(state="normal", text=self._texto_mic(), fg=CYAN)
                        self._set_status("ERROR DE VOZ; USA LOS BOTONES", ERROR)
                    elif event[0] == "plan_confirmation_timeout":
                        _, reply = event
                        if self._pending_plan_reply is reply:
                            self._resolve_plan_approval(False)
                    elif event[0] == "tool_ui_request":
                        _, action, value, reply = event
                        try:
                            if action == "set_audio":
                                self._set_audio_enabled(value)
                                try:
                                    core.guardar_preferencia(self._PREFERENCIA_AUDIO, "1" if value else "0")
                                except Exception:
                                    logging.exception("No se pudo guardar la preferencia de las respuestas habladas.")
                                result = (
                                    "Audio de Jarvis activado."
                                    if value
                                    else "Audio de Jarvis silenciado."
                                )
                            elif action == "show_cameras":
                                result = self._mostrar_camaras(value)
                            elif action == "refresh_camera_alerts":
                                self._refrescar_boton_avisos()
                                result = "ok"
                            elif action == "rescale_jarvis":
                                result = self._reaplicar_escala()
                            elif action == "set_compact":
                                if value:
                                    self._enter_compact_mode()
                                    result = "Modo compacto activado. Toca el orbe para hablarme."
                                else:
                                    self._exit_compact_mode()
                                    result = "Volví a la ventana completa."
                            elif action == "set_voice":
                                result = self._set_voice(value)
                            elif action == "set_theme":
                                result = self._set_theme(value)
                            elif action == "games_widget":
                                result = self._set_games_widget(value)
                            elif action == "minimize_jarvis":
                                self._hide_to_tray()
                                result = "Jarvis se minimizó en la bandeja."
                            elif action == "maximize_jarvis":
                                self._show_from_tray()  # por si estaba en la bandeja o minimizado
                                self.root.state("zoomed")
                                result = "La ventana de Jarvis se maximizó."
                            elif action in ("show_jarvis", "restore_jarvis"):
                                # Minimizado, Jarvis queda oculto en la bandeja: la búsqueda de
                                # ventanas no lo ve, así que se trae desde aquí.
                                self._show_from_tray()
                                if action == "restore_jarvis":
                                    self.root.state("normal")
                                result = ("Traje Jarvis al frente." if action == "show_jarvis"
                                          else "Restauré la ventana de Jarvis.")
                            else:
                                raise ValueError(f"Acción de interfaz desconocida: {action}")
                        except Exception as error:
                            logging.exception("Falló una acción de interfaz solicitada por herramienta.")
                            reply.put((False, str(error)))
                        else:
                            reply.put((True, result))
                    elif event[0] == "global_hotkey_ready":
                        logging.info("Atajo global F9 registrado para el micrófono.")
                    elif event[0] == "global_hotkey_unavailable":
                        logging.error("No se pudo registrar el atajo global F9: %s", event[1])
                        self._set_status("F9 NO DISPONIBLE; USA EL BOTÓN MIC", ERROR)
                    elif event[0] == "reminder_due":
                        recordatorio = event[1]
                        self._announce(
                            jarvis_reminders.describir_aviso(recordatorio, datetime.now()),
                            alarm=True,
                        )
                    elif event[0] == "headset_battery_low":
                        self._announce(
                            f"Batería baja en los auriculares: queda alrededor de un {event[1]} %."
                        )
                    elif event[0] == "announce_audio":
                        audio = event[1]
                        if self.audio_enabled and self.recorder is None and Path(audio).is_file():
                            self._play_audio(audio)
                    elif event[0] == "learned":
                        self._add_message(
                            "assistant",
                            "🧠 " + "\n".join(event[1])
                            + "\n(Si algo no es correcto, di «olvida el recuerdo N».)",
                        )
                    elif event[0] == "ollama_gpu_notice":
                        self._add_message("assistant", event[1])
                    elif event[0] == "dashboard_data":
                        self._dashboard_running = False
                        self._render_home(event[1])
                    elif event[0] == "docker_services_ready":
                        self._voice_services_ready = True
                        logging.info("Servicios Docker de STT y TTS listos.")
                        if not self._closing and not self.busy and self.recorder is None:
                            self._set_status("SERVICIOS DOCKER LISTOS", CYAN)
                    elif event[0] == "docker_services_error":
                        logging.error("No se pudieron iniciar los servicios Docker: %s", event[1])
                        if not self._closing:
                            self._add_message(
                                "assistant",
                                f"No pude iniciar los servicios de voz en Docker: {event[1]}",
                            )
                            if not self.busy and self.recorder is None:
                                self._set_status("ERROR AL INICIAR DOCKER", ERROR)
                    elif event[0] == "docker_shutdown_done":
                        self._finish_close()
                        return
                    elif event[0] == "docker_shutdown_error":
                        # Antes un cartel: el cierre quedaba esperando a que alguien lo aceptara.
                        logging.error("No pude detener los contenedores STT y TTS: %s", event[1])
                        self._finish_close()
                        return
                    elif event[0] == "tray_show":
                        self._show_from_tray()
                    elif event[0] == "tray_exit":
                        self._close()
                    elif event[0] == "tray_error":
                        logging.error("Icono de bandeja no disponible: %s", event[1])
                        if not self._closing:
                            self._set_status("BANDEJA NO DISPONIBLE", ERROR)
                    elif event[0] == "global_microphone_hotkey":
                        self._on_orb_click()
                    elif event[0] == "campo_barra_hotkey":
                        self._escribir_en_la_barra()
                    elif event[0] == "gesture":
                        self._on_gesture(event[1])
                    elif event[0] == "claude_progress":
                        self._on_claude_progress(event[1])
                    elif event[0] == "claude_reply":
                        self._on_claude_reply(event[1], event[2])
                    elif event[0] == "claude_dictado":
                        self._on_claude_dictado(event[1])
                    elif event[0] == "claude_send":
                        self._claude_send(event[1])
                    elif event[0] in ("listening_pause_changed", "mic_paused_by"):
                        self._refresh_pause_indicator()
                    elif event[0] == "ejecutable_juego":
                        import jarvis_ui_juegos

                        jarvis_ui_juegos.archivo_elegido(self, *event[1:])
                    elif event[0] == "correccion_pregunta":
                        self._set_idle()
                        self._preguntar_correccion(*event[1:])
                    elif event[0] == "correccion_respuesta":
                        self._set_idle()
                        self._resolver_correccion(*event[1:])
                    elif event[0] == "multi_orders":
                        self._set_idle()  # la voz dejó a Jarvis «ocupado» transcribiendo
                        self._run_orders(event[1])
                    elif event[0] == "volume_bar":
                        self._show_volume_bar(event[1])
                    elif event[0] == "gesture_recorded":
                        self._on_gesture_recorded(event[1], event[2])
                    elif event[0] == "gesture_progress":
                        self._on_gesture_progress(event[1])
                    elif event[0] == "gesture_shortcut":
                        self._on_gesture_shortcut(event[1], event[2])
                    elif event[0] == "gesture_pointer":
                        self._on_gesture_pointer(event[1])
                    elif event[0] == "gesture_stats":
                        self._on_gesture_stats(event[1], event[2])
                    elif event[0] == "gestures_error":
                        self._on_gestures_error(event[1])
                    elif event[0] == "speaker_rejected":
                        self._on_speaker_rejected(event[1])
                    elif event[0] == "continuous_utterance":
                        self._on_continuous_utterance(event[1], cortada=len(event) > 2 and bool(event[2]))
                    elif event[0] == "speaker_unsure":
                        self._set_status("NO RECONOCÍ TU VOZ: REPETILO O APRETÁ F9", ERROR)
                    elif event[0] == "continuous_result":
                        self._on_continuous_result(event[1])
                    elif event[0] == "wakeword_ready":
                        logging.info("Escucha lista (%s).",
                                     "continua" if self._continuous_listening() else "«Hey Jarvis»")
                        self._refresh_wakeword_indicator()
                    elif event[0] == "wakeword_detected":
                        self._on_wakeword_detected()
                    elif event[0] == "wakeword_no_command":
                        if not self.busy and self._pending_plan_reply is None:
                            self._set_status("NO OÍ NINGUNA ORDEN", MUTED)
                    elif event[0] == "wakeword_command":
                        self._on_wakeword_command(event[1])
                    elif event[0] == "approval_utterance":
                        self._on_approval_utterance(event[1])
                    elif event[0] == "free_approval_result":
                        _, decision, transcript, reply = event
                        self._free_approval_busy = False
                        if self._pending_plan_reply is not reply:
                            continue  # esa confirmación ya se resolvió
                        if decision is None and transcript and self._anotar_para_despues(transcript):
                            continue  # con un cartel abierto dijiste otra orden: se hace después de responderlo
                        if decision is None:
                            # No era «sí» ni «no» (o era ruido): seguir esperando.
                            ajena = self.__dict__.get("_respuesta_ajena") is True
                            self._set_status(
                                ("TE OÍ, PERO NO RECONOCÍ TU VOZ: " if ajena else "") + self._approval_hint(self._pending_approval_kind or "plan"), CYAN
                            )
                            continue
                        self.events.put(("plan_voice_decision", decision, transcript))
                    elif event[0] == "microphone_missing":
                        self._on_microphone_missing()
                    elif event[0] == "microphone_back":
                        self._on_microphone_back()
                    elif event[0] == "wakeword_error":
                        self.wakeword_detector = None
                        self._refresh_wakeword_indicator()
                        self._add_message(
                            "assistant",
                            f"La palabra de activación dejó de funcionar: {event[1]}. "
                            "Puedes seguir usando F9.",
                        )
                        self._set_status("PALABRA DE ACTIVACIÓN NO DISPONIBLE", ERROR)
                    elif event[0] == "screen_approval":
                        self._show_screen_approval(*event[1:])
                    elif event[0] == "screen_execute":
                        self._execute_screen_action(*event[1:])
                    elif event[0] == "vista":
                        self._render_vista(event[1], event[2])
                        self._contornear(self._pages.get(event[1]))
                    elif event[0] == "winget_progreso":
                        self._progreso_winget(event[1])
                    elif event[0] == "programas_busqueda":
                        self._vista_programas.encontrados(event[1], event[2])
                    elif event[0] == "grabacion":
                        self._manejar_grabacion(event[1])
                    elif event[0] == "grabacion_lista":
                        self._grabacion_terminada(*event[1:])
                    elif event[0] == "autopilot_status":
                        self._set_status(event[1], CYAN)
                    elif event[0] == "screen_finished":
                        _, mensaje, command, conversation_id = event
                        self._finish_screen_action(mensaje, command, conversation_id)
                    elif event[0] == "direct_action_done":
                        _, _tool_name, response = event
                        self._show_direct_response(_tool_name, response)
                        self._set_idle()
                        self._mostrar_oferta_piloto()  # «control z» tras el piloto: tarjeta para revertir
                        self._refrescar_tras_accion()  # si el botón era de una vista, se vuelve a leer
                        if _tool_name in ("configure_display", "fix_display_scaling") \
                                and self._current_page == "ajustes":
                            self._refresh_monitor_map()
                    elif event[0] == "direct_action_error":
                        _, _tool_name, message = event
                        self._show_direct_response(_tool_name, message)
                        if not message.startswith("Cancelé"):
                            self._set_status("ACCIÓN NO COMPLETADA", ERROR)
                        else:
                            self._set_status("ACCIÓN CANCELADA", MUTED)
                        self._set_idle()
                        self._refrescar_tras_accion()
                    elif event[0] == "rutina_sugerida":
                        self._on_suggested_routine(event[1])
                    elif event[0] == "rutinas_cambiaron":
                        self._refresh_routines_panel()
                    elif event[0] == "action_result":
                        self._after_action(event[1])
                        if event[1].origen in ORIGENES_SIN_TARJETA and event[1].exitosa:
                            # Deslizadores y botones de la pestaña Música (celular), el scroll con la
                            # mano (gestos) o los botones del control de la tele (2026-11-26: llenaban el
                            # chat al navegar): ya se ven y quedan en el registro; en el chat, ruido.
                            # Los errores sí se muestran.
                            continue
                        self._show_action_result(event[1])
                        try:
                            tarjeta = self._add_action_card(event[1])
                            self._last_action_cards[event[1].herramienta] = tarjeta
                        except tk.TclError:
                            logging.exception("No se pudo dibujar la tarjeta de la acción.")
                    elif event[0] == "answer_delta":
                        self._show_live_answer(event[1])
                    elif event[0] == "answer":
                        _, answer, audio, elapsed = event
                        self._clear_live_answer()
                        if answer is None:
                            self._add_message(
                                "assistant",
                                "No pude obtener una respuesta. Comprueba que Ollama esté activo y vuelve a intentar.",
                            )
                        else:
                            self._add_message(
                                "assistant",
                                answer,
                                audio if audio and Path(audio).exists() else None,
                            )
                            self._set_status(f"LISTO  ·  {elapsed:.1f} S", CYAN)
                            ya_dicho = audio in self._spoken_audio
                            self._spoken_audio.discard(audio)
                            if (
                                self.audio_enabled
                                and not ya_dicho
                                and audio
                                and Path(audio).is_file()
                            ):
                                self._play_audio(audio)
                        self._set_idle()
                        self._mostrar_oferta_piloto()  # «¿Quieres que lo corrija?» → tarjeta del piloto
                    elif event[0] == "empty_transcript":
                        self._add_message(
                            "assistant",
                            "No pude reconocer voz en esa grabación. Intenta hablar más cerca del micrófono.",
                        )
                        self._set_idle()
                    elif event[0] == "error":
                        self._add_message("assistant", event[1])
                        self._set_status("ERROR", ERROR)
                        self._set_idle()
                    elif event[0] == "player_progress":
                        _, token, elapsed, duration = event
                        if token == self.player_token:
                            self.player_time.configure(
                                text=f"{self._format_time(elapsed)} / {self._format_time(duration)}"
                            )
                            self.player_progress.configure(
                                value=elapsed / duration * 100 if duration else 0
                            )
                    elif event[0] == "player_error":
                        _, token, message = event
                        if token == self.player_token:
                            self._set_status("ERROR DE REPRODUCCIÓN", ERROR)
                            self._add_message("assistant", f"No pude reproducir el audio: {message}")
                    elif event[0] == "player_finished":
                        _, token = event
                        if token == self.player_token:
                            self.player_toggle.configure(text="▶", state="disabled")
                            self.player_stop_button.configure(state="disabled")
                            if self.audio_enabled and not self.player_paused:
                                self.player_progress.configure(value=100)
                                self._set_status("REPRODUCCIÓN FINALIZADA", CYAN)
                except Exception as error:
                    logging.exception("Falló el manejo del evento %s.", event[0])
                    self._recover_from_event_error(event, error)
        except queue.Empty:
            pass
        finally:
            # Reprogramar siempre: un evento fallido no debe congelar la app.
            if not self._closing_finished and self.root.winfo_exists():
                self._start_next_pending_routine()
                self.root.after(100, self._poll_events)

    # --- Limpieza ------------------------------------------------------------------

    # --- Palabra de activación «Hey Jarvis» -------------------------------------

    # --- Inicio con Windows ---------------------------------------------------

    # --- Undervolt de la GPU (jarvis_gpu_tuning) -----------------------------------------

    # --- App del celular -------------------------------------------------------------

    # --- Control del mouse y el teclado desde el celular -------------------------------

    # --- «¿Qué es esto?» desde el celular ------------------------------------------------

    # --- Visión de pantalla (roadmap punto 6) ------------------------------------

    def _close(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._vigia_cierre = jarvis_cierre.vigilar(core.APP_DIR / "logs" / "cierre_trabado.txt", _terminar_proceso)

        def de_la_ventana(nombre: str, accion) -> None:
            """Lo que toca widgets va en este hilo; si falla, el cierre sigue igual."""
            try:
                accion()
            except Exception:
                logging.exception("No se pudo cerrar %s.", nombre)

        de_la_ventana("la confirmación pendiente", lambda: self._resolve_plan_approval(False))
        de_la_ventana("la ventana compacta", self._close_compact_window)
        if getattr(self, "floating", None) is not None:
            de_la_ventana("el aviso flotante", self.floating.destruir)
        de_la_ventana("el campo de la barra de tareas", self._cerrar_campo_barra)
        if self._routines_panel is not None:
            de_la_ventana("el panel de rutinas", self._routines_panel.close)
        self._set_status("DETENIENDO SERVICIOS DOCKER…", CYAN)
        de_la_ventana("la escucha", self._stop_wakeword)
        de_la_ventana("los gestos", self._stop_gestures)
        de_la_ventana("el reproductor", lambda: self._stop_player(wait=True))
        jarvis_cierre.detener_en_paralelo(self._servicios_a_detener())
        threading.Thread(
            target=self._docker_shutdown_worker,
            name="JarvisDockerShutdown",
            daemon=True,
        ).start()

    def _servicios_a_detener(self) -> list[tuple[str, object]]:
        """(nombre, cómo se detiene) de todo lo que no toca la ventana: cada uno en su hilo y con tope."""
        import jarvis_focos_juego
        import jarvis_focos_musica
        import jarvis_ventiladores

        def luces() -> None:  # en orden: los focos vuelven a como estaban antes del juego o de la música
            jarvis_focos_juego.VIGIA.apagar()
            jarvis_focos_musica.SINCRO.detener()
            jarvis_ventiladores.MOTOR.cerrar()
            AVISOS.apagar()

        def atajo() -> None:
            self.global_hotkey_listener.stop()
            self.global_hotkey_listener.join(timeout=1)

        servicios = [
            ("el atajo F9", atajo), ("las cámaras", self._cerrar_camaras), ("las luces", luces),
            ("la tele", self.tv.detener), ("los auriculares", self.headphones_watcher.stop),
            ("los disparadores", self.disparadores.stop), ("la batería", self.battery_watcher.stop),
            ("los recordatorios", self.reminder_watcher.stop), ("el estado del equipo", self.health_watcher.stop),
            ("los FPS", self.fps_meter.detener), ("los juegos", self.games_watcher.stop),
            ("los servicios", self.services_watcher.stop), ("los avisos de Docker", self.docker_watcher.stop),
            ("la GPU", self.gpu_watcher.stop), ("la barra de tareas", self.taskbar_watcher.stop),
        ]
        for nombre, atributo, metodo in (
            ("el servidor del celular", "mobile", "detener"), ("el puente de Brave", "puente_brave", "detener"),
            ("el dictado a Claude", "_claude_grabador", "cancelar"), ("el micrófono ajeno", "mic_watcher", "stop"),
            ("la memoria de video", "vram_watcher", "stop"), ("el micrófono", "recorder", "cancelar"),
        ):
            objeto = getattr(self, atributo, None)
            if objeto is not None:
                servicios.append((nombre, getattr(objeto, metodo)))
        return servicios

    def _finish_close(self) -> None:
        self._closing_finished = True
        logging.info("Servicios detenidos; se cierra la ventana.")
        vigia = self.__dict__.get("_vigia_cierre")
        if vigia is not None:
            vigia.set()  # desde acá vigila _vigia_de_salida
        _vigia_de_salida(core.APP_DIR / "logs" / "salida_trabada.txt")
        self.tray_icon.stop()
        self.root.destroy()

    def _recover_from_event_error(self, event: tuple, error: Exception) -> None:
        """Deja la app usable si falló el manejo de un evento.

        Responde «no» a cualquier confirmación pendiente (nunca se aprueba nada
        por un error), cierra un diálogo de aprobación a medio construir y
        avisa al usuario.
        """
        try:
            reply = event[-1] if event else None
            if isinstance(reply, queue.Queue):
                try:
                    reply.put_nowait(
                        (False, f"Error interno: {error}")
                        if event[0] == "tool_ui_request"
                        else False
                    )
                except queue.Full:
                    pass
            if self._pending_plan_reply is not None:
                self._resolve_plan_approval(False)
            self._add_message(
                "assistant",
                f"Ocurrió un error interno al procesar «{event[0]}»: {error}. "
                "Cancelé esa operación; puedes seguir usando Jarvis.",
            )
            self._set_status("ERROR INTERNO; OPERACIÓN CANCELADA", ERROR)
        except Exception:
            logging.exception("Tampoco se pudo recuperar del error del evento.")


SALIDA_MAXIMA = 10.0


def _vigia_de_arranque(destino: Path, segundos: float = 90.0):
    """Si el arranque no termina en ``segundos``, ``faulthandler`` escribe en ``destino`` dónde estaba
    cada hilo. Devuelve la función que lo apaga (se llama cuando la ventana ya respondió)."""
    import faulthandler

    try:
        destino.parent.mkdir(parents=True, exist_ok=True)
        archivo = destino.open("w", encoding="utf-8")
        archivo.write(f"Arranque del {time.strftime('%Y-%m-%d %H:%M:%S')}: si hay pilas abajo, se trabó.\n")
        archivo.flush()
        faulthandler.dump_traceback_later(segundos, exit=False, file=archivo)
    except (OSError, RuntimeError, ValueError):
        logging.debug("No se pudo poner el vigía del arranque.", exc_info=True)
        return lambda: None

    def apagar() -> None:
        faulthandler.cancel_dump_traceback_later()
        archivo.close()

    return apagar


def _vigia_de_salida(destino: Path, segundos: float = SALIDA_MAXIMA, *, vigia=None) -> bool:
    """2026-12-07: al instalar, Jarvis tardó más de un minuto en desaparecer después de detener Docker (la
    ventana ya cerrada, algo de Python o de una librería sin terminar). Si el proceso sigue vivo ``segundos``
    después, ``faulthandler`` escribe en ``destino`` dónde estaba cada hilo y lo termina: ya no queda nada
    que guardar (servicios detenidos, la base y los JSON se escriben al momento)."""
    if vigia is None:
        import faulthandler

        vigia = faulthandler.dump_traceback_later
    try:
        destino.parent.mkdir(parents=True, exist_ok=True)
        archivo = destino.open("w", encoding="utf-8")
        archivo.write(f"Cierre del {time.strftime('%Y-%m-%d %H:%M:%S')}: si hay pilas abajo, la salida se "
                      f"trabó más de {segundos:.0f} s y se forzó.\n")
        archivo.flush()
        vigia(segundos, exit=True, file=archivo)
        return True
    except (OSError, RuntimeError, ValueError):
        logging.debug("No se pudo poner el vigía de la salida.", exc_info=True)
        return False


def _terminar_proceso(*, kernel32=None, sensores=None, apagar_registro=logging.shutdown) -> None:
    """Con la ventana cerrada y todo detenido, termina el proceso enseguida.

    2026-12-07 (pilas de ``_vigia_de_salida``): la salida de Python quedaba en ``pythonnet.unload`` (el .NET de
    los sensores de LibreHardwareMonitor) y, aun con ``_exit``, Windows esperaba a que .NET se despidiera: de
    9 s a más de un minuto con el proceso vivo (y el instalador o «reiniciá Jarvis» esperando).
    ``TerminateProcess`` no pasa por eso; antes se cierran los sensores y se vuelca el registro."""
    import ctypes
    from ctypes import wintypes

    if sensores is None:
        import jarvis_hardware

        sensores = jarvis_hardware.sensores
    try:
        sensores.cerrar()
    except Exception:
        logging.debug("No se pudieron cerrar los sensores.", exc_info=True)
    logging.info("Ventana cerrada; termina el proceso.")
    apagar_registro()
    try:
        if kernel32 is None:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.GetCurrentProcess.restype = wintypes.HANDLE
            kernel32.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
        kernel32.TerminateProcess(kernel32.GetCurrentProcess(), 0)
    except Exception:
        pass  # sigue la salida normal de Python (lenta, pero sale)


def dpi_por_monitor() -> bool:
    """DPI por monitor v2, antes de crear la ventana: Windows dibuja la barra del título con la escala del
    monitor donde está. Con v1 (lo que había) quedaba con la del arranque: 2026-11-30, enorme en un monitor al
    100 % si Jarvis había arrancado con la tele al 300 %."""
    try:
        import ctypes

        user32 = ctypes.windll.user32
        v2 = ctypes.c_void_p(-4)  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        # Todo el proceso, si nadie lo fijó antes; si no, el hilo de Tk: la ventana toma el modo de su hilo.
        user32.SetProcessDpiAwarenessContext(v2)
        user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        listo = bool(user32.SetThreadDpiAwarenessContext(v2))
    except Exception:
        listo = False
    if not listo:
        logging.warning("No se pudo activar el DPI por monitor v2.")
    return listo


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="🕒 %(asctime)s | %(levelname)s | %(message)s",
    )
    instance = SingleInstance()
    if not instance.acquire():
        if jarvis_autostart.arrancado_con_windows():
            # Inicio con Windows y Jarvis ya abierto: no mostrar la ventana.
            logging.info("Jarvis ya está abierto; se ignora el inicio con Windows.")
            return
        logging.info("Jarvis ya está abierto; se pide a esa instancia que se muestre.")
        if not instance.notify_existing():
            hidden = tk.Tk()
            hidden.withdraw()
            messagebox.showinfo(
                "Jarvis ya está abierto",
                "Jarvis ya se está ejecutando. Búscalo en la bandeja del sistema.",
                parent=hidden,
            )
            hidden.destroy()
        return

    try:
        log_path = configurar_registro(core.APP_DIR)
        logging.info("Jarvis iniciado. Registro en %s", log_path)
    except OSError:
        logging.exception("No se pudo crear el archivo de registro.")

    if jarvis_autostart.debe_relanzar_como_administrador():
        # Sin permisos de administrador el clic en pantalla falla sobre ventanas
        # elevadas. Soltar el mutex antes: la copia elevada debe poder adquirirlo.
        instance.release()
        if jarvis_autostart.relanzar_como_administrador():
            return
        instance = SingleInstance()
        if not instance.acquire():
            return  # otra copia se abrió mientras tanto

    # 2026-11-20: dos veces Jarvis quedó trabado al arrancar (sin CPU, el registro cortado tras el puente
    # de Brave). Si en 90 s no termina de armarse, se escriben las pilas de todos los hilos para ver dónde.
    vigia = _vigia_de_arranque(core.APP_DIR / "logs" / "arranque_trabado.txt")
    dpi_por_monitor()
    import jarvis_fuentes
    import jarvis_titulo

    jarvis_fuentes.cargar()  # antes de la ventana: Tk lee la lista de fuentes una vez
    root = tk.Tk()
    capturar_errores_tk(root)
    resource_dir = Path(
        getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)
    )
    icon_path = resource_dir / "assets" / "icon.ico"
    root.iconbitmap(str(icon_path))
    jarvis_titulo.pintar_todas(root)
    app = JarvisApp(root, icon_path)
    root.after(2000, vigia)  # ya arrancó: se apaga el vigía
    instance.start_listener(lambda: app.events.put(("tray_show",)))
    app_cerrada = False
    try:
        root.mainloop()
        app_cerrada = app._closing_finished
    finally:
        instance.release()
        if app_cerrada:
            _terminar_proceso()


if __name__ == "__main__":
    main()
