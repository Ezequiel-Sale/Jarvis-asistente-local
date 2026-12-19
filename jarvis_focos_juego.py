"""Los focos siguen el juego: la vida en el techo y cada golpe en el foco de la PC (2026-12-18, pedido del usuario).

Empieza con GTA VI. La vida se lee de la pantalla: un rectángulo chico arriba a la izquierda de la ventana del juego,
unas 20 veces por segundo y solo con el juego a la vista. No se tocan los archivos ni la memoria del juego. El mando
no sirve como fuente: DSX deja mandarle colores y vibración, pero no leer lo que le manda el juego.

La barra de GTA VI (medida en la grabación del usuario, ventana de 2560×1409): marco oscuro, lo que queda de vida en
blanco, lo perdido en rosado y el daño recién recibido en rojo. Debajo (o en su lugar) va la de concentración, con el
mismo marco y relleno lila. El juego la esconde cuando no hace falta: mientras tanto se mantiene el último color.

- Techo (``vida``): verde al 100 %, amarillo a la mitad y rojo al final; al morir, el brillo baja al mínimo.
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
from dataclasses import dataclass

import numpy as np

import jarvis_focos as focos_mod
import jarvis_focos_musica as musica

LECTURAS_PARA_MEDIR = 3
REVISAR_PROGRAMAS_S = 2  # cada cuánto se mira si el juego está entre los programas abiertos
PREF_LUCES = "juego_luces"  # "0" = no seguir los juegos conocidos al abrirlos
LECTURAS_POR_SEGUNDO = 20
LECTURAS_EN_ESPERA = 4  # con otra ventana tapando el juego
GOLPE_MINIMO = 0.012  # de la vida total: menos que esto es ruido de la lectura
# La barra no salta: se desliza unos 300 ms. Mientras sigue bajando es el mismo golpe, salvo que acelere de nuevo.
PASO_MINIMO, ENTRE_GOLPES_S, GOLPE_LARGO_S = 0.008, 0.14, 0.5
BAJA_LENTA = 0.03  # perder vida de a poco también late, cada 3 %
BRILLO_VIDA = 400  # el techo, al 40 % (pedido del usuario)
BRILLO_PC = 850
BRILLO_MINIMO = 10  # lo menos que acepta el foco (1 %)
VERDE, AMARILLO = 120, 45  # tonos
COMBATE_S = 5  # cuánto sigue el amarillo después de la última señal de combate
ROJO_NUEVO_S = 0.3  # el tramo rojo de la barra apareció de nuevo: otro golpe
# Al morir el juego saca la barra de la pantalla, a veces antes de que llegue a cero: si desaparece justo después de
# un golpe y quedaba poca vida, es eso. Pasada la espera se supone que reapareciste, con la vida llena.
MUERTE_VIDA, MUERTE_TRAS_GOLPE_S, MUERTE_SIN_BARRA_S = 0.35, 1.5, 0.7
ESPERA_TRAS_MORIR_S = 10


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
def color_vida(vida: float, muerto: bool = False) -> tuple[int, int, int]:
    """(H, S, V): verde lleno, amarillo a la mitad, rojo desde el 10 % para abajo; al morir, rojo casi apagado."""
    vida = 0.0 if muerto else max(0.0, min(1.0, vida))
    tono = AMARILLO + (vida - 0.5) * 2 * (VERDE - AMARILLO) if vida >= 0.5 else max(0.0, (vida - 0.1) / 0.4) * AMARILLO
    return round(tono), 1000, BRILLO_MINIMO if muerto else BRILLO_VIDA


class Marcador:
    """Lecturas sueltas → la vida que se muestra, los golpes, si se está en combate y si el personaje murió.
    Un golpe se confirma con dos lecturas (50 ms)."""

    def __init__(self) -> None:
        self.vida: float | None = None
        self.muerto = False
        self._sin_barra_desde: float | None = None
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

    def anotar(self, vida: float | None, ahora: float, concentracion: bool = False, rojo: bool = False) -> float:
        """Anota una lectura y devuelve cuánta vida sacó el golpe (0 si no hubo). Vale cualquier daño: balas, caídas,
        choques, fuego. El tramo rojo de la barra alcanza, aunque la vida no haya bajado respecto de lo último que se
        vio (si se curó con la barra escondida, una caída parecía una mejora)."""
        self._seguidas = self._seguidas + 1 if vida is not None or concentracion else 0
        if self._seguidas >= 2:
            self._combate_hasta = ahora + COMBATE_S
        if vida is None:
            self._cruda = self._posible = None
            self._paso = 0.0
            self._revisar_muerte(ahora)
            return 0.0
        self._sin_barra_desde = None
        if self._supuesta:
            self.vida, self._supuesta = vida, False
        antes = self._cruda if self._cruda is not None else 1.0 if self.vida is None else self.vida
        golpe = self._golpe(antes, vida, ahora, rojo)
        # Para bajar, la vida que se muestra espera una lectura: una suelta equivocada no cambia el color.
        self.vida = vida if golpe or self.vida is None else max(vida, min(antes, self.vida))
        self.muerto = self.vida < 0.01
        self._cruda = vida
        return golpe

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

    def _revisar_muerte(self, ahora: float) -> None:
        if self._sin_barra_desde is None:
            self._sin_barra_desde = ahora
        sin_barra = ahora - self._sin_barra_desde
        if not self.muerto and self.vida is not None and not self._supuesta and sin_barra >= MUERTE_SIN_BARRA_S and (
                self.vida < 0.02 or self.vida < MUERTE_VIDA
                and self._sin_barra_desde - self._bajando <= MUERTE_TRAS_GOLPE_S):
            self.muerto = True
        if self.muerto and sin_barra > ESPERA_TRAS_MORIR_S:
            self.vida, self.muerto, self._supuesta = 1.0, False, True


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


# Un video o una nota sobre el juego también lleva su nombre en el título. No se exige que el programa esté en la carpeta
# del juego: el lanzador puede correrlo desde otro lado.
NO_SON_JUEGOS = frozenset({"brave", "chrome", "msedge", "firefox", "opera", "vlc", "mpc-hc64", "discord", "obs64", "explorer",
                           "notepad", "code", "claude", "jarvis", "steamwebhelper", "spotify", "photos", "applicationframehost"})


def _es_de_un_juego(pid: int) -> bool:
    import psutil

    try:
        nombre = psutil.Process(pid).name().casefold().removesuffix(".exe")
    except (psutil.Error, OSError):
        return False
    return nombre not in NO_SON_JUEGOS


class Ventana:
    """La ventana del juego, encontrada por su título, y si se la ve."""

    def __init__(self, perfil: Perfil) -> None:
        self.perfil = perfil
        self._ventana: int | None = None
        self._programa = 0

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

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def revisar(ventana, _dato):
            nonlocal encontrada
            titulo = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(wintypes.HWND(ventana), titulo, 256)
            if self.perfil.titulo.search(titulo.value) and user32.IsWindowVisible(wintypes.HWND(ventana)):
                programa = self._programa_de(ventana)
                if _es_de_un_juego(programa):
                    encontrada, self._programa = ventana, programa
            return encontrada is None

        user32.EnumWindows(revisar, 0)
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
    concentracion: bool = False
    rojo: bool = False


class Ojo:
    """Captura la esquina de la ventana y la lee. Un ``Ojo`` por hilo (mss no se comparte entre hilos)."""

    def __init__(self, perfil: Perfil) -> None:
        self.perfil, self.lector, self.ventana = perfil, LectorVida(perfil), Ventana(perfil)
        self._mss = None

    def mirar(self) -> Mirada:
        lugar = self.ventana.a_la_vista()
        if lugar is None:
            return Mirada()
        x, y, _ancho, alto = lugar
        escala = alto / self.perfil.alto
        ancho_zona, alto_zona = self.perfil.zona
        if self._mss is None:
            import mss

            self._mss = mss.mss()
        cuadro = self._mss.grab({"left": x, "top": y, "width": round(ancho_zona * escala),
                                 "height": round(alto_zona * escala)})
        imagen = np.frombuffer(cuadro.bgra, dtype=np.uint8).reshape(cuadro.height, cuadro.width, 4)[:, :, 2::-1]
        if (cuadro.width, cuadro.height) != self.perfil.zona:
            from PIL import Image

            imagen = np.asarray(Image.fromarray(imagen).resize(self.perfil.zona, Image.Resampling.BILINEAR))
        vida = self.lector.leer(imagen)
        return Mirada(True, vida, self.lector.concentracion(imagen), self.lector.rojo)

    def cerrar(self) -> None:
        if self._mss is not None:
            self._mss.close()
            self._mss = None


# --- Los focos ---------------------------------------------------------------------------------------------
def repartir(focos: list[focos_mod.Foco]) -> dict[str, str]:
    """{id: «vida» | «golpe»}: la vida en el del techo y los golpes en el de la PC; con uno solo, los dos papeles."""
    if not focos:
        return {}

    def con(*palabras: str) -> focos_mod.Foco | None:
        return next((f for f in focos if set(palabras) & set(re.findall(
            r"\w+", focos_mod._normalizar(f"{f.nombre} {f.lugar}")))), None)

    golpe = con("pc", "monitores", "escritorio", "ambiental")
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
                golpe = self.marcador.anotar(vista.vida, inicio, vista.concentracion, vista.rojo) if vista.visible else 0.0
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
        self._muertes += m.muerto and not self._muerto
        self._en_combate, self._muerto = combate, m.muerto
        colores = {"vida": color_vida(1.0 if m.vida is None else m.vida, m.muerto),
                   "golpe": (AMARILLO if combate else VERDE, 1000, BRILLO_PC)}
        solo = "golpe" not in self.papeles.values()
        for foco_id, emisor in emisores.items():
            papel = self.papeles.get(foco_id, "vida")
            sincro.ultimos[foco_id] = colores[papel]
            emisor.mandar(musica.valor_control(*colores[papel], 1))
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
