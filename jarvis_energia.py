"""AURA → Energía (2026-12-22, pedido del usuario): cuánto consume cada aparato de la casa, ahora, hoy y en el mes.

Sin Tkinter. Los enchufes ya se miden cada minuto (``jarvis_consumo.Registrador``). ``Registrador`` de este módulo anota,
también cada minuto y en la misma tabla, lo que se sabe de los demás:

- **PC**: la potencia real de la CPU y de la GPU (``jarvis_hardware``: «Package» de cada una; la de la CPU necesita PawnIO, y
  Jarvis lo tiene porque corre elevado), más el resto del equipo (placa, memoria, discos, ventiladores) estimado y la
  pérdida de la fuente. Sin el dato de la CPU o de la GPU se estima por su carga.
- **Monitores**: los activos en Windows (``jarvis_displays``), menos la tele, con la potencia de cada modelo; si Windows
  apaga la pantalla por inactividad, cero.
- **Tele**: prendida o apagada (``jarvis_tv``), con la potencia de la tele.
- **Focos**: la lectura de cada minuto de la insignia de AURA (``_luces_ultimos``): apagado gasta el reposo; prendido,
  según el brillo. Las luces de los ventiladores son parte de la PC.

Las potencias estimadas están en ``APP_DIR/energia.json`` (``POTENCIAS``; se cambian en ⚙ de la vista). ``resumen`` arma lo que
pintan la vista y el celular: ahora, hoy, el mes y los kWh por hora (hoy) y por día (7 y 30 días).
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

APARATO_PC, APARATO_MONITORES, APARATO_TELE = "pc", "monitores", "tele"
PREFIJO_FOCO = "foco:"
MEDIDO, ESTIMADO, MIXTO = "medido", "estimado", "medido + estimado"
INTERVALO = 60.0

POTENCIAS: dict[str, object] = {
    "tele": 110.0,  # W prendida: una tele LED de 55"
    "foco": 9.0,  # W de un foco al 100 %
    "foco_reposo": 0.5,  # W de un foco apagado (sigue conectado al Wi-Fi)
    "pc_resto": 40.0,  # W de placa, memoria, discos, ventiladores y luces
    "fuente": 0.88,  # eficiencia de la fuente de la PC
    "cpu_reposo": 20.0, "cpu_maximo": 90.0,  # para estimar la CPU por su carga si no hay sensor
    "gpu_reposo": 20.0, "gpu_maximo": 300.0,
    "monitor": 25.0,  # W de un monitor sin potencia propia
    "pc_apagada": 3.0, "monitor_reposo": 0.5,  # W con la PC apagada (la fuente sigue enchufada) y de cada monitor en reposo
    "monitores": {},  # {"nombre del monitor (EDID)": W}
    # La boleta (2026-12-22): lo que suma cada kWh de más, con impuestos y tasas (cargo de energía × lo que agregan
    # IVA, alumbrado público y demás en esa boleta). 0 = todavía no se cargó. El cargo fijo por disponibilidad de red se
    # paga igual: no va por aparato.
    "precio_kwh": 0.0,
    "boleta": "",  # de dónde salió el precio, para mostrarlo
}


def ruta() -> Path:
    import jarvis_core

    return jarvis_core.APP_DIR / "energia.json"


def cargar_potencias(archivo: Path | None = None) -> dict:
    datos = {**POTENCIAS, "monitores": dict(POTENCIAS["monitores"])}  # type: ignore[arg-type]
    try:
        guardadas = json.loads((archivo or ruta()).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return datos
    except (OSError, ValueError):
        logging.warning("No se pudo leer energia.json: uso las potencias de fábrica.")
        return datos
    for clave, valor in (guardadas if isinstance(guardadas, dict) else {}).items():
        if clave == "monitores" and isinstance(valor, dict):
            datos["monitores"].update({str(k): float(v) for k, v in valor.items() if isinstance(v, (int, float))})
        elif clave == "boleta" and isinstance(valor, str):
            datos[clave] = valor[:120]
        elif clave in POTENCIAS and isinstance(valor, (int, float)) and not isinstance(valor, bool):
            datos[clave] = float(valor)
    return datos


def precio_desde_boleta(cargo_kwh: float, total: float, sin_impuestos: float) -> float:
    """El kWh con impuestos: el cargo de energía ($/kWh) × lo que agregan los impuestos y tasas en esa boleta
    (total ÷ suma de los conceptos antes de impuestos)."""
    return round(cargo_kwh * total / sin_impuestos, 2)


def pesos(kwh: float, precio_kwh: float) -> float | None:
    return round(kwh * precio_kwh, 2) if precio_kwh > 0 else None


def plata(valor: float | None) -> str:
    """«$ 12.345» (sin centavos, con punto de miles)."""
    import math

    return "—" if valor is None else "$ " + f"{math.floor(valor + 0.5):,}".replace(",", ".")  # 2.942,5 → 2.943


def guardar_potencias(datos: dict, archivo: Path | None = None) -> None:
    destino = archivo or ruta()
    temporal = destino.with_suffix(".tmp")
    temporal.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    temporal.replace(destino)


# --- Cuánto consume cada uno ---------------------------------------------------------------------------------
def promedio_pc(historial, ahora: float, ventana: float = INTERVALO) -> dict[str, float | None]:
    """De ``VigilanteSalud.historial`` ((momento, Temperaturas, RAM)): potencia y carga promedio del último minuto."""
    recientes = [t for momento, t, _ram in historial if ahora - momento <= ventana]

    def media(campo: str) -> float | None:
        valores = [getattr(t, campo) for t in recientes if getattr(t, campo, None) is not None]
        return sum(valores) / len(valores) if valores else None

    return {campo: media(campo) for campo in ("cpu_potencia", "gpu_potencia", "cpu_carga", "gpu_carga")}


def potencia_pc(promedio: dict, potencias: dict) -> tuple[float, str]:
    """(vatios en el enchufe, MEDIDO/MIXTO/ESTIMADO). Lo medido es la CPU y la GPU; el resto siempre se estima."""
    def parte(nombre: str) -> tuple[float, bool]:
        real = promedio.get(f"{nombre}_potencia")
        if real is not None and real > 0:
            return float(real), True
        carga = max(0.0, min(100.0, float(promedio.get(f"{nombre}_carga") or 0.0)))
        reposo, maximo = float(potencias[f"{nombre}_reposo"]), float(potencias[f"{nombre}_maximo"])
        return reposo + (maximo - reposo) * carga / 100, False

    (cpu, cpu_real), (gpu, gpu_real) = parte("cpu"), parte("gpu")
    total = (cpu + gpu + float(potencias["pc_resto"])) / max(0.5, float(potencias["fuente"]))
    return round(total, 1), MIXTO if cpu_real or gpu_real else ESTIMADO


def es_tele(nombre: str) -> bool:
    """«Smart TV Pro»: la tele conectada como monitor va aparte."""
    import re

    return re.search(r"\btv\b", nombre, re.IGNORECASE) is not None


def potencia_monitores(pantallas: list[tuple[str, bool]], potencias: dict, *, pantalla_apagada: bool = False) -> float:
    """``pantallas``: (nombre, activa). La tele va aparte."""
    if pantalla_apagada:
        return 0.0
    propias: dict = potencias.get("monitores") or {}
    return round(sum(float(propias.get(nombre, potencias["monitor"])) for nombre, activa in pantallas
                     if activa and not es_tele(nombre)), 1)


def potencia_tele(encendida: bool | None, potencias: dict) -> float | None:
    return None if encendida is None else (float(potencias["tele"]) if encendida else 0.0)


def potencia_foco(estado: dict | None, potencias: dict) -> float:
    """Un foco que no contesta está cortado de la llave: no gasta."""
    if not estado:
        return 0.0
    if not estado.get("encendida"):
        return float(potencias["foco_reposo"])
    brillo = max(0.0, min(100.0, float(estado.get("brillo") or 0)))
    return round(float(potencias["foco"]) * (0.12 + 0.88 * brillo / 100), 2)


def apagado_de_pantalla() -> float | None:
    """Segundos de inactividad tras los que Windows apaga la pantalla (enchufado); 0 = nunca; None si no se sabe."""
    import re
    import subprocess

    try:
        salida = subprocess.run(["powercfg", "/q", "SCHEME_CURRENT", "SUB_VIDEO", "VIDEOIDLE"], capture_output=True,
                                text=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    valores = re.findall(r"0x([0-9a-fA-F]{8})\s*$", salida, re.MULTILINE)
    return float(int(valores[-2], 16)) if len(valores) >= 2 else None  # el de corriente alterna va antes del de batería


# --- El registro de cada minuto ------------------------------------------------------------------------------
class Registrador:
    """Cada minuto anota PC, monitores, tele y focos en ``Consumo``. Cada lectura llega de una función, para probarlo
    sin hardware: ``historial_pc()`` (el de ``VigilanteSalud``), ``pantallas()`` ([(nombre, activa)]),
    ``inactivo()`` (segundos sin tocar teclado ni mouse), ``tele()`` (True/False/None) y ``focos()`` ([{id, estado,
    error}] de hace menos de 3 minutos, o None)."""

    def __init__(self, consumo, *, historial_pc: Callable[[], object], pantallas: Callable[[], list[tuple[str, bool]]],
                 tele: Callable[[], bool | None], focos: Callable[[], list[dict] | None],
                 inactivo: Callable[[], float | None] = lambda: None, apagado: Callable[[], float | None] = apagado_de_pantalla,
                 potencias: Callable[[], dict] = cargar_potencias, reloj: Callable[[], float] = time.time,
                 monotono: Callable[[], float] = time.monotonic) -> None:
        self.consumo = consumo
        self._historial, self._pantallas, self._tele, self._focos = historial_pc, pantallas, tele, focos
        self._inactivo, self._apagado, self._potencias, self._reloj = inactivo, apagado, potencias, reloj
        self._monotono = monotono  # el reloj del historial de ``VigilanteSalud`` (2026-12-22: con la hora, siempre vacío)
        self._apaga_tras: float | None = None
        self.tipo_pc = ESTIMADO
        self._detener = threading.Event()

    def iniciar(self) -> None:
        threading.Thread(target=self._bucle, name="JarvisEnergia", daemon=True).start()

    def detener(self) -> None:
        self._detener.set()

    def registrar(self) -> dict[str, float]:
        """Una vuelta: devuelve lo que anotó ({aparato: vatios})."""
        potencias, ahora, anotado = self._potencias(), self._reloj(), {}

        def anotar(aparato: str, leer: Callable[[], float | None]) -> None:
            try:
                vatios = leer()
            except Exception:
                logging.debug("Energía: no se pudo leer «%s».", aparato, exc_info=True)
                return
            if vatios is not None:
                self.consumo.guardar(aparato, vatios, ahora, encendido=vatios > 0)
                anotado[aparato] = vatios

        def pc() -> float:
            vatios, self.tipo_pc = potencia_pc(promedio_pc(self._historial() or (), self._monotono()), potencias)
            return vatios

        def monitores() -> float:
            if self._apaga_tras is None:
                self._apaga_tras = self._apagado() or 0.0
            inactivo = self._inactivo()
            apagada = bool(self._apaga_tras) and inactivo is not None and inactivo >= self._apaga_tras
            return potencia_monitores(self._pantallas(), potencias, pantalla_apagada=apagada)

        anotar(APARATO_PC, pc)
        anotar(APARATO_MONITORES, monitores)
        anotar(APARATO_TELE, lambda: potencia_tele(self._tele(), potencias))
        for foco in self._focos() or []:
            anotar(PREFIJO_FOCO + str(foco["id"]), lambda f=foco: potencia_foco(None if f.get("error") else f.get("estado"), potencias))
        return anotado

    def _bucle(self) -> None:
        espera = 15.0  # la primera, cuando ya hay un rato de lecturas de los sensores
        while not self._detener.wait(espera):
            inicio = time.monotonic()
            try:
                self.registrar()
            except Exception:
                logging.debug("No se pudo anotar el consumo de los aparatos.", exc_info=True)
            espera = max(1.0, INTERVALO - (time.monotonic() - inicio))


# --- Lo que pintan la vista y el celular ---------------------------------------------------------------------
def resumen(consumo, aparatos: list[dict], ahora: float | None = None, precio_kwh: float = 0.0, boleta: str = "") -> dict:
    """``aparatos``: [{id, nombre, tipo}] en el orden de la lista. Devuelve los mismos con «ahora» (W o None), «hoy» y
    «mes» (kWh), más «horas» (24 kWh de hoy), «dias7» y «dias30» (kWh por día, el último es hoy) de cada uno."""
    ahora = time.time() if ahora is None else ahora
    hoy = dt.date.fromtimestamp(ahora)
    medianoche = time.mktime(hoy.timetuple())
    dias30 = [(hoy - dt.timedelta(days=n)).isoformat() for n in range(29, -1, -1)]
    primero_mes = hoy.replace(day=1).isoformat()
    ultimos = consumo.ultimos()
    horas = consumo.kwh_por_hora(medianoche)
    por_dia = consumo.kwh_por_dia(min(dias30[0], primero_mes))
    lista = []
    for aparato in aparatos:
        suyo = por_dia.get(aparato["id"], {})
        serie = [round(suyo.get(dia, 0.0), 4) for dia in dias30]
        lista.append({**aparato, "ahora": ultimos.get(aparato["id"]), "hoy": round(suyo.get(hoy.isoformat(), 0.0), 4),
                      "mes": round(sum(k for dia, k in suyo.items() if dia >= primero_mes), 4),
                      "horas": [round(k, 4) for k in horas.get(aparato["id"], [0.0] * 24)], "dias7": serie[-7:], "dias30": serie})
    return {"aparatos": lista, "ahora": round(sum(a["ahora"] or 0 for a in lista), 1), "hoy": round(sum(a["hoy"] for a in lista), 3),
            "mes": round(sum(a["mes"] for a in lista), 3), "dia_del_mes": hoy.day, "dias": dias30,
            "precio_kwh": precio_kwh, "boleta": boleta}


def kwh(valor: float) -> str:
    """«2,35 kWh», «18,4 kWh», «312 kWh»."""
    decimales = 2 if valor < 10 else 1 if valor < 100 else 0
    return f"{valor:.{decimales}f} kWh".replace(".", ",")


def vatios(valor: float | None) -> str:
    if valor is None:
        return "—"
    return f"{valor:.0f} W" if valor >= 10 else f"{valor:.1f} W".replace(".0 W", " W").replace(".", ",")
