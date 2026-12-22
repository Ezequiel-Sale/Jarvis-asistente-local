"""El consumo de los enchufes, minuto a minuto (2026-12-21, para el gráfico «Última hora» de AURA → Enchufes).

Sin Tkinter. ``Registrador`` lee cada enchufe una vez por minuto (aunque la vista esté cerrada) y guarda sus vatios en la
tabla ``consumo`` de ``metricas.db``, la misma base del historial del equipo; se guardan ``DIAS`` días. Un enchufe que no
contesta deja un hueco (no un cero) y no se lo sale a buscar por la red: eso lo hace la vista o una orden.
"""

from __future__ import annotations

import contextlib
import logging
import math
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path

import jarvis_enchufes

DIAS = 30
INTERVALO = 60.0
ESPERA_MEDIDOR_S = 1.5  # el medidor refresca cuando se lo pide la primera lectura: el valor llega en la siguiente


class Consumo:
    def __init__(self, ruta: Path | None = None, *, reloj: Callable[[], float] = time.time) -> None:
        import jarvis_metricas

        self.ruta = ruta or jarvis_metricas.ruta_por_defecto()
        self._reloj = reloj
        self._lock = threading.Lock()
        with self._conexion() as db:
            db.execute("CREATE TABLE IF NOT EXISTS consumo (enchufe TEXT NOT NULL, momento REAL NOT NULL, vatios REAL NOT NULL, "
                       "PRIMARY KEY (enchufe, momento))")

    @contextlib.contextmanager
    def _conexion(self):
        conexion = sqlite3.connect(self.ruta, timeout=10)
        try:
            with conexion:
                yield conexion
        finally:
            conexion.close()  # «with sqlite3.connect()» no la cierra: en Windows el archivo quedaba tomado

    def guardar(self, enchufe_id: str, vatios: float, momento: float | None = None) -> None:
        with self._lock, self._conexion() as db:
            db.execute("INSERT OR REPLACE INTO consumo VALUES (?, ?, ?)",
                       (enchufe_id, self._reloj() if momento is None else momento, float(vatios)))

    def ultima_hora(self, enchufe_id: str) -> list[float | None]:
        """60 valores, uno por minuto, del más viejo al de ahora; None donde no hubo lectura."""
        hasta = self._reloj()
        desde = hasta - 3600
        with self._lock, self._conexion() as db:
            filas = db.execute("SELECT momento, vatios FROM consumo WHERE enchufe = ? AND momento > ? AND momento <= ? "
                               "ORDER BY momento", (enchufe_id, desde, hasta)).fetchall()
        minutos: list[float | None] = [None] * 60
        for momento, vatios in filas:
            minutos[math.ceil((momento - desde) / 60) - 1] = vatios
        # Las lecturas no caen justo cada 60 s: un minuto suelto sin dato entre dos con dato no es un hueco.
        return [anterior if valor is None and anterior is not None and siguiente is not None else valor
                for anterior, valor, siguiente in zip([None, *minutos], minutos, [*minutos[1:], None])]

    def recortar(self) -> int:
        with self._lock, self._conexion() as db:
            return db.execute("DELETE FROM consumo WHERE momento < ?", (self._reloj() - DIAS * 86400,)).rowcount


class Registrador:
    def __init__(self, consumo: Consumo) -> None:
        self.consumo = consumo
        self._detener = threading.Event()

    def iniciar(self) -> None:
        threading.Thread(target=self._bucle, name="JarvisConsumo", daemon=True).start()

    def detener(self) -> None:
        self._detener.set()

    def registrar(self) -> int:
        """Lee los enchufes una vez; devuelve cuántos anotó."""
        anotados = 0
        for enchufe in jarvis_enchufes.cargar():
            estado = jarvis_enchufes.estado_rapido(enchufe)
            if estado is not None and estado["encendido"]:
                if self._detener.wait(ESPERA_MEDIDOR_S):
                    break
                estado = jarvis_enchufes.estado_rapido(enchufe)
            if estado is None or estado["encendido"] and estado["potencia"] is None:  # no contesta o no tiene medidor
                continue
            self.consumo.guardar(enchufe.id, estado["potencia"] if estado["encendido"] else 0.0)
            anotados += 1
        return anotados

    def _bucle(self) -> None:
        vueltas = 0
        espera = 10.0  # la primera, apenas arranca Jarvis
        while not self._detener.wait(espera):
            inicio = time.monotonic()
            try:
                self.registrar()
                if vueltas % 60 == 0:
                    self.consumo.recortar()
            except Exception:
                logging.debug("No se pudo anotar el consumo de los enchufes.", exc_info=True)
            vueltas += 1
            espera = max(1.0, INTERVALO - (time.monotonic() - inicio))
