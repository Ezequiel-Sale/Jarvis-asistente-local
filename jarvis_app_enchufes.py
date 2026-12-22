"""Enchufes inteligentes (AURA → Enchufes, 2026-12-16): herramientas ``plugs_control`` y ``plugs_status``, lo que
necesita la vista (``jarvis_ui_enchufes``) y ``/api/plugs`` del celular.

Parte de ``JarvisApp`` (jarvis_app.py), que hereda de esta clase. La lógica está en ``jarvis_enchufes``; los
enchufes nuevos se suman con «Buscar aparatos nuevos» (``lights_discover``, ``jarvis_focos_nube``), igual que los
focos. Todo lo que habla con los enchufes corre en otro hilo; los resultados vuelven como eventos
``enchufes_datos``, ``enchufes_info`` y ``enchufes_error`` (``_on_enchufes_evento``), sin tocar Tk desde el hilo.
"""

import logging
import threading

import jarvis_consumo
import jarvis_enchufes
import jarvis_focos_nube


class EnchufesMixin:
    # --- Herramientas ----------------------------------------------------------------------------------
    def _tool_plugs_control(self, action: str, plug: str | None = None, minutes: int | None = None) -> str:
        try:
            texto = jarvis_enchufes.controlar(action, plug, minutos=minutes)
        except (jarvis_enchufes.EnchufesNoConfigurados, jarvis_enchufes.EnchufeNoEncontrado) as error:
            raise RuntimeError(str(error)) from error
        self._enchufes_refrescar_vista()
        return texto

    def _tool_plugs_status(self, plug: str | None = None) -> str:
        try:
            return jarvis_enchufes.describir_estado(plug)
        except (jarvis_enchufes.EnchufesNoConfigurados, jarvis_enchufes.EnchufeNoEncontrado) as error:
            raise RuntimeError(str(error)) from error

    def _iniciar_consumo(self) -> None:
        """Anota el consumo de cada enchufe una vez por minuto, para «Última hora»."""
        try:
            self.consumo = jarvis_consumo.Consumo()
            vigia = jarvis_consumo.Vigia(self.consumo, lambda disparador, detalle: self.events.put(
                ("device_event", disparador, detalle)))  # las rutinas de consumo, como los demás eventos
            self.consumo_registrador = jarvis_consumo.Registrador(self.consumo, vigia)
            self.consumo_registrador.iniciar()
        except Exception:
            logging.exception("No se pudo abrir el registro del consumo de los enchufes.")
            self.consumo = None

    # --- Vista AURA → Enchufes -------------------------------------------------------------------------
    def _enchufes_refrescar_vista(self) -> None:
        """Desde cualquier hilo: si la vista de Enchufes existe, que se vuelva a leer."""
        if self.__dict__.get("_vista_enchufes") is not None:
            self.events.put(("enchufes_refrescar",))

    def _enchufes_en_hilo(self, trabajo, nombre: str = "JarvisEnchufes") -> None:
        def correr() -> None:
            self._enchufes_leyendo = True
            try:
                texto = trabajo()
                if isinstance(texto, str) and texto:
                    self.events.put(("enchufes_info", texto))
            except Exception as error:
                logging.info("Enchufes: %s", error)
                self.events.put(("enchufes_error", str(error)))
            try:
                self.events.put(("enchufes_datos", self._enchufes_leer()))
            except Exception:
                logging.exception("No se pudo leer el estado de los enchufes.")
            finally:
                self._enchufes_leyendo = False

        threading.Thread(target=correr, name=nombre, daemon=True).start()

    def _enchufes_leer(self) -> dict:
        """Estado y consumo de cada enchufe (bloquea: desde un hilo)."""
        lista = jarvis_enchufes.cargar()
        consumo = self.__dict__.get("consumo")
        resultado = []
        for enchufe in lista:
            item = {"id": enchufe.id, "nombre": enchufe.nombre, "lugar": enchufe.lugar, "estado": None, "error": None, "hora": [],
                    "solo_medir": enchufe.solo_medir, "aparato": enchufe.aparato}
            try:
                item["estado"] = jarvis_enchufes.estado(enchufe, enchufes=lista)
            except RuntimeError as error:
                item["error"] = str(error)
            if consumo is not None:
                try:
                    item["hora"] = consumo.ultima_hora(enchufe.id)
                except Exception:
                    logging.debug("No se pudo leer el consumo de la última hora.", exc_info=True)
            resultado.append(item)
        return {"enchufes": resultado, "nube": jarvis_focos_nube.configurada()}

    def _enchufes_cargar(self) -> None:
        self._enchufes_en_hilo(lambda: None, "JarvisEnchufesLeer")

    def _enchufes_ejecutar(self, argumentos: dict) -> None:
        self._enchufes_en_hilo(lambda: str(self.tool_registry.execute("plugs_control", argumentos, confirmed=True,
                                                                      origin="control")))

    def _enchufes_buscar(self) -> None:
        def buscar() -> str:
            texto = str(self.tool_registry.execute("lights_discover", {}, confirmed=True, origin="control"))
            self._luces_refrescar_vista()
            return texto

        self._enchufes_en_hilo(buscar, "JarvisEnchufesBuscar")

    def _enchufes_editar(self, enchufe_id: str, nombre: str, lugar: str, solo_medir: bool | None = None,
                         aparato: str | None = None) -> None:
        def editar() -> str:
            antes = next((e for e in jarvis_enchufes.cargar() if e.id == enchufe_id), None)
            enchufe = jarvis_enchufes.editar(enchufe_id, nombre=nombre, lugar=lugar, solo_medir=solo_medir, aparato=aparato)
            texto = f"Guardé «{enchufe.nombre}»" + (f" en {enchufe.lugar}." if enchufe.lugar else ".")
            if enchufe.solo_medir and not (antes and antes.solo_medir):
                # Al marcarlo «solo para medir» (lo pide el usuario en ⚙): que vuelva prendido después de un corte de luz.
                try:
                    texto += " " + jarvis_enchufes.al_volver_la_luz(enchufe.id, "on")
                except Exception as error:
                    texto += f" No pude dejarlo prendido para cuando vuelva la luz ({error}): cambialo en Smart Life."
            return texto

        self._enchufes_en_hilo(editar)

    def _enchufes_quitar(self, enchufe_id: str) -> None:
        def quitar() -> str:
            jarvis_enchufes.quitar(enchufe_id)
            return "Quité el enchufe de Jarvis."

        self._enchufes_en_hilo(quitar)

    # La vista se relee sola cada 5 s mientras se ve (el consumo cambia).
    INTERVALO_ENCHUFES_MS = 5_000

    def _enchufes_seguir(self) -> None:
        if getattr(self, "_closing", False) or self.__dict__.get("_current_page") != "enchufes":
            self._enchufes_siguiendo = False
            return
        if not self.__dict__.get("_enchufes_leyendo"):
            self._enchufes_cargar()
        self.root.after(self.INTERVALO_ENCHUFES_MS, self._enchufes_seguir)

    def _enchufes_entrar(self) -> None:
        if not self.__dict__.get("_enchufes_siguiendo"):
            self._enchufes_siguiendo = True
            self._enchufes_seguir()

    def _on_enchufes_evento(self, evento: tuple) -> None:
        vista = self.__dict__.get("_vista_enchufes")
        if evento[0] == "enchufes_refrescar":
            if not self.__dict__.get("_enchufes_leyendo"):
                self._enchufes_cargar()
            return
        if evento[0] == "enchufes_datos":
            self._enchufes_ultimos = evento[1]  # también los pinta la habitación en 3D
            pintar_habitacion = getattr(self, "_habitacion_pintar_estado", None)
            if callable(pintar_habitacion):
                pintar_habitacion()
        if vista is None:
            return
        if evento[0] == "enchufes_datos":
            vista.pintar(evento[1])
        elif evento[0] == "enchufes_info":
            vista.mostrar(evento[1])
        elif evento[0] == "enchufes_error":
            vista.mostrar_error(evento[1])

    # --- App del celular: AURA → Enchufes (``/api/plugs``) ----------------------------------------------
    def _plugs_for_mobile(self) -> dict:
        """Lo que pinta la pestaña Enchufes del celular (corre en el hilo HTTP: bloquea mientras los lee)."""
        datos = self._enchufes_leer()
        return {"plugs": [{"id": e["id"], "name": e["nombre"], "place": e["lugar"], "state": e["estado"],
                           "error": e["error"], "hour": e.get("hora") or [], "measureOnly": bool(e.get("solo_medir")),
                           "device": e.get("aparato") or ""} for e in datos["enchufes"]],
                "cloud": datos["nube"]}

    def _plugs_action_from_mobile(self, argumentos: dict) -> str:
        texto = str(self.tool_registry.execute("plugs_control", argumentos, confirmed=True, origin="celular"))
        self._enchufes_refrescar_vista()
        return texto
