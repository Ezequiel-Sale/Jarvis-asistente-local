"""Qué cambió en la tele, para las rutinas («al prender la tele», «al abrir YouTube en la tele»…).

``VigiaTV`` recibe el estado que informa la tele (encendida y app delante) cada vez que cambia y
devuelve los eventos como (disparador de ``jarvis_routines``, detalle). No toca la red ni Tk: la
app (``TvMixin._tv_eventos``) lo llama en el hilo de Tk y, cuando la tele pasa a una entrada HDMI,
pregunta cuál por ADB en otro hilo y la informa con ``entrada_vista``.

- La primera vez que se sabe el estado (al abrir Jarvis o al conectarse) no hay evento: no se
  sabe qué había antes.
- Sin conexión el estado es «no sé» (None) y no cambia nada; un corte de Wi-Fi no dispara
  «al apagar la tele».
- Apps: solo las de usuario (``jarvis_tv.es_app_de_usuario``: no el inicio, el protector ni las
  entradas). El detalle es «Nombre|paquete» para filtrar por cualquiera de los dos.
- Al apagarla, la app que tenía cuenta como «salir de una app»; al prenderla, si vuelve a la
  misma, cuenta como abrirla.
"""

from __future__ import annotations

from collections.abc import Callable

import jarvis_routines as rutinas
import jarvis_tv

PAQUETE_ENTRADA = "com.tcl.tv"  # lo que informa la TCL al mostrar una entrada HDMI
INICIAL = "inicial"  # la tele ya estaba en esa entrada cuando Jarvis la vio por primera vez
PAQUETE_PROTECTOR = "com.google.android.apps.tv.dreamx"


class VigiaTV:
    def __init__(self, nombrar: Callable[[str], str] | None = None) -> None:
        self._nombrar = nombrar or (lambda paquete: paquete)
        self._encendida: bool | None = None
        self._app = ""
        self._conocido = False
        self.entrada: str | None = None  # «hdmi2» mientras muestra esa entrada
        self.pedir_entrada = False       # la última observación pasó a una entrada: hay que preguntar cuál
        # Ya estaba en una entrada al abrir Jarvis: la primera que se lea solo se anota (2026-12-10: al iniciar
        # Jarvis con la tele en HDMI 2 saltaba la rutina «al cambiar a HDMI 2»). 2026-12-22: se informa como «inicial»: si la
        # tele ya estaba ahí cuando Jarvis se conectó, el monitor quedaba sin extender. Con esa marca solo corren las
        # rutinas que únicamente acomodan monitores: si ya están así, no preguntan.
        self._entrada_inicial = False

    def _detalle(self, paquete: str) -> str:
        return f"{self._nombrar(paquete)}|{paquete}"

    def observar(self, encendida: bool | None, app: str) -> list[tuple[str, str]]:
        self.pedir_entrada = False
        if encendida is None:
            return []
        app = app or ""
        if not self._conocido:
            self._conocido, self._encendida, self._app = True, encendida, app if encendida else ""
            self._entrada_inicial = bool(encendida) and app == PAQUETE_ENTRADA
            return []
        eventos: list[tuple[str, str]] = []
        anterior = self._app
        if self._encendida and not encendida:
            if jarvis_tv.es_app_de_usuario(anterior):
                eventos.append((rutinas.DISPARADOR_TELE_APP_CERRADA, self._detalle(anterior)))
            eventos.append((rutinas.DISPARADOR_TELE_APAGADA, ""))
            self._encendida, self._app, self.entrada = False, "", None
            return eventos
        if not self._encendida and encendida:
            eventos.append((rutinas.DISPARADOR_TELE_ENCENDIDA, ""))
        self._encendida = encendida
        if not encendida or app == anterior:
            return eventos
        self._app = app
        if jarvis_tv.es_app_de_usuario(anterior):
            eventos.append((rutinas.DISPARADOR_TELE_APP_CERRADA, self._detalle(anterior)))
        if jarvis_tv.es_app_de_usuario(app):
            eventos.append((rutinas.DISPARADOR_TELE_APP_ABIERTA, self._detalle(app)))
        if app == PAQUETE_PROTECTOR:
            eventos.append((rutinas.DISPARADOR_TELE_PROTECTOR, ""))
        self._entrada_inicial = False
        if app == PAQUETE_ENTRADA:
            self.pedir_entrada = True
        else:
            self.entrada = None
        return eventos

    def en_entrada(self) -> bool:
        return bool(self._encendida) and self._app == PAQUETE_ENTRADA

    @property
    def conocido(self) -> bool:
        return self._conocido

    def uso(self) -> str | None:
        """Qué entrada HDMI está mostrando («hdmi2»); "" si ninguna (apagada, en una app o en el inicio); None si no se
        sabe (nunca se conectó, o está en una entrada y todavía no se leyó cuál)."""
        if not self._conocido:
            return None
        return self.entrada if self.en_entrada() else ""

    def entrada_vista(self, entrada: str | None, *, recien: bool = False) -> list[tuple[str, str]]:
        """``entrada``: la que dijo ADB («hdmi2») o None si no se pudo saber. ``recien``: la tele acaba
        de pasar a una entrada (hay evento aunque no se sepa cuál); si no, es el repaso de cada
        minuto (solo si cambió de una entrada conocida a otra)."""
        if not self.en_entrada():
            return []
        if recien:
            self.entrada, self._entrada_inicial = entrada, False
            return [(rutinas.DISPARADOR_TELE_ENTRADA, entrada or "")]
        if entrada and entrada != self.entrada:
            self.entrada = entrada
            if self._entrada_inicial:
                self._entrada_inicial = False
                return [(rutinas.DISPARADOR_TELE_ENTRADA, f"{entrada}|{INICIAL}")]
            return [(rutinas.DISPARADOR_TELE_ENTRADA, entrada)]
        return []
