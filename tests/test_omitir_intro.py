"""«Omitir intro/créditos» automático en la extensión de Brave (2026-11-23, pedido para Crunchyroll)."""

import json
import re
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


class OmitirIntroTests(unittest.TestCase):
    def test_content_script_is_declared_and_packaged(self):
        manifiesto = json.loads((RAIZ / "brave_extension" / "manifest.json").read_text("utf-8"))
        script = manifiesto["content_scripts"][0]
        self.assertEqual(script["js"], ["saltar.js"])
        self.assertTrue(script["all_frames"])  # el reproductor puede ir en un iframe
        self.assertIn("https://*.crunchyroll.com/*", script["matches"])
        self.assertIn("'brave_extension/saltar.js'", (RAIZ / "Jarvis.spec").read_text("utf-8"))

    def test_only_skip_intro_and_credits(self):
        fuente = (RAIZ / "brave_extension" / "saltar.js").read_text("utf-8")
        patron = re.search(r"const OMITIR = /(.+)/i;", fuente).group(1)
        omitir = re.compile(patron, re.IGNORECASE)
        for texto in ("Omitir intro", "Omitir créditos", "Skip Intro", "Saltar introducción", "Skip Recap",
                      "Omitir resumen"):
            self.assertTrue(omitir.match(texto), texto)
        for texto in ("Omitir anuncio", "Siguiente episodio", "Omitir", "Omitir intro y ver más tarde",
                      "Cancelar suscripción"):
            self.assertFalse(omitir.match(texto), texto)

    def test_twitch_refresh_button(self):
        """2026-11-28: el error de red de Twitch (n.º 2000) se arregla pulsando su botón."""
        manifiesto = json.loads((RAIZ / "brave_extension" / "manifest.json").read_text("utf-8"))
        self.assertIn("https://*.twitch.tv/*", manifiesto["content_scripts"][0]["matches"])
        fuente = (RAIZ / "brave_extension" / "saltar.js").read_text("utf-8")
        patron = re.search(r"const RECARGAR = /(.+)/i;", fuente).group(1)
        recargar = re.compile(patron, re.IGNORECASE)
        for texto in ("Haz clic aquí para actualizar el reproductor", "Click here to refresh the player"):
            self.assertTrue(recargar.match(texto), texto)
        for texto in ("Actualizar", "Haz clic aquí para suscribirte", "Recargar página"):
            self.assertFalse(recargar.match(texto), texto)
        self.assertIn("ESPERA_RECARGA_MS", fuente)  # no recarga sin parar si el error se repite

    def test_does_not_talk_to_any_server(self):
        fuente = (RAIZ / "brave_extension" / "saltar.js").read_text("utf-8")
        for prohibido in ("fetch(", "XMLHttpRequest", "sendMessage", "WebSocket"):
            self.assertNotIn(prohibido, fuente)


if __name__ == "__main__":
    unittest.main()
