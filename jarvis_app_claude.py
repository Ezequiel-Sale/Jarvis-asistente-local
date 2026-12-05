"""Claude Code desde Jarvis (2026-12-02): la sección «Claude», «Claude, …» por voz o texto y el celular.

Jarvis solo lleva y trae: ``jarvis_claude.PuenteClaude`` corre la CLI y publica ``claude_progress`` y
``claude_reply``; acá se muestran en la sección, se lee en voz alta un resumen corto (``_announce``, que
también lo deja en el chat y en el celular) y, si el mensaje vino del celular, la respuesta completa va
también allá.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime

import audio_capture
import jarvis_actualizar
import jarvis_claude
import jarvis_core as core
from jarvis_theme import CYAN, ERROR, VIOLET

MAX_HISTORIAL = 200


class ClaudeMixin:
    def _claude(self) -> jarvis_claude.PuenteClaude:
        puente = self.__dict__.get("_claude_puente")
        if puente is None:
            puente = self._claude_puente = jarvis_claude.PuenteClaude(
                self.events, core.obtener_preferencia, core.guardar_preferencia)
        return puente

    def _claude_historial(self) -> list[tuple[str, str, str]]:
        """[(rol: «tú»|«claude»|«error», texto, hora)] de esta sesión de Jarvis."""
        return self.__dict__.setdefault("_claude_mensajes", [])

    def _claude_anotar(self, rol: str, texto: str) -> None:
        historial = self._claude_historial()
        historial.append((rol, texto, datetime.now().strftime("%H:%M")))
        del historial[:-MAX_HISTORIAL]
        pintar = self.__dict__.get("_claude_pintar")
        if pintar is not None:
            pintar()

    def _claude_send(self, texto: str, *, desde_celular: bool = False) -> None:
        """Hilo de Tk: manda el mensaje (de la sección, de una frase «Claude, …» o del celular)."""
        texto = texto.strip()
        if not texto:
            return
        if not desde_celular and jarvis_actualizar.detectar(texto):  # lo hace Jarvis, no Claude
            self._claude_install()
            return
        self._claude_desde_celular = desde_celular
        error = self._claude().enviar(texto)
        if error is not None:
            self._claude_anotar("error", error)
            self._set_status(error[:60].upper(), ERROR)
            if desde_celular and getattr(self, "mobile", None) is not None and self.mobile.activo():
                self.mobile.mensaje("assistant", error, aviso="info")
            return
        logging.info("Mensaje a Claude Code (%s caracteres)%s.", len(texto), " desde el celular" if desde_celular else "")
        self._claude_anotar("tú", texto)
        self._claude_progreso = "Claude está pensando…"
        self._set_status("CLAUDE ESTÁ TRABAJANDO…", VIOLET)
        self._claude_refrescar_estado()

    def _claude_stop(self) -> None:
        if self._claude().detener():
            self._set_status("DETENIENDO A CLAUDE…", ERROR)

    def _claude_install(self) -> None:
        """Botón «Instalar cambios» o «compilá e instalá Jarvis» escrito en la sección (hilo de Tk)."""
        if self._claude().ocupado():
            self._set_status("ESPERÁ A QUE CLAUDE TERMINE", ERROR)
            return
        self._start_direct_tool_action("update_jarvis", {}, "compilá e instalá Jarvis")

    def _tool_update_jarvis(self) -> str:
        """Tests, compilación y reinstalación (``jarvis_actualizar``); en el hilo de la herramienta."""
        if self._claude().ocupado():
            return "Claude todavía está cambiando el código: instalo cuando termine."
        import jarvis_games_watch

        if jarvis_games_watch.juegos_abiertos(jarvis_games_watch.carpetas_de_juegos()):
            self._actualizar_al_cerrar_juego = True  # _on_game_stopped la arranca
            logging.info("Actualización pendiente: hay un juego abierto.")
            return "Hay un juego abierto: compilo e instalo Jarvis apenas lo cierres."
        return jarvis_actualizar.actualizar()

    def _claude_new(self) -> None:
        if self._claude().ocupado():
            self._set_status("ESPERÁ A QUE CLAUDE TERMINE", ERROR)
            return
        self._claude().nueva_conversacion()
        self._claude_historial().clear()
        self._claude_anotar("info", "Conversación nueva: Claude no recuerda lo anterior.")

    def _claude_refrescar_estado(self) -> None:
        pintar = self.__dict__.get("_claude_pintar_estado")
        if pintar is not None:
            pintar(self._claude().ocupado(), self.__dict__.get("_claude_progreso", ""))

    # --- Dictado (2026-12-04): el micrófono de la sección escribe en el cuadro, no envía --------------

    def _claude_dictar(self) -> None:
        """Botón del micrófono (hilo de Tk): graba; al tocarlo otra vez transcribe con el Whisper de Jarvis."""
        grabador = self.__dict__.get("_claude_grabador")
        if grabador is not None:
            self._claude_grabador = None
            try:
                ruta = grabador.detener()
            except Exception:
                logging.exception("Falló la captura del dictado para Claude.")
                ruta = None
            if not ruta:
                self._claude_estado_mic("")
                self._set_status("NO SE CAPTURÓ AUDIO", ERROR)
                return
            self._claude_estado_mic("transcribiendo")
            self._set_status("TRANSCRIBIENDO EL DICTADO…", VIOLET)
            threading.Thread(target=self._claude_transcribir, args=(ruta,), daemon=True,
                             name="dictado-claude").start()
            return
        if self.__dict__.get("_claude_mic") == "transcribiendo":
            return
        if getattr(self, "recorder", None) is not None:
            self._set_status("EL MICRÓFONO ESTÁ GRABANDO PARA JARVIS", ERROR)
            return
        grabador = audio_capture.GrabadorAudio()
        try:
            grabador.iniciar()
        except Exception:
            logging.exception("No se pudo iniciar el micrófono para el dictado.")
            grabador.cancelar()
            self._set_status("MICRÓFONO NO DISPONIBLE", ERROR)
            return
        self._claude_grabador = grabador
        self._claude_estado_mic("grabando")
        self._set_status("DICTANDO PARA CLAUDE… TOCÁ EL MICRÓFONO PARA TERMINAR", VIOLET)

    def _claude_transcribir(self, ruta: str) -> None:
        """Hilo aparte: la transcripción vuelve a Tk como ``("claude_dictado", texto)``."""
        texto = ""
        try:
            texto = core.procesar_stt(ruta) or ""
        except Exception:
            logging.exception("Falló la transcripción del dictado para Claude.")
        finally:
            audio_capture.limpiar_audio(ruta)
        self.events.put(("claude_dictado", texto.strip()))

    def _on_claude_dictado(self, texto: str) -> None:
        self._claude_estado_mic("")
        if not texto:
            self._set_status("NO ENTENDÍ EL DICTADO", ERROR)
            return
        insertar = self.__dict__.get("_claude_insertar")
        if insertar is not None:
            insertar(texto)
        self._set_status("DICTADO LISTO: REVISALO Y ENVIALO", CYAN)

    def _claude_estado_mic(self, estado: str) -> None:
        """«grabando», «transcribiendo» o "" (listo): lo dibuja la vista si está armada."""
        self._claude_mic = estado
        pintar = self.__dict__.get("_claude_pintar_mic")
        if pintar is not None:
            pintar(estado)

    def _on_claude_progress(self, texto: str) -> None:
        self._claude_progreso = texto
        self._claude_refrescar_estado()

    def _on_claude_reply(self, texto: str, error: bool) -> None:
        self._claude_progreso = ""
        self._claude_anotar("error" if error else "claude", texto)
        self._claude_refrescar_estado()
        resumen = jarvis_claude.resumen_hablado(texto) or "Claude terminó."
        self._set_status(("CLAUDE: " + resumen)[:70].upper(), ERROR if error else CYAN)
        # Resumen corto en voz alta (y en el chat y el celular); lo completo, en la sección «Claude».
        self._announce(f"Claude: {resumen}")
        if self.__dict__.get("_claude_desde_celular") and getattr(self, "mobile", None) is not None:
            try:
                if self.mobile.activo():
                    self.mobile.mensaje("assistant", f"Claude:\n{texto}", aviso="info")
            except Exception:
                logging.exception("No se pudo mandar la respuesta de Claude al celular.")
