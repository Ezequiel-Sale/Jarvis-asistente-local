"""AURA → HABITACIÓN (2026-12-16, pedido del usuario): la habitación en 3D es la primera pestaña de AURA.

Parte de ``JarvisApp`` (jarvis_app.py), que hereda de esta clase. La página y el servidor están en
``jarvis_aura3d``; la vista con WebView2, en ``jarvis_ui_habitacion``. Mientras la pestaña está a la vista se
releen las luces y los enchufes cada 5 s (como las pestañas Luces y Enchufes) y Frigate dice qué cámara está en
vivo; la tele ya está en memoria (``self.tv.estado``). El cielo de afuera es el clima de la ciudad guardada
(``plugins.clima.cielo_actual``, cada 15 min). Tocar un aparato llega como evento ``aura3d_abrir`` y abre
su vista: Luces, Enchufes, Tele (el control remoto) o Cámaras (con esa cámara ampliada).
"""

import logging
import threading

import jarvis_aura3d
import jarvis_lecturas
from jarvis_app_focos import ESPERA_CELULAR_S

INTERVALO_HABITACION_MS = 5_000
LECTURAS_PARA_SIN_SENAL = 2  # Frigate a veces da 0 fps un momento: «sin señal» recién con dos lecturas seguidas


def _leer_cielo() -> dict | None:
    """El clima de afuera para el cielo de la escena (Open-Meteo, cada 15 min; hilo secundario)."""
    try:
        from plugins import clima

        return clima.cielo_actual()
    except Exception:
        logging.debug("AURA 3D: no se pudo leer el cielo.", exc_info=True)
        return None


class HabitacionMixin:
    def _aura3d_servidor(self) -> jarvis_aura3d.Servidor:
        servidor = self.__dict__.get("_aura3d_servidor_activo")
        if servidor is None:
            servidor = jarvis_aura3d.Servidor(lambda vista, clave: self.events.put(("aura3d_abrir", vista, clave)),
                                              al_alternar=lambda fuente, clave: self.events.put(("aura3d_alternar", fuente, clave)))
            self._aura3d_servidor_activo = servidor
        return servidor

    def _build_room_page(self, page) -> None:
        import jarvis_ui_habitacion

        jarvis_ui_habitacion.construir(self, page)

    def _habitacion_al_cambiar_pagina(self, anterior: str, nueva: str) -> None:
        vista = self.__dict__.get("_vista_habitacion")
        if vista is None:
            return
        if nueva == "habitacion":
            vista.entrar()
            if not self.__dict__.get("_habitacion_siguiendo"):
                self._habitacion_siguiendo = True
                self._habitacion_seguir()
        elif anterior == "habitacion":
            vista.salir()
        elif nueva in ("luces", "enchufes", "tele", "camaras"):
            vista.precargar()  # en otra pestaña de AURA: se arma oculta, para que HABITACIÓN aparezca al instante

    def _habitacion_seguir(self) -> None:
        if getattr(self, "_closing", False) or self.__dict__.get("_current_page") != "habitacion":
            self._habitacion_siguiendo = False
            return
        if not self.__dict__.get("_luces_leyendo") and callable(getattr(self, "_luces_cargar", None)):
            self._luces_cargar()
        if not self.__dict__.get("_enchufes_leyendo") and callable(getattr(self, "_enchufes_cargar", None)):
            self._enchufes_cargar()
        if not self.__dict__.get("_habitacion_frigate_leyendo"):
            self._habitacion_frigate_leyendo = True
            threading.Thread(target=self._habitacion_leer_frigate, name="JarvisAura3DFrigate", daemon=True).start()
        self._habitacion_pintar_estado()
        self.root.after(INTERVALO_HABITACION_MS, self._habitacion_seguir)

    def _habitacion_leer_frigate(self) -> None:
        try:
            import jarvis_frigate

            datos = jarvis_frigate.estadisticas() if jarvis_frigate.corriendo() else None
        except Exception:
            logging.debug("AURA 3D: no se pudo leer Frigate.", exc_info=True)
            datos = None
        self._habitacion_frigate = datos
        self._habitacion_cielo = _leer_cielo()
        self._habitacion_frigate_leyendo = False

    def _habitacion_pintar_estado(self) -> None:
        """Hilo de Tk: manda a la escena lo último que se sabe (si la vista 3D está abierta)."""
        vista = self.__dict__.get("_vista_habitacion")
        if vista is None or vista.controlador is None:
            return
        tele = getattr(getattr(self, "tv", None), "estado", None)
        datos = jarvis_aura3d.estado_para_pagina(self.__dict__.get("_luces_ultimos"), self.__dict__.get("_enchufes_ultimos"),
                                                 tele, self.__dict__.get("_habitacion_frigate"),
                                                 cielo=self.__dict__.get("_habitacion_cielo"))
        ceros = self.__dict__.setdefault("_habitacion_camaras_ceros", {})
        for nombre, camara in datos["camaras"].items():
            ceros[nombre] = 0 if camara["vivo"] else ceros.get(nombre, 0) + 1
            camara["vivo"] = ceros[nombre] < LECTURAS_PARA_SIN_SENAL
        vista.ejecutar(jarvis_aura3d.a_javascript(datos))

    def _aura3d_for_mobile(self) -> dict:
        """La habitación del celular (hilo HTTP: bloquea mientras lee luces, enchufes y Frigate)."""
        luces = self._luces_leer(espera=ESPERA_CELULAR_S) if callable(getattr(self, "_luces_leer", None)) else None
        enchufes = self._enchufes_leer(espera=ESPERA_CELULAR_S) if callable(getattr(self, "_enchufes_leer", None)) else None
        for datos, clave, antes in ((luces, "focos", "_luces_ultimos"), (enchufes, "enchufes", "_enchufes_ultimos")):
            if datos is not None:
                jarvis_lecturas.completar(datos.get(clave) or [], (self.__dict__.get(antes) or {}).get(clave))
        try:
            import jarvis_frigate

            frigate = jarvis_frigate.estadisticas() if jarvis_frigate.corriendo() else None
        except Exception:
            logging.debug("AURA 3D: no se pudo leer Frigate para el celular.", exc_info=True)
            frigate = None
        return jarvis_aura3d.estado_para_pagina(luces, enchufes, getattr(getattr(self, "tv", None), "estado", None), frigate,
                                                cielo=_leer_cielo())

    def _on_aura3d_alternar(self, fuente: str, clave: str) -> None:
        """Clic con la rueda en un foco o un enchufe de la habitación: se prende o se apaga (sin salir de ella)."""
        logging.info("AURA 3D: prender o apagar %s.", "el foco" if fuente == "luz" else "el enchufe")
        if fuente == "luz":
            self._luces_ejecutar({"action": "toggle", **({"light": clave} if clave else {})})
        elif fuente == "enchufe":
            self._enchufes_ejecutar({"action": "toggle", **({"plug": clave} if clave else {})})

    def _on_aura3d_abrir(self, vista: str, clave: str) -> None:
        """Se tocó un aparato en la habitación: su vista (y, si es una cámara, esa cámara ampliada)."""
        logging.info("AURA 3D: abrir %s%s.", vista, f" ({clave})" if clave else "")
        self._show_page(vista)
        if vista == "camaras" and clave:
            camaras = self.__dict__.get("_vista_camaras")
            if camaras is None:
                return
            import jarvis_frigate

            try:
                elegida = next((c for c in self._camaras().camaras if jarvis_frigate.nombre_frigate(c) == clave), None)
            except Exception:
                logging.debug("AURA 3D: no se pudo elegir la cámara.", exc_info=True)
                elegida = None
            if elegida is not None:
                camaras.ampliar(elegida)
