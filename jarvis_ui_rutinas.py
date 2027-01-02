"""RUTINAS en tarjetas (2027-01-02, pedido del usuario: «A más D» del lienzo «Rutinas de Jarvis: cinco diseños», sin sacar el orbe
ni la respuesta de Jarvis: la barra lateral queda a la vista).

La lista, acá: una tarjeta por rutina, en dos grupos (las que se piden con una frase y las que se activan solas), cada una con su
interruptor, y arriba la rutina sugerida. Al tocar una tarjeta se abre su ficha (``jarvis_ui_rutinas_ficha``), donde se cambia todo ahí
mismo; en una ventana ancha, al lado de la lista. Lo que dice cada rutina sale de ``jarvis_rutinas_textos``.

Hilo de Tk, con consultas SQLite locales.
"""

from __future__ import annotations

import logging
import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass, field

import jarvis_costumbres
import jarvis_routines
import jarvis_rutinas_textos as textos
import jarvis_ui_kit
from jarvis_tool_registry import ToolError
from jarvis_ui_ajustes_paginas import ESCALA_LEGIBLE, Piezas
from jarvis_ui_ajustes_tarjetas import ALTO_C, BORDE, FONDO, HIELO, LINEA, TENUE, TINTA
from jarvis_ui_inicio_base import ANCHO_MAXIMO
from jarvis_ui_rutinas_ficha import Ficha

VERDE, ROJO = "#7FD6A8", "#FF9C8F"
ANCHO_BASE, ALTO_BASE = 700, 1010  # la sección, sin la barra lateral, en la ventana en la que se diseñó
ANCHA = 1150  # desde acá, la ficha va al lado de la lista
M = 18


@dataclass
class Accion:
    """La acción que se está completando. ``indice``: la que se cambia; None: una nueva."""

    indice: int | None
    herramienta: str
    valores: dict = field(default_factory=dict)
    error: str = ""


@dataclass
class Estado:
    rutinas: tuple = ()
    sugerencias: tuple = ()
    error_lectura: str = ""
    buscar: str = ""
    nueva: int | None = None  # la recién creada, marcada un momento
    # La ficha
    borrador: textos.Borrador | None = None
    cuando: bool = False  # eligiendo cuándo
    agregando: bool = False
    categoria: str = ""
    buscar_accion: str = ""
    accion: Accion | None = None
    borrar: bool = False
    salir: Callable | None = None  # lo que se iba a hacer cuando se preguntó por los cambios sin guardar
    error: str = ""
    aviso: str = ""


class Rutinas(Ficha, Piezas):
    def _preparar(self) -> None:
        self.m = Estado()
        self.registry = self.app.tool_registry
        self._original = None
        self._lugares: dict[str, tuple[float, float]] = {}
        self._entradas: dict[str, tuple[tk.StringVar, tk.Entry, tk.Label]] = {}
        self._callado = False
        self._reloj = None
        self.lienzo.bind("<Escape>", lambda _e: (self._escape(), "break")[-1])

    # --- Lo que le avisa el resto de Jarvis ------------------------------------------------------------------

    def refrescar(self) -> None:
        if not self.retirada and self.lienzo.winfo_exists() and self._dibujado is None:
            self.dibujar_todo()

    def _cambiar(self, **cambios) -> None:
        for clave, valor in cambios.items():
            setattr(self.m, clave, valor)
        self._dibujado = None
        self.refrescar()

    def leer(self) -> None:
        """Las rutinas y las sugerencias, de nuevo. La ficha con cambios sin guardar queda como está."""
        m = self.m
        m.error_lectura = ""
        try:
            m.rutinas = tuple(jarvis_routines.listar_automatizaciones())
        except Exception as error:
            logging.exception("No se pudieron cargar las rutinas.")
            m.rutinas, m.error_lectura = (), str(error)
        try:
            m.sugerencias = tuple(jarvis_costumbres.sugerencias(self.registry))
        except Exception:
            logging.exception("No se pudieron buscar rutinas para sugerir.")
            m.sugerencias = ()
        if m.borrador is not None and m.borrador.identifier is not None and not m.error_lectura:
            guardada = self._guardada()
            if guardada is None:  # la borraron desde otro lado
                self._soltar_ficha()
            elif not self.sucia:
                self._original = textos.Borrador.de(guardada)
                m.borrador = self._original.copia()
        self._cambiar()

    def rehacer(self) -> None:
        """Cambió la escala del monitor."""
        self.e = jarvis_ui_kit.escala(self.lienzo)
        self._cambiar()

    def _guardada(self):
        b = self.m.borrador
        return next((r for r in self.m.rutinas if b is not None and r.identifier == b.identifier), None)

    # --- Medidas -----------------------------------------------------------------------------------------

    def _medidas(self, ancho, alto):
        s = min(ancho / ANCHO_BASE, alto / ALTO_BASE)
        if s < ESCALA_LEGIBLE * self.e:  # chica: se lee bien y se desplaza
            s = max(0.2, min(ancho / ANCHO_BASE, ESCALA_LEGIBLE * self.e))
        return s, min(ANCHO_MAXIMO, max(ANCHO_BASE, ancho / s)), alto / s

    @property
    def ancha(self) -> bool:
        return self.W >= ANCHA

    # --- Campos de texto ----------------------------------------------------------------------------------

    def _entrada(self, clave: str) -> tuple[tk.StringVar, tk.Entry, tk.Label]:
        if clave not in self._entradas:
            var = tk.StringVar(master=self.lienzo)
            campo = self._campo(lambda: self._enter(clave))
            campo.configure(textvariable=var)
            campo.bind("<Escape>", lambda _e: (self.lienzo.focus_set(), self._escape(), "break")[-1])
            pista = tk.Label(campo, bg=FONDO, fg=TENUE, bd=0, padx=0, pady=0, anchor="w", cursor="xterm")
            pista.__dict__["_jarvis_sin_escalar"] = True
            pista.bind("<Button-1>", lambda _e: campo.focus_set())
            self._entradas[clave] = (var, campo, pista)
            var.trace_add("write", lambda *_a: None if self._callado else self._escribio(clave, var.get()))
        return self._entradas[clave]

    def _en_campo(self, clave: str, valor: str, x, cy, w, tam: float = 16, pista: str = "", fondo: str = FONDO) -> None:
        """El campo ``clave`` con lo que dice el estado; lo que se escribe llega a ``_escribio``."""
        if self._mudo:
            return
        var, campo, cartel = self._entrada(clave)
        if var.get() != valor:
            self._callado = True
            try:
                var.set(valor)
            finally:
                self._callado = False
        campo.configure(bg=fondo)
        cartel.configure(text=pista, bg=fondo, font=self.letra(tam))
        if valor or not pista:
            cartel.place_forget()
        else:
            cartel.place(x=1, rely=0.5, anchor="w")
        self._poner(campo, clave, x, cy, w, tam)

    def _caja_texto(self, clave: str, valor: str, x, y, w, pista: str = "") -> float:
        self.r(x, y, w, 44, FONDO, BORDE)
        self._en_campo(clave, valor, x + 12, y + 22, w - 24, pista=pista)
        return y + 44

    def _escribio(self, clave: str, valor: str) -> None:
        if clave == "buscar":
            self.lienzo.yview_moveto(0)
            self._cambiar(buscar=valor)
        else:
            self._escribio_ficha(clave, valor)

    def _enter(self, clave: str) -> None:
        if clave == "buscar":
            encontradas = self._visibles()
            if len(encontradas) == 1:
                self.abrir(encontradas[0].identifier)
        else:
            self._enter_ficha(clave)

    def _escape(self) -> None:
        if self.m.borrador is None:
            if self.m.buscar:
                self._cambiar(buscar="")
        else:
            self._escape_ficha()

    # --- Acciones ----------------------------------------------------------------------------------------

    def _visibles(self) -> list:
        buscado = self.m.buscar.strip()
        return [r for r in self.m.rutinas if not buscado or textos.coincide(r, buscado, self.registry)]

    def _alternar(self, rutina) -> None:
        jarvis_routines.cambiar_estado_rutina(rutina.identifier, not rutina.active)
        self.leer()

    def _crear_sugerida(self, sugerencia) -> None:
        try:
            nombre = jarvis_costumbres.crear(sugerencia, self.registry)
        except (ValueError, ToolError) as error:
            self._cambiar(error=f"No pude crearla: {error}")
            return
        self.leer()
        self._marcar(next((r.identifier for r in self.m.rutinas if r.name == nombre), None))

    def _responder_sugerida(self, sugerencia, respuesta: str) -> None:
        jarvis_costumbres.responder(sugerencia, respuesta)
        self.leer()

    def _marcar(self, identifier: int | None) -> None:
        """La recién creada, con borde un momento y a la vista."""
        if self._reloj is not None:
            self.lienzo.after_cancel(self._reloj)
        self._cambiar(nueva=identifier, buscar="", error="")
        self._hasta(f"rutina {identifier}")
        self._reloj = self.lienzo.after(2500, self._sin_marca)

    def _sin_marca(self) -> None:
        self._reloj = None
        self._cambiar(nueva=None)

    # --- Dibujo ------------------------------------------------------------------------------------------

    def dibujar(self, m: Estado) -> None:
        W = self.W
        self._lugares = {}
        if m.borrador is not None and m.borrador.identifier is None:
            abajo = self._dibujar_nueva(M, W - 2 * M)
        elif m.borrador is not None and not self.ancha:
            abajo = self._dibujar_ficha_sola(M, W - 2 * M)
        else:
            self._cabecera(W)
            if self.ancha:
                lado = min(600, (W - 2 * M) * 0.36)
                x2 = W - M - lado
                abajo = self._dibujar_lista(M, 72, W - 2 * M - lado - 12)
                pintar = self._t_ficha if m.borrador is not None else self._t_frases
                abajo = max(abajo, self._caja(pintar, x2, 72, lado))
            else:
                abajo = self._caja(self._t_frases, M, self._dibujar_lista(M, 72, W - 2 * M) + 10, W - 2 * M)
        self.H = max(self.H, abajo + 14)

    def _cabecera(self, W: float) -> None:
        bw = self._medida("Nueva rutina", "mas")
        self.t(M, 40, "Rutinas", 26, HIELO, b=True)
        self._boton("nueva", W - M - bw, 18, bw, "Nueva rutina", self.crear, "mas", True)
        cw = min(300, W - 2 * M - bw - 190)
        cx = W - M - bw - 10 - cw
        self.r(cx, 18, cw, 44, FONDO, BORDE)
        self.icono("lupa", cx + 24, 40, 19, TENUE)
        self._en_campo("buscar", self.m.buscar, cx + 44, 40, cw - 58, pista="Buscar una rutina")

    def _dibujar_lista(self, x, y, w) -> float:
        m = self.m
        if m.error_lectura or (m.error and m.borrador is None):
            y = self._p(x, y + 4, w, f"No pude cargar las rutinas: {m.error_lectura}" if m.error_lectura else m.error, ROJO) + 12
        if m.sugerencias:
            y = self._sugerida(m.sugerencias[0], x, y, w) + 10
        if not m.rutinas:
            if m.error_lectura:
                return y
            return self._caja(self._t_vacia, x, y, w)
        visibles = self._visibles()
        if not visibles:
            return self._p(x, y + 8, w, "Ninguna rutina coincide. Podés buscar por el nombre, lo que hace, «sola» o «pausada».") + 8
        de_frase = [r for r in visibles if textos.de_frase(r)]
        solas = [r for r in visibles if not textos.de_frase(r)]
        for titulo, dato, grupo in (("Cuando se lo decís", "Se hacen apenas las decís", de_frase), ("Se activan solas", "Por algo que pasa o por la hora", solas)):
            if grupo:
                y = self._caja(lambda gx, gy, gw, t=titulo, d=dato, g=grupo: self._t_grupo(t, d, g, gx, gy, gw), x, y, w) + 10
        return y - 10

    def _t_vacia(self, x, y, w) -> float:
        y = self._titulo(x, y, w, "Todavía no hay rutinas", "rutinas")
        return self._p(x, y, w, "Una rutina hace varias cosas juntas cuando decís una frase, a una hora o cuando pasa algo. Tocá «Nueva rutina» o pedísela a Jarvis.")

    def _t_frases(self, x, y, w) -> float:
        y = self._titulo(x, y, w, "También podés decírselo", "mic")
        for frase in textos.FRASES:
            self.l(x, y, x + w, y, color=LINEA)
            y = self._p(x, y + 9, w, f"«{frase}»", HIELO, 3) + 9
        return y

    def _sugerida(self, sugerencia, x, y, w) -> float:
        """La costumbre más clara; al contestarla aparece la siguiente. Borde punteado: todavía no es una rutina."""
        cuantas = len(self.m.sugerencias)
        botones = (("sugerida crear", "Crearla", lambda: self._crear_sugerida(sugerencia), "mas", False, True),
                   ("sugerida ahora no", "Ahora no", lambda: self._responder_sugerida(sugerencia, "ahora_no"), "", False, True),
                   ("sugerida nunca", "Nunca", lambda: self._responder_sugerida(sugerencia, "nunca"), "", False, True))
        ancho_botones = sum(self._medida(b[1], b[3]) for b in botones) + 16
        al_lado = w - 32 - ancho_botones - 16 >= 260
        tw = w - 32 - (ancho_botones + 16 if al_lado else 0)
        motivo = f"{sugerencia.motivo}." + (f" Es la primera de {cuantas}." if cuantas > 1 else "")
        renglones, abajo = self.renglones(sugerencia.texto, tw, 3, 17, negrita=True), self.renglones(motivo, tw, 3, 15)
        h = 24 + 23 * len(renglones) + 21 * len(abajo)
        alto = max(h, 68) if al_lado else h + 54
        for puntos in ((x, y, x + w, y), (x + w, y, x + w, y + alto), (x + w, y + alto, x, y + alto), (x, y + alto, x, y)):
            self.l(*puntos, color=HIELO, punteada=(4, 3))
        ty = y + (alto - h) / 2 + 12 if al_lado else y + 12
        for linea in renglones:
            self.t(x + 16, ty + 11, linea, 17, b=True)
            ty += 23
        for linea in abajo:
            self.t(x + 16, ty + 10, linea, 15, TENUE)
            ty += 21
        if al_lado:
            self._botones(x + w - 16 - ancho_botones, y + alto / 2 - 22, ancho_botones + 1, botones)
        else:
            self._botones(x + 16, ty + 10, w - 32, botones)
        return y + alto

    def _t_grupo(self, titulo: str, dato: str, grupo: list, x, y, w) -> float:
        self.t(x + w, y + 22, dato, 15, TENUE, ancla="e")
        y = self._titulo(x, y, w, titulo, libre=self.medir(dato, 15) + 12)
        columnas = max(1, min(4, int((w + 8) // 305)))
        cw = (w - 8 * (columnas - 1)) / columnas
        for i in range(0, len(grupo), columnas):
            fila = grupo[i:i + columnas]
            alto = max(82, *(self._tarjeta(r, 0, 0, cw, 0) for r in fila))
            for j, r in enumerate(fila):
                if not self._mudo:
                    self._tarjeta(r, x + j * (cw + 8), y, cw, alto)
            y += alto + 8
        return y - 8

    def _tarjeta(self, r, x, y, w, alto) -> float:
        """De ``alto``; con 0, no dibuja: devuelve cuánto necesita."""
        nombre_ancho = w - 48 - 78
        nombre = [r.name] if self.medir(r.name, 17, negrita=True) <= nombre_ancho else self.renglones(r.name, nombre_ancho, 3, 15, negrita=True)
        cuando = self.renglones(textos.cuando_corto(r), nombre_ancho, 3, 15)
        h = 20 * len(nombre) + 19 * len(cuando) + 24
        if not alto:
            return h + 18
        m, aca = self.m, self.m.borrador is not None and self.m.borrador.identifier == r.identifier
        marcada = aca or m.nueva == r.identifier
        self._lugares[f"rutina {r.identifier}"] = (y, alto)
        self.r(x, y, w, alto, ALTO_C if aca else FONDO, HIELO if marcada else LINEA, 2 if marcada else 1)
        self.zona(f"rutina {r.identifier}", x, y, w, alto, lambda: self.abrir(r.identifier))
        color = HIELO if r.active else TENUE
        self.icono(textos.icono_cuando(r.trigger), x + 24, y + alto / 2, 24, color)
        ty = y + (alto - h) / 2
        for linea in nombre:
            self.t(x + 48, ty + 10, linea, 17 if len(nombre) == 1 and self.medir(r.name, 17, negrita=True) <= nombre_ancho else 15,
                   TINTA if r.active else TENUE, b=True)
            ty += 20
        for linea in cuando:
            self.t(x + 48, ty + 9, linea, 15, TENUE)
            ty += 19
        if not r.steps:
            self.t(x + 48, ty + 13, "Sin acciones: tocala para arreglarla", 14, ROJO, ancho=nombre_ancho)
        entran = max(1, int(nombre_ancho // 23))
        pasos = r.steps if len(r.steps) <= entran else r.steps[:entran - 1]
        for i, paso in enumerate(pasos):
            self.icono(textos.icono_paso(paso.tool), x + 57 + i * 23, ty + 14, 17, color)
        if len(pasos) < len(r.steps):
            self.t(x + 48 + len(pasos) * 23, ty + 14, f"+{len(r.steps) - len(pasos)}", 15, color)
        como = textos.como(r, self.registry)
        cy = y + alto / 2 - (11 if como else 0)
        self._interruptor(x + w - 14, cy, r.active)
        self.zona(f"llave {r.identifier}", x + w - 74, cy - 21, 72, 42, lambda: self._alternar(r))
        if como:
            self.t(x + w - 40, cy + 30, como, 14, VERDE if como == "Sola" else TENUE if not r.active else TINTA, ancla="center", ancho=74)
        return alto


def construir(app, page: tk.Frame) -> Rutinas:
    page.configure(bg=FONDO)
    cuerpo = tk.Frame(page, bg=FONDO)
    cuerpo.pack(fill="both", expand=True)
    cuerpo.jarvis_tema_propio = True  # al cambiar el tema de Jarvis no se le tocan los colores
    vista = Rutinas(app, cuerpo)
    vista.leer()
    return vista


__all__ = ["Accion", "Estado", "Rutinas", "construir"]
