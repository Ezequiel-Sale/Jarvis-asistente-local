"""Las luces de los ventiladores de la PC, como un foco más de AURA (2026-12-21, pedido del usuario).

Sin Tkinter. Los ventiladores cuelgan de una controladora (Sentey GS-1000) cuyo cable de sincronización va al conector
ARGB **D_LED1** de la placa madre Gigabyte. Jarvis le habla por USB (HID) al chip de luces de la placa (ITE IT5702,
«RGB Fusion 2»), con el mismo protocolo que usa OpenRGB. La controladora tiene que estar en modo placa madre (botón
«On M/B» de su control remoto) y repite la señal: todos los ventiladores muestran lo mismo.

- ``Placa``: el chip. Un color fijo lo hace él solo (``fijo``); los efectos, la música y el juego se le mandan LED por
  LED (``tira``, ~20 ms por cuadro). Nunca se le pide guardar: al cortar la energía vuelve a las luces de fábrica.
- ``Motor``: el hilo que dibuja. Es el único que toca la placa. Guarda el estado con los mismos puntos de datos (DP) de un
  foco Tuya (20 encendido, 21 modo, 22 brillo, 23 temperatura, 24 color, 25 escena, 26 temporizador, 28 en vivo).
- ``Dispositivo``: se usa igual que un ``tinytuya.BulbDevice``, así el control, las escenas, la música, el juego y el
  vigilante de ``jarvis_focos*`` sirven sin cambios.

El último estado queda en ``ventiladores.json`` y se repone al arrancar Jarvis y al volver de una suspensión. Mientras
siguen la música o un juego (``set_socketPersistent``) lo que se les manda no pisa ese estado: al soltarlos, vuelve.
"""

from __future__ import annotations

import colorsys
import json
import logging
import math
import struct
import threading
import time
from pathlib import Path

import jarvis_core

ID = "ventiladores-pc"
NOMBRE, LUGAR = "Ventiladores PC", "Torre"

# --- La placa --------------------------------------------------------------------------------------------------
FABRICANTE, PRODUCTO = 0x048D, 0x5702
PAGINA, USO = 0xFF89, 0xCC
INFORME = 0xCC
CONECTOR = 0x25  # D_LED1: efectos del chip
CONECTOR_LED = 0x58  # D_LED1: LED por LED
LED_POR_ENVIO = 19
LEDS = 3 * LED_POR_ENVIO  # la controladora repite la señal: con esto se llena cualquier ventilador
ARO = 16  # cada cuántos LED se repite el dibujo: una vuelta de un ventilador
CUADROS_POR_SEGUNDO = 25
REINTENTO_S = 5
ESPERA_ORDEN_S = 4
SUSPENSION_S = 20  # el reloj saltó más que esto: la PC estuvo suspendida
REINICIAR_CHIP_S = 15  # sin responder tanto tiempo: se reinicia el chip, no solo la conexión
REINICIAR_CHIP_CADA_S = 600
GRACIA_PRENDER_S = 0.04  # «prender» y «en rojo» llegan por separado: sin esto se veía un instante el color de antes
GRACIA_SOLTAR_S = 0.3  # al soltar la música para darle otra orden, tampoco

RGB = tuple[int, int, int]
NEGRO: RGB = (0, 0, 0)


class PlacaNoEncontrada(RuntimeError):
    pass


def _buscar_placa() -> bytes | None:
    import hid

    for dato in hid.enumerate(FABRICANTE, PRODUCTO):
        if dato["usage_page"] == PAGINA and dato["usage"] == USO:
            return dato["path"]
    return None


def presente() -> bool:
    """¿La placa madre tiene el chip de luces que Jarvis sabe manejar?"""
    try:
        return _buscar_placa() is not None
    except Exception:
        logging.debug("No se pudo buscar el chip de luces de la placa.", exc_info=True)
        return False


def reiniciar_chip() -> bool:
    """Le pide a Windows que reinicie el dispositivo USB del chip (como desenchufarlo y enchufarlo).

    2026-12-27: el chip dejó de contestar en medio de la noche («Uno de los dispositivos conectados al sistema no
    funciona»); reabrir la conexión cada 5 s durante 8 horas no lo recuperó. Hace falta ser administrador."""
    import subprocess

    resultado = subprocess.run(
        ["pnputil", "/restart-device", "/deviceid", f"USB\\VID_{FABRICANTE:04X}&PID_{PRODUCTO:04X}"],
        capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
    texto = " ".join((resultado.stdout or b"").decode("oem", errors="replace").split())
    logging.info("Ventiladores: reinicié el chip de luces (código %d): %s", resultado.returncode, texto[-200:])
    return resultado.returncode == 0


def _abrir_hid():
    import hid

    ruta_hid = _buscar_placa()
    if ruta_hid is None:
        raise PlacaNoEncontrada("no encuentro el chip de luces de la placa madre")
    aparato = hid.device()
    aparato.open_path(ruta_hid)
    return aparato


class Placa:
    def __init__(self, abrir=_abrir_hid) -> None:
        self._abrir = abrir
        self._hid = None
        self._directo = False  # LED por LED; si no, el color lo hace el chip
        self._orden = (1, 0, 2)  # en qué byte van el rojo, el verde y el azul de cada LED

    @property
    def abierta(self) -> bool:
        return self._hid is not None

    def abrir(self) -> None:
        if self._hid is not None:
            return
        self._hid = self._abrir()
        try:
            self._mandar(bytes([INFORME, 0x60]))
            datos = bytes(self._hid.get_feature_report(INFORME, 64))
            if b"GIGABYTE" not in datos[12:44]:
                raise PlacaNoEncontrada("el chip de luces de la placa no es el que conozco")
            azul, verde, rojo = datos[44:47]
            if sorted((rojo, verde, azul)) == [0, 1, 2]:
                self._orden = (rojo, verde, azul)
            self._directo = False
            self._mandar(bytes([INFORME, 0x31, 0]))  # sin el efecto «al ritmo» del propio chip
            self._mandar(bytes([INFORME, 0x32, 0]))
        except Exception:
            self.cerrar()
            raise

    def cerrar(self) -> None:
        aparato, self._hid = self._hid, None
        if aparato is not None:
            try:
                aparato.close()
            except Exception:
                logging.debug("No se pudo cerrar el chip de luces.", exc_info=True)

    def _mandar(self, datos: bytes) -> None:
        if self._hid.send_feature_report(datos + bytes(64 - len(datos))) != 64:
            raise OSError("la placa madre no aceptó la orden de luces")

    def fijo(self, color: RGB) -> None:
        """Un solo color; lo mantiene el chip, sin que haya que mandarle nada más."""
        if self._directo:
            self._mandar(bytes([INFORME, 0x32, 0]))
            self._directo = False
        rojo, verde, azul = color
        self._mandar(struct.pack("<BBIIBBBBIIHHHHBBBB", INFORME, CONECTOR, 1 << (CONECTOR - 0x20), 0, 0, 1, 100, 0,
                                 rojo << 16 | verde << 8 | azul, 0, 0, 1200, 200, 200, 0, 0, 1, 0))
        self._mandar(bytes([INFORME, 0x28, 0xFF]))

    def tira(self, aro: list[RGB]) -> None:
        """Un color por LED; ``aro`` se repite a lo largo de la tira."""
        datos = bytearray(LEDS * 3)
        for i in range(LEDS):
            for lugar, valor in zip(self._orden, aro[i % len(aro)]):
                datos[i * 3 + lugar] = valor
        for desde in range(0, len(datos), LED_POR_ENVIO * 3):
            tramo = bytes(datos[desde:desde + LED_POR_ENVIO * 3])
            self._mandar(struct.pack("<BBHB", INFORME, CONECTOR_LED, desde, len(tramo)) + tramo)
        if not self._directo:
            self._mandar(bytes([INFORME, 0x32, 1]))  # que el chip deje de pisarlo con su efecto
            self._directo = True
            time.sleep(0.05)


# --- Colores ----------------------------------------------------------------------------------------------------
def _de_hsv(h: float, s: float, v: float) -> RGB:
    """H en grados; S y V de 0 a 1."""
    r, g, b = colorsys.hsv_to_rgb((h % 360) / 360, max(0.0, min(1.0, s)), max(0.0, min(1.0, v)))
    return round(r * 255), round(g * 255), round(b * 255)


def _de_hex(hsv: str) -> RGB:
    """«HHHHSSSSVVVV», como el DP 24. El mínimo de un foco (10 de 1000) acá es apenas visible."""
    return _de_hsv(int(hsv[0:4], 16), int(hsv[4:8], 16) / 1000, int(hsv[8:12], 16) / 1000)


def blanco(brillo: float, temperatura: float) -> RGB:
    """Brillo y temperatura de 0 a 1 (0 cálido, 1 frío). El blanco puro de estos LED tira a azul."""
    calido, frio = (255, 140, 45), (235, 240, 255)
    return tuple(round((c + (f - c) * temperatura) * brillo) for c, f in zip(calido, frio))


def _entre(a: RGB, b: RGB, cuanto: float) -> RGB:
    return tuple(round(x + (y - x) * cuanto) for x, y in zip(a, b))


# Por cada LED (el 0, arriba): a qué velocidad recorre la escena y cuánto está corrido.
_ALTURA = [(1 + math.cos(2 * math.pi * led / ARO)) / 2 for led in range(ARO)]  # 1 arriba, 0 abajo
_RECORRIDOS = {
    "gira": [(1, led / ARO) for led in range(ARO)],
    "late": [(1, 0.0)],
    "sube": [(1, -0.7 * alto) for alto in _ALTURA],
    "baja": [(1.6, 0.7 * alto) for alto in _ALTURA],
    "chispea": [((1, 2, 1.5, 2.5)[led % 4], led * 7 % ARO / ARO) for led in range(ARO)],
}


class Escena:
    """Una escena del DP 25 (``jarvis_focos.datos_escena``) dibujada en el aro. Un foco entero cambia de color; acá los
    pasos de la escena se reparten en la vuelta y giran, o se mueven como diga ``jarvis_focos.MOVIMIENTOS``."""

    def __init__(self, datos: str) -> None:
        self.pasos: list[RGB] = []
        self.salta, tonos = False, set()
        duran: list[float] = []
        for i in range(2, len(datos) - 25, 26):
            paso = datos[i:i + 26]
            duran.append(0.35 + 0.03 * int(paso[0:2], 16))
            self.salta = paso[4:6] == "01"
            h, s, v = int(paso[6:10], 16), int(paso[10:14], 16), int(paso[14:18], 16)
            tonos.add(h if s or v else None)
            self.pasos.append(_de_hsv(h, s / 1000, v / 1000) if s or v
                              else blanco(int(paso[18:22], 16) / 1000, int(paso[22:26], 16) / 1000))
        self.pasos = self.pasos or [NEGRO]
        # Un solo tono («respirar», «vela»): late el ventilador entero, no gira.
        import jarvis_focos  # él importa este módulo

        self.movimiento = jarvis_focos.movimiento(datos) or ("gira" if len(tonos) > 1 else "late")
        self.gira, self.recorrido = self.movimiento != "late", _RECORRIDOS[self.movimiento]
        self.vuelta_s = sum(duran) or 1.85
        # Dónde termina cada paso, de 0 a 1 en la vuelta.
        self.hasta = [sum(duran[:i + 1]) / self.vuelta_s for i in range(len(duran))] or [1.0]

    @property
    def quieta(self) -> bool:
        return len(set(self.pasos)) == 1

    def cuadro(self, t: float) -> list[RGB]:
        return [self._color((t / self.vuelta_s * rapidez + corrido) % 1) for rapidez, corrido in self.recorrido]

    def _color(self, lugar: float) -> RGB:
        """El de un punto de la vuelta (0 a 1)."""
        paso = next((i for i, hasta in enumerate(self.hasta) if lugar < hasta), len(self.pasos) - 1)
        desde = self.hasta[paso - 1] if paso else 0.0
        resto = 0.0 if self.salta else min(1.0, (lugar - desde) / (self.hasta[paso] - desde))
        return _entre(self.pasos[paso], self.pasos[(paso + 1) % len(self.pasos)], resto * resto * (3 - 2 * resto))


def recorridos_para_celular() -> dict[str, list]:
    return {nombre: [[rapidez, round(corrido, 4)] for rapidez, corrido in lista] for nombre, lista in _RECORRIDOS.items()}


def escena_para_celular(nombre: str) -> dict:
    """Lo que necesita la app para dibujar una escena en su ventilador (2026-12-28). ``lap``: lo que dura la vuelta con la
    velocidad en 1 y en 100; ``route``: cuál de ``recorridos_para_celular``."""
    import jarvis_focos

    lenta, rapida = (Escena(jarvis_focos.datos_escena(nombre, velocidad)) for velocidad in (1, 100))
    media = Escena(jarvis_focos.datos_escena(nombre))
    return {"steps": ["#%02x%02x%02x" % paso for paso in media.pasos], "until": [round(hasta, 4) for hasta in media.hasta],
            "jumps": media.salta, "lap": [round(lenta.vuelta_s, 2), round(rapida.vuelta_s, 2)], "route": media.movimiento}


def ecualizador(niveles: tuple[float, ...], tono: float, estilo: str) -> list[RGB]:
    """Las bandas de la música en el aro: los graves en un punto y los agudos en el opuesto, igual por los dos lados."""
    ultima = len(niveles) - 1
    colores = []
    for led in range(ARO):
        lugar = abs(2 * led / ARO - 1) * ultima
        banda = min(int(lugar), ultima - 1)
        nivel = niveles[banda] + (niveles[banda + 1] - niveles[banda]) * (lugar - banda)
        color = lugar / ultima * 280 if estilo == "espectro" else tono + lugar / ultima * 80
        colores.append(_de_hsv(color, 1, 0.04 + 0.96 * nivel ** 1.4))
    return colores


# --- El motor ---------------------------------------------------------------------------------------------------
DE_FABRICA = {"20": True, "21": "colour", "22": 1000, "23": 500, "24": "00f003e803e8", "25": "", "26": 0}


def ruta() -> Path:
    return Path(jarvis_core.APP_DIR) / "ventiladores.json"


class Motor:
    """Dibuja lo que se le pide. ``ordenar`` cambia el estado y espera a que la placa lo haya aceptado."""

    BAJA_POR_SEGUNDO = 2.6  # el ecualizador sube de golpe y cae parejo, como el de la vista

    def __init__(self, placa: Placa | None = None, reiniciar=reiniciar_chip) -> None:
        self.placa = placa or Placa()
        self._reiniciar = reiniciar
        self.al_fallar = None  # el chip no volvió ni reiniciándolo: para avisarle al usuario (lo pone la app)
        self.niveles = None  # con la música: de dónde sale el ecualizador (``SincroMusica.niveles``)
        self.estilo = "ritmo"
        self.al_cambiar = None  # se apagó solo (temporizador): lo pone la vista de Luces
        self.error: str | None = None
        self._cond = threading.Condition()
        self._hilo: threading.Thread | None = None
        self._base = dict(DE_FABRICA)
        self._apagar_a: float | None = None  # hora (time.time) del apagado programado
        self._leido = self._sin_guardar = False
        self._sesion: dict | None = None  # siguiendo la música o un juego
        self._duenio: object | None = None
        self._soltar_a: float | None = None
        self._pedida = self._hecha = self._fallida = 0
        self._no_antes = 0.0
        self._quiere = False  # hasta la primera orden no se toca nada
        self._fin = False
        # Solo del hilo:
        self._ultimo = None  # lo último que se mandó
        self._escena: tuple[str, Escena, float] | None = None
        self._mezcla: list[float] | None = None
        self._barras: list[float] = []
        self._cuadro_en = 0.0

    # --- Estado guardado ---
    def _leer(self) -> None:
        if self._leido:
            return
        self._leido = True
        try:
            datos = json.loads(ruta().read_text(encoding="utf-8"))
            guardado = datos["dps"]
            base = {k: type(v)(guardado.get(k, v)) for k, v in DE_FABRICA.items()}
            _de_hex(base["24"])
            Escena(base["25"])
            self._base.update(base)
            self._apagar_a = float(datos["apagar_a"]) if datos.get("apagar_a") else None
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            logging.warning("No se pudo leer ventiladores.json: los ventiladores arrancan en azul.", exc_info=True)

    def _guardar(self) -> None:
        with self._cond:
            if not self._sin_guardar:
                return
            self._sin_guardar = False
            datos = {"dps": dict(self._base), "apagar_a": self._apagar_a}
        try:
            archivo = ruta()
            temporal = archivo.with_suffix(".tmp")
            temporal.write_text(json.dumps(datos), encoding="utf-8")
            temporal.replace(archivo)
        except OSError:
            logging.warning("No se pudo guardar cómo quedaron los ventiladores.", exc_info=True)

    # --- Lo que piden los demás ---
    def _arrancar(self) -> None:
        self._leer()
        if self._hilo is None or not self._hilo.is_alive():
            self._fin = False
            self._hilo = threading.Thread(target=self._correr, name="JarvisVentiladores", daemon=True)
            self._hilo.start()

    def restaurar(self) -> None:
        """Al arrancar Jarvis: como estaban la última vez. Sin nada guardado, no se tocan."""
        if ruta().exists():
            self.ordenar({"20": None}, esperar=False)

    def ordenar(self, cambios: dict, *, duenio: object | None = None, esperar: bool = True, gracia: float = 0.0) -> dict:
        """``cambios``: DP → valor (None: el que ya tiene). Vacío: solo comprobar que la placa responda."""
        with self._cond:
            self._arrancar()
            en_sesion = duenio is not None and duenio is self._duenio
            for dp, valor in ((str(k), v) for k, v in cambios.items()):
                if valor is None:
                    continue
                if dp == "26":
                    self._apagar_a = time.time() + int(valor) if int(valor) > 0 else None
                    self._sin_guardar = True
                elif en_sesion:
                    self._en_sesion(dp, valor)
                elif dp in self._base:
                    if dp == "21" and valor == "scene" and self._base["21"] != "scene":
                        self._base["22"] = 1000  # el brillo era el del blanco
                    self._base[dp] = valor
                    self._sin_guardar = True
            if cambios:
                self._quiere = True
                if not en_sesion and set(cambios) != {"26"}:  # una orden a mano manda sobre lo que se estaba soltando
                    if self._soltar_a is not None:
                        self._sesion = self._soltar_a = None
                    self._no_antes = time.monotonic() + gracia if gracia else 0.0
            self._pedida += 1
            pedida = self._pedida
            self._cond.notify_all()
            if esperar and threading.current_thread() is not self._hilo:
                self._cond.wait_for(lambda: self._hecha >= pedida or self._fallida >= pedida, ESPERA_ORDEN_S)
                if self._hecha < pedida:
                    return {"Error": self.error or "la placa madre no contestó"}
        return {"dps": {}}

    def _en_sesion(self, dp: str, valor) -> None:
        if dp == "20":
            self._sesion["encendido"] = bool(valor)
        elif dp == "28":
            self._sesion["color"], self._sesion["suave"] = _de_hex(str(valor)[1:13]), str(valor)[0] != "0"
            self._sesion["tono"] = int(str(valor)[1:5], 16)
        elif dp == "24":
            self._sesion["color"], self._sesion["suave"] = _de_hex(str(valor)), False
            self._sesion["tono"] = int(str(valor)[0:4], 16)

    def empezar_sesion(self, duenio: object) -> None:
        with self._cond:
            self._leer()
            self._sesion = {"encendido": self._base["20"], "color": None, "suave": False, "tono": 200}
            self._duenio, self._soltar_a = duenio, None

    def terminar_sesion(self, duenio: object) -> None:
        with self._cond:
            if duenio is self._duenio:
                self._duenio = None
                self._soltar_a = time.monotonic() + GRACIA_SOLTAR_S
                self._pedida += 1
                self._cond.notify_all()

    def dps(self) -> dict:
        with self._cond:
            self._leer()
            restan = max(0, round(self._apagar_a - time.time())) if self._apagar_a else 0
            encendido = self._base["20"] if self._sesion is None else self._sesion["encendido"]
            return {**self._base, "20": encendido, "26": restan}

    def cerrar(self) -> None:
        """Al cerrar Jarvis: una escena no puede seguir sola, así que queda en su primer color."""
        hilo = self._hilo
        if hilo is None or not hilo.is_alive():
            return
        with self._cond:
            self._fin = True
            self._cond.notify_all()
        hilo.join(timeout=3)

    # --- El hilo ---
    def _correr(self) -> None:
        aviso = False
        proximo_intento, reloj = 0.0, time.time()
        desde = reinicio = 0.0  # cuándo dejó de responder y cuándo se lo reinició por última vez
        dicho = False
        while True:
            with self._cond:
                self._cond.wait_for(lambda: self._fin or self._pedida not in (self._hecha, self._fallida),
                                    self._espera(proximo_intento))
                if self._fin:
                    break
                pedida = self._pedida
                falta = self._no_antes - time.monotonic()
                if falta > 0:  # llega algo más enseguida
                    self._cond.wait_for(lambda: self._fin or self._no_antes == 0.0, falta)
                    pedida = self._pedida
                self._no_antes = 0.0
                if self._soltar_a is not None and time.monotonic() >= self._soltar_a:
                    self._sesion = self._soltar_a = None
            self._mirar_el_reloj()
            ahora = time.time()
            if abs(ahora - reloj) > SUSPENSION_S and self.placa.abierta:
                logging.info("Ventiladores: la PC estuvo suspendida; vuelvo a mandarles su color.")
                self.placa.cerrar()
            reloj = ahora
            try:
                self._pintar()
            except Exception as primero:
                self.placa.cerrar()  # la segunda vez, con la conexión nueva
                try:
                    self._pintar()
                except Exception as error:
                    self.placa.cerrar()
                    if not aviso:
                        logging.warning("Ventiladores: %s (antes: %s); lo reintento cada %d s.", error, primero, REINTENTO_S)
                    ahora_m = time.monotonic()
                    desde = desde if aviso else ahora_m
                    aviso, proximo_intento = True, ahora_m + REINTENTO_S
                    if (ahora_m - desde >= REINICIAR_CHIP_S and not isinstance(error, PlacaNoEncontrada)
                            and (not reinicio or ahora_m - reinicio >= REINICIAR_CHIP_CADA_S)):
                        reinicio = ahora_m
                        try:
                            self._reiniciar()
                        except Exception:
                            logging.warning("Ventiladores: no pude reiniciar el chip de luces.", exc_info=True)
                    elif reinicio and ahora_m - reinicio >= 2 * REINTENTO_S and not dicho:
                        dicho = True
                        self._avisar_falla()
                    with self._cond:
                        self.error, self._fallida = str(error), pedida
                        self._cond.notify_all()
                    continue
            if aviso:
                logging.info("Ventiladores: la placa madre volvió a responder.")
            aviso, dicho, proximo_intento, reinicio = False, False, 0.0, 0.0
            with self._cond:
                self.error, self._hecha = None, pedida
                self._cond.notify_all()
            self._guardar()
        try:
            if self.placa.abierta and self._quiere:
                self._sesion = None
                que, dato = self._que_mostrar(time.monotonic())
                self.placa.fijo(dato if que == "fijo" else dato[0])
        except Exception:
            logging.debug("Los ventiladores quedaron como estaban al cerrar.", exc_info=True)
        self.placa.cerrar()
        self._ultimo = None
        self._guardar()

    def _avisar_falla(self) -> None:
        logging.warning("Ventiladores: el chip de luces sigue sin responder después de reiniciarlo.")
        if callable(self.al_fallar):
            try:
                self.al_fallar("Las luces de los ventiladores no responden: se colgó el chip de la placa madre y reiniciarlo "
                               "no alcanzó. Apagá la PC, cortale la corriente 10 segundos y volvé a prenderla.")
            except Exception:
                logging.debug("No se pudo avisar la falla de los ventiladores.", exc_info=True)

    def _espera(self, proximo_intento: float) -> float:
        """Cuánto puede dormir el hilo si nadie le pide nada."""
        ahora = time.monotonic()
        if proximo_intento:
            return max(0.0, proximo_intento - ahora)
        espera = 5.0
        if self._soltar_a is not None:
            espera = min(espera, max(0.0, self._soltar_a - ahora))
        if self._apagar_a is not None:
            espera = min(espera, max(0.0, self._apagar_a - time.time()))
        if self._quiere and self._se_mueve():
            espera = min(espera, max(0.0, self._cuadro_en + 1 / CUADROS_POR_SEGUNDO - ahora))
        return espera

    def _se_mueve(self) -> bool:
        if self._sesion is not None:
            return self._sesion["encendido"] and (self.niveles is not None or self._mezcla is not None)
        return bool(self._base["20"] and self._base["21"] == "scene" and self._escena is not None
                    and not self._escena[1].quieta)

    def _mirar_el_reloj(self) -> None:
        with self._cond:
            if self._apagar_a is None or time.time() < self._apagar_a:
                return
            self._apagar_a, self._base["20"], self._sin_guardar, self._quiere = None, False, True, True
            if self._sesion is not None:
                self._sesion["encendido"] = False
        logging.info("Ventiladores: apagados por el temporizador.")
        if callable(self.al_cambiar):
            try:
                self.al_cambiar()
            except Exception:
                logging.debug("No se pudo avisar que se apagaron los ventiladores.", exc_info=True)

    def _pintar(self) -> None:
        nueva = not self.placa.abierta
        self.placa.abrir()
        if not self._quiere:
            return
        ahora = time.monotonic()
        with self._cond:
            cuadro = self._que_mostrar(ahora)
        self._cuadro_en = ahora
        if cuadro == self._ultimo and not nueva:
            return
        que, dato = cuadro
        if que == "fijo":
            self.placa.fijo(dato)
        else:
            self.placa.tira(dato)
        self._ultimo = cuadro

    def _que_mostrar(self, ahora: float) -> tuple[str, object]:
        """(«fijo», color) o («tira», colores del aro)."""
        if self._sesion is not None and (self._sesion["color"] is not None or not self._sesion["encendido"]):
            return self._en_vivo(self._sesion, ahora)  # hasta el primer color, sigue lo que había
        self._mezcla, self._barras = None, []
        base = self._base
        if not base["20"]:
            return "fijo", NEGRO
        if base["21"] == "white":
            return "fijo", blanco(base["22"] / 1000, base["23"] / 1000)
        if base["21"] != "scene":
            return "fijo", _de_hex(base["24"])
        if self._escena is None or self._escena[0] != base["25"]:
            self._escena = (base["25"], Escena(base["25"]), ahora)
        _datos, escena, desde = self._escena
        brillo = base["22"] / 1000
        colores = [_entre(NEGRO, c, brillo) for c in escena.cuadro(ahora - desde)]
        return ("fijo", colores[0]) if escena.quieta else ("tira", colores)

    def _en_vivo(self, sesion: dict, ahora: float) -> tuple[str, object]:
        dt = min(0.2, max(0.0, ahora - self._cuadro_en))
        if not sesion["encendido"]:
            self._mezcla = None
            return "tira", [NEGRO]
        if self.niveles is not None and self.estilo != "pulso":
            suena, baja = self.niveles(), self.BAJA_POR_SEGUNDO * dt
            antes = self._barras if len(self._barras) == len(suena) else [0.0] * len(suena)
            self._barras = [max(n, a - baja) for n, a in zip(suena, antes)]
            return "tira", ecualizador(tuple(self._barras), sesion["tono"], self.estilo)
        # De un color a otro: de golpe, o en ~0,1 s si se pidió suave (como hace un foco).
        meta = sesion["color"]
        if not sesion["suave"] or self._mezcla is None:
            self._mezcla = None if not sesion["suave"] else [float(c) for c in meta]
            return "tira", [meta]
        cuanto = 1 - math.exp(-dt / 0.08)
        self._mezcla = [a + (b - a) * cuanto for a, b in zip(self._mezcla, meta)]
        return "tira", [tuple(round(c) for c in self._mezcla)]


MOTOR = Motor()


class Dispositivo:
    """Los métodos de ``tinytuya.BulbDevice`` que usa Jarvis, sobre el ``Motor``."""

    bulb_configured = True
    brillo_aparte = True  # el de una escena va en el DP 22, no en sus pasos
    socket = None

    def __init__(self, motor: Motor | None = None) -> None:
        self.motor = motor or MOTOR
        self.dpset = {"switch": "20", "mode": "21", "brightness": "22", "colourtemp": "23", "colour": "24",
                      "scene": "25", "timer": "26", "music": "28", "value_max": 1000}

    def _ordenar(self, valores: dict, nowait: bool = False, gracia: float = 0.0) -> dict:
        return self.motor.ordenar(valores, duenio=self, esperar=not nowait, gracia=gracia)

    def status(self) -> dict:
        respuesta = self._ordenar({})
        return respuesta if "Error" in respuesta else {"dps": self.motor.dps()}

    def turn_on(self) -> dict:
        return self._ordenar({"20": True}, nowait=True, gracia=GRACIA_PRENDER_S)

    def turn_off(self) -> dict:
        return self._ordenar({"20": False})

    def set_value(self, dp, valor, nowait: bool = False) -> dict:
        return self._ordenar({str(dp): valor}, nowait)

    def set_multiple_values(self, valores: dict, nowait: bool = False) -> dict:
        return self._ordenar({str(k): v for k, v in valores.items()}, nowait)

    def set_brightness_percentage(self, porcentaje: int) -> dict:
        actual = self.motor.dps()
        if actual["21"] == "colour":
            return self._ordenar({"24": actual["24"][:8] + "%04x" % (porcentaje * 10)})
        return self._ordenar({"22": porcentaje * 10})

    def set_white_percentage(self, brillo: int, temperatura: int) -> dict:
        return self._ordenar({"21": "white", "22": brillo * 10, "23": temperatura * 10})

    def heartbeat(self, nowait: bool = True) -> None:
        return None

    def set_socketPersistent(self, si: bool) -> None:
        self.motor.empezar_sesion(self) if si else self.motor.terminar_sesion(self)

    def close(self) -> None:
        self.motor.terminar_sesion(self)
