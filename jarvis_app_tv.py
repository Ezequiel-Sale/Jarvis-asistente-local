"""Televisor: herramientas (``tv_control``, ``tv_open_app``, ``tv_status``), vinculación desde
Ajustes y el control remoto de la página 📺 TELE y del celular.

Parte de ``JarvisApp`` (jarvis_app.py), que hereda de esta clase. ``self.tv`` es un
``jarvis_tv.ControlTV``; sus avisos de cambio llegan como evento ``tv_state``.
"""

import logging
import threading
import time

import jarvis_adb
import jarvis_routines
import jarvis_tv
import jarvis_tv_eventos

# Nombres de las apps que informa la tele (paquete de Android) → como se dicen.
APPS_CONOCIDAS = {
    "com.google.android.youtube.tv": "YouTube", "com.netflix.ninja": "Netflix",
    "com.disney.disneyplus": "Disney+", "com.amazon.amazonvideo.livingroom": "Prime Video",
    "com.wbd.stream": "Max", "com.hbo.hbonow": "Max", "com.spotify.tv.android": "Spotify",
    "tv.twitch.android.app": "Twitch", "com.crunchyroll.crunchyroid": "Crunchyroll",
    "com.nousguide.android.rbtv": "Red Bull TV", "com.plexapp.android": "Plex",
    "com.google.android.apps.tv.launcherx": "la pantalla de inicio",
    "com.google.android.tvlauncher": "la pantalla de inicio", "com.cbs.ott": "Paramount+",
    "com.apple.atve.androidtv.appletv": "Apple TV", "com.cablevision.flow": "Flow",
    "com.google.android.apps.tv.dreamx": "el protector de pantalla", "com.tcl.tv": "una entrada HDMI",
    "com.android.tv.settings": "la configuración", "com.google.android.youtube.tvkids": "YouTube Kids",
    # Nombre que muestra la tele cuando el paquete no lo dice bien. Los nombres de las demás apps
    # instaladas se ponen en «nombres» de tv.json (carpeta tv/, fuera de git: no se publica qué apps hay).
    "ar.com.flow.androidtv": "Flow", "com.cbs.ca": "Paramount+", "com.google.android.youtube.tvmusic": "YouTube Music",
    "com.google.android.videos": "Google TV", "com.google.android.play.games": "Play Juegos",
}
TEXTOS_TECLA = {
    "mute": "Silencié la tele (o le devolví el sonido).", "play_pause": "Pausé o reanudé la tele.",
    "play": "Le di play en la tele.", "pause": "Pausé la tele.", "stop": "Detuve la reproducción en la tele.",
    "next": "Pasé al siguiente en la tele.", "previous": "Volví al anterior en la tele.",
    "forward": "Adelanté en la tele.", "rewind": "Retrocedí en la tele.", "home": "Fui al inicio en la tele.",
    "back": "Volví atrás en la tele.", "settings": "Abrí el panel de la tele: ahí está Configuración.",
    "input": "Abrí el panel de la tele: ahí están las Entradas.", "channel_up": "Subí de canal.", "channel_down": "Bajé de canal.",
}


# Partes de un paquete que no dicen el nombre de la app (com.ejemplo.tripley.app → «Tripley», no «App»).
_PARTES_GENERICAS = {
    "com", "net", "org", "ar", "br", "es", "mx", "co", "tv", "app", "apps", "android", "androidtv", "atv",
    "mobile", "client", "leanback", "player", "ott", "firetv", "google", "free", "launcher", "main",
}


def nombre_app(paquete: str) -> str:
    if paquete in APPS_CONOCIDAS:
        return APPS_CONOCIDAS[paquete]
    partes = [p for p in paquete.split(".") if p]
    utiles = [p for p in partes if p.casefold() not in _PARTES_GENERICAS]
    nombre = (utiles or partes or [""])[-1]
    return nombre[:1].upper() + nombre[1:]


def etiqueta_app(paquete: str) -> str:
    """Nombre corto para mostrar en el control («Inicio», «Protector de pantalla», «Netflix»)."""
    nombre = nombre_app(paquete)
    for articulo in ("la pantalla de ", "el ", "la ", "una "):
        if nombre.startswith(articulo):
            nombre = nombre[len(articulo):]
            break
    return nombre[:1].upper() + nombre[1:]


def resumen_estado(estado: "jarvis_tv.EstadoTV") -> tuple[str, str, str]:
    """Para la tarjeta de estado del control: (estado corto, detalle, tono: on/off/error)."""
    if not estado.vinculada:
        return "Sin vincular", "Vincúlala en ⚙ Ajustes → Televisor.", "error"
    if estado.esperando_codigo:
        return "Vinculando", "Escribe el código que muestra la tele.", "off"
    if not estado.conectada:
        return "Sin conexión", "Puede estar apagada del todo o sin Wi-Fi.", "error"
    if estado.encendida is False:
        return "Apagada", "En reposo: «Prender» la enciende.", "off"
    partes = []
    if estado.app:
        partes.append(etiqueta_app(estado.app))
    if estado.volumen is not None:
        partes.append(f"Volumen {estado.volumen}" + (" · silenciada" if estado.silenciada else ""))
    return "Encendida", " · ".join(partes), "on"


def describir_estado(estado: "jarvis_tv.EstadoTV") -> str:
    if not estado.vinculada:
        return "La tele no está vinculada todavía (⚙ Ajustes → Televisor → VINCULAR)."
    if not estado.conectada:
        return f"No estoy conectado a {estado.nombre or 'la tele'}: puede estar apagada del todo o sin Wi-Fi."
    if estado.encendida is False:
        return f"{estado.nombre or 'La tele'} está apagada (en reposo)."
    partes = [f"{estado.nombre or 'La tele'} está encendida"]
    if estado.app:
        partes.append(f"con {nombre_app(estado.app)}")
    texto = ", ".join(partes)
    if estado.volumen is not None:
        texto += f"; volumen en {estado.volumen}" + (f" de {estado.volumen_max}" if estado.volumen_max else "")
        if estado.silenciada:
            texto += " (silenciada)"
    return texto + "."


class TvMixin:
    # --- herramientas -------------------------------------------------------------
    def _tool_tv_control(self, action: str, steps: int = 1, level: int | None = None) -> str:
        tv = self.tv
        if action == "power_on":
            return tv.encender()
        if action == "power_off":
            return tv.apagar()
        if action == "set_volume":
            if level is None:
                raise ValueError("Falta el volumen (0 a 100).")
            return tv.fijar_volumen(int(level))
        if action in ("volume_up", "volume_down"):
            pasos = max(1, min(int(steps or 1), jarvis_tv.MAX_PASOS_VOLUMEN))
            tv.tecla(action, pasos)
            return f"{'Subí' if action == 'volume_up' else 'Bajé'} el volumen de la tele ({pasos} pasos)."
        if action.startswith("hdmi"):
            tv.tecla(action)
            return f"Puse la tele en la entrada HDMI {action[4:]}."
        tv.tecla(action)
        return TEXTOS_TECLA.get(action, "Listo.")

    def _tool_tv_open_app(self, app: str) -> str:
        return f"Abrí {self.tv.abrir_app(app)} en la tele."

    def _tool_tv_status(self) -> str:
        if self.tv.estado.vinculada and not self.tv.estado.conectada:
            self.tv.conectar()
        return describir_estado(self.tv.estado)

    _TV_RETRY_MS = 60000

    def _check_tv_connection(self) -> None:
        """Cada minuto, en otro hilo: reconectar la tele si se prendió con su control."""
        if getattr(self, "_closing", False):
            return
        self.root.after(self._TV_RETRY_MS, self._check_tv_connection)
        if getattr(self, "_tv_retry_running", False):
            return
        self._tv_retry_running = True

        def intentar() -> None:
            try:
                self.tv.intentar_en_segundo_plano()
            except Exception:
                logging.debug("Falló el reintento de conexión con la tele.", exc_info=True)
            finally:
                self._tv_retry_running = False

        threading.Thread(target=intentar, name="JarvisTVReintento", daemon=True).start()

    # --- eventos de la tele para las rutinas (jarvis_tv_eventos) ----------------------
    def _tv_eventos(self) -> None:
        """Hilo de Tk, con cada aviso de la tele: dispara las rutinas de lo que cambió."""
        vigia = self.__dict__.get("_vigia_tv")
        if vigia is None:
            vigia = self._vigia_tv = jarvis_tv_eventos.VigiaTV(getattr(self.tv, "nombre_app", nombre_app))
        estado = self.tv.estado
        eventos = vigia.observar(estado.encendida if estado.conectada else None, estado.app)
        self._tv_disparar(eventos)
        if any(disparador == jarvis_routines.DISPARADOR_TELE_ENCENDIDA for disparador, _ in eventos):
            self._tv_uso = None  # recién prendida: se mira de nuevo en qué está
        self._tv_revisar_uso()
        if vigia.pedir_entrada:
            self._tv_preguntar_entrada(recien=True)
        if vigia.en_entrada() and not self.__dict__.get("_tv_repaso_activo"):
            self._tv_repaso_activo = True
            self.root.after(self._TV_REPASO_ENTRADA_MS, self._tv_repasar_entrada)

    # ¿La tele se está usando como monitor? (2026-12-20, pedido del usuario: si no está en HDMI 2, que salte el cartel
    # para desactivar esa pantalla.) ``_tv_uso`` es lo último que se avisó (None: nada todavía).
    _TV_ESPERA_USO_MS = 10_000        # al prenderla o cambiar de entrada pasa por el inicio: se espera a que quede quieta
    _TV_ESPERA_SIN_CONEXION_MS = 180_000  # Jarvis abierto y la tele sin red: está apagada del todo

    def _tv_revisar_uso(self) -> None:
        """Hilo de Tk. Si cambió en qué entrada está (o dejó de estar en una), avisa cuando lleva 10 s así."""
        vigia = self.__dict__.get("_vigia_tv")
        uso = vigia.uso() if vigia is not None else None
        pendiente = self.__dict__.get("_tv_uso_tarea")
        if pendiente is not None:
            if pendiente[1] == uso:
                return  # sigue igual: la espera ya está corriendo
            self.root.after_cancel(pendiente[0])
            self._tv_uso_tarea = None
        if uso is None or uso == self.__dict__.get("_tv_uso"):
            return
        self._tv_uso_tarea = (self.root.after(self._TV_ESPERA_USO_MS, lambda: self._tv_avisar_uso(uso)), uso)

    def _tv_avisar_uso(self, uso: str) -> None:
        self._tv_uso_tarea = None
        antes, self._tv_uso = self.__dict__.get("_tv_uso"), uso
        self._tv_disparar([(jarvis_routines.DISPARADOR_TELE_SIN_ENTRADA, f"{uso}|{'?' if antes is None else antes}")])

    def _tv_sin_conexion(self) -> None:
        """A los 3 minutos de abrir Jarvis sin haber podido hablar con la tele: está apagada del todo."""
        vigia = self.__dict__.get("_vigia_tv")
        if getattr(self, "_closing", False) or not self.tv.estado.vinculada or (vigia is not None and vigia.conocido):
            return
        if self.__dict__.get("_tv_uso") is None:
            self._tv_avisar_uso("")

    # 2026-12-10: la rutina de «HDMI 2» tardaba hasta 80 s. Justo al pasar a la entrada, la tele todavía no
    # tiene la sesión (ADB no sabe cuál es: se reintenta cada segundo) y cambiar de HDMI con el control no
    # cambia la app (se repasaba cada minuto; ahora cada 5 s mientras esté en una entrada).
    _TV_REPASO_ENTRADA_MS = 5000
    _TV_REINTENTOS_ENTRADA = 8

    def _tv_preguntar_entrada(self, recien: bool) -> None:
        """En otro hilo: qué entrada muestra (por ADB) → evento ``tv_entrada``. Solo si hay rutinas de entrada."""
        if self.__dict__.get("_tv_preguntando"):
            if not recien:
                return
        self._tv_preguntando = True

        def preguntar() -> None:
            entrada = None
            try:
                if not any(map(jarvis_routines.hay_rutinas_activas, jarvis_routines.DISPARADORES_TELE_HDMI)):
                    return
                for intento in range(self._TV_REINTENTOS_ENTRADA if recien else 1):
                    if intento:
                        time.sleep(1.0)
                    entrada = self.tv.entrada()
                    if entrada:
                        break
                self.events.put(("tv_entrada", entrada, recien))
            except Exception as error:
                logging.info("No pude saber qué entrada muestra la tele (%s).", error)
                if recien:
                    self.events.put(("tv_entrada", None, True))
            finally:
                self._tv_preguntando = False

        threading.Thread(target=preguntar, name="JarvisTVEntrada", daemon=True).start()

    def _tv_repasar_entrada(self) -> None:
        """Hilo de Tk, cada 5 s mientras la tele muestre una entrada HDMI."""
        vigia = self.__dict__.get("_vigia_tv")
        if getattr(self, "_closing", False) or vigia is None or not vigia.en_entrada():
            self._tv_repaso_activo = False
            return
        self._tv_preguntar_entrada(recien=False)
        self.root.after(self._TV_REPASO_ENTRADA_MS, self._tv_repasar_entrada)

    def _on_tv_entrada(self, entrada: str | None, recien: bool) -> None:
        vigia = self.__dict__.get("_vigia_tv")
        if vigia is not None:
            self._tv_disparar(vigia.entrada_vista(entrada, recien=recien))
            self._tv_revisar_uso()

    def _tv_disparar(self, eventos: list[tuple[str, str]]) -> None:
        for disparador, detalle in eventos:
            if disparador == jarvis_routines.DISPARADOR_TELE_SIN_ENTRADA:
                logging.info("Tele: %s.", f"en {jarvis_routines.texto_entrada(detalle.split('|')[0])}"
                             if detalle.split("|")[0] else "sin usar ninguna entrada HDMI")
                self._handle_device_event(disparador, detalle)
                continue
            texto = jarvis_routines.describir_disparador(disparador, "", (), (detalle.split("|")[0],) if detalle else ())
            if disparador == jarvis_routines.DISPARADOR_TELE_ENTRADA and detalle.endswith("|" + jarvis_tv_eventos.INICIAL):
                logging.info("Tele: ya estaba en %s.", jarvis_routines.texto_entrada(detalle.split("|")[0]))
                self._handle_device_event(disparador, detalle.split("|")[0], solo_monitores=True)
                continue
            logging.info("Tele: %s.", texto)
            self._handle_device_event(disparador, detalle)

    # --- control remoto (página 📺 TELE y celular) ----------------------------------
    def _tv_button(self, accion: str) -> None:
        """Botón del control: por el registro de herramientas, en otro hilo."""
        if accion.startswith("app:"):
            herramienta, argumentos = "tv_open_app", {"app": accion[4:]}
        else:
            herramienta, argumentos = "tv_control", {"action": accion}

        def ejecutar() -> None:
            try:
                self.tool_registry.execute(herramienta, argumentos, confirmed=True, origin="control")
            except Exception as error:
                self.events.put(("tv_error", str(error)))

        threading.Thread(target=ejecutar, name="JarvisTVBoton", daemon=True).start()

    def _tv_for_mobile(self) -> dict:
        datos = self.tv.estado.como_dict()
        datos["appName"] = etiqueta_app(self.tv.estado.app)
        datos["apps"] = [{"id": clave, "name": nombre} for clave, nombre in self.tv.apps()]
        return datos

    def _tv_action_from_mobile(self, accion: str) -> str:
        if accion.startswith("app:"):
            return str(self.tool_registry.execute("tv_open_app", {"app": accion[4:]}, confirmed=True, origin="celular"))
        return str(self.tool_registry.execute("tv_control", {"action": accion}, confirmed=True, origin="celular"))

    # --- vincular desde Ajustes ---------------------------------------------------------
    def _tv_search(self) -> None:
        self._set_status("BUSCANDO LA TELE…", self._tv_color())

        def buscar() -> None:
            try:
                encontradas = jarvis_tv.buscar()
            except Exception as error:
                logging.exception("No se pudo buscar la tele.")
                self.events.put(("tv_error", f"No pude buscar la tele: {error}"))
                return
            if not encontradas:
                self.events.put(("tv_error", "No encontré ninguna tele Google TV en la red. ¿Está encendida?"))
                return
            nombre, ip = encontradas[0]
            self.tv.elegir(ip, nombre)
            self.events.put(("tv_info", f"Encontré «{nombre}» ({ip}). Pulsa VINCULAR para conectarla."))

        threading.Thread(target=buscar, name="JarvisTVBuscar", daemon=True).start()

    def _tv_pair_start(self) -> None:
        def empezar() -> None:
            try:
                self.tv.iniciar_vinculacion()
                self.events.put(("tv_info", "La tele muestra un código de 6 caracteres: escríbelo y pulsa CONFIRMAR."))
            except Exception as error:
                self.events.put(("tv_error", str(error)))

        threading.Thread(target=empezar, name="JarvisTVVincular", daemon=True).start()

    def _tv_pair_finish(self) -> None:
        codigo = self.tv_code_entry.get()

        def terminar() -> None:
            try:
                self.tv.terminar_vinculacion(codigo)
                self.events.put(("tv_info", "¡Listo! La tele quedó vinculada con Jarvis."))
            except Exception as error:
                self.events.put(("tv_error", str(error)))

        threading.Thread(target=terminar, name="JarvisTVCodigo", daemon=True).start()

    def _tv_forget(self) -> None:
        self.tv.olvidar()
        self._refresh_tv_views()

    def _tv_color(self):
        from jarvis_theme import CYAN

        return CYAN

    def _refresh_tv_views(self) -> None:
        """Hilo de Tk: actualiza el estado en Ajustes y en la página 📺 TELE."""
        estado = self.tv.estado
        texto = describir_estado(estado)
        if estado.esperando_codigo:
            texto = "Esperando el código que muestra la tele…"
        etiqueta = getattr(self, "tv_settings_status", None)
        if etiqueta is not None:
            try:
                etiqueta.configure(text=texto + ("\n" + jarvis_adb.describir(estado.adb) if estado.vinculada else ""))
            except Exception:
                pass
        apps = getattr(self, "_render_tv_apps", None)
        if apps is not None:
            try:
                apps(self.tv.apps())
            except Exception:
                logging.debug("No se pudieron dibujar las apps de la tele.", exc_info=True)
        pintar = getattr(self, "_paint_tv_status", None)
        if pintar is not None:
            try:
                pintar(estado.nombre or "La tele", *resumen_estado(estado))
            except Exception:
                logging.debug("No se pudo pintar el estado de la tele.", exc_info=True)
