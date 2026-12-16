"""Órdenes: enrutado de lo escrito (``_send_text``) y lo dicho (``_voice_worker``), respuestas de
la IA y acciones directas. Un comando nuevo se enruta en los dos métodos.

Parte de ``JarvisApp`` (jarvis_app.py), que hereda de esta clase. Los métodos usan
los atributos de la app (``self.root``, ``self.events``, ``self.tool_registry``…).
"""

import audio_capture
import jarvis_actions
import jarvis_apuntar
import jarvis_pestanas
import jarvis_claude
import jarvis_camaras
import jarvis_actualizar
import jarvis_docker
import jarvis_ecualizador
import jarvis_homelab
import jarvis_supresion
import jarvis_enchufes
import jarvis_focos
import jarvis_idm
import jarvis_oraculo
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
from jarvis_actions import (
    CancellationToken,
    EstadoAccion,
    OperacionCancelada,
    ResultadoAccion,
    TiempoAgotado,
    ejecutar_con_limites,
)
from jarvis_agent import procesar_con_herramientas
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


class OrdenesMixin:
    # --- Varias oraciones en una frase [2026-11-17] ---------------------------------------
    # «Desactiva los gestos. Gracias. ¿Qué clima hace?» iba entera a la IA, que (por el verbo «desactiva»)
    # forzó un plan y lo armó con cosas del historial (HDMI 2, escalado). Si alguna oración es una orden
    # que Jarvis conoce, se hacen de a una y en orden; las de cortesía («gracias») se descartan.
    ESPERA_SIGUIENTE_ORDEN_MS = 400

    def _is_known_order(self, texto: str) -> bool:
        """¿Jarvis la hace sin la IA? (orden directa, rutina, sección, gestos, escucha, tele, pantalla)."""
        from jarvis_commands import (detectar_comando_escucha, detectar_comando_gestos, detectar_modo_continuo,
                                     detectar_navegacion)

        try:
            return bool(jarvis_claude.detectar(texto) or detectar_comando_gestos(texto) or detectar_navegacion(texto)
                        or detectar_modo_continuo(texto) is not None or detectar_comando_escucha(texto) is not None
                        or jarvis_tv.detectar(texto) or jarvis_apuntar.detectar(texto)
                        or jarvis_ecualizador.detectar(texto)
                        or jarvis_supresion.detectar(texto)
                        or jarvis_focos.detectar(texto) or jarvis_enchufes.detectar(texto)
                        or jarvis_ajustes.detectar(texto) or jarvis_doctor.detectar(texto)
                        or jarvis_gestor_archivos.detectar(texto) or jarvis_winget.detectar(texto)
                        or jarvis_whatsapp.detectar(texto) or jarvis_correo.detectar(texto)
                        or jarvis_piloto.detectar(texto) or jarvis_control.detectar(texto)
                        or jarvis_screen_actions.detectar_comando(texto)
                        or jarvis_camaras.detectar(texto) or jarvis_reiniciar_claude.detectar(texto)
                        or jarvis_actualizar.detectar(texto) or jarvis_docker.detectar(texto)
                        or jarvis_oraculo.detectar(texto) or jarvis_homelab.detectar(texto)
                        or detectar_comando_nueva_ventana(texto) is not None
                        or self._direct_tool_for(texto) or jarvis_routines.buscar_rutina_por_frase(texto))
        except Exception:
            logging.debug("No se pudo revisar si «…» es una orden conocida.", exc_info=True)
            return False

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

        partes = dividir_oraciones(texto)
        if not partes:
            return None
        if len(partes) == 1:
            # 2026-11-24: «Cerrá WhatsApp y luego desmuteá Twitch» iba entera a la IA (que contestó sin
            # hacer nada). Con «luego / después» o «y», se parte si CADA parte es una orden conocida.
            from jarvis_commands import dividir_ordenes, dividir_por_y

            for divididas in (dividir_ordenes(partes[0]), dividir_por_y(partes[0])):
                if len(divididas) >= 2 and all(self._is_known_order(p) for p in divididas):
                    return divididas
            # Solo se quitó cortesía («Pausa. Gracias.» → «Pausa»): esa sola; si no cambió nada, None.
            return partes if partes[0].rstrip(".") != texto.strip().rstrip(".") else None
        if not any(self._is_known_order(p) for p in partes):
            return None  # «Tengo un problema. ¿Cómo lo arreglo?»: va entera a la IA, con su contexto
        return partes

    def _run_orders(self, partes: list[str]) -> None:
        """Hilo de Tk: la primera ya, las demás cuando Jarvis quede libre (de a una)."""
        logging.info("Frase con %d órdenes: se hacen de a una.", len(partes))
        self._pending_orders = list(partes[1:])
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
        if detectar_borrado_historial(text):
            self._confirm_clear_history()
            return
        rutina = self._find_phrase_routine(text)
        if rutina is not None:
            self._start_phrase_routine(rutina, text)
            return
        seccion = detectar_navegacion(text)  # «Jarvis rutinas», «ve a ajustes»
        if seccion is not None:
            self._navigate_by_voice(seccion, text)
            return
        orden_tele = jarvis_tv.detectar(text)  # antes que volumen/multimedia: «… de la tele»
        if orden_tele is not None:
            self._start_direct_tool_action(*orden_tele, text)
            return
        ajuste = (jarvis_actualizar.detectar(text)  # «actualizá Jarvis»: antes que winget
                  or jarvis_docker.detectar(text)  # «reiniciá Frigate», «¿qué contenedores están andando?»
                  or jarvis_oraculo.detectar(text)  # «¿dónde anoté…?», «buscá en mis documentos…»
                  or jarvis_homelab.detectar(text)  # «¿qué velocidad tiene internet?», «¿cómo está la red?»
                  or jarvis_ecualizador.detectar(text)  # «subí los graves de los auriculares»
                  or jarvis_supresion.detectar(text)  # «reiniciá la supresión de ruido»
                  or jarvis_focos.detectar(text)  # «prendé la luz», «luz azul» (solo con focos)
                  or jarvis_enchufes.detectar(text)  # «apagá el enchufe», «¿cuánto consume el ventilador?»
                  or jarvis_red.detectar(text)  # «desactiva el cable Internet» (siempre pregunta)
                  or jarvis_ajustes.detectar(text)  # «desactivá la luz nocturna», «sacá Discord del inicio»
                  or jarvis_doctor.detectar(text)  # «¿por qué se colgó la PC?», «¿están sanos los discos?»
                  or jarvis_gestor_archivos.detectar(text)  # «ordená Descargas», «pegá lo que copié antes»
                  or jarvis_winget.detectar(text)  # «instalá VLC», «actualizá todos los programas»
                  or jarvis_whatsapp.detectar(text)  # «¿tengo mensajes de WhatsApp?», «mandale a Juan que…»
                  or jarvis_correo.detectar(text))  # «¿tengo correos nuevos?», «¿qué tengo hoy?»
        if ajuste is not None:
            self._start_direct_tool_action(*ajuste, text)
            return
        objetivo = jarvis_piloto.detectar(text)  # «hacelo vos: …»
        if objetivo is not None:
            self._start_direct_tool_action("autopilot", {"goal": objetivo[:500]}, text)
            return
        teclado = jarvis_control.detectar(text)  # «escribí acá …», «apretá control t»
        if teclado is not None:
            self._start_direct_tool_action(*teclado, text)
            return
        apuntado = jarvis_apuntar.detectar(text)  # «¿qué es esto?», «hacé clic acá», «cerrá esto»
        if apuntado is not None:
            self._start_pointed(apuntado, text)
            return
        pedido_pantalla = jarvis_screen_actions.detectar_comando(text)
        if pedido_pantalla is not None:
            self._start_screen_action(pedido_pantalla, text)
            return
        vision = detectar_vision(text)
        if vision is not None:
            self._start_vision_capture(*vision, text)
            return
        audio_enabled = detectar_comando_audio(text)
        if audio_enabled is not None:
            self._execute_audio_toggle(audio_enabled, text)
            return
        gestos = detectar_comando_gestos(text)
        if gestos is not None:
            if gestos == "vista":
                self._open_gesture_preview()
            elif isinstance(gestos, int):
                self._set_gesture_monitor(gestos, text)
            else:
                self._execute_gestures_toggle(gestos == "on", text)
            return
        continua = detectar_modo_continuo(text)
        if continua is not None:
            self._execute_continuous_toggle(continua, text)
            return
        escucha = detectar_comando_escucha(text)
        if escucha is not None:
            self._execute_wakeword_toggle(escucha, text)
            return
        inicio_windows = detectar_comando_inicio_windows(text)
        if inicio_windows is not None:
            self._execute_autostart_toggle(inicio_windows, text)
            return
        dispositivo = detectar_comando_dispositivo_salida(text)
        if dispositivo is not None:
            self._execute_output_device_action(dispositivo, text)
            return
        porcentaje = detectar_comando_volumen(text)
        if porcentaje is not None:
            self._execute_volume_action(porcentaje, text)
            return
        limpieza = detectar_comando_limpieza(text)
        if limpieza is not None:
            self._start_cleanup(text, limpieza["solo"])
            return
        system_query = (
            jarvis_buenos_dias.detectar(text)
            or jarvis_deshacer.detectar(text)
            or self._file_choice(text)
            or jarvis_buscar_archivos.detectar(text)
            or jarvis_comandos.detectar_ayuda(text)
            or jarvis_idm.detectar(text)
            or detectar_consulta_fecha_hora(text)
            or jarvis_reminders.detectar_comando(text)
            or detectar_consulta_bateria(text)
            or detectar_comando_multimedia(text)
            or jarvis_sistema_avanzado.detectar(text)
            or jarvis_pausa_escucha.detectar(text)
            or jarvis_camaras.detectar(text)
            or jarvis_reiniciar_claude.detectar(text)
            or jarvis_routines.detectar_lista_rutinas(text)
            or detectar_consulta_sistema(text)
            or detectar_reescalar_jarvis(text)
            or detectar_comando_monitores(text)
            or detectar_comando_tema(text)
            or detectar_comando_compacto(text)
            or detectar_comando_widget_juegos(text)
            or detectar_comando_voz(text)
            or detectar_comando_gpu(text)
            or detectar_comando_energia(text)
            or detectar_comando_ventanas(text)
            or jarvis_pestanas.detectar(text)
            or detectar_cerrar_programa(text)
            or self.plugins.detectar_comando(text)
        )
        if system_query is not None:
            self._start_direct_tool_action(*system_query, text)
            return
        youtube_index = detectar_reproduccion_ordinal_youtube(text)
        if youtube_index is not None:
            if self._last_youtube_query is None:
                self._add_message(
                    "assistant",
                    "Primero busca una canción en YouTube y luego dime qué resultado quieres reproducir.",
                )
                return
            self._start_youtube_search(
                self._last_youtube_query,
                youtube_index,
                text,
                self.conversation_id,
            )
            return
        search_action = detectar_busqueda_youtube(text)
        if search_action is not None:
            query, play_index = search_action
            self._start_youtube_search(query, play_index, text, self.conversation_id)
            return
        if detectar_comando_nueva_pestana(text):
            self._start_browser_action("new_tab", "", text)
            return
        ventana_nueva = detectar_comando_nueva_ventana(text)
        if ventana_nueva is not None:
            self._start_direct_tool_action("open_new_browser_tab", ventana_nueva, text)
            return
        navegacion = detectar_navegacion_web(text)
        if navegacion is not None:
            self._start_direct_tool_action(*navegacion, text)
            return
        action = detectar_accion_ventana(text)
        if action is not None:
            self._execute_window_action(action, text)
            return
        game_name = detectar_comando_juego(text)
        if game_name is not None:
            self._execute_game_action(game_name, text)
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
                        lambda: core.procesar_stt(audio_path),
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
            if detectar_borrado_historial(transcript):
                self.events.put(("clear_history_request",))
                return
            rutina = self._find_phrase_routine(transcript)
            if rutina is not None:
                self.events.put(("phrase_routine", rutina, transcript))
                return
            seccion = detectar_navegacion(transcript)  # «Jarvis rutinas», «ve a ajustes»
            if seccion is not None:
                self.events.put(("navigate", seccion, transcript))
                return
            orden_tele = jarvis_tv.detectar(transcript)  # antes que volumen/multimedia
            if orden_tele is not None:
                self.events.put(("system_query", *orden_tele, transcript))
                return
            ajuste = (jarvis_actualizar.detectar(transcript)  # antes que winget
                      or jarvis_docker.detectar(transcript) or jarvis_oraculo.detectar(transcript)
                      or jarvis_homelab.detectar(transcript)
                      or jarvis_ecualizador.detectar(transcript)  # «subí los graves de los auriculares»
                      or jarvis_supresion.detectar(transcript)  # «reiniciá la supresión de ruido»
                      or jarvis_focos.detectar(transcript)  # «prendé la luz», «luz azul»
                      or jarvis_enchufes.detectar(transcript)  # «apagá el enchufe»
                      or jarvis_red.detectar(transcript)  # «desactiva el cable Internet»
                      or jarvis_ajustes.detectar(transcript) or jarvis_doctor.detectar(transcript)
                      or jarvis_gestor_archivos.detectar(transcript) or jarvis_winget.detectar(transcript)
                      or jarvis_whatsapp.detectar(transcript) or jarvis_correo.detectar(transcript))
            if ajuste is not None:
                self.events.put(("system_query", *ajuste, transcript))
                return
            objetivo = jarvis_piloto.detectar(transcript)
            if objetivo is not None:
                self.events.put(("system_query", "autopilot", {"goal": objetivo[:500]}, transcript))
                return
            teclado = jarvis_control.detectar(transcript)
            if teclado is not None:
                self.events.put(("system_query", *teclado, transcript))
                return
            apuntado = jarvis_apuntar.detectar(transcript)
            if apuntado is not None:
                self.events.put(("pointed", apuntado, transcript))
                return
            pedido_pantalla = jarvis_screen_actions.detectar_comando(transcript)
            if pedido_pantalla is not None:
                self.events.put(("screen_action", pedido_pantalla, transcript))
                return
            vision = detectar_vision(transcript)
            if vision is not None:
                self.events.put(("vision_request", *vision, transcript))
                return
            audio_enabled = detectar_comando_audio(transcript)
            if audio_enabled is not None:
                self.events.put(("audio_toggle", audio_enabled, transcript))
                return
            gestos = detectar_comando_gestos(transcript)
            if gestos is not None:
                self.events.put(("gestures_toggle", gestos, transcript))
                return
            continua = detectar_modo_continuo(transcript)
            if continua is not None:
                self.events.put(("continuous_toggle", continua, transcript))
                return
            escucha = detectar_comando_escucha(transcript)
            if escucha is not None:
                self.events.put(("wakeword_toggle", escucha, transcript))
                return
            inicio_windows = detectar_comando_inicio_windows(transcript)
            if inicio_windows is not None:
                self.events.put(("autostart_toggle", inicio_windows, transcript, True))
                return
            dispositivo = detectar_comando_dispositivo_salida(transcript)
            if dispositivo is not None:
                self.events.put(("output_device_action", dispositivo, transcript))
                return
            porcentaje = detectar_comando_volumen(transcript)
            if porcentaje is not None:
                self.events.put(("volume_action", porcentaje, transcript))
                return
            limpieza = detectar_comando_limpieza(transcript)
            if limpieza is not None:
                self.events.put(("cleanup_start", transcript, limpieza["solo"]))
                return
            system_query = (
                jarvis_buenos_dias.detectar(transcript)
                or jarvis_deshacer.detectar(transcript)
                or self._file_choice(transcript)
                or jarvis_buscar_archivos.detectar(transcript)
                or jarvis_comandos.detectar_ayuda(transcript)
                or jarvis_idm.detectar(transcript)
                or detectar_consulta_fecha_hora(transcript)
                or jarvis_reminders.detectar_comando(transcript)
                or detectar_consulta_bateria(transcript)
                or detectar_comando_multimedia(transcript)
                or jarvis_sistema_avanzado.detectar(transcript)
                or jarvis_pausa_escucha.detectar(transcript)
                or jarvis_camaras.detectar(transcript)
                or jarvis_reiniciar_claude.detectar(transcript)
                or jarvis_routines.detectar_lista_rutinas(transcript)
                or detectar_consulta_sistema(transcript)
                or detectar_reescalar_jarvis(transcript)
                or detectar_comando_monitores(transcript)
                or detectar_comando_tema(transcript)
                or detectar_comando_compacto(transcript)
                or detectar_comando_widget_juegos(transcript)
                or detectar_comando_voz(transcript)
                or detectar_comando_gpu(transcript)
                or detectar_comando_energia(transcript)
                or detectar_comando_ventanas(transcript)
                or jarvis_pestanas.detectar(transcript)
                or detectar_cerrar_programa(transcript)
            )
            plugins = getattr(self, "plugins", None)
            if system_query is None and isinstance(plugins, GestorPlugins):
                system_query = plugins.detectar_comando(transcript)
            if system_query is not None:
                self.events.put(("system_query", *system_query, transcript))
                return
            youtube_index = detectar_reproduccion_ordinal_youtube(transcript)
            if youtube_index is not None:
                self.events.put(("youtube_play_result", youtube_index, transcript))
                return
            search_action = detectar_busqueda_youtube(transcript)
            if search_action is not None:
                query, play_index = search_action
                self.events.put(("youtube_search", query, play_index, transcript))
                return
            if detectar_comando_nueva_pestana(transcript):
                self.events.put(("browser_action", "new_tab", "", transcript))
                return
            ventana_nueva = detectar_comando_nueva_ventana(transcript)
            if ventana_nueva is not None:
                self.events.put(("system_query", "open_new_browser_tab", ventana_nueva, transcript))
                return
            navegacion = detectar_navegacion_web(transcript)
            if navegacion is not None:
                self.events.put(("system_query", *navegacion, transcript))
                return
            action = detectar_accion_ventana(transcript)
            if action is not None:
                self.events.put(("window_action", action, transcript))
                return
            game_name = detectar_comando_juego(transcript)
            if game_name is not None:
                self.events.put(("game_action", game_name, transcript))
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
            if plan_approval:
                self.events.put(("plan_voice_error", str(error)))
            else:
                self.events.put(("error", f"Error al procesar el audio: {error}"))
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
        try:
            answer = None if pensar else jarvis_memory.procesar_comando(text)
            if answer is None and not pensar:
                answer = jarvis_aprendizaje.procesar_comando(text)
            if answer is None and not pensar:
                answer = jarvis_actions.procesar_comando(text)
            if answer is None and not pensar:
                answer = jarvis_routines.procesar_comando(text)
            plugins = getattr(self, "plugins", None)
            if answer is None and not pensar and isinstance(plugins, GestorPlugins):
                try:
                    answer = plugins.procesar_comando(text)
                except (ValueError, OSError) as error:
                    answer = f"No pude completar la configuración: {error}"
            if answer is None:
                try:
                    routine_request = None if pensar else jarvis_routines.parsear_solicitud_creacion(
                        text,
                        self.tool_registry,
                    )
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
                        if self._request_routine_save_confirmation(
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
            try:
                localizar_ejecutable_juego(game_name)
                herramienta, argumentos = "launch_game", {"name": game_name}
            except Exception:
                es_app = jarvis_system.buscar_app(game_name, jarvis_system.apps_instaladas()) is not None
                herramienta, argumentos = ("open_app", {"name": game_name}) if es_app else (
                    "launch_game", {"name": game_name})
            self.events.put(("system_query", herramienta, argumentos, command))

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
