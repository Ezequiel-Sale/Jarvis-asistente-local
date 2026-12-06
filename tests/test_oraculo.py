"""ORACLE (2026-12-06): índice por significado de documentos y proyectos. Sin Ollama ni carpetas reales."""

import os
import re
import tempfile
import unittest
from pathlib import Path

import numpy as np

import jarvis_oraculo as O

VOCABULARIO = ["escalado", "monitor", "ventana", "dpi", "frigate", "camara", "contrato", "alquiler", "perro",
               "pizza", "receta", "docker"]


def vectorizar_falso(textos, consulta=False):
    """Un vector por las palabras del vocabulario que aparecen (determinístico, sin red)."""
    filas = []
    for texto in textos:
        normal = O._normal(texto)
        v = np.array([normal.count(p) for p in VOCABULARIO] + [0.01], dtype=np.float32)
        filas.append(v / np.linalg.norm(v))
    return np.vstack(filas)


class IndiceTests(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.raiz = Path(carpeta.name)
        (self.raiz / "docs").mkdir()
        (self.raiz / "proyecto" / ".venv").mkdir(parents=True)
        (self.raiz / "docs" / "notas.md").write_text(
            "# Arreglos\nEl escalado de la ventana fallaba al cambiar de monitor: se recalcula el dpi.\n", encoding="utf-8")
        (self.raiz / "docs" / "contrato.txt").write_text("Contrato de alquiler: vence en marzo.", encoding="utf-8")
        (self.raiz / "proyecto" / "frigate.py").write_text("# Frigate y la camara del frente\nimport docker\n",
                                                          encoding="utf-8")
        (self.raiz / "proyecto" / ".venv" / "lib.py").write_text("escalado escalado", encoding="utf-8")
        (self.raiz / "proyecto" / ".env").write_text("TOKEN=secreto", encoding="utf-8")
        (self.raiz / "docs" / "receta.py").write_text("pizza", encoding="utf-8")  # código fuera de proyectos: no
        fuentes = [O.Fuente("Documentos", self.raiz / "docs"), O.Fuente("Proyectos", self.raiz / "proyecto", codigo=True)]
        self.indice = O.Indice(self.raiz / "oraculo.db", fuentes_=lambda: fuentes, vectorizar=vectorizar_falso)

    def test_indexa_lo_que_corresponde(self):
        self.assertEqual(self.indice.revisar(), 3)
        with self.indice._db() as db:
            rutas = {Path(r).name for (r,) in db.execute("SELECT ruta FROM archivos")}
        self.assertEqual(rutas, {"notas.md", "contrato.txt", "frigate.py"})  # sin .venv, .env ni código suelto

    def test_busca_por_significado_y_cita(self):
        self.indice.revisar()
        resultados = self.indice.buscar("cómo arreglé el escalado del monitor")
        self.assertEqual(Path(resultados[0]["ruta"]).name, "notas.md")
        self.assertEqual(resultados[0]["linea"], 1)
        self.assertEqual(O.nombre_fuente(resultados[0]["ruta"]), "notas.md (docs)")

    def test_solo_reindexa_lo_cambiado_y_borra_lo_que_ya_no_esta(self):
        self.indice.revisar()
        self.assertEqual(self.indice.revisar(), 0)  # nada nuevo
        nota = self.raiz / "docs" / "notas.md"
        nota.write_text("Ahora habla del perro.", encoding="utf-8")
        os.utime(nota, (nota.stat().st_atime, nota.stat().st_mtime + 10))
        (self.raiz / "docs" / "contrato.txt").unlink()
        self.assertEqual(self.indice.revisar(), 1)
        self.assertEqual(self.indice.estado.archivos, 2)
        self.assertEqual(Path(self.indice.buscar("perro")[0]["ruta"]).name, "notas.md")

    def test_se_corta_si_la_pc_se_ocupa(self):
        llamadas = iter([True, False])
        self.assertEqual(self.indice.revisar(lambda: next(llamadas, False)), 1)
        self.assertEqual(self.indice.estado.pendientes, 2)

    def test_sin_modelo_no_rompe(self):
        indice = O.Indice(self.raiz / "otro.db", fuentes_=lambda: [O.Fuente("Documentos", self.raiz / "docs")],
                          vectorizar=lambda textos, consulta=False: None)
        self.assertEqual(indice.revisar(), 0)
        self.assertIn("embeddinggemma", indice.estado.error)
        self.assertEqual(indice.buscar("escalado"), [])

    def test_responde_con_las_fuentes(self):
        self.indice.revisar()
        texto = O.responder(self.indice, "¿cómo arreglé el escalado?", pedir=lambda mensajes: "Recalculando el dpi [1].")
        self.assertTrue(texto.startswith("Recalculando el dpi [1]."))
        self.assertIn("Fuentes:\n[1] notas.md (docs), línea 1", texto)

    def test_sin_indice_avisa(self):
        self.assertIn("Todavía no indexé", O.responder(self.indice, "escalado", pedir=lambda m: ""))


class PiezasTests(unittest.TestCase):
    def test_fragmentar_con_lineas_y_solape(self):
        texto = "\n".join(f"línea {i} " + "x" * 50 for i in range(1, 101))
        trozos = O.fragmentar(texto, tamano=600, solape=100)
        self.assertGreater(len(trozos), 5)
        self.assertEqual(trozos[0][0], 1)
        self.assertTrue(all(len(t) <= 600 for _, t in trozos))
        self.assertTrue(trozos[1][0] > 1)

    def test_nunca_secretos(self):
        for ruta in (r"C:\x\.env", r"C:\x\huella_voz.json", r"C:\x\camaras.json", r"C:\x\credentials.json",
                     r"C:\x\mi_token.txt"):
            self.assertTrue(O.NUNCA.search(ruta), ruta)
        self.assertFalse(O.NUNCA.search(r"C:\x\notas.md"))

    def test_fuentes_del_usuario(self):
        casa = Path(r"C:\Users\x")
        nombres = [f.nombre for f in O.fuentes(casa)]
        self.assertEqual(nombres, ["Documentos", "Proyectos", "Escritorio", "Descargas"])
        proyectos = O.fuentes(casa)[1]
        self.assertTrue(proyectos.codigo and proyectos.commits)
        self.assertIn(casa / "Desktop" / "Jarvis", O.fuentes(casa)[2].excluir)

    def test_frases(self):
        self.assertEqual(O.detectar("¿Dónde anoté cómo arreglé el escalado?")[0], "search_knowledge")
        self.assertEqual(O.detectar("buscá en mis documentos el contrato de alquiler")[0], "search_knowledge")
        self.assertEqual(O.detectar("¿qué dicen mis notas sobre Frigate?")[0], "search_knowledge")
        self.assertEqual(O.detectar("actualizá la memoria de documentos"), ("knowledge_update", {}))
        for otra in ("¿dónde está el control remoto?", "qué hora es", "buscá pizza en YouTube"):
            self.assertIsNone(O.detectar(otra), otra)

    def test_para_como_arregle_pesan_notas_y_commits(self):
        """2026-12-06: a «¿cómo arreglé el undervolt?» contestaba con el código y sin el problema de origen."""
        pregunta = "¿Cómo arreglé el problema del undervolt?"
        codigo, notas = r"C:\p\a.py", r"C:\p\NOTAS.md"
        self.assertGreater(O.ajuste_por_tipo("git:JARVIS@abc", pregunta), O.ajuste_por_tipo(codigo, pregunta))
        self.assertGreater(O.ajuste_por_tipo(notas, pregunta), O.ajuste_por_tipo(codigo, pregunta))
        self.assertEqual(O.ajuste_por_tipo(codigo, "¿qué hace el vigilante de la GPU?"), 0.0)
        self.assertIn("primero el problema", O.SISTEMA)

    def test_nombre_de_commit(self):
        self.assertEqual(O.nombre_fuente("git:JARVIS@a1b2c3d4e5f6"), "commit a1b2c3d de JARVIS")


if __name__ == "__main__":
    unittest.main()
