"""Pantalla de inicio (2026-12-04, diseño «Puente de mando» elegido por el usuario).

Sin la barra lateral (la saca ``_show_page``): cabecera propia, saludo con la hora y el clima, y una grilla
de dos columnas con alturas atadas como pidió el usuario:

    SISTEMA (filas 1–2)            | BUENOS DÍAS (fila 1)
                                   | AURICULARES · PRÓXIMO (fila 2)
    SERVICIOS (fila 3)             | SONANDO AHORA (fila 3, mismo alto que Servicios)

y abajo un dock con los íconos de las secciones. Los datos llegan cada 5 s en ``jarvis_dashboard.DatosPanel``
(``pintar``); el reloj se actualiza solo. Solo colores del tema (``jarvis_theme``), así el cambio de tema
en vivo los recolorea.
"""

from __future__ import annotations

import logging
import time
import tkinter as tk
from tkinter import font as tkfont, ttk
from datetime import datetime

import jarvis_fuentes as fu
import jarvis_theme as t
import jarvis_ui_kit as kit

DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre")
# Tele y cámaras están dentro de AURA (la insignia de arriba, 2026-12-15); sonido es el audio de la PC.
DOCK = (("chat", "CHAT"), ("rutinas", "RUTINAS"), ("juegos", "JUEGOS"), ("sonido", "SONIDO"), ("claude", "CLAUDE"), ("sistema", "SISTEMA"), ("red", "RED"), ("programas", "PROGRAMAS"),
        ("mensajeria", "MENSAJES"), ("tareas", "TAREAS"), ("ajustes", "AJUSTES"))
_TIPOS = {"titulo": fu.TITULOS, "titulo_m": fu.TITULOS_MEDIA, "texto": fu.TEXTO, "texto_m": fu.TEXTO_MEDIA,
          "mono": fu.MONO, "mono_m": fu.MONO_MEDIA}


def F(tipo: str, tam: int, *estilo: str) -> tuple:
    """Fuente del diseño (Space Grotesk / Inter / JetBrains Mono), con respaldo de Windows (2026-12-04)."""
    return (fu.familia(_TIPOS[tipo]), tam, *estilo)


class _Pastilla(kit.TextoDeslizante):
    """El estado de la cabecera de Inicio: mide lo que su texto (hasta el lugar libre de la fila) y, si no entra,
    se desliza como el título de «Sonando ahora»."""

    MINIMO = 60

    def __init__(self, padre: tk.Misc, fila: tk.Frame, **opciones) -> None:
        super().__init__(padre, **opciones)
        self._fila = fila
        fila.bind("<Configure>", lambda _e: kit.postergar(self, self.ajustar_ancho, 60, clave="pastilla"), add="+")
        self.after_idle(self.ajustar_ancho)

    def configure(self, cnf=None, **kw):
        resultado = super().configure(cnf, **kw)
        if "text" in kw or "font" in kw or (cnf and ("text" in cnf or "font" in cnf)):
            self.after_idle(self.ajustar_ancho)
        return resultado

    config = configure

    def ajustar_ancho(self) -> None:
        if not self.winfo_exists() or not self._fila.winfo_exists():
            return
        marco = self.master
        import re

        otros = sum(hijo.winfo_reqwidth() + sum(int(n) for n in re.findall(r"\d+", str(hijo.pack_info().get("padx", 0))))
                    for hijo in self._fila.winfo_children() if hijo is not marco and hijo.winfo_manager() == "pack")
        relleno = marco.winfo_reqwidth() - self.winfo_reqwidth()
        libre = self._fila.winfo_width() - otros - relleno - 24
        ancho = max(self.MINIMO, min(self._medir().measure(self.cget("text")) + 2, libre))
        if int(self.cget("width")) != ancho:
            tk.Canvas.configure(self, width=ancho)


# --- Lógica sin Tk ---------------------------------------------------------------------------------------

# Saludo (2026-12-11): antes iba fijo a 40 y en ventanas angostas el reloj lo tapaba («Buenas noches, Ezequie»).
SALUDO_MAX, SALUDO_MIN = 32, 16
ORBE_INICIO = 52  # px (por la escala) del orbe chico junto a J.A.R.V.I.S.


def tamano_saludo(medir, texto: str, ancho: int, maximo: int = SALUDO_MAX, minimo: int = SALUDO_MIN) -> int:
    """El tamaño más grande, de ``maximo`` a ``minimo``, con el que ``texto`` entra en ``ancho`` píxeles.
    ``medir(texto, tamaño)`` devuelve el ancho en píxeles."""
    for tam in range(maximo, minimo - 1, -1):
        if medir(texto, tam) <= ancho:
            return tam
    return minimo


def fecha_larga(ahora: datetime) -> str:
    return f"{DIAS[ahora.weekday()]} {ahora.day} de {MESES[ahora.month - 1]}".upper()


def tiempo_encendida(segundos: float) -> str:
    horas, resto = divmod(int(max(0, segundos)), 3600)
    if horas >= 24:
        return f"{horas // 24} d {horas % 24} h"
    return f"{horas} h {resto // 60:02d} min"


def clima_para_tarjeta(clima: str | None) -> tuple[str, str]:
    """(principal, detalle) para «Buenos días». «Ahora en Rosario, Santa Fe, Argentina: 19 °C
    (sensación 20 °C), nublado… Hoy: mínima 16 °C…» → («19 °C (sensación 20 °C), nublado…»,
    «Rosario · Hoy: mínima 16 °C…»)."""
    if not clima:
        return "Sin datos del clima.", "Decime «mi ciudad es …» para verlo acá."
    partes = [p.strip() for p in clima.replace("\n", ". ").split(". ") if p.strip()]
    principal, resto = partes[0], partes[1:]
    lugar = ""
    if ":" in principal:
        lugar, principal = (x.strip() for x in principal.split(":", 1))
        lugar = lugar.removeprefix("Ahora en ").split(",")[0].strip()
    detalle = " · ".join(x.rstrip(".") for x in ([lugar] if lugar else []) + resto[:2])
    return principal.rstrip(".") + ".", detalle


def pronostico_corto(detalle: str) -> str:
    """«Rosario · Hoy: mínima 16 °C y máxima 23 °C, probabilidad de lluvia 25 %» → «Mín 16 °C · Máx 23 °C ·
    Lluvia 25 %» (sin el lugar). Si no tiene esa forma, el texto tal cual."""
    import re

    minima = re.search(r"m[ií]nima\s+(-?\d+\s*°\s*[CF])", detalle)
    maxima = re.search(r"m[aá]xima\s+(-?\d+\s*°\s*[CF])", detalle)
    lluvia = re.search(r"lluvia\s+(\d+\s*%)", detalle)
    partes = [f"Mín {minima.group(1)}" if minima else "", f"Máx {maxima.group(1)}" if maxima else "",
              f"Lluvia {lluvia.group(1)}" if lluvia else ""]
    corto = " · ".join(p for p in partes if p)
    return corto or detalle


def nombre_usuario() -> str:
    """El nombre de pila para el saludo: preferencia «nombre_usuario» o el de la cuenta de Windows."""
    try:
        import jarvis_core

        guardado = jarvis_core.obtener_preferencia("nombre_usuario")
        if guardado:
            return guardado.strip()
    except Exception:
        pass
    import os

    cuenta = os.environ.get("USERNAME", "")
    primero = cuenta.replace(".", " ").replace("_", " ").split()
    return primero[0].capitalize() if primero and primero[0].isalpha() else ""


def fraccion_del_dia(ahora: datetime, sol: tuple[str, str] | None) -> float:
    """0 al salir el sol, 1 al ponerse (fuera de [0, 1]: de noche). Sin horas, de 6 a 20 h."""
    def minutos(hhmm: str) -> int:
        h, m = hhmm.split(":")
        return int(h) * 60 + int(m)

    try:
        salida, puesta = (minutos(sol[0]), minutos(sol[1])) if sol else (6 * 60, 20 * 60)
    except (ValueError, IndexError):
        salida, puesta = 6 * 60, 20 * 60
    return (ahora.hour * 60 + ahora.minute - salida) / max(1, puesta - salida)


def fraccion_de_la_noche(ahora: datetime, sol: tuple[str, str] | None) -> float:
    """0 al ponerse el sol, 1 al salir al día siguiente (la luna en el arco, 2026-12-06: de noche el sol
    quedaba quieto en el medio). Sin horas, de 20 a 6 h."""
    def minutos(hhmm: str) -> int:
        h, m = hhmm.split(":")
        return int(h) * 60 + int(m)

    try:
        salida, puesta = (minutos(sol[0]), minutos(sol[1])) if sol else (6 * 60, 20 * 60)
    except (ValueError, IndexError):
        salida, puesta = 6 * 60, 20 * 60
    ahora_min = ahora.hour * 60 + ahora.minute
    duracion = max(1, 24 * 60 - (puesta - salida))
    pasado = ahora_min - puesta if ahora_min >= puesta else ahora_min + 24 * 60 - puesta
    return min(1.0, max(0.0, pasado / duracion))


# Una luna nueva conocida (6/1/2000 18:14 UTC) y el mes sinódico: alcanza para dibujar la fase.
_LUNA_NUEVA = datetime(2000, 1, 6, 18, 14)
MES_LUNAR = 29.530588853


def fase_lunar(momento: datetime) -> float:
    """0 = luna nueva, 0,5 = llena, cerca de 1 = vuelve a nueva (crece hasta 0,5 y después mengua)."""
    dias = (momento - _LUNA_NUEVA).total_seconds() / 86400
    return (dias % MES_LUNAR) / MES_LUNAR


def proximos(recordatorios: list[str], rutinas: list[str]) -> list[tuple[str, str]]:
    """[(icono, texto)] en orden: primero los recordatorios, después las rutinas."""
    return [("⏰", r) for r in recordatorios] + [("⏱", r) for r in rutinas]


def segmentos_bateria(porcentaje: int | None, total: int = 10) -> int:
    if porcentaje is None:
        return 0
    return max(0, min(total, round(porcentaje / 100 * total)))


def servicios(datos, app) -> list[tuple[str, bool | None]]:
    """[(nombre, ok)]: True en línea, False con problema, None = sin configurar / iniciando."""
    import jarvis_hardware as hw

    voz = getattr(app, "_voice_services_ready", None)
    movil = getattr(app, "mobile", None)
    tele = getattr(getattr(app, "tv", None), "estado", None)
    if tele is None or not getattr(tele, "vinculada", False):
        tele_ok, tele_nombre = None, "Tele"
    elif not tele.conectada or tele.encendida is False:
        tele_ok, tele_nombre = None, "Tele · apagada"
    else:
        tele_ok, tele_nombre = True, "Tele"
    camaras = _cantidad_camaras(app)
    return [
        ("Ollama", bool(datos.ollama_ok)),
        ("Voz", None if voz is None else bool(voz)),
        ("Sensores", not hw.sensores.error),
        ("App del celular", bool(movil is not None and movil.activo())),
        (f"Cámaras · {camaras}" if camaras else "Cámaras", True if camaras else None),
        (tele_nombre, tele_ok),
    ]


def _cantidad_camaras(app) -> int:
    central = app.__dict__.get("_central_camaras")
    if central is not None:
        return len(central.camaras)
    try:
        import json

        import jarvis_camaras

        return len(json.loads(jarvis_camaras.ruta_config().read_text(encoding="utf-8")).get("camaras", []))
    except (OSError, ValueError):
        return 0


# --- Vista ------------------------------------------------------------------------------------------------

def _rotulo(padre: tk.Misc, texto: str, fondo: str | None = None, fg: str | None = None) -> tk.Label:
    return tk.Label(padre, text=texto, bg=fondo or t.PANEL, fg=fg or t.MUTED, font=F("mono", 9, "bold"), anchor="w")


class BotonRedondo(tk.Canvas):
    """Botón circular con el símbolo dibujado (2026-12-04: los caracteres ⏮ ⏯ ⏭ se veían «muy básicos»).
    ``lleno``: relleno de acento (play/pausa); si no, solo el borde."""

    def __init__(self, padre: tk.Misc, lado: int, lleno: bool, accion: str, comando) -> None:
        super().__init__(padre, width=lado, height=lado, bg=t.PANEL, highlightthickness=0, bd=0, cursor="hand2")
        self.lado, self.lleno, self.simbolo, self._encima = lado, lleno, accion, False
        self.bind("<Button-1>", lambda _e: comando())
        self.bind("<Enter>", lambda _e: self._hover(True))
        self.bind("<Leave>", lambda _e: self._hover(False))
        self.dibujar()

    def tamano(self, lado: int) -> None:
        if lado != self.lado:
            self.lado = lado
            self.configure(width=lado, height=lado)
            self.dibujar()

    def _hover(self, encima: bool) -> None:
        self._encima = encima
        self.dibujar()

    def poner(self, simbolo: str) -> None:
        if simbolo != self.simbolo:
            self.simbolo = simbolo
            self.dibujar()

    def dibujar(self) -> None:
        self.delete("all")
        l, m = self.lado, 1
        if self.lleno:
            self.create_oval(m, m, l - m, l - m, fill=t.TEXT if self._encima else t.CYAN, outline="")
            tinta = t.BG
        else:
            self.create_oval(m, m, l - m, l - m, fill=t.HOVER if self._encima else t.PANEL,
                             outline=t.BORDER_STRONG, width=1)
            tinta = t.TEXT
        c, k = l / 2, l / 2 * 0.36  # centro y medio tamaño del símbolo
        if self.simbolo in ("pause", "toggle"):
            ancho = k * 0.42
            for x in (c - k * 0.55, c + k * 0.55):
                self.create_rectangle(x - ancho / 2, c - k, x + ancho / 2, c + k, fill=tinta, outline="")
        elif self.simbolo == "play":
            self.create_polygon(c - k * 0.7, c - k, c - k * 0.7, c + k, c + k, c, fill=tinta, outline="")
        elif self.simbolo in ("previous", "next"):
            signo = 1 if self.simbolo == "next" else -1
            barra = c + signo * k
            self.create_rectangle(barra - k * 0.16, c - k * 0.85, barra + k * 0.16, c + k * 0.85, fill=tinta, outline="")
            punta, base = c + signo * k * 0.8, c - signo * k * 0.9
            self.create_polygon(base, c - k * 0.85, base, c + k * 0.85, punta, c, fill=tinta, outline="")


class Inicio:
    def __init__(self, app, page: tk.Frame) -> None:
        self.app = app
        e = self.e = kit.escala(page)
        self._disco_claves: list[str] | None = None
        self._icono_color = ""
        self._datos = None
        self._iconos_tarjetas: list[tuple[tk.Label, str]] = []
        self.retirada = False

        lienzo = tk.Canvas(page, bg=t.BG, highlightthickness=0, bd=0)
        lienzo.pack(fill="both", expand=True)
        barra = ttk.Scrollbar(page, orient="vertical", command=lienzo.yview, style="Jarvis.Vertical.TScrollbar")
        lienzo.configure(yscrollcommand=barra.set)
        cuerpo = tk.Frame(lienzo, bg=t.BG, padx=round(40 * e), pady=round(28 * e))
        item = lienzo.create_window((0, 0), window=cuerpo, anchor="nw")
        cuerpo.jarvis_scroll = lienzo

        # Un listón invisible del alto de la ventana hace que el cuerpo la llene, sin fijarle el alto: fijo, si el
        # contenido se achicaba no llegaba ningún <Configure> y las tarjetas quedaban estiradas (2026-12-26).
        liston = tk.Frame(cuerpo, bg=t.BG, width=1, height=1)
        liston.grid(row=0, column=1, rowspan=4, sticky="n")

        def ajustar(_e=None) -> None:
            # Ocupa todo el alto disponible (para que la grilla reparta); si no entra, se desplaza.
            libre = max(1, lienzo.winfo_height() - 2 * round(28 * e))
            if int(liston.cget("height")) != libre:
                liston.configure(height=libre)
            lienzo.itemconfigure(item, width=lienzo.winfo_width())
            alto = max(lienzo.winfo_height(), cuerpo.winfo_reqheight())
            lienzo.configure(scrollregion=(0, 0, lienzo.winfo_width(), alto))
            # La barra va encima del margen derecho (no le saca ancho) y solo si hay algo más abajo.
            if cuerpo.winfo_reqheight() > lienzo.winfo_height() + 1:
                barra.place(relx=1.0, rely=0, relheight=1.0, anchor="ne")
            else:
                barra.place_forget()
                lienzo.yview_moveto(0)

        self._ajustar_alto = ajustar
        lienzo.bind("<Configure>", ajustar, add="+")
        cuerpo.bind("<Configure>", lambda _e: kit.postergar(lienzo, ajustar, 40, clave="inicio"), add="+")
        cuerpo.grid_columnconfigure(0, weight=1)
        cuerpo.grid_rowconfigure(2, weight=1)
        self.cuerpo = cuerpo
        self._angosto = False
        cuerpo.bind("<Configure>", lambda ev: kit.postergar(cuerpo, lambda w=ev.width: self._al_ancho(w), 80,
                                                            clave="angosto"), add="+")
        self._factor_letra = 1.0
        # Al volver a Inicio (o salir de la bandeja) puede no llegar un <Configure> con la vista ya visible.
        cuerpo.bind("<Map>", lambda _ev: kit.postergar(cuerpo, lambda: self._letras_al_ancho(cuerpo.winfo_width()),
                                                        80, clave="letras"), add="+")
        cuerpo.bind("<Configure>", lambda ev: kit.postergar(cuerpo, lambda w=ev.width: self._letras_al_ancho(w), 80,
                                                            clave="letras"), add="+")

        self._cabecera(cuerpo)
        self._saludo(cuerpo)
        grilla = tk.Frame(cuerpo, bg=t.BG)
        grilla.grid(row=2, column=0, sticky="nsew", pady=(round(24 * e), round(24 * e)))
        grilla.grid_columnconfigure((0, 1), weight=1, uniform="col")
        # Filas 1 y 2 iguales (Buenos días y Auriculares/Próximo = la mitad de Sistema); la 3, Servicios
        # y Sonando ahora, del mismo alto.
        grilla.grid_rowconfigure((0, 1), weight=1, uniform="fila", minsize=round(170 * e))
        grilla.grid_rowconfigure(2, minsize=round(132 * e))
        hueco = round(8 * e)
        self._sistema(grilla).grid(row=0, column=0, rowspan=2, sticky="nsew", padx=(0, hueco), pady=(0, hueco * 2))
        self._servicios(grilla).grid(row=2, column=0, sticky="nsew", padx=(0, hueco))
        self._buenos_dias(grilla).grid(row=0, column=1, sticky="nsew", padx=(hueco, 0), pady=(0, hueco))
        par = tk.Frame(grilla, bg=t.BG)
        par.grid(row=1, column=1, sticky="nsew", padx=(hueco, 0), pady=(hueco, hueco * 2))
        par.grid_columnconfigure((0, 1), weight=1, uniform="par")
        par.grid_rowconfigure(0, weight=1)
        self._auriculares(par).grid(row=0, column=0, sticky="nsew", padx=(0, hueco))
        self._proximo(par).grid(row=0, column=1, sticky="nsew", padx=(hueco, 0))
        self._sonando(grilla).grid(row=2, column=1, sticky="nsew", padx=(hueco, 0))
        self._dock(cuerpo)
        self._iconos_dock()
        self.reloj()

    # --- Piezas ------------------------------------------------------------------------------------

    def _tarjeta(self, padre: tk.Misc, fondo: str | None = None, borde: str | None = None) -> tk.Frame:
        return tk.Frame(padre, bg=fondo or t.PANEL, padx=round(22 * self.e), pady=round(18 * self.e),
                        highlightthickness=1, highlightbackground=borde or t.BORDER)

    def _encabezado(self, tarjeta: tk.Frame, texto: str, icono: str | None = None, fondo: str | None = None,
                    fg: str | None = None) -> tuple[tk.Frame, tk.Label]:
        fila = tk.Frame(tarjeta, bg=fondo or t.PANEL)
        fila.pack(fill="x")
        rotulo = _rotulo(fila, texto, fondo=fondo, fg=fg)
        rotulo.pack(side="left")
        if icono:
            imagen = tk.Label(fila, bg=fondo or t.PANEL)
            imagen.pack(side="right")
            self._iconos_tarjetas.append((imagen, icono))
        return fila, rotulo

    def _cabecera(self, cuerpo: tk.Frame) -> None:
        app = self.app
        fila = tk.Frame(cuerpo, bg=t.BG)
        fila.grid(row=0, column=0, sticky="ew")
        tk.Label(fila, text="J.A.R.V.I.S.", bg=t.BG, fg=t.CYAN, font=F("titulo", 16, "bold")).pack(side="left")
        # 2026-12-15 (pedido del usuario): el orbe en chico, para ver si Jarvis escucha; reacciona a la voz igual
        # que el grande (jarvis_orbe) y tocarlo también graba una orden.
        lado = round(ORBE_INICIO * self.e)
        app.home_orb_canvas = tk.Canvas(fila, width=lado, height=lado, bg=t.BG, highlightthickness=0,
                                        cursor="hand2")
        app.home_orb_canvas.pack(side="left", padx=(round(10 * self.e), 0))
        app.home_orb_canvas.bind("<Button-1>", app._on_orb_click)
        # AURA al lado de Jarvis (2026-12-15, pedido del usuario): siempre a la vista, como el orbe.
        import jarvis_ui_aura

        tk.Frame(fila, bg=t.BORDER_STRONG, width=1, height=round(34 * self.e)).pack(
            side="left", padx=(round(16 * self.e), round(14 * self.e)))
        jarvis_ui_aura.Insignia(fila, app, fuente=F("titulo", 16, "bold")).pack(side="left")
        import jarvis_ui_notificaciones

        # Los botones se abrevian, o siguen en otra línea, si no entran (2026-12-18).
        acciones = kit.FilaFluida(fila, alineada="e", sola=False)
        acciones.pack(side="right", padx=(8, 0))
        acciones.agregar(app._ui_button(acciones, "?  COMANDOS", app._show_commands_help, fg=t.MUTED),
                         ("?  COMANDOS", "?"))
        acciones.agregar(app._ui_button(acciones, "▣  COMPACTO", app._enter_compact_mode), ("▣  COMPACTO", "▣"))
        self.campana = jarvis_ui_notificaciones.Campana(acciones, app, escala=self.e)
        acciones.agregar(self.campana.marco)
        # El estado se desliza si no entra, como el título de «Sonando ahora» (2026-12-15, pedido del usuario:
        # «Detecté una persona en la cámara del frente» se cortaba).
        marco = tk.Frame(fila, bg=t.BG, padx=round(14 * self.e), pady=round(6 * self.e), highlightthickness=1,
                         highlightbackground=t.BORDER_STRONG)
        marco.pack(side="right", padx=(0, round(8 * self.e)))
        self.estado = _Pastilla(marco, fila, text="●  LISTO", bg=t.BG, fg=t.CYAN, font=F("mono", 9, "bold"))
        self.estado.pack()
        app.home_status = self.estado

        def ajustar_acciones() -> None:
            if fila.winfo_width() <= 1:
                return
            fijos = sum(hijo.winfo_reqwidth() + round(16 * self.e) for hijo in fila.winfo_children()
                        if hijo not in (acciones, marco))
            acciones.acomodar(fila.winfo_width() - fijos - round((_Pastilla.MINIMO + 60) * self.e))
            self.estado.ajustar_ancho()

        acciones.al_cambiar = ajustar_acciones
        fila.bind("<Configure>", lambda _e: kit.postergar(fila, ajustar_acciones, 30, clave="acciones"), add="+")

    def _saludo(self, cuerpo: tk.Frame) -> None:
        app, e = self.app, self.e
        fila = tk.Frame(cuerpo, bg=t.BG)
        fila.grid(row=1, column=0, sticky="ew", pady=(round(18 * e), 0))
        fila.grid_columnconfigure(0, weight=1)
        izquierda = tk.Frame(fila, bg=t.BG)
        izquierda.grid(row=0, column=0, sticky="sw")
        app.home_date = tk.Label(izquierda, text="", bg=t.BG, fg=t.MUTED, font=F("mono", 10), anchor="w")
        app.home_date.pack(anchor="w")
        app.home_greet = tk.Label(izquierda, text="", bg=t.BG, fg=t.TEXT, font=F("titulo_m", SALUDO_MAX), anchor="w")
        app.home_greet.pack(anchor="w")
        # El reloj, como en el diseño: grande y del color de acento (el clima va en «Buenos días»).
        app.home_clock = tk.Label(fila, text="--:--", bg=t.BG, fg=t.CYAN, font=F("titulo_m", 66))
        app.home_clock.grid(row=0, column=1, sticky="se")
        self._fila_saludo = fila
        self._tam_saludo = SALUDO_MAX
        self._medidor_saludo = None
        fila.bind("<Configure>", lambda _e: kit.postergar(fila, self._ajustar_saludo, 60, clave="saludo"), add="+")

    def _ajustar_saludo(self) -> None:
        """El saludo, del tamaño más grande que entra al lado del reloj sin que este lo tape."""
        saludo, reloj = getattr(self.app, "home_greet", None), getattr(self.app, "home_clock", None)
        if saludo is None or reloj is None or not saludo.winfo_exists() or not saludo.cget("text"):
            return
        ancho = self._fila_saludo.winfo_width() - reloj.winfo_reqwidth() - round(24 * self.e)
        if ancho <= 1:
            return
        if self._medidor_saludo is None:
            import tkinter.font as tkfont

            self._medidor_saludo = tkfont.Font(root=saludo, family=fu.familia(fu.TITULOS_MEDIA), size=SALUDO_MAX)
        medidor = self._medidor_saludo

        def medir(texto: str, tam: int) -> int:
            medidor.configure(size=tam)
            return medidor.measure(texto)

        maximo = max(SALUDO_MIN, round(SALUDO_MAX * getattr(self, "_factor_letra", 1.0)))
        tam = tamano_saludo(medir, saludo.cget("text"), ancho, maximo)
        if tam != self._tam_saludo:
            self._tam_saludo = tam
            saludo.configure(font=F("titulo_m", tam))

    def _sistema(self, padre: tk.Misc) -> tk.Frame:
        e = self.e
        tarjeta = self._tarjeta(padre)
        arriba = tk.Frame(tarjeta, bg=t.PANEL)
        arriba.pack(fill="x")
        _rotulo(arriba, "SISTEMA").pack(side="left")
        self.sistema_hora = tk.Label(arriba, text="", bg=t.PANEL, fg=t.MUTED, font=F("mono", 9))
        self.sistema_hora.pack(side="right")
        medidores = tk.Frame(tarjeta, bg=t.PANEL)
        medidores.pack(fill="x", pady=(round(14 * e), 0))
        medidores.grid_columnconfigure((0, 1, 2), weight=1, uniform="med")
        self.medidores = {}
        for i, clave in enumerate(("CPU", "GPU", "RAM")):
            caja = tk.Frame(medidores, bg=t.PANEL_LIGHT, padx=round(10 * e), pady=round(10 * e))
            caja.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else round(6 * e), 0 if i == 2 else round(6 * e)))
            lado = round(78 * e)
            anillo = tk.Canvas(caja, width=lado, height=lado, bg=t.PANEL_LIGHT, highlightthickness=0, bd=0)
            anillo.pack(side="left")
            textos = tk.Frame(caja, bg=t.PANEL_LIGHT)
            textos.pack(side="left", fill="x", expand=True, padx=(round(10 * e), 0))
            nombre = tk.Label(textos, text=clave, bg=t.PANEL_LIGHT, fg=t.CYAN, font=F("mono", 10, "bold"), anchor="w")
            nombre.pack(anchor="w")
            linea1 = tk.Label(textos, text="…", bg=t.PANEL_LIGHT, fg=t.TEXT, font=F("texto", 11), anchor="w")
            linea1.pack(anchor="w", pady=(round(4 * e), 0))
            linea2 = tk.Label(textos, text="", bg=t.PANEL_LIGHT, fg=t.MUTED, font=F("texto", 9), anchor="w")
            linea2.pack(anchor="w")
            self.medidores[clave] = (anillo, nombre, linea1, linea2)
        fichas = tk.Frame(tarjeta, bg=t.PANEL)
        fichas.pack(fill="x", pady=(round(14 * e), 0))
        fichas.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="ficha")
        self.fichas = {}
        for i, clave in enumerate(("MEMORIA GPU", "PUNTO CALIENTE", "ENCENDIDA", "MODELO IA")):
            caja = tk.Frame(fichas, bg=t.PANEL, padx=round(10 * e), pady=round(8 * e), highlightthickness=1,
                            highlightbackground=t.BORDER)
            caja.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else round(5 * e), 0 if i == 3 else round(5 * e)))
            tk.Label(caja, text=clave, bg=t.PANEL, fg=t.MUTED, font=F("mono", 8), anchor="w").pack(anchor="w")
            valor = tk.Label(caja, text="…", bg=t.PANEL, fg=t.TEXT, font=F("titulo_m", 12), anchor="w")
            valor.pack(anchor="w", pady=(round(2 * e), 0))
            self.fichas[clave] = valor
        _rotulo(tarjeta, "DISCOS").pack(anchor="w", pady=(round(16 * e), round(6 * e)))
        self.discos = tk.Frame(tarjeta, bg=t.PANEL)
        self.discos.pack(fill="x")
        self.nota = tk.Label(tarjeta, text="", bg=t.PANEL, fg=t.MUTED, font=F("texto", 8), anchor="w", justify="left")
        self.nota.pack(side="bottom", anchor="w", fill="x")
        return tarjeta

    def _servicios(self, padre: tk.Misc) -> tk.Frame:
        tarjeta = self._tarjeta(padre)
        _fila, self.servicios_titulo = self._encabezado(tarjeta, "SERVICIOS", "servidor")
        rejilla = tk.Frame(tarjeta, bg=t.PANEL)
        rejilla.pack(fill="both", expand=True, pady=(round(12 * self.e), 0))
        rejilla.grid_columnconfigure((0, 1, 2), weight=1, uniform="srv")
        self.servicios_chips = []
        for i in range(6):
            chip = tk.Frame(rejilla, bg=t.PANEL_LIGHT, padx=round(10 * self.e), pady=round(6 * self.e))
            chip.grid(row=i // 3, column=i % 3, sticky="ew", padx=round(4 * self.e), pady=round(4 * self.e))
            punto = tk.Label(chip, text="●", bg=t.PANEL_LIGHT, fg=t.MUTED, font=F("texto", 8))
            punto.pack(side="left")
            nombre = tk.Label(chip, text="…", bg=t.PANEL_LIGHT, fg=t.TEXT, font=F("texto", 10), anchor="w")
            nombre.pack(side="left", padx=(round(6 * self.e), 0))
            self.servicios_chips.append((punto, nombre))
        return tarjeta

    def _buenos_dias(self, padre: tk.Misc) -> tk.Frame:
        e = self.e
        tarjeta = self._tarjeta(padre, fondo=t.PANEL_LIGHT, borde=t.BORDER_STRONG)
        self.sol = tk.Canvas(tarjeta, width=round(190 * e), height=round(120 * e), bg=t.PANEL_LIGHT,
                             highlightthickness=0, bd=0)
        self.sol.pack(side="right", padx=(round(16 * e), 0))
        texto = tk.Frame(tarjeta, bg=t.PANEL_LIGHT)
        texto.pack(side="left", fill="both", expand=True)
        fila, _ = self._encabezado(texto, "BUENOS DÍAS", fondo=t.PANEL_LIGHT, fg=t.TEXT)
        self.bd_auto = tk.Label(fila, text="", bg=t.PANEL_LIGHT, fg=t.MUTED, font=F("mono", 9))
        self.bd_auto.pack(side="left", padx=(round(10 * e), 0))
        self.bd_titulo = tk.Label(texto, text="Tu resumen de la mañana", bg=t.PANEL_LIGHT, fg=t.TEXT,
                                  font=F("titulo_m", 15), anchor="w", justify="left")
        self.bd_titulo.pack(anchor="w", fill="x", pady=(round(10 * e), 0))
        self.bd_titulo.bind("<Configure>", lambda ev: self.bd_titulo.configure(wraplength=max(120, ev.width - 4)))
        # El clima, dentro de la tarjeta (pedido del usuario, 2026-12-04).
        self.clima1 = tk.Label(texto, text="Consultando el clima…", bg=t.PANEL_LIGHT, fg=t.TEXT, font=F("texto", 11),
                               anchor="w", justify="left")
        self.clima1.pack(anchor="w", fill="x", pady=(round(6 * e), 0))
        self.clima2 = tk.Label(texto, text="", bg=t.PANEL_LIGHT, fg=t.MUTED, font=F("texto", 10), anchor="w",
                               justify="left")
        self.clima2.pack(anchor="w", fill="x", pady=(round(2 * e), 0))
        for etiqueta in (self.clima1, self.clima2):
            etiqueta.bind("<Configure>", lambda ev, l=etiqueta: l.configure(wraplength=max(120, ev.width - 4)))
        self.app.home_weather = self.clima1
        boton = tk.Button(texto, text="▶  Escuchar el resumen", command=self._buenos_dias_ahora, bg=t.VIOLET,
                          fg=t.BG, activebackground=t.TEXT, activeforeground=t.BG, relief="flat", bd=0,
                          cursor="hand2", font=F("texto_m", 10), padx=round(18 * e), pady=round(9 * e))
        boton.pack(side="bottom", anchor="w", pady=(round(10 * e), 0))
        return tarjeta

    def _auriculares(self, padre: tk.Misc) -> tk.Frame:
        e = self.e
        tarjeta = self._tarjeta(padre)
        self._encabezado(tarjeta, "AURICULARES", "auriculares")
        tk.Label(tarjeta, text="Logitech G533", bg=t.PANEL, fg=t.TEXT, font=F("titulo_m", 15),
                 anchor="w").pack(anchor="w", pady=(round(12 * e), 0))
        self.aur_estado = tk.Label(tarjeta, text="…", bg=t.PANEL, fg=t.MUTED, font=F("texto", 10), anchor="w")
        self.aur_estado.pack(anchor="w")
        abajo = tk.Frame(tarjeta, bg=t.PANEL)
        abajo.pack(side="bottom", fill="x")
        self.aur_pct = tk.Label(abajo, text="", bg=t.PANEL, fg=t.TEXT, font=F("titulo_m", 15))
        self.aur_pct.pack(side="right", padx=(round(10 * e), 0))
        self.aur_barra = tk.Canvas(abajo, height=round(18 * e), bg=t.PANEL, highlightthickness=0, bd=0)
        self.aur_barra.pack(side="left", fill="x", expand=True)
        self.aur_barra.bind("<Configure>", lambda _e: self._dibujar_bateria())
        return tarjeta

    def _proximo(self, padre: tk.Misc) -> tk.Frame:
        e = self.e
        tarjeta = self._tarjeta(padre)
        self._encabezado(tarjeta, "PRÓXIMO", "calendario")
        self.prox_principal = tk.Label(tarjeta, text="…", bg=t.PANEL, fg=t.TEXT, font=F("titulo_m", 14),
                                       anchor="w", justify="left")
        self.prox_principal.pack(anchor="w", fill="x", pady=(round(12 * e), 0))
        self.prox_resto = tk.Label(tarjeta, text="", bg=t.PANEL, fg=t.MUTED, font=F("texto", 10), anchor="nw",
                                   justify="left")
        self.prox_resto.pack(anchor="w", fill="x", pady=(round(8 * e), 0))
        for etiqueta in (self.prox_principal, self.prox_resto):
            etiqueta.bind("<Configure>", lambda ev, l=etiqueta: l.configure(wraplength=max(80, ev.width - 4)))
        return tarjeta

    def _sonando(self, padre: tk.Misc) -> tk.Frame:
        e = self.e
        tarjeta = self._tarjeta(padre)
        lado = round(92 * e)
        self.portada = tk.Frame(tarjeta, width=lado, height=lado, bg=t.PANEL_LIGHT, highlightthickness=1,
                                highlightbackground=t.BORDER_STRONG)
        self.portada.pack(side="left")
        self.portada.pack_propagate(False)
        self.portada_icono = tk.Label(self.portada, bg=t.PANEL_LIGHT)
        self.portada_icono.place(relx=0.5, rely=0.5, anchor="center")
        controles = tk.Frame(tarjeta, bg=t.PANEL)
        controles.pack(side="right", padx=(round(12 * e), 0))
        self.botones_media = {}
        for accion, tam, lleno in (("previous", 44, False), ("toggle", 56, True), ("next", 44, False)):
            boton = BotonRedondo(controles, round(tam * e), lleno, accion, lambda a=accion: self._multimedia(a))
            boton.pack(side="left", padx=round(5 * e))
            self.botones_media[accion] = boton
        texto = tk.Frame(tarjeta, bg=t.PANEL)
        texto.pack(side="left", fill="both", expand=True, padx=(round(18 * e), 0))
        self.son_rotulo = _rotulo(texto, "SONANDO AHORA")
        self.son_rotulo.pack(anchor="w")
        # Si el título no entra, se desliza para mostrar lo que queda oculto (2026-12-11, pedido del usuario).
        self.son_titulo = kit.TextoDeslizante(texto, text="…", bg=t.PANEL, fg=t.TEXT, font=F("titulo_m", 16))
        self.son_titulo.pack(anchor="w", fill="x", pady=(round(8 * e), 0))
        self.son_artista = tk.Label(texto, text="", bg=t.PANEL, fg=t.MUTED, font=F("texto", 10), anchor="w")
        self.son_artista.pack(anchor="w", fill="x")
        # Volumen del sistema (2026-12-04, pedido del usuario): parlante, barra que se toca, arrastra o se
        # mueve con la rueda, y el porcentaje. Se aplica al soltar (no una orden por cada píxel).
        fila = tk.Frame(texto, bg=t.PANEL)
        fila.pack(anchor="w", fill="x", pady=(round(10 * e), 0))
        self.vol_icono = tk.Canvas(fila, width=round(20 * e), height=round(18 * e), bg=t.PANEL, highlightthickness=0,
                                   bd=0, cursor="hand2")
        self.vol_icono.pack(side="left")
        self.vol_icono.bind("<Button-1>", lambda _e: self._volumen_aplicar(0 if (self._volumen or 0) > 0 else
                                                                          (self._volumen_previo or 30)))
        self.vol_pct = tk.Label(fila, text="", bg=t.PANEL, fg=t.MUTED, font=F("mono", 9), width=5, anchor="e")
        self.vol_pct.pack(side="right")
        self.vol_barra = tk.Canvas(fila, height=round(14 * e), bg=t.PANEL, highlightthickness=0, bd=0, cursor="hand2")
        self.vol_barra.pack(side="left", fill="x", expand=True, padx=(round(8 * e), round(4 * e)))
        self.vol_barra.bind("<Configure>", lambda _e: self._dibujar_volumen())
        self.vol_barra.bind("<Button-1>", self._volumen_arrastre)
        self.vol_barra.bind("<B1-Motion>", self._volumen_arrastre)
        self.vol_barra.bind("<ButtonRelease-1>", lambda _e: self._volumen_aplicar(self._volumen))
        for widget in (self.vol_barra, self.vol_icono):
            widget.bind("<MouseWheel>", lambda ev: self._volumen_aplicar(
                max(0, min(100, (self._volumen or 0) + (2 if ev.delta > 0 else -2)))))
        self._volumen: int | None = None
        self._volumen_previo: int | None = None
        self._volumen_tocado = 0.0
        return tarjeta

    # --- Volumen del sistema ----------------------------------------------------------------------

    def _volumen_arrastre(self, evento) -> None:
        ancho = max(1, self.vol_barra.winfo_width())
        self._volumen = max(0, min(100, round(evento.x / ancho * 100)))
        self._volumen_tocado = time.monotonic()
        self._dibujar_volumen()

    def _volumen_aplicar(self, valor: int | None) -> None:
        if valor is None:
            return
        import threading

        import jarvis_audio_devices

        if valor == 0 and (self._volumen or 0) > 0:
            self._volumen_previo = self._volumen
        self._volumen = int(valor)
        self._volumen_tocado = time.monotonic()
        self._dibujar_volumen()

        def aplicar() -> None:
            try:
                jarvis_audio_devices.cambiar_volumen_sistema(int(valor))
            except Exception:
                logging.exception("No se pudo cambiar el volumen desde el inicio.")

        threading.Thread(target=aplicar, name="JarvisVolumenInicio", daemon=True).start()

    def _dibujar_volumen(self) -> None:
        valor = self._volumen
        c = self.vol_barra
        c.delete("all")
        ancho, alto = max(1, c.winfo_width()), int(c.cget("height"))
        grosor = max(3, round(4 * self.e))
        medio = alto / 2
        c.create_rectangle(0, medio - grosor / 2, ancho, medio + grosor / 2, fill=t.BORDER, outline="")
        if valor is not None:
            x = valor / 100 * ancho
            c.create_rectangle(0, medio - grosor / 2, x, medio + grosor / 2, fill=t.CYAN, outline="")
            r = alto / 2 - 1
            c.create_oval(x - r, medio - r, x + r, medio + r, fill=t.TEXT, outline="")
        self.vol_pct.configure(text="—" if valor is None else f"{valor} %")
        i = self.vol_icono
        i.delete("all")
        h = int(i.cget("height"))
        k = h / 18
        tinta = t.MUTED if not valor else t.TEXT
        i.create_polygon(1 * k, 6 * k, 5 * k, 6 * k, 10 * k, 2 * k, 10 * k, 16 * k, 5 * k, 12 * k, 1 * k, 12 * k,
                         fill=tinta, outline="")
        if not valor:
            i.create_line(13 * k, 6 * k, 19 * k, 12 * k, fill=t.ERROR, width=max(1, round(1.6 * k)))
            i.create_line(19 * k, 6 * k, 13 * k, 12 * k, fill=t.ERROR, width=max(1, round(1.6 * k)))
        else:
            for radio in ((4, 0) if valor < 50 else (4, 7)):
                if radio:
                    i.create_arc(10 * k - radio * k, 9 * k - radio * k, 10 * k + radio * k, 9 * k + radio * k,
                                 start=-45, extent=90, style="arc", outline=tinta, width=max(1, round(1.6 * k)))

    def _dock(self, cuerpo: tk.Frame) -> None:
        dock = tk.Frame(cuerpo, bg=t.PANEL, padx=round(6 * self.e), pady=round(6 * self.e), highlightthickness=1,
                        highlightbackground=t.BORDER)
        dock.grid(row=3, column=0)
        # Con una sección nueva (o la ventana angosta) sigue en otra línea en vez de salirse por los costados.
        marco, dock = dock, kit.FilaFluida(dock, separacion=4, fondo="PANEL", alineada="center", sola=False)
        dock.pack()
        dock.al_cambiar = lambda: dock.acomodar(
            max(200, cuerpo.winfo_width() - 2 * int(str(cuerpo.cget("padx"))) - 2 * int(str(marco.cget("padx"))) - 4))
        cuerpo.bind("<Configure>", lambda _e: kit.postergar(dock, dock.al_cambiar, 40, clave="fila"), add="+")
        self.dock = []
        for clave, texto in DOCK:
            boton = tk.Button(dock, text=texto, compound="top", command=lambda c=clave: self.app._show_page(c),
                              bg=t.PANEL, fg=t.MUTED, activebackground=t.HOVER, activeforeground=t.TEXT,
                              relief="flat", bd=0, cursor="hand2", font=F("mono", 8, "bold"),
                              width=round(70 * self.e), height=round(58 * self.e), padx=0, pady=round(4 * self.e))
            dock.agregar(boton)
            boton.bind("<Enter>", lambda _e, b=boton: b.configure(bg=t.HOVER), add="+")
            boton.bind("<Leave>", lambda _e, b=boton: b.configure(bg=t.PANEL), add="+")
            self.dock.append((clave, boton))

    def _ancho_dock(self) -> None:
        """Con ícono, el ancho del botón no mira su texto: «PROGRAMAS» perdía la última letra."""
        for _clave, boton in self.dock:
            texto = tkfont.Font(root=boton, font=boton.cget("font")).measure(boton.cget("text"))
            boton.configure(width=max(round((60 if self._angosto else 76) * self.e), texto + round(6 * self.e)))

    def _iconos_dock(self) -> None:
        if self._icono_color == t.CYAN:
            return
        self._icono_color = t.CYAN
        tam = round(22 * self.e)
        for etiqueta, nombre in self._iconos_tarjetas:
            try:
                etiqueta.configure(image=self.app._iconos().foto(nombre, t.CYAN, round(18 * self.e)))
            except Exception:
                logging.debug("Sin ícono %s.", nombre, exc_info=True)
        try:
            self.portada_icono.configure(image=self.app._iconos().foto("musica", t.BORDER_STRONG, round(34 * self.e)))
        except Exception:
            logging.debug("Sin ícono de música.", exc_info=True)
        for clave, boton in self.dock:
            try:
                boton.configure(image=self.app._iconos().foto(clave, t.CYAN, tam))
            except Exception:
                logging.debug("Sin ícono para %s en el dock.", clave, exc_info=True)

    # --- Ventana angosta (2026-12-04: Jarvis a media pantalla, con Claude al lado) -------------------

    ANCHO_ANGOSTO = 1250  # px a escala 1 del cuerpo del inicio: menos que eso, el modo compacto
    ANCHO_DISENO = 1500  # px a escala 1: con menos, las letras se achican (hasta kit.FACTOR_LETRA_MIN)

    def _letras_al_ancho(self, ancho: int) -> None:
        """Todas las letras del inicio siguen al ancho de la ventana (2026-12-11), y el saludo además se ajusta
        para entrar al lado del reloj."""
        if not self.cuerpo.winfo_exists() or not self.cuerpo.winfo_viewable():
            return  # oculta (otra página, ventana en la bandeja): el ancho no es el de verdad
        factor = kit.factor_letra(ancho, self.ANCHO_DISENO * self.e)
        if factor != self._factor_letra:
            self._factor_letra = factor
            self._escalar_letras()

    def _escalar_letras(self) -> None:
        if not self.cuerpo.winfo_exists():
            return
        saludo = getattr(self.app, "home_greet", None)
        kit.escalar_letras(self.cuerpo, self._factor_letra, excluir=(saludo,) if saludo is not None else ())
        self._ancho_dock()
        self._ajustar_saludo()


    def _al_ancho(self, ancho: int) -> None:
        angosto = ancho < self.ANCHO_ANGOSTO * self.e
        if angosto == self._angosto:
            return
        self._angosto = angosto
        e = self.e
        # Anillos: el texto debajo del anillo (al lado no entraba) y sin el segundo renglón.
        for anillo, nombre, linea1, linea2 in self.medidores.values():
            textos = nombre.master
            anillo.pack_forget()
            textos.pack_forget()
            lado = round((66 if angosto else 78) * e)
            anillo.configure(width=lado, height=lado)
            if angosto:
                anillo.pack(side="top")
                textos.pack(side="top", pady=(round(6 * e), 0))
                for etiqueta in (nombre, linea1):
                    etiqueta.pack_configure(anchor="center")
                linea2.pack_forget()
            else:
                anillo.pack(side="left")
                textos.pack(side="left", fill="x", expand=True, padx=(round(10 * e), 0))
                for etiqueta in (nombre, linea1):
                    etiqueta.pack_configure(anchor="w")
                linea2.pack(anchor="w")
        # Fichas: en una fila, con nombres cortos (de a dos no entraban los tres discos).
        cortos = {"MEMORIA GPU": "VRAM", "PUNTO CALIENTE": "PICO GPU", "ENCENDIDA": "ENCENDIDA", "MODELO IA": "IA"}
        for clave, valor in self.fichas.items():
            caja = valor.master
            caja.configure(padx=round((7 if angosto else 10) * e))
            caja.winfo_children()[0].configure(text=cortos[clave] if angosto else clave)
        # Buenos días: el arco más chico.
        self.sol.configure(width=round((130 if angosto else 190) * e), height=round((104 if angosto else 120) * e))
        # Buenos días: sin el título (en dos renglones no dejaba lugar al clima y al botón).
        if angosto:
            self.bd_titulo.pack_forget()
        elif not self.bd_titulo.winfo_ismapped():
            self.bd_titulo.pack(anchor="w", fill="x", pady=(round(10 * e), 0), before=self.clima1)
        self.clima1.pack_configure(pady=(round((12 if angosto else 6) * e), 0))
        # Próximo (2026-12-06, pedido del usuario): letra más chica. Con la grande, un título largo ocupaba seis
        # renglones, esa fila crecía y, como las dos filas de la derecha miden lo mismo y Sistema ocupa las dos,
        # Sistema quedaba con un hueco grande abajo.
        self.prox_principal.configure(font=F("titulo_m", 10 if angosto else 14))
        self.prox_resto.configure(font=F("texto", 8 if angosto else 10))
        self.prox_principal.pack_configure(pady=(round((6 if angosto else 12) * e), 0))
        self.prox_resto.pack_configure(pady=(round((4 if angosto else 8) * e), 0))
        # Dock: botones más angostos.
        self._ancho_dock()
        # Sonando ahora: sin la portada y con botones más chicos.
        if angosto:
            self.portada.pack_forget()
        elif not self.portada.winfo_ismapped():
            self.portada.pack(side="left", before=self.son_rotulo.master)
        for accion, (chico, grande) in (("previous", (34, 44)), ("toggle", (44, 56)), ("next", (34, 44))):
            self.botones_media[accion].tamano(round((chico if angosto else grande) * e))
        if self._datos is not None:
            self.pintar(self._datos)
        else:
            self._dibujar_sol(datetime.now())
        # El alto del contenido cambia con el modo (textos que se acomodan al ancho nuevo): recalcularlo,
        # si no quedaba el del modo anterior y el pie se iba de la pantalla.
        for espera in (60, 300, 800):
            self.cuerpo.after(espera, self._ajustar_alto)

    # --- Acciones ----------------------------------------------------------------------------------

    def _buenos_dias_ahora(self) -> None:
        self.app._start_direct_tool_action("morning_briefing", {}, "Inicio: escuchar el resumen de la mañana")

    def _multimedia(self, accion: str) -> None:
        self.app._start_direct_tool_action("media_control", {"action": accion}, f"Inicio: multimedia ({accion})")
        self.cuerpo.after(1200, self.app._refresh_home_now)

    # --- Datos -------------------------------------------------------------------------------------

    def reloj(self) -> None:
        reloj = getattr(self.app, "home_clock", None)
        if reloj is None or not reloj.winfo_exists() or self.retirada:
            return  # (2026-12-07) la vista vieja, rehecha por un cambio de escala, deja de andar
        import jarvis_dashboard

        ahora = datetime.now()
        reloj.configure(text=ahora.strftime("%H:%M"))
        self.app.home_date.configure(text=fecha_larga(ahora))
        nombre = nombre_usuario()
        texto = jarvis_dashboard.saludo(ahora.hour) + (f", {nombre}." if nombre else ".")
        if texto != self.app.home_greet.cget("text"):
            self.app.home_greet.configure(text=texto)
            self._ajustar_saludo()
        self._dibujar_sol(ahora)
        reloj.after(1000, self.reloj)

    def pintar(self, datos) -> None:
        import jarvis_hardware as hw

        if not self.cuerpo.winfo_exists():
            return
        self._datos = datos
        self._iconos_dock()
        self._sol = getattr(datos, "sol", None)
        self._dibujar_sol(datetime.now())
        uno, dos = clima_para_tarjeta(datos.clima)
        self.clima1.configure(text=uno)
        # A media pantalla, el pronóstico en corto (2026-12-04: entero no entraba y se cortaba).
        self.clima2.configure(text=pronostico_corto(dos) if self._angosto else dos)
        s = datos.salud
        self.sistema_hora.configure(text="ACTUALIZADO " + datetime.now().strftime("%H:%M:%S"))

        def grados(valor):
            return "sin dato" if valor is None else f"{valor:.0f} °C"

        cpu_nombre = (s.cpu_nombre or "").replace("AMD ", "").replace(" 8-Core Processor", "")
        self._medidor("CPU", s.cpu_carga, grados(s.cpu), cpu_nombre[:24],
                      alerta=s.cpu is not None and s.cpu >= hw.LIMITE_CPU)
        self._medidor("GPU", s.gpu_carga, grados(s.gpu), "Carga de la GPU",
                      alerta=s.gpu is not None and s.gpu >= hw.LIMITE_GPU)
        self._medidor("RAM", datos.ram_pct, datos.ram_texto or "…", "Memoria en uso", alerta=datos.ram_pct >= 90)
        vram = hw.vram_pct(s)
        self.fichas["MEMORIA GPU"].configure(
            text="sin dato" if vram is None else (f"{s.gpu_mem_usada / 1024:.1f}/{s.gpu_mem_total / 1024:.0f} GB"
                                                 if self._angosto else
                                                 f"{s.gpu_mem_usada / 1024:.1f} / {s.gpu_mem_total / 1024:.0f} GB"),
            fg=t.ERROR if vram is not None and vram >= 95 else t.TEXT)
        caliente = s.gpu_punto_caliente
        self.fichas["PUNTO CALIENTE"].configure(
            text=grados(caliente),
            fg=t.ERROR if caliente is not None and caliente >= hw.LIMITE_GPU_PUNTO_CALIENTE else t.TEXT)
        try:
            import psutil

            encendida = tiempo_encendida(time.time() - psutil.boot_time())
            if self._angosto:  # «3 h 15 min» → «3h 15m»
                encendida = encendida.replace(" min", "m").replace(" h", "h").replace(" d", "d")
            self.fichas["ENCENDIDA"].configure(text=encendida)
        except Exception:
            self.fichas["ENCENDIDA"].configure(text="sin dato")
        self.fichas["MODELO IA"].configure(
            text=(datos.modelos_cargados[0].split(":")[0] if datos.modelos_cargados else "en reposo"))
        self._pintar_discos(datos.discos)
        nota = []
        if s.cpu is None and s.cpu_nombre:
            nota.append("La temperatura de la CPU necesita el driver PawnIO (pawnio.eu).")
        if hw.sensores.error:
            nota.append("Sensores no disponibles: " + hw.sensores.error)
        self.nota.configure(text="  ·  ".join(nota))

        lista = servicios(datos, self.app)
        activos = sum(1 for _n, ok in lista if ok)
        self.servicios_titulo.configure(text=f"SERVICIOS · {activos} DE {len(lista)} ACTIVOS")
        for (punto, nombre), (texto, ok) in zip(self.servicios_chips, lista):
            punto.configure(fg=t.CYAN if ok else (t.ERROR if ok is False else t.MUTED))
            if self._angosto:
                texto = texto.replace("App del celular", "Celular")
            nombre.configure(text=texto, fg=t.TEXT if ok is not False else t.ERROR)

        try:
            import jarvis_buenos_dias
            import jarvis_core

            auto = jarvis_core.obtener_preferencia(jarvis_buenos_dias.PREFERENCIA_ACTIVO) != "0"
        except Exception:
            auto = True
        self.bd_auto.configure(text="AUTOMÁTICO" if auto else "MANUAL")

        if datos.auriculares is None:
            estado, pct = "No detectados", None
        elif not datos.auriculares:
            estado, pct = "Apagados", None
        else:
            estado, pct = "Encendidos", datos.bateria
        self.aur_estado.configure(text=estado)
        self.aur_pct.configure(text=f"{pct}%" if pct is not None else "",
                               fg=t.ERROR if pct is not None and pct <= 15 else t.TEXT)
        self._bateria = pct
        self._dibujar_bateria()

        items = proximos(datos.recordatorios, datos.rutinas)
        if items:
            icono, texto = items[0]
            self.prox_principal.configure(text=f"{icono}  {texto}")
            self.prox_resto.configure(text="\n".join(f"{i}  {x}" for i, x in items[1:3]))
        else:
            self.prox_principal.configure(text="Nada programado")
            self.prox_resto.configure(text="Probá «recordame en 20 minutos…» o creá una rutina.")

        if datos.sonando_titulo:
            self.son_rotulo.configure(text=("SONANDO AHORA" if datos.reproduciendo else "EN PAUSA")
                                      + (f" · {datos.sonando_app.upper()}" if datos.sonando_app else ""))
            self.son_titulo.configure(text=datos.sonando_titulo)
            self.son_artista.configure(text=datos.sonando_artista or " ")
        else:
            self.son_rotulo.configure(text="SONANDO AHORA")
            self.son_titulo.configure(text="No suena nada")
            self.son_artista.configure(text="Pedile «poné música» o usá los botones.")
        # El volumen leído, salvo si se acaba de tocar la barra (no saltar mientras se ajusta).
        if getattr(datos, "volumen", None) is not None and time.monotonic() - self._volumen_tocado > 3:
            self._volumen = datos.volumen
        self._dibujar_volumen()
        self.botones_media["toggle"].poner("pause" if datos.sonando_titulo and datos.reproduciendo else "play")

    def _medidor(self, clave: str, porcentaje: float | None, linea1: str, linea2: str, alerta: bool = False) -> None:
        anillo, nombre, l1, l2 = self.medidores[clave]
        color = t.ERROR if alerta else (t.VIOLET if clave == "RAM" else t.CYAN)
        nombre.configure(fg=color)
        l1.configure(text=linea1, fg=t.ERROR if alerta else t.TEXT)
        l2.configure(text=linea2)
        anillo.delete("all")
        lado = int(anillo.cget("width"))
        grosor = max(4, round(7 * self.e))
        m = grosor / 2 + 2
        anillo.create_oval(m, m, lado - m, lado - m, outline=t.BORDER_STRONG, width=grosor)
        if porcentaje is not None:
            extension = -359.9 * max(0.0, min(1.0, porcentaje / 100))
            if extension:
                anillo.create_arc(m, m, lado - m, lado - m, start=90, extent=extension, style="arc", outline=color,
                                  width=grosor)
        anillo.create_text(lado / 2, lado / 2, text="—" if porcentaje is None else f"{porcentaje:.0f}%",
                           fill=t.TEXT, font=F("titulo_m", 14))

    def _pintar_discos(self, discos) -> None:
        claves = [d.unidad for d in discos]
        if claves != self._disco_claves:
            for hijo in self.discos.winfo_children():
                hijo.destroy()
            self._disco_filas = {}
            for disco in discos:
                fila = tk.Frame(self.discos, bg=t.PANEL)
                fila.pack(fill="x", pady=round(4 * self.e))
                tk.Label(fila, text=disco.unidad, bg=t.PANEL, fg=t.TEXT, font=F("texto_m", 10), width=3,
                         anchor="w").pack(side="left")
                # Ancho fijo: si no, cada barra quedaba de otro largo según el texto de la derecha.
                detalle = tk.Label(fila, text="", bg=t.PANEL, fg=t.MUTED, font=F("mono", 9), anchor="e", width=30)
                detalle.pack(side="right", padx=(round(10 * self.e), 0))
                barra = tk.Canvas(fila, height=round(8 * self.e), bg=t.PANEL, highlightthickness=0, bd=0)
                barra.pack(side="left", fill="x", expand=True, padx=(round(6 * self.e), 0))
                barra.jarvis_barra = (0.0, t.CYAN)
                barra.bind("<Configure>", lambda _e, b=barra: self._dibujar_barra(b))
                self._disco_filas[disco.unidad] = (barra, detalle)
                for widget in (fila, *fila.winfo_children()):  # 2026-12-24: tocar un disco muestra qué lo ocupa
                    widget.configure(cursor="hand2")
                    widget.bind("<Button-1>", lambda _e, u=disco.unidad: self.app._discos_abrir(u))
            self._disco_claves = claves
        for disco in discos:
            barra, detalle = self._disco_filas[disco.unidad]
            pct = disco.usado_pct
            alerta = pct >= 90
            barra.jarvis_barra = (pct / 100, t.ERROR if alerta else t.CYAN)
            self._dibujar_barra(barra)
            libre = f"{disco.libre / 1024**3:.0f} GB libres"
            texto = f"{pct:.0f} % · {libre}" if self._angosto else f"{pct:.0f} % · {libre} de {disco.total / 1024**3:.0f}"
            detalle.configure(text=texto, width=21 if self._angosto else 30, fg=t.ERROR if alerta else t.MUTED)

    def _dibujar_barra(self, barra: tk.Canvas) -> None:
        fraccion, color = barra.jarvis_barra
        barra.delete("all")
        ancho, alto = max(1, barra.winfo_width()), int(barra.cget("height"))
        barra.create_rectangle(0, 0, ancho, alto, fill=t.BORDER, outline="")
        barra.create_rectangle(0, 0, max(0.0, min(1.0, fraccion)) * ancho, alto, fill=color, outline="")

    def _dibujar_bateria(self) -> None:
        c = self.aur_barra
        c.delete("all")
        llenos = segmentos_bateria(getattr(self, "_bateria", None))
        ancho, alto = max(1, c.winfo_width()), int(c.cget("height"))
        hueco = max(2, round(4 * self.e))
        paso = (ancho - hueco * 9) / 10
        color = t.ERROR if 0 < llenos <= 2 else t.CYAN
        for i in range(10):
            x = i * (paso + hueco)
            c.create_rectangle(x, 0, x + paso, alto, fill=color if i < llenos else t.BORDER, outline="")

    def _dibujar_sol(self, ahora: datetime) -> None:
        """Arco del día con el sol en la hora actual y, debajo, la salida y la puesta de hoy (2026-12-04,
        pedido del usuario). De noche (2026-12-06), la luna en su fase recorre el arco de la puesta (izquierda)
        a la salida (derecha). Sin esas horas (sin clima todavía) se supone de 6 a 20 h, sin rótulos."""
        import math

        c = self.sol
        c.delete("all")
        ancho, alto = int(c.cget("width")), int(c.cget("height"))
        margen = round(12 * self.e)
        sol = getattr(self, "_sol", None)
        base = alto - (round(26 * self.e) if sol else round(10 * self.e))
        c.create_line(0, base, ancho, base, fill=t.BORDER_STRONG)
        c.create_arc(margen, margen, ancho - margen, base * 2 - margen, start=0, extent=180, style="arc",
                     outline=t.BORDER_STRONG, width=max(1, round(1.5 * self.e)))
        fraccion = fraccion_del_dia(ahora, sol)
        de_dia = 0 <= fraccion <= 1
        if not de_dia:
            fraccion = fraccion_de_la_noche(ahora, sol)
        r = round(9 * self.e)
        angulo = math.pi * (1 - fraccion)
        cx = ancho / 2 + (ancho / 2 - margen) * math.cos(angulo)
        cy = base - (base - margen) * math.sin(angulo)
        if de_dia:
            c.create_oval(cx - r * 2, cy - r * 2, cx + r * 2, cy + r * 2, outline=t.VIOLET, width=1)
            c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=t.VIOLET, outline="")
        else:
            self._dibujar_luna(c, cx, cy, round(11 * self.e), fase_lunar(ahora))
        if sol:
            y = alto - round(9 * self.e)
            izquierda, derecha = (sol[0], sol[1]) if de_dia else (sol[1], sol[0])
            c.create_text(0, y, text=izquierda, anchor="w", fill=t.MUTED, font=F("mono", 9))
            c.create_text(ancho, y, text=derecha, anchor="e", fill=t.MUTED, font=F("mono", 9))

    @staticmethod
    def _dibujar_luna(c: tk.Canvas, cx: float, cy: float, r: int, fase: float) -> None:
        """La luna en su fase: el disco iluminado y, encima, la sombra (un disco del color del fondo corrido
        hacia el lado oscuro). Como se ve desde el hemisferio sur (el usuario está en Argentina): creciente,
        iluminada a la izquierda; menguante, a la derecha... al revés que en los íconos del norte."""
        fondo = c.cget("bg")
        c.create_oval(cx - r * 1.8, cy - r * 1.8, cx + r * 1.8, cy + r * 1.8, outline=t.BORDER_STRONG, width=1)
        c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=t.ORB_BRIGHT, outline="")
        iluminada = 1 - abs(1 - 2 * fase)  # 0 nueva, 1 llena
        if iluminada > 0.97:
            return  # llena
        corrimiento = 2 * r * iluminada
        lado = 1 if fase < 0.5 else -1  # sur: creciente, sombra a la derecha; menguante, a la izquierda
        sx = cx + lado * corrimiento
        c.create_oval(sx - r, cy - r, sx + r, cy + r, fill=fondo, outline="")
        c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=t.ORB_BRIGHT, width=1)


def construir(app, page: tk.Frame) -> Inicio:
    vista = Inicio(app, page)
    app._vista_inicio = vista
    return vista
