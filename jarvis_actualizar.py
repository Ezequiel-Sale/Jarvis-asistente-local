"""«Compilá e instalá Jarvis» (2026-12-04, pedido del usuario): después de que Claude Code (sección Claude)
cambia el código, Jarvis corre los tests, compila con PyInstaller y se reemplaza a sí mismo.

Claude Code no puede instalar: no tiene permiso para PowerShell ni para la carpeta de Jarvis instalado, y
el usuario tenía que correr a mano el script que le dejaba. Jarvis sí puede (corre como administrador):
1. Tests y compilación, en el proyecto (``.venv313``). Si algo falla, no se instala nada.
2. Lanza aparte un PowerShell que espera unos segundos (para que termine de hablar), le pide a Jarvis que se
   cierre con ``cerrar.solicitud`` (como el instalador de siempre), copia ``dist\\Jarvis`` sobre la carpeta
   instalada y lo vuelve a abrir con la tarea «Jarvis» (elevado). Deja el registro en
   ``logs\\actualizacion.log``.
No se hace con un juego abierto (cerrar Jarvis y los discos a full en medio de una partida).
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
from collections.abc import Callable
from pathlib import Path

TIEMPO_TESTS = 900
TIEMPO_COMPILAR = 1200
SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _normal(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", (texto or "").casefold())
    return " ".join("".join(c for c in texto if not unicodedata.combining(c)).split())


_QUE = r"(?:(?:la|lo|los|las)\s+)?(?:(?:nueva|nuevo|nuevos|ultima|ultimos|ultimas)\s+)?" \
       r"(?:version|actualizacion|actualizaciones|cambios|nuevo|jarvis)"
_FRASE = re.compile(
    r"^(?:(?:jarvis|oye jarvis|por favor)\s+)?"
    r"(?:compil\w*\s+(?:e|y)\s+instal\w*|instal\w*|actualiz\w*)\s+(?:a\s+)?" + _QUE
    + r"(?:\s+(?:de|a)\s+jarvis)?(?:\s+que\s+(?:se\s+)?(?:agrego|agregaste|hiciste|hizo\s+claude))?"
    r"(?:\s+por\s+favor)?$"
    r"|^(?:jarvis\s+)?actualizate$")


def detectar(texto: str) -> tuple[str, dict] | None:
    consulta = " ".join(re.sub(r"[^\w\s]", " ", _normal(texto)).split())
    if _FRASE.fullmatch(consulta):
        return "update_jarvis", {}
    return None


def carpeta_proyecto() -> Path:
    return Path.home() / "Documents" / "PROYECTOS" / "JARVIS"


def carpeta_instalada() -> Path | None:
    """La carpeta del Jarvis que está corriendo, o None si no es el instalado (desde el código)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return None


def _resumen_tests(salida: str) -> str:
    """«2251 tests OK» o en qué archivos falló, de la última línea de ``tests/correr_todo.py``."""
    corridos = re.search(r"^(\d+) tests en \d+ s:", salida, re.M)
    total = corridos.group(1) if corridos else "?"
    fallo = re.search(r"FALLARON \d+ archivos: (.+)", salida)
    if fallo:
        return f"{total} tests, con fallas en {fallo.group(1).strip()}"
    return f"{total} tests OK"


def _ultimas(texto: str, n: int = 25) -> str:
    return "\n".join((texto or "").strip().splitlines()[-n:])


SCRIPT = r"""param([string]$Origen, [string]$Destino)
$log = Join-Path $Destino 'logs\actualizacion.log'
New-Item -ItemType Directory -Force (Split-Path $log) | Out-Null
function L($m) { "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $m" | Out-File $log -Append -Encoding utf8 }
L 'Actualización: espero a que Jarvis termine de hablar'
Start-Sleep -Seconds 8
$sol = Join-Path $Destino 'cerrar.solicitud'
New-Item -ItemType File -Force $sol | Out-Null
for ($i = 0; $i -lt 180; $i++) {  # hasta 90 s: al cerrar detiene Docker
    if (-not (Get-Process Jarvis -ErrorAction SilentlyContinue)) { break }
    Start-Sleep -Milliseconds 500
}
if (Get-Process Jarvis -ErrorAction SilentlyContinue) {
    Remove-Item $sol -ErrorAction SilentlyContinue
    L 'ERROR: Jarvis no se cerró en 90 s; no instalé nada'
    exit 1
}
for ($i = 0; $i -lt 30; $i++) {
    if (-not (Get-Process adb -ErrorAction SilentlyContinue)) { break }
    Start-Sleep -Milliseconds 500
}
Remove-Item $sol -ErrorAction SilentlyContinue
$copiado = $false
for ($i = 0; $i -lt 10 -and -not $copiado; $i++) {
    try { Copy-Item "$Origen\*" $Destino -Recurse -Force -ErrorAction Stop; $copiado = $true }
    catch { L "Reintento la copia: $($_.Exception.Message)"; Start-Sleep -Seconds 1 }
}
if ($copiado) {  # lo que quedó en _internal de una compilación anterior y la nueva ya no trae
    $nuevos = (Get-ChildItem "$Origen\_internal" -Force).Name
    Get-ChildItem "$Destino\_internal" -Force | Where-Object { $nuevos -and $_.Name -notin $nuevos -and -not $_.LinkType } |
        ForEach-Object { L "Saco un resto de la versión anterior: $($_.Name)"; Remove-Item $_.FullName -Recurse -Force }
}
$a = (Get-FileHash "$Origen\Jarvis.exe").Hash
$b = (Get-FileHash "$Destino\Jarvis.exe").Hash
L "Copia: $copiado, ejecutable igual: $($a -eq $b)"
schtasks /Run /TN Jarvis | Out-Null
if ($LASTEXITCODE -ne 0) { Start-Process "$Destino\Jarvis.exe"; L 'La tarea Jarvis falló: lo abrí directo' }
L 'Actualización terminada'
"""


def _lanzar_instalador(origen: Path, destino: Path) -> None:
    script = Path(tempfile.gettempdir()) / "jarvis_actualizar.ps1"
    script.write_text(SCRIPT, encoding="utf-8-sig")  # con BOM: PowerShell 5 lee bien las tildes
    comando = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
               "-File", str(script), "-Origen", str(origen), "-Destino", str(destino)]
    banderas = SIN_VENTANA | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    escapar = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0)  # que sobreviva al cierre de Jarvis
    try:
        subprocess.Popen(comando, creationflags=banderas | escapar, close_fds=True)
    except OSError:
        subprocess.Popen(comando, creationflags=banderas, close_fds=True)


def actualizar(
    *,
    proyecto: Path | None = None,
    destino: Path | None = None,
    juego_abierto: Callable[[], bool] | None = None,
    correr: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    lanzar: Callable[[Path, Path], None] = _lanzar_instalador,
) -> str:
    proyecto = proyecto or carpeta_proyecto()
    destino = destino if destino is not None else carpeta_instalada()
    if destino is None:
        return "No instalo: este Jarvis corre desde el código, no es el instalado."
    if juego_abierto is not None and juego_abierto():
        return "Hay un juego abierto: compilo e instalo cuando lo cierres, así no te corto la partida."
    python = proyecto / ".venv313" / "Scripts" / "python.exe"
    pyinstaller = proyecto / ".venv313" / "Scripts" / "pyinstaller.exe"
    if not python.is_file() or not pyinstaller.is_file():
        return f"No encontré el proyecto de Jarvis con su .venv313 en {proyecto}."
    entorno = {k: v for k, v in os.environ.items() if not k.startswith("_MEI") and k != "_PYI_ARCHIVE_FILE"}
    for variable in ("TCL_LIBRARY", "TK_LIBRARY", "PYTHONHOME", "PYTHONPATH"):  # las del Jarvis empaquetado
        entorno.pop(variable, None)

    logging.info("Actualización: corro los tests en %s.", proyecto)
    tests = correr([str(python), "tests/correr_todo.py"], cwd=str(proyecto),  # repartidos y sin ventanas a la vista
                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=TIEMPO_TESTS,
                   creationflags=SIN_VENTANA, env=entorno)
    resumen = _resumen_tests((tests.stderr or "") + (tests.stdout or ""))
    if tests.returncode != 0:
        logging.warning("Actualización cancelada, fallan los tests:\n%s", _ultimas((tests.stderr or "") + (tests.stdout or "")))
        return f"No instalé nada: fallan los tests ({resumen}). Pedile a Claude que los arregle."
    logging.info("Actualización: %s; compilo.", resumen)
    compilado = correr([str(pyinstaller), "--noconfirm", "Jarvis.spec"], cwd=str(proyecto), capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=TIEMPO_COMPILAR,
                       creationflags=SIN_VENTANA, env=entorno)
    origen = proyecto / "dist" / "Jarvis"
    if compilado.returncode != 0 or not (origen / "Jarvis.exe").is_file():
        logging.warning("Actualización cancelada, falló la compilación:\n%s", _ultimas(compilado.stderr))
        return "No instalé nada: los tests pasan pero la compilación falló (detalle en el registro)."
    lanzar(origen, destino)
    logging.info("Actualización: compilado; lancé el instalador (%s → %s).", origen, destino)
    return f"Compilé sin errores ({resumen}). Me cierro para instalar la versión nueva y vuelvo en unos segundos."
