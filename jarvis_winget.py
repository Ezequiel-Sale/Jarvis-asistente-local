"""Programas con winget: buscar, instalar, desinstalar y actualizar por voz.

Solo se usa el origen «winget» (el repositorio comunitario de Microsoft), nunca «msstore»: ese
pide aceptar los términos de la Tienda. Instalar acepta la licencia del programa
(``--accept-package-agreements``), por eso instalar, desinstalar y actualizar son de riesgo alto
y la tarjeta lo avisa. winget llegó a esta PC el 2026-11-19 (App Installer 1.29.380; Windows LTSC
no lo trae).
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

TIEMPO_BUSCAR = 90
TIEMPO_INSTALAR = 900
ORIGEN = ["--source", "winget"]
COMUNES = ["--disable-interactivity"]


@dataclass(frozen=True)
class Paquete:
    nombre: str
    id: str
    version: str = ""
    disponible: str = ""  # en «upgrade»: la versión nueva
    coincidencia: str = ""  # «Moniker: vlc», «Tag: video»…


def ruta_winget() -> str:
    encontrado = shutil.which("winget")
    if encontrado:
        return encontrado
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WindowsApps" / "winget.exe"
    if local.exists():
        return str(local)
    raise FileNotFoundError("winget no está instalado en esta PC.")


# Progreso de una instalación o actualización (2026-11-20: barra en la vista PROGRAMAS). La app pone
# aquí una función que recibe {"paquete", "fase", "fraccion", "detalle", "indice", "cantidad"}.
al_progreso: Callable[[dict], None] = lambda _evento: None
# Una actualización que quedó instalada: (nombre, versión de antes, versión nueva). La app la anota para la vista PROGRAMAS.
al_actualizar: Callable[[str, str, str], None] = lambda _nombre, _antes, _ahora: None
# Docker estaba abierto y su instalador lo dejó cerrado: (contenedores que andaban). La app lo levanta con todo lo suyo.
reabrir_docker: Callable[[list[str]], None] = lambda _contenedores: None
TODOS = {"all", "todo", "todos", "todos los programas"}

_TAMANO = re.compile(r"([\d.,]+)\s*(B|KB|MB|GB)\s*/\s*([\d.,]+)\s*(B|KB|MB|GB)", re.IGNORECASE)
_PORCIENTO = re.compile(r"(\d{1,3})\s*%")
_FACTOR = {"b": 1, "kb": 1024, "mb": 1024**2, "gb": 1024**3}


def _numero(texto: str) -> float:
    return float(texto.replace(",", "."))


def interpretar_progreso(linea: str) -> tuple[str, float | None, str] | None:
    """Una línea de winget → (fase, fracción 0–1 o None, detalle); None si no dice nada del avance."""
    if (m := _TAMANO.search(linea)) is not None:
        hecho = _numero(m.group(1)) * _FACTOR[m.group(2).lower()]
        total = _numero(m.group(3)) * _FACTOR[m.group(4).lower()]
        if total > 0:
            return "descargando", min(1.0, hecho / total), f"{m.group(1)} {m.group(2)} de {m.group(3)} {m.group(4)}"
    if (m := _PORCIENTO.search(linea)) is not None and re.search(r"[█▒░]", linea):
        return "descargando", min(1.0, int(m.group(1)) / 100), f"{m.group(1)} %"
    minuscula = linea.lower()
    if "iniciando la instalación" in minuscula or "starting package install" in minuscula or "instalando" in minuscula:
        return "instalando", None, "Instalando…"
    if "hash del instalador" in minuscula or "installer hash" in minuscula:
        return "verificando", None, "Verificando la descarga…"
    if "descargando" in minuscula or minuscula.strip().startswith("downloading"):
        return "descargando", 0.0, "Empezando la descarga…"
    return None


def _correr_con_progreso(argumentos: list[str], tiempo: int, paquete: str, indice: int = 1,
                         cantidad: int = 1, avisar_listo: bool = True) -> tuple[int, str]:
    """Como ``_correr``, pero leyendo la salida a medida que llega para avisar el progreso. ``avisar_listo=False``: el
    «Listo» lo da quien llama, después de comprobar que se instaló."""
    proceso = subprocess.Popen([ruta_winget(), *argumentos], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    limite = time.monotonic() + tiempo
    instala = argumentos[0] == "install"
    crudo, pendiente = bytearray(), ""
    ultimo: tuple | None = None

    def avisar(fase: str, fraccion: float | None, detalle: str) -> None:
        nonlocal ultimo
        clave = (fase, None if fraccion is None else round(fraccion * 100))
        if clave == ultimo:
            return
        ultimo = clave
        try:
            al_progreso({"paquete": paquete, "fase": fase, "fraccion": fraccion, "detalle": detalle,
                         "indice": indice, "cantidad": cantidad, "instalar": instala})
        except Exception:
            logging.debug("No se pudo avisar el progreso de winget.", exc_info=True)

    avisar("preparando", None, "Preparando…")
    try:
        while True:
            if time.monotonic() > limite:
                proceso.kill()
                raise subprocess.TimeoutExpired(argumentos, tiempo)
            bloque = proceso.stdout.read1(4096) if hasattr(proceso.stdout, "read1") else proceso.stdout.read(4096)
            if not bloque:
                break
            crudo += bloque
            pendiente += bloque.decode("utf-8", "replace")
            *trozos, pendiente = re.split(r"[\r\n]", pendiente)
            for trozo in trozos:
                if (progreso := interpretar_progreso(trozo)) is not None:
                    avisar(*progreso)
        proceso.wait(timeout=max(1.0, limite - time.monotonic()))
    finally:
        if proceso.poll() is None:
            proceso.kill()
    texto = limpiar(crudo.decode("utf-8", "replace"))
    if proceso.returncode == 0 and not avisar_listo:
        return proceso.returncode, texto
    avisar("terminado" if proceso.returncode == 0 else "error", 1.0 if proceso.returncode == 0 else None,
           "Listo" if proceso.returncode == 0 else motivo_fallo(paquete, proceso.returncode, texto).replace(
               " pude actualizar ", " pude instalar " if instala else " pude actualizar ").replace(
               " pudo actualizar ", " pudo instalar " if instala else " pudo actualizar "))
    return proceso.returncode, texto


def _correr(argumentos: list[str], tiempo: int) -> tuple[int, str]:
    salida = subprocess.run(
        [ruta_winget(), *argumentos], capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=tiempo, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False,
    )
    return salida.returncode, limpiar(salida.stdout or "")


def limpiar(texto: str) -> str:
    """Sin barras de progreso: de cada línea queda lo que hay después del último retorno de carro."""
    lineas = []
    for linea in texto.replace("\r\n", "\n").split("\n"):
        linea = linea.split("\r")[-1].rstrip()
        if linea.strip() in {"-", "\\", "|", "/"} or re.fullmatch(r"\s*[█▒░\s]+.*\d+\s*(?:%|[KMG]?B\s*/.*)", linea):
            continue
        lineas.append(linea)
    return "\n".join(lineas)


def tabla(texto: str) -> list[dict[str, str]]:
    """Las filas de una tabla de winget, por la posición de las columnas del encabezado."""
    lineas = texto.split("\n")
    for i, linea in enumerate(lineas):
        if i and re.fullmatch(r"-{10,}", linea.strip()):
            encabezado = lineas[i - 1]
            break
    else:
        return []
    columnas = [(m.group(), m.start()) for m in re.finditer(r"\S+", encabezado)]
    filas = []
    for linea in lineas[i + 1:]:
        if not linea.strip() or re.fullmatch(r"-{10,}", linea.strip()) or re.match(r"^\d+ (?:actualizaci|upgrade|paquete)", linea):
            continue
        fila = {}
        for j, (nombre, inicio) in enumerate(columnas):
            fin = columnas[j + 1][1] if j + 1 < len(columnas) else None
            fila[_clave_columna(nombre)] = linea[inicio:fin].strip() if len(linea) > inicio else ""
        filas.append(fila)
    return filas


def _clave_columna(nombre: str) -> str:
    normal = _normal(nombre)
    return {"nombre": "nombre", "name": "nombre", "id": "id", "version": "version", "disponible": "disponible",
            "available": "disponible", "origen": "origen", "source": "origen", "coincidencia": "coincidencia",
            "match": "coincidencia"}.get(normal, normal)


def _normal(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto.casefold())
    return " ".join(re.sub(r"[^\w\s.]", " ", "".join(c for c in texto if not unicodedata.combining(c))).split())


def _paquetes(filas: list[dict[str, str]]) -> list[Paquete]:
    return [Paquete(f.get("nombre", ""), f.get("id", ""), f.get("version", ""), f.get("disponible", ""),
                    f.get("coincidencia", "")) for f in filas if f.get("id")]


def buscar(query: str) -> list[Paquete]:
    _codigo, texto = _correr(["search", "--query", query, *ORIGEN, *COMUNES], TIEMPO_BUSCAR)
    return _paquetes(tabla(texto))


def ordenar(paquetes: list[Paquete], nombre: str) -> list[Paquete]:
    """Para mostrar los resultados: primero el que se llama así, después los que empiezan igual y al final las versiones de prueba."""
    clave = _normal(nombre)
    return sorted(paquetes, key=lambda p: (
        bool(_PRUEBA.search(f"{p.nombre} {p.id}")) and not _PRUEBA.search(nombre),
        clave not in (_normal(p.id), _normal(p.nombre)) and _normal(p.coincidencia) != f"moniker {clave}",
        not _normal(p.nombre).startswith(clave), clave not in _normal(p.nombre)))


def elegir(paquetes: list[Paquete], nombre: str) -> Paquete:
    """El paquete que se pidió, o LookupError si no hay o es ambiguo (con las opciones)."""
    clave = _normal(nombre)
    if not paquetes:
        raise LookupError(f"No encontré «{nombre}» en winget.")
    exactos = [p for p in paquetes if _normal(p.id) == clave or _normal(p.nombre) == clave
               or _normal(p.coincidencia) == f"moniker {clave}"]
    if len(exactos) == 1:
        return exactos[0]
    empiezan = [p for p in paquetes if _normal(p.nombre).startswith(clave)]
    estables = [p for p in empiezan if not _PRUEBA.search(f"{p.nombre} {p.id}")]
    for grupo in (empiezan, estables):
        if len(grupo) == 1:
            return grupo[0]
    if len(paquetes) == 1:
        return paquetes[0]
    opciones = "; ".join(f"{p.nombre} ({p.id})" for p in (exactos or empiezan or paquetes)[:4])
    raise LookupError(f"Hay varios parecidos a «{nombre}»: {opciones}. Decime cuál, por ejemplo con su Id.")


_PRUEBA = re.compile(r"\b(?:nightly|beta|preview|insider|dev|canary|alpha|rc|portable)\b", re.IGNORECASE)


def buscar_programas(query: str) -> str:
    """Handler de ``search_programs``."""
    paquetes = buscar(query)
    if not paquetes:
        return f"No encontré «{query}» en winget."
    return "En winget encontré: " + "; ".join(f"{p.nombre} ({p.id}, versión {p.version or '?'})" for p in paquetes[:6]) + "."


def instalar(name: str) -> str:
    """Handler de ``install_program``."""
    paquete = elegir(buscar(name), name)
    codigo, texto = _correr_con_progreso(["install", "--id", paquete.id, "--exact", *ORIGEN, "--silent",
                                          "--accept-package-agreements", *COMUNES], TIEMPO_INSTALAR, paquete.nombre)
    if codigo == 0 or "instalado correctamente" in texto.lower() or "successfully installed" in texto.lower():
        return f"Instalé {paquete.nombre} ({paquete.version or 'última versión'})."
    if "ya está instalado" in texto.lower() or "already installed" in texto.lower():
        return f"{paquete.nombre} ya estaba instalado."
    raise RuntimeError(f"winget no pudo instalar {paquete.nombre} (código {codigo}). {_ultima_linea(texto)}")


def instalados(name: str) -> list[Paquete]:
    _codigo, texto = _correr(["list", "--query", name, *COMUNES], TIEMPO_BUSCAR)
    return _paquetes(tabla(texto))


def desinstalar(name: str) -> str:
    """Handler de ``uninstall_program``."""
    paquete = elegir(instalados(name), name)
    codigo, texto = _correr(["uninstall", "--id", paquete.id, "--exact", "--silent", *COMUNES], TIEMPO_INSTALAR)
    if codigo == 0 or "desinstalado correctamente" in texto.lower() or "successfully uninstalled" in texto.lower():
        return f"Desinstalé {paquete.nombre}."
    raise RuntimeError(f"winget no pudo desinstalar {paquete.nombre} (código {codigo}). {_ultima_linea(texto)}")


_pendientes_vistos: list[str] = []  # los Id de la última lista, para avisar antes de «actualizar todo»


def actualizaciones() -> list[Paquete]:
    _codigo, texto = _correr(["upgrade", *ORIGEN, *COMUNES], TIEMPO_BUSCAR)
    pendientes = [p for p in _paquetes(tabla(texto)) if p.disponible]
    _pendientes_vistos[:] = [p.id for p in pendientes]
    return pendientes


def version_instalada(identificador: str) -> str:
    """La que Windows tiene anotada ahora («» si no se pudo leer)."""
    _codigo, texto = _correr(["list", "--id", identificador, "--exact", *COMUNES], TIEMPO_BUSCAR)
    return next((p.version for p in _paquetes(tabla(texto)) if p.id.casefold() == identificador.casefold()), "")


def listar_actualizaciones() -> str:
    """Handler de ``list_program_updates``."""
    paquetes = actualizaciones()
    if not paquetes:
        return "Tus programas de winget están al día."
    return (f"Hay {len(paquetes)} con actualización: "
            + "; ".join(f"{p.nombre} ({p.version} → {p.disponible})" for p in paquetes[:12]) + ".")


def actualizar(name: str = "all") -> str:
    """Handler de ``update_programs``: un programa o «all»."""
    if _normal(name) in TODOS:
        pendientes = actualizaciones()
        if not pendientes:
            return "No había nada para actualizar."
        hechos, fallidos = [], []
        for indice, paquete in enumerate(pendientes, 1):
            codigo, _texto = _actualizar_uno(paquete, indice, len(pendientes))
            (hechos if codigo == 0 else fallidos).append(paquete.nombre)
        texto = f"Actualicé {len(hechos)}: {', '.join(hechos)}." if hechos else "No pude actualizar ninguno."
        if fallidos:
            texto += f" Fallaron: {', '.join(fallidos)} (el motivo está en la tarjeta de cada uno, en Programas)."
        return texto
    # 2026-12-10: «actualiza Claude» elegía entre TODOS los pendientes (Git, G HUB…) y respondía «hay varios
    # parecidos a claude» con programas que no tenían nada que ver. Ahora solo los que se llaman así; si no
    # hay ninguno pendiente, se busca entre los instalados para decir que ya está al día.
    pendientes = [p for p in actualizaciones() if _se_llama(p, name)]
    if pendientes:
        paquete = elegir(pendientes, name)
    else:
        try:
            paquete = elegir(instalados(name), name)
        except LookupError as error:
            if str(error).startswith("No encontré"):
                raise LookupError(f"No encontré «{name}» entre los programas instalados que maneja winget.") from error
            raise
        if not paquete.disponible:
            return f"{paquete.nombre} ya está en la última versión ({paquete.version})." if paquete.version else \
                f"{paquete.nombre} ya está en la última versión."
    codigo, texto = _actualizar_uno(paquete)
    if codigo == 0:
        version = texto or paquete.disponible
        return (f"Actualicé {paquete.nombre}" + (f" a la {version}." if version else ".")
                + (" Quedó abierto: si no lo usás, cerralo desde la bandeja." if paquete.id.casefold() == GHUB else ""))
    if "no se encontr" in texto.lower() or "no applicable" in texto.lower() or "no hay" in texto.lower():
        return f"{paquete.nombre} ya está en la última versión."
    raise RuntimeError(motivo_fallo(paquete.nombre, codigo, texto))


def _actualizar_uno(paquete: Paquete, indice: int = 1, cantidad: int = 1) -> tuple[int, str]:
    """Corre la actualización y comprueba que haya cambiado la versión: (0, la versión nueva), (código, lo que dijo) o
    (``SIN_CAMBIO``, el motivo)."""
    def avisar(texto: str, fase: str = "preparando", fraccion: float | None = None) -> None:
        al_progreso({"paquete": paquete.nombre, "fase": fase, "fraccion": fraccion, "detalle": texto, "indice": indice, "cantidad": cantidad})

    clave = paquete.id.casefold()
    reiniciada = clave == OBS and soltar_gancho_obs(avisar)
    prendido = clave == GHUB and _prender_servicio_ghub(avisar)
    andaban = _docker_andando() if clave == DOCKER else None
    try:
        codigo, texto = _correr_con_progreso(["upgrade", "--id", paquete.id, "--exact", *ORIGEN, "--silent", "--accept-package-agreements", *COMUNES],
                                             TIEMPO_INSTALAR, paquete.nombre, indice, cantidad, False)
        if codigo == 0:
            # 2026-12-31: G HUB decía «Listo» y seguía en la lista: su instalador termina bien aunque no instale nada.
            nueva = _terminar_ghub(paquete, avisar) if clave == GHUB else _version_nueva(paquete, ESPERA_VERSION, avisar)
            if nueva is not None:
                texto = nueva
                avisar("Listo", "terminado", 1.0)
                try:
                    al_actualizar(paquete.nombre, paquete.version, nueva or paquete.disponible)
                except Exception:
                    logging.exception("No se pudo anotar la actualización de %s.", paquete.nombre)
            else:
                codigo, texto = SIN_CAMBIO, _sin_cambio(paquete)
                avisar(texto, "error")
    finally:
        if prendido:
            _apagar_servicio_ghub()
        if andaban is not None:
            _volver_a_abrir_docker(andaban)
    if reiniciada:
        import threading

        import jarvis_agent

        # El modelo vuelve a la placa solo: la próxima pregunta no espera la carga.
        threading.Thread(target=jarvis_agent.precargar_modelo, name="JarvisPrecargaTrasOBS", daemon=True).start()
    return codigo, texto


SIN_CAMBIO = -1  # el instalador terminó bien, pero la versión es la misma
ESPERA_VERSION, ESPERA_GHUB = 20, 600  # s: G HUB la baja y la instala su servicio, cuando el instalador ya terminó


def _version_nueva(paquete: Paquete, espera: float, avisar) -> str | None:
    """La versión que quedó («» si no se puede saber) o ``None`` si pasó ``espera`` y sigue la de antes."""
    if not paquete.version:
        return ""  # sin saber la de antes no se puede comparar
    limite, aviso = time.monotonic() + espera, time.monotonic() + 3
    while True:
        ahora = version_instalada(paquete.id)
        if ahora and ahora != paquete.version:
            return ahora
        if time.monotonic() >= limite:
            return None if ahora else ""  # no se pudo leer: no se acusa una falla sin verla
        if time.monotonic() >= aviso:
            avisar("Terminando de instalar…", "instalando")
        time.sleep(3)


def _sin_cambio(paquete: Paquete) -> str:
    texto = f"El instalador de {paquete.nombre} terminó sin errores, pero sigue la versión {paquete.version}."
    return texto + (" Probá desde G HUB: Configuración → Buscar actualizaciones." if paquete.id.casefold() == GHUB else
                    " Puede faltar reiniciar la PC, o que haya que actualizarlo desde el propio programa.")


# 2026-12-31: el usuario tenía desactivado el servicio que actualiza G HUB (con Jarvis, 2026-11-30) y su instalador le pasa
# el trabajo a él: terminaba «bien» en 4 s sin instalar nada. Se prende solo mientras dura la actualización.
GHUB, SERVICIO_GHUB = "logitech.ghub", "LGHUBUpdaterService"


# 2026-12-31: su instalador cierra Docker Desktop y no lo vuelve a abrir: Frigate y la voz de Docker quedaban apagados.
DOCKER = "docker.dockerdesktop"


def _docker_andando() -> list[str] | None:
    """Los contenedores que andan; ``None`` si Docker está cerrado (y entonces no hay que abrirlo después)."""
    import jarvis_docker
    import jarvis_docker_claude_juego

    if not jarvis_docker_claude_juego.docker_abierto():
        return None
    try:
        return jarvis_docker._docker("ps", "--format", "{{.Names}}", timeout=30).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return []


def _volver_a_abrir_docker(contenedores: list[str]) -> None:
    import jarvis_docker_claude_juego

    try:
        if not jarvis_docker_claude_juego.docker_abierto():
            reabrir_docker(contenedores)
    except Exception:
        logging.exception("No se pudo volver a abrir Docker después de actualizarlo.")


CARPETA_GHUB = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "LGHUB"
PROXIMA_GHUB = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "LGHUB" / "next.json"


def _terminar_ghub(paquete: Paquete, avisar) -> str | None:
    """Lo que falta cuando su instalador ya «terminó»: el servicio baja la versión nueva (~350 MB) y G HUB la instala **al
    abrirse**. 2026-12-31: con G HUB cerrado quedaba bajada, esperando, y Jarvis decía «Terminando de instalar» por diez minutos."""
    limite, avisado = time.monotonic() + ESPERA_GHUB, ""
    while time.monotonic() < limite:
        ahora = version_instalada(paquete.id)
        if ahora and ahora != paquete.version:
            time.sleep(ASENTAR_GHUB)  # recién ahí termina de anotar su servicio: apagarlo antes no servía
            return ahora
        if not avisado:
            avisar(avisado := "Descargando la versión nueva…", "instalando")
        elif avisado.startswith("Descargando") and _ghub_descargado():
            avisar(avisado := "Instalando: G HUB se abre solo para terminar…", "instalando")
            _abrir_ghub()
        time.sleep(3)
    return None


ASENTAR_GHUB = 20  # s


def _ghub_descargado() -> bool:
    """La versión que sigue está bajada entera."""
    import json

    try:
        proxima = json.loads(PROXIMA_GHUB.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False  # todavía la está escribiendo
    partes = proxima.get("depots") or []
    return bool(proxima.get("version") and partes) and all(p.get("state") == "PRESENT" for p in partes)


def _abrir_ghub() -> None:
    """Lo abre (si estaba abierto, lo reinicia: la versión nueva se instala al arrancar), sin permisos de administrador."""
    import psutil

    for proceso in psutil.process_iter(["name"]):
        if (proceso.info.get("name") or "").casefold() in ("lghub.exe", "lghub_agent.exe", "lghub_system_tray.exe"):
            try:
                proceso.kill()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
    logging.info("winget: abro G HUB para que instale la versión que ya bajó.")
    subprocess.Popen(["explorer.exe", str(CARPETA_GHUB / "lghub.exe")], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _servicio_ghub_desactivado() -> bool:
    try:
        import psutil

        return psutil.win_service_get(SERVICIO_GHUB).start_type() == "disabled"
    except Exception:  # no está instalado, o Windows no lo deja leer
        return False


def _prender_servicio_ghub(avisar) -> bool:
    """True si estaba desactivado y quedó andando (después hay que volver a desactivarlo)."""
    if not _servicio_ghub_desactivado():
        return False
    import jarvis_sistema_avanzado as sistema

    avisar("Prendiendo el servicio que actualiza G HUB…")
    try:
        sistema._powershell(f"Set-Service -Name '{SERVICIO_GHUB}' -StartupType Manual -ErrorAction Stop; Start-Service -Name '{SERVICIO_GHUB}' -ErrorAction Stop", 60)
    except (RuntimeError, OSError, subprocess.SubprocessError):
        logging.warning("winget: no pude prender el servicio de G HUB.", exc_info=True)
    logging.info("winget: servicio de G HUB prendido para actualizarlo.")
    return True


def _apagar_servicio_ghub() -> None:
    """Como lo tenía el usuario: desactivado. (El instalador lo puede haber dejado en automático.)"""
    import jarvis_sistema_avanzado as sistema

    for orden in (f"Set-Service -Name '{SERVICIO_GHUB}' -StartupType Disabled -ErrorAction Stop", f"Stop-Service -Name '{SERVICIO_GHUB}' -Force -ErrorAction Stop"):
        try:
            sistema._powershell(orden, 60)
        except (RuntimeError, OSError, subprocess.SubprocessError):
            logging.warning("winget: no pude volver a desactivar el servicio de G HUB.", exc_info=True)
    logging.info("winget: servicio de G HUB desactivado de nuevo.")


# 2026-12-31: OBS no se actualizaba (código de salida 6: en uso) con OBS cerrado. Su gancho para capturar juegos se mete en
# todo lo que usa la placa con Vulkan, y Ollama lo tenía cargado desde que arrancó la PC.
OBS = "obsproject.obsstudio"
GANCHOS_OBS = ("graphics-hook64.dll", "graphics-hook32.dll", "obs-virtualcam-module64.dll", "obs-virtualcam-module32.dll")


def programas_con(bibliotecas) -> list[str]:
    """Los programas que tienen cargada alguna de esas DLL (``tasklist /m``)."""
    import csv

    nombres: list[str] = []
    for dll in bibliotecas:
        try:
            salida = subprocess.run(["tasklist", "/m", dll, "/fo", "csv", "/nh"], capture_output=True, text=True, encoding="oem", errors="replace",
                                    timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False).stdout
        except (OSError, subprocess.SubprocessError):
            logging.warning("winget: no pude ver quién usa %s.", dll)
            continue
        nombres += [fila[0] for fila in csv.reader(salida.splitlines()) if len(fila) >= 3]
    return list(dict.fromkeys(nombres))


def soltar_gancho_obs(avisar=lambda _texto: None) -> bool:
    """Si Ollama tiene tomado el gancho de OBS, lo reinicia sin él. True si lo reinició."""
    if not any(n.casefold().startswith("ollama") for n in programas_con(GANCHOS_OBS)):
        return False
    import jarvis_ollama_gpu

    logging.info("winget: Ollama tiene cargado el gancho de OBS; lo reinicio sin él para poder actualizar OBS.")
    avisar("Reiniciando la IA: tenía tomado un archivo de OBS…")
    if not jarvis_ollama_gpu.reiniciar_ollama():
        logging.error("winget: Ollama no volvió a responder tras reiniciarlo.")
    return True


def aviso_propio(nombre: str) -> str:
    """Lo que hay que saber antes de autorizar la actualización de ese programa (o de todos los de la última lista)."""
    ids = {i.casefold() for i in _pendientes_vistos} if _normal(nombre) in TODOS else {nombre.strip().casefold()}
    avisos = []
    if OBS in ids:
        avisos.append("Para OBS, reinicia unos segundos la IA (Ollama), que tiene tomado un archivo suyo.")
    if DOCKER in ids:
        avisos.append("Docker se cierra mientras se actualiza: unos minutos sin cámaras grabando. Después lo vuelvo a abrir.")
    if GHUB in ids:
        avisos.append("G HUB se abre solo para terminar de instalarse." + (
            " Mientras tanto prende el servicio que lo actualiza (lo tenés desactivado) y al terminar lo vuelve a desactivar." if _servicio_ghub_desactivado() else ""))
    return " ".join(avisos)


def _se_llama(paquete: Paquete, nombre: str) -> bool:
    clave = _normal(nombre)
    return bool(clave) and (clave in _normal(paquete.nombre) or clave in _normal(paquete.id))


def motivo_fallo(nombre: str, codigo: int, texto: str) -> str:
    """El error de winget en palabras de cualquiera (y qué hacer)."""
    if codigo == SIN_CAMBIO:
        return texto  # ya está explicado
    minuscula = texto.lower()
    if "tecnología de instalación" in minuscula or "install technology" in minuscula or codigo == 2316632206:
        # 2026-11-20: Epic Online Services: la versión nueva usa otro tipo de instalador.
        return (f"{nombre} no se puede actualizar con winget: la versión nueva usa otro tipo de instalador. "
                "Actualizalo desde su propio programa (o desinstalalo e instalalo de nuevo).")
    if abiertos := quien_lo_usa(texto):
        return f"No pude actualizar {nombre}: lo está{'n' if len(abiertos) > 1 else ''} usando {_y(abiertos)}. Cerralo{'s' if len(abiertos) > 1 else ''} y probá de nuevo."
    if "en uso" in minuscula or "in use" in minuscula or "cerr" in minuscula and "aplicaci" in minuscula:
        return f"No pude actualizar {nombre}: está abierto. Cerralo y probá de nuevo."
    if codigo in EN_USO:
        abiertos = programas_con(GANCHOS_OBS) if nombre.casefold().startswith("obs") else []
        return f"No pude actualizar {nombre}: " + (f"lo está{'n' if len(abiertos) > 1 else ''} usando {_y(abiertos)}. Cerralo{'s' if len(abiertos) > 1 else ''}"
                                                   if abiertos else "está abierto, u otro programa usa sus archivos. Cerralo") + " y probá de nuevo."
    if _REGISTRO.search(texto):  # la ruta del registro no le dice nada a nadie: queda en el log
        logging.warning("winget: falló el instalador de %s (código %s). %s", nombre, codigo, _ultima_linea(texto))
        return f"No pude actualizar {nombre}: su instalador falló (código {codigo}). Puede que esté abierto: cerralo y probá de nuevo."
    return f"winget no pudo actualizar {nombre} (código {codigo}). {_ultima_linea(texto)}"


# De winget: el paquete está en uso, un archivo está en uso, lo usa otra aplicación.
EN_USO = (0x8A150101, 0x8A150103, 0x8A150111)
_REGISTRO = re.compile(r"(?:registro del instalador[^:]*|installer log[^:]*):\s*(?P<ruta>[A-Za-z]:\\.+?\.log)", re.IGNORECASE)


def quien_lo_usa(texto: str, tope: int = 64_000) -> list[str]:
    """Los programas que el instalador pidió cerrar, según su propio registro (2026-12-31: Git decía solo «el registro del
    instalador está disponible en…» y adentro nombraba a ``bash.exe``)."""
    encontrado = _REGISTRO.search(texto)
    if encontrado is None:
        return []
    try:
        with open(encontrado["ruta"], "rb") as archivo:
            archivo.seek(0, 2)
            archivo.seek(max(0, archivo.tell() - tope))
            crudo = archivo.read()
    except OSError:
        return []
    registro = crudo.replace(b"\0", b"").decode("utf-8", "replace")
    nombres = re.findall(r"^\s*([\w .+()-]+\.exe) \(PID \d+\)", registro, re.MULTILINE)
    nombres += re.findall(r"RestartManager found an application using one of our files: (.+)", registro)
    return list(dict.fromkeys(n.strip() for n in nombres))[:4]


def _y(nombres: list[str]) -> str:
    return nombres[0] if len(nombres) == 1 else ", ".join(nombres[:-1]) + " y " + nombres[-1]


def _ultima_linea(texto: str) -> str:
    lineas = [l.strip() for l in texto.split("\n") if l.strip()]
    return lineas[-1][:200] if lineas else ""


# --- Frases directas ----------------------------------------------------------------------

_PREFIJO = r"^(?:(?:hey|oye)\s+)?(?:jarvis\s+)?(?:por\s+favor\s+)?"
_NO_ES_PROGRAMA = re.compile(r"^(?:el\s+)?windows$|\b(?:actualizaciones|windows\s+update|drivers?|controladores?|juego|mod)\b")
_INSTALAR = re.compile(_PREFIJO + r"(?:instala|instalame|baja\w*\s+e\s+instala)\w*\s+(?:el\s+programa\s+|la\s+app\s+)?(?P<n>.+)$")
_DESINSTALAR = re.compile(_PREFIJO + r"(?:desinstala\w*(?:\s+el\s+programa|\s+la\s+app)?|elimina\w*\s+el\s+programa|"
                          r"borra\w*\s+el\s+programa)\s+(?P<n>.+)$")
_LISTA = re.compile(_PREFIJO + r"(?:que|cuales)\s+programas\s+(?:tienen|hay\s+para\s+actualizar|necesitan)"
                    r"(?:\s+(?:actualizacion\w*|actualizar\w*))?$|" + _PREFIJO.lstrip("^") +
                    r"hay\s+actualizaciones\s+de\s+(?:los\s+)?programas$")
_TODO = re.compile(_PREFIJO + r"actualiza\w*\s+(?:todos\s+los\s+programas|todo\s+lo\s+de\s+winget|todos\s+mis\s+programas)$")
_UNO = re.compile(_PREFIJO + r"actualiza\w*\s+(?:el\s+programa\s+)?(?P<n>.+)$")


def detectar(texto: str) -> tuple[str, dict[str, object]] | None:
    consulta = _normal(texto or "").rstrip(".")
    if _LISTA.match(consulta):
        return ("list_program_updates", {})
    if _TODO.match(consulta):
        return ("update_programs", {"name": "all"})
    for patron, herramienta in ((_DESINSTALAR, "uninstall_program"), (_INSTALAR, "install_program")):
        if (m := patron.match(consulta)) is not None and not _NO_ES_PROGRAMA.search(m.group("n")):
            return (herramienta, {"name": m.group("n")[:80]})
    if (m := _UNO.match(consulta)) is not None and not _NO_ES_PROGRAMA.search(m.group("n")) \
            and not re.match(r"(?:la|el)\s+(?:pagina|pestana|lista|tele)", m.group("n")):
        return ("update_programs", {"name": m.group("n")[:80]})
    return None
