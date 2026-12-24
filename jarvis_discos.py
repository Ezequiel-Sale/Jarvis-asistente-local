"""Discos (2026-12-24, pedido del usuario): qué ocupa lugar en cada disco y qué se puede borrar. Sin Tk.

- **Medir** (``medir``): recorre todos los archivos de los discos fijos en **otro proceso** (``Jarvis.exe --medir-discos``,
  ``proceso``) con prioridad baja: son millones de archivos y, dentro de Jarvis, la ventana se trababa. El resultado queda en
  ``discos_cache.json`` (rutas personales: fuera de git) y se muestra al instante la próxima vez.
- **Árbol**: ``{"n": nombre, "b": bytes, "k": [hijos]}``. Solo quedan las carpetas y archivos de ``MINIMO`` o más; el resto se
  suma en su carpeta. Nunca se siguen enlaces ni se bajan archivos que están solo en la nube.
- **Para revisar** (``sugerencias``): cosas que se detectan, nunca marcadas. Al borrar (``liberar``) se vuelven a detectar: si
  algo cambió, no se toca. Lo que va a la Papelera pero no entra en su límite se dice («se borra para siempre»): Windows lo
  borraría sin avisar.
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import jarvis_cleanup
import jarvis_core as core

ARGUMENTO = "--medir-discos"
MINIMO = 256 * 1024**2
TIEMPO_MAXIMO = 900  # s: pasado esto el proceso termina con lo que tenga
FRESCURA = 24 * 3600
_ENLACE, _EN_LA_NUBE = 0x400, 0x400000 | 0x1000  # atributos de Windows: reparse point; recall on data access u offline
_cerrojo = threading.Lock()

GB = 1024**3


def texto_gb(cantidad: float) -> str:
    """«84 GB», «4,2 GB», «300 MB»."""
    if cantidad >= 10 * GB:
        return f"{cantidad / GB:.0f} GB"
    if cantidad >= GB:
        return f"{cantidad / GB:.1f}".replace(".", ",") + " GB"
    return f"{cantidad / 1024**2:.0f} MB"


# --- Medir (corre en el otro proceso) -------------------------------------------------------------------

def _entradas(carpeta: str):
    """(nombre, ruta, es carpeta, bytes) sin enlaces; lo que no se puede leer se salta."""
    try:
        entradas = os.scandir(carpeta)
    except OSError:
        return
    with entradas:
        while True:
            try:
                entrada = next(entradas)
            except StopIteration:
                return
            except OSError:
                return
            try:
                info = entrada.stat(follow_symlinks=False)
                atributos = getattr(info, "st_file_attributes", 0)
                if atributos & _EN_LA_NUBE:
                    if not entrada.is_dir(follow_symlinks=False):
                        continue  # ocupa lugar en la nube, no acá
                elif atributos & _ENLACE or entrada.is_symlink():
                    continue
                es_carpeta = entrada.is_dir(follow_symlinks=False)
            except OSError:
                continue
            yield entrada.name, entrada.path, es_carpeta, 0 if es_carpeta else info.st_size


def _nodo(nombre: str, total: int, hijos: list[dict]) -> dict:
    nodo: dict = {"n": nombre, "b": total}
    if hijos:
        nodo["k"] = sorted(hijos, key=lambda h: -h["b"])
    return nodo


def recorrer(ruta: str, nombre: str = "", *, minimo: int = MINIMO, limite: float | None = None) -> dict:
    """El árbol de una carpeta. ``limite``: hora (``time.monotonic``) a la que se deja de recorrer."""
    total, hijos = 0, []
    if limite is not None and time.monotonic() > limite:
        return {"n": nombre, "b": 0, "cortado": True}
    cortado = False
    for n, r, es_carpeta, tamano in _entradas(ruta):
        if es_carpeta:
            hijo = recorrer(r, n, minimo=minimo, limite=limite)
            tamano = hijo["b"]
            cortado = cortado or bool(hijo.get("cortado"))
        else:
            hijo = {"n": n, "b": tamano, "a": 1}
        total += tamano
        if tamano >= minimo:
            hijos.append(hijo)
    nodo = _nodo(nombre, total, hijos)
    if cortado:
        nodo["cortado"] = True
    return nodo


def recorrer_disco(raiz: str, *, hilos: int = 1, minimo: int = MINIMO, limite: float | None = None) -> dict:
    """El árbol de un disco. ``hilos``: en un SSD, varias carpetas a la vez; en un disco duro, una (la aguja es una sola)."""
    if hilos <= 1:
        return recorrer(raiz, raiz.rstrip("\\/"), minimo=minimo, limite=limite)
    casa = os.path.normcase(str(Path.home()))

    def abrir(ruta: str) -> bool:  # carpetas enormes: se reparten sus hijas en vez de darlas enteras
        ruta = os.path.normcase(ruta)
        return ruta == casa or casa.startswith(ruta.rstrip("\\") + "\\") or ruta in (casa + "\\appdata", casa + "\\appdata\\local")

    with ThreadPoolExecutor(hilos) as grupo:
        def lanzar(ruta: str, nombre: str):
            partes = []
            for n, r, es_carpeta, tamano in _entradas(ruta):
                if not es_carpeta:
                    partes.append({"n": n, "b": tamano, "a": 1})
                elif abrir(r):
                    partes.append(lanzar(r, n))
                else:
                    partes.append(grupo.submit(recorrer, r, n, minimo=minimo, limite=limite))
            return nombre, partes

        def juntar(pedido) -> dict:
            nombre, partes = pedido
            hijos = [juntar(p) if isinstance(p, tuple) else p if isinstance(p, dict) else p.result() for p in partes]
            nodo = _nodo(nombre, sum(h["b"] for h in hijos), [h for h in hijos if h["b"] >= minimo])
            if any(h.get("cortado") for h in hijos):
                nodo["cortado"] = True
            return nodo

        return juntar(lanzar(raiz, raiz.rstrip("\\/")))


def _terminar_con(pid: int) -> None:
    """Si Jarvis se cierra, esta medición también: si no, su .exe quedaba en uso y no se podía actualizar."""
    if os.name != "nt" or not pid:
        return
    k = ctypes.WinDLL("kernel32")
    k.OpenProcess.restype = ctypes.c_void_p
    k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    manija = k.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if manija:
        k.WaitForSingleObject(manija, 0xFFFFFFFF)
        os._exit(3)


def proceso(argv: list[str]) -> int:
    """``Jarvis.exe --medir-discos <salida.json> C: 8 <pid de Jarvis>``: mide un disco y escribe su árbol."""
    posicion = argv.index(ARGUMENTO)
    salida, unidad, hilos, padre = argv[posicion + 1:posicion + 5]
    threading.Thread(target=_terminar_con, args=(int(padre),), daemon=True).start()
    arbol = recorrer_disco(unidad + "\\", hilos=int(hilos), limite=time.monotonic() + TIEMPO_MAXIMO)
    salida = Path(salida)
    provisorio = salida.with_suffix(".tmp")
    provisorio.write_text(json.dumps(arbol, ensure_ascii=False), encoding="utf-8")
    provisorio.replace(salida)
    return 0


# --- Medir (desde Jarvis) ---------------------------------------------------------------------------------

def discos() -> list[dict]:
    """[{unidad, titulo, libre, total}] de los discos fijos, al momento."""
    import jarvis_system_info

    return [{"unidad": d.unidad.rstrip("\\/").upper(), "titulo": d.titulo, "libre": d.libre, "total": d.total}
            for d in jarvis_system_info.listar_discos()]


def _es_ssd(unidad: str) -> bool:
    """Sin permisos de administrador: IOCTL_STORAGE_QUERY_PROPERTY, «seek penalty». Si no se sabe, como disco duro."""
    if os.name != "nt":
        return False
    from ctypes import wintypes

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = wintypes.HANDLE
    k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                              wintypes.HANDLE]
    k.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                  ctypes.c_void_p, ctypes.c_void_p]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    manija = k.CreateFileW(rf"\\.\{unidad}", 0, 3, None, 3, 0, None)
    if manija in (None, wintypes.HANDLE(-1).value):
        return False
    try:
        consulta = (ctypes.c_uint32 * 3)(7, 0, 0)  # StorageDeviceSeekPenaltyProperty, PropertyStandardQuery
        respuesta, leidos = (ctypes.c_uint32 * 3)(), wintypes.DWORD()
        bien = k.DeviceIoControl(manija, 0x2D1400, ctypes.byref(consulta), 12, ctypes.byref(respuesta), 12, ctypes.byref(leidos), None)
        return bool(bien) and leidos.value >= 9 and not respuesta[2] & 0xFF
    finally:
        k.CloseHandle(manija)


def _orden(salida: Path, unidad: str, hilos: int) -> list[str]:
    pedido = [ARGUMENTO, str(salida), unidad, str(hilos), str(os.getpid())]
    if getattr(sys, "frozen", False):
        return [sys.executable, *pedido]
    return [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), *pedido]


def ruta_cache() -> Path:
    return core.APP_DIR / "discos_cache.json"


def leer_cache(archivo: Path | None = None) -> dict | None:
    """{"momento": hora, "arboles": {"C:": árbol}}, o None si no hay o está roto."""
    try:
        datos = json.loads((archivo or ruta_cache()).read_text(encoding="utf-8"))
        return datos if isinstance(datos.get("arboles"), dict) and datos["arboles"] else None
    except (OSError, ValueError, AttributeError):
        return None


def guardar_cache(datos: dict, archivo: Path | None = None) -> None:
    archivo = archivo or ruta_cache()
    provisorio = archivo.with_suffix(".tmp")
    provisorio.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
    provisorio.replace(archivo)


def medir(archivo: Path | None = None) -> dict:
    """Mide cada disco en su propio proceso, guarda el resultado y lo devuelve. Tarda de medio minuto a unos minutos."""
    with _cerrojo:
        inicio = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="jarvis-discos-", ignore_cleanup_errors=True) as carpeta:
            banderas = 0x08000000 | 0x00004000 if os.name == "nt" else 0  # sin ventana y prioridad por debajo de lo normal
            trabajos = {}
            for unidad in (d["unidad"] for d in discos()):
                salida = Path(carpeta) / f"{unidad[0]}.json"
                trabajos[unidad] = salida, subprocess.Popen(
                    _orden(salida, unidad, 8 if _es_ssd(unidad) else 1), creationflags=banderas,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            arboles = {}
            for unidad, (salida, trabajo) in trabajos.items():
                try:
                    trabajo.wait(TIEMPO_MAXIMO + 60)
                except subprocess.TimeoutExpired:
                    trabajo.kill()
                if salida.is_file():
                    arboles[unidad] = json.loads(salida.read_text(encoding="utf-8"))
                else:
                    logging.warning("Discos: %s no se pudo medir (código %s).", unidad, trabajo.returncode)
            if not arboles:
                raise RuntimeError("No pude medir ningún disco.")
        datos = {"momento": time.time(), "arboles": arboles}
        guardar_cache(datos, archivo)
        logging.info("Discos medidos en %.0f s: %s.", time.monotonic() - inicio,
                     ", ".join(f"{u} {texto_gb(a['b'])}{' (cortado)' if a.get('cortado') else ''}" for u, a in arboles.items()))
        return datos


# --- Mirar el árbol ---------------------------------------------------------------------------------------

JUEGOS, PROGRAMAS, PERSONAL, WINDOWS, CACHE = "juegos", "programas", "personal", "windows", "cache"
NOMBRE_CLASE = {JUEGOS: "Juegos", PROGRAMAS: "Programas", PERSONAL: "Tus archivos", WINDOWS: "Windows", CACHE: "Se regenera"}
_CARPETAS_CACHE = {"dxccache", "dxcache", "vkcache", "d3dscache", "shadercache"}
_CARPETAS_JUEGOS = {"games", "juegos", "steam", "steamapps", "steamlibrary", "epic games", "riot games", "xboxgames"}
_DE_WINDOWS = {"windows", "$recycle.bin", "system volume information", "recovery", "pagefile.sys", "swapfile.sys", "hiberfil.sys",
               "$windows.~bt", "$windows.~ws", "windows.old", "$winreagent", "perflogs"}
_NOMBRES_RAIZ = {"$recycle.bin": "Papelera", "pagefile.sys": "Memoria virtual", "hiberfil.sys": "Hibernación",
                 "system volume information": "Puntos de restauración", "users": "Usuarios", "program files": "Archivos de programa",
                 "program files (x86)": "Archivos de programa (x86)", "programdata": "Datos de programas"}


def clase(partes: list[str]) -> str:
    """De qué es una carpeta, por su ruta sin la unidad: ["Users", "yo", "AppData"] → programas."""
    minusculas = [p.casefold() for p in partes]
    if minusculas and minusculas[0] in _DE_WINDOWS:
        return WINDOWS
    if any(p in _CARPETAS_CACHE for p in minusculas):
        return CACHE
    if any(p in _CARPETAS_JUEGOS for p in minusculas):
        return JUEGOS
    if minusculas and minusculas[0] in ("program files", "program files (x86)", "programdata") or "appdata" in minusculas:
        return PROGRAMAS
    return PERSONAL


def nombre_visible(partes: list[str]) -> str:
    return _NOMBRES_RAIZ.get(partes[0].casefold(), partes[0]) if len(partes) == 1 else partes[-1]


def nodo_en(arbol: dict, partes: list[str]) -> dict | None:
    for parte in partes:
        arbol = next((h for h in arbol.get("k", []) if h["n"] == parte), None)
        if arbol is None:
            return None
    return arbol


def filas(arbol: dict, partes: list[str], *, usado: int | None = None, maximo: int = 12) -> list[dict]:
    """Lo que hay en una carpeta, de mayor a menor: [{nombre, partes, bytes, clase, entra}]; lo chico, junto en «Otros».
    ``usado``: lo que Windows dice que ocupa el disco (en la raíz): lo que no se pudo leer también va en «Otros»."""
    nodo = nodo_en(arbol, partes)
    if nodo is None:
        return []
    hijos = nodo.get("k", [])[:maximo]
    lista = [{"nombre": nombre_visible([*partes, h["n"]]), "partes": [*partes, h["n"]], "bytes": h["b"],
              "clase": clase([*partes, h["n"]]), "entra": bool(h.get("k"))} for h in hijos]
    total = max(nodo["b"], usado or 0) if not partes else nodo["b"]
    resto = total - sum(h["b"] for h in hijos)
    if resto >= 50 * 1024**2:
        lista.append({"nombre": "Otros", "partes": None, "bytes": resto, "clase": clase(partes) if partes else PERSONAL,
                      "entra": False, "otros": True})
    return lista


def _buscar(nodo: dict, partes: list[str], acepta):
    """Las carpetas del árbol que ``acepta(nombre, nodo, partes)``, sin seguir adentro de las aceptadas."""
    for hijo in nodo.get("k", []):
        if hijo.get("a"):
            continue
        suyas = [*partes, hijo["n"]]
        if acepta(hijo["n"], hijo, suyas):
            yield hijo, suyas
        else:
            yield from _buscar(hijo, suyas, acepta)


# --- La Papelera ------------------------------------------------------------------------------------------

def limite_papelera(unidad: str) -> int | None:
    """Bytes que admite la Papelera de ese disco; 0 si está desactivada; None si no se sabe."""
    if os.name != "nt":
        return None
    import winreg

    volumen = ctypes.create_unicode_buffer(60)
    if not ctypes.windll.kernel32.GetVolumeNameForVolumeMountPointW(unidad.rstrip("\\") + "\\", volumen, 60):
        return None
    guid = re.search(r"\{[^}]+\}", volumen.value)
    if guid is None:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\BitBucket\Volume" + "\\" + guid.group(0)) as clave:
            def valor(nombre: str) -> int:
                try:
                    return int(winreg.QueryValueEx(clave, nombre)[0])
                except OSError:
                    return 0
            return 0 if valor("NukeOnDelete") else valor("MaxCapacity") * 1024**2
    except OSError:
        return None


def _ocupado_papelera(unidad: str) -> int:
    info = jarvis_cleanup._SHQUERYRBINFO()
    info.cbSize = ctypes.sizeof(info)
    if os.name != "nt" or ctypes.windll.shell32.SHQueryRecycleBinW(unidad.rstrip("\\") + "\\", ctypes.byref(info)) != 0:
        return 0
    return int(info.i64Size)


def entra_en_papelera(ruta: str | Path, tamano: int) -> bool:
    """¿Se podría recuperar? Si no entra, Windows lo borra para siempre sin preguntar; ante la duda, no."""
    unidad = os.path.splitdrive(str(ruta))[0]
    limite = limite_papelera(unidad)
    return limite is not None and tamano + _ocupado_papelera(unidad) <= limite


# --- Para revisar -----------------------------------------------------------------------------------------

A_PAPELERA, PARA_SIEMPRE, SE_REGENERA, SE_DESACTIVA = "papelera", "siempre", "regenera", "desactiva"
COMO = {A_PAPELERA: "va a la Papelera", PARA_SIEMPRE: "se borra para siempre", SE_REGENERA: "se borra directo",
        SE_DESACTIVA: "se desactiva"}
_COPIA = re.compile(r"(?:\s-\s|\s\()(?:copia|copy)(?:\s*\(?\d+\)?)?\)?$", re.IGNORECASE)
_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")


@dataclass
class Sugerencia:
    id: str
    nombre: str
    motivo: str
    bytes: int
    como: str
    unidad: str
    rutas: list[Path] = field(default_factory=list, repr=False)


def _mes(ruta: Path) -> str:
    fecha = datetime.fromtimestamp(ruta.stat().st_mtime)
    return f"{_MESES[fecha.month - 1]} de {fecha.year}"


def _bibliotecas_steam() -> set[str] | None:
    """Las carpetas que Steam tiene en su lista; None si no se puede leer (entonces no se sugiere ninguna)."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as clave:
            steam = Path(winreg.QueryValueEx(clave, "SteamPath")[0])
    except (ImportError, OSError):
        return None
    conocidas, leido = {_norma(steam)}, False
    for archivo in (steam / "steamapps" / "libraryfolders.vdf", steam / "config" / "libraryfolders.vdf"):
        try:
            texto = archivo.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        leido = True
        conocidas |= {_norma(r.replace("\\\\", "\\")) for r in re.findall(r'"path"\s+"([^"]+)"', texto)}
    return conocidas if leido else None


def _norma(ruta: str | Path) -> str:
    return os.path.normcase(os.path.normpath(str(ruta)))


def _steam_sueltas(arboles: dict) -> list[Sugerencia]:
    conocidas = _bibliotecas_steam()
    if conocidas is None:
        return []
    lista = []
    for unidad, arbol in arboles.items():
        es = lambda _n, nodo, partes: len(partes) <= 3 and any(h["n"].casefold() == "steamapps" for h in nodo.get("k", []))  # noqa: E731
        for nodo, partes in _buscar(arbol, [], es):
            ruta = Path(unidad + "\\", *partes)
            juegos = ruta / "steamapps"
            if _norma(ruta) in conocidas or not juegos.is_dir():
                continue
            fichas = sorted(juegos.glob("appmanifest_*.acf"), key=lambda a: a.stat().st_mtime)
            cuando = f" Último cambio: {_mes(fichas[-1])}." if fichas else ""
            lista.append(Sugerencia(f"steam:{ruta}", f"Biblioteca vieja de Steam ({ruta.name})",
                                    f"Steam no la tiene en su lista de bibliotecas.{cuando}", nodo["b"], A_PAPELERA, unidad, [ruta]))
    return lista


def _carpetas_sombreadores() -> list[Path]:
    local = Path(os.environ.get("LOCALAPPDATA") or "no-existe")
    return [c for c in (local / "AMD" / "DxcCache", local / "AMD" / "DxCache", local / "AMD" / "VkCache", local / "NVIDIA" / "DXCache",
                        local / "D3DSCache") if c.is_dir()]


def _sombreadores() -> list[Sugerencia]:
    carpetas = _carpetas_sombreadores()
    total = jarvis_cleanup.medir(carpetas)
    if total < MINIMO:
        return []
    return [Sugerencia("sombreadores", "Caché de sombreadores", "Se regenera sola. Los juegos pueden dar tirones las primeras veces.",
                       total, SE_REGENERA, carpetas[0].drive.upper(), carpetas)]


def _es_compilacion(ruta: Path) -> bool:
    """La carpeta ``target`` de Rust: Cargo deja estas marcas; una carpeta cualquiera llamada «target» no las tiene."""
    return ruta.name.casefold() == "target" and (ruta / ".rustc_info.json").is_file() and (ruta / "CACHEDIR.TAG").is_file()


def _compilaciones(arboles: dict) -> list[Sugerencia]:
    lista = []
    for unidad, arbol in arboles.items():
        for nodo, partes in _buscar(arbol, [], lambda n, _nodo, _p: n.casefold() == "target"):
            ruta = Path(unidad + "\\", *partes)
            if _es_compilacion(ruta):
                proyecto = ruta.parent.parent.name if ruta.parent.name == "src-tauri" else ruta.parent.name
                lista.append(Sugerencia(f"compilacion:{ruta}", f"Compilaciones de {proyecto}",
                                        "Se vuelven a generar al compilar; la primera vez tarda más.", nodo["b"], SE_REGENERA, unidad, [ruta]))
    return lista


def _copias(arboles: dict) -> list[Sugerencia]:
    lista = []
    for unidad, arbol in arboles.items():
        for nodo, partes in _buscar(arbol, [], lambda n, _nodo, p: bool(_COPIA.search(n)) and clase(p) in (PERSONAL, JUEGOS)):
            ruta = Path(unidad + "\\", *partes)
            if not ruta.is_dir():
                continue
            partidas = " Tiene partidas guardadas: mirala antes." if any((ruta / s).is_dir() for s in ("Saves", "SaveGames", "Saved")) \
                else " Fijate antes si la necesitás."
            lista.append(Sugerencia(f"copia:{ruta}", ruta.name, f"Parece una copia, de {_mes(ruta)}.{partidas}", nodo["b"], A_PAPELERA,
                                    unidad, [ruta]))
    return lista


def _hibernacion() -> list[Sugerencia]:
    unidad = os.environ.get("SystemDrive", "C:").upper()
    try:
        tamano = next(e.stat().st_size for e in os.scandir(unidad + "\\") if e.name.casefold() == "hiberfil.sys")
    except (OSError, StopIteration):
        return []
    return [Sugerencia("hibernacion", "Hibernación de Windows", "Solo si nunca hibernás la PC. Suspender sigue andando.",
                       tamano, SE_DESACTIVA, unidad)] if tamano >= MINIMO else []


_LIMPIEZA = ("temporales", "temporales_windows", "cache_brave", "docker")


def _de_limpieza() -> list[Sugerencia]:
    """Lo que ya medía «libera espacio»: los temporales juntos y la Papelera aparte (se vacía para siempre)."""
    unidad = os.environ.get("SystemDrive", "C:").upper()
    medidas = {c.clave: c.bytes for c in jarvis_cleanup.analizar()}
    lista = []
    temporales = sum(medidas.get(c, 0) for c in _LIMPIEZA)
    if temporales >= 100 * 1024**2:
        lista.append(Sugerencia("temporales", "Temporales y cachés", "Archivos temporales de más de un día, caché de Brave y restos de Docker.",
                                temporales, SE_REGENERA, unidad))
    if medidas.get("papelera", 0) >= 50 * 1024**2:
        lista.append(Sugerencia("papelera", "Papelera de reciclaje", "Lo que ya habías tirado. Después no se puede recuperar.",
                                medidas["papelera"], PARA_SIEMPRE, unidad))
    return lista


def sugerencias(arboles: dict) -> list[Sugerencia]:
    """Todo lo que conviene revisar, de mayor a menor. Si un detector falla, los demás siguen."""
    lista: list[Sugerencia] = []
    for detector in (lambda: _steam_sueltas(arboles), _sombreadores, lambda: _compilaciones(arboles), lambda: _copias(arboles),
                     _hibernacion, _de_limpieza):
        try:
            lista += detector()
        except Exception:
            logging.warning("Discos: falló un detector de sugerencias.", exc_info=True)
    for s in lista:
        if s.como == A_PAPELERA and not entra_en_papelera(s.rutas[0], s.bytes):
            s.como = PARA_SIEMPRE
            s.motivo += " No entra en la Papelera de ese disco."
    return sorted(lista, key=lambda s: -s.bytes)


# --- Liberar ----------------------------------------------------------------------------------------------

def _borrar_carpeta(ruta: Path) -> None:
    def reintentar(funcion, camino, _error) -> None:
        os.chmod(camino, stat.S_IWRITE)  # los de solo lectura
        funcion(camino)

    if ruta.is_symlink() or ruta.is_junction() or len(ruta.parts) < 2:
        raise OSError(f"«{ruta}» no es una carpeta que se pueda borrar.")
    shutil.rmtree("\\\\?\\" + str(ruta) if os.name == "nt" else ruta, onexc=reintentar)


def _desactivar_hibernacion() -> None:
    r = subprocess.run(["powercfg", "/hibernate", "off"], capture_output=True, text=True, timeout=30, check=False,
                       creationflags=0x08000000 if os.name == "nt" else 0)
    if r.returncode:
        raise OSError("Windows no dejó desactivar la hibernación (hace falta que Jarvis corra como administrador).")


def _liberar_uno(s: Sugerencia, esperado: str) -> int:
    if s.como != esperado:
        raise OSError("cambió desde que lo elegiste; volvé a mirarlo en la vista")
    if s.id == "hibernacion":
        _desactivar_hibernacion()
        return s.bytes
    if s.id == "papelera":
        return jarvis_cleanup.vaciar_papelera()
    if s.id == "temporales":
        return sum(liberado for _clave, liberado, _error in jarvis_cleanup.limpiar(list(_LIMPIEZA)))
    if s.id == "sombreadores":
        return jarvis_cleanup.borrar(s.rutas)
    ruta = s.rutas[0]
    if s.como == A_PAPELERA:
        import jarvis_gestor_archivos

        jarvis_gestor_archivos._a_la_papelera(ruta)
    else:
        _borrar_carpeta(ruta)
    if ruta.exists():
        raise OSError("quedaron archivos en uso")
    return s.bytes


def liberar(pedidos: list[tuple[str, str]], arboles: dict) -> list[tuple[str, str, int, str | None]]:
    """``pedidos``: [(id, cómo)] tal como el usuario los vio. Devuelve [(nombre, cómo, bytes, error)].

    Se vuelve a detectar todo antes: solo se borra lo que sigue siendo una sugerencia y con el mismo destino. La Papelera se
    vacía primero, así lo que va a la Papelera en el mismo pedido se puede recuperar."""
    actuales = {s.id: s for s in sugerencias(arboles)}
    resultado = []
    for clave, como in sorted(pedidos, key=lambda p: p[0] != "papelera"):
        s = actuales.get(clave)
        if s is None:
            resultado.append((clave.split(":", 1)[-1], como, 0, "ya no está o cambió"))
            continue
        try:
            resultado.append((s.nombre, s.como, _liberar_uno(s, como), None))
        except Exception as error:
            logging.warning("Discos: no se pudo liberar una sugerencia (%s): %s", clave.split(":", 1)[0], type(error).__name__)
            resultado.append((s.nombre, s.como, 0, str(error)))
    logging.info("Discos: %d de %d liberadas, %s.", sum(r[3] is None for r in resultado), len(resultado),
                 texto_gb(sum(r[2] for r in resultado)))
    return resultado


def describir(resultado: list[tuple[str, str, int, str | None]]) -> str:
    listo = sum(b for _n, como, b, error in resultado if error is None and como != A_PAPELERA)
    papelera = sum(b for _n, como, b, error in resultado if error is None and como == A_PAPELERA)
    partes = []
    if listo:
        partes.append(f"Liberé **{texto_gb(listo)}**.")
    if papelera:
        partes.append(f"Mandé **{texto_gb(papelera)}** a la Papelera: el lugar se libera al vaciarla.")
    errores = [f"- {n}: no se pudo ({error})" for n, _c, _b, error in resultado if error]
    return "\n".join([" ".join(partes) or "No borré nada.", *errores])


# --- Por voz ----------------------------------------------------------------------------------------------

def _plano(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto.casefold())
    return " ".join(re.sub(r"[^\w\s]", " ", "".join(c for c in texto if not unicodedata.combining(c))).split())


_UNIDAD = r"(?:\s+(?:en|de|del)\s+(?:(?:el|mi|la)\s+)?(?:disco\s+|unidad\s+)?(?P<disco>[a-z]|disco|discos|pc|compu|computadora)" \
          r"|\s+(?:en|de)\s+(?:los|mis)\s+(?P<todos>discos))?"
_QUE_OCUPA = re.compile(
    r"^(?:(?:hey|oye)\s+)?(?:jarvis\s+)?(?:decime\s+|mostrame\s+|fijate\s+)?(?:que|quien)\s+(?:es\s+lo\s+que\s+)?(?:mas\s+)?"
    r"(?:me\s+)?(?:esta\s+)?(?:ocupa|ocupando|llena|llenando)(?:\s+(?:mas|tanto|todo\s+el|el))?(?:\s+(?:espacio|lugar))?" + _UNIDAD + "$")
_QUE_BORRAR = re.compile(r"^(?:jarvis\s+)?que\s+(?:puedo|podria|se\s+puede|conviene|me\s+conviene)\s+(?:borrar|eliminar|limpiar)"
                         r"(?:\s+para\s+(?:liberar|hacer)\s+(?:espacio|lugar))?" + _UNIDAD + "$")


def detectar(texto: str) -> tuple[str, dict[str, object]] | None:
    """«¿Qué ocupa espacio en el disco D?», «¿qué puedo borrar?»."""
    consulta = re.sub(r"\b(llena|llenando) (?:el |mi )?disco\b", r"\1 espacio en el disco", _plano(texto or ""))
    for patron, borrar in ((_QUE_OCUPA, False), (_QUE_BORRAR, True)):
        m = patron.match(consulta)
        if m is None:
            continue
        disco = m.group("disco")
        if not borrar and not disco and not m.group("todos") and not re.search(r"\b(?:espacio|lugar)\b", consulta):
            return None  # «¿qué ocupa?» suelto: no se sabe de qué habla
        argumentos: dict[str, object] = {"cleanup": True} if borrar else {}
        if disco and len(disco) == 1:
            argumentos["disk"] = disco.upper()
        return "disk_space_report", argumentos
    return None


def informe(arboles: dict, disk: str | None, cleanup: bool, *, lista_discos: list[dict] | None = None,
            revisar: list[Sugerencia] | None = None) -> str:
    """La respuesta hablada: lo que más ocupa (en uno o en todos) y cuánto hay para revisar."""
    datos = lista_discos if lista_discos is not None else discos()
    if disk:
        unidad = disk.strip().rstrip(":\\").upper() + ":"
        datos = [d for d in datos if d["unidad"] == unidad]
        if not datos:
            return f"No encuentro el disco {unidad}"
    revisar = [s for s in revisar or [] if not disk or s.unidad == datos[0]["unidad"]]
    if cleanup:
        if not revisar:
            return "No encontré nada grande que convenga borrar."
        return (f"Para revisar hay {texto_gb(sum(s.bytes for s in revisar))}: "
                + ", ".join(f"{s.nombre} ({texto_gb(s.bytes)})" for s in revisar[:5]) + ". Está en Discos, sin marcar.")
    partes = []
    for d in datos:
        arbol = arboles.get(d["unidad"])
        if arbol is None:
            continue
        mayores = [f for f in filas(arbol, []) if not f.get("otros")][:3]
        # Una sola carpeta que se lleva casi todo dice poco: se cuenta lo de adentro.
        if len(datos) == 1 and mayores and mayores[0]["entra"] and mayores[0]["bytes"] > arbol["b"] * 0.5:
            mayores = [f for f in filas(arbol, mayores[0]["partes"]) if not f.get("otros")][:3] + mayores[1:2]
            mayores.sort(key=lambda f: -f["bytes"])
        partes.append(f"En {d['unidad']} quedan {texto_gb(d['libre'])}. Lo que más ocupa: "
                      + ", ".join(f"{f['nombre']} ({texto_gb(f['bytes'])})" for f in mayores) + ".")
    if revisar:
        partes.append(f"Para revisar hay {texto_gb(sum(s.bytes for s in revisar))}; decí «ve a discos» y elegís qué borrar.")
    return "\n".join(partes) or "Todavía no medí ese disco."


if __name__ == "__main__" and ARGUMENTO in sys.argv:
    sys.exit(proceso(sys.argv))
