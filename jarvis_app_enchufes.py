"""Enchufes inteligentes (AURA → Enchufes, 2026-12-16): herramientas ``plugs_control`` y ``plugs_status``, lo que
necesita la vista (``jarvis_ui_enchufes``) y ``/api/plugs`` del celular.

Parte de ``JarvisApp`` (jarvis_app.py), que hereda de esta clase. La lógica está en ``jarvis_enchufes``; los
enchufes nuevos se suman con «Buscar aparatos nuevos» (``lights_discover``, ``jarvis_focos_nube``), igual que los
focos. Todo lo que habla con los enchufes corre en otro hilo; los resultados vuelven como eventos ``enchufes_*``
(``_on_enchufes_evento``), sin tocar Tk desde el hilo, igual que las luces (``jarvis_app_focos``): cada uno se pinta apenas
contesta y una lectura empezada antes de una orden no pisa lo que se acaba de tocar (``jarvis_lecturas``) [2026-12-30].
"""

import logging
import threading

import jarvis_consumo
import jarvis_enchufes
import jarvis_focos_nube
import jarvis_lecturas
from jarvis_app_focos import ESPERA_CELULAR_S


class EnchufesMixin:
    # --- Herramientas ----------------------------------------------------------------------------------
    def _tool_plugs_control(self, action: str, plug: str | None = None, minutes: int | None = None) -> str:
        try:
            texto = jarvis_enchufes.controlar(action, plug, minutos=minutes)
        except (jarvis_enchufes.EnchufesNoConfigurados, jarvis_enchufes.EnchufeNoEncontrado) as error:
            raise RuntimeError(str(error)) from error
        self._enchufes_refrescar_vista(self._enchufes_tocados({"plug": plug}))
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
    _enchufes_lecturas = jarvis_lecturas.Lecturas("JarvisEnchufesLeer")  # hay un solo Jarvis

    def _enchufes_tocados(self, argumentos: dict) -> list[str]:
        """Los enchufes que cambia esa orden; ante la duda, todos."""
        lista = jarvis_enchufes.cargar()
        try:
            return [e.id for e in jarvis_enchufes.elegir(argumentos.get("plug"), lista)]
        except (jarvis_enchufes.EnchufesNoConfigurados, jarvis_enchufes.EnchufeNoEncontrado):
            return [e.id for e in lista]

    def _enchufes_refrescar_vista(self, tocados: list[str] | None = None) -> None:
        """Desde cualquier hilo: esos enchufes cambiaron (None: pudo ser cualquiera). Si la vista de Enchufes existe, que
        se vuelva a leer."""
        self._enchufes_lecturas.invalidar([e.id for e in jarvis_enchufes.cargar()] if tocados is None else tocados)
        if self.__dict__.get("_vista_enchufes") is not None:
            self.events.put(("enchufes_refrescar",))

    def _enchufes_en_hilo(self, trabajo, nombre: str = "JarvisEnchufes", solo: list[str] | None = None) -> None:
        """Hace el trabajo y después lee los enchufes (``solo``: esos, los que cambió)."""
        self._enchufes_leyendo = self.__dict__.get("_enchufes_leyendo", 0) + 1  # siempre desde el hilo de Tk

        def correr() -> None:
            try:
                texto = trabajo()
                if isinstance(texto, str) and texto:
                    self.events.put(("enchufes_info", texto))
            except Exception as error:
                logging.info("Enchufes: %s", error)
                self.events.put(("enchufes_error", str(error)))
            try:
                if not self.__dict__.get("_enchufes_ultimos"):  # la primera vez: ya se ve cuáles hay
                    self.events.put(("enchufes_lista", self._enchufes_leer(solo=[])))
                self.events.put(("enchufes_datos", self._enchufes_leer(
                    solo=solo, al_leer=lambda item: self.events.put(("enchufes_uno", item)))))
            except Exception:
                logging.exception("No se pudo leer el estado de los enchufes.")
            finally:
                self.events.put(("enchufes_leidos",))

        threading.Thread(target=correr, name=nombre, daemon=True).start()

    def _enchufes_leer(self, solo: list[str] | None = None, al_leer=None, espera: float | None = None) -> dict:
        """Estado y consumo de cada enchufe (bloquea: desde un hilo). Se leen todos a la vez, como ``_luces_leer``."""
        lista = jarvis_enchufes.cargar()
        por_id = {e.id: e for e in lista}
        consumo = self.__dict__.get("consumo")

        def leer_uno(clave: str) -> dict:
            try:
                return {"estado": jarvis_enchufes.estado(por_id[clave], enchufes=lista), "error": None}
            except RuntimeError as error:
                return {"estado": None, "error": str(error)}

        def armar(clave: str, version: int, dato: dict | None) -> dict:
            enchufe, hora = por_id[clave], []
            if consumo is not None:
                try:
                    hora = consumo.ultima_hora(clave)
                except Exception:
                    logging.debug("No se pudo leer el consumo de la última hora.", exc_info=True)
            return {"id": clave, "nombre": enchufe.nombre, "lugar": enchufe.lugar, "hora": hora, "solo_medir": enchufe.solo_medir,
                    "aparato": enchufe.aparato, "version": version, **(dato or {"estado": None, "error": None})}

        leidos = self._enchufes_lecturas.leer(
            [i for i in por_id if solo is None or i in solo], leer_uno, espera=espera,
            sin_esperar=[i for i in por_id if jarvis_enchufes.callado(i)] if espera is not None else (),
            al_leer=(lambda clave, version, dato: al_leer(armar(clave, version, dato))) if al_leer else None)
        return {"enchufes": [armar(i, *leidos.get(i, (jarvis_lecturas.SIN_LEER, None))) for i in por_id],
                "nube": jarvis_focos_nube.configurada()}

    def _enchufes_cargar(self) -> None:
        self._enchufes_en_hilo(lambda: None, "JarvisEnchufesLeer")

    def _enchufes_ejecutar(self, argumentos: dict) -> None:
        """Una orden tocada en la vista o en la habitación en 3D (hilo de Tk): se pinta ya y se manda."""
        tocados = self._enchufes_tocados(argumentos)
        self._enchufes_lecturas.ordenar(tocados)
        self._enchufes_anticipar(argumentos, tocados)

        def ordenar() -> str:
            try:
                return str(self.tool_registry.execute("plugs_control", argumentos, confirmed=True, origin="control"))
            finally:
                self._enchufes_lecturas.terminar(tocados)

        self._enchufes_en_hilo(ordenar, solo=tocados)

    def _enchufes_anticipar(self, argumentos: dict, tocados: list[str]) -> None:
        """Se ve ya; la lectura de después lo confirma o lo corrige."""
        datos = self._enchufes_a_la_vista()
        if datos is None:
            return
        for item in datos.get("enchufes") or []:
            if item["id"] in tocados and item.get("estado") and not item.get("error"):
                item["estado"] = jarvis_enchufes.anticipar(item["estado"], argumentos, solo_medir=bool(item.get("solo_medir")))
        self._enchufes_pintar(datos)

    def _enchufes_a_la_vista(self) -> dict | None:
        vista = self.__dict__.get("_vista_enchufes")
        return self.__dict__.get("_enchufes_ultimos") or (vista.datos if vista is not None else None)

    def _enchufes_pintar(self, datos: dict) -> None:
        pintar_habitacion = getattr(self, "_habitacion_pintar_estado", None)
        if callable(pintar_habitacion):  # la habitación en 3D muestra lo mismo
            pintar_habitacion()
        vista = self.__dict__.get("_vista_enchufes")
        if vista is not None:
            vista.pintar(datos)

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
            self._enchufes_cargar()  # aunque se esté leyendo: esa lectura puede ser de antes del cambio
            return
        if evento[0] == "enchufes_leidos":
            self._enchufes_leyendo -= 1
            return
        if evento[0] == "enchufes_uno":
            item, datos = evento[1], self._enchufes_a_la_vista()
            previo = next((e for e in (datos or {}).get("enchufes") or [] if e["id"] == item["id"]), None)
            if previo is not None and self._enchufes_lecturas.vigente(item["id"], item["version"]):
                nuevo = {"estado": item["estado"], "error": item["error"]}
                if nuevo != {clave: previo.get(clave) for clave in nuevo}:
                    previo.update(nuevo)
                    self._enchufes_pintar(datos)
            return
        if evento[0] == "enchufes_datos":
            previos = (self._enchufes_a_la_vista() or {}).get("enchufes") or []
            jarvis_lecturas.fusionar(evento[1]["enchufes"], previos, self._enchufes_lecturas)
            self._enchufes_ultimos = evento[1]
            self._enchufes_pintar(evento[1])
            return
        if vista is None:
            return
        if evento[0] == "enchufes_lista":
            if not vista.datos.get("enchufes"):
                vista.pintar(evento[1])
        elif evento[0] == "enchufes_info":
            vista.mostrar(evento[1])
        elif evento[0] == "enchufes_error":
            vista.mostrar_error(evento[1])

    # --- App del celular: AURA → Enchufes (``/api/plugs``) ----------------------------------------------
    def _plugs_for_mobile(self) -> dict:
        """Lo que pinta la pestaña Enchufes del celular (corre en el hilo HTTP: bloquea mientras los lee)."""
        datos = self._enchufes_leer(espera=ESPERA_CELULAR_S)
        jarvis_lecturas.completar(datos["enchufes"], (self.__dict__.get("_enchufes_ultimos") or {}).get("enchufes"))
        return {"plugs": [{"id": e["id"], "name": e["nombre"], "place": e["lugar"], "state": e["estado"],
                           "error": e["error"], "hour": e.get("hora") or [], "measureOnly": bool(e.get("solo_medir")),
                           "device": e.get("aparato") or ""} for e in datos["enchufes"]],
                "cloud": datos["nube"]}

    def _plugs_action_from_mobile(self, argumentos: dict) -> str:
        return str(self.tool_registry.execute("plugs_control", argumentos, confirmed=True, origin="celular"))
