"""SENTINEL (2026-12-03): las cámaras de seguridad desde Jarvis (sección «Cámaras», voz y herramientas).

``_camaras()`` arma la ``jarvis_camaras.Central`` la primera vez que se usa (lee ``camaras.json`` y las
contraseñas del Administrador de credenciales). Las herramientas corren en hilos de ``tool_registry``:
lo que toca la ventana pasa por ``_request_tool_ui_action``.
"""

from __future__ import annotations

import logging
import threading

import jarvis_cam_alarmas
import jarvis_frigate
import jarvis_camaras
import jarvis_core as core
import jarvis_routines

PREF_FRIGATE = "frigate"  # "0" = no levantar Frigate con Jarvis
PAUSA_FRIGATE = 120.0  # s entre avisos de Frigate de una misma cámara
# Con Frigate andando, la alarma de la cámara espera esto a que avise Frigate; si no avisa (2026-12-05: no
# registró eventos de alguien quieto frente a la cámara), avisa la alarma igual.
ESPERA_FRIGATE_MS = 8000
PREF_AVISOS = "camaras_avisos"  # "0" = sin avisos de detección (las caídas se avisan igual)
PREF_HORARIO_DESCRIPCIONES = "frigate_descripciones_horario"  # «00:00-07:00» (jarvis_frigate.HORARIO_DESCRIPCIONES)
REVISAR_DESCRIPCIONES_MS = 60_000


class CamarasMovil:
    """Lo que la pestaña Cámaras de la app del celular le pide a Jarvis (en los hilos del servidor HTTP).

    El video sale de Frigate (su última imagen, ~5 por segundo; o un cuadro en alta por go2rtc): las cámaras
    aceptan pocas conexiones y la del frente ya no tiene lugar para otra (2026-12-05)."""

    PERIODOS = {"today": "hoy", "yesterday": "ayer", "last_night": "anoche", "last_hours": "en la última hora"}

    def __init__(self, app) -> None:
        self.app = app

    def _camara(self, ident: str) -> dict:
        for camara in self.app._camaras().camaras:
            if jarvis_frigate.nombre_frigate(camara) == ident:
                return camara
        raise LookupError(f"No existe la cámara «{ident}».")

    def _frigate(self) -> bool:
        return self.app._frigate_activo()

    def lista(self) -> dict:
        camaras = []
        for camara in self.app._camaras().camaras:
            nombre = jarvis_camaras.como_se_llama(camara).removeprefix("la cámara ")
            camaras.append({"id": jarvis_frigate.nombre_frigate(camara), "name": nombre[:1].upper() + nombre[1:],
                            "label": camara.get("nombre", "")})
        return {"frigate": self._frigate(), "cameras": camaras}

    def cuadro(self, ident: str, hd: bool = False) -> bytes:
        camara = self._camara(ident)
        if self._frigate():
            return jarvis_frigate.foto_hd(ident) if hd else jarvis_frigate.cuadro(ident)
        import jarvis_cam_archivos  # sin Frigate: la foto de la cámara (más lenta, ~1 s)

        with jarvis_cam_archivos.DvripClient(camara["ip"], camara["user"], camara["pass"]) as cliente:
            return cliente.snapshot()

    def eventos(self, periodo: str = "today") -> list[dict]:
        import datetime as dt

        if not self._frigate():
            return []
        nombres = {jarvis_frigate.nombre_frigate(c): jarvis_camaras.como_se_llama(c)
                   for c in self.app._camaras().camaras}
        desde, hasta = jarvis_frigate.rango(periodo, dt.datetime.now(), 1)
        salida = []
        for evento in reversed(jarvis_frigate.eventos_entre(desde.timestamp(), hasta.timestamp(), list(nombres))):
            etiqueta = jarvis_frigate.etiqueta(evento)  # perro/gato: lo que vio el modelo de visión
            if etiqueta is None or evento.get("false_positive") or jarvis_frigate.es_falsa_alarma(evento):
                continue
            salida.append({
                "id": evento["id"], "camera": evento["camera"],
                "name": nombres.get(evento["camera"], evento["camera"]).removeprefix("la cámara "),
                "label": etiqueta, "time": evento["start_time"],
                "end": evento.get("end_time"), "description": jarvis_frigate.descripcion(evento),
                "clip": bool(evento.get("has_clip")), "snapshot": bool(evento.get("has_snapshot")),
            })
        return salida

    def foto_evento(self, evento: str) -> bytes:
        return jarvis_frigate.foto_evento(evento)

    def clip(self, evento: str) -> bytes:
        return jarvis_frigate.clip_para_celular(evento)  # achicado: el original no lo reproducen muchos celulares

    def ruta_clip(self, evento: str):
        """El archivo del clip achicado (el servidor lo manda por partes: streaming y descarga)."""
        return jarvis_frigate.ruta_clip_celular(evento)

    def vivo(self, ident: str, hd: bool = False):
        """La respuesta abierta del MJPEG de Frigate: el secundario (~13–16 cuadros por segundo) o, con ``hd``
        (pantalla completa), el principal reducido a 1080 de ancho (~11 por segundo, ~1 MB/s)."""
        self._camara(ident)
        if not self._frigate():
            raise RuntimeError("El video en vivo necesita Frigate andando.")
        return jarvis_frigate.vivo(ident, hd)

    def luz(self, ident: str, prender: bool, segundos: int | None = None) -> str:
        self._camara(ident)
        return self.app._tool_camera_light(prender, camera=ident, seconds=segundos)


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
        self._iniciar_frigate(camaras)

    def _iniciar_frigate(self, camaras: list[dict]) -> None:
        """Hilo del arranque: levanta Frigate (si está su imagen y no se desactivó) cuando Docker está listo."""
        try:
            if core.obtener_preferencia(PREF_FRIGATE) == "0":
                return
        except Exception:
            pass
        listo = self.__dict__.get("_docker_start_finished")
        if listo is not None:
            listo.wait(timeout=300)
        try:
            if jarvis_frigate._docker("image", "inspect", jarvis_frigate.IMAGEN, timeout=30).returncode != 0:
                logging.info("Frigate no está descargado: sigo con las alarmas de las cámaras.")
                return
            jarvis_frigate.iniciar(camaras)
        except Exception:
            logging.exception("No se pudo iniciar Frigate; sigo con las alarmas de las cámaras.")
            return
        vigilante = jarvis_frigate.VigilanteFrigate(self.events.put)
        self._frigate = vigilante
        vigilante.iniciar()
        # El video de la sección Cámaras pasa por Frigate (la cámara no acepta otra conexión más).
        self._camaras().url_de = lambda camara: (jarvis_frigate.url_retransmision(camara)
                                                 if vigilante.activo else camara["url"])
        if self.__dict__.get("_jugando"):  # el juego se abrió antes de que Frigate estuviera listo
            self._frigate_por_juego(True)
        # Frigate arranca con las descripciones prendidas: el horario las pausa enseguida si toca.
        self._descripciones_aplicadas = None
        self.events.put(("frigate_horario",))

    # --- horario de las descripciones (2026-12-10) ----------------------------------------------------
    def _horario_descripciones(self) -> tuple[str, str]:
        try:
            desde, hasta = (core.obtener_preferencia(PREF_HORARIO_DESCRIPCIONES) or "").split("-")
            jarvis_frigate.leer_hora(desde)
            jarvis_frigate.leer_hora(hasta)
            return desde.strip(), hasta.strip()
        except Exception:
            return jarvis_frigate.HORARIO_DESCRIPCIONES

    def _guardar_horario_descripciones(self, desde: str, hasta: str) -> str:
        """Valida y guarda el horario (ValueError con el motivo); se aplica enseguida."""
        h1, m1 = jarvis_frigate.leer_hora(desde)
        h2, m2 = jarvis_frigate.leer_hora(hasta)
        desde, hasta = f"{h1:02d}:{m1:02d}", f"{h2:02d}:{m2:02d}"
        core.guardar_preferencia(PREF_HORARIO_DESCRIPCIONES, f"{desde}-{hasta}")
        self._descripciones_aplicadas = None
        logging.info("Horario de las descripciones de Frigate: %s a %s.", desde, hasta)
        if self.__dict__.get("_descripciones_vigilando"):
            self._aplicar_descripciones()
        if desde == hasta:
            return "Listo: las descripciones de las cámaras quedan activas todo el día."
        return f"Listo: las cámaras se describen de {desde} a {hasta}; el resto del día, en pausa."

    def _revisar_descripciones(self) -> None:
        """Hilo de Tk, cada minuto desde que arranca Frigate: prende o pausa las descripciones según el horario."""
        if getattr(self, "_closing", False):
            return
        self._descripciones_vigilando = True
        self.root.after(REVISAR_DESCRIPCIONES_MS, self._revisar_descripciones)
        self._aplicar_descripciones()

    def _aplicar_descripciones(self) -> None:
        import datetime as dt

        self._pintar_horario_descripciones()
        if not self._frigate_activo() or self.__dict__.get("_descripciones_enviando"):
            return  # sin Frigate (o congelado por un juego) se reintenta al minuto
        desde, hasta = self._horario_descripciones()
        deseado = jarvis_frigate.en_horario(dt.datetime.now(), desde, hasta)
        if self.__dict__.get("_descripciones_aplicadas") is deseado:
            return
        camaras = [jarvis_frigate.nombre_frigate(c) for c in self._camaras().camaras]
        self._descripciones_enviando = True

        def enviar() -> None:
            try:
                jarvis_frigate.descripciones(deseado, camaras)
                self._descripciones_aplicadas = deseado
                logging.info("Descripciones de Frigate: %s (horario %s a %s).",
                             "activas" if deseado else "en pausa", desde, hasta)
            except Exception as error:
                logging.info("No pude cambiar las descripciones de Frigate (%s); reintento en un minuto.", error)
            finally:
                self._descripciones_enviando = False
                self.events.put(("frigate_horario_pintar",))

        threading.Thread(target=enviar, name="JarvisFrigateDescripciones", daemon=True).start()

    def _pintar_horario_descripciones(self) -> None:
        """El estado en ⚙ Ajustes → Juegos y rendimiento (hilo de Tk)."""
        etiqueta = self.__dict__.get("frigate_horario_estado")
        if etiqueta is None:
            return
        desde, hasta = self._horario_descripciones()
        if not self._frigate_activo():
            texto = "Frigate no está andando ahora (o está congelado por un juego)."
        elif desde == hasta:
            texto = "Ahora: activas (todo el día)."
        elif self.__dict__.get("_descripciones_aplicadas") is None:
            texto = "Aplicando el horario…"
        elif self._descripciones_aplicadas:
            texto = f"Ahora: activas, hasta las {hasta}."
        else:
            texto = f"Ahora: en pausa, vuelven a las {desde}."
        try:
            etiqueta.configure(text=texto)
        except Exception:
            pass

    def _guardar_horario_desde_ajustes(self) -> None:
        from jarvis_theme import CYAN, ERROR

        try:
            texto = self._guardar_horario_descripciones(self.frigate_desde_entry.get(), self.frigate_hasta_entry.get())
        except ValueError as error:
            self._set_status(str(error)[:70].upper(), ERROR)
            return
        self._set_status(texto[:70].upper(), CYAN)
        self._pintar_horario_descripciones()

    def _frigate_activo(self) -> bool:
        vigilante = self.__dict__.get("_frigate")
        return vigilante is not None and vigilante.activo

    def _volver_a_iniciar_frigate(self) -> None:
        """Después de un juego que cerró Docker: el contenedor de nuevo; el vigilante es el mismo de siempre."""
        camaras = self._camaras().camaras
        vigilante = self.__dict__.get("_frigate")
        if vigilante is None:  # Jarvis se abrió en medio del juego, con Docker cerrado
            self._iniciar_frigate(camaras)
            return
        jarvis_frigate.iniciar(camaras)
        vigilante.pausado = False
        self._descripciones_aplicadas = None  # arranca con las descripciones prendidas: el horario las revisa

    def _frigate_por_juego(self, jugando: bool, congelar: bool = True) -> None:
        """Jugando, Frigate se congela (no gasta procesador); al cerrar el juego sigue. ``congelar=False``: Docker
        se cierra entero (jarvis_docker_claude_juego), el contenedor no se toca."""
        self._jugando = jugando
        vigilante = self.__dict__.get("_frigate")
        if vigilante is None:
            return
        vigilante.pausado = jugando
        if not congelar:
            return
        threading.Thread(target=jarvis_frigate.pausar, args=(jugando,), name="JarvisFrigatePausa",
                         daemon=True).start()

    def _on_frigate_event(self, nombre: str, etiqueta: str, evento: str) -> None:
        """Hilo de Tk: Frigate vio una persona, un auto o un animal."""
        camara = next((c for c in self._camaras().camaras if jarvis_frigate.nombre_frigate(c) == nombre), None)
        if camara is None:
            return
        ultimos = self.__dict__.setdefault("_ultimo_aviso_frigate", {})
        import time

        ahora = time.monotonic()
        if ahora - ultimos.get(nombre, -1e9) < PAUSA_FRIGATE:
            return
        ultimos[nombre] = ahora
        logging.info("Frigate: %s en %s.", etiqueta, nombre)
        if etiqueta == "persona":
            lugar = jarvis_camaras.como_se_llama(camara).removeprefix("la cámara ")
            self._handle_device_event(jarvis_routines.DISPARADOR_CAMARA,
                                      detalle=f"{camara['nombre']} {lugar}".strip())
        if not self._avisos_camaras_activos():
            return

        def avisar() -> None:
            foto = None
            for _intento in range(4):  # la foto del evento tarda un par de segundos en estar
                try:
                    foto = jarvis_frigate.foto_evento(evento)
                    break
                except Exception:
                    time.sleep(1.5)
            texto = (f"{jarvis_cam_alarmas.TEXTOS.get(etiqueta, 'Detecté algo')} en "
                     f"{jarvis_camaras.como_se_llama(camara)}.")
            self.events.put(("camera_alarm_ready", texto, foto))

        threading.Thread(target=avisar, name="JarvisAvisoFrigate", daemon=True).start()

    def _avisos_camaras_activos(self) -> bool:
        try:
            return core.obtener_preferencia(PREF_AVISOS) != "0"
        except Exception:
            return True

    def _on_camera_alarm(self, camara: dict, tipo: str) -> None:
        """Hilo de Tk: dispara las rutinas «al detectar a alguien en una cámara» y, si los avisos están
        activos, saca la foto en otro hilo y avisa en la PC y en el celular. Con Frigate andando, primero
        se le da tiempo a Frigate (más preciso, con el recuadro); si no avisa, avisa esta alarma."""
        if self._frigate_activo():
            import time

            nombre = jarvis_frigate.nombre_frigate(camara)
            ultimos = self.__dict__.setdefault("_ultimo_aviso_frigate", {})
            momento = time.monotonic()
            if momento - ultimos.get(nombre, -1e9) < PAUSA_FRIGATE:
                logging.info("Alarma de %s: Frigate ya avisó.", camara["nombre"])
                return

            # La foto, ya (2026-12-06: sacada 8 s después, a las 00:17 salió vacía), de Frigate y con lo que se
            # movió marcado: la cámara no dice dónde vio a alguien.
            foto: dict = {}
            marcas = not jarvis_frigate.recien_iniciado()  # recién arrancado marca todo como movimiento

            def sacar_foto() -> None:
                try:
                    foto["jpg"] = jarvis_frigate.cuadro(nombre, movimiento=marcas)
                except Exception as error:
                    logging.debug("No pude sacar la foto de Frigate para la alarma (%s).", error)

            threading.Thread(target=sacar_foto, name="JarvisFotoAlarma", daemon=True).start()

            def sin_frigate() -> None:
                if ultimos.get(nombre, -1e9) >= momento:
                    logging.info("Alarma de %s: avisó Frigate.", camara["nombre"])
                    return
                logging.info("Alarma de %s: Frigate no la vio; aviso con la alarma de la cámara.", camara["nombre"])
                ultimos[nombre] = time.monotonic()  # un evento tardío de Frigate no repite el aviso
                self._avisar_alarma_camara(camara, tipo, foto=foto.get("jpg"), sin_confirmar=True, marcas=marcas)

            self.root.after(ESPERA_FRIGATE_MS, sin_frigate)
            return
        self._avisar_alarma_camara(camara, tipo)

    def _avisar_alarma_camara(self, camara: dict, tipo: str, *, foto: bytes | None = None,
                              sin_confirmar: bool = False, marcas: bool = True) -> None:
        """``foto``: la ya sacada al llegar la alarma. ``sin_confirmar``: Frigate andaba y no reconoció a nadie."""
        if tipo in ("persona", "movimiento"):
            lugar = jarvis_camaras.como_se_llama(camara).removeprefix("la cámara ")
            self._handle_device_event(jarvis_routines.DISPARADOR_CAMARA,
                                      detalle=f"{camara['nombre']} {lugar}".strip())
        if not self._avisos_camaras_activos():
            return

        def avisar() -> None:
            import jarvis_cam_archivos

            imagen = foto
            if imagen is None:
                try:
                    with jarvis_cam_archivos.DvripClient(camara["ip"], camara["user"], camara["pass"]) as cliente:
                        imagen = cliente.snapshot()
                except Exception as error:
                    logging.warning("Cámara %s: no pude sacar la foto del aviso (%s).", camara["nombre"], error)
            nombre = jarvis_camaras.como_se_llama(camara)
            if sin_confirmar:
                que = {"persona": "de persona", "movimiento": "de movimiento"}.get(tipo, "")
                detalle = ("Si algo se movió, está marcado en rojo en la foto." if marcas else
                           "Frigate acababa de arrancar: la foto va sin las marcas de movimiento.")
                texto = (f"{nombre[:1].upper()}{nombre[1:]} dio alarma {que}, pero Frigate no reconoció a nadie. "
                         + detalle).replace("alarma  ,", "alarma,")
            else:
                texto = f"{jarvis_cam_alarmas.TEXTOS.get(tipo, 'Detecté algo')} en {nombre}."
            self.events.put(("camera_alarm_ready", texto, imagen))

        threading.Thread(target=avisar, name="JarvisAvisoCamara", daemon=True).start()

    def _avisar_camara(self, texto: str, foto: bytes | None) -> None:
        """Hilo de Tk. Jugando con silencio, igual llega al celular con la foto (sin voz en la PC)."""
        self._announce(texto, imagen=foto, movil_jugando=True, campana=True)

    def _on_camera_status(self, camara: dict, responde: bool) -> None:
        nombre = jarvis_camaras.como_se_llama(camara)
        if responde:
            self._announce(f"{nombre[0].upper()}{nombre[1:]} volvió a funcionar.", campana=True)
        else:
            self._announce(f"{nombre[0].upper()}{nombre[1:]} dejó de responder hace unos minutos: puede estar "
                           "sin luz o sin wifi.", alarm=True, campana=True)

    def _tool_camera_events(self, period: str = "today", hours: int | None = None, camera: str | None = None) -> str:
        """«¿Qué pasó ayer en el frente?»: los eventos de Frigate del período, con su descripción."""
        import datetime as dt

        if self.__dict__.get("_frigate") is None:
            return "Frigate no está andando, así que no tengo el historial de lo que detectaron las cámaras."
        camaras = self._camaras_elegidas(camera) if camera else self._camaras().camaras
        nombres = {jarvis_frigate.nombre_frigate(c): jarvis_camaras.como_se_llama(c) for c in camaras}
        desde, hasta = jarvis_frigate.rango(period, dt.datetime.now(), hours or 1)
        eventos = jarvis_frigate.eventos_entre(desde.timestamp(), hasta.timestamp(), list(nombres))
        texto_periodo = (f"en las últimas {hours} horas" if period == "last_hours" and hours and hours > 1
                         else "en la última hora" if period == "last_hours"
                         else jarvis_frigate.PERIODOS.get(period, period))
        return jarvis_frigate.resumir(eventos, nombres, texto_periodo)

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

    def _abrir_frigate(self) -> None:
        """Botón «FRIGATE» de la sección Cámaras: su página (eventos, clips, línea de tiempo) en el navegador."""
        import webbrowser

        if self.__dict__.get("_frigate") is None:
            from jarvis_theme import ERROR

            self._set_status("FRIGATE NO ESTÁ ANDANDO", ERROR)
            return
        webbrowser.open(f"http://127.0.0.1:{jarvis_frigate.PUERTO}/")

    def _alternar_avisos_camaras(self) -> None:
        """Botón de la sección Cámaras (hilo de Tk)."""
        activos = not self._avisos_camaras_activos()
        core.guardar_preferencia(PREF_AVISOS, "1" if activos else "0")
        logging.info("Avisos de cámaras: %s (botón).", "activos" if activos else "en pausa")
        self._refrescar_boton_avisos()

    def _on_camera_stuck(self, camara: dict, ultima) -> None:
        nombre = jarvis_camaras.como_se_llama(camara)
        self._announce(f"{nombre[0].upper()}{nombre[1:]} no detecta nada desde las {ultima:%H:%M}, más de lo normal: "
                       "puede estar trabada. Desenchufala unos segundos y volvela a enchufar.", campana=True)

    def _cerrar_camaras(self) -> None:
        alarmas = self.__dict__.get("_alarmas_camaras")
        if alarmas is not None:
            alarmas.detener()
        frigate = self.__dict__.pop("_frigate", None)
        if frigate is not None:
            frigate.detener()
            try:  # sin esperar: docker sigue solo aunque Jarvis ya se haya cerrado
                import shutil
                import subprocess

                subprocess.Popen([shutil.which("docker") or "docker", "stop", "-t", "15", jarvis_frigate.CONTENEDOR],
                                 creationflags=jarvis_frigate.SIN_VENTANA, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
            except OSError:
                logging.debug("No se pudo detener Frigate.", exc_info=True)
        central = self.__dict__.get("_central_camaras")
        if central is not None:
            try:
                central.cerrar()
            except Exception:
                logging.exception("No se pudieron cerrar las cámaras.")

    # --- Herramientas (hilos de tool_registry) -----------------------------------------------------------

    def _tool_show_cameras(self, camera: str | None = None) -> str:
        return self._request_tool_ui_action("show_cameras", camera)

    def _tool_camera_light(self, on: bool, camera: str | None = None, minutes: int | None = None,
                           seconds: int | None = None) -> str:
        """``seconds`` o ``minutes`` (2026-12-05): una rutina «al detectar a alguien» la prendía y quedaba
        prendida. El usuario eligió 20 s para la suya."""
        plazo = seconds or (minutes * 60 if minutes else 0)
        central = self._camaras()
        respuestas = []
        temporizadores = self.__dict__.setdefault("_apagar_luz", {})
        for camara in self._camaras_elegidas(camera):
            anterior = temporizadores.pop(camara["ip"], None)
            if anterior is not None:
                anterior.cancel()  # otra detección: el plazo vuelve a empezar
            central.luz(camara, bool(on))
            respuestas.append(camara["nombre"])
            if on and plazo:
                def apagar(c=camara) -> None:
                    temporizadores.pop(c["ip"], None)
                    try:
                        central.luz(c, False)
                        logging.info("Luz de %s apagada sola.", c["nombre"])
                    except Exception:
                        logging.exception("No se pudo apagar sola la luz de %s.", c["nombre"])

                temporizador = threading.Timer(plazo, apagar)
                temporizador.daemon = True
                temporizadores[camara["ip"]] = temporizador
                temporizador.start()
        hasta = ""
        if on and plazo:
            hasta = f" por {plazo} segundos" if plazo < 60 or plazo % 60 else                 f" por {plazo // 60} minuto{'s' if plazo != 60 else ''}"
        return f"Luz {'prendida' if on else 'apagada'}{hasta} en {' y '.join(respuestas)}."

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
