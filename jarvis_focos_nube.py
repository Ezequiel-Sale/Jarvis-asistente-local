"""Buscar focos nuevos con la nube de Tuya (AURA, 2026-12-15): el usuario los agrega solo, desde AURA → Luces.

Sin Tkinter. Cada foco necesita su clave local y esa clave solo la da la nube de Tuya. El usuario pega una vez
el Access ID y el Access Secret de su proyecto de platform.tuya.com (vinculado a la app Smart Life) y Jarvis los
guarda en ``tuya_nube.json`` junto a Jarvis, fuera de git; el secreto va cifrado con DPAPI de Windows (solo
este usuario de esta PC lo puede leer). «Buscar focos nuevos» pide la lista de aparatos a la nube
(``tinytuya.Cloud.getdevices``), busca sus IP en la red (``tinytuya.deviceScan``) y suma las luces a
``focos.json`` con ``jarvis_focos.combinar``; a los ya conocidos les renueva la clave, que cambia si el foco se
vuelve a configurar en la app.
"""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes
import json
import logging
from pathlib import Path

import jarvis_core
import jarvis_enchufes
import jarvis_focos
from jarvis_tuya_avisos import AVISOS

# Centros de datos de Tuya (el de la cuenta de la app; Argentina y Brasil: «us», Western America).
REGIONES = {"us": "América (oeste)", "us-e": "América (este)", "eu": "Europa central", "eu-w": "Europa (oeste)",
            "in": "India", "sg": "Singapur", "cn": "China"}


class NubeNoConfigurada(RuntimeError):
    pass


def ruta() -> Path:
    return Path(jarvis_core.APP_DIR) / "tuya_nube.json"


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(datos: bytes, cifrar: bool) -> bytes:
    entrada = _Blob(len(datos), ctypes.cast(ctypes.create_string_buffer(datos, len(datos)), ctypes.POINTER(ctypes.c_char)))
    salida = _Blob()
    crypt32 = ctypes.windll.crypt32
    funcion = crypt32.CryptProtectData if cifrar else crypt32.CryptUnprotectData
    if not funcion(ctypes.byref(entrada), None, None, None, None, 0, ctypes.byref(salida)):
        raise OSError("Windows no pudo " + ("cifrar" if cifrar else "descifrar") + " la clave de Tuya.")
    try:
        return ctypes.string_at(salida.pbData, salida.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(salida.pbData)


def guardar_credenciales(access_id: str, secreto: str, region: str, archivo: Path | None = None) -> None:
    access_id, secreto = access_id.strip(), secreto.strip()
    if len(access_id) < 10 or len(secreto) < 10:
        raise ValueError("El Access ID y el Access Secret de Tuya parecen incompletos.")
    if region not in REGIONES:
        raise ValueError("Región de Tuya desconocida.")
    datos = {"access_id": access_id, "secreto": base64.b64encode(_dpapi(secreto.encode(), True)).decode(),
             "region": region}
    archivo = archivo or ruta()
    temporal = archivo.with_suffix(".tmp")
    temporal.write_text(json.dumps(datos, indent=2), encoding="utf-8")
    temporal.replace(archivo)


def credenciales(archivo: Path | None = None) -> dict | None:
    """{"access_id", "secreto", "region"} o None si no están guardadas (o no se pueden leer)."""
    try:
        datos = json.loads((archivo or ruta()).read_text(encoding="utf-8"))
        return {"access_id": datos["access_id"], "region": datos.get("region") or "us",
                "secreto": _dpapi(base64.b64decode(datos["secreto"]), False).decode()}
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError):
        logging.warning("No se pudo leer la cuenta de Tuya guardada.", exc_info=True)
        return None


def configurada(archivo: Path | None = None) -> bool:
    return (archivo or ruta()).exists()


def olvidar(archivo: Path | None = None) -> None:
    (archivo or ruta()).unlink(missing_ok=True)


def _aparatos_de_la_nube(datos: dict) -> list[dict]:
    import tinytuya

    nube = tinytuya.Cloud(apiRegion=datos["region"], apiKey=datos["access_id"], apiSecret=datos["secreto"])
    if getattr(nube, "error", None):
        raise RuntimeError("Tuya rechazó la cuenta: revisá el Access ID, el Secret y la región.")
    aparatos = nube.getdevices(verbose=False, include_map=True)  # el mapa de DP: lo usan los enchufes
    if isinstance(aparatos, dict):
        raise RuntimeError("Tuya no devolvió los aparatos: " + str(aparatos.get("Payload") or aparatos.get("Error")
                                                                  or "respuesta inesperada") + ".")
    return list(aparatos or [])


def _en_la_red() -> dict[str, dict]:
    import tinytuya

    try:
        with jarvis_focos.ESCANEO, AVISOS.en_pausa():  # una búsqueda a la vez: comparten los puertos UDP de Tuya
            vistos = tinytuya.deviceScan(verbose=False, maxretry=18)
        return {info.get("gwId") or info.get("id"): {"ip": ip, "version": info.get("version")}
                for ip, info in vistos.items()}
    except Exception:
        logging.warning("No se pudo buscar los focos en la red.", exc_info=True)
        return {}


def buscar_nuevos(*, archivo_focos: Path | None = None, archivo_nube: Path | None = None,
                  archivo_enchufes: Path | None = None) -> str:
    """Suma a Jarvis las luces y los enchufes de la cuenta de Tuya, y las luces de los ventiladores si la placa madre las
    maneja. Devuelve el texto para el usuario."""
    placa = jarvis_focos.sumar_placa(archivo_focos)
    datos = credenciales(archivo_nube)
    if datos is None:
        if placa is not None:
            return f"Agregué «{placa.nombre}»."
        raise NubeNoConfigurada("Primero cargá el Access ID y el Secret de Tuya (botón «Cuenta de Tuya»).")
    aparatos = _aparatos_de_la_nube(datos)
    red = _en_la_red()
    for aparato in aparatos:
        visto = red.get(aparato.get("id"))
        if visto:
            aparato["ip"] = visto["ip"]
            aparato["version"] = visto.get("version") or aparato.get("version")
    nuevos, actualizados = jarvis_focos.combinar(aparatos, archivo_focos)
    enchufes_nuevos, enchufes_actualizados = jarvis_enchufes.combinar(aparatos, archivo_enchufes)  # 2026-12-16
    nuevos, actualizados = nuevos + enchufes_nuevos, actualizados + enchufes_actualizados
    luces = [a for a in aparatos if a.get("category") in jarvis_focos.CATEGORIAS_LUZ]
    enchufes = [a for a in aparatos if a.get("category") in jarvis_enchufes.CATEGORIAS_ENCHUFE]
    logging.info("Tuya: %d aparatos, %d luces, %d enchufes, %d nuevos, %d actualizados.", len(aparatos), len(luces),
                 len(enchufes), len(nuevos), len(actualizados))
    if nuevos or placa is not None:
        texto = "Agregué " + ", ".join(f"«{f.nombre}»" for f in [*nuevos, *([placa] if placa else [])]) + "."
        sin_ip = [f.nombre for f in nuevos if not f.ip]
        if sin_ip:
            texto += " No encontré en la red a " + ", ".join(sin_ip) + ": revisá que esté prendido."
        return texto
    if actualizados:
        return "No hay aparatos nuevos; actualicé los datos de " + ", ".join(f"«{f.nombre}»" for f in actualizados) + "."
    if not luces and not enchufes:
        return "Tu cuenta de Tuya no tiene luces ni enchufes. Agregalos primero en la app Smart Life."
    return "No hay aparatos nuevos: ya tengo todos los de tu cuenta."
