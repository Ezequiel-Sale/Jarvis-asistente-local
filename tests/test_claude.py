"""Claude Code desde Jarvis (2026-12-02). Sin la CLI real: un proceso de mentira con salida stream-json."""

import io
import json
import queue
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import jarvis_claude as c


def _lineas(*datos) -> str:
    return "".join(json.dumps(d) + "\n" for d in datos)


SALIDA = _lineas(
    {"type": "system", "subtype": "init", "session_id": "s-1"},
    {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Edit",
                                                   "input": {"file_path": "C:/x/jarvis_ui_tele.py"}}]}},
    {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash",
                                                   "input": {"command": ".venv313/Scripts/python.exe -m unittest"}}]}},
    {"type": "assistant", "message": {"content": [{"type": "text", "text": "Agregué el botón. Los tests pasan."}]}},
    {"type": "result", "subtype": "success", "is_error": False, "result": "Agregué el botón. Los tests pasan.",
     "session_id": "s-1", "total_cost_usd": 0.12, "duration_ms": 9000},
)


class _Proceso:
    def __init__(self, salida: str, error: str = "") -> None:
        self.stdin = io.StringIO()
        self.stdout = io.StringIO(salida)
        self.stderr = io.StringIO(error)
        self.pid = 1234
        self.escrito = ""
        self.stdin.close = lambda: setattr(self, "escrito", self.stdin.getvalue())

    def wait(self, timeout=None):
        return 0

    def poll(self):
        return 0


class FrasesTests(unittest.TestCase):
    def test_phrases_for_claude(self):
        casos = {
            "Claude, agregá un botón": "Agregá un botón",
            "decile a Claude que revise la tele": "Revise la tele",
            "Cloud: corré los tests": "Corré los tests",  # como lo oye Whisper
            "oye claude, ¿qué hace jarvis_ui.py?": "¿qué hace jarvis_ui.py?",
        }
        for frase, esperado in casos.items():
            with self.subTest(frase=frase):
                self.assertEqual(c.detectar(frase), esperado)
        for frase in ("abrí claude", "clausura el programa", "claude", "el cloud de google"):
            self.assertIsNone(c.detectar(frase), frase)

    def test_spoken_summary_is_the_first_sentence_without_code(self):
        texto = "Listo: **agregué** el botón en `jarvis_ui.py`. Después corrí los tests.\n```py\nx = 1\n```"
        self.assertEqual(c.resumen_hablado(texto), "Listo: agregué el botón en jarvis_ui.py.")
        self.assertTrue(c.resumen_hablado("palabra " * 100).endswith("…"))
        self.assertEqual(c.resumen_hablado(""), "")


class PuenteTests(unittest.TestCase):
    def setUp(self):
        self.prefs: dict[str, str] = {}
        self.eventos: queue.Queue = queue.Queue()
        self.llamadas = []

    def puente(self, salida=SALIDA, error=""):
        def ejecutar(cmd, **opciones):
            self.proceso = _Proceso(salida, error)
            self.llamadas.append((cmd, opciones))
            return self.proceso
        return c.PuenteClaude(self.eventos, self.prefs.get, self.prefs.__setitem__, ejecutar=ejecutar)

    def esperar(self, puente):
        fin = time.monotonic() + 5
        while puente.ocupado() and time.monotonic() < fin:
            time.sleep(0.01)
        eventos = []
        while not self.eventos.empty():
            eventos.append(self.eventos.get_nowait())
        return eventos

    @patch.object(c, "ruta_claude", return_value="claude.exe")
    def test_message_goes_by_stdin_and_reply_comes_back(self, _ruta):
        puente = self.puente()
        self.assertIsNone(puente.enviar("Agregá un botón"))
        eventos = self.esperar(puente)
        self.assertEqual(self.proceso.escrito, "Agregá un botón")
        self.assertEqual(eventos[:2], [("claude_progress", "Editando jarvis_ui_tele.py"),
                                       ("claude_progress", "Corriendo los tests")])
        self.assertEqual(eventos[-1], ("claude_reply", "Agregué el botón. Los tests pasan.", False))
        self.assertEqual(self.prefs[c.PREFERENCIA_SESION], "s-1")
        cmd = self.llamadas[0][0]
        self.assertNotIn("--resume", cmd)
        # Editar y probar, sin commit ni push.
        self.assertEqual(cmd[cmd.index("--permission-mode") + 1], "acceptEdits")
        self.assertIn("Bash(git push:*)", cmd)
        self.assertIn("Bash(git commit:*)", cmd)
        self.assertNotIn("Bash(git push:*)", c.PERMITIDAS)
        # La segunda sigue la misma conversación; «nueva conversación» la olvida.
        puente.enviar("Y ahora otro")
        self.esperar(puente)
        cmd = self.llamadas[1][0]
        self.assertEqual(cmd[cmd.index("--resume") + 1], "s-1")
        puente.nueva_conversacion()
        self.assertIsNone(puente.sesion())

    @patch.object(c, "ruta_claude", return_value="claude.exe")
    def test_errors_are_reported(self, _ruta):
        puente = self.puente(salida="", error="algo\nInvalid API key")
        puente.enviar("hola")
        self.assertEqual(self.esperar(puente)[-1], ("claude_reply", "Claude Code no respondió (Invalid API key).", True))
        self.assertEqual(puente.enviar("   "), "El mensaje está vacío.")
        with patch.object(c, "ruta_claude", return_value=None):
            self.assertIn("No encontré Claude Code", puente.enviar("hola"))

    @patch.object(c, "ruta_claude", return_value="claude.exe")
    def test_one_message_at_a_time(self, _ruta):
        puente = self.puente()
        puente._hilo = SimpleNamespace(is_alive=lambda: True)
        self.assertIn("todavía está trabajando", puente.enviar("otro"))


class MixinTests(unittest.TestCase):
    def host(self):
        from jarvis_app import JarvisApp

        host = SimpleNamespace(events=queue.Queue(), _set_status=Mock(), _announce=Mock(),
                               mobile=Mock(**{"activo.return_value": True}))
        for nombre in ("_claude_historial", "_claude_anotar", "_claude_send", "_claude_refrescar_estado",
                       "_on_claude_progress", "_on_claude_reply", "_claude"):
            setattr(host, nombre, getattr(JarvisApp, nombre).__get__(host))
        host._claude_puente = Mock(**{"enviar.return_value": None, "ocupado.return_value": False})
        return host

    def test_reply_is_summarized_aloud_and_sent_whole_to_the_phone(self):
        host = self.host()
        host._claude_send("Agregá un botón", desde_celular=True)
        host._claude_puente.enviar.assert_called_once_with("Agregá un botón")
        host._on_claude_reply("Agregué el botón. Además corrí los tests y pasan.", False)
        host._announce.assert_called_once_with("Claude: Agregué el botón.")
        host.mobile.mensaje.assert_called_once()
        self.assertIn("corrí los tests", host.mobile.mensaje.call_args.args[1])
        self.assertEqual([r for r, _t, _h in host._claude_historial()], ["tú", "claude"])

    def test_busy_bridge_error_is_shown_not_sent(self):
        host = self.host()
        host._claude_puente.enviar.return_value = "Claude todavía está trabajando…"
        host._claude_send("otro")
        self.assertEqual(host._claude_historial()[-1][0], "error")
        host._announce.assert_not_called()

    def test_dictation_writes_the_transcript_in_the_box_without_sending(self):
        import jarvis_app_claude
        from jarvis_app import JarvisApp

        host = self.host()
        for nombre in ("_claude_dictar", "_claude_transcribir", "_on_claude_dictado", "_claude_estado_mic"):
            setattr(host, nombre, getattr(JarvisApp, nombre).__get__(host))
        host.recorder = None
        host._claude_pintar_mic = Mock()
        host._claude_insertar = Mock()
        grabador = Mock(**{"detener.return_value": "dictado.wav"})

        class HiloInmediato:
            def __init__(self, target, args, **_kw):
                self.target, self.args = target, args

            def start(self):
                self.target(*self.args)

        with patch.object(jarvis_app_claude.audio_capture, "GrabadorAudio", return_value=grabador), \
                patch.object(jarvis_app_claude.audio_capture, "limpiar_audio") as limpiar, \
                patch.object(jarvis_app_claude.core, "procesar_stt", return_value=" Agregá un botón "), \
                patch.object(jarvis_app_claude.threading, "Thread", HiloInmediato):
            host._claude_dictar()
            grabador.iniciar.assert_called_once()
            host._claude_pintar_mic.assert_called_with("grabando")
            host._claude_dictar()
        limpiar.assert_called_once_with("dictado.wav")
        evento = host.events.get_nowait()
        self.assertEqual(evento, ("claude_dictado", "Agregá un botón"))
        host._on_claude_dictado(evento[1])
        host._claude_insertar.assert_called_once_with("Agregá un botón")
        host._claude_pintar_mic.assert_called_with("")
        host._claude_puente.enviar.assert_not_called()



class ErrorSesionTests(unittest.TestCase):
    def test_expired_login_is_explained_in_spanish(self) -> None:
        import jarvis_claude

        for texto in ("There's an issue with the selected model (claude-opus-5-5). It may not exist or you may not "
                      "have access to it. Run --model to pick a different model.",
                      "Failed to authenticate: OAuth session expired and could not be refreshed"):
            self.assertEqual(jarvis_claude.explicar_error(texto), jarvis_claude.AVISO_SIN_SESION)
        self.assertEqual(jarvis_claude.explicar_error("Otro error"), "Otro error")


class EntornoTests(unittest.TestCase):
    def test_inherited_claude_session_variables_are_dropped(self) -> None:
        import jarvis_claude

        limpio = jarvis_claude.entorno_limpio({
            "PATH": "x", "CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "s", "CLAUDE_EFFORT": "low",
            "ANTHROPIC_BASE_URL": "https://proxy", "USE_LOCAL_OAUTH": "1", "USERPROFILE": "u"})
        self.assertEqual(limpio, {"PATH": "x", "USERPROFILE": "u"})

if __name__ == "__main__":
    unittest.main()
