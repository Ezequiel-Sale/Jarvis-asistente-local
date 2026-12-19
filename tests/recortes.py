"""Qué queda cortado u oculto en una ventana de Tk (2026-12-18, pedido del usuario: que nada se salga al cambiar el
tamaño ni al agregar algo nuevo). Lo usan los tests de ``test_responsive.py``."""

from __future__ import annotations

import tkinter as tk

MARGEN = 2  # px de redondeo


def _se_desplaza(widget: tk.Misc, opcion: str) -> bool:
    try:
        return bool(str(widget.cget(opcion)))
    except tk.TclError:
        return False


def _nombre(widget: tk.Misc) -> str:
    texto = ""
    try:
        texto = str(widget.cget("text")).replace("\n", " ")[:40]
    except tk.TclError:
        pass
    return f"{widget.winfo_class()} «{texto}» {str(widget)[-46:]}"


def recortes(raiz: tk.Misc) -> list[str]:
    """Los widgets de ``raiz`` (que se tienen que ver) ocultos por falta de lugar, salidos de su contenedor o con el
    texto cortado. Lo que se puede alcanzar con una barra de desplazamiento no cuenta."""
    encontrados: list[str] = []

    def revisar(padre: tk.Misc, caja: tuple[float, float, float, float]) -> None:
        izq, arr, der, aba = caja
        for hijo in padre.winfo_children():
            if isinstance(hijo, (tk.Toplevel, tk.Menu)) or getattr(hijo, "jarvis_puede_ocultarse", False):
                continue
            manejo = hijo.winfo_manager()
            if not manejo:
                continue
            if not hijo.winfo_ismapped():
                if manejo in ("pack", "grid") and hijo.winfo_reqwidth() > 1:
                    encontrados.append(f"oculto: {_nombre(hijo)}")
                continue
            x, y, w, h = hijo.winfo_rootx(), hijo.winfo_rooty(), hijo.winfo_width(), hijo.winfo_height()
            if manejo == "place":
                revisar(hijo, (x, y, x + w, y + h))
                continue
            if x < izq - MARGEN or x + w > der + MARGEN:
                encontrados.append(f"sale {round(max(izq - x, x + w - der))} px a lo ancho: {_nombre(hijo)}")
                continue
            if y < arr - MARGEN or y + h > aba + MARGEN:
                encontrados.append(f"sale {round(max(arr - y, y + h - aba))} px a lo alto: {_nombre(hijo)}")
                continue
            clase = hijo.winfo_class()
            if clase in ("Label", "Button", "Menubutton", "TButton", "TLabel", "Checkbutton", "Radiobutton"):
                if not str(hijo.cget("text")) and not str(hijo.cget("image")):
                    continue  # vacía: no hay nada que se pierda
                falta_ancho, falta_alto = hijo.winfo_reqwidth() - w, hijo.winfo_reqheight() - h
                if falta_ancho > MARGEN and not getattr(hijo, "jarvis_abrevia", False):
                    encontrados.append(f"cortado {falta_ancho} px a lo ancho: {_nombre(hijo)}")
                elif falta_alto > MARGEN:
                    encontrados.append(f"cortado {falta_alto} px a lo alto: {_nombre(hijo)}")
            nueva = [x, y, x + w, y + h]
            if clase == "Canvas":  # lo de adentro se alcanza con su barra
                if _se_desplaza(hijo, "xscrollcommand"):
                    nueva[0], nueva[2] = -1e9, 1e9
                if _se_desplaza(hijo, "yscrollcommand"):
                    nueva[1], nueva[3] = -1e9, 1e9
            revisar(hijo, tuple(nueva))

    caja = (raiz.winfo_rootx(), raiz.winfo_rooty(), raiz.winfo_rootx() + raiz.winfo_width(),
            raiz.winfo_rooty() + raiz.winfo_height())
    revisar(raiz, caja)
    return encontrados
