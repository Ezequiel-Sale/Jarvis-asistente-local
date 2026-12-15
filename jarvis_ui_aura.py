"""Sección AURA (2026-12-15, pedido del usuario): todo lo de los aparatos de la casa en un solo lugar.

En la barra lateral hay un único botón «✦ AURA» (antes eran TELE, CÁMARAS y SONIDO por separado) y, arriba de
la sección, pestañas: LUCES (``jarvis_ui_luces``), TELE (``jarvis_ui_tele``), CÁMARAS (``jarvis_ui_camaras``) y
SONIDO (``jarvis_ui_sonido``). Cada pestaña sigue siendo su propia página (``_pages``): así la navegación por voz
(«ve a las cámaras»), el rearmado por DPI y los eventos de cada una no cambian. El botón de AURA abre la última
pestaña que se vio.
"""

from __future__ import annotations

import tkinter as tk

import jarvis_theme as t

PESTANAS = (("luces", "LUCES"), ("tele", "TELE"), ("camaras", "CÁMARAS"), ("sonido", "SONIDO"))
PAGINAS = frozenset(clave for clave, _ in PESTANAS)


def boton_de(pagina: str) -> str:
    """El botón de la barra lateral que se marca con esa página."""
    return "aura" if pagina in PAGINAS else pagina


class Barra(tk.Frame):
    def __init__(self, padre: tk.Misc, app) -> None:
        super().__init__(padre, bg=t.BG)
        self.app = app
        self.botones: dict[str, tk.Label] = {}
        self.rayas: dict[str, tk.Frame] = {}
        for clave, texto in PESTANAS:
            celda = tk.Frame(self, bg=t.BG)
            celda.pack(side="left", padx=(0, 4))
            boton = tk.Label(celda, text=texto, bg=t.BG, fg=t.MUTED, font=("Consolas", 10, "bold"), padx=14, pady=7,
                             cursor="hand2")
            boton.pack()
            raya = tk.Frame(celda, bg=t.BG, height=2)
            raya.pack(fill="x")
            for widget in (celda, boton):
                widget.bind("<Button-1>", lambda _e, c=clave: app._show_page(c))
            self.botones[clave], self.rayas[clave] = boton, raya

    def marcar(self, pagina: str) -> None:
        for clave, boton in self.botones.items():
            activo = clave == pagina
            boton.configure(fg=t.CYAN if activo else t.MUTED, bg=t.BG)
            self.rayas[clave].configure(bg=t.CYAN if activo else t.BG)


def mostrar(app, pagina: str) -> None:
    """Muestra (y marca) la barra de pestañas en las páginas de AURA; en las demás la esconde."""
    barra = app.__dict__.get("_aura_barra")
    if barra is None:
        return
    if pagina in PAGINAS:
        app._ultima_aura = pagina
        barra.marcar(pagina)
        if not barra.winfo_ismapped():
            barra.grid()
    else:
        barra.grid_remove()
