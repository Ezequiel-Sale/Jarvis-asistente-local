"""Que un corte de luz o una pantalla azul no se lleve la memoria de Jarvis [2026-12-20].

La base (rutinas, recuerdos, conversaciones) era una sola copia. Ahora: una copia por día en ``respaldos/`` (con la
API de SQLite, que sirve con la base en uso), y al arrancar, si la base está dañada, se aparta y se vuelve a la última
copia sana. ``escribir_seguro`` es para los archivos chicos de configuración: o queda el nuevo entero o el viejo.
"""

from __future__ import annotations

import logging
import os
import shutil
import sqlite3
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

CARPETA = "respaldos"
CONSERVAR = 7


def escribir_seguro(ruta: Path, texto: str, encoding: str = "utf-8") -> None:
    """Escribe en un archivo aparte, lo baja al disco y recién entonces reemplaza al anterior."""
    ruta = Path(ruta)
    temporal = ruta.with_name(ruta.name + ".tmp")
    with temporal.open("w", encoding=encoding) as archivo:
        archivo.write(texto)
        archivo.flush()
        os.fsync(archivo.fileno())
    os.replace(temporal, ruta)


def sana(ruta: Path) -> bool:
    try:
        with closing(sqlite3.connect(f"{Path(ruta).resolve().as_uri()}?mode=ro", uri=True, timeout=10)) as conexion:
            return conexion.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok"
    except sqlite3.OperationalError:
        return True  # ocupada o sin permiso: no es que esté dañada
    except sqlite3.DatabaseError:
        return False


def _copias(carpeta: Path, nombre: str) -> list[Path]:
    return sorted(carpeta.glob(f"{nombre}-????-??-??.db"), reverse=True) if carpeta.is_dir() else []


def respaldar(ruta: Path, *, hoy: date | None = None, conservar: int = CONSERVAR) -> Path | None:
    """La copia de hoy (None si ya estaba, si no hay base o si la base está dañada: nunca pisa copias sanas con eso)."""
    ruta = Path(ruta)
    carpeta = ruta.parent / CARPETA
    destino = carpeta / f"{ruta.stem}-{hoy or date.today():%Y-%m-%d}.db"
    if destino.exists() or not ruta.is_file() or not sana(ruta):
        return None
    carpeta.mkdir(exist_ok=True)
    temporal = destino.with_suffix(".tmp")
    temporal.unlink(missing_ok=True)
    with closing(sqlite3.connect(ruta, timeout=30)) as origen, closing(sqlite3.connect(temporal)) as copia:
        origen.backup(copia)
    os.replace(temporal, destino)
    for vieja in _copias(carpeta, ruta.stem)[conservar:]:
        vieja.unlink(missing_ok=True)
    logging.info("Respaldo de la memoria de Jarvis: %s.", destino.name)
    return destino


def recuperar(ruta: Path) -> Path | None:
    """Si la base está dañada, la aparta y deja la última copia sana. Devuelve qué copia usó (None: estaba bien)."""
    ruta = Path(ruta)
    if not ruta.is_file() or sana(ruta):
        return None
    marca = f"{datetime.now():%Y%m%d-%H%M%S}"
    elegida = next((c for c in _copias(ruta.parent / CARPETA, ruta.stem) if sana(c)), None)
    for extra in ("", "-wal", "-shm", "-journal"):  # los auxiliares son de la base dañada: no se mezclan con la copia
        archivo = ruta.with_name(ruta.name + extra)
        if archivo.exists():
            archivo.replace(ruta.with_name(f"{ruta.stem}-danada-{marca}.db{extra}"))
    if elegida is None:
        logging.error("La memoria de Jarvis estaba dañada y no hay respaldo: empieza vacía. Aparté la anterior.")
        return None
    shutil.copy2(elegida, ruta)
    logging.error("La memoria de Jarvis estaba dañada: volví a la copia %s y aparté la dañada.", elegida.name)
    return elegida
