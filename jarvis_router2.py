"""El segundo router de casa (2026-12-26, pedido del usuario): cuándo se cae, cuánto y por qué parece ser.

``jarvis_cortes`` mira el internet de la PC, que sale por el router principal: si se cae el otro (el que da wifi a
las cámaras), la PC sigue navegando y no quedaba anotado nada. ``VigilanteRouter2``:

- **Cuál es:** el aparato de la red que no es la puerta de enlace y se llama «router», «repetidor» o «extensor»; si
  ninguno se llama así, el único de una marca de routers que tiene página web (y lo nombra «Segundo router»).
- Cada ``INTERVALO`` segundos le manda un eco. Dos sin respuesta = caída, siempre que el router principal conteste:
  si no, la que está desconectada es la PC.
- **Aviso** a los ``AVISAR_TRAS`` segundos y cuando vuelve; como mucho una caída avisada cada ``ENTRE_AVISOS``.
- **Por qué:** al volver, mira cuándo contestan los que cuelgan de él (las cámaras). Si están enseguida, el router
  nunca se apagó y ellas seguían en su wifi: cable, ficha o puerto. Si tardan, se reinició o se quedó sin corriente.

Se guarda en la tabla ``cortes`` de ``homelab.db`` con ``donde`` = ``router2``; no cuenta como corte de internet.
"""

from __future__ import annotations

import ctypes
import logging
import re
import socket
import struct
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import jarvis_cortes
from jarvis_homelab import _normal, duracion

log = logging.getLogger(__name__)

DONDE = "router2"
NOMBRE = "Segundo router"
INTERVALO = 10.0
INTERVALO_CAIDA = 3.0
PRIMERA_ESPERA = 50.0
CADA_PLACAS = 60.0
AVISAR_TRAS = 30.0
ENTRE_AVISOS = 15 * 60.0
ESCANEAR_A_LOS = (60.0, 300.0, 1800.0)  # s de caída: ¿volvió con otra IP?
VISTO_HACE = 7 * 86400.0  # si no aparece hace más, ya no está en casa
VUELVEN_JUNTOS = 10.0  # s entre que vuelve el router y sus aparatos: menos = no se había apagado
ESPERAR_APARATOS = 90.0
_NOMBRES = re.compile(r"\b(?:router|repetidor|extensor|extender|access\s+point|punto\s+de\s+acceso)\b")
_MARCAS = re.compile(r"tp-?link|mercusys|d-?link|tenda|netgear|ubiquiti|zyxel|linksys|mikrotik|totolink|huawei|zte", re.I)
ENLACE = "volvió junto con sus aparatos: parece el cable, la ficha o el puerto"
REINICIO = "sus aparatos tardaron más en volver: parece un reinicio o falta de corriente"


def mac_de(ip: str) -> str:
    """La MAC que contesta en esa IP («aa-bb-…»; vacío si no se sabe): el router pudo cambiar de IP."""
    try:
        largo = ctypes.c_ulong(6)
        mac = (ctypes.c_ubyte * 6)()
        destino = struct.unpack("<I", socket.inet_aton(ip))[0]
        if ctypes.WinDLL("iphlpapi").SendARP(ctypes.c_ulong(destino), 0, ctypes.byref(mac), ctypes.byref(largo)):
            return ""
        return "-".join(f"{b:02x}" for b in mac)
    except (OSError, AttributeError):
        return ""


def tiene_pagina(ip: str) -> bool:
    try:
        with socket.create_connection((ip, 80), 1.5):
            return True
    except OSError:
        return False


def elegir(aparatos: list, principal: str, ahora: float, pagina: Callable[[str], bool] = tiene_pagina):
    """El ``Aparato`` que es el segundo router, o None. ``principal``: la IP de la puerta de enlace."""
    posibles = [a for a in aparatos if a.ip and a.ip != principal and ahora - a.ultima <= VISTO_HACE]
    nombrados = [a for a in posibles if a.nombre != "Router" and _NOMBRES.search(_normal(a.nombre))]
    if nombrados:
        return max(nombrados, key=lambda a: a.ultima)
    de_marca = [a for a in posibles if not a.nombre and _MARCAS.search(a.fabricante) and pagina(a.ip)]
    return de_marca[0] if len(de_marca) == 1 else None


@dataclass
class _Caida:
    inicio: float
    arrastra: list[tuple[str, str]] = field(default_factory=list)  # (nombre, ip) de los que cayeron con él
    avisada: bool = False
    escaneos: int = 0


class VigilanteRouter2:
    """``colgados``: [(nombre, ip)] de lo que suele depender de él (las cámaras); ``avisar(texto)`` desde este hilo."""

    def __init__(self, base, avisar: Callable[[str], None], colgados: Callable[[], list[tuple[str, str]]] = lambda: [],
                 *, escanear: Callable[[], None] = lambda: None, placas: Callable[[], list] = jarvis_cortes.placas_activas,
                 principal: Callable[[str, str], bool] = jarvis_cortes.router_responde,
                 eco: Callable[[str, str], bool] = jarvis_cortes.ping, mac: Callable[[str], str] = mac_de,
                 pagina: Callable[[str], bool] = tiene_pagina, reloj: Callable[[], float] = time.time) -> None:
        self.base = base
        self._avisar, self._colgados, self._escanear = avisar, colgados, escanear
        self._leer_placas, self._principal, self._eco, self._mac = placas, principal, eco, mac
        self._pagina, self._reloj = pagina, reloj
        self._detener = threading.Event()
        self._placas: list = []
        self._placas_leidas = 0.0
        self._aparato = None
        self._sospecha: float | None = None
        self._caida: _Caida | None = None
        self._volviendo: tuple[_Caida, float] | None = None  # (la caída, cuándo volvió): faltan sus aparatos
        self._ultima: float | None = None
        self._ultimo_aviso = float("-inf")
        self.anda: bool | None = None  # None: no hay segundo router o todavía no se miró

    def iniciar(self) -> None:
        threading.Thread(target=self._bucle, name="JarvisRouter2", daemon=True).start()

    def detener(self) -> None:
        self._detener.set()

    def _bucle(self) -> None:
        espera = PRIMERA_ESPERA
        while not self._detener.wait(espera):
            try:
                self.revisar()
            except Exception:
                log.debug("Segundo router: no pude revisarlo.", exc_info=True)
            espera = INTERVALO_CAIDA if self._caida or self._sospecha or self._volviendo else INTERVALO

    # Una vuelta

    def _buscar(self, principal: str, ahora: float):
        aparato = elegir(self.base.aparatos(), principal, ahora, self._pagina)
        if aparato is not None and not aparato.nombre:
            self.base.nombrar(aparato.mac, NOMBRE)  # queda elegido, y se puede cambiar desde Red → NOMBRAR
            log.info("Segundo router reconocido en %s (%s).", aparato.ip, aparato.fabricante)
        return aparato

    def _contesta(self, ip: str, origen: str) -> bool:
        return self._eco(ip, origen) or self._eco(ip, origen)

    def revisar(self) -> None:
        ahora = self._reloj()
        antes, self._ultima = self._ultima, ahora
        if antes is not None and ahora - antes > jarvis_cortes.SALTO_SUSPENSION:  # la PC estuvo suspendida
            self._terminar(antes)
            self._volviendo = self._sospecha = None
            self._placas = []
        if not self._placas or self._sospecha or self._caida or ahora - self._placas_leidas >= CADA_PLACAS:
            self._placas, self._placas_leidas = self._leer_placas(), ahora
        if not self._placas:
            self._sospecha = None
            return
        placa = self._placas[0]
        self._aparato = aparato = self._buscar(placa.router, ahora) if self._caida is None else (
            self._buscar(placa.router, ahora) or self._aparato)
        if aparato is None:
            self.anda = None
            return
        if self._contesta(aparato.ip, placa.ip) and self._mac(aparato.ip) in ("", aparato.mac):
            self.anda = True
            self._sospecha = None
            if self._caida is not None:
                self._volvio(ahora)
            if self._volviendo is not None:
                self._mirar_aparatos(placa.ip, ahora)
            return
        if not self._principal(placa.ip, placa.router):
            self._sospecha = None  # la PC no llega ni al principal: lo anota jarvis_cortes
            return
        if self._caida is None:
            if self._sospecha is None:
                self._sospecha = ahora
                return
            self._abrir(placa.ip)
        self._seguir(ahora)

    def _abrir(self, origen: str) -> None:
        inicio, self._sospecha = self._sospecha, None
        if self._volviendo is not None:  # se cayó de nuevo antes de saber por qué: la anterior queda sin causa
            self._volviendo = None
        self.anda = False
        colgados = self._colgados()
        arrastra = []
        if colgados:
            with ThreadPoolExecutor(max_workers=6, thread_name_prefix="JarvisRouter2") as hilos:
                contestan = list(hilos.map(lambda c: self._contesta(c[1], origen), colgados))
            arrastra = [c for c, ok in zip(colgados, contestan, strict=True) if not ok]
        self._caida = _Caida(inicio, arrastra)
        log.warning("Segundo router: no contesta (%s)%s.", self._aparato.ip,
                    f"; cayeron con él: {_nombres(arrastra)}" if arrastra else "")

    def _seguir(self, ahora: float) -> None:
        caida = self._caida
        self._guardar(caida, None, ahora)
        lleva = ahora - caida.inicio
        if caida.escaneos < len(ESCANEAR_A_LOS) and lleva >= ESCANEAR_A_LOS[caida.escaneos]:
            caida.escaneos += 1
            self._escanear()
        if not caida.avisada and lleva >= AVISAR_TRAS and ahora - self._ultimo_aviso >= ENTRE_AVISOS:
            caida.avisada, self._ultimo_aviso = True, ahora
            con_el = f" Con él se {'cayó' if len(caida.arrastra) == 1 else 'cayeron'}: {_nombres(caida.arrastra)}." \
                if caida.arrastra else ""
            self._avisar(f"Se cayó el segundo router: lo que está conectado a él se quedó sin red.{con_el} Antes de "
                         "tocarlo, mirá sus luces: si están apagadas, es la corriente; si están prendidas, el cable o el puerto.")

    def _volvio(self, ahora: float) -> None:
        caida, self._caida = self._caida, None
        self._guardar(caida, ahora, ahora)
        log.warning("Segundo router: volvió después de %d s.", ahora - caida.inicio)
        self._volviendo = (caida, ahora)

    def _mirar_aparatos(self, origen: str, ahora: float) -> None:
        """Vuelta a vuelta hasta que contesta alguno de los que cayeron con él: cuánto tardó dice qué pasó."""
        caida, vuelta = self._volviendo
        contesta = any(self._eco(ip, origen) for _nombre, ip in caida.arrastra)
        if caida.arrastra and not contesta and ahora - vuelta < ESPERAR_APARATOS:
            return
        self._volviendo = None
        causa = ""
        if contesta:
            causa = ENLACE if ahora - vuelta <= VUELVEN_JUNTOS else REINICIO
            self._guardar(caida, vuelta, vuelta, causa)
            log.warning("Segundo router: %s.", causa)
        if caida.avisada:
            texto = f"Volvió el segundo router después de {duracion(vuelta - caida.inicio)}."
            if causa:
                texto += f" {causa[:1].upper()}{causa[1:]}."
            cuantas = len(caidas(self.base.cortes_detallados(ahora - 7 * 86400)))
            if cuantas > 1:
                texto += f" Van {cuantas} caídas en los últimos 7 días."
            self._avisar(texto)

    def _terminar(self, fin: float) -> None:
        caida, self._caida = self._caida, None
        if caida is not None:
            self._guardar(caida, max(fin, caida.inicio), fin)

    def _guardar(self, caida: _Caida, fin: float | None, visto: float, causa: str = "") -> None:
        self.base.guardar_corte(caida.inicio, fin, visto, DONDE, _nombres(caida.arrastra), "", causa)


# --- Textos ------------------------------------------------------------------------------------------------

def _nombres(aparatos: list[tuple[str, str]]) -> str:
    return " y ".join(nombre for nombre, _ip in aparatos)


def caidas(cortes: list) -> list:
    return [c for c in cortes if c[2] == DONDE]


def resumen(cortes: list, anda: bool | None) -> str:
    """«El segundo router anda. Se cayó 3 veces en los últimos 7 días, 20 min en total; …». Vacío si no hay ninguno."""
    suyas = caidas(cortes)
    if anda is None and not suyas:
        return ""
    texto = {True: "El segundo router anda.", False: "El segundo router no contesta.", None: ""}[anda]
    cerradas = [c for c in suyas if c[1] is not None]
    if not cerradas:
        return f"{texto} No anoté caídas en los últimos 7 días." if anda else texto
    inicio, fin = cerradas[0][:2]
    veces = f"{len(cerradas)} {'vez' if len(cerradas) == 1 else 'veces'}"
    sujeto = "Se" if texto else "El segundo router se"
    texto += (f" {sujeto} cayó {veces} en los últimos 7 días, {duracion(sum(c[1] - c[0] for c in cerradas))} en total; la "
              f"última, el {time.strftime('%d/%m a las %H:%M', time.localtime(inicio))} ({duracion(fin - inicio)}).")
    return texto.strip()
