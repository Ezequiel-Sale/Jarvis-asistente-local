"""Dónde está cada aparato de Tuya: escucha los avisos que mandan solos por la red (2026-12-31).

El foco «PC» no respondía desde Jarvis y sí desde Smart Life: la app le habla por internet, pero Jarvis le habla dentro de la
red de casa y la IP había cambiado (15 veces entre todos en un día). Buscarlo probando las 254 direcciones tarda ~12 s y a
veces no lo encuentra (52 veces ese día). Los focos anuncian su IP cada 5 s por UDP: acá se la escucha todo el tiempo y se
guarda apenas cambia.

No se usa la búsqueda de tinytuya (``find_device``): dentro de Jarvis empaquetado se quedaba colgada (2026-12-16). Los aparatos
que tienen una conexión abierta no se anuncian (los enchufes, casi siempre): para esos sigue la búsqueda de ``jarvis_focos``.
"""

from __future__ import annotations

import contextlib
import json
import logging
import select
import socket
import threading
import time

PUERTOS = (6666, 6667)  # sin cifrar (versión 3.1) y cifrados con la clave pública de Tuya (3.3 en adelante)
VIGENTE_S = 30  # un aviso más viejo ya no dice dónde está (salen cada 5 s)
REINTENTO_S = 60  # si no se pudieron abrir los puertos


def leer_aviso(datos: bytes) -> tuple[str, str] | None:
    """(id, IP) de un aviso, o None si no es de un aparato de Tuya."""
    import tinytuya

    try:
        aviso = tinytuya.decrypt_udp(datos)
        aviso = json.loads(aviso) if isinstance(aviso, (str, bytes)) else aviso
        quien, ip = aviso.get("gwId") or aviso.get("id"), aviso.get("ip")
    except Exception:  # cualquier cosa puede llegar a un puerto abierto
        return None
    return (quien, ip) if isinstance(quien, str) and isinstance(ip, str) else None


def _guardar(aparato_id: str, ip: str) -> None:
    """La IP nueva a ``focos.json`` o ``enchufes.json``, si es un aparato de Jarvis."""
    import jarvis_enchufes
    import jarvis_focos

    for modulo, que in ((jarvis_focos, "El foco"), (jarvis_enchufes, "El enchufe")):
        nombre = modulo.anotar_ip(aparato_id, ip)
        if nombre:
            logging.info("%s «%s» avisó que cambió de IP: la guardo.", que, nombre)


class Avisos:
    def __init__(self) -> None:
        self._vistos: dict[str, tuple[str, float]] = {}
        self._hilo: threading.Thread | None = None
        self._parar = threading.Event()
        self._puertos = threading.Lock()  # quien los necesite para otra cosa los pide con ``en_pausa``
        self._pausas = 0

    def vigilar(self) -> None:
        """Al arrancar Jarvis."""
        if self._hilo is None or not self._hilo.is_alive():
            self._parar = threading.Event()
            self._hilo = threading.Thread(target=self._correr, args=(self._parar,), name="JarvisAvisosTuya", daemon=True)
            self._hilo.start()

    def apagar(self) -> None:
        """Al cerrar Jarvis."""
        self._parar.set()

    def ip_de(self, aparato_id: str) -> str | None:
        """Dónde dijo estar hace un momento; None: no se lo oyó."""
        ip, cuando = self._vistos.get(aparato_id, (None, 0.0))
        return ip if ip is not None and time.monotonic() - cuando <= VIGENTE_S else None

    @contextlib.contextmanager
    def en_pausa(self):
        """Suelta los puertos mientras otro los usa («Buscar focos nuevos», con la búsqueda de tinytuya)."""
        self._pausas += 1
        try:
            with self._puertos:
                yield
        finally:
            self._pausas -= 1

    def anotar(self, datos: bytes, desde: str) -> None:
        """Un aviso recién llegado. ``desde``: quién lo mandó; si no es la IP que dice, no se le cree."""
        import jarvis_focos

        aviso = leer_aviso(datos)
        if aviso is None or aviso[1] != desde:
            return
        aparato_id, ip = aviso
        if self._vistos.get(aparato_id, ("", 0.0))[0] != ip:
            _guardar(aparato_id, ip)
        self._vistos[aparato_id] = ip, time.monotonic()
        jarvis_focos.anotar_callado(aparato_id, False)  # está prendido y en la red: a la próxima orden se le habla

    def _correr(self, parar: threading.Event) -> None:
        avisado = False
        while not parar.is_set():
            if self._pausas:
                parar.wait(0.2)
                continue
            try:
                with self._puertos:
                    self._escuchar(parar)
            except Exception as error:
                if not avisado:
                    logging.warning("No puedo escuchar los avisos de los focos (%s): los busco como antes.", error)
                avisado = True
                parar.wait(REINTENTO_S)

    def _escuchar(self, parar: threading.Event) -> None:
        with contextlib.ExitStack() as abiertos:
            oidos = []
            for puerto in PUERTOS:
                oido = abiertos.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
                oido.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # Smart Life u otro programa también puede escuchar
                oido.bind(("", puerto))
                oido.setblocking(False)
                oidos.append(oido)
            while not (parar.is_set() or self._pausas):
                for oido in select.select(oidos, [], [], 1.0)[0]:
                    try:
                        datos, (desde, _puerto) = oido.recvfrom(4096)
                    except OSError:  # un paquete más largo que eso, o la red que se cae un momento
                        continue
                    try:
                        self.anotar(datos, desde)
                    except Exception:
                        logging.warning("No se pudo guardar la IP que avisó un aparato.", exc_info=True)


AVISOS = Avisos()


def al_dia(aparato) -> None:
    """Le pone a un foco o enchufe ya cargado la IP que avisó hace un momento."""
    ip = AVISOS.ip_de(aparato.id)
    if ip:
        aparato.ip = ip
