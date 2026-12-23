"""«Solo mi voz»: reconocimiento del hablante, 100 % local.

Modelo: WeSpeaker ResNet34-LM (``voxceleb_resnet34_LM.onnx``, CC-BY 4.0,
https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34-LM), en la carpeta
``speaker-onnx`` junto a Jarvis (como ``whisper-onnx``; no va a GitHub). Entrada: 80
bandas mel estilo Kaldi (25 ms / 10 ms, ventana de Povey, preénfasis 0,97, sin dither,
media restada); salida: un vector de 256 números (la «huella» de una voz).

Registro: se graban unas frases, se calcula la huella de cada una y se guarda el
promedio normalizado en ``huella_voz.json`` (en la carpeta de Jarvis, fuera de la base de
datos y de GitHub). Nunca se guarda el audio. Verificación: similitud coseno entre la
huella de la frase y la tuya; si queda por debajo del umbral de la exigencia elegida,
la frase se descarta. Las frases cortas traen menos información, así que el umbral baja
un poco para ellas.

Huella aprendida (2026-12-22): la registrada sale de seis frases largas de un momento, y las órdenes cortas o con el
ventilador se le parecen menos. ``Verificador`` promedia aparte las frases que ya se parecen mucho a la **registrada**
(``APRENDE_DESDE``) y compara con la que dé más de las dos. La registrada nunca se pisa y es la única que decide de qué se
aprende: así la aprendida no se puede ir corriendo hacia otra voz. Volver a registrarse la borra. Medido con seis voces de
Piper con ruido de ventilador: en frases cortas, el parecido propio subió de 0,56 a 0,62 (el 10 % peor, de 0,41 a 0,48) y no
pasó ninguna voz ajena.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

import jarvis_core as core

CARPETA_MODELO = "speaker-onnx"
MODELO = "voxceleb_resnet34_LM.onnx"
SHA256_MODELO = "7bb2f06e9df17cdf1ef14ee8a15ab08ed28e8d0ef5054ee135741560df2ec068"
ARCHIVO_HUELLA = "huella_voz.json"
FRECUENCIA = 16000

# Exigencia → similitud mínima (coseno). Medido con este modelo: la misma persona suele
# dar 0,55–0,85 y otra persona 0,0–0,3.
EXIGENCIAS = {"baja": 0.28, "media": 0.38, "alta": 0.48}
EXIGENCIA_POR_DEFECTO = "media"
NOMBRES_EXIGENCIA = {"baja": "BAJA", "media": "MEDIA", "alta": "ALTA"}
VOZ_CORTA = 1.5  # s de voz: por debajo el umbral baja un poco
DESCUENTO_CORTA = 0.06
# s de voz: con menos no se puede decidir. Era 0,5 y dejaba pasar ruidos de 0,4 s (un ventilador,
# un directo) que Whisper convertía en órdenes inventadas (2026-11-16); con 0,25 casi todo se verifica.
MINIMO_AUDIO = 0.25

APRENDE_DESDE = 0.50  # parecido con la huella registrada (las voces ajenas del registro real: 0,12 de mediana)
APRENDE_SEGUNDOS = (0.4, 6.0)  # s de voz: ni un ruido ni un trozo largo que puede traer la tele
APRENDIDAS_MINIMO = 20  # frases antes de usarla
APRENDIDAS_TOPE = 150  # desde acá las nuevas pesan 1/150: sigue a tu voz sin cambiar de golpe
APRENDIDA_CERCA = 0.70  # si se aleja más que esto de la registrada, no se usa
GUARDAR_CADA = 5  # frases aprendidas entre dos guardados

# Frases para registrarse: variadas, en español, de 3–4 s cada una.
FRASES_REGISTRO = (
    "Jarvis, abre el navegador y busca el clima de mañana.",
    "Pon la tele en HDMI uno y sube el volumen.",
    "Recuérdame a las ocho que tengo que llamar a mi familia.",
    "¿Cuánta memoria está usando la tarjeta gráfica ahora?",
    "Mueve la ventana de música al monitor dos y maximízala.",
    "Hoy quiero jugar un rato, abre el juego y apaga las luces.",
)
MINIMO_FRASES = 4


# --- Bandas mel estilo Kaldi -----------------------------------------------------------

_LARGO = 400  # 25 ms
_PASO = 160  # 10 ms
_FFT = 512
_BANDAS = 80


def _mel(f):
    return 1127.0 * np.log(1.0 + np.asarray(f, dtype=np.float64) / 700.0)


def _banco_mel() -> np.ndarray:
    """Filtros triangulares de Kaldi (en la escala mel, de 20 Hz a 8 kHz): 80 × 257."""
    bajo, alto = _mel(20.0), _mel(FRECUENCIA / 2)
    centros = bajo + (alto - bajo) / (_BANDAS + 1) * np.arange(_BANDAS + 2)
    mel_fft = _mel(np.arange(_FFT // 2) * FRECUENCIA / _FFT)
    banco = np.zeros((_BANDAS, _FFT // 2 + 1))
    for i in range(_BANDAS):
        izquierda, centro, derecha = centros[i], centros[i + 1], centros[i + 2]
        subida = (mel_fft - izquierda) / (centro - izquierda)
        bajada = (derecha - mel_fft) / (derecha - centro)
        banco[i, : _FFT // 2] = np.maximum(0.0, np.minimum(subida, bajada))
    return banco


_BANCO = _banco_mel()
_VENTANA = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(_LARGO) / (_LARGO - 1))) ** 0.85  # Povey


def bandas_mel(muestras: np.ndarray) -> np.ndarray:
    """PCM (escala de 16 bits) → (cuadros × 80) log-mel con la media restada."""
    x = np.asarray(muestras, dtype=np.float64)
    if len(x) < _LARGO:
        return np.zeros((0, _BANDAS), dtype=np.float32)
    cuadros = 1 + (len(x) - _LARGO) // _PASO
    indices = np.arange(_LARGO)[None, :] + _PASO * np.arange(cuadros)[:, None]
    marcos = x[indices]
    marcos = marcos - marcos.mean(axis=1, keepdims=True)  # sin componente continua
    marcos = np.concatenate([marcos[:, :1] * (1 - 0.97), marcos[:, 1:] - 0.97 * marcos[:, :-1]], axis=1)
    marcos = marcos * _VENTANA
    potencia = np.abs(np.fft.rfft(marcos, n=_FFT)) ** 2
    energia = np.log(np.maximum(potencia @ _BANCO.T, np.finfo(np.float32).eps))
    energia = energia - energia.mean(axis=0, keepdims=True)
    return energia.astype(np.float32)


def leer_wav(ruta: str) -> np.ndarray:
    with wave.open(ruta, "rb") as archivo:
        if archivo.getsampwidth() != 2 or archivo.getframerate() != FRECUENCIA:
            raise ValueError("El audio debe ser PCM de 16 bits a 16 kHz.")
        datos = np.frombuffer(archivo.readframes(archivo.getnframes()), dtype=np.int16)
        if archivo.getnchannels() > 1:
            datos = datos.reshape(-1, archivo.getnchannels()).mean(axis=1)
    return datos.astype(np.float64)


UMBRAL_VOZ_MAXIMO = 300.0  # el de siempre: con un micrófono fuerte, nada cambia
UMBRAL_VOZ_MINIMO = 80.0


def umbral_de_voz(energias) -> float:
    """El nivel desde el que un bloque es voz, según el ruido de la grabación (percentil 20 × 3), entre 80
    y 300. 2026-12-04: era 300 fijo y con un micrófono bajo (voz de ~100–350, ruido de 20) una frase entera
    daba 0,2 s de voz: la calibración no servía y la huella de las frases cortas se parecía poco."""
    if len(energias) == 0:
        return UMBRAL_VOZ_MAXIMO
    ruido = float(np.percentile(energias, 20))
    return min(UMBRAL_VOZ_MAXIMO, max(UMBRAL_VOZ_MINIMO, ruido * 3.0))


def solo_voz(muestras: np.ndarray, umbral: float | None = None) -> tuple[np.ndarray, float]:
    """Quita los silencios (bloques de 30 ms con energía baja): la huella es de la voz.

    Devuelve (muestras con voz, segundos de voz). Sin ``umbral``, se calcula del ruido de la grabación.
    """
    bloque = 480
    partes = [muestras[i:i + bloque] for i in range(0, len(muestras) - bloque + 1, bloque)]
    energias = np.array([np.sqrt(np.mean(p * p)) for p in partes]) if partes else np.zeros(0)
    if umbral is None:
        umbral = umbral_de_voz(energias)
    con_voz = [p for p, energia in zip(partes, energias) if energia >= umbral]
    if not con_voz:
        return np.zeros(0), 0.0
    voz = np.concatenate(con_voz)
    return voz, len(voz) / FRECUENCIA


def similitud(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))


def umbral_para(exigencia: str, segundos_voz: float) -> float:
    umbral = EXIGENCIAS.get(exigencia, EXIGENCIAS[EXIGENCIA_POR_DEFECTO])
    return umbral - DESCUENTO_CORTA if segundos_voz < VOZ_CORTA else umbral


def promedio(huellas: list[np.ndarray]) -> np.ndarray:
    normalizadas = [h / (np.linalg.norm(h) + 1e-9) for h in huellas]
    media = np.mean(normalizadas, axis=0)
    return media / (np.linalg.norm(media) + 1e-9)


# Trozos largos con ruido de fondo (la tele, un directo): la escucha no encuentra silencios y graba
# 16–20 s donde tu orden queda mezclada; la huella del trozo entero no se parece a la tuya y se
# descartaba todo (2026-11-16). Entonces se busca tu voz en ventanas y se recorta ese tramo.
VENTANA_TRAMO = 1.6  # s
PASO_TRAMO = 0.4  # s
VOZ_MINIMA_VENTANA = 0.6  # s de voz en la ventana para compararla
MARGEN_TRAMO = 0.3  # s antes y después del tramo recortado
TOLERANCIA_TRAMO = 0.05  # al extender el tramo, ventanas vecinas algo por debajo del umbral


def guardar_wav(muestras: np.ndarray, ruta: str) -> None:
    with wave.open(ruta, "wb") as archivo:
        archivo.setnchannels(1)
        archivo.setsampwidth(2)
        archivo.setframerate(FRECUENCIA)
        archivo.writeframes(np.clip(muestras, -32768, 32767).astype(np.int16).tobytes())


@dataclass(frozen=True)
class Resultado:
    aceptada: bool
    similitud: float | None  # None: no se pudo medir (se deja pasar)
    segundos_voz: float
    registrada: float | None = None  # el parecido con la huella registrada, sin lo aprendido


# --- Modelo y huella guardada -----------------------------------------------------------

class Verificador:
    """Carga el modelo una vez (perezosamente) y compara frases con tu huella."""

    def __init__(self, carpeta: Path | None = None) -> None:
        self.carpeta = Path(carpeta) if carpeta is not None else core.APP_DIR
        self._sesion = None
        self._cerrojo = threading.Lock()
        self._huella: np.ndarray | None = None
        self._huella_leida = False
        self._aprendida: np.ndarray | None = None  # promedio normalizado de lo aprendido
        self._aprendidas = 0
        self._sin_guardar = 0
        self._cerrojo_aprender = threading.Lock()

    @property
    def ruta_modelo(self) -> Path:
        return self.carpeta / CARPETA_MODELO / MODELO

    @property
    def ruta_huella(self) -> Path:
        return self.carpeta / ARCHIVO_HUELLA

    def modelo_disponible(self) -> bool:
        return self.ruta_modelo.is_file()

    def _modelo(self):
        with self._cerrojo:
            if self._sesion is None:
                import onnxruntime as ort

                if not self.modelo_disponible():
                    raise FileNotFoundError(
                        f"Falta el modelo de reconocimiento de voz ({CARPETA_MODELO}\\{MODELO})."
                    )
                opciones = ort.SessionOptions()
                opciones.intra_op_num_threads = 2  # no competir con Whisper ni con el juego
                inicio = time.perf_counter()
                self._sesion = ort.InferenceSession(str(self.ruta_modelo), opciones,
                                                    providers=["CPUExecutionProvider"])
                logging.info("Reconocimiento de voz listo en %.1fs.", time.perf_counter() - inicio)
            return self._sesion

    def huella_de(self, muestras: np.ndarray) -> tuple[np.ndarray | None, float]:
        """(huella, segundos de voz); huella None si hay muy poca voz."""
        voz, segundos = solo_voz(muestras)
        if segundos < MINIMO_AUDIO:
            return None, segundos
        bandas = bandas_mel(voz)
        salida = self._modelo().run(None, {"feats": bandas[None, :, :]})[0][0]
        return np.asarray(salida, dtype=np.float64), segundos

    # Huella del usuario
    def huella(self) -> np.ndarray | None:
        if not self._huella_leida:
            self._huella_leida = True
            try:
                datos = json.loads(self.ruta_huella.read_text(encoding="utf-8"))
                self._huella = np.asarray(datos["huella"], dtype=np.float64)
                if isinstance(datos.get("aprendida"), list) and len(datos["aprendida"]) == len(self._huella):
                    self._aprendida = np.asarray(datos["aprendida"], dtype=np.float64)
                    self._aprendidas = int(datos.get("aprendidas") or 0)
            except FileNotFoundError:
                self._huella = None
            except (ValueError, KeyError, TypeError):
                logging.warning("La huella de voz guardada está dañada; hay que registrarse de nuevo.")
                self._huella = None
        return self._huella

    def registrada(self) -> bool:
        return self.huella() is not None

    def guardar_huella(self, huellas: list[np.ndarray]) -> float:
        """Guarda el promedio; devuelve la coherencia (similitud media de cada frase con él)."""
        media = promedio(huellas)
        coherencia = float(np.mean([similitud(h, media) for h in huellas]))
        import jarvis_respaldo

        jarvis_respaldo.escribir_seguro(self.ruta_huella, json.dumps({
            "modelo": MODELO, "frases": len(huellas), "coherencia": round(coherencia, 3),
            "creada": time.strftime("%Y-%m-%d %H:%M"), "huella": [round(float(v), 6) for v in media],
        }))
        self._huella, self._huella_leida = media, True
        self._aprendida, self._aprendidas, self._sin_guardar = None, 0, 0
        return coherencia

    def parecido(self, huella: np.ndarray) -> float:
        """Con la registrada o con la aprendida, la que dé más."""
        propia = self.huella()
        valor = similitud(huella, propia)
        aprendida = self._aprendida
        if aprendida is None or self._aprendidas < APRENDIDAS_MINIMO or similitud(aprendida, propia) < APRENDIDA_CERCA:
            return valor
        return max(valor, similitud(huella, aprendida))

    def aprender(self, huella: np.ndarray, segundos: float) -> bool:
        """Suma esa frase si se parece mucho a la huella **registrada**. Nunca guarda audio."""
        propia = self.huella()
        if propia is None or not APRENDE_SEGUNDOS[0] <= segundos <= APRENDE_SEGUNDOS[1] or similitud(huella, propia) < APRENDE_DESDE:
            return False
        with self._cerrojo_aprender:
            nueva = huella / (np.linalg.norm(huella) + 1e-9)
            peso = 1.0 / min(self._aprendidas + 1, APRENDIDAS_TOPE)
            self._aprendida = nueva if self._aprendida is None else self._aprendida * (1 - peso) + nueva * peso
            self._aprendidas += 1
            self._sin_guardar += 1
            if self._sin_guardar >= GUARDAR_CADA:
                self._guardar_aprendida()
        return True

    def _guardar_aprendida(self) -> None:
        import jarvis_respaldo

        try:
            datos = json.loads(self.ruta_huella.read_text(encoding="utf-8"))
            datos.update(aprendida=[round(float(v), 6) for v in self._aprendida], aprendidas=self._aprendidas)
            jarvis_respaldo.escribir_seguro(self.ruta_huella, json.dumps(datos))
            self._sin_guardar = 0
        except (OSError, ValueError):
            logging.warning("No se pudo guardar lo aprendido de tu voz.", exc_info=True)
        if self._aprendidas == APRENDIDAS_MINIMO:
            logging.info("Solo mi voz: ya aprendí de %d frases tuyas; desde ahora también comparo con eso.", self._aprendidas)

    def borrar_huella(self) -> None:
        self.ruta_huella.unlink(missing_ok=True)
        self._huella, self._huella_leida = None, True
        self._aprendida, self._aprendidas, self._sin_guardar = None, 0, 0

    def buscar_tramo(self, muestras: np.ndarray, exigencia: str, *,
                     de_punta_a_punta: bool = False) -> tuple[int, int, float] | None:
        """Tu voz dentro de un trozo largo con otras voces o sonido de fondo: ``(inicio, fin, parecido)``
        en muestras (con margen) del tramo continuo que más se parece a tu huella, o None.

        ``de_punta_a_punta`` (para un trozo que ya pasó entero como tu voz): de la primera a la última ventana
        que se parece a tu huella. 2026-12-13: una orden larga («pensá y decime…», 10 s de voz) se cortaba en
        la primera pausa con ventanas menos parecidas y se transcribía solo un pedazo de 3 s."""
        propia = self.huella()
        if propia is None:
            return None
        ventana, paso = int(VENTANA_TRAMO * FRECUENCIA), int(PASO_TRAMO * FRECUENCIA)
        inicios = list(range(0, max(1, len(muestras) - ventana + 1), paso))
        parecidos: list[float | None] = []
        for inicio in inicios:
            voz, segundos = solo_voz(muestras[inicio:inicio + ventana])
            if segundos < VOZ_MINIMA_VENTANA:
                parecidos.append(None)
                continue
            huella, _ = self.huella_de(muestras[inicio:inicio + ventana])
            parecidos.append(self.parecido(huella) if huella is not None else None)
        umbral = umbral_para(exigencia, VENTANA_TRAMO)  # ventana corta: con el descuento
        validos = [(p, i) for i, p in enumerate(parecidos) if p is not None and p >= umbral]
        if not validos:
            return None
        mejor, centro = max(validos)
        margen = int(MARGEN_TRAMO * FRECUENCIA)
        if de_punta_a_punta:
            izquierda, derecha = min(i for _, i in validos), max(i for _, i in validos)
            return (max(0, inicios[izquierda] - margen), min(len(muestras), inicios[derecha] + ventana + margen),
                    mejor)
        izquierda = derecha = centro
        minimo = umbral - TOLERANCIA_TRAMO
        while izquierda > 0 and parecidos[izquierda - 1] is not None and parecidos[izquierda - 1] >= minimo:
            izquierda -= 1
        while derecha < len(inicios) - 1 and parecidos[derecha + 1] is not None and parecidos[derecha + 1] >= minimo:
            derecha += 1
        return (max(0, inicios[izquierda] - margen), min(len(muestras), inicios[derecha] + ventana + margen),
                mejor)

    def verificar(self, ruta_wav: str, exigencia: str, *, corta_pasa: bool = False) -> Resultado:
        """¿Es tu voz? Sin huella, se deja pasar. Con menos de ``MINIMO_AUDIO`` de voz no hay con
        qué decidir: se descarta, salvo con ``corta_pasa`` (un «sí» seco a una confirmación)."""
        propia = self.huella()
        if propia is None:
            return Resultado(True, None, 0.0)
        huella, segundos = self.huella_de(leer_wav(ruta_wav))
        if huella is None:
            return Resultado(corta_pasa, None, segundos)
        valor, original = self.parecido(huella), similitud(huella, propia)
        self.aprender(huella, segundos)
        return Resultado(valor >= umbral_para(exigencia, segundos), valor, segundos, original)
