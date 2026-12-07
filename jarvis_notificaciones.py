"""Notificaciones (2026-12-07, pedido del usuario): los avisos de las cámaras se juntan en la campana 🔔 de
la cabecera en lugar de llenar el chat.

``Bandeja`` guarda las últimas ``MAXIMO`` en ``APP_DIR/notificaciones.json`` (texto, hora, si es alarma y si
se leyó). Las fotos de las últimas ``FOTOS_EN_MEMORIA`` van en ``notificaciones_fotos/<id>.jpg`` al lado del
archivo (2026-12-07: solo en memoria se perdían al reiniciar Jarvis y el celular las mostraba sin foto).
Sin Tk: la usa la campana de ``jarvis_ui_notificaciones`` desde el hilo de Tk.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

log = logging.getLogger(__name__)

MAXIMO = 60
FOTOS_EN_MEMORIA = 30
CARPETA_FOTOS = "notificaciones_fotos"


@dataclass
class Notificacion:
    id: int
    momento: float
    texto: str
    categoria: str = "camara"
    alarma: bool = False
    leida: bool = False
    imagen: bytes | None = field(default=None, repr=False)

    def para_guardar(self) -> dict:
        datos = asdict(self)
        datos.pop("imagen")
        return datos


def hora(momento: float, ahora: float | None = None) -> str:
    """«hoy 14:22», «ayer 09:05» o «04/12 18:30»."""
    cuando = datetime.fromtimestamp(momento)
    hoy = datetime.fromtimestamp(ahora if ahora is not None else time.time()).date()
    if cuando.date() == hoy:
        return f"hoy {cuando:%H:%M}"
    if cuando.date() == hoy - timedelta(days=1):
        return f"ayer {cuando:%H:%M}"
    return f"{cuando:%d/%m %H:%M}"


class Bandeja:
    def __init__(self, archivo: Path | None = None, al_cambiar: Callable[[], None] | None = None) -> None:
        self._archivo = archivo
        self.al_cambiar = al_cambiar
        self._lock = threading.Lock()
        self._fotos = archivo.parent / CARPETA_FOTOS if archivo is not None else None
        self._lista: list[Notificacion] = self._leer()
        self._cargar_fotos()
        self._siguiente = max((n.id for n in self._lista), default=0) + 1

    def _leer(self) -> list[Notificacion]:
        if self._archivo is None or not self._archivo.exists():
            return []
        try:
            datos = json.loads(self._archivo.read_text(encoding="utf-8"))
            return [Notificacion(int(d["id"]), float(d["momento"]), str(d["texto"]), str(d.get("categoria", "camara")),
                                 bool(d.get("alarma")), bool(d.get("leida"))) for d in datos][-MAXIMO:]
        except (OSError, ValueError, KeyError, TypeError):
            log.warning("No pude leer %s; empiezo sin notificaciones.", self._archivo, exc_info=True)
            return []

    def _foto(self, ident: int) -> Path | None:
        return self._fotos / f"{ident}.jpg" if self._fotos is not None else None

    def _cargar_fotos(self) -> None:
        for n in self._lista[-FOTOS_EN_MEMORIA:]:
            ruta = self._foto(n.id)
            try:
                if ruta is not None and ruta.is_file():
                    n.imagen = ruta.read_bytes()
            except OSError:
                log.debug("No pude leer la foto %s.", ruta, exc_info=True)

    def _guardar_foto(self, n: Notificacion) -> None:
        ruta = self._foto(n.id)
        if ruta is None or not n.imagen:
            return
        try:
            ruta.parent.mkdir(parents=True, exist_ok=True)
            ruta.write_bytes(n.imagen)
        except OSError:
            log.exception("No pude guardar la foto de la notificación.")

    def _limpiar_fotos(self) -> None:
        """Borra del disco las fotos que ya no se muestran (las de las notificaciones sin foto o borradas)."""
        if self._fotos is None or not self._fotos.is_dir():
            return
        con_foto = {f"{n.id}.jpg" for n in self._lista if n.imagen}
        for ruta in self._fotos.glob("*.jpg"):
            if ruta.name not in con_foto:
                ruta.unlink(missing_ok=True)

    def _guardar(self) -> None:
        if self._archivo is None:
            return
        try:
            temporal = self._archivo.with_suffix(".tmp")
            temporal.write_text(json.dumps([n.para_guardar() for n in self._lista], ensure_ascii=False),
                                encoding="utf-8")
            temporal.replace(self._archivo)
        except OSError:
            log.exception("No pude guardar las notificaciones.")

    def _avisar(self) -> None:
        if self.al_cambiar is not None:
            try:
                self.al_cambiar()
            except Exception:
                log.exception("Falló el aviso de cambio de las notificaciones.")

    def agregar(self, texto: str, *, categoria: str = "camara", alarma: bool = False,
                imagen: bytes | None = None, momento: float | None = None) -> Notificacion:
        with self._lock:
            nueva = Notificacion(self._siguiente, momento if momento is not None else time.time(), texto.strip(),
                                 categoria, alarma, False, imagen)
            self._siguiente += 1
            self._lista = [*self._lista, nueva][-MAXIMO:]
            con_foto = [n for n in self._lista if n.imagen]
            for vieja in con_foto[:-FOTOS_EN_MEMORIA]:
                vieja.imagen = None
            self._guardar_foto(nueva)
            self._limpiar_fotos()
            self._guardar()
        self._avisar()
        return nueva

    def lista(self) -> list[Notificacion]:
        """La más nueva primero."""
        with self._lock:
            return list(reversed(self._lista))

    @property
    def no_leidas(self) -> int:
        with self._lock:
            return sum(not n.leida for n in self._lista)

    def marcar_leidas(self) -> set[int]:
        """Marca todas como leídas; devuelve los id que estaban sin leer (la caja los resalta esa vez)."""
        with self._lock:
            nuevas = {n.id for n in self._lista if not n.leida}
            if not nuevas:
                return nuevas
            for n in self._lista:
                n.leida = True
            self._guardar()
        self._avisar()
        return nuevas

    def borrar_todas(self) -> None:
        with self._lock:
            self._lista = []
            self._limpiar_fotos()
            self._guardar()
        self._avisar()
