"""A dónde va cada frase, sin ejecutar nada: el enrutador de verdad con aparatos inventados y sin base de datos."""

import contextlib
import queue
from types import SimpleNamespace
from unittest.mock import patch

import jarvis_camaras
import jarvis_enchufes
import jarvis_focos
import jarvis_routines
from jarvis_app_herramientas import HerramientasMixin
from jarvis_app_ordenes import OrdenesMixin
from jarvis_app_rutinas import RutinasMixin
from jarvis_commands import limpiar_transcripcion_voz


class Anfitrion(OrdenesMixin, RutinasMixin, HerramientasMixin):
    def __init__(self) -> None:
        self.events = queue.Queue()
        self._closing = self.busy = False
        self._last_file_results = None
        self.plugins = None
        self.tool_registry = None


@contextlib.contextmanager
def aparatos_inventados():
    focos = [jarvis_focos.Foco("Cuarto", "a", "10.0.0.1", "k", 3.5, "Cama"),
             jarvis_focos.Foco("PC", "b", "10.0.0.2", "k", 3.5, "pc"),
             jarvis_focos.Foco("Ventiladores PC", "ventiladores-pc", "", "usb", 1.0, "Torre")]
    enchufes = [jarvis_enchufes.Enchufe("Velador", "c", "10.0.0.3", "k", 3.5, "velador")]
    camaras = [{"ip": "10.0.0.77", "nombre": "GEOTEK 77", "label": "GEOTEK 77"},
               {"ip": "10.0.0.91", "nombre": "GEOTEK 91", "label": "GEOTEK 91"}]
    with patch.object(jarvis_focos, "cargar", lambda *_a, **_k: focos), \
            patch.object(jarvis_enchufes, "cargar", lambda *_a, **_k: enchufes), \
            patch.object(jarvis_camaras, "cargar", lambda *_a, **_k: camaras), \
            patch.object(jarvis_routines, "buscar_rutina_por_frase", lambda _t: None), \
            patch.object(jarvis_routines, "_nombre_libre", lambda n: n), \
            patch.object(jarvis_routines, "listar_rutinas", lambda *_a, **_k: []):
        yield


def ruta_de(texto: str, *, voz: bool = True) -> SimpleNamespace:
    """``tipo`` (None: a la IA), ``herramienta`` y ``argumentos`` de una frase sola, como en la app."""
    app = Anfitrion()
    if voz:
        texto = limpiar_transcripcion_voz(texto)
    partes = app._split_orders(texto)
    if partes is not None and len(partes) > 1:
        return SimpleNamespace(tipo="varias", herramienta=None, argumentos=partes,
                               partes=[ruta_de(p, voz=False) for p in partes])
    ruta = app._enrutar(partes[0] if partes else texto)
    if ruta is None:
        try:
            rutina = app._rutina_pedida(texto)
        except ValueError:
            rutina = None
        if rutina is not None:
            return SimpleNamespace(tipo="rutina", herramienta=None, partes=[], argumentos=rutina)
        return SimpleNamespace(tipo=None, herramienta=None, argumentos=None, partes=[])
    if ruta[0] == "system_query":
        return SimpleNamespace(tipo="directa", herramienta=ruta[1], argumentos=ruta[2], partes=[])
    if ruta[0] == "volume_action":  # con «por ciento»: es la misma herramienta
        return SimpleNamespace(tipo="directa", herramienta="set_system_volume", argumentos={"percentage": ruta[1]}, partes=[])
    if ruta[0] == "phrase_routine":
        return SimpleNamespace(tipo="encadenada", herramienta=None, partes=[],
                               argumentos=[(p.tool, dict(p.arguments)) for p in ruta[1].steps])
    return SimpleNamespace(tipo=ruta[0], herramienta=None, argumentos=ruta[1:-1], partes=[])


def en_una_linea(ruta: SimpleNamespace) -> str:
    if ruta.tipo is None:
        return "→ IA"
    if ruta.tipo == "varias":
        return "VARIAS " + " | ".join(en_una_linea(p) for p in ruta.partes)
    if ruta.tipo == "rutina":
        r = ruta.argumentos
        return f"RUTINA {r.time} días {r.days}{' una vez' if r.once else ''} {r.trigger} {r.steps_json}"
    return f"{ruta.herramienta or ruta.tipo} {ruta.argumentos}"
