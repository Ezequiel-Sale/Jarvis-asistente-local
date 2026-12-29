"""Resumen «Buenos días» y precarga del modelo de lenguaje.

Todo simulado: ni red ni Ollama ni hardware reales, ni la base de datos."""

import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

import jarvis_agent as agent
import jarvis_buenos_dias as b
from jarvis_app import JarvisApp


class PhraseTests(unittest.TestCase):
    def test_asks_for_the_brief(self) -> None:
        for texto in ("Buenos días.", "buen día jarvis", "Hey Jarvis, buenos días", "dame el resumen del día",
                      "¿Cómo viene el día?", "resumen del día de hoy"):
            with self.subTest(texto=texto):
                self.assertEqual(b.detectar(texto), ("morning_briefing", {}))

    def test_turns_the_automatic_one_on_and_off(self) -> None:
        self.assertEqual(b.detectar("desactiva el resumen de la mañana"), ("morning_briefing", {"automatic": False}))
        self.assertEqual(b.detectar("activa el resumen matutino"), ("morning_briefing", {"automatic": True}))

    def test_other_orders_are_not_the_brief(self) -> None:
        self.assertIsNone(b.detectar("buenos días, pon música"))
        self.assertIsNone(b.detectar("¿qué día es hoy?"))


class ComposeTests(unittest.TestCase):
    AHORA = datetime(2026, 11, 13, 8, 15)

    def test_full_brief(self) -> None:
        recordatorios = [
            SimpleNamespace(texto="pagar la luz", tipo="recordatorio", vence=datetime(2026, 11, 13, 9, 0)),
            SimpleNamespace(texto="", tipo="temporizador", vence=datetime(2026, 11, 20, 9, 0)),  # otra semana
        ]
        disco = SimpleNamespace(unidad="C:", libre=40 * 1024**3, total=500 * 1024**3, usado_pct=92.0)
        texto = b.componer(self.AHORA, clima="Ahora en Córdoba: 18 °C, despejado.",
                           recordatorios=recordatorios,
                           rutinas=["Noche · hoy 23:00", "Inicio · mañana 09:00"],
                           discos=[disco], alertas_temperatura=["la GPU está a 91 °C"], bateria=15)
        self.assertTrue(texto.startswith("Buenos días. Hoy es viernes 13 de noviembre y son las 8:15."))
        self.assertIn("Córdoba: 18 °C", texto)
        self.assertIn("pagar la luz hoy a las 9:00", texto)
        self.assertNotIn("temporizador", texto)
        self.assertIn("Rutinas de hoy: Noche a las 23:00.", texto)
        self.assertNotIn("Inicio", texto)
        self.assertIn("el disco C está al 92 % (quedan 40 GB)", texto)
        self.assertIn("la GPU está a 91 °C", texto)
        self.assertIn("15 % de batería, conviene cargarlos", texto)

    def test_quiet_day(self) -> None:
        disco = SimpleNamespace(unidad="C:", libre=300 * 1024**3, total=500 * 1024**3, usado_pct=40.0)
        texto = b.componer(datetime(2026, 11, 13, 21, 0), discos=[disco])
        self.assertTrue(texto.startswith("Buenas noches."))
        self.assertIn("No tienes recordatorios para hoy.", texto)
        self.assertIn("El equipo está bien.", texto)
        self.assertNotIn("auriculares", texto)


class AutomaticTests(unittest.TestCase):
    def test_once_a_day_in_the_morning_when_you_use_the_pc(self) -> None:
        manana = datetime(2026, 11, 13, 8, 0)
        self.assertTrue(b.toca_automatico(manana, None, None, 3.0))
        self.assertTrue(b.toca_automatico(manana, "2026-11-12", "1", 3.0))
        self.assertFalse(b.toca_automatico(manana, "2026-11-13", None, 3.0))  # ya salió hoy
        self.assertFalse(b.toca_automatico(manana, None, "0", 3.0))  # apagado
        self.assertFalse(b.toca_automatico(manana, None, None, 600.0))  # no estás en la PC
        self.assertFalse(b.toca_automatico(manana, None, None, None))
        self.assertFalse(b.toca_automatico(datetime(2026, 11, 13, 15, 0), None, None, 3.0))  # por la tarde

    def _host(self, **extra):
        host = Mock(busy=False, recorder=None, _pending_plan_reply=None, _closing=False, **extra)
        host.games_watcher.jugando = set()
        host._MORNING_BRIEF_MS = 60000
        return host

    @patch("jarvis_buenos_dias.segundos_inactivo", return_value=2.0)
    @patch("jarvis_buenos_dias.toca_automatico", return_value=True)
    @patch("jarvis_core.guardar_preferencia")
    @patch("jarvis_core.obtener_preferencia", return_value=None)
    def test_app_runs_it_and_remembers_the_day(self, _obtener, guardar, _toca, _inactivo) -> None:
        host = self._host()
        JarvisApp._check_morning_brief(host)
        host._start_direct_tool_action.assert_called_once_with(
            "morning_briefing", {}, "(resumen automático de la mañana)")
        self.assertEqual(guardar.call_args.args[0], b.PREFERENCIA_ULTIMO)

    @patch("jarvis_buenos_dias.toca_automatico", return_value=True)
    def test_not_while_playing_or_busy(self, _toca) -> None:
        host = self._host()
        host.games_watcher.jugando = {"Elden Ring"}
        JarvisApp._check_morning_brief(host)
        host.busy = True
        host.games_watcher.jugando = set()
        JarvisApp._check_morning_brief(host)
        host._start_direct_tool_action.assert_not_called()

    @patch("jarvis_core.guardar_preferencia")
    def test_voice_toggle_saves_the_preference(self, guardar) -> None:
        texto = JarvisApp._tool_morning_briefing(Mock(), automatic=False)
        guardar.assert_called_once_with(b.PREFERENCIA_ACTIVO, "0")
        self.assertIn("ya no daré el resumen", texto)


class PreloadTests(unittest.TestCase):
    @patch("jarvis_agent.requests.post")
    @patch("jarvis_agent.modelo_cargado", return_value=False)
    def test_loads_with_the_same_context_as_the_chat(self, _cargado, post) -> None:
        self.assertTrue(agent.precargar_modelo())
        cuerpo = post.call_args_list[0].kwargs["json"]
        self.assertEqual(cuerpo["model"], agent.core.MODEL_LLM)
        self.assertEqual(cuerpo["options"]["num_ctx"], agent.NUM_CTX)
        self.assertEqual(cuerpo["keep_alive"], agent.KEEP_ALIVE)
        self.assertNotIn("prompt", cuerpo)  # solo carga, no genera
        # El de visión no se precarga: juntos desbordaban la GPU (2026-11-19).
        self.assertEqual(post.call_count, 1)

    @patch("jarvis_agent.requests.post")
    @patch("jarvis_agent.modelo_cargado", return_value=True)
    def test_does_nothing_if_already_loaded(self, _cargado, post) -> None:
        self.assertTrue(agent.precargar_modelo())
        post.assert_not_called()

    def _calentar(self, veces=1, pid=7, herramientas=None, historial=()):
        registro = Mock()
        registro.ollama_tools.side_effect = lambda: herramientas or [
            {"type": "function", "function": {"name": n}} for n in ("set_system_volume", "lights_control", "web_search")]
        agent.configurar_calentamiento(lambda: (registro, "c1"))
        self.addCleanup(agent.configurar_calentamiento, None)
        with patch("jarvis_agent.requests.post") as post, patch("jarvis_agent.modelo_cargado", return_value=True), \
                patch("jarvis_vram.pid_del_modelo", side_effect=pid if isinstance(pid, list) else None, return_value=pid), \
                patch("jarvis_agent.core.cargar_contexto_db", return_value="Contexto."), \
                patch("jarvis_agent.core.obtener_historial_en_bloques", return_value=list(historial)):
            for _ in range(veces):
                self.assertTrue(agent.precargar_modelo())
        return [c.kwargs["json"] for c in post.call_args_list]

    def test_reads_the_fixed_part_ahead_only_once_per_load(self) -> None:
        """2026-12-22: 63 % de la espera era releer las instrucciones."""
        cuerpos = self._calentar(veces=3, historial=[("user", "hola"), ("assistant", "buenas")])
        self.assertEqual(len(cuerpos), 2)
        primera, segunda = cuerpos
        self.assertEqual([m["role"] for m in primera["messages"]], ["user"])  # nada más que las herramientas de siempre
        self.assertEqual([t["function"]["name"] for t in primera["tools"]], ["set_system_volume", "web_search"])
        self.assertEqual([m["role"] for m in segunda["messages"]], ["system", "user", "assistant"])
        self.assertEqual((primera["tools"], primera["options"]["num_ctx"], primera["options"]["num_predict"]),
                         (segunda["tools"], agent.NUM_CTX, 1))
        self.assertEqual(len(self._calentar(veces=2, pid=[7, 8])), 4)  # se volvió a cargar: se lee de nuevo

    def test_tools_that_arrive_while_reading_are_read_afterwards(self) -> None:
        """2026-12-22: MCP se conectó en medio de la lectura y quedó la lista vieja."""
        import threading

        nombres, leidas, empezo, seguir = ["a"], [], threading.Event(), threading.Event()
        registro = Mock()
        registro.ollama_tools.side_effect = lambda: [{"type": "function", "function": {"name": n}} for n in nombres]
        agent.configurar_calentamiento(lambda: (registro, None))
        self.addCleanup(agent.configurar_calentamiento, None)

        def leer(_mensajes, herramientas):
            leidas.append([t["function"]["name"] for t in herramientas])
            empezo.set()
            seguir.wait(5)

        with patch.object(agent, "_leer_de_antemano", side_effect=leer), patch("jarvis_vram.pid_del_modelo", return_value=7), \
                patch("jarvis_agent.core.cargar_contexto_db", return_value=""):
            primero = threading.Thread(target=agent.calentar)
            primero.start()
            empezo.wait(5)
            nombres.append("archivos")
            segundo = threading.Thread(target=agent.calentar, kwargs={"esperar": True})
            segundo.start()
            self.assertFalse(agent.calentar())  # sin esperar, no se encima
            seguir.set()
            primero.join(5)
            segundo.join(5)
        self.assertEqual(leidas, [["a"], ["a"], ["a", "archivos"], ["a", "archivos"]])

    def test_a_question_does_not_wait_for_the_second_read_and_failures_are_harmless(self) -> None:
        with patch.object(agent, "_consultas_en_curso", 1):
            self.assertEqual(len(self._calentar()), 1)
        agent.configurar_calentamiento(Mock(side_effect=RuntimeError("roto")))
        self.assertFalse(agent.calentar())

    @patch("jarvis_agent.requests.post")
    @patch("jarvis_agent.modelo_cargado", side_effect=lambda m=None: m == "llm")
    def test_unload_only_what_is_loaded(self, _cargado, post) -> None:
        self.assertEqual(agent.descargar_modelo(["llm", "vision"]), ["llm"])
        self.assertEqual(post.call_args.kwargs["json"], {"model": "llm", "keep_alive": 0})

    @patch("jarvis_agent.requests.post")
    @patch("jarvis_agent.requests.get")
    def test_game_unloads_every_loaded_model(self, get, post) -> None:
        """2026-12-06: el de la memoria (embeddinggemma) quedaba en la placa durante el juego."""
        get.return_value.json.return_value = {"models": [{"name": "bonsai-2:27b"}, {"name": "embeddinggemma:latest"}]}
        self.assertEqual(agent.descargar_modelo(), ["bonsai-2:27b", "embeddinggemma:latest"])
        self.assertEqual([c.kwargs["json"]["model"] for c in post.call_args_list],
                         ["bonsai-2:27b", "embeddinggemma:latest"])

    @patch("jarvis_agent.requests.get")
    def test_loaded_model_check(self, get) -> None:
        get.return_value.json.return_value = {"models": [{"name": "qwen2.5-coder:14b"}]}
        self.assertTrue(agent.modelo_cargado("qwen2.5-coder:14b"))
        self.assertFalse(agent.modelo_cargado("otro"))

    @patch("threading.Thread")
    def test_app_throttles_and_skips_while_playing(self, hilo) -> None:
        host = Mock(PRECARGA_INTERVALO=60.0)
        host.games_watcher.jugando = set()
        del host._last_llm_preload
        JarvisApp._preload_llm(host, "micrófono")
        JarvisApp._preload_llm(host, "palabra de activación")  # a los pocos segundos: no repite
        self.assertEqual(hilo.call_count, 1)
        host._last_llm_preload = -1e9
        host.games_watcher.jugando = {"Elden Ring"}
        JarvisApp._preload_llm(host, "micrófono")
        self.assertEqual(hilo.call_count, 1)

    def test_the_play_button_frees_the_model_before_the_game_appears(self) -> None:
        """2026-12-29: con el lanzador del GTA VI abierto, la IA seguía en la placa."""
        host = SimpleNamespace(ESPERA_DEL_JUEGO=600.0, PRECARGA_INTERVALO=60.0, games_watcher=None)
        directo = lambda target, **_: SimpleNamespace(start=target)
        with patch("threading.Thread", side_effect=directo), patch("time.sleep") as dormir, \
                patch("jarvis_agent.precargar_modelo") as precargar, patch("jarvis_agent.descargar_modelo") as descargar:
            JarvisApp._juego_pedido(host, "DSX")  # una utilidad: no se juega con eso
            descargar.assert_not_called()
            JarvisApp._preload_llm(host, "palabra de activación")
            self.assertEqual(precargar.call_count, 1)
            with patch("jarvis_agent.consulta_en_curso", side_effect=[True, False]):
                JarvisApp._juego_pedido(host, "Grand Theft Auto VI")
            dormir.assert_called_once()  # la abrió la IA: primero termina de contestar
            descargar.assert_called_once_with()
            host._last_llm_preload = -1e9
            JarvisApp._preload_llm(host, "palabra de activación")
            self.assertEqual(precargar.call_count, 1)  # está por aparecer el juego: no se vuelve a cargar
            host._preload_llm = lambda motivo: JarvisApp._preload_llm(host, motivo)
            with patch("jarvis_stt_gpu.reanudar"):
                JarvisApp._restore_gpu_after_game(host)
            self.assertEqual(precargar.call_count, 2)  # al cerrarlo vuelve enseguida

    def test_works_with_the_real_game_watcher(self) -> None:
        # Con un Mock, «jugando()» parecía bien; en el vigilante real es una propiedad (fallaba
        # «'set' object is not callable» al decir «Hey Jarvis»).
        import queue

        import jarvis_games_watch

        vigilante = jarvis_games_watch.VigilanteJuegos(queue.Queue())  # antes del patch: crea su hilo
        host = SimpleNamespace(PRECARGA_INTERVALO=60.0, games_watcher=vigilante)
        with patch("threading.Thread") as hilo:
            JarvisApp._preload_llm(host, "palabra de activación")
            self.assertEqual(hilo.call_count, 1)
            vigilante._confirmado = {"Elden Ring"}
            host._last_llm_preload = -1e9
            JarvisApp._preload_llm(host, "palabra de activación")
            self.assertEqual(hilo.call_count, 1)
        host2 = self._real_host_for_brief(vigilante)
        with patch("jarvis_buenos_dias.toca_automatico", return_value=True):
            JarvisApp._check_morning_brief(host2)  # jugando: no sale, y no falla
        host2._start_direct_tool_action.assert_not_called()

    def test_learning_waits_until_the_game_closes(self) -> None:
        # 2026-11-17: revisar la conversación cargó el modelo en la GPU en plena partida.
        import queue

        import jarvis_games_watch

        vigilante = jarvis_games_watch.VigilanteJuegos(queue.Queue())  # antes del patch: crea su hilo
        vigilante._confirmado = {"Elden Ring"}
        host = Mock(_closing=False, _learning_running=False, busy=False, _LEARNING_INTERVAL_MS=60000)
        host.games_watcher = vigilante
        with patch("threading.Thread") as hilo:
            JarvisApp._check_learning(host)
            hilo.assert_not_called()
            self.assertFalse(host._learning_running)
            host.root.after.assert_called_once()  # sigue revisando cada minuto
            vigilante._confirmado = set()
            JarvisApp._check_learning(host)
            hilo.assert_called_once()
        self.assertTrue(host._learning_running)

    @staticmethod
    def _real_host_for_brief(vigilante):
        host = Mock(busy=False, recorder=None, _pending_plan_reply=None, _closing=False, _MORNING_BRIEF_MS=60000)
        host.games_watcher = vigilante
        return host

    def test_never_raises(self) -> None:
        host = SimpleNamespace(PRECARGA_INTERVALO="no es un número")
        JarvisApp._preload_llm(host, "palabra de activación")  # se registra y sigue

    def test_chat_uses_the_same_settings(self) -> None:
        with patch("jarvis_agent._post_con_reintento") as post:
            post.return_value.json.return_value = {"message": {"role": "assistant", "content": "ok"}}
            try:
                agent._request_chat([{"role": "user", "content": "hola"}], [])
            except Exception:
                pass
        cuerpo = post.call_args.args[1]
        self.assertEqual((cuerpo["keep_alive"], cuerpo["options"]["num_ctx"]), (agent.KEEP_ALIVE, agent.NUM_CTX))
        self.assertIs(cuerpo["think"], False)

    def test_memory_extraction_uses_the_same_context(self) -> None:
        """Otro num_ctx recargaría el modelo entero en la GPU entre la charla y los recuerdos."""
        import jarvis_aprendizaje

        with patch.object(jarvis_aprendizaje.requests, "post") as post:
            post.return_value.json.return_value = {"message": {"content": "{}"}}
            jarvis_aprendizaje._chat_json("sistema", "usuario", {"type": "object"}, 64)
        cuerpo = post.call_args.kwargs["json"]
        self.assertEqual((cuerpo["options"]["num_ctx"], cuerpo["think"]), (agent.NUM_CTX, False))

    def test_context_leaves_room_for_tools_and_history(self) -> None:
        # Con bonsai-2:27b la consulta real ya ocupaba ~8.150 tokens (2026-11-17).
        self.assertGreaterEqual(agent.NUM_CTX, 16384)


if __name__ == "__main__":
    unittest.main()
