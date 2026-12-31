"""El ícono de verdad de cada programa, para la vista PROGRAMAS (2026-12-31).

Solo lee: el registro de desinstalación de Windows (qué hay instalado, su ícono y su carpeta), los accesos directos del inicio y
el ícono que trae cada ejecutable. Devuelve imágenes PIL, así se puede usar desde un hilo; lo que no tenga ícono queda en ``None``
y la vista muestra su inicial.
"""

from __future__ import annotations

import ctypes
import logging
import os
import re
import struct
import unicodedata
from ctypes import wintypes
from pathlib import Path

LADO = 96  # px: alcanza para la vista en la tele al 300 %
_DESINSTALAR = (("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                ("HKLM", r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                ("HKCU", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"))
# Cómo se llama en el registro de inicio → cómo lo conoce uno.
NOMBRES = {"idman": "Internet Download Manager", "amdnoisesuppression": "AMD Noise Suppression", "securityhealth": "Seguridad de Windows",
           "robloxplayerbeta": "Roblox", "enviar a onenote": "OneNote", "send to onenote": "OneNote"}
_imagenes: dict[str, object] = {}  # ruta → imagen o None


def normal(texto: str) -> str:
    sin = unicodedata.normalize("NFKD", texto.casefold())
    return " ".join(re.sub(r"[^\w\s]|_", " ", "".join(c for c in sin if not unicodedata.combining(c))).split())


def sin_version(nombre: str) -> str:
    """«CrystalDiskInfo 9.9.5» → «CrystalDiskInfo»; «Grok Build (User)» → «Grok Build»."""
    corto = re.sub(r"\s*\((?:user|machine|[^)]*\b(?:x64|x86|64-bit|32-bit)\b[^)]*)\)", "", nombre.strip(), flags=re.IGNORECASE)
    corto = re.sub(r"\s+(?:version\s+|v)?\d+(?:\.\d+)+\S*$", "", corto, flags=re.IGNORECASE)
    return corto.strip(" -") or nombre.strip()


def nombre_de_inicio(nombre: str) -> str:
    """«nefarius_HidHide_Updater» → «HidHide (actualizador)»."""
    if (conocido := NOMBRES.get(nombre.casefold().strip())) is not None:
        return conocido
    partes = [p for p in nombre.split("_") if p]
    if len(partes) < 2:
        return nombre
    actualizador = partes[-1].casefold() in ("updater", "update")
    if actualizador:
        partes.pop()
    if len(partes) > 1 and partes[0].islower():  # el fabricante
        partes.pop(0)
    return " ".join(partes) + (" (actualizador)" if actualizador else "")


# --- De dónde sale -----------------------------------------------------------------------------------------

def instalados() -> list[dict[str, str]]:
    """Lo que Windows tiene anotado como instalado: nombre, ícono y carpeta."""
    import winreg

    raices, salida = {"HKLM": winreg.HKEY_LOCAL_MACHINE, "HKCU": winreg.HKEY_CURRENT_USER}, []
    for raiz, ruta in _DESINSTALAR:
        try:
            clave = winreg.OpenKey(raices[raiz], ruta)
        except OSError:
            continue
        with clave:
            for i in range(winreg.QueryInfoKey(clave)[0]):
                try:
                    with winreg.OpenKey(clave, winreg.EnumKey(clave, i)) as programa:
                        datos = {}
                        for campo, valor in (("nombre", "DisplayName"), ("icono", "DisplayIcon"), ("carpeta", "InstallLocation")):
                            try:
                                datos[campo] = os.path.expandvars(str(winreg.QueryValueEx(programa, valor)[0] or ""))
                            except OSError:
                                datos[campo] = ""
                        if datos["nombre"]:
                            salida.append(datos)
                except OSError:
                    continue
    return salida


def buscar_instalado(nombre: str, lista: list[dict[str, str]], *, exacto: bool = False) -> dict[str, str] | None:
    """El instalado que se llama así: igual sin la versión o, si no se pide ``exacto``, uno que empieza igual."""
    clave = normal(sin_version(nombre))
    if not clave:
        return None
    iguales = [d for d in lista if normal(sin_version(d["nombre"])) == clave]
    if not iguales and not exacto:
        iguales = [d for d in lista if normal(d["nombre"]).startswith(clave + " ") or clave.startswith(normal(sin_version(d["nombre"])) + " ")]
    return min(iguales, key=lambda d: (not d["icono"], len(d["nombre"])), default=None)


def _de_instalado(datos: dict[str, str]):
    """El ícono anotado; si es el del desinstalador (o no hay), el del programa que está en su carpeta."""
    ruta, _coma, indice = datos["icono"].strip().rpartition(",")
    if not ruta or not re.fullmatch(r"\s*-?\d+\s*", indice):
        ruta, indice = datos["icono"], "0"
    ruta = ruta.strip().strip('"')
    if ruta and not re.match(r"(?:unins|uninst|setup)", Path(ruta).name, re.IGNORECASE):
        if (imagen := extraer(ruta, max(0, int(indice)))) is not None:
            return imagen
    carpeta = datos["carpeta"].strip().strip('"') or (str(Path(ruta).parent) if ruta else "")
    clave = normal(sin_version(datos["nombre"]))
    try:
        archivos = sorted(Path(carpeta).iterdir()) if carpeta and Path(carpeta).is_absolute() else []
    except OSError:
        return None
    propios = [a for a in archivos if a.suffix.lower() == ".exe" and normal(a.stem) and (normal(a.stem) in clave or clave in normal(a.stem))]
    for archivo in propios + [a for a in archivos if a.suffix.lower() == ".ico"]:
        if (imagen := extraer(str(archivo))) is not None:
            return imagen
    return None


def _suelto(ruta: str):
    """El .ico que está al lado del programa (el .exe de Ollama no trae ninguno)."""
    try:
        archivos = sorted(Path(ruta).parent.glob("*.ico")) if Path(ruta).is_absolute() else []
    except OSError:
        return None
    return next((imagen for a in archivos if (imagen := extraer(str(a))) is not None), None)


def destino_de_acceso(ruta: str) -> str:
    """A qué apunta un ``.lnk`` («» si no se sabe). Se lee el archivo, sin COM (formato MS-SHLLINK)."""
    try:
        datos = Path(ruta).read_bytes()
        if datos[:4] != b"L\0\0\0":
            return ""
        marcas, lugar = struct.unpack_from("<I", datos, 0x14)[0], 0x4C
        if marcas & 1:
            lugar += 2 + struct.unpack_from("<H", datos, lugar)[0]
        if not marcas & 2:
            return ""
        cabecera, info, base = (struct.unpack_from("<I", datos, lugar + d)[0] for d in (4, 8, 16))
        if not info & 1:
            return ""
        if cabecera >= 0x24:
            inicio = lugar + struct.unpack_from("<I", datos, lugar + 0x1C)[0]
            resto = datos[inicio:]
            return resto[:next((i for i in range(0, len(resto) - 1, 2) if resto[i:i + 2] == b"\0\0"), 0)].decode("utf-16-le", "replace")
        inicio = lugar + base
        return datos[inicio:datos.index(b"\0", inicio)].decode("mbcs", "replace")
    except (OSError, struct.error, ValueError):
        return ""


def ejecutable_de(comando: str) -> str:
    """El programa de un comando del inicio de Windows: «"C:\\x\\y.exe" -silent» → «C:\\x\\y.exe»."""
    comando = os.path.expandvars(comando.strip())
    if comando.lower().endswith(".lnk"):
        return destino_de_acceso(comando)
    encontrado = re.match(r'"([^"]+)"|(.+?\.exe)(?=\s|$)', comando, re.IGNORECASE)
    ruta = (encontrado.group(1) or encontrado.group(2)) if encontrado else comando
    # Discord y otros arrancan con su actualizador (Squirrel): el programa está en la carpeta de la versión.
    if (otro := re.search(r"--processStart\s+\"?([^\"]+?\.exe)", comando, re.IGNORECASE)) is not None:
        try:
            versiones = sorted(Path(ruta).parent.glob(f"app-*/{otro.group(1)}"), key=lambda a: a.stat().st_mtime)
        except OSError:
            versiones = []
        if versiones:
            return str(versiones[-1])
    return ruta


def de_programas(nombres, lista: list[dict[str, str]] | None = None) -> dict[str, object]:
    """{nombre: imagen} de programas instalados."""
    lista = instalados() if lista is None else lista
    salida = {}
    for nombre in nombres:
        try:
            datos = buscar_instalado(nombre, lista)
            salida[nombre] = _de_instalado(datos) if datos is not None else None
        except Exception:
            logging.debug("Sin el ícono de un programa.", exc_info=True)
            salida[nombre] = None
    return salida


def de_inicio(programas) -> dict[str, object]:
    """{nombre: imagen} de ``jarvis_ajustes.Inicio``."""
    salida = {}
    for programa in programas:
        try:
            ruta = ejecutable_de(programa.comando)
            salida[programa.nombre] = extraer(ruta) or _suelto(ruta)
        except Exception:
            logging.debug("Sin el ícono de un programa del inicio.", exc_info=True)
            salida[programa.nombre] = None
    return salida


# --- Sacarlo del archivo ----------------------------------------------------------------------------------

def extraer(ruta: str, indice: int = 0):
    """La imagen (RGBA, ``LADO`` px) del ícono de un .exe, .dll o .ico; ``None`` si no tiene. Se guarda por ruta."""
    clave = f"{ruta.casefold()}|{indice}"
    if clave not in _imagenes:
        _imagenes[clave] = _extraer(ruta, indice) if ruta and os.path.isfile(ruta) else None
    return _imagenes[clave]


class _Bmi(ctypes.Structure):
    _fields_ = [("tamano", wintypes.DWORD), ("ancho", wintypes.LONG), ("alto", wintypes.LONG), ("planos", wintypes.WORD), ("bits", wintypes.WORD),
                ("compresion", wintypes.DWORD), ("imagen", wintypes.DWORD), ("x", wintypes.LONG), ("y", wintypes.LONG),
                ("usados", wintypes.DWORD), ("importantes", wintypes.DWORD)]


def _extraer(ruta: str, indice: int):
    from PIL import Image

    if ruta.lower().endswith(".ico"):
        try:
            with Image.open(ruta) as ico:
                return ico.convert("RGBA").resize((LADO, LADO), Image.LANCZOS)
        except Exception:
            return None
    puntero = ctypes.c_void_p
    user, gdi = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")  # propios: los tipos no se mezclan con los de otros módulos
    user.PrivateExtractIconsW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.POINTER(puntero),
                                          ctypes.POINTER(wintypes.UINT), wintypes.UINT, wintypes.UINT]
    user.PrivateExtractIconsW.restype = wintypes.UINT
    user.DrawIconEx.argtypes = [puntero, ctypes.c_int, ctypes.c_int, puntero, ctypes.c_int, ctypes.c_int, wintypes.UINT, puntero, wintypes.UINT]
    user.DestroyIcon.argtypes = [puntero]
    gdi.CreateCompatibleDC.argtypes, gdi.CreateCompatibleDC.restype = [puntero], puntero
    gdi.CreateDIBSection.argtypes = [puntero, ctypes.POINTER(_Bmi), wintypes.UINT, ctypes.POINTER(puntero), puntero, wintypes.DWORD]
    gdi.CreateDIBSection.restype = puntero
    gdi.SelectObject.argtypes, gdi.SelectObject.restype = [puntero, puntero], puntero
    gdi.DeleteObject.argtypes = gdi.DeleteDC.argtypes = [puntero]
    icono, ident = puntero(), wintypes.UINT()
    cuantos = user.PrivateExtractIconsW(ruta, indice, LADO, LADO, ctypes.byref(icono), ctypes.byref(ident), 1, 0)
    if cuantos in (0, 0xFFFFFFFF) or not icono.value:
        return None
    dc = gdi.CreateCompatibleDC(None)
    bits = puntero()
    mapa = gdi.CreateDIBSection(dc, ctypes.byref(_Bmi(ctypes.sizeof(_Bmi), LADO, -LADO, 1, 32)), 0, ctypes.byref(bits), None, 0)
    previo = gdi.SelectObject(dc, mapa)
    try:
        user.DrawIconEx(dc, 0, 0, icono, LADO, LADO, 0, None, 3)
        imagen = Image.frombuffer("RGBA", (LADO, LADO), ctypes.string_at(bits, LADO * LADO * 4), "raw", "BGRA", 0, 1).copy()
    finally:
        gdi.SelectObject(dc, previo)
        gdi.DeleteObject(mapa)
        gdi.DeleteDC(dc)
        user.DestroyIcon(icono)
    return imagen if imagen.getbbox() is not None else None
