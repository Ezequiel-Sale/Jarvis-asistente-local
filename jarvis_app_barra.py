"""Escribirle a Jarvis desde la barra de tareas (2026-12-24): el campo de ``jarvis_barra`` en cada pantalla.

Lo escrito entra como en el chat, sin abrir la ventana: la respuesta y las confirmaciones salen en el aviso
flotante de esa misma pantalla, esté o no abierta la ventana de Jarvis.

Parte de ``JarvisApp`` (jarvis_app.py), que hereda de esta clase.
"""

import logging

import jarvis_barra
import jarvis_core as core
from jarvis_theme import CYAN, ERROR, MUTED


class BarraMixin:
    _PREFERENCIA_BARRA = "campo_barra"
    REVISAR_BARRA_MS = 1500

    def _iniciar_campo_barra(self) -> None:
        try:
            self._campo_barra_activo = core.obtener_preferencia(self._PREFERENCIA_BARRA) != "0"
        except Exception:
            logging.exception("No se pudo leer la preferencia del campo de la barra de tareas.")
            self._campo_barra_activo = True
        self._refresh_campo_barra_button()
        if self._campo_barra_activo:
            self._abrir_campo_barra()

    def _abrir_campo_barra(self) -> None:
        if getattr(self, "campo_barra", None) is not None or self._closing or not jarvis_barra.disponible():
            return
        try:
            self.campo_barra = jarvis_barra.CamposBarra(
                self.root, self._on_texto_barra, icono=getattr(self, "_icon_path", None),
                adivinar=lambda texto: self._adivinar(texto), al_entrar=lambda: self._refrescar_adivino())
            self.campo_barra.iniciar()
        except Exception:
            logging.exception("No se pudo abrir el campo de la barra de tareas.")

    def _cerrar_campo_barra(self) -> None:
        campo, self.campo_barra = getattr(self, "campo_barra", None), None
        if campo is not None:
            campo.cerrar()

    def _refresh_campo_barra_button(self) -> None:
        boton = getattr(self, "campo_barra_button", None)
        if boton is not None:
            activo = getattr(self, "_campo_barra_activo", True)
            boton.configure(text="⌨  CAMPO EN LA BARRA: SÍ" if activo else "⌨  CAMPO EN LA BARRA: NO",
                            fg=CYAN if activo else MUTED)

    def _toggle_campo_barra(self) -> None:
        self._campo_barra_activo = not getattr(self, "_campo_barra_activo", True)
        try:
            core.guardar_preferencia(self._PREFERENCIA_BARRA, "1" if self._campo_barra_activo else "0")
        except Exception:
            logging.exception("No se pudo guardar la preferencia del campo de la barra de tareas.")
        if self._campo_barra_activo:
            self._abrir_campo_barra()
        else:
            self._cerrar_campo_barra()
        self._refresh_campo_barra_button()

    def _escribir_en_la_barra(self) -> None:
        """Mayús + F9."""
        campo = getattr(self, "campo_barra", None)
        if campo is not None:
            campo.enfocar()

    # --- Lo que se escribe -----------------------------------------------------------

    def _on_texto_barra(self, texto: str, punto: tuple[int, int]) -> bool:
        """False: ahora no se puede y el texto vuelve al campo."""
        self._empezar_orden_barra(punto)
        if self._pending_plan_reply is not None:  # «sí» o «no» a lo que está preguntando
            tipo = self._pending_approval_kind or "plan"
            decision = self._approval_decision(tipo, texto)
            if decision is None:
                self._set_status("PRIMERO " + self._approval_hint(tipo), ERROR)
                self.floating.respuesta("Antes respondé la pregunta: «sí» o «no».")
                return False
            self._add_message("user", texto)
            self._resolve_plan_approval(decision)
            return True
        if self.busy or self.recorder is not None:
            anotada = self._anotar_para_despues(texto) is True
            self.floating.respuesta("Anotado: lo hago apenas termine." if anotada
                                    else "Estoy ocupado: volvé a mandarlo cuando termine.")
            return anotada
        self._send_text_as_typed(texto)
        return True

    def _empezar_orden_barra(self, punto: tuple[int, int]) -> None:
        self._orden_de_barra = True
        self.floating.punto = punto
        self._barra_quieta = 0
        if getattr(self, "_barra_vigila", None) is None:
            self._barra_vigila = self.root.after(self.REVISAR_BARRA_MS, self._vigilar_orden_barra)

    def _vigilar_orden_barra(self) -> None:
        """La orden terminó y su aviso ya se fue: los avisos vuelven a salir donde siempre."""
        self._barra_vigila = None
        if self._closing:
            return
        sigue = (self.busy or self._pending_plan_reply is not None or bool(self.__dict__.get("_pending_orders"))
                 or self.floating.visible())
        self._barra_quieta = 0 if sigue else self._barra_quieta + 1
        if self._barra_quieta >= 2:
            self._orden_de_barra = False
            self.floating.punto = None
            return
        self._barra_vigila = self.root.after(self.REVISAR_BARRA_MS, self._vigilar_orden_barra)
