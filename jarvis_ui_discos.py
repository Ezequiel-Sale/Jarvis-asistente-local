"""Discos (2026-12-24, pedido del usuario): qué ocupa lugar en cada disco y qué se puede borrar.

Diseño «A · Consola», elegido por el usuario entre tres del lienzo de diseño (``jarvis_ui_consola``, el mismo de Luces, Enchufes y
Energía). A la izquierda, una fila por disco (un aro con lo usado, lo libre y el total) y «Para revisar». A la derecha, lo que
ocupa el disco elegido, carpeta por carpeta (se entra tocando), o las sugerencias para borrar: ninguna viene marcada, cada una
dice si va a la Papelera o se borra para siempre, y «Borrar» pregunta antes.

Los datos llegan como evento ``discos_datos`` (``DiscosMixin``) a ``pintar``.
"""

from __future__ import annotations

import os
import tkinter as tk
from datetime import datetime

import jarvis_discos as discos
import jarvis_theme as t
import jarvis_ui_consola as consola
import jarvis_ui_kit as kit
from jarvis_ui_energia import Aro

REVISAR = "revisar"
MAXIMO_FILAS = 12


def color_clase(clase: str) -> str:
    return {discos.JUEGOS: t.CYAN, discos.PROGRAMAS: t.VIOLET, discos.PERSONAL: "#FFB547", discos.CACHE: "#2BD9A8"}.get(clase, t.MUTED)


def color_uso(disco: dict) -> str:
    libre = disco["libre"] / disco["total"] if disco["total"] else 1
    return t.ERROR if libre < 0.05 else "#FFB547" if libre < 0.12 else t.CYAN


class FilaDisco(consola.Fila):
    def _crear_aro(self, lado: int) -> Aro:
        aro = Aro(self.marco, lado)
        self.letra = aro.lienzo.create_text(lado / 2, lado / 2, text="", fill=t.TEXT, font=("Segoe UI", 9, "bold"))
        return aro

    def _alternar(self, encendida: bool) -> None:  # no hay nada que prender
        pass

    def poner_disco(self, letra: str, nombre: str, detalle: str, partes: list[tuple[float, str]], elegida: bool,
                    tinta: str | None = None) -> None:
        self.nombre.configure(text=nombre)
        self.detalle.configure(text=detalle, fg=tinta or t.MUTED)
        self.fondo = "PANEL_LIGHT" if elegida else "PANEL"
        color = getattr(t, self.fondo)
        self.marco.configure(bg=color, highlightbackground=t.CYAN if elegida else t.BORDER)
        for widget in (self.textos, self.nombre, self.detalle, self.caja_interruptor):
            widget.configure(bg=color)
        self.aro.pintar(partes, self.fondo)
        self.aro.lienzo.itemconfigure(self.letra, text=letra)
        self.aro.lienzo.tag_raise(self.letra)


class VistaDiscos(consola.Consola):
    texto_buscar = None
    con_cuenta = False

    def __init__(self, app, page: tk.Frame) -> None:
        self.datos: dict = {"discos": [], "arboles": {}, "momento": 0, "revisar": None}
        self.ruta: list[str] = []
        self.marcadas: set[str] = set()
        self.confirmando = False
        super().__init__(app, page)
        self._pintar()

    def seguir_de(self, anterior: "VistaDiscos") -> None:
        """La misma vista, rearmada por un cambio de escala."""
        self.seleccion, self.ruta, self.marcadas = anterior.seleccion, anterior.ruta, anterior.marcadas
        self.pintar(anterior.datos)

    # --- Armado -----------------------------------------------------------------------------------------
    def _armar_pie(self, caja: tk.Frame) -> None:
        aviso = kit.nota(caja, "También por voz: «¿qué ocupa espacio en el disco D?» o «¿qué puedo borrar?».")
        aviso.configure(padx=0, bd=0)
        aviso.pack(fill="x")

    def _armar_panel(self, panel: tk.Frame) -> None:
        self.contenido = tk.Frame(panel, bg=t.PANEL)
        self.contenido.pack(fill="both", expand=True)

    def entrar(self) -> None:  # ⟳
        self.mostrar("Midiendo los discos… puede tardar un par de minutos.")
        self.app._discos_cargar(medir=True)

    # --- Acciones ---------------------------------------------------------------------------------------
    def elegir_disco(self, unidad: str) -> None:
        self._elegir(REVISAR if unidad == REVISAR else unidad.rstrip("\\/").upper())

    def _elegir(self, clave: str) -> None:
        self.seleccion, self.ruta, self.confirmando = clave, [], False
        self._pintar()
        self.lienzo.yview_moveto(0)

    def _ir(self, ruta: list[str]) -> None:
        self.ruta = ruta
        self._pintar_panel()

    def _abrir(self) -> None:
        carpeta = os.path.join(self.seleccion + "\\", *self.ruta)
        try:
            os.startfile(carpeta)
        except OSError:
            self.mostrar_error("Windows no pudo abrir esa carpeta.")

    def _marcar(self, clave: str) -> None:
        self.marcadas ^= {clave}
        self.confirmando = False
        self._pintar_panel()

    def _elegidas(self) -> list:
        return [s for s in self.datos["revisar"] or [] if s.id in self.marcadas]

    def _borrar(self) -> None:
        elegidas = self._elegidas()
        if not elegidas:
            return
        if not self.confirmando:
            self.confirmando = True
            self._pintar_panel()
            return
        self.confirmando = False
        self._pintar_panel()
        self.app._discos_liberar(elegidas)

    def _no_borrar(self) -> None:
        self.confirmando = False
        self._pintar_panel()

    def al_liberar(self, texto: str) -> None:
        self.marcadas.clear()
        self.mostrar(texto)

    # --- Pintar -----------------------------------------------------------------------------------------
    def pintar(self, datos: dict) -> None:
        if not self.page.winfo_exists():
            return
        if datos.get("revisar") is None and self.datos.get("revisar") is not None:
            datos = {**datos, "revisar": self.datos["revisar"]}  # las de antes, hasta que lleguen las nuevas
        self.datos = datos
        self.marcadas &= {s.id for s in datos["revisar"] or []}
        if self.seleccion != REVISAR and self.seleccion not in [d["unidad"] for d in datos["discos"]]:
            self.seleccion = datos["discos"][0]["unidad"] if datos["discos"] else None
        while self.ruta and discos.nodo_en(datos["arboles"].get(self.seleccion, {}), self.ruta) is None:
            self.ruta = self.ruta[:-1]
        if datos["momento"]:
            self.mostrar("")
        self._pintar()

    def _pintar(self) -> None:
        lista = self.datos["discos"]
        momento = self.datos["momento"]
        self.resumen.configure(text=f"MEDIDO EL {datetime.fromtimestamp(momento):%d/%m A LAS %H:%M}" if momento else "SIN MEDIR TODAVÍA")
        self._rehacer_filas([d["unidad"] for d in lista] + [REVISAR], FilaDisco)
        for d in lista:
            self.filas[d["unidad"]].poner_disco(d["unidad"], f"{discos.texto_gb(d['libre'])} libres", f"de {discos.texto_gb(d['total'])}",
                                                [(1 - d["libre"] / d["total"] if d["total"] else 0, color_uso(d))],
                                                self.seleccion == d["unidad"])
        revisar = self.datos["revisar"]
        detalle = "buscando…" if revisar is None else "nada por ahora" if not revisar else \
            f"{len(revisar)} {'cosa' if len(revisar) == 1 else 'cosas'} · {discos.texto_gb(sum(s.bytes for s in revisar))}"
        self.filas[REVISAR].poner_disco("✓", "Para revisar", detalle, [(1.0, "#2BD9A8")] if revisar else [], self.seleccion == REVISAR,
                                        "#2BD9A8" if revisar else None)
        self._pintar_panel()

    def _pintar_panel(self) -> None:
        for hijo in self.contenido.winfo_children():
            hijo.destroy()
        if self.seleccion == REVISAR:
            self._panel_revisar()
        elif any(d["unidad"] == self.seleccion for d in self.datos["discos"]):
            self._panel_disco()
        else:  # recién abierta (2026-12-24: tocar un disco en Inicio antes de que llegaran los datos fallaba)
            self._nota(self.contenido, "Leyendo los discos…")
        contornear = getattr(self.app, "_contornear", None)
        if callable(contornear):
            contornear(self.contenido)

    def _nota(self, padre: tk.Misc, texto: str, fg: str | None = None, fondo: str = "PANEL") -> tk.Label:
        nota = kit.nota(padre, texto, fondo=fondo)
        nota.configure(padx=0, bd=0)
        if fg:
            nota.configure(fg=fg)
        nota.pack(fill="x")
        return nota

    def _panel_disco(self) -> None:
        e, caja = self.e, self.contenido
        disco = next(d for d in self.datos["discos"] if d["unidad"] == self.seleccion)
        arbol = self.datos["arboles"].get(self.seleccion)
        arriba = tk.Frame(caja, bg=t.PANEL)
        arriba.pack(fill="x")
        kit.boton(arriba, "ABRIR CARPETA", self._abrir, pady=round(5 * e)).pack(side="right")
        if self.ruta:
            kit.boton(arriba, "‹  VOLVER", lambda: self._ir(self.ruta[:-1]), pady=round(5 * e)).pack(side="left")
        donde = " › ".join([f"Disco {self.seleccion}", *(discos.nombre_visible(self.ruta[:i + 1]) for i in range(len(self.ruta)))])
        camino = kit.TextoDeslizante(caja, bg=t.PANEL, fg=t.VIOLET, font=("Consolas", 9, "bold"))
        camino.configure(text=donde)
        camino.pack(fill="x", pady=(round(10 * e), 0))
        usado = disco["total"] - disco["libre"]
        if arbol is None:
            self._nota(caja, "Este disco todavía no se midió: tocá ⟳.")
            return
        nodo = discos.nodo_en(arbol, self.ruta)
        total = nodo["b"] if self.ruta else usado
        tk.Label(caja, text=discos.texto_gb(total), bg=t.PANEL, fg=t.TEXT, font=("Segoe UI", 20, "bold"), anchor="w", padx=0, bd=0).pack(fill="x")
        self._nota(caja, "en esta carpeta" if self.ruta else f"usados, quedan {discos.texto_gb(disco['libre'])}")
        filas = discos.filas(arbol, self.ruta, usado=usado, maximo=MAXIMO_FILAS)
        base = max(1, total if self.ruta else disco["total"])
        barra = tk.Canvas(caja, height=round(12 * e), bg=t.BG, highlightthickness=0, bd=0)
        barra.pack(fill="x", pady=(round(10 * e), round(6 * e)))

        def dibujar(_evento=None) -> None:
            barra.delete("all")
            ancho, x = barra.winfo_width(), 0.0
            for f in filas:
                largo = f["bytes"] / base * ancho
                if largo >= 1:
                    barra.create_rectangle(x, 0, x + max(1, largo - 2), round(12 * e), fill=color_clase(f["clase"]), width=0)
                x += largo
        barra.bind("<Configure>", dibujar)
        for f in filas:
            self._fila_carpeta(caja, f)
        if arbol.get("cortado"):
            self._nota(caja, "La medición se cortó por tiempo: puede faltar algo.", t.ERROR)

    def _fila_carpeta(self, caja: tk.Frame, f: dict) -> None:
        e = self.e
        fila = tk.Frame(caja, bg=t.PANEL, cursor="hand2" if f["entra"] else "")
        fila.pack(fill="x")
        dentro = tk.Frame(fila, bg=t.PANEL)
        dentro.pack(fill="x", pady=round(6 * e))
        punto = tk.Frame(dentro, bg=color_clase(f["clase"]), width=round(9 * e), height=round(9 * e))
        punto.pack(side="left", padx=(0, round(10 * e)))
        flecha = tk.Label(dentro, text="›" if f["entra"] else "", bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 11), width=2, padx=0, bd=0)
        flecha.pack(side="right")
        tamano = tk.Label(dentro, text=discos.texto_gb(f["bytes"]), bg=t.PANEL, fg=t.TEXT, font=("Segoe UI", 10, "bold"), width=8, anchor="e",
                          padx=0, bd=0)
        tamano.pack(side="right")
        de = tk.Label(dentro, text="" if f.get("otros") else discos.NOMBRE_CLASE[f["clase"]], bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 9),
                      padx=0, bd=0)
        de.pack(side="right", padx=(round(8 * e), 0))
        nombre = kit.TextoDeslizante(dentro, bg=t.PANEL, fg=t.TEXT, font=("Segoe UI", 10))
        nombre.configure(text=f["nombre"])
        nombre.pack(side="left", fill="x", expand=True)
        tk.Frame(fila, bg=t.BORDER, height=1).pack(fill="x")
        if f["entra"]:
            for widget in (fila, dentro, punto, flecha, tamano, de, nombre):
                widget.bind("<Button-1>", lambda _e, p=f["partes"]: self._ir(p))

    def _panel_revisar(self) -> None:
        e, caja, revisar = self.e, self.contenido, self.datos["revisar"]
        tk.Label(caja, text="Para revisar", bg=t.PANEL, fg=t.TEXT, font=("Segoe UI", 15, "bold"), anchor="w", padx=0, bd=0).pack(fill="x")
        if not revisar:
            self._nota(caja, "Buscando qué se puede borrar…" if revisar is None else "No encontré nada grande que convenga borrar.")
            return
        self._nota(caja, "Nada viene marcado. Elegí qué borrar; te pregunto antes de tocar nada.")
        # Arriba de la lista: abajo, con varias sugerencias, la pregunta quedaba fuera de la vista.
        elegidas = self._elegidas()
        pie = tk.Frame(caja, bg=t.PANEL)
        pie.pack(fill="x", pady=(round(10 * e), round(4 * e)))
        if self.confirmando and elegidas:
            siempre = [s.nombre for s in elegidas if s.como == discos.PARA_SIEMPRE]
            self._nota(pie, f"¿Borro {len(elegidas)} {'cosa' if len(elegidas) == 1 else 'cosas'}, "
                            f"{discos.texto_gb(sum(s.bytes for s in elegidas))}?" +
                       (f" No se va a poder recuperar: {', '.join(siempre)}." if siempre else ""), t.ERROR if siempre else t.TEXT)
            botones = tk.Frame(pie, bg=t.PANEL)
            botones.pack(fill="x", pady=(round(8 * e), 0))
            kit.boton(botones, "SÍ, BORRAR", self._borrar, fg="ERROR", pady=round(8 * e)).pack(side="right")
            kit.boton(botones, "NO", self._no_borrar, pady=round(8 * e)).pack(side="right", padx=(0, round(8 * e)))
        else:
            kit.boton(pie, "BORRAR LO MARCADO", self._borrar, primario=bool(elegidas), pady=round(8 * e)).pack(side="right")
            self._nota(pie, f"Marcaste {discos.texto_gb(sum(s.bytes for s in elegidas))}" if elegidas else "Nada marcado")
        for s in revisar:
            self._fila_sugerencia(caja, s)

    def _fila_sugerencia(self, caja: tk.Frame, s) -> None:
        e, si = self.e, s.id in self.marcadas
        fila = tk.Frame(caja, bg=t.PANEL, cursor="hand2")
        fila.pack(fill="x")
        dentro = tk.Frame(fila, bg=t.PANEL)
        dentro.pack(fill="x", pady=round(8 * e))
        marca = tk.Label(dentro, text="☑" if si else "☐", bg=t.PANEL, fg=t.CYAN if si else t.MUTED, font=("Segoe UI Symbol", 14), padx=0, bd=0)
        marca.pack(side="left", anchor="n", padx=(0, round(10 * e)))
        tamano = tk.Label(dentro, text=discos.texto_gb(s.bytes), bg=t.PANEL, fg=t.TEXT, font=("Segoe UI", 11, "bold"), padx=0, bd=0)
        tamano.pack(side="right", anchor="n", padx=(round(8 * e), 0))
        textos = tk.Frame(dentro, bg=t.PANEL)
        textos.pack(side="left", fill="x", expand=True)
        nombre = kit.TextoDeslizante(textos, bg=t.PANEL, fg=t.TEXT, font=("Segoe UI", 10, "bold"))
        nombre.configure(text=s.nombre)
        nombre.pack(fill="x")
        motivo = self._nota(textos, s.motivo)
        como = tk.Label(textos, text=f"Disco {s.unidad} · {discos.COMO[s.como]}", bg=t.PANEL, anchor="w", padx=0, bd=0,
                        fg=t.ERROR if s.como == discos.PARA_SIEMPRE else t.CYAN, font=("Consolas", 9))
        como.pack(fill="x")
        tk.Frame(fila, bg=t.BORDER, height=1).pack(fill="x")
        for widget in (fila, dentro, marca, tamano, textos, nombre, motivo, como):
            widget.bind("<Button-1>", lambda _e, c=s.id: self._marcar(c))


def construir(app, page: tk.Frame) -> None:
    app._vista_discos = VistaDiscos(app, page)
