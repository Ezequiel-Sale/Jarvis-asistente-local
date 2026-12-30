"""Focos inteligentes (AURA, 2026-12-15): herramientas ``lights_control``, ``lights_status`` y
``lights_discover``, y lo que necesita la vista AURA → Luces (``jarvis_ui_luces``).

Parte de ``JarvisApp`` (jarvis_app.py), que hereda de esta clase. La lógica está en ``jarvis_focos`` (control),
``jarvis_focos_musica`` (sincronizar con la música) y ``jarvis_focos_nube`` (buscar focos nuevos). Todo lo que
habla con los focos corre en otro hilo; los resultados vuelven como eventos ``luces_lista`` (recién abierta: qué luces
hay), ``luces_foco`` (contestó una), ``luces_datos`` (todas), ``luces_info`` y ``luces_error`` (``_on_luces_evento``), sin
tocar Tk desde el hilo. Lo que se toca se pinta en el momento (``_luces_anticipar``); una lectura empezada antes de la orden
no lo pisa (``jarvis_lecturas``) [2026-12-30].
"""

import logging
import threading
import time

import jarvis_core as core
import jarvis_focos
import jarvis_focos_juego
import jarvis_focos_musica
import jarvis_focos_nube
import jarvis_lecturas
import jarvis_ventiladores


ESPERA_CELULAR_S = 2.5  # lo que el celular espera a las luces y los enchufes que no contestan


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
        self._luces_refrescar_vista(self._luces_tocadas({"action": action, "light": light}))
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
                jarvis_ventiladores.MOTOR.al_cambiar = lambda: self._luces_refrescar_vista([jarvis_ventiladores.ID])
                jarvis_ventiladores.MOTOR.al_fallar = lambda texto: self.events.put(("service_alert", texto))
                jarvis_ventiladores.MOTOR.restaurar()
        except Exception:
            logging.warning("No se pudieron reponer las luces de los ventiladores.", exc_info=True)

    # --- Vista AURA → Luces ----------------------------------------------------------------------------
    _luces_lecturas = jarvis_lecturas.Lecturas("JarvisLucesLeer")  # hay un solo Jarvis

    def _luces_tocadas(self, argumentos: dict) -> list[str]:
        """Las luces que cambia esa orden; ante la duda (la música, un nombre que no está), todas."""
        lista = jarvis_focos.cargar()
        if not str(argumentos.get("action") or "").startswith(("music", "game")):
            try:
                return [f.id for f in jarvis_focos.elegir(argumentos.get("light"), lista)]
            except (jarvis_focos.FocosNoConfigurados, jarvis_focos.FocoNoEncontrado):
                pass
        return [f.id for f in lista]

    def _luces_refrescar_vista(self, tocadas: list[str] | None = None) -> None:
        """Desde cualquier hilo: esas luces cambiaron (None: puede haber sido cualquiera). Si la vista de Luces existe,
        que se vuelva a leer."""
        self._luces_lecturas.invalidar([f.id for f in jarvis_focos.cargar()] if tocadas is None else tocadas)
        if self.__dict__.get("_vista_luces") is not None:
            self.events.put(("luces_refrescar",))

    def _luces_en_hilo(self, trabajo, nombre: str = "JarvisLuces", solo: list[str] | None = None) -> None:
        """Hace el trabajo y después lee las luces (``solo``: esas, las que cambió)."""
        self._luces_leyendo = self.__dict__.get("_luces_leyendo", 0) + 1  # siempre desde el hilo de Tk

        def correr() -> None:
            try:
                texto = trabajo()
                if isinstance(texto, str) and texto:
                    self.events.put(("luces_info", texto))
            except Exception as error:
                logging.info("Luces: %s", error)
                self.events.put(("luces_error", str(error)))
            try:
                if not self.__dict__.get("_luces_ultimos"):  # la primera vez: ya se ve qué luces hay
                    self.events.put(("luces_lista", self._luces_leer(solo=[])))
                self.events.put(("luces_datos", self._luces_leer(
                    solo=solo, al_leer=lambda item: self.events.put(("luces_foco", item)))))
            except Exception:
                logging.exception("No se pudo leer el estado de las luces.")
            finally:
                self.events.put(("luces_leidas",))

        threading.Thread(target=correr, name=nombre, daemon=True).start()

    def _luces_leer(self, solo: list[str] | None = None, al_leer=None, espera: float | None = None) -> dict:
        """Estado de cada foco (bloquea: desde un hilo). Se leen todos a la vez y ``al_leer(item)`` avisa apenas contesta
        cada uno. A los que no se leyó (no están en ``solo``, o no llegaron en ``espera`` segundos) les queda la
        ``version`` ``SIN_LEER``: valen los datos de antes."""
        sincro = jarvis_focos_musica.SINCRO
        if sincro.al_cambiar is None:
            sincro.al_cambiar = self._luces_refrescar_vista
        lista = jarvis_focos.cargar()
        por_id = {f.id: f for f in lista}

        def leer_uno(clave: str) -> dict:
            try:
                return {"estado": jarvis_focos.estado(por_id[clave], focos=lista), "error": None}
            except RuntimeError as error:
                return {"estado": None, "error": str(error)}

        def armar(clave: str, version: int, dato: dict | None) -> dict:
            foco = por_id[clave]
            return {"id": clave, "nombre": foco.nombre, "lugar": foco.lugar, "version": version,
                    **(dato or {"estado": None, "error": None})}

        leidas = self._luces_lecturas.leer(
            [i for i in por_id if solo is None or i in solo], leer_uno, espera=espera,
            sin_esperar=[i for i in por_id if jarvis_focos.callado(i)] if espera is not None else (),
            al_leer=(lambda clave, version, dato: al_leer(armar(clave, version, dato))) if al_leer else None)
        resultado = [armar(i, *leidas.get(i, (jarvis_lecturas.SIN_LEER, None))) for i in por_id]
        con_musica = sincro.activa and sincro.guion is None
        elegidas = [f.id for f in sincro.focos] if con_musica else [f.id for f in lista if f.musica] or [f.id for f in lista]
        return {"focos": resultado, "nube": jarvis_focos_nube.configurada(),
                "musica": {"activa": sincro.activa, "focos": [f.id for f in sincro.focos] if sincro.activa else [],
                           "elegidas": elegidas, "estilo": sincro.estilo, "error": sincro.error,
                           "juego": sincro.guion.nombre if sincro.activa and sincro.guion is not None else None}}

    def _luces_cargar(self) -> None:
        self._luces_en_hilo(lambda: None, "JarvisLucesLeer")

    def _luces_ejecutar(self, argumentos: dict) -> None:
        """Una orden tocada en la vista o en la habitación en 3D (hilo de Tk): se pinta ya y se manda."""
        tocadas = self._luces_tocadas(argumentos)
        self._luces_lecturas.ordenar(tocadas)
        self._luces_anticipar(argumentos, tocadas)

        def ordenar() -> str:
            try:
                return str(self.tool_registry.execute("lights_control", argumentos, confirmed=True, origin="control"))
            finally:
                self._luces_lecturas.terminar(tocadas)

        self._luces_en_hilo(ordenar, solo=tocadas)

    def _luces_anticipar(self, argumentos: dict, tocadas: list[str]) -> None:
        datos = self._luces_a_la_vista()
        if datos is None:
            return
        for item in datos.get("focos") or []:
            if item["id"] in tocadas and item.get("estado") and not item.get("error"):
                item["estado"] = jarvis_focos.anticipar(item["estado"], argumentos)
        self._luces_pintar(datos)

    def _luces_a_la_vista(self) -> dict | None:
        vista = self.__dict__.get("_vista_luces")
        return self.__dict__.get("_luces_ultimos") or (vista.datos if vista is not None else None)

    def _luces_pintar(self, datos: dict) -> None:
        """La vista, las insignias de AURA y la habitación en 3D muestran lo mismo."""
        import jarvis_ui_aura

        jarvis_ui_aura.pintar_insignias(self, datos.get("focos") or [])
        pintar_habitacion = getattr(self, "_habitacion_pintar_estado", None)
        if callable(pintar_habitacion):
            pintar_habitacion()
        vista = self.__dict__.get("_vista_luces")
        if vista is not None:
            vista.pintar(datos)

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
        datos = self._luces_leer(espera=ESPERA_CELULAR_S)
        jarvis_lecturas.completar(datos["focos"], (self.__dict__.get("_luces_ultimos") or {}).get("focos"))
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
        return str(self.tool_registry.execute("lights_control", argumentos, confirmed=True, origin="celular"))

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
            # Aunque se esté leyendo: esa lectura puede ser de antes del cambio. A la que todavía sirve se la reusa.
            self._luces_cargar()
            return
        if evento[0] == "luces_leidas":
            self._luces_leyendo -= 1
            return
        if evento[0] == "luces_foco":
            item, datos = evento[1], self._luces_a_la_vista()
            previo = next((f for f in (datos or {}).get("focos") or [] if f["id"] == item["id"]), None)
            if previo is not None and self._luces_lecturas.vigente(item["id"], item["version"]):
                nuevo = {"estado": item["estado"], "error": item["error"]}
                if nuevo != {clave: previo.get(clave) for clave in nuevo}:
                    previo.update(nuevo)
                    self._luces_pintar(datos)
            return
        if evento[0] == "luces_datos":
            previos = (self._luces_a_la_vista() or {}).get("focos") or []
            jarvis_lecturas.fusionar(evento[1]["focos"], previos, self._luces_lecturas)
            self._luces_ultimos = evento[1]
            self._luces_ultimos_momento = time.time()  # AURA → Energía los usa si son recientes
            self._luces_pintar(evento[1])
            return
        if vista is None:
            return
        if evento[0] == "luces_lista":
            if not vista.datos.get("focos"):
                vista.pintar(evento[1])
        elif evento[0] == "luces_info":
            vista.mostrar(evento[1])
        elif evento[0] == "luces_error":
            vista.mostrar_error(evento[1])
