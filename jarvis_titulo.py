"""El color de la barra del título de las ventanas de Jarvis (2026-12-26, pedido del usuario: #2b2d31 y letras blancas).

La barra la dibuja Windows, que desde Windows 11 deja elegirle el color (DWM). En una versión que no lo permite queda la de
siempre. Se pinta cada vez que una ventana aparece: Tk rehace la de Windows cuando cambian algunas de sus opciones.
"""

from __future__ import annotations

import ctypes
import logging
import os
import tkinter as tk

FONDO, LETRAS = "#2b2d31", "#ffffff"
MODO_OSCURO, COLOR_FONDO, COLOR_LETRAS = 20, 35, 36  # DWMWA_USE_IMMERSIVE_DARK_MODE, _CAPTION_COLOR, _TEXT_COLOR


def _colorref(color: str) -> int:
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return r | g << 8 | b << 16


def _poner(hwnd: int, atributo: int, valor: int) -> None:
    from ctypes import wintypes

    dato = wintypes.DWORD(valor)
    ctypes.WinDLL("dwmapi").DwmSetWindowAttribute(wintypes.HWND(hwnd), atributo, ctypes.byref(dato), 4)


def pintar(ventana: tk.Misc) -> None:
    """La barra de ``ventana`` (la principal o una ``Toplevel``). Las que no tienen barra se saltean."""
    if os.name != "nt":
        return
    try:
        if ventana.wm_overrideredirect():
            return
        hwnd = int(ventana.wm_frame(), 16)
        for atributo, valor in ((MODO_OSCURO, 1), (COLOR_FONDO, _colorref(FONDO)), (COLOR_LETRAS, _colorref(LETRAS))):
            _poner(hwnd, atributo, valor)
    except (tk.TclError, OSError, AttributeError, ValueError):
        logging.debug("No se pudo pintar la barra del título.", exc_info=True)


def pintar_todas(raiz: tk.Tk) -> None:
    """La principal y toda ventana que se abra después."""
    raiz.bind("<Map>", lambda e: pintar(raiz) if e.widget is raiz else None, add="+")
    raiz.bind_class("Toplevel", "<Map>", lambda e: pintar(e.widget) if isinstance(e.widget, tk.Toplevel) else None, add="+")
