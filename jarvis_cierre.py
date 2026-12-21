"""Cerrar Jarvis sin que nada lo pueda dejar trabado.

2026-12-19: al pedirle que se cerrara quedó a medio cerrar casi tres horas. Los servicios se detenían uno por uno
en el hilo de la ventana y uno no volvió: la ventana muerta, los vigilantes todavía andando (y sus avisos, como
«arreglá la barra de la tele», sin nadie que los atendiera). Ahora cada servicio se detiene en su hilo, con un tope
para todos juntos, y un vigía termina el proceso si el cierre entero pasa de ``CIERRE_MAXIMO``.
"""

import faulthandler
import logging
import os
import subprocess
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path

TOPE_SERVICIOS = 8.0
CIERRE_MAXIMO = 45.0  # menos que los 60 s que espera el instalador; lo normal son 2 a 5 s


def detener_en_paralelo(pasos: Iterable[tuple[str, Callable[[], object]]], tope: float = TOPE_SERVICIOS) -> list[str]:
    """Detiene cada servicio en su hilo. Devuelve los que no terminaron a tiempo (siguen en segundo plano: son
    hilos «daemon» y se van con el proceso)."""
    def correr(nombre: str, detener: Callable[[], object]) -> None:
        try:
            detener()
        except Exception:
            logging.exception("No se pudo detener %s.", nombre)

    hilos = []
    for nombre, detener in pasos:
        hilo = threading.Thread(target=correr, args=(nombre, detener), name=f"JarvisCierre-{nombre}", daemon=True)
        hilo.start()
        hilos.append((nombre, hilo))
    limite = time.monotonic() + tope
    for _nombre, hilo in hilos:
        hilo.join(timeout=max(0.0, limite - time.monotonic()))
    trabados = [nombre for nombre, hilo in hilos if hilo.is_alive()]
    if trabados:
        logging.warning("Al cerrar no terminó a tiempo: %s. Sigo sin esperar.", ", ".join(trabados))
    return trabados


def vigilar(destino: Path, terminar: Callable[[], object], segundos: float = CIERRE_MAXIMO,
            listo: threading.Event | None = None) -> threading.Event:
    """Si en ``segundos`` nadie avisó con el evento que devuelve, escribe en ``destino`` dónde estaba cada hilo y
    llama a ``terminar``."""
    listo = listo or threading.Event()

    def esperar() -> None:
        if listo.wait(segundos):
            return
        logging.error("El cierre se trabó más de %.0f s: termino el proceso (detalle en %s).", segundos, destino.name)
        try:
            destino.parent.mkdir(parents=True, exist_ok=True)
            with destino.open("w", encoding="utf-8") as archivo:
                archivo.write(f"Cierre trabado del {time.strftime('%Y-%m-%d %H:%M:%S')}:\n")
                archivo.flush()
                faulthandler.dump_traceback(file=archivo, all_threads=True)
        except Exception:
            logging.debug("No se pudo escribir dónde se trabó el cierre.", exc_info=True)
        terminar()

    threading.Thread(target=esperar, name="JarvisVigiaCierre", daemon=True).start()
    return listo


def reabrir_al_terminar(ejecutable: str, *, lanzar=subprocess.Popen) -> None:
    """Un PowerShell oculto espera a que este proceso termine y abre Jarvis con su tarea programada (con permisos de
    administrador, sin preguntar); si la tarea no está, el ejecutable directo."""
    ruta = ejecutable.replace("'", "''")
    orden = (f"Wait-Process -Id {os.getpid()} -Timeout 90 -ErrorAction SilentlyContinue; Start-Sleep 1; "
             f"schtasks /Run /TN Jarvis | Out-Null; if ($LASTEXITCODE -ne 0) {{ Start-Process '{ruta}' }}")
    comando = ["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-Command", orden]
    banderas = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:  # que sobreviva al cierre de Jarvis
        lanzar(comando, creationflags=banderas | getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0), close_fds=True)
    except OSError:
        lanzar(comando, creationflags=banderas, close_fds=True)
