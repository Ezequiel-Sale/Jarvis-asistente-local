"""Sección «Sonido» y herramienta ``audio_equalizer`` (2026-12-09): el ecualizador de Equalizer APO
(``jarvis_ecualizador``) para los auriculares, el micrófono, los parlantes y cada dispositivo donde se instale
Equalizer APO (2026-12-14). También la supresión de ruido de AMD (``jarvis_supresion``): el aviso cuando se
traba y la herramienta ``restart_noise_suppression``."""

from __future__ import annotations

import logging
import threading
import time

import jarvis_ecualizador as eq
import jarvis_routines
import jarvis_supresion


class SonidoMixin:
    def _ecualizador(self) -> eq.Ecualizador:
        actual = self.__dict__.get("_eq")
        if actual is None:
            actual = self._eq = eq.Ecualizador()
        return actual

    def _dispositivo_eq(self, device: str) -> str:
        """La clave del dispositivo: «actual» es la salida de sonido en uso (también uno de los que se suman solos,
        2026-12-14); «auriculares lenovo», «parlantes edifier»: por palabras de su nombre."""
        ecualizador = self._ecualizador()
        if device != "actual":
            return ecualizador.resolver(device)
        guid = self._sonido_predeterminados().get("Render", "")
        equipos = ecualizador.equipos()
        for definicion in ecualizador.definiciones():
            equipo = equipos.get(definicion.clave)
            if guid and definicion.flujo == "Render" and equipo is not None and equipo.guid.lower() == guid:
                return definicion.clave
        try:
            import jarvis_audio_devices

            salida = jarvis_audio_devices.salida_predeterminada()
        except Exception:
            return "auriculares"
        nombre = salida.lower()
        for definicion in ecualizador.definiciones():
            if definicion.guid and definicion.flujo == "Render" and definicion.adaptador in nombre:
                return definicion.clave
        import jarvis_audio_devices

        return "auriculares" if jarvis_audio_devices.es_auriculares(salida) else "parlantes"

    def _tool_audio_equalizer(self, device: str, action: str, preset: str | None = None, zone: str | None = None,
                              db: float | None = None, preamp_db: float | None = None,
                              bands: list[float] | None = None, take_control: bool = False) -> str:
        ecualizador = self._ecualizador()
        clave = self._dispositivo_eq(device)
        if take_control:
            ecualizador.preparar(tomar_control=True)
        antes = ecualizador.ajuste(clave)
        ajuste = ecualizador.aplicar(clave, action, preset=preset, zona=zone, db=db, ganancia=preamp_db, bandas=bands)
        self._eq_ultima_clave = clave
        self.events.put(("sonido_refrescar", clave))
        equipo = ecualizador.equipos().get(clave)
        texto = eq.resumen(clave, ajuste, equipo, ecualizador.pico(ajuste), ecualizador.definicion(clave))
        if action == "status":
            return texto
        if action == "sin_saturar":
            return (f"Listo: ganancia en {eq._signo(ajuste.ganancia)} dB para que no sature. Si queda bajo, subí el "
                    "volumen de Windows. " + texto)
        if action == "preset":
            texto = f"Listo, en «{eq.NOMBRES_PRESET[preset]}». " + texto
        elif ajuste.ganancia == antes.ganancia and ajuste.bandas == antes.bandas:
            texto = "Ya estaba así (o en el límite: ganancia entre −30 y 30 dB, bandas entre −15 y 15). " + texto
        else:
            texto = "Listo. " + texto
        return texto

    @staticmethod
    def _sonido_predeterminados() -> dict[str, str]:
        """El GUID de la salida y del micrófono que usa Windows ahora (vacío si no se pudo leer)."""
        try:
            import jarvis_audio_devices

            return jarvis_audio_devices.predeterminados()
        except Exception as error:
            logging.info("Sonido: no pude leer la salida predeterminada (%s).", error)
            return {}

    # --- Sección «Sonido» (hilo de Tk) ---------------------------------------------------------------

    def _sonido_usar_salida(self, clave: str) -> None:
        """Tocar una salida en Sonido también saca el sonido por ella (2026-12-14, pedido del usuario), por el
        registro de herramientas (``set_output_device``) y en otro hilo. Si ya es la de Windows o no está
        conectada, no hace nada."""
        def cambiar() -> None:
            ecualizador = self._ecualizador()
            definicion = ecualizador.definicion(clave)
            if definicion.flujo != "Render":
                return
            # Se vuelve a leer qué está conectado: unos auriculares Bluetooth que se conectaron con Sonido abierto
            # quedaban como desconectados y tocarlos no hacía nada (2026-12-14).
            equipo = ecualizador.equipos(refrescar=True).get(clave)
            if equipo is None:
                logging.info("Sonido: %s no está conectado; no cambio la salida.", definicion.nombre)
                return
            if equipo.guid.lower() == self._sonido_predeterminados().get("Render"):
                return
            logging.info("Sonido: saco el sonido por %s (%s).", definicion.nombre, equipo.guid)
            # Los dos de siempre por su nombre (así lo dicen la tarjeta y «deshacer»); los demás por su GUID.
            dispositivo = {"auriculares": "headphones", "parlantes": "speakers"}.get(clave, equipo.guid)
            self.tool_registry.execute("set_output_device", {"device": dispositivo}, confirmed=True,
                                       origin="control")

        def hilo() -> None:
            try:
                cambiar()
            except Exception as error:
                logging.info("Sonido: no pude cambiar la salida a %s (%s).", clave, error)
                self.events.put(("sonido_error", f"No pude sacar el sonido por ahí: {error}"))
            self._sonido_cargar(clave)  # el ajuste del elegido y la marca «✓» de la salida nueva

        threading.Thread(target=hilo, name="JarvisSalidaAudio", daemon=True).start()

    def _sonido_ejecutar(self, argumentos: dict) -> None:
        """Un control de la sección: por el registro de herramientas, en otro hilo."""
        def ejecutar() -> None:
            try:
                self.tool_registry.execute("audio_equalizer", argumentos, confirmed=True, origin="control")
            except Exception as error:
                self.events.put(("sonido_error", str(error)))

        threading.Thread(target=ejecutar, name="JarvisEcualizador", daemon=True).start()

    def _sonido_cargar(self, clave: str, *, preparar: bool = False, refrescar: bool = False) -> None:
        """Lee el ajuste y los dispositivos en otro hilo y los pinta (evento «sonido_datos»)."""
        def leer() -> None:
            try:
                ecualizador = self._ecualizador()
                if preparar:  # la primera vez, por el registro (deja config.txt con un ajuste por dispositivo)
                    self.tool_registry.execute("audio_equalizer", {"device": clave, "action": "status"},
                                               confirmed=True, origin="control")
                equipos = ecualizador.equipos(refrescar=preparar or refrescar)
                ajuste = ecualizador.ajuste(clave)
                self.events.put(("sonido_datos", clave, ajuste, equipos, ecualizador.refuerzo_incluido(ajuste),
                                 ecualizador.definiciones(), self._sonido_predeterminados()))
            except Exception as error:
                logging.info("Ecualizador: no pude leer %s (%s).", clave, error)
                self.events.put(("sonido_error", str(error)))

        threading.Thread(target=leer, name="JarvisEcualizadorLeer", daemon=True).start()

    def _on_sonido_evento(self, evento: tuple) -> None:
        vista = self.__dict__.get("_vista_sonido")
        if vista is None:
            return
        if evento[0] == "sonido_refrescar":
            vista.refrescar(evento[1])
        elif evento[0] == "sonido_datos":
            vista.pintar(evento[1], evento[2], evento[3], *evento[4:])
        elif evento[0] == "sonido_error":
            vista.mostrar_error(evento[1])

    # --- Supresión de ruido de AMD [2026-12-14] -----------------------------------------------
    ESPERA_AVISO_SUPRESION = 600.0  # s entre avisos: si reiniciarla no la arregla, no insiste

    def _on_supresion_trabada(self) -> None:
        """Hilo de Tk: la escucha lleva 30 s de silencio total en el micrófono de AMD. Antes de avisar se
        mira el micrófono de los auriculares: si tampoco capta nada (brazo levantado, apagados), no es AMD."""
        ahora = time.monotonic()
        ultimo = self.__dict__.get("_supresion_aviso")
        if ultimo is not None and ahora - ultimo < self.ESPERA_AVISO_SUPRESION:
            logging.info("Supresión de ruido trabada otra vez: ya avisé hace menos de 10 minutos.")
            return
        self.__dict__["_supresion_aviso"] = ahora

        def revisar() -> None:
            try:
                con_sonido = jarvis_supresion.entrada_con_sonido()
            except Exception:
                logging.debug("No se pudo medir el micrófono de los auriculares.", exc_info=True)
                con_sonido = None
            if con_sonido is False:
                logging.info("El micrófono de los auriculares tampoco capta sonido (¿brazo levantado o "
                             "apagados?): no es la supresión de ruido.")
                self.__dict__.pop("_supresion_aviso", None)
                return
            self.events.put(("supresion_confirmada",))

        threading.Thread(target=revisar, name="JarvisSupresionRevisar", daemon=True).start()

    def _on_supresion_confirmada(self) -> None:
        trigger = jarvis_routines.DISPARADOR_SUPRESION_TRABADA
        try:
            automatica = jarvis_routines.hay_rutinas_activas(trigger)
        except Exception:
            logging.exception("No se pudieron leer las rutinas de la supresión de ruido.")
            automatica = False
        self._announce("La supresión de ruido de AMD se trabó y no te escucho. " + (
            "La apago y la vuelvo a prender." if automatica else
            "Escribime «reiniciá la supresión de ruido» o apagala y prendela en Adrenalin."))
        self._handle_device_event(trigger)

    def _tool_restart_noise_suppression(self) -> str:
        jarvis_supresion.reiniciar()
        if jarvis_supresion.esperar_vuelta():
            return "Apagué y volví a prender la supresión de ruido de AMD: el micrófono volvió a funcionar."
        raise RuntimeError("Apagué y volví a prender la supresión de ruido de AMD, pero su micrófono sigue sin "
                           "sonido. Probá apagarla y prenderla en Adrenalin; si no aparece, reiniciá la PC.")
