"""Cargar openwakeword y MediaPipe sin lo que Jarvis no usa (2026-12-23, pedido del usuario: compilar más rápido).

Al importarse, openwakeword trae sklearn y scipy (solo para *entrenar* un verificador de voz) y MediaPipe trae
matplotlib (solo para dibujar los puntos en un gráfico). Eran ~1.400 de los 5.000 módulos y ~100 MB de la compilación, y más
de un segundo al cargar «Hey Jarvis». ``preparar`` hace que esos tres módulos internos se carguen vacíos; el
``Jarvis.spec`` los deja afuera junto con sus librerías. Se llama antes de importar cualquiera de los dos.
"""

from __future__ import annotations

import importlib.abc
import importlib.machinery
import sys

# {módulo que se carga vacío: nombres que otros le piden al importarlo}
VACIOS = {
    "openwakeword.custom_verifier_model": ("train_custom_verifier",),
    "mediapipe.tasks.python.vision.drawing_utils": (),
    "mediapipe.tasks.python.vision.drawing_styles": (),
}
# Lo que solo usaban esos módulos: ``Jarvis.spec`` lo excluye.
SOBRAN = ("sklearn", "scipy", "joblib", "narwhals", "matplotlib", "mpl_toolkits", "fontTools", "contourpy", "kiwisolver")


class _Vacios(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, nombre, ruta=None, destino=None):
        return importlib.machinery.ModuleSpec(nombre, self) if nombre in VACIOS else None

    def exec_module(self, modulo) -> None:
        for nombre in VACIOS[modulo.__name__]:
            setattr(modulo, nombre, None)


def preparar() -> None:
    if not any(isinstance(b, _Vacios) for b in sys.meta_path):
        sys.meta_path.insert(0, _Vacios())
