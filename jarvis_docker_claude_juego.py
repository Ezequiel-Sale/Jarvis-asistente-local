"""Docker y Claude se cierran al abrir un juego y vuelven a la bandeja al terminar (2026-12-26, pedido del usuario).

Liberan unos 4 GB de RAM. No alcanza con cerrar y abrir el programa, como con los demás de ``jarvis_modo_juego``:
- Docker se cierra con ``docker desktop stop`` (~15 s: apaga bien los contenedores) y al volver NO levanta los que
  estaban andando (no tienen política de reinicio): se anotan antes de cerrar y se encienden después.
- Claude se esconde en la bandeja con la X y es una app de la Tienda: se termina y se abre por su identificador.
Los dos se abren a través del explorador para que no hereden los permisos de administrador de Jarvis.

Lo cerrado queda anotado en ``ARCHIVO``: si Jarvis se reinicia en medio del juego, igual los vuelve a abrir.
"""

from __future__ import annotations

import json
import logging
import subprocess
import time
from collections.abc import Callable, Iterable
from pathlib import Path

import jarvis_docker

DOCKER, CLAUDE = "docker", "claude"
ESPECIALES = (CLAUDE, DOCKER)  # Claude primero: es inmediato
ARCHIVO = "juego_cerrados.json"
DOCKER_EXE = Path(r"C:\Program Files\Docker\Docker\Docker Desktop.exe")
SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ESPERA_CLAUDE = 5.0


# --- Lo que quedó cerrado -----------------------------------------------------------------------------------

def leer(carpeta: Path) -> dict:
    """{"docker": [contenedores], "claude": []}: solo lo que cerró Jarvis y todavía no volvió a abrir."""
    try:
        datos = json.loads((carpeta / ARCHIVO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(datos, dict):
        return {}
    return {clave: [str(n) for n in datos[clave]] for clave in ESPECIALES if isinstance(datos.get(clave), list)}


def guardar(carpeta: Path, cerrados: dict) -> None:
    ruta = carpeta / ARCHIVO
    if cerrados:
        ruta.write_text(json.dumps(cerrados, ensure_ascii=False), encoding="utf-8")
    else:
        ruta.unlink(missing_ok=True)


# --- Docker -------------------------------------------------------------------------------------------------

def _procesos(nombre: str) -> list:
    import psutil

    return [p for p in psutil.process_iter(["pid", "name", "exe"]) if (p.info.get("name") or "").casefold() == nombre]


def docker_abierto() -> bool:
    return bool(_procesos("com.docker.backend.exe"))


def cerrar_docker(*, abierto: Callable[[], bool] = docker_abierto, orden=jarvis_docker._docker) -> list[str] | None:
    """Cierra Docker Desktop y devuelve los contenedores que andaban. None si no estaba abierto o no se cerró."""
    if not abierto():
        return None
    lista = orden("ps", "--format", "{{.Names}}", timeout=30)
    if lista.returncode != 0:  # está arrancando o trabado: sin la lista no se podría dejar como estaba
        raise RuntimeError(f"no pude leer los contenedores: {jarvis_docker._error_docker(lista)}")
    contenedores = lista.stdout.split()
    for nombre in contenedores:
        jarvis_docker.marcar_intencional(nombre)
    cierre = orden("desktop", "stop", "--timeout", "60", timeout=90)
    if cierre.returncode != 0 and abierto():
        raise RuntimeError(f"Docker Desktop no se cerró: {jarvis_docker._error_docker(cierre)}")
    return contenedores


def _abrir_con_explorador(que: str) -> None:
    subprocess.Popen(["explorer.exe", que], creationflags=SIN_VENTANA)


def abrir_docker(*, abierto: Callable[[], bool] = docker_abierto,
                 lanzar: Callable[[str], None] = _abrir_con_explorador) -> None:
    if not abierto():
        lanzar(str(DOCKER_EXE))


def encender(contenedores: Iterable[str], orden=jarvis_docker._docker) -> list[str]:
    """Con Docker ya listo: enciende los que andaban antes del juego. Devuelve los que no se pudieron."""
    fallidos = []
    for nombre in contenedores:
        jarvis_docker.marcar_intencional(nombre)
        try:
            bien = orden("start", nombre, timeout=60).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            bien = False
        if not bien:
            logging.warning("Fin del juego: no pude encender el contenedor %s.", nombre)
            fallidos.append(nombre)
    return fallidos


# --- Claude -------------------------------------------------------------------------------------------------

def procesos_de_claude() -> list:
    """Los de la app de escritorio. Un «claude» abierto en una terminal es otro programa: no se toca."""
    return [p for p in _procesos("claude.exe") if "\\windowsapps\\claude_" in (p.info.get("exe") or "").casefold()]


def cerrar_claude(*, procesos: Callable[[], list] = procesos_de_claude, espera: float = ESPERA_CLAUDE) -> bool:
    """Termina la app y lo que ella abrió con su mismo nombre. True si estaba abierta y se cerró."""
    import psutil

    de_la_app = procesos()
    if not de_la_app:
        return False
    todos = {p.pid: p for p in de_la_app}
    for proceso in de_la_app:
        try:
            for hijo in proceso.children(recursive=True):
                if hijo.name().casefold() == "claude.exe":
                    todos.setdefault(hijo.pid, hijo)
        except psutil.Error:
            continue
    for proceso in todos.values():
        try:
            proceso.terminate()
        except psutil.Error:
            logging.debug("Un proceso de Claude ya no estaba.", exc_info=True)
    _, vivos = psutil.wait_procs(list(todos.values()), timeout=espera)
    if vivos:
        raise RuntimeError(f"siguen abiertos {len(vivos)} procesos de Claude")
    return True


def abrir_claude(*, abierto: Callable[[], list] = procesos_de_claude, lanzar: Callable[[str], None] | None = None,
                 ocultar: Callable[..., int] | None = None) -> None:
    """Abre Claude y cierra su ventana: queda en la bandeja. Si ya lo abrió el usuario, no se toca."""
    import jarvis_reiniciar_claude
    import jarvis_windows

    if abierto():
        return
    (lanzar or _abrir_con_explorador)(jarvis_reiniciar_claude.APP_CLAUDE)
    (ocultar or jarvis_windows.ocultar_en_bandeja)("claude", "Claude", esperar=60.0)


# --- Las dos juntas -----------------------------------------------------------------------------------------

def cerrar(nombres: Iterable[str], carpeta: Path, *, docker: Callable[[], list[str] | None] = cerrar_docker,
           claude: Callable[[], bool] = cerrar_claude) -> list[str]:
    """Cierra los elegidos y los anota. Devuelve los que cerró («claude», «docker»)."""
    elegidos, anotados, hechos = set(nombres), leer(carpeta), []
    if CLAUDE in elegidos:
        try:
            if claude():
                anotados[CLAUDE] = []
                guardar(carpeta, anotados)
                hechos.append(CLAUDE)
        except Exception:
            logging.exception("Modo juego: no se pudo cerrar Claude.")
    if DOCKER in elegidos:
        inicio = time.monotonic()
        try:
            contenedores = docker()
            if contenedores is not None:
                anotados[DOCKER] = sorted({*anotados.get(DOCKER, []), *contenedores})
                guardar(carpeta, anotados)
                hechos.append(DOCKER)
                logging.info("Modo juego: Docker cerrado en %.0f s (andaban: %s).", time.monotonic() - inicio,
                             ", ".join(contenedores) or "ninguno")
        except Exception:
            logging.exception("Modo juego: no se pudo cerrar Docker.")
    return hechos
