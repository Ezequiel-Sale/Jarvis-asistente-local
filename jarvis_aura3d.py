"""AURA 3D (2026-12-16, pedido del usuario): la habitación en 3D como primera pestaña de AURA (HABITACIÓN).

Sin Tkinter. La página (``aura3d/``: three.js guardado dentro de Jarvis) se sirve desde 127.0.0.1 en un puerto
libre, solo para esta PC. Al tocar un aparato, la página hace ``POST /abrir`` con la clave de esta sesión y el
servidor publica ``("aura3d_abrir", vista, clave)`` en la cola de eventos de Jarvis: así nada de WebView2 llama a
Python (si .NET entra a Python mientras el bucle de Tk soltó el GIL, Python aborta). ``estado_para_pagina`` arma
lo que pinta la escena (``window.aura.estado``) con lo que Jarvis ya sabe de luces, enchufes, tele y cámaras.
"""

from __future__ import annotations

import http.server
import json
import logging
import secrets
import sys
import threading
from pathlib import Path

VISTAS = frozenset({"luces", "enchufes", "tele", "camaras"})
FUENTES_QUE_SE_ALTERNAN = frozenset({"luz", "enchufe"})
ARCHIVOS = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
            ".json": "application/json; charset=utf-8", ".txt": "text/plain; charset=utf-8"}


def carpeta() -> Path:
    """``aura3d/`` junto al código, o dentro del ejecutable empaquetado."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / "aura3d"


class Servidor:
    """Sirve ``aura3d/`` y recibe los toques. ``al_abrir(vista, clave)`` y ``al_alternar(fuente, clave)`` (clic con
    la rueda en un foco o un enchufe) corren en el hilo del servidor: tienen que solo publicar un evento."""

    def __init__(self, al_abrir, raiz: Path | None = None, al_alternar=None) -> None:
        self.raiz = (raiz or carpeta()).resolve()
        self.clave = secrets.token_urlsafe(18)
        self.al_abrir = al_abrir
        self.al_alternar = al_alternar
        servidor = self

        class Manejador(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_a) -> None:
                pass

            def _responder(self, codigo: int, cuerpo: bytes = b"", tipo: str = "text/plain; charset=utf-8") -> None:
                self.send_response(codigo)
                self.send_header("Content-Type", tipo)
                self.send_header("Content-Length", str(len(cuerpo)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                if cuerpo:
                    self.wfile.write(cuerpo)

            def do_GET(self) -> None:
                ruta = self.path.split("?", 1)[0].lstrip("/") or "index.html"
                archivo = (servidor.raiz / ruta).resolve()
                if servidor.raiz not in archivo.parents or archivo.suffix not in ARCHIVOS or not archivo.is_file():
                    self._responder(404)
                    return
                self._responder(200, archivo.read_bytes(), ARCHIVOS[archivo.suffix])

            def do_POST(self) -> None:
                ruta = self.path.split("?", 1)[0]
                if ruta not in ("/abrir", "/alternar") or self.headers.get("X-Aura-Clave") != servidor.clave:
                    self._responder(403)
                    return
                try:
                    datos = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", "0")), 4096)) or b"{}")
                    clave = str(datos.get("clave", ""))[:60]
                except (ValueError, TypeError, AttributeError):
                    self._responder(400)
                    return
                if ruta == "/abrir":
                    vista = str(datos.get("vista", ""))
                    if vista not in VISTAS:
                        self._responder(400)
                        return
                    servidor.al_abrir(vista, clave)
                else:
                    fuente = str(datos.get("fuente", ""))
                    if fuente not in FUENTES_QUE_SE_ALTERNAN or servidor.al_alternar is None:
                        self._responder(400)
                        return
                    servidor.al_alternar(fuente, clave)
                self._responder(204)

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
        self.httpd.daemon_threads = True
        self.puerto = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, name="JarvisAura3D", daemon=True).start()
        logging.info("AURA 3D: página en 127.0.0.1:%d.", self.puerto)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.puerto}/index.html?clave={self.clave}"

    def cerrar(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


# --- Estado para la escena ---------------------------------------------------------------------------

def estado_para_pagina(luces: dict | None, enchufes: dict | None, tele=None, frigate: dict | None = None) -> dict:
    """Lo que pinta ``window.aura.estado``. ``luces`` y ``enchufes`` son los datos de AURA (``luces_datos`` y
    ``enchufes_datos``), ``tele`` el ``EstadoTV`` y ``frigate`` las estadísticas de Frigate (o None)."""
    import jarvis_ui_luces

    datos: dict = {"luces": [], "enchufes": [], "camaras": {}}
    for foco in (luces or {}).get("focos") or []:
        estado = foco.get("estado") or {}
        datos["luces"].append({"id": foco["id"], "encendida": bool(estado.get("encendida")) and not foco.get("error"),
                               "brillo": estado.get("brillo") or 100,
                               "color": _color_hex(jarvis_ui_luces.color_de_estado(estado)) if estado.get("encendida") else None})
    for enchufe in (enchufes or {}).get("enchufes") or []:
        estado = enchufe.get("estado") or {}
        datos["enchufes"].append({"id": enchufe["id"], "encendido": bool(estado.get("encendido")) and not enchufe.get("error"),
                                  "potencia": estado.get("potencia")})
    if tele is not None and getattr(tele, "vinculada", False):
        import jarvis_app_tv

        encendida = bool(tele.conectada) and tele.encendida is not False
        datos["tele"] = {"encendida": encendida, "app": jarvis_app_tv.etiqueta_app(tele.app) if encendida and tele.app else ""}
    for nombre, camara in ((frigate or {}).get("cameras") or {}).items():
        datos["camaras"][nombre] = {"vivo": float(camara.get("camera_fps") or 0) > 0}
    return datos


def _color_hex(color: str) -> str:
    """Los colores del tema de Jarvis («#rrggbb») pasan tal cual; cualquier otra cosa, blanco cálido."""
    return color if isinstance(color, str) and len(color) == 7 and color.startswith("#") else "#ffd9a6"


def a_javascript(datos: dict) -> str:
    """La llamada que se le manda a la página (sin caracteres que corten el script)."""
    texto = json.dumps(datos, ensure_ascii=True).replace("</", "<\\/")
    return f"window.aura ? (window.aura.estado({texto}), 'ok') : 'sin escena'"
