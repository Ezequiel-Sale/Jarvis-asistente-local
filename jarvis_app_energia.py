"""AURA → Energía (2026-12-22): el registro de cada minuto, lo que pinta la vista (``jarvis_ui_energia``) y ``/api/energy``
del celular.

Parte de ``JarvisApp`` (jarvis_app.py), que hereda de esta clase. La lógica está en ``jarvis_energia``; el consumo de los
enchufes lo anota ``jarvis_consumo`` (``EnchufesMixin._iniciar_consumo``) en la misma base. Leer el resumen corre en otro
hilo y vuelve como evento ``energia_datos`` (``_on_energia_evento``), sin tocar Tk desde el hilo.
"""

import datetime as dt
import logging
import threading
import time

import jarvis_core as core
import jarvis_energia
import jarvis_energia_analisis as analisis
import jarvis_energia_huecos
import jarvis_enchufes
import jarvis_focos
import jarvis_ventiladores

FRESCURA_FOCOS = 180.0  # s: la lectura de los focos de la insignia sirve si es de hace menos


def nombre_de_luz(nombre: str) -> str:
    """«PC» → «Luz PC»: un foco llamado como un aparato (el del escritorio se llama «PC») no se confunde con él."""
    return nombre if nombre.casefold().startswith(("luz", "luces", "foco", "lampara", "lámpara")) else f"Luz {nombre}"


class EnergiaMixin:
    def _iniciar_energia(self) -> None:
        """Arranca el registro de PC, monitores, tele y focos (después de ``_iniciar_consumo``)."""
        consumo = self.__dict__.get("consumo")
        if consumo is None:
            return
        import jarvis_buenos_dias
        import jarvis_displays

        vigilante = self.__dict__.get("health_watcher")
        try:
            self.energia_registrador = jarvis_energia.Registrador(
                consumo,
                historial_pc=lambda: list(vigilante.historial) if vigilante is not None else [],
                pantallas=lambda: [(p.nombre, p.activa) for p in jarvis_displays.listar_pantallas()[0]],
                tele=self._energia_tele,
                focos=self._energia_focos,
                inactivo=jarvis_buenos_dias.segundos_inactivo,
            )
            self.energia_registrador.iniciar()
        except Exception:
            logging.exception("No se pudo arrancar el registro de la energía.")
            self.energia_registrador = None
        try:  # lo que se consumió con la PC apagada
            self.energia_recuperador = jarvis_energia_huecos.Recuperador(
                consumo, self._energia_para_recuperar,
                monitores=lambda: sum(not jarvis_energia.es_tele(p.nombre) for p in jarvis_displays.listar_pantallas()[0]),
                al_recuperar=lambda: self.events.put(("energia_refrescar",)))
            self.energia_recuperador.iniciar()
        except Exception:
            logging.exception("No se pudo arrancar la recuperación del consumo con la PC apagada.")

    def _energia_para_recuperar(self) -> list[dict]:
        """Lo que se puede completar: PC y monitores (Windows) y los enchufes y focos (la nube de Tuya)."""
        return [{"id": jarvis_energia.APARATO_PC, "clase": "pc"}, {"id": jarvis_energia.APARATO_MONITORES, "clase": "monitores"},
                *({"id": e.id, "clase": "enchufe", "tuya": e.id, "escala": e.escala("cur_power")} for e in jarvis_enchufes.cargar()),
                *({"id": jarvis_energia.PREFIJO_FOCO + f.id, "clase": "foco", "tuya": f.id}
                  for f in jarvis_focos.cargar() if not f.es_placa)]

    # --- El análisis: preguntas, herramienta y resumen de los lunes --------------------------------------
    def _tool_energy_report(self, period: str = "week", device: str | None = None, weekly_summary: bool | None = None) -> str:
        if weekly_summary is not None:
            core.guardar_preferencia(analisis.PREFERENCIA_SEMANAL, "1" if weekly_summary else "0")
            return ("Listo: los lunes te cuento cuánto gastaste en la semana." if weekly_summary
                    else "Listo: ya no doy el resumen semanal de energía. Lo podés pedir cuando quieras.")
        consumo = self.__dict__.get("consumo")
        if consumo is None:
            raise RuntimeError("El registro del consumo no está disponible.")
        return analisis.informe(consumo, self._energia_aparatos(), period, device,
                                float(jarvis_energia.cargar_potencias()["precio_kwh"]))

    INTERVALO_SEMANAL_MS = 300_000

    def _check_energy_week(self) -> None:
        """Una vez por semana, desde el lunes a las 10 y con la PC en uso: el resumen de la semana que terminó."""
        if getattr(self, "_closing", False):
            return
        self.root.after(self.INTERVALO_SEMANAL_MS, self._check_energy_week)
        vigilante = getattr(self, "games_watcher", None)
        if self.busy or self.__dict__.get("consumo") is None or (vigilante is not None and vigilante.jugando):
            return
        import jarvis_buenos_dias

        try:
            ahora = dt.datetime.now()
            if not analisis.toca_semanal(ahora, core.obtener_preferencia(analisis.PREFERENCIA_ULTIMA),
                                         core.obtener_preferencia(analisis.PREFERENCIA_SEMANAL), jarvis_buenos_dias.segundos_inactivo()):
                return
            texto = analisis.resumen_semanal(self.consumo, self._energia_aparatos(),
                                             float(jarvis_energia.cargar_potencias()["precio_kwh"]), ahora.date())
            core.guardar_preferencia(analisis.PREFERENCIA_ULTIMA, analisis.semana_de(ahora.date()))
        except Exception:
            logging.exception("No se pudo armar el resumen semanal de energía.")
            return
        if texto:
            logging.info("Resumen semanal de energía.")
            self._announce(texto)

    @staticmethod
    def _enchufe_de_la_tele():
        """El enchufe que mide la tele, si hay: entonces la tele no se estima."""
        try:
            return next((e for e in jarvis_enchufes.cargar() if e.aparato == "tele"), None)
        except Exception:
            return None

    def _energia_tele(self) -> bool | None:
        if self._enchufe_de_la_tele() is not None:
            return None  # la mide su enchufe
        tv = self.__dict__.get("tv")
        if tv is None or not tv.estado.configurada:
            return None
        return tv.estado.encendida

    def _energia_focos(self) -> list[dict] | None:
        """Los focos de la última lectura de la insignia de AURA (cada minuto), sin las luces de los ventiladores."""
        datos = self.__dict__.get("_luces_ultimos")
        if not datos or time.time() - self.__dict__.get("_luces_ultimos_momento", 0) > FRESCURA_FOCOS:
            return None
        return [f for f in datos.get("focos") or [] if f.get("id") != jarvis_ventiladores.ID]

    def _energia_aparatos(self) -> list[dict]:
        """[{id, nombre, tipo}] en el orden de la vista: PC, monitores, tele, focos y enchufes."""
        registrador = self.__dict__.get("energia_registrador")
        aparatos = [{"id": jarvis_energia.APARATO_PC, "nombre": "PC",
                     "tipo": registrador.tipo_pc if registrador is not None else jarvis_energia.ESTIMADO},
                    {"id": jarvis_energia.APARATO_MONITORES, "nombre": "Monitores", "tipo": jarvis_energia.ESTIMADO}]
        tv = self.__dict__.get("tv")
        medidor_tele = self._enchufe_de_la_tele()
        if medidor_tele is not None:  # medida por su enchufe, en el lugar de la tele
            aparatos.append({"id": medidor_tele.id, "nombre": "Tele", "tipo": jarvis_energia.MEDIDO})
        elif tv is not None and tv.estado.configurada:
            aparatos.append({"id": jarvis_energia.APARATO_TELE, "nombre": "Tele", "tipo": jarvis_energia.ESTIMADO})
        try:
            aparatos += [{"id": jarvis_energia.PREFIJO_FOCO + f.id, "nombre": nombre_de_luz(f.nombre), "tipo": jarvis_energia.ESTIMADO}
                         for f in jarvis_focos.cargar() if not f.es_placa]
        except Exception:
            logging.debug("Energía: no se pudo leer la lista de focos.", exc_info=True)
        try:
            aparatos += [{"id": e.id, "nombre": e.nombre, "tipo": jarvis_energia.MEDIDO} for e in jarvis_enchufes.cargar()
                         if e.aparato != "tele"]
        except Exception:
            logging.debug("Energía: no se pudo leer la lista de enchufes.", exc_info=True)
        return aparatos

    def _energia_leer(self) -> dict:
        """El resumen de todos (bloquea: desde un hilo)."""
        consumo = self.__dict__.get("consumo")
        if consumo is None:
            raise RuntimeError("El registro del consumo no está disponible.")
        potencias = jarvis_energia.cargar_potencias()
        aparatos, precio = self._energia_aparatos(), float(potencias["precio_kwh"])
        datos = jarvis_energia.resumen(consumo, aparatos, precio_kwh=precio, boleta=str(potencias["boleta"]))
        try:
            datos["analisis"] = analisis.lineas(consumo, aparatos, precio, dt.date.today())
        except Exception:  # sin el análisis, la vista sirve igual
            logging.exception("No se pudo armar el análisis de la energía.")
        return datos

    # --- Vista AURA → Energía --------------------------------------------------------------------------
    def _energia_cargar(self) -> None:
        if self.__dict__.get("_energia_leyendo"):
            return
        self._energia_leyendo = True

        def correr() -> None:
            try:
                self.events.put(("energia_datos", self._energia_leer()))
            except Exception as error:
                logging.exception("No se pudo armar el resumen de la energía.")
                self.events.put(("energia_error", str(error) or "No pude leer el consumo."))
            finally:
                self._energia_leyendo = False

        threading.Thread(target=correr, name="JarvisEnergiaLeer", daemon=True).start()

    def _energia_guardar_potencias(self, datos: dict) -> None:
        jarvis_energia.guardar_potencias(datos)
        self.events.put(("energia_info", "Guardé las potencias: valen desde el próximo minuto."))

    # Mientras se ve, se relee cada 30 s (las lecturas son por minuto).
    INTERVALO_ENERGIA_MS = 30_000

    def _energia_seguir(self) -> None:
        if getattr(self, "_closing", False) or self.__dict__.get("_current_page") != "energia":
            self._energia_siguiendo = False
            return
        self._energia_cargar()
        self.root.after(self.INTERVALO_ENERGIA_MS, self._energia_seguir)

    def _energia_entrar(self) -> None:
        if not self.__dict__.get("_energia_siguiendo"):
            self._energia_siguiendo = True
            self._energia_seguir()

    def _on_energia_evento(self, evento: tuple) -> None:
        vista = self.__dict__.get("_vista_energia")
        if vista is None:
            return
        if evento[0] == "energia_refrescar":  # se completó un rato con la PC apagada
            if self.__dict__.get("_current_page") == "energia":
                self._energia_cargar()
            return
        if evento[0] == "energia_datos":
            vista.pintar(evento[1])
        elif evento[0] == "energia_info":
            vista.mostrar(evento[1])
        elif evento[0] == "energia_error":
            vista.mostrar_error(evento[1])

    # --- App del celular (``/api/energy``) --------------------------------------------------------------
    def _energy_for_mobile(self) -> dict:
        """Corre en el hilo HTTP."""
        datos = self._energia_leer()
        return {"devices": [{"id": a["id"], "name": a["nombre"], "kind": a["tipo"], "now": a["ahora"], "today": a["hoy"],
                             "month": a["mes"], "hours": a["horas"], "days7": a["dias7"], "days30": a["dias30"]}
                            for a in datos["aparatos"]],
                "now": datos["ahora"], "today": datos["hoy"], "month": datos["mes"], "dayOfMonth": datos["dia_del_mes"],
                "days": datos["dias"], "pricePerKwh": datos.get("precio_kwh") or 0, "bill": datos.get("boleta") or "",
                "analysis": [{"title": a["titulo"], "text": a["texto"]} for a in datos.get("analisis") or []]}
