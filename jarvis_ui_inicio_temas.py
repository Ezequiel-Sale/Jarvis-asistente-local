"""Los temas del Inicio (2026-12-31, pedido del usuario; diseños en el lienzo «Inicio de Jarvis: temáticas»).

Se eligen en Ajustes → Apariencia → «Tema de inicio». Todos muestran lo mismo: cambia la idea, no solo los colores. Lo común
(medidas, datos, zonas que se tocan) está en ``jarvis_ui_inicio_base``; acá, cada tema es una clase con sus colores, sus
letras y su ``dibujar``, en las unidades del diseño (960×1010; ``self.W`` y ``self.H`` si la ventana da para más).
``puente`` es el Inicio de siempre (``jarvis_ui_inicio.Inicio``).
"""

from __future__ import annotations

import logging
import math

from jarvis_ui_inicio_base import SECCIONES, InicioTema, Modelo

PREFERENCIA = "tema_inicio"
POR_DEFECTO = "orbita"  # el que eligió el usuario
PUENTE = "puente"


def _mezcla(a: str, b: str, k: float) -> str:
    x, y = (tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in (a, b))
    return "#%02x%02x%02x" % tuple(round(p + (q - p) * k) for p, q in zip(x, y))


class _Comun(InicioTema):
    """Atajos que usan varios temas."""

    def a_la_derecha(self, x: float, piezas, hueco: float = 10) -> list[tuple[str, float, float]]:
        """[(nombre, x, ancho)] de derecha a izquierda, terminando en ``x``."""
        salida = []
        for nombre, ancho in reversed(piezas):
            x -= ancho
            salida.append((nombre, x, ancho))
            x -= hueco
        return salida

    def dock(self, x: float, y: float, ancho: float, alto: float, hueco: float = 0):
        """(clave, texto, x, ancho) de cada sección, y su zona."""
        n = len(SECCIONES)
        w = (ancho - hueco * (n - 1)) / n
        for i, (clave, texto) in enumerate(SECCIONES):
            cx = x + i * (w + hueco)
            self.zona(clave, cx, y, w, alto)
            yield clave, texto, cx, w

    def datos_maquina(self, m: Modelo):
        return (("VRAM", m.vram, m.vram_alerta), ("Pico GPU", m.pico, m.pico_alerta), ("Encendida", m.encendida, False), ("IA", m.ia, False))

    def datos_tiempo(self, m: Modelo):
        filas = [("Sensación", f"{m.sensacion} °C" if m.sensacion else ""), ("Lluvia", "" if m.lluvia is None else f"{m.lluvia} %"),
                 ("Mín. y máx.", f"{m.minima}° y {m.maxima}°" if m.minima and m.maxima else ""), ("Humedad", f"{m.humedad} %" if m.humedad else ""),
                 ("Viento", f"{m.viento} km/h" if m.viento else "")]
        return [f for f in filas if f[1]]

    def sol_texto(self, m: Modelo) -> tuple[str, str]:
        if not m.sol:
            return "", ""
        return (m.sol[0], m.sol[1]) if m.de_dia else (m.sol[1], m.sol[0])

    def discos(self, m: Modelo, entran: int) -> list:
        """Los que entran; si hay más, los más llenos (en su orden)."""
        if len(m.discos) <= entran:
            return m.discos
        llenos = sorted(m.discos, key=lambda d: -d.pct)[:entran]
        return [d for d in m.discos if d in llenos]

    def que_entre(self, texto: str, tam: float, ancho: float, fam: str = "texto", negrita: bool = False) -> float:
        """El tamaño, de ``tam`` a la mitad, con el que ``texto`` entra en ``ancho``."""
        medida = self.medir(texto, tam, fam, negrita)
        return tam if medida <= ancho else max(tam / 2, tam * ancho / medida * 0.98)

    def pct(self, valor: int | None) -> float:
        return max(0.0, min(1.0, (valor or 0) / 100))

    def volumen_texto(self, m: Modelo) -> str:
        return "--" if m.volumen is None else f"{m.volumen} %"


# --- 1 · Órbita: futurista. La hora en el centro y CPU, GPU y RAM girando alrededor -------------------------

class Orbita(_Comun):
    FONDO, TINTA, ALERTA, REALCE = "#0A1018", "#EAF3FA", "#FF7F4D", "#8CC8F0"
    HIELO, TENUE, LINEA, PANEL_O = "#8CC8F0", "#8A9DB0", "#22344A", "#12202F"
    ESTADO_NORMAL = "#8CC8F0"
    LETRAS = {"texto": ("Chakra Petch", "Bahnschrift", "Segoe UI")}

    def _titulo(self, x, y, texto):
        self.t(x, y, texto, 17, self.HIELO, b=True)

    def _fila(self, x, y, w, nombre, valor, alerta=False):
        n = self.t(x, y, nombre, 15, self.TENUE)
        self.t(x + w, y, valor, 15, self.ALERTA if alerta else self.TINTA, b=True, ancla="e", ancho=w - n - 8)
        self.l(x, y + 21, x + w, y + 21, color=self.LINEA)

    def dibujar(self, m: Modelo) -> None:
        W, H, M = self.W, self.H, 28
        # Cabecera
        x = M + self.t(M, 46, "J.A.R.V.I.S.", 21, b=True) + 12
        self.poner_orbe(x + 23, 46)
        x += 58
        a = self.medir("AURA", 15, negrita=True)
        ancho = a + self.medir(m.texto_luces, 14) + 52
        self.r(x, 24, ancho, 44, self.PANEL_O)
        self.disco(x + 20, 46, 6.5, m.luces[2] or "", "" if m.luces[2] else self.HIELO, 1.5)
        self.t(x + 34, 46, "AURA", 15, b=True)
        self.t(x + 40 + a, 46, m.texto_luces, 14, self.TENUE)
        self.zona("aura", x, 24, ancho, 44)
        x += ancho
        textos = {"comandos": "Comandos", "compacto": "Compacto"}
        fin = W - M
        for nombre, bx, bw in self.a_la_derecha(fin, [(n, self.medir(s, 14) + 28) for n, s in textos.items()] + [("campana", 44)]):
            self.r(bx, 24, bw, 44, "", self.LINEA)
            if nombre == "campana":
                self.simbolo("campana", bx + 22, 46, 21, self.HIELO)
                if m.avisos:
                    aw = self.medir(m.texto_avisos, 12, negrita=True) + 9
                    self.r(bx + 51 - aw, 17, aw, 18, self.ALERTA)
                    self.t(bx + 51 - aw / 2, 26, m.texto_avisos, 12, "#1C0A02", b=True, ancla="center")
            else:
                self.t(bx + bw / 2, 46, textos[nombre], 14, ancla="center")
            self.zona(nombre, bx, 24, bw, 44)
            fin = bx
        self.poner_estado(x + 14, 46, fin - x - 28, 14, ancla="center")

        y_dock = H - 84
        y_sec = y_dock - 188
        # El instrumento
        D = min(620, W - 2 * M - 404, y_sec - 100)
        k, cx, cy = D / 500, W / 2, (86 + y_sec) / 2 + 4
        self.figura(("orbita", m.ram.pct, m.cpu.pct, m.gpu.pct, m.ram.alerta, m.cpu.alerta, m.gpu.alerta), cx - D / 2, cy - D / 2, D, D, lambda d, q: self._anillos(d, q * k, m))
        for uso, nombre, radio in ((m.ram, "RAM", 204), (m.cpu, "CPU", 180), (m.gpu, "GPU", 156)):
            ty = cy - radio * k
            v = self.t(cx - 10 * k, ty, uso.texto, 16 * min(k, 1.15), self.ALERTA if uso.alerta else self.TINTA, b=True, ancla="e")
            self.t(cx - 18 * k - v, ty, f"{nombre} · {uso.detalle}", 14 * min(k, 1.15), self.TENUE, ancla="e")
        self.t(cx, cy - 62 * k, m.saludo, self.que_entre(m.saludo, 17 * k, 214 * k), self.HIELO, ancla="center", ancho=236 * k)
        self.t(cx, cy - 6 * k, m.hora, 84 * k, b=True, ancla="center")
        self.t(cx, cy + 52 * k, m.dia, 14 * k, self.TENUE, ancla="center")
        self.t(cx, cy + 71 * k, m.fecha.removeprefix(m.dia).strip(), 14 * k, self.TENUE, ancla="center")
        # Alas
        aw = min(290, (W - 2 * M - D) / 2 - 2)
        izq, der = max(M, cx - D / 2 - aw - 40), min(W - M - aw, cx + D / 2 + 40)
        y = cy - 238
        self._titulo(izq, y, "Sistema")
        y += 38
        for nombre, valor, alerta in self.datos_maquina(m):
            self._fila(izq, y, aw, nombre, valor, alerta)
            y += 44
        y += 24
        self._titulo(izq, y, "Discos")
        discos = self.discos(m, 5)
        for i, d in enumerate(discos):
            w = aw / len(discos)
            dx, col = izq + w * (i + 0.5), self.ALERTA if d.alerta else self.HIELO
            self.t(dx, y + 34, f"{d.pct} %", 15, self.ALERTA if d.alerta else self.TINTA, b=True, ancla="center")
            self.r(dx - 17, y + 50, 34, 146, self.LINEA)
            alto = 146 * d.pct / 100
            self.r(dx - 17, y + 196 - alto, 34, alto, col)
            self.t(dx, y + 211, d.unidad, 15, ancla="center")
            self.t(dx, y + 230, d.libre, 12, self.TENUE, ancla="center")
            self.zona(f"disco {d.unidad}", dx - w / 2 + 2, y + 22, w - 4, 220)
        y = cy - 232
        self._titulo(der, y, "Afuera")
        if m.hay_clima:
            g = self.t(der, y + 48, f"{m.grados}°", 56, b=True)
            self.t(der + g + 10, y + 60, m.cielo, 15, ancho=aw - g - 10)
        else:
            self.t(der, y + 48, "Sin datos del clima", 17, ancho=aw)
        self.arco_sol(der, y + 86, aw, 92, self.LINEA, self.ALERTA if m.de_dia else self.TINTA, m)
        uno, dos = self.sol_texto(m)
        self.t(der, y + 190, uno, 14, self.TENUE)
        self.t(der + aw, y + 190, dos, 14, self.TENUE, ancla="e")
        y += 232
        for nombre, valor in self.datos_tiempo(m)[-4:]:
            self._fila(der, y, aw, nombre, valor)
            y += 44
        self.r(der, y - 8, aw, 48, self.ALERTA)
        texto = "Escuchar resumen"
        tw = self.medir(texto, 15, negrita=True)
        self.simbolo("play", der + (aw - tw) / 2 - 8, y + 16, 16, "#1C0A02")
        self.t(der + (aw - tw) / 2 + 8, y + 16, texto, 15, "#1C0A02", b=True)
        self.zona("resumen", der, y - 8, aw, 48)
        # Abajo: servicios, sonido, auriculares y próximo
        T, col = W - 2 * M, self.LINEA
        self.l(M, y_sec, W - M, y_sec, color=col)
        self.l(M, y_sec + 172, W - M, y_sec + 172, color=col)
        cortes = [M, M + T * 0.265, M + T * 0.585, M + T * 0.785, W - M]
        for c in cortes[1:4]:
            self.l(c, y_sec, c, y_sec + 172, color=col)
        ty = y_sec + 30
        self._titulo(M, ty, f"Servicios, {m.activos} de {len(m.servicios)}")
        w = (cortes[1] - M - 10) / 2
        for i, (nombre, ok) in enumerate(m.servicios):
            sx, sy = M + (i % 2) * w, ty + 34 + (i // 2) * 28
            color = self.HIELO if ok else (self.ALERTA if ok is False else self.TENUE)
            self.poligono(sx + 6, sy - 6, sx + 12, sy, sx + 6, sy + 6, sx, sy, color=color)
            if not ok:
                self.poligono(sx + 6, sy - 4, sx + 10, sy, sx + 6, sy + 4, sx + 2, sy, color=self.FONDO)
            self.t(sx + 19, sy, nombre, 14, self.TINTA if ok else color, ancho=w - 22)
        x, w = cortes[1] + 16, cortes[2] - cortes[1] - 32
        self._titulo(x, ty, self.cortar(m.rotulo_sonido, w, 17, negrita=True))
        self.poner_titulo(x, ty + 28, w, 16, m.titulo)
        self.t(x, ty + 50, m.artista, 14, self.TENUE, ancho=w)
        for i, (nombre, s) in enumerate((("anterior", "anterior"), ("pausa", "pausa" if m.reproduciendo else "play"), ("siguiente", "siguiente"))):
            bx = x + i * 50
            if i == 1:
                self.r(bx, ty + 66, 44, 44, self.HIELO)
            self.simbolo(s, bx + 22, ty + 88, 19, self.FONDO if i == 1 else self.TINTA)
            self.zona(nombre, bx, ty + 66, 44, 44)
        tv = self.medir("100 %", 14)
        vx, vw = x + 160, w - 160 - tv - 10
        self.r(vx, ty + 86, vw, 4, self.LINEA)
        self.r(vx, ty + 86, vw * self.pct(m.volumen), 4, self.HIELO)
        self.disco(vx + vw * self.pct(m.volumen), ty + 88, 6, self.TINTA)
        self.zona_volumen(vx, ty + 74, vw, 28)
        self.t(x + w, ty + 88, self.volumen_texto(m), 14, ancla="e")
        self.zona_silencio(x + w - tv, ty + 74, tv, 28)
        x, w = cortes[2] + 16, cortes[3] - cortes[2] - 28
        self._titulo(x, ty, "Auriculares")
        self.t(x, ty + 28, "Logitech G533", 16, ancho=w)
        self.t(x, ty + 50, m.auriculares.capitalize(), 14, self.TENUE)
        if m.bateria is not None:
            self.r(x, ty + 72, w, 8, self.LINEA)
            self.r(x, ty + 72, w * m.bateria / 100, 8, self.ALERTA if m.bateria <= 15 else self.HIELO)
            self.t(x, ty + 96, f"Batería {m.bateria} %", 14)
        x, w = cortes[3] + 16, W - M - cortes[3] - 16
        self._titulo(x, ty, "Próximo")
        y = self.parrafo(x, ty + 28, w, m.proximo, 16, 20, maximo=2)
        resto = m.proximo_resto or ([] if m.proximo != "Nada programado" else ["Probá «recordame en 20 minutos…»"])
        for linea in resto[:2]:
            y = self.parrafo(x, y + 2, w, linea, 13, 17, self.TENUE, maximo=2 if len(resto) == 1 else 1)
        for clave, texto, dx, dw in self.dock(M, y_dock, T, 64, 6):
            self.l(dx, y_dock, dx + dw, y_dock, color=self.LINEA, g=2)
            self.icono(clave, dx + dw / 2, y_dock + 22, 22, self.HIELO)
            self.t(dx + dw / 2, y_dock + 47, texto, 13, self.TENUE, ancla="center", ancho=dw)

    def _anillos(self, d, k: float, m: Modelo) -> None:
        c = 250 * k
        for i in range(101):  # las marcas, sin el cuarto donde van los nombres
            a = math.radians(i * 3 - 90)
            grande = i % 10 == 0
            r0, r1 = (224 if grande else 235) * k, 246 * k
            d.line((c + r0 * math.cos(a), c + r0 * math.sin(a), c + r1 * math.cos(a), c + r1 * math.sin(a)),
                   fill=self.HIELO if grande else "#33506B", width=max(1, round((2 if grande else 1) * k)))
        for radio, uso in ((204, m.ram), (180, m.cpu), (156, m.gpu)):
            r = (radio + 7) * k
            caja = (c - r, c - r, c + r, c + r)
            d.arc(caja, -90, 180, fill=self.LINEA, width=round(14 * k))
            if uso.pct:
                d.arc(caja, -90, -90 + 270 * uso.pct / 100, fill=self.ALERTA if uso.alerta else self.HIELO, width=round(14 * k))
        r = 132 * k
        d.ellipse((c - r, c - r, c + r, c + r), fill="#0E1824", outline=self.LINEA, width=max(1, round(k)))


# --- 2 · Fósforo: una terminal ámbar. Todo son letras y bloques --------------------------------------------

_PUNTOS = {"0": "01110 10001 10011 10101 11001 10001 01110", "1": "00100 01100 00100 00100 00100 00100 01110",
           "2": "01110 10001 00001 00110 01000 10000 11111", "3": "11110 00001 00001 01110 00001 00001 11110",
           "4": "00010 00110 01010 10010 11111 00010 00010", "5": "11111 10000 11110 00001 00001 10001 01110",
           "6": "00110 01000 10000 11110 10001 10001 01110", "7": "11111 00001 00010 00100 01000 01000 01000",
           "8": "01110 10001 10001 01110 10001 10001 01110", "9": "01110 10001 10001 01111 00001 00010 01100",
           ":": "0 0 1 0 1 0 0", "-": "00000 00000 00000 01110 00000 00000 00000"}


class Fosforo(_Comun):
    FONDO, TINTA, ALERTA, REALCE = "#190F03", "#FFB43A", "#FFE0A3", "#FFE0A3"
    SUAVE, APAGADO, CLARO = "#C98A2B", "#5C3C0E", "#FFE0A3"
    LETRAS = {"texto": ("JetBrains Mono", "Cascadia Mono", "Consolas")}

    def _caja(self, x, y, w, h, titulo):
        self.r(x, y, w, h, "", self.SUAVE, 2)
        tw = self.medir(titulo, 16, negrita=True)
        self.r(x + 14, y - 8, tw + 16, 18, self.FONDO)
        self.t(x + 22, y + 1, titulo, 16, b=True)

    def _barra(self, x, y, w, pct, n=20):
        paso, llenos = w / n, round(self.pct(pct) * n)
        for i in range(n):
            self.r(x + i * paso, y - 8, paso - 1, 16, self.TINTA if i < llenos else self.APAGADO)

    def _dato(self, x, y, w, a, b, color=None):
        n, v = self.medir(a, 15), self.medir(b, 15)
        self.t(x, y, a, 15)
        self.t(x + w, y, b, 15, color, ancla="e", ancho=w - n - 10)
        libre = w - n - v - 20
        if libre > 12:
            self.l(x + n + 10, y + 5, x + n + 10 + libre, y + 5, color="#7A5116", punteada=(1, max(3, round(6 * self.s))))

    def _boton(self, nombre, x, y, w, h, texto, lleno=False):
        self.r(x, y, w, h, self.TINTA if lleno else "", self.TINTA if lleno else self.SUAVE, 2)
        self.t(x + w / 2, y + h / 2, texto, 15, self.FONDO if lleno else self.TINTA, b=lleno, ancla="center")
        self.zona(nombre, x, y, w, h)

    def dibujar(self, m: Modelo) -> None:
        W, H, M = self.W, self.H, 30
        x = M + self.t(M, 48, "J.A.R.V.I.S.", 20, b=True) + 10
        self.poner_orbe(x + 23, 48)
        x += 56
        a = self.t(x, 48, "AURA", 15, b=True)
        b = self.t(x + a + 9, 48, m.texto_luces, 15)
        self.zona("aura", x - 6, 26, a + b + 21, 44)
        avisos = f"Avisos {m.texto_avisos}" if m.avisos else "Avisos"
        textos = {"comandos": "Comandos", "compacto": "Compacto", "campana": avisos}
        for nombre, bx, bw in self.a_la_derecha(W - M, [(n, self.medir(s, 15, negrita=n == "campana") + 30) for n, s in textos.items()], 14):
            self._boton(nombre, bx, 26, bw, 44, textos[nombre], nombre == "campana" and m.avisos > 0)
        self.r(M, 84, W - 2 * M, 40, self.TINTA)
        self.poner_estado(M + 16, 104, W - 2 * M - 32, 15, fondo=self.TINTA, color=self.FONDO, alerta="#8C1D00", b=True)
        self.t(M, 182, m.saludo + ".", self.que_entre(m.saludo + ".", 34, W - 2 * M - 345), self.CLARO, ancho=W - 2 * M - 340)
        self.t(M, 218, m.fecha, 15)
        ancho = sum(len(_PUNTOS[c].split()[0]) + 1 for c in m.hora) - 1
        x = W - M - ancho * 13
        for c in m.hora:
            filas = _PUNTOS[c].split()
            for j, fila in enumerate(filas):
                for i, punto in enumerate(fila):
                    if punto == "1":
                        self.r(x + i * 13, 138 + j * 13, 11, 11, self.TINTA)
            x += (len(filas[0]) + 1) * 13
        # Cajas
        y_dock = H - 130
        A = (W - 2 * M - 24) / 2
        x1, x2, y1 = M, M + A + 24, 246
        extra = max(0.0, y_dock - 14 - y1 - 620) / 3
        h1, h2, h3 = 266 + extra, 144 + extra, 156 + extra
        y2, y3 = y1 + h1 + 27, y1 + h1 + h2 + 54
        self._caja(x1, y1, A, h1, "Sistema")
        ix, iw, y = x1 + 20, A - 40, y1 + 33
        for nombre, uso in (("CPU", m.cpu), ("GPU", m.gpu), ("RAM", m.ram)):
            detalle = f"{uso.texto} {uso.detalle}" if uso.pct is not None else "sin dato"
            self.t(ix, y, nombre, 15)
            self._barra(ix + 52, y, min(420, iw - 52 - 168), uso.pct)
            self.t(ix + iw, y, detalle, 15, self.CLARO if uso.alerta else None, ancla="e", ancho=162)
            y += 25
        y += 12
        for nombre, valor, alerta in self.datos_maquina(m):
            self._dato(ix, y, iw, nombre, valor + (" !!" if alerta else ""), self.CLARO if alerta else None)
            y += 25
        self._caja(x2, y1, A, h1, "El tiempo")
        ix, y = x2 + 20, y1 + 34
        self.t(ix, y, f"{m.grados} °C, {m.cielo}" if m.hay_clima else m.cielo, 20, self.CLARO, ancho=iw)
        y += 28
        for nombre, valor in self.datos_tiempo(m):
            self._dato(ix, y, iw, nombre, valor, self.CLARO if nombre == "Lluvia" and (m.lluvia or 0) >= 60 else None)
            y += 24
        if m.sol:
            self._dato(ix, y, iw, "Sol", f"{m.sol[0]} a {m.sol[1]}")
        self._boton("resumen", ix, y1 + h1 - 60, iw, 44, "> Escuchar el resumen", True)
        self._caja(x1, y2, A, h2, "Discos")
        ix, y = x1 + 20, y2 + 33
        paso = min(25, (h2 - 40) / max(1, len(self.discos(m, 5))))
        for d in self.discos(m, 5):
            self.t(ix, y, d.unidad, 15)
            self._barra(ix + 52, y, min(420, iw - 52 - 168), d.pct)
            self.t(ix + iw, y, f"{d.pct} % {d.libre}", 15, self.CLARO if d.alerta else None, ancla="e")
            self.zona(f"disco {d.unidad}", ix - 6, y - paso / 2, iw + 12, paso)
            y += paso
        llenos = [d.unidad for d in m.discos if d.alerta]
        if llenos and len(m.discos) <= 3:
            self.t(ix, y + 5, f"!! {' y '.join(llenos)} casi {'llenos' if len(llenos) > 1 else 'lleno'}", 15, self.CLARO)
        self._caja(x2, y2, A, h2, f"Servicios: {m.activos} de {len(m.servicios)}")
        ix, y = x2 + 20, y2 + 33
        for i, (nombre, ok) in enumerate(m.servicios):
            marca = "*" if ok else ("!" if ok is False else " ")
            self.t(ix + (i % 2) * iw / 2, y + (i // 2) * 25, f"[{marca}] {nombre}", 15, None if ok else (self.CLARO if ok is False else self.SUAVE), ancho=iw / 2 - 8)
        self.t(ix, y + 81, "[*] activo  [ ] apagado", 15, self.SUAVE)
        self._caja(x1, y3, A, h3, self.cortar(m.rotulo_sonido, A - 60, 16, negrita=True))
        ix, y = x1 + 20, y3 + 33
        self.poner_titulo(ix, y, iw, 15, m.titulo, color=self.CLARO)
        self.t(ix, y + 24, m.artista, 15, self.SUAVE, ancho=iw)
        bx = ix
        for nombre, texto in (("anterior", "<<"), ("pausa", "Pausa" if m.reproduciendo else "Play"), ("siguiente", ">>")):
            bw = self.medir(texto, 15) + 30
            self._boton(nombre, bx, y + 44, bw, 44, texto)
            bx += bw + 9
        tv = self.t(ix + iw, y + 66, self.volumen_texto(m), 15, ancla="e")
        self.zona_silencio(ix + iw - tv - 4, y + 48, tv + 8, 36)
        vw = min(200, ix + iw - 62 - bx - 40)
        self.t(ix + iw - 62 - vw - 8, y + 66, "Vol", 15, ancla="e")
        self._barra(ix + iw - 62 - vw, y + 66, vw, m.volumen, 10)
        self.zona_volumen(ix + iw - 62 - vw, y + 50, vw, 32)
        h4 = (h3 - 26) / 2
        self._caja(x2, y3, A, h4, "Auriculares")
        bateria = f", batería {m.bateria} %" if m.bateria is not None else ""
        self.t(x2 + 20, y3 + h4 / 2 + 4, f"Logitech G533: {m.auriculares}{bateria}", 15, ancho=iw)
        self._caja(x2, y3 + h4 + 26, A, h4, "Próximo")
        self.parrafo(x2 + 20, y3 + h4 + 26 + h4 / 2 + 4, iw, m.proximo, 15, 22, maximo=1)
        # Las secciones, como teclas de función
        por_fila = 6
        w = (W - 2 * M - 10 * (por_fila - 1)) / por_fila
        for i, (clave, texto) in enumerate(SECCIONES):
            bx, by = M + (i % por_fila) * (w + 10), y_dock + (i // por_fila) * 56
            self.t(bx + 17, by + 24, f"F{i + 1}", 15, ancla="center")
            self.r(bx + 34, by, w - 34, 48, self.TINTA)
            self.t(bx + 42, by + 24, texto, 14, self.FONDO, b=True, ancho=w - 46)
            self.zona(clave, bx, by, w, 48)
        bx = M + 5 * (w + 10) + 34
        self.t(bx, y_dock + 80, "C:\\>", 15)
        self.r(bx + 44, y_dock + 70, 11, 20, self.TINTA)

        def lineas(d, k):
            paso = max(3, round(3 * k))
            for fila in range(0, round(H * k), paso):
                d.line((0, fila, round(W * k), fila), fill=(0, 0, 0, 56), width=max(1, round(k)))
        self.figura(("lineas",), 0, 0, W, H, lineas, suave=1)


# --- 3 · Escritorio: una PC de los 90. Cada tarjeta es una ventana ------------------------------------------

class Escritorio(_Comun):
    FONDO, TINTA, ALERTA, REALCE = "#2F6D70", "#1B1D1F", "#A81E22", "#1A2F86"
    GRIS, LUZ, MEDIO, OSCURO, AZUL = "#C6C8CA", "#FEFEFE", "#85898D", "#1B1D1F", "#1A2F86"
    VISOR, VERDE = "#101A12", "#8CF07A"
    LETRAS = {"texto": ("Tahoma", "Segoe UI"), "visor": ("VT323", "Lucida Console", "Consolas")}

    def _relieve(self, x, y, w, h, fondo=None, hundido=False):
        fondo = fondo or self.GRIS
        a, b = (self.MEDIO, self.LUZ) if hundido else (self.LUZ, self.OSCURO)
        self.r(x, y, w, h, b)
        self.r(x, y, w - 2, h - 2, a)
        self.r(x + 2, y + 2, w - 4, h - 4, self.OSCURO if hundido else self.MEDIO)
        self.r(x + (3 if hundido else 2), y + (3 if hundido else 2), w - 5, h - 5, fondo)

    def _ventana(self, x, y, w, h, titulo, icono):
        self._relieve(x, y, w, h)
        self.r(x + 4, y + 4, w - 8, 28, self.AZUL)
        self.icono(icono, x + 19, y + 18, 17, self.LUZ)
        self.t(x + 34, y + 18, titulo, 14, self.LUZ, b=True, ancho=w - 74)
        self._relieve(x + w - 28, y + 9, 20, 18)
        cx, cy = x + w - 18.5, y + 17.5
        self.l(cx - 3, cy - 3, cx + 4, cy + 4, color=self.OSCURO, g=2)
        self.l(cx + 3, cy - 3, cx - 4, cy + 4, color=self.OSCURO, g=2)

    def _barra(self, x, y, w, pct, alto=20, alerta=False, n=16):
        self._relieve(x, y - alto / 2, w, alto, self.LUZ, True)
        paso = (w - 8) / n
        for i in range(round(self.pct(pct) * n)):
            self.r(x + 4 + i * paso, y - alto / 2 + 4, paso - 2, alto - 8, self.ALERTA if alerta else self.AZUL)

    def _boton(self, nombre, x, y, w, h, texto="", simbolo="", negrita=False, hundido=False):
        self._relieve(x, y, w, h, hundido=hundido)
        tw = self.medir(texto, 14, negrita=negrita) if texto else 0
        ancho = tw + (24 if simbolo and texto else 0)
        px = x + (w - ancho) / 2
        if simbolo:
            self.simbolo(simbolo, px + 8 if texto else x + w / 2, y + h / 2, 17, self.TINTA)
            px += 24
        if texto:
            self.t(px, y + h / 2, texto, 14, b=negrita)
        self.zona(nombre, x, y, w, h)

    def dibujar(self, m: Modelo) -> None:
        W, H, M = self.W, self.H, 14

        def trama(d, k):
            for j in range(round(H / 8)):
                for i in range(round(W / 8)):
                    d.point((round((i * 8 + 4) * k), round((j * 8 + 4) * k)), fill="#45807F")
        self.figura(("trama",), 0, 0, W, H, trama, suave=1)
        self.r(0, 0, W, 56, self.GRIS)
        self.r(0, 56, W, 2, self.OSCURO)
        x = 12 + self.t(12, 28, "J.A.R.V.I.S.", 17, b=True) + 6
        self.poner_orbe(x + 23, 28, self.GRIS)
        x += 52
        a, b = self.medir("AURA", 14, negrita=True), self.medir(m.texto_luces, 14)
        self._relieve(x, 6, a + b + 36, 44)
        self.t(x + 14, 28, "AURA", 14, b=True)
        self.t(x + a + 22, 28, m.texto_luces, 14)
        self.zona("aura", x, 6, a + b + 36, 44)
        x += a + b + 44
        fin = W - 12
        for nombre, bx, bw in self.a_la_derecha(fin, [("comandos", self.medir("Comandos", 14) + 30), ("compacto", self.medir("Compacto", 14) + 30), ("campana", 76 if m.avisos else 46)], 8):
            if nombre == "campana":
                self._relieve(bx, 6, bw, 44)
                self.simbolo("campana", bx + 23, 28, 20, self.TINTA)
                self.t(bx + 40, 28, m.texto_avisos if m.avisos else "", 14, self.ALERTA, b=True)
                self.zona("campana", bx, 6, bw, 44)
            else:
                self._boton(nombre, bx, 6, bw, 44, nombre.capitalize())
            fin = bx - 8
        self._relieve(x, 8, fin - x, 40, "#FFFBD6", True)
        self.poner_estado(x + 12, 28, fin - x - 24, 14, fondo="#FFFBD6")
        # Ventanas
        A, y1, y4 = (W - 2 * M - 14) / 2, 74, H - 72
        x1, x2 = M, M + A + 14
        h1 = 218
        h3 = 146
        y2 = y1 + h1 + 14
        y3 = y4 - 16 - h3
        h2 = y3 - 14 - y2
        tam = self.que_entre(m.saludo, 40, A - 24, negrita=True)
        self.t(x1 + 12, y1 + 50, m.saludo, tam, "#123B3D", b=True, ancho=A - 20)
        self.t(x1 + 10, y1 + 48, m.saludo, tam, self.LUZ, b=True, ancho=A - 20)
        self.t(x1 + 10, y1 + 84, m.fecha, 18, self.LUZ)
        hw = self.medir(m.hora, 74, "visor") + 48
        self._relieve(x1 + 10, y1 + 108, hw, 86, self.VISOR, True)
        self.t(x1 + 10 + hw / 2, y1 + 151, m.hora, 74, self.VERDE, fam="visor", ancla="center")
        self._ventana(x2, y1, A, h1, "El tiempo", "calendario")
        ix, iw = x2 + 17, A - 34
        self.t(ix, y1 + 64, f"{m.grados} °C" if m.hay_clima else "Sin datos", 30, b=True)
        self.t(ix, y1 + 92, m.cielo.capitalize() + (f", sensación {m.sensacion} °C" if m.sensacion else ""), 14, ancho=iw - 180)
        if m.minima and m.maxima:
            self.t(ix, y1 + 111, f"Mín. {m.minima} °C, máx. {m.maxima} °C", 14)
        lluvia = f"Lluvia {m.lluvia} %" if m.lluvia is not None else ""
        lw = self.t(ix, y1 + 130, lluvia, 14, b=True)
        if m.humedad:
            self.t(ix + lw, y1 + 130, f"{', ' if lluvia else ''}humedad {m.humedad} %", 14)
        self._relieve(x2 + A - 184, y1 + 45, 168, 86, "#BFE2F2" if m.de_dia else "#24344F", True)
        self.arco_sol(x2 + A - 176, y1 + 54, 152, 70, "#5B7F92", "#E38A00" if m.de_dia else "#F4F1DC", m, fondo="#24344F")
        uno, dos = self.sol_texto(m)
        self.t(x2 + A - 184, y1 + 142, uno, 13)
        self.t(x2 + A - 16, y1 + 142, dos, 13, ancla="e")
        self._boton("resumen", ix, y1 + 156, 206, 46, "Escuchar el resumen", "play", True)
        # Sistema
        self._ventana(x1, y2, A, h2, "Sistema", "sistema")
        ix, y = x1 + 17, y2 + 60
        aire = max(0.0, (h2 - 456) / 6)
        for nombre, uso in (("CPU", m.cpu), ("GPU", m.gpu), ("RAM", m.ram)):
            self.t(ix, y, nombre, 14, b=True)
            detalle = uso.detalle.replace(" de ", "/") if nombre == "RAM" else uso.detalle
            self._barra(ix + 44, y, iw - 44 - 126, uso.pct, alerta=uso.alerta)
            self.t(ix + iw - 116, y, f"{uso.texto}, {detalle}" if uso.pct is not None else "sin dato", 14, ancho=118)
            y += 39 + aire
        y -= 6
        w = (iw - 10) / 2
        for i, (nombre, valor, alerta) in enumerate(self.datos_maquina(m)):
            bx, by = ix + (i % 2) * (w + 10), y + (i // 2) * (62 + aire)
            self._relieve(bx, by, w, 52, self.LUZ, True)
            self.t(bx + 11, by + 16, nombre, 13)
            self.t(bx + 11, by + 35, valor, 14, self.ALERTA if alerta else None, b=True, ancho=w - 20)
        y += 146 + 2 * aire
        alto = y2 + h2 - 18 - y
        self.r(ix, y, iw, alto, "", self.MEDIO)
        self.r(ix + 1, y + 1, iw, alto, "", self.LUZ)
        dw = self.medir("Discos", 14, negrita=True)
        self.r(ix + 10, y - 8, dw + 12, 17, self.GRIS)
        self.t(ix + 16, y, "Discos", 14, b=True)
        discos = self.discos(m, 5)
        paso = min(34, (alto - 14) / max(1, len(discos)))
        for i, d in enumerate(discos):
            dy = y + 14 + paso * (i + 0.5)
            self.t(ix + 12, dy, d.unidad, 14, b=True)
            self._barra(ix + 56, dy, iw - 56 - 126, d.pct, min(20, paso - 4), d.alerta)
            self.t(ix + iw - 116, dy, f"{d.pct} %, {d.libre}", 14, ancho=112)
            self.zona(f"disco {d.unidad}", ix + 4, dy - paso / 2, iw - 8, paso)
        # Reproductor y servicios
        hm = (h2 - 14) * 0.5
        programa = f": {m.programa.capitalize()}" if m.programa else ""
        self._ventana(x2, y2, A, hm, f"Reproductor{programa}", "musica")
        ix, y = x2 + 17, y2 + 44
        self._relieve(ix, y, iw, 64, self.VISOR, True)
        self.poner_titulo(ix + 12, y + 21, iw - 24, 18, m.titulo, fondo=self.VISOR, color=self.VERDE, fam="visor")
        self.t(ix + 12, y + 44, m.artista, 16, self.VERDE, fam="visor", ancho=iw - 24)
        y += 76
        for i, (nombre, s) in enumerate((("anterior", "anterior"), ("pausa", "pausa" if m.reproduciendo else "play"), ("siguiente", "siguiente"))):
            self._boton(nombre, ix + i * 52, y, 46, 44, simbolo=s, hundido=nombre == "pausa" and m.reproduciendo)
        tv = self.medir("100 %", 14)
        self._barra(ix + 160, y + 22, iw - 170 - tv, m.volumen, 24, n=14)
        self.zona_volumen(ix + 160, y + 8, iw - 170 - tv, 28)
        self.t(ix + iw, y + 22, self.volumen_texto(m), 14, ancla="e")
        self.zona_silencio(ix + iw - tv, y + 8, tv, 28)
        ys = y2 + hm + 14
        self._ventana(x2, ys, A, h2 - hm - 14, f"Servicios: {m.activos} de {len(m.servicios)} activos", "red")
        for i, (nombre, ok) in enumerate(m.servicios):
            sx, sy = ix + (i % 2) * iw / 2, ys + 58 + (i // 2) * 31
            self._relieve(sx, sy - 9, 18, 18, self.LUZ, True)
            if ok:
                self.l(sx + 4, sy - 1, sx + 8, sy + 4, sx + 14, sy - 4, color=self.AZUL, g=3)
            elif ok is False:
                self.t(sx + 9, sy, "!", 14, self.ALERTA, b=True, ancla="center")
            self.t(sx + 27, sy, nombre, 14, ancho=iw / 2 - 32)
        self._ventana(x1, y3, A, h3, "Próximo", "calendario")
        y = self.parrafo(x1 + 17, y3 + 56, iw, m.proximo, 17, 22, b=True, maximo=2)
        resto = m.proximo_resto or (["Probá «recordame en 20 minutos…» o creá una rutina."] if m.proximo == "Nada programado" else [])
        for linea in resto[:2]:
            y = self.parrafo(x1 + 17, y + 6, iw, linea, 14, 18, maximo=1)
        self._ventana(x2, y3, A, h3, "Auriculares", "auriculares")
        self.icono("auriculares", ix + 32, y3 + 80, 50, self.AZUL)
        self.t(ix + 76, y3 + 66, "Logitech G533", 17, b=True)
        self.t(ix + 76, y3 + 90, m.auriculares.capitalize() + (f", batería {m.bateria} %" if m.bateria is not None else ""), 14)
        self.r(0, y4, W, 72, self.GRIS)
        self.r(0, y4, W, 2, self.LUZ)
        for clave, texto, dx, dw in self.dock(8, y4 + 8, W - 16, 58, 4):
            self._relieve(dx, y4 + 8, dw, 58)
            self.icono(clave, dx + dw / 2, y4 + 28, 22, self.AZUL)
            self.t(dx + dw / 2, y4 + 50, texto, 13, ancla="center", ancho=dw - 6)


# --- 4 · El matutino: la tapa del diario de hoy ---------------------------------------------------------------

class Matutino(_Comun):
    FONDO, TINTA, ALERTA, REALCE = "#F1F2F0", "#17181A", "#A3231F", "#A3231F"
    TENUE, CLARA, PISTA = "#55595E", "#C3C6C4", "#D5D8D6"
    LETRAS = {"texto": ("Public Sans", "Segoe UI"), "nota": ("Newsreader", "Georgia"), "tapa": ("Libre Bodoni", "Constantia", "Georgia")}

    def _rotulo(self, x, y, w, texto):
        self.r(x, y, w, 3, self.TINTA)
        self.t(x, y + 19, texto, 20, fam="nota", b=True, ancho=w)
        self.l(x, y + 36, x + w, y + 36, color=self.TINTA)
        return y + 37

    def _uso(self, x, y, w, nombre, detalle, uso_pct, alerta):
        color = self.ALERTA if alerta else self.TINTA
        n = self.t(x, y + 17, nombre, 15, b=True)
        self.t(x + n + 6, y + 17, detalle, 15, ancho=w - n - 60)
        self.t(x + w, y + 17, "sin dato" if uso_pct is None else f"{uso_pct} %", 15, color, b=True, ancla="e")
        self.r(x, y + 32, w, 5, self.PISTA)
        self.r(x, y + 32, w * self.pct(uso_pct), 5, color)
        self.l(x, y + 45, x + w, y + 45, color=self.CLARA)
        return y + 46

    def _dato(self, x, y, w, nombre, valor, alerta=False):
        n = self.t(x, y + 17, nombre, 15)
        self.t(x + w, y + 17, valor, 15, self.ALERTA if alerta else None, b=True, ancla="e", ancho=w - n - 8)
        self.l(x, y + 33, x + w, y + 33, color=self.CLARA)
        return y + 34

    def dibujar(self, m: Modelo) -> None:
        W, H, M = self.W, self.H, 36
        a = self.t(M, 42, "AURA:", 15, b=True)
        b = self.t(M + a + 6, 42, m.texto_luces, 15)
        self.zona("aura", M - 6, 20, a + b + 18, 44)
        avisos = f"{m.texto_avisos} avisos" if m.avisos else "Avisos"
        textos = {"comandos": "Comandos", "compacto": "Compacto", "campana": avisos}
        for nombre, bx, bw in self.a_la_derecha(W - M, [(n, self.medir(s, 15, negrita=n == "campana") + 30) for n, s in textos.items()]):
            lleno = nombre == "campana" and m.avisos > 0
            self.r(bx, 20, bw, 44, self.TINTA if lleno else "", self.TINTA)
            self.t(bx + bw / 2, 42, textos[nombre], 15, self.FONDO if lleno else None, b=lleno, ancla="center")
            self.zona(nombre, bx, 20, bw, 44)
        self.poner_orbe(M + 23, 112)
        self.t(M + 56, 101, m.saludo + ".", 16, fam="nota", ancho=W / 2 - M - 56 - 206)
        self.t(M + 56, 123, f"Edición de la {m.momento}", 15, fam="nota")
        self.t(W / 2, 112, "J.A.R.V.I.S.", 78, fam="tapa", b=True, ancla="center")
        self.t(W - M, 112, m.hora, 52, fam="nota", b=True, ancla="e")
        self.l(M, 166, W - M, 166, color=self.TINTA)
        self.t(M, 184, m.fecha, 16, fam="nota")
        self.t(W / 2, 184, f"Sale el sol {m.sol[0]}, se pone {m.sol[1]}" if m.sol else "", 16, fam="nota", ancla="center")
        self.t(W - M, 184, f"{m.grados} °C, {m.cielo}" if m.hay_clima else "", 16, fam="nota", ancla="e", ancho=W / 2 - 220)
        self.l(M, 201, W - M, 201, color=self.TINTA)
        self.l(M, 204, W - M, 204, color=self.TINTA)

        y_dock = H - 62
        lado = 248 + (W - 960) * 0.18
        xl, xr = W - M - lado, W - M - lado - 24
        self.l(xr, 218, xr, y_dock - 14, color=self.TINTA)
        ancho = xr - 26 - M
        # La nota principal
        y = 242
        for linea in self.renglones(m.titular, ancho, 2, 46, "nota", True):
            self.t(M, y, linea, 46, fam="nota", b=True)
            y += 52
        y_tablas = y_dock - 14 - 37 - 3 * 46 - 2 * 34
        y_texto = y_tablas - 128
        alto = max(90.0, y_texto - (y - 14) - 14)
        y -= 14
        llueve = (m.lluvia or 0) >= 50 or "lluv" in m.cielo
        nublado = llueve or any(x in m.cielo for x in ("nub", "cubier", "niebla", "torment"))
        self.figura(("grabado", llueve, nublado, m.de_dia, round(m.fase, 1)), M, y, ancho, alto, lambda d, k: self._grabado(d, k, ancho, alto, m, llueve, nublado))
        self.l(M, y + alto, M + ancho, y + alto, color=self.TINTA)
        medio = (ancho - 24) / 2
        partes = [f"Hay {m.grados} °C" + (f" y se sienten {m.sensacion}" if m.sensacion else "")] if m.hay_clima else ["Todavía no llegó el parte del tiempo"]
        if m.minima and m.maxima:
            partes.append(f"La mínima es de {m.minima} y la máxima, de {m.maxima}")
        if m.humedad and m.viento:
            partes.append(f"Humedad de {m.humedad} % y viento de {m.viento} km/h")
        self.parrafo(M, y_texto + 14, medio, ". ".join(partes) + ".", 18, 26, fam="nota", maximo=4)
        bx = M + medio + 24
        self.r(bx, y_texto, medio, 48, self.TINTA)
        tw = self.medir("Escuchar el resumen", 15, negrita=True)
        self.simbolo("play", bx + (medio - tw) / 2 - 8, y_texto + 24, 16, self.FONDO)
        self.t(bx + (medio - tw) / 2 + 9, y_texto + 24, "Escuchar el resumen", 15, self.FONDO, b=True)
        self.zona("resumen", bx, y_texto, medio, 48)
        self.t(bx, y_texto + 67, "Suena solo al arrancar el día." if m.automatico else "Suena cuando lo pedís.", 14, self.TENUE, ancho=medio)
        # Las tablas
        y = self._rotulo(M, y_tablas, medio, "La máquina")
        for nombre, uso in (("CPU", m.cpu), ("GPU", m.gpu)):
            y = self._uso(M, y, medio, nombre, f"a {uso.detalle}" if "°" in uso.detalle else uso.detalle, uso.pct, uso.alerta)
        y = self._uso(M, y, medio, "RAM", m.ram.detalle, m.ram.pct, m.ram.alerta)
        maquina = self.datos_maquina(m)
        for nombre, valor, alerta in maquina[:2]:
            y = self._dato(M, y, medio, nombre, valor, alerta)
        y = self._rotulo(bx, y_tablas, medio, "Los discos")
        for d in self.discos(m, 4):
            self.zona(f"disco {d.unidad}", bx, y, medio, 45)
            y = self._uso(bx, y, medio, d.unidad, f"{d.libre} libres", d.pct, d.alerta)
        for nombre, valor, alerta in maquina[2:]:
            if y + 34 <= y_dock - 10:
                y = self._dato(bx, y, medio, nombre, valor, alerta)
        # La columna
        error = self.estado._error
        self.r(xl, 218, lado, 36, self.ALERTA if error else self.TINTA)
        self.t(xl + 10, 236, "Último momento", 20, "#FEFEFE", fam="nota", b=True)
        self.poner_estado(xl, 274, lado, 21, fam="nota", b=True, color=self.TINTA)
        libre = (y_dock - 14 - 300 - (158 + 112 + 124 + 66)) / 3
        y = 306
        y0 = self._rotulo(xl, y, lado, m.rotulo_sonido)
        self.poner_titulo(xl, y0 + 20, lado, 18, m.titulo, fam="nota", b=True)
        self.t(xl, y0 + 42, m.artista, 14, self.TENUE, ancho=lado)
        for i, (nombre, s) in enumerate((("anterior", "anterior"), ("pausa", "pausa" if m.reproduciendo else "play"), ("siguiente", "siguiente"))):
            self.r(xl + i * 50, y0 + 60, 44, 44, self.TINTA if i == 1 else "", self.TINTA)
            self.simbolo(s, xl + i * 50 + 22, y0 + 82, 18, self.FONDO if i == 1 else self.TINTA)
            self.zona(nombre, xl + i * 50, y0 + 60, 44, 44)
        vx, vw = xl + 160, lado - 160
        self.t(xl + lado, y0 + 72, f"Vol. {self.volumen_texto(m)}", 14, ancla="e")
        self.zona_silencio(vx, y0 + 60, vw, 22)
        self.r(vx, y0 + 92, vw, 4, self.PISTA)
        self.r(vx, y0 + 92, vw * self.pct(m.volumen), 4, self.TINTA)
        self.zona_volumen(vx, y0 + 84, vw, 20)
        y += 158 + libre
        y0 = self._rotulo(xl, y, lado, "Agenda")
        fin = self.parrafo(xl, y0 + 20, lado, m.proximo, 17, 22, fam="nota", b=True, maximo=2)
        resto = m.proximo_resto or (["Probá «recordame en 20 minutos…»"] if m.proximo == "Nada programado" else [])
        self.parrafo(xl, fin + 1, lado, resto[0] if resto else "", 14, 19, self.TENUE, maximo=1 if fin > y0 + 50 else 2)
        y += 112 + libre
        y0 = self._rotulo(xl, y, lado, f"Servicios: {m.activos} de {len(m.servicios)}")
        for i, (nombre, ok) in enumerate(m.servicios):
            sx, sy = xl + (i % 2) * lado * 0.46, y0 + 20 + (i // 2) * 26
            color = self.ALERTA if ok is False else (self.TINTA if ok else self.TENUE)
            self.disco(sx + 5, sy, 4, color if ok is not None else "", "" if ok is not None else color, 1.3)
            self.t(sx + 16, sy, nombre, 15, color, ancho=lado * (0.46 if i % 2 == 0 else 0.54) - 20)
        y += 124 + libre
        y0 = self._rotulo(xl, y, lado, "Auriculares")
        self.t(xl, y0 + 17, f"Logitech G533, {m.auriculares}" + (f", {m.bateria} %" if m.bateria is not None else ""), 15, ancho=lado)
        # Las secciones, al pie
        self.l(M, y_dock, W - M, y_dock, color=self.TINTA)
        self.l(M, y_dock + 3, W - M, y_dock + 3, color=self.TINTA)
        anchos = [self.medir(texto, 17, "nota", True) for _c, texto in SECCIONES]
        hueco = (W - 2 * M - sum(anchos)) / (len(anchos) - 1)
        x = M
        for (clave, texto), w in zip(SECCIONES, anchos):
            self.t(x, y_dock + 27, texto, 17, fam="nota", b=True)
            self.zona(clave, x - min(8, hueco / 2), y_dock + 6, w + min(16, hueco), 44)
            x += w + hueco

    def _grabado(self, d, k: float, w: float, h: float, m: Modelo, llueve: bool, nublado: bool) -> None:
        """La ilustración de la nota: el cielo que hace, sobre el barrio."""
        t, g = self.TINTA, max(1, round(2 * k))
        q = lambda *p: [(a * k, b * k) for a, b in p]
        if not nublado:
            cx, cy, r = w * 0.72, h * 0.34, min(38, h * 0.2)
            if m.de_dia:
                for i in range(24):
                    a = math.radians(i * 15)
                    r1 = r * (1.75 if i % 2 else 1.5)
                    d.line(q((cx + r * 1.2 * math.cos(a), cy + r * 1.2 * math.sin(a)), (cx + r1 * math.cos(a), cy + r1 * math.sin(a))), fill=t, width=g)
                d.ellipse(((cx - r) * k, (cy - r) * k, (cx + r) * k, (cy + r) * k), outline=t, width=g)
            else:
                self._astro(d, k, cx, cy, r, t, m, self.FONDO)
                for i in range(34):
                    x, y = w * ((i * 0.6180339) % 1), h * 0.6 * ((i * 0.7548777) % 1)
                    if math.hypot(x - cx, y - cy) > r * 1.6:
                        d.ellipse(((x - 1.4) * k, (y - 1.4) * k, (x + 1.4) * k, (y + 1.4) * k), fill=t)
        else:
            n = max(4, round(w / 145))
            if llueve:
                for i in range(n * 16):
                    x, y = w * ((i * 0.6180339) % 1), h * (0.42 + 0.40 * ((i * 0.7548777) % 1))
                    d.line(q((x, y), (x - 7, y + 20)), fill=t, width=max(1, round(1.5 * k)))
            for i in range(n):
                cx, cy, e = w * (i + 0.5) / n, h * (0.22 + 0.09 * (i % 2)), min(1.0, h / 190)
                bolas = ((-40, 4, 19), (-14, -14, 25), (17, -11, 22), (42, 5, 18))
                for a, b, r in bolas:
                    d.ellipse(((cx + (a - r) * e) * k, (cy + (b - r) * e) * k, (cx + (a + r) * e) * k, (cy + (b + r) * e) * k), fill=t)
                d.rectangle(((cx - 42 * e) * k, cy * k, (cx + 44 * e) * k, (cy + 23 * e) * k), fill=t)
                for a, b, r in bolas:
                    r -= 2 / e
                    d.ellipse(((cx + (a - r) * e) * k, (cy + (b - r) * e) * k, (cx + (a + r) * e) * k, (cy + (b + r) * e) * k), fill=self.FONDO)
                d.rectangle(((cx - 42 * e) * k, (cy - 4 * e) * k, (cx + 44 * e) * k, (cy + 21 * e) * k), fill=self.FONDO)
                for j in range(6):
                    x = cx + (-26 + j * 11) * e
                    d.line(q((x, cy + 16 * e), (x + 9 * e, cy + (4 - j % 3 * 3) * e)), fill=t, width=max(1, round(1.2 * k)))
        piso = h - 20
        d.rectangle((0, piso * k, w * k, h * k), fill=t)
        x, i, alto = 14.0, 0, min(1.0, h / 190)
        while x < w - 60:
            a, b, techo = ((58, 34, 20), (46, 56, 0), (40, 74, 0), (54, 40, 22), (48, 62, 0), (60, 32, 18))[i % 6]
            b *= alto
            d.rectangle((x * k, (piso - b) * k, (x + a) * k, piso * k), fill=t)
            if techo:
                d.polygon(q((x - 4, piso - b), (x + a / 2, piso - b - techo * alto), (x + a + 4, piso - b)), fill=t)
            for j in range(2):
                d.rectangle(((x + 12 + j * 18) * k, (piso - b + 10) * k, (x + 20 + j * 18) * k, (piso - b + 21) * k), fill=self.FONDO)
            x += a + 34 + (i * 7) % 18
            i += 1


# --- 5 · Hi-Fi: un equipo de audio con agujas ------------------------------------------------------------------

class HiFi(_Comun):
    FONDO, TINTA, ALERTA, REALCE = "#4A2C1A", "#F6E7C8", "#FF8A6E", "#FFC76B"
    NEGRO, LAMPARA, METAL, ROJO = "#14110D", "#FFC76B", "#1E1C19", "#C2361F"
    LETRAS = {"texto": ("Jost", "Century Gothic", "Segoe UI")}

    def _panel(self, x, y, w, h):
        def pintar(d, k):
            for i in range(round(h * k)):
                d.line((0, i, w * k, i), fill=_mezcla("#DAD8D3", "#C6C3BC", i / (h * k)))
            d.line((0, 0, w * k, 0), fill="#F4F2EE", width=round(2 * k))
            d.line((0, h * k - 1, w * k, h * k - 1), fill="#8E8A82", width=round(4 * k))
            for cx, cy in ((16, 16), (w - 16, 16), (16, h - 16), (w - 16, h - 16)):
                d.ellipse(((cx - 6.5) * k, (cy - 6.5) * k, (cx + 6.5) * k, (cy + 6.5) * k), fill="#8F8B84")
                d.line(((cx - 4) * k, (cy + 4) * k, (cx + 4) * k, (cy - 4) * k), fill="#4A4741", width=round(2 * k))
        self.r(x + 2, y + 5, w - 2, h, "#2A180D")
        self.figura(("panel",), x, y, w, h, pintar, suave=1)

    def _hueco(self, x, y, w, h):
        self.redondeado(x, y, w, h, 6, self.NEGRO)

    def _aguja(self, x, y, w, h, nombre, uso):
        self._hueco(x, y, w, h)
        vw, vh = w - 14, h - 44

        def pintar(d, k):
            for i in range(round(vh * k)):
                d.line((0, i, vw * k, i), fill=_mezcla("#E8BC6C", "#FFE2A6", i / (vh * k)))
            cx, cy, r = vw / 2, vh + 6, min(vw * 0.44, vh * 0.86)
            punto = lambda radio, a: ((cx + radio * math.sin(math.radians(a))) * k, (cy - radio * math.cos(math.radians(a))) * k)
            caja = ((cx - r) * k, (cy - r) * k, (cx + r) * k, (cy + r) * k)
            d.arc(caja, -140, -60, fill=self.METAL, width=round(2 * k))
            d.arc(caja, -60, -40, fill=self.ROJO, width=round(5 * k))
            for i in range(11):
                color = self.ROJO if i >= 8 else self.METAL
                d.line((punto(r, -50 + i * 10), punto(r + (10 if i % 2 else 15), -50 + i * 10)), fill=color, width=round((1.2 if i % 2 else 2.4) * k))
            if uso.pct is not None:
                d.line(((cx * k, cy * k), punto(r + 7, -50 + uso.pct)), fill=self.NEGRO, width=round(3 * k))
            d.ellipse(((cx - 17) * k, (cy - 15) * k, (cx + 17) * k, (cy + 19) * k), fill=self.NEGRO)
        self.figura(("aguja", uso.pct), x + 7, y + 7, vw, vh, pintar)
        cx, cy, r = x + 7 + vw / 2, y + 7 + vh + 6, min(vw * 0.44, vh * 0.86) - 14
        for i in range(0, 11, 2):
            a = math.radians(-50 + i * 10)
            self.t(cx + r * math.sin(a), cy - r * math.cos(a), str(i * 10), 13, self.ROJO if i >= 8 else self.METAL, ancla="center")
        n = self.t(x + 12, y + h - 19, f"{nombre} {uso.texto}", 18, self.ALERTA if uso.alerta else self.TINTA, b=True)
        self.t(x + w - 12, y + h - 19, uso.detalle if uso.pct is not None else "", 15, ancla="e", ancho=w - n - 32)

    def _tecla(self, nombre, x, y, simbolo, color, hundida=False):
        dy = 3 if hundida else 0
        self.redondeado(x, y + dy, 58, 48 - dy, 4, "#0C0A08")
        self.redondeado(x, y + dy, 58, 45 - dy if hundida else 43, 4, "#2E2A24")
        self.simbolo(simbolo, x + 29, y + 22 + dy, 19, color)
        self.zona(nombre, x, y, 58, 48)

    def dibujar(self, m: Modelo) -> None:
        W, H, M = self.W, self.H, 26

        def madera(d, k):
            for i in range(round(W * k)):
                v = math.sin(i * 0.051) * 0.5 + math.sin(i * 0.173 + 1) * 0.3 + math.sin(i * 0.61) * 0.2
                d.line((i, 0, i, H * k), fill=_mezcla("#3E2414", "#57351F", 0.5 + v / 2))
        self.figura(("madera",), 0, 0, W, H, madera, suave=1)
        x = M + self.t(M, 36, "J.A.R.V.I.S.", 22, b=True) + 8
        self.poner_orbe(x + 23, 36)
        x += 54

        def boton(nombre, bx, bw, texto, fondo="#2B1A10", borde="#8A6A48", negrita=False):
            self.redondeado(bx, 14, bw, 44, 4, fondo, borde, 1.2)
            self.t(bx + bw / 2, 36, texto, 14, b=negrita, ancla="center")
            self.zona(nombre, bx, 14, bw, 44)
        a, b = self.medir("AURA", 14, negrita=True), self.medir(m.texto_luces, 14)
        self.redondeado(x, 14, a + b + 34, 44, 4, "#2B1A10", "#8A6A48", 1.2)
        self.t(x + 14, 36, "AURA", 14, b=True)
        self.t(x + a + 20, 36, m.texto_luces, 14)
        self.zona("aura", x, 14, a + b + 34, 44)
        x += a + b + 34
        avisos = f"{m.texto_avisos} avisos" if m.avisos else "Avisos"
        textos, fin = {"comandos": "Comandos", "compacto": "Compacto", "campana": avisos}, W - M
        for nombre, bx, bw in self.a_la_derecha(W - M, [(n, self.medir(s, 14, negrita=n == "campana") + 28) for n, s in textos.items()]):
            rojo = nombre == "campana" and m.avisos > 0
            boton(nombre, bx, bw, textos[nombre], self.ROJO if rojo else "#2B1A10", self.ROJO if rojo else "#8A6A48", nombre == "campana")
            fin = bx
        self.disco(x + 22, 36, 5.5, "#FF5A3C" if self.estado._error else "#8FD08A")
        self.poner_estado(x + 36, 36, fin - x - 50, 14)
        # Tres módulos y las teclas
        T, y_dock = W - 2 * M, H - 78
        total = y_dock - 16 - 72 - 32
        h1, h3 = total * 0.335, total * 0.225
        h2 = total - h1 - h3
        y1, x0, ancho = 72, M + 34, T - 68
        self._panel(M, y1, T, h1)
        hd = h1 - 88
        self._hueco(x0, y1 + 16, ancho, hd)
        self.t(x0 + 20, y1 + 50, m.saludo, self.que_entre(m.saludo, 26, ancho * 0.32), ancho=ancho * 0.33)
        self.t(x0 + 20, y1 + 78, m.fecha, 15, self.LAMPARA)
        self.t(W / 2, y1 + 58, m.hora, 70, self.LAMPARA, b=True, ancla="center")
        xr = x0 + ancho - 20
        self.t(xr, y1 + 40, f"{m.grados} °C, {m.cielo}" if m.hay_clima else m.cielo, 19, b=True, ancla="e", ancho=ancho * 0.33)
        self.t(xr, y1 + 63, (f"Mín. {m.minima}°, máx. {m.maxima}°. " if m.minima and m.maxima else "") + (f"Lluvia {m.lluvia} %" if m.lluvia is not None else ""), 14, ancla="e", ancho=ancho * 0.33)
        self.t(xr, y1 + 82, (f"Humedad {m.humedad} %" if m.humedad else "") + (f", viento {m.viento} km/h" if m.viento else ""), 14, ancla="e", ancho=ancho * 0.33)
        yd = y1 + 16 + hd - 58
        hx = lambda h: x0 + 40 + h * (ancho - 80) / 24
        minutos = lambda s: int(s[:2]) + int(s[3:5]) / 60
        for h in range(25):
            grande = h % 6 == 0
            self.l(hx(h), yd + (0 if grande else 7), hx(h), yd + 20, color=self.TINTA, g=2 if grande else 1)
            if h % 3 == 0:
                self.t(hx(h), yd - 13, str(h), 15, ancla="center")
        if m.sol:
            try:
                s0, s1 = minutos(m.sol[0]), minutos(m.sol[1])
                self.r(hx(s0), yd + 26, hx(s1) - hx(s0), 6, self.LAMPARA)
                self.t(hx(s0), yd + 44, f"sale {m.sol[0]}", 13, self.LAMPARA, ancla="center")
                self.t(hx(s1), yd + 44, f"se pone {m.sol[1]}", 13, self.LAMPARA, ancla="center")
            except ValueError:
                logging.debug("Horas del sol raras: %r", m.sol)
        if m.hora[:2].isdigit():
            ax = hx(minutos(m.hora))
            self.l(ax, yd - 26, ax, yd + 36, color="#FF5A3C", g=4)
        yb = y1 + h1 - 61
        self.redondeado(W / 2 - 122, yb, 244, 48, 4, "#000000")
        self.redondeado(W / 2 - 122, yb, 244, 44, 4, self.NEGRO)
        tw = self.medir("Escuchar el resumen", 16, negrita=True)
        self.simbolo("play", W / 2 - tw / 2 - 8, yb + 22, 17, self.LAMPARA)
        self.t(W / 2 - tw / 2 + 9, yb + 22, "Escuchar el resumen", 16, self.LAMPARA, b=True)
        self.zona("resumen", W / 2 - 122, yb, 244, 48)
        # Amplificador
        y2 = y1 + h1 + 16
        self._panel(M, y2, T, h2)
        w, ha = (ancho - 28) / 3, h2 - 144
        for i, (nombre, uso) in enumerate((("CPU", m.cpu), ("GPU", m.gpu), ("RAM", m.ram))):
            self._aguja(x0 + i * (w + 14), y2 + 16, w, ha, nombre, uso)
        y = y2 + ha + 30
        w1, w2 = ancho * 0.375, ancho * 0.24
        self._hueco(x0, y, w1, 98)
        discos = self.discos(m, 4)
        paso = 84 / max(3, len(discos))
        for i, d in enumerate(discos):
            dy, n = y + 7 + paso * (i + 0.5), 20
            self.t(x0 + 14, dy, d.unidad, 14, b=True)
            bx, bw = x0 + 42, w1 - 42 - 118
            for j in range(n):
                self.r(bx + j * bw / n, dy - 6, bw / n - 2, 12, ("#FF5A3C" if j > 16 else self.LAMPARA) if j < round(d.pct / 5) else "#3A3328")
            self.t(x0 + w1 - 14, dy, f"{d.pct} %, {d.libre}", 14, ancla="e")
            self.zona(f"disco {d.unidad}", x0 + 4, dy - paso / 2, w1 - 8, paso)
        x2 = x0 + w1 + 16
        self._hueco(x2, y, w2, 98)
        for i, (nombre, valor, alerta) in enumerate(self.datos_maquina(m)):
            dy = y + 17 + i * 21.5
            n = self.t(x2 + 13, dy, nombre, 14)
            self.t(x2 + w2 - 13, dy, valor.replace(" de ", "/"), 14, self.ALERTA if alerta else None, b=True, ancla="e", ancho=w2 - n - 34)
        x3 = x2 + w2 + 16
        w3 = (x0 + ancho - x3) / 3
        for i, (nombre, ok) in enumerate(m.servicios):
            sx, sy = x3 + (i % 3) * w3, y + 26 + (i // 3) * 46
            self.redondeado(sx, sy - 16, 15, 32, 7.5, self.NEGRO)
            self.redondeado(sx + 3, sy - 13 if ok else sy - 2, 9, 15, 4.5, self.LAMPARA if ok else ("#FF5A3C" if ok is False else "#8B867D"))
            renglones = self.renglones(nombre, w3 - 22, 2, 12.5)
            for j, linea in enumerate(renglones):
                self.t(sx + 21, sy + (j - (len(renglones) - 1) / 2) * 15, linea, 12.5, self.METAL)
        # Casetera
        y3 = y2 + h2 + 16
        self._panel(M, y3, T, h3)
        wc, cy = 300 + (W - 960) * 0.15, y3 + h3 / 2
        self._hueco(x0, y3 + 14, wc, h3 - 28)
        self.r(x0 + 10, y3 + 24, wc - 20, 56, "#E8DCC0")
        self.poner_titulo(x0 + 20, y3 + 39, wc - 40, 16, m.titulo, fondo="#E8DCC0", color=self.METAL, b=True)
        self.r(x0 + 20, y3 + 53, wc - 40, 2, self.ROJO)
        self.t(x0 + 20, y3 + 66, m.artista + (f", en {m.programa.capitalize()}" if m.programa else ""), 13, self.METAL, ancho=wc - 40)
        alto_c = h3 - 28 - 74

        def cinta(d, k):
            w, h = wc - 80, alto_c
            d.rounded_rectangle((0, 0, w * k, h * k), radius=h / 2 * k, fill="#3A3328")
            r = min(21, h * 0.4)
            for cx in (w * 0.22, w * 0.78):
                d.ellipse(((cx - r) * k, (h / 2 - r) * k, (cx + r) * k, (h / 2 + r) * k), fill=self.TINTA)
                d.ellipse(((cx - r * .43) * k, (h / 2 - r * .43) * k, (cx + r * .43) * k, (h / 2 + r * .43) * k), fill=self.NEGRO)
                for i in range(6):
                    g = math.radians(i * 60)
                    d.line(((cx + r * .4 * math.cos(g)) * k, (h / 2 + r * .4 * math.sin(g)) * k, (cx + r * .8 * math.cos(g)) * k, (h / 2 + r * .8 * math.sin(g)) * k), fill=self.NEGRO, width=round(3.5 * k))
            d.rectangle((w * .38 * k, h * .25 * k, w * .62 * k, h * .75 * k), fill="#6B4A2E")
        if alto_c > 18:
            self.figura(("cinta",), x0 + 40, y3 + 84, wc - 80, alto_c, cinta)
        libre = ancho - wc - 184 - 100 - 190
        xt = x0 + wc + libre / 3
        self._tecla("anterior", xt, cy - 24, "anterior", self.TINTA)
        self._tecla("pausa", xt + 63, cy - 24, "pausa" if m.reproduciendo else "play", self.LAMPARA, m.reproduciendo)
        self._tecla("siguiente", xt + 126, cy - 24, "siguiente", self.TINTA)
        xk = xt + 184 + libre / 3

        def perilla(d, k):
            p = lambda r, a: ((50 + r * math.sin(math.radians(a))) * k, (50 - r * math.cos(math.radians(a))) * k)
            for i in range(11):
                d.line((p(44, -135 + i * 27), p(49, -135 + i * 27)), fill=self.METAL, width=round(1.7 * k))
            for r, color in ((40, "#2A2723"), (33, "#4A463F")):
                d.ellipse(((50 - r) * k, (50 - r) * k, (50 + r) * k, (50 + r) * k), fill=color)
            if m.volumen is not None:
                a = -135 + 270 * m.volumen / 100
                d.line((p(20, a), p(36, a)), fill=self.LAMPARA, width=round(5 * k))
        self.figura(("perilla", m.volumen), xk, cy - 60, 100, 100, perilla)
        self.t(xk + 50, cy + 52, f"Volumen {self.volumen_texto(m)}", 14, self.METAL, ancla="center")
        self.zona_volumen(xk, cy - 60, 100, 100)
        self.zona_silencio(xk, cy + 41, 100, 22)
        xa, wa = xk + 100 + libre / 3, x0 + ancho - (xk + 100 + libre / 3)
        self.disco(xa + 13, cy - 35, 13, self.NEGRO if m.auriculares != "encendidos" else self.LAMPARA, "#9A958C", 5)
        self.t(xa + 36, cy - 45, "Logitech G533", 15, self.METAL, b=True, ancho=wa - 36)
        self.t(xa + 36, cy - 25, m.auriculares.capitalize() + (f", {m.bateria} %" if m.bateria is not None else ""), 14, self.METAL, ancho=wa - 36)
        yy = self.parrafo(xa, cy + 12, wa, m.proximo, 15, 19, self.METAL, b=True, maximo=2)
        if m.proximo == "Nada programado":
            self.t(xa, yy, "Probá «recordame en…»", 14, self.METAL, ancho=wa)
        for clave, texto, dx, dw in self.dock(M, y_dock, T, 62, 6):
            self.redondeado(dx, y_dock, dw, 62, 4, "#7F7B73")
            self.redondeado(dx, y_dock, dw, 58, 4, "#DCDAD4")
            self.icono(clave, dx + dw / 2, y_dock + 20, 22, self.METAL)
            self.t(dx + dw / 2, y_dock + 44, texto, 13, self.METAL, ancla="center", ancho=dw - 4)


# --- 6 · Horizonte: el paisaje es el tablero ---------------------------------------------------------------------

class Horizonte(_Comun):
    FONDO, TINTA, ALERTA, REALCE = "#123A35", "#EEF7F1", "#FFB08F", "#FFD35C"
    SOL, SUAVE, POZO, VERDE = "#FFD35C", "#B5D2C6", "#0B2723", "#8FD6B4"
    LETRAS = {"texto": ("Figtree", "Segoe UI Variable Display", "Segoe UI")}

    def _pildora(self, nombre, x, w, texto, fondo, tinta):
        self.redondeado(x, 20, w, 44, 22, fondo)
        self.t(x + w / 2, 42, texto, 14, tinta, b=True, ancla="center")
        self.zona(nombre, x, 20, w, 44)

    def _titulo(self, x, y, texto, ancho=None):
        self.t(x, y, texto, 16, self.SOL, b=True, ancho=ancho)

    def dibujar(self, m: Modelo) -> None:
        W, H, M = self.W, self.H, 28
        noche = not m.de_dia
        nublado = any(x in m.cielo for x in ("nub", "cubier", "lluv", "torment", "niebla"))
        cielo = ("#0C1A33", "#2C4A66") if noche else (("#7DB9D8", "#DDEFF2") if not nublado else ("#8FB6C9", "#DDE9EB"))
        oscuro = "#F2F6FA" if noche else "#12313F"
        base = H - 450  # donde apoyan los cerros
        alto = base + 80
        rx, ry, ycielo = (W - 120) / 2, base * 0.27, base * 0.67

        def fondo(d, k):
            for i in range(round(alto * k)):
                d.line((0, i, W * k, i), fill=_mezcla(*cielo, min(1, i / (alto * 0.75 * k))))
            if noche:
                for i in range(70):
                    x, y = W * ((i * 0.6180339) % 1), base * 0.7 * ((i * 0.7548777) % 1)
                    r = 0.8 + (i % 3) * 0.4
                    d.ellipse(((x - r) * k, (y - r) * k, (x + r) * k, (y + r) * k), fill="#DCE7F2")
            for i in range(0, 181, 2):
                a = math.radians(i)
                x, y = W / 2 - rx * math.cos(a), ycielo - ry * math.sin(a)
                d.ellipse(((x - 1.2) * k, (y - 1.2) * k, (x + 1.2) * k, (y + 1.2) * k), fill=_mezcla(cielo[0], "#FFFFFF", 0.8))
            p = [(0, base - 40), (.125, base - 90), (.24, base - 54), (.375, base - 108), (.54, base - 60), (.67, base - 100), (.81, base - 56), (1, base - 104), (1, alto), (0, alto)]
            d.polygon([(a * W * k, b * k) for a, b in p], fill=_mezcla("#9CC3CC", "#0C1A33", 0.6 if noche else 0))
        self.figura(("cielo", noche, nublado), 0, 0, W, alto, fondo, suave=1)
        a = math.pi * min(1, max(0, m.fraccion))
        sx, sy, r = W / 2 - rx * math.cos(a), ycielo - ry * math.sin(a), 34 if m.de_dia else 26

        def astro(d, k):
            c = r * 1.5
            d.ellipse((0, 0, 2 * c * k, 2 * c * k), fill=(255, 225, 140, 90) if m.de_dia else (230, 240, 255, 40))
            self._astro(d, k, c, c, r, self.SOL if m.de_dia else "#F4F1DC", m, _mezcla(cielo[0], cielo[1], 0.25))
        self.figura(("astro", m.de_dia, round(m.fase, 2), r), sx - r * 1.5, sy - r * 1.5, r * 3, r * 3, astro)

        def nube(d, k):
            for x, y, q in ((26, 40, 24), (58, 28, 28), (94, 36, 26), (122, 46, 18)):
                d.ellipse(((x - q) * k, (y - q) * k, (x + q) * k, (y + q) * k), fill=(255, 255, 255, 235 if not noche else 60))
            d.rounded_rectangle((4 * k, 42 * k, 138 * k, 66 * k), radius=12 * k, fill=(255, 255, 255, 235 if not noche else 60))
        for fx, fy, e in ((0.30, 0.27, 1.05), (0.055, 0.40, 0.72), (0.52, 0.40, 0.7)) if nublado else ((0.055, 0.40, 0.72),):
            self.figura(("nube", noche), W * fx, base * fy, 142 * e, 68 * e, lambda d, k, e=e: nube(d, k * e))
        cerros = ((0.72, m.ram, "RAM", 0.245, "#4B8391", "#356874", True), (0.215, m.cpu, "CPU", 0.185, "#5D9A8E", "#457D73", False), (0.455, m.gpu, "GPU", 0.156, "#74AE96", "#5A947D", False))
        techo = base - 255  # lo más alto que puede llegar un cerro: debajo de la hora
        for fx, uso, nombre, fw, claro, sombra, nieve in cerros:
            an, cx = W * fw, W * fx
            al = 60 + self.pct(uso.pct) * (techo - 40)
            if noche:
                claro, sombra = _mezcla(claro, "#0C1A33", 0.5), _mezcla(sombra, "#0C1A33", 0.5)
            self.figura(("cerro", nombre, uso.pct, noche), cx - an, base - al, an * 2, al + 4, lambda d, k, an=an, al=al, c=claro, s=sombra, n=nieve: self._cerro(d, k, an, al, c, s, n and al > 180))
            self.t(cx, base - al - 45, uso.texto, 30, oscuro, b=True, ancla="center")
            self.t(cx, base - al - 19, f"{nombre} · {uso.detalle}" if uso.pct is not None else nombre, 15, oscuro, ancla="center")
        self.figura(("prado", noche), 0, base - 20, W, 100, lambda d, k: self._prado(d, k, W, noche), suave=2)
        self.r(0, base + 78, W, H - base - 78, self.FONDO)
        # Arriba
        blanco, tinta = "#FEFEFE", "#12313F"
        x = M + self.t(M, 42, "J.A.R.V.I.S.", 20, oscuro, b=True) + 8
        self.poner_orbe(x + 23, 42, _mezcla(*cielo, 42 / (alto * 0.75)))
        x += 54
        texto = f"AURA: {m.texto_luces}"
        w = self.medir(texto, 14, negrita=True) + 30
        self._pildora("aura", x, w, texto, blanco, tinta)
        x += w + 8
        avisos = f"{m.texto_avisos} avisos" if m.avisos else "Avisos"
        textos, fin = {"comandos": "Comandos", "compacto": "Compacto", "campana": avisos}, W - M
        for nombre, bx, bw in self.a_la_derecha(W - M, [(n, self.medir(s, 14, negrita=True) + 30) for n, s in textos.items()], 8):
            rojo = nombre == "campana" and m.avisos > 0
            self._pildora(nombre, bx, bw, textos[nombre], "#C23F1C" if rojo else blanco, blanco if rojo else tinta)
            fin = bx
        self.redondeado(x, 20, fin - 8 - x, 44, 22, "#12313F" if not noche else "#1E3A57")
        self.poner_estado(x + 18, 42, fin - x - 44, 14, fondo="#12313F" if not noche else "#1E3A57", color=blanco, b=True, ancla="center")
        self.t(M, 112, m.saludo, self.que_entre(m.saludo, 40, W * 0.55, negrita=True), oscuro, b=True, ancho=W * 0.56)
        self.t(M, 147, m.fecha, 17, oscuro)
        self.t(W - M, 126, m.hora, 82, oscuro, b=True, ancla="e")
        # El valle, con los datos
        T = W - 2 * M
        c1, c2, c3 = M, M + T * 0.355, M + T * 0.725
        w1, w2, w3 = T * 0.32, T * 0.33, T * 0.275
        y = base + 104
        self._titulo(c1, y, f"{m.grados} °C, {m.cielo}" if m.hay_clima else "Sin datos del clima", w1)
        uno = ", ".join(p for p in (f"Lluvia {m.lluvia} %" if m.lluvia is not None else "", f"humedad {m.humedad} %" if m.humedad else "", f"viento {m.viento} km/h" if m.viento else "") if p)
        dos = ". ".join(p for p in (f"Mín. {m.minima}°, máx. {m.maxima}°" if m.minima and m.maxima else "", f"Sol {m.sol[0]} a {m.sol[1]}" if m.sol else "") if p)
        self.t(c1, y + 27, uno, 14, ancho=w1)
        self.t(c1, y + 47, dos, 14, ancho=w1)
        tw = self.medir("Escuchar el resumen", 15, negrita=True)
        self.redondeado(c1, y + 68, tw + 54, 46, 23, self.SOL)
        self.simbolo("play", c1 + 24, y + 91, 17, tinta)
        self.t(c1 + 38, y + 91, "Escuchar el resumen", 15, tinta, b=True)
        self.zona("resumen", c1, y + 68, tw + 54, 46)
        self._titulo(c2, y, "Discos")
        discos = self.discos(m, 4)
        paso = min(27, 92 / max(1, len(discos)))
        for i, d in enumerate(discos):
            dy, bw = y + 30 + i * paso, w2 - 30 - 116
            self.t(c2, dy, d.unidad, 15, b=True)
            self.redondeado(c2 + 30, dy - 5, bw, 10, 5, self.POZO)
            self.redondeado(c2 + 30, dy - 5, max(10, bw * d.pct / 100), 10, 5, "#FF9C73" if d.alerta else self.VERDE)
            self.t(c2 + w2, dy, f"{d.pct} %, {d.libre}", 14, ancla="e")
            self.zona(f"disco {d.unidad}", c2 - 4, dy - paso / 2, w2 + 8, paso)
        self._titulo(c3, y, "Máquina")
        for i, (nombre, valor, alerta) in enumerate(self.datos_maquina(m)):
            n = self.t(c3, y + 28 + i * 25, nombre, 14, self.SUAVE)
            self.t(c3 + w3, y + 28 + i * 25, valor, 14, self.ALERTA if alerta else None, b=True, ancla="e", ancho=w3 - n - 8)
        y += 148
        self._titulo(c1, y, f"Servicios: {m.activos} de {len(m.servicios)}")
        for i, (nombre, ok) in enumerate(m.servicios):
            sx, sy = c1 + (i % 2) * w1 / 2, y + 29 + (i // 2) * 25
            color = self.VERDE if ok else ("#FF9C73" if ok is False else self.SUAVE)
            self.disco(sx + 5, sy, 4.5, color if ok is not None else "", "" if ok is not None else color, 1.5)
            self.t(sx + 17, sy, nombre, 14, self.TINTA if ok else color, ancho=w1 / 2 - 20)
        self._titulo(c2, y, m.rotulo_sonido, w2)
        self.poner_titulo(c2, y + 27, w2, 15, m.titulo, b=True)
        self.t(c2, y + 47, m.artista, 14, self.SUAVE, ancho=w2)
        for i, (nombre, s) in enumerate((("anterior", "anterior"), ("pausa", "pausa" if m.reproduciendo else "play"), ("siguiente", "siguiente"))):
            if i == 1:
                self.disco(c2 + 71, y + 86, 22, self.TINTA)
            self.simbolo(s, c2 + 21 + i * 50, y + 86, 18, self.FONDO if i == 1 else self.TINTA)
            self.zona(nombre, c2 - 1 + i * 50, y + 64, 44, 44, redonda=True)
        tv = self.medir("100 %", 14)
        vx, vw = c2 + 156, w2 - 166 - tv
        self.redondeado(vx, y + 83, vw, 6, 3, self.POZO)
        if m.volumen:
            self.redondeado(vx, y + 83, max(6, vw * self.pct(m.volumen)), 6, 3, self.TINTA)
        self.zona_volumen(vx, y + 72, vw, 28)
        self.t(c2 + w2, y + 86, self.volumen_texto(m), 14, ancla="e")
        self.zona_silencio(c2 + w2 - tv, y + 72, tv, 28)
        self._titulo(c3, y, "Próximo")
        self.parrafo(c3, y + 27, w3, m.proximo, 15, 19, maximo=1)
        self._titulo(c3, y + 60, "Auriculares")
        self.t(c3, y + 87, f"Logitech G533, {m.auriculares}" + (f", {m.bateria} %" if m.bateria is not None else ""), 15, ancho=w3)
        y_dock = H - 74
        self.l(M, y_dock - 2, W - M, y_dock - 2, color="#2C6B5C")
        for clave, texto, dx, dw in self.dock(M, y_dock + 4, T, 62):
            self.icono(clave, dx + dw / 2, y_dock + 24, 22, self.TINTA)
            self.t(dx + dw / 2, y_dock + 49, texto, 13, ancla="center", ancho=dw - 2)

    @staticmethod
    def _cerro(d, k, an, al, claro, sombra, nieve) -> None:
        q = lambda p: [((an + x * an) * k, (al - y * al) * k) for x, y in p]
        der = [(0, 1), (.16, .80), (.36, .60), (.52, .36), (.78, .22), (1, 0)]
        d.polygon(q([(-1, 0), (-.72, .30), (-.5, .42), (-.3, .72), (-.14, .84), *der]), fill=claro)
        d.polygon(q([*der, (.1, 0), (.12, .4), (-.03, .62)]), fill=sombra)
        if nieve:
            d.polygon(q([(0, 1), (-.14, .84), (-.2, .79), (-.08, .81), (-.02, .74), (.06, .82), (.16, .80)]), fill="#FFFFFF")

    @staticmethod
    def _prado(d, k, w, noche) -> None:
        verde, valle = _mezcla("#2C6B5C", "#0C1A33", 0.35 if noche else 0), "#123A35"
        pasos = range(0, round(w) + 8, 8)
        loma = lambda x: 12 + 10 * math.sin(x / w * 7 + 0.6)
        d.polygon([(0, 100 * k), *((x * k, loma(x) * k) for x in pasos), (w * k, 100 * k)], fill=verde)
        d.polygon([(0, 100 * k), *((x * k, (56 + 5 * math.sin(x / w * 6 + 2)) * k) for x in pasos), (w * k, 100 * k)], fill=valle)
        for fx, a in ((.02, 62), (.048, 46), (.077, 70), (.112, 42), (.44, 34), (.464, 42), (.487, 30), (.877, 48), (.908, 70), (.944, 52), (.977, 74)):
            x, y = fx * w, 74
            for i in range(3):
                b = a * (0.42 - i * 0.09)
                d.polygon([((x - b) * k, (y - a * i * 0.28) * k), (x * k, (y - a * (0.46 + i * 0.27)) * k), ((x + b) * k, (y - a * i * 0.28) * k)], fill="#0E2E2A")


# --- 7 · Afiche: tipografía suiza; la hora manda y un único rojo marca lo que hay que mirar -------------------------

class Afiche(_Comun):
    FONDO, TINTA, ALERTA, REALCE = "#FDFDFD", "#111111", "#D81E05", "#D81E05"
    TENUE, LINEA = "#5F5F5F", "#D9D9D9"
    LETRAS = {"texto": ("Inter Tight", "Inter", "Segoe UI")}

    def _rotulo(self, x, y, w, texto):
        self.r(x, y, w, 3, self.TINTA)
        self.t(x, y + 20, texto, 17, b=True, ancho=w)
        return y + 38

    def _fila(self, x, y, w, a, b, alerta=False):
        n = self.t(x, y + 13, a, 15, ancho=w - 50)
        self.t(x + w, y + 13, b, 15, self.ALERTA if alerta else None, b=True, ancla="e", ancho=w - n - 6)
        self.l(x, y + 27, x + w, y + 27, color=self.LINEA)

    def _hora(self, hora: str, x: float, y: float, w: float, h: float) -> None:
        """Con PIL: Tk dibuja las letras gigantes sin suavizar."""
        try:
            from PIL import ImageFont

            import jarvis_fuentes

            archivo = next(jarvis_fuentes.carpeta().glob("Inter[[]*.ttf"))
            prueba = ImageFont.truetype(str(archivo), 200)
            prueba.set_variation_by_axes([32, 700])
            x0, y0, x1, y1 = prueba.getbbox(hora)
            factor = min(w / (x1 - x0), h / (y1 - y0))

            def pintar(d, k):
                letra = ImageFont.truetype(str(archivo), max(1, round(200 * factor * k)))
                letra.set_variation_by_axes([32, 700])
                a = letra.getbbox(hora)
                d.text((-a[0], h * k - a[3]), hora, font=letra, fill=self.TINTA)
            self.figura(("hora", hora), x, y, w, h, pintar, suave=2)
        except Exception:
            logging.debug("La hora gigante, con las letras de Tk.", exc_info=True)
            tam = min(300 * w / max(1, self.medir(hora, 300, negrita=True)), h * 1.32)
            self.t(x - tam * 0.05, y + h / 2, hora, tam, b=True)

    def dibujar(self, m: Modelo) -> None:
        W, H, M, G = self.W, self.H, 36, 24
        C = (W - 2 * M - 3 * G) / 4
        x = [M + i * (C + G) for i in range(4)]
        n = self.t(M, 40, "J.A.R.V.I.S.", 19, b=True)
        self.poner_orbe(M + n + 34, 40)
        a = self.t(x[1], 40, "AURA", 15, b=True)
        b = self.t(x[1] + a + 6, 40, m.texto_luces, 15, ancho=C - a - 6)
        self.zona("aura", x[1] - 6, 18, a + b + 18, 44)
        textos, fin = {"comandos": "Comandos", "compacto": "Compacto", "campana": m.texto_avisos if m.avisos else ""}, W - M
        for nombre, bx, bw in self.a_la_derecha(W - M, [("comandos", self.medir("Comandos", 15) + 12), ("compacto", self.medir("Compacto", 15) + 12), ("campana", 44)], 6):
            if nombre == "campana":
                self.r(bx, 18, 44, 44, self.ALERTA if m.avisos else "", "" if m.avisos else self.TINTA, 2)
                if m.avisos:
                    self.t(bx + 22, 40, textos[nombre], 15, "#FEFEFE", b=True, ancla="center")
                else:
                    self.simbolo("campana", bx + 22, 40, 20, self.TINTA)
            else:
                self.t(bx + bw / 2, 40, textos[nombre], 15, ancla="center")
            self.zona(nombre, bx, 18, bw, 44)
            fin = bx
        self.poner_estado(x[2], 40, fin - x[2] - 10, 15, b=True)
        # La hora, tan grande como entre en tres columnas
        y_dock = H - 60
        arriba, abajo = 82, y_dock - 622
        ancho = 3 * C + 2 * G
        self._hora(m.hora, M, arriba + 10, ancho, abajo - arriba - 26)
        lineas = self.renglones(m.saludo + ".", C, 2, 24, negrita=True) + [m.dia, m.fecha.removeprefix(m.dia).strip()]
        for i, linea in enumerate(reversed(lineas)):
            self.t(x[3], abajo - 24 - i * 30, linea, 24, b=True, ancho=C)
        # Los números
        y = abajo + 10
        lluvia = ("Lluvia", m.lluvia, f"{m.grados} °C, {m.cielo}" if m.hay_clima else m.cielo, (m.lluvia or 0) >= 90)
        for i, (nombre, valor, detalle, alerta) in enumerate((("CPU", m.cpu.pct, m.cpu.detalle, m.cpu.alerta), ("GPU", m.gpu.pct, m.gpu.detalle, m.gpu.alerta),
                                                              ("RAM", m.ram.pct, m.ram.detalle, m.ram.alerta), lluvia)):
            color = self.ALERTA if alerta else self.TINTA
            self.r(x[i], y, C, 3, color)
            w = self.t(x[i], y + 21, nombre, 15, b=True)
            self.t(x[i] + C, y + 21, detalle, 15, self.TENUE, ancla="e", ancho=C - w - 8)
            w = self.t(x[i] - 4, y + 82, "--" if valor is None else str(valor), 90, color, b=True)
            if valor is not None:
                self.t(x[i] + w, y + 104, "%", 32, color, b=True)
        y += 156
        y0 = self._rotulo(x[0], y, C, "Discos")
        discos = self.discos(m, 5)
        for i, d in enumerate(discos):
            self._fila(x[0], y0 + i * 28, C, f"{d.unidad} {d.libre} libres", f"{d.pct} %", d.alerta)
            self.zona(f"disco {d.unidad}", x[0], y0 + i * 28, C, 28)
        self._rotulo(x[1], y, C, "Máquina")
        for i, (nombre, valor, alerta) in enumerate(self.datos_maquina(m)):
            self._fila(x[1], y0 + i * 28, C, nombre, valor, alerta)
        self._rotulo(x[2], y, C, f"Servicios: {m.activos} de {len(m.servicios)}")
        for i, (nombre, ok) in enumerate(m.servicios):
            sx, sy, w = x[2] + (i % 2) * C / 2, y0 + 13 + (i // 2) * 28, C / 2 - 11
            self.r(sx, sy - 4, 8, 8, self.TINTA if ok else (self.ALERTA if ok is False else ""), "" if ok is not None else self.TENUE, 1.5)
            self.t(sx + 12, sy, nombre, 13.5, self.ALERTA if ok is False else (self.TINTA if ok else self.TENUE), ancho=w)
        self._rotulo(x[3], y, C, "Afuera")
        filas = [f for f in self.datos_tiempo(m) if f[0] != "Lluvia"][-3:]
        if m.sol:
            filas.append(("Sol", f"{m.sol[0]} a {m.sol[1]}"))
        for i, (nombre, valor) in enumerate(filas):
            self._fila(x[3], y0 + i * 28, C, nombre, valor)
        y += 206
        alto = y_dock - 34 - y
        w = 2 * C + G
        y0 = self._rotulo(M, y, w, m.rotulo_sonido)
        self.poner_titulo(M, y0 + 18, w, 25, m.titulo, b=True)
        self.t(M, y0 + 45, m.artista, 15, self.TENUE, ancho=w)
        for i, (nombre, s) in enumerate((("anterior", "anterior"), ("pausa", "pausa" if m.reproduciendo else "play"), ("siguiente", "siguiente"))):
            bx = M + i * 56
            self.r(bx, y0 + 66, 46, 46, self.TINTA if i == 1 else "", self.TINTA, 2)
            self.simbolo(s, bx + 23, y0 + 89, 20, self.FONDO if i == 1 else self.TINTA)
            self.zona(nombre, bx, y0 + 66, 46, 46)
        tv = self.medir("Volumen 100 %", 15)
        vx, vw = M + 172, w - 172 - tv - 14
        self.r(vx, y0 + 87, vw, 3, "#D0D0D0")
        self.r(vx, y0 + 85, vw * self.pct(m.volumen), 7, self.TINTA)
        self.zona_volumen(vx, y0 + 75, vw, 28)
        self.t(M + w, y0 + 89, f"Volumen {self.volumen_texto(m)}", 15, ancla="e")
        self.zona_silencio(M + w - tv, y0 + 75, tv, 28)
        y0 = self._rotulo(x[2], y, C, "Próximo")
        yy = self.parrafo(x[2], y0 + 13, C, m.proximo, 18, 23, b=True, maximo=2)
        resto = m.proximo_resto or (["Probá «recordame en 20 minutos…»"] if m.proximo == "Nada programado" else [])
        if resto:
            self.parrafo(x[2], yy, C, resto[0], 14, 19, self.TENUE, maximo=2 if yy < y0 + 50 else 1)
        self.t(x[2], y0 + 95, "Auriculares:", 14, b=True)
        self.t(x[2], y0 + 114, f"G533, {m.auriculares}" + (f", {m.bateria} %" if m.bateria is not None else ""), 14, ancho=C)
        self.r(x[3], y, C, alto, self.ALERTA)
        self.simbolo("play", x[3] + 32, y + 36, 34, "#FEFEFE")
        self.t(x[3] + 16, y + alto - 58, "Escuchar", 24, "#FEFEFE", b=True)
        self.t(x[3] + 16, y + alto - 28, "el resumen", 24, "#FEFEFE", b=True, ancho=C - 24)
        self.zona("resumen", x[3], y, C, alto)
        self.r(M, y_dock, W - 2 * M, 3, self.TINTA)
        anchos = [self.medir(texto, 16, negrita=True) for _c, texto in SECCIONES]
        hueco = (W - 2 * M - sum(anchos)) / (len(anchos) - 1)
        px = M
        for (clave, texto), w in zip(SECCIONES, anchos):
            self.t(px, y_dock + 27, texto, 16, b=True)
            self.zona(clave, px - min(8, hueco / 2), y_dock + 5, w + min(16, hueco), 44)
            px += w + hueco


# --- Cuál se muestra ----------------------------------------------------------------------------------------------

# clave: (nombre, en una línea, clase; None: el Inicio de siempre)
TEMAS: dict[str, tuple[str, str, type | None]] = {
    "orbita": ("Órbita", "Futurista, la hora al centro", Orbita),
    PUENTE: ("Puente de mando", "El de siempre, con tus colores", None),
    "hifi": ("Hi-Fi", "Un equipo de audio y agujas", HiFi),
    "horizonte": ("Horizonte", "Un paisaje que mide la PC", Horizonte),
    "fosforo": ("Fósforo", "Retro, terminal ámbar", Fosforo),
    "escritorio": ("Escritorio", "Retro, PC de los 90", Escritorio),
    "matutino": ("El matutino", "Clásico, la tapa del diario", Matutino),
    "afiche": ("Afiche", "Minimalista, hora gigante", Afiche),
}


def nombre_valido(nombre: str | None) -> str:
    return nombre if nombre in TEMAS else POR_DEFECTO


def elegido() -> str:
    try:
        import jarvis_core

        return nombre_valido(jarvis_core.obtener_preferencia(PREFERENCIA))
    except Exception:
        logging.warning("No pude leer el tema de inicio; uso «%s».", POR_DEFECTO, exc_info=True)
        return POR_DEFECTO


def construir(app, page):
    """El Inicio con el tema elegido. Si un tema falla al armarse, el de siempre."""
    import jarvis_ui_inicio

    clase = TEMAS[elegido()][2]
    if clase is not None:
        try:
            vista = clase(app, page)
            app._vista_inicio = vista
            return vista
        except Exception:
            logging.exception("El tema de inicio no se pudo armar; muestro el de siempre.")
            for hijo in page.winfo_children():
                hijo.destroy()
    return jarvis_ui_inicio.construir(app, page)
