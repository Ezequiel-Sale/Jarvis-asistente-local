"""Las páginas de cada grupo de Ajustes, en tarjetas (2026-12-31, pedido del usuario: el diseño «A · Tarjetas» del lienzo
«Páginas de Ajustes: tres diseños»).

Se abren desde las tarjetas de la entrada (``jarvis_ui_ajustes_tarjetas``) y se ven igual: arriba los ocho grupos, y cada
opción en su tarjeta. Los botones de siempre (``jarvis_ui_ajustes`` y los ``_build_*_settings``) se siguen armando, pero no se
muestran: acá se lee lo que dicen y se los aprieta, así cada cosa se hace en un solo lugar.

Cada tarjeta es un método ``_t_<nombre>(x, y, w)`` que dibuja su contenido desde ``y`` y devuelve hasta dónde llegó. Se llama dos
veces: una en silencio (``_mudo``), para saber cuánto mide, y otra para dibujar. ``PAGINAS`` dice qué tarjetas van en cada fila.
"""

from __future__ import annotations

import logging
import re
import tkinter as tk
from dataclasses import dataclass, field
from tkinter import messagebox

import jarvis_theme
import jarvis_ui_ajustes as grupos
from jarvis_ui_ajustes_tarjetas import (ALTO_C, BORDE, FONDO, HIELO, LINEA, NARANJA, PANEL, PLACA, TEMAS, TENUE, TINTA, Estado,
                                        _Dock, _entrada, _texto, encendido, leer)
from jarvis_ui_inicio_base import ANCHO, ANCHO_MAXIMO, medidas

PESTANAS = (("voz", "mic", "Voz"), ("gestos", "mano", "Gestos"), ("pantallas", "tele", "Pantallas"), ("apariencia", "paleta", "Apariencia"),
            ("juego", "juegos", "Juegos"), ("conexiones", "vinculo", "Conexiones"), ("inicio", "encendido", "Arranque"), ("memoria", "documento", "Memoria"))
# Cada fila, sus tarjetas. En una ventana ancha, las filas se reparten en dos columnas.
PAGINAS = {
    "voz": (("voces",), ("respuestas", "continua"), ("activacion", "interrumpir"), ("mi_voz", "pausa"), ("palabras",)),
    "gestos": (("gestos", "tabla_gestos"), ("propios",), ("ultimos",)),
    "pantallas": (("mapa",), ("monitor", "barra_sola")),
    "apariencia": (("temas",), ("colores",), ("aviso", "campo_barra", "animaciones")),
    "juego": (("placa",), ("silencio", "cerrar"), ("camaras",)),
    "conexiones": (("celular",), ("tele", "internet")),
    "inicio": (("windows",), ("resumen_dia", "funciona")),
    "memoria": (("carpetas",), ("al_dia", "preguntas")),
}
# El título con que cada ajuste figura en el buscador (el de la página de siempre) → su tarjeta.
TARJETA_DE = {
    "Voz de Jarvis": "voces", "Respuestas habladas": "respuestas", "Palabra de activación": "activacion", "Escucha continua": "continua",
    "Interrumpir con «Hey Jarvis»": "interrumpir", "Pausar mientras otro programa graba": "pausa", "Palabras corregidas": "palabras",
    "Solo mi voz": "mi_voz", "Gestos con la mano": "gestos", "Gestos propios": "propios", "Monitores": "mapa",
    "Arreglar la barra de tareas sola": "barra_sola", "Tema": "colores", "Tema de inicio": "temas", "Aviso flotante": "aviso",
    "Campo en la barra de tareas": "campo_barra", "Animaciones": "animaciones", "Mantener el undervolt de la GPU": "placa",
    "Solo la curva de ventiladores de la GPU": "placa", "Modo juego": "silencio", "Descripciones de las cámaras (IA)": "camaras",
    "App del celular": "celular", "Búsqueda en internet": "internet", "Televisor": "tele", "Iniciar con Windows": "windows",
    "Resumen de la mañana": "resumen_dia", "Memoria de documentos (ORACLE)": "carpetas",
}
# Las tarjetas que son un interruptor: (título, qué hace, cómo se pide)
LLAVES = {
    "respuestas": ("Respuestas habladas", "Lee en voz alta lo que te contesta.", "Silenciá tu voz"),
    "continua": ("Escucha continua", "Con el micrófono abierto, todo lo que digas es una orden.", "Escuchame siempre"),
    "activacion": ("Atender a «Hey Jarvis»", "Escucha esas dos palabras en segundo plano.", "Dejá de escucharme"),
    "interrumpir": ("Interrumpirlo hablando", "Decile «Hey Jarvis»: se calla y te escucha. Solo con la salida en los auriculares.", ""),
    "barra_sola": ("Acomodar la barra sola", "Si la barra de tareas de la tele queda corrida al cambiar monitores, Jarvis baja y sube su escala.", "Arreglá el escalado"),
    "aviso": ("Aviso flotante", "Una burbuja con la respuesta, sin quitarte el foco.", ""),
    "campo_barra": ("Campo en la barra", "Para escribirle sin abrir la ventana: clic o Mayús + F9. Esc lo suelta.", ""),
    "animaciones": ("Animaciones", "Los mensajes y tarjetas aparecen con un fundido corto.", ""),
    "silencio": ("Silencio al jugar", "Los avisos quedan en el chat y te los resume al terminar. Las alarmas y los de temperatura suenan igual.", ""),
    "windows": ("Iniciar con Windows", "Al prender la PC, Jarvis arranca escondido en la bandeja.", "Desactivá el inicio con Windows"),
}
GESTOS = (("Índice", "mueve el puntero"), ("Pellizco corto", "clic"), ("Pellizco sostenido", "arrastra"), ("Pulgar en L", "clic derecho"),
          ("Dos dedos", "scroll"), ("Mano abierta quieta", "play o pausa"), ("Deslizar la mano", "atrás o adelante"),
          ("Pulgar arriba o abajo", "sí o no, o el volumen"), ("Puño", "suelta todo"))
MODOS = {"nada": ("Nada", "Jarvis no toca la placa. Tampoco la devuelve a los valores de fábrica."),
         "curva": ("Solo ventiladores", "Enfría con tu curva; el voltaje, la memoria y la energía quedan de fábrica."),
         "undervolt": ("Undervolt completo", "Tu perfil de Adrenalin. Se repone solo si se pierde; si pasa 3 veces en una hora, para y avisa.")}
CARPETAS = (("documento", "Documentos", "Textos, PDF y planillas"), ("codigo", "Proyectos", "El código y los commits"),
            ("tele", "Escritorio", "Lo que dejaste a mano"), ("bajar", "Descargas", "Lo que bajaste"))
RESUMEN = (("sol", "El clima de hoy"), ("campana_linea", "Tus avisos pendientes"), ("rutinas", "Las rutinas del día"), ("sistema", "Cómo está el equipo"))
PREGUNTAS = ("¿Dónde anoté cómo arreglé el escalado?", "Buscá en mis documentos el contrato")
ANCHO_DOS = 1500  # desde acá, las filas van en dos columnas
ESCALA_LEGIBLE = 0.85


@dataclass
class Pagina:
    """Lo que muestra la página abierta: si no cambia, no se vuelve a dibujar."""
    grupo: str = "voz"
    m: Estado = field(default_factory=Estado)
    datos: dict = field(default_factory=dict)
    monitor: int = 0
    agregando: str = ""  # la lista a la que se le está sumando un programa
    palabras: bool = False  # la lista de palabras corregidas, abierta
    resaltada: str = ""


def _lista(texto: str) -> list[str]:
    return [x.strip() for x in texto.split(",") if x.strip()]


def leer_pagina(app, grupo: str) -> dict:
    """Lo propio de cada página, además de lo que ya lee ``jarvis_ui_ajustes_tarjetas.leer``."""
    propio = app.__dict__
    if grupo == "voz":
        try:
            programas = tuple(app._pausa_programas())
        except (TypeError, AttributeError):  # vistas de prueba sin VozMixin
            programas = ()
        botones = propio.get("_voice_buttons") or {}
        return {"voz": propio.get("_voice_key"), "programas": programas, "faltan": tuple(c for c, b in botones.items() if str(b.cget("state")) == "disabled"),
                "palabras": tuple(sorted((propio.get("_correcciones_aprendidas") or {}).items()))}
    if grupo == "gestos":
        propios = tuple((clave, etiqueta.cget("text")) for clave, etiqueta in (propio.get("custom_gesture_labels") or {}).items())
        return {"propios": propios, "historial": _texto(app, "gesture_history_label"), "scroll": _texto(app, "gesture_scroll_button")}
    if grupo == "juego":
        return {"cerrar": tuple(_lista(_entrada(app, "game_close_entry"))), "desde": _entrada(app, "frigate_desde_entry"),
                "hasta": _entrada(app, "frigate_hasta_entry"), "estado": _texto(app, "frigate_horario_estado")}
    if grupo == "conexiones":
        movil = propio.get("mobile")
        return {"activa": encendido(_texto(app, "mobile_button")), "movil": _texto(app, "mobile_info"), "codigo": _texto(app, "mobile_code"),
                "vinculados": tuple(movil.vinculacion.vinculados()) if movil is not None else (),
                "puede": str(app.mobile_pair_button.cget("state")) != "disabled", "tele": _texto(app, "tv_settings_status"),
                "busqueda": _texto(app, "search_info")}
    if grupo == "inicio":
        return {"info": tuple(re.findall(r"^(\S.*?)\s{2,}(.+)$", _texto(app, "settings_info"), re.M))}
    return {"oraculo": _texto(app, "oraculo_info")} if grupo == "memoria" else {}


class Piezas(_Dock):
    """Lo que usan las vistas en tarjetas que se desplazan (las páginas de Ajustes y PROGRAMAS): la escala, dibujar en silencio para
    medir, y los botones, títulos, renglones e interruptores. El dock va aparte (``pie``): queda quieto."""

    ALERTA = NARANJA
    LETRAS = {**_Dock.LETRAS, "emoji": ("Segoe UI Emoji", "Segoe UI Symbol")}
    _mudo = False
    pie = None

    def _campo(self, al_dar_enter, justify: str = "left") -> tk.Entry:
        e = tk.Entry(self.lienzo, bg=FONDO, fg=TINTA, insertbackground=HIELO, relief="flat", bd=0, highlightthickness=0, justify=justify)
        e.__dict__["_jarvis_sin_escalar"] = True
        e.bind("<Return>", lambda _e: (al_dar_enter(), "break")[-1])
        return e

    def _medidas(self, ancho, alto):
        """La misma escala que las tarjetas de la entrada: cuenta también el dock, que va aparte y no se desplaza."""
        pie = self.pie.winfo_height() if self.pie is not None and self.pie.winfo_height() > 1 else 0
        if ancho / max(1, alto + pie) >= 1.35:  # ancha: dos columnas, con la letra más grande
            s = min(ancho / ANCHO_DOS, (alto + pie) / 740)
        else:
            s, _W, _H = medidas(ancho, alto + pie, self.e)
        if s < ESCALA_LEGIBLE * self.e:  # chica: se lee bien y se desplaza
            s = max(0.2, min(ancho / ANCHO, ESCALA_LEGIBLE * self.e))
        W = min(ANCHO_MAXIMO, max(ANCHO, ancho / s))
        if self.pie is not None and abs(round(74 * s) - pie) > 1:
            self.pie.configure(height=round(74 * s))
        return s, W, alto / s

    def _hasta(self, tarjeta: str) -> None:
        if tarjeta not in self._lugares or self.lienzo.winfo_height() < 50:
            return
        y, h = self._lugares[tarjeta]
        alto, largo = self.lienzo.winfo_height() / self.s, self.H
        if largo > alto and y + h > alto:
            self.lienzo.yview_moveto(max(0.0, min(y + h + 14 - alto, y - 14)) / largo)

    # --- Lo que se dibuja en silencio (para medir) o de verdad ------------------------------------------------

    def t(self, x, y, texto, tam, color=None, **k):
        if self._mudo:
            ancho = k.get("ancho")
            n = self.medir(texto, tam, k.get("fam", "texto"), k.get("b", False))
            return n if ancho is None else min(n, ancho)
        return super().t(x, y, texto, tam, color, **k)

    def r(self, *a, **k):
        return None if self._mudo else super().r(*a, **k)

    def l(self, *a, **k):  # noqa: E743
        return None if self._mudo else super().l(*a, **k)

    def poligono(self, *a, **k):
        return None if self._mudo else super().poligono(*a, **k)

    def figura(self, *a, **k):
        return None if self._mudo else super().figura(*a, **k)

    def icono(self, *a, **k):
        return None if self._mudo else super().icono(*a, **k)

    def zona(self, *a, **k):
        return None if self._mudo else super().zona(*a, **k)

    def _colocar(self, *a, **k):
        return None if self._mudo else super()._colocar(*a, **k)

    # --- Piezas -----------------------------------------------------------------------------------------

    def _p(self, x, y, w, texto: str, color: str = TENUE, maximo: int = 5, tam: float = 15) -> float:
        """Un párrafo desde ``y`` (el borde de arriba). Devuelve dónde termina."""
        for parte in texto.split("\n"):
            y = self.parrafo(x, y + 11, w, parte, tam, 21, color, maximo=maximo) - 11
        return y

    def _boton(self, nombre: str, x, y, w, texto: str, accion, icono: str = "", primario: bool = False, activo: bool = True, elegido: bool = False) -> None:
        fondo = NARANJA if primario else HIELO if elegido else ALTO_C
        tinta = FONDO if primario or elegido else TINTA
        if not activo:
            fondo, tinta = PANEL, TENUE
        self.r(x, y, w, 44, fondo, LINEA if fondo in (ALTO_C, PANEL) else fondo)
        tw = min(self.medir(texto, 15, negrita=primario or elegido), w - (40 if icono else 14))
        cx = x + w / 2 + (13 if icono else 0)
        if icono:
            self.icono(icono, cx - tw / 2 - 17, y + 22, 18, tinta)
        self.t(cx, y + 22, texto, 15, tinta, b=primario or elegido, ancla="center", ancho=w - (40 if icono else 14))
        if activo:
            self.zona(nombre, x, y, w, 44, accion)

    def _medida(self, texto: str, icono: str = "") -> float:
        return self.medir(texto, 15, negrita=True) + (54 if icono else 30)

    def _botones(self, x, y, w, piezas) -> float:
        """(nombre, texto, acción, ícono, principal, activo)…, uno al lado del otro y al renglón de abajo si no entran."""
        cx = x
        for nombre, texto, accion, icono, primario, activo in piezas:
            bw = min(w, self._medida(texto, icono))
            if cx > x and cx + bw > x + w:
                cx, y = x, y + 52
            self._boton(nombre, cx, y, bw, texto, accion, icono, primario, activo)
            cx += bw + 8
        return y + 44

    def _interruptor(self, xr, cy, on: bool | None, color: str = HIELO) -> None:
        """La llave, terminando en ``xr``; ``None``: todavía no se sabe."""
        self.r(xr - 52, cy - 13, 52, 26, color if on else "", color if on else BORDE)
        if on is None:
            self.t(xr - 26, cy, "…", 15, TENUE, ancla="center")
        else:
            self.r(xr - 52 + (31 if on else 5), cy - 8, 16, 16, FONDO if on else TENUE)

    def _titulo(self, x, y, w, texto: str, icono: str = "", libre: float = 0) -> float:
        if icono:
            self.icono(icono, x + 12, y + 22, 24, HIELO)
        lugar = w - libre - (34 if icono else 0)
        tam = next((n for n in (19, 18, 17, 16, 15) if self.medir(texto, n, negrita=True) <= lugar), 14)
        self.t(x + (34 if icono else 0), y + 22, texto, tam, HIELO, b=True, ancho=lugar)
        return y + 44

    def _renglon(self, x, y, w, nombre: str, detalle: str = "", libre: float = 0) -> float:
        """Un renglón con su línea arriba. Devuelve el centro."""
        self.l(x, y, x + w, y, color=LINEA)
        if detalle:
            self.t(x, y + 21, nombre, 16, b=True, ancho=w - libre)
            self.t(x, y + 42, detalle, 14, TENUE, ancho=w - libre)
            return y + 31
        self.t(x, y + 26, nombre, 16, ancho=w - libre)
        return y + 26

    def _dato(self, x, y, w, nombre: str, valor: str, alto: float = 35) -> float:
        self.l(x, y, x + w, y, color=LINEA)
        n = self.t(x, y + alto / 2, nombre, 15, TENUE)
        self.t(x + w, y + alto / 2, valor, 15, ancla="e", ancho=w - n - 10)
        return y + alto

    def _poner(self, campo: tk.Entry, clave: str, x, cy, w, tam: float = 16) -> None:
        letra = self.letra(tam)
        campo.configure(font=letra)
        alto = letra.metrics("linespace") + 4
        self._colocar(clave, campo, x, cy - alto / self.s / 2, w * self.s, alto)

    def _alto(self, pintar, w: float) -> float:
        previo, self._mudo = self._mudo, True
        try:
            return pintar(18, 10, w - 36) + 16
        finally:
            self._mudo = previo

    def _caja(self, pintar, x, y, w, borde: str = LINEA) -> float:
        h = self._alto(pintar, w)
        self.r(x, y, w, h, PANEL, borde, 2 if borde == NARANJA else 1)
        pintar(x + 18, y + 10, w - 36)
        return y + h

    def _una_linea(self, texto: str, x, cy, w, tam: float, negrita: bool = False, color: str = TINTA) -> None:
        """Más chica si no entra; recién a los 12 se corta."""
        while tam > 12 and self.medir(texto, tam, negrita=negrita) > w:
            tam -= 1
        self.t(x, cy, texto, tam, color, b=negrita, ancho=w)


class ConBarra(Piezas):
    """Las secciones en tarjetas que dejan a la vista la barra lateral (el orbe, la respuesta de Jarvis y el menú): RUTINAS y
    PROGRAMAS. Son más angostas que la ventana y no llevan dock."""

    ANCHO_BASE, ALTO_BASE = 700, 1010  # la sección, sin la barra, en la ventana en la que se diseñaron
    ANCHA = 1150  # desde acá, dos partes una al lado de la otra

    def _medidas(self, ancho, alto):
        s = min(ancho / self.ANCHO_BASE, alto / self.ALTO_BASE)
        if s < ESCALA_LEGIBLE * self.e:  # chica: se lee bien y se desplaza
            s = max(0.2, min(ancho / self.ANCHO_BASE, ESCALA_LEGIBLE * self.e))
        return s, min(ANCHO_MAXIMO, max(self.ANCHO_BASE, ancho / s)), alto / s

    @property
    def ancha(self) -> bool:
        return self.W >= self.ANCHA

    def rehacer(self) -> None:
        """Cambió la escala del monitor."""
        from jarvis_ui_kit import escala

        self.e = escala(self.lienzo)
        self.dibujar_todo()


class Paginas(Piezas):
    def _preparar(self) -> None:
        self.m = Pagina()
        self.abierta = False
        self._lugares: dict[str, tuple[float, float]] = {}
        self._imagenes: dict[tuple, object] = {}
        self.tarjetas = None  # la vista de la entrada: la pone ``construir``
        self.nuevo = self._campo(self._agregar)
        self.desde, self.hasta = self._campo(self._guardar_horario, "center"), self._campo(self._guardar_horario, "center")
        for e in (self.desde, self.hasta):
            e.bind("<FocusOut>", lambda _e: self._guardar_horario())
        self.codigo = self._campo(self._confirmar_tele, "center")
        self.nuevo.bind("<Escape>", lambda _e: self._cambiar(agregando=""))

    # --- Datos ------------------------------------------------------------------------------------------

    def refrescar(self) -> None:
        if self.retirada or not self.abierta or not self.lienzo.winfo_exists():
            return
        from dataclasses import replace

        nuevo = replace(self.m, m=leer(self.app), datos=leer_pagina(self.app, self.m.grupo))
        if nuevo != self.m or self._dibujado is None:
            self.m = nuevo
            self.dibujar_todo()

    def _cambiar(self, **cambios) -> None:
        for clave, valor in cambios.items():
            setattr(self.m, clave, valor)
        self._dibujado = None
        self.refrescar()

    def mostrar(self, grupo: str, tarjeta: str = "") -> None:
        """La página ``grupo``; con ``tarjeta``, desplazada hasta ella y marcada un momento."""
        self.abierta = True
        self.lienzo.yview_moveto(0)
        self._cambiar(grupo=grupo, agregando="", palabras=tarjeta == "palabras", resaltada=tarjeta)
        if self._apagar is not None:  # el de la vez anterior apagaría esta marca antes de tiempo
            self.lienzo.after_cancel(self._apagar)
            self._apagar = None
        if tarjeta:
            self.lienzo.after(60, lambda: self._hasta(tarjeta))
            self._apagar = self.lienzo.after(1800, self._sin_marca)

    _apagar = None  # el reloj que saca la marca

    def _sin_marca(self) -> None:
        self._apagar = None
        self._cambiar(resaltada="")

    # --- Piezas -----------------------------------------------------------------------------------------

    def _llave_en(self, clave: str, xr, cy, x0) -> None:
        """El interruptor, terminando en ``xr``; se toca el renglón entero desde ``x0``."""
        on, aviso = self.m.m.llaves.get(clave), self.m.m.avisos.get(clave)
        self.zona(clave, x0 - 6, cy - 21, xr - x0 + 12, 42, lambda: (self.tarjetas._boton(clave).invoke(), self.refrescar()))
        if aviso:
            self.t(xr, cy, aviso, 14, NARANJA, ancla="e")
            return
        self._interruptor(xr, cy, on, NARANJA if clave == "control" else HIELO)

    def _chips(self, x, y, w, lista: str, programas, guardar) -> float:
        """Los programas, cada uno con su ✕, y «Agregar»."""
        cx = x
        for nombre in programas:
            bw = min(w, self.medir(nombre, 15) + 46)
            if cx > x and cx + bw > x + w:
                cx, y = x, y + 52
            self.r(cx, y, bw, 44, ALTO_C, LINEA)
            self.t(cx + 12, y + 22, nombre, 15, ancho=bw - 42)
            self.l(cx + bw - 24, y + 17, cx + bw - 14, y + 27, color=TENUE, g=2)
            self.l(cx + bw - 14, y + 17, cx + bw - 24, y + 27, color=TENUE, g=2)
            self.zona(f"sacar {lista} {nombre}", cx, y, bw, 44, lambda n=nombre: (guardar([p for p in programas if p != n]), self.refrescar()))
            cx += bw + 8
        bw = 200 if self.m.agregando == lista else self._medida("Agregar", "mas")
        if cx > x and cx + bw > x + w:
            cx, y = x, y + 52
        if self.m.agregando == lista:
            self.r(cx, y, bw, 44, FONDO, HIELO)
            self._poner(self.nuevo, "nuevo", cx + 12, y + 22, bw - 24)
        else:
            self._boton(f"agregar {lista}", cx, y, bw, "Agregar", lambda: self._empezar_a_agregar(lista), "mas")
        return y + 44

    # --- Dibujo -----------------------------------------------------------------------------------------

    def dibujar(self, p: Pagina) -> None:
        M, W = 24, self.W
        self._boton("volver", M, 20, 108, "Ajustes", self.tarjetas.volver)
        self.l(M + 17, 36, M + 11, 42, M + 17, 48, color=TINTA, g=2)
        nombre = next(g[2] for g in grupos.GRUPOS if g[0] == p.grupo)
        x = M + 124 + self.t(M + 124, 42, nombre, 23, b=True)
        cw = min(270, W - M - x - 16)
        self.r(W - M - cw, 20, cw, 44, FONDO, BORDE)
        self.icono("lupa", W - M - cw + 24, 42, 19, TENUE)
        self.t(W - M - cw + 45, 42, "Buscar un ajuste", 16, TENUE, ancho=cw - 52)
        self.zona("buscar", W - M - cw, 20, cw, 44, self.tarjetas.ir_a_buscar)
        w = (W - 2 * M - 7 * 4) / 8
        for i, (grupo, icono, texto) in enumerate(PESTANAS):
            px, aca = M + i * (w + 4), grupo == p.grupo
            self.r(px, 80, w, 48, HIELO if aca else "", HIELO if aca else LINEA)
            tw = self.medir(texto, 14, negrita=aca)
            self.icono(icono, px + w / 2 - tw / 2 - 4, 104, 18, FONDO if aca else TENUE)
            self.t(px + w / 2 + 12, 104, texto, 14, FONDO if aca else TENUE, b=aca, ancla="center", ancho=w - 28)
            self.zona(f"pestana {grupo}", px, 80, w, 48, lambda g=grupo: self.mostrar(g))
        self._lugares = {}
        filas = PAGINAS[p.grupo]
        if W < ANCHO_DOS - 1 or len(filas) < 2:
            abajo = self._columna(filas, M, 142, W - 2 * M)
        else:  # dos columnas: se corta donde queden más parejas
            ancho = (W - 2 * M - 12) / 2
            altos = [self._alto_fila(fila, ancho) + 10 for fila in filas]
            corte = min(range(1, len(filas)), key=lambda i: max(sum(altos[:i]), sum(altos[i:])))
            abajo = max(self._columna(filas[:corte], M, 142, ancho), self._columna(filas[corte:], M + ancho + 12, 142, ancho))
        self.H = max(self.H, abajo + 4)

    def _tarjeta_de(self, nombre: str):
        return (lambda x, y, w: self._t_llave(nombre, x, y, w)) if nombre in LLAVES else getattr(self, f"_t_{nombre}")

    def _alto_fila(self, fila, ancho: float) -> float:
        w = (ancho - 10 * (len(fila) - 1)) / len(fila)
        previo, self._mudo = self._mudo, True
        try:
            return max(self._tarjeta_de(nombre)(18, 14, w - 36) for nombre in fila) + 16
        finally:
            self._mudo = previo

    def _columna(self, filas, x, y, ancho) -> float:
        for fila in filas:
            h, w = self._alto_fila(fila, ancho), (ancho - 10 * (len(fila) - 1)) / len(fila)
            for i, nombre in enumerate(fila):
                tx, marca = x + i * (w + 10), nombre == self.m.resaltada
                self.r(tx, y, w, h, PANEL, HIELO if marca else LINEA, 2 if marca else 1)
                self._lugares[nombre] = (y, h)
                self._tarjeta_de(nombre)(tx + 18, y + 14, w - 36)
            y += h + 10
        return y

    # --- Las tarjetas -------------------------------------------------------------------------------------

    def _t_llave(self, nombre, x, y, w) -> float:
        titulo, texto, frase = LLAVES[nombre]
        self._titulo(x, y, w, titulo, libre=66)
        self._llave_en(nombre, x + w, y + 22, x)
        y = self._p(x, y + 44, w, texto)
        return self._frase(x, y + 8, w, frase) if frase else y

    def _frase(self, x, y, w, frase: str) -> float:
        return self._p(x, y, w, f"«{frase}»", HIELO, 2)

    def _rejilla(self, x, y, w, n: int, columnas: int, alto: float, hueco: float = 8):
        cw = (w - hueco * (columnas - 1)) / columnas
        for i in range(n):
            yield i, x + (i % columnas) * (cw + hueco), y + (i // columnas) * (alto + hueco), cw
        self._fin = y + ((n + columnas - 1) // columnas) * (alto + hueco) - hueco

    def _t_voces(self, x, y, w) -> float:
        import jarvis_voices

        self._titulo(x, y, w, "Voz de Jarvis", "mic", 240)
        self._onda(x + w - 220, y + 2, 220, 40)
        d = self.m.datos
        for i, cx, cy, cw in self._rejilla(x, y + 48, w, len(jarvis_voices.VOCES), 3, 60):
            voz = jarvis_voices.VOCES[i]
            aca, falta = voz.clave == d["voz"], voz.clave in d["faltan"]
            self.r(cx, cy, cw, 60, ALTO_C if aca else "", HIELO if aca else LINEA)
            nombre = voz.nombre.replace(" (hombre)", ", él").replace(" (mujer)", ", ella")
            self.t(cx + 14, cy + 21, nombre, 16, HIELO if aca else TENUE if falta else TINTA, b=True, ancho=cw - 66)
            partes = "No está instalada" if falta else ", ".join(voz.descripcion.split(" · ")[:2])
            self.t(cx + 14, cy + 42, partes, 14, TENUE, ancho=cw - 66)
            if not falta:
                self.zona(f"voz {voz.clave}", cx, cy, cw - 52, 60, lambda c=voz.clave: (self.app._voice_buttons[c].invoke(), self.refrescar()))
                self.simbolo("play", cx + cw - 26, cy + 30, 17, HIELO)
                self.zona(f"probar {voz.clave}", cx + cw - 50, cy, 50, 60, lambda c=voz.clave: self.app._test_voice(c))
        return self._fin

    def _onda(self, x, y, w, h) -> None:
        import math

        def pintar(d, k):
            n = 44
            for i in range(n):
                a = max(3, h * abs(math.sin(i * 0.55) * math.sin(i * 0.21 + 0.6)) * (0.4 + 0.6 * math.sin(math.pi * i / n)))
                d.rectangle((i * w / n * k, (h - a) / 2 * k, (i + 0.5) * w / n * k, (h + a) / 2 * k), fill=HIELO)
        self.figura(("onda",), x, y, w, h, pintar)

    def _t_mi_voz(self, x, y, w) -> float:
        import jarvis_hablante

        self._titulo(x, y, w, "Solo mi voz", libre=66)
        self._llave_en("mi_voz", x + w, y + 22, x)
        y = self._p(x, y + 44, w, "No obedece a otras personas ni a la tele. Si no te reconoce, bajá la exigencia. F9 no se filtra.") + 12
        nombres = [str(n).capitalize() for n in jarvis_hablante.NOMBRES_EXIGENCIA.values()]
        bw = self._medida("Registrar", "mic")
        for i, cx, cy, cw in self._rejilla(x, y, w - bw - 8, len(nombres), len(nombres), 44, 4):
            self._boton(f"exigencia {nombres[i]}", cx, cy, cw, nombres[i], lambda n=nombres[i]: self._poner_exigencia(n), elegido=nombres[i] == self.m.m.ciclos["exigencia"])
        self._boton("registrar", x + w - bw, y, bw, "Registrar", self.app.speaker_enroll_button.invoke, "mic")
        return y + 44

    def _poner_exigencia(self, nombre: str) -> None:
        for _ in range(4):
            if leer(self.app).ciclos["exigencia"] == nombre:
                break
            self.app.speaker_strictness_button.invoke()
        self.refrescar()

    def _t_pausa(self, x, y, w) -> float:
        self._titulo(x, y, w, "Pausa si otro graba", libre=66)
        self._llave_en("pausa", x + w, y + 22, x)
        y = self._p(x, y + 44, w, "Mientras uno de estos programas usa el micrófono, Jarvis no escucha.")
        return self._chips(x, y + 12, w, "pausa", self.m.datos["programas"], self._guardar_pausa)

    def _guardar_pausa(self, programas) -> None:
        self.app._guardar_pausa_programas(", ".join(programas))

    def _t_palabras(self, x, y, w) -> float:
        palabras = self.m.datos["palabras"]
        texto = "Ocultar" if self.m.palabras else f"Ver las {len(palabras)}" if len(palabras) > 1 else "Ver"
        bw = self._medida(texto)
        self._titulo(x, y, w, "Palabras corregidas", libre=bw + 10)
        if palabras:
            self._boton("palabras", x + w - bw, y, bw, texto, lambda: self._cambiar(palabras=not self.m.palabras))
        y = self._p(x, y + 44, w, "Lo que confirmaste con «¿Quisiste decir…?» se corrige solo." + ("" if palabras else " Todavía no aprendió ninguna."))
        if not (palabras and self.m.palabras):
            return y
        for _i, cx, cy, cw in self._rejilla(x, y + 12, w, len(palabras), 2, 44):
            escuchada, correcta = palabras[_i]
            self.r(cx, cy, cw, 44, ALTO_C, LINEA)
            self.t(cx + 12, cy + 22, f"«{escuchada}» por «{correcta}»", 15, ancho=cw - 48)
            self.l(cx + cw - 26, cy + 17, cx + cw - 16, cy + 27, color=TENUE, g=2)
            self.l(cx + cw - 16, cy + 17, cx + cw - 26, cy + 27, color=TENUE, g=2)
            self.zona(f"olvidar {escuchada}", cx + cw - 44, cy, 44, 44, lambda e=escuchada: (self.app._olvidar_correccion(e), self.refrescar()))
        return self._fin

    def _t_gestos(self, x, y, w) -> float:
        app, c = self.app, self.m.m.ciclos
        self._titulo(x, y, w, "Gestos con la mano", "mano", 66)
        self._llave_en("gestos", x + w, y + 22, x)
        y = self._p(x, y + 44, w, "Manejá la PC con la mano frente a la cámara.") + 12
        scroll = "Scroll invertido" if "INVERTIDO" in self.m.datos["scroll"] else "Scroll como el celular"
        piezas = (("ver camara", "Ver la cámara", app._open_gesture_preview, "foto"), ("mano", f"Mano: {c['mano'].lower()}", app.gesture_hand_button.invoke, "mano"),
                  ("puntero", f"Puntero: {c['puntero'].lower()}", app.gesture_monitor_button.invoke, "tele"), ("scroll", scroll, app.gesture_scroll_button.invoke, ""))
        entran = max(self._medida(t, i) for _n, t, _a, i in piezas) <= (w - 8) / 2 + 12
        for i, cx, cy, cw in self._rejilla(x, y, w, 4, 2 if entran else 1, 44):
            nombre, texto, accion, icono = piezas[i]
            self._boton(nombre, cx, cy, cw, texto, lambda a=accion: (a(), self.refrescar()), icono)
        y = self._fin + 14
        nivel = self.m.m.sensibilidad
        self.t(x, y + 11, "Sensibilidad del puntero", 15)
        self.t(x + w, y + 11, f"{nivel} de 10", 15, b=True, ancla="e")
        by, parte = y + 43, (nivel - 1) / 9
        self.r(x, by - 3, w, 6, LINEA)
        self.r(x, by - 3, w * parte, 6, HIELO)
        self.disco(x + w * parte, by, 11, HIELO, FONDO, 2)
        self.zona("sensibilidad", x, by - 18, w, 36, arrastre=self._sensibilidad,
                  rueda=lambda paso: self._sensibilidad((max(1, min(10, self.m.m.sensibilidad + paso)) - 1) / 9, True))
        return self._p(x, y + 66, w, "Las imágenes no se guardan. Al jugar, la cámara se cierra.")

    def _sensibilidad(self, fraccion: float, _solto: bool) -> None:
        nivel = 1 + round(max(0.0, min(1.0, fraccion)) * 9)
        if nivel != self.m.m.sensibilidad:
            self.app.gesture_sensitivity_scale.set(nivel)
            self.refrescar()

    def _t_tabla_gestos(self, x, y, w) -> float:
        y = self._titulo(x, y, w, "Qué hace cada gesto", "info")
        for nombre, hace in GESTOS:
            y = self._dato(x, y, w, nombre, hace)
        return y

    def _t_propios(self, x, y, w) -> float:
        texto = "Enseñar un gesto"
        bw = self._medida(texto, "mas")
        self._titulo(x, y, w, "Gestos propios", libre=bw + 10)
        self._boton("ensenar", x + w - bw, y, bw, texto, self.app._teach_gesture, "mas", True)
        propios = self.m.datos["propios"]
        for i, cx, cy, cw in self._rejilla(x, y + 54, w, len(propios), 2, 60):
            clave, asignado = propios[i]
            emoji, nombre = self._nombre_gesto(clave)
            self.r(cx, cy, cw, 60, "", LINEA)
            self.t(cx + 28, cy + 30, emoji, 24, HIELO, fam="emoji", ancla="center")
            libre = 114 + (52 if clave.startswith("aprendido:") else 0)
            self.t(cx + 54, cy + 20, nombre, 16, b=True, ancho=cw - 54 - libre)
            self.t(cx + 54, cy + 41, asignado[:1].upper() + asignado[1:], 14, TENUE if asignado == "sin asignar" else HIELO, ancho=cw - 54 - libre)
            bx = cx + cw - 8
            if clave.startswith("aprendido:"):
                bx -= 44
                self.r(bx, cy + 8, 44, 44, ALTO_C, LINEA)
                self.l(bx + 17, cy + 25, bx + 27, cy + 35, color=TENUE, g=2)
                self.l(bx + 27, cy + 25, bx + 17, cy + 35, color=TENUE, g=2)
                self.zona(f"borrar {clave}", bx, cy + 8, 44, 44, lambda c=clave: self._borrar_gesto(c))
                bx -= 8
            texto = "Asignar" if asignado == "sin asignar" else "Cambiar"
            aw = self._medida(texto)
            self._boton(f"asignar {clave}", bx - aw, cy + 8, aw, texto, lambda c=clave: self.app._assign_custom_gesture(c))
        return self._p(x, self._fin + 12, w, "Sostené el gesto 0,6 segundos y Jarvis corre una rutina, dice una frase o usa un atajo. El de paz va con la mano quieta.")

    def _nombre_gesto(self, clave: str) -> tuple[str, str]:
        import jarvis_gestos

        if clave in jarvis_gestos.NOMBRES:
            return jarvis_gestos.EMOJIS.get(clave, "✋"), jarvis_gestos.NOMBRES[clave].capitalize()
        emoji, nombre = self.app._gesture_label(clave)
        return emoji or "✋", nombre

    def _borrar_gesto(self, clave: str) -> None:
        self.app._delete_learned_gesture(clave.split(":", 1)[1])  # pregunta antes
        self.refrescar()

    def _t_ultimos(self, x, y, w) -> float:
        return self._p(x, self._titulo(x, y, w, "Últimos gestos"), w, self.m.datos["historial"] or "Todavía no usaste ningún gesto propio.", maximo=1)

    def _elegido(self):
        vistas = self.m.m.monitores
        return next((v for v in vistas if v.numero == self.m.monitor), None) or next((v for v in vistas if v.principal), vistas[0] if vistas else None)

    def _t_mapa(self, x, y, w) -> float:
        import jarvis_monitor_view

        bw = self._medida("Actualizar", "actualizar")
        self._titulo(x, y, w, "Tus monitores", "tele", bw + 10)
        self._boton("actualizar monitores", x + w - bw, y, bw, "Actualizar", lambda: (self.app._refresh_monitor_map(), self.refrescar()), "actualizar")
        y += 54
        alto = min(430, w * 0.5)
        elegido = self._elegido()
        if elegido is None:
            return self._p(x, y, w, "Sin datos de monitores todavía.")
        cajas = jarvis_monitor_view.distribuir(list(self.m.m.monitores), w, alto, margen=2)
        for v in sorted(self.m.m.monitores, key=lambda v: v is elegido):
            if v.numero not in cajas:
                continue
            x0, y0, x1, y1 = cajas[v.numero]
            mw, mh, aca = x1 - x0, y1 - y0, v is elegido
            self.r(x + x0, y + y0, mw, mh, HIELO if v.principal else ALTO_C if v.activa else FONDO, NARANJA if aca else HIELO if v.principal else BORDE, 3 if aca else 2)
            tinta = FONDO if v.principal else TINTA if v.activa else TENUE
            cx, cy = x + (x0 + x1) / 2, y + (y0 + y1) / 2
            grande = max(18, min(40, mh * 0.3))
            self.t(cx, cy - (16 if mh > 80 else 0), str(v.numero), grande, tinta, b=True, ancla="center")
            if mh > 80:
                self.t(cx, cy + grande / 2 + 4, v.nombre, 15, tinta, b=True, ancla="center", ancho=mw - 12)
                self.t(cx, cy + grande / 2 + 23, "Principal" if v.principal else "Extendida" if v.activa else "Apagada", 14, tinta, ancla="center", ancho=mw - 12)
            self.zona(f"monitor {v.numero}", x + x0, y + y0, mw, mh, lambda n=v.numero: self._cambiar(monitor=n))
        return y + alto

    def _t_monitor(self, x, y, w) -> float:
        import jarvis_monitor_view

        v = self._elegido()
        if v is None:
            return self._p(x, self._titulo(x, y, w, "Monitor"), w, "Tocá una pantalla del mapa.")
        y = self._titulo(x, y, w, f"Monitor {v.numero}, {v.nombre}")
        detalle = jarvis_monitor_view.describir(v)
        y = self._p(x, y, w, "Apagado." if not v.activa else detalle.replace("×", " × ").replace(" · ", ", ") + ".") + 12
        for i, (texto, herramienta, argumentos) in enumerate(jarvis_monitor_view.acciones(v)):
            self._boton(f"monitor accion {i}", x, y, w, texto, lambda h=herramienta, a=argumentos, t=texto: self.app._run_monitor_action(h, a, t))
            y += 52
        return y - 8

    def _t_temas(self, x, y, w) -> float:
        import jarvis_ui_inicio_temas as temas

        self._titulo(x, y, w, "Tema de inicio", "paleta")
        elegido = self.m.m.valores["tema_inicio"]
        claves = list(temas.TEMAS)
        alto = min(230, (w - 24) / 4 * 0.7)
        for i, cx, cy, cw in self._rejilla(x, y + 48, w, len(claves), 4, alto + 36):
            nombre, aca = temas.TEMAS[claves[i]][0], temas.TEMAS[claves[i]][0] == elegido
            self.r(cx, cy, cw, alto + 36, ALTO_C, HIELO if aca else LINEA, 2)
            self._muestra(claves[i], cx + 2, cy + 2, cw - 4, alto - 2)
            self.t(cx + 12, cy + alto + 18, nombre, 15, HIELO if aca else TINTA, b=True, ancho=cw - 20)
            self.zona(f"inicio {claves[i]}", cx, cy, cw, alto + 36, lambda c=claves[i]: (self.app._elegir_tema_inicio(c), self.refrescar()))
        return self._fin

    def _muestra(self, clave: str, x, y, w, h) -> None:
        if self._mudo:
            return
        ancho, alto = max(1, round(w * self.s)), max(1, round(h * self.s))
        foto = self._imagenes.get((clave, ancho, alto))
        if foto is None:
            try:
                from PIL import Image, ImageOps, ImageTk

                with Image.open(grupos.carpeta_muestras() / f"{clave}.png") as imagen:
                    foto = ImageTk.PhotoImage(ImageOps.fit(imagen.convert("RGB"), (ancho, alto), Image.LANCZOS, centering=(0.5, 0)), master=self.lienzo)
            except (OSError, ImportError):
                logging.warning("Ajustes: falta la muestra del tema de inicio «%s».", clave)
                return
            if len(self._imagenes) > 24:
                self._imagenes.clear()
            self._imagenes[(clave, ancho, alto)] = foto
        self.lienzo.create_image(round(self.px(x)), round(y * self.s), image=foto, anchor="nw", tags="dib")

    def _t_colores(self, x, y, w) -> float:
        frase = "«Cambiá al tema rojo»"
        self._titulo(x, y, w, "Colores de Jarvis", libre=self.medir(frase, 15) + 10)
        self.t(x + w, y + 22, frase, 15, HIELO, ancla="e")
        for i, cx, cy, cw in self._rejilla(x, y + 48, w, len(TEMAS), 4, 60):
            clave, nombre, a, b = TEMAS[i]
            aca = clave == self.m.m.tema
            self.r(cx, cy, cw, 60, "", HIELO if aca else LINEA, 2 if aca else 1)
            self.r(cx + 2, cy + 2, 56, 56, a)
            self.poligono(cx + 58, cy + 2, cx + 58, cy + 58, cx + 2, cy + 58, color=b)
            self.t(cx + 72, cy + 30, nombre, 15, b=aca, ancho=cw - 78)
            self.zona(f"tema {clave}", cx, cy, cw, 60, lambda c=clave: (self.app._set_theme(c), self.refrescar()))
        return self._p(x, self._fin + 10, w, "Para las demás secciones: Inicio y Ajustes tienen sus propios colores.")

    def _t_placa(self, x, y, w) -> float:
        self._titulo(x, y, w, "Qué mantiene en la placa de video", "juegos")
        y += 48
        cw = (w - 16) / 3
        previo, self._mudo = self._mudo, True
        alto = max(self._p(0, 0, cw - 32, MODOS[c][1]) for c, _t in PLACA) + 54
        self._mudo = previo
        for i, (clave, _texto_corto) in enumerate(PLACA):
            cx, aca = x + i * (cw + 8), clave == self.m.m.placa
            self.r(cx, y, cw, alto, ALTO_C if aca else "", HIELO if aca else LINEA, 2 if aca else 1)
            self.t(cx + 16, y + 25, MODOS[clave][0], 17, HIELO if aca else TINTA, b=True, ancho=cw - 32)
            self._p(cx + 16, y + 40, cw - 32, MODOS[clave][1])
            self.zona(f"placa {clave}", cx, y, cw, alto, lambda c=clave: (self.tarjetas._poner_placa(c), self.refrescar()))
        return self._frase(x, y + alto + 10, w, "Aplicá la curva de ventiladores")

    def _t_cerrar(self, x, y, w) -> float:
        y = self._p(x, self._titulo(x, y, w, "Se cierran al jugar"), w, "Se vuelven a abrir cuando terminás.")
        y = self._chips(x, y + 12, w, "cerrar", self.m.datos["cerrar"], self._guardar_cerrar)
        return self._p(x, y + 12, w, "Sin Docker no hay órdenes por voz ni cámaras.")

    def _guardar_cerrar(self, programas) -> None:
        campo = self.app.game_close_entry
        campo.delete(0, "end")
        campo.insert(0, ", ".join(programas))
        self.app._save_game_close_list()

    def _t_camaras(self, x, y, w) -> float:
        d = self.m.datos
        y = self._p(x, self._titulo(x, y, w, "Cuándo describe las cámaras", "camaras"), w,
                    "La IA cuenta a quién vio y usa unos 4 GB de la placa. Fuera de este horario Frigate sigue detectando, grabando y avisando.") + 14
        self.r(x, y, w, 20, ALTO_C)
        for a, b in tramos(d["desde"], d["hasta"]):
            self.r(x + w * a, y, w * (b - a), 20, HIELO)
        for h in range(0, 25, 6):
            tx = x + w * h / 24
            self.l(min(tx, x + w - 1), y + 22, min(tx, x + w - 1), y + 28, color=BORDE)
            self.t(tx, y + 40, f"{h:02d}", 14, TENUE, ancla="w" if h == 0 else "e" if h == 24 else "center")
        y += 60
        cx = x
        for texto, campo, clave, valor in (("De", self.desde, "desde", d["desde"]), ("a", self.hasta, "hasta", d["hasta"])):
            cx += self.t(cx, y + 22, texto, 15, TENUE) + 8
            self.r(cx, y, 72, 44, FONDO, BORDE)
            if not self._mudo and self.lienzo.focus_get() is not campo and campo.get() != valor:
                campo.delete(0, "end")
                campo.insert(0, valor)
            self._poner(campo, clave, cx + 6, y + 22, 60, 17)
            cx += 84
        bw = self._medida("Todo el día")
        self._boton("todo el dia", cx, y, bw, "Todo el día", self._todo_el_dia, elegido=bool(d["desde"]) and d["desde"] == d["hasta"])
        libre = x + w - (cx + bw + 16)
        if self.medir(d["estado"], 15) <= libre:
            self.t(x + w, y + 22, d["estado"], 15, TENUE, ancla="e")
            return y + 44
        return self._p(x, y + 56, w, d["estado"])

    def _guardar_horario(self, desde: str = "", hasta: str = "") -> None:
        app, d = self.app, self.m.datos
        desde, hasta = desde or self.desde.get().strip(), hasta or self.hasta.get().strip()
        if self.m.grupo != "juego" or not self.abierta or (desde, hasta) == (d.get("desde"), d.get("hasta")):
            return
        for campo, valor in ((app.frigate_desde_entry, desde), (app.frigate_hasta_entry, hasta)):
            campo.delete(0, "end")
            campo.insert(0, valor)
        app._guardar_horario_desde_ajustes()  # si no es una hora, lo dice en el estado y no guarda
        guardado = app._horario_descripciones()
        for campo, propio, valor in ((app.frigate_desde_entry, self.desde, guardado[0]), (app.frigate_hasta_entry, self.hasta, guardado[1])):
            for c in (campo, propio):
                c.delete(0, "end")
                c.insert(0, valor)
        self._cambiar()

    def _todo_el_dia(self) -> None:
        self._guardar_horario("00:00", "00:00")

    def _t_celular(self, x, y, w) -> float:
        app, d = self.app, self.m.datos
        self._titulo(x, y, w, "App del celular", "celular", 66)
        on = d["activa"]
        self.r(x + w - 52, y + 9, 52, 26, HIELO if on else "", HIELO if on else BORDE)
        self.r(x + w - 52 + (31 if on else 5), y + 14, 16, 16, FONDO if on else TENUE)
        self.zona("app celular", x - 6, y + 1, w + 12, 42, lambda: (app.mobile_button.invoke(), self.refrescar()))
        y = self._p(x, y + 44, w, "Chateá y dale órdenes desde el celular, en casa o afuera. Pasa solo por Tailscale, tu red privada, y con celulares que vinculaste vos.") + 12
        if not d["activa"]:
            return y - 12
        if "Tailscale" in d["movil"]:
            y = self._p(x, y, w, d["movil"], NARANJA) + 12
        medio = (w - 26) / 2
        for i, (clave, nombre, detalle) in enumerate((("ver_pantalla", "Ver la PC", "Mirás las pantallas desde la app"), ("control", "Controlarla", "Maneja el mouse y el teclado"))):
            cx = x + i * (medio + 26)
            self._llave_en(clave, cx + medio, self._renglon(cx, y, medio, nombre, detalle, 66), cx)
        y += 62
        bw = self._medida("Desvincular")
        for ident, nombre, desde in d["vinculados"]:
            cy = self._renglon(x + 0, y, w, nombre, f"Desde el {en_palabras(desde)}", bw + 12)
            self._boton(f"desvincular {ident}", x + w - bw, cy - 22, bw, "Desvincular", lambda i=ident, n=nombre, f=desde: self._desvincular(i, n, f))
            y += 62
        self.l(x, y, x + w, y, color=LINEA)
        if not d["vinculados"]:
            y = self._p(x, y + 12, w, "Todavía no vinculaste ningún celular.")
        y = self._botones(x, y + 14, w, (("vincular", "Vincular un celular" if not d["vinculados"] else "Vincular otro celular", app._pair_mobile, "mas", True, d["puede"]),
                                         ("copiar", "Copiar la dirección", self._copiar_direccion, "copiar", False, d["puede"])))
        if d["codigo"]:
            self.t(x, y + 30, d["codigo"], 22, NARANJA, b=True, ancho=w)
            y = self._p(x, y + 48, w, "Escribilo en la app del celular.") if "Código" in d["codigo"] else y + 46
        return y

    def _desvincular(self, ident: str, nombre: str, desde: str) -> None:
        if messagebox.askyesno("Desvincular celular", f"«{nombre}» (desde el {en_palabras(desde)}) va a dejar de poder usar Jarvis hasta que lo vincules de nuevo. "
                               "¿Lo desvinculo?", parent=self.app.root):
            self.app.mobile.vinculacion.desvincular(ident)
            self.app._refresh_mobile_settings()
            self.refrescar()

    def _copiar_direccion(self) -> None:
        self.app.root.clipboard_clear()
        self.app.root.clipboard_append(self.app.mobile.direccion)
        self.app._set_status("DIRECCIÓN COPIADA", jarvis_theme.CYAN)

    def _t_tele(self, x, y, w) -> float:
        app, texto = self.app, self.m.datos["tele"]
        vinculada = bool(texto) and "no está vinculada" not in texto
        estado = "Vinculada" if vinculada else "Sin vincular"
        self._titulo(x, y, w, "Tele", "tele", self.medir(estado, 15, negrita=True) + 10)
        self.t(x + w, y + 22, estado, 15, HIELO if vinculada else TENUE, b=True, ancla="e")
        y = self._p(x, y + 44, w, re.sub(r"\s*\(⚙ Ajustes[^)]*\)", "", texto) or "Buscando el estado de la tele…") + 14
        if "código" in texto.casefold():
            cw = self._medida("Confirmar")
            self.r(x, y, w - cw - 8, 44, FONDO, HIELO)
            self._poner(self.codigo, "codigo", x + 10, y + 22, w - cw - 28, 18)
            self._boton("confirmar tele", x + w - cw, y, cw, "Confirmar", self._confirmar_tele, primario=True)
            y += 52
        return self._botones(x, y, w, (("buscar tele", "Buscar otra" if vinculada else "Buscar", app._tv_search, "lupa", False, True),
                                       ("vincular tele", "Volver a vincular" if vinculada else "Vincular", app._tv_pair_start, "", not vinculada, True),
                                       *((("olvidar tele", "Olvidar", self._olvidar_tele, "", False, True),) if vinculada else ())))

    def _confirmar_tele(self) -> None:
        campo = self.app.tv_code_entry
        campo.delete(0, "end")
        campo.insert(0, self.codigo.get().strip())
        self.app._tv_pair_finish()
        self.codigo.delete(0, "end")

    def _olvidar_tele(self) -> None:
        if messagebox.askyesno("Olvidar la tele", "Jarvis va a dejar de manejar la tele hasta que la vincules de nuevo con su código. ¿La olvido?", parent=self.app.root):
            self.app._tv_forget()
            self.refrescar()

    def _t_internet(self, x, y, w) -> float:
        texto = self.m.datos["busqueda"]
        usa = self.m.m.valores["internet"]
        self._titulo(x, y, w, "Búsqueda en internet", "mundo", self.medir(usa, 15, negrita=True) + 10)
        self.t(x + w, y + 22, usa, 15, HIELO, b=True, ancla="e")
        y = self._p(x, y + 44, w, "Solo sale a internet lo que se busca, y la respuesta cita de dónde salió. Si Tavily falla, usa DuckDuckGo.") + 12
        cuenta = re.search(r"(\d+) búsquedas en Tavily; te quedan (\d+) de (\d+)", texto)
        if not cuenta:
            return self._p(x, y, w, texto)
        van, quedan, cupo = map(int, cuenta.groups())
        self.t(x, y + 11, f"{van} este mes", 15)
        self.t(x + w, y + 11, f"Quedan {quedan}", 15, b=True, ancla="e")
        self.r(x, y + 30, w, 10, LINEA)
        self.r(x, y + 30, max(4, w * van / max(1, cupo)), 10, HIELO)
        return y + 42

    def _t_resumen_dia(self, x, y, w) -> float:
        self._titulo(x, y, w, "Resumen de la mañana", "sol", 66)
        self._llave_en("resumen_dia", x + w, y + 22, x)
        y = self._p(x, y + 44, w, "La primera vez que usás la PC a la mañana, o cuando le decís «buenos días».") + 12
        for icono, texto in RESUMEN:
            self.l(x, y, x + w, y, color=LINEA)
            self.icono(icono, x + 12, y + 25, 22, HIELO)
            self.t(x + 36, y + 25, texto, 16, ancho=w - 36)
            y += 50
        return self._botones(x, y + 4, w, (("escuchar resumen", "Escuchar el de hoy", lambda: self.app._start_direct_tool_action(
            "morning_briefing", {}, "Ajustes: escuchar el resumen de la mañana"), "", True, True),))

    def _t_funciona(self, x, y, w) -> float:
        nombres = {"MODELO DE IA": "Modelo de IA", "VISIÓN (CLICS)": "Visión", "VOZ A TEXTO": "Voz a texto", "VOZ": "Voz", "ADMINISTRADOR": "Administrador"}
        y = self._titulo(x, y, w, "Con qué funciona", "sistema")
        for clave, valor in self.m.datos["info"]:
            if clave == "VOZ":
                valor = self.m.m.voz[0]
            y = self._dato(x, y, w, nombres.get(clave, clave.capitalize()), valor.capitalize() if clave == "ADMINISTRADOR" else valor, 43)
        return y

    def _t_carpetas(self, x, y, w) -> float:
        y = self._p(x, self._titulo(x, y, w, "Lo que lee Jarvis", "documento"), w, "Todo queda en esta PC. Lo nuevo se lee solo cuando no la estás usando, nunca mientras jugás.")
        for i, cx, cy, cw in self._rejilla(x, y + 12, w, 4, 4 if w > 840 else 2, 116):
            icono, nombre, detalle = CARPETAS[i]
            self.r(cx, cy, cw, 116, "", LINEA)
            self.icono(icono, cx + 29, cy + 29, 26, HIELO)
            self.t(cx + 16, cy + 64, nombre, 16, b=True, ancho=cw - 24)
            self.t(cx + 16, cy + 90, detalle, 14, TENUE, ancho=cw - 22)
        return self._fin

    def _t_al_dia(self, x, y, w) -> float:
        texto = self.m.datos["oraculo"]
        y = self._titulo(x, y, w, "Lo que tiene guardado")
        cuenta = re.search(r"(\d+) archivos y commits · (\d+) fragmentos(?: · )?(.*)", texto, re.S)
        if not cuenta:
            y = self._p(x, y, w, texto or "No disponible.")
        else:
            archivos, fragmentos, resto = int(cuenta.group(1)), int(cuenta.group(2)), cuenta.group(3).strip()
            miles = lambda n: f"{n:,}".replace(",", ".")  # noqa: E731
            self.t(x, y + 26, miles(fragmentos), 44, b=True, ancho=w)
            y = self._p(x, y + 56, w, f"fragmentos de {miles(archivos)} archivos y commits, guardados por su significado")
            if resto:
                y = self._p(x, y + 4, w, resto[:1].upper() + resto[1:], HIELO)
        return self._botones(x, y + 14, w, (("revisar documentos", "Revisar ahora", lambda: (self.app._tool_knowledge_update(), self.refrescar()), "actualizar", True, True),))

    def _t_preguntas(self, x, y, w) -> float:
        y = self._titulo(x, y, w, "Preguntale")
        for frase in PREGUNTAS:
            self.l(x, y, x + w, y, color=LINEA)
            y = self._p(x, y + 12, w, f"«{frase}»", HIELO, 2, 16) + 12
        return self._p(x, y, w, "No hace falta que recuerdes las palabras exactas.")

    # --- Sumar un programa a una lista ----------------------------------------------------------------------

    def _empezar_a_agregar(self, lista: str) -> None:
        self.nuevo.delete(0, "end")
        self._cambiar(agregando=lista)
        self.nuevo.focus_set()

    def _agregar(self) -> None:
        lista, nombre = self.m.agregando, " ".join(self.nuevo.get().replace(",", " ").split())
        if nombre and lista == "pausa":
            self._guardar_pausa([*self.m.datos["programas"], nombre])
        elif nombre and lista == "cerrar":
            self._guardar_cerrar([*self.m.datos["cerrar"], nombre])
        self._cambiar(agregando="")
        self.lienzo.focus_set()


def en_palabras(fecha: str) -> str:
    """«2026-01-05 10:20» → «5 de enero de 2026, 10:20»."""
    m = re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)(?: (\d\d:\d\d))?", fecha.strip())
    if not m or not 1 <= int(m.group(2)) <= 12:
        return fecha
    mes = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split()[int(m.group(2)) - 1]
    return f"{int(m.group(3))} de {mes} de {m.group(1)}" + (f", {m.group(4)}" if m.group(4) else "")


def tramos(desde: str, hasta: str) -> list[tuple[float, float]]:
    """La parte del día que va de ``desde`` a ``hasta`` («HH:MM»), de 0 a 1; si pasa la medianoche, son dos."""
    try:
        a, b = ((int(h) * 60 + int(m)) / 1440 for h, m in (x.split(":") for x in (desde, hasta)))
    except ValueError:
        return []
    if a == b:
        return [(0.0, 1.0)]
    return [(a, b)] if a < b else [(0.0, b), (a, 1.0)]
