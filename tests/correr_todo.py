"""Corre todos los tests repartidos en procesos (2026-12-23, pedido del usuario: tardaban ~10 minutos).

Dibujar ventanas lo hace el núcleo de Windows, de a un proceso por vez: con nueve grupos a la vez, los de ventanas se
hacían cola y tardaban diez veces más. Acá cada archivo es un proceso aparte: los que no abren ventanas van en
paralelo y los de ventanas, de a ``VENTANAS`` a la vez y los más lentos primero. Corren en un escritorio de Windows
propio, que no se ve: no aparece ninguna ventana en los monitores del usuario.

Uso: ``.venv313/Scripts/python.exe tests/correr_todo.py`` (``--ventanas N``, ``--procesos N``, ``--patron "test_c*.py"``).
Sale con 1 si algo falló, y muestra solo lo que falló y los archivos más lentos.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import msvcrt
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes as w
from pathlib import Path

TESTS = Path(__file__).resolve().parent
TIEMPOS = Path(tempfile.gettempdir()) / "jarvis_tests_tiempos.json"  # de la corrida anterior: solo ordena
VENTANAS = 2
PROCESOS = min(10, os.cpu_count() or 4)
LIMITE = 300  # segundos por archivo
_CON_VENTANAS = re.compile(r"\btkinter\b|\btk\.Tk\b|_Vista\b|test_ventana_unica")

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


class STARTUPINFO(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), ("reservado", w.LPWSTR), ("escritorio", w.LPWSTR), ("titulo", w.LPWSTR),
                *((nombre, w.DWORD) for nombre in ("x", "y", "ancho", "alto", "columnas", "filas", "color")),
                ("flags", w.DWORD), ("mostrar", w.WORD), ("reservado2", w.WORD), ("reservado3", ctypes.c_void_p),
                ("entrada", w.HANDLE), ("salida", w.HANDLE), ("errores", w.HANDLE)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("proceso", w.HANDLE), ("hilo", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]


user32.CreateDesktopW.restype = w.HANDLE
user32.CreateDesktopW.argtypes = [w.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, w.DWORD, w.DWORD, ctypes.c_void_p]
user32.CloseDesktop.argtypes = [w.HANDLE]
kernel32.CreateProcessW.argtypes = [w.LPCWSTR, w.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, w.BOOL, w.DWORD,
                                    ctypes.c_void_p, w.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p]
kernel32.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
kernel32.GetExitCodeProcess.argtypes = [w.HANDLE, ctypes.POINTER(w.DWORD)]
kernel32.TerminateProcess.argtypes = [w.HANDLE, w.UINT]
kernel32.CloseHandle.argtypes = [w.HANDLE]
_AL_LANZAR = threading.Lock()  # que un proceso no herede los archivos de otro


def lanzar(argumentos: list[str], escritorio: str, salida) -> int:
    """Corre el proceso en ``escritorio`` (``subprocess`` no permite elegirlo) y devuelve su código (-1: no terminó)."""
    datos, info = STARTUPINFO(), PROCESS_INFORMATION()
    datos.cb, datos.escritorio, datos.flags = ctypes.sizeof(datos), escritorio, 0x100  # STARTF_USESTDHANDLES
    with open(os.devnull, "rb") as nada:
        canales = [msvcrt.get_osfhandle(nada.fileno()), msvcrt.get_osfhandle(salida.fileno())]
        datos.entrada, datos.salida, datos.errores = canales[0], canales[1], canales[1]
        orden = ctypes.create_unicode_buffer(subprocess.list2cmdline(argumentos))
        with _AL_LANZAR:
            for canal in canales:
                os.set_handle_inheritable(canal, True)
            ok = kernel32.CreateProcessW(None, orden, None, None, True, 0x08000000, None, str(TESTS.parent),  # sin consola
                                         ctypes.byref(datos), ctypes.byref(info))
            for canal in canales:
                os.set_handle_inheritable(canal, False)
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())
    codigo = w.DWORD(0)
    try:
        if kernel32.WaitForSingleObject(info.proceso, LIMITE * 1000) != 0:
            kernel32.TerminateProcess(info.proceso, 1)
            return -1
        kernel32.GetExitCodeProcess(info.proceso, ctypes.byref(codigo))
        return codigo.value
    finally:
        kernel32.CloseHandle(info.hilo)
        kernel32.CloseHandle(info.proceso)


def correr(archivo: Path, escritorio: str) -> tuple[str, float, int, int, str]:
    """(nombre, segundos, tests, código, salida)."""
    inicio = time.monotonic()
    with tempfile.TemporaryFile() as salida:
        codigo = lanzar([sys.executable, "-X", "utf8", str(TESTS / "correr.py"), "-p", archivo.name], escritorio, salida)
        salida.seek(0)
        texto = salida.read().decode("utf-8", "replace")
    cuantos = re.findall(r"^Ran (\d+) tests? in", texto, re.M)
    if codigo == 0 and not cuantos:
        codigo = -2  # terminó sin llegar a correrlos: no puede pasar por bueno
    return archivo.name, time.monotonic() - inicio, int(cuantos[-1]) if cuantos else 0, codigo, texto


def main() -> int:
    opciones = argparse.ArgumentParser(description="Todos los tests, repartidos en procesos.")
    opciones.add_argument("--ventanas", type=int, default=VENTANAS)
    opciones.add_argument("--procesos", type=int, default=PROCESOS)
    opciones.add_argument("--patron", default="test*.py")
    o = opciones.parse_args()
    try:
        antes = json.loads(TIEMPOS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        antes = {}
    archivos = sorted(TESTS.glob(o.patron), key=lambda a: -antes.get(a.name, 5.0))
    con_ventanas = [a for a in archivos if _CON_VENTANAS.search(a.read_text(encoding="utf-8"))]
    otros = [a for a in archivos if a not in con_ventanas]
    escritorio = f"JarvisTests{os.getpid()}"
    manija = user32.CreateDesktopW(escritorio, None, None, 0, 0x10000000, None)  # GENERIC_ALL
    if not manija:
        raise ctypes.WinError(ctypes.get_last_error())
    inicio = time.monotonic()
    try:
        with ThreadPoolExecutor(o.ventanas) as unos, ThreadPoolExecutor(o.procesos) as varios:
            tareas = [unos.submit(correr, a, escritorio) for a in con_ventanas]
            tareas += [varios.submit(correr, a, escritorio) for a in otros]
            resultados = [t.result() for t in tareas]
    finally:
        user32.CloseDesktop(manija)
    TIEMPOS.write_text(json.dumps(antes | {r[0]: round(r[1], 1) for r in resultados}), encoding="utf-8")
    fallaron = [r for r in resultados if r[3] != 0]
    for nombre, segundos, _, codigo, texto in fallaron:
        motivo = {-1: f"no terminó en {LIMITE} s", -2: "no corrió ningún test"}.get(codigo, "falló")
        print(f"\n######## {nombre}: {motivo} ({segundos:.0f} s)\n{texto[-6000:]}")
    ventanas = {a.name for a in con_ventanas}
    for grupo, lista in (("con ventanas", [r for r in resultados if r[0] in ventanas]),
                         ("sin ventanas", [r for r in resultados if r[0] not in ventanas])):
        lentos = ", ".join(f"{r[0]} {r[1]:.0f} s" for r in sorted(lista, key=lambda r: -r[1])[:6])
        print(f"{len(lista)} archivos {grupo}, {sum(r[1] for r in lista):.0f} s en total. Los más lentos: {lentos}")
    print(f"{sum(r[2] for r in resultados)} tests en {time.monotonic() - inicio:.0f} s: "
          + ("todo bien." if not fallaron else f"FALLARON {len(fallaron)} archivos: {', '.join(r[0] for r in fallaron)}"))
    return 1 if fallaron else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
