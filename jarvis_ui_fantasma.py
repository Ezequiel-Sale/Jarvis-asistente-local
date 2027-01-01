"""El texto gris que completa lo que se escribe (2026-12-31): en el chat (``tk.Text``) y en la barra de tareas (``tk.Entry``).

Es un cartel apoyado después del cursor, no texto del campo: Enter manda solo lo escrito, y quien lea el campo no se entera.
**Tab** (o la flecha → al final) lo escribe de verdad; Esc, en el chat, lo saca hasta la próxima letra.
"""

from __future__ import annotations

import logging
import tkinter as tk
from collections.abc import Callable
from tkinter import font as tkfont

MINIMO_PX = 24  # con menos lugar no se lee: no se muestra (y Tab no escribe lo que no se vio)


class Fantasma:
    def __init__(self, campo: tk.Text | tk.Entry, adivinar: Callable[[str], str], color: Callable[[], str], *,
                 activo: Callable[[], bool] = lambda: True, al_entrar: Callable[[], None] | None = None) -> None:
        self.campo, self.adivinar, self.color, self.activo = campo, adivinar, color, activo
        self.falta = ""
        self._descartado: str | None = None
        self._pendiente: str | None = None
        self._es_text = isinstance(campo, tk.Text)
        self.cartel = tk.Label(campo, bd=0, padx=0, pady=0, highlightthickness=0, anchor="w", cursor="xterm", takefocus=0)
        self.cartel.__dict__["_jarvis_sin_escalar"] = True  # lleva la letra del campo
        self.cartel.bind("<Button-1>", lambda _e: campo.focus_set())
        if self._es_text:
            campo.bind("<<Modified>>", self._modificado, add="+")
            campo.bind("<Escape>", self._descartar, add="+")
        else:
            self._variable = tk.StringVar(master=campo, value=campo.get())
            campo.configure(textvariable=self._variable)
            self._variable.trace_add("write", lambda *_a: self._programar())
        for evento in ("<KeyRelease>", "<ButtonRelease-1>", "<Configure>"):
            campo.bind(evento, lambda _e: self._programar(), add="+")
        campo.bind("<FocusIn>", lambda _e: (al_entrar and al_entrar(), self._programar()), add="+")
        campo.bind("<FocusOut>", lambda _e: self.ocultar(), add="+")
        campo.bind("<Tab>", self._tab)
        campo.bind("<Right>", self._derecha, add="+")

    # --- Teclas ------------------------------------------------------------------------------------------

    def _tab(self, _evento=None) -> str:
        self.aceptar()
        return "break"  # sin nada para completar no hace nada: un tabulador en una orden no sirve

    def _derecha(self, _evento=None) -> str | None:
        return "break" if self.aceptar() else None

    def _descartar(self, _evento=None) -> str | None:
        if not self.falta:
            return None
        self._descartado = self._texto()
        self.ocultar()
        return "break"

    def _modificado(self, _evento=None) -> None:
        if self.campo.edit_modified():
            self.campo.edit_modified(False)  # si no, no vuelve a avisar
            self._programar()

    def aceptar(self) -> bool:
        """Escribe lo que falta, si se estaba mostrando."""
        falta = self.falta
        if not falta or not self._al_final():
            return False
        self.ocultar()
        self.campo.insert("end-1c" if self._es_text else "end", falta)
        if self._es_text:
            self.campo.mark_set("insert", "end-1c")
            self.campo.see("insert")
        else:
            self.campo.icursor("end")
            self.campo.xview_moveto(1.0)
        return True

    # --- Lo que se ve ------------------------------------------------------------------------------------

    def _texto(self) -> str:
        return self.campo.get("1.0", "end-1c") if self._es_text else self.campo.get()

    def _al_final(self) -> bool:
        if self._es_text:
            return self.campo.compare("insert", "==", "end-1c") and not self.campo.tag_ranges("sel")
        return self.campo.index("insert") == len(self.campo.get()) and not self.campo.selection_present()

    def _programar(self) -> None:
        """Después de que Tk termine de escribir la letra (y una sola vez aunque avisen varios eventos)."""
        if self._pendiente is None:
            self._pendiente = self.campo.after_idle(self.actualizar)

    def ocultar(self) -> None:
        self.falta = ""
        self.cartel.place_forget()

    def actualizar(self) -> None:
        self._pendiente = None
        try:
            if not self.campo.winfo_exists():
                return
            texto = self._texto()
            falta = ""
            if texto and texto != self._descartado and self.activo() and str(self.campo.cget("state")) == "normal" \
                    and self.campo.focus_get() is self.campo and self._al_final():
                falta = self.adivinar(texto)
            if texto != self._descartado:
                self._descartado = None
            if not isinstance(falta, str) or not falta or not self._mostrar(texto, falta):
                self.ocultar()
        except tk.TclError:  # se cerró en el medio
            pass
        except Exception:
            logging.exception("Autocompletar: no pude mostrar la sugerencia.")
            self.ocultar()

    def _mostrar(self, texto: str, falta: str) -> bool:
        c = self.campo
        letra = tkfont.Font(root=c, font=c.cget("font"))
        borde = int(str(c.cget("padx"))) if self._es_text else 0
        if self._es_text:
            caja = c.bbox("end-1c")
            if caja is None:  # el final no está a la vista
                return False
            x, y, _w, h = caja
        else:  # ``Entry.bbox`` da (0, 0, 0, 0): se mide desde la primera letra a la vista
            margen = int(str(c.cget("bd"))) + int(str(c.cget("highlightthickness")))
            h = letra.metrics("linespace")
            x, y = margen + letra.measure(texto[c.index("@0"):]), max(0, (c.winfo_height() - h) // 2)
        x += 1  # el cursor
        lugar = c.winfo_width() - borde - x
        if self._es_text and letra.measure(falta) > lugar < 120 and y + 2 * h <= c.winfo_height():
            x, y, lugar, falta_vista = borde, y + h, c.winfo_width() - 2 * borde, falta.lstrip()  # al renglón de abajo
        else:
            falta_vista = falta
        if lugar < MINIMO_PX:
            return False
        if letra.measure(falta_vista) > lugar:
            while falta_vista and letra.measure(falta_vista + "…") > lugar:
                falta_vista = falta_vista[:-1]
            if not falta_vista.strip():
                return False
            falta_vista += "…"
        self.falta = falta
        self.cartel.configure(text=falta_vista, font=c.cget("font"), fg=self.color(), bg=c.cget("bg"))
        self.cartel.place(x=x, y=y, height=h, bordermode="outside")  # si no, Tk le suma los márgenes del campo
        self.cartel.lift()
        return True
