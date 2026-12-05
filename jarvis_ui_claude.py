"""Sección «Claude» (2026-12-02; diseño «Conversación» elegido por el usuario el 2026-12-04).

Cabecera propia (ícono, título, estado en una pastilla, NUEVA CONVERSACIÓN y DETENER), la conversación en
burbujas —las tuyas a la derecha, las de Claude a la izquierda con su ícono— con el formato de sus
respuestas (negritas, títulos, listas numeradas como tarjetas, código), sugerencias rápidas y el cuadro
para escribir (Ctrl+Enter o ENVIAR). Todo lo hace ``ClaudeMixin``; acá solo se dibuja.
"""

from __future__ import annotations

import re
import tkinter as tk
from tkinter import ttk

import jarvis_theme as t
import jarvis_ui_kit as kit

SUGERENCIAS = ("¿Qué archivos tiene la vista Tele?", "Corré los tests", "Explicame el último cambio")
_NUMERADO = re.compile(r"^\s*(\d{1,2})[.)]\s+(.*)$")
_VINETA = re.compile(r"^\s*[-*•]\s+(.*)$")
_TITULO = re.compile(r"^\s*(?:#{1,4}\s+(.+?)|\*\*([^*]+?)\*\*:?)\s*$")
_ITEM_CON_TITULO = re.compile(r"^\*\*(.+?)\*\*\s*[:.—–-]?\s*(.*)$")


# --- Formato de las respuestas (sin Tk) ------------------------------------------------------------------

def bloques(texto: str) -> list[tuple]:
    """El markdown de Claude en bloques: ("parrafo", texto) · ("titulo", texto) · ("codigo", texto) ·
    ("numerada", [(n, titulo, detalle)]) · ("lista", [texto])."""
    salida: list[tuple] = []
    parrafo: list[str] = []
    lineas = (texto or "").replace("\r\n", "\n").split("\n")

    def cerrar_parrafo() -> None:
        if parrafo:
            salida.append(("parrafo", " ".join(p.strip() for p in parrafo)))
            parrafo.clear()

    i = 0
    while i < len(lineas):
        linea = lineas[i]
        if linea.strip().startswith("```"):
            cerrar_parrafo()
            codigo = []
            i += 1
            while i < len(lineas) and not lineas[i].strip().startswith("```"):
                codigo.append(lineas[i])
                i += 1
            salida.append(("codigo", "\n".join(codigo)))
        elif not linea.strip():
            cerrar_parrafo()
        elif (m := _NUMERADO.match(linea)) is not None:
            cerrar_parrafo()
            cuerpo = m.group(2).strip()
            con_titulo = _ITEM_CON_TITULO.match(cuerpo)
            item = (m.group(1), con_titulo.group(1).strip(), con_titulo.group(2).strip()) if con_titulo \
                else (m.group(1), "", cuerpo)
            if salida and salida[-1][0] == "numerada":
                salida[-1][1].append(item)
            else:
                salida.append(("numerada", [item]))
        elif (m := _VINETA.match(linea)) is not None:
            cerrar_parrafo()
            if salida and salida[-1][0] == "lista":
                salida[-1][1].append(m.group(1).strip())
            else:
                salida.append(("lista", [m.group(1).strip()]))
        elif (m := _TITULO.match(linea)) is not None:
            cerrar_parrafo()
            salida.append(("titulo", (m.group(1) or m.group(2)).strip().rstrip(":")))
        else:
            parrafo.append(linea)
        i += 1
    cerrar_parrafo()
    return salida


def segmentos(texto: str) -> list[tuple[str, str]]:
    """[(texto, estilo)] con estilo "", "negrita" o "codigo" («**x**» y «`x`»)."""
    partes = []
    for trozo in re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", texto or ""):
        if not trozo:
            continue
        if trozo.startswith("**") and trozo.endswith("**") and len(trozo) > 4:
            partes.append((trozo[2:-2], "negrita"))
        elif trozo.startswith("`") and trozo.endswith("`") and len(trozo) > 2:
            partes.append((trozo[1:-1], "codigo"))
        else:
            partes.append((trozo, ""))
    return partes


def texto_plano(texto: str) -> str:
    """Para copiar: sin los ** ni las comillas invertidas."""
    return re.sub(r"\*\*([^*]+)\*\*|`([^`]+)`", lambda m: m.group(1) or m.group(2), texto or "")


# --- Vista -----------------------------------------------------------------------------------------------

def _F(tipo: str, tam: int, *estilo: str) -> tuple:
    from jarvis_ui_inicio import F

    return F(tipo, tam, *estilo)


class TextoAjustado(tk.Text):
    """Text de solo lectura que toma el alto de su contenido (para negritas y código dentro del texto)."""

    al_cambiar = None  # lo pone la vista: recalcular el área de desplazamiento cuando cambia un alto

    def __init__(self, padre: tk.Misc, fondo: str, fg: str, tam: int = 11) -> None:
        super().__init__(padre, bg=fondo, fg=fg, relief="flat", bd=0, highlightthickness=0, wrap="word",
                         font=_F("texto", tam), height=1, padx=0, pady=0, cursor="arrow", spacing1=1, spacing3=1)
        self.tag_configure("negrita", font=_F("texto_m", tam))
        self.tag_configure("codigo", font=_F("mono", tam - 1), background=t.PANEL_LIGHT, foreground=t.ORB_BRIGHT)
        self.bind("<Configure>", lambda _e: kit.postergar(self, self.ajustar, 30, clave="alto"), add="+")

    def poner(self, texto: str) -> "TextoAjustado":
        self.configure(state="normal")
        self.delete("1.0", "end")
        for trozo, estilo in segmentos(texto):
            self.insert("end", trozo, (estilo,) if estilo else ())
        self.configure(state="disabled")
        self.ajustar()
        return self

    def ajustar(self) -> None:
        if not self.winfo_exists():
            return
        try:
            # Hasta «end» (con el salto final): «end-1c» cuenta los cortes, una línea menos que las que se
            # ven, y la última quedaba oculta. «update»: con el ancho actual, no el de antes.
            cuenta = self.count("1.0", "end", "update", "displaylines")
        except tk.TclError:
            return
        lineas = cuenta[0] if isinstance(cuenta, tuple) else (cuenta or 0)
        lineas = max(1, int(lineas))
        if int(self.cget("height")) != lineas:
            self.configure(height=lineas)
            if callable(TextoAjustado.al_cambiar):
                TextoAjustado.al_cambiar()


def ajustar_al_ancho(etiqueta: tk.Label, padre: tk.Misc, resta: int = 0, maximo: int | None = None) -> None:
    """Parte el texto de ``etiqueta`` al ancho de ``padre`` (menos ``resta``) cada vez que cambia: con
    Jarvis a media pantalla, un ``wraplength`` fijo dejaba el texto cortado."""
    def acomodar(_evento=None) -> None:
        if not etiqueta.winfo_exists():
            return
        ancho = padre.winfo_width() - resta
        if ancho > 40:
            etiqueta.configure(wraplength=min(ancho, maximo) if maximo else ancho)

    padre.bind("<Configure>", acomodar, add="+")
    acomodar()


class VistaClaude:
    def __init__(self, app, page: tk.Frame) -> None:
        self.app = app
        e = self.e = kit.escala(page)
        self._mostrados = 0
        self._imagenes: list = []

        marco = tk.Frame(page, bg=t.BG, padx=round(36 * e), pady=round(24 * e))
        marco.pack(fill="both", expand=True)
        marco.grid_columnconfigure(0, weight=1)
        marco.grid_rowconfigure(1, weight=1)
        self._cabecera(marco)

        caja = tk.Frame(marco, bg=t.BG)
        caja.grid(row=1, column=0, sticky="nsew", pady=(round(18 * e), round(12 * e)))
        self.lienzo = tk.Canvas(caja, bg=t.BG, highlightthickness=0, bd=0)
        barra = ttk.Scrollbar(caja, orient="vertical", command=self.lienzo.yview, style="Jarvis.Vertical.TScrollbar")
        self.lienzo.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y")
        self.lienzo.pack(side="left", fill="both", expand=True)
        self.lista = tk.Frame(self.lienzo, bg=t.BG)
        self.lista.jarvis_scroll = self.lienzo
        self._item = self.lienzo.create_window((0, 0), window=self.lista, anchor="nw")
        self.lienzo.bind("<Configure>", self._al_cambiar_ancho, add="+")
        self.lista.bind("<Configure>", lambda _e: kit.postergar(self.lienzo, self._acomodar, 40, clave="lista"), add="+")

        self._sugerencias(marco)
        self._entrada(marco)
        nota = tk.Label(marco, text="Claude recuerda la conversación hasta que toques «Nueva conversación». «Dictar» "
                        "escribe lo que decís en el cuadro; también por voz: «Claude, …».", bg=t.BG, fg=t.MUTED,
                        font=_F("texto", 9), anchor="w", justify="left")
        nota.grid(row=4, column=0, sticky="ew", pady=(round(6 * e), 0))
        ajustar_al_ancho(nota, marco, round(80 * e))

        TextoAjustado.al_cambiar = lambda: kit.postergar(self.lienzo, self._acomodar, 40, clave="lista")
        app._claude_pintar = self.pintar
        app._claude_pintar_estado = self.pintar_estado
        self.pintar()
        self.pintar_estado(False, "")

    # --- Piezas fijas ------------------------------------------------------------------------------

    def _icono(self, padre: tk.Misc, lado: int, tam: int) -> tk.Frame:
        caja = tk.Frame(padre, bg=t.PANEL_LIGHT, width=lado, height=lado, highlightthickness=1,
                        highlightbackground=t.BORDER_STRONG)
        caja.pack_propagate(False)
        etiqueta = tk.Label(caja, bg=t.PANEL_LIGHT)
        etiqueta.place(relx=0.5, rely=0.5, anchor="center")
        try:
            foto = self.app._iconos().foto("claude", t.VIOLET, tam)
            etiqueta.configure(image=foto)
            self._imagenes.append(foto)
        except Exception:
            etiqueta.configure(text="✳", fg=t.VIOLET, font=_F("titulo", tam // 2 + 6))
        return caja

    def _cabecera(self, marco: tk.Frame) -> None:
        """Ícono, título y botones. Si no entran a lo ancho (Jarvis a media pantalla), los botones bajan a
        un segundo renglón y la descripción se parte en líneas (antes los botones quedaban afuera)."""
        app, e = self.app, self.e
        fila = tk.Frame(marco, bg=t.BG)
        fila.grid(row=0, column=0, sticky="ew")
        fila.grid_columnconfigure(1, weight=1)
        self._icono(fila, round(44 * e), round(22 * e)).grid(row=0, column=0, sticky="nw")
        textos = tk.Frame(fila, bg=t.BG)
        textos.grid(row=0, column=1, sticky="ew", padx=(round(14 * e), round(14 * e)))
        tk.Label(textos, text="Claude Code", bg=t.BG, fg=t.TEXT, font=_F("titulo_m", 19), anchor="w").pack(anchor="w")
        descripcion = tk.Label(textos, text="Trabaja en el código de Jarvis: lee, edita y corre los tests. "
                               "«Instalar cambios» compila y reinstala Jarvis.", bg=t.BG, fg=t.MUTED,
                               font=_F("texto", 10), anchor="w", justify="left")
        descripcion.pack(anchor="w", fill="x")
        botones = tk.Frame(fila, bg=t.BG)
        estilo = dict(bg=t.PANEL, activebackground=t.HOVER, activeforeground=t.TEXT, relief="flat", bd=0,
                      cursor="hand2", font=_F("texto_m", 10), padx=round(16 * e), pady=round(9 * e),
                      highlightthickness=1)
        app.claude_state = tk.Label(botones, text="●  LISTO", bg=t.BG, fg=t.CYAN, font=_F("mono", 9, "bold"),
                                    padx=round(14 * e), pady=round(7 * e), highlightthickness=1,
                                    highlightbackground=t.BORDER_STRONG)
        app.claude_state.pack(side="left")
        tk.Button(botones, text="＋  Nueva conversación", command=app._claude_new, fg=t.TEXT,
                  highlightbackground=t.BORDER_STRONG, **estilo).pack(side="left", padx=(round(8 * e), 0))
        tk.Button(botones, text="⟳  Instalar cambios", command=app._claude_install, fg=t.CYAN,
                  highlightbackground=t.BORDER_STRONG, **estilo).pack(side="left", padx=(round(8 * e), 0))
        app.claude_stop_button = tk.Button(botones, text="■  Detener", command=app._claude_stop, fg=t.ERROR,
                                           disabledforeground=t.MUTED, highlightbackground=t.BORDER, **estilo)
        app.claude_stop_button.pack(side="left", padx=(round(8 * e), 0))
        self._botones_abajo: bool | None = None

        def acomodar(_evento=None) -> None:
            ancho = fila.winfo_width()
            if ancho <= 1:
                return
            abajo = botones.winfo_reqwidth() + round(320 * e) > ancho
            if abajo != self._botones_abajo:
                self._botones_abajo = abajo
                if abajo:
                    botones.grid(row=1, column=0, columnspan=2, sticky="w", pady=(round(12 * e), 0))
                else:
                    botones.grid(row=0, column=2, sticky="e")
            libre = ancho - round(58 * e) - (0 if abajo else botones.winfo_reqwidth())
            descripcion.configure(wraplength=max(round(160 * e), libre))

        botones.grid(row=0, column=2, sticky="e")
        fila.bind("<Configure>", acomodar, add="+")

    def _sugerencias(self, marco: tk.Frame) -> None:
        e = self.e
        fila = tk.Frame(marco, bg=t.BG)
        fila.grid(row=2, column=0, sticky="ew", pady=(0, round(10 * e)))
        for texto in SUGERENCIAS:
            boton = tk.Button(fila, text=texto, command=lambda x=texto: self._usar_sugerencia(x), bg=t.PANEL,
                              fg=t.ORB_BRIGHT, activebackground=t.HOVER, activeforeground=t.TEXT, relief="flat",
                              bd=0, cursor="hand2", font=_F("texto", 9), padx=round(14 * e), pady=round(6 * e),
                              highlightthickness=1, highlightbackground=t.BORDER_STRONG)
            boton.pack(side="left", padx=(0, round(8 * e)))

    def _entrada(self, marco: tk.Frame) -> None:
        app, e = self.app, self.e
        caja = tk.Frame(marco, bg=t.PANEL, highlightthickness=1, highlightbackground=t.BORDER_STRONG,
                        highlightcolor=t.CYAN, padx=round(16 * e), pady=round(8 * e))
        caja.grid(row=3, column=0, sticky="ew")
        entrada = tk.Text(caja, height=2, bg=t.PANEL, fg=t.TEXT, insertbackground=t.TEXT, relief="flat", bd=0,
                          wrap="word", font=_F("texto", 11), highlightthickness=0, pady=round(6 * e))
        app.claude_input = entrada
        self._placeholder(entrada)
        app.claude_send_button = tk.Button(caja, text="Enviar  ➤", command=self._enviar, bg=t.VIOLET, fg=t.BG,
                                           activebackground=t.TEXT, activeforeground=t.BG, relief="flat", bd=0,
                                           cursor="hand2", font=_F("texto_m", 10), padx=round(20 * e),
                                           pady=round(10 * e))
        app.claude_send_button.pack(side="right", anchor="s", padx=(round(12 * e), 0))
        self.mic = tk.Button(caja, text="🎤  Dictar", command=app._claude_dictar, bg=t.PANEL_LIGHT, fg=t.VIOLET,
                             activebackground=t.HOVER, activeforeground=t.TEXT, relief="flat", bd=0, cursor="hand2",
                             font=_F("texto_m", 10), padx=round(14 * e), pady=round(10 * e), highlightthickness=1,
                             highlightbackground=t.BORDER_STRONG)
        self.mic.pack(side="right", anchor="s", padx=(round(12 * e), 0))
        entrada.pack(side="left", fill="both", expand=True)  # después de los botones: si falta ancho, se achica él
        entrada.bind("<Control-Return>", self._enviar)
        app._claude_pintar_mic = self.pintar_mic
        app._claude_insertar = self.insertar
        self.pintar_mic(app.__dict__.get("_claude_mic", ""))

    def pintar_mic(self, estado: str) -> None:
        """«grabando» (rojo, tocar para terminar), «transcribiendo» (deshabilitado) o "" (listo)."""
        if not self.mic.winfo_exists():
            return
        if estado == "grabando":
            self.mic.configure(text="■  Terminar", fg=t.ERROR, state="normal", highlightbackground=t.ERROR)
        elif estado == "transcribiendo":
            self.mic.configure(text="…  Transcribiendo", state="disabled", disabledforeground=t.MUTED,
                               highlightbackground=t.BORDER_STRONG)
        else:
            self.mic.configure(text="🎤  Dictar", fg=t.VIOLET, state="normal", highlightbackground=t.BORDER_STRONG)

    def insertar(self, texto: str) -> None:
        """El dictado se suma al final del cuadro, sin enviar: lo revisás y tocás Enviar."""
        entrada = self.app.claude_input
        if getattr(entrada, "_jarvis_vacio", False):
            entrada.delete("1.0", "end")
            entrada.configure(fg=t.TEXT)
            entrada._jarvis_vacio = False
        previo = entrada.get("1.0", "end-1c")
        if previo and not previo.endswith((" ", "\n")):
            texto = " " + texto
        entrada.insert("end", texto)
        entrada.see("end")
        entrada.focus_set()

    def _placeholder(self, entrada: tk.Text) -> None:
        texto = "Pedile un cambio a Claude… (Ctrl+Enter envía)"

        def mostrar(_e=None) -> None:
            if not entrada.get("1.0", "end-1c").strip():
                entrada.delete("1.0", "end")
                entrada.insert("1.0", texto)
                entrada.configure(fg=t.MUTED)
                entrada._jarvis_vacio = True

        def ocultar(_e=None) -> None:
            if getattr(entrada, "_jarvis_vacio", False):
                entrada.delete("1.0", "end")
                entrada.configure(fg=t.TEXT)
                entrada._jarvis_vacio = False

        entrada.bind("<FocusIn>", ocultar, add="+")
        entrada.bind("<FocusOut>", mostrar, add="+")
        mostrar()

    def _mensaje_escrito(self) -> str:
        entrada = self.app.claude_input
        if getattr(entrada, "_jarvis_vacio", False):
            return ""
        return entrada.get("1.0", "end-1c").strip()

    def _enviar(self, _evento=None) -> str:
        app = self.app
        mensaje = self._mensaje_escrito()
        if mensaje and not app._claude().ocupado():
            app.claude_input.delete("1.0", "end")
            app._claude_send(mensaje)
        elif mensaje:
            app._set_status("CLAUDE TODAVÍA ESTÁ TRABAJANDO", t.ERROR)
        return "break"

    def _usar_sugerencia(self, texto: str) -> None:
        entrada = self.app.claude_input
        entrada.delete("1.0", "end")
        entrada.configure(fg=t.TEXT)
        entrada._jarvis_vacio = False
        entrada.insert("1.0", texto)
        entrada.focus_set()

    # --- Conversación ------------------------------------------------------------------------------

    def _al_cambiar_ancho(self, evento) -> None:
        self.lienzo.itemconfigure(self._item, width=evento.width)

    def _acomodar(self, al_final: bool | None = None) -> None:
        """El área de desplazamiento al alto real; abajo de todo si llegó algo nuevo o ya estabas abajo."""
        if not self.lienzo.winfo_exists():
            return
        if al_final is None:
            al_final = self.lienzo.yview()[1] >= 0.98 or getattr(self, "_bajar", False)
        self.lista.update_idletasks()
        self.lienzo.configure(scrollregion=(0, 0, self.lienzo.winfo_width(), self.lista.winfo_reqheight()))
        if al_final:
            self.lienzo.yview_moveto(1.0)
        self._bajar = False

    def pintar(self) -> None:
        if not self.lista.winfo_exists():
            return
        historial = self.app._claude_historial() or []
        if len(historial) < self._mostrados or not historial:
            for hijo in self.lista.winfo_children():
                hijo.destroy()
            self._mostrados = 0
        if not historial:
            self._vacio()
            return
        if self._mostrados == 0:
            for hijo in self.lista.winfo_children():
                hijo.destroy()
        for rol, mensaje, hora in historial[self._mostrados:]:
            if rol == "tú":
                self._burbuja_tuya(mensaje, hora)
            else:
                self._respuesta(rol, mensaje, hora)
        self._mostrados = len(historial)
        self._bajar = True
        self.lista.after(60, self._acomodar)

    def _vacio(self) -> None:
        e = self.e
        caja = tk.Frame(self.lista, bg=t.BG)
        caja.pack(fill="x", pady=round(60 * e))
        self._icono(caja, round(56 * e), round(28 * e)).pack()
        tk.Label(caja, text="Todavía no le escribiste a Claude", bg=t.BG, fg=t.TEXT, font=_F("titulo_m", 15)).pack(
            pady=(round(14 * e), 0))
        tk.Label(caja, text="Pedile un cambio en Jarvis o una pregunta sobre su código. Probá una sugerencia de abajo.",
                 bg=t.BG, fg=t.MUTED, font=_F("texto", 10)).pack(pady=(round(4 * e), 0))

    def _burbuja_tuya(self, mensaje: str, hora: str) -> None:
        e = self.e
        fila = tk.Frame(self.lista, bg=t.BG)
        fila.pack(fill="x", pady=(round(8 * e), round(8 * e)))
        columna = tk.Frame(fila, bg=t.BG)
        columna.pack(side="right", padx=(round(60 * e), round(4 * e)))
        tk.Label(columna, text=f"TÚ  ·  {hora}", bg=t.BG, fg=t.MUTED, font=_F("mono", 8)).pack(anchor="e")
        burbuja = tk.Frame(columna, bg=t.CYAN_DARK, padx=round(16 * e), pady=round(12 * e), highlightthickness=1,
                           highlightbackground=t.BORDER_STRONG)
        burbuja.pack(anchor="e", pady=(round(4 * e), 0))
        texto = tk.Label(burbuja, text=mensaje.strip(), bg=t.CYAN_DARK, fg=t.TEXT, font=_F("texto", 11),
                         justify="left", wraplength=round(560 * e), anchor="w")
        texto.pack(anchor="w")
        ajustar_al_ancho(texto, self.lista, round(110 * e), round(560 * e))

    def _respuesta(self, rol: str, mensaje: str, hora: str) -> None:
        e = self.e
        error = rol == "error"
        color = t.ERROR if error else (t.MUTED if rol == "info" else t.VIOLET)
        nombre = {"claude": "CLAUDE", "error": "AVISO", "info": "JARVIS"}.get(rol, rol.upper())
        fila = tk.Frame(self.lista, bg=t.BG)
        fila.pack(fill="x", pady=(round(8 * e), round(10 * e)))
        self._icono(fila, round(32 * e), round(16 * e)).pack(side="left", anchor="n")
        cuerpo = tk.Frame(fila, bg=t.BG)
        cuerpo.pack(side="left", fill="x", expand=True, padx=(round(14 * e), round(120 * e)))
        tk.Label(cuerpo, text=f"{nombre}  ·  {hora}", bg=t.BG, fg=color, font=_F("mono", 8, "bold"), anchor="w").pack(
            anchor="w")
        destino = cuerpo
        if error:
            destino = tk.Frame(cuerpo, bg=t.PANEL, padx=round(14 * e), pady=round(10 * e), highlightthickness=1,
                               highlightbackground=t.ERROR)
            destino.pack(fill="x", pady=(round(6 * e), 0))
        fondo = destino.cget("bg")
        for bloque in bloques(mensaje):
            self._bloque(destino, bloque, fondo)
        if rol == "claude":
            acciones = tk.Frame(cuerpo, bg=t.BG)
            acciones.pack(anchor="w", pady=(round(8 * e), 0))
            for texto, comando in (("Copiar", lambda m=mensaje: self._copiar(m)),
                                   ("Escuchar resumen", lambda m=mensaje: self._escuchar(m))):
                tk.Button(acciones, text=texto, command=comando, bg=t.BG, fg=t.MUTED, activebackground=t.HOVER,
                          activeforeground=t.TEXT, relief="flat", bd=0, cursor="hand2", font=_F("texto", 9),
                          padx=round(10 * e), pady=round(4 * e), highlightthickness=1,
                          highlightbackground=t.BORDER).pack(side="left", padx=(0, round(6 * e)))

    def _bloque(self, padre: tk.Frame, bloque: tuple, fondo: str) -> None:
        e = self.e
        tipo, valor = bloque
        if tipo == "parrafo":
            TextoAjustado(padre, fondo, t.TEXT).poner(valor).pack(fill="x", pady=(round(6 * e), 0))
        elif tipo == "titulo":
            titulo = tk.Label(padre, text=valor, bg=fondo, fg=t.TEXT, font=_F("titulo_m", 12), anchor="w",
                              justify="left")
            titulo.pack(anchor="w", pady=(round(12 * e), round(2 * e)))
            ajustar_al_ancho(titulo, padre)
        elif tipo == "codigo":
            caja = tk.Frame(padre, bg=t.PANEL_LIGHT, padx=round(12 * e), pady=round(8 * e), highlightthickness=1,
                            highlightbackground=t.BORDER)
            caja.pack(fill="x", pady=(round(6 * e), 0))
            codigo = tk.Label(caja, text=valor, bg=t.PANEL_LIGHT, fg=t.ORB_BRIGHT, font=_F("mono", 9),
                              justify="left", anchor="w")
            codigo.pack(anchor="w")
            ajustar_al_ancho(codigo, caja, round(26 * e))
        elif tipo == "lista":
            for item in valor:
                fila = tk.Frame(padre, bg=fondo)
                fila.pack(fill="x", pady=(round(3 * e), 0))
                tk.Label(fila, text="•", bg=fondo, fg=t.VIOLET, font=_F("texto_m", 11)).pack(side="left", anchor="n")
                TextoAjustado(fila, fondo, t.TEXT).poner(item).pack(side="left", fill="x", expand=True,
                                                                  padx=(round(8 * e), 0))
        elif tipo == "numerada":
            con_titulos = all(titulo for _n, titulo, _d in valor)
            rejilla = tk.Frame(padre, bg=fondo)
            rejilla.pack(fill="x", pady=(round(8 * e), 0))
            columnas = 2 if con_titulos and len(valor) > 1 else 1
            for c in range(columnas):
                rejilla.grid_columnconfigure(c, weight=1, uniform="tarjetas")
            for i, (n, titulo, detalle) in enumerate(valor):
                tarjeta = tk.Frame(rejilla, bg=t.PANEL, padx=round(12 * e), pady=round(10 * e), highlightthickness=1,
                                   highlightbackground=t.BORDER)
                tarjeta.grid(row=i // columnas, column=i % columnas, sticky="nsew", padx=(0, round(10 * e)),
                             pady=(0, round(10 * e)))
                tk.Label(tarjeta, text=f"{int(n):02d}", bg=t.PANEL, fg=t.VIOLET, font=_F("mono", 10, "bold")).pack(
                    side="left", anchor="n")
                textos = tk.Frame(tarjeta, bg=t.PANEL)
                textos.pack(side="left", fill="both", expand=True, padx=(round(10 * e), 0))
                if titulo:
                    TextoAjustado(textos, t.PANEL, t.TEXT, 10).poner(f"**{titulo}**").pack(fill="x")
                if detalle:
                    TextoAjustado(textos, t.PANEL, t.MUTED if titulo else t.TEXT, 10).poner(detalle).pack(
                        fill="x", pady=(round(2 * e), 0))

    def _copiar(self, mensaje: str) -> None:
        raiz = self.app.root
        raiz.clipboard_clear()
        raiz.clipboard_append(texto_plano(mensaje))
        self.app._set_status("RESPUESTA DE CLAUDE COPIADA", t.CYAN)

    def _escuchar(self, mensaje: str) -> None:
        import jarvis_claude

        self.app._hablar_aviso(jarvis_claude.resumen_hablado(mensaje) or "Claude terminó.")

    # --- Estado ------------------------------------------------------------------------------------

    def pintar_estado(self, ocupado: bool, progreso: str) -> None:
        app = self.app
        if not app.claude_state.winfo_exists():
            return
        if ocupado:
            texto = "●  TRABAJANDO" + (f" · {progreso.upper()}" if progreso else "")
            app.claude_state.configure(text=texto[:60], fg=t.VIOLET, highlightbackground=t.VIOLET)
        else:
            app.claude_state.configure(text="●  LISTO", fg=t.CYAN, highlightbackground=t.BORDER_STRONG)
        app.claude_stop_button.configure(state="normal" if ocupado else "disabled")


def construir(app, page: tk.Frame) -> None:
    app._vista_claude = VistaClaude(app, page)
