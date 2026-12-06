"""NEXUS, historial del equipo (2026-12-06, pedido del usuario): CPU, GPU, RAM y temperaturas de las últimas
horas o días, con gráficos en la sección Sistema y en la pestaña Equipo del celular.

En vez de Prometheus y Grafana (estaban en el docker-compose, apagados), Jarvis guarda un promedio por minuto
de lo que ya lee ``jarvis_hardware.VigilanteSalud`` en su propia base (``metricas.db``, aparte de la memoria
personal) y la recorta a ``DIAS`` días. ``consultar`` la devuelve agrupada en ``puntos`` tramos para dibujar.
"""

from __future__ import annotations

import contextlib
import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger(__name__)

DIAS = 30
INTERVALO = 60.0
CAMPOS = ("cpu_carga", "gpu_carga", "ram", "cpu", "gpu", "gpu_caliente", "vram")
RANGOS = {"1h": 3600, "6h": 6 * 3600, "24h": 24 * 3600, "7d": 7 * 86400, "30d": 30 * 86400}
# Nombres para la app (los mismos que el historial en vivo de /api/status).
CLAVES_APP = {"cpu_carga": "cpuLoad", "gpu_carga": "gpuLoad", "ram": "ram", "cpu": "cpu", "gpu": "gpu",
              "gpu_caliente": "gpuHot", "vram": "gpuMem"}


def ruta_por_defecto() -> Path:
    import jarvis_core

    return jarvis_core.APP_DIR / "metricas.db"


class Historial:
    def __init__(self, ruta: Path | None = None, *, reloj: Callable[[], float] = time.time) -> None:
        self.ruta = ruta or ruta_por_defecto()
        self._reloj = reloj
        self._lock = threading.Lock()
        with self._conexion() as db:
            db.execute("CREATE TABLE IF NOT EXISTS muestras (momento REAL PRIMARY KEY, "
                       + ", ".join(f"{c} REAL" for c in CAMPOS) + ")")

    @contextlib.contextmanager
    def _conexion(self):
        """Confirma y **cierra** al terminar («with sqlite3.connect()» solo confirma: en Windows el archivo
        quedaba tomado)."""
        conexion = sqlite3.connect(self.ruta, timeout=10)
        try:
            with conexion:
                yield conexion
        finally:
            conexion.close()

    def guardar(self, valores: dict[str, float | None], momento: float | None = None) -> None:
        momento = self._reloj() if momento is None else momento
        with self._lock, self._conexion() as db:
            db.execute(f"INSERT OR REPLACE INTO muestras (momento, {', '.join(CAMPOS)}) VALUES "
                       f"(?, {', '.join('?' for _ in CAMPOS)})", (momento, *(valores.get(c) for c in CAMPOS)))

    def recortar(self) -> int:
        limite = self._reloj() - DIAS * 86400
        with self._lock, self._conexion() as db:
            return db.execute("DELETE FROM muestras WHERE momento < ?", (limite,)).rowcount

    def consultar(self, rango: str = "24h", puntos: int = 120) -> list[dict]:
        """Promedio por tramo (y el máximo de las temperaturas, que es lo que importa) del rango pedido."""
        segundos = RANGOS.get(rango, RANGOS["24h"])
        hasta = self._reloj()
        desde = hasta - segundos
        tramo = segundos / max(1, puntos)
        consulta = (f"SELECT CAST((momento - ?) / ? AS INTEGER) AS n, "
                    + ", ".join(f"MAX({c})" if c in ("cpu", "gpu", "gpu_caliente") else f"AVG({c})"
                                for c in CAMPOS)
                    + " FROM muestras WHERE momento >= ? AND momento <= ? GROUP BY n ORDER BY n")
        with self._lock, self._conexion() as db:
            filas = db.execute(consulta, (desde, tramo, desde, hasta)).fetchall()
        return [{"t": round(desde + (n + 0.5) * tramo, 1),
                 **{c: (None if v is None else round(v, 1)) for c, v in zip(CAMPOS, valores)}}
                for n, *valores in filas]


def promedio_del_minuto(historial, ahora: float, ventana: float = INTERVALO) -> dict[str, float | None]:
    """De ``VigilanteSalud.historial`` ((momento, Temperaturas, % de RAM)): el promedio del último minuto."""
    import jarvis_hardware

    recientes = [(t, ram) for momento, t, ram in historial if ahora - momento <= ventana]
    if not recientes:
        return {}

    def media(valores):
        utiles = [v for v in valores if v is not None and v > 0]
        return sum(utiles) / len(utiles) if utiles else None

    return {
        "cpu_carga": media(t.cpu_carga for t, _ in recientes),
        "gpu_carga": media(t.gpu_carga for t, _ in recientes),
        "ram": media(ram for _, ram in recientes),
        "cpu": media(t.cpu for t, _ in recientes),
        "gpu": media(t.gpu for t, _ in recientes),
        "gpu_caliente": media(t.gpu_punto_caliente for t, _ in recientes),
        "vram": media(jarvis_hardware.vram_pct(t) for t, _ in recientes),
    }


class Registrador:
    """Cada minuto guarda el promedio del vigilante de salud; una vez por hora recorta lo viejo."""

    def __init__(self, historial: Historial, vigilante, *, monotono: Callable[[], float] = time.monotonic) -> None:
        self.historial = historial
        self.vigilante = vigilante
        self._monotono = monotono
        self._detener = threading.Event()

    def iniciar(self) -> None:
        threading.Thread(target=self._bucle, name="JarvisMetricas", daemon=True).start()

    def detener(self) -> None:
        self._detener.set()

    def registrar(self) -> bool:
        valores = promedio_del_minuto(list(self.vigilante.historial), self._monotono())
        if not any(v is not None for v in valores.values()):
            return False
        self.historial.guardar(valores)
        return True

    def _bucle(self) -> None:
        vueltas = 0
        while not self._detener.wait(INTERVALO):
            try:
                self.registrar()
                vueltas += 1
                if vueltas % 60 == 1:
                    self.historial.recortar()
            except Exception:
                log.debug("No se pudo guardar el historial del equipo.", exc_info=True)


def para_celular(puntos: list[dict]) -> list[dict]:
    return [{"t": p["t"], **{CLAVES_APP[c]: p[c] for c in CAMPOS}} for p in puntos]
