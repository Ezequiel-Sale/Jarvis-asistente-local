"""Rutinas: programadas, por frase y por evento (auriculares, juegos), y su ejecución.

Parte de ``JarvisApp`` (jarvis_app.py), que hereda de esta clase. Los métodos usan
los atributos de la app (``self.root``, ``self.events``, ``self.tool_registry``…).
"""

import jarvis_core as core
import jarvis_costumbres
import jarvis_displays
import jarvis_power
import jarvis_deshacer
import jarvis_routines
import datetime as dt
import json
import logging
import queue
import threading
import time

import psutil

from jarvis_actions import CancellationToken
from jarvis_agent import PlannedAction, plan_cubre
from jarvis_routines_panel import RoutinesPanel
from jarvis_theme import CYAN
from jarvis_tool_registry import (
    ToolCancelledError,
    ToolConfirmationRequired,
    ToolDefinition,
    ToolError,
    ToolRisk,
)


# En una orden encadenada, estas toman el monitor del paso anterior si no dicen otro.
HEREDAN_MONITOR = ("video_fullscreen", "video_theater", "media_control", "arrange_windows")


def ya_hecho(action: PlannedAction) -> str | None:
    """Si un paso de rutina ya está hecho (por ahora, un cambio de monitores igual al actual), por qué."""
    if action.tool.name != "configure_display":
        return None
    argumentos = action.arguments
    numeros = tuple(n for n in (argumentos.get("monitor"), argumentos.get("second_monitor")) if n is not None)
    try:
        mapa = jarvis_displays.cargar_mapa(core.obtener_preferencia)
    except Exception:
        mapa = None
    return jarvis_displays.ya_esta_asi(str(argumentos.get("action")), numeros, mapa)


class RutinasMixin:
    def _request_routine_save_confirmation(
        self,
        request: jarvis_routines.RoutineCreationRequest,
        tool: ToolDefinition,
        arguments: dict[str, object],
    ) -> bool:
        if self._closing:
            return False
        reply: queue.Queue[bool] = queue.Queue(maxsize=1)
        action = PlannedAction(tool=tool, arguments=arguments)
        trigger = jarvis_routines._validate_trigger(request.trigger)
        days = jarvis_routines._parse_days(request.days)
        cuando = jarvis_routines.describir_disparador(
            trigger, request.time, days, (request.program,) if getattr(request, "program", "") else ())
        if request.once:
            cuando += ", una sola vez"
        goal = (
            f"{request.name} — {cuando} — "
            + self._routine_permission_text(request.steps_json, request.automatic).lower()
        )
        self.events.put(("routine_save_confirmation", goal, (action,), reply))
        try:
            return reply.get(timeout=120)
        except queue.Empty:
            logging.warning("Expiró la confirmación para guardar la rutina %s.", request.name)
            self.events.put(("plan_confirmation_timeout", reply))
            return False

    def _tool_say_text(self, text: str) -> str:
        """«Decir un mensaje» en una rutina: como un aviso (chat, voz y celular)."""
        self.events.put(("routine_say", text.strip()))
        return f"Dije: «{text.strip()}»."

    def _tool_notify_phone(self, text: str) -> str:
        """«Avisar al celular»: notificación en la app, sin hablar en la PC."""
        if not self.mobile.activo():
            raise ToolError("La app del celular no está activada en Ajustes.")
        self.mobile.mensaje("assistant", text.strip(), aviso="info")
        return "Le avisé al celular."

    def _tool_schedule_routine(
        self,
        name: str,
        time: str = "",
        days: str = "1,2,3,4,5,6,7",
        steps_json: str = "",
        trigger: str = "time",
        automatic: bool = False,
        once: bool = False,
        program: str = "",
        phrases: str = "",
    ) -> str:
        disparador = jarvis_routines._validate_trigger(trigger)
        # Consumo: la condición («cargador, 3 W, 5 min») llega en program o en phrases (2026-12-22: se perdía).
        if disparador in jarvis_routines.DISPARADORES_CONSUMO and not program:
            program = phrases
        programas = (program,) if program and (disparador in jarvis_routines.DISPARADORES_PROGRAMA
                                               or disparador in jarvis_routines.DISPARADORES_CON_FILTRO
                                               or disparador == jarvis_routines.DISPARADOR_TRAS_ACCION
                                               or disparador in jarvis_routines.DISPARADORES_CONSUMO) else ()
        if disparador == jarvis_routines.DISPARADOR_FRASE:
            programas = tuple(f.strip() for f in (phrases or name).split(",") if f.strip())
        jarvis_routines.crear_rutina(
            name,
            time,
            days,
            steps_json,
            self.tool_registry,
            trigger=trigger,
            automatic=automatic,
            once=once,
            phrases=programas,
        )
        cuando = jarvis_routines.describir_disparador(
            disparador,
            time,
            jarvis_routines._parse_days(days or "1,2,3,4,5,6,7"),
            programas,
        )
        permiso = self._routine_permission_text(steps_json, automatic)
        if once:
            cuando = f"{cuando}, una sola vez"
        return (
            f"Guardé la rutina «{name}» ({cuando}). {permiso}, "
            "mientras Jarvis esté abierto. Puedes pausarla desde el panel de rutinas."
        )

    @staticmethod
    def _routine_permission_text(steps_json: str, automatic: bool) -> str:
        try:
            pasos = json.loads(steps_json)
        except (TypeError, ValueError):
            pasos = []
        if jarvis_routines.requiere_cuenta_atras(pasos):
            return (
                f"Al llegar la hora avisará con {jarvis_power.CUENTA_ATRAS_RUTINA} s de "
                "cuenta atrás y lo hará si nadie la cancela"
            )
        return "Se ejecutará automáticamente" if automatic else "Pedirá aprobación cada vez que se active"

    _ESTADOS_EVENTO = {
        "auriculares_conectados": "AURICULARES CONECTADOS",
        "auriculares_desconectados": "AURICULARES DESCONECTADOS",
        "juego_abierto": "MODO JUEGO: {detalle}",
        "juego_cerrado": "JUEGO CERRADO: {detalle}",
        "usb_conectado": "USB CONECTADO: {detalle}",
        "usb_desconectado": "USB DESCONECTADO: {detalle}",
        "programa_abierto": "SE ABRIÓ {detalle}",
        "programa_cerrado": "SE CERRÓ {detalle}",
        "sin_internet": "SIN INTERNET",
        "con_internet": "VOLVIÓ INTERNET",
        "deteccion_camara": "ALGUIEN EN {detalle}",
        "tele_encendida": "SE PRENDIÓ LA TELE",
        "tele_apagada": "SE APAGÓ LA TELE",
        "tele_app_abierta": "TELE: SE ABRIÓ {detalle}",
        "tele_app_cerrada": "TELE: SE CERRÓ {detalle}",
        "tele_entrada": "TELE EN {detalle}",
        "tele_sin_entrada": "LA TELE NO SE USA COMO MONITOR",
        "tele_protector": "PROTECTOR DE PANTALLA EN LA TELE",
        "supresion_trabada": "SUPRESIÓN DE RUIDO TRABADA",
        "consumo_bajo": "{detalle} CONSUME POCO",
        "consumo_alto": "{detalle} CONSUME MUCHO",
        "enchufe_prendido": "{detalle} LLEVA RATO PRENDIDO",
        "pc_prendida": "RUTINA AL PRENDER LA PC",
    }

    @property
    def _modos_activos(self) -> dict:
        """Rutina por frase (id) → lo que cambió al activarla, para «desactivá el modo …»."""
        if "_modos" not in self.__dict__:
            self.__dict__["_modos"] = {}
        return self.__dict__["_modos"]

    def _handle_device_event(self, trigger: str, detalle: str = "", *, solo_monitores: bool = False) -> None:
        """``solo_monitores``: solo las rutinas que únicamente cambian monitores (``ya_hecho`` evita repetirlas)."""
        if not solo_monitores:  # ahí el evento es el mismo de antes, repetido para revisar los monitores
            try:
                jarvis_costumbres.anotar_evento(trigger, detalle)
            except Exception:
                logging.exception("No se pudo anotar el evento %s para las rutinas sugeridas.", trigger)
        try:
            routines = jarvis_routines.rutinas_para_evento(trigger, detalle)
        except Exception:
            logging.exception("No se pudieron cargar las rutinas del evento %s.", trigger)
            return
        if solo_monitores:
            routines = [r for r in routines if r.steps and all(p.tool == "configure_display" for p in r.steps)]
        for routine in routines:
            self._pending_routines.put(routine)
        if routines and not self.busy:
            texto = self._ESTADOS_EVENTO.get(trigger, trigger.upper())
            # Las apps de la tele llegan como «Nombre|paquete»: en la barra, solo el nombre.
            self._set_status(texto.format(detalle=detalle.split("|")[0].upper()).rstrip(": "), CYAN)

    # --- Rutinas sugeridas y disparadores nuevos (2026-12-24, jarvis_costumbres) -----------------------------

    ORIGEN_TRAS_ACCION = "rutina_tras_accion"
    INTERVALO_SUGERENCIAS_MS = 600_000
    PREFERENCIA_SESION = "pc_prendida_sesion"

    def _after_action(self, resultado) -> None:
        """Rutinas «después de una acción de Jarvis». Lo que hace una de ellas no dispara otra: dos cruzadas (A después
        de B y B después de A) no terminarían nunca."""
        if not resultado.exitosa or resultado.origen == self.ORIGEN_TRAS_ACCION:
            return
        clave = jarvis_routines.clave_accion_previa(resultado.herramienta, resultado.argumentos)
        if clave is None:
            return
        try:
            encontradas = jarvis_routines.rutinas_para_evento(jarvis_routines.DISPARADOR_TRAS_ACCION, clave)
        except Exception:
            logging.exception("No se pudieron cargar las rutinas de después de una acción.")
            return
        en_espera = {r.identifier for r in list(self._pending_routines.queue)}
        for routine in encontradas:
            if routine.identifier not in en_espera:  # extender dos monitores seguidos: una sola vez
                self._pending_routines.put(routine)

    def _check_pc_started(self) -> None:
        """Una vez por inicio de sesión de Windows: reiniciar Jarvis no es prender la PC."""
        if self._closing:
            return
        try:
            sesion = max((int(u.started) for u in psutil.users()), default=0)
            if not 0 <= time.time() - sesion <= 600 or core.obtener_preferencia(self.PREFERENCIA_SESION) == str(sesion):
                return
            core.guardar_preferencia(self.PREFERENCIA_SESION, str(sesion))
        except Exception:
            logging.exception("No se pudo saber si la PC se acaba de prender.")
            return
        self._handle_device_event(jarvis_routines.DISPARADOR_PC_PRENDIDA)

    def _check_suggestions(self) -> None:
        """Un aviso por día como mucho, con la PC en uso y sin un juego abierto; cada sugerencia se avisa una sola vez
        (la tarjeta de Rutinas queda hasta que se la contesta)."""
        if self._closing:
            return
        self.root.after(self.INTERVALO_SUGERENCIAS_MS, self._check_suggestions)
        vigilante = getattr(self, "games_watcher", None)
        if self.busy or (vigilante is not None and vigilante.jugando):
            return
        threading.Thread(target=self._suggestions_worker, name="JarvisSugerencias", daemon=True).start()

    def _suggestions_worker(self) -> None:
        import jarvis_buenos_dias

        try:
            ahora = dt.datetime.now()
            inactivo = jarvis_buenos_dias.segundos_inactivo()
            anterior = json.loads(core.obtener_preferencia(jarvis_costumbres.PREFERENCIA_AVISO) or "{}")
            if not 9 <= ahora.hour < 23 or anterior.get("dia") == ahora.date().isoformat() or (inactivo or 0) > 300:
                return
            avisadas = anterior.get("avisadas", [])
            nueva = next((s for s in jarvis_costumbres.sugerencias(self.tool_registry) if s.clave not in avisadas), None)
            if nueva is None:
                return
            core.guardar_preferencia(jarvis_costumbres.PREFERENCIA_AVISO, json.dumps(
                {"dia": ahora.date().isoformat(), "avisadas": [*avisadas, nueva.clave][-50:]}, ensure_ascii=False))
        except Exception:
            logging.exception("No se pudieron buscar rutinas para sugerir.")
            return
        self.events.put(("rutina_sugerida", nueva))

    def _on_suggested_routine(self, sugerencia) -> None:
        self._announce(f"{sugerencia.texto} Decí «creá la rutina sugerida», o contestala en Rutinas.")
        self._refresh_routines_panel()

    def _refresh_routines_panel(self) -> None:
        panel = self.__dict__.get("_routines_panel")
        if panel is not None and panel.is_open():
            panel.refresh()

    def _tool_suggested_routines(self) -> str:
        return jarvis_costumbres.resumen(jarvis_costumbres.sugerencias(self.tool_registry))

    def _tool_answer_suggested_routine(self, answer: str, number: int | None = None) -> str:
        elegida = jarvis_costumbres.elegida(jarvis_costumbres.sugerencias(self.tool_registry), number)
        if answer == "create":
            nombre = jarvis_costumbres.crear(elegida, self.tool_registry)
            permiso = "Se hace sola" if elegida.automatica else "Te pregunto antes cada vez"
            texto = f"Listo, creé la rutina «{nombre}»: {elegida.cuando[:1].lower()}{elegida.cuando[1:]}. {permiso}."
        else:
            jarvis_costumbres.responder(elegida, "nunca" if answer == "never" else "ahora_no")
            texto = "Entendido, no te la sugiero más." if answer == "never" else "Dale, te la vuelvo a proponer en un mes si sigue pasando."
        self.events.put(("rutinas_cambiaron",))
        return texto

    def _find_phrase_routine(self, texto: str) -> "jarvis_routines.Routine | None":
        try:
            rutina = jarvis_routines.buscar_rutina_por_frase(texto)
            if rutina is None:
                rutina = self._find_undo_routine(texto)
            if rutina is None:
                rutina = self._chained_orders(texto)
            return rutina
        except Exception:
            logging.exception("No se pudieron buscar los comandos personalizados.")
            return None

    def _chained_orders(self, texto: str) -> "jarvis_routines.Routine | None":
        """«X luego Y después Z»: si Jarvis reconoce cada parte sola (orden directa o rutina por
        frase), arma una rutina al vuelo y la hace en orden. Si alguna parte no la reconoce, None
        (va a la IA, que arma un plan)."""
        from jarvis_commands import dividir_ordenes, dividir_por_y

        # «… y …» también, si cada parte es una orden directa: «mueve Brave al monitor 3 y pon
        # pantalla completa» iba a la IA, que lo hizo pero resumió «no pude mover la ventana».
        partes = dividir_ordenes(texto)
        if not partes and self._direct_tool_for(texto) is None:
            # Si la frase entera ya es una orden («pausa el video y reanuda el otro» es una
            # secuencia multimedia; «coloca Jarvis a la izquierda y Claude a la derecha»), no se parte.
            partes = dividir_por_y(texto)
        if not partes:
            return None
        import re

        # 2026-12-03: «… luego trae Claude al frente y colócalo a la derecha del monitor 2»: una
        # parte que no es una orden sola se parte también por «y» (el pronombre se resuelve abajo).
        expandidas: list[str] = []
        for parte in partes:
            if self._direct_tool_for(parte) is None and jarvis_routines.buscar_rutina_por_frase(parte) is None:
                expandidas.extend(dividir_por_y(parte) or [parte])
            else:
                expandidas.append(parte)
        partes = expandidas

        pasos: list[jarvis_routines.RoutineStep] = []
        for parte in partes:
            rutina = jarvis_routines.buscar_rutina_por_frase(parte)
            if rutina is not None:
                pasos.extend(rutina.steps)
                continue
            orden = None
            verbo, _, resto = parte.partition(" ")
            sin_pronombre = re.sub(r"(?<=\w{3})(?:la|lo|le|las|los)$", "", verbo)
            # «muévelo» → «mueve», «colócalo» → «coloca»: sin el pronombre la tilde sobra.
            sin_pronombre = sin_pronombre.translate(str.maketrans("áéíóúÁÉÍÓÚ", "aeiouAEIOU")) \
                if sin_pronombre != verbo else verbo
            if pasos and sin_pronombre != verbo:
                # «… ponla en HDMI 1», «… pausala», «… muévelo al monitor 2»: el pronombre es lo de
                # la parte anterior (la tele o el programa), antes que la misma orden para la PC.
                anterior = pasos[-1]
                ventanas = anterior.arguments.get("windows") or []
                app = anterior.arguments.get("app") or (ventanas[0].get("app") if len(ventanas) == 1 else None)
                if anterior.tool.startswith("tv_"):
                    orden = self._direct_tool_for(f"{sin_pronombre} {resto} en la tele".replace("  ", " "))
                elif app:
                    orden = self._direct_tool_for(f"{sin_pronombre} {app} {resto}".strip())
            if orden is None:
                orden = self._direct_tool_for(parte)
            if orden is None:
                return None
            argumentos = dict(orden[1])
            if (pasos and orden[0] in HEREDAN_MONITOR and argumentos.get("monitor") is None
                    and isinstance(pasos[-1].arguments.get("monitor"), int)):
                # «… al monitor 3 y pon pantalla completa»: el vídeo es el que se acaba de llevar ahí.
                argumentos["monitor"] = pasos[-1].arguments["monitor"]
            pasos.append(jarvis_routines.RoutineStep(orden[0], argumentos))
        if not pasos or len(pasos) > jarvis_routines.MAX_PASOS:
            return None
        return jarvis_routines.Routine(0, "Órdenes", "", (), tuple(pasos), jarvis_routines.DISPARADOR_FRASE)

    def _direct_tool_for(self, texto: str) -> tuple[str, dict] | None:
        """``_herramienta_literal`` con la frase tal cual o dicha de otra forma («traer Jarvis al frente»)."""
        import jarvis_frases

        directa = RutinasMixin._herramienta_literal(self, texto)
        if directa is not None and jarvis_frases.es_forma_directa(jarvis_frases.primera_palabra(texto)):
            return directa
        for variante in jarvis_frases.variantes(texto):
            if (orden := RutinasMixin._herramienta_literal(self, variante)) is not None:
                return orden
        return directa

    def _herramienta_literal(self, texto: str) -> tuple[str, dict] | None:
        """La herramienta de una orden directa que no necesita preguntar nada ni decidir en otro
        hilo (tele, monitores, ventanas, multimedia, volumen, salida de audio, energía…)."""
        import jarvis_pestanas
        import jarvis_reminders
        import jarvis_tv
        from jarvis_commands import (
            detectar_comando_compacto, detectar_comando_dispositivo_salida, detectar_comando_energia,
            detectar_comando_monitores, detectar_comando_multimedia, detectar_comando_tema,
            detectar_cerrar_programa, detectar_comando_ventanas, detectar_comando_volumen,
            detectar_comando_widget_juegos, detectar_volumen_equipo,
        )

        orden = (jarvis_tv.detectar(texto) or detectar_comando_monitores(texto)
                 or detectar_comando_ventanas(texto) or detectar_comando_multimedia(texto)
                 or detectar_comando_energia(texto) or detectar_comando_tema(texto)
                 or detectar_comando_compacto(texto) or detectar_comando_widget_juegos(texto)
                 or jarvis_reminders.detectar_comando(texto)
                 or jarvis_pestanas.detectar(texto) or detectar_cerrar_programa(texto))
        if orden is None:
            import jarvis_sistema_avanzado

            # Sin las que preguntan (servicios, cierre forzado): las encadenadas no se confirman.
            candidata = jarvis_sistema_avanzado.detectar(texto)
            if candidata is None:
                import jarvis_pausa_escucha

                candidata = jarvis_pausa_escucha.detectar(texto)  # 2026-12-02: también encadenada
            if candidata is not None and candidata[0] != "service_control" \
                    and candidata[1].get("action") != "kill_hung":
                orden = candidata
        if orden is None:
            import jarvis_camaras

            # Luz, foto, mostrar y avisos (2026-12-05); la sirena no: siempre se confirma aparte.
            candidata = jarvis_camaras.detectar(texto)
            if candidata is not None and candidata[0] != "camera_siren":
                orden = candidata
        if orden is not None:
            return orden
        if (porcentaje := detectar_comando_volumen(texto)) is not None:
            return "set_system_volume", {"percentage": porcentaje}
        if (volumen := detectar_volumen_equipo(texto)) is not None:
            return volumen
        if (dispositivo := detectar_comando_dispositivo_salida(texto)) is not None:
            return "set_output_device", {"device": dispositivo}
        return None

    def _rutina_de_evento_con_ordenes(self, texto: str) -> "jarvis_routines.RoutineCreationRequest | None":
        """«Cuando conecte un pendrive, abrí el Explorador»: cada paso con las órdenes directas."""
        detectado = jarvis_routines.detectar_disparador(texto)
        if detectado is None or not detectado[2]:
            return None
        trigger, programa, resto, automatica = detectado
        if trigger in jarvis_routines.DISPARADORES_PROGRAMA and not programa:
            return None
        from jarvis_app_ordenes import OrdenesMixin

        if trigger in jarvis_routines.DISPARADORES_CONSUMO:  # «apagalo y avisame» (2026-12-21)
            pasos, ordenes = jarvis_routines.pasos_de_consumo(trigger, programa, resto)
            for orden in ordenes:
                directa = self._direct_tool_for(orden)
                pasos_orden = [{"tool": directa[0], "arguments": dict(directa[1])}] if directa else [
                    {"tool": h, "arguments": a} for h, a in OrdenesMixin._pasos_de(self, orden) or ()]
                if not pasos_orden:
                    return None
                pasos = pasos_orden + pasos  # primero lo que hace, después el aviso
            if not pasos or any(p["tool"] not in jarvis_routines._ROUTINE_ALLOWED_TOOLS for p in pasos):
                return None
            return jarvis_routines.solicitud_de_evento(trigger, programa, pasos, automatica)
        encadenada = self._chained_orders(resto)
        if encadenada is not None:
            pasos = [{"tool": p.tool, "arguments": dict(p.arguments)} for p in encadenada.steps]
        else:
            orden = self._direct_tool_for(resto)
            if orden is None:
                rutina = jarvis_routines.buscar_rutina_por_frase(resto)
                if rutina is not None:
                    pasos = [{"tool": p.tool, "arguments": dict(p.arguments)} for p in rutina.steps]
                else:  # también luces, enchufes, Spotify…
                    pasos = [{"tool": h, "arguments": a} for h, a in OrdenesMixin._pasos_de(self, resto) or ()]
            else:
                pasos = [{"tool": orden[0], "arguments": dict(orden[1])}]
        if not pasos or any(p["tool"] not in jarvis_routines._ROUTINE_ALLOWED_TOOLS for p in pasos):
            return None
        if trigger == jarvis_routines.DISPARADOR_CAMARA:
            # Al detectar a alguien, la luz se apaga sola (2026-12-05: quedaba prendida toda la noche).
            for paso in pasos:
                argumentos = paso["arguments"]
                if paso["tool"] == "camera_light" and argumentos.get("on") and not (
                        argumentos.get("minutes") or argumentos.get("seconds")):
                    paso["arguments"]["minutes"] = 3
        return jarvis_routines.solicitud_de_evento(trigger, programa, pasos, automatica)

    def _rutina_de_plazo(self, texto: str) -> "jarvis_routines.RoutineCreationRequest | None":
        """«Cerrá Discord en 10 minutos», «a las 22 apagá la luz», «todos los días a las 8 prendé la luz»: cualquier orden
        que Jarvis sepa hacer sola, para más tarde (2026-12-20; antes solo el apagado del equipo, y lo demás iba a la IA)."""
        import re
        from datetime import datetime, timedelta

        import jarvis_frases
        import jarvis_reminders
        from jarvis_app_ordenes import OrdenesMixin

        normal, _mapa = jarvis_reminders._normalizar_con_mapa(jarvis_frases.sin_rodeos(texto))
        aviso = re.match(rf"^{jarvis_reminders._VERBO_RECORDAR}\s+(?P<resto>.+)$", normal)
        if aviso is not None and jarvis_reminders._RECURRENTE.search(normal):
            return RutinasMixin._aviso_repetido(self, aviso.group("resto"))
        if not normal or jarvis_frases.es_indicativo(jarvis_frases.primera_palabra(normal)) or re.search(r"\b(?:rutina|recordame|recuerdame|avisame|despertame|despiertame|alarma|temporizador)\b", normal):
            return None
        dias, resto = jarvis_routines._dias_recurrentes(normal)
        ahora = datetime.now()
        relativo = re.search(rf"(?:^|\s)(?:en|dentro\s+de)\s+(?:unos?\s+)?({jarvis_reminders.DURACION})(?=\s|$)", resto)
        absoluto = None if relativo is not None else re.search(rf"(?:^|\s)(?:{jarvis_reminders.CUANDO_ABS})(?=\s|$)", resto)
        plazo = relativo or absoluto
        if plazo is None or (relativo is not None and dias is not None):
            return None
        if jarvis_frases.es_indicativo(jarvis_frases.primera_palabra(resto[plazo.end():].strip())) and not resto[:plazo.start()].strip():
            return None  # «a las 15 cierran los bancos»
        orden = re.sub(r"^(?:y|,)\s+|\s+(?:y|,)$", "", f"{resto[:plazo.start()]} {resto[plazo.end():]}".strip(" ,.;")).strip()
        if len(orden) < 4:
            return None
        pasos = OrdenesMixin._pasos_de(self, " ".join(orden.split()))
        permitidas = jarvis_routines._ROUTINE_ALLOWED_TOOLS - {"set_reminder"}
        energia = bool(pasos) and any(h == "power_control" for h, _a in pasos)
        if energia and (len(pasos) < 2 or pasos[-1][0] != "power_control" or not jarvis_frases.heredar_verbo(orden)):
            # Solo el equipo: lo arma el atajo de energía. Con dos verbos («cerrá Discord y apagá la pc en 30 minutos»)
            # no se sabe si el plazo es de las dos cosas.
            return None
        if not pasos or len(pasos) > jarvis_routines.MAX_PASOS or any(h not in permitidas for h, _a in pasos):
            return None
        if relativo is not None:
            segundos = jarvis_reminders.segundos_de(relativo.group(1))
            if segundos <= 0:
                return None
            momento = (ahora + timedelta(seconds=segundos)).replace(microsecond=0)
            if energia:
                # «apaga todas las luces, la tele y la pc dentro de 15 minutos» (2026-12-29, 27 s en la IA): igual que el
                # atajo de energía, la cuenta atrás arranca antes para terminar justo a tiempo.
                import jarvis_power

                momento = max(momento - timedelta(seconds=jarvis_power.CUENTA_ATRAS_RUTINA),
                              ahora.replace(microsecond=0) + timedelta(seconds=2))
            hora = f"{momento:%H:%M:%S}"
        else:
            # «todos los días a las 8» son las 8, aunque ahora falte menos para las 20.
            momento = jarvis_reminders.momento_de(absoluto, ahora if dias is None else ahora.replace(hour=0, minute=0, second=0))
            hora = f"{momento:%H:%M}"
        registro = getattr(self, "tool_registry", None)
        try:
            automatica = registro is not None and not jarvis_routines.acciones_con_permiso((h for h, _a in pasos), registro)
        except Exception:
            automatica = False
        return jarvis_routines.RoutineCreationRequest(
            name=jarvis_routines._nombre_libre(f"{orden[:50].capitalize()} {hora}"), time=hora,
            days=str(momento.isoweekday()) if dias is None else dias,
            steps_json=json.dumps([{"tool": h, "arguments": a} for h, a in pasos], ensure_ascii=False, separators=(",", ":")),
            automatic=automatica, once=dias is None)

    def _aviso_repetido(self, resto: str) -> "jarvis_routines.RoutineCreationRequest | None":
        """«Recordame todos los días a las 9 tomar la pastilla» → una rutina que lo dice (antes avisaba una sola vez)."""
        import re
        from datetime import datetime

        import jarvis_reminders

        dias, sobra = jarvis_routines._dias_recurrentes(resto)
        cuando = re.search(rf"(?:^|\s)(?:{jarvis_reminders.CUANDO_ABS})(?=\s|$)", sobra)
        if dias is None or cuando is None:
            return None
        que = re.sub(r"^(?:que|de|para)\s+", "", " ".join(f"{sobra[:cuando.start()]} {sobra[cuando.end():]}".split())).strip(" ,.")
        if len(que) < 3:
            return None
        hora = f"{jarvis_reminders.momento_de(cuando, datetime.now().replace(hour=0, minute=0, second=0)):%H:%M}"
        return jarvis_routines.RoutineCreationRequest(
            name=jarvis_routines._nombre_libre(f"Recordatorio: {que[:50]}"), time=hora, days=dias,
            steps_json=json.dumps([{"tool": "say_text", "arguments": {"text": f"Recordatorio: {que}."}}], ensure_ascii=False,
                                  separators=(",", ":")))

    def _find_undo_routine(self, texto: str) -> "jarvis_routines.Routine | None":
        """«Desactiva el modo gaming 2K»: si esa rutina cambió los monitores y hay una
        configuración guardada de antes, se vuelve a ella (comando directo, sin la IA)."""
        resto = jarvis_routines.frase_a_deshacer(texto)
        if resto is None:
            return None
        rutina = jarvis_routines.buscar_rutina_por_frase(resto)
        if rutina is None:
            return None
        pasos: list[jarvis_routines.RoutineStep] = []
        modos = self._modos_activos
        cambios = modos.pop(rutina.identifier, []) if isinstance(modos, dict) else []
        # Lo reversible que cambió al activarlo, del último al primero (los monitores van aparte).
        for deshacer in reversed(cambios):
            if deshacer.herramienta != "configure_display":
                pasos.append(jarvis_routines.RoutineStep(deshacer.herramienta, dict(deshacer.argumentos)))
        if any(p.tool == "configure_display" for p in rutina.steps) and jarvis_displays.base_desde_texto(
                core.obtener_preferencia(jarvis_displays.PREFERENCIA_BASE)) is not None:
            pasos.append(jarvis_routines.RoutineStep("restore_display_config", {"routine": rutina.name}))
        if not pasos:
            return None
        return jarvis_routines.Routine(
            -rutina.identifier, f"Desactivar {rutina.name}", "", (), tuple(pasos), jarvis_routines.DISPARADOR_FRASE,
        )

    def _start_phrase_routine(self, rutina: "jarvis_routines.Routine", command: str) -> None:
        self._start_busy(f"COMANDO: {rutina.name.upper()}")
        threading.Thread(
            target=self._phrase_routine_worker,
            args=(rutina, command, self.conversation_id, self.cancel_token),
            name="JarvisComandoPersonalizado",
            daemon=True,
        ).start()

    def _phrase_routine_worker(
        self,
        rutina: "jarvis_routines.Routine",
        command: str,
        conversation_id: str,
        cancel_token: CancellationToken | None,
    ) -> None:
        """Lo pediste con tu frase: se ejecuta como un comando directo, sin
        aprobar el plan; solo apagar/reiniciar/suspender pide confirmación."""
        started = time.perf_counter()
        resultados: list[str] = []
        lote = self._start_display_batch()
        historial = getattr(self, "deshacer", None)
        if not isinstance(historial, jarvis_deshacer.Historial):
            historial = None
        antes = historial.instantanea() if historial is not None else []
        for paso in rutina.steps:
            nombre = paso.tool
            try:
                nombre = self.tool_registry.get(paso.tool).display_name
                if paso.tool == "power_control" and not self._request_power_confirmation(
                    str(paso.arguments.get("action"))
                ):
                    resultados.append("No apagué, reinicié ni suspendí el equipo.")
                    break
                resultado = self.tool_registry.execute(
                    paso.tool,
                    paso.arguments,
                    confirmed=True,
                    origin="frase",
                    cancel_token=cancel_token,
                )
                resultados.append(str(resultado))
            except ToolCancelledError:
                resultados.append("Cancelé el resto del comando.")
                break
            except Exception as error:
                if not isinstance(error, ToolError):
                    logging.exception("Falló un paso del comando %s.", rutina.name)
                resultados.append(f"«{nombre}» falló: {error}")
                break
        if historial is not None and rutina.identifier > 0:
            # «Desactivá el modo cine» vuelve atrás todo lo reversible que cambió (2026-11-19).
            cambios = [d for d in historial.nuevas_desde(antes) if d.herramienta]
            if cambios:
                self._modos_activos[rutina.identifier] = cambios
        try:
            if (revertido := self._confirm_display_batch(lote, rutina.name)) is not None:
                resultados.append(revertido)
        except Exception:
            logging.exception("No se pudo confirmar o restaurar la configuración de monitores.")
            resultados.append("No pude restaurar la configuración de monitores anterior.")
        respuesta = f"{rutina.name}: " + " ".join(r for r in resultados if r) if resultados else rutina.name
        try:
            core.guardar_turno(conversation_id, command, respuesta)
        except Exception:
            logging.exception("No se pudo guardar el comando personalizado en memoria.")
        audio = None
        if self.audio_enabled:
            try:
                audio = core.generar_audio_tts(respuesta)
            except Exception:
                logging.exception("No se pudo generar el audio del comando personalizado.")
        self.events.put(("answer", respuesta, audio, time.perf_counter() - started))

    def _show_routines_panel(self) -> None:
        """Muestra la sección Rutinas de la ventana principal."""
        self.root.deiconify()
        self.root.lift()
        self._show_page("rutinas")

    def _load_routines_page(self) -> None:
        """La sección Rutinas se crea la primera vez y se refresca al volver."""
        if self._routines_panel is not None and self._routines_panel.is_open():
            self._routines_panel.refresh()
            return
        self._routines_panel = RoutinesPanel(
            self._pages["rutinas"], self.tool_registry, incrustado=True
        )

    def _check_scheduled_routines(self) -> None:
        if self._closing:
            return
        try:
            for routine in jarvis_routines.reclamar_rutinas_vencidas():
                self.events.put(("routine_due", routine))
        except Exception as error:
            logging.exception("No se pudieron comprobar las rutinas programadas.")
            if not self._routine_scheduler_error_reported:
                self.events.put(("routine_scheduler_error", str(error)))
                self._routine_scheduler_error_reported = True
        finally:
            if not self._closing and self.root.winfo_exists():
                # Cada 2 s: lo programado al segundo («dentro de 10 minutos») sale a tiempo.
                self.root.after(2000, self._check_scheduled_routines)

    def _start_next_pending_routine(self) -> None:
        if (
            self._closing
            or self.busy
            or self._routine_active
            or self._pending_plan_reply is not None
        ):
            return
        try:
            routine = self._pending_routines.get_nowait()
        except queue.Empty:
            return
        self._routine_active = True
        self._start_busy(f"RUTINA PROGRAMADA: {routine.name.upper()}")
        threading.Thread(
            target=self._routine_worker,
            args=(routine, self.cancel_token),
            name=f"JarvisRoutine-{routine.identifier}",
            daemon=True,
        ).start()

    def _routine_worker(
        self,
        routine: jarvis_routines.Routine,
        cancel_token: CancellationToken | None = None,
    ) -> None:
        try:
            actions = tuple(
                PlannedAction(
                    tool=self.tool_registry.get(step.tool),
                    arguments=self.tool_registry.validate_arguments(
                        step.tool,
                        step.arguments,
                    ),
                )
                for step in routine.steps
            )
            # 2026-12-10: «Extender monitor 3» preguntaba aunque el monitor ya estuviera extendido. Los cambios de
            # monitores que ya están hechos se sacan antes de preguntar; si no queda nada, no se pregunta.
            pendientes = []
            for action in actions:
                hecho = ya_hecho(action)
                if hecho:
                    logging.info("Rutina %s: %s No hace falta repetirlo.", routine.name, hecho)
                else:
                    pendientes.append(action)
            if not pendientes:
                self.events.put(("routine_skipped", routine))
                return
            actions = tuple(pendientes)
            goal = f"Ejecutar la rutina programada «{routine.name}»"
            automatic = jarvis_routines.puede_ejecutarse_sin_preguntar(
                routine,
                self.tool_registry,
            )
            cuenta_atras = jarvis_routines.requiere_cuenta_atras(routine.steps)
            plan_aprobado = False
            if cuenta_atras:
                accion = next(
                    str(s.arguments.get("action"))
                    for s in routine.steps
                    if s.tool == "power_control"
                )
                if not self._request_power_countdown(routine.name, accion):
                    self.events.put(
                        ("routine_result", routine, False, "Cancelaste la rutina a tiempo.")
                    )
                    return
                logging.info("Rutina %s: nadie canceló la cuenta atrás.", routine.name)
            elif automatic:
                logging.info("Rutina %s ejecutada sin preguntar (permiso automático).", routine.name)
            elif not (plan_aprobado := self._request_plan_confirmation(goal, actions)):
                self.events.put(
                    ("routine_result", routine, False, "No aprobaste esta ejecución.")
                )
                return

            origen = (self.ORIGEN_TRAS_ACCION if routine.trigger == jarvis_routines.DISPARADOR_TRAS_ACCION else "rutina")
            results: list[str] = []
            lote = self._start_display_batch()
            try:
                for indice, action in enumerate(actions):
                    # 2026-12-19: si lo de antes falla (un foco sin Wi-Fi, la tele que no contesta), el equipo se apaga
                    # igual: antes un paso caído cortaba la rutina y la PC quedaba prendida toda la noche.
                    falta_apagar = cuenta_atras and action.tool.name != "power_control" and any(
                        otra.tool.name == "power_control" for otra in actions[indice + 1:])
                    try:
                        result = self.tool_registry.execute(
                            action.tool.name,
                            action.arguments,
                            # La cuenta atrás ya fue el aviso de la acción de energía. Aprobar el plan
                            # cubre sus pasos de riesgo alto, salvo CONFIRMACION_PROPIA (2026-12-09: «Desactivar
                            # monitor 3» pedía el plan y después otra vez la acción).
                            confirmed=action.tool.risk is ToolRisk.MEDIUM
                            or (cuenta_atras and action.tool.name == "power_control")
                            or (plan_aprobado and plan_cubre(action.tool)),
                            origin=origen,
                            cancel_token=cancel_token,
                        )
                    except ToolConfirmationRequired:
                        if not self._request_tool_confirmation(
                            action.tool,
                            action.arguments,
                        ):
                            self.events.put(
                                (
                                    "routine_result",
                                    routine,
                                    False,
                                    "La rutina se detuvo porque rechazaste una acción de riesgo alto.",
                                )
                            )
                            return
                        result = self.tool_registry.execute(
                            action.tool.name,
                            action.arguments,
                            confirmed=True,
                            origin=origen,
                            cancel_token=cancel_token,
                        )
                    except Exception as error:
                        if not falta_apagar or isinstance(error, ToolCancelledError):
                            raise
                        logging.warning("Rutina %s: falló «%s» (%s); sigo con el apagado.", routine.name,
                                        action.tool.label, error)
                        result = f"No pude hacer «{action.tool.label}»: {error}"
                    results.append(str(result))
            finally:
                # Una sola confirmación para todos los cambios de monitores de la rutina.
                revertido = self._confirm_display_batch(lote, routine.name)
            if revertido is not None:
                self.events.put(("routine_result", routine, False, "\n".join([*results, revertido])))
                return
        except ToolError as error:
            logging.exception("No se pudo ejecutar la rutina %s.", routine.name)
            self.events.put(("routine_result", routine, False, str(error)))
        except Exception as error:
            logging.exception("Falló la ejecución de la rutina %s.", routine.name)
            self.events.put(
                (
                    "routine_result",
                    routine,
                    False,
                    f"{type(error).__name__}: {error}",
                )
            )
        else:
            self.events.put(
                ("routine_result", routine, True, "\n".join(results))
            )
