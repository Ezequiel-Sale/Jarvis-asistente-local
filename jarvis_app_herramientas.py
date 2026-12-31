"""Herramientas: los ``_tool_*`` que no son de otro tema (ventanas, navegador, volumen, tema,
juegos, limpieza, resumen del día, deshacer, archivos, ayuda) y la limpieza de disco.

Parte de ``JarvisApp`` (jarvis_app.py), que hereda de esta clase. Los métodos usan
los atributos de la app (``self.root``, ``self.events``, ``self.tool_registry``…).
"""

import jarvis_buenos_dias
import jarvis_buscar_archivos
import jarvis_cierre
import jarvis_correo
import jarvis_documentos
import jarvis_gestor_archivos
import jarvis_cleanup
import jarvis_comandos
import jarvis_core as core
import jarvis_gpu_tuning
import jarvis_routines
import jarvis_theme
import jarvis_windows
import logging
import queue
import subprocess
import threading
import time
import tkinter as tk
from datetime import datetime
from jarvis_audio_devices import (
    cambiar_dispositivo_salida, cambiar_volumen_sistema, obtener_volumen_sistema, silenciar_sistema,
)
from jarvis_commands import normalizar_url_web, obtener_primer_video_youtube
from jarvis_system import (
    abrir_nueva_pestana_brave,
    cambiar_estado_ventana_brave,
    encontrar_brave,
    iniciar_ejecutable_juego,
    localizar_ejecutable_juego,
    navegar_en_ventana_brave,
)
from jarvis_theme import CYAN, MUTED, PANEL, PANEL_LIGHT, TEXT
from pathlib import Path
from urllib.parse import quote_plus


class HerramientasMixin:
    # --- HOME LAB (2026-12-06) -------------------------------------------------------------------------

    def _iniciar_homelab(self) -> None:
        import jarvis_cortes
        import jarvis_homelab
        import jarvis_identificar
        import jarvis_router2
        import socket

        try:
            self.homelab = jarvis_homelab.Base()
            tv = getattr(self, "tv", None)
            corregidos = self.homelab.limpiar_nombres_por_ip(tv.macs() if tv is not None else [], socket.gethostname())
            if corregidos:
                logging.info("Red: %d aparatos tenían el nombre de otro; corregidos.", len(corregidos))
            self.homelab_aparatos = jarvis_homelab.VigilanteAparatos(
                self.homelab, self.events.put, self._nombres_de_la_red,
                libre=lambda: not self.__dict__.get("_jugando"), identificar=jarvis_identificar.identificar)
            self.homelab_aparatos.iniciar()
            self.homelab_cortes = jarvis_cortes.VigilanteCortes(self.homelab, self._vecinos_de_la_red)
            self.homelab_cortes.iniciar()
            self.homelab_router2 = jarvis_router2.VigilanteRouter2(
                self.homelab, lambda texto: self.events.put(("router2_aviso", texto)), self._camaras_de_la_red,
                escanear=self.homelab_aparatos.escanear_ya)
            self.homelab_router2.iniciar()
        except Exception:
            logging.exception("No se pudo iniciar HOME LAB.")
            self.homelab = None

    def _vecinos_de_la_red(self) -> list[str]:
        """Las IP de los aparatos vistos hace poco: si contestan y el router no, el que falla es el router."""
        import time as _time

        ahora = _time.time()
        aparatos = [a for a in self.homelab.aparatos() if a.ip and a.en_linea(ahora, 3600.0)]
        return [a.ip for a in sorted(aparatos, key=lambda a: (a.aleatoria, -a.ultima))]

    def _camaras_de_la_red(self) -> list[tuple[str, str]]:
        """[(nombre, ip)] de las cámaras: cuelgan del segundo router y al volver dicen si se había apagado."""
        import jarvis_camaras

        nombres = [(jarvis_camaras.como_se_llama(c).removeprefix("la "), c["ip"]) for c in self._camaras().camaras]
        return [(nombre[:1].upper() + nombre[1:], ip) for nombre, ip in nombres]

    def _resumen_router2(self, detallados: list) -> str:
        """Cómo anda el segundo router y cuánto se cayó («» si no hay)."""
        import jarvis_router2

        anda = getattr(self.__dict__.get("homelab_router2"), "anda", None)
        return jarvis_router2.resumen(detallados, anda if isinstance(anda, bool) else None)

    def _hay_internet(self) -> bool:
        """Lo último que vio la vigilancia de cortes; sin ella (o recién arrancado), si la PC está conectada."""
        import jarvis_disparadores

        visto = getattr(self.__dict__.get("homelab_cortes"), "hay_internet", None)
        return visto if isinstance(visto, bool) else jarvis_disparadores.hay_internet()

    def _nombres_de_la_red(self) -> dict[str, str]:
        """Las IP que Jarvis ya conoce, con nombre: router, esta PC, cámaras y tele."""
        import jarvis_camaras
        import jarvis_homelab

        nombres: dict[str, str] = {}
        ip = jarvis_homelab.ip_local()
        if ip:
            nombres[ip] = "Esta PC"
            router = jarvis_homelab.puerta_de_enlace(ip)
            if router:
                nombres[router] = "Router"
        try:
            for camara in self._camaras().camaras:
                nombre = jarvis_camaras.como_se_llama(camara).removeprefix("la ")
                nombres[camara["ip"]] = nombre[:1].upper() + nombre[1:]  # «Cámara del frente»
        except Exception:
            pass
        # La tele (2026-12-06): su IP cambia con el router y por cable tiene otra MAC; se la reconoce por todas las MAC que
        # guardó al conectarse (``ControlTV.macs``). Por la IP de ``tv.json`` no (2026-12-26): la hereda otro aparato.
        tv = getattr(self, "tv", None)
        try:
            for mac in tv.macs() if tv is not None else ():
                nombres[mac] = "Tele"
        except Exception:
            pass
        return nombres

    def _on_red_aparato_nuevo(self, aparato) -> None:
        """Hilo de Tk: un aparato que nunca se vio en la red (decisión del usuario: aviso en la PC y el celular)."""
        import jarvis_homelab

        self._announce(f"Se conectó un aparato nuevo a tu red: {jarvis_homelab.describir_aparato(aparato)}. "
                       "Si es tuyo, ponele un nombre en la sección Red.")

    def _registrar_internet(self, disparador: str) -> None:
        import jarvis_routines

        base = self.__dict__.get("homelab")
        if base is None or self.__dict__.get("homelab_cortes") is not None:
            return  # los anota ``jarvis_cortes``, con más detalle
        try:
            if disparador == jarvis_routines.DISPARADOR_SIN_INTERNET:
                base.registrar_corte()
            elif disparador == jarvis_routines.DISPARADOR_CON_INTERNET:
                base.registrar_vuelta()
        except Exception:
            logging.debug("No se pudo anotar el corte de internet.", exc_info=True)

    def _tool_internet_speed(self) -> str:
        import jarvis_homelab

        bajada, subida, latencia = jarvis_homelab.medir_velocidad()
        base = self.__dict__.get("homelab")
        if base is not None:
            base.guardar_velocidad(bajada, subida, latencia)
        return jarvis_homelab.texto_velocidad(bajada, subida, latencia)

    def _tool_network_devices(self) -> str:
        import time as _time

        import jarvis_homelab

        base = self.__dict__.get("homelab")
        if base is None:
            return "HOME LAB no está disponible."
        aparatos = base.aparatos()
        ahora = _time.time()
        en_linea = [a for a in aparatos if a.en_linea(ahora)]
        nuevos = [a for a in aparatos if not a.conocido]
        texto = f"Hay {len(en_linea)} aparatos conectados a tu red"
        texto += ": " + "; ".join(jarvis_homelab.describir_aparato(a) for a in en_linea) + "." if en_linea else "."
        if nuevos:
            texto += f" {len(nuevos)} sin reconocer: ponele nombre en la sección Red."
        return texto

    def _tool_network_status(self) -> str:
        import time as _time

        import jarvis_cortes
        import jarvis_homelab

        base = self.__dict__.get("homelab")
        if base is None:
            return "HOME LAB no está disponible."
        ahora = _time.time()
        partes = ["Internet anda." if self._hay_internet() else "Ahora no hay internet."]
        partes.append(jarvis_homelab.resumen_cortes(base.cortes(ahora - 7 * 86400), ahora))
        detallados = base.cortes_detallados(ahora - 7 * 86400)
        causas = jarvis_cortes.resumen_causas([c for c in detallados if c[2] != "router2"])
        partes += [texto for texto in (causas, HerramientasMixin._resumen_router2(self, detallados)) if texto]
        medidas = base.velocidades(1)
        if medidas:
            momento, bajada, subida, latencia = medidas[0]
            partes.append(f"La última velocidad que medí ({_time.strftime('%d/%m %H:%M', _time.localtime(momento))}): "
                          + jarvis_homelab.texto_velocidad(bajada, subida, latencia))
        nuevos = [a for a in base.aparatos() if not a.conocido]
        if nuevos:
            partes.append(f"Hay {len(nuevos)} aparatos sin reconocer en la red.")
        return " ".join(partes)

    def _tool_search_knowledge(self, question: str) -> str:
        """ORACLE (2026-12-06): la respuesta con los fragmentos de tus documentos y proyectos."""
        import jarvis_oraculo

        indice = self.__dict__.get("oraculo")
        if indice is None:
            return "La memoria de documentos no está disponible."
        return jarvis_oraculo.responder(indice, question)

    def _tool_knowledge_update(self) -> str:
        indexador = self.__dict__.get("oraculo_indexador")
        if indexador is None:
            return "La memoria de documentos no está disponible."
        indexador.ahora()
        return "Reviso tus documentos y proyectos ahora; lo nuevo se indexa en segundo plano mientras la PC esté libre."

    def _oraculo_libre(self) -> bool:
        """La PC libre para indexar: sin juego abierto, sin la IA ocupada y sin Claude trabajando."""
        juegos = getattr(self, "games_watcher", None)
        if juegos is not None and getattr(juegos, "jugando", None):
            return False
        if self.__dict__.get("_jugando") or getattr(self, "busy", False):
            return False
        claude = self.__dict__.get("_claude_puente")
        return not (claude is not None and claude.ocupado())

    def _tool_docker_control(self, action: str, container: str | None = None) -> str:
        """NEXUS (2026-12-06): ver, iniciar, detener y reiniciar contenedores (``jarvis_docker``)."""
        import jarvis_docker

        if action == "list":
            return jarvis_docker.resumen(jarvis_docker.listar())
        if not container:
            raise ValueError("Decime qué contenedor (por ejemplo, Frigate o la voz a texto).")
        texto = jarvis_docker.accion(container, action)
        if "frigate" in (container or "").lower() and action in ("start", "restart"):
            texto += " Tarda unos 30 segundos en volver a ver las cámaras."
        return texto

    _MORNING_BRIEF_MS = 60000

    def _tool_morning_briefing(self, automatic: bool | None = None) -> str:
        """Resumen del día, o activa/desactiva el que sale solo por la mañana."""
        if automatic is not None:
            core.guardar_preferencia(jarvis_buenos_dias.PREFERENCIA_ACTIVO, "1" if automatic else "0")
            if automatic:
                return "Listo: cada mañana, la primera vez que uses la PC, te daré el resumen del día."
            return "Listo: ya no daré el resumen del día solo. Puedes pedirlo con «buenos días»."
        vigilante = getattr(self, "health_watcher", None)
        return jarvis_buenos_dias.generar(vigilante.ultimo if vigilante is not None else None)

    def _tool_undo_last_action(self) -> str:
        """«Deshaz lo último»: ejecuta la acción inversa de la última acción reversible."""
        deshacer = self.deshacer.sacar()
        if deshacer is None:
            return ("No tengo nada reciente para deshacer (guardo lo que se puede revertir de la "
                    "última media hora: volumen, salida de audio, pestañas, vídeos, ventanas, tema, monitores, "
                    "ajustes de Windows y lo que hizo el piloto).")
        if deshacer.herramienta is not None:
            self.tool_registry.execute(deshacer.herramienta, deshacer.argumentos, confirmed=True, origin="deshacer")
        elif deshacer.accion is not None:
            mensaje = deshacer.accion()
            if isinstance(mensaje, str):  # la acción explica lo que pasa (p. ej. la tarjeta del piloto)
                return mensaje
        return f"Listo, deshecho: {deshacer.descripcion[0].lower()}{deshacer.descripcion[1:]}."

    _FILE_RESULTS_TTL = 10 * 60  # «abre el segundo» vale durante 10 minutos tras buscar

    def _tool_find_files(self, query: str = "", kind: str = "any", days: int = 0,
                         open_best: bool = False) -> str:
        encontrados = jarvis_buscar_archivos.buscar(query, kind, days)
        self._last_file_results = (time.monotonic(), encontrados)
        que = f"«{query}»" if query else "archivos de ese tipo"
        if not encontrados:
            return (f"No encontré {que} en Escritorio, Documentos, Descargas, Imágenes, Vídeos ni Música "
                    "(busco por el nombre del archivo).")
        if open_best:
            elegido = jarvis_buscar_archivos.elegir_para_abrir(
                encontrados, jarvis_buscar_archivos.palabras_de(query))
            if elegido is not None:
                self.tool_registry.execute("open_file", {"path": elegido.ruta}, confirmed=True, origin="directo")
                extra = ""
                if len(encontrados) > 1:
                    extra = ("\n\nTambién encontré:\n" + jarvis_buscar_archivos.describir(encontrados)
                             + "\nSi no era ese, dime «abre el segundo», «abre el tercero»…")
                return f"Abrí «{elegido.nombre}».{extra}"
        return ("Encontré:\n" + jarvis_buscar_archivos.describir(encontrados)
                + "\nDime «abre el primero», «abre el segundo»… para abrir uno.")

    def _tool_file_action(self, action: str, path: str, destination: str = "", new_name: str = "") -> str:
        return jarvis_gestor_archivos.accion(action, self._ruta_de_resultado(path), destination, new_name)

    def _ruta_de_resultado(self, path: str) -> str:
        """«2» o «#2» → la ruta del segundo resultado de la última búsqueda de archivos."""
        numero = path.strip().lstrip("#")
        guardado = getattr(self, "_last_file_results", None)
        if numero.isdigit() and guardado and time.monotonic() - guardado[0] <= self._FILE_RESULTS_TTL:
            encontrados = guardado[1]
            if 1 <= int(numero) <= len(encontrados):
                return encontrados[int(numero) - 1].ruta
            raise ValueError(f"La última búsqueda tiene {len(encontrados)} resultados.")
        return path

    def _tool_ask_document(self, path: str, question: str = "Resumilo") -> str:
        return jarvis_documentos.preguntar(self._ruta_de_resultado(path), question or "Resumilo")

    def _tool_connect_account(self, account: str) -> str:
        """Conecta Google u Outlook en segundo plano: el navegador pide la autorización."""
        jarvis_correo.conectar(account, lambda texto: self.events.put(("answer", texto, None, 0.0)))
        if account == "google":
            return "Abro el navegador para que autorices tu cuenta de Google (Gmail y Calendar)."
        return "Pido el código para conectar Outlook…"

    def _tool_clipboard_history(self, action: str, number: int = 2) -> str:
        return jarvis_gestor_archivos.usar_historial(self.portapapeles, action, number)

    def _tool_open_file(self, path: str) -> str:
        jarvis_buscar_archivos.abrir(path)
        return f"Abrí «{Path(path).name}»."

    def _file_choice(self, texto: str) -> tuple[str, dict[str, object]] | None:
        """«Abre el segundo» justo después de buscar archivos → open_file con ese resultado."""
        resumen = jarvis_documentos.detectar_resumen(texto)  # «resumí el segundo»
        guardado = getattr(self, "_last_file_results", None)
        if resumen is not None and guardado and time.monotonic() - guardado[0] <= self._FILE_RESULTS_TTL \
                and 1 <= resumen <= len(guardado[1]):
            return "ask_document", {"path": guardado[1][resumen - 1].ruta, "question": "Resumilo"}
        numero = jarvis_buscar_archivos.detectar_orden(texto)
        if numero is None or not guardado or time.monotonic() - guardado[0] > self._FILE_RESULTS_TTL:
            return None
        encontrados = guardado[1]
        if not 1 <= numero <= len(encontrados):
            return None
        return "open_file", {"path": encontrados[numero - 1].ruta}

    def _tool_show_commands_help(self, topic: str = "", close: bool = False) -> str:
        """«¿Qué puedes hacer?»: abre la guía de comandos (si Jarvis está a la vista) y lo resume.
        ``close``: «cerrá la ventana de comandos» (2026-12-07) la cierra."""
        if close:
            self.events.put(("close_commands_help",))
            return "Listo, cerré la guía de comandos de voz."
        try:
            propias = jarvis_comandos.tus_comandos(jarvis_routines.listar_automatizaciones())
        except Exception:
            logging.exception("No se pudieron leer las rutinas para la ayuda.")
            propias = None
        self.events.put(("show_commands_help", topic))
        return jarvis_comandos.respuesta_ayuda(topic, propias)

    def _close_commands_help(self) -> None:
        """Cierra la guía de comandos si está abierta (hilo de Tk)."""
        ventana = self.__dict__.get("_commands_window")
        self._commands_window = None
        try:
            if ventana is not None and ventana.winfo_exists():
                ventana.destroy()
        except tk.TclError:
            pass

    def _open_commands_help(self, topic: str) -> None:
        """Abre la guía filtrada por el tema; con Jarvis en la bandeja no salta la ventana."""
        try:
            if self.root.state() in ("withdrawn", "iconic"):
                return
        except tk.TclError:
            return
        seccion = jarvis_comandos.seccion_de_tema(topic) if topic else None
        self._show_commands_help(seccion.titulo if seccion else "")

    def _check_morning_brief(self) -> None:
        """Cada minuto: la primera vez que usas la PC por la mañana, da el resumen del día."""
        if self._closing:
            return
        self.root.after(self._MORNING_BRIEF_MS, self._check_morning_brief)
        if self.busy or self.recorder is not None or self._pending_plan_reply is not None:
            return
        vigilante = getattr(self, "games_watcher", None)
        if vigilante is not None and vigilante.jugando:
            return
        try:
            toca = jarvis_buenos_dias.toca_automatico(
                datetime.now(),
                core.obtener_preferencia(jarvis_buenos_dias.PREFERENCIA_ULTIMO),
                core.obtener_preferencia(jarvis_buenos_dias.PREFERENCIA_ACTIVO),
                jarvis_buenos_dias.segundos_inactivo(),
            )
            if not toca:
                return
            core.guardar_preferencia(jarvis_buenos_dias.PREFERENCIA_ULTIMO, datetime.now().date().isoformat())
        except Exception:
            logging.exception("No se pudo revisar el resumen de la mañana.")
            return
        logging.info("Resumen automático de la mañana.")
        self._start_direct_tool_action("morning_briefing", {}, "(resumen automático de la mañana)")

    def _tool_window_control(self, app: str, action: str, monitor: int | None = None) -> str:
        """«minimiza Discord», «maximiza Spotify», «trae el explorador al frente», «cierra Brave del monitor 3»."""
        if len(varias := jarvis_windows.varios_programas(app)) > 1:  # «minimizá Discord y Spotify»
            return " ".join(self._tool_window_control(uno, action, monitor) for uno in varias)
        clave = jarvis_windows.nombre_app(app)
        if monitor is not None:
            import jarvis_vision

            destino = jarvis_vision.elegir_monitor(jarvis_vision.listar_monitores(), monitor)
            user32 = jarvis_windows._user32()
            objetivo = jarvis_windows._monitor_destino(user32, destino)
            hechas, programas = jarvis_windows.cambiar_estado(
                app, action, monitor=monitor,
                en_monitor=lambda v: user32.MonitorFromWindow(v.hwnd, 2) == objetivo)
            if hechas == 0:
                raise RuntimeError(f"Windows no dejó cambiar la ventana de «{app}».")
            verbo = jarvis_windows.ACCIONES_ESTADO[action][0]
            cuantas = f"{hechas} ventanas" if hechas > 1 else "la ventana"
            return f"{verbo.capitalize()} {cuantas} de {', '.join(programas)} del monitor {monitor}."
        if clave in jarvis_windows.PROPIAS:  # su propia ventana, aunque esté oculta en la bandeja
            if action in ("window_minimize", "window_maximize"):
                return self._tool_manage_window("minimize" if action == "window_minimize" else "maximize")
            return self._request_tool_ui_action("show_jarvis" if action == "window_focus" else "restore_jarvis")
        hechas, programas = jarvis_windows.cambiar_estado(app, action)
        verbo = jarvis_windows.ACCIONES_ESTADO[action][0]
        if hechas == 0:
            raise RuntimeError(f"Windows no dejó cambiar la ventana de «{app}».")
        if clave in jarvis_windows.TODO:
            return f"{verbo.capitalize()} todas las ventanas ({hechas})."
        cuantas = f"{hechas} ventanas" if hechas > 1 else "la ventana"
        return f"{verbo.capitalize()} {cuantas} de {', '.join(programas)}."

    def _tool_browser_history(self, action: str, monitor: int | None = None) -> str:
        return jarvis_windows.navegar_historial(action, monitor=monitor)

    def _start_cleanup(self, command: str, solo: str | None) -> None:
        """«Libera espacio»: mide (en un hilo), muestra la tarjeta con casillas y espera."""
        if self.busy or self._pending_plan_reply is not None:
            self._add_message("assistant", "Espera a que termine lo que estoy haciendo y vuelve a pedírmelo.")
            return
        self._start_busy("MIDIENDO CUÁNTO SE PUEDE LIBERAR…")
        conversation_id = self.conversation_id

        def medir() -> None:
            try:
                categorias = jarvis_cleanup.analizar()
            except Exception as error:
                logging.exception("Falló el análisis de limpieza.")
                self.events.put(("direct_action_error", "clean_disk", f"No pude medir el disco: {error}"))
                return
            self.events.put(("cleanup_preview", categorias, solo, command, conversation_id))

        threading.Thread(target=medir, name="JarvisLimpiezaAnalisis", daemon=True).start()

    def _show_cleanup_preview(self, categorias, solo, command, conversation_id) -> None:
        if solo is not None:
            categorias = [c for c in categorias if c.clave == solo]
        if not categorias:
            self._add_message("assistant", "No encontré nada que valga la pena borrar. 👍")
            self._set_idle()
            return
        if self._pending_plan_reply is not None:
            self._add_message("assistant", "Hay otra confirmación abierta; vuelve a pedírmelo después.")
            self._set_idle()
            return
        if solo is not None:
            for categoria in categorias:
                categoria.marcada = True
        reply: queue.Queue[bool] = queue.Queue(maxsize=1)
        self._pending_plan_reply = reply
        self._pending_approval_kind = "cleanup"
        total = sum(c.bytes for c in categorias)
        tarjeta, cuerpo = self._confirmation_card(
            titulo=f"PUEDO LIBERAR HASTA {jarvis_cleanup.tamano_legible(total).upper()}",
            color=CYAN, aprobar="LIBERAR ESPACIO", rechazar="NO BORRAR NADA",
            alto_riesgo=True,  # borra archivos: el celular pide huella
            pista="Marca lo que quieras borrar. Di «sí» para borrar lo marcado o «no». ESC cancela.",
            resumen=f"¿Libero espacio? Hasta {jarvis_cleanup.tamano_legible(total)} (lo marcado en la tarjeta).",
        )
        self._plan_dialog = tarjeta
        marcas: dict[str, tk.BooleanVar] = {}
        seleccion = tk.Label(cuerpo, bg=PANEL_LIGHT, fg=CYAN, font=("Consolas", 9, "bold"))

        def actualizar(*_args) -> None:
            elegido = sum(c.bytes for c in categorias if marcas[c.clave].get())
            seleccion.configure(text=f"Seleccionado: {jarvis_cleanup.tamano_legible(elegido)}")

        for categoria in categorias:
            fila = tk.Frame(cuerpo, bg=PANEL_LIGHT)
            fila.pack(fill="x", pady=2)
            marca = tk.BooleanVar(value=categoria.marcada)
            marca.trace_add("write", actualizar)
            marcas[categoria.clave] = marca
            tk.Checkbutton(
                fila, variable=marca, bg=PANEL_LIGHT, activebackground=PANEL_LIGHT, selectcolor=PANEL,
                fg=TEXT, activeforeground=TEXT, text=categoria.nombre, font=("Segoe UI", 10, "bold"),
                cursor="hand2", anchor="w",
            ).pack(side="left")
            tk.Label(fila, text=jarvis_cleanup.tamano_legible(categoria.bytes), bg=PANEL_LIGHT, fg=CYAN,
                     font=("Consolas", 9, "bold")).pack(side="left", padx=(8, 0))
            tk.Label(fila, text=categoria.descripcion, bg=PANEL_LIGHT, fg=MUTED,
                     font=("Segoe UI", 9)).pack(side="left", padx=(10, 0))
        seleccion.pack(anchor="w", pady=(6, 0))
        actualizar()
        self._cleanup_marks = marcas
        self._set_plan_voice_controls(recording=False)
        self._set_status(self._approval_hint("cleanup"), CYAN)

        def esperar() -> None:
            try:
                aprobado = reply.get(timeout=300)
            except queue.Empty:
                self.events.put(("plan_confirmation_timeout", reply))
                aprobado = False
            self.events.put(("cleanup_decision", aprobado, command, conversation_id))

        threading.Thread(target=esperar, name="JarvisLimpiezaEspera", daemon=True).start()

    def _on_cleanup_decision(self, aprobado: bool, command: str, conversation_id: str) -> None:
        marcas = getattr(self, "_cleanup_marks", {}) or {}
        self._cleanup_marks = {}
        claves = [clave for clave, marca in marcas.items() if marca.get()]
        if not aprobado or not claves:
            self._add_message("assistant", "De acuerdo, no borré nada.")
            self._set_idle()
            return
        self._start_direct_tool_action("clean_disk", {"categories": claves}, command,
                                       conversation_id=conversation_id)

    def _tool_clean_disk(self, categories: list) -> str:
        resultados = jarvis_cleanup.limpiar([str(c) for c in categories])
        try:
            libre = jarvis_cleanup.tamano_legible(jarvis_cleanup.disco_libre())
            extra = f"\nAhora hay **{libre}** libres en el disco del sistema."
        except OSError:
            extra = ""
        return jarvis_cleanup.describir_resultado(resultados) + extra

    def _tool_set_system_volume(self, percentage: int | None = None, change: int | None = None,
                                mute: bool | None = None) -> str:
        if mute is not None:
            silenciar_sistema(mute)
            return "Silencié el equipo." if mute else "Le devolví el sonido al equipo."
        if percentage is None:
            if not change:
                raise ValueError("Decime a qué nivel poner el volumen, o si subirlo o bajarlo.")
            actual = obtener_volumen_sistema()
            percentage = min(100, max(0, actual + change))
            if percentage == actual:
                return f"El volumen ya está al {'máximo' if change > 0 else 'mínimo'} ({actual}%)."
        cambiar_volumen_sistema(percentage)
        return f"Volumen del sistema establecido en {percentage}%."

    def _tool_restart_jarvis(self) -> str:
        """Deja a otro proceso esperando a que éste termine para abrir Jarvis de nuevo, y pide el cierre."""
        import sys

        if not getattr(sys, "frozen", False):
            raise RuntimeError("Solo puedo reiniciarme desde la versión instalada.")
        jarvis_cierre.reabrir_al_terminar(sys.executable)
        logging.info("Reinicio pedido: Jarvis se cierra y se vuelve a abrir.")
        threading.Timer(2.5, lambda: self.events.put(("tray_exit",))).start()  # que llegue a decir la respuesta
        return "Me reinicio: vuelvo en unos segundos."

    ESPERAS_SALIDA_AUDIO = (1.5, 3.0)

    def _tool_set_output_device(self, device: str, *, dormir=time.sleep) -> str:
        """2026-11-23 07:28: al desconectar los auriculares, Windows se quedó un instante sin ninguna
        salida («Dispositivos de salida disponibles: ninguno») y la rutina falló; a los 4 s ya
        estaban. Si no hay ninguna salida, se espera y se reintenta."""
        import jarvis_audio_devices

        for espera in (*self.ESPERAS_SALIDA_AUDIO, None):
            try:
                name = cambiar_dispositivo_salida(device)
                return f"Salida de audio cambiada a {name}."
            except jarvis_audio_devices.DispositivoNoEncontrado as error:
                if espera is None or "disponibles: ninguno" not in str(error):
                    raise
                logging.info("Windows todavía no tiene salidas de audio; reintento en %.1f s.", espera)
                dormir(espera)
        raise AssertionError("inalcanzable")

    def _tool_set_theme(self, theme: str) -> str:
        return self._request_tool_ui_action("set_theme", theme)

    def _tool_fix_jarvis_scaling(self) -> str:
        return self._request_tool_ui_action("rescale_jarvis")

    def _set_theme(self, nombre: str) -> str:
        """Hilo de Tk: cambia los colores de todo sin reiniciar y guarda la elección."""
        nombre = jarvis_theme.nombre_valido(nombre)
        ajustes = self.__dict__.get("_ajustes_tarjetas")
        if ajustes is not None:  # tiene sus colores: lo que se haya pintado con los del tema que se va, antes de perderlos
            ajustes.tenir()
        mapa = jarvis_theme.activar(nombre)
        jarvis_theme.recolorear(self.root, mapa)
        self._configure_styles()
        self._draw_orb()
        redibujar_tele = self.__dict__.get("_tv_redibujar")
        if redibujar_tele is not None:  # formas dibujadas de la página Tele (2026-12-02)
            redibujar_tele()
        if self._current_page:
            self._show_page(self._current_page)
        self._refresh_theme_buttons()
        self._aplicar_estilo_tema()
        self._refresh_games_widget(reconstruir=True)
        try:
            core.guardar_preferencia(jarvis_theme.PREFERENCIA, nombre)
        except Exception:
            logging.exception("No se pudo guardar el tema.")
        logging.info("Tema cambiado a %s (%s colores de widgets).", nombre, len(mapa))
        return f"Tema cambiado a {jarvis_theme.ETIQUETAS[nombre]}."

    def _tool_open_new_browser_tab(self, window: bool = False, private: bool = False) -> str:
        brave = encontrar_brave()
        if brave is None:
            raise FileNotFoundError(
                "No encontré Brave. Instálalo o agrega brave.exe al PATH."
            )
        if window or private:  # 2026-11-20: ventana nueva (o de incógnito) en la sesión abierta
            subprocess.Popen([str(brave), "--incognito" if private else "--new-window"], shell=False)
            return "Abrí una ventana de incógnito en Brave." if private else "Abrí una ventana nueva en Brave."
        import jarvis_brave

        if jarvis_brave.abrir_url("", nueva=True):  # sin teclado: anda aunque haya pantalla completa
            return "Abrí una pestaña nueva en Brave."
        if not abrir_nueva_pestana_brave(brave):
            subprocess.Popen([str(brave), "about:blank"], shell=False)
        return "Abrí una pestaña nueva en Brave."

    def _tool_navigate_browser(self, url: str, monitor: int | None = None,
                               screen_name: str | None = None, new_tab: bool = False) -> str:
        url = normalizar_url_web(url)
        brave = encontrar_brave()
        if brave is None:
            raise FileNotFoundError(
                "No encontré Brave. Instálalo o agrega brave.exe al PATH."
            )
        if monitor is None and screen_name:
            monitor = self._monitor_por_nombre(screen_name)
        if monitor is not None:
            return self._navegar_en_monitor(url, brave, monitor, new_tab)
        import jarvis_brave

        if jarvis_brave.abrir_url(url, nueva=new_tab):  # sin teclado (ver jarvis_brave.abrir_url)
            return f"Abrí {url} en una pestaña nueva de Brave." if new_tab else f"Navegué a {url} en Brave."
        if new_tab:
            from jarvis_system import interactuar_con_ventana_brave

            if not interactuar_con_ventana_brave(brave, 0x54, url):  # Ctrl+T y la dirección
                subprocess.Popen([str(brave), url], shell=False)
            return f"Abrí {url} en una pestaña nueva de Brave."
        if not navegar_en_ventana_brave(url, brave):
            subprocess.Popen([str(brave), url], shell=False)
        return f"Navegué a {url} en Brave."

    def _navegar_en_monitor(self, url: str, brave, numero: int, new_tab: bool = False) -> str:
        """En la ventana de Brave que está en ese monitor o, si no hay, en una nueva llevada ahí."""
        import jarvis_pestanas
        import jarvis_vision
        import jarvis_windows

        destino = jarvis_vision.elegir_monitor(jarvis_vision.listar_monitores(), numero)
        user32 = jarvis_windows._user32()
        objetivo = jarvis_windows._monitor_destino(user32, destino)

        def en_ese_monitor(ventanas: list[int]) -> int | None:
            return next((h for h in ventanas if user32.MonitorFromWindow(h, 2) == objetivo), None)

        from jarvis_system import interactuar_con_ventana_brave, obtener_ventanas_brave

        hwnd = en_ese_monitor(obtener_ventanas_brave(brave))
        if hwnd is not None:
            import jarvis_brave

            donde = "una pestaña nueva de Brave" if new_tab else "Brave"
            listo = f"Abrí {url} en {donde}, en el monitor {numero}."
            # 2026-11-30: con Twitch en ese monitor el teclado no navegó y Jarvis dijo que sí. La extensión
            # usa la última ventana de Brave con foco, así que primero se la trae al frente.
            if jarvis_brave.disponible() and jarvis_windows.enfocar_y_esperar(hwnd, user32) \
                    and jarvis_brave.abrir_url(url, nueva=new_tab):
                return listo
            antes_titulo = jarvis_windows.titulo_de(hwnd, user32)
            if interactuar_con_ventana_brave(brave, 0x54 if new_tab else 0x4C, url, lambda _ventanas: hwnd):
                if not jarvis_windows.esperar_pagina(hwnd, antes_titulo, url, user32):
                    raise RuntimeError(f"Escribí {url} en Brave, pero la página del monitor {numero} no cambió.")
                return listo
        antes = {v.hwnd for v in jarvis_windows.listar_ventanas() if v.programa == "brave"}
        subprocess.Popen([str(brave), "--new-window", url], shell=False)
        nueva = jarvis_pestanas._ventana_nueva(antes)
        if nueva is None or not jarvis_windows.mover(nueva, destino):
            return f"Abrí {url} en Brave, pero no pude llevarlo al monitor {numero}."
        user32.ShowWindow(nueva.hwnd, 3)  # SW_MAXIMIZE
        return f"Abrí {url} en una ventana nueva de Brave en el monitor {numero}."

    def _tool_launch_game(self, name: str) -> str:
        folder_name, executable = localizar_ejecutable_juego(name)
        iniciar_ejecutable_juego(executable)
        self._juego_pedido(folder_name)
        texto = f"Inicié {folder_name} con {executable.name}."
        acciones = self._run_game_actions(folder_name)  # «⚙ ACCIONES» de la página Juegos
        if acciones:
            texto += f" Después hago sus {acciones} acciones." if acciones > 1 else " Después hago su acción."
        return texto

    def _tool_manage_window(self, action: str) -> str:
        if action in {"brave_minimize", "brave_maximize"}:
            brave = encontrar_brave()
            if brave is None:
                raise FileNotFoundError(
                "No encontré Brave. Instálalo o agrega brave.exe al PATH."
            )
            state = "minimize" if action == "brave_minimize" else "maximize"
            if not cambiar_estado_ventana_brave(state, brave):
                raise RuntimeError("No encontré una ventana abierta de Brave.")
            return (
                "Minimicé la ventana de Brave."
                if state == "minimize"
                else "Maximicé la ventana de Brave."
            )
        if action == "minimize":
            return self._request_tool_ui_action("minimize_jarvis")
        if action == "maximize":
            return self._request_tool_ui_action("maximize_jarvis")
        raise ValueError(f"Acción de ventana no permitida: {action}")

    def _tool_search_youtube(
        self,
        query: str,
        play_index: int | None = None,
    ) -> str:
        brave = encontrar_brave()
        if brave is None:
            raise FileNotFoundError(
                "No encontré Brave. Instálalo o agrega brave.exe al PATH."
            )
        import jarvis_musica_favorita

        # «mi música favorita» → lo que dice tu recuerdo (o lo que más buscaste), al momento de buscar.
        query, origen = jarvis_musica_favorita.resolver(query)
        if origen:
            logging.info("«Música favorita» resuelta desde %s.", origen)
        if play_index is None:
            url = f"https://www.youtube.com/results?search_query={quote_plus(query)}"
            result = f"Abrí la búsqueda de «{query}» en YouTube."
        else:
            try:
                video_id = obtener_primer_video_youtube(query, play_index)
                url = f"https://www.youtube.com/watch?v={video_id}&autoplay=1"
                result = f"Abrí el resultado {play_index} de «{query}» en YouTube."
            except ValueError as error:
                if "datos de resultados" not in str(error):
                    raise
                # YouTube no dio los resultados: al menos la búsqueda queda abierta (no un error).
                logging.warning("No pude elegir el resultado de YouTube (%s): abro la búsqueda.", error)
                url = f"https://www.youtube.com/results?search_query={quote_plus(query)}"
                result = (f"Abrí la búsqueda de «{query}» en YouTube (no pude elegir el resultado {play_index}: "
                          "YouTube no devolvió la lista).")
        import jarvis_brave

        if not jarvis_brave.abrir_url(url) and not navegar_en_ventana_brave(url, brave):
            subprocess.Popen([str(brave), url], shell=False)
        return result

    def _tool_apply_gpu_profile(self) -> str:
        perfil, dev = self.gpu_watcher.perfil()
        pendientes = jarvis_gpu_tuning.aplicar(perfil, dev)
        self.gpu_watcher.desbloquear()
        core.guardar_preferencia(jarvis_gpu_tuning.PREFERENCIA_MODO, jarvis_gpu_tuning.MODO_COMPLETO)
        self.events.put(("gpu_profile_button",))
        if pendientes:
            raise RuntimeError("El driver de AMD no aceptó todos los valores del perfil.")
        return f"Apliqué el undervolt a la GPU: {jarvis_gpu_tuning.describir(perfil)}."

    def _tool_apply_gpu_fan_curve(self) -> str:
        """Los ventiladores del perfil y el resto de fábrica; el vigilante lo mantiene así."""
        perfil, dev = self.gpu_watcher.perfil()
        estado, _dev_gpu, nombre = jarvis_gpu_tuning.leer_estado()
        ventiladores = jarvis_gpu_tuning.solo_ventiladores(perfil, estado)
        # Primero el modo: si no, el vigilante podría reponer el undervolt en el medio.
        core.guardar_preferencia(jarvis_gpu_tuning.PREFERENCIA_MODO, jarvis_gpu_tuning.MODO_VENTILADORES)
        pendientes = jarvis_gpu_tuning.aplicar(ventiladores, dev)
        self.gpu_watcher.desbloquear()
        self._gpu_profile_enabled = True
        core.guardar_preferencia(jarvis_gpu_tuning.PREFERENCIA_ACTIVO, "1")
        self.events.put(("gpu_profile_button",))
        if pendientes:
            raise RuntimeError("El driver de AMD no aceptó todos los valores de la curva de ventiladores.")
        logging.info("GPU con la curva de ventiladores del perfil y lo demás de fábrica.")
        return (f"Puse solo tu curva de ventiladores en la {nombre}: {jarvis_gpu_tuning.describir_curva(perfil)}. El voltaje, la "
                "VRAM y el límite de energía quedan de fábrica. Si la placa la pierde, la vuelvo a poner.")

    def _tool_reset_gpu_defaults(self) -> str:
        # Primero el vigilante: si no, en dos minutos vuelve a poner el undervolt.
        self._gpu_profile_enabled = False
        core.guardar_preferencia(jarvis_gpu_tuning.PREFERENCIA_ACTIVO, "0")
        self.events.put(("gpu_profile_button",))
        nombre, pendientes = jarvis_gpu_tuning.restablecer()
        if pendientes:
            raise RuntimeError(f"El driver de AMD no aceptó {len(pendientes)} de los valores de fábrica.")
        logging.info("GPU en valores de fábrica; el undervolt automático quedó apagado.")
        return (f"Puse la {nombre} en sus valores de fábrica (voltaje, VRAM, límite de energía y ventiladores) y apagué "
                "el undervolt automático de Jarvis. Para volver a usarlo, activalo en Ajustes o decí «aplica el undervolt».")

    def _tool_gpu_profile_status(self) -> str:
        perfil, _dev = self.gpu_watcher.perfil()
        estado, _dev_gpu, nombre = jarvis_gpu_tuning.leer_estado()
        distintos = jarvis_gpu_tuning.diferencias(perfil, estado)
        voltaje = estado[jarvis_gpu_tuning.OD8_OD_VOLTAGE].actual
        if not distintos:
            return f"El undervolt está aplicado en la {nombre}: {jarvis_gpu_tuning.describir(perfil)}."
        if not jarvis_gpu_tuning.diferencias(jarvis_gpu_tuning.solo_ventiladores(perfil, estado), estado):
            return (f"La {nombre} tiene solo tu curva de ventiladores ({jarvis_gpu_tuning.describir_curva(perfil)}); el voltaje, "
                    "la VRAM y la energía están de fábrica, sin undervolt.")
        if self._gpu_profile_enabled and self.gpu_watcher.solo_ventiladores is True:
            return (f"La {nombre} no tiene aplicada tu curva de ventiladores. " + (
                "Di «aplica la curva de ventiladores» para ponerla." if self.gpu_watcher.bloqueado
                else "La reaplico sola en la próxima revisión."))
        vigilancia = "Lo reaplico solo en la próxima revisión." if self._gpu_profile_enabled and not \
            self.gpu_watcher.bloqueado else "Di «aplica el undervolt» para ponerlo."
        return (f"El undervolt NO está aplicado en la {nombre} (voltaje actual {voltaje:+d} mV, "
                f"{len(distintos)} valores distintos del perfil). {vigilancia}")

    def _tool_set_compact_mode(self, enabled: bool) -> str:
        return self._request_tool_ui_action("set_compact", enabled)
