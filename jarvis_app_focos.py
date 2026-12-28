"""Focos inteligentes (AURA, 2026-12-15): herramientas ``lights_control``, ``lights_status`` y
``lights_discover``, y lo que necesita la vista AURA → Luces (``jarvis_ui_luces``).

Parte de ``JarvisApp`` (jarvis_app.py), que hereda de esta clase. La lógica está en ``jarvis_focos`` (control),
``jarvis_focos_musica`` (sincronizar con la música) y ``jarvis_focos_nube`` (buscar focos nuevos). Todo lo que
habla con los focos corre en otro hilo; los resultados vuelven como eventos ``luces_datos``, ``luces_info`` y
``luces_error`` (``_on_luces_evento``), sin tocar Tk desde el hilo.
"""

import logging
import threading
import time

import jarvis_core as core
import jarvis_focos
import jarvis_focos_juego
import jarvis_focos_musica
import jarvis_focos_nube
import jarvis_ventiladores


class FocosMixin:
    # --- Herramientas ----------------------------------------------------------------------------------
    def _tool_lights_control(self, action: str, light: str | None = None, level: int | None = None,
                             color: str | None = None, temperature: int | None = None, scene: str | None = None,
                             speed: int | None = None, minutes: int | None = None, enabled: bool | None = None,
                             style: str | None = None) -> str:
        try:
            texto = jarvis_focos.controlar(action, light, nivel=level, color=color, temperatura=temperature,
                                           escena=scene, velocidad=speed, minutos=minutes, activado=enabled,
                                           estilo=style)
        except (jarvis_focos.FocosNoConfigurados, jarvis_focos.FocoNoEncontrado) as error:
            raise RuntimeError(str(error)) from error
        if action == "game" and enabled is not False:  # pedirlo también lo deja activado para las próximas veces
            core.guardar_preferencia(jarvis_focos_juego.PREF_LUCES, "1")
        self._luces_refrescar_vista()
        return texto

    def _tool_lights_status(self, light: str | None = None) -> str:
        try:
            return jarvis_focos.describir_estado(light)
        except (jarvis_focos.FocosNoConfigurados, jarvis_focos.FocoNoEncontrado) as error:
            raise RuntimeError(str(error)) from error

    def _tool_lights_discover(self) -> str:
        texto = jarvis_focos_nube.buscar_nuevos()  # también suma los enchufes (2026-12-16)
        self._luces_refrescar_vista()
        refrescar_enchufes = getattr(self, "_enchufes_refrescar_vista", None)
        if callable(refrescar_enchufes):
            refrescar_enchufes()
        return texto

    def _restaurar_ventiladores(self) -> None:
        """Al arrancar: las luces de los ventiladores como quedaron la última vez (la placa vuelve a las de fábrica cada
        vez que se apaga la PC)."""
        try:
            if any(f.es_placa for f in jarvis_focos.cargar()):
                jarvis_ventiladores.MOTOR.al_cambiar = self._luces_refrescar_vista
                jarvis_ventiladores.MOTOR.al_fallar = lambda texto: self.events.put(("service_alert", texto))
                jarvis_ventiladores.MOTOR.restaurar()
        except Exception:
            logging.warning("No se pudieron reponer las luces de los ventiladores.", exc_info=True)

    # --- Vista AURA → Luces ----------------------------------------------------------------------------
    def _luces_refrescar_vista(self) -> None:
        """Desde cualquier hilo: si la vista de Luces existe, que se vuelva a leer."""
        if self.__dict__.get("_vista_luces") is not None:
            self.events.put(("luces_refrescar",))

    def _luces_en_hilo(self, trabajo, nombre: str = "JarvisLuces") -> None:
        def correr() -> None:
            self._luces_leyendo = True
            try:
                texto = trabajo()
                if isinstance(texto, str) and texto:
                    self.events.put(("luces_info", texto))
            except Exception as error:
                logging.info("Luces: %s", error)
                self.events.put(("luces_error", str(error)))
            try:
                self.events.put(("luces_datos", self._luces_leer()))
            except Exception:
                logging.exception("No se pudo leer el estado de las luces.")
            finally:
                self._luces_leyendo = False

        threading.Thread(target=correr, name=nombre, daemon=True).start()

    def _luces_leer(self) -> dict:
        """Estado de cada foco (bloquea: desde un hilo)."""
        sincro = jarvis_focos_musica.SINCRO
        if sincro.al_cambiar is None:
            sincro.al_cambiar = self._luces_refrescar_vista
        lista = jarvis_focos.cargar()
        resultado = []
        for foco in lista:
            item = {"id": foco.id, "nombre": foco.nombre, "lugar": foco.lugar, "estado": None, "error": None}
            try:
                item["estado"] = jarvis_focos.estado(foco, focos=lista)
            except RuntimeError as error:
                item["error"] = str(error)
            resultado.append(item)
        con_musica = sincro.activa and sincro.guion is None
        elegidas = [f.id for f in sincro.focos] if con_musica else [f.id for f in lista if f.musica] or [f.id for f in lista]
        return {"focos": resultado, "nube": jarvis_focos_nube.configurada(),
                "musica": {"activa": sincro.activa, "focos": [f.id for f in sincro.focos] if sincro.activa else [],
                           "elegidas": elegidas, "estilo": sincro.estilo, "error": sincro.error,
                           "juego": sincro.guion.nombre if sincro.activa and sincro.guion is not None else None}}

    def _luces_cargar(self) -> None:
        self._luces_en_hilo(lambda: None, "JarvisLucesLeer")

    def _luces_ejecutar(self, argumentos: dict) -> None:
        self._luces_en_hilo(lambda: str(self.tool_registry.execute("lights_control", argumentos, confirmed=True,
                                                                   origin="control")))

    def _luces_buscar(self) -> None:
        def buscar() -> None:
            return str(self.tool_registry.execute("lights_discover", {}, confirmed=True, origin="control"))

        self._luces_en_hilo(buscar, "JarvisLucesBuscar")

    def _luces_guardar_cuenta(self, access_id: str, secreto: str, region: str) -> None:
        jarvis_focos_nube.guardar_credenciales(access_id, secreto, region)  # ValueError: lo muestra el diálogo
        logging.info("Cuenta de Tuya guardada (región %s).", region)
        vista = self.__dict__.get("_vista_luces")
        if vista is not None:
            vista.mostrar("Cuenta de Tuya guardada. Buscando focos… (unos 20 s)")
        self._luces_buscar()

    def _luces_editar(self, foco_id: str, nombre: str, lugar: str) -> None:
        def editar() -> None:
            foco = jarvis_focos.editar(foco_id, nombre=nombre, lugar=lugar)
            return f"Guardé «{foco.nombre}»" + (f" en {foco.lugar}." if foco.lugar else ".")

        self._luces_en_hilo(editar)

    def _luces_quitar(self, foco_id: str) -> None:
        def quitar() -> None:
            jarvis_focos_musica.SINCRO.soltar([f for f in jarvis_focos.cargar() if f.id == foco_id])
            jarvis_focos.quitar(foco_id)
            return "Quité el foco de Jarvis."

        self._luces_en_hilo(quitar)

    # --- App del celular: AURA → Luces (``/api/lights``) -------------------------------------------------
    def _lights_for_mobile(self) -> dict:
        """Lo que pinta la pestaña Luces del celular (corre en el hilo HTTP: bloquea mientras lee los focos)."""
        datos = self._luces_leer()
        return {
            "lights": [{"id": f["id"], "name": f["nombre"], "place": f["lugar"], "state": f["estado"],
                        "error": f["error"]} for f in datos["focos"]],
            "music": {"active": datos["musica"]["activa"], "lights": datos["musica"]["focos"],
                      "chosen": datos["musica"]["elegidas"],
                      "game": datos["musica"].get("juego"), "style": datos["musica"]["estilo"], "styles": [
                          {"key": k, "name": jarvis_focos_musica.NOMBRES_ESTILO[k]} for k in jarvis_focos_musica.ESTILOS]},
            "scenes": [{"key": n, "name": jarvis_focos.NOMBRES_ESCENA[n], "effect": n in jarvis_focos.EFECTOS,
                        "colors": jarvis_focos.colores_escena(n), "fan": jarvis_ventiladores.escena_para_celular(n)}
                       for n in jarvis_focos.TODAS_LAS_ESCENAS],
            "routes": jarvis_ventiladores.recorridos_para_celular(),
            "colors": [{"name": n, "hex": "#%02x%02x%02x" % rgb} for n, rgb in jarvis_focos.COLORES.items()
                       if n not in ("morado", "cian")],
            "cloud": datos["nube"],
        }

    def _lights_action_from_mobile(self, argumentos: dict) -> str:
        texto = str(self.tool_registry.execute("lights_control", argumentos, confirmed=True, origin="celular"))
        self._luces_refrescar_vista()
        return texto

    # La insignia de AURA (siempre a la vista) muestra cuántas luces hay prendidas y de qué color: se lee al
    # arrancar, cada minuto y después de cada orden a las luces (``luces_refrescar``).
    INTERVALO_INSIGNIA_MS = 60_000

    def _check_lights(self) -> None:
        if getattr(self, "_closing", False):
            return
        try:
            if jarvis_focos.cargar() and not self.__dict__.get("_luces_leyendo"):
                self._luces_cargar()
        except Exception:
            logging.debug("No se pudo revisar las luces para la insignia de AURA.", exc_info=True)
        self.root.after(self.INTERVALO_INSIGNIA_MS, self._check_lights)

    def _on_luces_evento(self, evento: tuple) -> None:
        vista = self.__dict__.get("_vista_luces")
        if evento[0] == "luces_refrescar":
            if not self.__dict__.get("_luces_leyendo"):
                self._luces_cargar()
            return
        if evento[0] == "luces_datos":
            import jarvis_ui_aura

            jarvis_ui_aura.pintar_insignias(self, evento[1].get("focos") or [])
            self._luces_ultimos = evento[1]  # también los pinta la habitación en 3D
            self._luces_ultimos_momento = time.time()  # y AURA → Energía los usa si son recientes
            pintar_habitacion = getattr(self, "_habitacion_pintar_estado", None)
            if callable(pintar_habitacion):
                pintar_habitacion()
        if vista is None:
            return
        if evento[0] == "luces_datos":
            vista.pintar(evento[1])
        elif evento[0] == "luces_info":
            vista.mostrar(evento[1])
        elif evento[0] == "luces_error":
            vista.mostrar_error(evento[1])
