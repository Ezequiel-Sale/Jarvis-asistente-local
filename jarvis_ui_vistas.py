"""Vistas de la barra lateral para lo nuevo (2026-11-20, pedido del usuario):

- SISTEMA: ajustes de Windows (luz nocturna, modo oscuro, Wi-Fi, Bluetooth), red y encendido
  remoto, y la salud de la PC (doctor).
- PROGRAMAS: actualizaciones disponibles (winget) y programas que arrancan con Windows.
- MENSAJES: cuentas de Google y Outlook, correos sin leer, la agenda de la semana y WhatsApp.
- TAREAS: lo grabado con «mirá cómo lo hago» y lo último que copiaste.

Los datos se leen en hilos aparte y llegan por ``("vista", nombre, datos)``; el dibujo es en el
hilo de Tk. Cada botón usa las mismas herramientas que la voz (``_start_direct_tool_action``):
lo que es de riesgo alto sigue pidiendo su tarjeta de aprobación.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

from jarvis_theme import BG, BORDER, CYAN, ERROR, MUTED, PANEL, PANEL_LIGHT, TEXT, VIOLET

VISTAS = ("sistema", "programas", "mensajeria", "tareas", "red")
TITULOS = {"sistema": "SISTEMA", "programas": "PROGRAMAS", "mensajeria": "MENSAJES", "tareas": "TAREAS", "red": "RED"}
SUBTITULOS = {
    "sistema": "Ajustes de Windows al instante, la red, la salud de la PC y los servicios de Docker. Todo también "
               "por voz y con «deshacé».",
    "programas": "Actualizaciones con winget y programas que arrancan con Windows.",
    "mensajeria": "Correos sin leer, tu agenda de la semana y WhatsApp. También: «¿tengo correos?», «leé el segundo».",
    "tareas": "Lo que le enseñaste con «mirá cómo lo hago» y lo último que copiaste.",
    "red": "Internet, los aparatos de tu red, las cámaras y los servicios de Jarvis en un solo lugar (Docker está en Sistema). "
           "Por voz: «¿cómo está la red?», «¿qué velocidad tiene internet?».",
}
CORTES_A_LA_VISTA = 8  # filas de «Cortes de la semana» en la sección Red
DIAS_CORTOS = ("LUN", "MAR", "MIÉ", "JUE", "VIE", "SÁB", "DOM")
BOTONES = (("sistema", "🖥   SISTEMA"), ("programas", "📦   PROGRAMAS"), ("mensajeria", "💬   MENSAJES"),
           ("tareas", "🎬   TAREAS"), ("red", "🌐   RED"))
NOMBRES_AJUSTES = {"night_light": "Luz nocturna", "dark_mode": "Modo oscuro de Windows", "wifi": "Wi-Fi",
                   "bluetooth": "Bluetooth"}


# --- Lectura de datos (hilos aparte, sin Tk) ---------------------------------------------------

def datos_sistema() -> dict:
    import jarvis_ajustes
    import jarvis_encendido
    import jarvis_red

    datos: dict = {"ajustes": {}, "red": [], "encendido": [], "errores": [], "docker": None, "discos": []}
    try:
        import jarvis_discos

        datos["discos"] = jarvis_discos.discos()
    except Exception:
        logging.debug("No se pudieron leer los discos para la vista.", exc_info=True)
    for ajuste in jarvis_ajustes.AJUSTES:
        try:
            datos["ajustes"][ajuste] = jarvis_ajustes.estado(ajuste)
        except Exception as error:
            datos["ajustes"][ajuste] = None
            datos["errores"].append(f"{NOMBRES_AJUSTES[ajuste]}: {error}")
    try:
        datos["red"] = [(i.nombre, i.habilitada, i.conectada) for i in jarvis_red.interfaces()]
    except Exception:
        logging.debug("No se pudo leer la red para la vista.", exc_info=True)
    try:
        datos["encendido"] = list(jarvis_encendido.diagnostico().get("tips") or [])
    except Exception:
        logging.debug("No se pudo leer el encendido remoto para la vista.", exc_info=True)
    try:  # NEXUS (2026-12-06): los contenedores de Docker
        import jarvis_docker

        datos["docker"] = jarvis_docker.listar()
    except Exception as error:
        datos["docker"] = str(error)
    return datos


def datos_salud(pregunta: str) -> str:
    import jarvis_doctor

    try:
        return jarvis_doctor.consultar(pregunta, 24 * 7 if pregunta != "disks" else 48)
    except Exception as error:
        return f"No pude revisar: {error}"


def datos_programas() -> dict:
    import jarvis_ajustes
    import jarvis_winget

    datos: dict = {"actualizaciones": [], "inicio": [], "error_winget": ""}
    try:
        datos["actualizaciones"] = [(p.nombre, p.id, p.version, p.disponible) for p in jarvis_winget.actualizaciones()]
    except Exception as error:
        datos["error_winget"] = str(error)
    try:
        datos["inicio"] = [(p.nombre, p.activo) for p in jarvis_ajustes.listar_inicio()]
    except Exception:
        logging.debug("No se pudieron leer los programas de inicio para la vista.", exc_info=True)
    return datos


def datos_mensajeria() -> dict:
    from datetime import datetime, timedelta

    import jarvis_correo

    datos: dict = {"cuentas": [], "correos": [], "eventos": [], "errores": []}
    try:
        datos["cuentas"] = jarvis_correo.conectadas()
    except Exception:
        return datos
    correos = []
    for cuenta in datos["cuentas"]:
        try:
            correos += (jarvis_correo.google_no_leidos if cuenta == "google" else jarvis_correo.outlook_no_leidos)(10)
        except Exception as error:
            datos["errores"].append(f"Correo de {cuenta}: {error}")
    jarvis_correo._ultimos = correos  # «LEER» usa la misma numeración que «leé el segundo»
    datos["correos"] = [(jarvis_correo._nombre(c.de), c.asunto) for c in correos]
    desde = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    for cuenta in datos["cuentas"]:
        try:
            leer = jarvis_correo.google_eventos if cuenta == "google" else jarvis_correo.outlook_eventos
            datos["eventos"] += [(e.inicio, e.titulo, e.todo_el_dia) for e in leer(desde, desde + timedelta(days=7))]
        except Exception as error:
            datos["errores"].append(f"Calendario de {cuenta}: {error}")
    datos["eventos"].sort(key=lambda e: e[0])
    return datos


def datos_tareas(portapapeles=None) -> dict:
    import jarvis_grabador

    grabaciones = []
    try:
        for archivo in sorted(jarvis_grabador.carpeta().glob("*.json"), key=lambda a: a.stat().st_mtime, reverse=True):
            try:
                contenido = json.loads(archivo.read_text(encoding="utf-8"))
                pasos = [jarvis_grabador.Paso(**p) for p in contenido.get("pasos", [])]
                grabaciones.append((contenido.get("nombre") or archivo.stem, pasos, archivo))
            except (ValueError, TypeError):
                continue
    except OSError:
        logging.debug("No se pudieron leer las grabaciones para la vista.", exc_info=True)
    copiados = [c.texto for c in portapapeles.recientes()[:10]] if portapapeles is not None else []
    return {"grabaciones": grabaciones, "copiados": copiados}


# --- Mixin de la interfaz ------------------------------------------------------------------------

def dibujar_grafico(lienzo: tk.Canvas, puntos: list[dict], series, maximo: float | None = None) -> None:
    """Líneas de ``series`` ((campo, nombre, color)) sobre ``puntos`` (los de ``Historial.consultar``), con 4
    guías. ``maximo``: tope fijo (100 para porcentajes); si no, el mayor valor redondeado hacia arriba."""
    lienzo.delete("all")
    ancho, alto = lienzo.winfo_width(), lienzo.winfo_height()
    if ancho < 20 or alto < 20:
        return
    margen = 28
    valores = [p[c] for p in puntos for c, _n, _col in series if p.get(c) is not None]
    tope = maximo or max(40.0, (int(max(valores, default=40) / 10) + 1) * 10)
    for k in range(5):
        y = 6 + (alto - 12) * k / 4
        lienzo.create_line(margen, y, ancho - 6, y, fill=BORDER)
        lienzo.create_text(margen - 4, y, text=f"{round(tope * (1 - k / 4))}", anchor="e", fill=MUTED,
                           font=("Consolas", 7))
    if len(puntos) < 2:
        return
    inicio, fin = puntos[0]["t"], puntos[-1]["t"]
    span = max(1.0, fin - inicio)
    for campo, _nombre, color in series:
        linea: list[float] = []
        for p in puntos:
            valor = p.get(campo)
            if valor is None:
                if len(linea) >= 4:
                    lienzo.create_line(*linea, fill=color, width=2, smooth=True)
                linea = []
                continue
            x = margen + (ancho - margen - 6) * (p["t"] - inicio) / span
            y = 6 + (alto - 12) * (1 - min(valor, tope) / tope)
            linea += [x, y]
        if len(linea) >= 4:
            lienzo.create_line(*linea, fill=color, width=2, smooth=True)


class VistasMixin:
    # Construcción ------------------------------------------------------------------------------
    def _build_vistas(self, paginas: dict) -> None:
        self._vista_cuerpos: dict[str, tk.Frame] = {}
        self._vista_estado: dict[str, tk.Label] = {}
        self._vista_cargada: dict[str, float] = {}
        self._vista_datos: dict[str, dict] = {}  # lo último leído (los filtros redibujan sin releer)
        for nombre in VISTAS:
            cuerpo = self._vista_desplazable(paginas[nombre], nombre)
            self._vista_cuerpos[nombre] = cuerpo

    def _vista_desplazable(self, page: tk.Frame, nombre: str) -> tk.Frame:
        import jarvis_ui_kit as kit

        cabecera = tk.Frame(page, bg=BG, padx=28, pady=14)
        cabecera.pack(fill="x")
        cabecera.grid_columnconfigure(0, weight=1)
        # El título ya está en la cabecera de la página: acá, qué hay en la vista.
        subtitulo = kit.nota(cabecera, SUBTITULOS[nombre], fondo="BG", fg="MUTED")
        subtitulo.configure(font=("Segoe UI", 10))
        subtitulo.grid(row=0, column=0, sticky="we")
        derecha = tk.Frame(cabecera, bg=BG)
        derecha.grid(row=0, column=1, sticky="e", padx=(16, 0))
        estado = tk.Label(derecha, text="", bg=BG, fg=MUTED, font=("Segoe UI", 9), anchor="e")
        estado.pack(side="left", padx=(0, 10))
        self._vista_estado[nombre] = estado
        self._ui_button(derecha, "⟳  ACTUALIZAR", lambda n=nombre: self._cargar_vista(n, forzar=True),
                        fg=MUTED).pack(side="left")
        lienzo = tk.Canvas(page, bg=BG, highlightthickness=0, bd=0)
        barra = ttk.Scrollbar(page, orient="vertical", command=lienzo.yview, style="Jarvis.Vertical.TScrollbar")
        lienzo.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y", padx=(0, 6), pady=8)
        lienzo.pack(side="left", fill="both", expand=True)
        if nombre == "programas":  # barras de las descargas en curso, fuera de lo que se redibuja
            self._progreso_marco = tk.Frame(page, bg=BG, padx=28)
            self._progreso_marco.pack(fill="x", before=lienzo)
            self._progresos: dict[str, tuple] = {}
        cuerpo = tk.Frame(lienzo, bg=BG, padx=28, pady=4)
        ventana = lienzo.create_window((0, 0), window=cuerpo, anchor="nw")
        cuerpo.bind("<Configure>", lambda _e: lienzo.configure(scrollregion=lienzo.bbox("all")))
        lienzo.bind("<Configure>", lambda e: lienzo.itemconfigure(ventana, width=e.width))
        cuerpo.jarvis_scroll = lienzo
        lienzo.jarvis_scroll = lienzo
        return cuerpo

    def _seccion(self, padre: tk.Frame, titulo: str, nota: str = "", *, empaquetar: bool = True) -> tk.Frame:
        """Una tarjeta con su título (en violeta) y una nota opcional."""
        import jarvis_ui_kit as kit

        marco = kit.tarjeta(padre, padx=20, pady=16)
        if empaquetar:
            marco.pack(fill="x", pady=(0, 16))
        marco.jarvis_scroll = getattr(padre, "jarvis_scroll", None)
        kit.titulo_seccion(marco, titulo).pack(fill="x")
        if nota:
            kit.nota(marco, nota).pack(fill="x", pady=(2, 8))
        else:
            tk.Frame(marco, bg=PANEL, height=6).pack(fill="x")
        return marco

    def _fila(self, padre: tk.Frame, texto: str, *, detalle: str = "", color: str = TEXT,
              botones: tuple = (), fondo: str = "PANEL_LIGHT") -> tk.Frame:
        """Un renglón en caja: texto, detalle y botones a la derecha."""
        import jarvis_ui_kit as kit

        fila = tk.Frame(padre, bg=kit.color(fondo), padx=12, pady=9, highlightthickness=1,
                        highlightbackground=kit.color("BORDER"))
        fila.pack(fill="x", pady=(0, 8))
        for texto_boton, comando, color_boton in reversed(botones):
            kit.boton(fila, texto_boton, comando, fondo="PANEL", fg=None).pack(side="right", padx=(6, 0))
            if color_boton:
                fila.winfo_children()[-1].configure(fg=color_boton)
        textos = tk.Frame(fila, bg=kit.color(fondo))
        textos.pack(side="left", fill="x", expand=True)
        if texto:
            tk.Label(textos, text=texto, bg=kit.color(fondo), fg=color, font=("Segoe UI", 10, "bold"),
                     anchor="w").pack(fill="x")
        if detalle:
            # Partido al ancho real (2026-12-06: en la sección Red, los cortes de internet se cortaban).
            etiqueta = tk.Label(textos, text=detalle, bg=kit.color(fondo), fg=MUTED, font=("Segoe UI", 9),
                                anchor="w", justify="left")
            etiqueta.pack(fill="x")
            etiqueta.bind("<Configure>", lambda e, l=etiqueta: e.width > 50 and kit.postergar(
                l, lambda: l.configure(wraplength=e.width - 8), clave="ancho"))
        return fila

    def _texto(self, padre: tk.Frame, texto: str, color: str = TEXT) -> tk.Label:
        import jarvis_ui_kit as kit

        etiqueta = tk.Label(padre, text=texto, bg=padre.cget("bg"), fg=color, font=("Segoe UI", 10), anchor="w",
                            justify="left", wraplength=760)
        etiqueta.pack(fill="x", pady=2)
        # El ancho real del panel (2026-11-20: con la ventana angosta el texto se cortaba a la derecha).
        etiqueta.bind("<Configure>", lambda e: e.width > 50 and kit.postergar(
            etiqueta, lambda: etiqueta.configure(wraplength=e.width - 8), clave="ancho"))
        return etiqueta

    # Carga ---------------------------------------------------------------------------------------
    def _cargar_vista(self, nombre: str, *, forzar: bool = False) -> None:
        """Lee los datos en otro hilo. Sin «forzar», no relee si se leyó hace menos de 1 minuto."""
        if not forzar and time.monotonic() - self._vista_cargada.get(nombre, -1e9) < 60:
            return
        self._vista_cargada[nombre] = time.monotonic()
        self._vista_estado[nombre].configure(text="Leyendo…")
        portapapeles = getattr(self, "portapapeles", None)
        lectores = {"sistema": datos_sistema, "programas": datos_programas, "mensajeria": datos_mensajeria,
                    "tareas": lambda: datos_tareas(portapapeles), "red": self._datos_red}

        def trabajar() -> None:
            try:
                datos = lectores[nombre]()
            except Exception as error:
                logging.exception("No se pudo leer la vista %s.", nombre)
                datos = {"error": str(error)}
            self.events.put(("vista", nombre, datos))

        threading.Thread(target=trabajar, name=f"JarvisVista-{nombre}", daemon=True).start()

    def _render_vista(self, nombre: str, datos: dict) -> None:
        cuerpo = self._vista_cuerpos[nombre]
        self.__dict__.setdefault("_vista_datos", {})[nombre] = datos
        for hijo in cuerpo.winfo_children():
            hijo.destroy()
        self._vista_estado[nombre].configure(text=f"Actualizado a las {time.strftime('%H:%M')}.")
        if "error" in datos:
            self._texto(self._seccion(cuerpo, "NO PUDE LEER ESTA VISTA"), datos["error"], ERROR)
            return
        {"sistema": self._render_sistema, "programas": self._render_programas, "mensajeria": self._render_mensajeria,
         "tareas": self._render_tareas, "red": self._render_red}[nombre](cuerpo, datos)
        pregunta = self.__dict__.get("_pregunta_vista")
        if pregunta is not None and pregunta["vista"] == nombre and not pregunta["marco"].winfo_exists():
            self._dibujar_pregunta_vista()  # se actualizó la vista con la pregunta sin contestar

    def _accion_vista(self, herramienta: str, argumentos: dict, comando: str, ancla: tk.Frame | None = None) -> None:
        """Un botón: la misma herramienta que por voz. Si pide autorización, se pregunta en ``ancla`` (la tarjeta del botón) o,
        sin ella, en una barra al pie de la vista."""
        if self.busy:
            self._set_status("ESPERÁ A QUE TERMINE LO ANTERIOR", MUTED)
            return
        self._vista_pendiente = self._current_page
        self._vista_accion = (herramienta, dict(argumentos), comando, ancla)
        self._start_direct_tool_action(herramienta, argumentos, comando)

    def _refrescar_tras_accion(self) -> None:
        """Tras una acción lanzada desde una vista, se vuelve a leer esa vista."""
        nombre = getattr(self, "_vista_pendiente", None)
        self._vista_pendiente = self._vista_accion = None
        if nombre in VISTAS:
            self.root.after(800, lambda: self._cargar_vista(nombre, forzar=True))

    # Autorizar en la misma vista (2026-12-31, pedido del usuario: «sin tener que ir a chat para autorizar») ----------
    def _pregunta_va_en_vista(self, herramienta: str, argumentos) -> bool:
        """Solo si lo que se autoriza es lo que se acaba de tocar en la vista que se está mirando."""
        accion = self.__dict__.get("_vista_accion")
        if accion is None or accion[:2] != (herramienta, dict(argumentos)) or self._current_page != self.__dict__.get("_vista_pendiente"):
            return False
        try:
            return self.root.state() in ("normal", "zoomed")
        except tk.TclError:
            return False

    def _mostrar_pregunta_vista(self, detalle: str, reply) -> None:
        """La misma confirmación de la tarjeta del chat, con sus dos botones; la voz, el celular y el chat siguen valiendo."""
        _herramienta, _argumentos, comando, ancla = self._vista_accion
        self._pregunta_vista = {"reply": reply, "comando": comando, "detalle": detalle, "ancla": ancla, "vista": self._current_page, "marco": None}
        self._dibujar_pregunta_vista()

    def _dibujar_pregunta_vista(self) -> None:
        import jarvis_ui_kit as kit

        datos = self._pregunta_vista
        ancla = datos["ancla"]
        if ancla is not None and not ancla.winfo_exists():  # la vista se volvió a dibujar con la pregunta abierta
            ancla = datos["ancla"] = None
        pie = ancla is None
        caja = pie or getattr(ancla, "jarvis_suelta", False)  # con su propio recuadro; en la tarjeta de un programa ya lo tiene
        marco = datos["marco"] = tk.Frame(self._vista_cuerpos[datos["vista"]].jarvis_scroll.master if pie else ancla, bg=PANEL_LIGHT,
                                          padx=16 if caja else 0, pady=12 if caja else 0, highlightthickness=2 if caja else 0,
                                          highlightbackground=ERROR, highlightcolor=ERROR, takefocus=1)
        decidir = lambda valor: lambda *_e: (self._decidir_pregunta_vista(datos["reply"], valor), "break")[-1]  # noqa: E731
        pregunta = tk.Label(marco, text=f"¿{datos['comando']}?", bg=PANEL_LIGHT, fg=TEXT, font=("Segoe UI", 10, "bold"), anchor="w")
        kit.ajustar_renglones(pregunta).pack(fill="x")
        nota = tk.Label(marco, text=datos["detalle"], bg=PANEL_LIGHT, fg=MUTED, font=("Segoe UI", 9), anchor="w")
        kit.ajustar_renglones(nota).pack(fill="x", pady=(2, 8))
        botones = tk.Frame(marco, bg=PANEL_LIGHT)
        botones.pack(fill="x")
        si = kit.boton(botones, "SÍ, AUTORIZAR", decidir(True), primario=True)
        si.pack(side="left", fill="x", expand=not caja, padx=(0, 8))
        no = kit.boton(botones, "NO", decidir(False), fondo="PANEL")
        no.pack(side="left", fill="x", expand=not caja)
        for widget in (marco, si, no):
            widget.bind("<Escape>", decidir(False))
        si.bind("<Return>", decidir(True))
        no.bind("<Return>", decidir(False))
        if pie:
            marco.place(relx=0, rely=1, relwidth=1, anchor="sw")
        else:
            for oculto in getattr(ancla, "jarvis_se_oculta", ()):
                oculto.pack_forget()
            marco.pack(fill="x", pady=(10, 0))
        si.focus_set()

    def _decidir_pregunta_vista(self, reply, valor: bool) -> None:
        if self.__dict__.get("_pending_plan_reply") is reply:  # una pregunta vieja nunca contesta la que vino después
            self._resolve_plan_approval(valor)

    def _quitar_pregunta_vista(self, aprobado: bool) -> None:
        datos, self._pregunta_vista = self._pregunta_vista, None
        ancla = datos["ancla"]
        if datos["marco"] is not None and datos["marco"].winfo_exists():
            datos["marco"].destroy()
        if ancla is None or not ancla.winfo_exists():
            return
        if aprobado:
            tk.Label(ancla, text="En curso…", bg=ancla.cget("bg"), fg=CYAN, font=("Segoe UI", 9, "bold"), anchor="w").pack(fill="x", pady=(10, 0))
        else:
            for oculto, opciones in getattr(ancla, "jarvis_se_oculta", {}).items():
                oculto.pack(**opciones)

    # SISTEMA ------------------------------------------------------------------------------------
    def _render_sistema(self, cuerpo: tk.Frame, datos: dict) -> None:
        import jarvis_ui_kit as kit

        if datos.get("discos"):  # 2026-12-24, pedido del usuario: arriba de todo (un botón al pie de Salud no se veía)
            import jarvis_discos

            marco = self._seccion(cuerpo, "DISCOS", "Tocá uno para ver qué lo ocupa, carpeta por carpeta, y qué se puede borrar.")
            for d in datos["discos"]:
                libre = d["libre"] / d["total"] if d["total"] else 1
                self._fila(marco, f"{d['unidad']}   {jarvis_discos.texto_gb(d['libre'])} libres",
                           detalle=f"de {jarvis_discos.texto_gb(d['total'])}", color=ERROR if libre < 0.1 else TEXT,
                           botones=(("VER QUÉ OCUPA", lambda u=d["unidad"]: self._discos_abrir(u), None),))
            kit.boton(marco, "QUÉ PUEDO BORRAR", lambda: self._discos_abrir("revisar")).pack(anchor="w")
        kit.titulo_seccion(cuerpo, "AJUSTES DE WINDOWS", fondo="BG").pack(fill="x", pady=(0, 10))
        tiles = kit.Rejilla(cuerpo, 200, separacion=14, max_columnas=4)
        tiles.pack(fill="x", pady=(0, 6))
        for ajuste, activo in datos["ajustes"].items():
            nombre = NOMBRES_AJUSTES[ajuste]
            fondo = "CYAN_DARK" if activo else "PANEL"
            tile = kit.tarjeta(tiles, fondo=fondo, borde="BORDER_STRONG" if activo else "BORDER")
            arriba = tk.Frame(tile, bg=kit.color(fondo))
            arriba.pack(fill="x")
            tk.Label(arriba, text=nombre[0], width=3, bg=kit.color("CYAN") if activo else kit.color("PANEL_LIGHT"),
                     fg=kit.color("BG") if activo else kit.color("ORB_BRIGHT"), font=("Segoe UI", 12, "bold"),
                     pady=4).pack(side="left")
            estado = "off" if activo else "on"
            kit.interruptor(arriba, activo, None if activo is None else (
                lambda a=ajuste, s=estado, n=nombre: self._accion_vista(
                    "windows_setting", {"setting": a, "state": s}, f"{n}: {s}")), fondo=fondo).pack(side="right")
            tk.Label(tile, text=nombre, bg=kit.color(fondo), fg=TEXT, font=("Segoe UI", 11, "bold"),
                     anchor="w").pack(fill="x", pady=(14, 0))
            tk.Label(tile, text="no se pudo leer" if activo is None else ("activado" if activo else "desactivado"),
                     bg=kit.color(fondo), fg=kit.color("ORB_BRIGHT") if activo else MUTED, font=("Segoe UI", 9),
                     anchor="w").pack(fill="x")
            tiles.agregar(tile)

        dos = kit.Rejilla(cuerpo, 420, separacion=16, max_columnas=2)
        dos.pack(fill="x", pady=(10, 0))
        marco = self._seccion(dos, "RED Y ENCENDIDO DESDE EL CELULAR",
                              "Antes de apagar o suspender, si estás por Wi-Fi y el cable está enchufado, Jarvis pasa "
                              "al cable.", empaquetar=False)
        dos.agregar(marco)
        for nombre, habilitada, conectada in datos["red"]:
            estado = "conectada" if conectada else ("deshabilitada" if not habilitada else "sin conexión")
            self._fila(marco, f"●  {nombre}", detalle=estado, color=CYAN if conectada else TEXT,
                       botones=(("DESHABILITAR" if habilitada else "HABILITAR",
                                 lambda n=nombre, h=habilitada: self._accion_vista(
                                     "network_adapter", {"name": n, "state": "off" if h else "on"},
                                     f"Placa {n}"), None),))
        for consejo in datos["encendido"]:
            self._texto(marco, f"•  {consejo}", MUTED)

        marco = self._seccion(dos, "SALUD DE LA PC", "Lee los registros de Windows (no cambia nada).",
                              empaquetar=False)
        dos.agregar(marco)
        opciones = tk.Frame(marco, bg=PANEL)
        opciones.pack(fill="x")
        opciones.grid_columnconfigure((0, 1, 2), weight=1, uniform="salud")
        resultado = tk.Frame(marco, bg=PANEL_LIGHT, padx=12, pady=10, highlightthickness=1,
                             highlightbackground=BORDER)
        salida = tk.Label(resultado, text="Elegí qué revisar.", bg=PANEL_LIGHT, fg=MUTED, font=("Segoe UI", 10),
                          anchor="nw", justify="left", wraplength=400)
        salida.pack(fill="both", expand=True)
        salida.bind("<Configure>", lambda e: e.width > 50 and kit.postergar(
            salida, lambda: salida.configure(wraplength=e.width - 8), clave="ancho"))
        for columna, (texto, periodo, pregunta) in enumerate((("CAÍDAS", "Últimos 7 días", "crashes"),
                                                              ("DISCOS", "Estado y espacio", "disks"),
                                                              ("ERRORES", "Últimos 7 días", "errors"))):
            kit.boton(opciones, f"{texto}\n{periodo}", lambda p=pregunta, s=salida: self._revisar_salud(p, s),
                      justify="left", anchor="w", pady=8).grid(
                row=0, column=columna, sticky="nsew", padx=(0, 8) if columna < 2 else 0)
        resultado.pack(fill="both", expand=True, pady=(10, 0))
        for error in datos["errores"]:
            self._texto(marco, error, ERROR)
        self._render_historial(cuerpo)
        self._render_docker(cuerpo, datos.get("docker"))

    # RED (HOME LAB, 2026-12-06) -------------------------------------------------------------------
    def _datos_red(self) -> dict:
        """Hilo aparte: todo lo de la red (sin Tk)."""
        import jarvis_homelab

        ahora = time.time()
        datos: dict = {"internet": None, "cortes": "", "detalle_cortes": [], "velocidad": None, "aparatos": [], "camaras": [], "router2": None,
                       "servicios": [], "escaneo": None}
        try:
            datos["internet"] = self._hay_internet()
        except Exception:
            pass
        base = self.__dict__.get("homelab")
        if base is not None:
            datos["cortes"] = jarvis_homelab.resumen_cortes(base.cortes(ahora - 7 * 86400), ahora)
            datos["detalle_cortes"] = base.cortes_detallados(ahora - 7 * 86400)
            texto = self._resumen_router2(datos["detalle_cortes"])
            datos["router2"] = (texto, getattr(self.__dict__.get("homelab_router2"), "anda", None)) if texto else None
            medidas = base.velocidades(1)
            datos["velocidad"] = medidas[0] if medidas else None
            datos["aparatos"] = base.aparatos()
        vigilante = self.__dict__.get("homelab_aparatos")
        datos["escaneo"] = getattr(vigilante, "ultimo", None)
        alarmas = self.__dict__.get("_alarmas_camaras")
        frigate = self.__dict__.get("_frigate")
        try:
            import jarvis_camaras

            for camara in self._camaras().camaras:
                nombre = jarvis_camaras.como_se_llama(camara).removeprefix("la ")
                if alarmas is not None and camara["ip"] not in alarmas.conectadas:
                    estado = "sin respuesta"
                elif alarmas is not None and alarmas._avisada_trabada.get(camara["ip"]):
                    estado = "posiblemente trabada (no detecta hace horas)"
                else:
                    estado = "responde"
                datos["camaras"].append((nombre[:1].upper() + nombre[1:], camara["ip"], estado))
        except Exception:
            pass
        datos["servicios"] = [("Frigate (cámaras)", frigate is not None and frigate.activo),
                              ("Servidor del celular", bool(getattr(getattr(self, "mobile", None), "activo",
                                                                    lambda: False)())),
                              ("Memoria de documentos", self.__dict__.get("oraculo") is not None)]
        return datos

    def _render_red(self, cuerpo: tk.Frame, datos: dict) -> None:
        import jarvis_cortes
        import jarvis_homelab
        import jarvis_ui_kit as kit

        ahora = time.time()
        dos = kit.Rejilla(cuerpo, 420, separacion=16, max_columnas=2)
        dos.pack(fill="x")
        marco = self._seccion(dos, "INTERNET", "Los cortes se anotan solos; la velocidad, cuando la pedís.",
                              empaquetar=False)
        dos.agregar(marco)
        hay = datos["internet"]
        self._fila(marco, "●  Conectado" if hay else ("●  Sin internet" if hay is False else "●  ¿?"),
                   detalle=datos["cortes"], color=CYAN if hay else ERROR)
        if datos.get("router2"):
            texto, anda = datos["router2"]
            self._fila(marco, "●  Segundo router", detalle=texto, color=CYAN if anda else (ERROR if anda is False else MUTED))
        velocidad = datos["velocidad"]
        detalle = ("Todavía no la mediste." if velocidad is None else
                   f"{jarvis_homelab.texto_velocidad(*velocidad[1:])} Medida el "
                   f"{time.strftime('%d/%m a las %H:%M', time.localtime(velocidad[0]))}.")
        self._fila(marco, "Velocidad", detalle=detalle, botones=(("MEDIR AHORA", lambda: self._accion_vista(
            "internet_speed", {}, "Medir la velocidad de internet"), None),))

        marco = self._seccion(dos, "CÁMARAS Y SERVICIOS", "Lo que Jarvis vigila por su cuenta.", empaquetar=False)
        dos.agregar(marco)
        for nombre, ip, estado in datos["camaras"]:
            self._fila(marco, f"●  {nombre}", detalle=f"{estado} · {ip}",
                       color=CYAN if estado == "responde" else ERROR)
        for nombre, ok in datos["servicios"]:
            self._fila(marco, f"●  {nombre}", detalle="andando" if ok else "sin andar", color=CYAN if ok else MUTED)

        cortes = datos["detalle_cortes"]
        if cortes:
            marco = self._seccion(cuerpo, "CORTES DE LA SEMANA", jarvis_cortes.resumen_causas(cortes)
                                  + (f" Se ven los últimos {CORTES_A_LA_VISTA} de {len(cortes)}."
                                     if len(cortes) > CORTES_A_LA_VISTA else ""))
            for corte in cortes[:CORTES_A_LA_VISTA]:
                titulo, detalle = jarvis_cortes.describir(corte)
                self._fila(marco, f"●  {titulo}", detalle=detalle, color=ERROR if corte[1] is None else TEXT)

        aparatos = datos["aparatos"]
        en_linea = [a for a in aparatos if a.en_linea(ahora)]
        nota = (f"{len(en_linea)} conectados ahora de {len(aparatos)} conocidos. Se revisa cada 10 minutos"
                + (f" (la última, a las {time.strftime('%H:%M', time.localtime(datos['escaneo']))})."
                   if datos["escaneo"] else "."))
        marco = self._seccion(cuerpo, "APARATOS DE LA RED", nota)
        kit.boton(marco, "⟳  ESCANEAR AHORA", self._escanear_red, fondo="PANEL").pack(anchor="w", pady=(0, 10))
        for aparato in aparatos:
            visto = ("conectado ahora" if aparato.en_linea(ahora) else
                     f"visto por última vez el {time.strftime('%d/%m %H:%M', time.localtime(aparato.ultima))}")
            botones = [("NOMBRAR", lambda a=aparato: self._nombrar_aparato(a), None)]
            if not aparato.conocido:
                botones.append(("ES MÍO", lambda a=aparato: self._aparato_conocido(a), None))
            botones.append(("OLVIDAR", lambda a=aparato: self._olvidar_aparato(a), MUTED))
            self._fila(marco, ("🆕  " if not aparato.conocido else "●  ") + jarvis_homelab.describir_aparato(aparato),
                       detalle=f"{visto} · MAC {aparato.mac}"
                               + (f" · se anuncia como «{aparato.descubierto}»"
                                  if aparato.nombre and aparato.descubierto
                                  and aparato.descubierto.casefold() != aparato.nombre.casefold() else ""),
                       color=VIOLET if not aparato.conocido else (CYAN if aparato.en_linea(ahora) else TEXT),
                       botones=tuple(botones))

    def _escanear_red(self) -> None:
        vigilante = self.__dict__.get("homelab_aparatos")
        if vigilante is None:
            return

        def trabajar() -> None:
            try:
                vigilante.revisar()
            finally:
                self.events.put(("vista_recargar", "red"))

        threading.Thread(target=trabajar, name="JarvisRedEscaneo", daemon=True).start()
        self._vista_estado["red"].configure(text="Escaneando la red…")

    def _nombrar_aparato(self, aparato) -> None:
        from tkinter import simpledialog

        nombre = simpledialog.askstring("Nombre del aparato", f"¿Qué es {aparato.ip} ({aparato.mac})?",
                                        initialvalue=aparato.nombre or aparato.descubierto, parent=self.root)
        if nombre and nombre.strip() and self.__dict__.get("homelab") is not None:
            self.homelab.nombrar(aparato.mac, nombre)
            self._cargar_vista("red", forzar=True)

    def _aparato_conocido(self, aparato) -> None:
        if self.__dict__.get("homelab") is not None:
            self.homelab.marcar_conocido(aparato.mac)
            self._cargar_vista("red", forzar=True)

    def _olvidar_aparato(self, aparato) -> None:
        if self.__dict__.get("homelab") is not None and messagebox.askyesno(
                "Olvidar el aparato", f"¿Olvidar {aparato.ip}? Si vuelve a conectarse, te aviso como nuevo.",
                parent=self.root):
            self.homelab.olvidar(aparato.mac)
            self._cargar_vista("red", forzar=True)

    # Historial del equipo (NEXUS, 2026-12-06) ----------------------------------------------------
    RANGOS_HISTORIAL = (("1h", "1 H"), ("6h", "6 H"), ("24h", "24 H"), ("7d", "7 DÍAS"), ("30d", "30 DÍAS"))

    def _render_historial(self, cuerpo: tk.Frame) -> None:
        import jarvis_ui_kit as kit

        marco = self._seccion(cuerpo, "HISTORIAL DEL EQUIPO",
                              "Un promedio por minuto (las temperaturas, la máxima de cada tramo). Se guardan 30 días.")
        botones = tk.Frame(marco, bg=PANEL)
        botones.pack(fill="x", pady=(0, 10))
        self._historial_botones = {}
        for clave, texto in self.RANGOS_HISTORIAL:
            boton = kit.boton(botones, texto, lambda c=clave: self._cargar_historial(c), fondo="PANEL")
            boton.pack(side="left", padx=(0, 6))
            self._historial_botones[clave] = boton
        self._historial_graficos = {}
        for clave, titulo, series in (
                ("carga", "CARGA (%)", (("cpu_carga", "CPU", CYAN), ("gpu_carga", "GPU", VIOLET), ("ram", "RAM", MUTED))),
                ("temperatura", "TEMPERATURA (°C, máxima)", (("cpu", "CPU", CYAN), ("gpu", "GPU", VIOLET),
                                                             ("gpu_caliente", "GPU punto caliente", ERROR)))):
            arriba = tk.Frame(marco, bg=PANEL)
            arriba.pack(fill="x", pady=(6, 2))
            tk.Label(arriba, text=titulo, bg=PANEL, fg=MUTED, font=("Consolas", 9, "bold"), anchor="w").pack(side="left")
            for _campo, nombre, color in reversed(series):
                tk.Label(arriba, text=f"━ {nombre}", bg=PANEL, fg=color, font=("Segoe UI", 9)).pack(side="right",
                                                                                                    padx=(10, 0))
            lienzo = tk.Canvas(marco, bg=PANEL_LIGHT, height=150, highlightthickness=1, highlightbackground=BORDER)
            lienzo.pack(fill="x")
            lienzo.bind("<Configure>", lambda _e: self._redibujar_historial())
            self._historial_graficos[clave] = (lienzo, series)
        self._historial_nota = tk.Label(marco, text="", bg=PANEL, fg=MUTED, font=("Segoe UI", 9), anchor="w")
        self._historial_nota.pack(fill="x", pady=(6, 0))
        self._cargar_historial(self.__dict__.get("_historial_rango", "24h"))

    def _cargar_historial(self, rango: str) -> None:
        self._historial_rango = rango
        for clave, boton in self.__dict__.get("_historial_botones", {}).items():
            if boton.winfo_exists():
                boton.configure(fg=CYAN if clave == rango else MUTED)
        historial = self.__dict__.get("metricas")
        if historial is None:
            return

        def trabajar() -> None:
            try:
                puntos = historial.consultar(rango, puntos=180)
            except Exception:
                logging.exception("No se pudo leer el historial del equipo.")
                puntos = []
            self.events.put(("historial_equipo", rango, puntos))

        threading.Thread(target=trabajar, name="JarvisHistorial", daemon=True).start()

    def _pintar_historial(self, rango: str, puntos: list[dict]) -> None:
        if rango != self.__dict__.get("_historial_rango"):
            return
        self._historial_puntos = puntos
        self._redibujar_historial()

    def _redibujar_historial(self) -> None:
        puntos = self.__dict__.get("_historial_puntos") or []
        nota = self.__dict__.get("_historial_nota")
        if nota is not None and nota.winfo_exists():
            nota.configure(text="Todavía no hay datos de este rango: se guarda uno por minuto desde ahora."
                           if not puntos else f"{len(puntos)} tramos · de {time.strftime('%d/%m %H:%M', time.localtime(puntos[0]['t']))} "
                                              f"a {time.strftime('%d/%m %H:%M', time.localtime(puntos[-1]['t']))}.")
        for clave, (lienzo, series) in self.__dict__.get("_historial_graficos", {}).items():
            if not lienzo.winfo_exists():
                continue
            dibujar_grafico(lienzo, puntos, series, maximo=100.0 if clave == "carga" else None)

    def _render_docker(self, cuerpo: tk.Frame, contenedores) -> None:
        """NEXUS (2026-12-06): los contenedores de Docker, con su estado y botones. Por voz: «reiniciá Frigate»."""
        marco = self._seccion(cuerpo, "SERVICIOS DE DOCKER",
                              "Los servicios de Jarvis que corren en Docker. Por voz: «reiniciá Frigate», «¿qué "
                              "contenedores están andando?».")
        if contenedores is None:
            return
        if isinstance(contenedores, str):
            self._texto(marco, contenedores, ERROR)
            return
        if not contenedores:
            self._texto(marco, "No hay contenedores.", MUTED)
            return
        for c in contenedores:
            color = ERROR if c.salud == "unhealthy" else (CYAN if c.andando else MUTED)
            if c.andando:
                botones = (("REINICIAR", lambda n=c.nombre: self._accion_vista(
                    "docker_control", {"action": "restart", "container": n}, f"Reiniciar {n}"), None),
                           ("DETENER", lambda n=c.nombre: self._accion_vista(
                               "docker_control", {"action": "stop", "container": n}, f"Detener {n}"), ERROR))
            else:
                botones = (("INICIAR", lambda n=c.nombre: self._accion_vista(
                    "docker_control", {"action": "start", "container": n}, f"Iniciar {n}"), None),)
            self._fila(marco, f"●  {c.titulo}", detalle=f"{c.estado_texto} · {c.nombre} · {c.detalle}",
                       color=color, botones=botones)

    def _revisar_salud(self, pregunta: str, etiqueta: tk.Label) -> None:
        etiqueta.configure(text="Revisando…", fg=MUTED)

        def trabajar() -> None:
            texto = datos_salud(pregunta)
            self.root.after(0, lambda: etiqueta.winfo_exists() and etiqueta.configure(text=texto, fg=TEXT))

        threading.Thread(target=trabajar, name="JarvisVistaSalud", daemon=True).start()

    # PROGRAMAS ----------------------------------------------------------------------------------
    FILTROS_INICIO = ("Todos", "Arrancan", "Desactivados")

    def _render_programas(self, cuerpo: tk.Frame, datos: dict) -> None:
        import jarvis_ui_kit as kit

        actualizaciones, inicio = datos["actualizaciones"], datos["inicio"]
        activos = sum(1 for _, a in inicio if a)
        resumen = tk.Frame(cuerpo, bg=BG)
        resumen.pack(fill="x", pady=(0, 14))
        for numero, texto, token in ((str(len(actualizaciones)), "por actualizar", "CYAN"),
                                     (f"{activos} de {len(inicio)}", "arrancan con Windows", "VIOLET")):
            caja = kit.tarjeta(resumen, padx=16, pady=8)
            caja.pack(side="left", padx=(0, 10))
            tk.Label(caja, text=numero, bg=PANEL, fg=kit.color(token), font=("Segoe UI", 16, "bold"),
                     anchor="w").pack(anchor="w")
            tk.Label(caja, text=texto, bg=PANEL, fg=MUTED, font=("Segoe UI", 9), anchor="w").pack(anchor="w")

        marco = self._seccion(cuerpo, f"ACTUALIZACIONES DISPONIBLES ({len(actualizaciones)})",
                              "Con winget. Cada una te pide autorización acá mismo (o decí «sí»); cerrá el programa antes.")
        if datos["error_winget"]:
            self._texto(marco, f"No pude consultar winget: {datos['error_winget']}", ERROR)
        elif not actualizaciones:
            self._texto(marco, "Tus programas están al día.", CYAN)
        else:
            todos = kit.tarjeta(marco, fondo="PANEL_LIGHT", padx=12, pady=0)
            todos.configure(highlightthickness=0, bg=PANEL, padx=0)
            todos.jarvis_suelta = True
            todos.pack(fill="x", pady=(0, 10))
            boton = kit.boton(todos, "ACTUALIZAR TODO", lambda: self._accion_vista(
                "update_programs", {"name": "all"}, f"Actualizar los {len(actualizaciones)} programas", todos), primario=True)
            todos.jarvis_se_oculta = {boton: {"anchor": "e"}}
            boton.pack(anchor="e")
            self._cajas_programa = {}
            fallas = self.__dict__.setdefault("_fallas_programa", {})
            tarjetas = kit.Rejilla(marco, 260, max_columnas=3, fondo="PANEL")
            tarjetas.pack(fill="x")
            for nombre, identificador, version, disponible in actualizaciones:
                caja = kit.tarjeta(tarjetas, fondo="PANEL_LIGHT", padx=12, pady=12)
                arriba = tk.Frame(caja, bg=PANEL_LIGHT)
                arriba.pack(fill="x")
                tk.Label(arriba, text=(nombre[:1] or "?").upper(), width=3, bg=BORDER, fg=kit.color("ORB_BRIGHT"),
                         font=("Segoe UI", 12, "bold"), pady=4).pack(side="left")
                textos = tk.Frame(arriba, bg=PANEL_LIGHT)
                textos.pack(side="left", fill="x", expand=True, padx=(10, 0))
                tk.Label(textos, text=nombre[:34], bg=PANEL_LIGHT, fg=TEXT, font=("Segoe UI", 10, "bold"),
                         anchor="w").pack(fill="x")
                tk.Label(textos, text=f"{version} → {disponible}", bg=PANEL_LIGHT, fg=CYAN, font=("Consolas", 9),
                         anchor="w").pack(fill="x")
                if nombre in fallas:
                    falla = tk.Label(caja, text=fallas[nombre], bg=PANEL_LIGHT, fg=ERROR, font=("Segoe UI", 9), anchor="w")
                    kit.ajustar_renglones(falla).pack(fill="x", pady=(8, 0))
                boton = kit.boton(caja, "PROBAR DE NUEVO" if nombre in fallas else "ACTUALIZAR",
                                  lambda i=identificador, n=nombre, v=disponible, c=caja: self._accion_vista(
                                      "update_programs", {"name": i}, f"Actualizar {n} a la {v}", c), fondo="PANEL")
                caja.jarvis_se_oculta = {boton: {"fill": "x", "pady": (10, 0)}}
                boton.pack(fill="x", pady=(10, 0))
                self._cajas_programa[nombre] = caja
                tarjetas.agregar(caja)

        marco = self._seccion(cuerpo, f"ARRANCAN CON WINDOWS ({activos} de {len(inicio)})",
                              "Desactivar uno no lo desinstala: solo deja de abrirse al prender la PC.")
        filtro = self.__dict__.get("_filtro_inicio", "Todos")
        botones = tk.Frame(marco, bg=PANEL_LIGHT, padx=3, pady=3)
        botones.pack(anchor="w", pady=(0, 10))
        for texto in self.FILTROS_INICIO:
            elegido = texto == filtro
            kit.boton(botones, texto.upper(), lambda t=texto: self._filtrar_inicio(t), primario=elegido,
                      pady=3).pack(side="left", padx=(0, 3))
        visibles = [p for p in inicio if filtro == "Todos" or (p[1] if filtro == "Arrancan" else not p[1])]
        filas = kit.Rejilla(marco, 240, separacion=10, max_columnas=3, fondo="PANEL")
        filas.pack(fill="x")
        for nombre, activo in sorted(visibles, key=lambda p: (not p[1], p[0].casefold())):
            fondo = "PANEL_LIGHT" if activo else "PANEL"
            caja = kit.tarjeta(filas, fondo=fondo, padx=12, pady=10)
            tk.Label(caja, text=nombre[:30], bg=kit.color(fondo), fg=TEXT if activo else MUTED,
                     font=("Segoe UI", 10, "bold"), anchor="w").pack(side="left", fill="x", expand=True)
            kit.interruptor(caja, activo, lambda n=nombre, a=activo: self._accion_vista(
                "startup_apps", {"action": "disable" if a else "enable", "name": n}, f"Inicio de {n}"),
                fondo=fondo).pack(side="right")
            tk.Label(caja, text="arranca" if activo else "desactivado", bg=kit.color(fondo), fg=MUTED,
                     font=("Segoe UI", 8)).pack(side="right", padx=(0, 8))
            filas.agregar(caja)
        if not visibles:
            self._texto(marco, "Ninguno con ese filtro.", MUTED)

    def _filtrar_inicio(self, filtro: str) -> None:
        self._filtro_inicio = filtro
        datos = self.__dict__.get("_vista_datos", {}).get("programas")
        if datos is not None:
            self._render_vista("programas", datos)

    # MENSAJES -----------------------------------------------------------------------------------
    def _render_mensajeria(self, cuerpo: tk.Frame, datos: dict) -> None:
        import jarvis_ui_kit as kit

        cuentas = kit.Rejilla(cuerpo, 280, separacion=14, max_columnas=3)
        cuentas.pack(fill="x", pady=(0, 6))
        for cuenta, titulo, letra in (("google", "Google", "G"), ("outlook", "Outlook", "O")):
            conectada = cuenta in datos["cuentas"]
            fondo = "CYAN_DARK" if conectada else "PANEL"
            caja = kit.tarjeta(cuentas, fondo=fondo, borde="BORDER_STRONG" if conectada else "BORDER")
            tk.Label(caja, text=letra, width=3, bg=kit.color("CYAN") if conectada else kit.color("PANEL_LIGHT"),
                     fg=kit.color("BG") if conectada else kit.color("ORB_BRIGHT"), font=("Segoe UI", 13, "bold"),
                     pady=5).pack(side="left")
            if not conectada:
                kit.boton(caja, "CONECTAR", lambda c=cuenta: self._accion_vista(
                    "connect_account", {"account": c}, f"Conectar {c}")).pack(side="right", padx=(8, 0))
            textos = tk.Frame(caja, bg=kit.color(fondo))
            textos.pack(side="left", fill="x", expand=True, padx=(12, 0))
            tk.Label(textos, text=titulo, bg=kit.color(fondo), fg=TEXT, font=("Segoe UI", 11, "bold"),
                     anchor="w").pack(fill="x")
            tk.Label(textos, text=("Gmail y Calendar · " if cuenta == "google" else "") +
                     ("conectada" if conectada else "sin conectar"), bg=kit.color(fondo),
                     fg=kit.color("ORB_BRIGHT") if conectada else MUTED, font=("Segoe UI", 9), anchor="w").pack(fill="x")
            cuentas.agregar(caja)
        caja = kit.tarjeta(cuentas)
        tk.Label(caja, text="W", width=3, bg=kit.color("PANEL_LIGHT"), fg=kit.color("VIOLET"),
                 font=("Segoe UI", 13, "bold"), pady=5).pack(side="left")
        kit.boton(caja, "REVISAR", lambda: self._accion_vista("whatsapp_unread", {}, "Revisar WhatsApp"),
                  fg="VIOLET").pack(side="right", padx=(8, 0))
        textos = tk.Frame(caja, bg=PANEL)
        textos.pack(side="left", fill="x", expand=True, padx=(12, 0))
        tk.Label(textos, text="WhatsApp", bg=PANEL, fg=TEXT, font=("Segoe UI", 11, "bold"), anchor="w").pack(fill="x")
        kit.nota(textos, "Lo trae un momento y lo vuelve a ocultar").pack(fill="x")
        cuentas.agregar(caja)
        kit.nota(cuerpo, "Las cuentas se conectan una sola vez; los pasos para crear las credenciales están en el "
                         "README («Conectar Gmail, Google Calendar y Outlook»).", fondo="BG").pack(fill="x", pady=(0, 14))

        if datos["cuentas"]:
            dos = kit.Rejilla(cuerpo, 420, separacion=16, max_columnas=2)
            dos.pack(fill="x")
            marco = self._seccion(dos, f"CORREOS SIN LEER ({len(datos['correos'])})",
                                  "«Leé el segundo» usa estos números.", empaquetar=False)
            dos.agregar(marco)
            if not datos["correos"]:
                self._texto(marco, "No tenés correos sin leer.", CYAN)
            for numero, (de, asunto) in enumerate(datos["correos"], 1):
                self._fila(marco, f"{numero}.  {de[:40]}", detalle=(asunto or "(sin asunto)")[:70],
                           botones=(("LEER", lambda n=numero: self._accion_vista(
                               "email_read", {"number": n}, f"Leer el correo {n}"), None),))
            marco = self._seccion(dos, "AGENDA DE LOS PRÓXIMOS 7 DÍAS", empaquetar=False)
            dos.agregar(marco)
            if not datos["eventos"]:
                self._texto(marco, "No tenés nada agendado.", MUTED)
            dias: dict = {}
            for inicio, titulo, todo_el_dia in datos["eventos"]:
                dias.setdefault(inicio.date(), []).append((inicio, titulo, todo_el_dia))
            hoy = time.localtime()
            for dia, eventos in dias.items():
                renglon = tk.Frame(marco, bg=PANEL)
                renglon.pack(fill="x", pady=(0, 10))
                fecha = tk.Frame(renglon, bg=PANEL, width=56)
                fecha.pack(side="left", anchor="n")
                es_hoy = (dia.year, dia.month, dia.day) == (hoy.tm_year, hoy.tm_mon, hoy.tm_mday)
                tk.Label(fecha, text="HOY" if es_hoy else DIAS_CORTOS[dia.weekday()], bg=PANEL, fg=MUTED,
                         font=("Segoe UI", 8, "bold")).pack()
                tk.Label(fecha, text=str(dia.day), bg=PANEL, fg=CYAN if es_hoy else TEXT,
                         font=("Segoe UI", 16, "bold")).pack()
                lista = tk.Frame(renglon, bg=PANEL)
                lista.pack(side="left", fill="x", expand=True, padx=(10, 0))
                for inicio, titulo, todo_el_dia in eventos:
                    caja = tk.Frame(lista, bg=PANEL_LIGHT, padx=10, pady=7, highlightthickness=1,
                                    highlightbackground=BORDER)
                    caja.pack(fill="x", pady=(0, 6))
                    tk.Label(caja, text="Todo el día" if todo_el_dia else inicio.strftime("%H:%M"), width=12,
                             bg=PANEL_LIGHT, fg=CYAN, font=("Consolas", 9), anchor="w").pack(side="left")
                    tk.Label(caja, text=titulo[:70], bg=PANEL_LIGHT, fg=TEXT, font=("Segoe UI", 10),
                             anchor="w").pack(side="left", fill="x", expand=True)
        for error in datos["errores"]:
            self._texto(cuerpo, error, ERROR)

    # TAREAS -------------------------------------------------------------------------------------
    def _render_tareas(self, cuerpo: tk.Frame, datos: dict) -> None:
        import jarvis_grabador
        import jarvis_ui_kit as kit

        arriba = tk.Frame(cuerpo, bg=BG)
        arriba.pack(fill="x", pady=(0, 10))
        textos = tk.Frame(arriba, bg=BG)
        textos.pack(side="left", fill="x", expand=True)
        kit.titulo_seccion(textos, f"TAREAS GRABADAS ({len(datos['grabaciones'])})", fondo="BG").pack(fill="x")
        kit.nota(textos, "Grabá una con «mirá cómo lo hago» y guardala con «listo, guardalo como …»; después decí su "
                         "nombre para repetirla.", fondo="BG").pack(fill="x")
        kit.boton(arriba, "●  GRABAR UNA NUEVA", lambda: self._manejar_grabacion("mirá cómo lo hago"),
                  fondo="PANEL", fg="ERROR", pady=8).pack(side="right", padx=(12, 0))
        if not datos["grabaciones"]:
            self._texto(self._seccion(cuerpo, "TODAVÍA NO GRABASTE NINGUNA"),
                        "Decí «mirá cómo lo hago» y hacé la tarea: Jarvis anota cada clic y cada tecla.", MUTED)
        tarjetas = kit.Rejilla(cuerpo, 280, separacion=14, max_columnas=3)
        tarjetas.pack(fill="x", pady=(0, 6))
        for nombre, pasos, archivo in datos["grabaciones"]:
            caja = kit.tarjeta(tarjetas)
            cabeza = tk.Frame(caja, bg=PANEL)
            cabeza.pack(fill="x")
            tk.Label(cabeza, text=nombre[:32], bg=PANEL, fg=TEXT, font=("Segoe UI", 11, "bold"),
                     anchor="w").pack(side="left", fill="x", expand=True)
            kit.ficha(cabeza, f"{len(pasos)} pasos").pack(side="right")
            if pasos:
                kit.nota(caja, jarvis_grabador.describir(pasos[:3])[:220] +
                         (f"  (+{len(pasos) - 3} más)" if len(pasos) > 3 else "")).pack(fill="x", pady=(8, 0))
            botones = tk.Frame(caja, bg=PANEL)
            botones.pack(fill="x", pady=(12, 0))
            kit.boton(botones, "▶ REPETIR", lambda n=nombre: self._accion_vista(
                "replay_recording", {"name": n}, n), primario=True).pack(side="left", fill="x", expand=True)
            kit.boton(botones, "BORRAR", lambda n=nombre, a=archivo: self._borrar_grabacion(n, a),
                      fg="MUTED").pack(side="left", padx=(8, 0))
            tarjetas.agregar(caja)

        marco = self._seccion(cuerpo, "LO ÚLTIMO QUE COPIASTE",
                              "Solo mientras Jarvis está abierto; no guarda lo copiado de bancos ni contraseñas.")
        if not datos["copiados"]:
            self._texto(marco, "Todavía no copiaste nada.", MUTED)
        filas = kit.Rejilla(marco, 360, separacion=10, max_columnas=2, fondo="PANEL")
        filas.pack(fill="x")
        for numero, texto in enumerate(datos["copiados"], 1):
            linea = " ".join(texto.split())
            caja = tk.Frame(filas, bg=PANEL_LIGHT, padx=10, pady=7, highlightthickness=1, highlightbackground=BORDER)
            tk.Label(caja, text=str(numero), width=2, bg=PANEL_LIGHT, fg=CYAN, font=("Segoe UI", 10, "bold")).pack(
                side="left")
            tk.Label(caja, text=linea[:60] + ("…" if len(linea) > 60 else ""), bg=PANEL_LIGHT, fg=TEXT,
                     font=("Consolas", 9), anchor="w").pack(side="left", fill="x", expand=True, padx=(6, 6))
            kit.boton(caja, "COPIAR", lambda n=numero: self._accion_vista(
                "clipboard_history", {"action": "copy", "number": n}, "Copiar del historial"), fondo="PANEL").pack(
                side="right")
            filas.agregar(caja)

    def _progreso_winget(self, evento: dict) -> None:
        """Hilo de Tk: una barra por programa que se descarga o instala (``jarvis_winget.al_progreso``)."""
        marco = getattr(self, "_progreso_marco", None)
        if marco is None:
            return
        import jarvis_ui_kit as kit

        paquete = evento.get("paquete") or "programa"
        if evento.get("fase") == "error":
            self.__dict__.setdefault("_fallas_programa", {})[paquete] = evento.get("detalle") or "No se pudo actualizar."
        else:
            self.__dict__.get("_fallas_programa", {}).pop(paquete, None)
        if paquete in self._progresos and not self._progresos[paquete][0].winfo_exists():
            del self._progresos[paquete]  # la vista se volvió a dibujar en el medio
        if paquete not in self._progresos:
            caja = self.__dict__.get("_cajas_programa", {}).get(paquete)
            if caja is not None and caja.winfo_exists():  # en la tarjeta del programa (2026-12-31)
                fila = tk.Frame(caja, bg=PANEL, padx=10, pady=8)
                for hijo in caja.winfo_children()[1:]:  # queda el nombre con sus versiones
                    hijo.pack_forget()
                fila.pack(fill="x", pady=(10, 0))
            else:
                fila = tk.Frame(marco, bg=PANEL, padx=14, pady=10, highlightthickness=1, highlightbackground=BORDER)
                fila.pack(fill="x", pady=(0, 8))
            texto = tk.Label(fila, text="", bg=PANEL, fg=TEXT, font=("Segoe UI", 10), anchor="w")
            kit.ajustar_renglones(texto).pack(fill="x")
            barra = ttk.Progressbar(fila, style="Jarvis.Horizontal.TProgressbar", mode="determinate", maximum=100)
            barra.pack(fill="x", pady=(6, 0))
            self._progresos[paquete] = (fila, texto, barra)
        fila, texto, barra = self._progresos[paquete]
        cantidad = evento.get("cantidad") or 1
        prefijo = f"[{evento.get('indice')} de {cantidad}] " if cantidad > 1 else ""
        fase = {"preparando": "preparando", "descargando": "descargando", "verificando": "verificando",
                "instalando": "instalando", "terminado": "listo", "error": "no se pudo"}.get(evento.get("fase"), "")
        # En la tarjeta del programa el nombre ya está; un error ya viene explicado.
        nombre = f"{paquete} — " if fila.master is marco else ""
        detalle = evento.get("detalle", "")
        if not nombre and evento.get("fase") != "error" and fase and fase[:7] not in detalle.casefold():
            detalle = f"{fase.capitalize()}: {detalle}"  # «Descargando: 12 MB de 45 MB»; «Instalando…» ya lo dice
        texto.configure(text=detalle if evento.get("fase") == "error" else f"{prefijo}{nombre}{fase}: {detalle}" if nombre else f"{prefijo}{detalle}",
                        fg=ERROR if evento.get("fase") == "error" else (CYAN if evento.get("fase") == "terminado" else TEXT))
        fraccion = evento.get("fraccion")
        if fraccion is None and evento.get("fase") != "error":
            if str(barra.cget("mode")) != "indeterminate":
                barra.configure(mode="indeterminate")
                barra.start(12)
        else:
            if str(barra.cget("mode")) != "determinate":
                barra.stop()
                barra.configure(mode="determinate")
            barra["value"] = round((fraccion or 0) * 100)
        if evento.get("fase") in ("terminado", "error"):
            self.root.after(6000, lambda p=paquete: self._quitar_progreso(p))

    def _quitar_progreso(self, paquete: str) -> None:
        fila = self._progresos.pop(paquete, (None,))[0]
        if fila is not None and fila.winfo_exists():
            fila.destroy()

    def _borrar_grabacion(self, nombre: str, archivo) -> None:
        import jarvis_routines

        if not messagebox.askyesno("Borrar tarea grabada", f"¿Borro «{nombre}»? Se borra también su comando por frase.",
                                   parent=self.root):
            return
        try:
            archivo.unlink(missing_ok=True)
            for identificador, nombre_rutina, *_ in jarvis_routines.listar_rutinas():
                if nombre_rutina.casefold() == nombre.casefold():
                    jarvis_routines.eliminar_rutina(identificador)
        except Exception:
            logging.exception("No se pudo borrar la grabación.")
        self._cargar_vista("tareas", forzar=True)
