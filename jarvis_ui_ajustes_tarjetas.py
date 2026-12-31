"""Ajustes en tarjetas (2026-12-31, pedido del usuario: la distribución de «Horizonte» con los colores y el fondo de «Órbita»;
diseños en el lienzo «Ajustes de Jarvis: siete diseños»).

Lo que más se toca, a la vista y sin entrar a ningún grupo: siete tarjetas con interruptores y valores. Lo demás (el registro de
la voz, los gestos propios, el código de la tele…) sigue en la página de cada grupo (``jarvis_ui_ajustes``), que se abre tocando
el título de una tarjeta, un valor con flecha o un resultado del buscador; «Volver» trae las tarjetas.

**Los botones de esa página son la única fuente del estado**: acá se lee su texto («…: SÍ», «… ON») y se los aprieta
(``invoke``). Así los dos lugares hacen y dicen siempre lo mismo, también cuando el cambio llega por voz.
"""

from __future__ import annotations

import logging
import re
import tkinter as tk
import unicodedata
from dataclasses import dataclass, field
from types import SimpleNamespace

import jarvis_fuentes as fu
import jarvis_theme
import jarvis_ui_ajustes as grupos
import jarvis_ui_kit as kit
from jarvis_ui_inicio_base import ANCHO, ANCHO_MAXIMO, ESCALA_MINIMA, SECCIONES, LienzoTema, en_minusculas, medidas

FONDO, PANEL, ALTO_C, HIELO, TINTA, TENUE, LINEA, BORDE, NARANJA = (
    "#0A1018", "#0E1824", "#16263A", "#8CC8F0", "#EAF3FA", "#8A9DB0", "#22344A", "#5B7186", "#FF7F4D")
# Los colores del tema de Jarvis, llevados a los de esta vista (la página de cada grupo se arma con los del tema).
EQUIVALENTES = {"BG": FONDO, "PANEL": PANEL, "PANEL_LIGHT": ALTO_C, "CYAN": HIELO, "CYAN_DARK": "#1D3A54", "VIOLET": HIELO,
                "TEXT": TINTA, "MUTED": TENUE, "ERROR": NARANJA, "HOVER": "#1E3348", "BORDER": LINEA, "BORDER_STRONG": "#33506B",
                "ACCENT_ACTIVE": "#2A4C6B", "ORB_BRIGHT": HIELO}
LETRAS = ("Chakra Petch", "Bahnschrift", "Segoe UI")
CADA_MS = 700  # cada cuánto se mira si algo cambió (por voz, desde el celular), solo con la vista a la vista

# clave: (botón de la página del grupo, texto)
INTERRUPTORES = {
    "respuestas": ("audio_toggle_button", "Respuestas habladas"),
    "activacion": ("wakeword_button", "Atender a «Hey Jarvis»"),
    "continua": ("continuous_button", "Escucha continua"),
    "interrumpir": ("interrupt_button", "Interrumpirlo hablando"),
    "pausa": ("pausa_auto_button", "Pausa si otro graba"),
    "mi_voz": ("speaker_button", "Solo mi voz"),
    "barra_sola": ("taskbar_button", "Acomodar la barra sola"),
    "aviso": ("floating_button", "Aviso flotante"),
    "campo_barra": ("campo_barra_button", "Campo en la barra"),
    "animaciones": ("animations_button", "Animaciones"),
    "silencio": ("game_quiet_button", "Silencio al jugar"),
    "gestos": ("gestures_button", "Gestos con la mano"),
    "ver_pantalla": ("mobile_screen_button", "Ver la PC en el celular"),
    "control": ("mobile_control_button", "Controlarla con el celular"),
    "windows": ("autostart_button", "Iniciar con Windows"),
    "resumen_dia": ("morning_brief_button", "Resumen de la mañana"),
}
# Los que van pasando de un valor al siguiente con cada toque: (botón, texto)
CICLOS = {"mano": ("gesture_hand_button", "Mano"), "puntero": ("gesture_monitor_button", "Puntero en"),
          "exigencia": ("speaker_strictness_button", "Exigencia")}
PLACA = (("nada", "Nada"), ("curva", "Curva"), ("undervolt", "Undervolt"))
TEMAS = (("cian", "Cian", "#42E8D8", "#0D1B2A"), ("mark", "Mark", "#D1312A", "#FFC24A"), ("claro", "Claro", "#EEF3F8", "#0B7F80"),
         ("nebula", "Nébula", "#3D8BFF", "#C25BFF"))


def encendido(texto: str) -> bool | None:
    """Lo que dice un botón de Ajustes: «…: SÍ» / «… ON», «…: NO» / «… OFF»; ``None`` si todavía no se sabe («…»)."""
    final = texto.strip().upper()
    if re.search(r"(\bSÍ|\bON)$", final):
        return True
    return False if re.search(r"(\bNO|\bOFF)$", final) else None


def _plano(texto: str) -> str:
    sin = unicodedata.normalize("NFKD", texto.casefold())
    return " ".join("".join(c for c in sin if not unicodedata.combining(c)).split())


@dataclass
class Estado:
    llaves: dict = field(default_factory=dict)  # clave → True / False / None
    avisos: dict = field(default_factory=dict)  # lo que dice un botón que no está ni prendido ni apagado («SIN MICRÓFONO»)
    ciclos: dict = field(default_factory=dict)  # clave → texto
    valores: dict = field(default_factory=dict)  # clave → texto
    voz: tuple = ("", "")
    tema: str = ""
    placa: str = "nada"
    sensibilidad: int = 5
    monitores: tuple = ()
    estado: str = ""
    error: bool = False
    deshacer: bool = False
    busqueda: str = ""


def _texto(app, atributo: str) -> str:
    try:
        return str(getattr(app, atributo).cget("text"))
    except (AttributeError, tk.TclError):
        return ""


def _entrada(app, atributo: str) -> str:
    try:
        return str(getattr(app, atributo).get()).strip()
    except (AttributeError, tk.TclError):
        return ""


def _tras(texto: str) -> str:
    """«✋  MANO: DERECHA» → «Derecha»."""
    return texto.split(":", 1)[1].strip().capitalize() if ":" in texto else "…"


def leer(app) -> Estado:
    """El estado de todo lo que muestran las tarjetas. Solo widgets y atributos: rápido, se llama seguido."""
    import jarvis_voices

    e = Estado(tema=jarvis_theme.tema_actual())
    e.llaves = {clave: encendido(_texto(app, boton)) for clave, (boton, _t) in INTERRUPTORES.items()}
    e.avisos = {clave: en_minusculas(_texto(app, INTERRUPTORES[clave][0])) for clave, on in e.llaves.items()
                if on is None and not _texto(app, INTERRUPTORES[clave][0]).endswith("…")}
    e.ciclos = {clave: _tras(_texto(app, boton)) for clave, (boton, _t) in CICLOS.items()}
    voz = jarvis_voices.por_clave(app.__dict__.get("_voice_key"))
    e.voz = (voz.nombre, voz.descripcion.replace(" · ", ", "))
    if encendido(_texto(app, "gpu_profile_button")):
        e.placa = "undervolt"
    elif encendido(_texto(app, "gpu_fans_button")):
        e.placa = "curva"
    try:
        e.sensibilidad = int(float(app.gesture_sensitivity_scale.get()))
    except (AttributeError, tk.TclError, ValueError):
        pass
    e.monitores = tuple(app.__dict__.get("_monitor_views") or ())
    cerrar = [x for x in _entrada(app, "game_close_entry").split(",") if x.strip()]
    desde, hasta = _entrada(app, "frigate_desde_entry"), _entrada(app, "frigate_hasta_entry")
    propios = [x for x in (app.__dict__.get("custom_gesture_labels") or {}).values() if x.cget("text") not in ("", "sin asignar")]
    celular, tele, busca, oraculo = (_texto(app, x) for x in ("mobile_info", "tv_settings_status", "search_info", "oraculo_info"))
    e.valores = {
        "cerrar": "nada" if not cerrar else cerrar[0].strip() if len(cerrar) == 1 else f"{len(cerrar)} programas",
        "camaras": "Horario" if not (desde and hasta) else "Todo el día" if desde == hasta else f"{desde} a {hasta}",
        "propios": f"{len(propios)} asignados" if len(propios) > 1 else "1 asignado" if propios else "Asignar",
        "celular": ("Vinculado" if "Vinculados:" in celular else "Sin Tailscale" if "Tailscale" in celular else
                    "Apagado" if "Desactivado" in celular else "Sin vincular"),
        "tele": "Sin vincular" if not tele or "no está vinculada" in tele else "Poner código" if "código" in tele else "Vinculada",
        "internet": "DuckDuckGo" if "No hay clave" in busca else "Tavily",
        "documentos": ("No disponible" if not oraculo or "No disponible" in oraculo else "Leyendo" if "indexando" in oraculo else
                       "Pendientes" if "pendientes" in oraculo else "Al día"),
        "tema_inicio": next((nombre for _m, titulo, nombre in (app.__dict__.get("_temas_inicio") or {}).values()
                             if str(titulo.cget("text")).startswith("✓")), "Elegir"),
    }
    info = dict(re.findall(r"^(\S.*?)\s{2,}(.+)$", _texto(app, "settings_info"), re.M))
    e.valores.update(ia=info.get("MODELO DE IA", "sin dato"), oido=info.get("VOZ A TEXTO", "sin dato"),
                     admin=info.get("ADMINISTRADOR", "sin dato").capitalize())
    e.estado = en_minusculas(_texto(app, "status"))
    try:
        e.error = str(app.status.cget("fg")).upper() == jarvis_theme.ERROR.upper()
    except (AttributeError, tk.TclError):
        pass
    return e


def buscar(app, texto: str) -> list[tuple[str, tk.Misc, str, str]]:
    """[(grupo, tarjeta, título, renglón)] de los ajustes que tienen ``texto`` en algún lado; primero, los que lo tienen en el título."""
    buscado = _plano(texto)
    if not buscado:
        return []
    en_titulo, adentro = [], []
    for ident, marco in app._ajustes_grupos.items():
        for tarjeta in marco.winfo_children():
            textos = [str(w.cget("text")) for w in _descendientes(tarjeta) if isinstance(w, (tk.Label, tk.Button)) and str(w.cget("text")).strip()]
            if not textos:
                continue
            titulo = textos[0]
            detalle = next((x for x in textos[1:] if len(x) > 30), "")
            if buscado in _plano(titulo):
                en_titulo.append((ident, tarjeta, titulo, detalle))
            elif any(buscado in _plano(x) for x in textos):
                adentro.append((ident, tarjeta, titulo, detalle))
    return en_titulo + adentro


def _descendientes(widget: tk.Misc):
    """En el orden en que se armaron (el título de una tarjeta es el primero)."""
    for hijo in widget.winfo_children():
        yield hijo
        yield from _descendientes(hijo)


class _Dock(LienzoTema):
    """Las secciones de Jarvis: abajo de las tarjetas y también abajo de la página de un grupo."""

    FONDO, TINTA, REALCE = FONDO, TINTA, HIELO
    LETRAS = {"texto": LETRAS}
    DOCK = (("inicio", "Inicio"), *SECCIONES)

    def _preparar(self) -> None:
        self.m = Estado()

    def _medidas(self, ancho, alto):
        s = min(ancho / ANCHO, alto / 74)
        return s, min(ANCHO_MAXIMO, ancho / s), alto / s

    def refrescar(self) -> None:
        if self._dibujado is None:
            self.dibujar_todo()

    def dibujar(self, m) -> None:
        self.dibujar_dock(4)

    def dibujar_dock(self, y: float, margen: float = 24, hueco: float = 6) -> None:
        n = len(self.DOCK)
        w = (self.W - 2 * margen - hueco * (n - 1)) / n
        for i, (clave, texto) in enumerate(self.DOCK):
            x, aca = margen + i * (w + hueco), clave == "ajustes"
            self.l(x, y, x + w, y, color=HIELO if aca else LINEA, g=2)
            self.icono(clave, x + w / 2, y + 21, 21, TINTA if aca else TENUE)
            self.t(x + w / 2, y + 46, texto, 13, TINTA if aca else TENUE, b=aca, ancla="center", ancho=w)
            self.zona(clave, x, y, w, 60, self._volver if aca else lambda c=clave: self.app._show_page(c))

    def _volver(self) -> None:
        self.app._ajustes_tarjetas.volver()


class Tarjetas(_Dock):
    ALERTA = NARANJA

    def _preparar(self) -> None:
        app = self.app
        self._ultimo: tuple | None = None  # (clave, valor que tenía): lo que deshace «Deshacer»
        self.busqueda = tk.StringVar(master=self.lienzo)
        e = self.entrada = tk.Entry(self.lienzo, textvariable=self.busqueda, bg=FONDO, fg=TINTA, insertbackground=HIELO, relief="flat",
                                    bd=0, highlightthickness=0)
        e.__dict__["_jarvis_sin_escalar"] = True
        self.pista = tk.Label(e, text="Buscar un ajuste", bg=FONDO, fg=TENUE, bd=0, padx=0, pady=0, anchor="w", cursor="xterm")
        self.pista.__dict__["_jarvis_sin_escalar"] = True
        self.pista.bind("<Button-1>", lambda _e: e.focus_set())
        e.bind("<Return>", lambda _e: self._primer_resultado())
        e.bind("<Escape>", lambda _e: (self.busqueda.set(""), self.lienzo.focus_set(), "break")[-1])
        self.busqueda.trace_add("write", lambda *_a: self.refrescar())
        self.m = Estado()
        self._resultados: list = []
        self.detalle = None  # la página de los grupos, la pone ``construir``
        self._reloj = None
        app._ajustes_tarjetas = self

    # --- Datos ------------------------------------------------------------------------------------------

    def _medidas(self, ancho, alto):
        if self._ancha(ancho, alto):  # cuatro columnas en vez de tres
            s = max(min(ancho / 1400, alto / 824), min(ancho / 1400, ESCALA_MINIMA * self.e), 0.2)
            return s, min(ANCHO_MAXIMO, max(1400, ancho / s)), max(824, alto / s)
        return medidas(ancho, alto, self.e)

    @staticmethod
    def _ancha(ancho: float, alto: float) -> bool:
        return ancho / max(1, alto) >= 1.35

    def refrescar(self) -> None:
        if self.retirada or not self.lienzo.winfo_exists():
            return
        nuevo = leer(self.app)
        nuevo.busqueda = self.busqueda.get().strip()
        nuevo.deshacer = self._ultimo is not None and self._valor(self._ultimo[0], nuevo) != self._ultimo[1]
        if nuevo != self.m or self._dibujado is None:
            if nuevo.busqueda != self.m.busqueda:
                self._resultados = buscar(self.app, nuevo.busqueda)
                self.lienzo.yview_moveto(0)
            self.m = nuevo
            self.dibujar_todo()

    def mirar(self) -> None:
        """Cada ``CADA_MS`` mientras Ajustes está a la vista: lo que haya cambiado por voz, desde el celular o en segundo plano."""
        self._reloj = None
        if self.retirada or not self.lienzo.winfo_exists() or self.app.__dict__.get("_current_page") != "ajustes":
            return
        try:
            if self.en_detalle:
                self.tenir()
            else:
                self.refrescar()
        except Exception:
            logging.exception("Ajustes: no pude actualizar la vista.")
        self._reloj = self.lienzo.after(CADA_MS, self.mirar)

    def entrar(self, desde_otra: bool) -> None:
        """Al mostrarse la sección. Viniendo de otra, siempre las tarjetas."""
        if desde_otra:
            self.volver()
        if self._reloj is not None:
            self.lienzo.after_cancel(self._reloj)
        self.mirar()

    # --- Acciones ---------------------------------------------------------------------------------------

    def _valor(self, clave: str, m: Estado):
        if clave in INTERRUPTORES:
            return m.llaves.get(clave)
        return m.ciclos.get(clave) if clave in CICLOS else getattr(m, clave)

    def _hacer(self, clave: str, accion) -> None:
        self._ultimo = (clave, self._valor(clave, self.m))
        accion()
        if self.lienzo.winfo_exists():
            self.refrescar()

    def _boton(self, clave: str) -> tk.Button:
        return getattr(self.app, (INTERRUPTORES.get(clave) or CICLOS[clave])[0])

    def _tocar(self, clave: str) -> None:
        self._hacer(clave, self._boton(clave).invoke)

    def _poner_placa(self, modo: str) -> None:
        """«Nada» solo deja de mantener el perfil (no toca la placa), igual que apagar su botón."""
        actual = leer(self.app).placa
        if modo != actual:
            boton = {"undervolt": self.app.gpu_profile_button, "curva": self.app.gpu_fans_button}
            boton[actual if modo == "nada" else modo].invoke()

    def _poner_sensibilidad(self, fraccion: float, solto: bool) -> None:
        nivel = 1 + round(max(0.0, min(1.0, fraccion)) * 9)
        if nivel != self.m.sensibilidad:
            if self._ultimo is None or self._ultimo[0] != "sensibilidad" or not self._arrastrando:
                self._ultimo = ("sensibilidad", self.m.sensibilidad)
            self._arrastrando = True
            self.app.gesture_sensitivity_scale.set(nivel)
            self.refrescar()
        if solto:
            self._arrastrando = False

    _arrastrando = False

    def deshacer(self) -> None:
        """Vuelve atrás el último cambio hecho en las tarjetas."""
        if self._ultimo is None:
            return
        (clave, antes), self._ultimo = self._ultimo, None
        if self._valor(clave, leer(self.app)) != antes:
            if clave in INTERRUPTORES:
                self._boton(clave).invoke()
            elif clave in CICLOS:
                for _ in range(12):
                    if self._valor(clave, leer(self.app)) == antes:
                        break
                    self._boton(clave).invoke()
            elif clave == "tema":
                self.app._set_theme(antes)
            elif clave == "placa":
                self._poner_placa(antes)
            elif clave == "sensibilidad":
                self.app.gesture_sensitivity_scale.set(antes)
        self.refrescar()

    def _menu_monitor(self, vista) -> None:
        self.app._monitor_menu(vista, SimpleNamespace(x_root=self.lienzo.winfo_pointerx(), y_root=self.lienzo.winfo_pointery()))

    def _probar_voz(self) -> None:
        import jarvis_voices

        self.app._test_voice(jarvis_voices.por_clave(self.app.__dict__.get("_voice_key")).clave)

    # --- La página de cada grupo --------------------------------------------------------------------------

    en_detalle = False

    def abrir(self, grupo: str, tarjeta: tk.Misc | None = None) -> None:
        """La página del grupo, desplazada hasta ``tarjeta`` si se pide."""
        if not self.en_detalle:
            self.en_detalle = True
            self.lienzo.pack_forget()
            self._desplazar.place_forget()
            self.detalle.pack(fill="both", expand=True)
        self.app._ajustes_busqueda.set("")
        grupos.mostrar(self.app, grupo)
        self.tenir()
        if tarjeta is not None:
            self.lienzo.after(120, lambda: self._hasta(tarjeta))

    def _hasta(self, tarjeta: tk.Misc) -> None:
        lienzo = getattr(self.app._ajustes_grupos[self.app._ajustes_actual], "jarvis_scroll", None)
        if not self.en_detalle or lienzo is None or not tarjeta.winfo_exists():
            return
        lienzo.update_idletasks()
        alto = float((str(lienzo.cget("scrollregion")).split() or ["0"] * 4)[3])
        if alto > 0:
            lienzo.yview_moveto(max(0, tarjeta.winfo_rooty() - lienzo.winfo_rooty() + lienzo.canvasy(0) - 14) / alto)

    def volver(self) -> None:
        if self.busqueda.get():
            self.busqueda.set("")
        if self.en_detalle:
            self.en_detalle = False
            self.detalle.pack_forget()
            self.lienzo.pack(fill="both", expand=True)
        self.refrescar()

    def tenir(self) -> None:
        """La página del grupo, con los colores de esta vista: se arma (y se refresca) con los del tema de Jarvis."""
        mapa = {getattr(jarvis_theme, nombre).upper(): color for nombre, color in EQUIVALENTES.items()}
        for hijo in self.detalle.winfo_children():
            if not getattr(hijo, "jarvis_tema_propio", False):
                jarvis_theme.recolorear(hijo, mapa)

    # --- Dibujo -----------------------------------------------------------------------------------------

    def dibujar(self, m: Estado) -> None:
        W, H, M, y0 = self.W, self.H, 24, 92
        self._cabecera(m, W, M)
        y_dock = H - 66
        if m.busqueda:
            self._lista(m, M, y0, W - 2 * M, y_dock - 16 - y0)
        elif self._ancha(self.lienzo.winfo_width(), self.lienzo.winfo_height()):
            self._cuatro_columnas(m, W, M, y0, y_dock - 14 - y0)
        else:
            self._tres_columnas(m, W, M, y0, y_dock - 14 - y0)
        self.dibujar_dock(y_dock, M)

    def _cabecera(self, m: Estado, W: float, M: float) -> None:
        w = self.t(M, 42, "J.A.R.V.I.S.", 21, b=True)
        self.zona("marca", M - 4, 20, w + 8, 44, lambda: self.app._show_page("inicio"))
        x = M + w + 16
        x += self.t(x, 42, "Ajustes", 21, HIELO) + 20
        bw = self.medir("Deshacer", 15, negrita=True) + 58
        bx = W - M - bw
        self.r(bx, 20, bw, 44, FONDO, LINEA)
        color = TINTA if m.deshacer else TENUE
        self.icono("deshacer", bx + 25, 42, 20, color)
        self.t(bx + 42, 42, "Deshacer", 15, color, b=m.deshacer)
        if m.deshacer:
            self.zona("deshacer", bx, 20, bw, 44, self.deshacer)
        cw = 270
        cx = bx - 12 - cw
        self.r(cx, 20, cw, 44, FONDO, BORDE)
        self.icono("lupa", cx + 24, 42, 19, TENUE)
        letra = self.letra(16)
        self.entrada.configure(font=letra)
        self.pista.configure(font=letra)
        alto = letra.metrics("linespace") + 4
        self._colocar("buscar", self.entrada, cx + 44, 42 - alto / self.s / 2, (cw - 58) * self.s, alto)
        if m.busqueda or self.busqueda.get():
            self.pista.place_forget()
        else:
            self.pista.place(x=1, rely=0.5, anchor="w")
        if cx - 14 - x > 60:
            self.t(x, 43, m.estado, 14, NARANJA if m.error else TENUE, ancho=cx - 14 - x)

    def _tarjeta(self, x, y, w, h, icono: str, titulo: str, grupo: str) -> tuple[float, float, float]:
        """El marco y el título (que abre la página del grupo). Devuelve (x, y, ancho) de adentro."""
        self.r(x, y, w, h, PANEL, LINEA)
        self.icono(icono, x + 29, y + 27, 22, HIELO)
        self.t(x + 49, y + 27, titulo, 18, HIELO, b=True, ancho=w - 90)
        self._flecha(x + w - 22, y + 27, TENUE)
        self.zona(f"grupo {grupo}", x + 6, y + 6, w - 12, 40, lambda: self.abrir(grupo))
        return x + 18, y + 48, w - 36

    def _flecha(self, x, y, color) -> None:
        self.l(x - 3, y - 5, x + 2, y, x - 3, y + 5, color=color, g=2)

    def _llave(self, x, y, w, p, clave: str, m: Estado) -> None:
        on, cy = m.llaves.get(clave), y + p / 2
        color = NARANJA if clave == "control" and on else HIELO  # que manejen la PC desde el celular: que se note
        kx = x + w - 52
        self.zona(clave, x - 6, y + 1, w + 12, p - 2, lambda: self._tocar(clave))
        if m.avisos.get(clave):
            n = self.t(x + w, cy, m.avisos[clave], 14, NARANJA, ancla="e", ancho=w / 2)
            self.t(x, cy, INTERRUPTORES[clave][1], 16, ancho=w - n - 10)
            return
        self.t(x, cy, INTERRUPTORES[clave][1], 16, ancho=w - 62)
        self.r(kx, cy - 13, 52, 26, color if on else "", color if on else BORDE)
        if on is None:
            self.t(kx + 26, cy, "…", 15, TENUE, ancla="center")
        else:
            self.r(kx + (31 if on else 5), cy - 8, 16, 16, FONDO if on else TENUE)

    def _valor_fila(self, x, y, w, p, texto: str, valor: str, nombre: str, accion=None, cicla: bool = False) -> None:
        cy = y + p / 2
        n = self.t(x, cy, texto, 16)
        lugar = w - n - (28 if accion else 10)
        self.t(x + w - (18 if accion else 0), cy, valor, 16, TINTA if accion else TENUE, b=bool(accion), ancla="e", ancho=max(40, lugar))
        if accion is None:
            return
        fx = x + w - 5
        if cicla:  # pasa al siguiente valor con cada toque
            self.poligono(fx - 5, cy - 2, fx, cy - 8, fx + 5, cy - 2, color=TENUE)
            self.poligono(fx - 5, cy + 2, fx, cy + 8, fx + 5, cy + 2, color=TENUE)
        else:
            self._flecha(fx, cy, TENUE)
        self.zona(nombre, x - 6, y + 1, w + 12, p - 2, accion)

    def _ciclo(self, x, y, w, p, clave: str, m: Estado) -> None:
        self._valor_fila(x, y, w, p, CICLOS[clave][1], m.ciclos[clave], clave, lambda: self._tocar(clave), cicla=True)

    # --- Cada tarjeta -------------------------------------------------------------------------------------

    def _voz(self, m, x, y, w, h) -> None:
        x, y, w = self._tarjeta(x, y, w, h, "mic", "Voz y escucha", "voz")
        p = (h - 48 - 84) / 3
        medio = (w - 28) / 2
        for i, clave in enumerate(("respuestas", "activacion", "continua", "interrumpir", "pausa", "mi_voz")):
            self._llave(x + (i // 3) * (medio + 28), y + (i % 3) * p, medio, p, clave, m)
        y += 3 * p + 4
        self.r(x, y, w, 64, FONDO, LINEA)
        exigencia = f"Exigencia: {m.ciclos['exigencia'].lower()}"
        bx = x + w - 10
        for nombre, texto, accion in (("exigencia", exigencia, lambda: self._tocar("exigencia")), ("voz cambiar", "Cambiar", lambda: self.abrir("voz"))):
            bw = self.medir(texto, 15) + 26
            bx -= bw
            self.r(bx, y + 11, bw, 42, ALTO_C, LINEA)
            self.t(bx + bw / 2, y + 32, texto, 15, ancla="center")
            self.zona(nombre, bx, y + 11, bw, 42, accion)
            bx -= 10
        bx -= 44
        self.r(bx, y + 10, 44, 44, NARANJA)
        self.simbolo("play", bx + 22, y + 32, 18, FONDO)
        self.zona("voz probar", bx, y + 10, 44, 44, self._probar_voz)
        self.t(x + 16, y + 22, m.voz[0], 17, b=True, ancho=bx - x - 28)
        self.t(x + 16, y + 44, m.voz[1], 14, TENUE, ancho=bx - x - 28)

    def _pantallas(self, m, x, y, w, h, p) -> None:
        import jarvis_monitor_view

        x, y, w = self._tarjeta(x, y, w, h, "tele", "Pantallas", "pantallas")
        libre = h - 48 - p - 12
        self._llave(x, y + libre, w, p, "barra_sola", m)
        if not m.monitores:
            self.t(x + w / 2, y + libre / 2, "Sin datos de monitores todavía", 14, TENUE, ancla="center", ancho=w)
            return
        cajas = jarvis_monitor_view.distribuir(list(m.monitores), w, libre, margen=6)
        for v in m.monitores:
            if v.numero not in cajas:
                continue
            x0, y0, x1, y1 = cajas[v.numero]
            mw, mh = x1 - x0, y1 - y0
            self.r(x + x0, y + y0, mw, mh, HIELO if v.principal else ALTO_C if v.activa else FONDO, HIELO if v.principal else BORDE if v.activa else LINEA, 2)
            tinta = FONDO if v.principal else TINTA if v.activa else TENUE
            cx, cy = x + (x0 + x1) / 2, y + (y0 + y1) / 2
            dos = mh >= 52 and mw >= 60
            self.t(cx, cy - (9 if dos else 0), str(v.numero), min(26, mh * 0.55), tinta, b=True, ancla="center")
            if dos:
                self.t(cx, cy + 13, "Principal" if v.principal else "Extendida" if v.activa else "Apagada", 12, tinta, ancla="center", ancho=mw - 6)
            self.zona(f"monitor {v.numero}", x + x0, y + y0, mw, mh, lambda vv=v: self._menu_monitor(vv))

    def _apariencia(self, m, x, y, w, h, p) -> None:
        x, y, w = self._tarjeta(x, y, w, h, "paleta", "Apariencia", "apariencia")
        lado, paso = min(46, 2 * p - 34), min(68, (w - 40) / 3)
        for i, (clave, nombre, a, b) in enumerate(TEMAS):
            tx, ty, aca = x + 4 + i * paso, y + p - lado / 2 - 10, clave == m.tema
            self.r(tx - 4, ty - 4, lado + 8, lado + 8, "", HIELO if aca else LINEA, 2 if aca else 1)
            self.r(tx, ty, lado, lado, a)
            self.poligono(tx + lado, ty, tx + lado, ty + lado, tx, ty + lado, color=b)
            self.t(tx + lado / 2, ty + lado + 15, nombre, 13, TINTA if aca else TENUE, b=aca, ancla="center")
            self.zona(f"tema {clave}", tx - 4, ty - 4, lado + 8, lado + 28, lambda c=clave: self._hacer("tema", lambda: self.app._set_theme(c)))
        y += 2 * p
        self._valor_fila(x, y, w, p, "Tema de inicio", m.valores["tema_inicio"], "tema_inicio", lambda: self.abrir("apariencia", self._marco_tema_inicio()))
        for i, clave in enumerate(("aviso", "campo_barra", "animaciones")):
            self._llave(x, y + (i + 1) * p, w, p, clave, m)

    def _marco_tema_inicio(self):
        primera = next(iter((self.app.__dict__.get("_temas_inicio") or {}).values()), None)
        return primera[0].master.master if primera else None

    def _juegos(self, m, x, y, w, h, p) -> None:
        x, y, w = self._tarjeta(x, y, w, h, "juegos", "Juegos", "juego")
        self._llave(x, y, w, p, "silencio", m)
        self._valor_fila(x, y + p, w, p, "Al jugar, cerrar", m.valores["cerrar"], "cerrar", lambda: self._ajuste("game_close_entry"))
        self.t(x, y + 2.6 * p, "Mantener en la placa", 16, ancho=w)
        bx, by, alto = x, y + 3 * p + 2, min(42, p - 4)
        sobra = (w - 8 - sum(self.medir(t, 15) for _c, t in PLACA)) / 3
        for clave, texto in PLACA:
            bw, aca = self.medir(texto, 15) + sobra, clave == m.placa
            self.r(bx, by, bw, alto, HIELO if aca else ALTO_C, HIELO if aca else LINEA)
            self.t(bx + bw / 2, by + alto / 2, texto, 15, FONDO if aca else TINTA, b=aca, ancla="center", ancho=bw - 6)
            self.zona(f"placa {clave}", bx, by, bw, alto, lambda c=clave: self._hacer("placa", lambda: self._poner_placa(c)))
            bx += bw + 4
        self._valor_fila(x, y + 4 * p + 4, w, p, "Describir cámaras", m.valores["camaras"], "camaras", lambda: self._ajuste("frigate_desde_entry"))

    def _ajuste(self, atributo: str) -> None:
        """Abre el grupo en la tarjeta donde vive ese widget."""
        widget = getattr(self.app, atributo)
        for ident, marco in self.app._ajustes_grupos.items():
            for tarjeta in marco.winfo_children():
                if str(widget).startswith(str(tarjeta) + "."):
                    self.abrir(ident, tarjeta)
                    return

    def _gestos(self, m, x, y, w, h, p) -> None:
        x, y, w = self._tarjeta(x, y, w, h, "mano", "Gestos", "gestos")
        self._llave(x, y, w, p, "gestos", m)
        self._ciclo(x, y + p, w, p, "mano", m)
        self._ciclo(x, y + 2 * p, w, p, "puntero", m)
        self._valor_fila(x, y + 3 * p, w, p, "Sensibilidad", f"{m.sensibilidad} de 10", "")
        by, parte = y + 4.35 * p, (m.sensibilidad - 1) / 9
        self.r(x, by - 3, w, 6, LINEA)
        self.r(x, by - 3, w * parte, 6, HIELO)
        self.disco(x + w * parte, by, 9, HIELO, FONDO, 2)
        self.zona("sensibilidad", x, by - 16, w, 32, arrastre=self._poner_sensibilidad,
                  rueda=lambda paso: self._poner_sensibilidad((max(1, min(10, self.m.sensibilidad + paso)) - 1) / 9, True))
        self._valor_fila(x, y + 5 * p, w, p, "Gestos propios", m.valores["propios"], "propios",
                         lambda: self.abrir("gestos", self.app._ajustes_grupos["gestos"].winfo_children()[-1]))

    def _conexiones(self, m, x, y, w, h, p, columnas: int) -> None:
        x, y, w = self._tarjeta(x, y, w, h, "vinculo", "Conexiones", "conexiones")
        medio = (w - 28) / 2 if columnas == 2 else w
        v = m.valores
        filas = (lambda *a: self._valor_fila(*a, "Celular", v["celular"], "celular", lambda: self._ajuste("mobile_button")),
                 lambda *a: self._valor_fila(*a, "Tele", v["tele"], "tele", lambda: self._ajuste("tv_code_entry")),
                 lambda *a: self._llave(*a, "ver_pantalla", m),
                 lambda *a: self._llave(*a, "control", m),
                 lambda *a: self._valor_fila(*a, "Buscar en internet", v["internet"], "internet", lambda: self._ajuste("search_info")))
        for i, fila in enumerate(filas):
            fila(x + (i % columnas) * (medio + 28), y + (i // columnas) * p, medio, p)

    def _arranque(self, m, x, y, w, h, p, con_datos: bool = False) -> None:
        x, y, w = self._tarjeta(x, y, w, h, "encendido", "Arranque y memoria", "inicio")
        self._llave(x, y, w, p, "windows", m)
        self._llave(x, y + p, w, p, "resumen_dia", m)
        self._valor_fila(x, y + 2 * p, w, p, "Documentos", m.valores["documentos"], "documentos", lambda: self.abrir("memoria"))
        if con_datos:
            self.l(x, y + 3 * p + 2, x + w, y + 3 * p + 2, color=LINEA)
            for i, (texto, clave) in enumerate((("Modelo de IA", "ia"), ("Voz a texto", "oido"), ("Administrador", "admin"))):
                self._valor_fila(x, y + (3 + i) * p + 4, w, p, texto, m.valores[clave], "")

    # --- Las dos distribuciones -----------------------------------------------------------------------------

    def _tres_columnas(self, m, W, M, y, alto) -> None:
        G = 12
        p = max(40, min(56, (alto - 266) / 12))
        w = (W - 2 * M - 2 * G) / 3
        xs = [M + i * (w + G) for i in range(3)]
        h1, h2, h3 = 130 + 3 * p, 56 + 6 * p, 56 + 3 * p
        self._voz(m, xs[0], y, 2 * w + G, h1)
        self._pantallas(m, xs[2], y, w, h1, p)
        y += h1 + G
        self._apariencia(m, xs[0], y, w, h2, p)
        self._juegos(m, xs[1], y, w, h2, p)
        self._gestos(m, xs[2], y, w, h2, p)
        y += h2 + G
        self._conexiones(m, xs[0], y, 2 * w + G, h3, p, 2)
        self._arranque(m, xs[2], y, w, h3, p)

    def _cuatro_columnas(self, m, W, M, y, alto) -> None:
        G = 12
        p = max(38, min(56, (alto - 124) / 12))
        w = (W - 2 * M - 3 * G) / 4
        xs = [M + i * (w + G) for i in range(4)]
        h = 56 + 6 * p
        self._voz(m, xs[0], y, 2 * w + G, h)
        self._apariencia(m, xs[2], y, w, h, p)
        self._juegos(m, xs[3], y, w, h, p)
        y += h + G
        self._pantallas(m, xs[0], y, w, h, p)
        self._gestos(m, xs[1], y, w, h, p)
        self._conexiones(m, xs[2], y, w, h, p, 1)
        self._arranque(m, xs[3], y, w, h, p, con_datos=True)

    def _lista(self, m, x, y, w, alto) -> None:
        """Lo que encontró el buscador; Enter abre el primero."""
        n = len(self._resultados)
        if not n:
            self.t(x, y + 26, f"Ningún ajuste habla de «{m.busqueda}»", 20, b=True, ancho=w)
            self.t(x, y + 56, "Probá con otra palabra: voz, cámara, tele, monitor, ventiladores…", 16, TENUE, ancho=w)
            return
        self.t(x, y + 14, "1 ajuste" if n == 1 else f"{n} ajustes", 16, HIELO, b=True)
        self.t(x + w, y + 14, "Enter abre el primero", 14, TENUE, ancla="e")
        y += 34
        nombres = {g[0]: g[2] for g in grupos.GRUPOS}
        for i, (ident, tarjeta, titulo, detalle) in enumerate(self._resultados[:int((alto - 34) // 68)]):
            self.r(x, y, w, 60, PANEL, HIELO if i == 0 else LINEA)
            grupo = nombres[ident]
            gw = self.medir(grupo, 14)
            self.t(x + 18, y + 20, titulo, 17, b=True, ancho=w - gw - 80)
            self.t(x + 18, y + 42, detalle, 14, TENUE, ancho=w - 60)
            self.t(x + w - 40, y + 20, grupo, 14, HIELO, ancla="e")
            self._flecha(x + w - 22, y + 30, TENUE)
            self.zona(f"resultado {i}", x, y, w, 60, lambda g=ident, t=tarjeta: self.abrir(g, t))
            y += 68

    def _primer_resultado(self) -> str:
        if self._resultados:
            ident, tarjeta, _t, _d = self._resultados[0]
            self.abrir(ident, tarjeta)
        return "break"


def preparar(app, page: tk.Frame) -> tk.Frame:
    """El marco donde se arma la página de los grupos: con su cabecera («Volver») y el dock abajo."""
    e = kit.escala(page)
    detalle = tk.Frame(page, bg=FONDO)
    detalle.jarvis_tema_propio = True  # al cambiar el tema de Jarvis no se le tocan los colores: los lleva ``tenir``
    familia = fu.familia(LETRAS)
    letra = lambda tam, *estilo: (familia, -round(tam * e), *estilo)  # noqa: E731
    cabecera = tk.Frame(detalle, bg=FONDO)
    cabecera.pack(fill="x", padx=round(28 * e), pady=(round(20 * e), round(4 * e)))
    volver = tk.Button(cabecera, text="‹  Volver", command=lambda: app._ajustes_tarjetas.volver(), bg=ALTO_C, fg=TINTA, relief="flat", bd=0,
                       activebackground="#1E3348", activeforeground=TINTA, font=letra(15, "bold"), padx=round(16 * e), pady=round(9 * e), cursor="hand2")
    volver.pack(side="left")
    tk.Label(cabecera, text="J.A.R.V.I.S.", bg=FONDO, fg=TINTA, font=letra(21, "bold")).pack(side="left", padx=(round(18 * e), round(12 * e)))
    tk.Label(cabecera, text="Ajustes", bg=FONDO, fg=HIELO, font=letra(21)).pack(side="left")
    pie = tk.Frame(detalle, bg=FONDO, height=round(74 * e))
    pie.pack(side="bottom", fill="x")
    pie.pack_propagate(False)
    cuerpo = tk.Frame(detalle, bg=FONDO)
    cuerpo.pack(fill="both", expand=True)
    cuerpo.boton_volver = volver
    detalle.cuerpo, detalle.pie = cuerpo, pie
    return detalle


def construir(app, page: tk.Frame, detalle: tk.Frame) -> Tarjetas:
    """Las tarjetas, con la página de los grupos (ya armada) escondida atrás."""
    detalle.dock = _Dock(app, detalle.pie)
    vista = Tarjetas(app, page)
    vista.detalle = detalle
    vista.tenir()
    # Lo que se toca en la página de un grupo se vuelve a pintar con los colores del tema de Jarvis: se lleva a los de acá enseguida.
    for evento in ("<ButtonRelease-1>", "<KeyRelease>"):
        app.root.bind(evento, lambda _e: vista.en_detalle and vista.lienzo.after(40, lambda: vista.en_detalle and vista.tenir()), add="+")
    return vista
