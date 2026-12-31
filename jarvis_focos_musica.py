"""Los focos siguen la música que suena en la PC (AURA, 2026-12-15).

Sin Tkinter. Captura la salida de audio con el «loopback» de WASAPI (``jarvis_audio_movil.capturar``, el mismo
de la app del celular), la analiza cada 20 ms con una ventana de 40 ms (``Analizador``: energía, graves con detección de golpes
y el «centro» del espectro) y le manda a cada foco un color unas 10 veces por segundo (y enseguida en cada golpe) por el DP 28 (control en
vivo, sin respuesta: ``nowait``) con una conexión que queda abierta.

Estilos: «ritmo» (cambia de color en cada golpe de graves y el brillo sigue el volumen), «espectro» (el color
sale de lo agudo o grave que suena), «suave» (el color gira despacio y el brillo respira con la música) y
«pulso» (un color fijo que late con los graves). ``sensibilidad`` 1-100: más golpes (umbral más bajo) y más brillo.

Al detenerla, cada foco vuelve al estado que tenía (modo, color, brillo, escena y encendido). Una orden a mano a
un foco (``jarvis_focos.controlar``) lo suelta antes (``soltar``), sin restaurarlo; los demás siguen. Qué luces la
siguen lo elige el usuario (``Foco.musica``, 2026-12-24) y se puede cambiar sin cortarla (``cambiar_focos``).

El foco acepta una sola conexión a la vez (2026-12-15: con la música andando, leer su estado desde la vista abría
otra, el foco la rechazaba —«Check device key or version»— y Jarvis lo daba por perdido unos segundos). Por eso,
mientras sigue la música: su estado sale de lo que se le manda (``estado_de``), el temporizador y «no molestar»
viajan por la misma conexión (``encargar``) y cambiar el estilo o la sensibilidad no la reinicia. Al abrir una
conexión justo después de cerrar otra, se reintenta (``_con_paciencia``).
"""

from __future__ import annotations

import logging
import math
import queue
import threading
import time

import numpy as np

import jarvis_focos as focos_mod
import jarvis_ventiladores
from jarvis_tuya_avisos import al_dia

ESTILOS = ("ritmo", "espectro", "suave", "pulso")
NOMBRES_ESTILO = {"ritmo": "Ritmo", "espectro": "Espectro", "suave": "Suave", "pulso": "Pulso"}
ENVIOS_POR_SEGUNDO = 10
VENTANA_S = 0.04
SILENCIO_RMS = 0.004
# Golpe: graves por encima de su promedio reciente. Con la sensibilidad alta, el umbral baja y se aceptan golpes
# más seguidos (2026-12-17: antes la sensibilidad solo cambiaba el brillo y los golpes se perdían).
GOLPE_MAX, GOLPE_MIN = 2.2, 1.25
ENTRE_GOLPES_MAX, ENTRE_GOLPES_MIN = 0.24, 0.12
PROMEDIO_GRAVES_S = 0.35
PISO_GOLPE = 0.08  # y por encima de esta parte del máximo reciente (no cuenta el ruido)
LATIDO_S = 0.16
MIN_ENTRE_ENVIOS_S = 0.05  # un golpe se manda enseguida, sin esperar el próximo envío
PASO_TONO_GOLPE = 47
INTENTOS_CONEXION = 4
ESPERA_REINTENTO_S = 0.8
REINTENTO_FOCO_S = 10  # un foco que no contesta se prueba de nuevo mientras sigue la música
FALLOS_PARA_RECONECTAR = 3
# El foco cierra la conexión a los ~30 s sin recibir nada (medido 2026-12-18) y el envío siguiente se perdía sin
# error: con un juego, que manda poco, las luces dejaban de responder. Con la conexión quieta se le manda un aviso.
AVISO_DE_VIDA_S = 8
COMPROBAR_S = 0.4  # después de apagarlo o prenderlo, cuánto se espera para preguntarle si hizo caso
ESPERA_ESTADO_S = 1.5
INTENTOS_LUZ = 5
REPASO_S = 2  # y cada tanto se repite el último color, por si uno se perdió


def _con_paciencia(trabajo, descripcion: str, cancelado=lambda: False):
    """El foco tarda un momento en soltar la conexión anterior: se reintenta unas veces antes de rendirse."""
    for intento in range(INTENTOS_CONEXION):
        try:
            respuesta = trabajo()
        except (OSError, RuntimeError) as error:
            respuesta = {"Error": str(error)}
        if not focos_mod._error(respuesta):
            return respuesta
        if cancelado():
            break
        if intento < INTENTOS_CONEXION - 1:
            time.sleep(ESPERA_REINTENTO_S)
    raise RuntimeError(f"{descripcion}: {focos_mod._error(respuesta)}")


def _suavizar(dt: float, tau: float) -> float:
    """Cuánto pesa una lectura nueva en un promedio que olvida en ``tau`` segundos (no depende de cada cuánto se lee)."""
    return 1.0 - math.exp(-max(0.0, dt) / tau)


class Espectro:
    """Lo que suena, en ``BANDAS`` barras de grave a agudo (0 a 1), para la tarjeta de música. [2026-12-21] Antes las barras
    eran el historial del brillo que se le mandaba al foco: el mismo valor se repetía y salían de a dos o de a tres.

    Cada barra es la energía de su propio rango (40 Hz a 14 kHz, todos igual de anchos al oído) en decibeles, con el máximo
    reciente como tope: se ve igual con el volumen alto o bajo. Los graves necesitan una ventana larga para separarse; los
    demás van con una corta, que responde antes."""

    BANDAS = 12
    DESDE_HZ, HASTA_HZ, CORTE_HZ = 40.0, 14_000.0, 400.0
    LARGA_S, CORTA_S = 0.11, 0.03
    RANGO_DB = 36.0
    PENDIENTE_DB = 1.5  # por octava: la música trae cada vez menos energía hacia los agudos
    PISO_DB = -80.0  # por debajo de esto no hay música que mostrar (un programa con el volumen al 5 % todavía entra)
    BAJA_TOPE_DB_S = 2.0

    def __init__(self, frecuencia: int) -> None:
        bordes = np.geomspace(self.DESDE_HZ, self.HASTA_HZ, self.BANDAS + 1)
        self._largos = [int(frecuencia * s) for s in (self.LARGA_S, self.CORTA_S)]
        self._audio = np.zeros(self._largos[0], dtype=np.float32)
        self._ventanas = [np.hanning(n).astype(np.float32) for n in self._largos]
        self._pesos = []  # por ventana: qué parte de cada frecuencia va a cada barra
        for n, largo in enumerate(self._largos):
            ancho = frecuencia / largo
            centros = np.fft.rfftfreq(largo, 1 / frecuencia)
            pesos = np.zeros((self.BANDAS, len(centros)), dtype=np.float32)
            for i, (abajo, arriba) in enumerate(zip(bordes, bordes[1:])):
                if (abajo < self.CORTE_HZ) == (n == 0):
                    comun = np.minimum(arriba, centros + ancho / 2) - np.maximum(abajo, centros - ancho / 2)
                    pesos[i] = np.clip(comun / ancho, 0, 1)
            self._pesos.append(pesos * (2 / float(np.sum(self._ventanas[n]))) ** 2 / 2)
        octavas = np.log2(np.sqrt(bordes[:-1] * bordes[1:]) / 1000)
        self._realce = self.PENDIENTE_DB * octavas
        self._tope = self.PISO_DB + self.RANGO_DB

    def escuchar(self, muestras: np.ndarray, dt: float) -> tuple[float, ...]:
        """``muestras``: las nuevas (mono, -1 a 1)."""
        nuevas = muestras[-len(self._audio):]
        self._audio = np.concatenate((self._audio[len(nuevas):], nuevas)).astype(np.float32)
        potencia = np.zeros(self.BANDAS)
        for largo, ventana, pesos in zip(self._largos, self._ventanas, self._pesos):
            potencia += pesos @ (np.abs(np.fft.rfft(self._audio[-largo:] * ventana)) ** 2)
        db = 10 * np.log10(potencia + 1e-12) + self._realce
        self._tope = max(float(db.max()), self._tope - self.BAJA_TOPE_DB_S * dt, self.PISO_DB + self.RANGO_DB)
        return tuple(float(x) for x in np.clip((db - self._tope) / self.RANGO_DB + 1, 0, 1))


class Analizador:
    """Muestras mono (float, -1..1) → (H 0-360, S 0-1000, V 0-1000, transición 0 salto / 1 degradé).

    ``escuchar`` analiza cada bloque de audio (cada 20 ms: no se pierde ningún golpe) y ``color`` da lo que hay que
    mandarle al foco. Golpe: los graves (30-160 Hz) suben por encima de su promedio reciente por ``umbral``; la
    sensibilidad baja ese umbral y deja golpes más seguidos. El brillo de «ritmo» y «pulso» salta con cada golpe y
    cae despacio (el latido se ve aunque la música tenga el volumen parejo)."""

    def __init__(self, frecuencia: int, estilo: str = "ritmo", sensibilidad: int = 60,
                 color: tuple[int, int, int] = (0, 170, 255)) -> None:
        self.frecuencia = frecuencia
        self.estilo = estilo if estilo in ESTILOS else "ritmo"
        nivel = max(1, min(100, sensibilidad)) / 100
        self.ganancia = 0.4 + 1.6 * nivel
        self.umbral = GOLPE_MAX - (GOLPE_MAX - GOLPE_MIN) * nivel
        self.entre_golpes = ENTRE_GOLPES_MAX - (ENTRE_GOLPES_MAX - ENTRE_GOLPES_MIN) * nivel
        self.tono_fijo = focos_mod.rgb_a_hsv(*color)[0]
        self.tono = 200.0
        self.prom_graves = 0.0
        self.max_graves = 1e-6
        self.graves_antes = 0.0
        self.max_energia = 1e-3
        self.energia = 0.0
        self.centro = 500.0
        self.latido = 0.0  # 1 en el golpe, cae con LATIDO_S
        self.brillo = 0.3
        self.ultimo_golpe = -1.0
        self.antes: float | None = None
        self.antes_color: float | None = None
        self.silencio_desde: float | None = None

    def escuchar(self, muestras: np.ndarray, ahora: float) -> bool:
        """Analiza un bloque; True si hubo un golpe."""
        dt = 0.0 if self.antes is None else ahora - self.antes
        self.antes = ahora
        self.latido *= math.exp(-dt / LATIDO_S)
        rms = float(np.sqrt(np.mean(np.square(muestras)))) if len(muestras) else 0.0
        if rms < SILENCIO_RMS:
            self.silencio_desde = self.silencio_desde if self.silencio_desde is not None else ahora
            self.energia *= math.exp(-dt / 0.3)
            self.graves_antes = 0.0
            return False
        self.silencio_desde = None
        espectro = np.abs(np.fft.rfft(muestras * np.hanning(len(muestras)))) ** 2
        frecuencias = np.fft.rfftfreq(len(muestras), 1 / self.frecuencia)
        graves = float(np.sum(espectro[(frecuencias >= 30) & (frecuencias < 160)]))
        total = float(np.sum(espectro)) or 1e-12
        centro = float(np.sum(frecuencias * espectro) / total)
        self.centro += (centro - self.centro) * _suavizar(dt, 0.25)

        # Ganancia automática: los máximos bajan despacio, así se adapta a música fuerte o baja.
        self.max_energia = max(rms, self.max_energia * math.exp(-dt / 8))
        self.energia = min(1.0, (rms / self.max_energia) * self.ganancia)
        self.max_graves = max(graves, self.max_graves * math.exp(-dt / 8))
        if self.prom_graves <= 0:  # el primer bloque arranca el promedio (no es un golpe)
            self.prom_graves = graves
        golpe = (graves > self.prom_graves * self.umbral and graves > self.graves_antes
                 and graves > self.max_graves * PISO_GOLPE and ahora - self.ultimo_golpe >= self.entre_golpes)
        self.prom_graves += (graves - self.prom_graves) * _suavizar(dt or 0.02, PROMEDIO_GRAVES_S)
        self.graves_antes = graves
        if golpe:
            self.ultimo_golpe = ahora
            self.latido = 1.0
            if self.estilo == "ritmo":
                self.tono = (self.tono + PASO_TONO_GOLPE) % 360
        return golpe

    def color(self, ahora: float) -> tuple[int, int, int, int]:
        dt = 0.1 if self.antes_color is None else ahora - self.antes_color
        self.antes_color = ahora
        if self.silencio_desde is not None and ahora - self.silencio_desde > 1.5:  # sin música: tenue, sin apagar
            self.brillo = max(0.08, self.brillo * math.exp(-dt / 0.6))
            return round(self.tono) % 360, 1000, round(self.brillo * 1000), 1
        if self.estilo == "ritmo":
            self.brillo = 0.15 + 0.85 * max(self.latido, 0.55 * self.energia)
            return round(self.tono) % 360, 1000, round(self.brillo * 1000), 0
        if self.estilo == "espectro":
            # 80 Hz → rojo … 5 kHz → violeta, en escala logarítmica.
            posicion = (math.log10(max(80.0, min(5000.0, self.centro))) - math.log10(80)) / (math.log10(5000) - math.log10(80))
            self.tono += (posicion * 280 - self.tono) * _suavizar(dt, 0.2)
            objetivo = 0.2 + 0.8 * max(self.energia, 0.8 * self.latido)
            self.brillo += (objetivo - self.brillo) * _suavizar(dt, 0.1)
            return round(self.tono) % 360, 1000, round(self.brillo * 1000), 1
        if self.estilo == "pulso":
            self.brillo = 0.12 + 0.88 * self.latido
            return self.tono_fijo, 1000, round(self.brillo * 1000), 0
        # suave
        self.tono = (self.tono + dt * (8 + 30 * self.energia)) % 360
        self.brillo += ((0.35 + 0.65 * self.energia) - self.brillo) * _suavizar(dt, 0.45)
        return round(self.tono) % 360, 900, round(self.brillo * 1000), 1

    def procesar(self, muestras: np.ndarray, ahora: float) -> tuple[int, int, int, int]:
        self.escuchar(muestras, ahora)
        return self.color(ahora)


def valor_control(h: int, s: int, v: int, transicion: int) -> str:
    """El valor del DP 28: transición (1 hex), HSV (12 hex) y brillo/temperatura del blanco (8 hex, sin usar)."""
    return "%x" % transicion + focos_mod.hsv_a_hex(h, s, v) + "00000000"


def _cerrar(dispositivo) -> None:
    try:
        dispositivo.set_socketPersistent(False)
        dispositivo.close()
    except Exception:
        pass


def _vaciar(dispositivo) -> bool:
    """Lee y tira lo que mandó el foco. Devuelve False si el foco cerró la conexión."""
    conexion = getattr(dispositivo, "socket", None)
    if conexion is None:
        return True
    try:
        conexion.setblocking(False)
        while conexion.recv(4096):
            pass
        return False  # recv vacío: la cerró el foco
    except BlockingIOError:
        return True
    except OSError:
        return False
    finally:
        try:
            conexion.setblocking(True)
        except OSError:
            pass


def valores_de_antes(anterior: dict) -> dict:
    """Los DP para devolver un foco a como estaba: el modo y solo los datos de ese modo. Mandar también el brillo y
    la temperatura del blanco lo pasaba a blanco (2026-12-17: estaba en una escena y volvía en blanco)."""
    del_modo = {"white": ("22", "23"), "colour": ("24",), "scene": ("25",)}.get(str(anterior.get("21")), ())
    return {k: anterior[k] for k in ("21", *del_modo) if anterior.get(k) is not None}


class _Emisor(threading.Thread):
    """El hilo de un foco (2026-12-17, dos focos a la vez): mantiene su conexión y manda siempre el último valor.

    Con un solo hilo para todos, un foco con mal Wi-Fi frenaba a los demás y uno sin respuesta cortaba la música.
    Ahora cada uno va por su lado: el que no contesta se reintenta cada ``REINTENTO_FOCO_S`` y se suma al volver."""

    def __init__(self, sincro: "SincroMusica", foco: focos_mod.Foco) -> None:
        super().__init__(name="JarvisLucesMusicaFoco", daemon=True)
        self.sincro, self.foco = sincro, foco
        self._destello: list[tuple[float, str | None]] = []  # (cuándo, qué color; None = se terminó)
        self.conectado = self.probado = False
        self.error: str | None = None
        self._condicion = threading.Condition()
        self._valor: str | None = None
        self._encargos: list[dict] = []
        self._fin = False
        self._a_oscuras = False  # lo que se quiere
        self._oscuro = False  # lo que se le mandó
        self._al_volver: str | None = None
        self._comprobar: float | None = None  # cuándo preguntarle al foco si hizo caso
        self._pedido_en, self._intentos = 0.0, 0

    def a_oscuras(self, si: bool, al_volver: str | None = None) -> None:
        """Apaga el foco un rato sin soltarlo y, al volver, lo prende con el último color mandado. ``al_volver``: el color
        que va a tener casi seguro; se le deja puesto (al mínimo) justo antes de apagarlo, porque al prenderse muestra por un
        instante el último que tuvo. Las dos cosas se comprueban preguntándole al foco (``_vigilar``)."""
        with self._condicion:
            self._al_volver = al_volver
            if si != self._a_oscuras:
                self._a_oscuras, self._destello = si, []
                self._condicion.notify()

    def mandar(self, valor: str) -> None:
        with self._condicion:
            self._valor = valor  # si el foco viene atrasado, lo viejo se saltea
            self._condicion.notify()

    def encargar(self, valores: dict) -> None:
        with self._condicion:
            self._encargos.append(valores)
            self._condicion.notify()

    def destellar(self, pasos: list[tuple[float, str]], duracion: float) -> None:
        """Una seguidilla de colores (segundos, valor del DP 28) y después vuelve a lo último que se mandó. Una nueva
        reemplaza a la que esté en curso; si el foco no está conectado, se pierde (no se guarda para después)."""
        if not self.conectado or self._a_oscuras:
            return
        ahora = time.monotonic()
        with self._condicion:
            self._destello = [*((ahora + cuando, valor) for cuando, valor in pasos), (ahora + duracion, None)]
            self._condicion.notify()

    def _pendiente(self, ultimo: str | None) -> bool:
        if self._fin or self._encargos or self._destello and self._destello[0][0] <= time.monotonic():
            return True
        if self._a_oscuras or self._oscuro:
            return self._a_oscuras != self._oscuro
        return not self._destello and self._valor not in (None, ultimo)

    def cerrar(self) -> None:
        with self._condicion:
            self._fin = True
            self._condicion.notify()

    def _conectar(self):
        foco = self.foco
        no_responde = f"La luz «{foco.nombre}» no responde"
        with focos_mod.candado(foco.id):
            al_dia(foco)
            dispositivo = focos_mod._dispositivo(foco)
            try:
                estado = _con_paciencia(dispositivo.status, no_responde, lambda: self._fin)
                if "dps" not in (estado or {}):
                    raise RuntimeError(f"{no_responde}.")
                if self._fin:
                    raise RuntimeError("La música terminó antes de conectar.")
                # Al volver a conectarse no se pisa: lo que hay que devolver es lo de antes de la música.
                self.sincro._anteriores.setdefault(foco.id, dict(estado["dps"]))
                dispositivo.set_socketPersistent(True)  # desde acá, una sola conexión hasta el final
                _con_paciencia(lambda: dispositivo.set_multiple_values(
                    {focos_mod._dp(dispositivo, "switch", "20"): True,
                     focos_mod._dp(dispositivo, "mode", "21"): "colour"} if not self._a_oscuras else {"20": False}),
                    no_responde, lambda: self._fin)
            except Exception:
                _cerrar(dispositivo)
                raise
            return dispositivo

    def _marcar(self, conectado: bool) -> None:
        self.conectado = conectado
        (self.sincro._sin_respuesta.discard if conectado else self.sincro._sin_respuesta.add)(self.foco.id)
        self.probado = True
        self.sincro._avisar()

    def run(self) -> None:
        dispositivo, ultimo, fallos, revisar, enviado = None, None, 0, 0.0, 0.0
        while not self._fin:
            if dispositivo is None:
                try:
                    dispositivo = self._conectar()
                except Exception as error:
                    if self._fin:
                        break
                    if self.error is None:
                        logging.warning("Música: %s; sigo con las demás y la reintento.", error)
                    self.error = str(error)
                    self._marcar(False)
                    with self._condicion:
                        self._condicion.wait_for(lambda: self._fin, REINTENTO_FOCO_S)
                    continue
                self.error, ultimo, fallos, revisar, enviado = None, None, 0, time.monotonic() + 1, time.monotonic()
                self._oscuro, self._comprobar = self._a_oscuras, None  # al conectar se prende, salvo que tenga que estar a oscuras
                if self._oscuro:
                    self._comprobar, self._pedido_en, self._intentos = time.monotonic(), time.monotonic(), 0
                self._marcar(True)
            with self._condicion:
                espera = max(0.0, self._destello[0][0] - time.monotonic()) if self._destello else 1
                if self._comprobar is not None:
                    espera = min(espera, max(0.0, self._comprobar - time.monotonic()))
                self._condicion.wait_for(lambda: self._pendiente(ultimo), min(1, espera))
                encargos, self._encargos = self._encargos, []
                valor = None if self._destello else self._valor
                while self._destello and self._destello[0][0] <= time.monotonic():
                    valor = self._destello.pop(0)[1] or self._valor  # atrasado, los pasos viejos se saltean
                a_oscuras = self._a_oscuras
            if self._fin:
                break
            ahora = time.monotonic()
            if ahora > revisar:  # lo que el foco haya mandado y nadie leyó (con nowait no se lee nada)
                revisar = ahora + 1
                if not _vaciar(dispositivo):
                    logging.info("Luces: «%s» cerró la conexión; la vuelvo a abrir.", self.foco.nombre)
                    _cerrar(dispositivo)
                    dispositivo = None
                    with self._condicion:
                        self._encargos = encargos + self._encargos
                    continue
            if a_oscuras or self._oscuro:
                if a_oscuras != self._oscuro:
                    if a_oscuras and self._al_volver:
                        self._enviar(lambda: dispositivo.set_value(focos_mod._dp(dispositivo, "music", "28"),
                                                                   "0" + self._al_volver[1:9] + "000a" + "0" * 8, nowait=True))
                    encargos.append(self._orden_luz(a_oscuras, valor))
                    ultimo, self._oscuro = None, a_oscuras
                    self._pedido_en, self._intentos, self._comprobar = ahora, 0, ahora + COMPROBAR_S
                if a_oscuras:
                    valor = None
            if self._comprobar is not None and ahora >= self._comprobar:
                orden = self._vigilar(dispositivo, a_oscuras, valor)
                if orden:
                    encargos.append(orden)
                if self._intentos >= INTENTOS_LUZ:
                    logging.warning("Luces: «%s» no hace caso; vuelvo a abrir la conexión.", self.foco.nombre)
                    _cerrar(dispositivo)
                    dispositivo = None
                    continue
                ahora = time.monotonic()
            if not encargos and valor == ultimo and not self._destello and not a_oscuras:
                if ahora - enviado > REPASO_S and valor is not None:
                    ultimo = None
                elif ahora - enviado > AVISO_DE_VIDA_S:
                    enviado = ahora
                    self._enviar(lambda: dispositivo.heartbeat(nowait=True))
            bien = True
            if encargos or valor is not None and valor != ultimo:
                enviado = ahora
            for valores in encargos:
                bien = self._enviar(lambda: dispositivo.set_multiple_values(valores, nowait=True)) and bien
            if valor is not None and valor != ultimo:
                ultimo = valor
                bien = self._enviar(lambda: dispositivo.set_value(focos_mod._dp(dispositivo, "music", "28"), valor,
                                                                  nowait=True)) and bien
            fallos = 0 if bien else fallos + 1
            if fallos >= FALLOS_PARA_RECONECTAR:
                logging.info("Música: se cortó la conexión con «%s»; la vuelvo a abrir.", self.foco.nombre)
                _cerrar(dispositivo)
                dispositivo = None
        if dispositivo is not None:
            _cerrar(dispositivo)

    @staticmethod
    def _orden_luz(a_oscuras: bool, valor: str | None) -> dict:
        """Al prender, el color va en la misma orden: si no, se prendía con el de antes."""
        return {"20": False} if a_oscuras else {"20": True, "21": "colour", **({"24": valor[1:13]} if valor else {})}

    def _vigilar(self, dispositivo, a_oscuras: bool, valor: str | None) -> dict | None:
        """El vigilante [2026-12-21, pedido del usuario]: le pregunta al foco cómo está de verdad y, si no es lo pedido,
        devuelve la orden para repetir. A oscuras sigue mirando cada ``REPASO_S``; ya prendido, con una vez alcanza."""
        prendido = self._prendido(dispositivo)
        ahora, que = time.monotonic(), "apagado" if a_oscuras else "prendido"
        if prendido is (not a_oscuras):
            if self._pedido_en:
                logging.info("Luces: «%s» quedó %s (comprobado a los %.1f s%s).", self.foco.nombre, que, ahora - self._pedido_en,
                             f", {self._intentos} intentos de más" if self._intentos else "")
            self._pedido_en, self._intentos = 0.0, 0
            self._comprobar = ahora + REPASO_S if a_oscuras else None
            return None
        self._intentos += 1
        self._pedido_en = self._pedido_en or ahora
        self._comprobar = ahora + COMPROBAR_S
        logging.info("Luces: «%s» tendría que estar %s y %s; repito la orden.", self.foco.nombre, que,
                     "no contesta" if prendido is None else "no lo está")
        return self._orden_luz(a_oscuras, valor)

    @staticmethod
    def _prendido(dispositivo) -> bool | None:
        """Lo que dice el foco por la misma conexión (no acepta otra). None: no contestó."""
        _vaciar(dispositivo)  # los avisos viejos, para no confundirlos con la respuesta
        for _ in range(2):  # la primera puede ser el aviso de otra orden, sin el encendido
            try:
                if getattr(dispositivo, "socket", None) is not None:
                    dispositivo.socket.settimeout(ESPERA_ESTADO_S)
                estado = (dispositivo.status() or {}).get("dps") or {}
            except Exception:
                logging.debug("Un foco no dijo cómo está.", exc_info=True)
                return None
            if "20" in estado:
                return bool(estado["20"])
        return None

    def _enviar(self, trabajo) -> bool:
        try:
            return not focos_mod._error(trabajo())
        except Exception:
            logging.debug("Un envío a «%s» falló.", self.foco.nombre, exc_info=True)
            return False


class SincroMusica:
    def __init__(self) -> None:
        self._hilo: threading.Thread | None = None
        self._detener = threading.Event()
        self._lock = threading.Lock()
        self.focos: list[focos_mod.Foco] = []
        self.estilo = "ritmo"
        self.sensibilidad = 60
        self._anteriores: dict[str, dict] = {}
        self.error: str | None = None
        self.ultimo: tuple[int, int, int] | None = None  # el último (H, S, V) mandado: las barras de la vista
        self.ultimos: dict[str, tuple[int, int, int]] = {}  # con un juego, cada foco tiene su color
        self.bandas: tuple[tuple[float, ...], float] | None = None  # lo que suena (``Espectro``) y cuándo se oyó
        self._encargos: queue.Queue = queue.Queue()
        self._cambio = False
        self._emisores: dict[str, _Emisor] = {}  # se reemplaza entero: el bucle lo recorre mientras cambia
        self._inicio = 0.0
        self._sin_respuesta: set[str] = set()  # elegidos que ahora no contestan: no están siguiendo la música
        self._extras: dict[str, dict] = {}  # lo encargado durante la música (temporizador, «no molestar»)
        self._color: tuple[int, int, int] = (0, 170, 255)
        self.guion = None  # quién decide los colores si no es la música (un juego: ``jarvis_focos_juego``)
        self.al_cambiar = None  # lo pone la vista de Luces: se llama (desde el hilo) al empezar o terminar

    @property
    def activa(self) -> bool:
        return self._hilo is not None and self._hilo.is_alive()

    def activa_en(self, foco_id: str) -> bool:
        return self.activa and foco_id not in self._sin_respuesta and any(f.id == foco_id for f in self.focos)

    def espera_a(self, foco_id: str) -> bool:
        """Elegido para la música, pero ahora no contesta (se lo reintenta cada ``REINTENTO_FOCO_S``)."""
        return self.activa and foco_id in self._sin_respuesta

    def iniciar(self, focos: list[focos_mod.Foco], *, estilo: str | None = None, sensibilidad: int | None = None,
                color: tuple[int, int, int] | None = None) -> str:
        if self.activa and self.guion is None and {f.id for f in focos} == {f.id for f in self.focos}:
            # Mismos focos: solo cambia cómo se analiza, sin cortar la conexión.
            self.estilo = estilo if estilo in ESTILOS else self.estilo
            self.sensibilidad = int(sensibilidad) if sensibilidad else self.sensibilidad
            self._color = color or self._color
            self._cambio = True
            return f"Ahora la música usa el estilo {NOMBRES_ESTILO[self.estilo].lower()} (sensibilidad {self.sensibilidad})."
        if self.activa and self.guion is None:  # otras luces: las que ya la siguen no se cortan
            self.estilo = estilo if estilo in ESTILOS else self.estilo
            self.sensibilidad = int(sensibilidad) if sensibilidad else self.sensibilidad
            self._color = color or self._color
            self._cambio = True
            self.cambiar_focos(focos)
            return self._texto_siguen()
        self.detener()
        self.guion = None
        self.focos = list(focos)
        self.estilo = estilo if estilo in ESTILOS else self.estilo
        self.sensibilidad = int(sensibilidad) if sensibilidad else self.sensibilidad
        self._color = color or (0, 170, 255)
        self._arrancar()
        return self._texto_siguen()

    def _texto_siguen(self) -> str:
        cuales = focos_mod._cuales(self.focos)
        return f"{cuales[0].upper()}{cuales[1:]} sigue{'n' if len(self.focos) > 1 or self.focos[0].es_placa else ''} la música (estilo {NOMBRES_ESTILO[self.estilo].lower()})."

    def iniciar_guion(self, focos: list[focos_mod.Foco], guion) -> None:
        """Los focos siguen a ``guion`` (``nombre`` y ``correr(sincro, detener, emisores)``)."""
        self.detener()
        self.guion, self.focos = guion, list(focos)
        self._arrancar()

    def _arrancar(self) -> None:
        self._restaurar = True
        self.error = None
        self.ultimo, self.ultimos, self.bandas = None, {}, None
        self._extras = {}
        self._anteriores = {}
        self._sin_respuesta = set()
        self._encargos = queue.Queue()
        self._inicio = time.monotonic()
        self._emisores = {foco.id: _Emisor(self, foco) for foco in self.focos}
        for emisor in self._emisores.values():
            emisor.start()
        self._detener = threading.Event()
        self._hilo = threading.Thread(target=self._correr, name="JarvisLucesMusica", daemon=True)
        self._hilo.start()

    def cambiar_focos(self, focos: list[focos_mod.Foco], restaurar: bool = True) -> None:
        """Suma o saca luces con la música andando, sin cortarla en las demás (2026-12-24). Las que salen vuelven a como
        estaban, salvo que una orden a mano las esté esperando (``restaurar=False``)."""
        with self._lock:
            if not self.activa or self._detener.is_set():
                return
            emisores, ids = dict(self._emisores), {f.id for f in focos}
            salen = [f for f in self.focos if f.id not in ids]
            for foco in focos:
                if foco.id not in emisores:
                    emisores[foco.id] = _Emisor(self, foco)
                    emisores[foco.id].start()
            cierran = [emisores.pop(f.id) for f in salen if f.id in emisores]
            self.focos, self._emisores = list(focos), emisores
            for emisor in cierran:
                emisor.cerrar()
            for emisor in cierran:
                emisor.join(timeout=focos_mod.ESPERA_SEGUNDOS + 1)
            if self.bandas is not None:
                self._ecualizar(True)
            if restaurar:
                self._volver_como_estaban(salen)
            for foco in salen:
                self._anteriores.pop(foco.id, None)
                self._extras.pop(foco.id, None)
                self._sin_respuesta.discard(foco.id)
        logging.info("Luces con la música: ahora %s.", ", ".join(f.nombre for f in focos))
        self._avisar()

    def niveles(self) -> tuple[float, ...]:
        """Las barras de ahora. Sin nada sonando la captura no entrega audio: pasado un momento, todas en cero."""
        bandas = self.bandas
        if bandas is None or time.monotonic() - bandas[1] > 0.12 or not self.activa:
            return (0.0,) * Espectro.BANDAS
        return bandas[0]

    @property
    def que_sigue(self) -> str:
        """«la música» o el nombre del juego, para los textos."""
        return self.guion.nombre if self.guion is not None else "la música"

    def detener(self, restaurar: bool = True) -> str:
        hilo = self._hilo
        if hilo is None or not hilo.is_alive():
            self._hilo = self.guion = None
            return "Las luces no estaban siguiendo la música."
        self._restaurar = restaurar
        self._detener.set()
        hilo.join(timeout=5)
        texto = f"Las luces dejaron de seguir {self.que_sigue}."
        self._hilo = self.guion = None
        self.ultimos = {}
        return texto

    def encargar(self, foco_id: str, valores: dict) -> None:
        """DP que hay que mandarle a un foco con la música andando: van por la misma conexión."""
        extras = self._extras.setdefault(foco_id, {})
        extras.update(valores)
        if "26" in valores:
            extras["_fin_temporizador"] = time.monotonic() + int(valores["26"])
        self._encargos.put((foco_id, dict(valores)))

    def estado_de(self, foco_id: str) -> dict:
        """El estado de un foco que sigue la música, sin preguntarle (no acepta otra conexión)."""
        h, _s, v = self.ultimos.get(foco_id) or self.ultimo or (200, 1000, 500)
        anterior = self._anteriores.get(foco_id, {})
        extras = self._extras.get(foco_id, {})
        if "_fin_temporizador" in extras:
            restante = extras["_fin_temporizador"] - time.monotonic()
        else:
            restante = (anterior.get("26") or 0) - (time.monotonic() - self._inicio)
        no_molestar = extras.get("34", anterior.get("34"))
        return {"encendida": True, "modo": "musica", "brillo": max(1, round(v / 10)), "temperatura": 0,
                "color": focos_mod._hex_a_rgb(focos_mod.hsv_a_hex(h, 1000, 1000)), "escena": None,
                "minutos_restantes": max(0, int(restante)) // 60 if restante > 0 else 0,
                "no_molestar": no_molestar if isinstance(no_molestar, bool) else None}

    def soltar(self, focos: list[focos_mod.Foco]) -> None:
        """Una orden a mano a alguno de estos focos: deja de seguir la música (sin restaurarlo, la orden manda) y los demás
        la siguen. Con un juego, los dos vuelven a como estaban y la orden va después: si no, el del techo quedaba con el
        color de la vida."""
        if not self.activa or not any(self.activa_en(f.id) for f in focos):
            return
        ids = {f.id for f in focos}
        quedan = [f for f in self.focos if f.id not in ids]
        if self.guion is not None or not quedan:
            self.detener(restaurar=self.guion is not None)
        else:
            self.cambiar_focos(quedan, restaurar=False)

    def en_vivo(self) -> dict[str, dict]:
        """El color de este momento de cada luz que sigue la música o un juego (para la habitación 3D): ``color`` y
        ``brillo``, y ``aro`` si la luz muestra el ecualizador (los ventiladores)."""
        luces = {}
        for foco in list(self.focos) if self.activa else []:
            if not self.activa_en(foco.id):
                continue
            h, s, v = self.ultimos.get(foco.id) or self.ultimo or (200, 1000, 500)
            luces[foco.id] = {"color": focos_mod._hex_a_rgb(focos_mod.hsv_a_hex(h, s, 1000)), "brillo": max(1, round(v / 10))}
            if foco.es_placa and self.guion is None and self.estilo != "pulso":
                aro = jarvis_ventiladores.ecualizador(self.niveles(), h, self.estilo)
                luces[foco.id]["aro"] = ["#%02x%02x%02x" % c for c in aro]
        return luces

    def _avisar(self) -> None:
        if callable(self.al_cambiar):
            try:
                self.al_cambiar()
            except Exception:
                logging.debug("No se pudo avisar el cambio de la música.", exc_info=True)

    def _correr(self) -> None:
        import jarvis_audio_movil

        guion = self.guion
        try:
            # Se empieza con el primero que conteste; los demás se suman apenas se conectan.
            while not any(e.conectado for e in self._emisores.values()):
                if self._detener.wait(0.03):
                    return
                emisores = self._emisores
                if all(e.probado for e in emisores.values()) and not any(e.conectado for e in emisores.values()):
                    raise RuntimeError(next(e.error for e in emisores.values() if e.error))
            if guion is not None:
                guion.correr(self, self._detener, self._emisores)
                return
            logging.info("Luces con la música: %s (estilo %s).", ", ".join(f.nombre for f in self.focos), self.estilo)
            self._bucle(jarvis_audio_movil.capturar(self._detener))
        except Exception as error:
            self.error = str(error)
            if guion is not None:
                guion.fallo = True
            logging.warning("Las luces dejaron de seguir %s: %s", self.que_sigue, error)
        finally:
            self._ecualizar(False)
            with self._lock:  # no a la vez que ``cambiar_focos``
                self._detener.set()
                for emisor in self._emisores.values():
                    emisor.cerrar()
                for emisor in self._emisores.values():
                    emisor.join(timeout=focos_mod.ESPERA_SEGUNDOS + 1)
                if self._restaurar:
                    self._volver_como_estaban(self.focos)
            self._avisar()

    def _ecualizar(self, si: bool) -> None:
        """Los ventiladores de la PC pueden mostrar un color por LED: con la música, el ecualizador en cada aro."""
        si = si and any(f.es_placa for f in self.focos)
        jarvis_ventiladores.MOTOR.estilo = self.estilo
        jarvis_ventiladores.MOTOR.niveles = self.niveles if si else None

    def _bucle(self, bloques) -> None:
        cabecera = next(bloques)
        frecuencia, canales = int.from_bytes(cabecera[:4], "big"), int.from_bytes(cabecera[4:6], "big")
        analizador = Analizador(frecuencia, self.estilo, self.sensibilidad, self._color)
        self._ecualizar(True)
        espectro, oido = Espectro(frecuencia), time.monotonic()
        necesarias = int(frecuencia * VENTANA_S)
        acumulado = np.zeros(0, dtype=np.float32)
        proximo = ultimo_envio = 0.0
        for bloque in bloques:
            if self._detener.is_set():
                return
            if self._cambio:
                self._cambio = False
                analizador = Analizador(frecuencia, self.estilo, self.sensibilidad, self._color)
                self._ecualizar(True)
            while not self._encargos.empty():
                foco_id, valores = self._encargos.get_nowait()
                if (emisor := self._emisores.get(foco_id)) is not None:
                    emisor.encargar(valores)
            muestras = np.frombuffer(bloque, dtype=np.int16).astype(np.float32) / 32768
            if canales > 1:
                muestras = muestras[: len(muestras) // canales * canales].reshape(-1, canales).mean(axis=1)
            acumulado = np.concatenate((acumulado, muestras))[-necesarias:]
            ahora = time.monotonic()
            self.bandas, oido = (espectro.escuchar(muestras, ahora - oido), ahora), ahora
            if len(acumulado) < necesarias:
                continue
            # Se escucha cada bloque (20 ms); se manda ~10 veces por segundo, o enseguida si hubo un golpe.
            golpe = analizador.escuchar(acumulado, ahora)
            if ahora < proximo and not (golpe and ahora - ultimo_envio >= MIN_ENTRE_ENVIOS_S):
                continue
            proximo = ahora + 1 / ENVIOS_POR_SEGUNDO
            ultimo_envio = ahora
            h, s, v, transicion = analizador.color(ahora)
            self.ultimo = (h, s, v)
            valor = valor_control(h, s, v, transicion)
            for emisor in self._emisores.values():  # el mismo valor a todos a la vez: cada uno lo manda en su hilo
                emisor.mandar(valor)

    def _volver_como_estaban(self, focos: list[focos_mod.Foco]) -> None:
        def volver(foco: focos_mod.Foco, anterior: dict) -> None:
            try:
                with focos_mod.candado(foco.id):
                    al_dia(foco)
                    dispositivo = focos_mod._dispositivo(foco)
                    valores = valores_de_antes(anterior)
                    valores[focos_mod._dp(dispositivo, "switch", "20")] = bool(anterior.get("20", True))
                    _con_paciencia(lambda: dispositivo.set_multiple_values(valores),
                                   f"No pude devolver «{foco.nombre}» a como estaba")
            except Exception:
                logging.warning("No se pudo devolver «%s» a como estaba.", foco.nombre, exc_info=True)

        hilos = [threading.Thread(target=volver, args=(f, self._anteriores[f.id]), daemon=True)
                 for f in focos if self._anteriores.get(f.id)]
        for hilo in hilos:
            hilo.start()
        for hilo in hilos:
            hilo.join(timeout=15)  # un foco sin Wi-Fi no puede dejar esperando al resto


SINCRO = SincroMusica()
