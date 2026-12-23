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
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

import jarvis_cam_ritmo
import jarvis_docker

log = logging.getLogger(__name__)

IMAGEN = "ghcr.io/blakeblackshear/frigate:stable"
CONTENEDOR = "jarvis-frigate"
PUERTO = 5000  # la API interna de Frigate, sin contraseña: solo en 127.0.0.1
# 2026-12-05: las GEOTEK aceptan pocas conexiones de video a la vez. Con Frigate conectado, la sección
# Cámaras de Jarvis no podía abrir el video. El retransmisor de Frigate (go2rtc) se conecta una vez a cada
# video de la cámara y lo reparte: Frigate y Jarvis leen de acá (``url_retransmision``).
PUERTO_RTSP = 8554
PUERTO_GO2RTC = 1984  # su API (foto en alta del video principal), también solo en 127.0.0.1
API = f"http://127.0.0.1:{PUERTO}/api"
CARPETA = Path.home() / "Jarvis-frigate"
DIAS = 7
OBJETOS = ("person", "car", "dog", "cat")
# «¿Qué pasó ayer en el frente?» (2026-12-05): al terminar cada evento, el modelo de visión que ya usa Jarvis
# (Ollama, en la PC) describe la foto en una oración. Ollama escucha en 127.0.0.1 de Windows; desde el
# contenedor se llega por host.docker.internal.
MODELO_VISION = "qwen3-vl:4b-instruct"
# Igual que jarvis_core.VISION_NUM_CTX / VISION_KEEP_ALIVE (2026-12-10). Sin esto Ollama lo cargaba con 32.768 de
# contexto (4,6 GB solo para eso) y 5 min: junto con bonsai la GPU (16 GB) se desbordaba a la RAM (llegaba al 99 %)
# y cada descripción tardaba 1-2 min (a 286 tokens/s). Frigate reemplaza «options» entero: van sus valores también.
CONTEXTO_VISION = 10240
OPCIONES_OLLAMA = {
    "keep_alive": "1m",
    "options": {"temperature": 0.5, "repeat_penalty": 1.05, "presence_penalty": 0.3, "num_ctx": CONTEXTO_VISION},
}
OLLAMA_DESDE_DOCKER = "http://host.docker.internal:11434"
PROMPT_DESCRIPCION = (
    "Sos el sistema de vigilancia de una casa. La imagen es de la cámara «{camera}» (dos lentes, una arriba de "
    "la otra) y muestra un {label} detectado. Describí en una sola oración, en español rioplatense, qué está "
    "haciendo y por dónde va, sin inventar lo que no se ve. No describas la casa ni la calidad de la imagen."
)
# Detección (2026-12-07, pedido del usuario: «la descripción dice que camina una persona y en el clip no se ve
# nada»). Medido en el salón: decenas de «personas» de noche en el mismo punto del pasillo, un caño junto a la
# pared que con la luz infrarroja «se mueve»: un cuadro de 3 % × 6 % de la imagen (0,18 % del área) con 70–85 %.
# Una persona real, aun al fondo del pasillo, ocupa bastante más. ``min_area`` en fracción de la imagen.
FILTROS = {"person": {"min_area": 0.003, "threshold": 0.72}}
# Las descripciones, con la etiqueta en español (antes salía «el person camina…») y con permiso para decir
# que no hay nada: el modelo de visión, si no ve lo que dice el detector, inventaba a alguien caminando.
NOMBRES_DESCRIPCION = {"person": ("una persona", "ninguna persona"), "car": ("un auto", "ningún auto"),
                       "dog": ("un perro", "ningún perro"), "cat": ("un gato", "ningún gato")}
FALSA_ALARMA = "Falsa alarma"


# Perros y gatos (2026-12-08, pedido del usuario: el perro de la casa salía como «un gato negro»). El detector los
# confunde seguido y el prompt le decía al modelo de visión que era un gato, que lo confirmaba. Ahora decide el
# modelo y empieza la respuesta con lo que vio (``ANIMALES``); Jarvis corrige la etiqueta con eso (``etiqueta``).
ANIMALES = {"perro": "dog", "gato": "cat"}
# Las mascotas de la casa ({"Firulais": "perro"}), en un archivo propio fuera del repositorio (``leer_mascotas``).
ARCHIVO_MASCOTAS = "mascotas.json"


def leer_mascotas(carpeta: Path = CARPETA) -> dict[str, str]:
    try:
        datos = json.loads((carpeta / ARCHIVO_MASCOTAS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(datos, dict):
        return {}
    return {str(nombre): str(animal).casefold() for nombre, animal in datos.items()
            if str(animal).casefold() in ANIMALES}


def _texto_mascotas(mascotas: dict[str, str]) -> str:
    if not mascotas:
        return ""
    lista = ", ".join(f"{nombre} ({'un perro' if animal == 'perro' else 'un gato'})" for nombre, animal in mascotas.items())
    return (f" En la casa viven: {lista}. Si el animal está de este lado de la reja, adentro o en el patio, es "
            f"uno de ellos: llamalo por su nombre; si está en la calle, es otro.")


def prompt_de(objeto: str, mascotas: dict[str, str] | None = None) -> str:
    que, ninguno = NOMBRES_DESCRIPCION[objeto]
    if objeto in ANIMALES.values():
        return (f"Sos el sistema de vigilancia de una casa. Las imágenes son de la cámara «{{camera}}» y muestran algo "
                f"que el detector marcó como {que}, pero el detector confunde seguido perros y gatos. Mirá bien la "
                f"forma de la cabeza, el hocico, las orejas y el tamaño y decidí vos qué animal es."
                f"{_texto_mascotas(mascotas or {})} Empezá la respuesta con «Perro:» o «Gato:» y después describí "
                f"en una sola oración, en español rioplatense, qué está haciendo y por dónde va, sin inventar lo que "
                f"no se ve. Si no se ve ningún perro ni gato, respondé solo: «{FALSA_ALARMA}: no se ve ningún "
                f"animal.» No describas la casa ni la calidad de la imagen.")
    return (f"Sos el sistema de vigilancia de una casa. Las imágenes son de la cámara «{{camera}}» y muestran algo "
            f"que el detector marcó como {que}. Si en las imágenes no se ve claramente {que}, respondé solo: "
            f"«{FALSA_ALARMA}: no se ve {ninguno}.» Si se ve, describí en una sola oración, en español "
            f"rioplatense, qué está haciendo y por dónde va, sin inventar lo que no se ve. No describas la casa "
            f"ni la calidad de la imagen.")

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


# Detector (2026-12-08, prueba con 60 clips reales y decisión del usuario): YOLOv9-s a 320 px detectó más
# personas que el ssdlite de la imagen (35 contra 31 de 42), no inventó gatos (el ssdlite, 4) ni tomó el caño del
# salón por persona; 32 ms por recorte contra 11, en el procesador. El .onnx no viene con Frigate: se arma con la
# receta de su guía (Docker, repositorio de YOLOv9) y queda en ``config/model_cache``. Si falta, el de siempre.
MODELO_YOLO = "yolov9-s-320.onnx"
MODELO_SSDLITE = {
    "width": 300, "height": 300, "input_tensor": "nhwc", "input_pixel_format": "bgr",
    "path": "/openvino-model/ssdlite_mobilenet_v2.xml",
    "labelmap_path": "/openvino-model/coco_91cl_bkgr.txt",
}
MODELO_YOLOV9 = {
    "model_type": "yolo-generic", "width": 320, "height": 320, "input_tensor": "nchw", "input_dtype": "float",
    "path": f"/config/model_cache/{MODELO_YOLO}",
    "labelmap_path": "/labelmap/coco-80.txt",  # YOLO usa las 80 clases de COCO, no las 91 del ssdlite
}


def hay_yolo(carpeta: Path = CARPETA) -> bool:
    return (carpeta / "config" / "model_cache" / MODELO_YOLO).is_file()


ANCHO_DETECCION, ALTO_DETECCION = 640, 720  # el video secundario de las GEOTEK


def generar_config(camaras: list[dict], mascotas: dict[str, str] | None = None, yolo: bool = False) -> str:
    """El config.yml de Frigate (JSON, que también es YAML válido) sin contraseñas."""
    config = {
        # Sin «version», Frigate la «migra» desde 0.14 en cada arranque, la reescribe y vaciaba la parte de
        # genai (2026-12-05). Escrita ya en el formato de 0.18.
        "version": "0.18-0",
        "mqtt": {"enabled": False},
        "detectors": {"ov": {"type": "openvino", "device": "CPU"}},
        "model": dict(MODELO_YOLOV9 if yolo else MODELO_SSDLITE),
        "objects": {"track": list(OBJETOS),
                    "filters": {objeto: dict(valores) for objeto, valores in FILTROS.items()},
                    # Sin la foto entera: las miniaturas recortadas del objeto (en la foto entera, un cuadro
                    # chico se perdía y el modelo describía otra cosa).
                    "genai": {"enabled": True, "use_snapshot": False, "prompt": PROMPT_DESCRIPCION,
                              "object_prompts": {objeto: prompt_de(objeto, mascotas) for objeto in OBJETOS},
                              "objects": list(OBJETOS)}},
        "genai": {"jarvis": {"provider": "ollama", "base_url": OLLAMA_DESDE_DOCKER, "model": MODELO_VISION,
                             "roles": ["descriptions"], "provider_options": OPCIONES_OLLAMA}},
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
        # Para el celular (2026-12-05): el secundario en MJPEG, cuadro a cuadro (go2rtc lo convierte con
        # ffmpeg solo mientras alguien lo mira). Con fotos sueltas eran 2–3 por segundo.
        config["go2rtc"]["streams"][f"{nombre}_vivo"] = [f"ffmpeg:{nombre}_sub#video=mjpeg"]
        # A pantalla completa (pedido del usuario): el principal (2304×2592) reducido a 1080 de ancho.
        config["go2rtc"]["streams"][f"{nombre}_vivo_hd"] = [f"ffmpeg:{nombre}#video=mjpeg#width=1080"]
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
            # Fija (el secundario es 640×720, dos lentes). 2026-12-10: si se deja que Frigate la mida al arrancar
            # y la cámara tarda en responder, usa 1280×720 y todo sale estirado (la foto y lo que ve el detector).
            "detect": {"enabled": True, "fps": 5, "width": ANCHO_DETECCION, "height": ALTO_DETECCION},
            "motion": {"mask": {clave: dict(valor) for clave, valor in MASCARAS_TEXTO.items()}},
        }
    return json.dumps(config, ensure_ascii=False, indent=2) + "\n"


# El texto que la cámara imprime en la imagen no es movimiento (2026-12-08, pedido del usuario: la foto del aviso
# de respaldo marcaba en rojo el segundero del reloj). Las dos GEOTEK lo ponen igual en el secundario (640×720):
# fecha y hora arriba a la derecha, «camara-<nombre>» abajo a la izquierda. Coordenadas relativas (0–1).
MASCARAS_TEXTO = {
    "reloj": {"friendly_name": "Reloj de la cámara", "coordinates": "0.6,0,1,0,1,0.055,0.6,0.055"},
    "nombre": {"friendly_name": "Nombre de la cámara", "coordinates": "0,0.945,0.23,0.945,0.23,1,0,1"},
}


def escribir_config(camaras: list[dict], carpeta: Path = CARPETA) -> Path:
    (carpeta / "config").mkdir(parents=True, exist_ok=True)
    (carpeta / "media").mkdir(parents=True, exist_ok=True)
    ruta = carpeta / "config" / "config.yml"
    yolo = hay_yolo(carpeta)
    if not yolo:
        log.info("Frigate: no está %s en config/model_cache; uso el detector de la imagen (ssdlite).", MODELO_YOLO)
    nuevo = generar_config(camaras, leer_mascotas(carpeta), yolo)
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
                  "-p", f"127.0.0.1:{PUERTO_GO2RTC}:1984",
                  "-v", f"{carpeta / 'config'}:/config", "-v", f"{carpeta / 'media'}:/media/frigate",
                  "--tmpfs", "/tmp/cache:size=1g", "-e", "TZ=America/Argentina/Buenos_Aires"]
    for clave in variables(camaras):
        argumentos += ["-e", clave]  # el valor viaja en el entorno del proceso, no en la línea de comandos
    return [*argumentos, IMAGEN]


# 2026-12-10: recién arrancado, el detector de movimiento de Frigate empieza de cero y durante el primer minuto
# marca zonas enteras como movimiento (la foto de una alarma a los 40 s salió llena de recuadros rojos).
CALENTAMIENTO = 90.0  # s
_iniciado_en: float | None = None


def recien_iniciado(ahora: float | None = None) -> bool:
    """¿Frigate arrancó hace menos de ``CALENTAMIENTO`` segundos? (sus marcas de movimiento todavía no sirven)."""
    if _iniciado_en is None:
        return False
    return (time.monotonic() if ahora is None else ahora) - _iniciado_en < CALENTAMIENTO


def iniciar(camaras: list[dict], carpeta: Path = CARPETA) -> str:
    """Escribe la config y levanta (o recrea) el contenedor. Bloquea unos segundos."""
    import os

    if not camaras:
        return "No hay cámaras configuradas."
    escribir_config(camaras, carpeta)
    jarvis_docker.marcar_intencional(CONTENEDOR)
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
    global _iniciado_en
    _iniciado_en = time.monotonic()
    log.info("Frigate iniciado (%d cámaras).", len(camaras))
    return "Frigate iniciado."


def detener() -> None:
    jarvis_docker.marcar_intencional(CONTENEDOR)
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


def cuadro(camara_frigate: str, alto: int = 720, movimiento: bool = False) -> bytes:
    """La última imagen que analizó Frigate (video secundario, unas 5 por segundo). Con ``movimiento``, lo que se
    movió en rojo y los objetos que reconoció con su recuadro (la foto del aviso de una alarma de la cámara)."""
    marcas = "&motion=1&bbox=1" if movimiento else ""
    return _get(f"/{urllib.parse.quote(camara_frigate)}/latest.jpg?h={int(alto)}&quality=75{marcas}", 5)


def foto_hd(camara_frigate: str) -> bytes:
    """Un cuadro del video principal (2592×2304) por go2rtc; tarda un par de segundos."""
    url = f"http://127.0.0.1:{PUERTO_GO2RTC}/api/frame.jpeg?src={urllib.parse.quote(camara_frigate)}"
    with urllib.request.urlopen(url, timeout=15) as respuesta:  # noqa: S310 (127.0.0.1)
        return respuesta.read()


def vivo(camara_frigate: str, hd: bool = False):
    """El video en MJPEG (``multipart/x-mixed-replace``) para el celular: el secundario (640×720) o, con ``hd``,
    el principal reducido a 1080 de ancho. Devuelve algo que se lee hasta cerrarlo, como una respuesta HTTP."""
    sufijo = "_vivo_hd" if hd else "_vivo"
    url = f"http://127.0.0.1:{PUERTO_GO2RTC}/api/stream.mjpeg?src={urllib.parse.quote(camara_frigate)}{sufijo}"

    def abrir():
        return urllib.request.urlopen(url, timeout=15)  # noqa: S310 (127.0.0.1)

    # En alta no hace falta el puente: la app deja el video chico a la vista hasta que llega el grande.
    return VivoConPuente(abrir, None if hd else lambda: cuadro(camara_frigate))


PAUSA_PUENTE = 0.2  # Frigate analiza 5 cuadros por segundo: más seguido repetiría la misma imagen


class VivoConPuente:
    """El video en vivo con imagen desde el primer instante y a ritmo parejo (2026-12-23, pedidos del usuario:
    tardaba en conectar y andaba a saltos).

    La cámara manda un cuadro completo cada ~4 s y sin él no hay video, así que abrirlo lleva de 4 a 12 s. Mientras
    tanto se manda la última imagen que ya tiene Frigate (30 ms), unas 5 por segundo. Después el video sale con el
    ritmo de ``jarvis_cam_ritmo``, 2 s más tarde."""

    headers = {"Content-Type": "multipart/x-mixed-replace; boundary=frame"}

    def __init__(self, abrir, foto):
        self._abrir, self._foto = abrir, foto
        self._error = None
        self._cerrado = threading.Event()
        self._ritmo = jarvis_cam_ritmo.Ritmo()
        self._ultima, self._primera = b"", True
        threading.Thread(target=self._recibir, name="JarvisCamaraVivo", daemon=True).start()

    def _recibir(self) -> None:
        try:
            fuente = self._abrir()
            try:
                pendiente = bytearray()
                while not self._cerrado.is_set() and (trozo := fuente.read1(65536)):
                    pendiente += trozo
                    for imagen in jarvis_cam_ritmo.separar_jpeg(pendiente):
                        self._ritmo.poner(imagen)
            finally:
                fuente.close()
        except Exception as error:
            self._error = error
        finally:
            self._ritmo.terminar()

    def read(self, cuanto: int = 0) -> bytes:
        """La próxima imagen, cuando toca mostrarla (``cuanto`` no se usa). Vacío si el video terminó."""
        while self._foto is not None and not self._ritmo.listo():
            if not self._primera:
                self._cerrado.wait(PAUSA_PUENTE)
            self._primera = False
            try:
                foto = self._foto()
            except Exception:
                continue  # sin imagen todavía: se espera el video
            if foto and foto != self._ultima:
                self._ultima = foto
                return self._parte(foto)
        imagen = self._ritmo.sacar()
        if imagen is None:
            if self._error is not None:
                raise OSError(f"Se cortó el video: {self._error}")
            return b""
        return self._parte(imagen)

    @staticmethod
    def _parte(imagen: bytes) -> bytes:
        return b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n%s\r\n" % (len(imagen), imagen)

    def close(self) -> None:
        self._cerrado.set()  # el hilo que recibe cierra la conexión
        self._ritmo.terminar(descartar=True)


# Los clips de Frigate son el video principal tal cual (2304×2592, H.264 nivel 5.1): muchos celulares no
# los decodifican (2026-12-05: «no se reproducen bien y algunos dan error»). Se achican a 720 de ancho con el
# ffmpeg del contenedor y se guardan (``CARPETA_CLIPS``) para no repetirlo.
CARPETA_CLIPS = CARPETA / "clips-celular"
MAX_CLIPS = 40
_ID_EVENTO = re.compile(r"[A-Za-z0-9._-]{4,80}")


SIN_GRABACION = ("Esa detección no tiene video: Frigate no estaba grabando en ese momento "
                 "(por ejemplo, porque la cámara cortó la transmisión).")
_LOCKS_CLIPS: dict[str, threading.Lock] = {}
_LOCK_CLIPS = threading.Lock()


def clip_para_celular(evento_id: str, carpeta: Path | None = None) -> bytes:
    return ruta_clip_celular(evento_id, carpeta).read_bytes()


def ruta_clip_celular(evento_id: str, carpeta: Path | None = None) -> Path:
    """El clip achicado para el celular, preparado una vez y guardado (streaming 2026-12-07: el servidor del
    celular lo manda por partes, con ``Range``). Dos pedidos del mismo clip a la vez esperan al primero."""
    carpeta = carpeta or CARPETA_CLIPS
    if not _ID_EVENTO.fullmatch(evento_id):
        raise ValueError("Evento no válido.")
    destino = carpeta / f"{evento_id}.mp4"
    with _LOCK_CLIPS:
        candado = _LOCKS_CLIPS.setdefault(evento_id, threading.Lock())
    with candado:
        if destino.is_file() and destino.stat().st_size > 0:
            return destino
        datos = _transcodificar(evento_id)
        carpeta.mkdir(parents=True, exist_ok=True)
        temporal = destino.with_suffix(".part")
        temporal.write_bytes(datos)
        temporal.replace(destino)
    with _LOCK_CLIPS:
        _LOCKS_CLIPS.pop(evento_id, None)
    viejos = sorted(carpeta.glob("*.mp4"), key=lambda p: p.stat().st_mtime)
    for viejo in viejos[:-MAX_CLIPS]:
        viejo.unlink(missing_ok=True)
    return destino


def _transcodificar(evento_id: str) -> bytes:
    temporal = f"/tmp/jarvis-clip-{evento_id}"
    script = (
        f"set -e; FF=$(ls -d /usr/lib/ffmpeg/*/bin | tail -1); "
        f"codigo=$(curl -s -o {temporal}.in.mp4 -w '%{{http_code}}' "
        f"http://127.0.0.1:5000/api/events/{evento_id}/clip.mp4); "
        f"if [ \"$codigo\" != 200 ]; then rm -f {temporal}.in.mp4; echo \"HTTP $codigo\" >&2; exit 3; fi; "
        f"$FF/ffmpeg -y -v error -i {temporal}.in.mp4 -vf scale=720:-2 -c:v libx264 -preset veryfast "
        f"-profile:v main -pix_fmt yuv420p -crf 26 -c:a aac -b:a 64k -movflags +faststart {temporal}.mp4; "
        f"cat {temporal}.mp4; rm -f {temporal}.in.mp4 {temporal}.mp4"
    )
    docker = shutil.which("docker")
    if docker is None:
        raise FileNotFoundError("No encuentro Docker.")
    resultado = subprocess.run([docker, "exec", CONTENEDOR, "sh", "-c", script], capture_output=True,
                               timeout=120, creationflags=SIN_VENTANA, check=False)
    error = resultado.stderr.decode("utf-8", "replace").strip()[-200:]
    if resultado.returncode == 3 and ("HTTP 400" in error or "HTTP 404" in error):
        raise LookupError(SIN_GRABACION)
    if resultado.returncode != 0 or not resultado.stdout:
        raise RuntimeError(f"No pude preparar el clip: {error or 'sin salida'}")
    return resultado.stdout


def clip_evento(evento_id: str) -> bytes:
    """El clip MP4 del evento (unos segundos antes y después)."""
    return _get(f"/events/{urllib.parse.quote(evento_id, safe='')}/clip.mp4", 60)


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


# --- Horario de las descripciones (2026-12-10) -------------------------------------------------------------
# Pedido del usuario: el modelo de visión ocupa ~4 GB de la tarjeta y, con bonsai cargado, la llenaba (la RAM al
# 99 %, YouTube a los tirones). Fuera del horario las descripciones se pausan; Frigate sigue detectando, grabando
# y avisando. Se cambian en vivo por el websocket de Frigate (lo mismo que su página), sin reiniciarlo.
HORARIO_DESCRIPCIONES = ("00:00", "07:00")


def leer_hora(texto: str) -> tuple[int, int]:
    """«7:00» / «07:00» → (7, 0). ValueError con un mensaje para el usuario si no es una hora."""
    coincidencia = re.fullmatch(r"\s*(\d{1,2})[:.](\d{2})\s*", str(texto))
    if coincidencia is None or int(coincidencia.group(1)) > 23 or int(coincidencia.group(2)) > 59:
        raise ValueError(f"«{texto}» no es una hora: usá HH:MM, por ejemplo 00:00 o 07:30.")
    return int(coincidencia.group(1)), int(coincidencia.group(2))


def en_horario(ahora, desde: str, hasta: str) -> bool:
    """¿``ahora`` (datetime o time) cae entre ``desde`` y ``hasta``? Cruza la medianoche si ``desde`` es mayor
    (22:00 a 07:00). El mismo inicio y fin = todo el día."""
    inicio = 60 * leer_hora(desde)[0] + leer_hora(desde)[1]
    fin = 60 * leer_hora(hasta)[0] + leer_hora(hasta)[1]
    minuto = 60 * ahora.hour + ahora.minute
    if inicio == fin:
        return True
    return inicio <= minuto < fin if inicio < fin else (minuto >= inicio or minuto < fin)


def _trama_ws(datos: bytes, mascara: bytes) -> bytes:
    """Una trama de texto de websocket, enmascarada (obligatorio del lado del cliente)."""
    largo = len(datos)
    if largo < 126:
        cabecera = bytes([0x81, 0x80 | largo])
    elif largo < 65536:
        cabecera = bytes([0x81, 0x80 | 126]) + largo.to_bytes(2, "big")
    else:
        cabecera = bytes([0x81, 0x80 | 127]) + largo.to_bytes(8, "big")
    return cabecera + mascara + bytes(b ^ mascara[i % 4] for i, b in enumerate(datos))


def descripciones(activas: bool, camaras: list[str], *, conectar=None) -> None:
    """Prende o pausa las descripciones de esas cámaras (``<cámara>/object_descriptions/set`` por el websocket de
    Frigate). OSError si Frigate no contesta."""
    import base64
    import os
    import socket

    conectar = conectar or socket.create_connection
    with conectar(("127.0.0.1", PUERTO), timeout=5) as conexion:
        clave = base64.b64encode(os.urandom(16)).decode("ascii")
        conexion.sendall((f"GET /ws HTTP/1.1\r\nHost: 127.0.0.1:{PUERTO}\r\nUpgrade: websocket\r\n"
                          f"Connection: Upgrade\r\nSec-WebSocket-Key: {clave}\r\nSec-WebSocket-Version: 13\r\n\r\n")
                         .encode("ascii"))
        respuesta = b""
        while b"\r\n\r\n" not in respuesta:
            parte = conexion.recv(1024)
            if not parte:
                break
            respuesta += parte
        if b" 101 " not in respuesta.split(b"\r\n", 1)[0]:
            raise OSError(f"Frigate no aceptó el websocket: {respuesta[:60]!r}")
        for camara in camaras:
            mensaje = json.dumps({"topic": f"{camara}/object_descriptions/set", "payload": "ON" if activas else "OFF"})
            conexion.sendall(_trama_ws(mensaje.encode("utf-8"), os.urandom(4)))
        conexion.sendall(bytes([0x88, 0x80]) + os.urandom(4))  # cierre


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


# --- «¿Qué pasó ayer en el frente?» -------------------------------------------------------------------

PERIODOS = {
    "today": "hoy", "yesterday": "ayer", "last_night": "anoche", "this_morning": "esta mañana",
    "this_afternoon": "esta tarde", "tonight": "esta noche", "last_hours": "en las últimas horas",
}
# Una vez: «una persona»; varias: «personas 14 veces» (pueden ser la misma persona, que entra y sale).
ARTICULOS = {"persona": ("una persona", "personas"), "auto": ("un auto", "autos"), "perro": ("un perro", "perros"),
             "gato": ("un gato", "gatos")}
MAX_DETALLE = 8


def rango(periodo: str, ahora, horas: int = 1):
    """(desde, hasta) en datetime local para cada período."""
    import datetime as dt

    hoy = ahora.replace(hour=0, minute=0, second=0, microsecond=0)
    ayer = hoy - dt.timedelta(days=1)
    return {
        "today": (hoy, ahora),
        "yesterday": (ayer, hoy),
        "last_night": (ayer.replace(hour=20), hoy.replace(hour=7)),
        "this_morning": (hoy.replace(hour=6), min(ahora, hoy.replace(hour=12))),
        "this_afternoon": (hoy.replace(hour=12), min(ahora, hoy.replace(hour=20))),
        "tonight": (hoy.replace(hour=20), ahora),
        "last_hours": (ahora - dt.timedelta(hours=max(1, min(int(horas or 1), 72))), ahora),
    }[periodo]


def eventos_entre(desde: float, hasta: float, camaras: list[str] | None = None, limite: int = 300) -> list[dict]:
    consulta = {"after": f"{desde:.0f}", "before": f"{hasta:.0f}", "limit": str(limite), "include_thumbnails": "0"}
    if camaras:
        consulta["cameras"] = ",".join(camaras)
    datos = json.loads(_get("/events?" + urllib.parse.urlencode(consulta), timeout=10))
    return sorted(datos, key=lambda e: e.get("start_time") or 0)


def _descripcion_cruda(evento: dict) -> str:
    datos = evento.get("data") or {}
    return " ".join(str(datos.get("description") or evento.get("description") or "").split())


_ANIMAL_DICHO = re.compile(r"^[«\"'\s*]*(?P<animal>perro|gato)\s*[:.\-–]\s*", re.IGNORECASE)


def descripcion(evento: dict) -> str:
    """La descripción del modelo de visión, sin el «Perro:» / «Gato:» con que empieza la de los animales."""
    texto = _descripcion_cruda(evento)
    dicho = _ANIMAL_DICHO.match(texto)
    if dicho is None:
        return texto
    resto = texto[dicho.end():]
    return resto[:1].upper() + resto[1:]


def etiqueta(evento: dict) -> str | None:
    """«persona», «auto», «perro» o «gato»: la del detector, salvo en los animales, donde manda lo que vio el
    modelo de visión («Perro: Firulais está…» con el detector diciendo gato)."""
    propia = ETIQUETAS.get(evento.get("label", ""))
    if propia in ANIMALES:
        dicho = _ANIMAL_DICHO.match(_descripcion_cruda(evento))
        if dicho is not None:
            return dicho.group("animal").casefold()
    return propia


def es_falsa_alarma(evento: dict) -> bool:
    """El modelo de visión no vio lo que marcó el detector («Falsa alarma: no se ve ninguna persona.»)."""
    return descripcion(evento).lstrip("«\"' ").lower().startswith(FALSA_ALARMA.lower())


def utiles(eventos: list[dict]) -> list[dict]:
    """Los eventos que valen para el usuario: etiqueta conocida, sin falsos positivos ni falsas alarmas."""
    return [e for e in eventos if e.get("label") in ETIQUETAS and not e.get("false_positive")
            and not es_falsa_alarma(e)]


def resumir(eventos: list[dict], nombres: dict[str, str], periodo_texto: str) -> str:
    """Texto para el usuario: primero una oración con lo principal (Jarvis la dice en voz alta), después
    el detalle con hora y la descripción de cada evento. ``nombres``: cámara de Frigate → «la cámara del frente»."""
    import datetime as dt

    descartadas = sum(1 for e in eventos if e.get("label") in ETIQUETAS and es_falsa_alarma(e))
    nota = (f" (descarté {descartadas} falsa{'s' if descartadas != 1 else ''} alarma{'s' if descartadas != 1 else ''}: "
            "la detección no mostraba a nadie)") if descartadas else ""
    utiles_ = utiles(eventos)
    if not utiles_:
        donde = " y ".join(sorted(set(nombres.values()))) or "las cámaras"
        return f"No hubo detecciones {periodo_texto} en {donde}{nota}."
    partes = []
    for camara in sorted({e["camera"] for e in utiles_}):
        de_esta = [e for e in utiles_ if e["camera"] == camara]
        conteo = []
        for nombre_etiqueta in ETIQUETAS.values():
            n = sum(1 for e in de_esta if etiqueta(e) == nombre_etiqueta)
            if n:
                singular, plural = ARTICULOS[nombre_etiqueta]
                conteo.append(singular if n == 1 else f"{plural} {n} veces")
        hora = lambda e: dt.datetime.fromtimestamp(e["start_time"]).strftime("%H:%M")  # noqa: E731
        rango_horas = (f" (a las {hora(de_esta[0])})" if len(de_esta) == 1
                       else f" (entre las {hora(de_esta[0])} y las {hora(de_esta[-1])})")
        partes.append(f"en {nombres.get(camara, camara)} detecté {' y '.join(conteo)}{rango_horas}")
    texto = f"{periodo_texto[:1].upper()}{periodo_texto[1:]}, " + "; ".join(partes) + nota + "."
    detalle = []
    for evento in utiles_[-MAX_DETALLE:]:
        momento = dt.datetime.fromtimestamp(evento["start_time"]).strftime("%H:%M")
        que = descripcion(evento) or (etiqueta(evento) or "algo").capitalize() + " (sin descripción todavía)."
        detalle.append(f"- {momento}, {nombres.get(evento['camera'], evento['camera'])}: {que}")
    if len(utiles_) > MAX_DETALLE:
        detalle.insert(0, f"Las últimas {MAX_DETALLE}:")
    return texto + "\n\n" + "\n".join(detalle)
