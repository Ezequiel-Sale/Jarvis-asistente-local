"""AURA → Enchufes (2026-12-16, pedido del usuario): los tomacorrientes inteligentes, en una pestaña propia.

Diseño «A · Consola» (2026-12-21), elegido por el usuario entre tres del lienzo de diseño: el mismo de AURA → Luces
(``jarvis_ui_consola``). A la izquierda, una fila por enchufe (``FilaEnchufe``: un medidor con lo que consume, nombre, vatios e
interruptor), «Buscar aparatos nuevos» (la cuenta de Tuya: trae luces y enchufes) y cuánto gastan entre todos. A la derecha,
el elegido: el medidor grande, prender o apagar, el gráfico de la última hora (``jarvis_consumo``), tensión y corriente, y
«apagar en»; ⚙ abre nombre, lugar y quitar.

Todo lo que cambia un enchufe va por el registro de herramientas (``plugs_control``, origen «control») en otro
hilo, a través de ``EnchufesMixin`` (``_enchufes_*``); los datos vuelven como eventos ``enchufes_*`` y los pinta
``pintar``. Mientras la pestaña está a la vista se relee cada 5 s (el consumo cambia).
"""

from __future__ import annotations

import tkinter as tk

import jarvis_enchufes as enchufes
import jarvis_theme as t
import jarvis_ui_consola as consola
import jarvis_ui_kit as kit

MINUTOS_RAPIDOS = (15, 30, 60, 120)
TOPES = (10, 20, 50, 100, 200, 500, 1000, 2000, 3500)  # W: la escala de los medidores y del gráfico
AVISO = "Apagar un enchufe corta la corriente de lo que tenga conectado: no los uses con la PC ni con el router."


def _mezclar(a: str, b: str, cuanto: float) -> str:
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * cuanto) for x, y in zip(consola.rgb(a), consola.rgb(b)))


def vatios(valor: float) -> str:
    return f"{valor:.1f} W".replace(".0 W", " W").replace(".", ",")


def prendido(item: dict) -> bool | None:
    """None: no contesta o todavía no se leyó."""
    if item.get("error") or not item.get("estado"):
        return None
    return bool(item["estado"].get("encendido"))


def consumo(item: dict) -> float | None:
    """Los vatios de ahora; None si no se sabe (no contesta o no tiene medidor)."""
    si = prendido(item)
    return None if si is None else (item["estado"].get("potencia") if si else 0.0)


def textos(item: dict) -> tuple[str, str]:
    """(para la lista, para el panel): «45,2 W» y «Se apaga en 30 min»."""
    si, estado = prendido(item), item.get("estado") or {}
    if item.get("error"):
        return "Sin respuesta", item["error"]
    if si is None:
        return "Leyendo…", "Leyendo el enchufe…"
    minutos = estado.get("minutos_restantes")
    if not si:
        return "Apagado", f"Se prende en {minutos} min" if minutos else "Apagado"
    detalle = f"Se apaga en {minutos} min" if minutos else "Prendido"
    return "Prendido" if estado.get("potencia") is None else vatios(estado["potencia"]), detalle


def tope_para(valores: list[float | None]) -> int:
    """La escala más chica en la que entra todo."""
    maximo = max((v for v in valores if v is not None), default=0)
    return next((tope for tope in TOPES if maximo <= tope), TOPES[-1])


def tramos(valores: list[float | None]) -> list[list[tuple[int, float]]]:
    """Los pedazos seguidos con dato: (posición, vatios). Donde no hubo lectura queda un hueco."""
    partes: list[list[tuple[int, float]]] = [[]]
    for i, valor in enumerate(valores):
        if valor is None:
            partes.append([])
        else:
            partes[-1].append((i, valor))
    return [p for p in partes if p]


class _Dibujo:
    """Un ``Canvas`` con una imagen hecha con Pillow al triple de tamaño y achicada: bordes suaves."""

    FINO = 3

    def __init__(self, padre: tk.Misc, ancho: int, alto: int) -> None:
        self.lienzo = tk.Canvas(padre, width=ancho, height=alto, bg=t.PANEL, highlightthickness=0, bd=0)
        self.lienzo.jarvis_colores_propios = True
        self._foto = self._hecho = None

    def _mostrar(self, clave: tuple, ancho: int, alto: int, fondo: str, pintar) -> None:
        if clave == self._hecho or ancho < 2 or alto < 2:
            return
        from PIL import Image, ImageDraw, ImageTk

        self._hecho = clave
        imagen = Image.new("RGB", (ancho * self.FINO, alto * self.FINO), fondo)
        pintar(ImageDraw.Draw(imagen), self.FINO)
        self._foto = ImageTk.PhotoImage(imagen.resize((ancho, alto), Image.Resampling.LANCZOS), master=self.lienzo)
        self.lienzo.delete("dibujo")
        self.lienzo.create_image(0, 0, image=self._foto, anchor="nw", tags="dibujo")
        self.lienzo.tag_lower("dibujo")


class Medidor(_Dibujo):
    """Un aro que se llena según lo que consume."""

    GROSOR = 0.13  # del diámetro

    def __init__(self, padre: tk.Misc, lado: int) -> None:
        super().__init__(padre, lado, lado)
        self.lado = lado

    def pintar(self, fraccion: float, fondo: str = "PANEL") -> None:
        base, pista, color = getattr(t, fondo), t.BORDER, t.CYAN
        grados = round(360 * max(0.0, min(1.0, fraccion)))

        def dibujar(d, m: int) -> None:
            borde, grosor = m, round(self.lado * m * self.GROSOR)
            caja = (borde, borde, self.lado * m - borde - 1, self.lado * m - borde - 1)
            d.arc(caja, 0, 360, fill=pista, width=grosor)
            if grados:
                d.arc(caja, -90, grados - 90, fill=color, width=grosor)

        self.lienzo.configure(bg=base)
        self._mostrar((base, pista, color, grados), self.lado, self.lado, base, dibujar)


class Grafico(_Dibujo):
    """La última hora, de hace 60 minutos (izquierda) a ahora (derecha)."""

    def __init__(self, padre: tk.Misc, alto: int) -> None:
        super().__init__(padre, 1, alto)
        self.lienzo.configure(highlightthickness=1, highlightbackground=t.BORDER, bg=t.BG)
        self.valores: list[float | None] = []
        self.aviso = ""
        self.lienzo.bind("<Configure>", lambda _e: self._dibujar())

    def poner(self, valores: list[float | None], aviso: str = "") -> None:
        self.valores, self.aviso = list(valores), aviso
        self._dibujar()

    def _dibujar(self) -> None:
        ancho, alto = self.lienzo.winfo_width() - 2, self.lienzo.winfo_height() - 2
        tope, ultimo = tope_para(self.valores), max(1, len(self.valores) - 1)
        self.lienzo.configure(highlightbackground=t.BORDER, bg=t.BG)

        def dibujar(d, m: int) -> None:
            for cuarto in (1, 2, 3) if self.valores else ():
                y = round(alto * m * cuarto / 4)
                d.line((0, y, ancho * m, y), fill=t.BORDER, width=m)
            for tramo in tramos(self.valores):
                puntos = [(i / ultimo * ancho * m, (1 - v / tope * 0.94) * alto * m - 2 * m) for i, v in tramo]
                if len(puntos) == 1:
                    puntos.append((puntos[0][0] + 2 * m, puntos[0][1]))
                d.polygon([(puntos[0][0], alto * m), *puntos, (puntos[-1][0], alto * m)], fill=_mezclar(t.BG, t.CYAN, 0.2))
                d.line(puntos, fill=t.CYAN, width=2 * m, joint="curve")

        self._mostrar((ancho, alto, t.BG, t.CYAN, t.BORDER, tuple(self.valores)), ancho, alto, t.BG, dibujar)
        self.lienzo.delete("aviso")
        if self.aviso:
            self.lienzo.create_text(ancho / 2, alto / 2, text=self.aviso, fill=t.MUTED, font=("Segoe UI", 9), width=max(80, ancho - 24),
                                    justify="center", tags="aviso")


class FilaEnchufe(consola.Fila):
    def _crear_aro(self, lado: int) -> Medidor:
        return Medidor(self.marco, lado)

    def _alternar(self, encendida: bool) -> None:
        self.vista._ejecutar({"action": "off" if encendida else "on", "plug": self.clave})


class VistaEnchufes(consola.Consola):
    def __init__(self, app, page: tk.Frame) -> None:
        self.datos: dict = {"enchufes": [], "nube": False}
        super().__init__(app, page)
        self._pintar()

    # --- Armado ----------------------------------------------------------------------------------------
    def _armar_pie(self, caja: tk.Frame) -> None:
        """Cuánto gastan entre todos, con la parte de cada uno, y el aviso."""
        e = self.e
        tk.Label(caja, text="Entre todos", bg=t.PANEL, fg=t.TEXT, font=("Segoe UI", 11, "bold"), anchor="w", padx=0, bd=0).pack(fill="x")
        self.total = tk.Label(caja, text="", bg=t.PANEL, fg=t.TEXT, font=("Segoe UI", 22, "bold"), anchor="w", padx=0, bd=0)
        self.total.pack(fill="x", pady=(0, round(6 * e)))
        self.partes = tk.Frame(caja, bg=t.PANEL)
        self.partes.pack(fill="x")
        self._partes: dict[str, tuple[kit.TextoDeslizante, tk.Label, tk.Canvas]] = {}
        aviso = kit.nota(caja, AVISO)
        aviso.configure(padx=0, bd=0)
        aviso.pack(fill="x", side="bottom", pady=(round(10 * e), 0))
        tk.Frame(caja, bg=t.BORDER, height=1).pack(fill="x", side="bottom")

    def _armar_panel(self, panel: tk.Frame) -> None:
        e = self.e
        arriba = tk.Frame(panel, bg=t.PANEL)
        arriba.pack(fill="x")
        lado = round(132 * e)
        self.medidor = Medidor(arriba, lado)
        self._armar_titulo(arriba, self.medidor.lienzo)
        self.numero = self.medidor.lienzo.create_text(lado / 2, lado * 0.46, text="", fill=t.TEXT, font=("Segoe UI", 20, "bold"))
        self.unidad = self.medidor.lienzo.create_text(lado / 2, lado * 0.64, text="", fill=t.MUTED, font=("Segoe UI", 9))
        self.boton = kit.boton(panel, "", self._alternar, font=("Segoe UI", 11, "bold"), pady=round(9 * e))
        self.boton.pack(fill="x", pady=(round(14 * e), 0))
        self._armar_minutos(panel, MINUTOS_RAPIDOS, lambda m: self._ejecutar(
            {"action": "timer", "minutes": m, "plug": self.seleccion}))
        medidas = tk.Frame(panel, bg=t.PANEL)
        medidas.pack(fill="x", side="bottom", pady=(round(12 * e), 0))
        self.medidas: dict[str, tk.Label] = {}
        for columna, (clave, texto) in enumerate((("tension", "Tensión"), ("corriente", "Corriente"))):
            caja = tk.Frame(medidas, bg=t.PANEL_LIGHT, padx=round(12 * e), pady=round(8 * e))
            caja.grid(row=0, column=columna, sticky="ew", padx=(0, 0 if columna else round(8 * e)))
            medidas.grid_columnconfigure(columna, weight=1, uniform="medida")
            tk.Label(caja, text=texto, bg=t.PANEL_LIGHT, fg=t.MUTED, font=("Segoe UI", 9), anchor="w", padx=0, bd=0).pack(fill="x")
            self.medidas[clave] = tk.Label(caja, text="", bg=t.PANEL_LIGHT, fg=t.TEXT, font=("Segoe UI", 14, "bold"), anchor="w",
                                           padx=0, bd=0)
            self.medidas[clave].pack(fill="x")
        titulo = tk.Frame(panel, bg=t.PANEL)
        titulo.pack(fill="x", pady=(round(14 * e), round(6 * e)))
        tk.Label(titulo, text="Última hora", bg=t.PANEL, fg=t.TEXT, font=("Segoe UI", 11, "bold"), padx=0, bd=0).pack(side="left")
        self.escala = tk.Label(titulo, text="", bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 9), padx=0, bd=0)
        self.escala.pack(side="right")
        eje = tk.Frame(panel, bg=t.PANEL)
        eje.pack(fill="x", side="bottom")
        for columna, (texto, lado_texto) in enumerate((("hace 1 h", "w"), ("30 min", ""), ("ahora", "e"))):
            tk.Label(eje, text=texto, bg=t.PANEL, fg=t.MUTED, font=("Consolas", 8), padx=0, bd=0).grid(row=0, column=columna, sticky=lado_texto)
            eje.grid_columnconfigure(columna, weight=1, uniform="eje")
        self.grafico = Grafico(panel, round(140 * e))
        self.grafico.lienzo.pack(fill="both", expand=True, pady=(0, round(4 * e)))

    # --- Pintado ---------------------------------------------------------------------------------------
    def _lista(self) -> list[dict]:
        return self.datos.get("enchufes") or []

    def _elegido(self) -> dict | None:
        return next((item for item in self._lista() if item["id"] == self.seleccion), None)

    def _pintar(self) -> None:
        lista = self._lista()
        if self.seleccion not in [item["id"] for item in lista]:  # el primero prendido, o el primero
            self.seleccion = next((item["id"] for item in lista if prendido(item)), lista[0]["id"] if lista else None)
        self._rehacer_filas([item["id"] for item in lista], FilaEnchufe)
        for item in lista:
            fila = self.filas[item["id"]]
            medir = bool(item.get("solo_medir"))  # sin interruptor: Jarvis no lo apaga
            fila.poner(item["nombre"], ("Solo medir · " if medir else "") + textos(item)[0], None if medir else prendido(item),
                       item["id"] == self.seleccion)
            fila.aro.pintar((consumo(item) or 0) / tope_para(self._hora(item)), fila.fondo)
        prendidos = sum(bool(prendido(item)) for item in lista)
        total = sum(consumo(item) or 0 for item in lista)
        texto = f"{prendidos} DE {len(lista)} PRENDIDO{'S' if len(lista) != 1 else ''}" if lista else "TODAVÍA NO HAY ENCHUFES"
        self.resumen.configure(text=texto + (f" · {total:.0f} W EN TOTAL" if total else ""))
        self._pintar_total(lista, total)
        self._pintar_panel()

    @staticmethod
    def _hora(item: dict) -> list[float | None]:
        """La última hora más lo que consume en este momento."""
        return [*(item.get("hora") or []), consumo(item)]

    def _pintar_total(self, lista: list[dict], total: float) -> None:
        e = self.e
        self.total.configure(text=vatios(total))
        if [item["id"] for item in lista] != list(self._partes):
            for hijo in self.partes.winfo_children():
                hijo.destroy()
            self._partes = {}
            for item in lista:
                fila = tk.Frame(self.partes, bg=t.PANEL)
                fila.pack(fill="x", pady=(round(6 * e), 0))
                valor = tk.Label(fila, bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 9), padx=0, bd=0)
                valor.pack(side="right")
                nombre = kit.TextoDeslizante(fila, bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 9))
                nombre.pack(side="left", fill="x", expand=True)
                barra = tk.Canvas(self.partes, height=round(6 * e), width=1, bg=t.BORDER, highlightthickness=0, bd=0)
                barra.pack(fill="x", pady=(round(3 * e), 0))
                barra.parte = 0.0
                barra.bind("<Configure>", lambda _ev, b=barra: self._pintar_barra(b))
                self._partes[item["id"]] = nombre, valor, barra
        for item in lista:
            nombre, valor, barra = self._partes[item["id"]]
            suyo = consumo(item)
            nombre.configure(text=item["nombre"])
            valor.configure(text="—" if suyo is None else vatios(suyo))
            barra.parte = (suyo or 0) / total if total else 0.0
            self._pintar_barra(barra)

    @staticmethod
    def _pintar_barra(barra: tk.Canvas) -> None:
        barra.delete("all")
        if barra.parte:
            barra.create_rectangle(0, 0, barra.winfo_width() * barra.parte, barra.winfo_height(), outline="", fill=t.CYAN)

    def _pintar_panel(self) -> None:
        item = self._elegido()
        si = prendido(item) if item else None
        estado = (item or {}).get("estado") or {}
        self.ajustes.configure(text="⚙" if item else "")
        self.lugar.configure(text=(item.get("lugar") or "Sin lugar").upper() if item else "")
        self.nombre.configure(text=item["nombre"] if item else "Sin enchufes todavía")
        medir = bool(item and item.get("solo_medir"))
        detalle = textos(item)[1] if item else "Sumá uno en la app Smart Life y tocá «Buscar aparatos nuevos»."
        if medir:
            detalle = "Solo para medir: Jarvis no lo apaga."
            if estado.get("al_volver_la_luz") == "off":
                detalle += " ⚠ Si se corta la luz, queda apagado: cambialo en ⚙."
        self.detalle.configure(text=detalle)
        valor, hora = (consumo(item), self._hora(item)) if item else (None, [])
        tope = tope_para(hora)
        self.medidor.pintar((valor or 0) / tope)
        lienzo = self.medidor.lienzo
        lienzo.itemconfigure(self.numero, text="—" if valor is None else f"{valor:.1f}".replace(".0", "").replace(".", ","), fill=t.TEXT)
        lienzo.itemconfigure(self.unidad, text="vatios" if valor is not None else "", fill=t.MUTED)
        lienzo.tag_raise(self.numero)
        lienzo.tag_raise(self.unidad)
        self.boton.configure(text=("Solo para medir" if medir else "Apagar") if si else "Prender",
                             state="disabled" if si is None or (medir and si) else "normal",
                             bg=t.PANEL_LIGHT if si or si is None else t.CYAN, fg=t.TEXT if si else t.BG, disabledforeground=t.MUTED)
        for clave, texto in (("tension", "{:.0f} V"), ("corriente", "{:.2f} A")):
            medida = estado.get(clave) if si is not None else None
            self.medidas[clave].configure(text="—" if medida is None else texto.format(medida).replace(".", ","))
        self._pintar_minutos(estado.get("minutos_restantes") or 0 if si else 0)
        for minutos, chip in self.chips_minutos.items():  # apagado no hay qué programar: el temporizador lo prendería
            sirve = (si and not medir) if minutos else si is not None and bool(estado.get("minutos_restantes"))
            chip.configure(state="normal" if sirve else "disabled", disabledforeground=t.BORDER_STRONG)
        con_dato = sum(v is not None for v in hora)
        self.escala.configure(text=f"hasta {tope} W" if con_dato > 1 else "")
        aviso = ""
        if si and estado.get("potencia") is None:
            aviso = "Este enchufe no mide el consumo."
        elif item and con_dato <= 1:
            aviso = "Jarvis anota el consumo una vez por minuto: el gráfico se va llenando."
        self.grafico.poner(hora if con_dato > 1 else [], aviso)

    # --- Datos y acciones ------------------------------------------------------------------------------
    def entrar(self) -> None:
        self.app._enchufes_cargar()

    def pintar(self, datos: dict) -> None:
        if not self.page.winfo_exists():
            return
        self.datos = datos
        self._pintar()

    def _elegir(self, clave: str) -> None:
        self.seleccion = clave
        self._pintar()

    def _abrir_ajustes(self) -> None:
        if self.seleccion:
            DialogoEnchufe(self.page, self, self.seleccion)

    def _alternar(self) -> None:
        item = self._elegido()
        if item is not None and prendido(item) is not None:
            self._ejecutar({"action": "off" if prendido(item) else "on", "plug": item["id"]})

    def _ejecutar(self, argumentos: dict) -> None:
        if not argumentos.get("plug"):
            return
        if argumentos.get("action") in ("on", "off"):  # se ve ya; la lectura de después confirma
            for item in self._lista():
                if item["id"] == argumentos["plug"] and item.get("estado"):
                    item["estado"] = {**item["estado"], "encendido": argumentos["action"] == "on"}
                    if argumentos["action"] == "off":
                        item["estado"].update(potencia=0, corriente=0, minutos_restantes=0)
            self._pintar()
            self.estado.configure(text="")
        else:
            self.estado.configure(text="Hablando con el enchufe…", fg=t.MUTED)
        self.app._enchufes_ejecutar(argumentos)

    def _buscar(self) -> None:
        if not self.datos.get("nube"):
            self._cuenta()
            return
        self.estado.configure(text="Buscando aparatos en tu cuenta de Tuya y en la red… (unos 20 s)", fg=t.MUTED)
        self.app._enchufes_buscar()

    def _cuenta(self) -> None:
        import jarvis_ui_luces

        jarvis_ui_luces.DialogoCuenta(self.page, self.app, self.e)


class DialogoEnchufe:
    """⚙ del panel: nombre, lugar y quitar el enchufe de Jarvis."""

    def __init__(self, padre: tk.Misc, vista: VistaEnchufes, enchufe_id: str) -> None:
        item = next((x for x in vista.datos.get("enchufes") or [] if x["id"] == enchufe_id), None)
        if item is None:
            return
        self.vista, self.item = vista, item
        e = vista.e
        v = self.ventana = tk.Toplevel(padre)
        v.title(f"Ajustes de «{item['nombre']}»")
        v.configure(bg=t.PANEL, padx=round(22 * e), pady=round(18 * e))
        v.transient(padre.winfo_toplevel())
        v.resizable(False, False)
        self.campos = {}
        self.solo_medir = tk.BooleanVar(value=bool(item.get("solo_medir")))
        self.es_tele = tk.BooleanVar(value=item.get("aparato") == "tele")
        for clave, texto, valor in (("nombre", "NOMBRE (LO QUE TIENE CONECTADO)", item["nombre"]),
                                    ("lugar", "LUGAR (PARA LA VOZ)", item.get("lugar") or "")):
            tk.Label(v, text=texto, bg=t.PANEL, fg=t.MUTED, font=("Consolas", 9, "bold"), anchor="w").pack(fill="x")
            campo = tk.Entry(v, bg=t.PANEL_LIGHT, fg=t.TEXT, insertbackground=t.TEXT, relief="flat",
                             font=("Segoe UI", 10), width=36)
            campo.insert(0, valor)
            campo.pack(fill="x", ipady=4, pady=(2, 10))
            self.campos[clave] = campo
        kit.nota(v, "Con el nombre «ventilador», «apagá el ventilador» y «¿cuánto consume el ventilador?» van a "
                 "este enchufe.").pack(fill="x")
        for variable, texto in ((self.solo_medir, "Solo para medir: Jarvis nunca lo apaga y, al marcarlo, lo deja prendido "
                                                  "para cuando vuelva la luz después de un corte"),
                                (self.es_tele, "Es el enchufe de la tele: en AURA → Energía su consumo reemplaza la estimación")):
            tk.Checkbutton(v, text=texto, variable=variable, bg=t.PANEL, fg=t.TEXT, selectcolor=t.PANEL_LIGHT,
                           activebackground=t.PANEL, activeforeground=t.TEXT, anchor="w", justify="left", wraplength=420,
                           font=("Segoe UI", 9)).pack(fill="x", pady=(8, 0))
        botones = tk.Frame(v, bg=t.PANEL)
        botones.pack(fill="x", pady=(16, 0))
        kit.boton(botones, "GUARDAR", self._guardar, primario=True).pack(side="right")
        kit.boton(botones, "CANCELAR", v.destroy).pack(side="right", padx=(0, 8))
        kit.boton(botones, "QUITAR DE JARVIS", self._quitar, fg="ERROR").pack(side="left")

    def _guardar(self) -> None:
        es_tele = self.es_tele.get()
        self.vista.app._enchufes_editar(self.item["id"], self.campos["nombre"].get(), self.campos["lugar"].get(),
                                        solo_medir=self.solo_medir.get() or es_tele, aparato="tele" if es_tele else "")
        self.ventana.destroy()

    def _quitar(self) -> None:
        from tkinter import messagebox

        if messagebox.askyesno("Quitar enchufe", f"¿Quitar «{self.item['nombre']}» de Jarvis? Sigue en Smart Life; "
                               "lo podés volver a sumar con «Buscar aparatos nuevos».", parent=self.ventana):
            self.vista.app._enchufes_quitar(self.item["id"])
            self.ventana.destroy()


def construir(app, page: tk.Frame) -> None:
    app._vista_enchufes = VistaEnchufes(app, page)
