import logging
import math
import time
import tkinter as tk
from tkinter import ttk

import jarvis_gestos
import jarvis_theme
from jarvis_actions import CancellationToken
from jarvis_ui_vistas import BOTONES as BOTONES_VISTAS, TITULOS as TITULOS_VISTAS, VISTAS
from jarvis_theme import (
    ACCENT_ACTIVE, BG, BORDER, BORDER_STRONG, CYAN, CYAN_DARK, ERROR, HOVER, MUTED, ORB_ARC_B, ORB_ARC_C, ORB_ARC_IDLE, ORB_BRIGHT, ORB_BRIGHT_ALT, ORB_CORE, ORB_CORE_LINE, ORB_IDLE, ORB_RING_A, ORB_RING_B, ORB_RING_C, ORB_RING_D, ORB_TICK, PANEL, PANEL_LIGHT, TEXT, VIOLET,
)


class JarvisUIMixin:
        def _configure_styles(self) -> None:
            style = ttk.Style()
            style.theme_use("clam")
            style.configure(
                "Jarvis.Vertical.TScrollbar",
                background=PANEL_LIGHT,
                troughcolor=PANEL,
                bordercolor=PANEL,
                lightcolor=PANEL_LIGHT,
                darkcolor=PANEL_LIGHT,
                arrowcolor=CYAN,
                gripcount=0,
            )
            style.map(
                "Jarvis.Vertical.TScrollbar",
                background=[("active", HOVER), ("pressed", HOVER)],
            )
            style.configure(
                "Jarvis.Horizontal.TProgressbar",
                troughcolor=BG,
                background=CYAN,
                bordercolor=BG,
                lightcolor=CYAN,
                darkcolor=CYAN,
            )

        def _build_layout(self) -> None:
            """Una sola ventana: barra lateral (orbe, estado, secciones) y a la
            derecha la sección elegida (chat, rutinas o ajustes)."""
            self.root.configure(bg=BG)
            self.root.geometry("1180x800")
            self.root.minsize(940, 640)
            self.root.grid_rowconfigure(0, weight=1)
            self.root.grid_columnconfigure(1, weight=1)
            # Antes el chat era otra ventana; ahora es una sección de la principal.
            self.chat_window = self.root
            self.root.bind("<Escape>", self._cancel_current_operation)

            self._build_sidebar()
            self.root.after(1500, self._vigilar_dpi)  # textos al tamaño del monitor (ver _aplicar_dpi)

            content = tk.Frame(self.root, bg=BG)
            content.grid(row=0, column=1, sticky="nsew")
            content.grid_rowconfigure(2, weight=1)
            content.grid_columnconfigure(0, weight=1)
            self._contenido_principal = content
            self._tam_raiz: tuple[int, int] | None = None
            self._contenido_congelado = False
            self.root.bind("<Configure>", self._al_redimensionar_raiz, add="+")

            header = tk.Frame(content, bg=BG, padx=28, pady=16)
            header.grid(row=0, column=0, sticky="ew")
            header.grid_columnconfigure(1, weight=1)
            self.page_title = tk.Label(
                header, text="CHAT", bg=BG, fg=CYAN, font=("Segoe UI", 17, "bold"),
            )
            self.page_title.grid(row=0, column=0, sticky="w")
            # El estado («● PROCESANDO SOLICITUD…») va en la barra lateral, debajo de los gestos (2026-11-26:
            # con la ventana angosta los botones de la cabecera lo tapaban). Se crea en _build_sidebar.
            self.header_actions = tk.Frame(header, bg=BG)
            self.header_actions.grid(row=0, column=2, sticky="e")
            self.new_chat_button = self._ui_button(
                self.header_actions, "＋  NUEVA CONVERSACIÓN", self._new_conversation
            )
            import jarvis_ui_conversaciones

            # Bandeja con las conversaciones guardadas (2026-11-25).
            self.conversations_button = self._ui_button(
                self.header_actions, "☰  CONVERSACIONES", lambda: jarvis_ui_conversaciones.alternar(self)
            )
            self.compact_button = self._ui_button(self.header_actions, "▣  COMPACTO", self._enter_compact_mode)
            self.compact_button.pack(side="right", padx=(8, 0))
            # Guía de comandos de voz: visible en todas las secciones.
            self.commands_button = self._ui_button(self.header_actions, "?  COMANDOS", self._show_commands_help,
                                                   fg=MUTED)
            self.commands_button.pack(side="right", padx=(8, 0))
            tk.Frame(content, bg=BORDER, height=1).grid(row=1, column=0, sticky="ew", padx=28)

            pages = tk.Frame(content, bg=BG)
            pages.grid(row=2, column=0, sticky="nsew")
            pages.grid_rowconfigure(0, weight=1)
            pages.grid_columnconfigure(0, weight=1)
            self._pages: dict[str, tk.Frame] = {}
            for nombre in ("inicio", "chat", "rutinas", "juegos", "tele", "claude", *VISTAS, "ajustes"):
                pagina = tk.Frame(pages, bg=BG)
                pagina.grid(row=0, column=0, sticky="nsew")
                self._pages[nombre] = pagina
            self._build_chat_page(self._pages["chat"])
            self._build_settings_page(self._pages["ajustes"])
            self._build_home_page(self._pages["inicio"])
            self._build_games_page(self._pages["juegos"])
            self._build_tv_page(self._pages["tele"])
            self._build_claude_page(self._pages["claude"])
            self._build_vistas(self._pages)  # sistema, programas, mensajes y tareas (jarvis_ui_vistas)
            self._current_page = ""
            self._show_page("inicio")  # el panel de inicio es la primera página
            self._draw_orb()
            self.root.after(40, self._animate_orb)

        def _ui_button(self, parent: tk.Misc, text: str, command, *, fg: str | None = None) -> tk.Button:
            return tk.Button(
                parent, text=text, command=command, bg=PANEL_LIGHT, fg=fg or CYAN,
                activebackground=HOVER, activeforeground=TEXT, relief="flat",
                padx=12, pady=8, font=("Consolas", 8, "bold"), cursor="hand2",
            )

        def _show_commands_help(self, buscar: str = "") -> None:
            """Ventana con todos los comandos de voz (los de Jarvis y las frases de tus rutinas).
            ``buscar``: texto inicial del buscador («Monitores» al preguntar por voz)."""
            import jarvis_comandos
            import jarvis_routines

            ventana = getattr(self, "_commands_window", None)
            if ventana is not None and ventana.winfo_exists():
                if buscar:
                    self._commands_search.set(buscar)
                ventana.deiconify()
                ventana.lift()
                ventana.focus_force()
                return
            secciones = list(jarvis_comandos.CATALOGO)
            try:
                propias = jarvis_comandos.tus_comandos(jarvis_routines.listar_automatizaciones())
            except Exception:
                logging.exception("No se pudieron leer las rutinas para la guía de comandos.")
                propias = None
            if propias is not None:
                secciones.insert(0, propias)

            ventana = tk.Toplevel(self.root)
            self._commands_window = ventana
            ventana.title("Comandos de voz — J.A.R.V.I.S.")
            ventana.configure(bg=BG)
            ventana.geometry("780x680")
            ventana.minsize(560, 420)
            ventana.transient(self.root)
            ventana.bind("<Escape>", lambda _e: ventana.destroy())

            arriba = tk.Frame(ventana, bg=BG, padx=24, pady=16)
            arriba.pack(fill="x")
            tk.Label(arriba, text="COMANDOS DE VOZ", bg=BG, fg=CYAN,
                     font=("Segoe UI", 15, "bold")).pack(anchor="w")
            tk.Label(arriba, text="Di «Hey Jarvis» y una de estas frases (o escríbela en el chat). "
                     "No hace falta decirlas exactas.", bg=BG, fg=MUTED,
                     font=("Segoe UI", 9), wraplength=700, justify="left").pack(anchor="w", pady=(2, 10))
            fila = tk.Frame(arriba, bg=BG)
            fila.pack(fill="x")
            tk.Label(fila, text="🔎", bg=BG, fg=MUTED, font=("Segoe UI", 10)).pack(side="left", padx=(0, 6))
            busqueda = tk.StringVar(value=buscar)
            self._commands_search = busqueda
            entrada = tk.Entry(fila, textvariable=busqueda, bg=PANEL_LIGHT, fg=TEXT, insertbackground=CYAN,
                               relief="flat", font=("Segoe UI", 10),
                               highlightthickness=1, highlightbackground=BORDER, highlightcolor=CYAN)
            entrada.pack(side="left", fill="x", expand=True, ipady=5)
            tk.Frame(ventana, bg=BORDER, height=1).pack(fill="x", padx=24)

            marco = tk.Frame(ventana, bg=BG)
            marco.pack(fill="both", expand=True)
            lienzo = tk.Canvas(marco, bg=BG, highlightthickness=0, bd=0)
            barra = ttk.Scrollbar(marco, orient="vertical", command=lienzo.yview,
                                  style="Jarvis.Vertical.TScrollbar")
            lienzo.configure(yscrollcommand=barra.set)
            barra.pack(side="right", fill="y", padx=(0, 6), pady=8)
            lienzo.pack(side="left", fill="both", expand=True)
            cuerpo = tk.Frame(lienzo, bg=BG, padx=24, pady=14)
            item = lienzo.create_window((0, 0), window=cuerpo, anchor="nw")
            cuerpo.bind("<Configure>", lambda _e: lienzo.configure(scrollregion=lienzo.bbox("all")))
            lienzo.bind("<Configure>", lambda e: lienzo.itemconfigure(item, width=e.width))
            cuerpo.jarvis_scroll = lienzo  # rueda del ratón (ver _on_mousewheel)
            lienzo.jarvis_scroll = lienzo

            def dibujar(*_args) -> None:
                for hijo in cuerpo.winfo_children():
                    hijo.destroy()
                visibles = jarvis_comandos.filtrar(secciones, busqueda.get())
                if not visibles:
                    tk.Label(cuerpo, text="No hay comandos con esas palabras. Igual puedes pedírselo a Jarvis: "
                             "lo que no está en la lista lo resuelve la IA.", bg=BG, fg=MUTED,
                             font=("Segoe UI", 10), wraplength=680, justify="left").pack(anchor="w", pady=10)
                for seccion in visibles:
                    tarjeta = tk.Frame(cuerpo, bg=PANEL, padx=16, pady=12,
                                       highlightthickness=1, highlightbackground=BORDER)
                    tarjeta.pack(fill="x", pady=(0, 10))
                    tk.Label(tarjeta, text=f"{seccion.icono}  {seccion.titulo}", bg=PANEL, fg=CYAN,
                             font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(0, 6))
                    for comando in seccion.comandos:
                        linea = tk.Frame(tarjeta, bg=PANEL)
                        linea.pack(fill="x", pady=3)
                        tk.Label(linea, text=f"«{comando.frase}»", bg=PANEL, fg=TEXT, anchor="w",
                                 font=("Segoe UI", 10, "bold"), wraplength=680, justify="left").pack(anchor="w")
                        tk.Label(linea, text=comando.para_que, bg=PANEL, fg=MUTED, anchor="w",
                                 font=("Segoe UI", 9), wraplength=680, justify="left").pack(anchor="w")
                if not busqueda.get().strip():
                    tk.Label(cuerpo, text="💡  " + jarvis_comandos.AYUDA_IA, bg=BG, fg=MUTED,
                             font=("Segoe UI", 9, "italic"), wraplength=680, justify="left").pack(anchor="w", pady=(4, 8))
                lienzo.yview_moveto(0)

            busqueda.trace_add("write", dibujar)
            dibujar()
            entrada.focus_set()

        def _build_sidebar(self) -> None:
            # Con la ventana baja, las secciones de abajo quedaban fuera de la vista (2026-11-27): la barra
            # va dentro de un lienzo que se desplaza (rueda o barrita) solo cuando no entra entera.
            import jarvis_ui_kit

            contenedor = tk.Frame(self.root, bg=PANEL, width=250)
            self._sidebar_contenedor = contenedor  # su ancho sigue al DPI del monitor (_aplicar_dpi)
            contenedor.grid(row=0, column=0, sticky="ns")
            contenedor.grid_propagate(False)
            contenedor.pack_propagate(False)
            tk.Frame(self.root, bg=BORDER, width=1).grid(row=0, column=0, sticky="nse")
            lienzo = tk.Canvas(contenedor, bg=PANEL, highlightthickness=0, bd=0)
            barra = ttk.Scrollbar(contenedor, orient="vertical", command=lienzo.yview,
                                  style="Jarvis.Vertical.TScrollbar")
            lienzo.configure(yscrollcommand=barra.set)
            lienzo.pack(side="left", fill="both", expand=True)
            sidebar = tk.Frame(lienzo, bg=PANEL)
            item = lienzo.create_window((0, 0), window=sidebar, anchor="nw")
            self._sidebar_lienzo, self._sidebar_barra, self._sidebar = lienzo, barra, sidebar

            def ajustar() -> None:
                if not lienzo.winfo_exists():
                    return
                visible, necesario = lienzo.winfo_height(), sidebar.winfo_reqheight()
                alto = max(visible, necesario)  # sobra lugar: la ayuda de abajo queda abajo
                lienzo.itemconfigure(item, width=lienzo.winfo_width(), height=alto)
                lienzo.configure(scrollregion=(0, 0, lienzo.winfo_width(), alto))
                if necesario > visible + 1:
                    if not barra.winfo_ismapped():
                        barra.pack(side="right", fill="y", before=lienzo)
                    sidebar.jarvis_scroll = lienzo  # rueda del ratón (ver _on_mousewheel)
                else:
                    if barra.winfo_ismapped():
                        barra.pack_forget()
                    lienzo.yview_moveto(0)
                    sidebar.__dict__.pop("jarvis_scroll", None)  # sin desborde, la rueda mueve el chat

            self._ajustar_sidebar = ajustar
            lienzo.bind("<Configure>", lambda _e: jarvis_ui_kit.postergar(lienzo, ajustar, 60, clave="barra"),
                        add="+")
            sidebar.bind("<Configure>", lambda _e: jarvis_ui_kit.postergar(lienzo, ajustar, 60, clave="barra"),
                         add="+")

            marca = tk.Frame(sidebar, bg=PANEL, padx=22, pady=18)
            marca.pack(fill="x")
            tk.Label(marca, text="J.A.R.V.I.S.", bg=PANEL, fg=CYAN,
                     font=("Segoe UI", 17, "bold")).pack(anchor="w")
            tk.Label(marca, text="ASISTENTE LOCAL", bg=PANEL, fg=MUTED,
                     font=("Consolas", 8)).pack(anchor="w")

            self.orb_canvas = tk.Canvas(
                sidebar, bg=PANEL, highlightthickness=0, bd=0, cursor="hand2", height=210,
            )
            self.orb_canvas.pack(fill="x", padx=12)
            self.orb_canvas.bind("<Button-1>", self._on_orb_click)
            self.orb_canvas.bind("<Configure>", self._draw_orb)
            self.orb_status = tk.Label(
                sidebar, text="PULSA EL NÚCLEO O F9 PARA HABLAR", bg=PANEL, fg=MUTED,
                font=("Consolas", 8, "bold"), wraplength=210, justify="center",
            )
            self.orb_status.pack(fill="x", padx=16, pady=(4, 14))
            # Lo que está haciendo Jarvis; los gestos se muestran entre el núcleo y esto.
            self.status = tk.Label(
                sidebar, text="●  SISTEMA LISTO", bg=PANEL, fg=CYAN, font=("Consolas", 8, "bold"),
                wraplength=210, justify="center",
            )
            self.status.pack(fill="x", padx=16, pady=(0, 12), after=self.orb_status)
            # «✋ GESTOS · ÍNDICE»: solo visible con los gestos activados (_refresh_gesture_indicator).
            self.gesture_indicator = tk.Label(sidebar, text="", bg=PANEL, fg=MUTED,
                                              font=("Consolas", 8, "bold"), wraplength=210, justify="center")
            # «🎙 MICRÓFONO EN PAUSA · 25 s»: solo mientras dura (_refresh_pause_indicator). Clic: reanudar.
            self.pause_indicator = tk.Label(sidebar, text="", bg=PANEL, fg=VIOLET, font=("Consolas", 8, "bold"),
                                            wraplength=210, justify="center", cursor="hand2")
            self.pause_indicator.bind("<Button-1>", lambda _e: (self._tool_resume_listening(),
                                                                self._refresh_pause_indicator()))
            tk.Frame(sidebar, bg=BORDER, height=1).pack(fill="x", padx=18, pady=(0, 10))

            self._nav_buttons: dict[str, tk.Button] = {}
            self._nav_textos: dict[str, str] = {}  # con su símbolo; el tema «Nébula» usa íconos de línea
            for nombre, texto in (("inicio", "⌂   INICIO"), ("chat", "▤   CHAT"), ("rutinas", "⏱   RUTINAS"),
                                  ("juegos", "🎮   JUEGOS"), ("tele", "📺   TELE"), ("claude", "✳   CLAUDE"),
                                  *BOTONES_VISTAS,
                                  ("ajustes", "⚙   AJUSTES")):
                self._nav_textos[nombre] = texto
                boton = tk.Button(
                    sidebar, text=texto, anchor="w", command=lambda n=nombre: self._show_page(n),
                    bg=PANEL, fg=MUTED, activebackground=HOVER, activeforeground=TEXT,
                    relief="flat", padx=16, pady=6, font=("Consolas", 10, "bold"), cursor="hand2",
                )
                boton.pack(fill="x", padx=12, pady=2)
                self._nav_buttons[nombre] = boton

            tk.Label(
                sidebar,
                text="F9  hablar / detener\nESC  cancelar\nX  seguir en la bandeja",
                bg=PANEL, fg=MUTED, justify="left", font=("Consolas", 8),
            ).pack(side="bottom", anchor="w", padx=22, pady=18)

        # --- DPI del monitor (2026-11-28) -------------------------------------------------------------
        # Jarvis corre con DPI por monitor: Windows no agranda su ventana. Tk convierte los puntos de las
        # fuentes con el DPI que había al arrancar; si después la ventana queda en otro monitor (o solo
        # queda la tele 4K al 300 %), los textos se veían diminutos. Cada 2 s se mira el DPI de la
        # ventana y, si cambió, se ajusta «tk scaling», se vuelven a resolver las fuentes y se escalan
        # el ancho de la barra lateral y sus textos. Un monitor al 100 % (96 DPI) queda como siempre.
        INTERVALO_DPI_MS = 2000

        def _dpi_ventana(self) -> int:
            try:
                import ctypes

                return int(ctypes.windll.user32.GetDpiForWindow(int(self.root.wm_frame(), 16))) or 96
            except Exception:
                return 96

        def _vigilar_dpi(self) -> None:
            try:
                if not self.root.winfo_exists():
                    return
                dpi = self._dpi_ventana()
                if dpi != self.__dict__.get("_dpi_aplicado"):
                    self._aplicar_dpi(dpi)
            except Exception:
                logging.exception("No se pudo ajustar la ventana al DPI del monitor.")
            self.root.after(self.INTERVALO_DPI_MS, self._vigilar_dpi)

        def _aplicar_dpi(self, dpi: int) -> None:
            anterior = self.__dict__.get("_dpi_aplicado")
            self._dpi_aplicado = dpi
            cambio = bool(anterior) and anterior != dpi
            # 2026-12-03 (fluidez, pedido del usuario): mientras todo cambia de tamaño, una tapa lisa encima;
            # se ve el resultado terminado en vez de la ventana armándose por partes (al 300 % eran ~5 s).
            tapa = self._tapar_ventana() if cambio else None
            escala = dpi / 96
            cambia_escala = abs(float(self.root.winfo_fpixels("1i")) - dpi) > 1
            if cambia_escala:
                self.root.tk.call("tk", "scaling", dpi / 72)
            if cambia_escala or anterior is not None:
                # Primera vez y Tk ya al DPI del monitor: las fuentes quedan como están (en puntos).
                self._refrescar_fuentes(dpi)
            contenedor = self.__dict__.get("_sidebar_contenedor")
            if contenedor is not None:
                contenedor.configure(width=round(250 * escala))
            for nombre in ("orb_status", "status", "gesture_indicator"):
                etiqueta = self.__dict__.get(nombre)
                if etiqueta is not None:
                    etiqueta.configure(wraplength=round(210 * escala))
            lienzo = self.__dict__.get("orb_canvas")
            if lienzo is not None:
                lienzo.configure(height=round(210 * escala))
            widget = self.__dict__.get("_games_widget")
            if widget is not None and getattr(widget, "visible", False):
                widget._ajustar_escala()
            # Las burbujas del chat guardan su ancho y el de una letra en píxeles de cuando se crearon.
            if cambio:
                factor = dpi / anterior
                for fila in self.__dict__.get("messages", self.root).winfo_children() if "messages" in self.__dict__ else ():
                    pendientes = [fila]
                    while pendientes:
                        w = pendientes.pop()
                        pendientes.extend(w.winfo_children())
                        if getattr(w, "_jarvis_ancho_px", None):
                            w._jarvis_ancho_px = round(w._jarvis_ancho_px * factor)
                            w._jarvis_px_letra = max(1, round(w._jarvis_px_letra * factor))
            self._iconos_barra()
            if cambio:
                # Solo la sección que se está viendo; las demás, al entrar en ellas (``_show_page``).
                self._rehacer_por_dpi()
            if tapa is not None:
                self.root.update_idletasks()
                self.root.after(120, tapa.destroy)
            if anterior is not None:
                logging.info("DPI de la ventana: %s → %s (fuentes y barra lateral reajustadas).", anterior, dpi)

        SECCIONES_A_REHACER = ("chat", "juegos", "rutinas", "tele")

        def _rehacer_por_dpi(self) -> None:
            """Lo que se mide en píxeles al armarse, de nuevo con la escala nueva (2026-12-03: al 300 % las
            tarjetas de juegos se desbordaban, las de rutinas quedaban angostas y el control de la tele
            chiquito). Para que el cambio sea fluido, solo se rehace ya la sección que se está viendo; las
            demás quedan anotadas y se rehacen al entrar en ellas."""
            self._paginas_por_rehacer = set(self.SECCIONES_A_REHACER)
            self._rehacer_pagina(self.__dict__.get("_current_page", ""))

        def _rehacer_pagina(self, nombre: str) -> None:
            pendientes = self.__dict__.get("_paginas_por_rehacer")
            if not pendientes or nombre not in pendientes:
                return
            pendientes.discard(nombre)
            import jarvis_ui_kit

            try:
                if nombre == "chat":
                    self._fit_chat_text()
                    # Al volver a un monitor de menos escala el chat quedaba «mirando» más allá del final
                    # (en blanco): se recalcula su área, también cuando los textos terminan de reacomodarse.
                    for espera in (60, 700, 1500):
                        self.root.after(espera, self._reacomodar_chat)
                elif nombre == "juegos":
                    lista = self.__dict__.get("games_list")
                    if lista is not None and lista.winfo_exists():
                        import jarvis_ui_juegos

                        lienzo = lista.jarvis_scroll
                        e = jarvis_ui_kit.escala(lienzo)
                        self._games_columnas = jarvis_ui_juegos.columnas_para(lienzo.winfo_width() - round(56 * e), e)
                        if self.__dict__.get("_games") is not None:
                            jarvis_ui_juegos.render(self)
                        self._reacomodar_lienzo(lienzo)
                elif nombre == "rutinas":
                    panel = self.__dict__.get("_routines_panel")
                    if panel is not None and panel.canvas.winfo_exists():
                        panel._columnas = 0
                        panel._dibujar()  # de nuevo: íconos y medidas con la escala nueva
                        self._reacomodar_lienzo(panel.canvas)
                elif nombre == "tele":
                    pagina = self.__dict__.get("_pages", {}).get("tele")
                    if pagina is not None and self.__dict__.get("_render_tv_apps") is not None:
                        for hijo in pagina.winfo_children():
                            hijo.destroy()
                        self._build_tv_page(pagina)
                        refrescar = getattr(self, "_refresh_tv_views", None)
                        if callable(refrescar):
                            refrescar()
            except Exception:
                logging.exception("No se pudo rearmar la sección %s con la escala nueva.", nombre)
                return
            dpi = self.__dict__.get("_dpi_aplicado")
            if dpi and nombre != "chat":
                self._refrescar_fuentes_internas(dpi)  # lo recién dibujado, también en píxeles

        def _tapar_ventana(self) -> tk.Frame | None:
            """Una tapa lisa sobre toda la ventana mientras cambia de escala; quien la pide la quita."""
            if self.root.state() in ("withdrawn", "iconic"):
                return None
            tapa = tk.Frame(self.root, bg=BG)
            tk.Label(tapa, text="AJUSTANDO A ESTE MONITOR…", bg=BG, fg=MUTED,
                     font=("Consolas", 10, "bold")).place(relx=0.5, rely=0.5, anchor="center")
            tapa.place(x=0, y=0, relwidth=1, relheight=1)
            tapa.lift()
            try:
                self.root.update_idletasks()  # que se vea antes del trabajo pesado
            except tk.TclError:
                pass
            return tapa

        def _reacomodar_lienzo(self, lienzo: tk.Canvas) -> None:
            """El área de desplazamiento de una página con su contenido actual (sin quedar más allá del final)."""
            if not lienzo.winfo_exists():
                return
            lienzo.update_idletasks()
            lienzo.configure(scrollregion=lienzo.bbox("all"))
            arriba, abajo = lienzo.yview()
            if abajo >= 1.0 and arriba > 0:
                lienzo.yview_moveto(1.0)

        def _reacomodar_chat(self) -> None:
            """Tras pasar por un DPI alto, el marco de los mensajes se quedaba con el alto grande (Tk no lo
            achica solo) y el chat mostraba un tramo vacío más allá del final: se lo lleva a su alto pedido,
            se recalcula el área y se baja al último mensaje."""
            lienzo = self.__dict__.get("chat_canvas")
            if lienzo is None or not lienzo.winfo_exists():
                return
            lienzo.update_idletasks()
            alto = max(1, self.messages.winfo_reqheight())
            lienzo.itemconfigure(self.messages_window, height=alto)
            lienzo.update_idletasks()
            lienzo.itemconfigure(self.messages_window, height=0)  # 0: vuelve a seguir su alto pedido
            lienzo.configure(scrollregion=(0, 0, max(1, lienzo.winfo_width()), alto))
            lienzo.yview_moveto(1.0)

        def _refrescar_fuentes(self, dpi: int) -> None:
            """Cada fuente en puntos pasa a su tamaño en píxeles para ese DPI («Segoe UI 10» a 288 DPI →
            «Segoe UI -40»). Tk guarda cada fuente resuelta con la escala de cuando se creó mientras algo
            la use (textos del lienzo, etiquetas…), así que volver a poner la misma no alcanzaba. La
            original queda en el widget (``_jarvis_fuente``) para el próximo cambio."""
            pendientes = [self.root]
            while pendientes:
                widget = pendientes.pop()
                pendientes.extend(widget.winfo_children())
                try:
                    actual = widget.cget("font")
                except tk.TclError:
                    continue
                original = widget.__dict__.get("_jarvis_fuente") or str(actual)
                try:
                    partes = list(self.root.tk.splitlist(original))
                    puntos = int(partes[1]) if len(partes) >= 2 else 0
                except (tk.TclError, ValueError):
                    continue
                if puntos <= 0:
                    continue  # fuente con nombre (TkDefaultFont) o ya en píxeles: Tk la maneja
                widget._jarvis_fuente = original
                nueva = (partes[0], -max(1, round(puntos * dpi / 72)), *partes[2:])
                try:
                    widget.configure(font=nueva)
                except tk.TclError:
                    pass
            # 2026-12-03: el texto de la sección Claude salió gigante al cambiar de monitor (las etiquetas
            # de los Text y los textos de los lienzos quedaban con la escala vieja).
            self._refrescar_fuentes_internas(dpi)
            self._refrescar_fuentes_con_nombre()

        def _refrescar_fuentes_con_nombre(self) -> None:
            """Las fuentes con nombre (``tkfont.Font``, p. ej. las de las burbujas del chat) guardan el tamaño
            en píxeles de cuando se crearon: volver a ponerles su tamaño en puntos las resuelve con la escala
            de ahora (2026-12-03: al 300 % los mensajes del chat quedaban diminutos)."""
            from tkinter import font as tkfont

            for nombre in tkfont.names(self.root):
                try:
                    fuente = tkfont.nametofont(nombre, root=self.root)
                    tamano = int(fuente.cget("size"))
                    if tamano > 0:
                        fuente.configure(size=tamano)
                except (tk.TclError, ValueError):
                    continue

        def _a_pixeles(self, original: str, dpi: int):
            """«Segoe UI 10 bold» → («Segoe UI», -40, «bold») a 288 DPI; None si no está en puntos."""
            try:
                partes = list(self.root.tk.splitlist(original))
                puntos = int(partes[1]) if len(partes) >= 2 else 0
            except (tk.TclError, ValueError):
                return None
            if puntos <= 0:
                return None
            return (partes[0], -max(1, round(puntos * dpi / 72)), *partes[2:])

        def _refrescar_fuentes_internas(self, dpi: int) -> None:
            """Lo que ``cget("font")`` no alcanza: las etiquetas de los ``Text`` (chat, sección Claude) y los
            textos dibujados en los lienzos. Los originales quedan en ``_jarvis_fuentes``."""
            pendientes = [self.root]
            while pendientes:
                widget = pendientes.pop()
                pendientes.extend(widget.winfo_children())
                if isinstance(widget, tk.Text):
                    originales = widget.__dict__.setdefault("_jarvis_fuentes", {})
                    for etiqueta in widget.tag_names():
                        try:
                            original = originales.get(etiqueta) or str(widget.tag_cget(etiqueta, "font"))
                        except tk.TclError:
                            continue
                        nueva = self._a_pixeles(original, dpi) if original else None
                        if nueva is not None:
                            originales[etiqueta] = original
                            widget.tag_configure(etiqueta, font=nueva)
                elif isinstance(widget, tk.Canvas):
                    originales = widget.__dict__.setdefault("_jarvis_fuentes", {})
                    for item in widget.find_all():
                        try:
                            if widget.type(item) != "text":
                                continue
                            original = originales.get(item) or str(widget.itemcget(item, "font"))
                        except tk.TclError:
                            continue
                        nueva = self._a_pixeles(original, dpi) if original else None
                        if nueva is not None:
                            originales[item] = original
                            widget.itemconfigure(item, font=nueva)

        def _reaplicar_escala(self) -> str:
            """«Arreglá el escalado de Jarvis» (2026-12-03): vuelve a poner todo al DPI del monitor donde
            está la ventana, aunque el vigilante crea que ya está bien (fuentes, barra, lienzos, el widget de
            juegos y las secciones dibujadas)."""
            dpi = self._dpi_ventana()
            self._dpi_aplicado = self.__dict__.get("_dpi_aplicado") or dpi  # fuerza el refresco de fuentes
            tapa = self._tapar_ventana()
            self._aplicar_dpi(dpi)
            self._rehacer_por_dpi()  # con el mismo DPI, _aplicar_dpi no lo hace
            for nombre in ("_tv_redibujar", "_claude_pintar"):
                redibujar = self.__dict__.get(nombre)
                if redibujar is not None:
                    try:
                        redibujar()
                    except Exception:
                        logging.exception("No se pudo redibujar %s al reescalar.", nombre)
            try:
                self._draw_orb()
            except Exception:
                logging.debug("No se pudo redibujar el núcleo.", exc_info=True)
            self._refresh_games_widget(reconstruir=True)
            if getattr(self, "_current_page", ""):
                self._show_page(self._current_page)
            if tapa is not None:
                self.root.update_idletasks()
                self.root.after(120, tapa.destroy)
            logging.info("Escalado de Jarvis rehecho a %s DPI.", dpi)
            return f"Listo: reajusté a Jarvis al monitor donde está (escala {round(dpi / 96 * 100)} %)."

        _PAGE_TITLES = {"inicio": "INICIO", "chat": "CHAT", "rutinas": "RUTINAS Y AUTOMATIZACIONES",
                        "juegos": "JUEGOS", "tele": "TELEVISOR", "claude": "CLAUDE CODE", "ajustes": "AJUSTES",
                        **TITULOS_VISTAS}

        def _navigate_by_voice(self, seccion: str, command: str) -> None:
            """«Jarvis rutinas», «ve a ajustes»: muestra la ventana (aunque esté en la bandeja) y
            esa sección; «comandos» abre la guía. Sin mensaje en el chat: el cambio ya se ve."""
            logging.info("Navegación por voz: %s.", seccion)
            if getattr(self, "busy", False):
                self._set_idle()
            self._show_from_tray()
            if seccion == "comandos":
                self._show_commands_help()
            else:
                self._show_page(seccion)
            self._set_status(self._PAGE_TITLES.get(seccion, "COMANDOS DE VOZ").upper(), CYAN)

        # Mientras se arrastra el borde de la ventana, el contenido queda congelado en su tamaño y se
        # reacomoda una sola vez al soltar (2026-11-24, pedido del usuario: «se va trabando»). En Windows
        # cada widget de Tk es una ventana propia: con ~200 visibles, cada píxel del arrastre costaba
        # 80–130 ms aunque Jarvis no hiciera nada (medido; una ventana vacía, 4 ms).
        DEMORA_DESCONGELAR_MS = 140

        def _al_redimensionar_raiz(self, evento) -> None:
            if evento.widget is not self.root:
                return  # la raíz recibe también los <Configure> de todos sus hijos
            tam = (evento.width, evento.height)
            anterior, self._tam_raiz = self._tam_raiz, tam
            if anterior is None or anterior == tam:
                return  # la primera vez, o solo se movió
            import jarvis_ui_kit

            contenido = self._contenido_principal
            if not self._contenido_congelado and contenido.winfo_width() > 1:
                # La celda de la grilla deja de seguir a la ventana (peso 0, tamaño fijo): el contenido no
                # cambia de tamaño, así que nada adentro se reacomoda. Sacarlo de la grilla para fijarlo
                # (place) era igual de lento: desmapea y vuelve a mapear cada widget.
                self.root.grid_columnconfigure(1, weight=0, minsize=contenido.winfo_width())
                self.root.grid_rowconfigure(0, weight=0, minsize=contenido.winfo_height())
                self._contenido_congelado = True
            jarvis_ui_kit.postergar(self.root, self._descongelar_contenido, self.DEMORA_DESCONGELAR_MS,
                                    clave="redimensionar")

        def _descongelar_contenido(self) -> None:
            if not self._contenido_congelado:
                return
            self._contenido_congelado = False
            self.root.grid_columnconfigure(1, weight=1, minsize=0)
            self.root.grid_rowconfigure(0, weight=1, minsize=0)

        def _show_page(self, nombre: str) -> None:
            if nombre not in self._pages:
                return
            # 2026-11-24 (pedido del usuario: la ventana se trababa al cambiar de tamaño): las secciones
            # ocultas se sacan de la grilla. Con tkraise seguían ocupando la celda y TODAS se reacomodaban
            # con cada píxel del arrastre (380 ms por paso medidos); la que se muestra recibe su tamaño al
            # volver.
            for otra, pagina in self._pages.items():
                if otra != nombre:
                    pagina.grid_remove()
            self._pages[nombre].grid()
            self._pages[nombre].tkraise()
            self._current_page = nombre
            cambia = getattr(self, "_current_page", "") != nombre
            self.page_title.configure(text=self._PAGE_TITLES[nombre], fg=CYAN)
            if cambia:
                self._fade_in(self.page_title)
            for clave, boton in self._nav_buttons.items():
                activo = clave == nombre
                boton.configure(bg=PANEL_LIGHT if activo else PANEL, fg=CYAN if activo else MUTED)
            self._iconos_barra()
            self._contornear(self._pages[nombre])
            if nombre == "chat":
                self.new_chat_button.pack(side="right")
                self.conversations_button.pack(side="right", padx=(0, 8))
                self.input.focus_set()
            else:
                self.new_chat_button.pack_forget()
                self.conversations_button.pack_forget()
            if nombre == "rutinas":
                self._load_routines_page()
            if nombre == "ajustes":
                self._refresh_monitor_map()
                self._refresh_search_settings()
                self._refresh_morning_brief_button()  # pudo cambiar por voz
            if nombre == "inicio":
                self._refresh_home_now()
            if nombre in ("tele", "ajustes"):
                self._refresh_tv_views()
            if nombre == "juegos" and getattr(self, "_games", None) is None:
                self._load_games_page()
            self._rehacer_pagina(nombre)  # si cambió la escala mientras no se veía (2026-12-03)
            if nombre in VISTAS:
                self._cargar_vista(nombre)

        def _build_chat_page(self, page: tk.Frame) -> None:
            content = tk.Frame(page, bg=BG, padx=28, pady=16)
            content.pack(fill="both", expand=True)
            content.grid_rowconfigure(0, weight=1)
            content.grid_columnconfigure(0, weight=1)

            self.chat_panel = tk.Frame(
                content,
                bg=PANEL,
                highlightthickness=1,
                highlightbackground=BORDER,
            )
            self.chat_panel.grid(row=0, column=0, sticky="nsew")
            self.chat_panel.grid_rowconfigure(0, weight=1)
            self.chat_panel.grid_columnconfigure(0, weight=1)

            self.chat_canvas = tk.Canvas(
                self.chat_panel,
                bg=PANEL,
                highlightthickness=0,
                bd=0,
            )
            self.chat_canvas.grid(row=0, column=0, sticky="nsew", padx=(12, 0), pady=12)
            scrollbar = ttk.Scrollbar(
                self.chat_panel,
                orient="vertical",
                command=self._scroll_chat,
                style="Jarvis.Vertical.TScrollbar",
            )
            scrollbar.grid(row=0, column=1, sticky="ns", padx=(0, 8), pady=12)
            self.chat_canvas.configure(yscrollcommand=scrollbar.set)

            self.messages = tk.Frame(self.chat_canvas, bg=PANEL)
            self.messages_window = self.chat_canvas.create_window(
                (0, 0), window=self.messages, anchor="nw"
            )
            self.messages.bind("<Configure>", self._update_scroll_region)
            self.chat_canvas.bind("<Configure>", self._resize_messages)
            self.chat_canvas.bind_all("<MouseWheel>", self._on_mousewheel)

            player = tk.Frame(
                content,
                bg=PANEL,
                padx=14,
                pady=10,
                highlightthickness=1,
                highlightbackground=BORDER,
            )
            player.grid(row=1, column=0, sticky="ew", pady=(12, 0))
            player.grid_columnconfigure(1, weight=1)
            tk.Label(
                player,
                text="AUDIO",
                bg=PANEL,
                fg=CYAN,
                font=("Consolas", 9, "bold"),
            ).grid(row=0, column=0, padx=(0, 12))
            self.player_track = tk.Label(
                player,
                text="Sin audio seleccionado",
                bg=PANEL,
                fg=MUTED,
                anchor="w",
                font=("Segoe UI", 9),
            )
            self.player_track.grid(row=0, column=1, sticky="ew")
            self.player_time = tk.Label(
                player,
                text="00:00 / 00:00",
                bg=PANEL,
                fg=MUTED,
                font=("Consolas", 8),
            )
            self.player_time.grid(row=0, column=2, padx=(10, 0))
            self.player_progress = ttk.Progressbar(
                player,
                style="Jarvis.Horizontal.TProgressbar",
                mode="determinate",
                maximum=100,
                value=0,
            )
            self.player_progress.grid(
                row=1, column=1, columnspan=2, sticky="ew", pady=(8, 0)
            )
            player_buttons = tk.Frame(player, bg=PANEL)
            player_buttons.grid(row=0, column=3, rowspan=2, padx=(14, 0))
            self.player_toggle = tk.Button(
                player_buttons,
                text="▶",
                command=self._toggle_player,
                state="disabled",
                bg=PANEL_LIGHT,
                fg=CYAN,
                activebackground=HOVER,
                activeforeground=TEXT,
                relief="flat",
                width=3,
                font=("Consolas", 10, "bold"),
                cursor="hand2",
            )
            self.player_toggle.pack(side="left", padx=(0, 6))
            self.player_stop_button = tk.Button(
                player_buttons,
                text="■",
                command=self._stop_player,
                state="disabled",
                bg=PANEL_LIGHT,
                fg=ERROR,
                activebackground=HOVER,
                activeforeground=TEXT,
                relief="flat",
                width=3,
                font=("Consolas", 10, "bold"),
                cursor="hand2",
            )
            self.player_stop_button.pack(side="left")

            composer = tk.Frame(content, bg=BG)
            composer.grid(row=2, column=0, sticky="ew", pady=(16, 0))
            composer.grid_columnconfigure(0, weight=1)
            input_panel = tk.Frame(
                composer,
                bg=PANEL,
                highlightthickness=1,
                highlightbackground=BORDER_STRONG,
                highlightcolor=BORDER_STRONG,
            )
            input_panel.grid(row=0, column=0, sticky="ew")
            input_panel.grid_columnconfigure(0, weight=1)
            self.input = tk.Text(
                input_panel,
                height=3,
                wrap="word",
                bg=PANEL,
                fg=TEXT,
                insertbackground=CYAN,
                selectbackground=CYAN_DARK,
                highlightthickness=0,
                relief="flat",
                padx=14,
                pady=12,
                font=("Segoe UI", 11),
                undo=True,
            )
            self.input.grid(row=0, column=0, sticky="nsew")
            self.input.bind("<Return>", self._on_enter)
            self.input.bind("<Shift-Return>", self._on_shift_enter)
            # Precarga el modelo de lenguaje mientras escribes (como al decir «Hey Jarvis»).
            self.input.bind("<KeyPress>", lambda _e: self._preload_llm("escribiendo"), add="+")
            actions = tk.Frame(input_panel, bg=PANEL, padx=10, pady=8)
            actions.grid(row=0, column=1, sticky="se")
            self.cancel_button = tk.Button(
                actions,
                text="✕  CANCELAR",
                command=self._cancel_current_operation,
                bg=PANEL_LIGHT,
                fg=ERROR,
                activebackground=HOVER,
                activeforeground=TEXT,
                relief="flat",
                padx=14,
                pady=10,
                font=("Consolas", 10, "bold"),
                cursor="hand2",
            )
            self.mic_button = tk.Button(
                actions,
                text="🎙  MIC",
                command=self._on_orb_click,
                bg=PANEL_LIGHT,
                fg=CYAN,
                activebackground=HOVER,
                activeforeground=TEXT,
                relief="flat",
                padx=14,
                pady=10,
                font=("Consolas", 10, "bold"),
                cursor="hand2",
            )
            self.mic_button.pack(side="left", padx=(0, 8))
            self.send_button = tk.Button(
                actions,
                text="ENVIAR  ➤",
                command=self._send_text,
                bg=CYAN_DARK,
                fg=CYAN,
                activebackground=ACCENT_ACTIVE,
                activeforeground=TEXT,
                relief="flat",
                padx=18,
                pady=10,
                font=("Consolas", 10, "bold"),
                cursor="hand2",
            )
            self.send_button.pack(side="left")
            tk.Label(
                composer,
                text="ENTER enviar  ·  SHIFT+ENTER nueva línea",
                bg=BG,
                fg=MUTED,
                font=("Consolas", 8),
            ).grid(row=1, column=0, sticky="w", pady=(8, 0))

        def _build_settings_page(self, page: tk.Frame) -> None:
            """Ajustes agrupados por tema (``jarvis_ui_ajustes``); desplazable con la rueda. Cada ajuste se
            arma dentro del marco de su grupo: ``cuerpo`` va cambiando de grupo antes de cada bloque."""
            lienzo = tk.Canvas(page, bg=BG, highlightthickness=0, bd=0)
            barra = ttk.Scrollbar(page, orient="vertical", command=lienzo.yview,
                                  style="Jarvis.Vertical.TScrollbar")
            lienzo.configure(yscrollcommand=barra.set)
            barra.pack(side="right", fill="y", padx=(0, 6), pady=8)
            lienzo.pack(side="left", fill="both", expand=True)
            cuerpo = tk.Frame(lienzo, bg=BG, padx=28, pady=18)
            ventana = lienzo.create_window((0, 0), window=cuerpo, anchor="nw")
            cuerpo.bind("<Configure>", lambda _e: lienzo.configure(scrollregion=lienzo.bbox("all")))
            lienzo.bind("<Configure>", lambda e: lienzo.itemconfigure(ventana, width=e.width))
            cuerpo.jarvis_scroll = lienzo
            lienzo.jarvis_scroll = lienzo
            import jarvis_ui_ajustes
            import jarvis_ui_kit

            grupos = jarvis_ui_ajustes.construir(self, cuerpo)
            cuerpo = grupos["pantallas"]

            # Vista de monitores: a escala y en su posición real; clic para acciones.
            mapa_marco = tk.Frame(cuerpo, bg=PANEL, padx=18, pady=14,
                                  highlightthickness=1, highlightbackground=BORDER)
            mapa_marco.pack(fill="x", pady=(0, 10))
            cabecera = tk.Frame(mapa_marco, bg=PANEL)
            cabecera.pack(fill="x")
            tk.Label(cabecera, text="Monitores", bg=PANEL, fg=TEXT,
                     font=("Segoe UI", 11, "bold")).pack(side="left")
            self._ui_button(cabecera, "⟳  ACTUALIZAR", self._refresh_monitor_map, fg=MUTED).pack(side="right")
            tk.Label(mapa_marco, text="Clic en una pantalla para desactivarla, extenderla, "
                     "hacerla principal o arreglar su escalado.", bg=PANEL, fg=MUTED,
                     font=("Segoe UI", 9)).pack(anchor="w", pady=(2, 8))
            self.monitor_canvas = tk.Canvas(mapa_marco, bg=PANEL, height=230,
                                            highlightthickness=0, bd=0)
            self.monitor_canvas.pack(fill="x")
            self.monitor_canvas.bind("<Configure>", lambda _e: self._draw_monitor_map())
            self._monitor_views: list = []

            def fila(titulo: str, descripcion: str, atributo: str, texto: str, comando) -> tk.Frame:
                marco = tk.Frame(cuerpo, bg=PANEL, padx=18, pady=14,
                                 highlightthickness=1, highlightbackground=BORDER)
                marco.pack(fill="x", pady=(0, 10))
                marco.grid_columnconfigure(0, weight=1)
                tk.Label(marco, text=titulo, bg=PANEL, fg=TEXT,
                         font=("Segoe UI", 11, "bold")).grid(row=0, column=0, sticky="w")
                detalle = tk.Label(marco, text=descripcion, bg=PANEL, fg=MUTED, justify="left",
                                   wraplength=540, font=("Segoe UI", 9))
                detalle.grid(row=1, column=0, sticky="w", pady=(2, 0))
                boton = self._ui_button(marco, texto, comando, fg=MUTED)
                boton.configure(width=30)
                boton.grid(row=0, column=1, rowspan=2, sticky="e", padx=(16, 0))
                # 2026-11-24: con los grupos al costado la columna es más angosta; el texto se ajusta
                # al ancho que queda junto al botón (con 540 fijos se cortaba a la derecha).
                marco.bind("<Configure>", lambda e, d=detalle, b=boton: e.width > 100 and jarvis_ui_kit.postergar(
                    d, lambda: d.configure(wraplength=max(200, e.width - b.winfo_reqwidth() - 70)), clave="ancho"),
                           add="+")
                setattr(self, atributo, boton)
                return marco

            cuerpo = grupos["voz"]
            self._build_voice_settings(cuerpo)
            fila("Respuestas habladas",
                 "Jarvis lee en voz alta sus respuestas. También: «silencia tu voz» / «activa tu voz».",
                 "audio_toggle_button", "AUDIO ON", self._toggle_audio_enabled)
            fila("Palabra de activación",
                 "Escucha «Hey Jarvis» en segundo plano. También: «deja de escucharme».",
                 "wakeword_button", "HEY JARVIS …", self._toggle_wakeword_button)
            fila("Escucha continua",
                 "Sin «Hey Jarvis»: con el micrófono abierto, todo lo que digas es una orden. "
                 "Silencia el micrófono para hablar con otros. Mientras Jarvis habla, solo «para» "
                 "o «Jarvis, …». También: «escúchame siempre» / «desactiva la escucha continua».",
                 "continuous_button", "ESCUCHA CONTINUA …", self._toggle_continuous_button)
            fila("Interrumpir con «Hey Jarvis»",
                 "Mientras Jarvis habla, decir «Hey Jarvis» lo calla y te escucha. Solo con la salida en "
                 "los auriculares: por los altavoces el micrófono oiría su propia voz.",
                 "interrupt_button", "✋  INTERRUMPIR …", self._toggle_interrupt)
            marco = fila("Pausar mientras otro programa graba",
                         "Mientras uno de estos programas graba del micrófono (p. ej. un audio de WhatsApp), Jarvis "
                         "no escucha y no transcribe nada. Para pausar a mano: «no me escuches 30 segundos»; "
                         "«volvé a escuchar» (por texto o con F9) la corta. También va como paso de rutina.",
                         "pausa_auto_button", "PAUSA AUTOMÁTICA …", self._toggle_pausa_auto)
            extras = tk.Frame(marco, bg=PANEL)
            extras.grid(row=2, column=0, columnspan=2, sticky="we", pady=(10, 0))
            tk.Label(extras, text="Programas (separados por comas):", bg=PANEL, fg=MUTED,
                     font=("Segoe UI", 9)).pack(side="left")
            try:
                actuales = ", ".join(self._pausa_programas())
            except TypeError:  # vistas de prueba sin VozMixin
                actuales = ""
            programas = tk.StringVar(master=extras, value=actuales)
            tk.Entry(extras, textvariable=programas, bg=PANEL_LIGHT, fg=TEXT, insertbackground=TEXT, relief="flat",
                     font=("Segoe UI", 10), width=32, highlightthickness=1, highlightbackground=BORDER).pack(
                side="left", padx=(8, 8), ipady=4)
            self._ui_button(extras, "GUARDAR", lambda: self._guardar_pausa_programas(programas.get()),
                            fg=CYAN).pack(side="left")
            self._refresh_pausa_auto_button()
            self._build_correcciones_settings(cuerpo)
            marco = fila("Solo mi voz",
                         "Jarvis reconoce tu voz y no obedece a otras personas, a la tele ni a un vídeo. "
                         "La primera vez lees 6 frases para registrarla (se guarda una huella de 256 números, "
                         "nunca el audio). Si a veces no te reconoce, baja la exigencia. F9 no se filtra.",
                         "speaker_button", "SOLO MI VOZ …", self._toggle_speaker_filter)
            extras = tk.Frame(marco, bg=PANEL)
            extras.grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 0))
            self.speaker_enroll_button = self._ui_button(extras, "🎙  REGISTRAR MI VOZ",
                                                         self._open_voice_enrollment, fg=CYAN)
            self.speaker_enroll_button.pack(side="left")
            self.speaker_strictness_button = self._ui_button(extras, "EXIGENCIA: MEDIA",
                                                             self._cycle_speaker_strictness, fg=MUTED)
            self.speaker_strictness_button.pack(side="left", padx=(8, 0))
            self._refresh_speaker_buttons()
            cuerpo = grupos["gestos"]
            marco = fila("Gestos con la mano",
                         "Índice: puntero; pellizco corto: clic; sostenido: arrastrar; abrir el pulgar en L: clic "
                         "derecho. Dos dedos arriba o abajo: "
                         "scroll. Mano abierta quieta: play/pausa; deslizarla a un costado: atrás/adelante. Pulgar "
                         "arriba/abajo: confirma o cancela lo que Jarvis pregunta (o sube/baja el volumen). Puño: "
                         "suelta todo. Las imágenes no se guardan; en modo juego la cámara se cierra. También: "
                         "«activa los gestos», «puntero en el monitor 2».",
                         "gestures_button", "GESTOS …", self._toggle_gestures_button)
            extras = tk.Frame(marco, bg=PANEL)
            extras.grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 0))
            self._ui_button(extras, "📷  VER CÁMARA", self._open_gesture_preview, fg=CYAN).pack(side="left")
            self.gesture_hand_button = self._ui_button(extras, "✋  MANO …", self._cycle_gesture_hand, fg=MUTED)
            self.gesture_hand_button.pack(side="left", padx=(8, 0))
            self.gesture_monitor_button = self._ui_button(extras, "🖱  PUNTERO …", self._cycle_gesture_monitor,
                                                          fg=MUTED)
            self.gesture_monitor_button.pack(side="left", padx=(8, 0))
            self.gesture_scroll_button = self._ui_button(extras, "↕  SCROLL …", self._toggle_gesture_scroll_direction,
                                                         fg=MUTED)
            self.gesture_scroll_button.pack(side="left", padx=(8, 0))
            # Sensibilidad del puntero: barra 1–10, se aplica mientras se arrastra [2026-11-17].
            barra = tk.Frame(marco, bg=PANEL)
            barra.grid(row=3, column=0, columnspan=2, sticky="we", pady=(10, 0))
            tk.Label(barra, text="🎯  SENSIBILIDAD DEL PUNTERO", bg=PANEL, fg=MUTED,
                     font=("Segoe UI", 9, "bold")).pack(side="left")
            tk.Label(barra, text="menos", bg=PANEL, fg=MUTED, font=("Segoe UI", 9)).pack(side="left", padx=(12, 4))
            self.gesture_sensitivity_scale = tk.Scale(
                barra, from_=jarvis_gestos.SENSIBILIDAD_MINIMA, to=jarvis_gestos.SENSIBILIDAD_MAXIMA,
                orient="horizontal", resolution=1, length=220, showvalue=True, bg=PANEL, fg=TEXT,
                troughcolor=BORDER, activebackground=CYAN, highlightthickness=0, bd=0, sliderrelief="flat",
                font=("Segoe UI", 9), command=self._set_gesture_sensitivity)
            self.gesture_sensitivity_scale.set(self._gesture_sensitivity() or jarvis_gestos.SENSIBILIDAD_POR_DEFECTO)
            self.gesture_sensitivity_scale.pack(side="left")
            tk.Label(barra, text="más", bg=PANEL, fg=MUTED, font=("Segoe UI", 9)).pack(side="left", padx=(4, 0))
            # Fase 5: gestos propios (🤘 🤙 👌 ✌) → rutina, frase o atajo de teclado.
            propios = tk.Frame(cuerpo, bg=PANEL, padx=18, pady=14, highlightthickness=1, highlightbackground=BORDER)
            propios.pack(fill="x", pady=(0, 10))
            tk.Label(propios, text="Gestos propios", bg=PANEL, fg=TEXT,
                     font=("Segoe UI", 11, "bold")).pack(anchor="w")
            tk.Label(propios, text="Sostené el gesto 0,6 s frente a la cámara (el indicador se llena) y Jarvis hace "
                     "lo que elijas: una rutina, una frase o un atajo de teclado. ✌ es con los dedos en V y la "
                     "mano quieta (moviéndola, sigue siendo scroll). No se disparan mientras usás el puntero.",
                     bg=PANEL, fg=MUTED, wraplength=540, justify="left", font=("Segoe UI", 9)).pack(anchor="w",
                                                                                            pady=(2, 8))
            self.custom_gesture_labels = {}
            for gesto in jarvis_gestos.PROPIOS:
                renglon = tk.Frame(propios, bg=PANEL)
                renglon.pack(fill="x", pady=2)
                tk.Label(renglon, text=f"{jarvis_gestos.EMOJIS[gesto]}  {jarvis_gestos.NOMBRES[gesto].capitalize()}",
                         bg=PANEL, fg=TEXT, width=14, anchor="w", font=("Segoe UI Emoji", 10)).pack(side="left")
                etiqueta = tk.Label(renglon, text="", bg=PANEL, fg=MUTED, anchor="w", font=("Segoe UI", 9))
                etiqueta.pack(side="left", fill="x", expand=True)
                self.custom_gesture_labels[gesto] = etiqueta
                self._ui_button(renglon, "ASIGNAR", lambda g=gesto: self._assign_custom_gesture(g),
                                fg=CYAN).pack(side="right")
            # Fase 6: gestos enseñados por el usuario (filas que se rehacen al enseñar o borrar uno).
            tk.Label(propios, text="Tus gestos enseñados:", bg=PANEL, fg=MUTED,
                     font=("Consolas", 8, "bold")).pack(anchor="w", pady=(10, 2))
            self.learned_gestures_frame = tk.Frame(propios, bg=PANEL)
            self.learned_gestures_frame.pack(fill="x")
            self._ui_button(propios, "✋  ENSEÑAR UN GESTO", self._teach_gesture, fg=CYAN).pack(anchor="w",
                                                                                              pady=(6, 0))
            self._refresh_learned_gestures()
            tk.Label(propios, text="Últimos gestos:", bg=PANEL, fg=MUTED,
                     font=("Consolas", 8, "bold")).pack(anchor="w", pady=(10, 2))
            self.gesture_history_label = tk.Label(propios, text="", bg=PANEL, fg=MUTED, justify="left",
                                                  anchor="w", font=("Consolas", 9))
            self.gesture_history_label.pack(anchor="w")
            self._refresh_custom_gestures()
            cuerpo = grupos["inicio"]
            fila("Iniciar con Windows",
                 "Al encender la PC, Jarvis arranca oculto en la bandeja. "
                 "También: «desactiva el inicio con Windows».",
                 "autostart_button", "⏻  INICIO CON WINDOWS …", self._toggle_autostart_button)
            cuerpo = grupos["pantallas"]
            fila("Arreglar la barra de tareas sola",
                 "Si tras cambiar monitores la barra de tareas de la TV queda fuera de su sitio, "
                 "Jarvis baja y sube su escala automáticamente (igual que «arregla el escalado»).",
                 "taskbar_button", "▭  ARREGLO AUTOMÁTICO …", self._toggle_taskbar_button)
            cuerpo = grupos["conexiones"]
            self._build_mobile_settings(cuerpo)
            self._build_search_settings(cuerpo)
            cuerpo = grupos["apariencia"]
            fila("Aviso flotante",
                 "Con Jarvis en la bandeja, una burbuja en la esquina muestra lo que entendió y la "
                 "respuesta, y las confirmaciones con SÍ / NO, sin quitarte el foco.",
                 "floating_button", "▤  AVISO FLOTANTE …", self._toggle_floating)
            cuerpo = grupos["juego"]
            fila("Mantener el undervolt de la GPU",
                 "Cada minuto comprueba que la GPU tenga aplicado tu perfil de Adrenalin (undervolt.xml en "
                 "Documentos) y lo reaplica si se perdió tras un reinicio o un pantallazo. Si se pierde 3 veces "
                 "en una hora deja de hacerlo y te avisa.",
                 "gpu_profile_button", "⚡  UNDERVOLT …", self._toggle_gpu_profile)
            self._build_game_mode_settings(cuerpo)
            cuerpo = grupos["conexiones"]
            self._build_tv_settings(cuerpo)
            cuerpo = grupos["inicio"]
            fila("Resumen de la mañana",
                 "La primera vez que usas la PC por la mañana, Jarvis te dice el clima, tus avisos y rutinas "
                 "de hoy y cómo está el equipo. Se pide cuando quieras con «buenos días».",
                 "morning_brief_button", "☀  RESUMEN …", self._toggle_morning_brief)
            cuerpo = grupos["apariencia"]
            fila("Animaciones",
                 "Los mensajes, tarjetas y secciones aparecen con un fundido corto.",
                 "animations_button", "✦  ANIMACIONES …", self._toggle_animations)

            marco = tk.Frame(cuerpo, bg=PANEL, padx=18, pady=14,
                             highlightthickness=1, highlightbackground=BORDER)
            marco.pack(fill="x", pady=(0, 10), before=cuerpo.winfo_children()[0])  # el tema, primero
            marco.grid_columnconfigure(0, weight=1)
            tk.Label(marco, text="Tema", bg=PANEL, fg=TEXT,
                     font=("Segoe UI", 11, "bold")).grid(row=0, column=0, sticky="w")
            tk.Label(marco, text="Colores de Jarvis. También: «cambia al tema rojo», «pon el modo claro».",
                     bg=PANEL, fg=MUTED, justify="left", wraplength=300,
                     font=("Segoe UI", 9)).grid(row=1, column=0, sticky="w", pady=(2, 0))
            botones = tk.Frame(marco, bg=PANEL)
            botones.grid(row=0, column=1, rowspan=2, sticky="e", padx=(16, 0))
            self._theme_buttons: dict[str, tk.Button] = {}
            for nombre, etiqueta in (("cian", "CIAN"), ("mark", "MARK"), ("claro", "CLARO"), ("nebula", "NÉBULA")):
                boton = self._ui_button(botones, etiqueta, lambda n=nombre: self._set_theme(n), fg=MUTED)
                boton.configure(width=9)
                boton.pack(side="left", padx=(6, 0))
                self._theme_buttons[nombre] = boton
            self._refresh_theme_buttons()

            self.settings_info = tk.Label(
                self._ajustes_pie, text="", bg=BG, fg=MUTED, justify="left", anchor="w",
                font=("Consolas", 8),
            )
            self.settings_info.pack(fill="x", pady=(14, 0))
            jarvis_ui_ajustes.ajustar_textos(self)
            jarvis_ui_ajustes.mostrar(self, jarvis_ui_ajustes.POR_DEFECTO)
            jarvis_ui_ajustes.filtrar(self, "")


        def _draw_monitor_map(self) -> None:
            lienzo = getattr(self, "monitor_canvas", None)
            if lienzo is None or not lienzo.winfo_exists():
                return
            import jarvis_monitor_view as vista_mod

            lienzo.delete("all")
            ancho, alto = lienzo.winfo_width(), lienzo.winfo_height()
            if ancho < 60:
                return
            if not self._monitor_views:
                lienzo.create_text(ancho / 2, alto / 2, text="Sin datos de monitores todavía.",
                                   fill=MUTED, font=("Segoe UI", 10))
                return
            cajas = vista_mod.distribuir(self._monitor_views, ancho, alto)
            for v in self._monitor_views:
                if v.numero not in cajas:
                    continue
                x0, y0, x1, y1 = cajas[v.numero]
                etiqueta = f"mon_{v.numero}"
                lienzo.create_rectangle(
                    x0, y0, x1, y1, tags=(etiqueta, "monitor"),
                    fill=PANEL_LIGHT if v.activa else PANEL,
                    outline=CYAN if v.principal else (BORDER_STRONG if v.activa else MUTED),
                    width=2 if v.principal else 1, dash=() if v.activa else (4, 3),
                    activeoutline=CYAN, activewidth=2,
                )
                cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
                grande = min(28, max(12, (y1 - y0) / 3))
                lienzo.create_text(cx, cy - grande * 0.55, text=str(v.numero), tags=(etiqueta,),
                                   fill=CYAN if v.activa else MUTED, font=("Segoe UI", int(grande), "bold"))
                lienzo.create_text(cx, cy + grande * 0.35, text=v.nombre, tags=(etiqueta,),
                                   fill=TEXT if v.activa else MUTED, width=max(40, x1 - x0 - 8),
                                   font=("Segoe UI", 8, "bold"))
                detalle = vista_mod.describir(v, compacto=(x1 - x0) < 190)
                lienzo.create_text(cx, cy + grande * 0.35 + 14, text=detalle, tags=(etiqueta,),
                                   fill=MUTED, font=("Consolas", 7), width=max(40, x1 - x0 - 8),
                                   justify="center")
                lienzo.tag_bind(etiqueta, "<Button-1>", lambda e, vv=v: self._monitor_menu(vv, e))
                lienzo.tag_bind(etiqueta, "<Enter>", lambda _e: lienzo.configure(cursor="hand2"))
                lienzo.tag_bind(etiqueta, "<Leave>", lambda _e: lienzo.configure(cursor=""))

        def _monitor_menu(self, vista, event) -> None:
            import jarvis_monitor_view as vista_mod

            menu = tk.Menu(self.root, tearoff=0, bg=PANEL_LIGHT, fg=TEXT, activebackground=HOVER,
                           activeforeground=CYAN, bd=0, font=("Segoe UI", 10))
            menu.add_command(label=f"Monitor {vista.numero} · {vista.nombre}", state="disabled")
            menu.add_separator()
            for texto, herramienta, argumentos in vista_mod.acciones(vista):
                menu.add_command(
                    label=texto,
                    command=lambda h=herramienta, a=argumentos, t=texto: self._run_monitor_action(h, a, t),
                )
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()

        # --- Panel de inicio ------------------------------------------------------

        def _home_card(self, parent: tk.Misc, titulo: str) -> tk.Frame:
            marco = tk.Frame(parent, bg=PANEL, padx=18, pady=14, highlightthickness=1, highlightbackground=BORDER)
            tk.Label(marco, text=titulo, bg=PANEL, fg=MUTED, font=("Consolas", 9, "bold")).pack(anchor="w")
            cuerpo = tk.Frame(marco, bg=PANEL)
            cuerpo.pack(fill="both", expand=True, pady=(8, 0))
            marco.jarvis_cuerpo = cuerpo
            return marco

        # --- Juegos que reconoce Jarvis --------------------------------------------------------

        def _build_games_page(self, page: tk.Frame) -> None:
            """Juegos en tarjetas con portada (2026-11-23): ``jarvis_ui_juegos.construir``."""
            import jarvis_ui_juegos

            jarvis_ui_juegos.construir(self, page)

        def _load_games_page(self, forzar: bool = False) -> None:
            """Busca los juegos en otro hilo (un disco dormido puede tardar en responder).

            2026-11-23: si todavía no hay lista, se muestra al instante la guardada
            (``jarvis_system.juegos_guardados``) y después la revisada, solo si cambió.
            ``forzar`` (⟳ ACTUALIZAR) vuelve a recorrer todas las carpetas, sin caché."""
            import logging
            import threading

            import jarvis_system

            anteriores = getattr(self, "_games", None)
            if anteriores is None and not forzar:
                try:
                    anteriores = jarvis_system.juegos_guardados()
                except Exception:
                    logging.exception("No se pudo leer la lista de juegos guardada.")
                    anteriores = None
                if anteriores:
                    self.events.put(("games_list", anteriores))
            if not anteriores:
                self.games_summary.configure(text="Buscando juegos…")

            def huella(juegos) -> list:
                return [(j.nombre, str(j.carpeta), str(j.ejecutable), j.problema) for j in juegos or []]

            def buscar() -> None:
                try:
                    juegos = jarvis_system.listar_juegos(usar_cache=not forzar)
                except Exception:
                    logging.exception("No se pudieron listar los juegos.")
                    juegos = []
                if forzar or not anteriores or huella(juegos) != huella(anteriores):
                    self.events.put(("games_list", juegos))

            threading.Thread(target=buscar, name="JarvisJuegosLista", daemon=True).start()

        def _render_games(self, juegos=None) -> None:
            import jarvis_ui_juegos

            jarvis_ui_juegos.render(self, juegos)

        def _portada_juego_lista(self, nombre: str) -> None:
            import jarvis_ui_juegos

            jarvis_ui_juegos.portada_lista(self, nombre)

        def _play_game(self, nombre: str) -> None:
            if self.busy:
                self._set_status("ESPERA A QUE TERMINE LA ACCIÓN ACTUAL", ERROR)
                return
            self._start_direct_tool_action("launch_game", {"name": nombre}, f"abre {nombre}")

        def _build_home_page(self, page: tk.Frame) -> None:
            import jarvis_dashboard

            lienzo = tk.Canvas(page, bg=BG, highlightthickness=0, bd=0)
            lienzo.pack(fill="both", expand=True)
            cuerpo = tk.Frame(lienzo, bg=BG, padx=28, pady=18)
            ventana = lienzo.create_window((0, 0), window=cuerpo, anchor="nw")
            cuerpo.bind("<Configure>", lambda _e: lienzo.configure(scrollregion=lienzo.bbox("all")))
            lienzo.bind("<Configure>", lambda e: lienzo.itemconfigure(ventana, width=e.width))
            cuerpo.jarvis_scroll = lienzo
            cuerpo.grid_columnconfigure((0, 1), weight=1, uniform="inicio")
            self._home_layout = None  # «ancho» o «angosto»: se reacomoda al cambiar el tamaño

            # Encabezado: hora, fecha, saludo, clima y accesos rápidos.
            hero = tk.Frame(cuerpo, bg=PANEL, padx=22, pady=18, highlightthickness=1, highlightbackground=BORDER)
            hero.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 12))
            hero.grid_columnconfigure(1, weight=1)
            izquierda = tk.Frame(hero, bg=PANEL)
            izquierda.grid(row=0, column=0, sticky="nw")
            self.home_greet = tk.Label(izquierda, text="", bg=PANEL, fg=MUTED, font=("Segoe UI", 11))
            self.home_greet.pack(anchor="w")
            self.home_clock = tk.Label(izquierda, text="--:--", bg=PANEL, fg=CYAN, font=("Segoe UI", 40, "bold"))
            self.home_clock.pack(anchor="w")
            self.home_date = tk.Label(izquierda, text="", bg=PANEL, fg=TEXT, font=("Segoe UI", 12))
            self.home_date.pack(anchor="w")
            derecha = tk.Frame(hero, bg=PANEL)
            derecha.grid(row=0, column=1, sticky="nsew", padx=(28, 0))
            self._home_hero = (izquierda, derecha)
            tk.Label(derecha, text="CLIMA", bg=PANEL, fg=MUTED, font=("Consolas", 9, "bold")).pack(anchor="w")
            self.home_weather = tk.Label(derecha, text="Consultando…", bg=PANEL, fg=TEXT, font=("Segoe UI", 10),
                                         justify="left", anchor="w", wraplength=300)
            self.home_weather.pack(anchor="w", fill="x", pady=(4, 10))
            accesos = tk.Frame(derecha, bg=PANEL)
            accesos.pack(anchor="w")
            for texto, comando in (("🎙  HABLAR", self._on_orb_click), ("🧹  LIBERAR ESPACIO",
                                   lambda: self._start_cleanup("Panel de inicio: liberar espacio", None)),
                                   ("▣  MODO COMPACTO", self._enter_compact_mode)):
                self._ui_button(accesos, texto, comando).pack(side="left", padx=(0, 8))

            # Salud del equipo.
            salud = self._home_card(cuerpo, "SALUD DEL EQUIPO")
            salud.grid(row=1, column=0, sticky="nsew", padx=(0, 6), pady=(0, 12))
            self._home_bars = {}
            for clave, nombre in (("gpu", "GPU"), ("gpu_hot", "GPU punto caliente"), ("gpu_load", "Carga GPU"),
                                  ("gpu_mem", "Memoria GPU"), ("cpu", "CPU"), ("cpu_load", "Carga CPU"), ("ram", "Memoria RAM")):
                self._home_bars[clave] = self._home_bar_row(salud.jarvis_cuerpo, nombre)
            # Una barra por disco instalado; se rehacen si cambian (p. ej. al conectar uno).
            self._home_disks = tk.Frame(salud.jarvis_cuerpo, bg=PANEL)
            self._home_disks.pack(fill="x")
            self._home_disk_keys: list[str] | None = None
            self.home_health_note = tk.Label(salud.jarvis_cuerpo, text="", bg=PANEL, fg=MUTED,
                                             font=("Segoe UI", 8), justify="left", wraplength=260)
            self.home_health_note.pack(anchor="w", fill="x", pady=(6, 0))

            proximo = self._home_card(cuerpo, "PRÓXIMO")
            proximo.grid(row=1, column=1, sticky="nsew", padx=(6, 0), pady=(0, 12))
            self.home_upcoming = tk.Label(proximo.jarvis_cuerpo, text="…", bg=PANEL, fg=TEXT, font=("Segoe UI", 10),
                                          justify="left", anchor="nw", wraplength=260)
            self.home_upcoming.pack(anchor="w", fill="x")

            sonando = self._home_card(cuerpo, "SONANDO AHORA · AURICULARES")
            sonando.grid(row=2, column=0, sticky="nsew", padx=(0, 6))
            self.home_media = tk.Label(sonando.jarvis_cuerpo, text="…", bg=PANEL, fg=TEXT, font=("Segoe UI", 10),
                                       justify="left", anchor="w", wraplength=260)
            self.home_media.pack(anchor="w", fill="x")
            self.home_battery = tk.Label(sonando.jarvis_cuerpo, text="", bg=PANEL, fg=MUTED, font=("Segoe UI", 10),
                                         anchor="w")
            self.home_battery.pack(anchor="w", pady=(8, 0))

            servicios = self._home_card(cuerpo, "SERVICIOS")
            servicios.grid(row=2, column=1, sticky="nsew", padx=(6, 0))
            self.home_services = tk.Label(servicios.jarvis_cuerpo, text="…", bg=PANEL, fg=TEXT,
                                          font=("Consolas", 9), justify="left", anchor="w")
            self.home_services.pack(anchor="w", fill="x")
            self._home_cards = (salud, proximo, sonando, servicios)
            # Los textos se cortan al ancho real de su tarjeta (antes, a un ancho fijo que no entraba).
            for etiqueta in (self.home_weather, self.home_upcoming, self.home_media, self.home_health_note):
                etiqueta.bind("<Configure>", lambda e, l=etiqueta: l.configure(wraplength=max(120, e.width - 4)))
            cuerpo.bind("<Configure>", lambda e: self._layout_home(e.width), add="+")
            self._saludo = jarvis_dashboard.saludo
            self._tick_home_clock()

        HOME_ANCHO_DOS_COLUMNAS = 760  # px de la página: menos que eso, una tarjeta debajo de la otra

        def _layout_home(self, ancho: int) -> None:
            """Dos columnas de tarjetas (y el clima al lado de la hora) si entran; si no, una sola."""
            modo = "ancho" if ancho >= self.HOME_ANCHO_DOS_COLUMNAS else "angosto"
            if modo == self._home_layout:
                return
            self._home_layout = modo
            salud, proximo, sonando, servicios = self._home_cards
            _izquierda, derecha = self._home_hero
            if modo == "ancho":
                derecha.grid_configure(row=0, column=1, padx=(28, 0), pady=0)
                for tarjeta, (fila, columna) in zip(self._home_cards, ((1, 0), (1, 1), (2, 0), (2, 1))):
                    tarjeta.grid_configure(row=fila, column=columna, columnspan=1,
                                           padx=(0, 6) if columna == 0 else (6, 0))
            else:
                derecha.grid_configure(row=1, column=0, padx=0, pady=(14, 0))
                for fila, tarjeta in enumerate(self._home_cards, start=1):
                    tarjeta.grid_configure(row=fila, column=0, columnspan=2, padx=0)
            for tarjeta in self._home_cards:
                tarjeta.grid_configure(pady=(0, 12))

        def _tick_home_clock(self) -> None:
            from datetime import datetime

            reloj = getattr(self, "home_clock", None)
            if reloj is None or not reloj.winfo_exists():
                return
            ahora = datetime.now()
            dias = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
            meses = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
                     "septiembre", "octubre", "noviembre", "diciembre")
            reloj.configure(text=ahora.strftime("%H:%M"))
            self.home_date.configure(text=f"{dias[ahora.weekday()].capitalize()} {ahora.day} de "
                                          f"{meses[ahora.month - 1]} de {ahora.year}")
            self.home_greet.configure(text=self._saludo(ahora.hour))
            reloj.after(1000, self._tick_home_clock)

        def _home_bar_row(self, padre: tk.Frame, nombre: str) -> tuple:
            """Nombre a la izquierda y valor a la derecha; debajo, la barra a todo el ancho (así el
            valor se ve aunque la ventana sea angosta)."""
            fila = tk.Frame(padre, bg=PANEL)
            fila.pack(fill="x", pady=(2, 5))
            arriba = tk.Frame(fila, bg=PANEL)
            arriba.pack(fill="x")
            tk.Label(arriba, text=nombre, bg=PANEL, fg=TEXT, font=("Segoe UI", 9), anchor="w").pack(side="left")
            valor = tk.Label(arriba, text="…", bg=PANEL, fg=MUTED, font=("Consolas", 9), anchor="e")
            valor.pack(side="right")
            barra = tk.Canvas(fila, height=6, bg=PANEL_LIGHT, highlightthickness=0, bd=0)
            barra.pack(fill="x", pady=(3, 0))
            barra.jarvis_barra = (None, CYAN)
            barra.bind("<Configure>", lambda _e: self._draw_home_bar(barra))
            return barra, valor

        def _draw_home_bar(self, barra: tk.Canvas) -> None:
            fraccion, color = barra.jarvis_barra
            barra.delete("all")
            if fraccion is not None:
                ancho = max(0.0, min(1.0, fraccion)) * max(1, barra.winfo_width())
                barra.create_rectangle(0, 0, ancho, 6, fill=color, outline="")

        def _render_home_disks(self, discos) -> None:
            claves = [d.unidad for d in discos]
            if claves != self._home_disk_keys:
                for fila in self._home_disks.winfo_children():
                    fila.destroy()
                for clave in [c for c in self._home_bars if c.startswith("disco:")]:
                    del self._home_bars[clave]
                for disco in discos:
                    self._home_bars["disco:" + disco.unidad] = self._home_bar_row(self._home_disks,
                                                                                  "Disco " + disco.titulo)
                self._home_disk_keys = claves
            for disco in discos:
                pct = disco.usado_pct
                self._set_home_bar("disco:" + disco.unidad, pct / 100,
                                   f"{pct:.0f} % · {disco.libre / 1024**3:.0f} GB libres de "
                                   f"{disco.total / 1024**3:.0f}", alerta=pct >= 90)

        def _set_home_bar(self, clave: str, fraccion: float | None, texto: str, alerta: bool = False) -> None:
            barra, valor = self._home_bars[clave]
            barra.jarvis_barra = (fraccion, ERROR if alerta else CYAN)
            self._draw_home_bar(barra)
            valor.configure(text=texto, fg=ERROR if alerta else (TEXT if fraccion is not None else MUTED))

        def _render_home(self, datos) -> None:
            import jarvis_hardware as hw

            if not hasattr(self, "home_weather") or not self.home_weather.winfo_exists():
                return
            self.home_weather.configure(text=datos.clima or "Sin datos del clima (¿sin internet o sin ciudad? "
                                                            "Dime «mi ciudad es …»).")
            s = datos.salud

            def temp(clave, valor, limite):
                if valor is None:
                    self._set_home_bar(clave, None, "sin dato")
                else:
                    self._set_home_bar(clave, valor / 110, f"{valor:.0f} °C", alerta=valor >= limite)

            temp("gpu", s.gpu, hw.LIMITE_GPU)
            temp("gpu_hot", s.gpu_punto_caliente, hw.LIMITE_GPU_PUNTO_CALIENTE)
            temp("cpu", s.cpu, hw.LIMITE_CPU)
            for clave, valor in (("gpu_load", s.gpu_carga), ("cpu_load", s.cpu_carga)):
                if valor is None:
                    self._set_home_bar(clave, None, "sin dato")
                else:
                    self._set_home_bar(clave, valor / 100, f"{valor:.0f} %")
            vram = hw.vram_pct(s)
            if vram is None:
                self._set_home_bar("gpu_mem", None, "sin dato")
            else:
                self._set_home_bar("gpu_mem", vram / 100, f"{vram:.0f} % · {s.gpu_mem_usada / 1024:.1f}/"
                                   f"{s.gpu_mem_total / 1024:.0f} GB", alerta=vram >= 95)
            self._set_home_bar("ram", datos.ram_pct / 100, f"{datos.ram_pct:.0f} % · {datos.ram_texto}",
                               alerta=datos.ram_pct >= 90)
            self._render_home_disks(datos.discos)
            nota = []
            if s.cpu is None and s.cpu_nombre:
                nota.append("La temperatura de la CPU necesita el driver PawnIO (pawnio.eu).")
            if hw.sensores.error:
                nota.append("Sensores no disponibles: " + hw.sensores.error)
            self.home_health_note.configure(text="\n".join(nota))
            lineas = []
            if datos.recordatorios:
                lineas += ["⏰  " + r for r in datos.recordatorios]
            if datos.rutinas:
                lineas += ["⏱  " + r for r in datos.rutinas]
            self.home_upcoming.configure(text="\n".join(lineas) or "Nada programado. Prueba «recuérdame en 20 "
                                                                   "minutos…» o crea una rutina.")
            self.home_media.configure(text=datos.sonando or "No suena nada.")
            if datos.auriculares is None:
                self.home_battery.configure(text="🎧  G533: no detectado")
            elif not datos.auriculares:
                self.home_battery.configure(text="🎧  G533: apagado")
            else:
                carga = f"{datos.bateria} %" if datos.bateria is not None else "sin dato"
                self.home_battery.configure(text=f"🎧  G533: batería {carga}",
                                            fg=ERROR if datos.bateria is not None and datos.bateria <= 15 else MUTED)
            modelos = ", ".join(datos.modelos_cargados) if datos.modelos_cargados else "ninguno cargado"
            voz = getattr(self, "_voice_services_ready", None)
            self.home_services.configure(text=(
                f"Ollama     {'en línea' if datos.ollama_ok else 'sin conexión'}\n"
                f"Modelos    {modelos}\n"
                f"Voz        {'lista' if voz else ('iniciando…' if voz is None else 'sin conexión')}\n"
                f"Sensores   {'LibreHardwareMonitor' if not hw.sensores.error else 'no disponibles'}"
            ))

        def _build_claude_page(self, page: tk.Frame) -> None:
            """Claude Code a través de Jarvis (2026-12-02), en ``jarvis_ui_claude.construir``."""
            import jarvis_ui_claude

            jarvis_ui_claude.construir(self, page)

        def _build_tv_page(self, page: tk.Frame) -> None:
            """Control remoto de la tele (Google TV). 2026-12-02: igual a la pestaña Tele del celular, en
            ``jarvis_ui_tele.construir``."""
            import jarvis_ui_tele

            jarvis_ui_tele.construir(self, page)

        def _paint_tv_status(self, nombre: str, corto: str, detalle: str, tono: str) -> None:
            """Estado de la página 📺 TELE (la llama ``_refresh_tv_views``)."""
            if getattr(self, "tv_page_name", None) is None:
                return
            pintar = self.__dict__.get("_tv_pintar_estado")
            if pintar is not None:  # 2026-12-02: la página igual a la del celular
                pintar(nombre, corto, detalle, tono)
                return
            fondo, color = {"on": (CYAN_DARK, CYAN), "error": (PANEL_LIGHT, ERROR)}.get(tono, (PANEL_LIGHT, MUTED))
            self.tv_page_name.configure(text=nombre)
            self.tv_page_pill.configure(text=corto.upper(), bg=fondo, fg=color)
            self.tv_page_detail.configure(text=detalle or " ")

        def _build_tv_settings(self, cuerpo: tk.Frame) -> None:
            """Tarjeta «Televisor»: buscar la tele en la red, vincularla con su código y olvidarla."""
            marco = tk.Frame(cuerpo, bg=PANEL, padx=18, pady=14, highlightthickness=1, highlightbackground=BORDER)
            marco.pack(fill="x", pady=(0, 10))
            tk.Label(marco, text="Televisor", bg=PANEL, fg=TEXT, font=("Segoe UI", 11, "bold")).pack(anchor="w")
            self.tv_settings_status = tk.Label(marco, text="", bg=PANEL, fg=MUTED, font=("Segoe UI", 9),
                                               wraplength=640, justify="left")
            self.tv_settings_status.pack(anchor="w", pady=(2, 2))
            self.tv_settings_hint = tk.Label(marco, text="Google TV / Android TV en la misma red. Se vincula una "
                                             "vez con el código que muestra la tele.", bg=PANEL, fg=MUTED,
                                             font=("Segoe UI", 9), wraplength=640, justify="left")
            self.tv_settings_hint.pack(anchor="w", pady=(0, 8))
            botones = tk.Frame(marco, bg=PANEL)
            botones.pack(anchor="w")
            self._ui_button(botones, "🔎  BUSCAR", self._tv_search, fg=MUTED).pack(side="left")
            self._ui_button(botones, "🔗  VINCULAR", self._tv_pair_start).pack(side="left", padx=(8, 0))
            self.tv_code_entry = tk.Entry(botones, width=10, bg=PANEL_LIGHT, fg=TEXT, insertbackground=CYAN,
                                          relief="flat", font=("Consolas", 12), highlightthickness=1,
                                          highlightbackground=BORDER, highlightcolor=CYAN)
            self.tv_code_entry.pack(side="left", padx=(16, 0), ipady=4)
            self._ui_button(botones, "CONFIRMAR", self._tv_pair_finish).pack(side="left", padx=(8, 0))
            self._ui_button(botones, "OLVIDAR", self._tv_forget, fg=MUTED).pack(side="left", padx=(16, 0))

        def _build_game_mode_settings(self, cuerpo: tk.Frame) -> None:
            """Modo juego: silencio de Jarvis y programas que se cierran mientras juegas."""
            marco = tk.Frame(cuerpo, bg=PANEL, padx=18, pady=14,
                             highlightthickness=1, highlightbackground=BORDER)
            marco.pack(fill="x", pady=(0, 10))
            marco.grid_columnconfigure(0, weight=1)
            tk.Label(marco, text="Modo juego", bg=PANEL, fg=TEXT,
                     font=("Segoe UI", 11, "bold")).grid(row=0, column=0, sticky="w")
            tk.Label(marco, text="Al abrir un juego, Jarvis libera la memoria de la tarjeta (la recupera al "
                     "cerrarlo). Con el silencio activado, los avisos no urgentes solo quedan en el chat y "
                     "te los resume al terminar; las alarmas y los de temperatura suenan igual.",
                     bg=PANEL, fg=MUTED, justify="left", wraplength=540,
                     font=("Segoe UI", 9)).grid(row=1, column=0, sticky="w", pady=(2, 0))
            self.game_quiet_button = self._ui_button(marco, "🔕  SILENCIO AL JUGAR …", self._toggle_game_quiet,
                                                     fg=MUTED)
            self.game_quiet_button.configure(width=30)
            self.game_quiet_button.grid(row=0, column=1, rowspan=2, sticky="e", padx=(16, 0))
            tk.Label(marco, text="Programas que se cierran al jugar y se vuelven a abrir al terminar "
                     "(separados por comas, p. ej. «Discord, Brave»). Primero se cierran como con la X; "
                     "si a los 5 s siguen abiertos, a la fuerza.",
                     bg=PANEL, fg=MUTED, justify="left", wraplength=540,
                     font=("Segoe UI", 9)).grid(row=2, column=0, columnspan=2, sticky="w", pady=(12, 4))
            fila = tk.Frame(marco, bg=PANEL)
            fila.grid(row=3, column=0, columnspan=2, sticky="ew")
            self.game_close_entry = tk.Entry(fila, bg=PANEL_LIGHT, fg=TEXT, insertbackground=CYAN, relief="flat",
                                             font=("Segoe UI", 10), highlightthickness=1,
                                             highlightbackground=BORDER, highlightcolor=CYAN)
            self.game_close_entry.pack(side="left", fill="x", expand=True, ipady=5)
            self._ui_button(fila, "GUARDAR", self._save_game_close_list).pack(side="left", padx=(8, 0))
            self._refresh_game_mode_settings()

        def _build_mobile_settings(self, cuerpo: tk.Frame) -> None:
            marco = tk.Frame(cuerpo, bg=PANEL, padx=18, pady=14, highlightthickness=1, highlightbackground=BORDER)
            marco.pack(fill="x", pady=(0, 10))
            marco.grid_columnconfigure(0, weight=1)
            tk.Label(marco, text="App del celular", bg=PANEL, fg=TEXT,
                     font=("Segoe UI", 11, "bold")).grid(row=0, column=0, sticky="w")
            tk.Label(marco, text="Chatea, da órdenes y mira las pantallas de esta PC desde la app de Android, en casa o fuera. "
                     "Solo funciona por Tailscale (red privada y cifrada entre tus dispositivos) y con "
                     "celulares que hayas vinculado con un código.", bg=PANEL, fg=MUTED, justify="left",
                     wraplength=540, font=("Segoe UI", 9)).grid(row=1, column=0, sticky="w", pady=(2, 0))
            botones = tk.Frame(marco, bg=PANEL)
            botones.grid(row=0, column=1, rowspan=2, sticky="e", padx=(16, 0))
            self.mobile_button = self._ui_button(botones, "▯  CELULAR …", self._toggle_mobile, fg=MUTED)
            self.mobile_button.configure(width=30)
            self.mobile_button.pack(anchor="e")
            fila_botones = tk.Frame(botones, bg=PANEL)
            fila_botones.pack(anchor="e", pady=(6, 0))
            self.mobile_pair_button = self._ui_button(fila_botones, "VINCULAR CELULAR", self._pair_mobile)
            self.mobile_pair_button.pack(side="left")
            self._ui_button(fila_botones, "DESVINCULAR", self._unpair_mobile, fg=MUTED).pack(side="left", padx=(6, 0))
            self.mobile_screen_button = self._ui_button(botones, "▣  VER PANTALLA …", self._toggle_mobile_screen,
                                                        fg=MUTED)
            self.mobile_screen_button.configure(width=30)
            self.mobile_screen_button.pack(anchor="e", pady=(6, 0))
            self.mobile_control_button = self._ui_button(botones, "🖱  CONTROL DESDE EL CELULAR …",
                                                         self._toggle_mobile_control, fg=MUTED)
            self.mobile_control_button.configure(width=30)
            self.mobile_control_button.pack(anchor="e", pady=(6, 0))
            self.mobile_info = tk.Label(marco, text="", bg=PANEL, fg=MUTED, justify="left", anchor="w",
                                        font=("Consolas", 9))
            self.mobile_info.grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 0))
            self.mobile_code = tk.Label(marco, text="", bg=PANEL, fg=CYAN, justify="left", anchor="w",
                                        font=("Consolas", 16, "bold"))
            self.mobile_code.grid(row=3, column=0, columnspan=2, sticky="w")

        def _build_search_settings(self, cuerpo: tk.Frame) -> None:
            marco = tk.Frame(cuerpo, bg=PANEL, padx=18, pady=14, highlightthickness=1, highlightbackground=BORDER)
            marco.pack(fill="x", pady=(0, 10))
            tk.Label(marco, text="Búsqueda en internet", bg=PANEL, fg=TEXT,
                     font=("Segoe UI", 11, "bold")).pack(anchor="w")
            tk.Label(marco, text="Cuando le preguntas algo reciente o que no conoce, Jarvis busca en internet "
                     "y responde citando las fuentes. Solo sale a internet el texto buscado. Usa Tavily "
                     "(clave TAVILY_API_KEY en el .env junto a Jarvis.exe) y DuckDuckGo de respaldo.",
                     bg=PANEL, fg=MUTED, justify="left", wraplength=560,
                     font=("Segoe UI", 9)).pack(anchor="w", pady=(2, 0))
            self.search_info = tk.Label(marco, text="", bg=PANEL, fg=MUTED, justify="left", anchor="w",
                                        font=("Consolas", 9))
            self.search_info.pack(anchor="w", pady=(8, 0))
            self._refresh_search_settings()

        def _refresh_search_settings(self) -> None:
            etiqueta = getattr(self, "search_info", None)
            if etiqueta is None:
                return
            import logging

            import jarvis_core as core
            from plugins import busqueda

            try:
                texto = busqueda.resumen_uso(core.obtener_preferencia, busqueda.leer_clave())
            except Exception:  # la BD ocupada no debe romper Ajustes
                logging.exception("No se pudo leer el uso de la búsqueda en internet.")
                texto = "No pude leer el uso de este mes."
            etiqueta.configure(text=texto)

        ALTO_LISTA_CORRECCIONES = 220  # px; unas 6 palabras a la vista

        def _build_correcciones_settings(self, cuerpo: tk.Frame) -> None:
            """Palabras mal entendidas que Jarvis aprendió con «¿Quisiste decir…?» (2026-11-24)."""
            marco = tk.Frame(cuerpo, bg=PANEL, padx=18, pady=14, highlightthickness=1, highlightbackground=BORDER)
            marco.pack(fill="x", pady=(0, 10))
            titulo = tk.Label(marco, text="Palabras corregidas", bg=PANEL, fg=TEXT, font=("Segoe UI", 11, "bold"))
            titulo.pack(anchor="w")
            tk.Label(marco, text="Cuando no entiende una orden pero una palabra parecida la arregla, Jarvis te "
                     "pregunta «¿Quisiste decir…?». Lo que confirmás queda acá y se corrige solo. ✕ lo olvida.",
                     bg=PANEL, fg=MUTED, font=("Segoe UI", 9), justify="left", wraplength=560).pack(anchor="w",
                                                                                              pady=(2, 8))
            # Recuadro de alto máximo con su propio scroll (2026-11-24, pedido del usuario: la lista va a crecer).
            caja = tk.Frame(marco, bg=PANEL)
            caja.pack(fill="x")
            lienzo = tk.Canvas(caja, bg=PANEL, highlightthickness=0, bd=0, height=40)
            barra = ttk.Scrollbar(caja, orient="vertical", command=lienzo.yview, style="Jarvis.Vertical.TScrollbar")
            lienzo.configure(yscrollcommand=barra.set)
            lienzo.pack(side="left", fill="x", expand=True)
            lista = tk.Frame(lienzo, bg=PANEL)
            ventana = lienzo.create_window((0, 0), window=lista, anchor="nw")
            lienzo.bind("<Configure>", lambda e: lienzo.itemconfigure(ventana, width=e.width))

            def ajustar_alto(_evento=None) -> None:
                """Hasta ``ALTO_LISTA_CORRECCIONES`` crece con la lista; de ahí en más, scroll."""
                alto = lista.winfo_reqheight()
                lienzo.configure(scrollregion=(0, 0, 0, alto), height=min(max(alto, 20), self.ALTO_LISTA_CORRECCIONES))
                if alto > self.ALTO_LISTA_CORRECCIONES:
                    barra.pack(side="right", fill="y", padx=(6, 0))
                    lista.jarvis_scroll = lienzo  # la rueda mueve esta lista (no la página)
                else:
                    barra.pack_forget()
                    lista.__dict__.pop("jarvis_scroll", None)  # corta: la rueda sigue moviendo la página
                    lienzo.yview_moveto(0)

            lista.bind("<Configure>", ajustar_alto, add="+")
            self._correcciones_lista, self._correcciones_lienzo = lista, lienzo

            def dibujar() -> None:
                if not lista.winfo_exists():
                    return
                for hijo in lista.winfo_children():
                    hijo.destroy()
                aprendidas = self.__dict__.get("_correcciones_aprendidas") or {}
                titulo.configure(text=f"Palabras corregidas ({len(aprendidas)})" if aprendidas else
                                 "Palabras corregidas")
                if not aprendidas:
                    tk.Label(lista, text="Todavía ninguna.", bg=PANEL, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w")
                    return
                for escuchada, correcta in sorted(aprendidas.items()):
                    fila = tk.Frame(lista, bg=PANEL_LIGHT, padx=10, pady=4)
                    fila.pack(fill="x", pady=(0, 4))
                    tk.Label(fila, text=f"«{escuchada}»  →  «{correcta}»", bg=PANEL_LIGHT, fg=TEXT,
                             font=("Segoe UI", 10), anchor="w").pack(side="left", fill="x", expand=True)
                    tk.Button(fila, text="✕", command=lambda e=escuchada: olvidar(e), bg=PANEL_LIGHT, fg=MUTED,
                              activebackground=HOVER, activeforeground=TEXT, relief="flat", bd=0, padx=8,
                              cursor="hand2").pack(side="right")

            def olvidar(escuchada: str) -> None:
                import jarvis_core as core
                import jarvis_correcciones

                try:
                    self._correcciones_aprendidas = jarvis_correcciones.olvidar(
                        core.obtener_preferencia, core.guardar_preferencia, escuchada)
                except Exception:
                    logging.exception("No se pudo olvidar la palabra corregida.")
                dibujar()

            self._dibujar_correcciones = dibujar
            dibujar()

        def _build_voice_settings(self, cuerpo: tk.Frame) -> None:
            import jarvis_voices

            marco = tk.Frame(cuerpo, bg=PANEL, padx=18, pady=14, highlightthickness=1, highlightbackground=BORDER)
            marco.pack(fill="x", pady=(0, 10))
            tk.Label(marco, text="Voz de Jarvis", bg=PANEL, fg=TEXT,
                     font=("Segoe UI", 11, "bold")).pack(anchor="w")
            tk.Label(marco, text="Elige con qué voz te responde. ▶ dice una frase de prueba. "
                     "También: «cambia tu voz a la argentina», «usa la voz de Daniela».",
                     bg=PANEL, fg=MUTED, font=("Segoe UI", 9), justify="left", wraplength=620).pack(anchor="w", pady=(2, 8))
            self._voice_buttons: dict[str, tk.Button] = {}
            for voz in jarvis_voices.VOCES:
                fila = tk.Frame(marco, bg=PANEL)
                fila.pack(fill="x", pady=2)
                instalada = jarvis_voices.instalada(voz)
                boton = self._ui_button(fila, voz.nombre.upper(), lambda c=voz.clave: self._set_voice(c), fg=MUTED)
                boton.configure(width=20, anchor="w", state="normal" if instalada else "disabled")
                boton.pack(side="left")
                self._voice_buttons[voz.clave] = boton
                probar = self._ui_button(fila, "▶", lambda c=voz.clave: self._test_voice(c), fg=CYAN)
                probar.configure(state="normal" if instalada else "disabled")
                probar.pack(side="left", padx=(6, 0))
                tk.Label(fila, text=voz.descripcion + ("" if instalada else " · no instalada"), bg=PANEL,
                         fg=MUTED, font=("Segoe UI", 9)).pack(side="left", padx=(12, 0))
            self._refresh_voice_buttons()

        def _refresh_voice_buttons(self) -> None:
            actual = getattr(self, "_voice_key", None)
            for clave, boton in getattr(self, "_voice_buttons", {}).items():
                boton.configure(bg=CYAN_DARK if clave == actual else PANEL_LIGHT,
                                fg=CYAN if clave == actual else MUTED)

        def _refresh_theme_buttons(self) -> None:
            actual = jarvis_theme.tema_actual()
            for nombre, boton in getattr(self, "_theme_buttons", {}).items():
                boton.configure(
                    bg=CYAN_DARK if nombre == actual else PANEL_LIGHT,
                    fg=CYAN if nombre == actual else MUTED,
                )

        # --- Estilo propio de un tema (íconos, botones, núcleo) [2026-11-23] -------------
        # «Nébula» cambia más que los colores (jarvis_theme.ESTILOS). Todo se aplica y se deshace
        # aquí, así volver a «Cian», «Mark» o «Claro» deja la interfaz exactamente como antes.

        def _texto_mic(self) -> str:
            return "  MIC" if jarvis_theme.estilo("iconos") else "🎙  MIC"

        def _iconos(self):
            cache = self.__dict__.get("_iconos_cache")
            if cache is None:
                import jarvis_iconos

                cache = self._iconos_cache = jarvis_iconos.Iconos(self.root)
            return cache

        def _tam_icono(self, base: int = 18) -> int:
            """Los íconos son imágenes en píxeles: se agrandan con el DPI de la ventana (2026-12-03: al 300 %
            quedaban diminutos)."""
            return max(base, round(base * (self.__dict__.get("_dpi_aplicado") or 96) / 96))

        def _iconos_barra(self) -> None:
            """Íconos de línea (o los símbolos de texto) en la barra lateral, MIC y ENVIAR."""
            con_iconos = bool(jarvis_theme.estilo("iconos"))
            actual = getattr(self, "_current_page", None)
            for clave, boton in getattr(self, "_nav_buttons", {}).items():
                texto = self._nav_textos.get(clave, boton.cget("text"))
                try:
                    if con_iconos:
                        color = CYAN if clave == actual else MUTED
                        boton.configure(text="  " + texto.split(None, 1)[-1], compound="left",
                                        image=self._iconos().foto(clave, color, self._tam_icono()))
                    else:
                        boton.configure(text=texto, image="", compound="none")
                except Exception:
                    logging.exception("No se pudo poner el ícono de %s.", clave)
            mic, enviar = getattr(self, "mic_button", None), getattr(self, "send_button", None)
            try:
                if mic is not None:
                    mic.configure(image=self._iconos().foto("mic", CYAN, self._tam_icono()) if con_iconos else "",
                                  compound="left" if con_iconos else "none")
                    if mic.cget("text") in ("🎙  MIC", "  MIC"):
                        mic.configure(text=self._texto_mic())
                if enviar is not None:
                    enviar.configure(text="ENVIAR  " if con_iconos else "ENVIAR  ➤",
                                     image=self._iconos().foto("enviar", CYAN, self._tam_icono()) if con_iconos else "",
                                     compound="right" if con_iconos else "none")
            except Exception:
                logging.exception("No se pudieron poner los íconos de MIC y ENVIAR.")

        def _contornear(self, raiz: tk.Misc | None = None) -> None:
            """Con «Nébula», los botones usan la letra del tema (Bahnschrift, técnica y angulosa, de
            Windows); con los demás, vuelven a la que tenían. 2026-11-23: se probó un borde fino
            (highlightthickness), pero en Windows Tk no lo dibuja en los botones."""
            from tkinter import font as tkfont

            raiz = raiz if raiz is not None else self.root
            familia = jarvis_theme.estilo("fuente_botones")
            pendientes = [raiz]
            while pendientes:
                widget = pendientes.pop()
                try:
                    pendientes.extend(widget.winfo_children())
                except tk.TclError:
                    continue
                if not isinstance(widget, tk.Button):
                    continue
                try:
                    original = getattr(widget, "_jarvis_fuente", None)
                    if familia:
                        if original is None:
                            original = widget._jarvis_fuente = widget.cget("font")
                        tamano = abs(int(tkfont.Font(root=widget, font=original).actual("size")))
                        widget.configure(font=(familia, tamano))  # más grande cortaba AJUSTES abajo
                    elif original is not None:
                        widget.configure(font=original)
                        del widget._jarvis_fuente
                except (tk.TclError, AttributeError, ValueError):
                    continue

        def _aplicar_estilo_tema(self) -> None:
            """Después de cambiar de tema (y al arrancar): íconos, letra de los botones y núcleo."""
            self._iconos_barra()
            self._contornear(self.root)
            self._draw_orb()

        def _show_chat_window(self) -> None:
            if self._closing:
                return
            self.root.deiconify()
            self.root.lift()
            self._show_page("chat")

        def _hide_chat_window(self) -> None:
            self._hide_to_tray()

        def _on_orb_click(self, _event=None) -> str:
            self._orb_pulse_started = time.perf_counter()
            self._toggle_recording()
            return "break"

        def _animate_orb(self) -> None:
            if not self.root.winfo_exists():
                return
            self._orb_phase = (self._orb_phase + (5 if self._orb_mode == "listening" else 1.2)) % 360
            self._draw_orb()
            self.root.after(40, self._animate_orb)

        def _draw_orb(self, _event=None) -> None:
            for lienzo in (getattr(self, "orb_canvas", None), getattr(self, "compact_canvas", None)):
                try:
                    if lienzo is not None and lienzo.winfo_exists() and lienzo.winfo_ismapped():
                        self._draw_orb_on(lienzo)
                except tk.TclError:
                    continue

        def _draw_orb_on(self, canvas: tk.Canvas) -> None:
            width = canvas.winfo_width()
            height = canvas.winfo_height()
            if width < 40 or height < 40:
                return

            canvas.delete("orb")
            center_x = width / 2
            center_y = height / 2
            base_radius = min(width, height) * 0.43
            active = self._orb_mode == "listening"
            processing = self._orb_mode == "processing"
            glow = CYAN if active else VIOLET if processing else ORB_IDLE
            bright = ORB_BRIGHT if active else ORB_BRIGHT_ALT if processing else CYAN

            pulse = 0.0
            if self._orb_pulse_started:
                elapsed = time.perf_counter() - self._orb_pulse_started
                if elapsed < 0.5:
                    pulse = math.sin(elapsed * math.pi * 2) * (1 - elapsed / 0.5)
                else:
                    self._orb_pulse_started = 0.0
            breathe = 0.018 * math.sin(math.radians(self._orb_phase * 2))
            scale = 1 + pulse * 0.09 + (breathe if active else breathe * 0.25)
            radius = base_radius * scale

            for inset, color, line_width in (
                (0, ORB_RING_A, 1),
                (0.055, ORB_RING_B, 1),
                (0.22, ORB_RING_C, 1),
                (0.38, ORB_RING_D, 1),
            ):
                ring_radius = radius * (1 - inset)
                canvas.create_oval(
                    center_x - ring_radius,
                    center_y - ring_radius,
                    center_x + ring_radius,
                    center_y + ring_radius,
                    outline=color,
                    width=line_width,
                    tags="orb",
                )

            for index in range(72):
                angle = math.radians(index * 5 + self._orb_phase * (0.22 if active else 0.04))
                outer = radius * (0.93 if index % 6 else 0.96)
                inner = radius * (0.88 if index % 6 else 0.84)
                color = glow if active and index % 3 == 0 else ORB_TICK
                canvas.create_line(
                    center_x + math.cos(angle) * inner,
                    center_y + math.sin(angle) * inner,
                    center_x + math.cos(angle) * outer,
                    center_y + math.sin(angle) * outer,
                    fill=color,
                    width=2 if index % 6 == 0 else 1,
                    tags="orb",
                )

            rings = (
                (0.78, 64, 34, 1, CYAN),
                (0.68, 42, 24, -1, ORB_ARC_B),
                (0.56, 76, 44, 1, VIOLET if processing else ORB_ARC_C),
            )
            for ring_index, (ratio, extent, gap, direction, color) in enumerate(rings):
                ring_radius = radius * ratio
                rotation = self._orb_phase * direction * (1 + ring_index * 0.35)
                for segment in range(4):
                    start = rotation + segment * (extent + gap)
                    canvas.create_arc(
                        center_x - ring_radius,
                        center_y - ring_radius,
                        center_x + ring_radius,
                        center_y + ring_radius,
                        start=start,
                        extent=extent,
                        style=tk.ARC,
                        outline=color if active or processing else ORB_ARC_IDLE,
                        width=3 if ring_index == 0 else 2,
                        tags="orb",
                    )

            core_radius = radius * 0.43
            if jarvis_theme.estilo("nucleo") == "hexagonal":
                # «Nébula»: núcleo hexagonal con un hexágono interior que gira despacio y un punto
                # magenta en el centro (diseño del lienzo «Tema futurista de Jarvis»).
                def hexagono(r: float, giro: float) -> list[float]:
                    puntos: list[float] = []
                    for k in range(6):
                        angulo = math.radians(-90 + 60 * k + giro)
                        puntos += [center_x + math.cos(angulo) * r, center_y + math.sin(angulo) * r]
                    return puntos

                canvas.create_polygon(hexagono(core_radius * 1.08, 0), fill=ORB_CORE, outline=ORB_CORE_LINE,
                                      width=2, tags="orb")
                canvas.create_polygon(hexagono(core_radius * 0.82, self._orb_phase * (0.6 if active else 0.1)),
                                      fill="", outline=glow, width=2, tags="orb")
                punto = core_radius * 0.09
                canvas.create_oval(center_x - punto, center_y + core_radius * 0.55 - punto,
                                   center_x + punto, center_y + core_radius * 0.55 + punto,
                                   fill=VIOLET, outline="", tags="orb")
            else:
                canvas.create_oval(
                    center_x - core_radius,
                    center_y - core_radius,
                    center_x + core_radius,
                    center_y + core_radius,
                    fill=ORB_CORE,
                    outline=glow,
                    width=2,
                    tags="orb",
                )
                canvas.create_oval(
                    center_x - core_radius * 0.83,
                    center_y - core_radius * 0.83,
                    center_x + core_radius * 0.83,
                    center_y + core_radius * 0.83,
                    outline=ORB_CORE_LINE,
                    width=1,
                    tags="orb",
                )
            center_label = "J.A.R.V.I.S."
            action_label = "TOCA PARA DETENER" if active else "TOCA PARA HABLAR"
            # Orbe compacto de la barra lateral: solo el nombre (el estado va debajo).
            compacto = radius < 130
            canvas.create_text(
                center_x,
                center_y if compacto else center_y - core_radius * 0.2,
                text=center_label,
                fill=TEXT,
                font=("Segoe UI", 8 if compacto else max(12, int(radius * 0.075)), "bold"),
                tags="orb",
            )
            if compacto:
                return
            canvas.create_text(
                center_x,
                center_y + core_radius * 0.34,
                text=action_label,
                fill=bright,
                font=("Consolas", max(7, int(radius * 0.028)), "bold"),
                tags="orb",
            )

        def _update_orb_mode(self) -> None:
            if self.recorder is not None:
                self._orb_mode = "listening"
                self.orb_status.configure(
                    text="ESCUCHANDO  ·  PULSA EL NÚCLEO O F9 PARA DETENER",
                    fg=CYAN,
                )
            elif self.busy:
                self._orb_mode = "processing"
                self.orb_status.configure(text="PROCESANDO SOLICITUD", fg=VIOLET)
            else:
                self._orb_mode = "idle"
                self.orb_status.configure(
                    text="PULSA EL NÚCLEO O F9 PARA HABLAR",
                    fg=MUTED,
                )
            estado_compacto = getattr(self, "compact_status", None)
            if estado_compacto is not None and estado_compacto.winfo_exists():
                estado_compacto.configure(
                    text={"listening": "TE ESCUCHO…", "processing": "PROCESANDO…"}.get(self._orb_mode, "LISTO"),
                    fg={"listening": CYAN, "processing": VIOLET}.get(self._orb_mode, MUTED),
                )
            if self._orb_mode != getattr(self, "_floating_mode", "idle"):
                self._floating_mode = self._orb_mode
                movil = getattr(self, "mobile", None)
                if movil is not None and movil.activo():
                    movil.estado(self._orb_mode)
                if self._floating_active():
                    self.floating.estado(
                        {"listening": "TE ESCUCHO…", "processing": "PROCESANDO…"}.get(self._orb_mode, "")
                    )
            self._draw_orb()

        # --- Aviso flotante -------------------------------------------------------

        def _floating_active(self) -> bool:
            """El aviso se usa cuando la ventana principal no está a la vista."""
            aviso = getattr(self, "floating", None)
            if aviso is None or not getattr(self, "_floating_enabled", True):
                return False
            try:
                return self.root.state() in ("withdrawn", "iconic")
            except tk.TclError:
                return False

        # --- App del celular (jarvis_mobile) ---------------------------------------

        def _notify_mobile(self, role: str, text: str, aviso: str | None = None) -> None:
            movil = getattr(self, "mobile", None)
            if movil is None or not movil.activo():
                return
            if role != "user":
                import jarvis_markdown

                text = jarvis_markdown.texto_plano(text)
            movil.mensaje(role, text, aviso)

        def _notify_mobile_live(self, text: str | None) -> None:
            """Respuesta en vivo para el celular; ``None`` = se descartó."""
            movil = getattr(self, "mobile", None)
            if movil is None or not movil.activo():
                return
            if text is None:
                movil.fin_en_vivo()
                return
            import jarvis_markdown

            movil.en_vivo(jarvis_markdown.texto_plano(text).strip())

        def _mobile_question(self, texto, si, no, aprobar_cb, rechazar_cb, imagen=None,
                             alto_riesgo: bool = False) -> str | None:
            """Publica una confirmación para responderla desde el celular. Devuelve su id."""
            movil = getattr(self, "mobile", None)
            if movil is None or not movil.activo():
                return None
            import io
            import secrets

            datos = None
            if imagen is not None:
                try:
                    copia = imagen.convert("RGB")
                    copia.thumbnail((1280, 1280))
                    memoria = io.BytesIO()
                    copia.save(memoria, "JPEG", quality=80)
                    datos = memoria.getvalue()
                except Exception:
                    datos = None
            qid = "q" + secrets.token_hex(4)
            self._mobile_callbacks = {qid: (aprobar_cb, rechazar_cb)}
            movil.pregunta(qid, texto, si, no, datos, alto_riesgo=alto_riesgo)
            return qid

        def _notify_floating(self, role: str, text: str) -> None:
            if not self._floating_active() or getattr(self, "_floating_muted", False) is True:
                return
            if role == "user":
                self.floating.usuario(text)
            else:
                import jarvis_markdown

                self.floating.respuesta(jarvis_markdown.texto_plano(text))

        def _update_scroll_region(self, event) -> None:
            self.chat_canvas.configure(scrollregion=event.widget.master.bbox("all"))
            self._fit_chat_text(ultimas=3)  # lo recién agregado (tarjetas, burbujas)
            if jarvis_theme.estilo("fuente_botones"):
                for fila in self.messages.winfo_children()[-3:]:
                    self._contornear(fila)
            if self._chat_following:
                self.chat_canvas.after_idle(self._scroll_chat_to_bottom)

        def _resize_messages(self, event) -> None:
            self.chat_canvas.itemconfigure(self.messages_window, width=event.width)
            if event.width != getattr(self, "_chat_fit_width", None):
                import jarvis_ui_kit

                self._chat_fit_width = event.width
                # Al terminar el arrastre, no con cada píxel (recorre todos los mensajes).
                jarvis_ui_kit.postergar(self.chat_canvas, self._fit_chat_text, clave="ajuste_chat")

        # Lo que ocupan los márgenes de la fila, la tarjeta o la burbuja y alguna sangría.
        _MARGEN_CHAT = 120

        def _fit_chat_text(self, ultimas: int | None = None) -> None:
            """Ningún texto del chat pasa del ancho visible. Las tarjetas y burbujas usan anchos fijos
            (620-680 px) que con la ventana angosta se cortaban por los dos lados; cada una guarda su
            máximo y se achica (o vuelve a crecer) con el chat."""
            try:
                ancho = self.chat_canvas.winfo_width()
            except tk.TclError:
                return
            if ancho <= 1:
                return
            limite = max(200, ancho - self._MARGEN_CHAT)
            filas = self.messages.winfo_children()
            pendientes = list(filas[-ultimas:] if ultimas else filas)
            while pendientes:
                widget = pendientes.pop()
                pendientes.extend(widget.winfo_children())
                clase = widget.winfo_class()
                try:
                    if clase == "Label":
                        maximo = getattr(widget, "_jarvis_wrap", None)
                        if maximo is None:
                            maximo = int(float(str(widget.cget("wraplength")) or 0))
                            widget._jarvis_wrap = maximo
                        if maximo > 0 and int(float(str(widget.cget("wraplength")))) != min(maximo, limite):
                            widget.configure(wraplength=min(maximo, limite))
                    elif clase == "Text" and getattr(widget, "_jarvis_ancho_px", None):
                        columnas = max(2, -(-min(widget._jarvis_ancho_px, limite) // widget._jarvis_px_letra))
                        if int(widget.cget("width")) != columnas:
                            widget.configure(width=columnas)
                except (tk.TclError, ValueError):
                    continue

        def _on_mousewheel(self, event) -> None:
            units = int(-event.delta / 120)
            if units == 0 and event.delta:
                units = -1 if event.delta > 0 else 1
            widget = event.widget
            while widget is not None and widget is not self.chat_panel:
                # Secciones incrustadas (rutinas, formulario) marcan su lienzo así.
                lienzo = getattr(widget, "jarvis_scroll", None)
                if lienzo is not None:
                    lienzo.yview_scroll(units, "units")
                    return "break"
                widget = getattr(widget, "master", None)
            if widget is None or not self.chat_canvas.winfo_exists():
                return

            self.chat_canvas.yview_scroll(units, "units")
            self._update_chat_following()
            return "break"

        def _scroll_chat(self, *args: str) -> None:
            self.chat_canvas.yview(*args)
            self._update_chat_following()

        DISTANCIA_SEGUIR_PX = 40

        def _update_chat_following(self) -> None:
            """Sigue el final solo si estás a menos de ~40 px de él. Antes era «≥ 99 %» y en un chat
            largo ese 1 % eran cientos de píxeles: al subir con la rueda mientras Jarvis escribía,
            la respuesta en vivo te volvía a bajar (2026-11-20)."""
            arriba, abajo = self.chat_canvas.yview()
            try:
                region = [float(v) for v in str(self.chat_canvas.cget("scrollregion")).split()]
                total = region[3] - region[1] if len(region) == 4 else 0.0
            except (tk.TclError, ValueError):
                total = 0.0
            if total <= 0:
                self._chat_following = abajo >= 0.99
                return
            self._chat_following = (1.0 - abajo) * total <= self.DISTANCIA_SEGUIR_PX

        def _scroll_chat_to_bottom(self) -> None:
            if self._chat_following and self.chat_canvas.winfo_exists():
                self.chat_canvas.yview_moveto(1.0)

        def _add_message(
            self,
            role: str,
            text: str,
            audio_path: str | None = None,
            aviso: str | None = None,
            momento=None,
        ) -> None:
            """``aviso`` ("alarm"/"info"): recordatorio o alerta; el celular lo notifica.
            ``momento``: hora del mensaje (los del historial); por defecto, ahora."""
            import jarvis_cards

            should_follow = self._chat_following
            is_user = role == "user"
            if is_user and momento is None:
                import jarvis_core

                # El turno se guarda al terminar la respuesta: así queda con la hora de ahora.
                jarvis_core.marcar_mensaje_usuario(getattr(self, "conversation_id", ""), text)
            row = tk.Frame(self.messages, bg=PANEL)
            row.pack(fill="x", padx=14, pady=8)

            bubble = tk.Frame(
                row,
                bg=CYAN_DARK if is_user else PANEL_LIGHT,
                padx=14,
                pady=10,
            )
            bubble.pack(side="right" if is_user else "left", anchor="e" if is_user else "w")

            self._bubble_header(bubble, "TÚ" if is_user else "JARVIS",
                                CYAN_DARK if is_user else PANEL_LIGHT, CYAN if is_user else VIOLET,
                                jarvis_cards.hora_mensaje(momento))
            if is_user:
                tk.Label(
                    bubble,
                    text=text,
                    bg=CYAN_DARK,
                    fg=TEXT,
                    justify="left",
                    anchor="w",
                    wraplength=650,
                    font=("Segoe UI", 11),
                ).pack(anchor="w")
            else:
                self._rich_text(bubble, text, PANEL_LIGHT).pack(anchor="w")

            if audio_path:
                tk.Button(
                    bubble,
                    text="▶  REPRODUCIR EN JARVIS",
                    command=lambda path=audio_path: self._play_audio(path),
                    bg=PANEL,
                    fg=CYAN,
                    activebackground=HOVER,
                    activeforeground=TEXT,
                    relief="flat",
                    padx=10,
                    pady=6,
                    font=("Consolas", 8, "bold"),
                    cursor="hand2",
                ).pack(anchor="w", pady=(8, 0))

            self._fade_in(row)
            self._notify_floating(role, text)
            self._notify_mobile(role, text, aviso)
            if should_follow:
                self.chat_canvas.after_idle(self._scroll_chat_to_bottom)

        def _bubble_header(self, bubble: tk.Frame, quien: str, bg: str, fg: str, hora: str) -> tk.Frame:
            """«TÚ   12/11 14:22» encima del texto de una burbuja."""
            cabecera = tk.Frame(bubble, bg=bg)
            cabecera.pack(anchor="w", fill="x", pady=(0, 5))
            tk.Label(cabecera, text=quien, bg=bg, fg=fg, font=("Consolas", 8, "bold")).pack(side="left")
            tk.Label(cabecera, text=hora, bg=bg, fg=MUTED, font=("Consolas", 8)).pack(side="left", padx=(10, 0))
            return cabecera

        # --- Animaciones suaves --------------------------------------------------

        _ANIM_PASOS = 6
        _ANIM_MS = 25  # 6 × 25 ms ≈ 150 ms: se nota sin hacer esperar

        def _animations_enabled(self) -> bool:
            return getattr(self, "_animations", True)

        def _fade_in(self, raiz: tk.Misc) -> None:
            """El texto aparece fundiéndose desde el color de su fondo."""
            if not self._animations_enabled():
                return
            objetivos = []
            pendientes = [raiz]
            while pendientes:
                w = pendientes.pop()
                pendientes.extend(w.winfo_children())
                if isinstance(w, (tk.Label, tk.Text)):
                    try:
                        fg, bg = str(w.cget("foreground")), str(w.cget("background"))
                    except tk.TclError:
                        continue
                    if fg.startswith("#") and bg.startswith("#") and len(fg) == len(bg) == 7:
                        objetivos.append((w, bg, fg))
            if not objetivos:
                return

            tema = jarvis_theme.tema_actual()

            def paso(n: int) -> None:
                t = n / self._ANIM_PASOS
                for w, bg, fg in objetivos:
                    # Si cambiaron el tema a mitad del fundido, se termina con el color nuevo.
                    bg, fg = jarvis_theme.traducir(bg, tema), jarvis_theme.traducir(fg, tema)
                    try:
                        if w.winfo_exists():
                            w.configure(foreground=fg if n >= self._ANIM_PASOS else jarvis_theme.mezclar(bg, fg, t))
                    except tk.TclError:
                        pass
                if n < self._ANIM_PASOS:
                    raiz.after(self._ANIM_MS, paso, n + 1)

            paso(1)

        def _add_action_card(self, resultado) -> tk.Frame:
            """Tarjeta compacta de una acción: icono, nombre, estado, duración y origen.
            Clic en la cabecera despliega parámetros, verificación y error."""
            import jarvis_cards

            should_follow = self._chat_following
            texto_estado, token = jarvis_cards.estado(resultado)
            color = getattr(jarvis_theme, token)
            fila = tk.Frame(self.messages, bg=PANEL)
            fila.pack(fill="x", padx=14, pady=4)
            tarjeta = tk.Frame(fila, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
            tarjeta.pack(side="left", anchor="w")
            tk.Frame(tarjeta, bg=color, width=3).pack(side="left", fill="y")
            interior = tk.Frame(tarjeta, bg=PANEL, padx=12, pady=7)
            interior.pack(side="left", fill="both")
            cabecera = tk.Frame(interior, bg=PANEL, cursor="hand2")
            cabecera.pack(anchor="w")
            partes = (
                (jarvis_cards.icono(resultado.herramienta), TEXT, ("Segoe UI Emoji", 11)),
                (resultado.etiqueta, TEXT, ("Segoe UI", 10, "bold")),
                (texto_estado, color, ("Consolas", 8, "bold")),
                (f"{jarvis_cards.resumen(resultado)} · {jarvis_cards.hora_mensaje()}", MUTED, ("Consolas", 8)),
            )
            etiquetas = []
            for n, (texto, fg, fuente) in enumerate(partes):
                etiqueta = tk.Label(cabecera, text=texto, bg=PANEL, fg=fg, font=fuente, cursor="hand2")
                etiqueta.pack(side="left", padx=(0 if n == 0 else 8, 0))
                etiquetas.append(etiqueta)
            flecha = tk.Label(cabecera, text="▸", bg=PANEL, fg=MUTED, font=("Consolas", 9), cursor="hand2")
            flecha.pack(side="left", padx=(8, 0))
            cuerpo = tk.Frame(interior, bg=PANEL)
            cuerpo.pack(anchor="w", fill="x")
            detalle = tk.Label(
                interior, text=jarvis_cards.detalle(resultado), bg=PANEL, fg=MUTED,
                font=("Consolas", 8), justify="left", wraplength=620, anchor="w",
            )

            def alternar(_event=None) -> None:
                if detalle.winfo_ismapped():
                    detalle.pack_forget()
                    flecha.configure(text="▸")
                else:
                    detalle.pack(anchor="w", pady=(6, 0))
                    flecha.configure(text="▾")
                    self._fade_in(detalle)

            for widget in (cabecera, flecha, *etiquetas):
                widget.bind("<Button-1>", alternar)

            def poner_cuerpo(texto: str) -> None:
                for hijo in cuerpo.winfo_children():
                    hijo.destroy()
                self._rich_text(cuerpo, texto, PANEL).pack(anchor="w", pady=(6, 0))
                self._fade_in(cuerpo)
                self._notify_floating("assistant", texto)
                self._notify_mobile("assistant", texto)
                if self._chat_following:
                    self.chat_canvas.after_idle(self._scroll_chat_to_bottom)

            tarjeta.jarvis_poner_cuerpo = poner_cuerpo
            self._fade_in(fila)
            if resultado.origen != "directo":  # la respuesta de los directos llega con poner_cuerpo
                resumen_accion = f"{jarvis_cards.icono(resultado.herramienta)} {resultado.etiqueta}: {texto_estado}"
                self._notify_floating("assistant", resumen_accion)
                self._notify_mobile("assistant", resumen_accion)
            if should_follow:
                self.chat_canvas.after_idle(self._scroll_chat_to_bottom)
            return tarjeta

        def _confirmation_card(
            self,
            *,
            titulo: str,
            color: str,
            aprobar: str,
            rechazar: str,
            pista: str,
            aprobar_bg: str | None = None,
            aprobar_fg: str | None = None,
            voz: bool = True,
            al_aprobar=None,
            al_rechazar=None,
            resumen: str | None = None,
            necesita_ventana: bool = False,
            imagen=None,
            alto_riesgo: bool | None = None,
            pasos=(),
        ) -> tuple[tk.Frame, tk.Frame]:
            """Confirmación como tarjeta dentro del chat (antes eran ventanas aparte).

            Devuelve (tarjeta, cuerpo): el cuerpo lo rellena quien la crea. Los botones
            llaman a ``_resolve_plan_approval`` salvo que se pasen ``al_aprobar`` /
            ``al_rechazar``. Al resolverse, la tarjeta se queda en el historial con el
            resultado en lugar de los botones (``tarjeta.jarvis_resolver``).

            ``alto_riesgo`` (por defecto: las tarjetas rojas) hace que el celular pida
            huella antes de aprobar.
            """
            if alto_riesgo is None:
                alto_riesgo = color == ERROR
            aprobar_cb = al_aprobar or (lambda: self._resolve_plan_approval(True))
            rechazar_cb = al_rechazar or (lambda: self._resolve_plan_approval(False))
            qid_movil = self._mobile_question(
                resumen or titulo.capitalize(), aprobar, rechazar, aprobar_cb, rechazar_cb, imagen,
                alto_riesgo=alto_riesgo,
            )
            en_aviso = self._floating_active() and not necesita_ventana
            if en_aviso:
                # En la bandeja: la pregunta va al aviso flotante y no se roba el foco.
                self.floating.pregunta(resumen or titulo.capitalize(), aprobar_cb, rechazar_cb,
                                       pasos=pasos, si=aprobar, no=rechazar)
            else:
                self._bring_chat_forward()
            fila = tk.Frame(self.messages, bg=PANEL)
            fila.pack(fill="x", padx=14, pady=8)
            tarjeta = tk.Frame(fila, bg=PANEL_LIGHT, highlightthickness=1, highlightbackground=color,
                               takefocus=1)
            tarjeta.pack(side="left", anchor="w")
            tk.Frame(tarjeta, bg=color, width=4).pack(side="left", fill="y")
            interior = tk.Frame(tarjeta, bg=PANEL_LIGHT, padx=16, pady=12)
            interior.pack(side="left", fill="both")
            tk.Label(interior, text=titulo, bg=PANEL_LIGHT, fg=color,
                     font=("Consolas", 11, "bold"), justify="left", wraplength=680).pack(anchor="w")
            cuerpo = tk.Frame(interior, bg=PANEL_LIGHT)
            cuerpo.pack(anchor="w", fill="x", pady=(6, 0))
            pie = tk.Frame(interior, bg=PANEL_LIGHT)
            pie.pack(anchor="w", fill="x", pady=(10, 0))
            tk.Label(pie, text=pista, bg=PANEL_LIGHT, fg=MUTED, font=("Segoe UI", 9),
                     justify="left", wraplength=680).pack(anchor="w", pady=(0, 8))
            botones = tk.Frame(pie, bg=PANEL_LIGHT)
            botones.pack(fill="x")
            estilo = dict(relief="flat", padx=12, pady=8, font=("Consolas", 9, "bold"), cursor="hand2",
                          activebackground=HOVER, activeforeground=TEXT)
            if voz:
                self._plan_voice_button = tk.Button(
                    botones, text="🎙  HABLAR (F9)", command=self._toggle_recording,
                    bg=PANEL, fg=CYAN, **estilo,
                )
                self._plan_voice_button.pack(side="left", padx=(0, 24))
            self._plan_approve_button = tk.Button(
                botones, text=aprobar, command=aprobar_cb,
                bg=aprobar_bg or CYAN, fg=aprobar_fg or BG, **estilo,
            )
            self._plan_approve_button.pack(side="left", padx=(0, 8))
            self._plan_reject_button = tk.Button(
                botones, text=rechazar, command=rechazar_cb, bg=PANEL, fg=TEXT, **estilo,
            )
            self._plan_reject_button.pack(side="left")

            def resolver(aprobado: bool, texto: str | None = None) -> None:
                aviso = getattr(self, "floating", None)
                if aviso is not None:
                    aviso.quitar_pregunta(texto or (f"✓ {aprobar}" if aprobado else f"✕ {rechazar}"))
                if isinstance(qid_movil, str):
                    getattr(self, "_mobile_callbacks", {}).pop(qid_movil, None)
                    self.mobile.pregunta_resuelta(
                        qid_movil, texto or (f"✓ {aprobar}" if aprobado else f"✕ {rechazar}")
                    )
                if not tarjeta.winfo_exists():
                    return
                for hijo in pie.winfo_children():
                    hijo.destroy()
                tk.Label(
                    pie, text=texto or (f"✓  {aprobar}" if aprobado else f"✕  {rechazar}"),
                    bg=PANEL_LIGHT, fg=CYAN if aprobado else MUTED, font=("Consolas", 9, "bold"),
                ).pack(anchor="w")
                tarjeta.configure(highlightbackground=BORDER)

            tarjeta.jarvis_resolver = resolver
            tarjeta.after_idle(lambda: tarjeta.winfo_exists() and self._fade_in(fila))
            for widget in (tarjeta, self._plan_approve_button, self._plan_reject_button):
                widget.bind("<Return>", lambda _e: (aprobar_cb(), "break")[1])
                widget.bind("<Escape>", lambda _e: (rechazar_cb(), "break")[1])
            tarjeta.after_idle(tarjeta.focus_set)
            self.chat_canvas.after_idle(self._force_scroll_bottom)
            return tarjeta, cuerpo

        def _enter_compact_mode(self) -> None:
            """Ventanita con el orbe, siempre encima, en lugar de la ventana completa."""
            if getattr(self, "compact_window", None) is not None and self.compact_window.winfo_exists():
                self.compact_window.lift()
                return
            ventana = tk.Toplevel(self.root)
            ventana.overrideredirect(True)
            ventana.attributes("-topmost", True)
            ventana.configure(bg=BORDER)
            marco = tk.Frame(ventana, bg=PANEL)
            marco.pack(fill="both", expand=True, padx=1, pady=1)
            barra = tk.Frame(marco, bg=PANEL, cursor="fleur")
            barra.pack(fill="x", padx=6, pady=(4, 0))
            titulo = tk.Label(barra, text="J.A.R.V.I.S.", bg=PANEL, fg=CYAN, font=("Consolas", 8, "bold"),
                              cursor="fleur")
            titulo.pack(side="left")
            for texto, comando in (("✕", self._exit_compact_to_tray), ("⤢", self._exit_compact_mode)):
                boton = tk.Label(barra, text=texto, bg=PANEL, fg=MUTED, font=("Segoe UI", 10), cursor="hand2")
                boton.pack(side="right", padx=(6, 0))
                boton.bind("<Button-1>", lambda _e, c=comando: c())
            self.compact_canvas = tk.Canvas(marco, width=150, height=150, bg=PANEL, highlightthickness=0,
                                            bd=0, cursor="hand2")
            self.compact_canvas.pack(padx=8)
            self.compact_canvas.bind("<Button-1>", self._on_orb_click)
            self.compact_canvas.bind("<Double-Button-1>", lambda _e: self._exit_compact_mode())
            self.compact_status = tk.Label(marco, text="LISTO", bg=PANEL, fg=MUTED,
                                           font=("Consolas", 8, "bold"), cursor="fleur")
            self.compact_status.pack(pady=(0, 8))
            # Arrastrar desde la barra o el estado.
            inicio = {"x": 0, "y": 0}

            def agarrar(e) -> None:
                inicio["x"], inicio["y"] = e.x_root - ventana.winfo_x(), e.y_root - ventana.winfo_y()

            def mover(e) -> None:
                ventana.geometry(f"+{e.x_root - inicio['x']}+{e.y_root - inicio['y']}")

            def soltar(_e) -> None:
                self._save_compact_position(ventana.winfo_x(), ventana.winfo_y())

            for widget in (barra, titulo, self.compact_status):
                widget.bind("<Button-1>", agarrar)
                widget.bind("<B1-Motion>", mover)
                widget.bind("<ButtonRelease-1>", soltar)
            ventana.update_idletasks()
            x, y = self._compact_position(ventana.winfo_reqwidth(), ventana.winfo_reqheight())
            ventana.geometry(f"+{x}+{y}")
            self.compact_window = ventana
            self.root.withdraw()
            ventana.after(60, self._update_orb_mode)

        def _exit_compact_mode(self) -> None:
            self._close_compact_window()
            self._show_from_tray()

        def _exit_compact_to_tray(self) -> None:
            self._close_compact_window()

        def _close_compact_window(self) -> None:
            ventana = getattr(self, "compact_window", None)
            self.compact_window = None
            self.compact_canvas = None
            self.compact_status = None
            if ventana is not None and ventana.winfo_exists():
                ventana.destroy()

        def _compact_mode_active(self) -> bool:
            ventana = getattr(self, "compact_window", None)
            return bool(ventana is not None and ventana.winfo_exists())

        def _bring_chat_forward(self) -> None:
            """Muestra la ventana en el chat para que se vea la confirmación."""
            try:
                if self.root.state() in ("withdrawn", "iconic"):
                    self.root.deiconify()
                self._show_page("chat")
                self.root.lift()
            except tk.TclError:
                pass

        def _force_scroll_bottom(self) -> None:
            self._chat_following = True
            self._scroll_chat_to_bottom()

        _ANCHO_BURBUJA = 650

        def _rich_text(self, parent: tk.Misc, texto: str, bg: str, caja: tk.Text | None = None) -> tk.Text:
            """Texto con formato (negritas, listas, código, tablas, enlaces) del tamaño justo.

            Con ``caja`` se reescribe esa misma (la respuesta en vivo, 2026-11-20): sin crear un
            widget nuevo en cada trozo, y sin achicarse mientras crece, para que no salte."""
            import webbrowser
            from tkinter import font as tkfont

            import jarvis_markdown
            import jarvis_ui_kit

            normal = tkfont.Font(family="Segoe UI", size=11)
            mono = tkfont.Font(family="Consolas", size=10)
            tramos = jarvis_markdown.analizar(texto)
            # Ancho: la línea visible más larga (con su fuente), hasta el máximo de la burbuja.
            lineas: list[tuple[int, int]] = [(0, 0)]  # (px proporcional, px monoespaciado)
            for contenido, etiquetas, _url in tramos:
                fuente = mono if ("pre" in etiquetas or "table" in etiquetas or "code" in etiquetas) else normal
                partes = contenido.split("\n")
                for n, parte in enumerate(partes):
                    if n:
                        lineas.append((0, 0))
                    prop, fija = lineas[-1]
                    if fuente is mono:
                        lineas[-1] = (prop, fija + mono.measure(parte))
                    else:
                        lineas[-1] = (prop + normal.measure(parte), fija)
            maximo = round(self._ANCHO_BURBUJA * (self.__dict__.get("_dpi_aplicado") or 96) / 96)
            ancho_px = min(maximo, max(24, max(p + f for p, f in lineas) + 6))
            if caja is not None and caja.winfo_exists():
                ancho_px = max(ancho_px, getattr(caja, "_jarvis_ancho_px", 0))
                columnas = max(2, -(-ancho_px // normal.measure("0")))
                if int(caja.cget("width")) < columnas:
                    caja.configure(width=columnas)
                caja.configure(state="normal")
                caja.delete("1.0", "end")
                self._insertar_tramos(caja, tramos)
                caja.configure(state="disabled")
                caja._jarvis_ancho_px = ancho_px
                caja._jarvis_ajustar_alto(solo_crecer=True)
                return caja
            caja = tk.Text(
                # La fuente como tupla en puntos (no el ``Font`` de medir, que Python borra al salir de
                # aquí y queda con el tamaño de ese momento): así se reajusta al cambiar de monitor.
                parent, bg=bg, fg=TEXT, font=("Segoe UI", 11), relief="flat", bd=0, highlightthickness=0,
                wrap="word", padx=0, pady=0, cursor="arrow", insertwidth=0,
                width=max(2, -(-ancho_px // normal.measure("0"))), height=1,
                selectbackground=CYAN_DARK, spacing1=1, spacing3=1,
            )
            caja.tag_configure("b", font=("Segoe UI", 11, "bold"))
            caja.tag_configure("i", font=("Segoe UI", 11, "italic"))
            caja.tag_configure("h", font=("Segoe UI", 12, "bold"), foreground=CYAN, spacing1=4, spacing3=2)
            caja.tag_configure("code", font=("Consolas", 10), foreground=CYAN, background=PANEL)
            caja.tag_configure("pre", font=("Consolas", 10), foreground=TEXT, background=PANEL,
                               lmargin1=8, lmargin2=8, rmargin=8, spacing1=4, spacing3=4, wrap="none")
            caja.tag_configure("table", font=("Consolas", 10), foreground=TEXT, wrap="none", spacing1=2)
            caja.tag_configure("li", lmargin1=6, lmargin2=24)
            caja.tag_configure("quote", foreground=MUTED, lmargin1=10, lmargin2=10)
            caja.tag_configure("link", foreground=CYAN, underline=True)
            caja.tag_raise("b")
            caja.tag_raise("link")
            self._insertar_tramos(caja, tramos)
            caja.configure(state="disabled", height=max(1, len(lineas)))

            def ajustar_alto(_event=None, solo_crecer: bool = False) -> None:
                # Solo con el ancho real se sabe cuántas líneas ocupa al ajustar palabras.
                try:
                    vistas = caja.count("1.0", "end-1c", "update", "displaylines")
                except tk.TclError:
                    return
                alto = (vistas[0] if isinstance(vistas, tuple) else vistas) or 0
                alto = max(1, alto + 1 if caja.get("end-2c") != "\n" else alto)
                actual = int(caja.cget("height"))
                if actual != alto and not (solo_crecer and alto < actual):
                    caja.configure(height=alto)

            # Un recálculo por mensaje aunque lleguen varios <Configure> seguidos (al cambiar de escala cada
            # burbuja recibía varios y contaba sus líneas cada vez: 2026-12-03, ~4 s al 300 % con 60 mensajes).
            caja.bind("<Configure>", lambda _e: jarvis_ui_kit.postergar(caja, ajustar_alto, ms=30, clave="alto"),
                      add="+")
            caja._jarvis_ajustar_alto = ajustar_alto
            caja._jarvis_ancho_px, caja._jarvis_px_letra = ancho_px, max(1, normal.measure("0"))  # _fit_chat_text
            return caja

        @staticmethod
        def _insertar_tramos(caja: tk.Text, tramos) -> None:
            import webbrowser

            for n, (contenido, etiquetas, url) in enumerate(tramos):
                if url and url.startswith(("http://", "https://")):
                    propia = f"url{n}"
                    caja.insert("end", contenido, etiquetas + (propia,))
                    caja.tag_bind(propia, "<Button-1>", lambda _e, u=url: webbrowser.open(u))
                    caja.tag_bind(propia, "<Enter>", lambda _e: caja.configure(cursor="hand2"))
                    caja.tag_bind(propia, "<Leave>", lambda _e: caja.configure(cursor="arrow"))
                else:
                    caja.insert("end", contenido, etiquetas)

        def _on_enter(self, event):
            if event.keysym != "Return":
                return
            self._send_text()
            return "break"

        def _on_shift_enter(self, event):
            event.widget.insert("insert", "\n")
            return "break"

        def _start_busy(self, message: str) -> None:
            self.busy = True
            self.cancel_token = CancellationToken()
            self.send_button.configure(state="disabled")
            self.mic_button.configure(state="disabled")
            self.input.configure(state="disabled")
            self.cancel_button.configure(state="normal")
            if not self.cancel_button.winfo_ismapped():
                self.cancel_button.pack(side="left", padx=(0, 8), before=self.mic_button)
            self._set_status(message, CYAN)

        def _set_idle(self) -> None:
            self.busy = False
            self._live_speaker = None
            self.cancel_button.pack_forget()
            self.send_button.configure(state="normal")
            self.mic_button.configure(state="normal")
            self.input.configure(state="normal")
            if self.chat_window.state() != "withdrawn":
                self.input.focus_set()
            self._update_orb_mode()

        def _set_status(self, message: str, color: str) -> None:
            self.status.configure(text=f"●  {message}", fg=color)
            self._update_orb_mode()
