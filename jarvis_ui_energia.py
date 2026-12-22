"""AURA → Energía (2026-12-22, pedido del usuario): cuánto consume la casa, aparato por aparato.

Diseño «A · Consola», elegido por el usuario entre tres del lienzo de diseño (``jarvis_ui_consola``, el mismo de Luces y
Enchufes). A la izquierda, una fila por aparato (``FilaEnergia``: un aro de su color con lo que consume, el nombre, si es
medido o estimado, los vatios de ahora y los kWh de hoy) y, debajo, qué se mide y ⚙ para las potencias estimadas. A la
derecha: el aro de toda la casa repartido por aparato con los vatios de ahora, hoy, el mes y «en plata» (cuando se cargue
la boleta), las barras apiladas de hoy hora por hora, de 7 o de 30 días, y el elegido en el mes.

Los datos los arma ``jarvis_energia.resumen`` en otro hilo (``EnergiaMixin._energia_cargar``) y llegan como evento
``energia_datos`` a ``pintar``. Mientras se ve, se relee cada 30 s.
"""

from __future__ import annotations

import datetime as dt
import tkinter as tk

import jarvis_energia as energia
import jarvis_theme as t
import jarvis_ui_consola as consola
import jarvis_ui_kit as kit
from jarvis_ui_enchufes import _Dibujo

RANGOS = (("hoy", "Hoy"), ("7d", "7 d"), ("30d", "30 d"))
TITULOS = {"hoy": "Hoy, hora por hora", "7d": "Últimos 7 días", "30d": "Últimos 30 días"}
OTROS_COLORES = ("#FFB547", "#FF7A90", "#6E8BFF", "#7FD46B", "#F0E060", "#FF9F5A", "#E070C8", "#9AA8C7")  # ni cian ni violeta
AVISO = "Medido: enchufes, CPU y GPU. Estimado: focos (por el brillo), tele, monitores y el resto de la PC."
DIAS_SEMANA = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")


def colores(cantidad: int) -> list[str]:
    paleta = [t.CYAN, t.VIOLET, *OTROS_COLORES]
    return [paleta[i % len(paleta)] for i in range(cantidad)]


def serie(item: dict, rango: str) -> list[float]:
    return list(item.get({"hoy": "horas", "7d": "dias7", "30d": "dias30"}[rango]) or [])


def eje(rango: str, dias: list[str]) -> tuple[str, str, str]:
    """Las tres marcas de abajo del gráfico."""
    if rango == "hoy":
        return "00 h", "12 h", "23 h"
    tramo = dias[-7:] if rango == "7d" else dias
    if not tramo:
        return "", "", "hoy"
    fechas = [dt.date.fromisoformat(d) for d in (tramo[0], tramo[len(tramo) // 2])]
    if rango == "7d":
        return DIAS_SEMANA[fechas[0].weekday()], DIAS_SEMANA[fechas[1].weekday()], "hoy"
    return fechas[0].strftime("%d/%m"), fechas[1].strftime("%d/%m"), "hoy"


class Aro(_Dibujo):
    """Un aro repartido en tramos de colores: [(fracción, color)]."""

    GROSOR = 0.13

    def __init__(self, padre: tk.Misc, lado: int) -> None:
        super().__init__(padre, lado, lado)
        self.lado = lado

    def pintar(self, partes: list[tuple[float, str]], fondo: str = "PANEL") -> None:
        base = getattr(t, fondo)
        tramos, inicio = [], 0.0
        for fraccion, color in partes:
            grados = 360 * max(0.0, min(1.0 - inicio, fraccion))
            if grados >= 1:
                tramos.append((round(inicio * 360), round(inicio * 360 + grados), color))
            inicio += fraccion

        def dibujar(d, m: int) -> None:
            borde, grosor = m, round(self.lado * m * self.GROSOR)
            caja = (borde, borde, self.lado * m - borde - 1, self.lado * m - borde - 1)
            d.arc(caja, 0, 360, fill=t.BORDER, width=grosor)
            for desde, hasta, color in tramos:
                d.arc(caja, desde - 90, hasta - 90, fill=color, width=grosor)

        self.lienzo.configure(bg=base)
        self._mostrar((base, t.BORDER, tuple(tramos)), self.lado, self.lado, base, dibujar)


class Barras(_Dibujo):
    """Barras apiladas: una por hora o por día, con un trozo del color de cada aparato."""

    def __init__(self, padre: tk.Misc, alto: int) -> None:
        super().__init__(padre, 1, alto)
        self.lienzo.configure(highlightthickness=1, highlightbackground=t.BORDER, bg=t.BG)
        self.barras: list[list[tuple[float, str]]] = []
        self.aviso = ""
        self.lienzo.bind("<Configure>", lambda _e: self._dibujar())

    def poner(self, barras: list[list[tuple[float, str]]], aviso: str = "") -> None:
        self.barras, self.aviso = barras, aviso
        self._dibujar()

    def _dibujar(self) -> None:
        ancho, alto = self.lienzo.winfo_width() - 2, self.lienzo.winfo_height() - 2
        tope = max((sum(v for v, _c in barra) for barra in self.barras), default=0.0)
        self.lienzo.configure(highlightbackground=t.BORDER, bg=t.BG)
        cantidad = max(1, len(self.barras))

        def dibujar(d, m: int) -> None:
            if not tope:
                return
            margen, hueco = 6 * m, max(m, round(ancho * m / cantidad * 0.18))
            paso = (ancho * m - 2 * margen) / cantidad
            for i, barra in enumerate(self.barras):
                izquierda = margen + i * paso
                abajo = alto * m - margen
                for valor, color in barra:
                    altura = valor / tope * (alto * m - 2 * margen)
                    if altura > 0.3 * m:
                        d.rectangle((izquierda, abajo - altura, izquierda + paso - hueco, abajo), fill=color)
                    abajo -= altura

        self._mostrar((ancho, alto, t.BG, t.BORDER, tuple(tuple(b) for b in self.barras)), ancho, alto, t.BG, dibujar)
        self.lienzo.delete("aviso")
        if self.aviso:
            self.lienzo.create_text(ancho / 2, alto / 2, text=self.aviso, fill=t.MUTED, font=("Segoe UI", 9), width=max(80, ancho - 24),
                                    justify="center", tags="aviso")


class FilaEnergia(consola.Fila):
    """En lugar del interruptor, los vatios de ahora y los kWh de hoy."""

    def _crear_aro(self, lado: int) -> Aro:
        return Aro(self.marco, lado)

    def _alternar(self, encendida: bool) -> None:  # no hay nada que prender
        pass

    def poner_energia(self, nombre: str, tipo: str, ahora: str, hoy: str, elegida: bool) -> None:
        if not hasattr(self, "ahora"):
            self.caja_interruptor.pack_configure(padx=(round(4 * self.vista.e), 0))
            self.ahora = tk.Label(self.caja_interruptor, bg=t.PANEL, fg=t.TEXT, font=("Segoe UI", 10, "bold"), anchor="e", padx=0, bd=0)
            self.ahora.pack(fill="x")
            self.hoy = tk.Label(self.caja_interruptor, bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 8), anchor="e", padx=0, bd=0)
            self.hoy.pack(fill="x")
            for widget in (self.caja_interruptor, self.ahora, self.hoy):
                widget.bind("<Button-1>", lambda _e: self.vista._elegir(self.clave))
        self.nombre.configure(text=nombre)
        self.detalle.configure(text="medido + est." if tipo == energia.MIXTO else tipo)
        color_tipo = t.CYAN if tipo != energia.ESTIMADO else t.MUTED
        if self.detalle.cget("fg") != color_tipo:
            self.detalle.configure(fg=color_tipo)
        self.ahora.configure(text=ahora)
        self.hoy.configure(text=hoy)
        if elegida == self._puesto:
            return
        self._puesto = elegida
        self.fondo = "PANEL_LIGHT" if elegida else "PANEL"
        color = getattr(t, self.fondo)
        self.marco.configure(bg=color, highlightbackground=t.CYAN if elegida else t.BORDER)
        for widget in (self.textos, self.nombre, self.detalle, self.caja_interruptor, self.ahora, self.hoy):
            widget.configure(bg=color)


class VistaEnergia(consola.Consola):
    texto_buscar = None
    con_cuenta = False

    def __init__(self, app, page: tk.Frame) -> None:
        self.datos: dict = {"aparatos": [], "ahora": 0, "hoy": 0, "mes": 0, "dias": []}
        self.rango = "hoy"
        super().__init__(app, page)
        # El análisis (2026-12-22), a todo el ancho debajo de lo demás.
        e = self.e
        self.caja_analisis = tk.Frame(self.cuerpo.master, bg=t.PANEL, highlightthickness=1, highlightbackground=t.BORDER,
                                      padx=round(18 * e), pady=round(12 * e))
        tk.Label(self.caja_analisis, text="Análisis", bg=t.PANEL, fg=t.TEXT, font=("Segoe UI", 11, "bold"), anchor="w",
                 padx=0, bd=0).pack(fill="x")
        self.renglones = tk.Frame(self.caja_analisis, bg=t.PANEL)
        self.renglones.pack(fill="x")
        self._analisis: list[dict] | None = None
        self._pintar()

    # --- Armado ----------------------------------------------------------------------------------------
    def _armar_pie(self, caja: tk.Frame) -> None:
        e = self.e
        aviso = kit.nota(caja, AVISO)
        aviso.configure(padx=0, bd=0)
        aviso.pack(fill="x")
        kit.boton(caja, "⚙  POTENCIAS ESTIMADAS", self._abrir_ajustes, pady=round(6 * e)).pack(anchor="w", pady=(round(10 * e), 0))

    def _caja_dato(self, padre: tk.Frame, titulo: str) -> tk.Label:
        """Una línea: el título a la izquierda y el valor a la derecha (si falta lugar, se achica el título)."""
        e = self.e
        caja = tk.Frame(padre, bg=t.PANEL_LIGHT, padx=round(10 * e), pady=round(7 * e))
        valor = tk.Label(caja, text="", bg=t.PANEL_LIGHT, fg=t.TEXT, font=("Segoe UI", 12, "bold"), anchor="e", padx=0, bd=0)
        valor.pack(side="right")
        tk.Label(caja, text=titulo, bg=t.PANEL_LIGHT, fg=t.MUTED, font=("Segoe UI", 9), anchor="w", padx=0, bd=0).pack(
            side="left", fill="x", expand=True)
        valor.caja = caja
        return valor

    def _armar_panel(self, panel: tk.Frame) -> None:
        e = self.e
        arriba = tk.Frame(panel, bg=t.PANEL)
        arriba.pack(fill="x")
        lado = round(132 * e)
        self.aro = Aro(arriba, lado)
        self.aro.lienzo.pack(side="left")
        self.numero = self.aro.lienzo.create_text(lado / 2, lado * 0.45, text="", fill=t.TEXT, font=("Segoe UI", 20, "bold"))
        self.unidad = self.aro.lienzo.create_text(lado / 2, lado * 0.64, text="vatios ahora", fill=t.MUTED, font=("Segoe UI", 9))
        datos = tk.Frame(arriba, bg=t.PANEL)
        datos.pack(side="left", fill="both", expand=True, padx=(round(14 * e), 0))
        # 2026-12-22: una debajo de la otra; lado a lado, con la ventana angosta se cortaban los kWh.
        datos.grid_columnconfigure(0, weight=1)
        separacion = round(6 * e)
        self.dato_hoy = self._caja_dato(datos, "Hoy")
        self.dato_hoy.caja.grid(row=0, column=0, sticky="nsew", pady=(0, separacion))
        self.dato_mes = self._caja_dato(datos, "Este mes")
        self.dato_mes.caja.grid(row=1, column=0, sticky="nsew", pady=(0, separacion))
        # 2026-12-22: el monto iba en la misma línea que «En plata, este mes · 235 $/kWh» y se cortaba: ahora va abajo,
        # como en Hoy y Este mes, y el precio a la derecha del título.
        plata = tk.Frame(datos, bg=t.PANEL_LIGHT, padx=round(10 * e), pady=round(8 * e))
        plata.grid(row=2, column=0, sticky="nsew")
        arriba_plata = tk.Frame(plata, bg=t.PANEL_LIGHT)
        arriba_plata.pack(fill="x")
        self.plata_precio = tk.Label(arriba_plata, text="", bg=t.PANEL_LIGHT, fg=t.MUTED, font=("Segoe UI", 9), padx=0, bd=0)
        self.plata_precio.pack(side="right")
        self.plata_titulo = tk.Label(arriba_plata, text="En plata", bg=t.PANEL_LIGHT, fg=t.MUTED, font=("Segoe UI", 9),
                                     anchor="w", padx=0, bd=0)
        self.plata_titulo.pack(side="left", fill="x", expand=True)
        self.plata = tk.Label(plata, text="Falta la boleta", bg=t.PANEL_LIGHT, fg=t.VIOLET, font=("Segoe UI", 13, "bold"),
                              anchor="w", padx=0, bd=0)
        self.plata.pack(fill="x")

        # Al pie del panel: el elegido en el mes.
        pie = tk.Frame(panel, bg=t.PANEL)
        pie.pack(fill="x", side="bottom", pady=(round(12 * e), 0))
        tk.Frame(pie, bg=t.BORDER, height=1).pack(fill="x", pady=(0, round(10 * e)))
        self.elegido_valor = tk.Label(pie, text="", bg=t.PANEL, fg=t.TEXT, font=("Segoe UI", 13, "bold"), padx=0, bd=0)
        self.elegido_valor.pack(side="right")
        self.elegido_texto = kit.TextoDeslizante(pie, bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 10))
        self.elegido_texto.pack(side="left", fill="x", expand=True, padx=(0, round(10 * e)))

        self.caja_leyenda = tk.Frame(panel, bg=t.PANEL)  # la fila de la leyenda se rehace si cambian los aparatos
        self.caja_leyenda.pack(fill="x", side="bottom", pady=(round(8 * e), 0))
        self.leyenda: kit.FilaFluida | None = None
        self._leyenda: list[str] | None = None
        marcas = tk.Frame(panel, bg=t.PANEL)
        marcas.pack(fill="x", side="bottom")
        self.marcas = []
        for columna, lado_texto in enumerate(("w", "", "e")):
            marca = tk.Label(marcas, text="", bg=t.PANEL, fg=t.MUTED, font=("Consolas", 8), padx=0, bd=0)
            marca.grid(row=0, column=columna, sticky=lado_texto)
            marcas.grid_columnconfigure(columna, weight=1, uniform="eje")
            self.marcas.append(marca)

        titulo = tk.Frame(panel, bg=t.PANEL)
        titulo.pack(fill="x", pady=(round(16 * e), round(6 * e)))
        self.titulo_grafico = tk.Label(titulo, text="", bg=t.PANEL, fg=t.TEXT, font=("Segoe UI", 11, "bold"), padx=0, bd=0)
        self.titulo_grafico.pack(side="left")
        self.chips: dict[str, tk.Button] = {}
        for clave, texto in reversed(RANGOS):
            chip = kit.boton(titulo, texto, lambda c=clave: self._cambiar_rango(c), padx=round(10 * e), pady=round(4 * e),
                             font=("Consolas", 9, "bold"))
            chip.pack(side="right", padx=(round(4 * e), 0))
            self.chips[clave] = chip
        self.barras = Barras(panel, round(160 * e))
        self.barras.lienzo.pack(fill="both", expand=True, pady=(0, round(4 * e)))

    # --- Pintado ---------------------------------------------------------------------------------------
    def _lista(self) -> list[dict]:
        return self.datos.get("aparatos") or []

    def _colores(self) -> dict[str, str]:
        lista = self._lista()
        return dict(zip((a["id"] for a in lista), colores(len(lista))))

    def _pintar(self) -> None:
        lista, color = self._lista(), self._colores()
        if self.seleccion not in color:
            self.seleccion = lista[0]["id"] if lista else None
        self._rehacer_filas([a["id"] for a in lista], FilaEnergia)
        total = float(self.datos.get("ahora") or 0)
        tope = max([a["ahora"] or 0 for a in lista] + [1.0])
        for item in lista:
            fila = self.filas[item["id"]]
            fila.poner_energia(item["nombre"], item["tipo"], energia.vatios(item["ahora"]), f"{energia.kwh(item['hoy'])} hoy",
                               item["id"] == self.seleccion)
            fila.aro.pintar([((item["ahora"] or 0) / tope, color[item["id"]])], fila.fondo)
        consumiendo = sum(1 for a in lista if (a["ahora"] or 0) > 1)
        self.resumen.configure(text=f"{consumiendo} DE {len(lista)} CONSUMIENDO · {energia.vatios(total)} AHORA" if lista
                               else "TODAVÍA NO HAY LECTURAS")
        self.aro.pintar([((a["ahora"] or 0) / total, color[a["id"]]) for a in lista] if total else [])
        lienzo = self.aro.lienzo
        lienzo.itemconfigure(self.numero, text=f"{total:.0f}" if lista else "—", fill=t.TEXT)
        lienzo.itemconfigure(self.unidad, fill=t.MUTED)
        lienzo.tag_raise(self.numero)
        lienzo.tag_raise(self.unidad)
        self.dato_hoy.configure(text=energia.kwh(float(self.datos.get("hoy") or 0)))
        self.dato_mes.configure(text=energia.kwh(float(self.datos.get("mes") or 0)))
        precio = float(self.datos.get("precio_kwh") or 0)
        if precio:  # con la boleta cargada: lo que suma lo de este mes, a lo que cuesta cada kWh de más
            self.plata_titulo.configure(text="En plata")
            self.plata_precio.configure(text=f"{precio:.0f} $/kWh")
            self.plata.configure(text=energia.plata(energia.pesos(float(self.datos.get("mes") or 0), precio)), fg=t.TEXT)
        else:
            self.plata_titulo.configure(text="En plata")
            self.plata_precio.configure(text="")
            self.plata.configure(text="Falta la boleta", fg=t.VIOLET)
        self._pintar_grafico(lista, color)
        self._pintar_analisis(self.datos.get("analisis") or [])
        elegido = next((a for a in lista if a["id"] == self.seleccion), None)
        self.elegido_texto.configure(text=f"{elegido['nombre']} · este mes" if elegido else "")
        dinero = energia.pesos(elegido["mes"], precio) if elegido else None
        self.elegido_valor.configure(text=(energia.kwh(elegido["mes"]) + (f" · {energia.plata(dinero)}" if dinero is not None else ""))
                                     if elegido else "")

    def _pintar_analisis(self, analisis: list[dict]) -> None:
        if analisis == self._analisis:
            return
        self._analisis = analisis
        for hijo in self.renglones.winfo_children():
            hijo.destroy()
        for renglon in analisis:
            fila = tk.Frame(self.renglones, bg=t.PANEL)
            fila.pack(fill="x", pady=(round(6 * self.e), 0))
            tk.Label(fila, text=renglon["texto"], bg=t.PANEL, fg=t.TEXT, font=("Segoe UI", 10, "bold"), padx=0, bd=0).pack(side="right")
            tk.Label(fila, text=renglon["titulo"], bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 10), anchor="w", padx=0, bd=0).pack(
                side="left", fill="x", expand=True)
        if analisis:
            self.caja_analisis.pack(fill="x", pady=(round(consola.SEPARACION * self.e), 0))
        else:
            self.caja_analisis.pack_forget()

    def _pintar_grafico(self, lista: list[dict], color: dict[str, str]) -> None:
        self.titulo_grafico.configure(text=TITULOS[self.rango])
        for clave, chip in self.chips.items():
            activo = clave == self.rango
            chip.configure(bg=t.CYAN if activo else t.PANEL_LIGHT, fg=t.BG if activo else t.ORB_BRIGHT)
        cantidad = {"hoy": 24, "7d": 7, "30d": 30}[self.rango]
        barras = [[(serie(a, self.rango)[i] if i < len(serie(a, self.rango)) else 0.0, color[a["id"]]) for a in lista]
                  for i in range(cantidad)]
        con_dato = any(v for barra in barras for v, _c in barra)
        self.barras.poner(barras, "" if con_dato else "Jarvis anota el consumo una vez por minuto: el gráfico se va llenando.")
        for marca, texto in zip(self.marcas, eje(self.rango, self.datos.get("dias") or [])):
            marca.configure(text=texto)
        if [a["id"] for a in lista] != self._leyenda:
            if self.leyenda is not None:
                self.leyenda.destroy()
            self.leyenda = kit.FilaFluida(self.caja_leyenda, separacion=12, fondo="PANEL")
            self.leyenda.pack(fill="x")
            for item in lista:
                celda = tk.Frame(self.leyenda, bg=t.PANEL)
                tk.Frame(celda, bg=color[item["id"]], width=round(10 * self.e), height=round(10 * self.e)).pack(side="left")
                tk.Label(celda, text=item["nombre"], bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 9), padx=round(5 * self.e), bd=0).pack(side="left")
                self.leyenda.agregar(celda)
            self._leyenda = [a["id"] for a in lista]

    # --- Datos y acciones ------------------------------------------------------------------------------
    def entrar(self) -> None:
        self.app._energia_cargar()

    def pintar(self, datos: dict) -> None:
        if not self.page.winfo_exists():
            return
        self.datos = datos
        self._pintar()

    def _elegir(self, clave: str) -> None:
        self.seleccion = clave
        self._pintar()

    def _cambiar_rango(self, rango: str) -> None:
        self.rango = rango
        self._pintar()

    def _abrir_ajustes(self) -> None:
        DialogoPotencias(self.page, self)

    def _buscar(self) -> None:
        pass

    def _cuenta(self) -> None:
        pass


class DialogoPotencias:
    """⚙: las potencias con que se estiman los aparatos sin medidor."""

    CAMPOS = (("precio_kwh", "PRECIO DEL kWh CON IMPUESTOS ($, DE LA BOLETA)"), ("tele", "TELE PRENDIDA (W)"), ("foco", "UN FOCO AL 100 % (W)"), ("foco_reposo", "UN FOCO APAGADO (W)"),
              ("pc_resto", "PC SIN CPU NI GPU: PLACA, DISCOS, VENTILADORES (W)"), ("monitor", "UN MONITOR SIN DATO (W)"),
              ("pc_apagada", "PC APAGADA (W)"), ("monitor_reposo", "UN MONITOR EN REPOSO (W)"))

    def __init__(self, padre: tk.Misc, vista: VistaEnergia) -> None:
        self.vista = vista
        self.potencias = energia.cargar_potencias()
        e = vista.e
        v = self.ventana = tk.Toplevel(padre)
        v.title("Potencias estimadas")
        v.configure(bg=t.PANEL, padx=round(22 * e), pady=round(18 * e))
        v.transient(padre.winfo_toplevel())
        v.resizable(False, False)
        self.campos: dict[str, tk.Entry] = {}
        filas = [(clave, texto, self.potencias[clave]) for clave, texto in self.CAMPOS]
        filas += [(f"monitor:{nombre}", f"MONITOR «{nombre.upper()}» (W)", valor)
                  for nombre, valor in sorted((self.potencias.get("monitores") or {}).items())]
        for clave, texto, valor in filas:
            tk.Label(v, text=texto, bg=t.PANEL, fg=t.MUTED, font=("Consolas", 9, "bold"), anchor="w").pack(fill="x")
            campo = tk.Entry(v, bg=t.PANEL_LIGHT, fg=t.TEXT, insertbackground=t.TEXT, relief="flat", font=("Segoe UI", 10), width=36)
            campo.insert(0, f"{float(valor):g}".replace(".", ","))
            campo.pack(fill="x", ipady=4, pady=(2, 10))
            self.campos[clave] = campo
        kit.nota(v, "Lo que figura en la etiqueta o el manual de cada aparato. La CPU, la GPU y los enchufes se miden: "
                 "no hace falta ponerlos.").pack(fill="x")
        self.error = kit.nota(v, "", fg="ERROR")
        self.error.pack(fill="x")
        botones = tk.Frame(v, bg=t.PANEL)
        botones.pack(fill="x", pady=(16, 0))
        kit.boton(botones, "GUARDAR", self._guardar, primario=True).pack(side="right")
        kit.boton(botones, "CANCELAR", v.destroy).pack(side="right", padx=(0, 8))

    def _guardar(self) -> None:
        datos = dict(self.potencias)
        datos["monitores"] = dict(self.potencias.get("monitores") or {})
        for clave, campo in self.campos.items():
            try:
                valor = float(campo.get().strip().replace(",", "."))
            except ValueError:
                self.error.configure(text="Escribí solo números (por ejemplo 9 o 9,5).")
                return
            if not 0 <= valor <= (100_000 if clave == "precio_kwh" else 3000):
                self.error.configure(text="El precio va de 0 a 100.000 $ y cada potencia de 0 a 3000 W.")
                return
            if clave.startswith("monitor:"):
                datos["monitores"][clave.split(":", 1)[1]] = valor
            else:
                datos[clave] = valor
        guardar = {clave: datos[clave] for clave in ("tele", "foco", "foco_reposo", "pc_resto", "monitor", "monitores", "pc_apagada", "monitor_reposo",
                                                     "precio_kwh", "boleta")}
        self.vista.app._energia_guardar_potencias(guardar)
        self.ventana.destroy()


def construir(app, page: tk.Frame) -> None:
    app._vista_energia = VistaEnergia(app, page)
