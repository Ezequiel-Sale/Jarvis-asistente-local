"""Los focos siguen la música que suena en la PC (AURA, 2026-12-15).

Sin Tkinter. Captura la salida de audio con el «loopback» de WASAPI (``jarvis_audio_movil.capturar``, el mismo
de la app del celular), la analiza cada 20 ms con una ventana de 40 ms (``Analizador``: energía, graves con detección de golpes
y el «centro» del espectro) y le manda a cada foco un color unas 10 veces por segundo (y enseguida en cada golpe) por el DP 28 (control en
vivo, sin respuesta: ``nowait``) con una conexión que queda abierta.

Estilos: «ritmo» (cambia de color en cada golpe de graves y el brillo sigue el volumen), «espectro» (el color
sale de lo agudo o grave que suena), «suave» (el color gira despacio y el brillo respira con la música) y
«pulso» (un color fijo que late con los graves). ``sensibilidad`` 1-100: más golpes (umbral más bajo) y más brillo.

Al detenerla, cada foco vuelve al estado que tenía (modo, color, brillo, escena y encendido). Una orden a mano a
un foco (``jarvis_focos.controlar``) lo suelta antes (``soltar``), sin restaurarlo.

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


def _con_paciencia(trabajo, descripcion: str):
    """El foco tarda un momento en soltar la conexión anterior: se reintenta unas veces antes de rendirse."""
    for intento in range(INTENTOS_CONEXION):
        try:
            respuesta = trabajo()
        except (OSError, RuntimeError) as error:
            respuesta = {"Error": str(error)}
        if not focos_mod._error(respuesta):
            return respuesta
        if intento < INTENTOS_CONEXION - 1:
            time.sleep(ESPERA_REINTENTO_S)
    raise RuntimeError(f"{descripcion}: {focos_mod._error(respuesta)}")


def _suavizar(dt: float, tau: float) -> float:
    """Cuánto pesa una lectura nueva en un promedio que olvida en ``tau`` segundos (no depende de cada cuánto se lee)."""
    return 1.0 - math.exp(-max(0.0, dt) / tau)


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


def _vaciar(dispositivo) -> None:
    conexion = getattr(dispositivo, "socket", None)
    if conexion is None:
        return
    try:
        conexion.setblocking(False)
        while conexion.recv(4096):
            pass
    except (BlockingIOError, OSError):
        pass
    finally:
        try:
            conexion.setblocking(True)
        except OSError:
            pass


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
        self._encargos: queue.Queue = queue.Queue()
        self._cambio = False
        self._inicio = 0.0
        self._extras: dict[str, dict] = {}  # lo encargado durante la música (temporizador, «no molestar»)
        self._color: tuple[int, int, int] = (0, 170, 255)
        self.al_cambiar = None  # lo pone la vista de Luces: se llama (desde el hilo) al empezar o terminar

    @property
    def activa(self) -> bool:
        return self._hilo is not None and self._hilo.is_alive()

    def activa_en(self, foco_id: str) -> bool:
        return self.activa and any(f.id == foco_id for f in self.focos)

    def iniciar(self, focos: list[focos_mod.Foco], *, estilo: str | None = None, sensibilidad: int | None = None,
                color: tuple[int, int, int] | None = None) -> str:
        if self.activa and {f.id for f in focos} == {f.id for f in self.focos}:
            # Mismos focos: solo cambia cómo se analiza, sin cortar la conexión.
            self.estilo = estilo if estilo in ESTILOS else self.estilo
            self.sensibilidad = int(sensibilidad) if sensibilidad else self.sensibilidad
            self._color = color or self._color
            self._cambio = True
            return f"Ahora la música usa el estilo {NOMBRES_ESTILO[self.estilo].lower()} (sensibilidad {self.sensibilidad})."
        self.detener(restaurar=False)
        self.focos = list(focos)
        self.estilo = estilo if estilo in ESTILOS else self.estilo
        self.sensibilidad = int(sensibilidad) if sensibilidad else self.sensibilidad
        self._color = color or (0, 170, 255)
        self._restaurar = True
        self.error = None
        self._extras = {}
        self._detener = threading.Event()
        self._hilo = threading.Thread(target=self._correr, name="JarvisLucesMusica", daemon=True)
        self._hilo.start()
        cuales = focos_mod._cuales(self.focos)
        return f"{cuales[0].upper()}{cuales[1:]} sigue{'n' if len(self.focos) > 1 else ''} la música (estilo {NOMBRES_ESTILO[self.estilo].lower()})."

    def detener(self, restaurar: bool = True) -> str:
        hilo = self._hilo
        if hilo is None or not hilo.is_alive():
            self._hilo = None
            return "Las luces no estaban siguiendo la música."
        self._restaurar = restaurar
        self._detener.set()
        hilo.join(timeout=5)
        self._hilo = None
        return "Las luces dejaron de seguir la música."

    def encargar(self, foco_id: str, valores: dict) -> None:
        """DP que hay que mandarle a un foco con la música andando: van por la misma conexión."""
        extras = self._extras.setdefault(foco_id, {})
        extras.update(valores)
        if "26" in valores:
            extras["_fin_temporizador"] = time.monotonic() + int(valores["26"])
        self._encargos.put((foco_id, dict(valores)))

    def estado_de(self, foco_id: str) -> dict:
        """El estado de un foco que sigue la música, sin preguntarle (no acepta otra conexión)."""
        h, _s, v = self.ultimo or (200, 1000, 500)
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
        """Una orden a mano a alguno de estos focos: se corta la música (sin restaurar, la orden manda)."""
        if self.activa and any(self.activa_en(f.id) for f in focos):
            self.detener(restaurar=False)

    def _avisar(self) -> None:
        if callable(self.al_cambiar):
            try:
                self.al_cambiar()
            except Exception:
                logging.debug("No se pudo avisar el cambio de la música.", exc_info=True)

    def _correr(self) -> None:
        import jarvis_audio_movil

        dispositivos = {}
        self._anteriores = {}
        try:
            self._encargos = queue.Queue()
            for foco in self.focos:
                with focos_mod.candado(foco.id):
                    dispositivo = focos_mod._dispositivo(foco)
                    estado = _con_paciencia(dispositivo.status, f"La luz «{foco.nombre}» no responde")
                    if "dps" not in (estado or {}):
                        raise RuntimeError(f"La luz «{foco.nombre}» no responde.")
                    self._anteriores[foco.id] = dict(estado["dps"])
                    dispositivo.set_socketPersistent(True)  # desde acá, una sola conexión hasta el final
                    _con_paciencia(lambda: dispositivo.set_multiple_values(
                        {focos_mod._dp(dispositivo, "switch", "20"): True,
                         focos_mod._dp(dispositivo, "mode", "21"): "colour"}), f"La luz «{foco.nombre}» no responde")
                    dispositivos[foco.id] = dispositivo
            self._inicio = time.monotonic()
            logging.info("Luces con la música: %s (estilo %s).", ", ".join(f.nombre for f in self.focos), self.estilo)
            self._avisar()
            self._bucle(jarvis_audio_movil.capturar(self._detener), dispositivos)
        except Exception as error:
            self.error = str(error)
            logging.warning("Las luces dejaron de seguir la música: %s", error)
        finally:
            for foco_id, dispositivo in dispositivos.items():
                try:
                    dispositivo.set_socketPersistent(False)
                    dispositivo.close()
                except Exception:
                    pass
            if self._restaurar:
                self._volver_como_estaban()
            self._avisar()

    def _bucle(self, bloques, dispositivos: dict) -> None:
        cabecera = next(bloques)
        frecuencia, canales = int.from_bytes(cabecera[:4], "big"), int.from_bytes(cabecera[4:6], "big")
        analizador = Analizador(frecuencia, self.estilo, self.sensibilidad, self._color)
        necesarias = int(frecuencia * VENTANA_S)
        acumulado = np.zeros(0, dtype=np.float32)
        proximo = ultimo_envio = 0.0
        vaciar = time.monotonic() + 5
        ultimo = None
        for bloque in bloques:
            if self._detener.is_set():
                return
            if self._cambio:
                self._cambio = False
                analizador = Analizador(frecuencia, self.estilo, self.sensibilidad, self._color)
            while not self._encargos.empty():
                foco_id, valores = self._encargos.get_nowait()
                dispositivo = dispositivos.get(foco_id)
                if dispositivo is not None:
                    try:
                        dispositivo.set_multiple_values(valores, nowait=True)
                    except Exception:
                        logging.debug("No se pudo mandar un encargo al foco.", exc_info=True)
            muestras = np.frombuffer(bloque, dtype=np.int16).astype(np.float32) / 32768
            if canales > 1:
                muestras = muestras[: len(muestras) // canales * canales].reshape(-1, canales).mean(axis=1)
            acumulado = np.concatenate((acumulado, muestras))[-necesarias:]
            ahora = time.monotonic()
            if len(acumulado) < necesarias:
                continue
            # Se escucha cada bloque (20 ms); se manda ~10 veces por segundo, o enseguida si hubo un golpe.
            golpe = analizador.escuchar(acumulado, ahora)
            if ahora < proximo and not (golpe and ahora - ultimo_envio >= MIN_ENTRE_ENVIOS_S):
                continue
            proximo = ahora + 1 / ENVIOS_POR_SEGUNDO
            ultimo_envio = ahora
            if ahora > vaciar:  # lo que el foco haya mandado y nadie leyó (con nowait no se lee nada)
                vaciar = ahora + 5
                for dispositivo in dispositivos.values():
                    _vaciar(dispositivo)
            h, s, v, transicion = analizador.color(ahora)
            self.ultimo = (h, s, v)
            valor = valor_control(h, s, v, transicion)
            if valor == ultimo:
                continue
            ultimo = valor
            for foco in self.focos:
                dispositivo = dispositivos.get(foco.id)
                try:
                    dispositivo.set_value(focos_mod._dp(dispositivo, "music", "28"), valor, nowait=True)
                except Exception:
                    logging.debug("Un envío a «%s» falló.", foco.nombre, exc_info=True)

    def _volver_como_estaban(self) -> None:
        for foco in self.focos:
            anterior = self._anteriores.get(foco.id)
            if not anterior:
                continue
            try:
                with focos_mod.candado(foco.id):
                    dispositivo = focos_mod._dispositivo(foco)
                    valores = {k: v for k, v in anterior.items() if k in ("21", "22", "23", "24", "25")}
                    valores[focos_mod._dp(dispositivo, "switch", "20")] = bool(anterior.get("20", True))
                    _con_paciencia(lambda: dispositivo.set_multiple_values(valores),
                                   f"No pude devolver «{foco.nombre}» a como estaba")
            except Exception:
                logging.warning("No se pudo devolver «%s» a como estaba.", foco.nombre, exc_info=True)


SINCRO = SincroMusica()
