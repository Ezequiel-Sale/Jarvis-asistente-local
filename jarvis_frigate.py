"""SENTINEL, Frigate (2026-12-05, pedido del usuario): detección propia de personas, autos y animales sobre
las cámaras, con clips de los eventos.

Decisiones del usuario: solo eventos, 7 días, guardados en C: (``CARPETA``). Corre en Docker como los
servicios de voz, en su propio contenedor (``CONTENEDOR``), con la API solo en 127.0.0.1.

- **Config** (``generar_config``): cada cámara detecta con el video secundario (640×720, las dos lentes
  apiladas) y graba los eventos con el principal sin recodificar. Detector OpenVINO en el procesador (la
  placa AMD no sirve dentro de Docker en Windows) con el modelo que trae la imagen.
- **Contraseñas:** el archivo no las tiene; van como variables ``FRIGATE_*`` al crear el contenedor (Frigate
  las reemplaza en las rutas RTSP), leídas del Administrador de credenciales como el resto de las cámaras.
- **Eventos** (``eventos_desde``): Jarvis le pregunta a la API cada pocos segundos (sin MQTT).
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

log = logging.getLogger(__name__)

IMAGEN = "ghcr.io/blakeblackshear/frigate:stable"
CONTENEDOR = "jarvis-frigate"
PUERTO = 5000  # la API interna de Frigate, sin contraseña: solo en 127.0.0.1
# 2026-12-05: las GEOTEK aceptan pocas conexiones de video a la vez. Con Frigate conectado, la sección
# Cámaras de Jarvis no podía abrir el video. El retransmisor de Frigate (go2rtc) se conecta una vez a cada
# video de la cámara y lo reparte: Frigate y Jarvis leen de acá (``url_retransmision``).
PUERTO_RTSP = 8554
API = f"http://127.0.0.1:{PUERTO}/api"
CARPETA = Path.home() / "Jarvis-frigate"
DIAS = 7
OBJETOS = ("person", "car", "dog", "cat")
SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def nombre_frigate(camara: dict) -> str:
    """«frente», «salon» o «cam_91»: el nombre de la cámara en Frigate (letras, números y _)."""
    import jarvis_camaras

    for alias, numero in jarvis_camaras.ALIAS.items():
        if numero in camara.get("nombre", ""):
            return alias
    numero = re.sub(r"\D", "", camara.get("nombre", "")) or camara["ip"].rsplit(".", 1)[-1]
    return f"cam_{numero}"


def _variable(nombre: str, que: str) -> str:
    return f"FRIGATE_{nombre.upper()}_{que}"


def _ruta_sdp(camara: dict, subtipo: str) -> str:
    """La misma cámara con la otra forma de URL de Xiongmai, sin «?»: Frigate escribe la config de go2rtc
    en YAML de una línea y un «?» la rompe («expected ',' or ']'»; probado con 0.18.3). ``stream=1`` es el
    secundario."""
    nombre = nombre_frigate(camara)
    puerto = urllib.parse.urlsplit(camara["url"]).port or 554
    return (f"rtsp://{camara['ip']}:{puerto}/user={{{_variable(nombre, 'USER')}}}"
            f"&password={{{_variable(nombre, 'PASS')}}}&channel=1&stream={subtipo}.sdp")


def variables(camaras: list[dict]) -> dict[str, str]:
    """Usuario y contraseña de cada cámara (ya codificados para la URL) para ``docker run -e``."""
    datos = {}
    for camara in camaras:
        nombre = nombre_frigate(camara)
        datos[_variable(nombre, "USER")] = urllib.parse.quote(camara.get("user", ""), safe="")
        datos[_variable(nombre, "PASS")] = urllib.parse.quote(camara.get("pass", ""), safe="")
    return datos


def generar_config(camaras: list[dict]) -> str:
    """El config.yml de Frigate (JSON, que también es YAML válido) sin contraseñas."""
    config = {
        "mqtt": {"enabled": False},
        "detectors": {"ov": {"type": "openvino", "device": "CPU"}},
        "model": {
            "width": 300, "height": 300, "input_tensor": "nhwc", "input_pixel_format": "bgr",
            "path": "/openvino-model/ssdlite_mobilenet_v2.xml",
            "labelmap_path": "/openvino-model/coco_91cl_bkgr.txt",
        },
        "objects": {"track": list(OBJETOS)},
        "record": {
            "enabled": True,
            "continuous": {"days": 0},  # nada de grabación continua: solo eventos (pedido del usuario)
            "motion": {"days": 0},
            "alerts": {"retain": {"days": DIAS}},
            "detections": {"retain": {"days": DIAS}},
        },
        "snapshots": {"enabled": True, "bounding_box": True, "retain": {"default": DIAS}},
        "ui": {"time_format": "24hour"},
        "go2rtc": {"streams": {}},
        "cameras": {},
    }
    for camara in camaras:
        nombre = nombre_frigate(camara)
        config["go2rtc"]["streams"][nombre] = [_ruta_sdp(camara, "0")]
        config["go2rtc"]["streams"][f"{nombre}_sub"] = [_ruta_sdp(camara, "1")]
        local = f"rtsp://127.0.0.1:{PUERTO_RTSP}/{nombre}"
        config["cameras"][nombre] = {
            "ffmpeg": {
                "inputs": [
                    {"path": local, "input_args": "preset-rtsp-restream", "roles": ["record"]},
                    {"path": f"{local}_sub", "input_args": "preset-rtsp-restream", "roles": ["detect"]},
                ],
                # El audio de las GEOTEK es A-law, que no entra en MP4: se pasa a AAC (el video se copia).
                "output_args": {"record": "preset-record-generic-audio-aac"},
            },
            # «enabled»: en Frigate 0.18 la detección viene apagada (2026-12-05: sin esto, cero eventos).
            # La resolución la mide Frigate (el secundario es 640×720, dos lentes).
            "detect": {"enabled": True, "fps": 5},
        }
    return json.dumps(config, ensure_ascii=False, indent=2) + "\n"


def escribir_config(camaras: list[dict], carpeta: Path = CARPETA) -> Path:
    (carpeta / "config").mkdir(parents=True, exist_ok=True)
    (carpeta / "media").mkdir(parents=True, exist_ok=True)
    ruta = carpeta / "config" / "config.yml"
    nuevo = generar_config(camaras)
    if not ruta.is_file() or ruta.read_text(encoding="utf-8") != nuevo:
        ruta.write_text(nuevo, encoding="utf-8")
    return ruta


def _docker(*argumentos: str, timeout: float = 60) -> subprocess.CompletedProcess:
    docker = shutil.which("docker")
    if docker is None:
        raise FileNotFoundError("No encuentro Docker.")
    return subprocess.run([docker, *argumentos], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, creationflags=SIN_VENTANA, check=False)


def comando_run(camaras: list[dict], carpeta: Path = CARPETA) -> list[str]:
    """Los argumentos de ``docker run`` (sin «docker»)."""
    argumentos = ["run", "-d", "--name", CONTENEDOR, "--restart", "no", "--shm-size", "256m",
                  "-p", f"127.0.0.1:{PUERTO}:5000", "-p", f"127.0.0.1:{PUERTO_RTSP}:8554",
                  "-v", f"{carpeta / 'config'}:/config", "-v", f"{carpeta / 'media'}:/media/frigate",
                  "--tmpfs", "/tmp/cache:size=1g", "-e", "TZ=America/Argentina/Buenos_Aires"]
    for clave in variables(camaras):
        argumentos += ["-e", clave]  # el valor viaja en el entorno del proceso, no en la línea de comandos
    return [*argumentos, IMAGEN]


def iniciar(camaras: list[dict], carpeta: Path = CARPETA) -> str:
    """Escribe la config y levanta (o recrea) el contenedor. Bloquea unos segundos."""
    import os

    if not camaras:
        return "No hay cámaras configuradas."
    escribir_config(camaras, carpeta)
    _docker("rm", "-f", CONTENEDOR, timeout=60)
    docker = shutil.which("docker")
    if docker is None:
        raise FileNotFoundError("No encuentro Docker.")
    entorno = {**os.environ, **variables(camaras)}
    resultado = subprocess.run([docker, *comando_run(camaras, carpeta)], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=120, creationflags=SIN_VENTANA,
                               env=entorno, check=False)
    if resultado.returncode != 0:
        raise RuntimeError(f"No pude iniciar Frigate: {(resultado.stderr or resultado.stdout).strip()[:300]}")
    log.info("Frigate iniciado (%d cámaras).", len(camaras))
    return "Frigate iniciado."


def detener() -> None:
    _docker("stop", "-t", "15", CONTENEDOR, timeout=40)


def corriendo() -> bool:
    try:
        r = _docker("inspect", "-f", "{{.State.Running}}", CONTENEDOR, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0 and r.stdout.strip() == "true"


def url_retransmision(camara: dict) -> str:
    """El video principal de la cámara a través de Frigate (``…_sub`` es el secundario)."""
    return f"rtsp://127.0.0.1:{PUERTO_RTSP}/{nombre_frigate(camara)}"


def _get(ruta: str, timeout: float = 5.0) -> bytes:
    with urllib.request.urlopen(f"{API}{ruta}", timeout=timeout) as respuesta:  # noqa: S310 (127.0.0.1)
        return respuesta.read()


def listo(timeout: float = 3.0) -> bool:
    try:
        return bool(_get("/version", timeout).strip())  # texto («0.18.3-…»), no JSON
    except Exception:
        return False


def eventos_desde(despues: float, limite: int = 20) -> list[dict]:
    """Eventos (objetos detectados) que empezaron después de ``despues`` (epoch), del más viejo al más
    nuevo: ``{"id", "camera", "label", "start_time", "end_time", "has_snapshot", ...}``."""
    datos = json.loads(_get(f"/events?after={despues:.3f}&limit={limite}&include_thumbnails=0"))
    return sorted(datos, key=lambda e: e.get("start_time") or 0)


def foto_evento(evento_id: str) -> bytes:
    """La foto del evento con el recuadro del objeto."""
    return _get(f"/events/{urllib.parse.quote(evento_id, safe='')}/snapshot.jpg?bbox=1&quality=85", 10)


def estadisticas() -> dict:
    return json.loads(_get("/stats"))


def esperar_listo(segundos: float = 90.0) -> bool:
    fin = time.monotonic() + segundos
    while time.monotonic() < fin:
        if listo():
            return True
        time.sleep(3)
    return False


# --- Eventos para Jarvis ------------------------------------------------------------------------------

ETIQUETAS = {"person": "persona", "car": "auto", "dog": "perro", "cat": "gato"}
INTERVALO = 3.0
VIGENCIA = 30.0  # s sin poder leer la API: Frigate se da por caído (vuelven las alarmas de las cámaras)


def pausar(pausado: bool) -> None:
    """Jugando, Frigate se congela (``docker pause``): no gasta procesador y retoma al cerrar el juego."""
    try:
        _docker("pause" if pausado else "unpause", CONTENEDOR, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        log.debug("No se pudo %s Frigate.", "pausar" if pausado else "reanudar", exc_info=True)


class VigilanteFrigate:
    """Le pregunta a Frigate cada ``INTERVALO`` s por eventos nuevos y los publica como
    ``("frigate_event", nombre_de_camara_en_frigate, etiqueta_en_español, id_del_evento)``."""

    def __init__(self, publicar, *, leer=eventos_desde, reloj=time.time, monotono=time.monotonic) -> None:
        import threading

        self._publicar = publicar
        self._leer = leer
        self._reloj = reloj
        self._monotono = monotono
        self._desde = reloj()
        self._vistos: set[str] = set()
        self._ultimo_ok: float | None = None
        self.pausado = False
        self._detener = threading.Event()

    @property
    def activo(self) -> bool:
        """Frigate respondió hace poco y no está en pausa: sus eventos reemplazan a las alarmas."""
        return (not self.pausado and self._ultimo_ok is not None
                and self._monotono() - self._ultimo_ok < VIGENCIA)

    def revisar(self) -> None:
        eventos = self._leer(self._desde - 5)  # un margen: un evento puede registrarse con su hora de inicio
        self._ultimo_ok = self._monotono()
        for evento in eventos:
            ident = str(evento.get("id", ""))
            if not ident or ident in self._vistos:
                continue
            self._vistos.add(ident)
            self._desde = max(self._desde, float(evento.get("start_time") or 0))
            etiqueta = ETIQUETAS.get(evento.get("label", ""))
            if etiqueta is None or evento.get("false_positive"):
                continue
            self._publicar(("frigate_event", evento.get("camera", ""), etiqueta, ident))
        if len(self._vistos) > 500:
            self._vistos = set(list(self._vistos)[-200:])

    def iniciar(self) -> None:
        import threading

        threading.Thread(target=self._bucle, name="JarvisFrigate", daemon=True).start()

    def detener(self) -> None:
        self._detener.set()

    def _bucle(self) -> None:
        while not self._detener.wait(INTERVALO):
            if self.pausado:
                continue
            try:
                self.revisar()
            except Exception as error:
                log.debug("Frigate no respondió (%s).", error)
