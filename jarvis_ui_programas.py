"""PROGRAMAS en tarjetas (2026-12-31, pedido del usuario: el diseño «A · Tarjetas» del lienzo «Programas de Jarvis: cinco diseños»).

Los mismos colores, letras y dock que Ajustes. Arriba, lo que tiene actualización: una tarjeta por programa, y en ella misma se
autoriza, se ve cuánto falta y por qué falló. Abajo, lo que arranca con Windows. El campo de arriba busca en winget para instalar.

La vista no ejecuta nada: cada botón lanza la misma herramienta que por voz (``VistasMixin._accion_vista``), y la pregunta es la
misma confirmación del chat. ``jarvis_ui_vistas`` lee los datos en otro hilo y le pasa:

- ``poner(datos)``: lo leído. ``leyendo()``: se está leyendo.
- ``preguntar(clave, …)`` / ``quitar_pregunta(sí)``: autorizar en el lugar que se tocó (``clave``: «programa <Id>», «todo»,
  «instalar <Id>»). Si ese lugar ya no está a la vista, la pregunta va arriba.
- ``progreso(evento)``: lo que avisa ``jarvis_winget.al_progreso``.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import tkinter as tk
from dataclasses import dataclass, field

import jarvis_core
import jarvis_theme
from jarvis_iconos_programas import nombre_de_inicio, sin_version
from jarvis_ui_ajustes_paginas import ANCHO_DOS, Piezas
from jarvis_ui_ajustes_tarjetas import (ALTO_C, BORDE, CADA_MS, FONDO, HIELO, LINEA, NARANJA, PANEL, TENUE, TINTA, _Dock, _texto)
from jarvis_ui_inicio_base import en_minusculas

VERDE, ROJO = "#7FD6A8", "#FF9C8F"
FRASES = ("Actualizá Git", "Actualizá todos los programas", "Instalá VLC", "Sacá Discord del inicio")
RESULTADOS = 7
RECIENTES, CUANTOS_RECIENTES = "programas_actualizados", 6


# --- Lo último que se actualizó ------------------------------------------------------------------------------

def recientes() -> list[tuple[str, str, str]]:
    """[(nombre, versión de antes, versión nueva)], lo más nuevo primero."""
    try:
        return [tuple(str(x) for x in fila[:3]) for fila in json.loads(jarvis_core.obtener_preferencia(RECIENTES) or "[]") if len(fila) >= 3]
    except (ValueError, TypeError):
        return []


def anotar(nombre: str, antes: str, ahora: str) -> None:
    """La llama ``jarvis_winget`` cuando comprobó que una actualización quedó instalada."""
    otros = [f for f in recientes() if f[0] != nombre]
    jarvis_core.guardar_preferencia(RECIENTES, json.dumps([(nombre, antes, ahora), *otros][:CUANTOS_RECIENTES], ensure_ascii=False))


def buscar_para_instalar(texto: str) -> dict:
    """Lo que hay en winget con ese nombre: {resultados: [(nombre, id, versión, ya lo tenés)], iconos}. Tarda unos segundos."""
    import jarvis_iconos_programas as iconos
    import jarvis_winget

    paquetes = jarvis_winget.ordenar(jarvis_winget.buscar(texto), texto)[:RESULTADOS]
    lista = iconos.instalados()
    tengo = {p.nombre for p in paquetes if iconos.buscar_instalado(p.nombre, lista, exacto=True) is not None}
    return {"resultados": [(p.nombre, p.id, p.version, p.nombre in tengo) for p in paquetes], "iconos": iconos.de_programas(tengo, lista)}


def partir_version(antes: str, ahora: str) -> tuple[str, str]:
    """La versión nueva en (lo que sigue igual, lo que cambió): «4.102.0», «4.103.0» → («4.», «103.0»)."""
    a, b = antes.split("."), ahora.split(".")
    iguales = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    igual = ".".join(b[:iguales])
    return (igual + "." if igual and iguales < len(b) else igual), ".".join(b[iguales:])


# --- La vista ---------------------------------------------------------------------------------------------

@dataclass
class Estado:
    leido: bool = False
    leyendo: bool = False
    hora: str = ""
    error: str = ""
    actualizaciones: tuple = ()  # (nombre, id, versión, disponible)
    inicio: tuple = ()  # (nombre, arranca)
    recientes: tuple = ()
    progresos: dict = field(default_factory=dict)  # nombre → lo último que avisó winget
    fallas: dict = field(default_factory=dict)  # nombre → (motivo, era para instalar)
    pregunta: tuple | None = None  # (clave, orden, qué implica)
    en_curso: str = ""  # la clave que se autorizó y todavía no avisó nada
    cambiando: str = ""  # el programa del inicio que se está cambiando
    busqueda: str = ""
    resultados: tuple | None = None  # (nombre, id, versión, ya lo tenés); None: buscando
    error_busqueda: str = ""
    estado: str = ""
    error_estado: bool = False


class _DockProgramas(_Dock):
    ACA = "programas"

    def _volver(self) -> None:
        self.app._vista_programas.lienzo.yview_moveto(0)


class Programas(Piezas):
    def _preparar(self) -> None:
        self.m = Estado()
        self.iconos: dict[str, object] = {}
        self._lugares: dict[str, tuple[float, float]] = {}
        self._reply = None
        self._reloj = None
        self.texto = tk.StringVar(master=self.lienzo)
        self.entrada = self._campo(self.buscar)
        self.entrada.configure(textvariable=self.texto)
        self.entrada.bind("<Escape>", lambda _e: (self.cerrar_busqueda(), "break")[-1])
        self.pista = tk.Label(self.entrada, text="Instalar un programa", bg=FONDO, fg=TENUE, bd=0, padx=0, pady=0, anchor="w", cursor="xterm")
        self.pista.__dict__["_jarvis_sin_escalar"] = True
        self.pista.bind("<Button-1>", lambda _e: self.entrada.focus_set())
        self.texto.trace_add("write", lambda *_a: self._acomodar_pista())
        self.lienzo.bind("<Escape>", lambda _e: (self._escape(), "break")[-1])

    # --- Lo que le avisa el resto de Jarvis ------------------------------------------------------------------

    def refrescar(self) -> None:
        if not self.retirada and self.lienzo.winfo_exists() and self._dibujado is None:
            self.dibujar_todo()

    def _cambiar(self, **cambios) -> None:
        for clave, valor in cambios.items():
            setattr(self.m, clave, valor)
        self._dibujado = None
        self.refrescar()

    def entrar(self) -> None:
        """Al mostrarse la sección."""
        if self._reloj is not None:
            self.lienzo.after_cancel(self._reloj)
        self.mirar()

    def mirar(self) -> None:
        """El estado de Jarvis («Esperá a que termine lo anterior»…), mientras la vista está a la vista."""
        self._reloj = None
        if self.retirada or not self.lienzo.winfo_exists() or self.app.__dict__.get("_current_page") != "programas":
            return
        estado = en_minusculas(_texto(self.app, "status"))
        try:
            error = str(self.app.status.cget("fg")).upper() == jarvis_theme.ERROR.upper()
        except (AttributeError, tk.TclError):
            error = False
        if (estado, error) != (self.m.estado, self.m.error_estado):
            self._cambiar(estado=estado, error_estado=error)
        self._reloj = self.lienzo.after(CADA_MS, self.mirar)

    def leyendo(self) -> None:
        self._cambiar(leyendo=True)

    def poner(self, datos: dict) -> None:
        """Lo leído. ``parcial``: solo el inicio de Windows; lo de winget es lo de antes."""
        m = self.m
        if "error" in datos:
            self._cambiar(leyendo=False, leido=True, cambiando="", error=datos["error"])
            return
        self.iconos.update({k: v for k, v in (datos.get("iconos") or {}).items() if v is not None})
        inicio = tuple(tuple(x) for x in datos["inicio"])
        if datos.get("parcial"):
            self._cambiar(leyendo=False, inicio=inicio, cambiando="")
            return
        lista = tuple(tuple(x) for x in datos["actualizaciones"])
        nombres = {x[0] for x in lista}
        self._cambiar(
            leyendo=False, leido=True, hora=time.strftime("%H:%M"), error=datos.get("error_winget") or "", actualizaciones=lista, inicio=inicio, cambiando="",
            recientes=tuple(tuple(x) for x in datos.get("recientes") or ()),
            progresos={n: e for n, e in m.progresos.items() if e.get("fase") != "terminado"},
            fallas={n: f for n, f in m.fallas.items() if n in nombres or f[1]})  # las que ya se resolvieron por otro lado se van

    def termino(self) -> None:
        """Terminó (bien o mal) lo que se lanzó desde acá."""
        self._cambiar(en_curso="")

    def progreso(self, evento: dict) -> None:
        nombre, fase = evento.get("paquete") or "programa", evento.get("fase")
        progresos, fallas = dict(self.m.progresos), dict(self.m.fallas)
        progresos.pop(nombre, None)
        fallas.pop(nombre, None)
        if fase == "error":
            fallas[nombre] = (evento.get("detalle") or "No se pudo.", bool(evento.get("instalar")))
        else:
            progresos[nombre] = dict(evento)
        self._cambiar(progresos=progresos, fallas=fallas, en_curso="")

    # --- Autorizar ---------------------------------------------------------------------------------------

    def preguntar(self, clave: str | None, orden: str, detalle: str, reply) -> None:
        self._reply = reply
        self._cambiar(pregunta=(clave or "", orden, detalle))
        self.lienzo.update_idletasks()
        self._hasta("pregunta")
        self.lienzo.focus_set()
        self._enfocar("si")

    def quitar_pregunta(self, aprobado: bool) -> None:
        clave = self.m.pregunta[0] if self.m.pregunta else ""
        self._reply = None
        self._cambiar(pregunta=None, en_curso=clave if aprobado else "")

    def _decidir(self, valor: bool) -> None:
        if self._reply is not None:
            self.app._decidir_pregunta_vista(self._reply, valor)

    def _escape(self) -> None:
        if self.m.pregunta is not None:
            self._decidir(False)
        elif self.m.busqueda:
            self.cerrar_busqueda()

    # --- Acciones ----------------------------------------------------------------------------------------

    def _actualizar(self, nombre: str, identificador: str, version: str) -> None:
        self.app._accion_vista("update_programs", {"name": identificador}, f"Actualizar {sin_version(nombre)} a la {version}", f"programa {identificador}")

    def _actualizar_todo(self) -> None:
        self.app._accion_vista("update_programs", {"name": "all"}, f"Actualizar los {len(self.m.actualizaciones)} programas", "todo")

    def _instalar(self, nombre: str, identificador: str) -> None:
        self.app._accion_vista("install_program", {"name": identificador}, f"Instalar {sin_version(nombre)}", f"instalar {identificador}")

    def _alternar_inicio(self, nombre: str, activo: bool) -> None:
        if not self.app.busy:
            self._cambiar(cambiando=nombre)
        self.app._accion_vista("startup_apps", {"action": "disable" if activo else "enable", "name": nombre}, f"Inicio de {nombre}")

    def _descartar(self, nombre: str) -> None:
        self._cambiar(fallas={n: f for n, f in self.m.fallas.items() if n != nombre})

    def buscar(self) -> None:
        texto = " ".join(self.texto.get().split())[:80]
        if len(texto) < 2:
            self.entrada.focus_set()
            return
        self.lienzo.yview_moveto(0)
        self._cambiar(busqueda=texto, resultados=None, error_busqueda="")

        def trabajar() -> None:
            try:
                datos = buscar_para_instalar(texto)
            except Exception as error:
                logging.exception("No se pudo buscar un programa en winget.")
                datos = {"error": str(error)}
            self.app.events.put(("programas_busqueda", texto, datos))

        threading.Thread(target=trabajar, name="JarvisBuscarPrograma", daemon=True).start()

    def encontrados(self, texto: str, datos: dict) -> None:
        if texto != self.m.busqueda:  # se cerró o se buscó otra cosa
            return
        self.iconos.update({k: v for k, v in (datos.get("iconos") or {}).items() if v is not None})
        self._cambiar(resultados=tuple(datos.get("resultados") or ()), error_busqueda=datos.get("error") or "")

    def cerrar_busqueda(self) -> None:
        self.texto.set("")
        self._cambiar(busqueda="", resultados=None, error_busqueda="")
        self.lienzo.focus_set()

    def _acomodar_pista(self) -> None:
        if self.texto.get():
            self.pista.place_forget()
        else:
            self.pista.place(x=1, rely=0.5, anchor="w")

    # --- Dibujo ------------------------------------------------------------------------------------------

    def dibujar(self, m: Estado) -> None:
        M, W = 24, self.W
        self._lugares, self._preguntada = {}, False
        self._cabecera(m, M, W)
        y, w = 76, W - 2 * M
        if m.pregunta is not None and not self._tiene_lugar(m.pregunta[0]):
            y = self._caja(self._t_pregunta, M, y, w, borde=NARANJA) + 10
        if W >= ANCHO_DOS - 1:  # ancha: las actualizaciones a la izquierda y el inicio de Windows a la derecha
            izquierda = round((w - 12) * 0.58)
            abajo = self._caja(self._t_principal, M, y, izquierda)
            x2, w2 = M + izquierda + 12, w - izquierda - 12
            abajo = max(abajo, self._caja(self._t_frases, x2, self._caja(self._t_inicio, x2, y, w2) + 10, w2))
        else:
            y = self._caja(self._t_principal, M, y, w) + 10
            if self._al_dia(m):
                abajo = self._caja(self._t_frases, M, self._caja(self._t_inicio, M, y, w) + 10, w)
            else:
                abajo = max(self._caja(self._t_inicio, M, y, w - 286), self._caja(self._t_frases, M + w - 276, y, 276))
        self.H = max(self.H, abajo + 12)

    @staticmethod
    def _al_dia(m: Estado) -> bool:
        return m.leido and not (m.error or m.actualizaciones or m.progresos or m.fallas or m.busqueda)

    def _tiene_lugar(self, clave: str) -> bool:
        """Si lo que se pregunta está dibujado (se pudo actualizar la vista, o abrir el buscador, con la pregunta sin contestar)."""
        if self.m.busqueda:
            return any(clave == f"instalar {r[1]}" for r in self.m.resultados or ())
        return any(clave == f"programa {a[1]}" for a in self.m.actualizaciones)

    def _alto(self, pintar, w: float) -> float:
        previo, self._mudo = self._mudo, True
        try:
            return pintar(18, 10, w - 36) + 16
        finally:
            self._mudo = previo

    def _caja(self, pintar, x, y, w, borde: str = LINEA) -> float:
        h = self._alto(pintar, w)
        self.r(x, y, w, h, PANEL, borde, 2 if borde == NARANJA else 1)
        pintar(x + 18, y + 10, w - 36)
        return y + h

    def _cabecera(self, m: Estado, M: float, W: float) -> None:
        w = self.t(M, 42, "J.A.R.V.I.S.", 21, b=True)
        self.zona("marca", M - 4, 20, w + 8, 44, lambda: self.app._show_page("inicio"))
        x = M + w + 16
        x += self.t(x, 42, "Programas", 21, HIELO) + 20
        texto = "Revisando…" if m.leyendo else "Revisar"
        bw = self._medida("Revisando…", "actualizar")
        bx = W - M - bw
        self._boton("revisar", bx, 20, bw, texto, lambda: self.app._cargar_vista("programas", forzar=True), "actualizar", activo=not m.leyendo)
        cw = 270
        cx = bx - 12 - cw
        self.r(cx, 20, cw, 44, FONDO, BORDE)
        self.icono("lupa", cx + 24, 42, 19, TENUE)
        self.zona("buscar", cx, 20, 42, 44, self.buscar)
        self._poner(self.entrada, "campo", cx + 44, 42, cw - 58)
        self.pista.configure(font=self.letra(16))
        self._acomodar_pista()
        if cx - 14 - x > 60:
            self.t(x, 43, m.estado, 14, NARANJA if m.error_estado else TENUE, ancho=cx - 14 - x)

    # --- Las tarjetas ------------------------------------------------------------------------------------

    def _t_principal(self, x, y, w) -> float:
        m = self.m
        if m.busqueda:
            return self._t_busqueda(x, y, w)
        if not m.leido and not m.progresos:
            y = self._titulo(x, y, w, "Revisando tus programas", "programas")
            return self._p(x, y, w, "winget tarda unos segundos en decir qué tiene versión nueva.")
        if self._al_dia(m):
            return self._t_al_dia(x, y, w)
        nombres = {a[0] for a in m.actualizaciones}
        # Lo que se instala o se pidió por voz y no está en la lista también tiene su tarjeta.
        fichas = [(n, "", "", "") for n in dict.fromkeys((*m.progresos, *m.fallas)) if n not in nombres] + list(m.actualizaciones)
        n = len(m.actualizaciones)
        ancho_todo = self._medida("Actualizar todo", "bajar")
        con_todo = n > 1
        titulo = f"{n} por actualizar" if n else "No pude revisar las actualizaciones" if m.error else "En marcha"
        yt = y
        y = self._titulo(x, y, w, titulo, "programas", ancho_todo + 14 if con_todo else 0)
        if con_todo:
            if m.en_curso == "todo":
                self.t(x + w, yt + 22, "En curso…", 15, HIELO, b=True, ancla="e")
            elif m.pregunta is None or m.pregunta[0] != "todo":
                self._boton("todo", x + w - ancho_todo, yt, ancho_todo, "Actualizar todo", self._actualizar_todo, "bajar", True)
        if m.error:
            y = self._p(x, y, w, f"winget dice: {m.error}", ROJO) + 4
        y += 8
        columnas = max(1, min(4, int((w + 10) // 262)))
        cw = (w - 10 * (columnas - 1)) / columnas
        for i in range(0, len(fichas), columnas):
            fila = fichas[i:i + columnas]
            alto = max(150, *(self._alto_ficha(f, cw) for f in fila))
            for j, ficha in enumerate(fila):
                self._ficha(ficha, x + j * (cw + 10), y, cw, alto)
            y += alto + 10
        return y - 10 if fichas else y

    def _alto_ficha(self, ficha, w: float) -> float:
        previo, self._mudo = self._mudo, True
        try:
            return self._ficha(ficha, 0, 0, w, 0)
        finally:
            self._mudo = previo

    def _ficha(self, ficha, x, y, w, alto) -> float:
        """La tarjeta de un programa, de ``alto`` (los botones van al pie). Devuelve cuánto necesita."""
        m, (nombre, ident, antes, nueva) = self.m, ficha
        clave = f"programa {ident}"
        pregunta = m.pregunta if m.pregunta is not None and m.pregunta[0] == clave else None
        progreso, falla = m.progresos.get(nombre), m.fallas.get(nombre)
        self.r(x, y, w, alto, FONDO, NARANJA if pregunta else LINEA, 2 if pregunta else 1)
        if pregunta and not self._mudo:
            self._lugares["pregunta"] = (y, alto)
        x, w, arriba = x + 14, w - 28, y
        self._imagen(nombre, x + 22, y + 36, 44)
        yt = self._nombre(sin_version(nombre), x + 56, y + 14, w - 56)
        if nueva:
            yt = self._version(antes, nueva, x + 56, yt, w - 56)
        y = max(yt, y + 58) + 10
        pie = arriba + alto - 14  # dónde terminan los botones
        if pregunta:
            y = self._p(x, y, w, pregunta[2], TINTA, 9, 14) + 10
            self._si_no(x, max(y, pie - 44), w)
            y += 44
        elif progreso is not None:
            self._avance(progreso, x, max(y, pie - 34), w)
            y += 34
        elif m.en_curso == clave:
            self.t(x, max(y, pie - 34) + 22, "En curso…", 15, HIELO, b=True)
            y += 34
        elif falla is not None:
            y = self._p(x, y, w, falla[0], ROJO, 8, 14) + 10
            if ident:
                self._boton(clave, x, max(y, pie - 44), w, "Probar de nuevo", lambda: self._actualizar(nombre, ident, nueva))
            else:
                self._boton(f"descartar {nombre}", x, max(y, pie - 44), w, "Entendido", lambda: self._descartar(nombre))
            y += 44
        else:
            self._boton(clave, x, max(y, pie - 44), w, "Actualizar", lambda: self._actualizar(nombre, ident, nueva))
            y += 44
        return y + 14 - arriba

    def _t_al_dia(self, x, y, w) -> float:
        m = self.m
        medio = (w - 30) / 2
        filas = m.recientes[:3]
        alto = 44 + 60 * len(filas) if filas else 76
        cy = y + alto / 2 + 3
        self.disco(x + 28, cy, 28, "", VERDE, 2)
        self.l(x + 16, cy + 1, x + 25, cy + 10, x + 41, cy - 9, color=VERDE, g=3)
        self.t(x + 74, cy - 13, "Todo al día", 24, b=True, ancho=medio - 74)
        self.t(x + 74, cy + 15, f"Revisado a las {m.hora}", 15, TENUE, ancho=medio - 74)
        x2 = x + medio + 30
        if not filas:
            self._p(x2, cy - 21, medio, "Los próximos programas que actualices quedan anotados acá.", maximo=2)
            return y + alto
        self.t(x2, y + 24, "Lo último que actualizaste", 15, TENUE, ancho=medio)
        for i, (nombre, antes, nueva) in enumerate(filas):
            fy = y + 44 + i * 60
            self.l(x2, fy, x2 + medio, fy, color=LINEA)
            self._imagen(nombre, x2 + 18, fy + 30, 36)
            corto, vw = sin_version(nombre), self._ancho_version(antes, nueva, 15)
            if self.medir(corto, 14, negrita=True) + vw <= medio - 58:
                self._una_linea(corto, x2 + 48, fy + 30, medio - 58 - vw, 16, True)
                self._version(antes, nueva, x2 + medio - vw, fy + 19, vw)
            else:  # largos: la versión, abajo del nombre
                self._una_linea(corto, x2 + 48, fy + 20, medio - 48, 16, True)
                self._version(antes, nueva, x2 + 48, fy + 31, medio - 48)
        return y + alto

    def _t_inicio(self, x, y, w) -> float:
        m = self.m
        activos = sum(1 for _n, a in m.inicio if a)
        cuenta = f"{activos} de {len(m.inicio)}" if m.inicio else ""
        self.t(x + w, y + 22, cuenta, 15, TENUE, ancla="e")
        y = self._titulo(x, y, w, "Arrancan con Windows", "encendido", self.medir(cuenta, 15) + 12)
        y = self._p(x, y, w, "Apagar uno no lo desinstala: solo deja de abrirse al prender la PC." if m.inicio or m.leido else "Leyendo…") + 6
        columnas = max(1, min(3, int((w + 30) // 285)))
        cw = (w - 30 * (columnas - 1)) / columnas
        orden = sorted(m.inicio, key=lambda p: (not p[1], nombre_de_inicio(p[0]).casefold()))
        for i, (nombre, activo) in enumerate(orden):
            cx, cy = x + (i % columnas) * (cw + 30), y + (i // columnas) * 45 + 22
            self._imagen(nombre, cx + 14, cy, 28, apagado=not activo)
            self._una_linea(nombre_de_inicio(nombre), cx + 38, cy, cw - 38 - 62, 16, color=TINTA if activo else TENUE)
            self._interruptor(cx + cw, cy, None if m.cambiando == nombre else activo)
            self.zona(f"inicio {nombre}", cx - 6, cy - 21, cw + 12, 42, lambda n=nombre, a=activo: self._alternar_inicio(n, a))
        return y + ((len(orden) + columnas - 1) // columnas) * 45

    def _t_frases(self, x, y, w) -> float:
        y = self._titulo(x, y, w, "Decíselo", "mic")
        if w > 500:  # una al lado de la otra
            cx = x
            for frase in FRASES:
                fw = self.medir(f"«{frase}»", 15)
                if cx > x and cx + fw > x + w:
                    cx, y = x, y + 26
                self.t(cx, y + 14, f"«{frase}»", 15, HIELO, ancho=w)
                cx += fw + 18
            return y + 28
        for frase in FRASES:
            self.l(x, y, x + w, y, color=LINEA)
            y = self._p(x, y + 11, w, f"«{frase}»", HIELO, 2, 16) + 11
        return y

    # --- Instalar -----------------------------------------------------------------------------------------

    def _t_busqueda(self, x, y, w) -> float:
        m = self.m
        bw = self._medida("Cerrar")
        self._boton("cerrar busqueda", x + w - bw, y, bw, "Cerrar", self.cerrar_busqueda)
        y = self._titulo(x, y, w, f"Para instalar «{m.busqueda}»", "lupa", bw + 14) + 8
        if m.error_busqueda:
            return self._p(x, y, w, f"No pude buscar: {m.error_busqueda}", ROJO)
        if m.resultados is None:
            return self._p(x, y, w, "Buscando en winget… Tarda unos segundos.")
        if not m.resultados:
            return self._p(x, y, w, "No hay ningún programa con ese nombre en winget. Probá con otra palabra o con el nombre en inglés.")
        for resultado in m.resultados:
            y = self._resultado(resultado, x, y, w)
        return y

    def _resultado(self, resultado, x, y, w) -> float:
        m, (nombre, ident, version, tengo) = self.m, resultado
        clave = f"instalar {ident}"
        pregunta = m.pregunta if m.pregunta is not None and m.pregunta[0] == clave else None
        progreso, falla = m.progresos.get(nombre), m.fallas.get(nombre)
        self.l(x, y, x + w, y, color=LINEA)
        self._imagen(nombre, x + 20, y + 32, 36)
        lado = 250 if progreso is not None else 130
        ancho = w - 52 - lado - 14
        self._una_linea(nombre, x + 52, y + 21, ancho, 16, True)
        self.t(x + 52, y + 43, f"{ident}, versión {version}" if version else ident, 14, TENUE, ancho=ancho)
        bx = x + w - lado
        if progreso is not None:
            self._avance(progreso, bx, y + 14, lado)
        elif m.en_curso == clave:
            self.t(x + w, y + 32, "En curso…", 15, HIELO, b=True, ancla="e")
        elif tengo:
            self.t(x + w, y + 32, "Ya lo tenés", 15, VERDE, ancla="e")
        elif pregunta is None:
            self._boton(clave, bx, y + 10, lado, "Probar de nuevo" if falla else "Instalar", lambda: self._instalar(nombre, ident), "" if falla else "bajar")
        arriba, y = y, y + 64
        if falla is not None and pregunta is None:
            y = self._p(x + 52, y - 4, w - 52, falla[0], ROJO, 4, 14) + 10
        if pregunta is not None:
            y = self._p(x + 52, y - 2, w - 52, pregunta[2], TINTA, 5) + 10
            self._si_no(x + 52, y, min(320, w - 52))
            y += 56
            if not self._mudo:
                self._lugares["pregunta"] = (arriba, y - arriba)
        return y

    # --- Piezas propias ------------------------------------------------------------------------------------

    def _t_pregunta(self, x, y, w) -> float:
        """La pregunta sin una tarjeta a la vista: «Actualizar todo», o algo que se dejó de ver."""
        _clave, orden, detalle = self.m.pregunta
        if not self._mudo:
            self._lugares["pregunta"] = (y - 10, 150)
        y = self._p(x, y + 8, w, f"¿{orden}?", TINTA, 2, 19) + 6
        y = self._p(x, y, w, detalle, TENUE, 5) + 12
        self._si_no(x, y, min(320, w))
        return y + 44

    def _si_no(self, x, y, w) -> None:
        self._boton("si", x, y, w - 70, "Sí, autorizar", lambda: self._decidir(True), primario=True)
        self._boton("no", x + w - 62, y, 62, "No", lambda: self._decidir(False))

    def _avance(self, evento: dict, x, y, w) -> None:
        """La barra y, abajo, en qué anda; ocupa 34 de alto."""
        fase, fraccion, detalle = evento.get("fase"), evento.get("fraccion"), str(evento.get("detalle") or "")
        listo = fase == "terminado"
        self.r(x, y, w, 8, LINEA)
        if fraccion is not None:
            self.r(x, y, w * max(0.0, min(1.0, fraccion)), 8, VERDE if listo else HIELO)
        else:  # sin saber cuánto falta: rayada
            for i in range(int(w // 14)):
                self.r(x + i * 14, y, 7, 8, HIELO)
        derecha = "" if listo or fraccion is None else f"{round(fraccion * 100)} %"
        self.t(x + w, y + 23, derecha, 15, b=True, ancla="e")
        if detalle == derecha:
            detalle = "Descargando"
        cantidad = evento.get("cantidad") or 1
        if cantidad > 1:
            detalle = f"{evento.get('indice')} de {cantidad}: {detalle[:1].lower() + detalle[1:]}"
        self._una_linea(detalle, x, y + 23, w - self.medir(derecha, 15, negrita=True) - (8 if derecha else 0), 15, color=VERDE if listo else TENUE)

    def _una_linea(self, texto: str, x, cy, w, tam: float, negrita: bool = False, color: str = TINTA) -> None:
        """Más chica si no entra; recién a los 12 se corta."""
        while tam > 12 and self.medir(texto, tam, negrita=negrita) > w:
            tam -= 1
        self.t(x, cy, texto, tam, color, b=negrita, ancho=w)

    def _nombre(self, texto: str, x, y, w) -> float:
        """El nombre desde ``y``: una línea o, si es largo, dos más chicas. Devuelve dónde termina."""
        tam = next((n for n in (17, 16, 15) if self.medir(texto, n, negrita=True) <= w), 0)
        if tam:
            self.t(x, y + 11, texto, tam, b=True)
            return y + 23
        return self.parrafo(x, y + 9, w, texto, 14, 18, TINTA, maximo=3, b=True) - 7

    def _ancho_version(self, antes: str, nueva: str, tam: float) -> float:
        return sum(self.medir(p, tam, negrita=b) for p, b in self._partes(antes, nueva)) + 1

    @staticmethod
    def _partes(antes: str, nueva: str) -> tuple:
        igual, cambia = partir_version(antes, nueva)
        return (f"{antes}  →  " if antes else "", False), (igual, False), (cambia, True)

    def _version(self, antes: str, nueva: str, x, y, w) -> float:
        """«4.102.0 → 4.103.0», con lo que cambia encendido; en dos renglones si no entra. Devuelve dónde termina."""
        tam = next((n for n in (15, 14, 13) if self._ancho_version(antes, nueva, n) <= w), 0)
        previa, igual, cambia = self._partes(antes, nueva)
        if not tam:
            self.t(x, y + 11, previa[0].rstrip(), 13, TENUE, ancho=w)
            previa, tam, y = ("", False), 13, y + 18
        cx = x
        for (parte, negrita), color in zip((previa, igual, cambia), (TENUE, TINTA, HIELO)):
            if parte:
                self.t(cx, y + 11, parte.rstrip(), tam, color, b=negrita, ancho=max(20, x + w - cx + 1))
                cx += self.medir(parte, tam, negrita=negrita)
        return y + 21

    def _imagen(self, nombre: str, cx, cy, tam: float, apagado: bool = False) -> None:
        """El ícono del programa o, si no se conoce, su inicial."""
        if self._mudo:
            return
        imagen = self.iconos.get(nombre)
        if imagen is None:
            legible = nombre_de_inicio(nombre)
            self.r(cx - tam / 2, cy - tam / 2, tam, tam, ALTO_C, BORDE)
            self.t(cx, cy, (legible[:1] or "?").upper(), tam * 0.48, TENUE if apagado else HIELO, b=True, ancla="center")
            return
        lado = max(8, round(tam * self.s))
        clave = ("programa", nombre, id(imagen), apagado, lado)
        foto = self._fotos.get(clave)
        if foto is None:
            from PIL import Image, ImageEnhance, ImageTk

            chica = imagen.resize((lado, lado), Image.LANCZOS)
            if apagado:
                alfa = chica.getchannel("A").point(lambda v: v * 45 // 100)
                chica = ImageEnhance.Color(chica).enhance(0)
                chica.putalpha(alfa)
            foto = self._fotos[clave] = ImageTk.PhotoImage(chica, master=self.lienzo)
        self._fotos_usadas.add(clave)
        self.lienzo.create_image(round(self.px(cx)), round(cy * self.s), image=foto, tags="dib")


def construir(app, page: tk.Frame) -> Programas:
    """La vista y, abajo, el dock aparte: queda quieto si la lista se desplaza."""
    from jarvis_ui_kit import escala

    pie = tk.Frame(page, bg=FONDO, height=round(74 * escala(page)))
    pie.pack(side="bottom", fill="x")
    pie.pack_propagate(False)
    cuerpo = tk.Frame(page, bg=FONDO)
    cuerpo.pack(fill="both", expand=True)
    for marco in (pie, cuerpo):
        marco.jarvis_tema_propio = True  # al cambiar el tema de Jarvis no se le tocan los colores
    vista = Programas(app, cuerpo)
    vista.dock = _DockProgramas(app, pie)
    vista.pie = pie
    return vista
