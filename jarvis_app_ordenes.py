"""Órdenes: enrutado de lo escrito (``_send_text``) y lo dicho (``_voice_worker``), respuestas de
la IA y acciones directas. Un comando nuevo se enruta una sola vez, en ``_enrutar``.

Parte de ``JarvisApp`` (jarvis_app.py), que hereda de esta clase. Los métodos usan
los atributos de la app (``self.root``, ``self.events``, ``self.tool_registry``…).
"""

import audio_capture
import jarvis_actions
import jarvis_apuntar
import jarvis_pestanas
import jarvis_claude
import jarvis_costumbres
import jarvis_camaras
import jarvis_actualizar
import jarvis_discos
import jarvis_docker
import jarvis_ecualizador
import jarvis_homelab
import jarvis_supresion
import jarvis_enchufes
import jarvis_energia_analisis
import jarvis_focos
import jarvis_frases
import jarvis_idm
import jarvis_oraculo
import jarvis_ordenes_comunes
import jarvis_reiniciar_claude
import jarvis_pausa_escucha
import jarvis_sistema_avanzado
import jarvis_guia_ordenes
import jarvis_aprendizaje
import jarvis_buenos_dias
import jarvis_buscar_archivos
import jarvis_comandos
import jarvis_core as core
import jarvis_deshacer
import jarvis_memory
import jarvis_reminders
import jarvis_routines
import jarvis_control
import jarvis_ajustes
import jarvis_doctor
import jarvis_red
import jarvis_gestor_archivos
import jarvis_correo
import jarvis_whatsapp
import jarvis_winget
import jarvis_piloto
import jarvis_screen_actions
import jarvis_tv
import jarvis_system
import jarvis_voz_stream
import logging
import queue
import threading
import time
import tkinter as tk
from collections.abc import Callable
from jarvis_actions import (
    CancellationToken,
    EstadoAccion,
    OperacionCancelada,
    ResultadoAccion,
    TiempoAgotado,
    ejecutar_con_limites,
)
from jarvis_agent import procesar_con_herramientas, respuesta_en_pausa
from jarvis_commands import (
    detectar_accion_ventana,
    detectar_borrado_historial,
    detectar_busqueda_youtube,
    detectar_comando_audio,
    detectar_comando_compacto,
    detectar_comando_dispositivo_salida,
    detectar_comando_energia,
    detectar_comando_escucha,
    detectar_modo_continuo,
    detectar_comando_gestos,
    detectar_navegacion,
    detectar_comando_gpu,
    detectar_comando_inicio_windows,
    detectar_comando_juego,
    detectar_comando_limpieza,
    detectar_comando_monitores,
    detectar_reescalar_jarvis,
    detectar_comando_multimedia,
    detectar_navegacion_web,
    detectar_comando_nueva_pestana,
    detectar_comando_nueva_ventana,
    detectar_comando_tema,
    detectar_comando_widget_juegos,
    detectar_cerrar_programa,
    detectar_comando_ventanas,
    detectar_comando_volumen,
    detectar_volumen_equipo,
    detectar_comando_voz,
    detectar_consulta_bateria,
    detectar_consulta_fecha_hora,
    detectar_consulta_sistema,
    detectar_reproduccion_ordinal_youtube,
    detectar_vision,
    limpiar_transcripcion_voz,
)
from jarvis_plugins import GestorPlugins
from jarvis_system import cambiar_estado_ventana_brave, encontrar_brave, localizar_ejecutable_juego
from jarvis_theme import CYAN, ERROR, MUTED, TEXT
from jarvis_tool_registry import ToolCancelledError, ToolError
from jarvis_app_confirmaciones import ConfirmacionesMixin
from jarvis_app_rutinas import RutinasMixin

# Los eventos que devuelve ``_enrutar`` y hace ``_ejecutar_ruta``.
RUTAS_DE_ORDENES = frozenset({
    "system_query", "clear_history_request", "phrase_routine", "navigate", "pointed", "screen_action",
    "vision_request", "audio_toggle", "gestures_toggle", "continuous_toggle", "wakeword_toggle", "autostart_toggle",
    "output_device_action", "volume_action", "cleanup_start", "youtube_play_result", "youtube_search",
    "browser_action", "window_action", "game_action", "callar",
})


class OrdenesMixin:
    # --- Varias oraciones en una frase [2026-11-17] ---------------------------------------
    # «Desactiva los gestos. Gracias. ¿Qué clima hace?» iba entera a la IA, que (por el verbo «desactiva»)
    # forzó un plan y lo armó con cosas del historial (HDMI 2, escalado). Si alguna oración es una orden
    # que Jarvis conoce, se hacen de a una y en orden; las de cortesía («gracias») se descartan.
    ESPERA_SIGUIENTE_ORDEN_MS = 400

    # --- El enrutador: una sola lista para lo escrito, lo dicho y las frases con varias órdenes [2026-12-20] ---
    # Antes eran tres listas copiadas a mano, y la de «¿esto es una orden?» conocía muchas menos: «abrí Spotify y
    # poné el volumen al 20» iba a la IA aunque cada mitad fuera una orden directa.
    def _enrutar(self, texto: str, *, rutinas: bool = True) -> tuple | None:
        """El evento que hace esa orden sin la IA («system_query», «phrase_routine»…), o None si es para la IA.

        Primero tal cual; si no es una orden (o está en una conjugación que los detectores no conocen bien), dicha
        de otras formas equivalentes: «apague la luz», «¿me podés abrir…?» (``jarvis_frases``)."""
        literal = OrdenesMixin._enrutar_literal(self, texto, rutinas=rutinas)
        if jarvis_frases.es_pasado(texto) and (literal is None or literal[0] != "phrase_routine"):
            estado = jarvis_frases.pregunta_de_estado(texto)  # «¿apagaste la luz?» la apagaba
            return OrdenesMixin._enrutar_literal(self, estado, rutinas=False, frase=texto) if estado else None
        directa = literal is not None and literal[0] != "game_action"  # «abrí X» acepta cualquier nombre
        if directa and (literal[0] == "phrase_routine" or jarvis_frases.es_forma_directa(
                jarvis_frases.primera_palabra(texto))):
            return literal
        abrir = None
        for variante in jarvis_frases.variantes(texto):
            ruta = OrdenesMixin._enrutar_literal(self, variante, rutinas=False, frase=texto)
            if ruta is None:
                continue
            if ruta[0] != "game_action":
                return ruta
            abrir = abrir or ruta
        reciente = self.__dict__.get("_objeto_reciente")
        if literal is None and reciente is not None and time.monotonic() - reciente[1] < OrdenesMixin.OBJETO_RECIENTE_S:
            # «Prendé la luz del cuarto»… «ahora bajala al 30».
            completa = jarvis_frases.con_pronombre(jarvis_frases.sin_rodeos(texto), reciente[0])
            if completa is not None and (ruta := OrdenesMixin._enrutar_literal(
                    self, completa, rutinas=False, frase=texto)) is not None:
                return ruta
        abrir = literal or abrir
        if abrir is not None and (RutinasMixin._rutina_de_plazo(self, texto) is not None
                                  or (jarvis_frases.es_indicativo(jarvis_frases.primera_palabra(texto))
                                      and len(abrir[1].split()) > 3)):
            return None  # «abrí Steam a las 8» es para después; «abro la heladera y no hay nada», una charla
        return abrir

    OBJETO_RECIENTE_S = 120.0

    def _pasos_de(self, texto: str) -> list[tuple[str, dict]] | None:
        """Las herramientas que hacen ``texto`` (una o varias órdenes), o None si alguna parte no se puede hacer sola."""
        pasos: list[tuple[str, dict]] = []
        for parte in OrdenesMixin._split_orders(self, texto) or [texto]:
            ruta = OrdenesMixin._enrutar(self, parte)
            convertida = OrdenesMixin._ruta_a_pasos(self, ruta) if ruta is not None else None
            if not convertida:
                return None
            pasos += convertida
        return pasos

    def _ruta_a_pasos(self, ruta: tuple) -> list[tuple[str, dict]] | None:
        tipo, *datos = ruta
        if tipo == "system_query":
            return [(datos[0], dict(datos[1]))]
        if tipo == "phrase_routine":
            return [(p.tool, dict(p.arguments)) for p in datos[0].steps]
        if tipo == "volume_action":
            return [("set_system_volume", {"percentage": datos[0]})]
        if tipo == "output_device_action":
            return [("set_output_device", {"device": datos[0]})]
        if tipo == "youtube_search":
            return [("search_youtube", {"query": datos[0], **({"play_index": datos[1]} if datos[1] else {})})]
        if tipo == "browser_action":
            return [("open_new_browser_tab", {})]
        if tipo == "window_action" and datos[0] != "close":
            return [("manage_window", {"action": datos[0]})]
        if tipo == "game_action":
            return OrdenesMixin._que_abrir(datos[0])
        return None

    @staticmethod
    def _que_abrir(nombre: str) -> list[tuple[str, dict]] | None:
        def es_juego(buscado: str) -> bool:
            try:
                localizar_ejecutable_juego(buscado)
                return True
            except Exception:
                return False

        def es_app(buscada: str) -> bool:
            return jarvis_system.buscar_app(buscada, jarvis_system.apps_instaladas()) is not None

        return jarvis_ordenes_comunes.que_abrir(nombre, es_juego=es_juego, es_app=es_app)

    @staticmethod
    def _objeto_de(ruta: tuple) -> str | None:
        """Cómo nombrar eso sobre lo que actuó la orden, para el «bajala», «cerralo»… que venga después."""
        if ruta[0] == "game_action":
            return jarvis_ordenes_comunes.separar_monitor(ruta[1])[0]
        if ruta[0] == "volume_action":
            return "el volumen"
        if ruta[0] != "system_query":
            return None
        herramienta, args = ruta[1], ruta[2]
        if herramienta in ("lights_control", "lights_status"):
            luz = args.get("light")
            return "las luces" if luz == "todas" else f"la luz de {luz}" if luz else "la luz"
        if herramienta in ("plugs_control", "plugs_status"):
            return str(args.get("plug") or "el enchufe")
        if herramienta.startswith("tv_"):
            return "la tele"
        if herramienta == "camera_light":
            return f"la luz de la cámara {args.get('camera') or ''}".strip()
        if herramienta == "configure_display" or (herramienta == "fix_display_scaling" and args.get("monitor")):
            return f"el monitor {args.get('monitor')}"
        if herramienta == "set_system_volume":
            return "el volumen"
        if herramienta == "media_control":
            return "el video"
        if herramienta == "arrange_windows" and len(args.get("windows") or []) == 1:
            return str(args["windows"][0].get("app"))
        return str(args["app"]) if herramienta in ("window_control", "move_window", "set_app_volume") and args.get("app") else None

    def _enrutar_literal(self, texto: str, *, rutinas: bool = True, frase: str | None = None) -> tuple | None:
        """La frase tal cual está. ``frase``: la que dijo el usuario, para el historial.

        Un comando nuevo se agrega acá (una vez) y en ``_ejecutar_ruta`` si trae un evento nuevo. El orden importa:
        gana el primero. Si un detector falla, se registra y se sigue con los demás."""
        frase = frase or texto

        def directa(detectar) -> "Callable[[], tuple | None]":
            def probar():
                orden = detectar(texto)
                return ("system_query", *orden, frase) if orden else None
            return probar

        def con(evento: str, detectar, *mas) -> "Callable[[], tuple | None]":
            def probar():
                valor = detectar(texto)
                return (evento, valor, frase, *mas) if valor is not None else None
            return probar

        def vision():
            pedido = detectar_vision(texto)
            return ("vision_request", *pedido, frase) if pedido is not None else None

        def limpieza():
            pedido = detectar_comando_limpieza(texto)
            return ("cleanup_start", frase, pedido["solo"]) if pedido is not None else None

        def piloto():
            objetivo = jarvis_piloto.detectar(texto)
            return ("system_query", "autopilot", {"goal": objetivo[:500]}, frase) if objetivo is not None else None

        def del_plugin():
            plugins = getattr(self, "plugins", None)
            orden = plugins.detectar_comando(texto) if isinstance(plugins, GestorPlugins) else None
            return ("system_query", *orden, frase) if orden else None

        def buscar_youtube():
            pedido = detectar_busqueda_youtube(texto) or jarvis_ordenes_comunes.detectar_youtube(texto)
            return ("youtube_search", *pedido, frase) if pedido is not None else None

        pasos = (
            lambda: ("clear_history_request",) if detectar_borrado_historial(texto) else None,
            con("phrase_routine", self._find_phrase_routine if rutinas else lambda _texto: None),
            con("phrase_routine", jarvis_routines.rutina_a_ejecutar),  # «ejecutá la rutina Inicio»
            con("navigate", detectar_navegacion),  # «Jarvis rutinas», «ve a ajustes»
            directa(jarvis_energia_analisis.detectar),  # «¿cuánto gasté esta semana?», «¿qué gasta más?»
            directa(jarvis_tv.detectar),  # antes que volumen/multimedia: «… de la tele»
            directa(jarvis_actualizar.detectar),  # «actualizá Jarvis»: antes que winget
            directa(jarvis_docker.detectar),  # «reiniciá Frigate», «¿qué contenedores están andando?»
            directa(jarvis_oraculo.detectar),  # «¿dónde anoté…?», «buscá en mis documentos…»
            directa(jarvis_homelab.detectar),  # «¿qué velocidad tiene internet?», «¿cómo está la red?»
            directa(jarvis_ecualizador.detectar),  # «subí los graves de los auriculares»
            directa(jarvis_supresion.detectar),  # «reiniciá la supresión de ruido»
            directa(jarvis_focos.detectar),  # «prendé la luz», «luz azul» (solo con focos)
            directa(jarvis_enchufes.detectar),  # «apagá el enchufe», «¿cuánto consume el ventilador?»
            directa(jarvis_red.detectar),  # «desactiva el cable Internet» (siempre pregunta)
            directa(jarvis_ajustes.detectar),  # «desactivá la luz nocturna», «sacá Discord del inicio»
            directa(jarvis_discos.detectar),  # «¿qué ocupa espacio en el disco D?», «¿qué puedo borrar?»
            directa(jarvis_doctor.detectar),  # «¿por qué se colgó la PC?», «¿están sanos los discos?»
            directa(jarvis_gestor_archivos.detectar),  # «ordená Descargas», «pegá lo que copié antes»
            directa(jarvis_winget.detectar),  # «instalá VLC», «actualizá todos los programas»
            directa(jarvis_whatsapp.detectar),  # «¿tengo mensajes de WhatsApp?», «mandale a Juan que…»
            directa(jarvis_correo.detectar),  # «¿tengo correos nuevos?», «¿qué tengo hoy?»
            piloto,  # «hacelo vos: …»
            directa(jarvis_control.detectar),  # «escribí acá …», «apretá control t»
            con("pointed", jarvis_apuntar.detectar),  # «¿qué es esto?», «hacé clic acá», «cerrá esto»
            # «seleccioná todo» es un atajo de teclado, no un botón llamado «todo»
            con("screen_action", lambda t: None if jarvis_ordenes_comunes.atajo_de(t)
                else jarvis_screen_actions.detectar_comando(t)),
            vision,
            con("audio_toggle", detectar_comando_audio),
            con("gestures_toggle", detectar_comando_gestos),
            con("continuous_toggle", detectar_modo_continuo),
            con("wakeword_toggle", detectar_comando_escucha),
            con("autostart_toggle", detectar_comando_inicio_windows, True),
            con("output_device_action", detectar_comando_dispositivo_salida),
            con("volume_action", detectar_comando_volumen),
            directa(detectar_volumen_equipo),  # «subí el volumen», «volumen al máximo», «silenciá la pc»
            limpieza,
            directa(jarvis_buenos_dias.detectar),
            directa(jarvis_deshacer.detectar),
            directa(self._file_choice),
            directa(jarvis_buscar_archivos.detectar),
            directa(jarvis_comandos.detectar_ayuda),
            directa(jarvis_idm.detectar),
            directa(detectar_consulta_fecha_hora),
            directa(jarvis_reminders.detectar_comando),
            directa(detectar_consulta_bateria),
            directa(detectar_comando_multimedia),
            directa(jarvis_sistema_avanzado.detectar),
            directa(jarvis_pausa_escucha.detectar),
            directa(jarvis_camaras.detectar),
            directa(jarvis_reiniciar_claude.detectar),
            directa(jarvis_costumbres.detectar),
            directa(jarvis_routines.detectar_lista_rutinas),
            directa(detectar_consulta_sistema),
            directa(detectar_reescalar_jarvis),
            directa(detectar_comando_monitores),
            directa(detectar_comando_tema),
            directa(detectar_comando_compacto),
            directa(detectar_comando_widget_juegos),
            directa(detectar_comando_voz),
            directa(detectar_comando_gpu),
            directa(detectar_comando_energia),
            directa(detectar_comando_ventanas),
            directa(jarvis_pestanas.detectar),
            lambda: ("callar", frase) if jarvis_ordenes_comunes.quiere_silencio(texto) else None,
            lambda: ("window_action", "close", frase) if jarvis_ordenes_comunes.quiere_salir(texto) else None,
            lambda: (*propio, frase) if (propio := jarvis_ordenes_comunes.evento_propio(texto)) is not None else None,
            directa(jarvis_ordenes_comunes.detectar),  # «siguiente tema», «reiniciá Jarvis», «¿a cuánto está el volumen?»
            directa(detectar_cerrar_programa),
            del_plugin,
            con("youtube_play_result", detectar_reproduccion_ordinal_youtube),
            buscar_youtube,
            lambda: ("browser_action", "new_tab", "", frase) if detectar_comando_nueva_pestana(texto) else None,
            lambda: (("system_query", "open_new_browser_tab", ventana, frase)
                     if (ventana := detectar_comando_nueva_ventana(texto)) is not None else None),
            directa(detectar_navegacion_web),
            con("window_action", detectar_accion_ventana),
            con("game_action", detectar_comando_juego),
        )
        for paso in pasos:
            try:
                ruta = paso()
            except Exception:
                logging.exception("Falló un detector de órdenes; sigo con los demás.")
                continue
            if ruta is not None:
                return ruta
        return None

    def _ejecutar_ruta(self, ruta: tuple) -> None:
        """Hilo de Tk: hace lo que devolvió ``_enrutar`` (lo escrito, directo; lo dicho, desde _poll_events)."""
        tipo, *datos = ruta
        objeto = OrdenesMixin._objeto_de(ruta)
        if objeto:
            self._objeto_reciente = (objeto, time.monotonic())
        if tipo == "callar":
            self._cancel_current_operation()
            self._stop_player()
            self._set_status("LISTO", MUTED)
        elif tipo == "system_query":
            herramienta, argumentos, frase = datos
            self._start_direct_tool_action(herramienta, argumentos, frase)
        elif tipo == "clear_history_request":
            self._confirm_clear_history()
        elif tipo == "phrase_routine":
            self._start_phrase_routine(*datos)
        elif tipo == "navigate":
            self._navigate_by_voice(*datos)
        elif tipo == "pointed":
            self._start_pointed(*datos)
        elif tipo == "screen_action":
            self._start_screen_action(*datos)
        elif tipo == "vision_request":
            self._start_vision_capture(*datos)
        elif tipo == "audio_toggle":
            self._execute_audio_toggle(*datos)
        elif tipo == "gestures_toggle":
            valor, frase = datos
            if valor == "vista":
                self._open_gesture_preview()
            elif isinstance(valor, int):
                self._set_gesture_monitor(valor, frase)
            else:
                self._execute_gestures_toggle(valor == "on", frase)
        elif tipo == "continuous_toggle":
            self._execute_continuous_toggle(*datos)
        elif tipo == "wakeword_toggle":
            self._execute_wakeword_toggle(*datos)
        elif tipo == "autostart_toggle":
            self._execute_autostart_toggle(datos[0], datos[1])
        elif tipo == "output_device_action":
            self._execute_output_device_action(*datos)
        elif tipo == "volume_action":
            self._execute_volume_action(*datos)
        elif tipo == "cleanup_start":
            self._start_cleanup(*datos)
        elif tipo == "youtube_play_result":
            indice, frase = datos
            if self._last_youtube_query is None:
                self._add_message(
                    "assistant",
                    "Primero busca una canción en YouTube y luego dime qué resultado quieres reproducir.",
                )
            else:
                self._start_youtube_search(self._last_youtube_query, indice, frase, self.conversation_id)
        elif tipo == "youtube_search":
            consulta, indice, frase = datos
            self._start_youtube_search(consulta, indice, frase, self.conversation_id)
        elif tipo == "browser_action":
            self._start_browser_action(*datos)
        elif tipo == "window_action":
            self._execute_window_action(*datos)
        elif tipo == "game_action":
            self._execute_game_action(*datos)
        else:
            raise ValueError(f"Ruta desconocida: {tipo}")

    def _soltar_cartel(self) -> None:
        """Una orden dicha que ya terminó y no puso su propio estado dejaba «GENERANDO RESPUESTA…» (el de la
        transcripción) para siempre, como si siguiera trabajando (2026-12-26, «activá los gestos»)."""
        if not self.busy and any(x in str(self.status.cget("text")) for x in ("GENERANDO RESPUESTA", "PROCESANDO…")):
            self._set_status(self._listening_status(), CYAN)

    def _is_known_order(self, texto: str) -> bool:
        """¿Jarvis la hace sin la IA? «Abrí X» sola no cuenta: acepta cualquier nombre, también uno mal oído."""
        try:
            if jarvis_routines.buscar_rutina_por_frase(texto):
                return True
        except Exception:
            logging.debug("No se pudieron buscar las rutinas por frase.", exc_info=True)
        ruta = OrdenesMixin._enrutar(self, texto, rutinas=False)
        return ruta is not None and ruta[0] != "game_action"

    # --- «¿Quisiste decir…?» (jarvis_correcciones, 2026-11-24) ------------------------------------
    def _es_orden_completa(self, texto: str) -> bool:
        """¿Jarvis la hace sin la IA, entera o partida en órdenes conocidas?"""
        if self._is_known_order(texto):
            return True
        partes = self._split_orders(texto)
        return bool(partes) and len(partes) > 1 and all(self._is_known_order(p) for p in partes)

    def _corregir_palabras(self, texto: str) -> str:
        """Las palabras mal entendidas que ya confirmaste se cambian solas."""
        import jarvis_correcciones

        aprendidas = self.__dict__.get("_correcciones_aprendidas")  # se cargan al arrancar (no se lee la base acá)
        if not isinstance(aprendidas, dict) or not aprendidas:
            return texto
        corregido = jarvis_correcciones.aplicar(texto, aprendidas)
        if corregido != texto:
            logging.info("Palabra corregida con lo aprendido (%d caracteres).", len(corregido))
        return corregido

    def _buscar_correccion(self, texto: str):
        import jarvis_correcciones

        if texto == self.__dict__.get("_sin_correccion_una_vez"):
            self._sin_correccion_una_vez = None
            return None
        try:
            return jarvis_correcciones.sugerir(texto, self._es_orden_completa)
        except Exception:
            logging.debug("No se pudo buscar una palabra parecida.", exc_info=True)
            return None

    def _preguntar_correccion(self, texto: str, escuchada: str, correcta: str, corregido: str) -> None:
        """Hilo de Tk: «¿Quisiste decir "desmutea"?» con SÍ / NO / «¿Cuál es la palabra?»."""
        import jarvis_ui_kit as kit

        logging.info("¿Quisiste decir…? Sugerí «%s» para «%s».", correcta, escuchada)
        self._correccion_pendiente = {"texto": texto, "escuchada": escuchada, "correcta": correcta,
                                      "corregido": corregido}
        tarjeta, cuerpo = self._confirmation_card(
            titulo=f"¿QUISISTE DECIR «{correcta.upper()}»?", color=CYAN, aprobar="SÍ", rechazar="NO",
            pista=f"Escuché «{escuchada}». Si es otra palabra, tocá «¿Cuál es la palabra?» y escribila: "
                  "la recuerdo para la próxima. También podés responder por voz: «sí», «no» o «la palabra es …».",
            al_aprobar=lambda: self._resolver_correccion("si"),
            al_rechazar=lambda: self._resolver_correccion("no"),
            resumen=f"¿Quisiste decir «{correcta}»?")
        self._correccion_pendiente["tarjeta"] = tarjeta
        tk.Label(cuerpo, text=f"«{corregido}»", bg=cuerpo.cget("bg"), fg=TEXT, font=("Segoe UI", 11),
                 anchor="w", justify="left", wraplength=640).pack(anchor="w")
        zona = tk.Frame(cuerpo, bg=cuerpo.cget("bg"))
        zona.pack(anchor="w", fill="x", pady=(8, 0))

        def pedir_palabra() -> None:
            for hijo in zona.winfo_children():
                hijo.destroy()
            entrada = tk.Entry(zona, bg=kit.color("PANEL"), fg=TEXT, insertbackground=CYAN, relief="flat",
                               font=("Segoe UI", 10), width=24)
            entrada.pack(side="left", ipady=5, padx=(0, 8))
            entrada.focus_set()
            guardar = lambda *_: self._resolver_correccion("palabra", entrada.get())
            entrada.bind("<Return>", lambda _e: (guardar(), "break")[1])
            kit.boton(zona, "GUARDAR", guardar, primario=True).pack(side="left")

        kit.boton(zona, "¿CUÁL ES LA PALABRA?", pedir_palabra, fondo="PANEL").pack(side="left")
        self._hablar_aviso(f"¿Quisiste decir {correcta}?")

    def _hablar_aviso(self, texto: str) -> None:
        """Solo voz (la pregunta ya está en el chat): no con el audio apagado ni jugando en silencio."""
        if not getattr(self, "audio_enabled", False) or getattr(self, "_game_quiet", False) is True:
            return

        def hablar() -> None:
            try:
                self.events.put(("announce_audio", core.generar_audio_tts(texto)))
            except Exception:
                logging.debug("No se pudo decir la pregunta.", exc_info=True)

        threading.Thread(target=hablar, name="JarvisPreguntaPalabra", daemon=True).start()

    def _resolver_correccion(self, tipo: str, palabra: str | None = None) -> None:
        """Hilo de Tk. SÍ: aprende la sugerida y hace la orden; NO: la frase va como estaba (a la IA);
        «palabra»: aprende la que escribiste o dijiste y hace la frase con ella."""
        import jarvis_correcciones

        pendiente = self.__dict__.get("_correccion_pendiente")
        if not pendiente:
            return
        if tipo == "palabra":
            palabra = " ".join((palabra or "").split())
            if not palabra:
                return  # campo vacío: sigue esperando
        self._correccion_pendiente = None
        escuchada, tarjeta = pendiente["escuchada"], pendiente["tarjeta"]
        resolver = getattr(tarjeta, "jarvis_resolver", None)
        if tipo == "no":
            if resolver is not None:
                resolver(False, "✕  NO: lo mando como estaba")
            self._sin_correccion_una_vez = pendiente["texto"]
            texto = pendiente["texto"]
        else:
            correcta = pendiente["correcta"] if tipo == "si" else palabra
            try:
                self._correcciones_aprendidas = jarvis_correcciones.guardar(
                    core.obtener_preferencia, core.guardar_preferencia, escuchada, correcta)
            except Exception:
                logging.exception("No se pudo guardar la palabra corregida.")
            logging.info("Palabra aprendida: «%s» → «%s».", escuchada, correcta)
            if resolver is not None:
                resolver(True, f"✓  Aprendí: «{escuchada}» → «{correcta}»")
            texto = jarvis_correcciones.reemplazar(pendiente["texto"], escuchada, correcta)
            self._sin_correccion_una_vez = texto  # si aun así no es una orden, va a la IA sin volver a preguntar
            self._refresh_correcciones()
        self.root.after(50, lambda: self._send_text_as_typed(texto))

    def _refresh_correcciones(self) -> None:
        refrescar = getattr(self, "_dibujar_correcciones", None)
        if callable(refrescar):
            refrescar()

    def _split_orders(self, texto: str) -> list[str] | None:
        """Las oraciones a hacer por separado, o None si la frase va entera como siempre."""
        from jarvis_commands import dividir_oraciones

        if jarvis_routines.es_creacion(texto):
            return None  # «creá una rutina llamada X. Abrí…» (2026-12-20): los pasos son de la rutina, no para ahora
        partes = dividir_oraciones(texto)
        if not partes:
            return None
        if len(partes) == 1:
            # 2026-11-24: «Cerrá WhatsApp y luego desmuteá Twitch» iba entera a la IA (que contestó sin
            # hacer nada). Con «luego / después» o «y», se parte si CADA parte es una orden conocida.
            from jarvis_commands import dividir_ordenes, dividir_por_y

            entera = OrdenesMixin._enrutar_literal(self, partes[0], rutinas=False)
            if entera is not None and (entera[0] in ("screen_action", "vision_request")
                                       or (entera[0] == "system_query" and entera[1] in OrdenesMixin.CON_TEXTO_LIBRE)):
                return None  # «escribí acá hola y abrí la puerta»: la «y» es parte de lo que hay que escribir
            por_luego, por_y = dividir_ordenes(partes[0]), dividir_por_y(partes[0])
            mixta = [p for parte in por_luego  # «abrí A y poné B luego cerrá C»
                     for p in ([parte] if self._is_known_order(parte) else dividir_por_y(parte) or [parte])]
            repartidas = [] if entera is not None and entera[0] != "game_action" else [
                # «apagá la luz, la tele y la pc»: el verbo vale para todas; la PC, al final.
                sorted(r, key=lambda p: (OrdenesMixin._enrutar(self, p, rutinas=False) or ("", ""))[1] == "power_control")
                for r in (jarvis_frases.heredar_verbo(partes[0]), jarvis_frases.heredar_verbo_sin_comas(partes[0]))]
            if any(repartidas) and RutinasMixin._rutina_de_plazo(self, partes[0]) is not None:
                # «apagá la tele y la luz en 15 minutos»: el plazo es de todas (la tele se apagaba en el momento).
                repartidas = []
            for divididas in (por_luego, mixta, *repartidas, por_y,
                              jarvis_frases.partir_en_verbos(partes[0]) if entera is None or entera[0] == "game_action" else []):
                if len(divididas) < 2:
                    continue
                divididas = OrdenesMixin._sin_pronombres(self, divididas)
                if all(self._is_known_order(p) for p in divididas):
                    return divididas
                # «Abrí Steam y poné el volumen al 20» (2026-12-20): abrir algo también es una parte válida.
                if all(OrdenesMixin._enrutar(self, p, rutinas=False) is not None or self._is_known_order(p)
                       for p in divididas):
                    return divididas
            # Solo se quitó cortesía («Pausa. Gracias.» → «Pausa»): esa sola; si no cambió nada, None.
            return partes if partes[0].rstrip(".") != texto.strip().rstrip(".") else None
        rutas = [OrdenesMixin._enrutar(self, p, rutinas=False) for p in partes]
        if all(ruta is not None and ruta[:3] == ("system_query", "morning_briefing", {}) for ruta in rutas):
            return partes[:1]  # «Buenos días. ¿Cómo viene el día?»: es lo mismo dicho dos veces
        if not any(self._is_known_order(p) for p in partes):
            return None  # «Tengo un problema. ¿Cómo lo arreglo?»: va entera a la IA, con su contexto
        return partes

    # Lo que sigue a estas órdenes es texto libre: no se parte por la «y».
    CON_TEXTO_LIBRE = frozenset({"type_text", "whatsapp_send", "set_reminder", "email_send", "calendar_create", "autopilot",
                                 "find_files", "search_documents", "search_knowledge", "ask_document", "whatsapp_read"})

    def _sin_pronombres(self, partes: list[str]) -> list[str]:
        """«prendé la luz del cuarto», «bajala al 30» → el «la» se cambia por lo de la parte anterior."""
        salida: list[str] = []
        objeto = None
        for parte in partes:
            if objeto is not None and (completa := jarvis_frases.con_pronombre(parte, objeto)
                                       or jarvis_frases.con_sustantivo(parte, objeto)
                                       or jarvis_frases.con_destinatario(parte, objeto)) is not None:
                parte = completa
            elif objeto == "la tele" and jarvis_tv.app_de_la_tele(parte):
                parte = f"{parte} en la tele"  # «prendé la tele y abrí Netflix»
            ruta = OrdenesMixin._enrutar(self, parte, rutinas=False)
            objeto = (OrdenesMixin._objeto_de(ruta) if ruta is not None else None) or objeto
            salida.append(parte)
        return salida

    def _run_orders(self, partes: list[str]) -> None:
        """Hilo de Tk: la primera ya, las demás cuando Jarvis quede libre (de a una)."""
        logging.info("Frase con %d órdenes: se hacen de a una.", len(partes))
        self._pending_orders = [*partes[1:], *(self.__dict__.get("_pending_orders") or [])]  # y las ya anotadas
        # Las partes de la frase de un gesto también van tal cual (sin palabras corregidas).
        self._ordenes_exactas = self.__dict__.get("_texto_exacto") is True
        OrdenesMixin._enviar_parte(self, partes[0])
        if self._pending_orders:
            self.root.after(self.ESPERA_SIGUIENTE_ORDEN_MS, self._drain_pending_orders)

    def _drain_pending_orders(self) -> None:
        pendientes = getattr(self, "_pending_orders", [])
        if not pendientes or self._closing:
            return
        if self.busy or self.recorder is not None or self._pending_plan_reply is not None:
            self.root.after(self.ESPERA_SIGUIENTE_ORDEN_MS, self._drain_pending_orders)
            return
        siguiente = pendientes.pop(0)
        OrdenesMixin._enviar_parte(self, siguiente)
        if pendientes:
            self.root.after(self.ESPERA_SIGUIENTE_ORDEN_MS, self._drain_pending_orders)

    def _enviar_parte(self, texto: str) -> None:
        if self.__dict__.get("_ordenes_exactas") is True:
            self._send_text_as_typed(texto, exacto=True)
        else:
            self._send_text_as_typed(texto)

    def _send_text_as_typed(self, texto: str, *, exacto: bool = False) -> None:
        """Una orden como si la escribieras en el chat (gestos propios, órdenes de a una).

        ``exacto``: frases que escribiste vos de antemano (la de un gesto): sin palabras corregidas ni
        «¿Quisiste decir…?» (2026-11-24: «muévelo → mueve» cambió la frase de un gesto y movió Brave)."""
        borrador = self.input.get("1.0", "end-1c")
        self.input.delete("1.0", "end")
        self.input.insert("1.0", texto)
        self._texto_exacto = exacto
        try:
            self._send_text()
        finally:
            self._texto_exacto = False
        if borrador.strip():  # lo que estabas escribiendo no se pierde
            estado = str(self.input.cget("state"))
            self.input.configure(state="normal")
            self.input.insert("1.0", borrador)
            self.input.configure(state=estado)

    def _send_text(self) -> None:
        if self.busy or self.recorder is not None:
            return
        text = self.input.get("1.0", "end-1c").strip()
        if not text:
            return
        para_claude = jarvis_claude.detectar(text)
        if para_claude is not None:  # «Claude, …» (2026-12-02): Jarvis solo se lo pasa a Claude Code
            self.input.delete("1.0", "end")
            self._add_message("user", text)
            self._claude_send(para_claude, desde_celular=bool(self.__dict__.get("_texto_desde_celular")))
            return
        if self.__dict__.get("_correccion_pendiente") is not None:
            import jarvis_correcciones

            decision = jarvis_correcciones.respuesta(text)
            if decision is not None:  # «sí», «no» o «la palabra es …» a «¿Quisiste decir…?»
                self.input.delete("1.0", "end")
                self._resolver_correccion(*decision)
                return
        exacto = self.__dict__.get("_texto_exacto") is True
        if not exacto and self.__dict__.get("_adivino") is not None:
            self._aprender_escrito(text)
        if not exacto:
            text = OrdenesMixin._corregir_palabras(self, text)
        pensar, pedido = jarvis_guia_ordenes.separar_pensar(text)
        if pensar:  # «pensá y …»: directo a la IA con razonamiento (2026-11-27)
            self.input.delete("1.0", "end")
            self._add_message("user", text)
            core.marcar_mensaje_usuario(self.conversation_id, pedido)
            self._start_busy("PENSANDO… (PUEDE TARDAR UN POCO)")
            threading.Thread(
                target=self._answer_worker,
                args=(pedido, "chat", time.perf_counter(), self.conversation_id, self.cancel_token),
                kwargs={"pensar": True},
                daemon=True,
            ).start()
            return
        if self._es_orden_de_grabacion(text) is True:  # «mirá cómo lo hago», «listo, guardalo como …»
            self.input.delete("1.0", "end")
            self._add_message("user", text)
            self._manejar_grabacion(text)
            return
        partes = self._split_orders(text)
        if partes is not None:
            self.input.delete("1.0", "end")
            self._run_orders(partes)
            return
        sugerencia = None if exacto else OrdenesMixin._buscar_correccion(self, text)
        if sugerencia is not None:  # una palabra parecida la vuelve una orden: se pregunta
            self.input.delete("1.0", "end")
            self._add_message("user", text)
            self._preguntar_correccion(text, *sugerencia)
            return
        self.input.delete("1.0", "end")
        self._add_message("user", text)
        ruta = OrdenesMixin._enrutar(self, text)
        if ruta is not None:
            OrdenesMixin._ejecutar_ruta(self, ruta)
            return
        self._start_busy("PROCESANDO CONSULTA…")
        started = time.perf_counter()
        threading.Thread(
            target=self._answer_worker,
            args=(text, "chat", started, self.conversation_id, self.cancel_token),
            daemon=True,
        ).start()

    def _voice_worker(
        self,
        audio_path: str,
        started: float,
        conversation_id: str,
        plan_approval: bool = False,
        approval_kind: str = "plan",
        cancel_token: CancellationToken | None = None,
        transcript: str | None = None,
    ) -> None:
        """``transcript``: ya transcripta (escucha continua); entonces ``audio_path`` es None."""
        try:
            if transcript is None:
                transcript = limpiar_transcripcion_voz(
                    ejecutar_con_limites(
                        lambda: core.procesar_stt(audio_path, pista=not plan_approval),  # un «sí»: sin pista
                        timeout=core.STT_TIMEOUT + 10,
                        descripcion="transcripción de voz",
                        cancel_token=cancel_token,
                    )
                )
            transcript = jarvis_memory.normalizar_transcripcion_memoria_voz(transcript)
            if plan_approval:
                if transcript:
                    decision = ConfirmacionesMixin._approval_decision(self, approval_kind, transcript)
                    logging.info(
                        "Decisión de confirmación %s por voz: %r (%s caracteres reconocidos).",
                        approval_kind,
                        decision,
                        len(transcript),
                    )
                    self.events.put(("plan_voice_decision", decision, transcript))
                else:
                    self.events.put(("plan_voice_unrecognized",))
                return
            if not transcript:
                self.events.put(("empty_transcript",))
                return
            if self.__dict__.get("_correccion_pendiente") is not None:
                import jarvis_correcciones

                decision = jarvis_correcciones.respuesta(transcript)
                if decision is not None:  # respuesta a «¿Quisiste decir…?»
                    self.events.put(("transcript", transcript))
                    self.events.put(("correccion_respuesta", *decision))
                    return
            transcript = OrdenesMixin._corregir_palabras(self, transcript)
            para_claude = jarvis_claude.detectar(transcript)
            if para_claude is not None:  # «Claude, …» (2026-12-02)
                self.events.put(("transcript", transcript))
                self.events.put(("claude_send", para_claude))
                return
            pensar, pedido = jarvis_guia_ordenes.separar_pensar(transcript)
            if pensar:  # «pensá y …»: directo a la IA con razonamiento (2026-11-27)
                self.events.put(("transcript", transcript))
                answer, audio = self._process_agent_query(pedido, "voz", started, conversation_id, cancel_token,
                                                          pensar=True)
                self.events.put(("answer", answer, audio, time.perf_counter() - started))
                return
            if self._es_orden_de_grabacion(transcript) is True:
                self.events.put(("transcript", transcript))
                self.events.put(("grabacion", transcript))
                return
            partes = self._split_orders(transcript)
            if partes is not None:  # varias oraciones con alguna orden conocida: de a una
                self.events.put(("multi_orders", partes))
                return
            sugerencia = OrdenesMixin._buscar_correccion(self, transcript)
            if sugerencia is not None:  # «¿Quisiste decir…?»
                self.events.put(("transcript", transcript))
                self.events.put(("correccion_pregunta", transcript, *sugerencia))
                return
            self.events.put(("transcript", transcript))
            ruta = OrdenesMixin._enrutar(self, transcript)
            if ruta is not None:  # la hace el hilo de Tk (_poll_events → _ejecutar_ruta)
                self.events.put(ruta)
                return
            answer, audio = self._process_agent_query(
                transcript,
                "voz",
                started,
                conversation_id,
                cancel_token,
            )
            self.events.put(("answer", answer, audio, time.perf_counter() - started))
        except OperacionCancelada:
            self.events.put(("cancelled", "Cancelé el procesamiento de la voz."))
        except TiempoAgotado:
            logging.warning("La transcripción de voz superó el tiempo máximo.")
            self.events.put(
                (
                    "plan_voice_error" if plan_approval else "error",
                    f"La transcripción tardó más de {core.STT_TIMEOUT} s. "
                    "Revisa que Docker esté funcionando e inténtalo de nuevo.",
                )
            )
        except Exception as error:
            logging.exception("Falló el procesamiento de voz.")
            if self.__dict__.get("_docker_por_juego") is True:
                texto = ("Mientras jugás no puedo entenderte por voz: cerré Docker para liberar memoria. "
                         "Las órdenes escritas andan igual.")
            else:
                texto = str(error) if plan_approval else f"Error al procesar el audio: {error}"
            self.events.put(("plan_voice_error" if plan_approval else "error", texto))
        finally:
            audio_capture.limpiar_audio(audio_path)

    def _delegar_al_piloto(self, pedido: str) -> str | None:
        """El agente quiere tocar la pantalla: una sola tarjeta (la del piloto) para todo el pedido."""
        argumentos = {"goal": " ".join(pedido.split())[:500]}
        if not self._request_tool_confirmation(self.tool_registry.get("autopilot"), argumentos):
            return None
        return str(self.tool_registry.execute("autopilot", argumentos, confirmed=True, origin="agente",
                                              cancel_token=self.cancel_token))

    def _preparar_oferta_piloto(self, text: str, answer: str | None, conversation_id: str) -> None:
        """Si la respuesta ofrece corregir algo en una ventana, deja lista la tarjeta del piloto
        (se muestra al terminar la respuesta, en ``_mostrar_oferta_piloto``)."""
        self._oferta_piloto = None
        vigilante = getattr(self, "games_watcher", None)
        if not jarvis_piloto.es_oferta(answer) or (vigilante is not None and vigilante.jugando):
            return
        objetivo = jarvis_piloto.objetivo_de_oferta(text, answer)
        if objetivo:
            logging.info("Jarvis ofreció manejar una ventana: se propone el piloto.")
            self._oferta_piloto = (objetivo, text, conversation_id)

    def _mostrar_oferta_piloto(self) -> None:
        """Hilo principal, tras mostrar la respuesta: la tarjeta de aprobación del piloto."""
        oferta, self._oferta_piloto = getattr(self, "_oferta_piloto", None), None
        if oferta is None or self.busy or oferta[2] != self.conversation_id:
            return
        objetivo, text, conversation_id = oferta
        self._start_direct_tool_action("autopilot", {"goal": objetivo}, text, conversation_id=conversation_id)

    def _answer_worker(
        self,
        text: str,
        kind: str,
        started: float,
        conversation_id: str,
        cancel_token: CancellationToken | None = None,
        pensar: bool = False,
    ) -> None:
        try:
            answer, audio = self._process_agent_query(
                text,
                kind,
                started,
                conversation_id,
                cancel_token,
                pensar=pensar,
            )
            self.events.put(("answer", answer, audio, time.perf_counter() - started))
        except Exception as error:
            logging.exception("Falló el procesamiento de la consulta.")
            self.events.put(("error", f"Error al procesar la consulta: {error}"))

    def _process_agent_query(
        self,
        text: str,
        kind: str,
        started: float,
        conversation_id: str,
        cancel_token: CancellationToken | None = None,
        pensar: bool = False,
    ) -> tuple[str | None, str | None]:
        """``pensar`` («pensá y…»): solo la IA, con razonamiento; sin comandos de memoria ni el creador de
        rutinas, que interceptaba «… cómo sería la orden para crear una rutina …»."""
        core.REQUEST_COUNTER.labels(tipo=kind).inc()
        hablador: jarvis_voz_stream.HabladorEnVivo | None = None
        frenada = False
        try:
            answer = None
            # Cada uno con la frase tal cual y dicha de otra forma («borrá la rutina…», «desactivá el aprendizaje…»).
            for procesar in () if pensar else (jarvis_memory.procesar_comando, jarvis_aprendizaje.procesar_comando,
                                               jarvis_actions.procesar_comando, jarvis_routines.procesar_comando):
                for forma in (text, *jarvis_frases.variantes(text, maximo=6)):
                    if answer is None:
                        answer = procesar(forma)
            plugins = getattr(self, "plugins", None)
            if answer is None and not pensar and isinstance(plugins, GestorPlugins):
                try:
                    answer = plugins.procesar_comando(text)
                except (ValueError, OSError) as error:
                    answer = f"No pude completar la configuración: {error}"
            if answer is None:
                try:
                    routine_request = None if pensar else OrdenesMixin._rutina_pedida(self, text)
                except ValueError as error:
                    # «Cuando abra Spotify, poné el volumen al 20»: los pasos con las órdenes directas;
                    # si tampoco, que la IA arme la rutina (schedule_routine) en vez de dar el error.
                    # 2026-11-28: si el creador no entiende la frase («crea una rutina llamada música favorita,
                    # abre … luego …», sin hora), la arma la IA (schedule_routine, con su tarjeta) en vez de
                    # responder el ejemplo de formato.
                    routine_request = self._rutina_de_evento_con_ordenes(text)
                    if routine_request is None:
                        logging.info("El creador de rutinas no entendió la frase (%s): la arma la IA.", error)
                if answer is None:
                    if routine_request is not None:
                        arguments = self.tool_registry.validate_arguments(
                            "schedule_routine",
                            routine_request.tool_arguments(),
                        )
                        definition = self.tool_registry.get("schedule_routine")
                        # «En 10 minutos apagá la luz»: lo pidió recién y es de bajo riesgo; no se pregunta nada.
                        if (routine_request.once and routine_request.automatic) or self._request_routine_save_confirmation(
                            routine_request,
                            definition,
                            arguments,
                        ):
                            answer = self.tool_registry.execute(
                                definition.name,
                                arguments,
                                confirmed=True,
                                origin="comando",
                                cancel_token=cancel_token,
                            )
                        else:
                            answer = (
                                f"No guardé la rutina «{routine_request.name}»."
                            )
                    elif core.ia_en_pausa():
                        answer, frenada = respuesta_en_pausa(text), True
                    else:
                        hablador = self._new_live_speaker()
                        self._live_speaker = hablador  # para poder interrumpirlo con «Hey Jarvis»
                        answer = procesar_con_herramientas(
                            text,
                            conversation_id,
                            self.tool_registry,
                            self._request_tool_confirmation,
                            approve_plan=self._request_plan_confirmation,
                            plan_scope=self._plan_display_scope,
                            cancel_token=cancel_token,
                            on_text=self._live_text_callback(hablador),
                            delegar_pantalla=self._delegar_al_piloto,
                            pensar=pensar,
                        )
                        self._preparar_oferta_piloto(text, answer, conversation_id)
            if not frenada:  # sin guardarla: la IA después la leería como una respuesta suya
                core.guardar_turno(conversation_id, text, answer)
        except Exception:
            core.LATENCY_HIST.labels(estado="error").observe(
                time.perf_counter() - started
            )
            raise

        audio_path = None
        if hablador is not None and hablador.empezo:
            # La respuesta ya se está diciendo en vivo: terminar y unir el audio.
            response_id = core.guardar_respuesta(answer)
            audio_path = hablador.terminar(
                answer,
                str(core.RESPONSES_DIR / f"{response_id}.wav"),
                cancelar_si=(lambda: cancel_token.cancelled) if cancel_token is not None else None,
            )
            if audio_path:
                self._spoken_audio.add(audio_path)
            if hablador.primera_voz is not None:
                logging.info("⏱️ Primera voz a los %.2fs.", hablador.primera_voz - started)
            core.registrar_latencia("total", time.perf_counter() - started)
            return answer, audio_path
        if hablador is not None:
            hablador.cancelar()
        try:
            response_id = core.guardar_respuesta(answer)
            audio_path = ejecutar_con_limites(
                lambda: core.generar_audio_tts(answer, response_id),
                timeout=core.TTS_TIMEOUT + 5,
                descripcion="texto a voz",
                cancel_token=cancel_token,
            )
        except (OperacionCancelada, TiempoAgotado) as error:
            logging.warning("Se omitió el audio de la respuesta: %s", error)
            core.LATENCY_HIST.labels(estado="error").observe(time.perf_counter() - started)
            core.registrar_latencia("total", time.perf_counter() - started, ok=False)
        except (OSError, RuntimeError, ValueError):
            core.LATENCY_HIST.labels(estado="error").observe(
                time.perf_counter() - started
            )
            core.registrar_latencia("total", time.perf_counter() - started, ok=False)
            logging.exception("No se pudo generar el audio de la respuesta del agente.")
        else:
            core.LATENCY_HIST.labels(estado="success").observe(
                time.perf_counter() - started
            )
            core.registrar_latencia("total", time.perf_counter() - started)
            try:
                core.limpiar_respuestas()
            except Exception:
                logging.exception("No se pudieron limpiar las respuestas antiguas.")
        return answer, audio_path

    def _rutina_pedida(self, text: str) -> "jarvis_routines.RoutineCreationRequest | None":
        """La rutina o la orden para más tarde que pide ``text``, también dicha de otra forma («apagá la pc en 30
        minutos»: el creador solo conocía «apaga»). ValueError si pide una rutina que no se entiende."""
        fallo = None
        for forma in (text, *jarvis_frases.variantes(text)):
            try:
                pedido = jarvis_routines.parsear_solicitud_creacion(forma, self.tool_registry)
            except ValueError as error:
                fallo = fallo or error
                continue
            if pedido is not None:
                return pedido
        if fallo is not None:
            raise fallo
        return RutinasMixin._rutina_de_plazo(self, text)

    def _record_action(self, resultado: ResultadoAccion) -> None:
        """Recibe cada ejecución de herramienta (se llama desde hilos de trabajo)."""
        self.events.put(("action_result", resultado))
        try:
            jarvis_actions.registrar_accion(resultado)
        except Exception:
            logging.exception("No se pudo guardar el registro de la acción.")

    def _cancel_current_operation(self, _event=None) -> str | None:
        if not self.busy:
            return None
        self.cancel_token.cancel()
        self.cancel_button.configure(state="disabled")
        self._set_status("CANCELANDO…", MUTED)
        if self._pending_plan_reply is not None:
            self._resolve_plan_approval(False)
        return "break"

    def _request_tool_ui_action(self, action: str, value: object = None) -> str:
        if self._closing:
            raise RuntimeError("Jarvis se está cerrando; se canceló la acción.")
        reply: queue.Queue[tuple[bool, str]] = queue.Queue(maxsize=1)
        self.events.put(("tool_ui_request", action, value, reply))
        try:
            succeeded, result = reply.get(timeout=15)
        except queue.Empty as error:
            raise TimeoutError("La interfaz no respondió a la acción solicitada.") from error
        if not succeeded:
            raise RuntimeError(result)
        return result

    def _show_direct_response(self, herramienta: str, texto: str) -> None:
        """La respuesta de un comando directo va dentro de su tarjeta de acción
        (si se dibujó); si no, como mensaje normal."""
        tarjeta = self._last_action_cards.pop(herramienta, None)
        if tarjeta is not None and tarjeta.winfo_exists():
            tarjeta.jarvis_poner_cuerpo(texto)
        else:
            self._add_message("assistant", texto)

    def _show_action_result(self, resultado: ResultadoAccion) -> None:
        etiqueta = resultado.etiqueta.upper()
        if resultado.exitosa:
            detalle = f"{etiqueta}  ·  {resultado.duracion:.1f} S"
            if resultado.verificacion is not None and resultado.verificacion.ok:
                detalle += "  ·  VERIFICADA"
            self._set_status(detalle, CYAN)
            return
        estados = {
            EstadoAccion.ERROR: "FALLÓ",
            EstadoAccion.TIEMPO_AGOTADO: "TIEMPO AGOTADO",
            EstadoAccion.CANCELADA: "CANCELADA",
            EstadoAccion.NO_VERIFICADA: "NO VERIFICADA",
        }
        self._set_status(
            f"{etiqueta}: {estados.get(resultado.estado, resultado.estado.value)}",
            MUTED if resultado.estado is EstadoAccion.CANCELADA else ERROR,
        )

    _DIRECT_SPOKEN_TOOLS = frozenset(
        {
            "get_current_datetime",
            "morning_briefing",
            "energy_report",
            "disk_space_report",
            "show_commands_help",
            "undo_last_action",
            "tv_status",
            "get_headset_battery",
            "get_now_playing",
            "set_reminder",
            "list_reminders",
            "cancel_reminder",
        }
    )

    _DIRECT_ACTION_BUSY = {
        "update_jarvis": "CORRIENDO LOS TESTS Y COMPILANDO…",
        "search_knowledge": "BUSCANDO EN TUS DOCUMENTOS…",
        "internet_speed": "MIDIENDO LA VELOCIDAD DE INTERNET…",
        "audio_equalizer": "AJUSTANDO EL ECUALIZADOR…",
        "restart_noise_suppression": "REINICIANDO LA SUPRESIÓN DE RUIDO…",
        "lights_control": "AJUSTANDO LAS LUCES…",
        "lights_status": "MIRANDO LAS LUCES…",
        "plugs_control": "AJUSTANDO LOS ENCHUFES…",
        "plugs_status": "MIRANDO LOS ENCHUFES…",
        "energy_report": "SACANDO CUENTAS…",
        "disk_space_report": "MIRANDO LOS DISCOS…",
        "free_disk_items": "LIBERANDO ESPACIO…",
        "set_system_volume": "AJUSTANDO VOLUMEN…",
        "autopilot": "🧭 MANEJANDO LA PC · ESC O MOVER EL MOUSE LO FRENA",
        "ask_document": "LEYENDO EL DOCUMENTO…",
        "whatsapp_unread": "MIRANDO WHATSAPP…",
        "email_unread": "REVISANDO EL CORREO…",
        "email_read": "LEYENDO EL CORREO…",
        "calendar_events": "MIRANDO EL CALENDARIO…",
        "whatsapp_read": "LEYENDO EL CHAT…",
        "whatsapp_send": "MANDANDO EL WHATSAPP…",
        "replay_recording": "🎬 REPITIENDO LA TAREA GRABADA…",
        "install_program": "INSTALANDO CON WINGET…",
        "update_programs": "ACTUALIZANDO PROGRAMAS…",
        "pc_doctor": "REVISANDO LOS REGISTROS DE WINDOWS…",
        "type_text": "ESCRIBIENDO…",
        "press_keys": "APRETANDO TECLAS…",
        "morning_briefing": "PREPARANDO EL RESUMEN DEL DÍA…",
        "find_files": "BUSCANDO ARCHIVOS…",
        "undo_last_action": "DESHACIENDO…",
        "tv_control": "CONTROLANDO LA TELE…",
        "tv_open_app": "ABRIENDO LA APP EN LA TELE…",
        "tv_status": "CONSULTANDO LA TELE…",
        "set_output_device": "CAMBIANDO SALIDA DE AUDIO…",
        "launch_game": "BUSCANDO EL JUEGO…",
        "open_new_browser_tab": "ABRIENDO PESTAÑA EN BRAVE…",
        "navigate_browser": "ABRIENDO PÁGINA EN BRAVE…",
        "search_youtube": "ABRIENDO YOUTUBE…",
        "list_open_applications": "REVISANDO APLICACIONES ABIERTAS…",
        "list_top_processes": "MIDIENDO PROCESOS…",
        "screenshot": "SACANDO LA CAPTURA…",
        "list_routines": "LEYENDO TUS RUTINAS…",
        "suggested_routines": "BUSCANDO COSTUMBRES…",
        "answer_suggested_routine": "ANOTANDO TU RESPUESTA…",
        "screen_record": "PREPARANDO LA GRABACIÓN…",
        "service_status": "LEYENDO LOS SERVICIOS…",
        "service_control": "CAMBIANDO EL SERVICIO…",
        "process_control": "REVISANDO LOS PROGRAMAS…",
        "get_system_status": "REVISANDO EL EQUIPO…",
        "configure_display": "CAMBIANDO LA CONFIGURACIÓN DE MONITORES…",
        "restore_display_config": "VOLVIENDO A LA CONFIGURACIÓN DE MONITORES…",
        "fix_display_scaling": "REAJUSTANDO EL ESCALADO…",
        "set_theme": "CAMBIANDO EL TEMA…",
        "games_widget": "WIDGET DE JUEGOS…",
        "set_compact_mode": "CAMBIANDO EL MODO DE VENTANA…",
        "set_voice": "CAMBIANDO LA VOZ…",
        "apply_gpu_profile": "APLICANDO EL UNDERVOLT…",
        "get_gpu_profile_status": "REVISANDO LA GPU…",
        "apply_gpu_fan_curve": "PONIENDO TU CURVA DE VENTILADORES…",
        "reset_gpu_defaults": "PONIENDO LA GPU DE FÁBRICA…",
        "video_fullscreen": "CAMBIANDO LA PANTALLA COMPLETA…",
        "video_theater": "CAMBIANDO EL MODO TEATRO…",
        "clean_disk": "LIBERANDO ESPACIO…",
        "move_window": "MOVIENDO VENTANAS…",
        "power_control": "ESPERANDO CONFIRMACIÓN…",
        "cancel_power_action": "CANCELANDO EL APAGADO…",
        "lock_computer": "BLOQUEANDO EL EQUIPO…",
        "media_control": "CONTROLANDO LA REPRODUCCIÓN…",
        "mute_browser_tab": "SILENCIANDO LA PESTAÑA…",
        "media_sequence": "CONTROLANDO LA REPRODUCCIÓN…",
        "set_app_volume": "AJUSTANDO VOLUMEN DE LA APLICACIÓN…",
        "browser_tab": "CAMBIANDO DE PESTAÑA…",
        "close_idm_buttons": "CERRANDO LOS BOTONES DE IDM…",
    }

    def _execute_volume_action(self, porcentaje: int, command: str) -> None:
        self._start_direct_tool_action(
            "set_system_volume", {"percentage": porcentaje}, command
        )

    def _execute_output_device_action(self, dispositivo: str, command: str) -> None:
        self._start_direct_tool_action(
            "set_output_device", {"device": dispositivo}, command
        )

    def _execute_game_action(self, game_name: str, command: str) -> None:
        """«abre X»: primero los juegos; si no es un juego, la app instalada (WhatsApp…).

        Antes solo buscaba juegos y «abre WhatsApp» fallaba aunque esté instalada.
        Se decide en otro hilo: buscar juegos y leer el menú Inicio toma un momento.
        """

        def decidir() -> None:
            pasos = None
            try:
                pasos = OrdenesMixin._que_abrir(game_name)
            except Exception:
                logging.exception("No se pudo decidir qué abrir.")
            if not pasos:  # que la herramienta diga que no lo encontró
                pasos = [("open_app", {"name": jarvis_ordenes_comunes.separar_monitor(game_name)[0]})]
            if len(pasos) == 1:
                self.events.put(("system_query", *pasos[0], command))
                return
            rutina = jarvis_routines.Routine(
                0, "Órdenes", "", (), tuple(jarvis_routines.RoutineStep(h, a) for h, a in pasos),
                jarvis_routines.DISPARADOR_FRASE)
            self.events.put(("phrase_routine", rutina, command))

        threading.Thread(target=decidir, name="JarvisAbrir", daemon=True).start()

    def _execute_window_action(self, action: str, command: str) -> None:
        respuestas = {
            "brave_minimize": "Minimizando la ventana de Brave.",
            "brave_maximize": "Maximizando la ventana de Brave.",
            "minimize": "Minimizando la aplicación.",
            "maximize": "Maximizando la ventana.",
            "close": "Cerrando Jarvis.",
        }
        respuesta = respuestas[action]
        if action in {"brave_minimize", "brave_maximize"}:
            brave = encontrar_brave()
            if brave is None:
                self._set_status("BRAVE NO ENCONTRADO", ERROR)
                self._add_message(
                    "assistant",
                    "No encontré Brave instalado para cambiar el estado de su ventana.",
                )
                return
            estado = "minimize" if action == "brave_minimize" else "maximize"
            try:
                if not cambiar_estado_ventana_brave(estado, brave):
                    self._set_status("BRAVE NO ESTÁ ABIERTO", ERROR)
                    self._add_message(
                        "assistant",
                        "No encontré una ventana abierta de Brave para realizar esa acción.",
                    )
                    return
            except OSError as error:
                logging.exception("No se pudo cambiar el estado de la ventana de Brave.")
                self._set_status("ERROR DE VENTANA", ERROR)
                self._add_message(
                    "assistant",
                    f"No pude cambiar el estado de la ventana de Brave: {error}",
                )
                return

        try:
            core.guardar_turno(self.conversation_id, command, respuesta)
        except Exception as error:
            logging.exception("No se pudo guardar la acción de ventana.")
            self._set_status("ERROR DE MEMORIA", ERROR)
            self._add_message(
                "assistant",
                f"No pude guardar la acción en la memoria, así que no la ejecuté: {error}",
            )
            return

        self._add_message("assistant", respuesta)
        try:
            if action == "minimize":
                self._hide_to_tray()
                self._set_status("APLICACIÓN MINIMIZADA", CYAN)
            elif action == "maximize":
                self.root.state("zoomed")
                self._set_status("VENTANA MAXIMIZADA", CYAN)
            elif action == "brave_minimize":
                self._set_status("BRAVE MINIMIZADO", CYAN)
            elif action == "brave_maximize":
                self._set_status("BRAVE MAXIMIZADO", CYAN)
            else:
                self.root.after(250, self._close)
        except tk.TclError as error:
            logging.exception("No se pudo ejecutar la acción de ventana.")
            self._set_status("ERROR DE VENTANA", ERROR)
            self._add_message("assistant", f"No pude realizar la acción: {error}")

    def _start_youtube_search(
        self,
        query: str,
        play_index: int | None,
        command: str,
        conversation_id: str,
    ) -> None:
        self._last_youtube_query = query
        arguments: dict[str, object] = {"query": query}
        if play_index is not None:
            arguments["play_index"] = play_index
        self._start_direct_tool_action(
            "search_youtube",
            arguments,
            command,
            conversation_id=conversation_id,
            busy_message=(
                f"BUSCANDO EL RESULTADO {play_index}…"
                if play_index is not None
                else None
            ),
        )

    def _start_browser_action(self, action: str, value: str, command: str) -> None:
        if action == "new_tab":
            self._start_direct_tool_action("open_new_browser_tab", {}, command)
        elif action == "navigate":
            self._start_direct_tool_action("navigate_browser", {"url": value}, command)
        else:
            self._add_message("assistant", f"Acción de Brave desconocida: {action}")

    def _start_direct_tool_action(
        self,
        tool_name: str,
        arguments: dict[str, object],
        command: str,
        *,
        conversation_id: str | None = None,
        busy_message: str | None = None,
    ) -> None:
        """Ejecuta un comando directo (sin LLM) con el ejecutor supervisado.

        Mantiene el comportamiento previo: el usuario lo pidió explícitamente,
        así que se ejecuta con ``confirmed=True``.
        """
        self._last_action_cards.pop(tool_name, None)  # su respuesta irá a la tarjeta nueva
        self._start_busy(
            busy_message or self._DIRECT_ACTION_BUSY.get(tool_name, "EJECUTANDO ACCIÓN…")
        )
        threading.Thread(
            target=self._direct_tool_worker,
            args=(
                tool_name,
                arguments,
                command,
                conversation_id or self.conversation_id,
                self.cancel_token,
            ),
            name=f"JarvisDirecto-{tool_name}",
            daemon=True,
        ).start()

    def _direct_tool_worker(
        self,
        tool_name: str,
        arguments: dict[str, object],
        command: str,
        conversation_id: str,
        cancel_token: CancellationToken | None,
    ) -> None:
        started = time.perf_counter()
        try:
            label = self.tool_registry.get(tool_name).display_name
        except ToolError:
            label = tool_name
        if tool_name == "power_control" and not self._request_power_confirmation(
            str(arguments.get("action"))
        ):
            # Riesgo alto: aunque sea un comando directo, siempre se confirma.
            self.events.put(("direct_action_error", tool_name, "Cancelé la acción; el equipo sigue igual."))
            return
        pregunta = tool_name in ("autopilot", "whatsapp_send", "install_program", "uninstall_program",
                                 "update_programs", "network_adapter", "service_control") \
            or (tool_name == "process_control" and arguments.get("action") == "kill_hung")  # cierre forzado
        if pregunta \
                and not self._request_tool_confirmation(
            self.tool_registry.get(tool_name), arguments
        ):
            self.events.put(("direct_action_error", tool_name, "Cancelé: no toqué nada."))
            return
        try:
            result = self.tool_registry.execute(
                tool_name,
                arguments,
                confirmed=True,
                origin="directo",
                cancel_token=cancel_token,
            )
        except ToolCancelledError:
            self.events.put(("direct_action_error", tool_name, "Cancelé la acción."))
            return
        except Exception as error:
            if not isinstance(error, ToolError):
                logging.exception("Falló el comando directo %s.", tool_name)
            self.events.put(
                (
                    "direct_action_error",
                    tool_name,
                    f"No pude completar «{label}»: {error}",
                )
            )
            return

        response = str(result)
        try:
            core.guardar_turno(conversation_id, command, response)
        except Exception as error:
            logging.exception("La acción se ejecutó, pero no se pudo guardar en memoria.")
            response += f" No pude guardar la acción en la memoria: {error}"
        if tool_name in OrdenesMixin._DIRECT_SPOKEN_TOOLS:
            # Respuestas cortas que se esperan habladas («¿qué hora es?»).
            try:
                audio = self._tts_con_espera(response)
            except Exception:
                logging.exception("No se pudo generar el audio de %s.", tool_name)
                audio = None
            self.events.put(("answer", response, audio, time.perf_counter() - started))
            return
        self.events.put(("direct_action_done", tool_name, response))

    ESPERA_VOZ_AL_ARRANCAR = 180.0  # s: Docker tarda en levantar el servidor de voz al prender la PC

    def _tts_con_espera(self, texto: str, *, reintento: float = 5.0, intentos: int = 4, dormir=time.sleep) -> str:
        """Audio de una respuesta directa; si el servidor de voz no contesta (2026-11-21 y 23: el
        resumen de la mañana se pedía antes de que Docker terminara de arrancar y salía sin voz),
        espera a que Docker esté listo y reintenta unas veces (el modelo de voz tarda en cargar
        aunque el contenedor ya esté arriba)."""
        for intento in range(1, intentos + 1):
            try:
                return core.generar_audio_tts(texto)
            except OSError as error:  # ConnectionError, conexión rechazada…
                if intento == intentos:
                    raise
                listo = getattr(self, "_docker_start_finished", None)
                if listo is not None and not listo.is_set():
                    logging.info("La voz todavía no está lista (%s): espero a que Docker termine de arrancar.", error)
                    listo.wait(self.ESPERA_VOZ_AL_ARRANCAR)
                else:
                    logging.info("La voz no respondió (%s): reintento en %.0f s.", error, reintento)
                    dormir(reintento)
        raise AssertionError("inalcanzable")

    def _open_conversation(self, conversacion_id: str) -> bool:
        """Abre en el chat otra conversación guardada (bandeja «☰ CONVERSACIONES»). True si la abrió."""
        if self.busy or self.recorder is not None:
            self._set_status("ESPERÁ A QUE TERMINE", CYAN)
            return False
        if conversacion_id == self.conversation_id:
            return True
        try:
            core.tocar_conversacion(conversacion_id)
            historial = core.obtener_historial_con_fecha(conversacion_id)
        except Exception as error:
            logging.exception("No se pudo abrir la conversación.")
            self._add_message("assistant", f"No pude abrir esa conversación: {error}")
            return False
        self.conversation_id = conversacion_id
        for child in self.messages.winfo_children():
            child.destroy()
        for role, content, momento in historial:
            self._add_message(role, content, momento=momento)
        self._set_status("CONVERSACIÓN ABIERTA", CYAN)
        return True

    def _new_conversation(self) -> None:
        if self.busy or self.recorder is not None:
            return
        try:
            self.conversation_id = core.crear_conversacion()
        except Exception as error:
            logging.exception("No se pudo crear una conversación nueva.")
            self._set_status("ERROR DE MEMORIA", ERROR)
            self._add_message("assistant", f"No pude iniciar otra conversación: {error}")
            return

        for child in self.messages.winfo_children():
            child.destroy()
        self._add_message(
            "assistant",
            "Conversación nueva. El contexto anterior se conserva en la memoria, pero no se mezclará con este hilo.",
        )
        self._set_status("NUEVA CONVERSACIÓN", CYAN)
