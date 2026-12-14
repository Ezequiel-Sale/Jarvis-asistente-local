"""Historial del agente en bloques (2026-12-13): el inicio solo cambia cada ``BLOQUE_HISTORIAL`` mensajes, para
que Ollama reutilice lo ya procesado. Base temporal, nunca la real."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import jarvis_core as core


class HistorialEnBloquesTests(unittest.TestCase):
    def setUp(self) -> None:
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        for parche in (patch.object(core, "DB_PATH", Path(carpeta.name) / "jarvis_memory.db"),
                       patch.object(core, "_database_initialized", False)):
            parche.start()
            self.addCleanup(parche.stop)
        core.inicializar_base_datos()
        self.conversacion = core.crear_conversacion()

    def _turnos(self, cuantos: int, desde: int = 0) -> None:
        for n in range(desde, desde + cuantos):
            core.guardar_turno(self.conversacion, f"pregunta {n}", f"respuesta {n}")

    def test_pocos_mensajes_van_todos(self):
        self._turnos(3)
        historial = core.obtener_historial_en_bloques(self.conversacion, minimo=12, bloque=8)
        self.assertEqual([t for _, t in historial],
                         ["pregunta 0", "respuesta 0", "pregunta 1", "respuesta 1", "pregunta 2", "respuesta 2"])

    def test_el_inicio_se_mantiene_durante_un_bloque(self):
        inicios, largos = [], []
        for turno in range(20):
            self._turnos(1, desde=turno)
            historial = core.obtener_historial_en_bloques(self.conversacion, minimo=12, bloque=8)
            inicios.append(historial[0][1])
            largos.append(len(historial))
            self.assertEqual(historial[-1][1], f"respuesta {turno}")  # siempre llega hasta el último
        self.assertTrue(all(12 <= n <= 19 for n in largos[6:]))  # desde los 12 mensajes
        # El primer mensaje cambia solo cada 4 turnos (8 mensajes), no en cada uno.
        cambios = sum(1 for a, b in zip(inicios, inicios[1:]) if a != b)
        self.assertLessEqual(cambios, 4)


if __name__ == "__main__":
    unittest.main()
