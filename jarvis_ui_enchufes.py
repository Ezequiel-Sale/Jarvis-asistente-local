"""AURA → Enchufes (2026-12-16, pedido del usuario): los tomacorrientes inteligentes, en una pestaña propia.

Mismo estilo que AURA → Luces («B · Habitaciones»): una tarjeta por enchufe con su lugar, nombre, interruptor,
el ícono del enchufe que se ilumina si está prendido, lo que consume ahora (W grande; V y A abajo) y «apagar en»
15′ · 30′ · 1 h · 2 h · ✕. ⚙ abre nombre, lugar y quitar. «＋ Nuevo enchufe» busca en la cuenta de Tuya (lo mismo
que «Buscar focos nuevos»: trae luces y enchufes) y, si no hay cuenta, abre «Cuenta de Tuya».

Todo lo que cambia un enchufe va por el registro de herramientas (``plugs_control``, origen «control») en otro
hilo, a través de ``EnchufesMixin`` (``_enchufes_*``); los datos vuelven como eventos ``enchufes_*`` y los pinta
``pintar``. Mientras la pestaña está a la vista se relee cada 5 s (el consumo cambia).
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

import jarvis_enchufes as enchufes
import jarvis_theme as t
import jarvis_ui_kit as kit

ANCHO_TARJETA = 300
ALTO_TARJETA = 212
MINUTOS_RAPIDOS = ((15, "15′"), (30, "30′"), (60, "1 h"), (120, "2 h"))


def _mezclar(a: str, b: str, cuanto: float) -> str:
    ra, ga, ba = (int(a[i:i + 2], 16) for i in (1, 3, 5))
    rb, gb, bb = (int(b[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % (round(ra + (rb - ra) * cuanto), round(ga + (gb - ga) * cuanto),
                              round(ba + (bb - ba) * cuanto))


def textos_consumo(estado: dict | None, error: str | None) -> tuple[str, str]:
    """(línea grande, línea chica) de la tarjeta: «45,2 W» y «221 V · 0,21 A · se apaga en 30 min»."""
    if error:
        return "Sin respuesta", error
    if not estado:
        return "…", "Leyendo el enchufe"
    if not estado.get("encendido"):
        grande = "Apagado"
    elif estado.get("potencia") is not None:
        grande = f"{estado['potencia']:.1f} W".replace(".0 W", " W").replace(".", ",")
    else:
        grande = "Prendido"
    chica = [p for p in enchufes.texto_consumo({**estado, "potencia": None}).split(" · ") if p]
    if estado.get("minutos_restantes"):
        chica.append(f"se apaga en {estado['minutos_restantes']} min")
    return grande, " · ".join(chica) or ("Sin medidor de consumo" if estado.get("encendido") else "")


class VistaEnchufes:
    def __init__(self, app, page: tk.Frame) -> None:
        self.app, self.page = app, page
        self.e = e = kit.escala(page)
        self.datos: dict = {"enchufes": [], "nube": False}

        self.lienzo = tk.Canvas(page, bg=t.BG, highlightthickness=0, bd=0)
        desplazar = ttk.Scrollbar(page, orient="vertical", command=self.lienzo.yview,
                                  style="Jarvis.Vertical.TScrollbar")
        self.lienzo.configure(yscrollcommand=desplazar.set)
        desplazar.pack(side="right", fill="y", padx=(0, 6), pady=8)
        self.lienzo.pack(side="left", fill="both", expand=True)
        marco = tk.Frame(self.lienzo, bg=t.BG, padx=28, pady=6)
        ventana = self.lienzo.create_window((0, 0), window=marco, anchor="nw")
        marco.bind("<Configure>", lambda _e: self.lienzo.configure(scrollregion=self.lienzo.bbox("all")))
        self.lienzo.bind("<Configure>", lambda ev: self.lienzo.itemconfigure(ventana, width=ev.width))
        marco.jarvis_scroll = self.lienzo
        self.lienzo.jarvis_scroll = self.lienzo
        cabecera = tk.Frame(marco, bg=t.BG)
        cabecera.pack(fill="x")
        tk.Label(cabecera, text="Tus enchufes", bg=t.BG, fg=t.TEXT, font=("Segoe UI", 18, "bold")).pack(side="left")
        self.resumen = tk.Label(cabecera, text="", bg=t.BG, fg=t.MUTED, font=("Consolas", 9, "bold"))
        self.resumen.pack(side="left", padx=(14, 0), pady=(6, 0))
        app._ui_button(cabecera, "☁  CUENTA DE TUYA", self._cuenta, fg=t.MUTED).pack(side="right", padx=(8, 0))
        app._ui_button(cabecera, "⟳", self.entrar, fg=t.MUTED).pack(side="right")
        self.estado = kit.nota(marco, "", fondo="BG")
        self.estado.pack(fill="x", pady=(4, 0))
        self.tarjetas = kit.Rejilla(marco, ANCHO_TARJETA, separacion=14, max_columnas=4)
        self.tarjetas.pack(fill="x", pady=(8, 0))
        kit.nota(marco, "Apagar un enchufe corta la corriente de lo que tenga conectado: no los uses con la PC ni "
                 "con el router.", fondo="BG").pack(fill="x", pady=(10, 0))
        self._pintar_tarjetas()

    # --- Tarjetas --------------------------------------------------------------------------------------
    def _pintar_tarjetas(self) -> None:
        for hijo in self.tarjetas.winfo_children():
            hijo.destroy()
        self.tarjetas._hijos.clear()
        lista = self.datos.get("enchufes") or []
        for item in lista:
            self._tarjeta(item)
        self._tarjeta_nuevo()
        prendidos = sum(1 for item in lista if (item.get("estado") or {}).get("encendido"))
        total = sum((item.get("estado") or {}).get("potencia") or 0 for item in lista
                    if (item.get("estado") or {}).get("encendido"))
        texto = f"{prendidos} DE {len(lista)} PRENDIDO{'S' if len(lista) != 1 else ''}" if lista else ""
        if total:
            texto += f" · {total:.0f} W EN TOTAL"
        self.resumen.configure(text=texto)

    def _caja(self, punteada: bool = False) -> tk.Frame:
        caja = tk.Frame(self.tarjetas, bg=t.PANEL, height=round(ALTO_TARJETA * self.e), highlightthickness=1,
                        highlightbackground=t.BORDER_STRONG if punteada else t.BORDER,
                        padx=round(16 * self.e), pady=round(14 * self.e))
        caja.pack_propagate(False)
        self.tarjetas.agregar(caja)
        return caja

    def _tarjeta(self, item: dict) -> None:
        e = self.e
        estado = item.get("estado") or {}
        encendido = estado.get("encendido") if not item.get("error") and item.get("estado") else None
        caja = self._caja()
        if encendido:
            caja.configure(highlightbackground=t.CYAN_DARK)
        arriba = tk.Frame(caja, bg=t.PANEL)
        arriba.pack(fill="x")
        tk.Label(arriba, text=(item.get("lugar") or "Sin lugar").upper(), bg=t.PANEL, fg=t.VIOLET,
                 font=("Consolas", 8, "bold")).pack(side="left")
        accion = {"action": "off" if encendido else "on", "plug": item["id"]}
        kit.interruptor(arriba, encendido, lambda: self._ejecutar(accion)).pack(side="right")
        ajustes = tk.Label(arriba, text="⚙", bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 11), cursor="hand2")
        ajustes.pack(side="right", padx=(0, 10))
        ajustes.bind("<Button-1>", lambda _e: DialogoEnchufe(self.page, self, item["id"]))
        fila = tk.Frame(caja, bg=t.PANEL)
        fila.pack(fill="x", pady=(round(6 * e), 0))
        lado = round(46 * e)
        icono = tk.Canvas(fila, width=lado, height=lado, bg=t.PANEL, highlightthickness=0)
        icono.jarvis_colores_propios = True
        icono.pack(side="right")
        self._dibujar_enchufe(icono, lado, bool(encendido))
        kit.TextoDeslizante(fila, text=item["nombre"], bg=t.PANEL, fg=t.TEXT, font=("Segoe UI", 15, "bold")
                            ).pack(side="left", fill="x", expand=True)
        grande, chica = textos_consumo(item.get("estado"), item.get("error"))
        tk.Label(caja, text=grande, bg=t.PANEL, fg=t.CYAN if encendido else t.MUTED,
                 font=("Segoe UI", 20, "bold"), anchor="w").pack(fill="x")
        tk.Label(caja, text=chica, bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 9), anchor="w", justify="left",
                 wraplength=round((ANCHO_TARJETA - 40) * e)).pack(fill="x")
        rapidos = tk.Frame(caja, bg=t.PANEL)
        rapidos.pack(fill="x", side="bottom")
        tk.Label(rapidos, text="APAGAR EN", bg=t.PANEL, fg=t.MUTED, font=("Consolas", 8, "bold")).pack(side="left")
        for minutos, texto in (*MINUTOS_RAPIDOS, (0, "✕")):
            activo = encendido is not None
            chip = tk.Label(rapidos, text=texto, bg=t.PANEL_LIGHT, fg=t.ORB_BRIGHT if activo else t.BORDER_STRONG,
                            font=("Segoe UI", 8, "bold"), padx=round(6 * e), pady=1,
                            cursor="hand2" if activo else "")
            chip.pack(side="left", padx=(round(5 * e), 0))
            if activo:
                chip.bind("<Button-1>", lambda _e, m=minutos: self._ejecutar(
                    {"action": "timer", "minutes": m, "plug": item["id"]}))

    @staticmethod
    def _dibujar_enchufe(lienzo: tk.Canvas, lado: int, encendido: bool) -> None:
        """Un tomacorriente redondo (dos agujeros) con halo cian si está prendido."""
        centro = lado / 2
        if encendido:
            for i in range(7, 0, -1):
                r = lado / 2 * i / 7
                lienzo.create_oval(centro - r, centro - r, centro + r, centro + r, outline="",
                                   fill=_mezclar(t.PANEL, t.CYAN, 0.15 + 0.7 * (1 - i / 7) ** 1.5))
        r = lado * 0.3
        borde = t.TEXT if encendido else t.BORDER_STRONG
        lienzo.create_oval(centro - r, centro - r, centro + r, centro + r, outline=borde, width=2,
                           fill=t.PANEL if not encendido else "")
        agujero = lado * 0.05
        for dx in (-lado * 0.11, lado * 0.11):
            lienzo.create_oval(centro + dx - agujero, centro - agujero, centro + dx + agujero, centro + agujero,
                               outline=borde, fill=borde)

    def _tarjeta_nuevo(self) -> None:
        caja = self._caja(punteada=True)
        tk.Label(caja, text="＋ Nuevo enchufe", bg=t.PANEL, fg=t.ORB_BRIGHT, font=("Segoe UI", 13, "bold"),
                 anchor="w").pack(fill="x")
        kit.nota(caja, "Sumalo en la app Smart Life y Jarvis lo trae solo, con su clave.").pack(fill="x", pady=(4, 0))
        kit.boton(caja, "BUSCAR APARATOS NUEVOS", self._buscar).pack(side="bottom", anchor="w")

    # --- Datos -----------------------------------------------------------------------------------------
    def entrar(self) -> None:
        self.app._enchufes_cargar()

    def pintar(self, datos: dict) -> None:
        if not self.page.winfo_exists():
            return
        self.datos = datos
        self._pintar_tarjetas()

    def _ejecutar(self, argumentos: dict) -> None:
        if argumentos.get("action") in ("on", "off"):  # la tarjeta cambia ya; la lectura de después confirma
            for item in self.datos.get("enchufes") or []:
                if item["id"] == argumentos.get("plug") and item.get("estado"):
                    item["estado"] = {**item["estado"], "encendido": argumentos["action"] == "on"}
                    if argumentos["action"] == "off":
                        item["estado"].update(potencia=0, corriente=0, minutos_restantes=0)
            self._pintar_tarjetas()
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

    def mostrar(self, texto: str) -> None:
        if self.page.winfo_exists():
            self.estado.configure(text=texto, fg=t.CYAN)

    def mostrar_error(self, texto: str) -> None:
        if self.page.winfo_exists():
            self.estado.configure(text=texto, fg=t.ERROR)


class DialogoEnchufe:
    """⚙ de una tarjeta: nombre, lugar y quitar el enchufe de Jarvis."""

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
        botones = tk.Frame(v, bg=t.PANEL)
        botones.pack(fill="x", pady=(16, 0))
        kit.boton(botones, "GUARDAR", self._guardar, primario=True).pack(side="right")
        kit.boton(botones, "CANCELAR", v.destroy).pack(side="right", padx=(0, 8))
        kit.boton(botones, "QUITAR DE JARVIS", self._quitar, fg="ERROR").pack(side="left")

    def _guardar(self) -> None:
        self.vista.app._enchufes_editar(self.item["id"], self.campos["nombre"].get(), self.campos["lugar"].get())
        self.ventana.destroy()

    def _quitar(self) -> None:
        from tkinter import messagebox

        if messagebox.askyesno("Quitar enchufe", f"¿Quitar «{self.item['nombre']}» de Jarvis? Sigue en Smart Life; "
                               "lo podés volver a sumar con «Buscar aparatos nuevos».", parent=self.ventana):
            self.vista.app._enchufes_quitar(self.item["id"])
            self.ventana.destroy()


def construir(app, page: tk.Frame) -> None:
    app._vista_enchufes = VistaEnchufes(app, page)
