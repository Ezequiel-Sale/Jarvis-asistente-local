"""Modo juego automático: detecta cuándo se abre y se cierra un juego.

Un proceso cuenta como juego si su ejecutable está dentro de una carpeta de
juegos: las del lanzador de Jarvis (``jarvis_system.GAME_DIRECTORIES``), todas
las bibliotecas de Steam (``libraryfolders.vdf``), Epic Games y Xbox. Se ignoran
lo que no es un juego (Wallpaper Engine, DSX, lanzadores, redistribuibles, antitrampas,
informes de errores…) y lo que no tiene ninguna ventana a la vista: un programa de Steam escondido en la
bandeja no es estar jugando (2026-12-27: DSX quedó abierto después del PES y Jarvis siguió toda la noche en modo juego).

También cuenta el programa que abrió el lanzador de un juego, aunque esté en otra carpeta: el 2026-12-29 el lanzador del
GTA VI se actualizó y empezó a correr el juego desde AppData, con otro nombre; Jarvis no lo vio, dejó la IA en la placa
(~8 GB) y las luces no lo siguieron. Lo aprendido queda en ``juegos_afuera.json``, por si el lanzador se cierra antes.

``VigilanteJuegos`` revisa los procesos cada 5 s y publica:
- ``("game_started", nombre)`` cuando pasa de ningún juego a alguno,
- ``("game_stopped", nombre)`` cuando se cierra el último.
El cambio tiene que verse en dos revisiones seguidas (un lanzador que se abre y
se cierra enseguida no dispara nada). La app ejecuta las rutinas con los
disparadores «al abrir un juego» / «al cerrar un juego».
"""

import json
import logging
import os
import re
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path

import psutil

CARPETAS_IGNORADAS = {"wallpaper_engine", "steamworks shared", "steam controller configs", "steamvr",
                      "steamlinux runtime", "proton experimental", "dsx", "soundpad", "borderless gaming",
                      "lossless scaling", "displayfusion", "controller companion", "launcher", "directxredist"}
SIN_VENTANA_S = 60.0  # un juego abierto puede quedarse un rato sin ventana (cambia de modo, carga): sigue contando
EJECUTABLES_IGNORADOS = re.compile(
    r"crash|report|easyanticheat|eac_|battleye|beservice|redist|vcredist|dxsetup|prereq|"
    r"cefprocess|webhelper|uninstall|unins\d|setup|installer|updater|cleanup|patch_manager", re.I
)
LANZADOR = re.compile(r"launcher\.exe$", re.I)
# Lo que un lanzador o un juego puede abrir sin que sea el juego (una página, la carpeta, una consola).
NO_SON_JUEGOS = frozenset({
    "brave", "chrome", "msedge", "msedgewebview2", "firefox", "opera", "vlc", "mpc-hc64", "discord", "obs64", "explorer",
    "notepad", "notepad++", "code", "claude", "jarvis", "steam", "steamwebhelper", "spotify", "photos",
    "applicationframehost", "cmd", "conhost", "powershell", "pwsh", "windowsterminal", "openconsole", "python", "pythonw",
    "7zfm", "winrar"})
ANTEPASADOS = 6  # cuántos programas hacia atrás se busca el lanzador
MEMORIA_DE_UN_JUEGO = 1_500_000_000  # para recordarlo: una herramienta que abrió el lanzador no ocupa tanto


def bibliotecas_steam(steam: Path = Path(r"C:\Program Files (x86)\Steam")) -> list[Path]:
    """Carpetas «steamapps\\common» de todas las bibliotecas de Steam."""
    rutas = {steam}
    vdf = steam / "steamapps" / "libraryfolders.vdf"
    try:
        for valor in re.findall(r'"path"\s+"([^"]+)"', vdf.read_text(encoding="utf-8", errors="ignore")):
            rutas.add(Path(valor.replace("\\\\", "\\")))
    except OSError:
        pass
    return [r / "steamapps" / "common" for r in rutas]


def carpetas_de_juegos() -> list[Path]:
    """Las mismas carpetas que usa el lanzador (``jarvis_system.carpetas_juegos``)."""
    from jarvis_system import carpetas_juegos

    return carpetas_juegos()


def juego_de(ejecutable: str, raices: Iterable[Path], *, lanzador: bool = False) -> str | None:
    """Nombre del juego (su carpeta) si ``ejecutable`` está dentro de una carpeta de juegos. Su lanzador solo cuenta con
    ``lanzador`` (para saber de qué juego es lo que abrió)."""
    nombre = Path(ejecutable or "").name
    if not nombre or EJECUTABLES_IGNORADOS.search(nombre) or not lanzador and LANZADOR.search(nombre):
        return None
    ruta = ejecutable.lower().replace("/", "\\")
    for raiz in raices:
        prefijo = str(raiz).lower().rstrip("\\") + "\\"
        if ruta.startswith(prefijo):
            carpeta = ejecutable[len(prefijo):].replace("/", "\\").split("\\", 1)[0]
            if carpeta.lower() in CARPETAS_IGNORADAS or "\\" not in ruta[len(prefijo):]:
                return None
            return carpeta
    return None


def procesos_con_ventana() -> set[int]:
    """Los que tienen alguna ventana a la vista (minimizada cuenta; escondida en la bandeja, no)."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    pids: set[int] = set()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def recorrer(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            pids.add(pid.value)
        return True

    user32.EnumWindows(recorrer, 0)
    return pids


class JuegosDeAfuera:
    """Los juegos que corren fuera de su carpeta: se reconocen porque los abrió su lanzador y se recuerdan."""

    def __init__(self) -> None:
        self._archivo: Path | None = None
        self._aprendidos: dict[str, str] = {}  # {ejecutable en minúsculas: juego}
        self._origen: dict[int, tuple[float, str | None]] = {}  # {proceso: (cuándo empezó, juego)}
        self._candado = threading.Lock()  # lo consultan el vigilante, las luces y el arranque

    def configurar(self, archivo: Path) -> None:
        """Dónde se guarda lo aprendido (sin esto, solo dura mientras Jarvis está abierto)."""
        with self._candado:
            self._archivo = archivo
            try:
                datos = json.loads(archivo.read_text(encoding="utf-8"))
                self._aprendidos = {str(k).lower(): str(v) for k, v in datos.items()}
            except FileNotFoundError:
                pass
            except (OSError, ValueError, AttributeError):
                logging.warning("No se pudo leer %s: empiezo de cero.", archivo.name)

    def de(self, proceso, con_ventana: bool, raices: list[Path]) -> str | None:
        """El juego de ``proceso`` (con ``info`` pid y exe). De qué juego viene se busca una sola vez por proceso."""
        pid, ejecutable = proceso.info["pid"], proceso.info.get("exe") or ""
        if not self._puede_ser(ejecutable):
            return None
        with self._candado:
            juego = self._aprendidos.get(ejecutable.lower())
            if juego is None and (pid in self._origen or con_ventana):
                empezo = proceso.create_time()
                conocido = self._origen.get(pid)
                if conocido is None or conocido[0] != empezo:  # Windows reutiliza los números de proceso
                    conocido = self._origen[pid] = (empezo, self._lo_abrio(proceso, raices))
                juego = conocido[1]
                if juego and con_ventana and proceso.memory_info().rss >= MEMORIA_DE_UN_JUEGO:
                    self._recordar(ejecutable, juego)
            return juego

    def olvidar_cerrados(self, vivos: set[int]) -> None:
        with self._candado:
            self._origen = {pid: dato for pid, dato in self._origen.items() if pid in vivos}

    @staticmethod
    def _puede_ser(ejecutable: str) -> bool:
        ruta = Path(ejecutable)
        return bool(ejecutable and ruta.stem.lower() not in NO_SON_JUEGOS and not LANZADOR.search(ruta.name)
                    and not EJECUTABLES_IGNORADOS.search(ruta.name)
                    and not ejecutable.lower().startswith(os.environ.get("SystemRoot", r"C:\Windows").lower() + "\\"))

    @staticmethod
    def _lo_abrio(proceso, raices: list[Path]) -> str | None:
        for _ in range(ANTEPASADOS):
            proceso = proceso.parent()
            if proceso is None:
                return None
            try:
                juego = juego_de(proceso.exe(), raices, lanzador=True)
            except (psutil.Error, OSError):  # uno protegido en el medio: se sigue con el que lo abrió a él
                continue
            if juego:
                return juego
        return None

    def _recordar(self, ejecutable: str, juego: str) -> None:
        self._aprendidos[ejecutable.lower()] = juego
        logging.info("Juegos: %s corre desde %s; lo recuerdo.", juego, Path(ejecutable).name)
        if self._archivo is None:
            return
        try:
            temporal = self._archivo.with_suffix(".tmp")
            temporal.write_text(json.dumps(self._aprendidos, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(temporal, self._archivo)
        except OSError:
            logging.warning("No se pudo guardar %s.", self._archivo.name, exc_info=True)


AFUERA = JuegosDeAfuera()


def juegos_en_procesos(raices: list[Path]) -> dict[str, set[int]]:
    """{juego: sus procesos}."""
    abiertos: dict[str, set[int]] = {}
    visibles, vivos = procesos_con_ventana(), set()
    for proceso in psutil.process_iter(["pid", "exe"]):
        pid = proceso.info["pid"]
        vivos.add(pid)
        try:
            juego = juego_de(proceso.info.get("exe") or "", raices) or AFUERA.de(proceso, pid in visibles, raices)
        except (psutil.Error, OSError):
            continue
        if juego:
            abiertos.setdefault(juego, set()).add(pid)
    AFUERA.olvidar_cerrados(vivos)
    return abiertos


def juegos_abiertos(raices: list[Path]) -> set[str]:
    """Los que tienen una ventana a la vista ahora."""
    abiertos = juegos_en_procesos(raices)
    visibles = procesos_con_ventana() if abiertos else set()
    return {juego for juego, pids in abiertos.items() if pids & visibles}


class LectorJuegos:
    """Para el vigilante: un juego empieza cuando muestra una ventana y termina cuando se cierra su proceso, o si lleva
    ``SIN_VENTANA_S`` sin ninguna (se escondió en la bandeja)."""

    def __init__(self, raices: list[Path], *, procesos=juegos_en_procesos, ventanas=procesos_con_ventana,
                 reloj: Callable[[], float] = time.monotonic) -> None:
        self._raices, self._procesos, self._ventanas, self._reloj = raices, procesos, ventanas, reloj
        self._visto: dict[str, float] = {}

    def __call__(self) -> set[str]:
        abiertos = self._procesos(self._raices)
        visibles, ahora = self._ventanas() if abiertos else set(), self._reloj()
        self._visto = {j: ahora if pids & visibles else self._visto[j]
                       for j, pids in abiertos.items() if pids & visibles or j in self._visto}
        return {j for j, momento in self._visto.items() if ahora - momento < SIN_VENTANA_S}


class VigilanteJuegos:
    def __init__(
        self,
        eventos,
        *,
        intervalo: float = 5.0,
        leer: Callable[[], set[str]] | None = None,
    ) -> None:
        self._eventos = eventos
        self._intervalo = intervalo
        self._leer = leer
        self._parar = threading.Event()
        self._confirmado: set[str] = set()
        self._candidato: set[str] | None = None
        self._iniciado = False
        self._hilo = threading.Thread(target=self._bucle, name="JarvisJuegos", daemon=True)

    def start(self) -> None:
        self._hilo.start()

    def stop(self) -> None:
        self._parar.set()

    @property
    def jugando(self) -> set[str]:
        return set(self._confirmado)

    def revisar_una_vez(self) -> None:
        if self._leer is None:
            raices = carpetas_de_juegos()
            self._leer = LectorJuegos(raices)
        try:
            actuales = self._leer()
        except Exception:
            logging.debug("No se pudieron revisar los juegos abiertos.", exc_info=True)
            return
        if not self._iniciado:
            # Al arrancar Jarvis con un juego ya abierto no se dispara «al abrir».
            self._iniciado, self._confirmado = True, actuales
            return
        if bool(actuales) == bool(self._confirmado):
            self._candidato = None
            self._confirmado = actuales if actuales else self._confirmado
            return
        if self._candidato is None or bool(self._candidato) != bool(actuales):
            self._candidato = actuales  # se confirma en la próxima revisión
            return
        anteriores, self._confirmado, self._candidato = self._confirmado, actuales, None
        if actuales:
            nombre = sorted(actuales)[0]
            logging.info("Juego abierto: %s.", nombre)
            self._eventos.put(("game_started", nombre))
        else:
            nombre = sorted(anteriores)[0] if anteriores else ""
            logging.info("Juego cerrado: %s.", nombre)
            self._eventos.put(("game_stopped", nombre))

    def _bucle(self) -> None:
        while not self._parar.is_set():
            self.revisar_una_vez()
            self._parar.wait(self._intervalo)
