"""Sección «Sonido» (2026-12-09, pedido del usuario): el ecualizador de Equalizer APO dentro de Jarvis.

Diseño «A · Consola» (elegido por el usuario entre tres del lienzo de diseño, 2026-12-09: con las barras de
Tk «los arrastrables no se notan»): faders de mezcladora dibujados en un lienzo, agrupados en graves, medios y
agudos, con escala en dB, línea de 0 dB, relleno desde el centro (color de acento si refuerza, violeta si
recorta) y una perilla grande con marcas de agarre; la ganancia es el fader maestro a la derecha.

Se arrastran con el mouse; la ruedita mueve medio dB y el doble clic vuelve a 0. Cada cambio va por el registro
de herramientas (``audio_equalizer``, origen «control») 250 ms después del último movimiento. Equalizer APO
vuelve a leer su configuración solo: el cambio se oye enseguida.
"""

from __future__ import annotations

import tkinter as tk

import jarvis_ecualizador as eq
import jarvis_theme as t
import jarvis_ui_kit as kit

ESPERA_ESCRITURA_MS = 250
PASO = 0.5
ZONAS = (("GRAVES", "25–160 Hz", 5), ("MEDIOS", "250 Hz–2,5 kHz", 6), ("AGUDOS", "4–16 kHz", 4))


def _frecuencia(hz: int) -> str:
    return f"{hz / 1000:g}k" if hz >= 1000 else str(hz)


def _db(valor: float) -> str:
    return (f"{valor:+g}" if valor else "0").replace(".", ",")


def _color_valor(valor: float) -> str:
    return t.CYAN if valor > 0 else (t.VIOLET if valor < 0 else t.MUTED)


def _redondear(valor: float, minimo: float, maximo: float) -> float:
    return min(maximo, max(minimo, round(valor / PASO) * PASO))


def _perilla(lienzo: tk.Canvas, cx: float, cy: float, ancho: float, alto: float, valor: float, e: float,
             vertical: bool = True) -> None:
    """La perilla de un fader: rectángulo redondeado con tres marcas de agarre."""
    x0, y0, x1, y1 = cx - ancho / 2, cy - alto / 2, cx + ancho / 2, cy + alto / 2
    r = min(6 * e, alto / 2)
    relleno = _color_valor(valor) if valor else t.ORB_RING_B
    borde = t.ORB_BRIGHT if valor else t.BORDER_STRONG
    puntos = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1, x0, y1,
              x0, y1 - r, x0, y0 + r, x0, y0]
    lienzo.create_polygon(puntos, smooth=True, fill=relleno, outline=borde, width=max(1, round(2 * e)))
    for paso in (-1, 0, 1):
        if vertical:
            y = cy + paso * 4 * e
            lienzo.create_line(cx - ancho * 0.22, y, cx + ancho * 0.22, y, fill=t.BG, width=max(1, round(2 * e)))
        else:
            x = cx + paso * 4 * e
            lienzo.create_line(x, cy - alto * 0.25, x, cy + alto * 0.25, fill=t.BG, width=max(1, round(2 * e)))


class Faders:
    """Las 15 bandas en un solo lienzo: encabezado de zonas, escala, línea de 0 dB y un fader por banda. Se
    estira con el lugar que haya: los faders toman el alto del lienzo (``EXTRA``: zonas, valores y frecuencias)."""

    EXTRA = 26 + 24 + 30

    def __init__(self, padre: tk.Misc, al_cambiar, e: float) -> None:
        self.e = e
        self.al_cambiar = al_cambiar
        self.valores = [0.0] * len(eq.BANDAS)
        self._arrastrando: int | None = None
        self.alto_pista = round(220 * e)
        self.lienzo = tk.Canvas(padre, bg=t.PANEL, highlightthickness=0, bd=0, cursor="sb_v_double_arrow",
                                height=round((self.EXTRA + 220) * e))
        self.lienzo.bind("<Configure>", lambda _e: self.dibujar())
        self.lienzo.bind("<ButtonPress-1>", self._apretar)
        self.lienzo.bind("<B1-Motion>", self._arrastrar)
        self.lienzo.bind("<ButtonRelease-1>", lambda _e: setattr(self, "_arrastrando", None))
        self.lienzo.bind("<Double-Button-1>", self._a_cero)
        self.lienzo.bind("<MouseWheel>", self._ruedita)

    # Geometría
    @property
    def _escala(self) -> float:
        return 40 * self.e

    def _columna(self) -> float:
        return max(1.0, (self.lienzo.winfo_width() - self._escala) / len(eq.BANDAS))

    def _arriba(self) -> float:
        return 26 * self.e + 24 * self.e  # zonas + valor

    def _y(self, valor: float) -> float:
        return self._arriba() + self.alto_pista / 2 - valor * self.alto_pista / (eq.BANDA_MAX - eq.BANDA_MIN)

    def _banda_en(self, x: float) -> int | None:
        if x < self._escala:
            return None
        i = int((x - self._escala) // self._columna())
        return i if 0 <= i < len(eq.BANDAS) else None

    def _valor_en(self, y: float) -> float:
        valor = (self._arriba() + self.alto_pista / 2 - y) * (eq.BANDA_MAX - eq.BANDA_MIN) / self.alto_pista
        return _redondear(valor, eq.BANDA_MIN, eq.BANDA_MAX)

    # Dibujo
    def dibujar(self) -> None:
        c, e = self.lienzo, self.e
        c.delete("all")
        ancho, alto = c.winfo_width(), c.winfo_height()
        if ancho < 50:
            return
        if alto > 50:  # el largo de los faders sigue al alto disponible (2026-12-09: responsive)
            self.alto_pista = max(round(120 * e), alto - round(self.EXTRA * e))
        columna = self._columna()
        x = self._escala
        for nombre, rango, cuantas in ZONAS:  # encabezado de cada zona
            fin = x + cuantas * columna
            c.create_line(x + 3 * e, 2 * e, fin - 3 * e, 2 * e, fill=t.BORDER_STRONG, width=max(1, round(2 * e)))
            texto = c.create_text(x + 3 * e, 8 * e, text=nombre, anchor="nw", fill=t.ORB_BRIGHT,
                                  font=("Bahnschrift SemiBold", 9))
            izquierda = c.bbox(texto)[2] if c.bbox(texto) else x
            detalle = c.create_text(izquierda + 8 * e, 8 * e, text=rango, anchor="nw", fill=t.MUTED, font=("Segoe UI", 8))
            caja = c.bbox(detalle)
            if caja and caja[2] > fin - 3 * e:
                c.delete(detalle)  # angosto: solo el nombre de la zona
            x = fin
        for marca in (15, 10, 5, 0, -5, -10, -15):  # escala
            c.create_text(self._escala - 8 * e, self._y(marca), text=f"{marca:+d}" if marca else "0", anchor="e",
                          fill=t.MUTED, font=("Consolas", 8))
        cero = self._y(0)
        c.create_line(self._escala, cero, ancho, cero, fill=t.BORDER_STRONG, dash=(4, 4))
        abajo = self._y(eq.BANDA_MIN)
        for i, (frecuencia, valor) in enumerate(zip(eq.BANDAS, self.valores)):
            cx = self._escala + columna * (i + 0.5)
            grosor = max(4, round(6 * e))
            c.create_line(cx, self._y(eq.BANDA_MAX), cx, abajo, fill=t.ORB_RING_A, width=grosor, capstyle="round")
            if valor:
                c.create_line(cx, cero, cx, self._y(valor), fill=_color_valor(valor), width=grosor, capstyle="round")
            c.create_text(cx, self._arriba() - 12 * e, text=_db(valor), fill=_color_valor(valor) if valor else t.MUTED,
                          font=("Consolas", 9, "bold"))
            _perilla(c, cx, self._y(valor), min(40 * e, columna - 6 * e), 22 * e, valor, e)
            c.create_text(cx, abajo + 18 * e, text=_frecuencia(frecuencia), fill=t.MUTED, font=("Consolas", 8))

    # Valores
    def poner(self, valores: list[float]) -> None:
        self.valores = [float(v) for v in valores]
        self.dibujar()

    def _cambiar(self, i: int, valor: float) -> None:
        if self.valores[i] != valor:
            self.valores[i] = valor
            self.dibujar()
            self.al_cambiar()

    def _apretar(self, evento) -> None:
        self._arrastrando = self._banda_en(evento.x)
        if self._arrastrando is not None:
            self._cambiar(self._arrastrando, self._valor_en(evento.y))

    def _arrastrar(self, evento) -> None:
        if self._arrastrando is not None:
            self._cambiar(self._arrastrando, self._valor_en(evento.y))

    def _a_cero(self, evento) -> None:
        i = self._banda_en(evento.x)
        if i is not None:
            self._cambiar(i, 0.0)

    def _ruedita(self, evento) -> None:
        i = self._banda_en(evento.x)
        if i is not None:
            paso = PASO if evento.delta > 0 else -PASO
            self._cambiar(i, _redondear(self.valores[i] + paso, eq.BANDA_MIN, eq.BANDA_MAX))


class FaderMaestro:
    """La ganancia (Preamp): un fader vertical más ancho, de −30 a +30 dB."""

    def __init__(self, padre: tk.Misc, al_cambiar, e: float) -> None:
        self.e = e
        self.al_cambiar = al_cambiar
        self.valor = 0.0
        self.alto_pista = round(240 * e)
        self.lienzo = tk.Canvas(padre, bg=t.PANEL, highlightthickness=0, bd=0, cursor="sb_v_double_arrow",
                                width=round(124 * e), height=self.alto_pista + round(28 * e))
        self.lienzo.bind("<Configure>", lambda _e: self.dibujar())
        for secuencia in ("<ButtonPress-1>", "<B1-Motion>"):
            self.lienzo.bind(secuencia, lambda ev: self._cambiar(self._valor_en(ev.y)))
        self.lienzo.bind("<Double-Button-1>", lambda _e: self._cambiar(0.0))
        self.lienzo.bind("<MouseWheel>", lambda ev: self._cambiar(
            _redondear(self.valor + (PASO if ev.delta > 0 else -PASO), eq.GANANCIA_MIN, eq.GANANCIA_MAX)))

    def _y(self, valor: float) -> float:
        return 14 * self.e + self.alto_pista / 2 - valor * self.alto_pista / (eq.GANANCIA_MAX - eq.GANANCIA_MIN)

    def _valor_en(self, y: float) -> float:
        valor = (14 * self.e + self.alto_pista / 2 - y) * (eq.GANANCIA_MAX - eq.GANANCIA_MIN) / self.alto_pista
        return _redondear(valor, eq.GANANCIA_MIN, eq.GANANCIA_MAX)

    def dibujar(self) -> None:
        c, e = self.lienzo, self.e
        c.delete("all")
        cx = c.winfo_width() / 2
        if cx < 10:
            return
        if c.winfo_height() > 50:  # sigue al alto disponible
            self.alto_pista = max(round(120 * e), c.winfo_height() - round(28 * e))
        grosor = max(6, round(10 * e))
        c.create_line(cx, self._y(eq.GANANCIA_MAX), cx, self._y(eq.GANANCIA_MIN), fill=t.ORB_RING_A, width=grosor,
                      capstyle="round")
        cero = self._y(0)
        c.create_line(cx - 30 * e, cero, cx + 30 * e, cero, fill=t.BORDER_STRONG, dash=(4, 4))
        for marca in (30, 15, 0, -15, -30):
            c.create_text(cx + 34 * e, self._y(marca), text=f"{marca:+d}" if marca else "0", anchor="w",
                          fill=t.MUTED, font=("Consolas", 8))
        if self.valor:
            c.create_line(cx, cero, cx, self._y(self.valor), fill=_color_valor(self.valor), width=grosor,
                          capstyle="round")
        _perilla(c, cx, self._y(self.valor), 54 * e, 24 * e, self.valor, e)

    def poner(self, valor: float) -> None:
        self.valor = float(valor)
        self.dibujar()

    def _cambiar(self, valor: float) -> None:
        if valor != self.valor:
            self.valor = valor
            self.dibujar()
            self.al_cambiar()


def _curva(lienzo: tk.Canvas, valores, e: float, color: str) -> None:
    """La forma de un ajuste listo: una línea por las 15 bandas sobre la de 0 dB (±12 dB a lo alto)."""
    lienzo.delete("all")
    ancho, alto = lienzo.winfo_width(), lienzo.winfo_height()
    if ancho < 20 or alto < 10:
        return
    margen, medio = 4 * e, alto / 2
    lienzo.create_line(0, medio, ancho, medio, fill=t.ORB_RING_B, dash=(3, 3))
    escala = (medio - 3 * e) / 12
    puntos = []
    for i, valor in enumerate(valores):
        puntos += [margen + i * (ancho - 2 * margen) / (len(valores) - 1), medio - max(-12, min(12, valor)) * escala]
    lienzo.create_line(*puntos, fill=color, width=max(1, round(2 * e)), joinstyle="round")


class SelectorAjustes:
    """Los ajustes listos en un panel flotante (diseño «B · Pestañas y tarjetas», elegido por el usuario el
    2026-12-09 entre tres del lienzo de diseño; antes era un ``tk.Menu`` con borde blanco y encabezados raros):
    una pestaña por grupo y, en cada una, tarjetas en dos columnas con el nombre, la forma de la curva y cómo
    suena. Se abre en el grupo del ajuste que está puesto; elegir uno lo aplica y cierra. Esc o un clic afuera
    también cierran."""

    def __init__(self, vista: "VistaSonido") -> None:
        self.vista = vista
        self.ventana: tk.Toplevel | None = None
        self.grupo = eq.GRUPOS_PRESET[0][0]
        self.pestanas: dict[str, tk.Button] = {}
        self.tarjetas: dict[str, tk.Frame] = {}
        self._rejilla: tk.Frame | None = None

    @property
    def abierto(self) -> bool:
        return self.ventana is not None and self.ventana.winfo_exists()

    def alternar(self) -> None:
        self.cerrar() if self.abierto else self.abrir()

    def abrir(self) -> None:
        vista, e = self.vista, kit.escala(self.vista.page)
        actual = vista.preset_actual.get()
        self.grupo = next((g for g, claves in eq.GRUPOS_PRESET if actual in claves), self.grupo)
        boton = vista.selector
        ancho = max(round(520 * e), boton.winfo_width() + vista.b_plano.winfo_width())
        raiz = vista.page.winfo_toplevel()
        x = boton.winfo_rootx()
        x = max(raiz.winfo_rootx(), min(x, raiz.winfo_rootx() + raiz.winfo_width() - ancho))  # dentro de Jarvis
        y = boton.winfo_rooty() + boton.winfo_height() + round(4 * e)
        ventana = self.ventana = tk.Toplevel(vista.page, bg=t.BORDER_STRONG)
        ventana.overrideredirect(True)
        ventana.attributes("-topmost", True)
        ventana.geometry(f"{ancho}x1+{x}+{y}")  # el alto lo da el contenido
        cuerpo = tk.Frame(ventana, bg=t.PANEL, padx=round(12 * e), pady=round(12 * e))
        cuerpo.pack(fill="both", expand=True, padx=1, pady=1)
        barra = tk.Frame(cuerpo, bg=t.BG, padx=round(4 * e), pady=round(4 * e))
        barra.pack(fill="x")
        self.pestanas = {}
        for i, (grupo, claves) in enumerate(eq.GRUPOS_PRESET):
            barra.grid_columnconfigure(i, weight=1, uniform="pestana")
            pestana = tk.Button(barra, text=f"{grupo.upper()}  {len(claves)}", relief="flat", bd=0, cursor="hand2",
                                font=("Segoe UI", 9, "bold"), pady=round(6 * e),
                                command=lambda g=grupo: self.mostrar(g))
            pestana.grid(row=0, column=i, sticky="ew", padx=round(2 * e))
            self.pestanas[grupo] = pestana
        self._rejilla = tk.Frame(cuerpo, bg=t.PANEL)
        self._rejilla.pack(fill="both", expand=True, pady=(round(12 * e), 0))
        self.mostrar(self.grupo)
        ventana.bind("<Escape>", lambda _e: self.cerrar())
        ventana.bind("<FocusOut>", lambda _e: ventana.after(150, self._cerrar_si_afuera))
        ventana.focus_force()

    def mostrar(self, grupo: str) -> None:
        """Las tarjetas de ese grupo, con su pestaña resaltada."""
        if not self.abierto or self._rejilla is None:
            return
        self.grupo = grupo
        e = kit.escala(self.vista.page)
        for nombre, pestana in self.pestanas.items():
            activa = nombre == grupo
            pestana.configure(bg=t.CYAN if activa else t.BG, fg=t.BG if activa else t.MUTED,
                              activebackground=t.CYAN if activa else t.HOVER,
                              activeforeground=t.BG if activa else t.TEXT)
        for hijo in self._rejilla.winfo_children():
            hijo.destroy()
        self.tarjetas = {}
        actual = self.vista.preset_actual.get()
        claves = dict(eq.GRUPOS_PRESET)[grupo]
        for columna in (0, 1):
            self._rejilla.grid_columnconfigure(columna, weight=1, uniform="tarjeta")
        for i, clave in enumerate(claves):
            elegida = clave == actual
            fondo = t.CYAN_DARK if elegida else t.PANEL_LIGHT
            tarjeta = tk.Frame(self._rejilla, bg=fondo, highlightthickness=1, cursor="hand2",
                               highlightbackground=t.CYAN if elegida else t.BORDER, padx=round(12 * e),
                               pady=round(9 * e))
            tarjeta.grid(row=i // 2, column=i % 2, sticky="nsew", padx=(0, round(8 * e)) if i % 2 == 0 else 0,
                         pady=(0, round(8 * e)))
            arriba = tk.Frame(tarjeta, bg=fondo)
            arriba.pack(fill="x")
            tk.Label(arriba, text=eq.NOMBRES_PRESET[clave], bg=fondo, fg=t.TEXT, font=("Segoe UI", 10, "bold"),
                     anchor="w").pack(side="left")
            if elegida:
                tk.Label(arriba, text="✓", bg=fondo, fg=t.CYAN, font=("Segoe UI", 11, "bold")).pack(side="right")
            curva = tk.Canvas(tarjeta, bg=fondo, height=round(30 * e), highlightthickness=0, bd=0)
            curva.pack(fill="x", pady=(round(6 * e), round(4 * e)))
            curva.bind("<Configure>", lambda _ev, c=curva, v=eq.PRESETS[clave], col=t.ORB_BRIGHT if elegida
                       else t.CYAN: _curva(c, v, e, col))
            tk.Label(tarjeta, text=eq.DESCRIPCION_PRESET[clave], bg=fondo, fg=t.MUTED, font=("Segoe UI", 8),
                     anchor="w", justify="left").pack(fill="x")
            self._clic(tarjeta, clave, fondo)
            self.tarjetas[clave] = tarjeta
        self.ventana.update_idletasks()
        ancho = self.ventana.winfo_width()
        self.ventana.geometry(f"{ancho}x{self.ventana.winfo_reqheight()}")

    def _clic(self, tarjeta: tk.Frame, clave: str, fondo: str) -> None:
        """Toda la tarjeta (y lo que tiene adentro) elige el ajuste; al pasar el mouse se aclara."""
        partes = [tarjeta]
        while partes:
            parte = partes.pop()
            partes.extend(parte.winfo_children())
            parte.bind("<Button-1>", lambda _e, c=clave: self.elegir(c))
        if fondo == t.PANEL_LIGHT:
            def pintar(color: str) -> None:
                pendientes = [tarjeta]
                while pendientes:
                    w = pendientes.pop()
                    pendientes.extend(w.winfo_children())
                    w.configure(bg=color)

            def salir(evento) -> None:
                debajo = tarjeta.winfo_containing(evento.x_root, evento.y_root)
                if debajo is None or not str(debajo).startswith(str(tarjeta)):  # no al pasar a lo de adentro
                    pintar(t.PANEL_LIGHT)

            tarjeta.bind("<Enter>", lambda _e: pintar(t.HOVER))
            tarjeta.bind("<Leave>", salir)

    def elegir(self, clave: str) -> None:
        self.cerrar()
        self.vista._preset(clave)

    def _cerrar_si_afuera(self) -> None:
        if not self.abierto:
            return
        enfocado = self.ventana.focus_get() if self.ventana.winfo_exists() else None
        if enfocado is None or not str(enfocado).startswith(str(self.ventana)):
            self.cerrar()

    def cerrar(self) -> None:
        if self.abierto:
            self.ventana.destroy()
        self.ventana = None
        self._rejilla = None


class VistaSonido:
    def __init__(self, app, page: tk.Frame) -> None:
        self.app = app
        self.page = page
        self.clave = "auriculares"
        self.equipos: dict = {}
        self.definiciones: tuple = eq.DISPOSITIVOS  # más los que se suman solos (llegan con «sonido_datos»)
        self.predeterminados: dict[str, str] = {}  # GUID de la salida y del micrófono que usa Windows
        self._pendiente = None
        self._cargado = False
        e = kit.escala(page)

        marco = tk.Frame(page, bg=t.BG, padx=28, pady=14)
        marco.pack(fill="both", expand=True)
        cabecera = tk.Frame(marco, bg=t.BG)
        cabecera.pack(fill="x")
        nota = kit.nota(cabecera, "Arrastrá las perillas: el cambio se oye al instante en Equalizer APO. Por voz: «subí los "
                 "graves de los auriculares», «subí la ganancia del micrófono a 10», «poné el ecualizador de los "
                        "parlantes en plano».", fondo="BG")
        kit.lado_a_lado(cabecera, nota, app._ui_button(cabecera, "↗  EDITOR DE EQUALIZER APO", self._abrir_editor,
                                                       fg=t.MUTED))

        # Dispositivos (2026-12-14, pedido del usuario): las salidas y los micrófonos en dos filas; la que usa
        # Windows lleva «✓» y tocar una salida también saca el sonido por ella. Si no entran en una línea, siguen
        # en la de abajo (con la ventana angosta se cortaban).
        fila = tk.Frame(marco, bg=t.BG)
        fila.pack(fill="x", pady=(12, 0))
        self.b_activar = app._ui_button(fila, "⚙  ACTIVAR EQUALIZER APO", self._activar)
        self._pestanas = tk.Frame(fila, bg=t.PANEL, highlightthickness=1, highlightbackground=t.BORDER, padx=8,
                                  pady=6)
        self._pestanas.pack(side="left", fill="x", expand=True)
        self._pestanas.grid_columnconfigure(1, weight=1)
        self.filas_dispositivo: dict[str, tk.Frame] = {}
        for i, (flujo, titulo) in enumerate((("Render", "SALIDA"), ("Capture", "MICRÓFONO"))):
            tk.Label(self._pestanas, text=titulo, bg=t.PANEL, fg=t.MUTED, font=("Consolas", 9, "bold"),
                     anchor="w").grid(row=i, column=0, sticky="nw", padx=(0, 10), pady=(10, 0))
            contenedor = tk.Frame(self._pestanas, bg=t.PANEL, height=1)
            contenedor.grid(row=i, column=1, sticky="ew", pady=2)
            contenedor.bind("<Configure>", lambda _e, f=flujo: self._acomodar_fila(f), add="+")
            self.filas_dispositivo[flujo] = contenedor
        self.botones_dispositivo: dict[str, tk.Button] = {}
        self._armar_pestanas()
        # 2026-12-09 (responsive, pedido del usuario): el estado en su propia línea, que se parte en renglones
        # (al lado de las pestañas, con la ventana angosta se cortaba al principio).
        self.estado = kit.nota(marco, "", fondo="BG")
        self.estado.pack(fill="x", pady=(8, 0))

        cuerpo = tk.Frame(marco, bg=t.BG)
        cuerpo.pack(fill="both", expand=True, pady=(12, 0))

        # Ganancia (fader maestro, a la derecha): el fader se estira con el alto de la ventana.
        lateral = tk.Frame(cuerpo, bg=t.PANEL, highlightthickness=1, highlightbackground=t.BORDER, padx=12, pady=14)
        lateral.pack(side="right", fill="y", padx=(12, 0))
        kit.titulo_seccion(lateral, "GANANCIA").pack()
        self.valor_ganancia = tk.Label(lateral, text="0 dB", bg=t.PANEL, fg=t.MUTED, font=("Consolas", 16, "bold"))
        self.valor_ganancia.pack(pady=(6, 4))
        self.nota_ganancia = tk.Label(lateral, text="", bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 8),
                                      justify="center", wraplength=round(130 * e))
        self.nota_ganancia.pack(side="bottom", pady=(6, 0))
        # Saturación (2026-12-09, pedido del usuario: «siento un ruido, como de saturación»): si la ganancia más el
        # refuerzo más alto pasan de 0 dB, aviso en rojo y un botón que deja la ganancia justa.
        self.aviso_saturacion = tk.Frame(lateral, bg=t.PANEL)
        self.texto_saturacion = tk.Label(self.aviso_saturacion, text="", bg=t.PANEL, fg=t.ERROR,
                                         font=("Segoe UI", 8, "bold"), justify="center", wraplength=round(130 * e))
        self.texto_saturacion.pack()
        self.b_sin_saturar = kit.boton(self.aviso_saturacion, "EVITAR SATURACIÓN", self._sin_saturar,
                                       fg="ERROR", pady=6)
        self.b_sin_saturar.pack(fill="x", pady=(4, 0))
        self._refuerzo_incluido = 0.0
        self.ganancia = FaderMaestro(lateral, self._movido, e)
        self.ganancia.lienzo.pack(fill="y", expand=True)

        # Ecualizador: los ajustes listos en una rejilla debajo del título (al lado no entraban: se cortaban) y
        # los faders con todo el alto que quede.
        tarjeta = tk.Frame(cuerpo, bg=t.PANEL, highlightthickness=1, highlightbackground=t.BORDER, padx=18, pady=14)
        tarjeta.pack(side="left", fill="both", expand=True)
        kit.titulo_seccion(tarjeta, "ECUALIZADOR · 15 BANDAS").pack(anchor="w")
        # Ajustes listos (2026-12-09, pedido del usuario): un botón que abre el selector «B · Pestañas y tarjetas»
        # (elegido entre tres del lienzo de diseño). Muestra el que coincide con lo que está puesto; si no,
        # «Personalizado».
        self.presets = tk.Frame(tarjeta, bg=t.PANEL)
        self.presets.pack(fill="x", pady=(10, 0))
        tk.Label(self.presets, text="AJUSTE", bg=t.PANEL, fg=t.MUTED, font=("Consolas", 9, "bold")).pack(side="left")
        self.b_plano = kit.boton(self.presets, "PLANO", lambda: self._preset("plano"), pady=6)
        self.b_plano.pack(side="right", padx=(8, 0))
        self.selector = kit.boton(self.presets, "PERSONALIZADO  ▾", self._abrir_menu, pady=6, anchor="w")
        self.selector.pack(side="left", fill="x", expand=True, padx=(10, 0))
        self.preset_actual = tk.StringVar(master=page, value="")
        self.panel_ajustes = SelectorAjustes(self)
        kit.nota(tarjeta, "La línea punteada es 0 dB: arriba refuerza, abajo recorta. La ruedita mueve medio dB y el "
                 "doble clic vuelve a 0.").pack(side="bottom", fill="x", pady=(8, 0))
        self.faders = Faders(tarjeta, self._movido, e)
        self.faders.lienzo.pack(fill="both", expand=True, pady=(8, 0))
        self._pintar_chips()

    def _armar_pestanas(self) -> None:
        """Una pestaña por dispositivo, en la fila de su tipo: los tres fijos y los que se suman solos al
        instalarles Equalizer APO."""
        for contenedor in self.filas_dispositivo.values():
            for hijo in contenedor.winfo_children():
                hijo.destroy()
        self.botones_dispositivo = {}
        for definicion in self.definiciones:
            contenedor = self.filas_dispositivo["Capture" if definicion.flujo == "Capture" else "Render"]
            boton = kit.boton(contenedor, self._texto_pestana(definicion, False),
                              lambda c=definicion.clave: self.elegir(c), fondo="PANEL", pady=8, padx=16)
            self.botones_dispositivo[definicion.clave] = boton
        for flujo in self.filas_dispositivo:
            self._acomodar_fila(flujo)

    @staticmethod
    def _texto_pestana(definicion, en_uso: bool) -> str:
        # Los del G533 dicen «Auriculares G533» (con otros auriculares conectados no se sabía cuáles eran); en la
        # fila MICRÓFONO no se repite «micrófono».
        nombre = "Auriculares G533" if definicion.clave in ("auriculares", "microfono") else definicion.nombre
        if definicion.flujo == "Capture" and nombre.endswith(" · micrófono"):
            nombre = nombre[:-len(" · micrófono")]
        return ("✓  " if en_uso else "") + nombre.upper()

    def _acomodar_fila(self, flujo: str) -> None:
        """Pone las pestañas de una fila de izquierda a derecha y pasa a la línea de abajo las que no entran."""
        contenedor = self.filas_dispositivo[flujo]
        botones = [b for b in contenedor.winfo_children() if isinstance(b, tk.Button)]
        ancho = contenedor.winfo_width()
        if ancho <= 1:  # todavía sin tamaño: una sola línea por ahora
            ancho = 10 ** 6
        x = y = alto_linea = 0
        hueco = 4
        for boton in botones:
            w, h = boton.winfo_reqwidth(), boton.winfo_reqheight()
            if x and x + w > ancho:
                x, y, alto_linea = 0, y + alto_linea + hueco, 0
            boton.place(x=x, y=y)
            x += w + hueco
            alto_linea = max(alto_linea, h)
        alto = y + alto_linea
        if int(contenedor.cget("height")) != max(alto, 1):
            contenedor.configure(height=max(alto, 1))

    def _definicion(self, clave: str):
        return next((d for d in self.definiciones if d.clave == clave), None) or eq.POR_CLAVE.get(clave)

    # --- Datos --------------------------------------------------------------------------------------

    def entrar(self) -> None:
        # Cada vez se vuelve a leer qué dispositivos hay (2026-12-14): así aparece la pestaña de uno al que se le
        # acaba de instalar Equalizer APO, o se marca el que se desconectó.
        self.app._sonido_cargar(self.clave, preparar=not self._cargado, refrescar=True)
        self._cargado = True

    def elegir(self, clave: str) -> None:
        self._escribir_pendiente()
        self.clave = clave
        self._pintar_chips()
        definicion = self._definicion(clave)
        if definicion is not None and definicion.flujo == "Render":
            # Si está conectada, también saca el sonido por ahí (lo decide con lo que hay ahora en Windows, no
            # con lo de cuando se abrió Sonido) y al terminar carga el ajuste.
            self.app._sonido_usar_salida(clave)
        else:
            self.app._sonido_cargar(clave, refrescar=True)

    def refrescar(self, clave: str) -> None:
        """Cambió por voz o desde otro lado: si es el que se ve, se vuelve a leer."""
        if clave == self.clave and self._pendiente is None and self.page.winfo_exists():
            self.app._sonido_cargar(clave)

    def pintar(self, clave: str, ajuste: eq.Ajuste, equipos: dict, refuerzo_incluido: float = 0.0,
               definiciones: tuple | None = None, predeterminados: dict | None = None) -> None:
        if not self.page.winfo_exists():
            return
        if definiciones and [d.clave for d in definiciones] != [d.clave for d in self.definiciones]:
            self.definiciones = tuple(definiciones)
            self._armar_pestanas()
        if predeterminados is not None:
            self.predeterminados = predeterminados
        self.equipos = equipos
        self._pintar_chips()
        if clave != self.clave:
            return
        self._refuerzo_incluido = refuerzo_incluido
        self.ganancia.poner(ajuste.ganancia)
        self.faders.poner(ajuste.bandas)
        self._pintar_valores()
        self._pintar_estado()

    def mostrar_error(self, texto: str) -> None:
        if self.page.winfo_exists():
            self.estado.configure(text=texto, fg=t.ERROR)

    def en_uso(self, clave: str) -> bool:
        """¿Es la salida (o el micrófono) que usa Windows ahora?"""
        definicion, equipo = self._definicion(clave), self.equipos.get(clave)
        if definicion is None or equipo is None:
            return False
        guid = self.predeterminados.get("Capture" if definicion.flujo == "Capture" else "Render", "")
        return bool(guid) and equipo.guid.lower() == guid

    def _pintar_chips(self) -> None:
        cambio = False
        for clave, boton in self.botones_dispositivo.items():
            activo = clave == self.clave
            usado = self.en_uso(clave)
            # Los que se suman solos y no están conectados, más apagados (sus ajustes siguen guardados).
            apagado = self.equipos and self.equipos.get(clave) is None and getattr(self._definicion(clave), "guid", "")
            texto = self._texto_pestana(self._definicion(clave), usado)
            if boton.cget("text") != texto:
                boton.configure(text=texto)
                cambio = True
            boton.configure(bg=kit.color("CYAN") if activo else kit.color("PANEL"),
                            fg=kit.color("BG") if activo else kit.color(
                                "BORDER_STRONG" if apagado else "ORB_BRIGHT" if usado else "MUTED"))
        if cambio:  # «✓» cambia el ancho
            for flujo in self.filas_dispositivo:
                self._acomodar_fila(flujo)

    def _pintar_valores(self) -> None:
        valor = self.ganancia.valor
        self.valor_ganancia.configure(text=f"{_db(valor)} dB", fg=_color_valor(valor) if valor else t.MUTED)
        actual = [float(v) for v in self.faders.valores]
        coincide = next((clave for clave, valores in eq.PRESETS.items() if actual == [float(v) for v in valores]), "")
        self.preset_actual.set(coincide)  # la marca del menú
        self.selector.configure(text=(eq.NOMBRES_PRESET[coincide] if coincide else "Personalizado").upper() + "  ▾",
                                fg=kit.color("ORB_BRIGHT") if coincide else kit.color("MUTED"))
        pico = valor + max(0.0, max(actual)) + self._refuerzo_incluido  # lo mismo que Ecualizador.pico
        if pico > 0:
            self.texto_saturacion.configure(text=f"PUEDE SATURAR\n{_db(pico)} dB por encima del máximo")
            if not self.aviso_saturacion.winfo_manager():
                self.aviso_saturacion.pack(side="bottom", fill="x", pady=(6, 0), after=self.nota_ganancia)
        elif self.aviso_saturacion.winfo_manager():
            self.aviso_saturacion.pack_forget()

    def _sin_saturar(self) -> None:
        self._escribir_pendiente()
        self.app._sonido_ejecutar({"device": self.clave, "action": "sin_saturar"})

    def _abrir_menu(self) -> None:
        """El selector de ajustes listos, justo debajo del botón (si ya está abierto, lo cierra)."""
        self.panel_ajustes.alternar()

    def _pintar_estado(self) -> None:
        equipo = self.equipos.get(self.clave)
        definicion = self._definicion(self.clave)
        if equipo is None and definicion is not None and definicion.guid:
            texto, color, activar = (f"{definicion.nombre}: no está conectado. Sus ajustes quedan guardados y se usan "
                                     "cuando lo conectes.", t.MUTED, False)
        elif equipo is None:
            nombre = definicion.nombre.lower() if definicion else self.clave
            texto, color, activar = f"No encuentro {nombre} conectados en Windows.", t.ERROR, False
        elif not equipo.con_apo:
            texto = (f"{equipo.adaptador}: Equalizer APO no está activado acá, así que no se oye. ACTIVAR abre su "
                     "configurador: marcá el dispositivo, aceptá y reiniciá la PC.")
            color, activar = t.ERROR, True
        else:
            texto, color, activar = f"{equipo.adaptador} ({equipo.conexion}) · Equalizer APO activo", t.MUTED, False
        self.estado.configure(text=texto, fg=color)
        if activar:
            self.b_activar.pack(side="right", padx=(12, 0), before=self._pestanas)
        else:
            self.b_activar.pack_forget()
        self.nota_ganancia.configure(
            text="−30 a +30 dB. En el micrófono también cambia lo que oye Jarvis." if self.clave == "microfono" else
            "−30 a +30 dB. Con bandas en positivo, bajala para que no sature.")

    # --- Cambios ------------------------------------------------------------------------------------

    def _movido(self) -> None:
        self._pintar_valores()
        if self._pendiente is not None:
            self.page.after_cancel(self._pendiente)
        self._pendiente = self.page.after(ESPERA_ESCRITURA_MS, self._escribir)

    def _escribir_pendiente(self) -> None:
        if self._pendiente is not None:
            self.page.after_cancel(self._pendiente)
            self._escribir()

    def _escribir(self) -> None:
        self._pendiente = None
        self.app._sonido_ejecutar({"device": self.clave, "action": "set", "preamp_db": float(self.ganancia.valor),
                                   "bands": [float(v) for v in self.faders.valores]})

    def _preset(self, preset: str) -> None:
        self._escribir_pendiente()
        self.app._sonido_ejecutar({"device": self.clave, "action": "preset", "preset": preset})

    def _abrir_editor(self) -> None:
        try:
            self.app._ecualizador().abrir_editor()
        except Exception as error:
            self.mostrar_error(str(error))

    def _activar(self) -> None:
        try:
            self.app._ecualizador().abrir_configurador()
        except Exception as error:
            self.mostrar_error(str(error))


def construir(app, page: tk.Frame) -> None:
    app._vista_sonido = VistaSonido(app, page)
