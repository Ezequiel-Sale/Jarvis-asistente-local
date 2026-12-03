"""Sección «Claude» (2026-12-02): conversación con Claude Code a través de Jarvis.

Arriba el estado (listo / trabajando y qué está haciendo), DETENER y NUEVA CONVERSACIÓN; en el medio la
conversación (tus mensajes, las respuestas completas y los errores); abajo el cuadro para escribir
(Ctrl+Enter o ENVIAR). Todo lo hace ``ClaudeMixin``; acá solo se dibuja.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

import jarvis_theme as t
import jarvis_ui_kit as kit


def construir(app, page: tk.Frame) -> None:
    marco = tk.Frame(page, bg=t.BG, padx=28, pady=14)
    marco.pack(fill="both", expand=True)
    marco.grid_columnconfigure(0, weight=1)
    marco.grid_rowconfigure(2, weight=1)

    cabecera = tk.Frame(marco, bg=t.BG)
    cabecera.grid(row=0, column=0, sticky="ew")
    kit.nota(cabecera, "Le escribís a Claude Code y él trabaja en el código de Jarvis: lee, edita y corre los "
             "tests y la compilación. No hace commit ni push. También por voz o desde el celular: «Claude, …».",
             fondo="BG").pack(side="left", fill="x", expand=True)
    botones = tk.Frame(cabecera, bg=t.BG)
    botones.pack(side="right", padx=(16, 0))
    app._ui_button(botones, "NUEVA CONVERSACIÓN", app._claude_new, fg=t.MUTED).pack(side="left")
    app.claude_stop_button = app._ui_button(botones, "■  DETENER", app._claude_stop, fg=t.ERROR)
    app.claude_stop_button.pack(side="left", padx=(8, 0))

    estado = tk.Frame(marco, bg=t.PANEL, padx=14, pady=8, highlightthickness=1, highlightbackground=t.BORDER)
    estado.grid(row=1, column=0, sticky="ew", pady=(12, 10))
    app.claude_state = tk.Label(estado, text="●  LISTO", bg=t.PANEL, fg=t.CYAN, font=("Consolas", 9, "bold"))
    app.claude_state.pack(side="left")
    app.claude_progress = tk.Label(estado, text="", bg=t.PANEL, fg=t.MUTED, font=("Segoe UI", 9), anchor="w")
    app.claude_progress.pack(side="left", fill="x", expand=True, padx=(12, 0))

    caja = tk.Frame(marco, bg=t.PANEL, highlightthickness=1, highlightbackground=t.BORDER)
    caja.grid(row=2, column=0, sticky="nsew")
    texto = tk.Text(caja, bg=t.PANEL, fg=t.TEXT, relief="flat", wrap="word", padx=16, pady=12, bd=0,
                    font=("Segoe UI", 10), state="disabled", cursor="arrow", highlightthickness=0)
    barra = ttk.Scrollbar(caja, orient="vertical", command=texto.yview, style="Jarvis.Vertical.TScrollbar")
    texto.configure(yscrollcommand=barra.set)
    barra.pack(side="right", fill="y")
    texto.pack(side="left", fill="both", expand=True)
    texto.tag_configure("quien_tu", foreground=t.CYAN, font=("Consolas", 9, "bold"), spacing1=10)
    texto.tag_configure("quien_claude", foreground=t.VIOLET, font=("Consolas", 9, "bold"), spacing1=10)
    texto.tag_configure("quien_error", foreground=t.ERROR, font=("Consolas", 9, "bold"), spacing1=10)
    texto.tag_configure("quien_info", foreground=t.MUTED, font=("Consolas", 9, "bold"), spacing1=10)
    texto.tag_configure("cuerpo", lmargin1=4, lmargin2=4, spacing3=6)
    texto.tag_configure("vacio", foreground=t.MUTED, font=("Segoe UI", 10, "italic"))
    app.claude_text = texto

    entrada_marco = tk.Frame(marco, bg=t.BG)
    entrada_marco.grid(row=3, column=0, sticky="ew", pady=(10, 0))
    entrada_marco.grid_columnconfigure(0, weight=1)
    entrada = tk.Text(entrada_marco, height=3, bg=t.PANEL_LIGHT, fg=t.TEXT, insertbackground=t.TEXT, relief="flat",
                      wrap="word", font=("Segoe UI", 10), padx=10, pady=8, highlightthickness=1,
                      highlightbackground=t.BORDER_STRONG, highlightcolor=t.CYAN)
    entrada.grid(row=0, column=0, sticky="ew")
    app.claude_input = entrada

    def enviar(_evento=None) -> str:
        mensaje = entrada.get("1.0", "end-1c").strip()
        if mensaje and not app._claude().ocupado():
            entrada.delete("1.0", "end")
            app._claude_send(mensaje)
        elif mensaje:
            app._set_status("CLAUDE TODAVÍA ESTÁ TRABAJANDO", t.ERROR)
        return "break"

    entrada.bind("<Control-Return>", enviar)
    app.claude_send_button = app._ui_button(entrada_marco, "ENVIAR  ➤", enviar, fg=t.CYAN)
    app.claude_send_button.grid(row=0, column=1, sticky="ns", padx=(8, 0))
    tk.Label(marco, text="Ctrl+Enter envía. Claude recuerda la conversación hasta que toques «Nueva conversación».",
             bg=t.BG, fg=t.MUTED, font=("Segoe UI", 9), anchor="w").grid(row=4, column=0, sticky="ew", pady=(4, 0))

    nombres = {"tú": "TÚ", "claude": "CLAUDE", "error": "AVISO", "info": "JARVIS"}
    etiquetas = {"tú": "quien_tu", "claude": "quien_claude", "error": "quien_error"}

    def pintar() -> None:
        if not texto.winfo_exists():
            return
        texto.configure(state="normal")
        texto.delete("1.0", "end")
        historial = app._claude_historial() or []  # (vistas de prueba sin ClaudeMixin)
        if not historial:
            texto.insert("end", "Todavía no le escribiste a Claude. Probá: «Claude, ¿qué archivos tiene la vista "
                         "Tele?» o pedile un cambio.", ("vacio",))
        for rol, mensaje, hora in historial:
            texto.insert("end", f"{nombres.get(rol, rol.upper())}  ·  {hora}\n", (etiquetas.get(rol, "quien_info"),))
            texto.insert("end", mensaje.strip() + "\n", ("cuerpo",))
        texto.configure(state="disabled")
        texto.see("end")

    def pintar_estado(ocupado: bool, progreso: str) -> None:
        if not app.claude_state.winfo_exists():
            return
        app.claude_state.configure(text="●  TRABAJANDO" if ocupado else "●  LISTO",
                                   fg=t.VIOLET if ocupado else t.CYAN)
        app.claude_progress.configure(text=progreso if ocupado else "")
        app.claude_stop_button.configure(state="normal" if ocupado else "disabled")

    app._claude_pintar = pintar
    app._claude_pintar_estado = pintar_estado
    pintar()
    pintar_estado(False, "")
