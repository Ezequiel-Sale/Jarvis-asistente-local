"""La memoria de Jarvis sobrevive a un corte: copia diaria y vuelta atrás si se daña. Solo carpetas temporales."""

import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import jarvis_core as core
import jarvis_respaldo as r


class RespaldoTests(unittest.TestCase):
    def setUp(self) -> None:
        temporal = tempfile.TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.ruta = Path(temporal.name) / "memoria.db"
        with closing(sqlite3.connect(self.ruta)) as c:
            c.execute("CREATE TABLE t (x)")
            c.execute("INSERT INTO t VALUES (1)")
            c.commit()

    def valores(self):
        with closing(sqlite3.connect(self.ruta)) as c:
            return [f[0] for f in c.execute("SELECT x FROM t")]

    def danar(self):
        datos = bytearray(self.ruta.read_bytes())
        datos[:200] = b"\0" * 200
        self.ruta.write_bytes(bytes(datos))

    def test_once_a_day_and_keeps_a_week(self) -> None:
        hoy = date(2026, 12, 20)
        self.assertIsNotNone(r.respaldar(self.ruta, hoy=hoy))
        self.assertIsNone(r.respaldar(self.ruta, hoy=hoy))
        for n in range(1, 10):
            r.respaldar(self.ruta, hoy=hoy + timedelta(days=n))
        copias = sorted(p.name for p in (self.ruta.parent / r.CARPETA).iterdir())
        self.assertEqual((len(copias), copias[-1]), (7, "memoria-2026-12-29.db"))

    def test_goes_back_to_the_last_good_copy(self) -> None:
        r.respaldar(self.ruta, hoy=date(2026, 12, 19))
        self.danar()
        self.assertIsNone(r.respaldar(self.ruta, hoy=date(2026, 12, 20)))  # no guarda la dañada como copia
        with self.assertLogs(level="ERROR"):
            self.assertEqual(r.recuperar(self.ruta).name, "memoria-2026-12-19.db")
        self.assertEqual(self.valores(), [1])
        self.assertEqual(len(list(self.ruta.parent.glob("memoria-danada-*.db"))), 1)

    def test_healthy_or_missing_is_left_alone(self) -> None:
        self.assertIsNone(r.recuperar(self.ruta))
        self.assertEqual(self.valores(), [1])
        self.assertIsNone(r.recuperar(self.ruta.with_name("no-esta.db")))

    def test_safe_write(self) -> None:
        destino = self.ruta.with_name("config.json")
        destino.write_text("viejo", encoding="utf-8")
        with patch("jarvis_respaldo.os.fsync", side_effect=OSError("sin espacio")), self.assertRaises(OSError):
            r.escribir_seguro(destino, "nuevo")
        self.assertEqual(destino.read_text(encoding="utf-8"), "viejo")
        r.escribir_seguro(destino, "nuevo ñ")
        self.assertEqual(destino.read_text(encoding="utf-8"), "nuevo ñ")


class LecturasTests(unittest.TestCase):
    def test_reading_does_not_wait_for_a_writer(self) -> None:
        """2026-12-18: recordatorios, GPU y monitores fallaron a la vez con «database is locked»."""
        with tempfile.TemporaryDirectory() as carpeta, patch.object(core, "DB_PATH", Path(carpeta) / "m.db"), \
                patch.object(core, "_database_initialized", False):
            core.guardar_preferencia("clave", "valor")
            escribiendo, soltar = threading.Event(), threading.Event()

            def escritor() -> None:
                with closing(sqlite3.connect(Path(carpeta) / "m.db")) as c:
                    c.execute("BEGIN EXCLUSIVE")
                    c.execute("UPDATE preferencias SET valor = 'otro'")
                    escribiendo.set()
                    soltar.wait(5)
                    c.rollback()

            hilo = threading.Thread(target=escritor, daemon=True)
            hilo.start()
            escribiendo.wait(5)
            try:
                self.assertEqual(core.obtener_preferencia("clave"), "valor")
            finally:
                soltar.set()
                hilo.join(5)


if __name__ == "__main__":
    unittest.main()
