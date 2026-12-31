"""Las luces siguen el juego: la vida en los ventiladores de la PC (2026-12-26, antes en el techo) y cada golpe en el foco
de la PC (2026-12-18, pedido del usuario). Sin las luces de los ventiladores, la vida va al techo.

Empieza con GTA VI. La vida se lee de la pantalla: un rectángulo chico arriba a la izquierda de la ventana del juego,
unas 20 veces por segundo y solo con el juego a la vista. No se tocan los archivos ni la memoria del juego. El mando
no sirve como fuente: DSX deja mandarle colores y vibración, pero no leer lo que le manda el juego.

La barra de GTA VI tiene tres diseños conocidos, y ``Ojo`` los prueba todos. El del 2026-12-30 (``LectorCorazon``) dibuja
la vida en rosa, con un corazón al lado, y debajo la energía y la concentración. El de diciembre de 2026 (``LectorRosa``, medido
el 2026-12-21 en 2560×1440): 242 px, lo que queda en rosa claro y lo perdido en malva; con cada golpe el pedazo perdido
queda un momento en rojo vivo, y con poca vida **toda** la barra se pone roja y late: ahí la vida termina en la rayita
oscura. El anterior (``LectorVida``, medido el 2026-12-18, ventana de 2560×1409): marco oscuro, lo que queda de vida en
blanco, lo perdido en rosado y el daño recién recibido en rojo. Debajo (o en su lugar) va la de concentración, con el
mismo marco y relleno lila. Si aparece una barra que ninguno conoce (el juego cambió el diseño y las luces quedaron
quietas 45 minutos sin que nada lo dijera), se guarda la imagen en ``logs/juego_barra_desconocida.png`` y se avisa en el
registro. El juego la esconde cuando no hace falta: mientras tanto se mantiene el último color.

- Ventiladores (``vida``): verde al 100 %, amarillo a la mitad y rojo al final; al morir se apagan hasta que reaparecés.
- PC (``golpe``): verde; amarillo en combate (a la vista la barra de vida o la de concentración: el juego las muestra
  al apuntar, pelear o recibir daño) y, en cada golpe, un latido rojo que se apaga rápido y vuelve al amarillo.

``Vigia`` mira los programas abiertos desde que arranca Jarvis: apenas aparece el juego toma los focos (en verde), con
las conexiones de ``jarvis_focos_musica.SINCRO`` (cada foco acepta una sola). Al cerrarlo vuelven a como estaban. Una orden a mano a uno de esos focos lo corta hasta la próxima vez que se abra el juego.
"""

from __future__ import annotations

import ctypes
import logging
import os
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, replace

import numpy as np

import jarvis_focos as focos_mod
import jarvis_focos_musica as musica
import jarvis_games_watch
import jarvis_ventiladores

LECTURAS_PARA_MEDIR = 3
LARGOS = (120, 700)  # px que puede medir la barra de vida: cada protagonista tiene la suya y se va extendiendo (la más larga vista: 311)
ANCHO_ZONA = 800  # lo que se mira desde la esquina, para que entre
REVISAR_PROGRAMAS_S = 2  # cada cuánto se mira si el juego está entre los programas abiertos
PREF_LUCES = "juego_luces"  # "0" = no seguir los juegos conocidos al abrirlos
LECTURAS_POR_SEGUNDO = 20
LECTURAS_EN_ESPERA = 4  # con otra ventana tapando el juego
GOLPE_MINIMO = 0.012  # de la vida total: menos que esto es ruido de la lectura
# La barra no salta: se desliza unos 300 ms. Mientras sigue bajando es el mismo golpe, salvo que acelere de nuevo.
PASO_MINIMO, ENTRE_GOLPES_S, GOLPE_LARGO_S = 0.008, 0.14, 0.5
BAJA_LENTA = 0.03  # perder vida de a poco también late, cada 3 %
BRILLO_VIDA = 400  # el techo, al 40 % (pedido del usuario); los ventiladores van con ``BRILLO_PC``
BRILLO_PC = 850
BRILLO_MINIMO = 10  # lo menos que acepta el foco (1 %)
VERDE, AMARILLO = 120, 45  # tonos
COMBATE_S = 5  # cuánto sigue el amarillo después de la última señal de combate
ROJO_NUEVO_S = 0.3  # el tramo rojo de la barra apareció de nuevo: otro golpe
# Al morir el juego saca la barra de la pantalla, a veces antes de que llegue a cero: si desaparece justo después de
# un golpe y quedaba poca vida, es eso. Pasada la espera se supone que reapareciste, con la vida llena.
MUERTE_VIDA, MUERTE_TRAS_GOLPE_S, MUERTE_SIN_BARRA_S = 0.35, 1.5, 0.7
MUERTE_CASI_SIN_VIDA = 0.12  # con tan poca, el juego no esconde la barra: si se va, moriste (tardó 3 s el 2026-12-21)
FRANJAS_MUERTE = (0.60, 0.65), (0.22, 0.27)  # del alto de la ventana: debajo y arriba del cartel «MORISTE»
MUERTE_SIN_PANTALLA_S = 4  # la barra se fue con poca vida, pero nunca se vio la pantalla de la muerte: no sería eso
ESPERA_TRAS_MORIR_S = 30


@dataclass(frozen=True, slots=True)
class Perfil:
    """Un juego conocido. Las medidas son de una ventana de ``alto`` px y se escalan a la real."""

    clave: str
    nombre: str
    titulo: re.Pattern  # de la ventana del juego
    programa: re.Pattern  # cómo se llama entre los programas abiertos (el lanzador no cuenta)
    alto: int
    zona: tuple[int, int]  # ancho y alto de lo que se captura desde la esquina de la ventana
    izquierda: int  # primera columna de adentro de la barra
    largo: int
    arriba: int  # fila del borde de arriba
    grosor: int  # de borde a borde
    largo_concentracion: int


GTA6 = Perfil("gta6", "GTA VI", re.compile(r"(?:grand theft auto|\bgta)\s*(?:vi|6)\b", re.I),
              re.compile(r"^(?:victory[\w-]*|gta(?:6|vi)\w*)\.exe$", re.I), 1409, (480, 130),
              izquierda=86, largo=311, arriba=37, grosor=19, largo_concentracion=155)
PERFILES = (GTA6,)


def perfil_de(texto: str | None) -> Perfil | None:
    return next((p for p in PERFILES if p.titulo.search(texto or "")), None)


# --- Leer la barra -------------------------------------------------------------------------------------------
class LectorVida:
    """Imagen RGB de la esquina de la ventana → vida de 0 a 1, o None si la barra no está a la vista."""

    CORRIMIENTOS = (0, -1, 1, -2, 2, -3, 3, *range(4, 46))  # por si el juego la corre para mostrar otra barra

    def __init__(self, perfil: Perfil) -> None:
        self.perfil = perfil
        self.alto, self.zona = perfil.alto, perfil.zona
        self.largo = perfil.largo
        self._mas_larga = 0
        self.rojo = False  # en la última lectura se vio el tramo rojo: daño recién recibido
        self._corrimiento = self._vueltas = 0

    def leer(self, imagen: np.ndarray) -> float | None:
        pixeles = imagen.astype(np.int16)
        # Sin barra a la vista, la búsqueda larga (~10 ms) va una de cada diez veces.
        self._vueltas += 1
        self.rojo = False
        cerca = self.CORRIMIENTOS[:7] if self._vueltas % 10 else self.CORRIMIENTOS
        for corrimiento in dict.fromkeys((self._corrimiento, *cerca)):
            vida = self._leer_en(pixeles, corrimiento)
            if vida is not None:
                self._corrimiento = corrimiento
                return vida
        return None

    def _leer_en(self, pixeles: np.ndarray, corrimiento: int) -> float | None:
        p = self.perfil
        arriba = p.arriba + corrimiento
        if arriba < 1 or arriba + p.grosor + 2 > pixeles.shape[0]:
            return None
        franja = pixeles[arriba - 1:arriba + p.grosor + 2, p.izquierda:]
        luz = franja.mean(axis=2)
        # El marco: una línea oscura arriba y otra abajo (±1 px por el suavizado).
        marco = (luz[0:3].min(axis=0) < 115) & (luz[p.grosor:p.grosor + 3].min(axis=0) < 115)
        if marco[:60].mean() < 0.85:
            return None
        adentro = np.median(franja[6:p.grosor - 3], axis=0)
        r, g, b = adentro[:, 0], adentro[:, 1], adentro[:, 2]
        # Blanco parejo: el lila de la concentración y el verde agua de la energía no lo son.
        blanco = marco & (adentro.min(axis=1) >= 232) & (adentro.max(axis=1) - adentro.min(axis=1) <= 10)
        vida = _hasta_donde(blanco)
        if vida < 3:
            # Sin vida a la vista: es la barra solo si se ve lo perdido (rosado o rojo) desde el principio.
            perdido = (r >= 205) & (g >= 70) & (g <= 222) & (b >= 85) & (b <= 232) & (r - g >= 22)
            if perdido[:80].mean() < 0.75:
                return None
            vida = 0
        self._crecer(vida)
        recien = slice(vida, vida + 12)
        self.rojo = int(((r >= 235) & (g <= 150) & (b <= 165))[recien].sum()) >= 2
        return min(1.0, vida / self.largo)

    def _crecer(self, vida: int) -> None:
        """El total es la barra entera, con sus dos partes: la división (a 239 px de 311) no es el final. No se
        achica nunca: antes se «aprendía» un largo menor y, al bajar de la división, lo que quedaba de vida pasaba
        por una barra llena (2026-12-18). Solo crece, si la parte blanca la supera varias lecturas seguidas."""
        self._mas_larga = self._mas_larga + 1 if vida > self.largo + 3 else 0
        if self._mas_larga >= LECTURAS_PARA_MEDIR:
            logging.info("Juego: la barra de vida mide %d px (creía que %d).", vida, self.largo)
            self.largo, self._mas_larga = vida, 0

    def concentracion(self, imagen: np.ndarray) -> bool:
        """¿Está a la vista la barra de concentración (lila)? Va debajo de la de vida, o un poco más arriba sola."""
        p = self.perfil
        tramo = imagen[:, p.izquierda:p.izquierda + p.largo_concentracion].astype(np.int16)
        oscuras = (tramo.mean(axis=2) < 115).mean(axis=1) > 0.93
        for y in np.flatnonzero(oscuras[:-p.grosor - 1]):
            if not oscuras[y + p.grosor - 1:y + p.grosor + 2].any():
                continue
            r, g, b = np.median(tramo[y + 5:y + p.grosor - 4, 3:18].reshape(-1, 3), axis=0)
            if r >= 225 and b >= 225 and 205 <= g <= 246 and r - g >= 8 and b - g >= 8:
                return True
        return False


    def en_combate(self, imagen: np.ndarray, vida: float | None) -> bool:
        """El juego muestra la barra de vida o la de concentración al apuntar, pelear o recibir daño."""
        return vida is not None or self.concentracion(imagen)


def medir_barra(imagen: np.ndarray) -> int | None:
    """El largo de la barra de vida (px, con la ventana a 1440), o None si no se distingue. Cambia con el personaje y la partida
    (270, 242 y 184 px el 2026-12-30), y la rayita blanca está siempre en la mitad: se ve con cualquier vida y también de noche,
    cuando el marco se pierde contra el fondo."""
    izquierda = LectorRosa.IZQUIERDA
    columnas = np.median(imagen[43:53, izquierda:].astype(np.int16), axis=0)
    luz, menos = columnas.max(axis=1), columnas.min(axis=1)
    cambios = np.flatnonzero(np.diff(np.concatenate(([0], ((menos >= 130) & (luz - menos <= 25)).astype(np.int8), [0]))))
    marco = None
    for desde, hasta in zip(cambios[::2], cambios[1::2]):
        largo = int(desde + hasta)  # el doble de lo que hay hasta el medio de la rayita
        if not (LARGOS[0] <= largo <= LARGOS[1] and hasta - desde <= 4 and luz[max(0, desde - 2):desde].min() < 105
                and luz[hasta:hasta + 3].min(initial=255) < 105 and largo + 1 < len(luz)
                and luz[largo - 1:largo + 2].min() < 75):  # el borde de la derecha, donde tiene que estar
            continue
        if marco is None:
            franjas = imagen[36:40, izquierda:], imagen[56:60, izquierda:]
            marco = (franjas[0].max(axis=2).min(axis=0) < 100) & (franjas[1].max(axis=2).min(axis=0) < 100)
        if marco[:largo].mean() >= 0.95:
            return largo
    return None


class Medida:
    """El largo de la barra en esta partida. La primera vez se cree enseguida; después, un cambio se confirma con varias
    lecturas, y mientras tanto no se lee la vida."""

    def __init__(self, largo: int) -> None:
        self.largo = largo
        self.cambios = 0  # veces que pasó a medir distinto: otro personaje, o la barra se extendió
        self._medida = False
        self._otra, self._veces = 0, 0

    def revisar(self, imagen: np.ndarray) -> bool:
        """Devuelve si ``largo`` vale para esta imagen."""
        visto = medir_barra(imagen)
        if visto is None:
            return True
        if abs(visto - self.largo) <= 2:
            self._medida, self._veces = True, 0
            return True
        self._veces = self._veces + 1 if abs(visto - self._otra) <= 2 else 1
        self._otra = visto
        if self._medida and self._veces < LECTURAS_PARA_MEDIR:
            return False
        logging.info("Juego: la barra de vida mide %d px (creía que %d).", visto, self.largo)
        self.cambios += self._medida
        self.largo, self._medida, self._veces = visto, True, 0
        return True


class LectorRosa:
    """La barra de diciembre de 2026. Mismo trato que ``LectorVida``: imagen → vida de 0 a 1, o None."""

    alto, zona = 1440, (ANCHO_ZONA, 160)
    IZQUIERDA, LARGO = 84, 242  # el largo es el de la primera partida que se vio: se mide (``Medida``)
    MARCO = ((36, 40), (56, 60))  # filas donde está la línea oscura de arriba y la de abajo
    ADENTRO = (43, 53)
    DIVISION = 4  # columnas a cada lado de la mitad: una marca blanca entre dos líneas, que no dice nada de la vida
    VIDA, PERDIDA, TODA_ROJA = (254, 223, 255), (178, 145, 156), (156, 18, 18)
    FILA_SOLA = (55, 65)  # sin la de vida, la de concentración queda un poco más abajo que ``ADENTRO``
    FILA_SEGUNDA = (84, 92)  # la barra de abajo: energía (celeste) al correr, o concentración (lila) al apuntar

    def __init__(self) -> None:
        self.rojo = False
        self.critica = False  # toda roja: queda muy poca vida
        self.medida = Medida(self.LARGO)

    @staticmethod
    def _cerca(columnas: np.ndarray, color: tuple[int, int, int], margen: int = 26) -> np.ndarray:
        return np.abs(columnas - color).max(axis=1) <= margen

    def leer(self, imagen: np.ndarray) -> float | None:
        self.rojo = self.critica = False
        if not self.medida.revisar(imagen):
            return None
        largo = self.medida.largo
        barra = imagen[:, self.IZQUIERDA:self.IZQUIERDA + largo].astype(np.int16)
        for desde, hasta in self.MARCO:
            if (barra[desde:hasta].max(axis=2).min(axis=0) < 100).mean() < 0.85:
                return None
        columnas = np.median(barra[slice(*self.ADENTRO)], axis=0)
        r, g, b = columnas[:, 0], columnas[:, 1], columnas[:, 2]
        util = np.ones(largo, dtype=bool)
        util[largo // 2 - self.DIVISION:largo // 2 + self.DIVISION] = False
        raya = columnas.max(axis=1) < 105
        vida, perdida = self._cerca(columnas, self.VIDA), self._cerca(columnas, self.PERDIDA)
        # Lo recién perdido: rojo vivo que se va apagando hasta el malva.
        recien = (r >= 150) & (g >= 40) & (g < 146) & (r - g >= 30) & (b - g >= -10)
        if (vida | perdida | recien | raya)[util].mean() >= 0.93 and (vida | perdida)[util].mean() >= 0.5:
            self.rojo = int(((r >= 225) & (g <= 125) & recien)[util].sum()) >= 3
            if vida[:3].any():
                return self._hasta(~(vida | ~util))
            # Toda del color de lo perdido y sin rojo vivo no es vida cero (con poca vida, la barra se pone toda roja): es la barra
            # llena a medio aparecer sobre algo oscuro (2026-12-26).
            return 0.0 if self.rojo else None
        # Poca vida: lo que queda late entre rojo vivo y el mismo rojo de lo perdido; termina en la primera raya.
        rojas = (r >= 110) & (g <= 90) & (b <= 100) & (r - g >= 60)
        if (rojas | raya)[util].mean() < 0.93 or self._cerca(columnas, self.TODA_ROJA, 30)[util].mean() < 0.6:
            return None
        self.critica = True
        rayas = np.flatnonzero(raya & util)
        rayas = rayas[(rayas > 2) & (rayas < largo - 3)]
        return float(rayas[0]) / largo if len(rayas) else 0.0

    def _hasta(self, corta: np.ndarray) -> float:
        """La vida llega hasta la primera columna que no lo es (los dos bordes suavizados cuentan)."""
        cortes = np.flatnonzero(corta[2:]) + 2
        fin = int(cortes[0]) if len(cortes) else len(corta)
        return 1.0 if fin >= len(corta) - 3 else fin / len(corta)

    def _otra_barra(self, imagen: np.ndarray, filas: tuple[int, int]) -> str | None:
        tramo = imagen[slice(*filas), self.IZQUIERDA + 3:self.IZQUIERDA + 14].astype(np.int16)
        r, g, b = np.median(tramo.reshape(-1, 3), axis=0)
        if tramo.std(axis=(0, 1)).max() > 9 or b < 235:
            return None
        return "energia" if g >= 235 and 125 <= r <= 190 else "concentracion" if 155 <= g <= 195 and 195 <= r <= 232 else None

    def en_combate(self, imagen: np.ndarray, vida: float | None) -> bool:
        """La vida a la vista, o la de concentración. Con la de energía no: se está corriendo o recién entrando."""
        if self._otra_barra(imagen, self.FILA_SEGUNDA) == "energia":
            return False
        return vida is not None or any(self._otra_barra(imagen, filas) == "concentracion"
                                       for filas in (self.ADENTRO, self.FILA_SOLA))


class LectorCorazon:
    """La barra del 2026-12-30, medida en 2560×1440 con las imágenes de las partidas del usuario: la vida, la energía y la
    concentración, cada una con su ícono en un círculo; solo se ven las que hacen falta. La vida es hasta donde llega el rosa
    desde la izquierda, sin mirar de qué color es lo perdido, y que la barra está ahí lo dice el círculo del ícono, que no
    cambia con la vida. Con poca vida, como en ``LectorRosa``: toda roja, y lo que queda termina en la rayita oscura."""

    alto, zona = 1440, (ANCHO_ZONA, 160)
    IZQUIERDA, LARGO = 85, 269
    ADENTRO = (43, 53)
    CIRCULO, ANILLO = ((45, 50), (70, 74)), (43, 76)  # columnas: el fondo del ícono a los lados del dibujo, y su borde
    VIDA, FONDO_ICONO = (238, 167, 192), (58, 58, 58)
    RENGLONES = (55, 65), (83, 93), (123, 133)  # las otras dos barras: sola (al apuntar), segunda o tercera
    MOVIDA = 3  # columnas: menos que esto es ruido

    def __init__(self, reloj=time.monotonic) -> None:
        self.rojo = self.critica = False
        self.firma: tuple | None = None  # los colores de lo que no es vida: ``Ojo`` guarda una imagen de cada uno
        self.medida = Medida(self.LARGO + 1)  # la primera columna de adentro, a medias, no se mira
        self._reloj = reloj
        self._ultima: float | None = None
        self._ultimo_largo = 0
        self._concentracion: int | None = None
        self._combate_hasta = -1e9

    @property
    def largo(self) -> int:
        return self.medida.largo - 1

    def hay_barra(self, imagen: np.ndarray) -> bool:
        """El ícono de la vida está a la vista, aunque la barra no se entienda."""
        return self._icono(imagen[slice(*self.ADENTRO)].astype(np.int16))

    @staticmethod
    def _cerca(columnas: np.ndarray, color, margen: int = 26) -> np.ndarray:
        return np.abs(columnas - np.asarray(color)).max(axis=-1) <= margen

    def _icono(self, filas: np.ndarray) -> bool:
        """El círculo gris parejo con su borde oscuro, a los dos lados del dibujo."""
        fondo = np.concatenate([filas[:, desde:hasta] for desde, hasta in self.CIRCULO], axis=1).reshape(-1, 3)
        medio = np.median(fondo, axis=0)
        if medio.max() - medio.min() > 14 or not 40 <= medio.mean() <= 110 or fondo.std(axis=0).max() > 8:
            return False
        centro = filas[3:7]  # es redondo: más arriba y más abajo, en esas columnas ya se ve el fondo
        return all(centro[:, x].mean() < medio.mean() - 8 for x in self.ANILLO)

    def _tramo(self, columnas: np.ndarray, es_vida: np.ndarray) -> float:
        """Hasta dónde llega, de 0 a 1; la marca de la división no la corta."""
        es_vida = es_vida.copy()
        es_vida[:2] = True  # el borde suavizado
        mitad = self.medida.largo // 2
        es_vida[mitad - 5:mitad + 4] = es_vida[mitad - 6]
        fin = int(np.argmin(es_vida)) if not es_vida.all() else len(es_vida)
        return 1.0 if fin >= len(es_vida) - 3 else fin / len(es_vida)

    def leer(self, imagen: np.ndarray) -> float | None:
        self.rojo = self.critica = False
        self.firma = None
        filas = imagen[slice(*self.ADENTRO)].astype(np.int16)
        if not self._icono(filas) or not self.medida.revisar(imagen):
            return None
        columnas = np.median(filas[:, self.IZQUIERDA:self.IZQUIERDA + self.largo], axis=0)
        r, g = columnas[:, 0], columnas[:, 1]
        principio = np.median(columnas[2:6], axis=0)
        roja = principio[0] >= 110 and principio[1] <= 90 and principio[2] <= 100 and principio[0] - principio[1] >= 60
        vida = None
        # Apareciendo de a poco todavía no: el fondo se trasluce y cortaría el rosa (el gris del ícono lo delata).
        entera = self._cerca(np.median(filas[:, slice(*self.CIRCULO[0])].reshape(-1, 3), axis=0), self.FONDO_ICONO, 14)
        if entera and self._cerca(principio, self.VIDA, 16):
            vida = self._tramo(columnas, self._cerca(columnas, self.VIDA))
            fin = round(vida * self.largo)
            self.rojo = int(((r >= 200) & (g <= 125) & (r - g >= 80))[fin:].sum()) >= 3
        elif roja:
            self.critica = True
            # Late: lo que queda y lo perdido cambian de rojo, pero siempre los separa la rayita.
            hasta_la_raya = self._tramo(columnas, columnas.max(axis=1) >= 105)
            vida = hasta_la_raya if hasta_la_raya < 0.6 else self._ultima if (self._ultima or 1) < 0.4 else None
        fin = round((vida or 0) * self.largo)
        resto = columnas[max(fin + 4, 4):self.largo - 3]
        colores = {tuple(int(c) // 40 for c in color) for color in resto[::6]} if vida != 1.0 else set()
        self.firma = (vida is None, self.critica, self.rojo, tuple(sorted(colores))[:3])
        self._anotar_golpe(imagen, vida)
        return vida

    def _otra_barra(self, imagen: np.ndarray, cual: str) -> np.ndarray | None:
        """Las columnas de la energía (celeste) o la concentración (lila), en el renglón donde esté; None: no se ve. El color
        exacto cambia con el brillo del juego: se mira cuál es, no cuánto."""
        for desde, hasta in self.RENGLONES:
            filas = imagen[desde:hasta].astype(np.int16)
            if not self._icono(filas):
                continue
            columnas = np.median(filas[:, self.IZQUIERDA:self.IZQUIERDA + self.LARGO], axis=0)
            if self._es(columnas[3:15], cual).all():
                return columnas
        return None

    @staticmethod
    def _es(columnas: np.ndarray, cual: str) -> np.ndarray:
        r, g, b = columnas[:, 0], columnas[:, 1], columnas[:, 2]
        if cual == "energia":
            return (g >= 170) & (g - r >= 70) & (b >= 140)
        return (b >= 190) & (b - r >= 55) & (b - g >= 75)

    def _anotar_golpe(self, imagen: np.ndarray, vida: float | None) -> None:
        """Perder vida, tenerla en rojo o gastar concentración es combate aunque se esté corriendo."""
        if abs(self.largo - self._ultimo_largo) > 2:  # la del otro protagonista, o recién extendida: no se compara con la de antes
            self._ultima, self._concentracion, self._ultimo_largo = None, None, self.largo
        lila = self._otra_barra(imagen, "concentracion")
        usada = int(np.argmin(self._es(lila, "concentracion")[3:])) if lila is not None else None
        bajo = vida is not None and self._ultima is not None and self._ultima - vida >= self.MOVIDA / self.largo
        gasta = usada is not None and self._concentracion is not None and self._concentracion - usada >= self.MOVIDA
        if bajo or gasta or self.rojo or self.critica:
            self._combate_hasta = self._reloj() + COMBATE_S
        if vida is not None:
            self._ultima = vida
        if usada is not None:
            self._concentracion = usada

    def en_combate(self, imagen: np.ndarray, vida: float | None) -> bool:
        """La vida o la concentración a la vista: el juego las muestra al apuntar, pelear o recibir daño. Con la de energía
        no, como en ``LectorRosa``: se está corriendo o recién entrando."""
        if self._reloj() < self._combate_hasta:
            return True
        if self._otra_barra(imagen, "energia") is not None:
            return False
        return vida is not None or self._otra_barra(imagen, "concentracion") is not None


def barra_desconocida(imagen: np.ndarray) -> bool:
    """¿Hay algo con forma de barra (dos líneas oscuras y un relleno claro y parejo) arriba a la izquierda?"""
    tramo = imagen[20:75, 92:190].astype(np.int16)
    oscuras = (tramo.max(axis=2) < 100).mean(axis=1) > 0.95
    for y in np.flatnonzero(oscuras):
        for grosor in range(15, 27):
            if y + grosor < len(oscuras) and oscuras[y + grosor]:
                relleno = tramo[y + 5:y + grosor - 4]
                if len(relleno) and relleno.std(axis=(0, 1)).max() < 8 and np.median(relleno, axis=(0, 1)).max() >= 170:
                    color = np.median(relleno, axis=(0, 1))
                    r, g, b = color
                    # La lila (concentración) y la celeste (energía) se conocen: aparecen solas al apuntar o correr.
                    return not (b >= 235 and 125 <= r <= 232 and g >= 155 or any(
                        LectorCorazon._es(color[None], cual)[0] for cual in ("energia", "concentracion")))
    return False


def pantalla_de_muerte(franja: np.ndarray, apenas: bool = False) -> bool:
    """«MORISTE»: el juego tiñe **toda** la pantalla de rojo (138 de rojo de más en la franja que se mira; con poca vida,
    que solo tiñe los bordes, menos de 60). Vale también si te matan de un tiro: la barra se va sin mostrar esa baja.
    ``apenas``: los ~2 s de antes, en los que la imagen ya no tiene otros colores pero el rojo es suave (34 a 43)."""
    puntos = franja[::4, ::8].astype(np.int16)
    r, g, b = puntos[..., 0], puntos[..., 1], puntos[..., 2]
    rojo, parejo = (25, 0.97) if apenas else (75, 0.96)
    return float((r - g).mean()) >= rojo and float(((np.abs(g - b) <= 30) & (r >= g - 4)).mean()) >= parejo


class PantallaMuerte:
    """Sigue la muerte de principio a fin: imagen desteñida → «MORISTE» → pantalla negra → otra vez el juego. Es una sola
    muerte y va siempre en ese orden, para que el foco se apague una vez y se prenda una vez [2026-12-21: la imagen
    desteñida cambia mucho y, a los 0,7 s, parecía que el juego ya había vuelto: el foco se prendía y se apagaba de nuevo]."""

    VECES = 3  # lecturas seguidas para creerlo (cada una, ~0,1 s)
    ROJO_SOLO_S = 1.5  # sin la imagen desteñida antes, el rojo tiene que durar: un destello rojo no es «MORISTE» (2026-12-30: duró
    # menos de 1 s y las luces se apagaron con el personaje vivo; en las muertes de verdad dura más de 3 s)
    RECIEN_S = 3.0  # el rojo suave solo se busca apenas desaparece la barra
    ESPERA_CARTEL_S = 5.0  # de la imagen desteñida al rojo pleno pasan ~2 s: si no llega, no era una muerte
    VOLVIO_S = 1.0  # el juego (ni rojo ni negro) a la vista todo este rato: reapareció
    VOLVIO_BARRA_S = 0.6  # o la barra de vida, que en la muerte no está
    OTRA_MUERTE_S = 10.0  # después de reaparecer, no se vuelve a morir hasta ver la barra o que pase esto

    def __init__(self) -> None:
        self.activa = self.segura = False  # segura: se vio el rojo pleno
        self.negra = False  # la pantalla está negra
        self._veces = 0
        self._suaves = 0
        self._roja_desde: float | None = None
        self._desde = self._volviendo = self._con_barra = None
        self._bloqueada_hasta = -1e9
        self._fases: list[tuple[str, float]] = []

    def barra(self, ahora: float) -> bool:
        """Se ve la barra de vida. Devuelve si vale: en medio de una muerte, un cuadro suelto no la termina."""
        self._veces = self._suaves = 0
        self._roja_desde, self.negra = None, False
        if not self.activa:
            self._bloqueada_hasta = -1e9
            return True
        self._con_barra = self._con_barra or ahora
        if ahora - self._con_barra < self.VOLVIO_BARRA_S:
            return False
        self._terminar("la barra de vida", ahora)
        return True

    def anotar(self, franjas: list[np.ndarray], sin_barra: float, ahora: float) -> bool:
        """``franjas``: las de ``FRANJAS_MUERTE``. ``sin_barra``: segundos desde que se vio la barra."""
        self._con_barra = None
        plena = pantalla_de_muerte(franjas[0])
        self.negra = negra = all(float(franja[::4, ::8].mean()) < 8 for franja in franjas)
        suave = not plena and not negra and all(pantalla_de_muerte(franja, apenas=True) for franja in franjas)
        if not self.activa:
            self._roja_desde = (self._roja_desde if self._roja_desde is not None else ahora) if plena else None
            vale = suave and sin_barra <= self.RECIEN_S
            self._veces, self._suaves = (self._veces + 1, self._suaves + vale) if plena or vale else (0, 0)
            larga = plena and ahora - self._roja_desde >= self.ROJO_SOLO_S
            if self._veces < self.VECES or not (self._suaves or larga) or ahora < self._bloqueada_hasta:
                return False
            self.activa, self.segura, self._desde, self._volviendo, self._fases = True, plena, ahora, None, []
        self.segura = self.segura or plena
        self._fase("roja" if plena else "negra" if negra else "desteñida" if suave else "con colores", ahora)
        if plena or negra or suave:
            self._volviendo = None
        elif self._volviendo is None:
            self._volviendo = ahora
        if self.segura:
            if self._volviendo is not None and ahora - self._volviendo >= self.VOLVIO_S:
                self._terminar("el juego", ahora)
        elif ahora - self._desde >= self.ESPERA_CARTEL_S:
            self._terminar("nada: no era una muerte", ahora)
        return self.activa

    def _fase(self, cual: str, ahora: float) -> None:
        if (not self._fases or self._fases[-1][0] != cual) and len(self._fases) < 40:
            self._fases.append((cual, ahora))

    def _terminar(self, que: str, ahora: float) -> None:
        self._fase(que, ahora)
        logging.info("Juego: lo que se vio en la muerte: %s.", " → ".join(
            f"{fase} {cuando - self._desde:.1f} s" for fase, cuando in self._fases))
        self._bloqueada_hasta = ahora + self.OTRA_MUERTE_S
        self.activa = self.segura = False
        self._veces = self._suaves = 0
        self._con_barra = self._roja_desde = None


def _hasta_donde(blanco: np.ndarray) -> int:
    """Dónde termina lo blanco que empieza en la primera columna. Salta la marca de la división (hasta 4 px) si después
    sigue la vida; si lo que sigue es angosto, es la propia marca, que sobre la parte vacía se ve blanca."""
    cambios = np.flatnonzero(np.diff(np.concatenate(([0], blanco.astype(np.int8), [0]))))
    fin = 0
    for desde, hasta in zip(cambios[::2], cambios[1::2]):
        if desde - fin > 4 or fin and hasta - desde < 5:
            break
        fin = int(hasta)
    return fin


# --- De la vida a las luces ------------------------------------------------------------------------------------
def color_vida(vida: float, muerto: bool = False, brillo: int = BRILLO_VIDA) -> tuple[int, int, int]:
    """(H, S, V): verde lleno, amarillo a la mitad, rojo desde el 10 % para abajo; al morir, rojo casi apagado."""
    vida = 0.0 if muerto else max(0.0, min(1.0, vida))
    tono = AMARILLO + (vida - 0.5) * 2 * (VERDE - AMARILLO) if vida >= 0.5 else max(0.0, (vida - 0.1) / 0.4) * AMARILLO
    return round(tono), 1000, BRILLO_MINIMO if muerto else brillo


class Marcador:
    """Lecturas sueltas → la vida que se muestra, los golpes, si se está en combate y si el personaje murió.
    Un golpe se confirma con dos lecturas (50 ms)."""

    def __init__(self) -> None:
        self.vida: float | None = None
        self.muerto = False
        self._pantalla = False  # la muerte se confirmó con la pantalla: dura lo que dure
        self._muerto_hasta = -1e9
        self.como_murio = ""  # para el registro
        self._sin_barra_desde: float | None = None
        self._cortada = False  # la barra se fue con la pantalla en negro (un menú, una carga): eso no es morir
        self._cruda: float | None = None  # la lectura anterior, tal cual (None: no se veía la barra)
        self._paso = 0.0  # cuánto bajó la lectura anterior
        self._posible: float | None = None  # la vida que había antes de un golpe todavía sin confirmar
        self._goteo = 0.0  # lo que se perdió de a poco, sin golpe
        self._ultimo_golpe = self._bajando = self._rojo_visto = -1e9
        self._combate_hasta = -1e9
        self._supuesta = False  # la vida llena de después de morir: la primera lectura la corrige sin contar un golpe
        self._seguidas = 0

    def en_combate(self, ahora: float) -> bool:
        return ahora < self._combate_hasta

    def anotar(self, vida: float | None, ahora: float, combate: bool | None = None, rojo: bool = False,
               muerte: bool = False, hay_barra: bool = False, negra: bool = False, otra_barra: bool = False) -> float:
        """Anota una lectura y devuelve cuánta vida sacó el golpe (0 si no hubo). Vale cualquier daño: balas, caídas,
        choques, fuego. El tramo rojo de la barra alcanza, aunque la vida no haya bajado respecto de lo último que se
        vio (si se curó con la barra escondida, una caída parecía una mejora). ``combate``: lo que dice el lector; sin
        decirlo, alcanza con que la barra esté a la vista. ``muerte``: se ve la pantalla de «MORISTE». ``hay_barra``: está a la
        vista aunque no se entienda. ``negra``: la pantalla está negra. ``otra_barra``: la del otro protagonista, o la misma recién
        extendida: su vida no se compara con la de antes."""
        self._seguidas = self._seguidas + 1 if (vida is not None if combate is None else combate) else 0
        if self._seguidas >= 2:
            self._combate_hasta = ahora + COMBATE_S
        if vida is None:
            self._cruda = self._posible = None
            self._paso = 0.0
            if hay_barra and not muerte:
                self._sin_barra_desde = None  # no desapareció: no se supone nada
                return 0.0
            self._cortada = self._cortada or negra and not muerte
            self._revisar_muerte(ahora, muerte)
            return 0.0
        self._sin_barra_desde, self._pantalla, self._cortada = None, False, False
        if self._supuesta or otra_barra:
            self.vida, self._supuesta = vida, False
        if otra_barra:
            self._cruda, self._posible, self._paso, self._goteo = vida, None, 0.0, 0.0
        antes = self._cruda if self._cruda is not None else 1.0 if self.vida is None else self.vida
        golpe = self._golpe(antes, vida, ahora, rojo)
        # Para bajar, la vida que se muestra espera una lectura: una suelta equivocada no cambia el color.
        self.vida = vida if golpe or self.vida is None else max(vida, min(antes, self.vida))
        if self.vida < 0.01 and not self.muerto:
            self.como_murio, self._muerto_hasta = "la barra quedó vacía", ahora + MUERTE_SIN_PANTALLA_S
        self.muerto = self.vida < 0.01
        self._cruda = vida
        return golpe

    def sin_verse(self, ahora: float) -> None:
        """El juego está tapado: si se murió justo antes, el foco no se queda apagado para siempre."""
        if self.muerto and ahora > self._muerto_hasta:
            self.vida, self.muerto, self._supuesta = 1.0, False, True

    def _golpe(self, antes: float, vida: float, ahora: float, rojo: bool) -> float:
        """La barra se desliza cada vez más lento: un golpe nuevo es cuando la baja arranca o vuelve a acelerar. Se
        confirma con el tramo rojo o con la lectura siguiente."""
        paso, previo, self._paso = antes - vida, self._paso, max(0.0, antes - vida)
        rojo_nuevo = rojo and ahora - self._rojo_visto > ROJO_NUEVO_S
        if rojo:
            self._rojo_visto = ahora
        if paso > 0.003:
            self._bajando = ahora
        desde_el_ultimo = ahora - self._ultimo_golpe
        arranca = paso >= PASO_MINIMO and paso > 1.5 * previo + 0.006 and desde_el_ultimo >= ENTRE_GOLPES_S
        sacado = 0.0
        if arranca and rojo or rojo_nuevo and desde_el_ultimo > ROJO_NUEVO_S:
            sacado = max(0.02, paso)
        elif arranca:
            self._posible = antes
            return 0.0
        elif self._posible is not None:
            if self._posible - vida >= GOLPE_MINIMO:
                sacado = self._posible - vida
        elif desde_el_ultimo > GOLPE_LARGO_S:  # ahogarse, sangrar: late cada tanto
            self._goteo += max(0.0, paso)
            if self._goteo >= BAJA_LENTA:
                sacado = self._goteo
        self._posible = None
        if sacado:
            self._ultimo_golpe, self._goteo = ahora, 0.0
        return sacado

    def _revisar_muerte(self, ahora: float, pantalla: bool) -> None:
        if self._sin_barra_desde is None:
            self._sin_barra_desde = ahora
        sin_barra = ahora - self._sin_barra_desde
        if not (self.muerto or self._cortada or self._supuesta) and self.vida is not None and sin_barra >= MUERTE_SIN_BARRA_S and (
                self.vida < MUERTE_CASI_SIN_VIDA or self.vida < MUERTE_VIDA
                and self._sin_barra_desde - self._bajando <= MUERTE_TRAS_GOLPE_S):
            self.muerto, self.como_murio = True, "la barra desapareció con poca vida"
            self._muerto_hasta = ahora + MUERTE_SIN_PANTALLA_S
        if pantalla and self.vida is not None and (self.muerto or not self._pantalla):  # sin haber visto nunca la barra, todavía no se está jugando
            if not self.muerto:
                self.muerto, self.como_murio = True, "se vio la pantalla de «MORISTE»"
            if not self._pantalla:
                self._pantalla, self._muerto_hasta = True, ahora + ESPERA_TRAS_MORIR_S
        if self.muerto and (self._pantalla and not pantalla or ahora > self._muerto_hasta):
            self.vida, self.muerto, self._supuesta = 1.0, False, True  # reapareció
        self._pantalla = self._pantalla and pantalla


def pasos_latido(fuerza: float) -> list[tuple[float, int]]:
    """(segundos, brillo del rojo 0-1000) de un golpe: un solo pulso seco, que se desvanece rápido."""
    tope = 1000 * min(1.0, 0.7 + 2 * fuerza)
    pasos = [(0.0, 1.0)] + [(round(0.04 + 0.06 * i, 2), 0.62 ** i) for i in range(1, 8)]
    return [(cuando, max(BRILLO_MINIMO, round(tope * parte))) for cuando, parte in pasos]


DURACION_LATIDO_S = 0.52


# --- El juego abierto y su ventana ---------------------------------------------------------------------------
def juego_abierto(perfil: Perfil) -> bool:
    """¿Está el juego entre los programas abiertos? (No alcanza con el lanzador.)"""
    import psutil

    if any(perfil.programa.match(p.info["name"] or "") for p in psutil.process_iter(["name"])):
        return True
    return Ventana(perfil).buscar() is not None


_raices: list | None = None


def _procesos_del_juego(perfil: Perfil) -> set[int]:
    """Los que ``jarvis_games_watch`` reconoce por la carpeta o por el lanzador, se llamen como se llamen (2026-12-29)."""
    global _raices
    if _raices is None:
        _raices = jarvis_games_watch.carpetas_de_juegos()
    return {pid for juego, pids in jarvis_games_watch.juegos_en_procesos(_raices).items() if perfil_de(juego) is perfil
            for pid in pids}


# Un video o una nota sobre el juego también lleva su nombre en el título. No se exige que el programa esté en la carpeta
# del juego: el lanzador puede correrlo desde otro lado.
def _es_de_un_juego(pid: int) -> bool:
    import psutil

    try:
        nombre = psutil.Process(pid).name().casefold().removesuffix(".exe")
    except (psutil.Error, OSError):
        return False
    return nombre not in jarvis_games_watch.NO_SON_JUEGOS


class Ventana:
    """La ventana del juego, encontrada por su título, y si se la ve."""

    def __init__(self, perfil: Perfil) -> None:
        self.perfil = perfil
        self._ventana: int | None = None
        self._programa = 0
        self._pids: set[int] = set()
        self._pids_de = -1e9  # cuándo se miraron

    def _del_juego(self) -> set[int]:
        if time.monotonic() - self._pids_de >= REVISAR_PROGRAMAS_S:  # se busca varias veces por segundo
            self._pids, self._pids_de = _procesos_del_juego(self.perfil), time.monotonic()
        return self._pids

    @staticmethod
    def _programa_de(ventana) -> int:
        from ctypes import wintypes

        pid = wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(ventana), ctypes.byref(pid))
        return pid.value

    def buscar(self) -> int | None:
        if os.name != "nt":
            return None
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        encontrada = None
        otras: list[tuple[int, int, int]] = []  # del programa del juego, con cualquier título: (superficie, ventana, programa)
        del_juego = self._del_juego()

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def revisar(ventana, _dato):
            nonlocal encontrada
            titulo = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(wintypes.HWND(ventana), titulo, 256)
            if self.perfil.titulo.search(titulo.value) and user32.IsWindowVisible(wintypes.HWND(ventana)):
                programa = self._programa_de(ventana)
                if _es_de_un_juego(programa):
                    encontrada, self._programa = ventana, programa
            elif del_juego and user32.IsWindowVisible(wintypes.HWND(ventana)):
                programa, marco = self._programa_de(ventana), wintypes.RECT()
                if programa in del_juego and user32.GetWindowRect(wintypes.HWND(ventana), ctypes.byref(marco)):
                    otras.append(((marco.right - marco.left) * (marco.bottom - marco.top), ventana, programa))
            return encontrada is None

        user32.EnumWindows(revisar, 0)
        if encontrada is None and otras:
            _, encontrada, self._programa = max(otras)
        self._ventana = encontrada
        return encontrada

    def a_la_vista(self) -> tuple[int, int, int, int] | None:
        """(x, y, ancho, alto) si la barra de vida está a la vista. El juego abre más de una ventana: alcanza con que
        la de adelante, o la que está sobre la barra, sea suya (antes se pedía que la de adelante tuviera su título)."""
        if os.name != "nt":
            return None
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        if not self._ventana or not user32.IsWindow(wintypes.HWND(self._ventana)):
            if self.buscar() is None:
                return None
        ventana, marco = wintypes.HWND(self._ventana), wintypes.RECT()
        if user32.IsIconic(ventana) or not user32.GetWindowRect(ventana, ctypes.byref(marco)):
            return None
        ancho, alto = marco.right - marco.left, marco.bottom - marco.top
        if ancho < 800 or alto < 600:
            self._ventana = None  # una ventanita previa (cargando): se vuelve a buscar
            return None
        if self._programa_de(user32.GetForegroundWindow()) != self._programa:
            escala = alto / self.perfil.alto
            punto = wintypes.POINT(marco.left + round((self.perfil.izquierda + 100) * escala),
                                   marco.top + round((self.perfil.arriba + 10) * escala))
            user32.WindowFromPoint.argtypes, user32.WindowFromPoint.restype = [wintypes.POINT], wintypes.HWND
            if self._programa_de(user32.WindowFromPoint(punto)) != self._programa:
                return None
        return marco.left, marco.top, ancho, alto


@dataclass(frozen=True, slots=True)
class Mirada:
    visible: bool = False  # la ventana del juego está a la vista
    vida: float | None = None  # None: la barra no está en pantalla
    combate: bool | None = None  # None: alcanza con que la barra esté a la vista
    rojo: bool = False
    muerte: bool = False  # se ve la pantalla de «MORISTE»
    hay_barra: bool = False  # la de vida está, aunque no se haya podido leer
    negra: bool = False  # la pantalla está negra
    otra_barra: bool = False  # mide distinto que en la lectura anterior: es la del otro protagonista, o se extendió


def _guardar_imagen(imagen: np.ndarray, nombre: str, que: str, nivel: int = logging.WARNING) -> None:
    try:
        import jarvis_core as core
        from PIL import Image

        destino = core.APP_DIR / "logs" / nombre
        destino.parent.mkdir(exist_ok=True)
        Image.fromarray(np.ascontiguousarray(imagen)).save(destino)
        logging.log(nivel, "Juego: %s; guardé la imagen en %s.", que, nombre)
    except Exception:
        logging.warning("Juego: %s y no pude guardar la imagen.", que, exc_info=True)


class Ojo:
    """Captura la esquina de la ventana y la lee. Un ``Ojo`` por hilo (mss no se comparte entre hilos)."""

    PARA_RECONOCER = 3
    # El diseño viejo tiene que verse 1 s seguido y con vida: al correr, otra barra pasaba por la vieja vacía y las luces se
    # apagaban como si hubiera muerto (2026-12-26).
    PARA_RECONOCER_LA_VIEJA, VIDA_PARA_RECONOCER = 20, 0.15
    ESTADOS_GUARDADOS = 12  # por partida: cómo se ve la barra del 2026-12-30 al perder vida (``LectorCorazon.firma``)

    def __init__(self, perfil: Perfil) -> None:
        self.perfil, self.ventana = perfil, Ventana(perfil)
        self.lectores = [LectorRosa(), LectorCorazon(), LectorVida(perfil)]
        self._firmas: dict = {}
        self._cambios: dict = {}  # los de ``Medida`` que ya se avisaron, por lector
        self._conocido = None  # el diseño que se reconoció en esta partida
        self._veces: dict = {}
        self._vueltas = self._raras = 0
        self._muerte, self._barra_vista = PantallaMuerte(), -1e9
        self._guardada = False
        self.ultimas: deque[np.ndarray] = deque(maxlen=12)  # para ver después qué pasó en una muerte dudosa
        self._mss = None

    def leer(self, imagen: np.ndarray, alto: int) -> Mirada:
        """``imagen``: la esquina de una ventana de ``alto`` px, a tamaño real."""
        self._vueltas += 1
        self.ultimas.append(imagen)
        # Vista una de las barras nuevas, no se vuelve a la vieja. Entre las nuevas sí se puede corregir: con poca vida (toda
        # roja) se ven igual, y si la partida empieza así no se sabe cuál es.
        conocida = self._conocido is not None and not isinstance(self._conocido, LectorVida)
        lectores = [self._conocido, *(n for n in self.lectores if n is not self._conocido and not isinstance(n, LectorVida))
                    ] if conocida else self.lectores
        for lector in lectores:
            vista = _a_medida(imagen, alto, lector)
            vida = lector.leer(vista)
            if lector is self._conocido and isinstance(lector, LectorCorazon):
                self._guardar_estado(lector.firma, imagen)
            if lector is not self._conocido:
                # Un diseño nuevo se adopta después de verlo varias veces seguidas: mientras la barra rosa aparece, un
                # cuadro suelto pasaba por la barra vieja vacía («murió», y de ahí en más se leía con el lector equivocado).
                vieja = isinstance(lector, LectorVida)
                if vida is None or vieja and vida < self.VIDA_PARA_RECONOCER:
                    self._veces.pop(lector, None)
                    continue
                self._veces[lector] = self._veces.get(lector, 0) + 1
                if self._veces[lector] < (self.PARA_RECONOCER_LA_VIEJA if vieja or conocida else self.PARA_RECONOCER):
                    continue
                logging.info("Juego: reconocí la barra de vida (%s).", type(lector).__name__)
                self._conocido = lector
                self._veces.clear()
            if vida is not None:
                self._raras = 0
            elif not lector.en_combate(vista, None):
                continue
            cambios = lector.medida.cambios if hasattr(lector, "medida") else 0
            otra = vida is not None and cambios != self._cambios.get(lector, 0)
            if vida is not None:
                self._cambios[lector] = cambios
            return Mirada(True, vida, lector.en_combate(vista, vida), lector.rojo, hay_barra=vida is not None or self._icono(imagen, alto),
                          otra_barra=otra)
        if not self._guardada and self._vueltas % 10 == 0 and barra_desconocida(_a_medida(imagen, alto, LectorRosa)):
            self._raras += 1
            if self._raras >= 8:  # sigue ahí: no es un cartel de paso ni la barra apareciendo
                self._guardar(imagen)
        return Mirada(True, hay_barra=self._icono(imagen, alto))

    def _icono(self, imagen: np.ndarray, alto: int) -> bool:
        return self.lectores[1].hay_barra(_a_medida(imagen, alto, LectorCorazon))

    def _guardar_estado(self, firma: tuple | None, imagen: np.ndarray) -> None:
        """Una imagen de cada aspecto distinto de la barra (visto 3 veces), para ajustar el lector sin pedirle al usuario que grabe."""
        if firma is None or len(self._firmas) >= 200:
            return
        self._firmas[firma] = veces = self._firmas.get(firma, 0) + 1
        guardadas = sum(v >= 3 for v in self._firmas.values())
        if veces == 3 and guardadas <= self.ESTADOS_GUARDADOS:
            _guardar_imagen(imagen, f"juego_barra_estado_{guardadas}.png", f"la barra se ve distinta {firma}", logging.INFO)

    def _guardar(self, imagen: np.ndarray) -> None:
        self._guardada = True
        _guardar_imagen(imagen, "juego_barra_desconocida.png", "hay una barra que no conozco (¿el juego cambió el diseño?)")

    def mirar(self) -> Mirada:
        lugar = self.ventana.a_la_vista()
        if lugar is None:
            return Mirada()
        x, y, _ancho, alto = lugar
        if self._mss is None:
            import mss

            self._mss = mss.mss()
        cuadro = self._mss.grab({"left": x, "top": y,
                                 "width": max(round(lector.zona[0] * alto / lector.alto) for lector in self.lectores),
                                 "height": max(round(lector.zona[1] * alto / lector.alto) for lector in self.lectores)})
        imagen = np.frombuffer(cuadro.bgra, dtype=np.uint8).reshape(cuadro.height, cuadro.width, 4)[:, :, 2::-1]
        vista = self.leer(imagen, alto)
        ahora = time.monotonic()
        if vista.hay_barra:
            if not self._muerte.barra(ahora):
                return replace(vista, vida=None, combate=False, rojo=False, muerte=True)
            self._barra_vista = ahora
            return vista
        sin_barra = ahora - self._barra_vista
        if self._vueltas % (2 if self._muerte.activa or sin_barra < 5 else 4) == 0:  # sin la barra: ¿moriste?
            self._muerte.anotar([self._franja(lugar, *f) for f in FRANJAS_MUERTE], sin_barra, ahora)
        return replace(vista, muerte=self._muerte.activa, negra=self._muerte.negra)

    def _franja(self, lugar: tuple[int, int, int, int], desde: float, hasta: float) -> np.ndarray:
        x, y, ancho, alto = lugar
        cuadro = self._mss.grab({"left": x, "top": y + round(alto * desde), "width": ancho,
                                 "height": round(alto * (hasta - desde))})
        return np.frombuffer(cuadro.bgra, dtype=np.uint8).reshape(cuadro.height, cuadro.width, 4)[:, :, 2::-1]

    def cerrar(self) -> None:
        if self._mss is not None:
            self._mss.close()
            self._mss = None


def _a_medida(imagen: np.ndarray, alto: int, lector) -> np.ndarray:
    """La zona que mira ``lector``, en el tamaño para el que se midió (más angosta si la ventana no llega)."""
    ancho_zona, alto_zona = lector.zona
    recorte = imagen[:round(alto_zona * alto / lector.alto), :round(ancho_zona * alto / lector.alto)]
    ancho = min(ancho_zona, round(recorte.shape[1] * lector.alto / alto))
    if recorte.shape[:2] == (alto_zona, ancho):
        return recorte
    from PIL import Image

    return np.asarray(Image.fromarray(np.ascontiguousarray(recorte)).resize((ancho, alto_zona), Image.Resampling.BILINEAR))


# --- Los focos ---------------------------------------------------------------------------------------------
def repartir(focos: list[focos_mod.Foco]) -> dict[str, str]:
    """{id: «vida» | «golpe»}: la vida en los ventiladores de la PC y los golpes en el foco de la PC; el del techo queda como
    lo dejó el usuario (pedido suyo, 2026-12-26). Sin ventiladores, la vida va al techo. Con una sola luz, los dos papeles."""
    ventiladores = {f.id: "vida" for f in focos if f.es_placa}
    focos = [f for f in focos if not f.es_placa]
    if not focos:
        return ventiladores

    def con(*palabras: str) -> focos_mod.Foco | None:
        return next((f for f in focos if set(palabras) & set(re.findall(
            r"\w+", focos_mod._normalizar(f"{f.nombre} {f.lugar}")))), None)

    golpe = con("pc", "monitores", "escritorio", "ambiental")
    if ventiladores:
        return {**ventiladores, **({golpe.id: "golpe"} if golpe is not None else {})}
    vida = con("techo") or next((f for f in focos if f is not golpe), golpe)
    if golpe is None or golpe is vida:
        golpe = next((f for f in focos if f is not vida), None)
    papeles = {vida.id: "vida"}
    if golpe is not None:
        papeles[golpe.id] = "golpe"
    return papeles


class GuionJuego:
    """Lo que hacen los focos mientras se juega (lo corre el hilo de ``SINCRO``)."""

    def __init__(self, perfil: Perfil, papeles: dict[str, str]) -> None:
        self.perfil, self.papeles = perfil, papeles
        self.nombre = perfil.nombre
        self.marcador = Marcador()
        self.fallo = False  # terminó por un error (ningún foco contesta): el vigía lo vuelve a intentar
        self._con_barra = self._tapado = 0
        self._golpes = self._muertes = self._combates = 0
        self._en_combate = self._muerto = False
        self._tardanzas: list[float] = []
        self._cuadros_muerte: list[np.ndarray] | None = None  # lo que se veía al darlo por muerto; None: está vivo
        self._confirmada = False

    def revisar_muerte(self, ojo: Ojo, pantalla: bool) -> None:
        """Una muerte sin la pantalla de «MORISTE» es dudosa: queda la imagen de la barra para ver qué confundió al lector."""
        if self.marcador.muerto:
            if self._cuadros_muerte is None:
                self._cuadros_muerte, self._confirmada = list(ojo.ultimas), False
            self._confirmada = self._confirmada or pantalla
        elif self._cuadros_muerte is not None:
            cuadros, self._cuadros_muerte = self._cuadros_muerte, None
            cuadros = [c for c in cuadros if c.shape == cuadros[-1].shape]
            if cuadros and not self._confirmada:
                _guardar_imagen(np.vstack(cuadros), "juego_muerte_dudosa.png", "di por muerto al personaje y no se vio «MORISTE»")

    def correr(self, sincro: "musica.SincroMusica", detener: threading.Event, emisores: dict) -> None:
        ojo = Ojo(self.perfil)
        try:
            while not detener.is_set():
                inicio = time.monotonic()
                vista = ojo.mirar()
                if not vista.visible:
                    self._tapado += 1
                elif len(self._tardanzas) < 20_000:
                    self._tardanzas.append(time.monotonic() - inicio)
                self._con_barra += vista.vida is not None
                golpe = self.marcador.anotar(vista.vida, inicio, vista.combate, vista.rojo, vista.muerte, vista.hay_barra,
                                             vista.negra, vista.otra_barra) if vista.visible else 0.0
                if not vista.visible:
                    self.marcador.sin_verse(inicio)
                self.revisar_muerte(ojo, vista.muerte)
                self.pintar(sincro, emisores, golpe, inicio)
                espera = 1 / (LECTURAS_POR_SEGUNDO if vista.visible else LECTURAS_EN_ESPERA)
                detener.wait(max(0.005, espera - (time.monotonic() - inicio)))
        finally:
            ojo.cerrar()
            if self._tardanzas:
                logging.info("Juego: %d lecturas (%.0f ms cada una, %d con la barra a la vista, %d con el juego "
                             "tapado), %d combates, %d golpes y %d muertes.", len(self._tardanzas),
                             1000 * float(np.median(self._tardanzas)), self._con_barra, self._tapado, self._combates,
                             self._golpes, self._muertes)

    def pintar(self, sincro: "musica.SincroMusica", emisores: dict, golpe: float, ahora: float) -> None:
        m = self.marcador
        combate = m.en_combate(ahora)
        self._golpes += bool(golpe)
        self._combates += combate and not self._en_combate
        if m.muerto and not self._muerto:
            self._muertes += 1
            logging.info("Juego: moriste (%s); la luz de la vida se apaga hasta que reaparezcas.", m.como_murio)
        elif self._muerto and not m.muerto:
            logging.info("Juego: reapareciste; vuelve la luz.")
        self._en_combate, self._muerto = combate, m.muerto
        vida = 1.0 if m.vida is None else m.vida
        solo = "golpe" not in self.papeles.values()
        for foco_id, emisor in emisores.items():
            papel = self.papeles.get(foco_id, "vida")
            # El 40 % es para el techo, que ilumina la pieza; los ventiladores se miran de frente y con ese brillo quedarían flojos.
            brillo = BRILLO_PC if foco_id == jarvis_ventiladores.ID else BRILLO_VIDA
            color = color_vida(vida, m.muerto, brillo) if papel == "vida" else (
                AMARILLO if combate else VERDE, 1000, BRILLO_PC)
            sincro.ultimos[foco_id] = color
            emisor.mandar(musica.valor_control(*color, 1))
            emisor.a_oscuras(m.muerto and papel == "vida", musica.valor_control(*color_vida(1.0, brillo=brillo), 0))  # pedido del usuario (2026-12-21): apagado, no al mínimo
            if golpe and (solo or papel == "golpe"):
                emisor.destellar([(t, musica.valor_control(0, 1000, b, 0)) for t, b in pasos_latido(golpe)],
                                 DURACION_LATIDO_S)


# --- Cuándo -------------------------------------------------------------------------------------------------
class Vigia:
    """Mira los programas abiertos: con el juego abierto los focos lo siguen, y al cerrarlo vuelven a como estaban."""

    def __init__(self) -> None:
        self.querido = True  # la casilla «Al jugar GTA VI» (``PREF_LUCES``)
        self._hilo: threading.Thread | None = None
        self._parar = threading.Event()
        self._ya = threading.Event()  # revisar sin esperar
        self._cortado = False  # lo cortó el usuario: hasta la próxima vez que abra el juego
        # Empezar y cortar, de a uno: si se cortaba justo cuando el hilo arrancaba, quedaba andando (2026-12-18).
        self._candado = threading.RLock()

    @property
    def activo(self) -> bool:
        return self._hilo is not None and self._hilo.is_alive()

    def vigilar(self) -> None:
        """Al arrancar Jarvis."""
        if not self.activo:
            self._parar = threading.Event()
            self._hilo = threading.Thread(target=self._correr, name="JarvisLucesJuego", daemon=True)
            self._hilo.start()

    def apagar(self) -> None:
        """Al cerrar Jarvis."""
        self._parar.set()
        self._ya.set()
        with self._candado:
            if musica.SINCRO.guion is not None:
                musica.SINCRO.detener()

    def iniciar(self) -> str:
        """«Sincronizá las luces con el juego»."""
        if musica.SINCRO.activa and musica.SINCRO.guion is not None:
            return f"Las luces ya siguen {musica.SINCRO.que_sigue}."
        self.vigilar()
        abierto = next((p for p in PERFILES if juego_abierto(p)), None)
        with self._candado:
            self._cortado, self.querido = False, True
            if abierto is not None and musica.SINCRO.activa and musica.SINCRO.guion is None:
                musica.SINCRO.detener()  # lo pidió ahora: el juego reemplaza a la música
        self._ya.set()
        return (f"Las luces siguen {abierto.nombre}." if abierto is not None
                else f"Las luces van a seguir {PERFILES[0].nombre} apenas lo abras.")

    def detener(self) -> str:
        """«Pará las luces del juego»: hasta la próxima vez que se abra."""
        with self._candado:
            self._cortado = True
            if musica.SINCRO.guion is None or not musica.SINCRO.activa:
                return "Las luces no estaban siguiendo ningún juego."
            musica.SINCRO.detener()
            return "Las luces dejaron de seguir el juego."

    def _correr(self) -> None:
        guion = None
        while not self._parar.is_set():
            try:
                with self._candado:
                    if self._parar.is_set():
                        return
                    guion = self._revisar(guion)
            except Exception:
                logging.warning("Juego: no se pudo revisar si está abierto.", exc_info=True)
            self._ya.wait(REVISAR_PROGRAMAS_S)
            self._ya.clear()

    def _revisar(self, guion: GuionJuego | None) -> GuionJuego | None:
        sincro = musica.SINCRO
        siguiendo = guion is not None and sincro.activa and sincro.guion is guion
        perfil = next((p for p in PERFILES if juego_abierto(p)), None)
        if perfil is None:
            self._cortado = False
            if siguiendo:
                logging.info("Juego: se cerró %s; los focos vuelven a como estaban.", guion.nombre)
                sincro.detener()
            return None
        if siguiendo:
            return guion
        if guion is not None and not guion.fallo:
            self._cortado = True  # terminó porque el usuario le dio otra orden a un foco
        if self._cortado or not self.querido or sincro.activa:  # la música que puso el usuario manda
            return None
        focos = focos_mod.cargar()
        papeles = repartir(focos)
        if not papeles:
            return None
        guion = GuionJuego(perfil, papeles)
        sincro.iniciar_guion([f for f in focos if f.id in papeles], guion)
        logging.info("Juego: %s está abierto; las luces lo siguen.", perfil.nombre)
        return guion


VIGIA = Vigia()
