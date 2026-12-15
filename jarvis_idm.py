"""Botones flotantes de Internet Download Manager (2026-12-07, pedido del usuario).

IDM pone un botoncito «▶ X» (el «Panel de descarga de IDM») encima de los videos que detecta, y a veces
quedan pegados en la pantalla. «Cerrá los botones de IDM» los busca y aprieta su X: un clic enviado a la
ventana, sin mover el mouse. Si después del clic alguno sigue a la vista, se oculta.

Medido 2026-12-07: no son ventanas de IDMan.exe sino ventanas hijas dentro de la del navegador (Brave,
``Chrome_WidgetWin_1``) con la clase ``IDM Download Button class``, de 42 × 19 px; el clic en la X
(a la derecha) la destruye.
"""

from __future__ import annotations

import ctypes
import logging
import re
import time
from ctypes import wintypes
from dataclasses import dataclass

CLASE = "IDM Download Button class"
WM_LBUTTONDOWN, WM_LBUTTONUP, MK_LBUTTON = 0x0201, 0x0202, 0x0001
SW_HIDE = 0
ESPERA_CLIC = 0.35


@dataclass(frozen=True)
class Boton:
    hwnd: int
    x: int
    y: int
    ancho: int
    alto: int


def es_boton(clase: str, visible: bool) -> bool:
    """Una ventana es el botón de IDM: su clase y que esté a la vista."""
    return bool(visible) and clase == CLASE


def punto_de_la_x(ancho: int, alto: int) -> tuple[int, int]:
    """La X está a la derecha del botón: el centro del último cuadrado (coordenadas de la ventana)."""
    return max(0, ancho - max(1, alto // 2) - 1), alto // 2


def _user32():
    return ctypes.windll.user32


def listar_botones() -> list[Boton]:
    """Los botones a la vista: ventanas hijas (dentro del navegador) o principales con la clase de IDM."""
    user32 = _user32()
    user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))  # en píxeles reales, en cualquier monitor
    encontrados: list[Boton] = []
    tipo = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def revisar(hwnd) -> None:
        try:
            clase = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(hwnd, clase, 64)
            if es_boton(clase.value, user32.IsWindowVisible(hwnd)):
                rect = wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(rect))
                encontrados.append(Boton(int(hwnd), rect.left, rect.top, rect.right - rect.left,
                                         rect.bottom - rect.top))
        except Exception:
            logging.debug("No se pudo revisar una ventana.", exc_info=True)

    def hija(hwnd, _lparam):
        revisar(hwnd)
        return True

    def principal(hwnd, _lparam):
        revisar(hwnd)
        if user32.IsWindowVisible(hwnd):
            user32.EnumChildWindows(hwnd, tipo(hija), 0)
        return True

    user32.EnumWindows(tipo(principal), 0)
    return encontrados


def _clic_en_la_x(boton: Boton, user32) -> None:
    rect = wintypes.RECT()
    user32.GetClientRect(boton.hwnd, ctypes.byref(rect))  # el clic va en coordenadas de la ventana
    x, y = punto_de_la_x(rect.right or boton.ancho, rect.bottom or boton.alto)
    lparam = (y << 16) | (x & 0xFFFF)
    user32.PostMessageW(boton.hwnd, WM_LBUTTONDOWN, MK_LBUTTON, lparam)
    user32.PostMessageW(boton.hwnd, WM_LBUTTONUP, 0, lparam)


def cerrar_botones(*, listar=listar_botones, user32=None, dormir=time.sleep) -> str:
    """La herramienta ``close_idm_buttons``."""
    user32 = user32 or _user32()
    botones = listar()
    if not botones:
        return "No hay botones de IDM en la pantalla."
    for boton in botones:
        _clic_en_la_x(boton, user32)
    dormir(ESPERA_CLIC)
    quedaron = {b.hwnd for b in listar()} & {b.hwnd for b in botones}
    for hwnd in quedaron:
        user32.ShowWindow(hwnd, SW_HIDE)
    logging.info("Botones de IDM: %d cerrados con la X, %d ocultos.", len(botones) - len(quedaron), len(quedaron))
    cantidad = len(botones)
    return f"Listo, cerré {cantidad} botón de IDM." if cantidad == 1 else f"Listo, cerré {cantidad} botones de IDM."


# «Cierra los botones de la IDM» (2026-12-13, fue a la IA).
_IDM = r"(?:(?:del?\s+)?(?:la\s+)?(?:idm|internet\s+download\s+manager|i\s*d\s*m|el\s+descargador|descargador))"
_VERBO = (
    r"^(?:jarvis\s+)?(?:cierra|cerra|cerrame|cierrame|cerrar|quita|quitame|quitar|saca|sacame|sacar|oculta|ocultar|"
    r"esconde|esconder|borra|borrar|elimina|eliminar)\s+"
    r"(?:los\s+|las\s+|el\s+|esos\s+|esas\s+|estos\s+|todos\s+los\s+)?")
_ORDEN = re.compile(
    _VERBO + r"(?:botones|botoncitos|iconos|iconitos|cuadritos|flechitas|paneles|boton|icono|panel)\s+"
    rf"{_IDM}(?:\s+(?:de|del|en)\s+(?:la\s+|el\s+)?(?:pantalla|monitor|navegador|brave)(?:\s+\w+)?)?$")
# «monitor 3 cerrar los botones» (2026-12-07, fue a la IA): sin nombrar IDM, «los botones» con un monitor
# o la pantalla dicho delante o detrás. Solo «cerrá los botones», sin más, sigue sin ser esta orden.
_PREFIJO_MONITOR = re.compile(r"^(?:jarvis\s+)?(?:en\s+)?(?:el\s+|la\s+)?(?:monitor|pantalla)\s+\w+\s+")
_BOTONES = re.compile(_VERBO + r"(?:botones|botoncitos)$")
_BOTONES_EN_MONITOR = re.compile(
    _VERBO + r"(?:botones|botoncitos)\s+(?:de|del|en)\s+(?:la\s+|el\s+)?(?:pantalla|monitor)(?:\s+\w+)?$")


def detectar(texto: str) -> tuple[str, dict] | None:
    """«Cerrá los botones de IDM», «quitá los íconos del Internet Download Manager»."""
    from jarvis_commands import _normalizar_consulta

    consulta = _normalizar_consulta(texto)
    if _ORDEN.fullmatch(consulta) or _BOTONES_EN_MONITOR.fullmatch(consulta):
        return "close_idm_buttons", {}
    prefijo = _PREFIJO_MONITOR.match(consulta)
    if prefijo is not None:
        resto = consulta[prefijo.end():]
        if _ORDEN.fullmatch(resto) or _BOTONES.fullmatch(resto) or _BOTONES_EN_MONITOR.fullmatch(resto):
            return "close_idm_buttons", {}
    return None
