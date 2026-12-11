"""«Reiniciá Claude» (2026-12-04, pedido del usuario): usa la opción «Reiniciar Claude» del menú del ícono de
la app de escritorio de Claude en la bandeja, que el usuario prefiere a cerrarla y abrirla (cuando se cuelga).

Sin mover el mouse, con UI Automation: abre los íconos ocultos de la barra (si hace falta), pone el foco en
el ícono « Claude», abre su menú con la tecla de menú contextual y pulsa «Reiniciar Claude» (Invoke). La
bandeja queda como estaba. Mandarle a Electron el mensaje del clic derecho a mano no abre el menú (probado).
Si Claude no está abierto, lo abre.
"""

from __future__ import annotations

import logging
import re
import subprocess
import time
import unicodedata
from collections.abc import Callable

APP_CLAUDE = r"shell:AppsFolder\Claude_pzs8sxrjxfjjc!Claude"
OPCION = "Reiniciar Claude"
CLASE_DESBORDE = "TopLevelWindowForOverflowXamlIsland"


def _normal(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", (texto or "").casefold())
    return " ".join("".join(c for c in texto if not unicodedata.combining(c)).split())


# 2026-12-04: Whisper no conoce «Claude Code» y lo escribe como le suena: «Reiniciar Cloud Decode»,
# «Reinisia Claude Kode», «Reynísia Klaut Kodi» (las tres fueron a la IA, que cerró un programa).
# «Reanisia Claude» (2026-12-10, la IA tocó una ventana).
_REINICIA = r"(?:re[iy]ni[cs]i\w*|reani[cs]i\w*|reset\w*|refresc\w*)"
# «Reinicia Claudia» (2026-12-04, la IA cerró y abrió Claude en 25 s).
_CLAUDE = r"(?:claude?|claud[eioy]?|cloud[iy]?|clod|klau[dt]\w*|clau|claudio|claudia)"
_CODE = r"(?:\s*(?:de\s*)?(?:code|kode|kodi|codi|cod|coud|cood))?"
_FRASE = re.compile(
    r"^(?:(?:jarvis|oye jarvis|por favor)\s+)?" + _REINICIA + r"\s+(?:a\s+)?(?:la\s+app\s+de\s+)?" + _CLAUDE + _CODE
    + r"(?:\s+por\s+favor)?$"
    r"|^" + _CLAUDE + _CODE + r"\s+se\s+(?:colgo|trabo|tildo|congelo)(?:\s+reinicialo)?$")


def detectar(texto: str) -> tuple[str, dict] | None:
    consulta = re.sub(r"[^\w\s]", " ", _normal(texto))
    consulta = " ".join(consulta.split())
    if _FRASE.fullmatch(consulta):
        return "restart_claude", {}
    return None


def claude_abierto() -> bool:
    import psutil

    return any((p.info.get("name") or "").lower() == "claude.exe" for p in psutil.process_iter(["name"]))


def reiniciar(*, abierto: Callable[[], bool] = claude_abierto, por_menu: Callable[[], None] | None = None,
              abrir: Callable[[], None] | None = None) -> str:
    if not abierto():
        (abrir or _abrir_claude)()
        logging.info("Claude no estaba abierto: lo abrí.")
        return "Claude no estaba abierto, así que lo abrí."
    (por_menu or _reiniciar_por_menu)()
    logging.info("Claude reiniciado desde el menú de la bandeja.")
    return "Listo: reinicié Claude con «Reiniciar Claude» del menú de la bandeja."


def _abrir_claude() -> None:
    subprocess.Popen(["explorer.exe", APP_CLAUDE], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _visible(control) -> bool:
    import ctypes

    try:
        return bool(ctypes.windll.user32.IsWindowVisible(control.NativeWindowHandle))
    except Exception:
        return False


def _reiniciar_por_menu() -> None:
    import uiautomation as auto

    with auto.UIAutomationInitializerInThread():
        barra = auto.PaneControl(searchDepth=1, ClassName="Shell_TrayWnd")
        if not barra.Exists(2, 0.2):
            raise RuntimeError("No encontré la barra de tareas.")
        desborde = auto.Control(searchDepth=1, ClassName=CLASE_DESBORDE)
        estaba_abierto = desborde.Exists(0.3, 0.1) and _visible(desborde)
        abri = False
        try:
            icono = _icono_claude(auto, barra)  # puede estar a la vista en la barra
            if icono is None:
                if not estaba_abierto:
                    boton = barra.ButtonControl(searchDepth=4, Name="Mostrar iconos ocultos")
                    if not boton.Exists(1, 0.2):
                        raise RuntimeError("No encontré el botón de los íconos ocultos de la barra.")
                    boton.GetInvokePattern().Invoke()
                    abri = True
                    time.sleep(0.6)
                desborde = auto.Control(searchDepth=1, ClassName=CLASE_DESBORDE)
                if desborde.Exists(2, 0.2):
                    icono = _icono_claude(auto, desborde)
            if icono is None:
                raise RuntimeError("No encontré el ícono de Claude en la bandeja (¿está abierto?).")
            icono.SetFocus()
            time.sleep(0.3)
            auto.SendKeys("{Apps}")
            opcion = auto.MenuItemControl(searchDepth=8, Name=OPCION)
            if not opcion.Exists(4, 0.25):
                auto.SendKeys("{Esc}")
                raise RuntimeError("Se abrió el menú de Claude pero no tiene «Reiniciar Claude».")
            opcion.GetInvokePattern().Invoke()
        finally:
            if abri:
                desborde = auto.Control(searchDepth=1, ClassName=CLASE_DESBORDE)
                if desborde.Exists(0.3, 0.1) and _visible(desborde):
                    boton = barra.ButtonControl(searchDepth=4, Name="Mostrar iconos ocultos")
                    if boton.Exists(0.5, 0.1):
                        boton.GetInvokePattern().Invoke()


def _icono_claude(auto, raiz):
    for control, _profundidad in auto.WalkControl(raiz, maxDepth=6):
        if control.ControlTypeName == "ButtonControl" and control.AutomationId == "NotifyItemIcon" \
                and _normal(control.Name).strip() == "claude":
            return control
    return None
