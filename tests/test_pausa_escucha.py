"""Pausar la escucha por tiempo o mientras otro programa graba del micrófono (2026-12-02).

Sin micrófono ni sesiones de audio reales: el reloj y la lectura de sesiones son de mentira."""

import queue
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import jarvis_pausa_escucha as p


class PausaTests(unittest.TestCase):
    def test_pause_runs_out_by_itself(self):
        ahora = [100.0]
        pausa = p.PausaEscucha(reloj=lambda: ahora[0])
        self.assertFalse(pausa.activa())
        pausa.pausar(30)
        self.assertTrue(pausa.activa())
        self.assertEqual(pausa.restante(), 30)
        ahora[0] += 31
        self.assertFalse(pausa.activa())
        pausa.pausar(10_000)  # tope: una hora
        self.assertEqual(pausa.restante(), p.MAX_SEGUNDOS)
        self.assertTrue(pausa.reanudar())
        self.assertFalse(pausa.reanudar())

    def test_phrases(self):
        casos = {
            "no me escuches 30 segundos": ("pause_listening", {"seconds": 30}),
            "Dejá de escucharme por 2 minutos": ("pause_listening", {"seconds": 120}),
            "no me escuches durante un minuto": ("pause_listening", {"seconds": 60}),
            "silenciá el micrófono por medio minuto": ("pause_listening", {"seconds": 30}),
            "pausá el micrófono": ("pause_listening", {"seconds": p.POR_DEFECTO}),
            "volvé a escuchar": ("resume_listening", {}),
            "reactivá el micrófono": ("resume_listening", {}),
        }
        for frase, esperado in casos.items():
            with self.subTest(frase=frase):
                self.assertEqual(p.detectar(frase), esperado)
        # Sin tiempo, «dejá de escucharme» sigue siendo apagar «Hey Jarvis»; «activá la escucha», encenderlo.
        for frase in ("deja de escucharme", "activa la escucha", "escuchá esta canción"):
            self.assertIsNone(p.detectar(frase), frase)

    def test_whatsapp_recording_through_its_webview(self):
        sesiones = [["Jarvis.exe"], ["msedgewebview2.exe", "WhatsApp.exe", "explorer.exe"], ["steam.exe"]]
        self.assertEqual(p.programa_usando_microfono(["WhatsApp"], leer=lambda: sesiones), "WhatsApp")
        self.assertIsNone(p.programa_usando_microfono(["Discord"], leer=lambda: sesiones))
        self.assertIsNone(p.programa_usando_microfono(["Jarvis"], leer=lambda: [["Jarvis.exe"]]))  # nunca él mismo
        self.assertIsNone(p.programa_usando_microfono([], leer=lambda: sesiones))
        self.assertIsNone(p.programa_usando_microfono(["WhatsApp"], leer=Mock(side_effect=OSError("sin COM"))))
        self.assertEqual(p.lista_programas(" WhatsApp ,, Discord "), ["WhatsApp", "Discord"])

    def test_watcher_publishes_only_changes(self):
        eventos, sesiones = queue.Queue(), [[]]
        activo = [True]
        vigilante = p.VigilanteMicrofono(eventos, lambda: ["WhatsApp"], lambda: activo[0], leer=lambda: sesiones)
        vigilante.revisar()
        self.assertTrue(eventos.empty())
        sesiones.append(["WhatsApp.exe"])
        vigilante.revisar()
        vigilante.revisar()
        self.assertEqual((eventos.get_nowait(), eventos.empty()), (("mic_paused_by", "WhatsApp"), True))
        activo[0] = False  # pausa automática apagada en Ajustes
        vigilante.revisar()
        self.assertEqual(eventos.get_nowait(), ("mic_paused_by", None))


class HerramientasTests(unittest.TestCase):
    def host(self):
        from jarvis_app import JarvisApp

        host = SimpleNamespace(events=queue.Queue(), __dict__={})
        for nombre in ("_pausa_escucha", "_mic_busy_by", "_listening_paused", "_tool_pause_listening",
                       "_tool_resume_listening"):
            setattr(host, nombre, getattr(JarvisApp, nombre).__get__(host))
        return host

    def test_pause_and_resume_tools(self):
        host = self.host()
        self.assertFalse(host._listening_paused())
        self.assertIn("1 minuto", host._tool_pause_listening(60))
        self.assertTrue(host._listening_paused())
        self.assertEqual(host.events.get_nowait(), ("listening_pause_changed",))
        self.assertEqual(host._tool_resume_listening(), "Ya te escucho de nuevo.")
        self.assertFalse(host._listening_paused())
        host.mic_watcher = SimpleNamespace(ocupado="WhatsApp")
        self.assertTrue(host._listening_paused())
        self.assertIn("WhatsApp está usando el micrófono", host._tool_resume_listening())

    def test_verifier_and_routine_step(self):
        import jarvis_routines
        from jarvis_tools import crear_registro_herramientas
        from jarvis_verifiers import crear_verificadores

        host = self.host()
        verificar = crear_verificadores(host)["pause_listening"]
        self.assertFalse(verificar({"seconds": 30}, "").ok)
        host._tool_pause_listening(30)
        self.assertTrue(verificar({"seconds": 30}, "").ok)
        self.assertIn("pause_listening", jarvis_routines._ROUTINE_ALLOWED_TOOLS)
        registro = crear_registro_herramientas(Mock())
        self.assertEqual(registro.validate_arguments("pause_listening", {"seconds": 45}), {"seconds": 45})


if __name__ == "__main__":
    unittest.main()
