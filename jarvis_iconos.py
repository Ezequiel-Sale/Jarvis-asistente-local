"""Íconos de línea del tema «Nébula» (2026-11-23, pedido del usuario: un tema futurista con íconos
y botones propios).

Se dibujan con PIL a partir de figuras en una grilla de 24×24 (las mismas del diseño en el
lienzo), a 4 veces el tamaño y reducidos con suavizado, en el color que se pida. Así toman el
color del tema y no dependen de archivos de imagen. Los demás temas siguen con los símbolos de
texto de siempre (⌂, ▤, ⏱…).
"""

from __future__ import annotations

ESCALA = 4
GROSOR = 1.6

# Figuras en la grilla de 24: ("linea", puntos…), ("cerrada", puntos…), ("rect", x0, y0, x1, y1),
# ("rect_redondo", x0, y0, x1, y1, radio), ("circulo", cx, cy, r), ("punto", cx, cy),
# ("arco", x0, y0, x1, y1, desde, hasta) — ángulos de PIL: 0 = derecha, en sentido horario.
FIGURAS: dict[str, tuple] = {
    "inicio": (("linea", (3, 11), (12, 4), (21, 11)), ("linea", (5, 10), (5, 20), (19, 20), (19, 10)),
               ("linea", (10, 20), (10, 14), (14, 14), (14, 20))),
    "chat": (("cerrada", (4, 5), (20, 5), (20, 16), (9, 16), (4, 20)), ("linea", (8, 9), (16, 9)),
             ("linea", (8, 12), (13, 12))),
    "rutinas": (("circulo", 12, 12, 8), ("linea", (12, 7), (12, 12), (15, 14)), ("linea", (12, 1.5), (12, 4)),
                ("linea", (12, 20), (12, 22.5))),
    "juegos": (("cerrada", (6, 8), (18, 8), (20.5, 16.5), (17.5, 18.5), (14, 15.5), (10, 15.5), (6.5, 18.5),
                (3.5, 16.5)), ("linea", (8, 10.5), (8, 13.5)), ("linea", (6.5, 12), (9.5, 12)),
               ("punto", 16, 11), ("punto", 17.8, 13)),
    "tele": (("rect", 3, 5, 21, 17), ("linea", (8, 21), (16, 21)), ("linea", (12, 17), (12, 21))),
    "camaras": (("cerrada", (3, 8), (15, 8), (15, 17), (3, 17)), ("cerrada", (15, 11), (21, 8), (21, 17), (15, 14)),
                ("circulo", 7, 12.5, 1.6)),
    # AURA (2026-12-15): un foco con rayos.
    "aura": (("arco", 6, 3, 18, 15, 140, 400), ("linea", (8.2, 13.4), (9.5, 17)), ("linea", (15.8, 13.4), (14.5, 17)),
             ("linea", (9.5, 17), (14.5, 17)), ("linea", (10, 20), (14, 20)), ("linea", (2, 9), (3.5, 9)),
             ("linea", (20.5, 9), (22, 9)), ("linea", (4, 2.5), (5, 3.5)), ("linea", (20, 2.5), (19, 3.5))),
    "claude": (("linea", (12, 3), (12, 21)), ("linea", (3, 12), (21, 12)), ("linea", (5.6, 5.6), (18.4, 18.4)),
               ("linea", (18.4, 5.6), (5.6, 18.4))),
    "sistema": (("rect", 6, 6, 18, 18), ("rect", 9.5, 9.5, 14.5, 14.5), ("linea", (9, 2), (9, 6)),
                ("linea", (15, 2), (15, 6)), ("linea", (9, 18), (9, 22)), ("linea", (15, 18), (15, 22)),
                ("linea", (2, 9), (6, 9)), ("linea", (2, 15), (6, 15)), ("linea", (18, 9), (22, 9)),
                ("linea", (18, 15), (22, 15))),
    "programas": (("cerrada", (12, 3), (20, 7.5), (20, 16.5), (12, 21), (4, 16.5), (4, 7.5)),
                  ("linea", (4, 7.5), (12, 12), (20, 7.5)), ("linea", (12, 12), (12, 21))),
    "mensajeria": (("rect", 3, 5, 21, 19), ("linea", (3, 7), (12, 13), (21, 7))),
    "tareas": (("linea", (9, 6), (20, 6)), ("linea", (9, 12), (20, 12)), ("linea", (9, 18), (20, 18)),
               ("linea", (3.5, 6), (4.5, 7), (6.5, 5)), ("linea", (3.5, 12), (4.5, 13), (6.5, 11)),
               ("punto", 5, 18)),
    # HOME LAB (2026-12-06): tres nodos unidos.
    "red": (("circulo", 12, 5, 2.5), ("circulo", 5, 19, 2.5), ("circulo", 19, 19, 2.5), ("linea", (12, 7.5), (12, 12)),
            ("linea", (12, 12), (6.5, 17)), ("linea", (12, 12), (17.5, 17))),
    # Sonido (2026-12-09): un parlante con ondas.
    "sonido": (("cerrada", (3, 9.5), (7, 9.5), (12, 5), (12, 19), (7, 14.5), (3, 14.5)),
               ("arco", 10, 8, 18, 16, 300, 60), ("arco", 9, 4.5, 22, 19.5, 300, 60)),
    "ajustes": (("linea", (3, 6), (14, 6)), ("linea", (18, 6), (21, 6)), ("linea", (3, 12), (8, 12)),
                ("linea", (12, 12), (21, 12)), ("linea", (3, 18), (16, 18)), ("circulo", 16, 6, 2),
                ("circulo", 10, 12, 2), ("circulo", 18, 18, 2)),
    # Ajustes en tarjetas (2026-12-31).
    "mano": (("linea", (8, 14), (8, 6.5)), ("linea", (11, 11.5), (11, 4)), ("linea", (14, 11.5), (14, 4.5)), ("linea", (17, 13), (17, 7)),
             ("linea", (8, 14), (5.5, 11.5), (4, 12.5), (7.5, 18), (10, 20.5), (14, 20.5), (17, 17.5), (17, 13))),
    "paleta": (("arco", 3, 3, 21, 21, 90, 385), ("linea", (12, 21), (13.5, 19.5), (13, 17), (15, 15.5), (19.5, 15.8)),
               ("punto", 7.5, 12), ("punto", 9.5, 8), ("punto", 14, 7.5)),
    "vinculo": (("linea", (9, 15), (15, 9)), ("linea", (11, 8), (13.5, 5.5), (16, 5), (18.5, 7.5), (18.5, 10), (16, 13)),
                ("linea", (13, 16), (10.5, 18.5), (8, 19), (5.5, 16.5), (5.5, 14), (8, 11))),
    "encendido": (("arco", 4, 5, 20, 21, 305, 235), ("linea", (12, 3), (12, 12))),
    "lupa": (("circulo", 10.5, 10.5, 6.5), ("linea", (15.5, 15.5), (20.5, 20.5))),
    "deshacer": (("linea", (8, 5), (4, 9), (8, 13)), ("linea", (4, 9), (14, 9)), ("arco", 9, 9, 19, 19, 270, 90), ("linea", (14, 19), (10, 19))),
    "documento": (("cerrada", (5, 3), (14, 3), (19, 8), (19, 21), (5, 21)), ("linea", (14, 3), (14, 8), (19, 8)), ("linea", (8.5, 13), (15.5, 13)),
                  ("linea", (8.5, 17), (13, 17))),
    "codigo": (("linea", (8, 7), (3, 12), (8, 17)), ("linea", (16, 7), (21, 12), (16, 17))),
    "bajar": (("linea", (12, 4), (12, 15)), ("linea", (7, 10.5), (12, 15.5), (17, 10.5)), ("linea", (4, 20), (20, 20))),
    "sol": (("circulo", 12, 12, 4), ("linea", (12, 2), (12, 5)), ("linea", (12, 19), (12, 22)), ("linea", (2, 12), (5, 12)), ("linea", (19, 12), (22, 12)),
            ("linea", (5, 5), (7, 7)), ("linea", (17, 17), (19, 19)), ("linea", (19, 5), (17, 7)), ("linea", (7, 17), (5, 19))),
    "campana_linea": (("arco", 6, 4, 18, 16, 180, 360), ("linea", (6, 10), (6, 17), (4.5, 18.5), (19.5, 18.5), (18, 17), (18, 10)), ("linea", (10.5, 21), (13.5, 21))),
    "actualizar": (("arco", 4, 4, 20, 20, 330, 270), ("linea", (12, 1), (16, 4), (12, 7.5))),
    "celular": (("rect_redondo", 7, 2.5, 17, 21.5, 2), ("linea", (11, 18), (13, 18))),
    "mundo": (("circulo", 12, 12, 9), ("linea", (3, 12), (21, 12)), ("arco", 8, 3, 16, 21, 0, 360)),
    "info": (("circulo", 12, 12, 9), ("linea", (12, 11), (12, 17)), ("punto", 12, 7.5)),
    "mas": (("linea", (12, 5), (12, 19)), ("linea", (5, 12), (19, 12))),
    "copiar": (("rect", 8, 8, 20, 20), ("linea", (16, 4), (4, 4), (4, 16))),
    "mic": (("rect_redondo", 9, 3, 15, 14, 3), ("arco", 5, 4, 19, 18, 0, 180), ("linea", (12, 18), (12, 21))),
    "enviar": (("linea", (4, 12), (18, 12)), ("linea", (13, 6), (19, 12), (13, 18))),
    # Tarjetas del inicio (2026-12-04, diseño «Puente de mando»).
    "auriculares": (("arco", 4, 4, 20, 20, 180, 360), ("linea", (4, 12), (4, 15)), ("linea", (20, 12), (20, 15)),
                    ("rect_redondo", 3.5, 14, 7.5, 20.5, 1.5), ("rect_redondo", 16.5, 14, 20.5, 20.5, 1.5)),
    "calendario": (("rect_redondo", 4, 5.5, 20, 20, 2), ("linea", (4, 10), (20, 10)), ("linea", (8, 3), (8, 7)),
                   ("linea", (16, 3), (16, 7))),
    "servidor": (("rect_redondo", 4, 4, 20, 10, 1.5), ("rect_redondo", 4, 14, 20, 20, 1.5), ("punto", 8, 7),
                 ("punto", 8, 17)),
    "musica": (("linea", (9, 17.5), (9, 6), (20, 4), (20, 15.5)), ("circulo", 6.5, 17.5, 2.6),
               ("circulo", 17.5, 15.5, 2.6)),
    # Ubicar el widget de juegos (2026-12-14): una pantalla con el widget arriba, en el medio o abajo.
    "pos_arriba": (("rect_redondo", 2.5, 4, 21.5, 20, 2), ("rect", 8, 7, 16, 9.5)),
    "pos_centro": (("rect_redondo", 2.5, 4, 21.5, 20, 2), ("rect", 8, 10.75, 16, 13.25)),
    "pos_abajo": (("rect_redondo", 2.5, 4, 21.5, 20, 2), ("rect", 8, 14.5, 16, 17)),
    # Botones sobre el video de una cámara ampliada (2026-12-14). Escuchar y hablar usan «auriculares» y «mic».
    "luz": (("arco", 6, 3, 18, 15, 135, 45), ("linea", (7.8, 13.2), (9, 16.5), (15, 16.5), (16.2, 13.2)),
            ("linea", (9.5, 19), (14.5, 19)), ("linea", (10.5, 21.5), (13.5, 21.5))),
    "foto": (("cerrada", (3, 8), (7.5, 8), (9, 5.5), (15, 5.5), (16.5, 8), (21, 8), (21, 19), (3, 19)),
             ("circulo", 12, 13, 3.5)),
    "lentes": (("rect_redondo", 4, 3.5, 20, 11, 1.5), ("rect_redondo", 4, 13, 20, 20.5, 1.5)),
    "sirena": (("arco", 6, 7, 18, 19, 180, 360), ("linea", (6, 13), (6, 18)), ("linea", (18, 13), (18, 18)),
               ("linea", (4, 18), (20, 18)), ("linea", (12, 2), (12, 4.5)), ("linea", (4.5, 5), (6.3, 6.8)),
               ("linea", (19.5, 5), (17.7, 6.8))),
    # Rutinas en tarjetas (2027-01-02).
    "enchufe": (("linea", (9, 3), (9, 8)), ("linea", (15, 3), (15, 8)), ("cerrada", (6, 8), (18, 8), (18, 13), (15, 17), (9, 17), (6, 13)),
                ("linea", (12, 17), (12, 21.5))),
    "ventana": (("rect", 3, 5, 21, 19), ("linea", (3, 9), (21, 9))),
    "usb": (("linea", (12, 20), (12, 3)), ("linea", (9, 6), (12, 3), (15, 6)), ("linea", (12, 16), (7, 13), (7, 10)),
            ("linea", (12, 14), (17, 11), (17, 8)), ("circulo", 12, 20.5, 1.2)),
    "despues": (("linea", (3, 12), (16, 12)), ("linea", (11, 7), (16, 12), (11, 17)), ("linea", (20.5, 5), (20.5, 19))),
}


def _rgba(color: str) -> tuple[int, int, int, int]:
    color = color.lstrip("#")
    return int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16), 255


def imagen(nombre: str, color: str, tamano: int = 20):
    """Imagen PIL RGBA del ícono ``nombre`` en ``color`` («#RRGGBB»), de ``tamano`` px."""
    from PIL import Image, ImageDraw

    lado = tamano * ESCALA
    k = lado / 24
    grosor = max(1, round(GROSOR * k))
    tinta = _rgba(color)
    lienzo = Image.new("RGBA", (lado, lado), (0, 0, 0, 0))
    dibujo = ImageDraw.Draw(lienzo)

    def p(x: float, y: float) -> tuple[float, float]:
        return x * k, y * k

    def redondear(puntos) -> None:  # uniones redondeadas, como stroke-linejoin: round
        r = grosor / 2
        for x, y in puntos:
            dibujo.ellipse((x - r, y - r, x + r, y + r), fill=tinta)

    for figura in FIGURAS[nombre]:
        tipo, *datos = figura
        if tipo in ("linea", "cerrada"):
            puntos = [p(*punto) for punto in datos]
            if tipo == "cerrada":
                puntos.append(puntos[0])
            dibujo.line(puntos, fill=tinta, width=grosor)
            redondear(puntos)
        elif tipo == "rect":
            x0, y0, x1, y1 = datos
            dibujo.rectangle((*p(x0, y0), *p(x1, y1)), outline=tinta, width=grosor)
        elif tipo == "rect_redondo":
            x0, y0, x1, y1, radio = datos
            dibujo.rounded_rectangle((*p(x0, y0), *p(x1, y1)), radius=radio * k, outline=tinta, width=grosor)
        elif tipo == "circulo":
            cx, cy, r = datos
            dibujo.ellipse((*p(cx - r, cy - r), *p(cx + r, cy + r)), outline=tinta, width=grosor)
        elif tipo == "punto":
            cx, cy = datos
            r = 1.0
            dibujo.ellipse((*p(cx - r, cy - r), *p(cx + r, cy + r)), fill=tinta)
        elif tipo == "arco":
            x0, y0, x1, y1, desde, hasta = datos
            dibujo.arc((*p(x0, y0), *p(x1, y1)), desde, hasta, fill=tinta, width=grosor)
        else:
            raise ValueError(f"Figura desconocida en el ícono {nombre}: {tipo}")
    return lienzo.resize((tamano, tamano), Image.LANCZOS)


class Iconos:
    """Caché de ``PhotoImage`` por (nombre, color, tamaño): Tk necesita que la referencia viva
    mientras el botón muestra la imagen."""

    def __init__(self, master) -> None:
        self.master = master
        self._cache: dict[tuple[str, str, int], object] = {}

    def foto(self, nombre: str, color: str, tamano: int = 20):
        clave = (nombre, color.upper(), tamano)
        if clave not in self._cache:
            from PIL import ImageTk

            self._cache[clave] = ImageTk.PhotoImage(imagen(nombre, color, tamano), master=self.master)
        return self._cache[clave]
