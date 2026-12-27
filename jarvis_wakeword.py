"""Palabra de activación «Hey Jarvis» (openWakeWord, 100 % local).

Un hilo escucha el micrófono en bloques de 80 ms y se los pasa al modelo
``hey_jarvis`` de openWakeWord. Al detectarla graba la orden hasta que el
usuario deja de hablar y publica ``("wakeword_command", ruta_wav)`` en la cola
de la app; la app la procesa igual que una grabación hecha con F9.

Privacidad: el audio de la escucha solo vive en memoria (unos segundos para
estimar el ruido de fondo) y nunca sale del equipo; únicamente la orden
posterior a la palabra se guarda en un WAV temporal que la app borra tras
transcribirlo.

Escucha continua [2026-11-16]: con ``continua`` en True no se usa el modelo; cada
frase que supera el ruido de fondo (el micrófono abierto) se graba y se publica
como ``("continuous_utterance", ruta)``; la app la transcribe y decide si es una
orden. Con el micrófono silenciado (auriculares con el brazo levantado) llega
silencio y no se graba nada.
"""

import logging
import math
import os
import queue
import struct
import tempfile
import threading
import time
import wave
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

import jarvis_supresion

RATE = 16000
BLOQUE = 1280  # 80 ms, el tamaño recomendado por openWakeWord
SEGUNDOS_POR_BLOQUE = BLOQUE / RATE
MODELO = "hey_jarvis"
UMBRAL_DETECCION = 0.5
ESPERA_TRAS_DETECCION = 1.5  # s sin volver a disparar
_EPS = 1e-6
UMBRAL_REGISTRO = 0.2  # puntuaciones menores al umbral que se anotan en el log


def rms(bloque: bytes) -> float:
    """Energía media de un bloque PCM de 16 bits."""
    muestras = len(bloque) // 2
    if muestras == 0:
        return 0.0
    valores = struct.unpack(f"<{muestras}h", bloque[: muestras * 2])
    return math.sqrt(sum(v * v for v in valores) / muestras)


@dataclass
class SegmentadorVoz:
    """Decide cuándo termina la orden a partir de la energía de cada bloque.

    - Espera hasta ``espera_inicio`` s a que el usuario empiece a hablar.
    - Termina tras ``silencio_final`` s seguidos de silencio después de hablar.
    - Nunca graba más de ``maximo`` s.

    Una vez que el usuario habló, «silencio» es también lo que queda muy por debajo
    de su voz (``relativo`` × la mediana de la voz): el umbral fijo sale del ruido de
    antes de «Hey Jarvis», y si después hay sonido de fondo constante (un vídeo o un
    juego que se cuela en el micrófono, un ventilador) por encima de ese umbral, la
    orden no terminaba nunca y se grababan 25 s.
    """

    ruido: float
    espera_inicio: float = 4.0
    # Pausa que cierra la orden: con 0,9 s se cortaban frases largas al hacer
    # una pausa natural para pensar.
    silencio_final: float = 1.3
    maximo: float = 25.0
    factor: float = 3.0
    minimo_umbral: float = 80.0  # = MINIMO_UMBRAL_VOZ (más abajo)
    # El pitido de aviso suena justo al empezar: si el micrófono lo capta no
    # debe contar como que el usuario ya habló.
    ignorar_inicio: float = 0.3
    relativo: float = 0.2  # ~14 dB por debajo de la voz cuenta como silencio
    # 2026-12-05: con un ventilador apuntando al micrófono, el ruido entraba como «voz» (más fuerte que el
    # umbral) y la mediana de la «voz» era el propio ventilador: la frase nunca terminaba (25 s, y la
    # repetición se pegaba a la anterior). Ahora, además, cuenta como silencio lo que queda cerca del piso
    # de los últimos ``ventana_piso`` s (el percentil 10: el fondo entre palabra y palabra).
    ventana_piso: float = 4.0
    margen_piso: float = 1.6

    def __post_init__(self) -> None:
        self.umbral = max(self.ruido * self.factor, self.minimo_umbral)
        self.duracion = 0.0
        self.hablo = False
        self._silencio = 0.0
        self._voz: list[float] = []
        self.energias: list[float] = []

    def _piso(self) -> float:
        """El fondo reciente: percentil 10 de los últimos ``ventana_piso`` s (0 si hay pocos datos)."""
        cuantos = int(self.ventana_piso / SEGUNDOS_POR_BLOQUE)
        recientes = self.energias[-cuantos:]
        if len(recientes) < cuantos // 2:
            return 0.0
        return sorted(recientes)[len(recientes) // 10]

    @property
    def umbral_fin(self) -> float:
        """Energía mínima para que un bloque cuente como voz una vez que se habló."""
        if not self._voz:
            return self.umbral
        ordenadas = sorted(self._voz)
        return max(self.umbral, ordenadas[len(ordenadas) // 2] * self.relativo, self._piso() * self.margen_piso)

    def agregar(self, energia: float, segundos: float = SEGUNDOS_POR_BLOQUE) -> bool:
        """Registra un bloque; devuelve True cuando la grabación debe terminar."""
        self.duracion += segundos
        self.energias.append(energia)
        if energia >= self.umbral_fin and self.duracion > self.ignorar_inicio + _EPS:
            self.hablo = True
            self._silencio = 0.0
            self._voz.append(energia)
        else:
            self._silencio += segundos
        # Margen para errores de redondeo al sumar duraciones de bloques.
        if self.duracion >= self.maximo - _EPS:
            return True
        if not self.hablo:
            return self.duracion >= self.espera_inicio - _EPS
        return self._silencio >= self.silencio_final - _EPS


def estimar_ruido(energias) -> float:
    """Ruido de fondo: percentil 20 de la energía de los últimos segundos.

    No se usa la mediana: esos segundos incluyen el propio «Hey Jarvis» y, si
    ocupa la mitad, el umbral de silencio quedaba a la altura de la voz y las
    partes suaves de la orden contaban como silencio (la frase se cortaba).
    """
    valores = sorted(energias)
    return valores[len(valores) // 5] if valores else 0.0


# Respuestas a confirmaciones sin «Hey Jarvis».
PREVIO_RESPUESTA = 4  # bloques (~0,3 s) anteriores al inicio de la voz
SILENCIO_RESPUESTA = 0.8
MAXIMO_RESPUESTA = 4.0
MINIMO_VOZ_RESPUESTA = 0.15
MAXIMO_VOZ_RESPUESTA = 2.5

# Escucha continua: frases sin «Hey Jarvis».
PREVIO_FRASE = 5  # bloques (~0,4 s) antes de que la energía suba: el inicio de la palabra
SILENCIO_FRASE = 1.3  # como en las órdenes tras «Hey Jarvis»
# 2026-11-20: 12 s cortaba las órdenes de varios pasos («traé Jarvis al frente, después…»); si aun
# así se corta, la app une el trozo siguiente (``continuous_utterance`` con cortada=True).
MAXIMO_FRASE = 25.0
MINIMO_VOZ_FRASE = 0.35  # menos es un golpe, una tos o un clic


# 2026-12-04: el mínimo era 300 y con el micrófono de los G533 la voz llega muy baja (picos de ~350,
# ruido de 20): solo los picos de cada frase contaban como voz, las órdenes se grababan a medias y la
# calibración medía 0,2 s de voz en frases enteras. El umbral sale del ruido (×3) con un piso bajo.
MINIMO_UMBRAL_VOZ = 80.0


def umbral_voz(ruido: float) -> float:
    """Energía a partir de la cual un bloque cuenta como voz."""
    return max(ruido * 3.0, MINIMO_UMBRAL_VOZ)


def nivel_voz(energia: float, ruido: float) -> float:
    """Cuánta voz hay en un bloque, de 0 (silencio o solo el fondo) a 1 (voz fuerte): lo que muestra el orbe
    (2026-12-14, pedido del usuario: «no sé si me escucha o no»). Cero por debajo del umbral de voz; a 4 umbrales
    por encima llega a 1 (con el G533 la voz normal anda por 3-4 umbrales)."""
    umbral = umbral_voz(ruido)
    if energia <= umbral:
        return 0.0
    return min(1.0, (energia - umbral) / (umbral * 3.0))


def es_voz(energias: deque[float], energia: float) -> tuple[bool, float]:
    """¿Un bloque de la escucha sin «Hey Jarvis» empieza una frase? Devuelve (es voz, ruido de fondo).

    2026-12-13: el bloque entra al fondo (``energias``) siempre. Antes solo entraban los que quedaban por
    debajo del umbral: un ventilador más fuerte que eso nunca subía el ruido estimado, todo contaba como
    voz, el «sí» de una confirmación no terminaba (tope de 4 s) y se descartaba sin aviso.
    """
    ruido = estimar_ruido(energias)
    energias.append(energia)
    return energia >= umbral_voz(ruido), ruido


def guardar_wav(bloques: list[bytes]) -> str:
    descriptor, ruta = tempfile.mkstemp(suffix=".wav", prefix="jarvis_orden_")
    os.close(descriptor)
    with wave.open(ruta, "wb") as archivo:
        archivo.setnchannels(1)
        archivo.setsampwidth(2)
        archivo.setframerate(RATE)
        archivo.writeframes(b"".join(bloques))
    return ruta


_ruta_pitido: str | None = None


def generar_pitido(ruta: str, *, volumen: float = 0.35) -> None:
    """Dos tonos cortos ascendentes (≈0,18 s) con fundido para que no chasquee."""
    frecuencia = 22050
    muestras: list[int] = []
    for tono, duracion in ((880.0, 0.08), (1320.0, 0.10)):
        total = int(frecuencia * duracion)
        fundido = int(frecuencia * 0.01)
        for i in range(total):
            envolvente = min(1.0, i / fundido, (total - i) / fundido)
            valor = math.sin(2 * math.pi * tono * i / frecuencia) * volumen * envolvente
            muestras.append(int(valor * 32767))
    with wave.open(ruta, "wb") as archivo:
        archivo.setnchannels(1)
        archivo.setsampwidth(2)
        archivo.setframerate(frecuencia)
        archivo.writeframes(struct.pack(f"<{len(muestras)}h", *muestras))


def reproducir_pitido() -> None:
    """Suena en la salida predeterminada sin bloquear (no depende del esquema
    de sonidos de Windows, que puede estar en «Sin sonidos»)."""
    global _ruta_pitido
    import winsound

    if _ruta_pitido is None or not os.path.exists(_ruta_pitido):
        ruta = os.path.join(tempfile.gettempdir(), "jarvis_pitido_activacion.wav")
        generar_pitido(ruta)
        _ruta_pitido = ruta
    winsound.PlaySound(
        _ruta_pitido, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT
    )


class MicrofonoCambiado(Exception):
    """Windows cambió de micrófono predeterminado: se vuelve a abrir la escucha con el nuevo."""


REVISAR_MICROFONO = 5.0  # s entre consultas del micrófono predeterminado de Windows


def microfono_de_windows() -> str:
    """GUID del micrófono predeterminado de Windows ("" si no se pudo leer)."""
    try:
        import jarvis_audio_devices

        return jarvis_audio_devices.predeterminados().get("Capture", "")
    except Exception:
        logging.debug("No se pudo leer el micrófono predeterminado.", exc_info=True)
        return ""


def disponible() -> bool:
    import jarvis_core
    import jarvis_livianas

    jarvis_livianas.preparar()  # sin sklearn ni scipy, que solo sirven para entrenar
    try:
        with jarvis_core.CERROJO_CARGA_NATIVA:  # de a una con MediaPipe y .NET (ver jarvis_core)
            import openwakeword  # noqa: F401
    except ImportError:
        return False
    return True


class DetectorPalabraActivacion(threading.Thread):
    """Escucha «Hey Jarvis» y publica la orden siguiente como WAV.

    ``puede_escuchar`` se consulta en cada bloque: mientras devuelva False
    (Jarvis ocupado, grabando con F9 o hablando) se ignora el audio para no
    dispararse con su propia voz.
    """

    def __init__(
        self,
        events: queue.Queue[tuple],
        puede_escuchar: Callable[[], bool],
        *,
        umbral: float = UMBRAL_DETECCION,
        escucha_libre: Callable[[], bool] | None = None,
        continua: Callable[[], bool] | None = None,
        pausado: Callable[[], bool] | None = None,
        microfono_actual: Callable[[], str] = microfono_de_windows,
    ) -> None:
        """``escucha_libre``: mientras devuelva True (hay una confirmación abierta),
        cualquier frase corta se graba sin esperar «Hey Jarvis» y se publica como
        ``("approval_utterance", ruta)`` para que la app vea si es «sí» o «no»."""
        super().__init__(name="JarvisPalabraActivacion", daemon=True)
        self.events = events
        self.puede_escuchar = puede_escuchar
        self.umbral = umbral
        self.escucha_libre = escucha_libre
        self.continua = continua  # True: toda frase es una posible orden (sin el modelo)
        # 2026-12-02: la escucha se pausó (p. ej. WhatsApp empezó a grabar un audio) mientras se grababa una
        # frase: se descarta en vez de terminarla y transcribirla.
        self.pausado = pausado or (lambda: False)
        # 2026-12-14: al apagar y prender la supresión de ruido de AMD, Windows pasó un momento al G533 directo,
        # la escucha se reabrió con ese y siguió ahí (sin filtro, con ruido 300) aunque Windows volvió a «AMD
        # Streaming Audio». Ahora sigue al predeterminado: si cambia, se vuelve a abrir.
        self.microfono_actual = microfono_actual
        self._microfono_abierto = ""
        self._revisado = 0.0
        self._stop_event = threading.Event()
        # Nivel de voz del último bloque (0 a 1) para el orbe: lo lee el hilo de Tk (un float, sin Tk acá).
        self.nivel = 0.0
        self._fondo: deque[float] = deque(maxlen=int(5 / SEGUNDOS_POR_BLOQUE))
        # 2026-12-14: la supresión de ruido de AMD se traba y entrega silencio digital; se avisa a la app
        # (una vez por episodio, aunque la escucha se reabra).
        self._microfono_amd = False
        self._vigia = jarvis_supresion.VigiaSilencio()
        self._modelo = None  # se carga una vez, no en cada intento de abrir el micrófono
        self._modelo_usado = False  # oyó audio desde la última vez que se limpió
        self._escuchando_desde: float | None = None
        self._falta_desde: float | None = None  # desde cuándo no se puede escuchar
        self._con_calma = False
        self._probado = ""  # el último micrófono de Windows con el que ya se intentó
        self.sin_microfono = False  # ya se avisó que falta: lo lee la ventana

    def _leer(self, stream) -> bytes:
        """Lee un bloque y actualiza ``nivel`` (también mientras Jarvis no escucha órdenes: el orbe muestra si
        el micrófono recibe la voz)."""
        bloque = stream.read(BLOQUE, exception_on_overflow=False)
        energia = rms(bloque)
        self.nivel = nivel_voz(energia, estimar_ruido(self._fondo))
        self._fondo.append(energia)
        if self._microfono_amd and self._vigia.agregar(energia, SEGUNDOS_POR_BLOQUE):
            logging.warning("El micrófono de AMD lleva %.0f s en silencio total: ¿se trabó la supresión de ruido?",
                            self._vigia.silencio)
            self.events.put(("supresion_trabada",))
        return bloque

    def _cambio_el_microfono(self) -> bool:
        """Cada 5 s: ¿Windows usa otro micrófono que el de la escucha abierta?"""
        ahora = time.monotonic()
        if ahora - self._revisado < REVISAR_MICROFONO:
            return False
        self._revisado = ahora
        actual = self.microfono_actual()
        if not actual:
            return False
        if not self._microfono_abierto:
            self._microfono_abierto = actual
            return False
        return actual != self._microfono_abierto

    def stop(self) -> None:
        self._stop_event.set()

    ESPERA_REINTENTO = 2.0
    INSISTIR_RAPIDO = 60.0  # s sin micrófono probando cada ESPERA_REINTENTO; después, con calma
    MIRAR_MICROFONO = 5.0  # s entre consultas a Windows por si apareció un micrófono (no abre nada)
    INSISTIR_CADA = 30.0  # s: aunque Windows no diga nada nuevo, se prueba igual
    AVISAR_TRAS = 10.0  # s sin poder escuchar para avisar (los cortes al cambiar de dispositivo duran menos)
    ESTABLE_DESDE = 3.0  # s escuchando bien para dar el micrófono por recuperado
    ERRORES_SEGUIDOS = 5  # errores que no son del micrófono: ahí sí se avisa y se termina

    def run(self) -> None:
        """Escucha; si no hay micrófono o se cae, lo vuelve a abrir, con PyAudio nuevo para que vea los dispositivos de
        ahora. **Sin micrófono no se rinde nunca** [2026-12-21]: la PC se encendió con el receptor de los auriculares
        desenchufado, la escucha se rindió al minuto (30 intentos) y, al enchufarlo 4 minutos después, ya no volvió."""
        errores = 0
        while not self._stop_event.is_set():
            self._escuchando_desde = None
            try:
                self._escuchar()
                return
            except MicrofonoCambiado:
                logging.info("Windows cambió el micrófono predeterminado: vuelvo a abrir la escucha.")
            except OSError as error:
                errores = 0
                self._sin_poder_escuchar(error)
                self._esperar_microfono()
            except Exception as error:
                errores = 1 if self._lleva_escuchando() >= 60 else errores + 1
                logging.exception("La palabra de activación falló (%d de %d).", errores, self.ERRORES_SEGUIDOS)
                if errores >= self.ERRORES_SEGUIDOS:
                    self.events.put(("wakeword_error", str(error)))
                    return
                self._stop_event.wait(self.ESPERA_REINTENTO * errores)

    def _lleva_escuchando(self) -> float:
        return 0.0 if self._escuchando_desde is None else time.monotonic() - self._escuchando_desde

    def _sin_poder_escuchar(self, error: OSError) -> None:
        """Una línea en el registro al empezar y otra al pasar a insistir con calma: no una por intento."""
        ahora = time.monotonic()
        self.nivel = 0.0
        if self._falta_desde is None:
            self._falta_desde, self._con_calma, self._probado = ahora, False, ""
            logging.warning("Se perdió el micrófono (%s); lo vuelvo a abrir apenas se pueda.", error)
        falta = ahora - self._falta_desde
        if falta >= self.AVISAR_TRAS and not self.sin_microfono:
            self.sin_microfono = True
            self.events.put(("microphone_missing",))
        if falta >= self.INSISTIR_RAPIDO and not self._con_calma:
            self._con_calma = True
            logging.warning("Sigo sin micrófono (%s): miro cada %.0f s si aparece uno.", error, self.MIRAR_MICROFONO)

    def _esperar_microfono(self) -> None:
        """Hasta el próximo intento: enseguida al principio; con calma, apenas Windows tenga otro micrófono."""
        if not self._con_calma:
            self._stop_event.wait(self.ESPERA_REINTENTO)
            return
        limite = time.monotonic() + self.INSISTIR_CADA
        while time.monotonic() < limite:
            antes, self._probado = self._probado, self.microfono_actual()
            if self._probado and self._probado != antes:
                return
            if self._stop_event.wait(self.MIRAR_MICROFONO):
                return

    def _recuperado(self) -> None:
        logging.info("Volvió el micrófono: escucho de nuevo (faltó %.0f s).", self._escuchando_desde - self._falta_desde)
        self._falta_desde = None
        if self.sin_microfono:
            self.sin_microfono = False
            self.events.put(("microphone_back",))

    def _limpiar_modelo(self) -> None:
        """Que el detector olvide lo que oyó, solo si oyó algo. [2026-12-27] Limpiarlo procesa 4 s de ruido, y con la escucha
        continua se hacía en cada bloque (12 veces por segundo): usaba casi un núcleo entero todo el tiempo."""
        if self._modelo_usado:
            self._modelo.reset()
            self._modelo_usado = False

    def _escuchar(self) -> None:
        import numpy as np
        import pyaudio

        if self._modelo is None:
            import jarvis_livianas

            jarvis_livianas.preparar()
            from openwakeword.model import Model

            self._modelo = Model(wakeword_models=[MODELO], inference_framework="onnx")
            self._modelo_usado = False  # recién creado ya está limpio
        modelo = self._modelo
        self._limpiar_modelo()
        audio = pyaudio.PyAudio()
        try:
            stream = audio.open(
                format=pyaudio.paInt16,
                channels=1,
                rate=RATE,
                input=True,
                frames_per_buffer=BLOQUE,
            )
        except Exception:
            audio.terminate()
            raise
        self._escuchando_desde = time.monotonic()
        self._microfono_abierto = self.microfono_actual()
        self._revisado = time.monotonic()
        self._microfono_amd = False
        try:  # 2026-12-13: para saber si se usa el micrófono con supresión de ruido (AMD) o el directo
            nombre = str(audio.get_default_input_device_info().get("name") or "")
            logging.info("Micrófono de la escucha: %s.", nombre)
            self._microfono_amd = jarvis_supresion.es_microfono_amd(nombre)
        except Exception:
            logging.debug("No se pudo leer el nombre del micrófono.", exc_info=True)
        logging.info("Palabra de activación «Hey Jarvis» lista.")
        self.events.put(("wakeword_ready",))
        energias: deque[float] = deque(maxlen=int(5 / SEGUNDOS_POR_BLOQUE))
        bloqueado_hasta = 0.0
        registrar_desde = 0.0
        previos: deque[bytes] = deque(maxlen=PREVIO_FRASE)
        try:
            while not self._stop_event.is_set():
                if self._cambio_el_microfono():  # solo entre frases: nunca corta una grabación
                    raise MicrofonoCambiado()
                bloque = self._leer(stream)
                if self._falta_desde is not None and self._lleva_escuchando() >= self.ESTABLE_DESDE:
                    self._recuperado()
                if not self.puede_escuchar() or time.monotonic() < bloqueado_hasta:
                    self._limpiar_modelo()
                    previos.clear()
                    continue
                energia = rms(bloque)
                if self.escucha_libre is not None and self.escucha_libre():
                    # Confirmación abierta: responder «sí»/«no» sin «Hey Jarvis».
                    self._limpiar_modelo()
                    voz, ruido = es_voz(energias, energia)
                    if not voz:
                        previos.append(bloque)
                        continue
                    ruta = self._grabar_respuesta(stream, ruido, [*list(previos)[-PREVIO_RESPUESTA:], bloque],
                                                  energias)
                    previos.clear()
                    bloqueado_hasta = time.monotonic() + 0.5
                    if ruta is not None:
                        self.events.put(("approval_utterance", ruta))
                    continue
                if self.continua is not None and self.continua():
                    self._limpiar_modelo()
                    voz, ruido = es_voz(energias, energia)
                    if not voz:
                        previos.append(bloque)
                        continue
                    ruta = self._grabar_frase(stream, ruido, [*previos, bloque], energias)
                    previos.clear()
                    if ruta is not None:
                        self.events.put(("continuous_utterance", ruta, True) if getattr(self, "ultima_cortada", False)
                                        else ("continuous_utterance", ruta))
                    continue
                previos.clear()
                energias.append(energia)
                self._modelo_usado = True
                puntuacion = modelo.predict(np.frombuffer(bloque, dtype=np.int16)).get(MODELO, 0.0)
                if puntuacion < self.umbral:
                    # Ayuda a ajustar el umbral si no reconoce bien la pronunciación.
                    if puntuacion >= UMBRAL_REGISTRO and time.monotonic() >= registrar_desde:
                        logging.info("Palabra de activación casi detectada (%.2f).", puntuacion)
                        registrar_desde = time.monotonic() + 2
                    continue
                logging.info("Palabra de activación detectada (%.2f).", puntuacion)
                self.events.put(("wakeword_detected",))
                ruido = estimar_ruido(energias)
                ruta = self._grabar_orden(stream, ruido)
                self._limpiar_modelo()
                bloqueado_hasta = time.monotonic() + ESPERA_TRAS_DETECCION
                if ruta is None:
                    self.events.put(("wakeword_no_command",))
                else:
                    self.events.put(("wakeword_command", ruta))
        finally:
            for cerrar in (stream.stop_stream, stream.close, audio.terminate):
                try:  # con el micrófono ya caído, stop_stream también falla («Stream not open»)
                    cerrar()
                except Exception:
                    logging.debug("No se pudo cerrar el micrófono caído.", exc_info=True)

    def _grabar_respuesta(self, stream, ruido: float, previos: list[bytes],
                          energias: deque[float] | None = None) -> str | None:
        """Graba una respuesta corta hasta 0,8 s de silencio (máx. 4 s).

        Las frases largas se descartan: una respuesta es «sí», «no», «confirmo»…
        y así una conversación de fondo no se toma por una confirmación. ``energias`` recibe lo grabado
        (2026-12-13): un ruido que aparece mientras se graba también se aprende.
        """
        umbral = umbral_voz(ruido)
        bloques = list(previos)
        voz = sum(1 for b in bloques if rms(b) >= umbral)
        silencio = 0.0
        while not self._stop_event.is_set():
            bloque = self._leer(stream)
            if self.pausado():
                logging.info("Grabación descartada: la escucha se pausó a mitad de camino.")
                self.ultima_cortada = False
                return None
            bloques.append(bloque)
            energia = rms(bloque)
            if energias is not None:
                energias.append(energia)
            if energia >= umbral:
                voz += 1
                silencio = 0.0
            else:
                silencio += SEGUNDOS_POR_BLOQUE
            if silencio >= SILENCIO_RESPUESTA - _EPS:
                break
            if len(bloques) * SEGUNDOS_POR_BLOQUE >= MAXIMO_RESPUESTA:
                logging.info("Respuesta descartada: el sonido siguió %.0f s sin pausa (ruido %.0f, umbral %.0f).",
                             MAXIMO_RESPUESTA, ruido, umbral)
                return None  # demasiado larga para ser una respuesta
        duracion_voz = voz * SEGUNDOS_POR_BLOQUE
        if not MINIMO_VOZ_RESPUESTA <= duracion_voz <= MAXIMO_VOZ_RESPUESTA:
            logging.debug("Respuesta descartada: %.2f s de voz.", duracion_voz)
            return None
        return guardar_wav(bloques)

    def _grabar_frase(self, stream, ruido: float, previos: list[bytes],
                      energias: deque[float] | None = None) -> str | None:
        """Escucha continua: graba la frase hasta el silencio (máx. ``MAXIMO_FRASE``).

        Se descarta si la voz dura menos de 0,35 s (un golpe, una tos, un clic). ``energias``: el fondo de
        antes (siembra el piso desde el primer bloque) y recibe lo grabado (2026-12-13).
        """
        segmentador = SegmentadorVoz(ruido, espera_inicio=0.0, silencio_final=SILENCIO_FRASE,
                                     maximo=MAXIMO_FRASE, ignorar_inicio=0.0)
        segmentador.energias.extend(energias or ())
        bloques = list(previos)
        terminado = False
        for bloque in bloques:
            terminado = segmentador.agregar(rms(bloque)) and segmentador.hablo
        while not terminado and not self._stop_event.is_set():
            bloque = self._leer(stream)
            if self.pausado():
                logging.info("Grabación descartada: la escucha se pausó a mitad de camino.")
                self.ultima_cortada = False
                return None
            if self.escucha_libre is not None and self.escucha_libre():
                # 2026-12-13: la frase anterior abrió una confirmación (cambio de monitores) mientras el fondo
                # seguía grabando hasta el tope de 25 s; el «sí» quedaba dentro de este trozo y la confirmación
                # vencía. Se descarta y el bucle pasa enseguida a escuchar la respuesta.
                logging.info("Frase descartada: se abrió una confirmación; se escucha la respuesta.")
                self.ultima_cortada = False
                return None
            bloques.append(bloque)
            energia = rms(bloque)
            if energias is not None:
                energias.append(energia)
            terminado = segmentador.agregar(energia)
        voz = len(segmentador._voz) * SEGUNDOS_POR_BLOQUE
        # Se cortó por el tope mientras seguías hablando (no por un silencio): el resto viene después.
        self.ultima_cortada = (segmentador.duracion >= MAXIMO_FRASE - _EPS
                               and segmentador._silencio < SILENCIO_FRASE - _EPS)
        if voz < MINIMO_VOZ_FRASE - _EPS:
            return None
        logging.info("Frase grabada (escucha continua): %.1f s, voz %.1f s%s.", segmentador.duracion, voz,
                     " (cortada por el tope: sigue en la próxima)" if self.ultima_cortada else "")
        return guardar_wav(bloques)

    def _grabar_orden(self, stream, ruido: float) -> str | None:
        segmentador = SegmentadorVoz(ruido)
        bloques: list[bytes] = []
        while not self._stop_event.is_set():
            bloque = self._leer(stream)
            if self.pausado():
                logging.info("Grabación descartada: la escucha se pausó a mitad de camino.")
                self.ultima_cortada = False
                return None
            bloques.append(bloque)
            if segmentador.agregar(rms(bloque)):
                break
        # Diagnóstico sin contenido, por si una orden se corta antes de tiempo.
        logging.info(
            "Orden grabada: %.1f s (%s; ruido %.0f, umbral %.0f).",
            segmentador.duracion,
            "máximo alcanzado" if segmentador.duracion >= segmentador.maximo - _EPS else "fin por silencio",
            ruido,
            segmentador.umbral,
        )
        if segmentador.duracion >= 8:
            # Solo números (nunca el audio): para ver qué mantuvo abierta la grabación.
            ordenadas = sorted(segmentador.energias)
            percentil = lambda p: ordenadas[min(len(ordenadas) - 1, int(len(ordenadas) * p))]  # noqa: E731
            logging.info(
                "Orden larga: energía p20 %.0f, p50 %.0f, p90 %.0f; umbral final %.0f.",
                percentil(0.2), percentil(0.5), percentil(0.9), segmentador.umbral_fin,
            )
        if not segmentador.hablo:
            return None
        return guardar_wav(bloques)
