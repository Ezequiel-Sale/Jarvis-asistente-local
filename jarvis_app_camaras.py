"""SENTINEL (2026-12-03): las cámaras de seguridad desde Jarvis (sección «Cámaras», voz y herramientas).

``_camaras()`` arma la ``jarvis_camaras.Central`` la primera vez que se usa (lee ``camaras.json`` y las
contraseñas del Administrador de credenciales). Las herramientas corren en hilos de ``tool_registry``:
lo que toca la ventana pasa por ``_request_tool_ui_action``.
"""

from __future__ import annotations

import logging

import jarvis_camaras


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

    def _cerrar_camaras(self) -> None:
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
