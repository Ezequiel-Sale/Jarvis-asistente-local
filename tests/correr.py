"""Corre los tests con las ventanas de Tk en el monitor secundario (2026-12-04, pedido del usuario).

Muchos tests abren ventanas de Tk por un instante. En el monitor principal tapaban lo que el usuario estaba
mirando; acá se corren igual que con ``python -m unittest discover -s tests``, pero cada ventana nueva se
abre en el monitor que no es el principal, y una posición pedida en pantalla se corre a ese monitor (las
de fuera de la pantalla, negativas, se respetan). Con un solo monitor no cambia nada. En CI se usa
``unittest discover`` directo.

Uso: ``.venv313/Scripts/python.exe tests/correr.py`` (acepta los argumentos de ``unittest``, p. ej. ``-q``).
"""

from __future__ import annotations

import ctypes
import os
import re
import sys
import tkinter
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def monitor_secundario() -> tuple[int, int] | None:
    """Esquina superior izquierda del primer monitor que no es el principal, en las coordenadas de Tk."""
    if os.name != "nt":
        return None
    from ctypes import wintypes

    user32 = ctypes.windll.user32

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]

    secundarios: list[tuple[int, int]] = []
    procedimiento = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                       ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    def recolectar(hmonitor, _hdc, _rect, _dato):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(info)
        if user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)) and not info.dwFlags & 1:
            secundarios.append((info.rcWork.left, info.rcWork.top))
        return True

    user32.EnumDisplayMonitors(None, None, procedimiento(recolectar), 0)
    return sorted(secundarios)[0] if secundarios else None


_POSICION = re.compile(r"^(?P<tam>\d+x\d+)?(?P<x>[+-]-?\d+)(?P<y>[+-]-?\d+)$")


def mover_geometria(geometria: str, origen: tuple[int, int]) -> str:
    """«800x600+300+200» → la misma posición dentro del monitor secundario. Sin posición o fuera de la
    pantalla (negativa, como «+-4000+-4000»), igual."""
    coincidencia = _POSICION.match(geometria or "")
    if not coincidencia:
        return geometria
    x, y = int(coincidencia["x"].replace("+", "", 1)), int(coincidencia["y"].replace("+", "", 1))
    if x < 0 or y < 0:
        return geometria
    return f"{coincidencia['tam'] or ''}+{origen[0] + x}+{origen[1] + y}"


def instalar(origen: tuple[int, int]) -> None:
    geometria_original = tkinter.Wm.wm_geometry

    def wm_geometry(self, newGeometry=None):
        if newGeometry is None:
            return geometria_original(self)
        return geometria_original(self, mover_geometria(newGeometry, origen))

    tkinter.Wm.wm_geometry = tkinter.Wm.geometry = wm_geometry
    for clase in (tkinter.Tk, tkinter.Toplevel):
        inicio = clase.__init__

        def __init__(self, *args, _inicio=inicio, **kwargs):
            _inicio(self, *args, **kwargs)
            try:
                geometria_original(self, f"+{origen[0] + 40}+{origen[1] + 40}")
            except tkinter.TclError:
                pass

        clase.__init__ = __init__


def main() -> int:
    origen = monitor_secundario()
    if origen is not None:
        instalar(origen)
    os.chdir(RAIZ)
    sys.path[:0] = [str(RAIZ / "tests"), str(RAIZ)]
    programa = unittest.main(module=None, argv=[sys.argv[0], "discover", "-s", "tests", *sys.argv[1:]], exit=False)
    return 0 if programa.result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
