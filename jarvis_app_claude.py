"""Claude Code desde Jarvis (2026-12-02): la sección «Claude», «Claude, …» por voz o texto y el celular.

Jarvis solo lleva y trae: ``jarvis_claude.PuenteClaude`` corre la CLI y publica ``claude_progress`` y
``claude_reply``; acá se muestran en la sección, se lee en voz alta un resumen corto (``_announce``, que
también lo deja en el chat y en el celular) y, si el mensaje vino del celular, la respuesta completa va
también allá.
"""

from __future__ import annotations

import logging
from datetime import datetime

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
