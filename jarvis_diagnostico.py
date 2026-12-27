"""Qué está gastando procesador adentro de Jarvis (2026-12-27: un hilo usaba un núcleo entero y desde afuera no se podía
saber cuál, porque Jarvis corre como administrador).

Se pide creando ``diagnostico.solicitud`` en la carpeta de Jarvis (como ``cerrar.solicitud``). Durante ``SEGUNDOS`` mira
cuánto procesador gasta cada hilo y, muchas veces por segundo, en qué función está; el resumen queda en
``logs/diagnostico.txt``. Solo anota nombres de hilos, funciones y líneas: nada de lo que hay en las variables.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from collections import Counter
from pathlib import Path

SEGUNDOS = 10.0
CADA_S = 0.02
HILOS_DETALLADOS = 6
MARCOS = 7  # cuántas funciones de la pila se anotan, de adentro hacia afuera


def _pila(marco) -> str:
    partes = []
    while marco is not None and len(partes) < MARCOS:
        codigo = marco.f_code
        partes.append(f"{Path(codigo.co_filename).name}:{marco.f_lineno} {codigo.co_name}")
        marco = marco.f_back
    return " < ".join(partes)


def _procesador_por_hilo() -> dict[int, float]:
    import psutil

    return {h.id: h.user_time + h.system_time for h in psutil.Process(os.getpid()).threads()}


def medir(segundos: float = SEGUNDOS) -> str:
    """El informe, con los hilos que más gastaron primero."""
    antes, inicio = _procesador_por_hilo(), time.monotonic()
    pilas: dict[int, Counter] = {}
    muestras, propio = 0, threading.get_ident()
    while time.monotonic() - inicio < segundos:
        for ident, marco in sys._current_frames().items():
            if ident != propio:
                pilas.setdefault(ident, Counter())[_pila(marco)] += 1
        muestras += 1
        time.sleep(CADA_S)
    duro = time.monotonic() - inicio
    gastos = {n: (t - antes.get(n, 0.0)) / duro * 100 for n, t in _procesador_por_hilo().items()}
    por_nativo = {h.native_id: h for h in threading.enumerate()}
    lineas = [f"Jarvis: {sum(gastos.values()):.0f} % de un núcleo durante {duro:.0f} s, {len(gastos)} hilos, "
              f"{len(por_nativo)} de Python.", ""]
    for nativo, gasto in sorted(gastos.items(), key=lambda g: -g[1])[:HILOS_DETALLADOS]:
        hilo = por_nativo.get(nativo)
        if hilo is not None and hilo.ident == propio:
            continue
        lineas.append(f"{gasto:5.1f} %  hilo {nativo}: {hilo.name if hilo else 'de una librería (sin código de Python)'}")
        for pila, veces in (pilas.get(hilo.ident) or Counter()).most_common(5) if hilo else ():
            lineas.append(f"         {veces / muestras * 100:3.0f} % del tiempo en {pila}")
    return "\n".join(lineas) + "\n"


def escribir(destino: Path, segundos: float = SEGUNDOS) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(time.strftime("%Y-%m-%d %H:%M:%S  ") + medir(segundos), encoding="utf-8")
