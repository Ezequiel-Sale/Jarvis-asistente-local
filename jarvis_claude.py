"""Hablar con Claude Code desde Jarvis (2026-12-02, pedido del usuario).

Jarvis solo lleva y trae los mensajes: Claude Code (la CLI ``claude``) es quien lee y modifica el
código del proyecto. Cada mensaje es ``claude -p`` (sin ventana, el texto por la entrada estándar) con
``--resume`` de la conversación anterior, así recuerda lo que se venía hablando; «nueva conversación»
la empieza de cero. La salida es ``stream-json``: lo que va haciendo (``("claude_progress", texto)``) y
la respuesta final (``("claude_reply", texto, error)``) llegan por ``events``.

Permisos (lo eligió el usuario): nadie aprueba cada paso, así que puede leer, editar archivos del
proyecto y correr los tests y la compilación; commit, push y lo demás quedan bloqueados (en modo
``-p`` lo que no está permitido se rechaza solo y Claude lo cuenta en su respuesta).
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path

PREFERENCIA_SESION = "claude_sesion"
PREFERENCIA_PROYECTO = "claude_proyecto"
TIEMPO_MAXIMO = 45 * 60  # una tarea larga (editar, probar, compilar) puede tardar
PERMITIDAS = (
    "Read", "Glob", "Grep", "Edit", "Write", "NotebookEdit", "TodoWrite", "WebSearch", "WebFetch",
    "Bash(.venv313/Scripts/python.exe -m unittest:*)", "Bash(.venv313/Scripts/python.exe tests/correr.py:*)",
    "Bash(.venv313/Scripts/python.exe -m py_compile:*)", "Bash(git status:*)", "Bash(git diff:*)",
    "Bash(git log:*)", "Bash(git show:*)",
)
PROHIBIDAS = ("Bash(git push:*)", "Bash(git commit:*)", "Bash(git reset:*)", "Bash(git checkout:*)",
              "Bash(rm:*)", "Bash(del:*)")
INSTRUCCIONES = (
    "Te escribe el usuario a través de Jarvis, su asistente de escritorio, que solo te pasa los mensajes. "
    "No puede aprobar permisos mientras trabajás: no hagas commit ni push (te lo pedirá aparte) y, si "
    "necesitás algo que no te dejan, decilo en tu respuesta. No compiles ni instales Jarvis: lo hace Jarvis "
    "cuando el usuario toca «Instalar cambios» o dice «compilá e instalá Jarvis»; al terminar un cambio, "
    "recordáselo en una línea. Respondé en español, conciso, y empezá con una "
    "oración que resuma lo que hiciste o lo que encontraste: Jarvis la lee en voz alta."
)


def ruta_claude() -> str | None:
    """La CLI ``claude`` (instalada por el usuario), o None."""
    encontrada = shutil.which("claude")
    if encontrada:
        return encontrada
    candidata = Path.home() / ".local" / "bin" / "claude.exe"
    return str(candidata) if candidata.is_file() else None


def proyecto_por_defecto() -> Path:
    """La carpeta del código de Jarvis (donde trabaja Claude Code)."""
    candidata = Path.home() / "Documents" / "PROYECTOS" / "JARVIS"
    return candidata if candidata.is_dir() else Path.cwd()


# Variables que la CLI hereda si Jarvis se abrió desde otra sesión de Claude Code (al instalar una versión
# nueva, Jarvis se reinicia desde ahí) y que cambian a qué servidor o con qué credenciales se conecta.
_HEREDADAS = ("CLAUDE", "ANTHROPIC_", "USE_LOCAL_OAUTH", "USE_STAGING_OAUTH")


def entorno_limpio(entorno) -> dict[str, str]:
    """El entorno de Jarvis sin las marcas de otra sesión de Claude Code (2026-12-04: con la sesión recién
    iniciada en la terminal, desde Jarvis seguía diciendo que había vencido)."""
    return {clave: valor for clave, valor in entorno.items() if not clave.upper().startswith(_HEREDADAS)}


def comando(ejecutable: str, sesion: str | None) -> list[str]:
    partes = [ejecutable, "-p", "--output-format", "stream-json", "--verbose", "--permission-mode", "acceptEdits",
              "--allowedTools", *PERMITIDAS, "--disallowedTools", *PROHIBIDAS,
              "--append-system-prompt", INSTRUCCIONES]
    if sesion:
        partes += ["--resume", sesion]
    return partes


def describir_herramienta(nombre: str, entrada: dict) -> str:
    """«Editando jarvis_ui_tele.py», «Corriendo los tests»… para mostrar mientras trabaja."""
    archivo = entrada.get("file_path") or entrada.get("path") or entrada.get("notebook_path") or ""
    archivo = Path(str(archivo)).name if archivo else ""
    if nombre in ("Edit", "Write", "NotebookEdit"):
        return f"Editando {archivo}" if archivo else "Editando un archivo"
    if nombre == "Read":
        return f"Leyendo {archivo}" if archivo else "Leyendo un archivo"
    if nombre in ("Grep", "Glob"):
        return f"Buscando «{entrada.get('pattern', '')}»"[:80]
    if nombre in ("Bash", "PowerShell"):
        orden = str(entrada.get("command", ""))
        if "unittest" in orden:
            return "Corriendo los tests"
        if "pyinstaller" in orden:
            return "Compilando"
        return f"Ejecutando: {orden}"[:80]
    if nombre in ("WebSearch", "WebFetch"):
        return "Buscando en internet"
    return f"Usando {nombre}"


def interpretar(linea: str) -> dict | None:
    """Una línea de ``stream-json`` → {"tipo": "inicio"|"texto"|"herramienta"|"fin", …}, o None."""
    try:
        dato = json.loads(linea)
    except (ValueError, TypeError):
        return None
    if not isinstance(dato, dict):
        return None
    tipo = dato.get("type")
    if tipo == "system" and dato.get("subtype") == "init":
        return {"tipo": "inicio", "sesion": dato.get("session_id")}
    if tipo == "assistant":
        for parte in (dato.get("message") or {}).get("content") or []:
            if parte.get("type") == "tool_use":
                return {"tipo": "herramienta", "texto": describir_herramienta(parte.get("name", ""),
                                                                             parte.get("input") or {})}
            if parte.get("type") == "text" and str(parte.get("text", "")).strip():
                return {"tipo": "texto", "texto": str(parte["text"]).strip()}
        return None
    if tipo == "result":
        return {"tipo": "fin", "texto": str(dato.get("result") or "").strip(), "error": bool(dato.get("is_error")),
                "sesion": dato.get("session_id"), "costo": dato.get("total_cost_usd"),
                "segundos": round((dato.get("duration_ms") or 0) / 1000)}
    return None


_SIN_SESION = re.compile(
    r"oauth|authenticat|not logged in|please run /login|issue with the selected model|"
    r"may not have access to it", re.I)
AVISO_SIN_SESION = ("La sesión de Claude Code en esta PC venció, así que no puede trabajar. Abrí una terminal, "
                    "escribí «claude» y después «/login» para volver a entrar; después probá de nuevo.")


def explicar_error(texto: str) -> str:
    """Los errores de la CLI que no se entienden, en castellano. 2026-12-04: con la sesión OAuth vencida la
    CLI decía «There's an issue with the selected model (claude-opus-5-5)…», que hacía pensar en el modelo."""
    if _SIN_SESION.search(texto or ""):
        return AVISO_SIN_SESION
    return texto


def resumen_hablado(texto: str, maximo: int = 220) -> str:
    """La primera oración, sin formato ni código: lo que Jarvis lee en voz alta."""
    texto = re.sub(r"```.*?```", " ", texto or "", flags=re.S)
    texto = re.sub(r"`([^`]*)`", r"\1", texto)
    texto = re.sub(r"\*+|(?<!\w)_+|_+(?!\w)|[#>|]+", " ", texto)  # formato, sin romper «jarvis_ui.py»
    texto = " ".join(texto.split())
    if not texto:
        return ""
    oracion = re.split(r"(?<=[.!?])\s", texto, maxsplit=1)[0]
    if len(oracion) > maximo:
        oracion = oracion[:maximo].rsplit(" ", 1)[0] + "…"
    return oracion


class PuenteClaude:
    """Un mensaje a la vez. ``obtener``/``guardar`` son las preferencias (para recordar la conversación)."""

    def __init__(self, events, obtener: Callable[[str], str | None], guardar: Callable[[str, str], None], *,
                 ejecutar=None) -> None:
        self.events, self._obtener, self._guardar = events, obtener, guardar
        self._ejecutar = ejecutar or subprocess.Popen
        self._proceso = None
        self._hilo: threading.Thread | None = None
        self._cancelado = False

    def ocupado(self) -> bool:
        return self._hilo is not None and self._hilo.is_alive()

    def sesion(self) -> str | None:
        try:
            return self._obtener(PREFERENCIA_SESION) or None
        except Exception:
            return None

    def nueva_conversacion(self) -> None:
        self._guardar(PREFERENCIA_SESION, "")

    def proyecto(self) -> Path:
        try:
            guardado = self._obtener(PREFERENCIA_PROYECTO)
        except Exception:
            guardado = None
        return Path(guardado) if guardado and Path(guardado).is_dir() else proyecto_por_defecto()

    def enviar(self, mensaje: str) -> str | None:
        """Lo manda en otro hilo. Devuelve un error para mostrar, o None si salió."""
        mensaje = mensaje.strip()
        if not mensaje:
            return "El mensaje está vacío."
        if self.ocupado():
            return "Claude todavía está trabajando en el mensaje anterior. Esperá o tocá «Detener»."
        ejecutable = ruta_claude()
        if ejecutable is None:
            return "No encontré Claude Code (la orden «claude») en esta PC."
        self._cancelado = False
        self._hilo = threading.Thread(target=self._correr, args=(ejecutable, mensaje), name="JarvisClaude",
                                      daemon=True)
        self._hilo.start()
        return None

    def detener(self) -> bool:
        proceso = self._proceso
        if proceso is None or proceso.poll() is not None:
            return False
        self._cancelado = True
        try:  # con sus hijos (los tests o la compilación que haya lanzado)
            subprocess.run(["taskkill", "/PID", str(proceso.pid), "/T", "/F"], capture_output=True, timeout=15,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception:
            proceso.kill()
        return True

    def _correr(self, ejecutable: str, mensaje: str) -> None:
        inicio = time.monotonic()
        final: dict | None = None
        textos: list[str] = []
        try:
            entorno = entorno_limpio(os.environ)
            entorno["PYTHONIOENCODING"] = "utf-8"
            self._proceso = proceso = self._ejecutar(
                comando(ejecutable, self.sesion()), cwd=str(self.proyecto()), stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                env=entorno, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            proceso.stdin.write(mensaje)
            proceso.stdin.close()
            vigilante = threading.Timer(TIEMPO_MAXIMO, self.detener)
            vigilante.daemon = True
            vigilante.start()
            try:
                for linea in proceso.stdout:
                    evento = interpretar(linea)
                    if evento is None:
                        continue
                    if evento["tipo"] == "inicio" and evento.get("sesion"):
                        self._guardar(PREFERENCIA_SESION, evento["sesion"])
                    elif evento["tipo"] in ("herramienta", "texto"):
                        if evento["tipo"] == "texto":
                            textos.append(evento["texto"])
                        self.events.put(("claude_progress", evento["texto"]))
                    elif evento["tipo"] == "fin":
                        final = evento
            finally:
                vigilante.cancel()
            error_salida = (proceso.stderr.read() or "").strip()
            proceso.wait(timeout=30)
        except Exception as error:
            logging.exception("Falló el mensaje a Claude Code.")
            self.events.put(("claude_reply", f"No pude hablar con Claude Code: {error}", True))
            return
        finally:
            self._proceso = None
        if final is not None and final.get("sesion"):
            self._guardar(PREFERENCIA_SESION, final["sesion"])
        segundos = round(time.monotonic() - inicio)
        if self._cancelado:
            self.events.put(("claude_reply", "Detuve a Claude Code: lo que ya editó queda como está.", True))
        elif final is None:
            detalle = error_salida.splitlines()[-1] if error_salida else "terminó sin respuesta"
            logging.warning("Claude Code terminó sin resultado: %s", error_salida[-300:] or "(sin salida de error)")
            self.events.put(("claude_reply", explicar_error(f"Claude Code no respondió ({detalle})."), True))
        else:
            texto = final["texto"] or "\n\n".join(textos) or "(sin texto)"
            if final["error"]:
                # El error tal cual, para poder diagnosticarlo (el usuario ve la explicación en castellano).
                logging.warning("Claude Code devolvió un error: %s%s", texto[:300],
                                f" | stderr: {error_salida[-300:]}" if error_salida else "")
                texto = explicar_error(texto)
            logging.info("Claude Code respondió en %s s%s.", segundos,
                         f" (USD {final['costo']:.2f})" if isinstance(final.get("costo"), (int, float)) else "")
            self.events.put(("claude_reply", texto, final["error"]))


# --- Frases -------------------------------------------------------------------------------------

_A_CLAUDE = re.compile(
    # Whisper a veces oye «Cloud», «Claud» o «Claudio».
    r"^(?:(?:oye|hey|che)\s+)?(?:claude|claud|cloud|clod|claudio)\s*[,:]\s*(?P<m>.+)$"
    r"|^(?:decile|dile|deci|pedile|pidele|preguntale|pregúntale|mandale|enviale|escribile)\s+a\s+"
    r"(?:claude|claud|cloud|clod|claudio)\s+"
    r"(?:que\s+)?(?P<m2>.+)$", re.IGNORECASE | re.DOTALL)


def detectar(texto: str) -> str | None:
    """«Claude, agregá X» / «decile a Claude que revise Y» → el mensaje para Claude Code, o None."""
    m = _A_CLAUDE.match((texto or "").strip())
    if m is None:
        return None
    mensaje = (m.group("m") or m.group("m2") or "").strip()
    return mensaje[:1].upper() + mensaje[1:] if mensaje else None
