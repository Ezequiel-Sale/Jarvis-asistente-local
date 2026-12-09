"""Sección «Sonido» y herramienta ``audio_equalizer`` (2026-12-09): el ecualizador de Equalizer APO
(``jarvis_ecualizador``) para los auriculares, el micrófono y los parlantes."""

from __future__ import annotations

import logging
import threading

import jarvis_ecualizador as eq


class SonidoMixin:
    def _ecualizador(self) -> eq.Ecualizador:
        actual = self.__dict__.get("_eq")
        if actual is None:
            actual = self._eq = eq.Ecualizador()
        return actual

    @staticmethod
    def _dispositivo_eq(device: str) -> str:
        """«actual»: la salida de sonido en uso (auriculares o parlantes)."""
        if device != "actual":
            return device
        try:
            import jarvis_audio_devices

            return "auriculares" if jarvis_audio_devices.es_auriculares(
                jarvis_audio_devices.salida_predeterminada()) else "parlantes"
        except Exception:
            return "auriculares"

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
        texto = eq.resumen(clave, ajuste, equipo, ecualizador.pico(ajuste))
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

    # --- Sección «Sonido» (hilo de Tk) ---------------------------------------------------------------

    def _sonido_ejecutar(self, argumentos: dict) -> None:
        """Un control de la sección: por el registro de herramientas, en otro hilo."""
        def ejecutar() -> None:
            try:
                self.tool_registry.execute("audio_equalizer", argumentos, confirmed=True, origin="control")
            except Exception as error:
                self.events.put(("sonido_error", str(error)))

        threading.Thread(target=ejecutar, name="JarvisEcualizador", daemon=True).start()

    def _sonido_cargar(self, clave: str, *, preparar: bool = False) -> None:
        """Lee el ajuste y los dispositivos en otro hilo y los pinta (evento «sonido_datos»)."""
        def leer() -> None:
            try:
                ecualizador = self._ecualizador()
                if preparar:  # la primera vez, por el registro (deja config.txt con un ajuste por dispositivo)
                    self.tool_registry.execute("audio_equalizer", {"device": clave, "action": "status"},
                                               confirmed=True, origin="control")
                equipos = ecualizador.equipos(refrescar=preparar)
                ajuste = ecualizador.ajuste(clave)
                self.events.put(("sonido_datos", clave, ajuste, equipos, ecualizador.refuerzo_incluido(ajuste)))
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
