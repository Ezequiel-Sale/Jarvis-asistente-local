"""SENTINEL (2026-12-03): las cámaras de seguridad dentro de Jarvis.

Sin Tkinter. Lee las cámaras de ``camaras.json`` (junto a Jarvis; en el primer uso se copia de la app de
escritorio ``security-camera/config_cameras.json``) y sus contraseñas del Administrador de credenciales de
Windows, donde las guardó esa app (``keyring``, servicio ``SecurityCamViewer``): nunca se escriben en
disco ni en el repositorio. ``Central`` arma por cámara el video (``CaptureWorker``), el audio, la voz
(una sola cámara a la vez), el PTZ, la luz y la sirena; la vista solo lee su estado.
"""

from __future__ import annotations

import ctypes
import datetime as dt
import json
import logging
import os
import re
import threading
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import jarvis_core

log = logging.getLogger(__name__)

SERVICIO_CLAVES = "SecurityCamViewer"
ORIGENES = (
    Path.home() / "Documents" / "PROYECTOS" / "security-camera" / "dist" / "SecurityCamViewer" / "config_cameras.json",
    Path.home() / "Documents" / "PROYECTOS" / "security-camera" / "config_cameras.json",
)
CAMPOS = ("label", "ip", "user", "url")
# Otros nombres de cada cámara («mostrame la cámara del frente» = la 77), sin tildes.
ALIAS = {"frente": "77", "salon": "91"}
LUGARES = {"77": "del frente", "91": "del salón"}  # para los avisos: «la cámara del frente»


def como_se_llama(camara: dict) -> str:
    """«la cámara del frente» o, si no tiene lugar, «la cámara GEOTEK 77»."""
    for numero, lugar in LUGARES.items():
        if numero in camara.get("nombre", ""):
            return f"la cámara {lugar}"
    return f"la cámara {camara.get('nombre', '')}".strip()


def ruta_config() -> Path:
    return Path(jarvis_core.APP_DIR) / "camaras.json"


# --- Contraseñas (Administrador de credenciales, como ``keyring``) --------------------------------------

def leer_clave(usuario: str, ip: str) -> str | None:
    """La contraseña que guardó la app de escritorio: ``keyring`` usa el destino «servicio» si es la única
    cuenta y «cuenta@servicio» para las demás."""
    if os.name != "nt":
        return None
    cuenta = f"{usuario}@{ip}"
    for destino in (f"{cuenta}@{SERVICIO_CLAVES}", SERVICIO_CLAVES):
        leida = _cred_read(destino)
        if leida is not None and leida[0] == cuenta:
            return leida[1]
    return None


def _cred_read(destino: str) -> tuple[str, str] | None:
    from ctypes import wintypes

    class CREDENTIALW(ctypes.Structure):
        _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
                    ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME),
                    ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                    ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
                    ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
                    ("UserName", wintypes.LPWSTR)]

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    advapi.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                 ctypes.POINTER(ctypes.POINTER(CREDENTIALW))]
    advapi.CredReadW.restype = wintypes.BOOL
    advapi.CredFree.argtypes = [ctypes.c_void_p]
    puntero = ctypes.POINTER(CREDENTIALW)()
    if not advapi.CredReadW(destino, 1, 0, ctypes.byref(puntero)):  # CRED_TYPE_GENERIC
        return None
    try:
        cred = puntero.contents
        blob = ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize)
        return cred.UserName or "", blob.decode("utf-16-le")
    finally:
        advapi.CredFree(puntero)


# --- Configuración ------------------------------------------------------------------------------------

def _limpia(camara: dict) -> dict:
    import jarvis_cam_video

    datos = {clave: str(camara.get(clave, "")) for clave in CAMPOS}
    datos["url"] = jarvis_cam_video._strip_url_credentials(datos["url"])
    return datos


def importar_de_la_app() -> list[dict]:
    """Las cámaras de la app de escritorio (sin contraseñas), para el primer uso."""
    for origen in ORIGENES:
        try:
            datos = json.loads(origen.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        camaras = [_limpia(c) for c in datos.get("cameras", []) if c.get("ip")]
        if camaras:
            log.info("Cámaras importadas de la app de escritorio (%d).", len(camaras))
            return camaras
    return []


def cargar(ruta: Path | None = None, *, claves=leer_clave) -> list[dict]:
    """Las cámaras con su contraseña y la URL con credenciales (solo en memoria)."""
    import jarvis_cam_video

    ruta = ruta or ruta_config()
    try:
        camaras = [_limpia(c) for c in json.loads(ruta.read_text(encoding="utf-8")).get("camaras", [])]
    except FileNotFoundError:
        camaras = importar_de_la_app()
        if camaras:
            guardar(camaras, ruta)
    except (OSError, ValueError):
        log.exception("No se pudo leer %s.", ruta)
        camaras = []
    for camara in camaras:
        clave = claves(camara["user"], camara["ip"]) or ""
        camara["pass"] = clave
        camara["url"] = jarvis_cam_video._with_url_credentials(camara["url"], camara["user"], clave)
        camara["nombre"] = nombre_corto(camara["label"])
    return camaras


def guardar(camaras: list[dict], ruta: Path | None = None) -> None:
    ruta = ruta or ruta_config()
    temporal = ruta.with_suffix(".tmp")
    temporal.write_text(json.dumps({"camaras": [_limpia(c) for c in camaras]}, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    temporal.replace(ruta)


def nombre_corto(etiqueta: str) -> str:
    """«GEOTEK 77 - Lente 1» → «GEOTEK 77» (las dos lentes van en el mismo video)."""
    return re.sub(r"\s*[-–·]\s*lente\s*\d+\s*$", "", etiqueta, flags=re.I).strip() or etiqueta


def _normal(texto: str) -> str:
    texto = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in texto if unicodedata.category(c) != "Mn")


def buscar(camaras: list[dict], texto: str | None) -> list[dict]:
    """Las cámaras que nombra ``texto`` («la 91», «geotek 77», «la del frente», «la primera»); todas si no
    nombra ninguna."""
    if not texto:
        return list(camaras)
    t = _normal(texto)
    for alias, numero in ALIAS.items():
        t = re.sub(rf"\b{alias}\b", numero, t)
    ordinales = {"primera": 0, "uno": 0, "1": 0, "segunda": 1, "dos": 1, "2": 1, "tercera": 2, "3": 2}
    encontradas = [c for c in camaras if _normal(c["nombre"]) in t or _normal(c["label"]) in t]
    if not encontradas:
        numeros = set(re.findall(r"\d+", t))
        encontradas = [c for c in camaras if numeros & set(re.findall(r"\d+", c["nombre"]))]
    if not encontradas:
        for palabra, indice in ordinales.items():
            if re.search(rf"\b{palabra}\b", t) and indice < len(camaras):
                return [camaras[indice]]
    return encontradas


def carpeta_fotos() -> Path:
    carpeta = Path.home() / "Pictures" / "Jarvis" / "Cámaras"
    carpeta.mkdir(parents=True, exist_ok=True)
    return carpeta


def carpeta_videos() -> Path:
    carpeta = Path.home() / "Videos" / "Jarvis" / "Cámaras"
    carpeta.mkdir(parents=True, exist_ok=True)
    return carpeta


def nombre_archivo(camara: dict, cuando: dt.datetime, extension: str) -> str:
    limpio = re.sub(r'[<>:"/\\|?*]+', "", camara["nombre"]).strip() or "camara"
    return f"{limpio} {cuando:%Y-%m-%d %H.%M.%S}.{extension}"


# --- Central: todo lo de cada cámara ----------------------------------------------------------------------

@dataclass
class EstadoCamara:
    camara: dict
    escuchando: bool = False
    audio: str = ""
    voz: str = ""
    hablando: bool = False
    conectando_voz: bool = False
    ptz: str = ""
    luz: bool = False
    luz_ocupada: bool = False
    aviso: str = ""
    presets: list = field(default_factory=list)
    lente: str = "both"


class Central:
    """Video, audio, voz, PTZ, luz y sirena de todas las cámaras. Thread-safe para lo que se usa."""

    def __init__(self, camaras: list[dict]) -> None:
        self.camaras = camaras
        self.estados = {c["ip"]: EstadoCamara(c) for c in camaras}
        self._videos: dict[str, object] = {}
        self._audios: dict[str, object] = {}
        self._ptz: dict[str, object] = {}
        self._luces: dict[str, object] = {}
        self._voz = None  # (ip, sesión): una sola cámara transmite a la vez (voz o sirena)
        self._lock = threading.Lock()
        # De dónde se lee el video y el audio: la cámara, o el retransmisor de Frigate si está andando (la
        # cámara acepta pocas conexiones). Lo pone la app.
        self.url_de: Callable[[dict], str] = lambda camara: camara["url"]

    def estado(self, camara: dict) -> EstadoCamara:
        return self.estados[camara["ip"]]

    # Video
    def video(self, camara: dict, calidad: str = "sub"):
        import jarvis_cam_video

        ip = camara["ip"]
        url = self.url_de(camara)
        worker = self._videos.get(ip)
        if worker is not None and getattr(worker, "jarvis_url", url) != url:
            worker.stop()  # Frigate arrancó o se cayó: se vuelve a abrir desde el otro lado
            worker = None
        if worker is None or worker.phase == jarvis_cam_video.StreamPhase.STOPPED:
            worker = jarvis_cam_video.CaptureWorker(url, camara["nombre"], prefer=calidad)
            worker.jarvis_url = url
            worker.lens = self.estado(camara).lente
            if f":{jarvis_cam_video.RESTREAM_PORT}/" in url:  # por Frigate: su última imagen, mientras abre el video
                import jarvis_frigate

                worker.still = lambda nombre=jarvis_frigate.nombre_frigate(camara): jarvis_frigate.cuadro(nombre)
            self._videos[ip] = worker
            worker.start()
        else:
            worker.set_quality(calidad)
        return worker

    def detener_video(self, camara: dict | None = None) -> None:
        for ip, worker in list(self._videos.items()):
            if camara is None or camara["ip"] == ip:
                worker.stop()
                del self._videos[ip]

    def cambiar_lente(self, camara: dict) -> str:
        orden = ("both", "side", "top", "bottom")
        estado = self.estado(camara)
        estado.lente = orden[(orden.index(estado.lente) + 1) % len(orden)]
        worker = self._videos.get(camara["ip"])
        if worker is not None:
            worker.lens = estado.lente
        return estado.lente

    # Audio de la cámara
    def escuchar(self, camara: dict, activar: bool | None = None) -> bool:
        import jarvis_cam_audio

        estado = self.estado(camara)
        activar = not estado.escuchando if activar is None else activar
        reproductor = self._audios.get(camara["ip"])
        if activar:
            if self._voz is not None:
                estado.audio = "Mientras se habla por una cámara no se escucha (evita el eco)."
                return False
            for otra in self.camaras:  # se escucha una sola
                if otra["ip"] != camara["ip"]:
                    self.escuchar(otra, False)
            if reproductor is None:
                reproductor = jarvis_cam_audio.CameraAudioPlayer(
                    self.url_de(camara), lambda texto, e=estado: setattr(e, "audio", texto))
                self._audios[camara["ip"]] = reproductor
            reproductor.start()
        elif reproductor is not None:
            reproductor.stop()
            estado.audio = ""
        estado.escuchando = activar
        return activar

    # Voz: hablar por la cámara (o la sirena)
    def hablar(self, camara: dict, activar: bool | None = None) -> str:
        import jarvis_cam_dvrip

        estado = self.estado(camara)
        with self._lock:
            actual = self._voz
            if activar is None:
                activar = actual is None or actual[0] != camara["ip"]
            if not activar:
                if actual is not None and actual[0] == camara["ip"]:
                    actual[1].stop()
                return "Dejé de transmitir."
            if actual is not None:
                return "Ya hay una cámara transmitiendo: cortala primero."
            dispositivos = jarvis_cam_dvrip.list_input_devices()
            mic = next((d for d in dispositivos if d.get("preferred")), dispositivos[0] if dispositivos else None)
            if mic is None:
                return "No encontré un micrófono."
            sesion = jarvis_cam_dvrip.CameraTalkSession(
                camara["ip"], camara["user"], camara["pass"], lambda t, c=camara: self._estado_voz(c, t),
                input_device=mic["index"], input_sample_rate=mic["sample_rate"], input_device_name=mic["name"])
            self._voz = (camara["ip"], sesion)
            estado.conectando_voz = True
        for otra in self.camaras:  # sin eco
            self.escuchar(otra, False)
        sesion.start()
        return "Conectando el micrófono con la cámara…"

    def sirena(self, camara: dict, segundos: int = 10) -> str:
        import jarvis_cam_controles

        with self._lock:
            if self._voz is not None:
                return "Ya hay una cámara transmitiendo: cortala primero."
            sesion = jarvis_cam_controles.CameraSirenSession(
                camara["ip"], camara["user"], camara["pass"], lambda t, c=camara: self._estado_voz(c, t),
                seconds=segundos)
            self._voz = (camara["ip"], sesion)
            self.estado(camara).conectando_voz = True
        for otra in self.camaras:
            self.escuchar(otra, False)
        sesion.start()
        return f"Sirena de {segundos} s en {camara['nombre']}."

    def transmitiendo(self) -> str | None:
        return self._voz[0] if self._voz else None

    def _estado_voz(self, camara: dict, texto: str) -> None:
        estado = self.estado(camara)
        with self._lock:
            estado.voz = texto
            estado.conectando_voz = texto.startswith("Conectando")
            estado.hablando = texto.startswith("Transmitiendo")
            if not estado.conectando_voz and not estado.hablando:
                if self._voz is not None and self._voz[0] == camara["ip"]:
                    self._voz = None
                if texto.endswith("detenida.") or texto.endswith("detenida"):
                    estado.voz = ""

    # PTZ
    def ptz(self, camara: dict):
        import jarvis_cam_ptz

        controlador = self._ptz.get(camara["ip"])
        if controlador is None:
            estado = self.estado(camara)
            controlador = jarvis_cam_ptz.ControladorPtz(camara, lambda t, e=estado: setattr(e, "ptz", t))
            self._ptz[camara["ip"]] = controlador
        return controlador

    def presets(self, camara: dict) -> list[tuple[str, str]]:
        import jarvis_cam_ptz

        lista = jarvis_cam_ptz.PtzPresetClient(camara).list()
        self.estado(camara).presets = lista
        return lista

    def ir_a_preset(self, camara: dict, token: str) -> None:
        import jarvis_cam_ptz

        jarvis_cam_ptz.PtzPresetClient(camara).goto(token)

    def guardar_preset(self, camara: dict, nombre: str) -> list[tuple[str, str]]:
        """Guarda donde mira ahora la cámara como ``nombre`` y devuelve la lista nueva."""
        import jarvis_cam_ptz

        jarvis_cam_ptz.PtzPresetClient(camara).save(nombre)
        return self.presets(camara)

    # Luz blanca
    def luz(self, camara: dict, prender: bool | None = None) -> bool:
        """Prende o apaga la luz (al apagar vuelve al modo que tenía). Bloquea: llamar desde un hilo."""
        import jarvis_cam_archivos
        import jarvis_cam_controles as c

        estado = self.estado(camara)
        estado.luz_ocupada = True
        try:
            with jarvis_cam_archivos.DvripClient(camara["ip"], camara["user"], camara["pass"]) as cliente:
                config = cliente.get_config(c.LIGHT_CONFIG)
                modo = config.get("WorkMode")
                prendida = modo == c.LIGHT_ON_MODE
                prender = not prendida if prender is None else prender
                anterior = self._luces.get(camara["ip"], c.DEFAULT_LIGHT_MODE)
                if not prendida and modo:
                    self._luces[camara["ip"]] = anterior = modo
                if prender != prendida:
                    config["WorkMode"] = c.LIGHT_ON_MODE if prender else anterior
                    cliente.set_config(c.LIGHT_CONFIG, config)
            estado.luz = prender
            return prender
        finally:
            estado.luz_ocupada = False

    def leer_luz(self, camara: dict) -> bool:
        import jarvis_cam_archivos
        import jarvis_cam_controles as c

        with jarvis_cam_archivos.DvripClient(camara["ip"], camara["user"], camara["pass"]) as cliente:
            modo = cliente.get_config(c.LIGHT_CONFIG).get("WorkMode")
        if modo and modo != c.LIGHT_ON_MODE:
            self._luces[camara["ip"]] = modo
        self.estado(camara).luz = modo == c.LIGHT_ON_MODE
        return self.estado(camara).luz

    # Foto
    def foto(self, camara: dict) -> Path:
        """Foto del momento (las dos lentes) en Imágenes\\Jarvis\\Cámaras. Bloquea."""
        import jarvis_cam_archivos

        with jarvis_cam_archivos.DvripClient(camara["ip"], camara["user"], camara["pass"]) as cliente:
            jpeg = cliente.snapshot()
        ruta = carpeta_fotos() / nombre_archivo(camara, dt.datetime.now(), "jpg")
        ruta.write_bytes(jpeg)
        return ruta

    def cerrar(self) -> None:
        self.detener_video()
        for reproductor in self._audios.values():
            reproductor.stop()
        for controlador in self._ptz.values():
            controlador.cerrar()
        voz = self._voz
        if voz is not None:
            voz[1].stop()


# --- Órdenes directas («mostrame las cámaras», «prendé la luz de la cámara 91») -------------------------

_CUAL = r"(?:\s+(?:de\s+|del\s+|en\s+)?(?:la\s+|las\s+|el\s+)?(?P<cual>.+?))?"
_CAMARA = r"(?:la\s+|las\s+)?(?:camaras?|camara\s+de\s+seguridad|camaras\s+de\s+seguridad)"
_MOSTRAR = re.compile(
    r"^(?:muestrame|muestra|abre|abreme|ver|quiero\s+ver|pon|ponme|pasame|ensename|que\s+se\s+ve\s+en)\s+"
    + _CAMARA + _CUAL + r"$")
# «Mostrame la cama del frente» (2026-12-04, fue a la IA): Whisper corta «cámara» en «cama». Solo con
# el verbo de mostrar y diciendo cuál («del frente», «de la entrada»), para no confundirla con una cama.
_MOSTRAR_CAMA = re.compile(
    r"^(?:muestrame|muestra|ver|quiero\s+ver|pasame|ensename)\s+la\s+cama\s+(?:del|de\s+la|de)\s+(?P<cual>.+)$")
_LUZ = re.compile(
    r"^(?P<acc>prende|prendeme|enciende|encende|apaga|apagame)\s+(?:la\s+)?luz\s+(?:de\s+|en\s+)" + _CAMARA
    + _CUAL + r"(?:\s+(?:por|durante)\s+(?P<min>\d+|un|una|dos|tres|cinco|diez|veinte|treinta)\s+"
    r"(?P<unidad>minutos?|segundos?))?$")
_MINUTOS = {"un": 1, "una": 1, "dos": 2, "tres": 3, "cinco": 5, "diez": 10, "veinte": 20, "treinta": 30}
_FOTO = re.compile(
    r"^(?:saca|sacale|sacame|toma|tomale|haceme|hace|hazme)\s+(?:una\s+)?(?:foto|captura)\s+(?:a\s+|de\s+|en\s+)"
    + _CAMARA + _CUAL + r"$")
_SIRENA = re.compile(
    r"^(?:activa|hace\s+sonar|haz\s+sonar|toca|prende|enciende|pon|suena)\s+(?:la\s+)?sirena\s+(?:de\s+|en\s+)"
    + _CAMARA + _CUAL + r"$")


# «Pausá los avisos de las cámaras» / «activá las alertas de las cámaras» (2026-12-05).
_AVISOS = re.compile(
    r"^(?P<acc>pausa|pausame|desactiva|apaga|silencia|quita|saca|activa|prende|enciende|reanuda|pone|pon|"
    r"vuelve\s+a\s+activar|volve\s+a\s+activar)\s+(?:los\s+|las\s+)?(?:avisos|alertas|notificaciones)\s+(?:de\s+|en\s+)?"
    r"(?:las\s+|la\s+)?(?:camaras?|camaras\s+de\s+seguridad)$")


# «¿Qué pasó ayer en el frente?», «¿hubo alguien anoche?», «¿quién pasó por el salón hoy?» (2026-12-05).
_PERIODOS = (
    (r"\bhoy\b", "today"), (r"\bayer\b", "yesterday"), (r"\banoche\b", "last_night"),
    (r"\besta\s+manana\b", "this_morning"), (r"\besta\s+tarde\b", "this_afternoon"),
    (r"\besta\s+noche\b", "tonight"), (r"\ben\s+la\s+ultima\s+hora\b", "last_hours"),
    (r"\ben\s+las\s+ultimas\s+(?P<horas>\d+|dos|tres|cuatro|cinco|seis|doce)\s+horas\b", "last_hours"),
)
_HORAS = {"dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "doce": 12}
_QUE_PASO = re.compile(
    r"^(?:jarvis\s+)?(?:que\s+(?:paso|hubo|se\s+vio|detectaron|detectaste|detecto|vieron)|quien\s+(?:paso|vino|anduvo|estuvo)"
    r"|(?:hubo|paso|vino|anduvo)\s+(?:alguien|gente|alguna\s+persona))"
    r"(?:\s+(?:en|por|frente\s+a))?(?:\s+(?:la|las|el|los))?(?:\s+camaras?(?:\s+de\s+seguridad)?)?"
    r"(?:\s+(?:del|de\s+la|de|el|la))?(?:\s+(?P<cual>[a-z0-9]+))?$")


def detectar_que_paso(consulta: str) -> tuple[str, dict] | None:
    """Ya normalizada. ``camera_events`` con el período y, si la nombra, la cámara."""
    periodo, horas = None, None
    for patron, clave in _PERIODOS:
        m = re.search(patron, consulta)
        if m:
            periodo = clave
            if m.groupdict().get("horas"):
                valor = m.group("horas")
                horas = int(valor) if valor.isdigit() else _HORAS[valor]
            consulta = " ".join((consulta[:m.start()] + " " + consulta[m.end():]).split())
            break
    m = _QUE_PASO.fullmatch(consulta)
    if m is None:
        return None
    cual = m.group("cual")
    por_alguien = re.match(r"^(?:jarvis\s+)?(?:quien|hubo|paso|vino|anduvo)\b", consulta) is not None
    # «¿Qué pasó?» o «¿qué pasó ayer?» a secas es una pregunta cualquiera: hace falta nombrar una cámara.
    if not por_alguien and not cual and "camara" not in consulta:
        return None
    if por_alguien and periodo is None and not cual and "camara" not in consulta:
        return None
    args: dict = {"period": periodo or "today"}
    if horas:
        args["hours"] = horas
    if cual and cual not in ("casa", "afuera", "todas", "camaras", "camara", "seguridad"):
        args["camera"] = cual
    return "camera_events", args


# «Mostrame las detecciones de la cámara del frente» (2026-12-07, fue a la IA: 10 s de LLM para camera_events).
_DETECCIONES = re.compile(
    r"^(?:jarvis\s+)?(?:muestrame|muestra|ensename|pasame|dime|leeme|abre|abreme|quiero\s+ver|ver)\s+"
    r"(?:las\s+|los\s+)?(?:ultimas\s+|ultimos\s+)?(?:detecciones|eventos)\s+(?:de\s+|en\s+)" + _CAMARA + _CUAL + r"$")


def detectar_detecciones(consulta: str) -> tuple[str, dict] | None:
    """Ya normalizada. ``camera_events`` al pedir ver las detecciones o eventos de una cámara."""
    periodo, horas = None, None
    for patron, clave in _PERIODOS:
        m = re.search(r"(?:\bde\s+)?" + patron, consulta)
        if m:
            periodo = clave
            if m.groupdict().get("horas"):
                valor = m.group("horas")
                horas = int(valor) if valor.isdigit() else _HORAS[valor]
            consulta = " ".join((consulta[:m.start()] + " " + consulta[m.end():]).split())
            break
    m = _DETECCIONES.fullmatch(consulta)
    if m is None:
        return None
    args: dict = {"period": periodo or "today"}
    if horas:
        args["hours"] = horas
    cual = (m.group("cual") or "").strip()
    if cual and cual not in ("casa", "afuera", "todas", "camaras", "camara", "seguridad", "de seguridad"):
        args["camera"] = cual
    return "camera_events", args


def _cual(m: re.Match) -> dict:
    cual = (m.group("cual") or "").strip()
    return {"camera": cual} if cual and cual not in ("seguridad", "de seguridad", "todas") else {}


def detectar(texto: str) -> tuple[str, dict] | None:
    from jarvis_commands import _normalizar_consulta

    consulta = _normalizar_consulta(texto)
    if (m := _MOSTRAR.fullmatch(consulta) or _MOSTRAR_CAMA.fullmatch(consulta)) is not None:
        return "show_cameras", _cual(m)
    if (m := _LUZ.fullmatch(consulta)) is not None:
        args = {"on": not m.group("acc").startswith("apaga"), **_cual(m)}
        if m.group("min") and args["on"]:
            cantidad = int(m.group("min")) if m.group("min").isdigit() else _MINUTOS[m.group("min")]
            args["seconds" if m.group("unidad").startswith("segundo") else "minutes"] = cantidad
        return "camera_light", args
    if (m := _FOTO.fullmatch(consulta)) is not None:
        return "camera_snapshot", _cual(m)
    if (m := _SIRENA.fullmatch(consulta)) is not None:
        return "camera_siren", _cual(m)
    if (orden := detectar_detecciones(consulta)) is not None:
        return orden
    if any(consulta.startswith(p) for p in ("que ", "quien ", "hubo ", "paso ", "vino ", "anduvo ", "jarvis que")):
        orden = detectar_que_paso(consulta)
        if orden is not None:
            return orden
    if (m := _AVISOS.fullmatch(consulta)) is not None:
        apagar = m.group("acc") in ("pausa", "pausame", "desactiva", "apaga", "silencia", "quita", "saca")
        return "camera_alerts", {"enabled": not apagar}
    return None
