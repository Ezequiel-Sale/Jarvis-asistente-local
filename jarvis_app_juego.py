"""Tarjeta gráfica y modo juego: precarga del modelo de lenguaje, liberar la GPU al jugar,
silencio de Jarvis y programas que se cierran y reabren.

Parte de ``JarvisApp`` (jarvis_app.py), que hereda de esta clase. Los métodos usan
los atributos de la app (``self.root``, ``self.events``, ``self.tool_registry``…).
"""

import jarvis_acciones_juego
import jarvis_agent
import jarvis_core as core
import jarvis_docker_claude_juego as docker_claude
import jarvis_frigate
import jarvis_games_watch
import jarvis_modo_juego
import logging
import threading
import time
from jarvis_theme import CYAN, MUTED

# Si el lanzador de Jarvis ya hizo las acciones del juego, el vigilante (que lo ve unos 10 s después) no las repite.
ESPERA_ACCIONES_REPETIDAS = 300.0


class JuegoMixin:
    # Entre dos precargas pedidas (al decir «Hey Jarvis», pulsar el micrófono o escribir).
    PRECARGA_INTERVALO = 60.0

    def _preload_llm(self, motivo: str) -> None:
        """Carga el modelo de lenguaje en segundo plano antes de que haga falta.

        Cargarlo tarda ~11 s; así se hace mientras hablas o escribes. No se precarga con
        un juego abierto (ocuparía ~10 GB de la GPU): si hace falta, se carga al preguntar.
        Nunca lanza: se llama al detectar «Hey Jarvis» y no puede cortar ese manejo."""
        try:
            ahora = time.monotonic()
            if ahora - getattr(self, "_last_llm_preload", -1e9) < self.PRECARGA_INTERVALO:
                return
            vigilante = getattr(self, "games_watcher", None)
            if vigilante is not None and vigilante.jugando:  # propiedad: conjunto de juegos abiertos
                return
            if ahora < self.__dict__.get("_juego_pedido_hasta", 0.0):  # tocó JUGAR y el juego está por aparecer
                return
            self._last_llm_preload = ahora
            logging.debug("Precarga del modelo de lenguaje (%s).", motivo)
            threading.Thread(target=jarvis_agent.precargar_modelo, name="JarvisPrecargaLLM", daemon=True).start()
        except Exception:
            logging.exception("No se pudo precargar el modelo de lenguaje.")

    # Desde que se toca JUGAR, cuánto se espera al juego sin precargar la IA (el lanzador puede quedar abierto un rato).
    ESPERA_DEL_JUEGO = 600.0

    def _juego_pedido(self, juego: str) -> None:
        """Al tocar JUGAR (o pedirlo por voz o desde el celular): la IA sale de la placa sin esperar a que aparezca la
        ventana del juego (2026-12-29: con el lanzador del GTA VI abierto seguía cargada). La voz a texto queda hasta
        entonces, y una pregunta a la IA la vuelve a cargar. DSX y las demás utilidades no son un juego."""
        if juego.lower() in jarvis_games_watch.CARPETAS_IGNORADAS:
            return
        self._juego_pedido_hasta = time.monotonic() + self.ESPERA_DEL_JUEGO

        def soltar() -> None:
            limite = time.monotonic() + 60
            while jarvis_agent.consulta_en_curso():  # el juego lo abrió la propia IA: que termine de contestar
                if time.monotonic() > limite:
                    return  # se libera igual cuando aparezca el juego
                time.sleep(0.5)
            jarvis_agent.descargar_modelo()

        threading.Thread(target=soltar, name="JarvisSueltaIA", daemon=True).start()

    def _free_gpu_for_game(self) -> None:
        """Al abrir un juego, saca de la tarjeta los modelos de Ollama (~10 GB) y la voz a texto
        (~1,5 GB). Mientras dura, la voz usa el servidor de siempre en el procesador."""
        self._last_llm_preload = -1e9

        def liberar() -> None:
            import jarvis_stt_gpu

            jarvis_stt_gpu.liberar()
            jarvis_agent.descargar_modelo()

        threading.Thread(target=liberar, name="JarvisLiberaGPU", daemon=True).start()

    def _restore_gpu_after_game(self) -> None:
        """Al cerrar el último juego, vuelve a cargar la voz a texto y el modelo de lenguaje."""

        def recargar() -> None:
            import jarvis_stt_gpu

            jarvis_stt_gpu.reanudar(core.CARPETA_STT_GPU)

        threading.Thread(target=recargar, name="JarvisRecargaGPU", daemon=True).start()
        self._last_llm_preload, self._juego_pedido_hasta = -1e9, 0.0
        self._preload_llm("fin del juego")

    def _game_quiet_enabled(self) -> bool:
        try:
            return core.obtener_preferencia(jarvis_modo_juego.PREF_SILENCIO) != "0"
        except Exception:
            return True

    def _on_game_started(self, juego: str) -> None:
        """Hilo de Tk. Libera la GPU, silencia a Jarvis y cierra los programas elegidos."""
        self._game_actions_if_missing(juego)
        self._free_gpu_for_game()
        self._pause_gestures_for_game(True)  # la cámara se cierra mientras jugás
        self._game_quiet = self._game_quiet_enabled()
        self._quiet_backlog: list[str] = []
        try:
            nombres = jarvis_modo_juego.al_jugar(core.obtener_preferencia(jarvis_modo_juego.PREF_CERRAR))
        except Exception:
            logging.exception("No se pudo leer qué programas cerrar al jugar.")
            nombres = []
        # Frigate se congela (el procesador queda para el juego), salvo que se cierre Docker entero: apagar un
        # contenedor congelado lo mata de golpe (2026-12-26, «Exited (137)»).
        self._frigate_por_juego(True, congelar=docker_claude.DOCKER not in nombres)
        if nombres:
            threading.Thread(target=self._cerrar_por_juego, args=(juego, nombres), name="JarvisModoJuego",
                             daemon=True).start()

    def _candado_juego(self) -> threading.Lock:
        """Cerrar y reabrir van de a uno: un juego que se cierra a los segundos no los cruza."""
        return self.__dict__.setdefault("_candado_de_juego", threading.Lock())

    def _sigue_jugando(self) -> bool:
        return self.__dict__.get("_jugando") is True

    def _cerrar_por_juego(self, juego: str, nombres: list[str]) -> None:
        """Hilo «JarvisModoJuego»."""
        with self._candado_juego():
            if not self._sigue_jugando():
                return
            comunes = [n for n in nombres if n not in docker_claude.ESPECIALES]
            cerrados = jarvis_modo_juego.cerrar(comunes) if comunes else []
            self._closed_for_game = [*(self.__dict__.get("_closed_for_game") or []), *cerrados]
            # Antes de empezar: mientras se apaga, los vigilantes no lo toman por una caída.
            if docker_claude.DOCKER in nombres:
                self._docker_por_juego = True
            especiales = docker_claude.cerrar(nombres, core.APP_DIR)
            if docker_claude.DOCKER in nombres and docker_claude.DOCKER not in especiales:
                self._docker_por_juego = docker_claude.DOCKER in docker_claude.leer(core.APP_DIR)
                if not self._docker_por_juego:
                    self._frigate_por_juego(True)  # Docker sigue abierto: al menos se congela
            textos = [jarvis_modo_juego.describir(cerrados)] if cerrados else []
            textos += [n.capitalize() for n in especiales]
            if textos:
                logging.info("Modo juego: cerrados %s.", ", ".join(textos))
                sin_voz = " Mientras tanto no te entiendo por voz; escribime." if docker_claude.DOCKER in especiales else ""
                self.events.put(("game_mode_info", f"Modo juego ({juego}): cerré {', '.join(textos)}; "
                                 f"los vuelvo a abrir cuando termines.{sin_voz}"))

    def _reabrir_por_juego(self, arranque: bool = False) -> None:
        """Hilo «JarvisReabreJuego»: Docker (con los contenedores que andaban) y Claude, los dos en la bandeja, y los
        demás programas. ``arranque``: Jarvis recién se abre y de Frigate se ocupa ``_iniciar_alarmas_camaras``."""
        with self._candado_juego():
            pendientes = docker_claude.leer(core.APP_DIR)
            if self._sigue_jugando():  # abriste otro juego enseguida: quedan cerrados y anotados
                if docker_claude.DOCKER in pendientes:
                    self._docker_start_finished.set()
                return
            comunes, self._closed_for_game = list(self.__dict__.get("_closed_for_game") or []), []
            jarvis_modo_juego.reabrir(comunes)
            if docker_claude.DOCKER in pendientes:
                contenedores = pendientes[docker_claude.DOCKER]
                self._docker_start_finished.clear()
                try:
                    docker_claude.abrir_docker()
                    self._levantar_docker()  # espera a que esté listo, enciende la voz y esconde la ventana
                    docker_claude.encender(n for n in contenedores if n != jarvis_frigate.CONTENEDOR)
                    if jarvis_frigate.CONTENEDOR in contenedores and not arranque:
                        self._volver_a_iniciar_frigate()
                except Exception:
                    logging.exception("Fin del juego: no se pudo volver a levantar Docker.")
                finally:
                    self._docker_por_juego = False
                    self._docker_start_finished.set()
            if docker_claude.CLAUDE in pendientes:
                try:
                    docker_claude.abrir_claude()
                except Exception:
                    logging.exception("Fin del juego: no se pudo volver a abrir Claude.")
            if pendientes:
                docker_claude.guardar(core.APP_DIR, {})
                logging.info("Fin del juego: volvieron %s.", " y ".join(n.capitalize() for n in pendientes))

    def _reabrir_docker_actualizado(self, contenedores: list[str]) -> None:
        """Hilo: su instalador lo dejó cerrado al actualizarlo. Vuelve con la voz, Frigate y lo que andaba."""
        if docker_claude.DOCKER in docker_claude.leer(core.APP_DIR):  # lo cerró el modo juego: vuelve al terminar
            return
        logging.info("Docker quedó cerrado al actualizarse: lo vuelvo a abrir.")
        self._docker_start_finished.clear()
        try:
            docker_claude.abrir_docker()
            self._levantar_docker()
            docker_claude.encender(n for n in contenedores if n != jarvis_frigate.CONTENEDOR)
            if jarvis_frigate.CONTENEDOR in contenedores:
                self._volver_a_iniciar_frigate()
        except Exception:
            logging.exception("No se pudo levantar Docker después de actualizarlo.")
        finally:
            self._docker_start_finished.set()

    def _retomar_cerrados_por_juego(self) -> bool:
        """Hilo del arranque de Docker. Si Jarvis se cerró en medio de un juego con programas cerrados: con el juego
        todavía abierto quedan así (True: no hay que levantar Docker); si ya terminó, los vuelve a abrir."""
        try:
            pendientes = docker_claude.leer(core.APP_DIR)
            if not pendientes:
                return False
            if jarvis_games_watch.juegos_abiertos(jarvis_games_watch.carpetas_de_juegos()):
                self._jugando = True
                self._docker_por_juego = docker_claude.DOCKER in pendientes
                logging.info("Sigue abierto el juego: %s vuelven al cerrarlo.", ", ".join(pendientes))
                return self._docker_por_juego
        except Exception:
            logging.exception("No se pudo revisar lo que cerró el modo juego.")
            return False
        self._reabrir_por_juego(arranque=True)
        return docker_claude.DOCKER in pendientes

    def _vigilar_luces_de_juegos(self) -> None:
        """Desde que arranca Jarvis: con un juego conocido (GTA VI) entre los programas abiertos, los focos lo siguen."""
        import jarvis_focos_juego

        try:
            jarvis_focos_juego.VIGIA.querido = core.obtener_preferencia(jarvis_focos_juego.PREF_LUCES) != "0"
        except Exception:
            logging.debug("No se pudo leer si las luces siguen los juegos.", exc_info=True)
        jarvis_focos_juego.VIGIA.vigilar()

    def _on_game_stopped(self) -> None:
        """Hilo de Tk. Recarga la GPU, reabre lo cerrado y cuenta lo que pasó mientras jugabas."""
        self._restore_gpu_after_game()
        self._pause_gestures_for_game(False)
        anotados = docker_claude.leer(core.APP_DIR)
        # Con Docker cerrado no hay nada que descongelar: Frigate se enciende cuando Docker esté listo.
        self._frigate_por_juego(False, congelar=docker_claude.DOCKER not in anotados)
        if docker_claude.DOCKER in anotados:
            self._docker_start_finished.clear()  # lo hablado («Mientras jugabas…») espera a que vuelva la voz
        threading.Thread(target=self._reabrir_por_juego, name="JarvisReabreJuego", daemon=True).start()
        self._game_quiet = False
        if self.__dict__.pop("_actualizar_al_cerrar_juego", False):  # «compilá e instalá» durante el juego
            logging.info("Juego cerrado: arranco la actualización pendiente.")
            self._start_direct_tool_action("update_jarvis", {}, "compilá e instalá Jarvis (pendiente)")
        pendientes = list(getattr(self, "_quiet_backlog", []))
        self._quiet_backlog = []
        if pendientes:
            resumen = "Mientras jugabas: " + " ".join(pendientes[:5])
            if len(pendientes) > 5:
                resumen += f" (y {len(pendientes) - 5} avisos más en el chat)."
            self._announce(resumen)

    # --- Acciones al abrir un juego (página 🎮 JUEGOS → «⚙ ACCIONES») -----------------
    def _game_actions(self, juego: str) -> list[dict]:
        try:
            return jarvis_acciones_juego.pasos_de(core.obtener_preferencia, juego)
        except Exception:
            logging.exception("No se pudieron leer las acciones del juego %s.", juego)
            return []

    def _run_game_actions(self, juego: str) -> int:
        """Después de lanzar el juego, en otro hilo: sus acciones en orden (cortan en la primera
        que falla). El resultado va solo al chat, sin voz (puede estar cargando el juego)."""
        pasos = self._game_actions(juego)
        if not pasos:
            return 0
        self.__dict__.setdefault("_game_actions_done", {})[" ".join(juego.casefold().split())] = time.monotonic()

        def nombre_de(herramienta: str) -> str:
            try:
                return self.tool_registry.get(herramienta).display_name
            except Exception:
                return herramienta

        def hacer() -> None:
            resultados, error = jarvis_acciones_juego.ejecutar(
                pasos,
                lambda herramienta, argumentos: self.tool_registry.execute(
                    herramienta, argumentos, confirmed=True, origin="juego"),
                nombre_de,
            )
            if error:
                logging.warning("Acciones de %s: %s", juego, error)
                texto = f"Acciones al abrir {juego}: {error}"
            else:
                texto = f"Acciones al abrir {juego}: listas ({len(resultados)})."
            self.events.put(("game_mode_info", texto))

        threading.Thread(target=hacer, name="JarvisAccionesJuego", daemon=True).start()
        return len(pasos)

    def _game_actions_if_missing(self, juego: str) -> None:
        """Al detectar el juego abierto (desde Steam, su acceso directo…): sus acciones, si no las hizo ya el lanzador de
        Jarvis (2026-12-22: solo corrían al abrirlo desde Jarvis; «placa de video de fábrica» al abrir Phantom Blade)."""
        hecho = self.__dict__.get("_game_actions_done", {}).get(" ".join(juego.casefold().split()))
        if hecho is not None and time.monotonic() - hecho < ESPERA_ACCIONES_REPETIDAS:
            return
        self._run_game_actions(juego)

    def _edit_game_actions(self, juego: str, padre=None) -> None:
        """Editor de acciones (el de las rutinas, sin nombre ni disparador) para ``juego``.
        ``padre``: el widget del escritorio, si se abre desde ahí (con Jarvis en la bandeja, una
        ventana hija de la principal no se vería)."""
        from jarvis_routine_form import RoutineForm

        def guardar(pasos: list[dict]) -> None:
            jarvis_acciones_juego.guardar(core.obtener_preferencia, core.guardar_preferencia, juego, pasos)

        RoutineForm(padre or self.root, self.tool_registry, lambda: self._render_games(), juego=juego,
                    pasos=self._game_actions(juego), al_guardar=guardar)

    # --- Widget de juegos en el escritorio (jarvis_widget_juegos) ---------------------------
    def _tool_games_widget(self, visible: bool) -> str:
        return self._request_tool_ui_action("games_widget", bool(visible))

    def _set_games_widget(self, visible: bool) -> str:
        """Hilo de Tk: muestra u oculta el widget y recuerda la elección."""
        import jarvis_widget_juegos

        widget = self.__dict__.get("_games_widget")
        if visible:
            if widget is None:
                widget = self._games_widget = jarvis_widget_juegos.WidgetJuegos(self)
            widget.mostrar()
            self._games_widget_shown = True
            logging.info("Widget de juegos en el escritorio: visible.")
            return "Puse el widget de juegos en el escritorio."
        if widget is not None:
            widget.ocultar()
        else:
            core.guardar_preferencia(jarvis_widget_juegos.PREF_VISIBLE, "0")
        self._games_widget_shown = False
        logging.info("Widget de juegos en el escritorio: oculto.")
        return "Oculté el widget de juegos."

    def _toggle_games_widget(self) -> None:
        """Botón de la página JUEGOS."""
        self._set_games_widget(not self.__dict__.get("_games_widget_shown", False))

    def _restore_games_widget(self) -> None:
        """Al arrancar: vuelve a mostrarlo si quedó abierto."""
        import jarvis_widget_juegos

        try:
            if core.obtener_preferencia(jarvis_widget_juegos.PREF_VISIBLE) == "1":
                self._set_games_widget(True)
        except Exception:
            logging.exception("No se pudo restaurar el widget de juegos.")

    def _refresh_games_widget(self, reconstruir: bool = False) -> None:
        widget = self.__dict__.get("_games_widget")
        if widget is None:
            return
        try:
            widget.reconstruir() if reconstruir else widget.refrescar()
        except Exception:
            logging.exception("No se pudo redibujar el widget de juegos.")

    def _quiet_message(self, text: str, aviso: str | None = None, imagen: bytes | None = None) -> None:
        """Mensaje solo en el chat: sin voz, sin notificación y sin burbuja sobre el juego. Con ``aviso``, el
        celular lo notifica igual (las cámaras, con su foto)."""
        self._floating_muted = True
        try:
            if aviso:
                self._add_message("assistant", text, aviso=aviso, imagen=imagen)
            else:
                self._add_message("assistant", text)
        finally:
            self._floating_muted = False

    def _toggle_game_quiet(self) -> None:
        try:
            activo = self._game_quiet_enabled()
            core.guardar_preferencia(jarvis_modo_juego.PREF_SILENCIO, "0" if activo else "1")
        except Exception:
            logging.exception("No se pudo guardar la preferencia del silencio al jugar.")
        self._refresh_game_mode_settings()

    def _save_game_close_list(self) -> None:
        texto = self.game_close_entry.get()
        nombres = jarvis_modo_juego.al_jugar(texto)
        try:
            core.guardar_preferencia(jarvis_modo_juego.PREF_CERRAR, ", ".join(nombres))
        except Exception:
            logging.exception("No se pudo guardar la lista de programas del modo juego.")
            return
        self._refresh_game_mode_settings()
        self._set_status("MODO JUEGO GUARDADO", CYAN)

    def _refresh_game_mode_settings(self) -> None:
        boton = getattr(self, "game_quiet_button", None)
        if boton is not None:
            activo = self._game_quiet_enabled()
            boton.configure(text="🔕  SILENCIO AL JUGAR: SÍ" if activo else "🔕  SILENCIO AL JUGAR: NO",
                            fg=CYAN if activo else MUTED)
        entrada = getattr(self, "game_close_entry", None)
        if entrada is not None:
            try:
                guardado = core.obtener_preferencia(jarvis_modo_juego.PREF_CERRAR)
            except Exception:
                guardado = ""
            entrada.delete(0, "end")
            entrada.insert(0, ", ".join(n.capitalize() for n in jarvis_modo_juego.al_jugar(guardado)))
