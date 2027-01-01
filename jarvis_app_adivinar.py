"""Completar lo que se escribe, en el chat y en la barra de tareas (2026-12-31): qué se sabe y cuándo se vuelve a leer.

El motor es ``jarvis_adivinar`` y el texto gris, ``jarvis_ui_fantasma``. Parte de ``JarvisApp`` (jarvis_app.py).
"""

from __future__ import annotations

import logging
import threading
import time

import jarvis_adivinar


class AdivinarMixin:
    RELEER_ADIVINO_S = 10.0  # al volver al campo: así lo que se borró del historial deja de aparecer

    def _iniciar_adivino(self) -> None:
        self._adivino = jarvis_adivinar.Adivino()
        self._adivino_leido = float("-inf")
        self._refrescar_adivino()

    def _refrescar_adivino(self) -> None:
        """Al entrar a un campo. Lee en un hilo (~0,1 s)."""
        adivino = self.__dict__.get("_adivino")
        if adivino is None or time.monotonic() - self._adivino_leido < self.RELEER_ADIVINO_S:
            return
        self._adivino_leido = time.monotonic()
        threading.Thread(target=jarvis_adivinar.cargar_todo, args=(adivino,), name="JarvisAdivinar", daemon=True).start()

    def _adivinar(self, escrito: str) -> str:
        adivino = self.__dict__.get("_adivino")
        return adivino.completar(escrito) if adivino is not None else ""

    def _aprender_escrito(self, texto: str) -> None:
        adivino = self.__dict__.get("_adivino")
        if adivino is not None:
            try:
                adivino.aprender(texto)
            except Exception:
                logging.exception("Autocompletar: no pude aprender lo escrito.")
