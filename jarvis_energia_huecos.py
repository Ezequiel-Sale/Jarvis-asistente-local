"""El consumo mientras la PC estaba apagada (2026-12-22, pedido del usuario).

Sin Tkinter. Jarvis anota una lectura por minuto (``jarvis_consumo``), pero con la PC apagada no anota nada. Al arrancar, y
después cada hora, ``Recuperador`` busca los huecos de los últimos ``DIAS_NUBE`` días de cada aparato y los completa:

- **Enchufes (y la tele, que tiene el suyo) y focos:** con el historial de la nube de Tuya, donde cada aparato informa sus
  cambios aunque la PC esté apagada. Entre un informe y el siguiente vale el último (``minutos_enchufe``, ``minutos_foco``).
  Un enchufe sin conexión más de ``CORTE_LARGO`` queda sin anotar; un foco sin conexión está cortado de la llave: 0 W.
- **PC y monitores:** con los apagados y encendidos que registra Windows (``apagados_de_windows``), lo que gastan en reposo
  (``pc_apagada`` y ``monitor_reposo`` de ``energia.json``). Si la PC estaba prendida y el cerrado era Jarvis, no se inventa.

Cada hueco revisado queda en la tabla ``energia_huecos`` (con los kWh recuperados), para no volver a pedirlo. Si la nube no
contesta no se marca: se prueba de nuevo en la vuelta siguiente.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import threading
import time
from collections.abc import Callable
from datetime import datetime

import jarvis_energia as energia

DIAS_NUBE = 7  # lo que guarda la nube de Tuya, como mucho
HUECO_MINIMO = 180.0  # s sin lecturas para que cuente como hueco
CORTE_LARGO = 900.0  # s
CODIGOS_ENCHUFE = "cur_power,switch_1"
CODIGOS_FOCO = "switch_led,bright_value_v2,work_mode,colour_data_v2"
EN_LINEA, SIN_LINEA = 1, 2  # event_id de Tuya; 7 = informe de un dato

Minuto = tuple[float, float, bool]  # (momento, vatios, encendido)


def minutos_de(desde: float, hasta: float) -> list[float]:
    """Un momento por minuto, sin pisar las lecturas de los bordes."""
    cantidad = max(0, int((hasta - desde - 30) // 60))
    return [desde + 60 * (i + 1) for i in range(cantidad)]


def _ordenados(eventos: list[dict]) -> list[tuple[float, int, str, str]]:
    """De la nube (del más nuevo al más viejo) a [(momento, tipo, código, valor)] en orden."""
    filas = []
    for e in reversed(eventos):
        try:
            filas.append((float(e["event_time"]) / 1000, int(e["event_id"]), str(e.get("code") or ""), str(e.get("value"))))
        except (KeyError, TypeError, ValueError):
            continue
    return sorted(filas, key=lambda f: f[0])


def minutos_enchufe(desde: float, hasta: float, eventos: list[dict], vatios: float, encendido: bool, escala: int = 1) -> list[Minuto]:
    """``vatios`` y ``encendido``: la última lectura antes del hueco."""
    filas, i, sin_linea = _ordenados(eventos), 0, None
    cortes: list[tuple[float, float]] = []
    for momento, tipo, _codigo, _valor in filas:
        if tipo == SIN_LINEA and sin_linea is None:
            sin_linea = momento
        elif tipo != SIN_LINEA and sin_linea is not None:  # volvió (o informó algo: ya está en línea)
            cortes.append((sin_linea, momento))
            sin_linea = None
    if sin_linea is not None:
        cortes.append((sin_linea, hasta))
    cortes = [c for c in cortes if c[1] - c[0] > CORTE_LARGO]
    resultado: list[Minuto] = []
    for minuto in minutos_de(desde, hasta):
        while i < len(filas) and filas[i][0] <= minuto:
            _m, _t, codigo, valor = filas[i]
            i += 1
            if codigo == "switch_1":
                encendido = valor == "true"
            elif codigo == "cur_power":
                try:
                    vatios = float(valor) / 10 ** escala
                except ValueError:
                    pass
        if not any(a <= minuto < b for a, b in cortes):
            resultado.append((minuto, vatios if encendido else 0.0, encendido))
    return resultado


def brillo_de(vatios: float, potencias: dict) -> float:
    """Al revés que ``energia.potencia_foco``: el brillo (0-100) de un foco que gastaba eso."""
    return max(0.0, min(100.0, (vatios / max(0.1, float(potencias["foco"])) - 0.12) / 0.88 * 100))


def minutos_foco(desde: float, hasta: float, eventos: list[dict], vatios: float, potencias: dict,
                 brillo: float = 100.0) -> list[Minuto]:
    """``vatios``: la última lectura antes del hueco. ``brillo``: el que tenía la última vez que se lo vio prendido."""
    encendido = vatios > float(potencias["foco_reposo"])
    en_linea = vatios > 0
    if encendido:
        brillo = brillo_de(vatios, potencias)
    blanco = color = brillo
    modo = "white"
    filas, i = _ordenados(eventos), 0
    resultado: list[Minuto] = []
    for minuto in minutos_de(desde, hasta):
        while i < len(filas) and filas[i][0] <= minuto:
            _m, tipo, codigo, valor = filas[i]
            i += 1
            en_linea = tipo != SIN_LINEA
            try:
                if codigo == "switch_led":
                    encendido = valor == "true"
                elif codigo == "work_mode":
                    modo = valor
                elif codigo == "bright_value_v2":
                    blanco = float(valor) / 10
                elif codigo == "colour_data_v2":  # HHHHSSSSVVVV: el brillo es la V
                    color = int(valor[8:12], 16) / 10
            except ValueError:
                pass
        estado = {"encendida": encendido, "brillo": color if modo == "colour" else blanco} if en_linea else None
        w = energia.potencia_foco(estado, potencias)
        resultado.append((minuto, w, w > 0))
    return resultado


# --- Cuándo estuvo apagada la PC -----------------------------------------------------------------------------
_EVENTO = re.compile(r"<Provider Name='([^']+)'.*?<EventID[^>]*>(\d+)</EventID>.*?<TimeCreated SystemTime='([^']+)'", re.DOTALL)
SE_APAGA = {("Microsoft-Windows-Kernel-General", 13), ("Microsoft-Windows-Kernel-Power", 42)}  # apagado, suspensión
SE_PRENDE = {("Microsoft-Windows-Kernel-General", 12), ("Microsoft-Windows-Kernel-Power", 107)}


def eventos_de_energia(dias: int = DIAS_NUBE) -> list[tuple[float, bool]]:
    """[(momento, se prendió)] del registro de Windows, en orden."""
    consulta = ("*[System[(EventID=12 or EventID=13 or EventID=42 or EventID=107) and Provider[@Name="
                "'Microsoft-Windows-Kernel-General' or @Name='Microsoft-Windows-Kernel-Power'] and "
                f"TimeCreated[timediff(@SystemTime) <= {(dias + 1) * 86_400_000}]]]")
    salida = subprocess.run(["wevtutil", "qe", "System", f"/q:{consulta}", "/f:xml"], capture_output=True, timeout=20,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.decode("utf-8", "replace")
    return leer_eventos(salida)


def leer_eventos(xml: str) -> list[tuple[float, bool]]:
    eventos = []
    for proveedor, numero, hora in _EVENTO.findall(xml.replace('"', "'")):
        clave = (proveedor, int(numero))
        if clave in SE_APAGA or clave in SE_PRENDE:
            momento = datetime.fromisoformat(hora[:19] + "+00:00").timestamp()
            eventos.append((momento, clave in SE_PRENDE))
    return sorted(eventos)


def apagada_en(desde: float, hasta: float, eventos: list[tuple[float, bool]]) -> list[tuple[float, float]]:
    """Los ratos de ese hueco con la PC apagada o suspendida. Un encendido sin apagado antes (se cortó la luz) cuenta
    desde el comienzo del hueco."""
    ratos: list[tuple[float, float]] = []
    apagada: float | None = None
    vistos = False
    for momento, prendio in eventos:
        if not desde - 60 <= momento <= hasta + 60:
            continue
        if not prendio:
            apagada = max(desde, momento) if apagada is None else apagada
        else:
            if apagada is None and not vistos:
                apagada = desde
            if apagada is not None and momento > apagada:
                ratos.append((apagada, min(hasta, momento)))
            apagada = None
        vistos = True
    return ratos


# --- La nube de Tuya -----------------------------------------------------------------------------------------
def historial_de_la_nube() -> Callable[[str, float, float, str], list[dict]]:
    """Abre la cuenta guardada y devuelve ``pedir(aparato, desde, hasta, codigos)``; RuntimeError si no se puede."""
    import tinytuya

    import jarvis_focos_nube

    datos = jarvis_focos_nube.credenciales()
    if datos is None:
        raise RuntimeError("no hay una cuenta de Tuya guardada")
    nube = tinytuya.Cloud(apiRegion=datos["region"], apiKey=datos["access_id"], apiSecret=datos["secreto"])
    if getattr(nube, "error", None):
        raise RuntimeError("Tuya rechazó la cuenta")

    def pedir(aparato: str, desde: float, hasta: float, codigos: str) -> list[dict]:
        respuesta = nube.getdevicelog(aparato, start=int(desde), end=int(hasta), evtype="1,2,7", params={"codes": codigos})
        if not isinstance(respuesta, dict) or not respuesta.get("success"):
            raise RuntimeError(str(respuesta.get("msg") if isinstance(respuesta, dict) else "") or "respuesta inesperada de Tuya")
        return list((respuesta.get("result") or {}).get("logs") or [])

    return pedir


class Recuperador:
    """``aparatos()``: [{"id", "clase": "enchufe"|"foco"|"pc"|"monitores", "tuya": id en la nube, "escala"}]."""

    def __init__(self, consumo, aparatos: Callable[[], list[dict]], *, nube: Callable[[], Callable] = historial_de_la_nube,
                 windows: Callable[[], list[tuple[float, bool]]] = eventos_de_energia, monitores: Callable[[], int] = lambda: 1,
                 potencias: Callable[[], dict] = energia.cargar_potencias, al_recuperar: Callable[[], None] = lambda: None,
                 reloj: Callable[[], float] = time.time) -> None:
        self.consumo, self._aparatos, self._nube, self._windows = consumo, aparatos, nube, windows
        self._monitores, self._potencias, self._al_recuperar, self._reloj = monitores, potencias, al_recuperar, reloj
        self._detener = threading.Event()

    def iniciar(self) -> None:
        threading.Thread(target=self._bucle, name="JarvisEnergiaHuecos", daemon=True).start()

    def detener(self) -> None:
        self._detener.set()

    def _bucle(self) -> None:
        espera = 100.0  # ya hay una lectura nueva de cada aparato: el hueco tiene final
        while not self._detener.wait(espera):
            try:
                self.recuperar()
            except Exception:
                logging.exception("No se pudo recuperar el consumo con la PC apagada.")
            espera = 3600.0

    def recuperar(self) -> float:
        """Una vuelta; devuelve los kWh recuperados."""
        potencias, desde = self._potencias(), self._reloj() - DIAS_NUBE * 86400
        pedir = eventos = None
        total, minutos, fallas = 0.0, 0, set()
        for aparato in self._aparatos():
            clase = aparato["clase"]
            for inicio, fin in self.consumo.huecos(aparato["id"], desde, HUECO_MINIMO):
                try:
                    if clase in ("pc", "monitores"):
                        if eventos is None:
                            eventos = self._windows()
                        filas = self._en_reposo(clase, inicio, fin, eventos, potencias)
                    else:
                        if pedir is None:
                            pedir = self._nube()
                        filas = self._de_la_nube(aparato, inicio, fin, pedir, potencias)
                except Exception as error:  # sin internet, cuenta vencida…: sin marcar, se prueba en la próxima
                    fallas.add(f"{type(error).__name__}: {error}")
                    break
                total += self.consumo.completar(aparato["id"], inicio, fin, filas)
                minutos += len(filas)
        for falla in fallas:
            logging.warning("Energía: no pude completar un hueco (%s); pruebo de nuevo en una hora.", falla)
        if minutos:
            logging.info("Energía: completé %d minutos con la PC apagada (%.3f kWh).", minutos, total)
            self._al_recuperar()
        return total

    def _en_reposo(self, clase: str, inicio: float, fin: float, eventos, potencias: dict) -> list[Minuto]:
        vatios = (float(potencias["pc_apagada"]) if clase == "pc"
                  else float(potencias["monitor_reposo"]) * max(0, self._monitores()))
        ratos = apagada_en(inicio, fin, eventos)
        return [(m, vatios, False) for m in minutos_de(inicio, fin) if any(a <= m < b for a, b in ratos)]

    def _de_la_nube(self, aparato: dict, inicio: float, fin: float, pedir, potencias: dict) -> list[Minuto]:
        vatios, encendido = self.consumo.lectura_en(aparato["id"], inicio)
        if aparato["clase"] == "foco":
            visto = self.consumo.ultima_prendida(aparato["id"], inicio, float(potencias["foco_reposo"]))
            return minutos_foco(inicio, fin, pedir(aparato["tuya"], inicio, fin, CODIGOS_FOCO), vatios, potencias,
                                100.0 if visto is None else brillo_de(visto, potencias))
        return minutos_enchufe(inicio, fin, pedir(aparato["tuya"], inicio, fin, CODIGOS_ENCHUFE), vatios, encendido,
                               int(aparato.get("escala", 1)))
