"""NEXUS, Docker (2026-12-06, pedido del usuario): ver, iniciar, detener y reiniciar los contenedores desde
Jarvis (voz, sección Sistema y la pestaña Equipo del celular).

Usa la CLI ``docker`` (Docker Desktop). Solo actúa sobre contenedores que existen (``listar``): el nombre
nunca llega a la línea de comandos sin validarlo. Los de Jarvis tienen un nombre claro (``NOMBRES``) y las
frases aceptan alias («Frigate», «la voz», «Grafana»).
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import threading
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass

log = logging.getLogger(__name__)

SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ACCIONES = ("start", "stop", "restart")
NOMBRES = {
    "jarvis-stt": "Voz a texto (Whisper)",
    "jarvis-tts": "Texto a voz (Piper)",
    "jarvis-frigate": "Cámaras (Frigate)",
    "jarvis-llm": "IA en Docker (Ollama, sin usar)",
    "jarvis-prom": "Métricas (Prometheus)",
    "jarvis-graf": "Gráficos (Grafana)",
}
# Cómo se los nombra hablando (sin tildes) → contenedor.
ALIAS = {
    "frigate": "jarvis-frigate", "camaras": "jarvis-frigate", "las camaras": "jarvis-frigate",
    "voz a texto": "jarvis-stt", "whisper": "jarvis-stt", "stt": "jarvis-stt", "la transcripcion": "jarvis-stt",
    "texto a voz": "jarvis-tts", "piper": "jarvis-tts", "tts": "jarvis-tts", "la voz de jarvis": "jarvis-tts",
    "voz de jarvis": "jarvis-tts",
    "grafana": "jarvis-graf", "prometheus": "jarvis-prom", "postgres": "vortex-postgres",
}
_ESTADOS = {"running": "andando", "exited": "detenido", "paused": "en pausa", "restarting": "reiniciándose",
            "created": "creado", "dead": "caído"}


@dataclass(frozen=True)
class Contenedor:
    nombre: str
    imagen: str
    estado: str  # running, exited, paused…
    salud: str  # healthy, unhealthy, starting o ""
    detalle: str  # «Up 2 hours», «Exited (0) 3 days ago»

    def __post_init__(self) -> None:
        # Docker sigue mostrando la última salud de un contenedor detenido o en pausa: avisaba en cada arranque que uno
        # apagado hacía dos días «anda con problemas», y lo mismo con Frigate en pausa por un juego (2026-12-20).
        if self.estado != "running" and self.salud:
            object.__setattr__(self, "salud", "")

    @property
    def titulo(self) -> str:
        return NOMBRES.get(self.nombre, self.nombre)

    @property
    def andando(self) -> bool:
        return self.estado == "running"

    @property
    def estado_texto(self) -> str:
        texto = _ESTADOS.get(self.estado, self.estado)
        if self.salud == "unhealthy":
            texto += " (con problemas)"
        return texto

    def para_celular(self) -> dict:
        return {"name": self.nombre, "title": self.titulo, "state": self.estado, "stateText": self.estado_texto,
                "health": self.salud, "detail": self.detalle}


def _docker(*argumentos: str, timeout: float = 60) -> subprocess.CompletedProcess:
    docker = shutil.which("docker")
    if docker is None:
        raise FileNotFoundError("No encuentro Docker: ¿está instalado Docker Desktop?")
    return subprocess.run([docker, *argumentos], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, creationflags=SIN_VENTANA, check=False)


def leer_lista(salida: str) -> list[Contenedor]:
    """La salida de ``docker ps -a --format '{{json .}}'``: los de Jarvis primero, después por nombre."""
    contenedores = []
    for linea in salida.splitlines():
        try:
            datos = json.loads(linea)
        except ValueError:
            continue
        salud = str(datos.get("HealthStatus") or "")
        contenedores.append(Contenedor(str(datos.get("Names", "")), str(datos.get("Image", "")),
                                       str(datos.get("State", "")), "" if salud == "none" else salud,
                                       str(datos.get("Status", ""))))
    return sorted(contenedores, key=lambda c: (c.nombre not in NOMBRES, c.nombre))


def listar() -> list[Contenedor]:
    resultado = _docker("ps", "-a", "--format", "{{json .}}", timeout=30)
    if resultado.returncode != 0:
        raise RuntimeError(_error_docker(resultado))
    return leer_lista(resultado.stdout)


def _error_docker(resultado: subprocess.CompletedProcess) -> str:
    texto = (resultado.stderr or resultado.stdout or "").strip()
    if "daemon" in texto.lower() or "pipe" in texto.lower():
        return "Docker Desktop no está abierto."
    return texto[:200] or "Docker no respondió."


def _normal(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", (texto or "").casefold())
    return " ".join("".join(c for c in texto if not unicodedata.combining(c)).split())


def resolver(nombre: str, contenedores: list[Contenedor]) -> Contenedor:
    """El contenedor que nombra el usuario («frigate», «jarvis-stt», «la voz a texto»)."""
    buscado = _normal(nombre).removeprefix("el ").removeprefix("la ").strip()
    por_nombre = {c.nombre: c for c in contenedores}
    candidato = ALIAS.get(buscado) or ALIAS.get(_normal(nombre)) or buscado
    if candidato in por_nombre:
        return por_nombre[candidato]
    parecidos = [c for c in contenedores if buscado and (buscado in c.nombre or buscado in _normal(c.titulo))]
    if len(parecidos) == 1:
        return parecidos[0]
    nombres = ", ".join(c.nombre for c in contenedores) or "ninguno"
    raise LookupError(f"No encontré el contenedor «{nombre}». Hay: {nombres}.")


def accion(nombre: str, que: str) -> str:
    """``que``: start, stop o restart. Devuelve el texto para el usuario."""
    if que not in ACCIONES:
        raise ValueError("La acción debe ser start, stop o restart.")
    contenedor = resolver(nombre, listar())
    if que == "start" and contenedor.andando:
        return f"{contenedor.titulo} ya está andando."
    if que == "stop" and not contenedor.andando and contenedor.estado != "paused":
        return f"{contenedor.titulo} ya estaba detenido."
    argumentos = {"start": ("start",), "stop": ("stop", "-t", "20"), "restart": ("restart", "-t", "20")}[que]
    if contenedor.estado == "paused" and que in ("start", "restart"):
        argumentos = ("unpause",) if que == "start" else argumentos
    marcar_intencional(contenedor.nombre)
    resultado = _docker(*argumentos, contenedor.nombre, timeout=90)
    if resultado.returncode != 0:
        raise RuntimeError(f"No pude {_VERBOS[que]} {contenedor.titulo}: {_error_docker(resultado)}")
    log.info("Docker: %s %s.", que, contenedor.nombre)
    return f"{_HECHO[que]} {contenedor.titulo}."


_VERBOS = {"start": "iniciar", "stop": "detener", "restart": "reiniciar"}
_HECHO = {"start": "Inicié", "stop": "Detuve", "restart": "Reinicié"}


def resumen(contenedores: list[Contenedor]) -> str:
    """«Andando: Voz a texto, Texto a voz y Cámaras (Frigate). Detenidos: Grafana, …»."""
    if not contenedores:
        return "No hay contenedores en Docker."
    andando = [c.titulo for c in contenedores if c.andando]
    otros = [f"{c.titulo} ({c.estado_texto})" for c in contenedores if not c.andando]
    problemas = [c.titulo for c in contenedores if c.salud == "unhealthy"]
    partes = []
    if andando:
        partes.append("Andando: " + _lista(andando) + ".")
    if otros:
        partes.append("Sin andar: " + _lista(otros) + ".")
    if problemas:
        partes.append("Con problemas: " + _lista(problemas) + ".")
    return " ".join(partes)


def _lista(cosas: list[str]) -> str:
    return cosas[0] if len(cosas) == 1 else ", ".join(cosas[:-1]) + " y " + cosas[-1]


# --- Órdenes directas: «reiniciá Frigate», «¿qué contenedores están andando?» ---------------------------

_VERBO = r"(?P<acc>reinicia|reiniciame|reinicie|reinicia\s+el|inicia|arranca|levanta|prende|enciende|detene|deten|para|frena|apaga)"
_ORDEN = re.compile(
    r"^(?:jarvis\s+)?" + _VERBO + r"\s+(?:el\s+|la\s+|los\s+)?(?:contenedor(?:es)?\s+(?:de\s+)?|servicio\s+(?:de\s+)?)?"
    r"(?P<que>[a-z0-9 _.-]{2,40}?)(?:\s+(?:en|de)\s+docker)?$")
_LISTA = re.compile(r"^(?:jarvis\s+)?(?:que\s+(?:contenedores|servicios\s+de\s+docker)\s+(?:estan|hay)"
                    r"(?:\s+(?:andando|corriendo|prendidos|activos))?|como\s+esta\s+docker|estado\s+de\s+docker"
                    r"|lista(?:me)?\s+los\s+contenedores|mostrame\s+los\s+contenedores)$")


def detectar(texto: str) -> tuple[str, dict] | None:
    consulta = " ".join(re.sub(r"[^\w\s.-]", " ", _normal(texto)).split())
    if _LISTA.fullmatch(consulta):
        return "docker_control", {"action": "list"}
    m = _ORDEN.fullmatch(consulta)
    if m is None:
        return None
    que = m.group("que").strip()
    nombre = ALIAS.get(que) or ALIAS.get(que.removeprefix("el ").removeprefix("la "))
    if nombre is None and not re.fullmatch(r"(?:jarvis|vortex)-[a-z0-9_.-]+", que):
        return None  # «prendé la luz»: no es un contenedor
    acc = m.group("acc")
    accion_ = "restart" if acc.startswith("reinici") else (
        "stop" if acc in ("detene", "deten", "para", "frena", "apaga") else "start")
    return "docker_control", {"action": accion_, "container": nombre or que}


# --- Avisos (2026-12-06, pedido del usuario): «que me avise si se cae un contenedor» ---------------------

INTERVALO_VIGILANCIA = 60.0
ESPERA_VIGILANCIA = 180.0  # el arranque de Jarvis levanta la voz y Frigate: la primera foto es después
GRACIA_INTENCIONAL = 180.0  # lo que Jarvis (o el usuario desde Jarvis) detuvo o reinició no es una caída
# La voz a texto y la de Jarvis ya las vigila jarvis_servicios (las reinicia y avisa): no se avisa dos veces.
CUBIERTOS = frozenset({"jarvis-stt", "jarvis-tts"})

_intencionales: dict[str, float] = {}
_lock_intencionales = threading.Lock()


def marcar_intencional(nombre: str, reloj: Callable[[], float] = time.monotonic) -> None:
    """Jarvis va a detener, reiniciar o recrear ``nombre``: el vigilante no lo toma como caída."""
    with _lock_intencionales:
        _intencionales[nombre] = reloj()


def fue_intencional(nombre: str, reloj: Callable[[], float] = time.monotonic) -> bool:
    with _lock_intencionales:
        momento = _intencionales.get(nombre)
    return momento is not None and reloj() - momento < GRACIA_INTENCIONAL


def codigo_salida(detalle: str) -> int | None:
    """«Exited (137) 2 minutes ago» → 137."""
    m = re.search(r"Exited \((-?\d+)\)", detalle or "")
    return int(m.group(1)) if m else None


def problema(antes: Contenedor | None, ahora: Contenedor) -> str | None:
    """Qué le pasó a un contenedor entre dos revisiones, o None si nada para avisar."""
    if ahora.estado == "restarting" and antes is not None and antes.estado == "restarting":
        return "se está reiniciando una y otra vez"
    if ahora.salud == "unhealthy" and antes is not None and antes.salud == "unhealthy":
        return "anda con problemas (Docker lo marca como no saludable)"
    if antes is not None and antes.andando and ahora.estado in ("exited", "dead"):
        codigo = codigo_salida(ahora.detalle)
        if codigo == 0 and ahora.nombre not in NOMBRES:
            return None  # uno ajeno a Jarvis que terminó bien: lo cerró el usuario o terminó su trabajo
        if codigo == 137:
            return "se detuvo de golpe (se quedó sin memoria o lo cerraron a la fuerza)"
        return "se detuvo solo" + (f" (código {codigo})" if codigo not in (None, 0) else "")
    return None


def texto_aviso(contenedor: Contenedor, que: str) -> str:
    if contenedor.nombre == "jarvis-frigate":
        consejo = " Las cámaras no detectan hasta que vuelva: decí «reiniciá Frigate» o levantalo desde Sistema."
    else:
        consejo = " Podés levantarlo desde la sección Sistema, en Servicios de Docker."
    return f"Ojo: {contenedor.titulo} {que}.{consejo}"


class VigilanteDocker:
    """Revisa ``docker ps -a`` cada minuto y avisa (evento ``service_alert``) cuando un contenedor que andaba
    se detiene solo, queda reiniciándose o Docker lo marca como no saludable; y ``service_recovered``
    cuando vuelve. Si Docker Desktop no responde no avisa nada: eso ya lo avisa jarvis_servicios."""

    def __init__(self, eventos, *, listar_: Callable[[], list[Contenedor]] = listar,
                 intervalo: float = INTERVALO_VIGILANCIA, espera_inicial: float = ESPERA_VIGILANCIA,
                 reloj: Callable[[], float] = time.monotonic,
                 pausado: Callable[[], bool] = lambda: False) -> None:
        self._eventos = eventos
        self._listar = listar_
        self._pausado = pausado  # Docker cerrado por un juego: lo apagado a propósito no es una caída
        self._intervalo = intervalo
        self._espera_inicial = espera_inicial
        self._reloj = reloj
        self._previo: dict[str, Contenedor] | None = None
        self.caidos: set[str] = set()
        self._parar = threading.Event()
        self._hilo = threading.Thread(target=self._bucle, name="JarvisDockerAvisos", daemon=True)

    def start(self) -> None:
        self._hilo.start()

    def stop(self) -> None:
        self._parar.set()

    def revisar(self) -> None:
        if self._pausado():
            self._previo = None  # al volver se empieza de nuevo
            return
        try:
            actuales = {c.nombre: c for c in self._listar()}
        except Exception:
            log.debug("Docker no respondió al revisar los contenedores.", exc_info=True)
            return
        previo, self._previo = self._previo, actuales
        if previo is None:
            return
        self.caidos &= set(actuales)  # uno borrado (Frigate se recrea al cambiar la configuración) se olvida
        for nombre, contenedor in actuales.items():
            if nombre in CUBIERTOS:
                continue
            que = problema(previo.get(nombre), contenedor)
            if que is not None:
                if nombre in self.caidos or fue_intencional(nombre, self._reloj):
                    continue
                self.caidos.add(nombre)
                log.warning("Docker: %s %s (%s).", nombre, que, contenedor.detalle)
                self._eventos.put(("service_alert", texto_aviso(contenedor, que)))
            elif nombre in self.caidos and contenedor.andando and contenedor.salud != "unhealthy":
                self.caidos.discard(nombre)
                log.info("Docker: %s volvió a andar.", nombre)
                self._eventos.put(("service_recovered", f"{contenedor.titulo} volvió a andar."))

    def _bucle(self) -> None:
        if self._parar.wait(self._espera_inicial):
            return
        while not self._parar.is_set():
            self.revisar()
            self._parar.wait(self._intervalo)
