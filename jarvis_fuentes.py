"""Fuentes del diseño del inicio (2026-12-04, pedido del usuario: «las fuentes son distintas»).

Space Grotesk (títulos y hora), Inter (textos) y JetBrains Mono (rótulos), de Google Fonts (licencia OFL,
en ``vendor/fonts``). Se cargan solo para el proceso de Jarvis (``AddFontResourceEx`` con FR_PRIVATE): no se
instalan en Windows. ``familia`` da la primera que exista, con las de Windows como respaldo.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

FR_PRIVATE = 0x10
TITULOS = ("Space Grotesk", "Bahnschrift", "Segoe UI")
TITULOS_MEDIA = ("Space Grotesk Medium", "Bahnschrift SemiBold", "Segoe UI Semibold")
TEXTO = ("Inter", "Segoe UI Variable Text", "Segoe UI")
TEXTO_MEDIA = ("Inter SemiBold", "Segoe UI Semibold")
MONO = ("JetBrains Mono", "Cascadia Mono", "Consolas")
MONO_MEDIA = ("JetBrains Mono Medium", "Consolas")

_cargadas = False
_disponibles: set[str] | None = None


def carpeta() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / "vendor" / "fonts"


def cargar() -> int:
    """Registra los .ttf de ``vendor/fonts`` para este proceso. Antes de crear la ventana de Tk."""
    global _cargadas
    if _cargadas or sys.platform != "win32":
        return 0
    _cargadas = True
    import ctypes

    cantidad = 0
    for archivo in sorted(carpeta().glob("*.ttf")):
        try:
            cantidad += ctypes.windll.gdi32.AddFontResourceExW(str(archivo), FR_PRIVATE, 0)
        except OSError:
            logging.debug("No se pudo cargar la fuente %s.", archivo.name, exc_info=True)
    logging.info("Fuentes del inicio cargadas (%s caras).", cantidad)
    return cantidad


def familia(opciones: tuple[str, ...], raiz=None) -> str:
    """La primera familia de ``opciones`` que Tk conoce (la última si ninguna)."""
    global _disponibles
    if _disponibles is None:
        try:
            from tkinter import font

            _disponibles = set(font.families(raiz))
        except Exception:
            return opciones[-1]
    return next((f for f in opciones if f in _disponibles), opciones[-1])
