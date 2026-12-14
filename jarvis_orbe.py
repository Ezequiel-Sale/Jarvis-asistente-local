"""El orbe reacciona a la voz (2026-12-14, pedido del usuario: «así como está no sé si me escucha o no»).

``DetectorPalabraActivacion.nivel`` (0 a 1, ``jarvis_wakeword.nivel_voz``) da cuánta voz hay en el último bloque
del micrófono de la escucha. Al hablar, el orbe crece un poco y las marcas del anillo se encienden desde arriba
hacia los dos lados, como un vúmetro: si no se mueve, el micrófono no está recibiendo la voz.
"""

from __future__ import annotations

UMBRAL_ENCENDIDO = 0.02


def orbe_voz(anterior: float, nivel: float) -> float:
    """El nivel que se dibuja: sube de golpe con la voz y baja suave (25 cuadros por segundo)."""
    valor = max(nivel, anterior * 0.82)
    return round(valor, 3) if valor > 0.01 else 0.0


def marca_encendida(indice: int, voz: float, marcas: int = 72) -> bool:
    """¿La marca ``indice`` del anillo va encendida? Desde arriba hacia los dos lados; con todo el nivel, el
    anillo entero."""
    if voz <= UMBRAL_ENCENDIDO:
        return False
    grados = (indice * 360 / marcas - 270) % 360  # 270° es arriba en el lienzo (y crece hacia abajo)
    return min(grados, 360 - grados) <= 180 * voz
