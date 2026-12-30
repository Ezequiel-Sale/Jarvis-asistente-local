"""Leer y ordenar varios aparatos de la casa a la vez (2026-12-30), para AURA → Luces y AURA → Enchufes.

El usuario tocó un interruptor y la luz cambió, pero el dibujo no: después de cada orden se leían todas las luces una
por una, y una que no contestaba (cortada de la pared) frenaba a las demás unos 16 s. Acá cada aparato se lee en su propio
hilo y avisa apenas contesta (``Lecturas.leer``), y cada lectura lleva una versión: si mientras tanto se le dio una orden
a ese aparato, lo leído ya es viejo y no se pinta encima de lo que se acaba de tocar (``Lecturas.vigente``).
"""

from __future__ import annotations

import logging
import threading
from collections import Counter
from concurrent.futures import Future, TimeoutError as SinTiempo, as_completed

SIN_LEER = -1  # la versión de un aparato que en esta vuelta no se leyó: nunca está vigente


def en_paralelo(aparatos: list, trabajo) -> tuple[dict, dict]:
    """Hace ``trabajo(aparato)`` con todos a la vez. Devuelve ({id: resultado}, {id: RuntimeError}): que uno no conteste
    no frena a los demás. Cualquier otro error (un color que no existe) sube como siempre."""
    hechos: dict = {}
    fallas: dict[str, Exception] = {}

    def hacer(aparato) -> None:
        try:
            hechos[aparato.id] = trabajo(aparato)
        except Exception as error:
            fallas[aparato.id] = error

    if len(aparatos) == 1:
        hacer(aparatos[0])
    else:
        hilos = [threading.Thread(target=hacer, args=(a,), name="JarvisAparato", daemon=True) for a in aparatos]
        for hilo in hilos:
            hilo.start()
        for hilo in hilos:
            hilo.join()
    for error in fallas.values():
        if not isinstance(error, RuntimeError):
            raise error
    return hechos, fallas


def fusionar(items: list[dict], previos: list[dict], lecturas: "Lecturas") -> None:
    """Hilo de Tk: a lo que no se leyó o ya es viejo le queda lo que se estaba mostrando."""
    antes = {item["id"]: item for item in previos}
    for item in items:
        if not lecturas.vigente(item["id"], item.pop("version", SIN_LEER)):
            previo = antes.get(item["id"]) or {}
            item.update(estado=previo.get("estado"), error=previo.get("error"))


def completar(items: list[dict], previos: list[dict] | None) -> None:
    """Para el celular, que no espera a los que no contestan: lo último que se supo de ellos."""
    antes = {item["id"]: item for item in previos or []}
    for item in items:
        if item.get("version") == SIN_LEER:
            previo = antes.get(item["id"]) or {}
            item.update(estado=previo.get("estado"),
                        error=previo.get("error") or (None if previo.get("estado") else "Todavía no contesta."))


class Lecturas:
    def __init__(self, nombre: str) -> None:
        self.nombre = nombre
        self._lock = threading.Lock()
        self._versiones: Counter[str] = Counter()
        self._con_orden: Counter[str] = Counter()  # órdenes que todavía no terminaron
        self._andando: dict[str, tuple[int, Future]] = {}

    def ordenar(self, claves) -> None:
        """Empieza una orden a esos aparatos: hasta ``terminar``, nada de lo que se lea de ellos vale."""
        with self._lock:
            self._versiones.update(claves)
            self._con_orden.update(claves)

    def terminar(self, claves) -> None:
        with self._lock:
            self._versiones.update(claves)
            self._con_orden.subtract(claves)

    def invalidar(self, claves) -> None:
        """Cambiaron por otro lado (la voz, el celular, una rutina): lo que se estaba leyendo ya es viejo."""
        with self._lock:
            self._versiones.update(claves)

    def vigente(self, clave: str, version: int) -> bool:
        with self._lock:
            return self._con_orden[clave] <= 0 and self._versiones[clave] == version

    def _empezar(self, clave: str, leer_uno) -> tuple[int, Future]:
        """La lectura de ese aparato: la que ya está andando si todavía sirve (uno que no contesta no junta hilos)."""
        with self._lock:
            version = self._versiones[clave]
            previa = self._andando.get(clave)
            if previa is not None and previa[0] == version and not previa[1].done():
                return previa
            futuro: Future = Future()
            self._andando[clave] = version, futuro

        def correr() -> None:
            try:
                futuro.set_result(leer_uno(clave))
            except BaseException as error:
                futuro.set_exception(error)

        threading.Thread(target=correr, name=self.nombre, daemon=True).start()
        return version, futuro

    def leer(self, claves: list[str], leer_uno, *, al_leer=None, espera: float | None = None,
             sin_esperar=()) -> dict[str, tuple[int, object]]:
        """{clave: (versión, lo que devolvió ``leer_uno(clave)``)}, todas a la vez. ``al_leer(clave, versión, dato)`` se
        llama apenas contesta cada una; con ``espera``, las que no llegan en ese tiempo no están en el resultado, y las de
        ``sin_esperar`` (se sabe que no contestan) se prueban igual, pero para la próxima."""
        pedidas = {clave: self._empezar(clave, leer_uno) for clave in claves}
        de_quien = {futuro: (clave, version) for clave, (version, futuro) in pedidas.items() if clave not in sin_esperar}
        leidas: dict[str, tuple[int, object]] = {}
        try:
            for futuro in as_completed(de_quien, timeout=espera):
                clave, version = de_quien[futuro]
                try:
                    dato = futuro.result()
                except Exception:
                    logging.warning("%s: no se pudo leer un aparato.", self.nombre, exc_info=True)
                    continue
                leidas[clave] = version, dato
                if al_leer is not None:
                    al_leer(clave, version, dato)
        except SinTiempo:
            pass
        return leidas
