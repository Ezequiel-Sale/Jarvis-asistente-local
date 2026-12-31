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
import math
import re
import secrets
import sys
import threading
from pathlib import Path

import jarvis_core

VISTAS = frozenset({"luces", "enchufes", "tele", "camaras"})
FUENTES_QUE_SE_ALTERNAN = frozenset({"luz", "enchufe"})
PAREDES = frozenset({"norte", "sur", "este", "oeste"})

# --- Dónde está cada foco y enchufe real (fase 5, 2026-12-16) -----------------------------------------------
# habitacion.json (en git) trae los lugares del cuarto; qué aparato real va en cada uno, y los que se movieron o se
# sumaron después, van en aura3d_ubicaciones.json junto a Jarvis (fuera de git: lleva los ids de Tuya):
# {"<id>": {"plantilla": "foco"}} o {"<id>": {"x", "y", "z", "provisorio"}}. Un aparato nuevo toma el lugar libre de
# su tipo en habitacion.json o, si no hay, un lugar provisorio (focos en el techo, enchufes contra una pared).
LUGARES_PROVISORIOS = {
    "luz": [(1.0, 0.0, 1.5), (3.0, 0.0, 1.5), (2.0, 0.0, 0.7), (2.0, 0.0, 2.3), (1.0, 0.0, 0.7), (3.0, 0.0, 2.3)],
    "enchufe": [(3.85, 0.0, 2.85), (2.0, 0.0, 2.9), (0.15, 0.0, 0.15), (3.85, 0.0, 0.15), (1.2, 0.0, 2.9)],
}
SEPARACION_MINIMA = 0.5
_lock_ubicaciones = threading.Lock()


def ruta_ubicaciones() -> Path:
    return Path(jarvis_core.APP_DIR) / "aura3d_ubicaciones.json"


def leer_ubicaciones(archivo: Path | None = None) -> dict:
    try:
        datos = json.loads((archivo or ruta_ubicaciones()).read_text(encoding="utf-8"))
        return datos if isinstance(datos, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        logging.warning("AURA 3D: no se pudo leer aura3d_ubicaciones.json; se arma de nuevo.", exc_info=True)
        return {}


def guardar_ubicaciones(ubicaciones: dict, archivo: Path | None = None) -> None:
    archivo = archivo or ruta_ubicaciones()
    with _lock_ubicaciones:
        temporal = archivo.with_suffix(".tmp")
        temporal.write_text(json.dumps(ubicaciones, ensure_ascii=False, indent=2), encoding="utf-8")
        temporal.replace(archivo)


_config: dict | None = None


def habitacion(raiz: Path | None = None) -> dict:
    """habitacion.json (se lee una vez)."""
    global _config
    if _config is None or raiz is not None:
        _config = json.loads(((raiz or carpeta()) / "habitacion.json").read_text(encoding="utf-8"))
    return _config


def plan_de_aparatos(config: dict, luces: list[dict], enchufes: list[dict], ubicaciones: dict) -> tuple[list[dict], bool]:
    """Cada foco y enchufe real con su lugar en la escena. ``luces`` y ``enchufes``: [{id, nombre, lugar}].
    Devuelve (aparatos, si cambió ``ubicaciones``: hay que guardarlo)."""
    import jarvis_ventiladores

    plantillas = {a["id"]: a for a in config.get("aparatos", []) if a.get("fuente") in FUENTES_QUE_SE_ALTERNAN}

    def sirve(plantilla: dict, real: dict, fuente: str) -> bool:
        """La torre de la PC es solo para las luces de sus ventiladores, y ellas no van en el lugar de un foco."""
        return (plantilla["fuente"] == fuente
                and (plantilla.get("tipo") == "torre") == (real["id"] == jarvis_ventiladores.ID))

    tomadas = {u["plantilla"] for u in ubicaciones.values() if isinstance(u, dict) and u.get("plantilla")}
    cambio = False
    # Un lugar provisorio que después quedó tapado (2026-12-22: movieron la torre de la PC encima del enchufe del
    # ventilador y no se veía) se vuelve a elegir, lejos de todo lo demás. Lo que ubicó el usuario no se toca.
    for aparato_id, u in list(ubicaciones.items()):
        if not (isinstance(u, dict) and u.get("provisorio") and "x" in u and "z" in u):
            continue
        otros = [(p["x"], p["z"]) for p in plantillas.values() if "x" in p and "z" in p and p["id"] not in tomadas]
        otros += [(o["x"], o["z"]) for clave, o in ubicaciones.items()
                  if clave != aparato_id and isinstance(o, dict) and "x" in o and "z" in o]
        otros += [(plantillas[o["plantilla"]]["x"], plantillas[o["plantilla"]]["z"]) for clave, o in ubicaciones.items()
                  if clave != aparato_id and isinstance(o, dict) and "x" not in o and o.get("plantilla") in plantillas]
        if any(math.dist((u["x"], u["z"]), otro) < SEPARACION_MINIMA for otro in otros):
            del ubicaciones[aparato_id]
            cambio = True
    aparatos: list[dict] = []
    for fuente, tipo, vista, reales in (("luz", "foco", "luces", luces), ("enchufe", "enchufe", "enchufes", enchufes)):
        ocupados = [(p["x"], p["z"]) for p in plantillas.values() if p["fuente"] == fuente]
        ocupados += [(u["x"], u["z"]) for u in ubicaciones.values() if isinstance(u, dict) and "x" in u and "z" in u]
        for real in reales:
            u = ubicaciones.get(real["id"])
            if not isinstance(u, dict) or (u.get("plantilla") and u["plantilla"] not in plantillas):
                libre = next((p for p in plantillas.values() if sirve(p, real, fuente) and p["id"] not in tomadas), None)
                if libre is not None:
                    u = {"plantilla": libre["id"]}
                    tomadas.add(libre["id"])
                else:
                    x, y, z = next((lugar for lugar in LUGARES_PROVISORIOS[fuente]
                                    if all(math.dist((lugar[0], lugar[2]), o) >= SEPARACION_MINIMA for o in ocupados)),
                                   LUGARES_PROVISORIOS[fuente][0])
                    u = {"x": x, "y": y, "z": z, "provisorio": True}
                    ocupados.append((x, z))
                ubicaciones[real["id"]] = u
                cambio = True
            item = {"id": real["id"], "tipo": tipo, "fuente": fuente, "vista": vista, "clave": real["id"],
                    "nombre": real.get("nombre") or ("Foco" if fuente == "luz" else "Enchufe"),
                    "lugar": (real.get("lugar") or "").upper(), "provisorio": bool(u.get("provisorio"))}
            base = plantillas.get(u.get("plantilla") or "")
            if base is not None:
                # Sin lugar puesto por el usuario, el de la plantilla; si lo movió de ahí, ese ya no es cierto.
                item.update(plantilla=base["id"], tipo=base.get("tipo", tipo), lugar=item["lugar"] or ("" if "x" in u else base.get("lugar", "")))
            for eje in ("x", "y", "z", "pared"):
                if eje in u:
                    item[eje] = u[eje]
                elif base is not None and eje in base:
                    item[eje] = base[eje]
            item.setdefault("y", 0.0)
            item["pared"] = item.get("pared") if item.get("pared") in PAREDES else ""
            aparatos.append(item)
    return aparatos, cambio


def mover(aparato_id: str, x: float, y: float, z: float, archivo: Path | None = None, pared: str = "") -> None:
    """Guarda dónde quedó un aparato (clic derecho y clic en la habitación). Deja de ser provisorio. ``pared``
    (norte/sur/este/oeste): quedó montado en esa pared; vacío: en el techo o sobre una superficie."""
    ubicaciones = leer_ubicaciones(archivo)
    actual = ubicaciones.get(aparato_id) if isinstance(ubicaciones.get(aparato_id), dict) else {}
    nuevo = {"x": round(x, 3), "y": round(y, 3), "z": round(z, 3), "pared": pared if pared in PAREDES else ""}
    if actual.get("plantilla"):
        nuevo["plantilla"] = actual["plantilla"]
    ubicaciones[aparato_id] = nuevo
    guardar_ubicaciones(ubicaciones, archivo)


# --- La ambientación (2026-12-31, pedido del usuario): aura3d/ambientes.js y, solo en esta PC, homenajes.js ----------
_NOMBRE_AMBIENTE = re.compile(r"[a-z]{1,20}")


def ruta_ambiente() -> Path:
    return Path(jarvis_core.APP_DIR) / "aura3d_ambiente.json"


def ambiente_para_pagina() -> dict:
    """``ambiente.json``: la elegida en la PC (la página usa la original si no la conoce) y si están los homenajes."""
    try:
        elegida = json.loads(ruta_ambiente().read_text(encoding="utf-8"))["ambiente"]
    except FileNotFoundError:
        elegida = "original"
    except (OSError, ValueError, KeyError, TypeError):
        logging.warning("AURA 3D: no se pudo leer aura3d_ambiente.json; uso la habitación original.", exc_info=True)
        elegida = "original"
    return {"ambiente": elegida if isinstance(elegida, str) else "original", "homenajes": (carpeta() / "homenajes.js").is_file()}


def guardar_ambiente(nombre: str) -> None:
    if not _NOMBRE_AMBIENTE.fullmatch(nombre):
        raise ValueError("Ese ambiente no existe.")
    archivo = ruta_ambiente()
    with _lock_ubicaciones:
        temporal = archivo.with_suffix(".tmp")
        temporal.write_text(json.dumps({"ambiente": nombre}), encoding="utf-8")
        temporal.replace(archivo)
    logging.info("AURA 3D: ambiente «%s».", nombre)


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
                if ruta == "vivo.json":
                    self._responder(200, json.dumps(en_vivo()).encode(), ARCHIVOS[".json"])
                    return
                if ruta == "ambiente.json":
                    self._responder(200, json.dumps(ambiente_para_pagina()).encode(), ARCHIVOS[".json"])
                    return
                archivo = (servidor.raiz / ruta).resolve()
                if servidor.raiz not in archivo.parents or archivo.suffix not in ARCHIVOS or not archivo.is_file():
                    self._responder(404)
                    return
                self._responder(200, archivo.read_bytes(), ARCHIVOS[archivo.suffix])

            def do_POST(self) -> None:
                ruta = self.path.split("?", 1)[0]
                try:  # entero y antes de contestar: si queda algo sin leer, Windows puede cortar la conexión
                    cuerpo = self.rfile.read(min(int(self.headers.get("Content-Length", "0")), 4096))
                except ValueError:
                    cuerpo = b""
                if ruta not in ("/abrir", "/alternar", "/ubicar", "/ambiente") or self.headers.get("X-Aura-Clave") != servidor.clave:
                    self._responder(403)
                    return
                try:
                    datos = json.loads(cuerpo or b"{}")
                    clave = str(datos.get("clave", ""))[:60]
                except (ValueError, TypeError, AttributeError):
                    self._responder(400)
                    return
                if ruta == "/ubicar":
                    try:
                        x, y, z = (float(datos[eje]) for eje in ("x", "y", "z"))
                    except (KeyError, TypeError, ValueError):
                        self._responder(400)
                        return
                    pared = str(datos.get("pared") or "")
                    if not (-1 <= x <= 10 and -1 <= y <= 4 and -1 <= z <= 10) or not clave or pared not in PAREDES | {""}:
                        self._responder(400)
                        return
                    mover(clave, x, y, z, pared=pared)
                    logging.info("AURA 3D: moví un aparato a (%.2f, %.2f, %.2f).", x, y, z)
                elif ruta == "/ambiente":
                    try:
                        guardar_ambiente(clave)
                    except ValueError:
                        self._responder(400)
                        return
                    except OSError:
                        logging.warning("AURA 3D: no se pudo guardar el ambiente.", exc_info=True)
                        self._responder(500)
                        return
                elif ruta == "/abrir":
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

def estado_para_pagina(luces: dict | None, enchufes: dict | None, tele=None, frigate: dict | None = None,
                       archivo_ubicaciones: Path | None = None, cielo: dict | None = None) -> dict:
    """Lo que pinta ``window.aura.estado``. ``luces`` y ``enchufes`` son los datos de AURA (``luces_datos`` y
    ``enchufes_datos``), ``tele`` el ``EstadoTV`` y ``frigate`` las estadísticas de Frigate (o None). Con luces y
    enchufes también va ``aparatos``: dónde está cada uno (``plan_de_aparatos``). ``cielo`` es el clima de afuera
    (``plugins.clima.cielo_actual``); sin él la escena arma el cielo con la hora."""
    import jarvis_ui_luces

    datos: dict = {"luces": [], "enchufes": [], "camaras": {}}
    for foco in (luces or {}).get("focos") or []:
        estado = foco.get("estado") or {}
        encendida = bool(estado.get("encendida")) and not foco.get("error")
        musica = luces.get("musica") or {}
        sigue = foco["id"] in (musica.get("focos") or []) and estado.get("modo") == "musica"
        luz = {"id": foco["id"], "encendida": encendida, "brillo": estado.get("brillo") or 100,
               "color": _color_hex(jarvis_ui_luces.color_de_estado(estado)) if estado.get("encendida") else None,
               # Lo mismo que dice la vista Luces: «Escena Océano · 100 %».
               "detalle": jarvis_ui_luces.detalle_foco(foco.get("estado"), foco.get("error"), sigue, musica.get("juego"))}
        if encendida and (escena := _escena(estado)):
            luz["escena"] = escena
        if encendida and sigue:
            luz["en_vivo"] = True  # la página le pide el color de cada momento a ``vivo.json``
        datos["luces"].append(luz)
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
    if cielo:
        datos["cielo"] = cielo
    if luces is not None and enchufes is not None:
        try:
            ubicaciones = leer_ubicaciones(archivo_ubicaciones)
            reales = lambda lista: [{"id": x["id"], "nombre": x.get("nombre", ""), "lugar": x.get("lugar", "")} for x in lista]
            datos["aparatos"], cambio = plan_de_aparatos(habitacion(), reales(luces.get("focos") or []),
                                                         reales(enchufes.get("enchufes") or []), ubicaciones)
            if cambio:
                guardar_ubicaciones(ubicaciones, archivo_ubicaciones)
                logging.info("AURA 3D: ubiqué %d aparatos en la habitación.", len(datos["aparatos"]))
        except (OSError, ValueError, KeyError):
            logging.warning("AURA 3D: no se pudo ubicar los aparatos en la habitación.", exc_info=True)
    return datos


def _escena(estado: dict) -> dict | None:
    """Los pasos de la escena que tiene la luz, para moverla igual que el aro de la vista Luces (2026-12-24: el modelo
    pintaba cualquier escena de violeta fijo)."""
    import jarvis_focos
    import jarvis_ventiladores

    if estado.get("modo") != "escena":
        return None
    try:
        datos = estado.get("escena_datos") or jarvis_focos.datos_escena(estado.get("escena") or "")
        escena = jarvis_ventiladores.Escena(datos)
    except ValueError:
        return None
    return {"pasos": ["#%02x%02x%02x" % c for c in escena.pasos], "vuelta": round(escena.vuelta_s, 2),
            "salta": escena.salta, "gira": escena.gira, "hasta": [round(h, 4) for h in escena.hasta],
            "recorrido": [[rapidez, round(corrido, 4)] for rapidez, corrido in escena.recorrido]}


def en_vivo() -> dict:
    """``vivo.json``: el color de este momento de las luces que siguen la música o un juego."""
    import jarvis_focos_musica

    return {"luces": jarvis_focos_musica.SINCRO.en_vivo()}


def _color_hex(color: str) -> str:
    """Los colores del tema de Jarvis («#rrggbb») pasan tal cual; cualquier otra cosa, blanco cálido."""
    return color if isinstance(color, str) and len(color) == 7 and color.startswith("#") else "#ffd9a6"


def a_javascript(datos: dict) -> str:
    """La llamada que se le manda a la página (sin caracteres que corten el script)."""
    texto = json.dumps(datos, ensure_ascii=True).replace("</", "<\\/")
    return f"window.aura ? (window.aura.estado({texto}), 'ok') : 'sin escena'"
