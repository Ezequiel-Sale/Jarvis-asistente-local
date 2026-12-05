"""SENTINEL (2026-12-03): las cámaras de seguridad desde Jarvis (sección «Cámaras», voz y herramientas).

``_camaras()`` arma la ``jarvis_camaras.Central`` la primera vez que se usa (lee ``camaras.json`` y las
contraseñas del Administrador de credenciales). Las herramientas corren en hilos de ``tool_registry``:
lo que toca la ventana pasa por ``_request_tool_ui_action``.
"""

from __future__ import annotations

import logging
import threading

import jarvis_cam_alarmas
import jarvis_camaras
import jarvis_core as core
import jarvis_routines

PREF_AVISOS = "camaras_avisos"  # "0" = sin avisos de detección (las caídas se avisan igual)


class CamarasMixin:
    def _camaras(self) -> jarvis_camaras.Central:
        central = self.__dict__.get("_central_camaras")
        if central is None:
            central = self._central_camaras = jarvis_camaras.Central(jarvis_camaras.cargar())
        return central

    def _camaras_elegidas(self, camera: str | None) -> list[dict]:
        central = self._camaras()
        if not central.camaras:
            raise RuntimeError("No hay cámaras configuradas (Jarvis las toma de la app de escritorio de cámaras).")
        elegidas = jarvis_camaras.buscar(central.camaras, camera)
        if not elegidas:
            nombres = ", ".join(c["nombre"] for c in central.camaras)
            raise ValueError(f"No encontré la cámara «{camera}». Tenés: {nombres}.")
        return elegidas

    # --- Ventana (hilo de Tk) --------------------------------------------------------------------------

    def _mostrar_camaras(self, camera: str | None = None) -> str:
        self._show_window() if hasattr(self, "_show_window") else None
        self._show_page("camaras")
        vista = self.__dict__.get("_vista_camaras")
        if vista is None:
            return "Abrí la sección Cámaras."
        vista.alternar_grabaciones(False)
        if camera:
            camara = self._camaras_elegidas(camera)[0]
            vista.ampliar(camara)
            return f"Te muestro {camara['nombre']}."
        if vista.ampliada is not None:
            vista.ampliar(None)
        return "Te muestro las cámaras."

    def _camaras_al_cambiar_pagina(self, anterior: str, nueva: str) -> None:
        vista = self.__dict__.get("_vista_camaras")
        if vista is None:
            return
        if nueva == "camaras":
            vista.entrar()
        elif anterior == "camaras":
            vista.salir()

    # --- Alarmas y caídas (jarvis_cam_alarmas, 2026-12-05) -------------------------------------------

    def _iniciar_alarmas_camaras(self) -> None:
        """En un hilo del arranque: lee las cámaras y se suscribe a sus alarmas."""
        try:
            camaras = self._camaras().camaras
        except Exception:
            logging.exception("No se pudieron leer las cámaras para las alarmas.")
            return
        if not camaras:
            return
        vigilante = jarvis_cam_alarmas.VigilanteAlarmas(camaras, self.events.put)
        self._alarmas_camaras = vigilante
        vigilante.iniciar()
        logging.info("Alarmas de cámaras: escuchando %d cámara(s).", len(camaras))

    def _avisos_camaras_activos(self) -> bool:
        try:
            return core.obtener_preferencia(PREF_AVISOS) != "0"
        except Exception:
            return True

    def _on_camera_alarm(self, camara: dict, tipo: str) -> None:
        """Hilo de Tk: dispara las rutinas «al detectar a alguien en una cámara» y, si los avisos están
        activos, saca la foto en otro hilo y avisa en la PC y en el celular."""
        if tipo in ("persona", "movimiento"):
            lugar = jarvis_camaras.como_se_llama(camara).removeprefix("la cámara ")
            self._handle_device_event(jarvis_routines.DISPARADOR_CAMARA,
                                      detalle=f"{camara['nombre']} {lugar}".strip())
        if not self._avisos_camaras_activos():
            return

        def avisar() -> None:
            import jarvis_cam_archivos

            foto = None
            try:
                with jarvis_cam_archivos.DvripClient(camara["ip"], camara["user"], camara["pass"]) as cliente:
                    foto = cliente.snapshot()
            except Exception as error:
                logging.warning("Cámara %s: no pude sacar la foto del aviso (%s).", camara["nombre"], error)
            texto = f"{jarvis_cam_alarmas.TEXTOS.get(tipo, 'Detecté algo')} en {jarvis_camaras.como_se_llama(camara)}."
            self.events.put(("camera_alarm_ready", texto, foto))

        threading.Thread(target=avisar, name="JarvisAvisoCamara", daemon=True).start()

    def _avisar_camara(self, texto: str, foto: bytes | None) -> None:
        """Hilo de Tk. Jugando con silencio, igual llega al celular con la foto (sin voz en la PC)."""
        self._announce(texto, imagen=foto, movil_jugando=True)

    def _on_camera_status(self, camara: dict, responde: bool) -> None:
        nombre = jarvis_camaras.como_se_llama(camara)
        if responde:
            self._announce(f"{nombre[0].upper()}{nombre[1:]} volvió a funcionar.")
        else:
            self._announce(f"{nombre[0].upper()}{nombre[1:]} dejó de responder hace unos minutos: puede estar "
                           "sin luz o sin wifi.", alarm=True)

    def _tool_camera_alerts(self, enabled: bool) -> str:
        core.guardar_preferencia(PREF_AVISOS, "1" if enabled else "0")
        self._request_tool_ui_action("refresh_camera_alerts", None)
        if enabled:
            return "Listo: te aviso cuando las cámaras detecten a alguien."
        return "Pausé los avisos de las cámaras. Las rutinas por cámara siguen andando; «activá los avisos de las cámaras» los vuelve a prender."

    def _refrescar_boton_avisos(self) -> None:
        vista = self.__dict__.get("_vista_camaras")
        if vista is not None:
            vista.pintar_avisos(self._avisos_camaras_activos())

    def _alternar_avisos_camaras(self) -> None:
        """Botón de la sección Cámaras (hilo de Tk)."""
        activos = not self._avisos_camaras_activos()
        core.guardar_preferencia(PREF_AVISOS, "1" if activos else "0")
        logging.info("Avisos de cámaras: %s (botón).", "activos" if activos else "en pausa")
        self._refrescar_boton_avisos()

    def _on_camera_stuck(self, camara: dict, ultima) -> None:
        nombre = jarvis_camaras.como_se_llama(camara)
        self._announce(f"{nombre[0].upper()}{nombre[1:]} no detecta nada desde las {ultima:%H:%M}, más de lo normal: "
                       "puede estar trabada. Desenchufala unos segundos y volvela a enchufar.")

    def _cerrar_camaras(self) -> None:
        alarmas = self.__dict__.get("_alarmas_camaras")
        if alarmas is not None:
            alarmas.detener()
        central = self.__dict__.get("_central_camaras")
        if central is not None:
            try:
                central.cerrar()
            except Exception:
                logging.exception("No se pudieron cerrar las cámaras.")

    # --- Herramientas (hilos de tool_registry) -----------------------------------------------------------

    def _tool_show_cameras(self, camera: str | None = None) -> str:
        return self._request_tool_ui_action("show_cameras", camera)

    def _tool_camera_light(self, on: bool, camera: str | None = None) -> str:
        central = self._camaras()
        respuestas = []
        for camara in self._camaras_elegidas(camera):
            central.luz(camara, bool(on))
            respuestas.append(camara["nombre"])
        return f"Luz {'prendida' if on else 'apagada'} en {' y '.join(respuestas)}."

    def _tool_camera_siren(self, camera: str | None = None, seconds: int = 10) -> str:
        camaras = self._camaras_elegidas(camera)
        if len(camaras) > 1:
            raise ValueError("Decime en qué cámara suena la sirena (una sola a la vez).")
        return self._camaras().sirena(camaras[0], max(3, min(30, int(seconds))))

    def _tool_camera_snapshot(self, camera: str | None = None) -> str:
        central = self._camaras()
        rutas = []
        for camara in self._camaras_elegidas(camera):
            rutas.append(central.foto(camara))
        lista = ", ".join(r.name for r in rutas)
        return f"Saqué {'la foto' if len(rutas) == 1 else f'{len(rutas)} fotos'} en Imágenes\\Jarvis\\Cámaras: {lista}."
