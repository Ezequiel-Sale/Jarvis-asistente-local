"""El consumo de los enchufes, minuto a minuto (2026-12-21, para el gráfico «Última hora» de AURA → Enchufes y las rutinas
por consumo).

Sin Tkinter. ``Registrador`` lee cada enchufe una vez por minuto (aunque la vista esté cerrada) y guarda sus vatios en la
tabla ``consumo`` de ``metricas.db``, la misma base del historial del equipo; se guardan ``DIAS`` días. Un enchufe que no
contesta deja un hueco (no un cero). Si falla ``FALLAS_PARA_BUSCAR`` veces seguidas se lo busca en la red, porque el router
puede haberle dado otra IP (2026-12-22: el del ventilador quedó 19 minutos sin anotar hasta que se abrió la vista).

``Vigia`` revisa, después de cada lectura, las rutinas de consumo (``jarvis_routines.DISPARADORES_CONSUMO``): «cuando el
cargador termine de cargar», «cuando el ventilador lleve prendido 2 horas». Cada una salta **una vez**, cuando su condición
pasa de no cumplirse a cumplirse; para volver a saltar tiene que dejar de cumplirse. Al arrancar Jarvis solo mira cómo
está: si el cargador ya estaba sin cargar, no avisa.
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
DIAS_TOTALES = 800  # los kWh de cada día (``energia_dia``): para comparar con las boletas, más de dos años
INTERVALO = 60.0
FALLAS_PARA_BUSCAR = 5  # minutos seguidos sin contestar: puede haber cambiado de IP
PAUSA_BUSQUEDA = 1800.0  # s entre dos búsquedas del mismo enchufe (desenchufado, no aparece)
ESPERA_MEDIDOR_S = 1.5  # el medidor refresca cuando se lo pide la primera lectura: el valor llega en la siguiente


def dia_de(momento: float) -> str:
    """«AAAA-MM-DD» local (en Windows ``localtime`` no acepta momentos negativos: los de los relojes de prueba)."""
    try:
        return time.strftime("%Y-%m-%d", time.localtime(momento))
    except (OSError, OverflowError, ValueError):
        return "1970-01-01"


class Consumo:
    def __init__(self, ruta: Path | None = None, *, reloj: Callable[[], float] = time.time) -> None:
        import jarvis_metricas

        self.ruta = ruta or jarvis_metricas.ruta_por_defecto()
        self._reloj = reloj
        self._lock = threading.Lock()
        with self._conexion() as db:
            db.execute("CREATE TABLE IF NOT EXISTS consumo (enchufe TEXT NOT NULL, momento REAL NOT NULL, vatios REAL NOT NULL, "
                       "encendido INTEGER NOT NULL DEFAULT 1, PRIMARY KEY (enchufe, momento))")
            columnas = {fila[1] for fila in db.execute("PRAGMA table_info(consumo)")}
            if "encendido" not in columnas:  # la tabla de la primera versión (2026-12-21) no lo tenía
                db.execute("ALTER TABLE consumo ADD COLUMN encendido INTEGER NOT NULL DEFAULT 1")
            # AURA → Energía (2026-12-22): los kWh de cada aparato por día. Cada lectura vale un minuto. La primera
            # vez se arma con las lecturas que ya había.
            nueva = not db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'energia_dia'").fetchone()
            db.execute("CREATE TABLE IF NOT EXISTS energia_dia (aparato TEXT NOT NULL, dia TEXT NOT NULL, kwh REAL NOT NULL, "
                       "minutos INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (aparato, dia))")
            if nueva:
                db.execute("INSERT INTO energia_dia (aparato, dia, kwh, minutos) SELECT enchufe, "
                           "date(momento, 'unixepoch', 'localtime'), SUM(vatios) / 60000.0, COUNT(*) FROM consumo "
                           "GROUP BY enchufe, date(momento, 'unixepoch', 'localtime')")
            # Los ratos sin lecturas (la PC apagada) que ya se completaron (jarvis_energia_huecos, 2026-12-22).
            db.execute("CREATE TABLE IF NOT EXISTS energia_huecos (aparato TEXT NOT NULL, desde REAL NOT NULL, hasta REAL NOT NULL, "
                       "kwh REAL NOT NULL DEFAULT 0, PRIMARY KEY (aparato, desde))")

    @contextlib.contextmanager
    def _conexion(self):
        conexion = sqlite3.connect(self.ruta, timeout=10)
        try:
            with conexion:
                yield conexion
        finally:
            conexion.close()  # «with sqlite3.connect()» no la cierra: en Windows el archivo quedaba tomado

    def guardar(self, enchufe_id: str, vatios: float, momento: float | None = None, encendido: bool = True) -> None:
        """Una lectura (vale un minuto). ``enchufe_id`` es el id del enchufe o, para AURA → Energía, el de otro
        aparato («pc», «monitores», «tele», «foco:<id>»)."""
        momento = self._reloj() if momento is None else momento
        dia = dia_de(momento)
        with self._lock, self._conexion() as db:
            anterior = db.execute("SELECT vatios FROM consumo WHERE enchufe = ? AND momento = ?", (enchufe_id, momento)).fetchone()
            db.execute("INSERT OR REPLACE INTO consumo (enchufe, momento, vatios, encendido) VALUES (?, ?, ?, ?)",
                       (enchufe_id, momento, float(vatios), int(bool(encendido))))
            # La misma lectura otra vez se corrige, sin sumar otro minuto al día.
            suma, minutos = (float(vatios) - anterior[0], 0) if anterior else (float(vatios), 1)
            db.execute("INSERT INTO energia_dia (aparato, dia, kwh, minutos) VALUES (?, ?, ?, ?) ON CONFLICT (aparato, dia) "
                       "DO UPDATE SET kwh = kwh + excluded.kwh, minutos = minutos + excluded.minutos",
                       (enchufe_id, dia, suma / 60000.0, minutos))

    def huecos(self, aparato: str, desde: float, minimo: float) -> list[tuple[float, float]]:
        """(última lectura antes, primera después) de cada rato de más de ``minimo`` s sin lecturas y sin revisar."""
        with self._lock, self._conexion() as db:
            return db.execute(
                "SELECT antes, momento FROM (SELECT momento, LAG(momento) OVER (ORDER BY momento) AS antes FROM consumo "
                "WHERE enchufe = ? AND momento > ?) WHERE momento - antes > ? AND NOT EXISTS (SELECT 1 FROM energia_huecos h "
                "WHERE h.aparato = ? AND h.desde <= antes AND h.hasta >= momento) ORDER BY momento",
                (aparato, desde, minimo, aparato)).fetchall()

    def completar(self, aparato: str, desde: float, hasta: float, filas: list[tuple[float, float, bool]]) -> float:
        """Guarda los minutos recuperados de un hueco y lo marca como revisado, todo junto. Devuelve los kWh."""
        dias: dict[str, list[float]] = {}
        for momento, vatios, _encendido in filas:
            dias.setdefault(dia_de(momento), []).append(vatios)
        kwh = sum(v for _m, v, _e in filas) / 60000.0
        with self._lock, self._conexion() as db:
            db.executemany("INSERT INTO consumo (enchufe, momento, vatios, encendido) VALUES (?, ?, ?, ?)",
                           [(aparato, m, float(v), int(bool(e))) for m, v, e in filas])
            db.executemany("INSERT INTO energia_dia (aparato, dia, kwh, minutos) VALUES (?, ?, ?, ?) ON CONFLICT (aparato, dia) "
                           "DO UPDATE SET kwh = kwh + excluded.kwh, minutos = minutos + excluded.minutos",
                           [(aparato, dia, sum(v) / 60000.0, len(v)) for dia, v in dias.items()])
            db.execute("INSERT OR REPLACE INTO energia_huecos (aparato, desde, hasta, kwh) VALUES (?, ?, ?, ?)",
                       (aparato, desde, hasta, kwh))
        return kwh

    def lectura_en(self, aparato: str, momento: float) -> tuple[float, bool]:
        """(vatios, encendido) de la última lectura hasta ese momento; (0, False) si no hay."""
        with self._lock, self._conexion() as db:
            fila = db.execute("SELECT vatios, encendido FROM consumo WHERE enchufe = ? AND momento <= ? ORDER BY momento DESC "
                              "LIMIT 1", (aparato, momento)).fetchone()
        return (float(fila[0]), bool(fila[1])) if fila else (0.0, False)

    def ultima_prendida(self, aparato: str, hasta: float, mas_de: float) -> float | None:
        """Los vatios de la última lectura con más de ``mas_de`` W."""
        with self._lock, self._conexion() as db:
            fila = db.execute("SELECT vatios FROM consumo WHERE enchufe = ? AND momento <= ? AND vatios > ? ORDER BY momento DESC "
                              "LIMIT 1", (aparato, hasta, mas_de)).fetchone()
        return float(fila[0]) if fila else None

    def primer_dia(self, aparato: str) -> str | None:
        with self._lock, self._conexion() as db:
            return db.execute("SELECT MIN(dia) FROM energia_dia WHERE aparato = ?", (aparato,)).fetchone()[0]

    def kwh_en_huecos(self, desde_dia: str, aparatos: list[str]) -> float:
        """Lo recuperado de esos aparatos en los huecos que terminaron desde ese día."""
        with self._lock, self._conexion() as db:
            filas = db.execute("SELECT aparato, hasta, kwh FROM energia_huecos").fetchall()
        return sum(k for a, hasta, k in filas if a in aparatos and dia_de(hasta) >= desde_dia)

    def ultimos(self, max_edad: float = 3 * INTERVALO) -> dict[str, float]:
        """Los vatios de la lectura más nueva de cada aparato, si es de hace menos de ``max_edad`` segundos."""
        ahora = self._reloj()
        with self._lock, self._conexion() as db:
            filas = db.execute("SELECT enchufe, vatios, MAX(momento) FROM consumo WHERE momento > ? GROUP BY enchufe",
                               (ahora - max_edad,)).fetchall()
        return {aparato: vatios for aparato, vatios, _m in filas}

    def kwh_por_hora(self, desde: float) -> dict[str, list[float]]:
        """kWh de cada aparato en cada una de las 24 horas desde ``desde`` (la medianoche)."""
        with self._lock, self._conexion() as db:
            filas = db.execute("SELECT enchufe, momento, vatios FROM consumo WHERE momento >= ? AND momento < ?",
                               (desde, desde + 86400)).fetchall()
        horas: dict[str, list[float]] = {}
        for aparato, momento, vatios in filas:
            hora = min(23, int((momento - desde) // 3600))
            horas.setdefault(aparato, [0.0] * 24)[hora] += vatios / 60000.0
        return horas

    def kwh_por_dia(self, desde_dia: str) -> dict[str, dict[str, float]]:
        """{aparato: {«AAAA-MM-DD»: kWh}} desde ese día (incluido)."""
        with self._lock, self._conexion() as db:
            filas = db.execute("SELECT aparato, dia, kwh FROM energia_dia WHERE dia >= ?", (desde_dia,)).fetchall()
        dias: dict[str, dict[str, float]] = {}
        for aparato, dia, kwh in filas:
            dias.setdefault(aparato, {})[dia] = kwh
        return dias

    def ventana(self, enchufe_id: str, minutos: int) -> list[tuple[float, float, bool]]:
        """(momento, vatios, encendido) de los últimos ``minutos``."""
        hasta = self._reloj()
        with self._lock, self._conexion() as db:
            filas = db.execute("SELECT momento, vatios, encendido FROM consumo WHERE enchufe = ? AND momento > ? AND momento <= ? "
                               "ORDER BY momento", (enchufe_id, hasta - minutos * 60 - 30, hasta)).fetchall()
        return [(m, v, bool(e)) for m, v, e in filas]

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
            db.execute("DELETE FROM energia_huecos WHERE hasta < ?", (self._reloj() - DIAS * 86400,))
            db.execute("DELETE FROM energia_dia WHERE dia < ?", (dia_de(self._reloj() - DIAS_TOTALES * 86400),))
            return db.execute("DELETE FROM consumo WHERE momento < ?", (self._reloj() - DIAS * 86400,)).rowcount


def se_cumple(trigger: str, filas: list[tuple[float, float, bool]], vatios: float, minutos: int) -> bool:
    """¿La ventana entera cumple la condición? Tiene que estar cubierta (sin huecos largos) y prendido todo el rato."""
    import jarvis_routines as rutinas

    if not filas or filas[-1][0] - filas[0][0] < (minutos - 1) * 60 - 30 or len(filas) < max(1, round(minutos * 0.8)):
        return False
    if not all(encendido for _m, _v, encendido in filas):
        return False
    if trigger == rutinas.DISPARADOR_CONSUMO_BAJO:
        return all(v < vatios for _m, v, _e in filas)
    if trigger == rutinas.DISPARADOR_CONSUMO_ALTO:
        return all(v > vatios for _m, v, _e in filas)
    return True  # prendido todo ese rato


class Vigia:
    """Las rutinas de consumo. ``al_cumplirse(disparador, detalle)``: publica el evento (``"Cargador|#7"``)."""

    def __init__(self, consumo: Consumo, al_cumplirse: Callable[[str, str], None]) -> None:
        self.consumo, self.al_cumplirse = consumo, al_cumplirse
        self._antes: dict[int, bool] = {}

    def revisar(self) -> list[int]:
        """Devuelve las rutinas que saltaron."""
        import jarvis_core as core
        import jarvis_routines as rutinas

        marcas = ",".join("?" for _ in rutinas.DISPARADORES_CONSUMO)
        with core.conexion_db() as db:
            filas = db.execute(f"SELECT id, disparador, frases FROM rutinas WHERE activa = 1 AND disparador IN ({marcas})",
                               tuple(rutinas.DISPARADORES_CONSUMO)).fetchall()
        enchufes = jarvis_enchufes.cargar()
        saltaron, vistas = [], set()
        for rutina_id, trigger, frases in filas:
            vistas.add(rutina_id)
            try:
                condicion = rutinas.condicion_consumo(rutinas._leer_frases(frases)[0], trigger)
                enchufe = jarvis_enchufes.elegir(condicion.enchufe, enchufes)[0]
            except (IndexError, ValueError, RuntimeError):
                continue  # el enchufe ya no está o la condición no se entiende: no hay nada que mirar
            ahora = se_cumple(trigger, self.consumo.ventana(enchufe.id, condicion.minutos), condicion.vatios, condicion.minutos)
            antes = self._antes.get(rutina_id)
            self._antes[rutina_id] = ahora
            if ahora and antes is False:
                logging.info("Consumo: «%s» cumple «%s»: salta la rutina %s.", enchufe.nombre,
                             rutinas.describir_disparador(trigger, "", (), (rutinas._leer_frases(frases)[0],)), rutina_id)
                self.al_cumplirse(trigger, f"{enchufe.nombre}|#{rutina_id}")
                saltaron.append(rutina_id)
        for vieja in set(self._antes) - vistas:  # la borraron o la apagaron: si vuelve, empieza de cero
            del self._antes[vieja]
        return saltaron


class Registrador:
    def __init__(self, consumo: Consumo, vigia: Vigia | None = None) -> None:
        self.consumo = consumo
        self.vigia = vigia
        self._detener = threading.Event()
        self._fallas: dict[str, int] = {}
        self._buscado: dict[str, float] = {}

    def iniciar(self) -> None:
        threading.Thread(target=self._bucle, name="JarvisConsumo", daemon=True).start()

    def detener(self) -> None:
        self._detener.set()

    def registrar(self) -> int:
        """Lee los enchufes una vez; devuelve cuántos anotó."""
        anotados = 0
        for enchufe in jarvis_enchufes.cargar():
            estado = jarvis_enchufes.estado_rapido(enchufe)
            if estado is None:
                estado = self._buscar(enchufe)
            else:
                self._fallas.pop(enchufe.id, None)
            if estado is not None and estado["encendido"]:
                if self._detener.wait(ESPERA_MEDIDOR_S):
                    break
                estado = jarvis_enchufes.estado_rapido(enchufe)
            if estado is None:  # no contesta: un hueco
                continue
            self.consumo.guardar(enchufe.id, (estado["potencia"] or 0.0) if estado["encendido"] else 0.0,
                                 encendido=estado["encendido"])
            anotados += 1
        return anotados

    def _buscar(self, enchufe) -> dict | None:
        """El enchufe no contestó: después de varias seguidas, se lo busca en la red (guarda la IP nueva)."""
        fallas = self._fallas[enchufe.id] = self._fallas.get(enchufe.id, 0) + 1
        ahora = time.monotonic()
        if fallas < FALLAS_PARA_BUSCAR or ahora - self._buscado.get(enchufe.id, -PAUSA_BUSQUEDA) < PAUSA_BUSQUEDA:
            return None
        self._buscado[enchufe.id] = ahora
        try:
            estado = jarvis_enchufes.estado(enchufe)
        except RuntimeError:
            return None  # desenchufado o sin Wi-Fi
        self._fallas.pop(enchufe.id, None)
        logging.info("Consumo: «%s» volvió a contestar después de buscarlo en la red.", enchufe.nombre)
        return estado

    def _bucle(self) -> None:
        vueltas = 0
        espera = 10.0  # la primera, apenas arranca Jarvis
        while not self._detener.wait(espera):
            inicio = time.monotonic()
            try:
                self.registrar()
                if self.vigia is not None:
                    self.vigia.revisar()
                if vueltas % 60 == 0:
                    self.consumo.recortar()
            except Exception:
                logging.debug("No se pudo anotar el consumo de los enchufes.", exc_info=True)
            vueltas += 1
            espera = max(1.0, INTERVALO - (time.monotonic() - inicio))
