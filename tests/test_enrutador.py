"""El banco de frases: a dónde va cada orden, dicha como se dice de verdad (2026-12-20). No ejecuta nada."""

import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import banco_de_frases as banco
import jarvis_frases
import jarvis_ordenes_comunes as comunes
from jarvis_app_ordenes import RUTAS_DE_ORDENES, OrdenesMixin

# tú, vos, usted, infinitivo, yo, ellos: Whisper cambia una por otra.
CONJUGACIONES = {
    "abre abrí abra abrir abro abren": ("una pestaña nueva", "Netflix en la tele", "la calculadora"),
    "cierra cerrá cierre cerrar cierro cierran": ("Discord", "la pestaña", "la pestaña número 11"),
    "apaga apagá apague apagar apago apagan": ("la tele", "la luz", "la luz del cuarto", "los ventiladores", "la pc", "el velador", "el monitor 3"),
    "prende prendé prenda prender prendo prenden": ("la tele", "la luz", "la luz de la cámara 77"),
    "pon poné ponga poner pongo ponen": ("HDMI 2", "HDMI 2 en la tele", "pausa", "el volumen al 20", "pantalla completa",
                                         "el monitor 1 como principal", "un temporizador de 10 minutos", "modo cine"),
    "sube subí suba subir subo suben": ("el volumen", "el volumen de la tele a 15", "los graves"),
    "extiende extendé extienda extender extiendo extienden": ("el monitor 3",),
    "mueve mové mueva mover muevo mueven": ("Brave al monitor 2",),
    "trae traé traiga traer traigo traen": ("Jarvis al frente",),
    "muestra mostrá muestre mostrar muestro muestran": ("las cámaras", "la cámara del frente"),
    "arregla arreglá arregle arreglar arreglo arreglan": ("el escalado del monitor 3",),
    "busca buscá busque buscar busco buscan": ("en YouTube la nona",),
    "reinicia reiniciá reinicie reiniciar reinicio reinician": ("Claude", "Jarvis", "Frigate"),
}


class ConBanco(unittest.TestCase):
    def setUp(self) -> None:
        contexto = banco.aparatos_inventados()
        contexto.__enter__()
        self.addCleanup(contexto.__exit__, None, None, None)

    def directa(self, frase, herramienta, argumentos=None):
        ruta = banco.ruta_de(frase)
        self.assertEqual(ruta.herramienta, herramienta, f"{frase}: {banco.en_una_linea(ruta)}")
        if argumentos is not None:
            self.assertEqual(ruta.argumentos, argumentos, frase)


class ConjugacionesTests(ConBanco):
    def test_every_form_does_the_same(self) -> None:
        for formas, restos in CONJUGACIONES.items():
            primera, *otras = formas.split()
            for resto in restos:
                esperada = banco.ruta_de(f"{primera} {resto}")
                self.assertIsNotNone(esperada.tipo, f"{primera} {resto}")
                for forma in otras:
                    ruta = banco.ruta_de(f"{forma} {resto}")
                    self.assertEqual(banco.en_una_linea(ruta), banco.en_una_linea(esperada), f"{forma} {resto}")

    def test_polite_ways(self) -> None:
        for frase in ("¿me podés apagar la luz?", "quiero que apagues la luz", "necesito apagar la luz", "che jarvis apagá la luz",
                      "podrías apagar la luz por favor", "dale, apagá la luz", "Ajarvis apaga la luz", "apagame la luz ya"):
            with self.subTest(frase=frase):
                self.directa(frase, "lights_control", {"action": "off"})

    def test_place_first(self) -> None:
        self.directa("En el monitor 3 pon pantalla completa", "video_fullscreen", {"enabled": True, "monitor": 3})


class OrdenesNuevasTests(ConBanco):
    def test_music_on_youtube(self) -> None:
        """2026-12-26, jugando: «Pon música YouTube» fue a la IA (en pausa) y no pasó nada."""
        for frase in ("Bone Musica YouTube", "Bon Musica YouTube", "Pon música YouTube", "Poner música de YouTube",
                      "Poné música en YouTube", "Ponemos música en YouTube"):
            with self.subTest(frase=frase):
                ruta = banco.ruta_de(frase)
                self.assertEqual((ruta.tipo, tuple(ruta.argumentos[:2])), ("youtube_search", ("música", 1)))
        self.assertEqual(banco.en_una_linea(banco.ruta_de("Ponemos YouTube")), banco.en_una_linea(banco.ruta_de("Pon YouTube")))
        for frase in ("Bon Jovi en YouTube", "¡Luz les quiero un poco de marzo!"):  # no son órdenes claras
            self.assertIsNone(banco.ruta_de(frase).tipo, frase)

    def test_all_the_lights_is_one_thing(self) -> None:
        """Por voz, sin comas, «todas» quedaba suelto y apagaba también los enchufes."""
        ruta = banco.ruta_de("apagá todas las luces, la tele y la pc")
        self.assertEqual([p.herramienta for p in ruta.partes], ["lights_control", "tv_control", "power_control"])

    def test_the_pc_first(self) -> None:
        for frase, esperadas in (("apagá la pc, la tele y la luz", ["tv_control", "lights_control", "power_control"]),
                                 ("apagá la pc y la tele", ["tv_control", "power_control"])):
            self.assertEqual([p.herramienta for p in banco.ruta_de(frase).partes], esperadas, frase)

    def test_what_is_using_the_memory_misheard(self) -> None:
        for frase in ("Ya está ocupando más memoria RAM", "¿Qué está ocupando más memoria RAM?"):
            self.directa(frase, "list_top_processes", {"sort_by": "memory"})
        for frase in ("Ya está ocupando más memoria RAM que ayer", "Ya está listo el almuerzo"):
            self.assertIsNone(banco.ruta_de(frase).tipo, frase)

    def test_common_orders(self) -> None:
        casos = {
            "subí el volumen": ("set_system_volume", {"change": 10}),
            "bajá un poco el volumen": ("set_system_volume", {"change": -5}),
            "subí 20 el volumen": ("set_system_volume", {"change": 20}),
            "volumen al máximo": ("set_system_volume", {"percentage": 100}),
            "poné el volumen en veinte": ("set_system_volume", {"percentage": 20}),
            "silenciá la pc": ("set_system_volume", {"mute": True}),
            "quitá el silencio": ("set_system_volume", {"mute": False}),
            "pasá al siguiente tema": ("media_control", {"action": "next"}),
            "volvé a la canción anterior": ("media_control", {"action": "previous"}),
            "poné el sonido en la tele": ("set_output_device", {"device": "tv"}),
            "¿a cuánto está el volumen?": ("pc_details", {"what": "volume"}),
            "¿cuántos monitores tengo?": ("pc_details", {"what": "displays"}),
            "¿la tele está prendida?": ("tv_status", {}),
            "pasá Discord al otro monitor": ("move_window", {"app": "discord", "screen_name": "otro"}),
            "seleccioná todo": ("press_keys", {"keys": "ctrl+a"}),
            "escribí hola mundo": ("type_text", {"text": "hola mundo"}),
            "abrí la última pestaña cerrada": ("browser_tab", {"action": "reopen"}),
            "actualizá Windows": ("open_settings", {"page": "windows_update"}),
            "cerrá Discord, Spotify y Steam": ("close_program", None),
            "Silenciá el televisor": ("tv_control", {"action": "mute"}),
            "Poné Netflix en el televisor": ("tv_open_app", {"app": "netflix"}),
            "Buenos días. ¿Cómo viene el día?": ("morning_briefing", {}),
            "maximizá esta ventana": ("window_control", {"app": "esto", "action": "window_maximize"}),
            "mandale un mensaje a Juan diciendo que llego tarde": ("whatsapp_send", {"chat": "Juan", "text": "llego tarde"}),
            "subí el volumen de Discord": ("set_app_volume", {"app": "discord", "change": 10}),
            "atrasá 30 segundos": ("media_seek", {"seconds": -30}),
            "mové el mouse al monitor 2": ("move_pointer", {"monitor": 2}),
            "poné la luz al máximo": ("lights_control", {"action": "brightness", "level": 100}),
            "poné la tele en silencio": ("tv_control", {"action": "mute"}),
            "conectá el monitor 3": ("configure_display", {"action": "extend", "monitor": 3}),
            "abrí una pestaña de incógnito": ("open_new_browser_tab", {"window": True, "private": True}),
            "googleá recetas de pizza": ("navigate_browser", {"url": "https://www.google.com/search?q=recetas+de+pizza", "new_tab": True}),
            "buscá documentos que hablen de la garantía": ("search_documents", {"query": "la garantia"}),
            "colocá los valores predeterminados de la placa de video": ("reset_gpu_defaults", {}),
            "Aplique el Wunderbolt": ("apply_gpu_profile", {}),
            "Aplica el underworld": ("apply_gpu_profile", {}),
            "Aplicá la curva de ventiladores": ("apply_gpu_fan_curve", {}),
            "Poné solo la curva de los ventiladores de la placa de video": ("apply_gpu_fan_curve", {}),
            "¿Está aplicada la curva de ventiladores?": ("get_gpu_profile_status", {}),
            "Apica el undergolf.": ("apply_gpu_profile", {}),
            "El Underbolt está activado": ("get_gpu_profile_status", {}),
            "Pon el brillo de la luz al 1 por ciento": ("lights_control", {"action": "brightness", "level": 1}),
            "¿Por qué se corta internet?": ("network_status", {}),
            "¿Qué ocupa espacio en el disco D?": ("disk_space_report", {"disk": "D"}),
            "¿Qué puedo borrar?": ("disk_space_report", {"cleanup": True}),
            "¿Qué rutinas me sugerís?": ("suggested_routines", {}),
            "Creá la rutina sugerida": ("answer_suggested_routine", {"answer": "create"}),
            "No me la sugieras más": ("answer_suggested_routine", {"answer": "never"}),
            "¿Qué rutinas tengo?": ("list_routines", {}),
            "Mostrame los cortes de internet": ("network_status", {}),
            "¿Se cayó el segundo router?": ("network_status", {}),
            "¿Cómo está el segundo router?": ("network_status", {}),
            "bajá el brillo de la luz al 5": ("lights_control", {"action": "brightness", "level": 5}),
            "poné el brillo de la luz al máximo": ("lights_control", {"action": "brightness", "level": 100}),
            "bajá el brillo de la luz": ("lights_control", {"action": "dimmer"}),
            "¿Cuánto gasté esta semana?": ("energy_report", {"period": "week"}),
            "¿cuánta luz gasté hoy?": ("energy_report", {"period": "today"}),
            "¿cuánto gastó la tele este mes?": ("energy_report", {"period": "month", "device": "tele"}),
            "¿qué gasta más?": ("energy_report", {"period": "week"}),
            "¿qué consume más memoria?": ("list_top_processes", None),
            "dame el resumen de energía de la semana pasada": ("energy_report", {"period": "last_week"}),
            "desactivá el resumen semanal de energía": ("energy_report", {"weekly_summary": False}),
            "acomodar esclado": ("fix_display_scaling", {}),
        }
        for frase, (herramienta, argumentos) in casos.items():
            with self.subTest(frase=frase):
                self.directa(frase, herramienta, argumentos)

    def test_misheard_and_announced(self) -> None:
        self.directa("Entre la luz de la PC", "lights_control", {"light": "la pc", "action": "on"})
        # 2026-12-24: «el cable de Internet» mal oído.
        self.directa("Desactiva el cable de tu menú.", "network_adapter", {"name": "Ethernet", "state": "off"})
        self.directa("Desactiva el cable de Internet", "network_adapter", {"name": "Ethernet", "state": "off"})
        self.directa("Pregunta: el underbolt está activado?", "get_gpu_profile_status")
        self.directa("Aplique el Wunderbolt", "apply_gpu_profile")
        self.assertIsNone(banco.ruta_de("entre la luz y la sombra").tipo)

    def test_misheard_7ds(self) -> None:
        """2026-12-27: «Ávren si te deseo» era «Abre 7DS»."""
        for frase in ("Ávren si te deseo", "Abre si te deseo.", "Abrí siete DS", "Abre 7DS"):
            with self.subTest(frase=frase):
                ruta = banco.ruta_de(frase)
                self.assertEqual((ruta.tipo, ruta.argumentos[0].rstrip(".")), ("game_action", "7DS"))
        self.assertIsNone(banco.ruta_de("Si te deseo suerte, ¿qué me decís?").tipo)

    def test_music_by_artist(self) -> None:
        self.assertEqual(banco.ruta_de("poné una canción de La Renga").argumentos, ("La Renga", 1))
        self.assertEqual(banco.ruta_de("poné algo de cuarteto").argumentos, ("cuarteto", 1))

    def test_be_quiet(self) -> None:
        for frase in ("callate", "basta", "cancelá", "dejá de hablar"):
            self.assertEqual(banco.ruta_de(frase).tipo, "callar", frase)


class VariasTests(ConBanco):
    def partes(self, frase):
        return [(p.herramienta or p.tipo, p.argumentos) for p in banco.ruta_de(frase).partes]

    def test_one_verb_for_several_things(self) -> None:
        self.assertEqual([h for h, _a in self.partes("apagá la luz y la tele")], ["lights_control", "tv_control"])
        # La voz llega sin comas; la PC, siempre al final.
        for frase in ("apagá la pc, la luz y la tele", "apagá la luz la tele y la pc"):
            self.assertEqual([h for h, _a in self.partes(frase)][-1], "power_control", frase)

    def test_open_and_something_else(self) -> None:
        self.assertEqual([h for h, _a in self.partes("abrí Spotify y poné el volumen al 20")], ["game_action", "set_system_volume"])

    def test_pronouns(self) -> None:
        self.assertEqual(self.partes("prendé la luz del cuarto en azul y bajala al 30")[1],
                         ("lights_control", {"light": "cuarto", "action": "brightness", "level": 30}))
        self.assertEqual(self.partes("abrí Discord y mandalo al monitor 2")[1], ("move_window", {"app": "discord", "monitor": 2}))

    def test_without_commas_or_and(self) -> None:
        """La voz llega sin comas: «Cerrá Discord, abrí Steam y poné el volumen al 50»."""
        self.assertEqual(self.partes("Cerrá Discord, abrí Steam y poné el volumen al 50"),
                         [("close_program", {"names": "discord"}), ("game_action", ("Steam",)), ("set_system_volume", {"percentage": 50})])
        self.assertEqual(self.partes("Escondé Discord y mostrame Brave")[1], ("window_control", {"app": "brave", "action": "window_focus"}))

    def test_the_second_order_is_about_the_tv(self) -> None:
        self.assertEqual(self.partes("Prendé la tele y abrí Netflix")[1], ("tv_open_app", {"app": "netflix"}))
        self.assertEqual(self.partes("Poné la tele en HDMI 1 y subile el volumen")[1], ("tv_control", {"action": "volume_up", "steps": 5}))
        self.assertEqual(self.partes("Prendé la tele y abrí Steam")[1], ("game_action", ("Steam",)))

    def test_pc_fans_are_a_light(self) -> None:
        """«Los ventiladores» son sus luces; «la luz de la PC», el foco; «el ventilador», un enchufe (o la IA)."""
        self.directa("poné los ventiladores en rojo", "lights_control", {"light": "ventiladores", "action": "color", "color": "rojo"})
        self.directa("apagá las luces de los ventiladores de la PC", "lights_control", {"light": "ventiladores", "action": "off"})
        self.assertNotEqual(banco.ruta_de("apagá el ventilador").herramienta, "lights_control")
        for frase in ("apagá la luz del cuarto y los ventiladores", "poné la luz de la pc en azul y los ventiladores en rojo"):
            ruta = banco.ruta_de(frase)
            self.assertIn("ventiladores", str([p.argumentos for p in ruta.partes] or ruta.argumentos), banco.en_una_linea(ruta))

    def test_lights_that_follow_the_music(self) -> None:
        """2026-12-24: qué luces siguen la música; nombrar dos con «y» es una sola orden."""
        for frase, argumentos in (
                ("sincronizá las luces con la música", {"action": "music", "enabled": True}),
                ("sincronizá la luz de la PC y los ventiladores con la música", {"light": "la pc y de ventiladores", "action": "music", "enabled": True}),
                ("sincronizá la luz de la PC con la de los ventiladores de la PC con la música", {"light": "la pc y de ventiladores", "action": "music", "enabled": True}),
                ("sincronizá con la música la luz de la PC y los ventiladores", {"light": "la pc y de ventiladores", "action": "music", "enabled": True}),
                ("sincronizá los ventiladores y la luz de la PC con la música", {"light": "ventiladores y de pc", "action": "music", "enabled": True}),
                ("sacá la luz del cuarto de la música", {"light": "cuarto", "action": "music_remove"}),
                ("dejá de sincronizar los ventiladores", {"light": "ventiladores", "action": "music_remove"}),
                ("sumá la luz del cuarto a la música", {"light": "cuarto", "action": "music_add"}),
                ("dejá de sincronizar las luces", {"action": "music", "enabled": False})):
            self.directa(frase, "lights_control", argumentos)
        self.assertEqual(self.partes("prendé la tele y sincronizá la luz de la PC y los ventiladores con la música")[1:],
                         [("lights_control", {"light": "la pc y de ventiladores", "action": "music", "enabled": True})])

    def test_the_other_light(self) -> None:
        self.assertEqual(self.partes("apagá la luz de la pc y prendé la del cuarto")[1], ("lights_control", {"light": "cuarto", "action": "on"}))

    def test_free_text_is_never_split(self) -> None:
        self.directa("escribí acá hola y abrí la puerta", "type_text", {"text": "hola y abrí la puerta"})
        self.directa("mandale a Juan que apague la luz y cierre la puerta", "whatsapp_send")

    def test_pronoun_in_the_next_phrase(self) -> None:
        app = banco.Anfitrion()
        app._objeto_reciente = ("la luz del cuarto", 100.0)
        with patch("jarvis_app_ordenes.time.monotonic", return_value=110.0):
            self.assertEqual(app._enrutar("ahora bajala al 30")[1:3],
                             ("lights_control", {"light": "cuarto", "action": "brightness", "level": 30}))
        with patch("jarvis_app_ordenes.time.monotonic", return_value=500.0):
            self.assertIsNone(app._enrutar("ahora bajala al 30"))


class ParaDespuesTests(ConBanco):
    def rutina(self, frase):
        ruta = banco.ruta_de(frase)
        self.assertEqual(ruta.tipo, "rutina", f"{frase}: {banco.en_una_linea(ruta)}")
        return ruta.argumentos

    def test_any_order_for_later(self) -> None:
        for frase, herramienta in (("cerrá Discord en 10 minutos", "close_program"), ("apagá la tele en una hora", "tv_control"),
                                   ("a las 22 apagá la luz", "lights_control"), ("apagá la pc en 30 minutos", "power_control"),
                                   ("poné el volumen al 20 en 5 minutos", "set_system_volume")):
            with self.subTest(frase=frase):
                pedido = self.rutina(frase)
                self.assertTrue(pedido.once)
                self.assertIn(herramienta, pedido.steps_json)

    def test_one_verb_with_the_pc_for_later(self) -> None:
        """2026-12-29: «apaga todas las luces, la tele y la pc dentro de 15 minutos» fue a la IA (27 s)."""
        import json

        apagar = {"tool": "power_control", "arguments": {"action": "shutdown"}}
        tele = {"tool": "tv_control", "arguments": {"action": "power_off"}}
        luces = {"tool": "lights_control", "arguments": {"light": "todas", "action": "off"}}
        luz = {"tool": "lights_control", "arguments": {"action": "off"}}
        for frase, pasos in (("apaga todas las luces, la tele y la pc dentro de 15 minutos", [luces, tele, apagar]),
                             ("apagá la luz, la tele y la compu a las 23", [luz, tele, apagar]),
                             ("apagá la pc, la tele y la luz en 15 minutos", [tele, luz, apagar])):
            for voz in (True, False):
                with self.subTest(frase=frase, voz=voz):
                    ruta = banco.ruta_de(frase, voz=voz)
                    self.assertEqual(ruta.tipo, "rutina", banco.en_una_linea(ruta))
                    self.assertEqual(json.loads(ruta.argumentos.steps_json), pasos)
                    self.assertTrue(ruta.argumentos.once)
                    self.assertFalse(ruta.argumentos.automatic)  # con la PC siempre se muestra antes de guardar

    def test_the_countdown_ends_on_time(self) -> None:
        antes = datetime.now()
        hora = self.rutina("apaga la luz, la tele y la pc dentro de 15 minutos").time
        inicio = datetime.strptime(hora, "%H:%M:%S")
        minutos = ((inicio - datetime(1900, 1, 1, antes.hour, antes.minute, antes.second)).total_seconds() % 86400) / 60
        self.assertAlmostEqual(minutos, 14, delta=0.5)  # avisa 60 s antes

    def test_the_delay_is_for_everything(self) -> None:
        """La tele se apagaba en el momento y solo la luz esperaba."""
        pedido = self.rutina("apagá la tele y la luz en 15 minutos")
        self.assertIn("tv_control", pedido.steps_json)
        self.assertIn("lights_control", pedido.steps_json)

    def test_two_verbs_with_the_pc_are_not_guessed(self) -> None:
        self.assertIsNone(banco.ruta_de("cerrá Discord y apagá la pc en 30 minutos").tipo)

    def test_every_day_at_eight_is_eight(self) -> None:
        """A las 08:36, «todos los días a las 8» quedaba a las 20:00."""
        for frase in ("todos los días a las 8 prendé la luz", "apagá la pc todos los días a las 8"):
            pedido = self.rutina(frase)
            self.assertEqual((pedido.time, pedido.once, pedido.days), ("08:00", False, "1,2,3,4,5,6,7"), frase)

    def test_reminders_by_day(self) -> None:
        import jarvis_reminders

        ahora = datetime(2026, 12, 20, 8, 36)  # domingo
        for frase, cuando, que in (("recordame mañana comprar pan", "2026-12-21 09:00", "comprar pan"),
                                   ("recordame el viernes a las 18 pagar la luz", "2026-12-25 18:00", "pagar la luz"),
                                   ("recordame el viernes pagar la luz a las 18", "2026-12-25 18:00", "pagar la luz"),
                                   ("recordame llamar al dentista el domingo", "2026-12-27 09:00", "llamar al dentista")):
            _h, args = jarvis_reminders.detectar_comando(frase, ahora)
            self.assertEqual((args["at"], args["text"]), (cuando, que), frase)

    def test_every_day_reminder_is_a_routine(self) -> None:
        """«Recordame todos los días…» avisaba una sola vez."""
        pedido = self.rutina("recordame todos los días tomar la pastilla a las 9")
        self.assertEqual((pedido.time, pedido.once), ("09:00", False))
        self.assertIn("tomar la pastilla", pedido.steps_json)

    def test_wake_me_up_is_in_the_morning(self) -> None:
        import jarvis_reminders

        ahora = datetime(2026, 12, 20, 8, 36)
        self.assertEqual(jarvis_reminders.detectar_comando("despertame a las 7", ahora)[1]["at"], "2026-12-21 07:00")
        self.assertEqual(jarvis_reminders.detectar_comando("pon una alarma a las 7", ahora)[1]["at"], "2026-12-20 19:00")

    def test_creating_a_routine_does_not_run_its_steps(self) -> None:
        self.assertIsNone(banco.ruta_de("Creá una rutina llamada Noche. Apagá la luz. Cerrá Discord.").tipo)


class NoSonOrdenesTests(ConBanco):
    def test_questions_do_not_act(self) -> None:
        self.directa("¿apagaste la luz?", "lights_status")
        for frase in ("¿cerraste Discord?", "¿va a llover mañana?", "apagaron la luz en todo el barrio", "no apagues la luz",
                      "andá a dormir", "andá a saber"):
            self.assertIsNone(banco.ruta_de(frase).tipo, f"{frase}: {banco.en_una_linea(banco.ruta_de(frase))}")

    def test_small_talk_does_not_act(self) -> None:
        for frase in ("abro la heladera y no hay nada", "apago la tele y me voy a dormir, dijo ella", "cierran los bancos a las 15",
                      "a las 15 cierran los bancos", "abren mañana a las 8", "mañana cierro el negocio temprano",
                      "pongo la mesa en un rato", "cerrá la puerta que entra frío", "poné la pava", "prendé el horno", "mové el auto",
                      "hay que pagar la luz", "la luz está cara este mes", "ayer apagué la tele temprano", "pausa para el almuerzo", "mi hermano trae la comida", "hola", "gracias"):
            with self.subTest(frase=frase):
                self.assertIsNone(banco.ruta_de(frase).tipo, banco.en_una_linea(banco.ruta_de(frase)))


class EnrutadorTests(ConBanco):
    def test_a_broken_detector_does_not_lose_the_order(self) -> None:
        with patch("jarvis_tv.detectar", side_effect=RuntimeError("roto")), self.assertLogs(level="ERROR"):
            self.directa("apagá la luz", "lights_control")

    def test_every_route_can_be_executed(self) -> None:
        import inspect

        fuente = inspect.getsource(OrdenesMixin._ejecutar_ruta)
        for tipo in RUTAS_DE_ORDENES:
            self.assertIn(f'"{tipo}"', fuente)

    def test_the_whole_guide_is_understood(self) -> None:
        """Lo que la guía de comandos promete no puede ir a la IA (salvo lo que es de la IA o depende de algo previo)."""
        import jarvis_comandos

        de_la_ia = {"Manejar la PC por vos", "Scripts a medida", "Archivos y portapapeles", "Tus documentos", "Correo y calendario",
                    "Mirá cómo lo hago", "Brave a fondo (con la extensión)", "Hablar con Jarvis", "Rutinas", "Memoria y conversación",
                    "Consultas", "Ajustes de Windows", "Navegador", "Capturas, servicios y procesos"}
        for seccion in jarvis_comandos.CATALOGO:
            if seccion.titulo in de_la_ia:
                continue
            for comando in seccion.comandos:
                for frase in comando.frase.split(" / "):
                    with self.subTest(frase=frase):
                        self.assertIsNotNone(banco.ruta_de(frase).tipo)


class QueAbrirTests(unittest.TestCase):
    def abrir(self, nombre, apps=(), juegos=()):
        return comunes.que_abrir(nombre, es_juego=lambda n: n.lower() in juegos, es_app=lambda n: n.lower() in apps)

    def test_app_on_a_monitor(self) -> None:
        self.assertEqual(self.abrir("Discord en el monitor 2", apps=("discord",)),
                         [("open_app", {"name": "Discord"}), ("move_window", {"app": "Discord", "monitor": 2})])

    def test_sites_folders_and_settings(self) -> None:
        self.assertEqual(self.abrir("YouTube en la tele"), [("navigate_browser", {"url": "youtube.com", "new_tab": True, "screen_name": "tv"})])
        self.assertEqual(self.abrir("youtube.com"), [("navigate_browser", {"url": "youtube.com", "new_tab": True})])
        self.assertEqual(self.abrir("la configuración de sonido"), [("open_settings", {"page": "sound"})])
        self.assertEqual(self.abrir("configuración de Windows"), [("open_settings", {"page": "home"})])
        self.assertEqual(self.abrir("el administrador de tareas")[0][0], "open_program")
        with patch("jarvis_archivos.carpeta", return_value=Path("D:/Descargas")):
            self.assertEqual(self.abrir("la carpeta Descargas"), [("open_program", {"target": str(Path("D:/Descargas"))})])

    def test_installed_wins_over_the_site(self) -> None:
        self.assertEqual(self.abrir("spotify", apps=("spotify",)), [("open_app", {"name": "spotify"})])
        self.assertEqual(self.abrir("Elden Ring", juegos=("elden ring",)), [("launch_game", {"name": "Elden Ring"})])

    def test_unknown(self) -> None:
        self.assertIsNone(self.abrir("heladera"))


class FrasesTests(unittest.TestCase):
    def test_spelling_changes(self) -> None:
        for forma, infinitivo in (("apague", "apagar"), ("busquen", "buscar"), ("empiece", "empezar"), ("cierres", "cerrar"),
                                  ("extendé", "extender"), ("mostrame", "mostrar"), ("ponga", "poner")):
            self.assertEqual(jarvis_frases.verbo_de(forma)[0], infinitivo, forma)

    def test_nothing_to_rewrite(self) -> None:
        self.assertEqual(jarvis_frases.variantes("¿cuánto es 25 por 4?")[-1:], ["cuánto es 25 por 4"])
        self.assertEqual(jarvis_frases.variantes(""), [])


class VentanasTests(unittest.TestCase):
    def test_waits_only_for_what_jarvis_just_opened(self) -> None:
        import jarvis_windows as w

        reloj = {"t": 100.0}
        ventana = w.Ventana(**{**{c: 0 for c in w.Ventana.__dataclass_fields__}, "programa": "discord", "titulo": "Discord", "pid": -1})
        lecturas = iter([[], [], [ventana]])

        def dormir(segundos):
            reloj["t"] += segundos

        with patch.dict(w._abierto_hace_poco, {"discord": 99.0}, clear=True):
            self.assertTrue(w.esperar_ventana("Discord", listar=lambda: next(lecturas), dormir=dormir, reloj=lambda: reloj["t"]))
            self.assertTrue(w.esperar_ventana("Spotify", listar=lambda: self.fail("no hay que esperar")))

    def test_everything_but(self) -> None:
        import jarvis_windows as w

        def v(hwnd, programa):
            return SimpleNamespace(hwnd=hwnd, programa=programa, titulo=programa, pid=hwnd)

        ventanas = [v(1, "brave"), v(2, "discord"), v(3, "spotify")]
        self.assertEqual([x.hwnd for x in w.elegir(ventanas, "todo menos brave", 99)], [2, 3])
        self.assertEqual([x.hwnd for x in w.elegir(ventanas, "todo menos brave y spotify", 99)], [2])


if __name__ == "__main__":
    unittest.main()
