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
import unicodedata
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
