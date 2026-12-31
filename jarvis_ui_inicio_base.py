"""La base de los temas del Inicio (2026-12-31, pedido del usuario: «Tema de inicio» en Ajustes).

Cada tema (``jarvis_ui_inicio_temas``) dibuja el Inicio entero en un solo ``tk.Canvas``, en medidas de diseño: la ventana de
960×1010 en la que se hicieron. Acá está lo que comparten:

- ``medidas``: cuánto se agranda ese diseño en la ventana. Si es más ancha, sobra ancho (``W``) y cada tema lo reparte; si es
  muy baja, se desplaza.
- ``Modelo``: los datos ya listos para mostrar (texto y números), sin Tk. Los temas no leen nada por su cuenta.
- ``InicioTema``: figuras suaves (PIL, guardadas), textos que no se salen, y las **zonas** que se tocan con el mouse o el
  teclado (Tab y Enter). El orbe, el estado y el título de lo que suena son widgets de verdad adentro del lienzo: el orbe lo
  dibuja ``jarvis_orbe`` y los otros dos se deslizan si no entran.

Hacia afuera se porta como ``jarvis_ui_inicio.Inicio``: ``pintar(datos)``, ``retirada``, ``e``, ``campana``.
"""

from __future__ import annotations

import logging
import re
import time
import tkinter as tk
from dataclasses import dataclass, field, replace
from datetime import datetime
from tkinter import font as tkfont, ttk

import jarvis_fuentes as fu
import jarvis_theme as t
import jarvis_ui_inicio as ini
import jarvis_ui_kit as kit
from jarvis_ui_notificaciones import Campana, bandeja_de

ANCHO, ALTO = 960, 1010  # la ventana en la que se diseñaron
ANCHO_MAXIMO = 1900  # más ancha, el diseño queda centrado
ESCALA_MINIMA = 0.62  # más chica no se lee: la ventana baja se desplaza
SECCIONES = tuple((clave, texto.capitalize()) for clave, texto in ini.DOCK)


def medidas(ancho: int, alto: int, e: float = 1.0) -> tuple[float, float, float]:
    """(escala, W, H): cuántos píxeles mide una unidad del diseño y qué tamaño tiene el diseño en esas unidades."""
    s = min(ancho / ANCHO, alto / ALTO)
    if s < ESCALA_MINIMA * e:
        s = min(ancho / ANCHO, ESCALA_MINIMA * e)
    s = max(0.2, s)
    return s, min(ANCHO_MAXIMO, max(ANCHO, ancho / s)), max(ALTO, alto / s)


# --- Los datos, sin Tk -----------------------------------------------------------------------------------

@dataclass
class Uso:
    pct: int | None = None
    detalle: str = "sin dato"
    alerta: bool = False

    @property
    def texto(self) -> str:
        return "sin dato" if self.pct is None else f"{self.pct} %"


@dataclass
class DiscoModelo:
    unidad: str
    pct: int
    libre: str
    alerta: bool


@dataclass
class Modelo:
    hora: str = "--:--"
    saludo: str = ""
    momento: str = "mañana"  # mañana / tarde / noche
    dia: str = ""
    fecha: str = ""
    cpu: Uso = field(default_factory=Uso)
    gpu: Uso = field(default_factory=Uso)
    ram: Uso = field(default_factory=Uso)
    vram: str = "sin dato"
    vram_alerta: bool = False
    pico: str = "sin dato"
    pico_alerta: bool = False
    encendida: str = "sin dato"
    ia: str = "en reposo"
    discos: list = field(default_factory=list)
    hay_clima: bool = False
    grados: str = "--"
    cielo: str = "sin datos del clima"
    sensacion: str = ""
    humedad: str = ""
    viento: str = ""
    minima: str = ""
    maxima: str = ""
    lluvia: int | None = None
    sol: tuple | None = None
    fraccion: float = 0.5
    de_dia: bool = True
    fase: float = 0.5
    servicios: list = field(default_factory=list)
    activos: int = 0
    auriculares: str = "sin dato"
    bateria: int | None = None
    proximo: str = "Nada programado"
    proximo_resto: list = field(default_factory=list)
    titulo: str = "No suena nada"
    artista: str = "Pedile «poné música» o usá los botones."
    programa: str = ""
    suena: bool = False
    reproduciendo: bool = False
    volumen: int | None = None
    avisos: int = 0
    luces: tuple = (0, 0, None)
    automatico: bool = True
    nota: str = ""

    @property
    def rotulo_sonido(self) -> str:
        donde = f" en {self.programa.capitalize()}" if self.programa else ""
        return "Sonando ahora" if not self.suena else ("Sonando" if self.reproduciendo else "En pausa") + donde

    @property
    def texto_luces(self) -> str:
        prendidas, total, _color = self.luces
        if not total:
            return "luces, tele y cámaras"
        return "luces apagadas" if not prendidas else ("1 luz prendida" if prendidas == 1 else f"{prendidas} luces prendidas")

    @property
    def texto_avisos(self) -> str:
        return "9+" if self.avisos > 9 else str(self.avisos)

    @property
    def titular(self) -> str:
        """Lo más importante del tiempo, en una frase."""
        if not self.hay_clima:
            return "Sin datos del clima por ahora"
        maxima = _numero(self.maxima)
        if self.lluvia is not None and self.lluvia >= 60:
            return f"Viene agua: {self.lluvia} % de lluvia para hoy"
        if maxima is not None and maxima >= 33:
            return f"Día de calor: la máxima llega a {maxima} °C"
        if maxima is not None and maxima <= 12:
            return f"A abrigarse: no pasa de {maxima} °C"
        return f"{self.grados} °C y {self.cielo}"


def _numero(texto: str) -> int | None:
    encontrado = re.search(r"-?\d+", texto or "")
    return int(encontrado.group()) if encontrado else None


def _buscar(patron: str, texto: str) -> str:
    encontrado = re.search(patron, texto, re.IGNORECASE)
    return encontrado.group(1).strip() if encontrado else ""


def poner_clima(m: Modelo, clima: str | None) -> None:
    """«Ahora en X: 20 °C (sensación 21 °C), nublado, humedad 71 %, viento 4 km/h. Hoy: mínima 17 °C y máxima 25 °C,
    probabilidad de lluvia 87 %.» en sus partes. Lo que no venga queda vacío."""
    texto = " ".join((clima or "").split())
    ahora = _buscar(r"(?:^|:\s*)(-?\d+)(?:[.,]\d+)?\s*°", texto)
    if not ahora:
        return
    m.hay_clima, m.grados = True, ahora
    m.sensacion = _buscar(r"sensaci[oó]n(?: t[eé]rmica)?(?: de)?\s+(-?\d+)", texto)
    m.humedad = _buscar(r"humedad\s+(\d+)\s*%", texto)
    m.viento = _buscar(r"viento\s+(\d+)", texto)
    m.minima, m.maxima = _buscar(r"m[ií]nima\s+(-?\d+)", texto), _buscar(r"m[aá]xima\s+(-?\d+)", texto)
    m.lluvia = _numero(_buscar(r"lluvia\s+(\d+)\s*%", texto))
    resto = re.split(r"[.;]", re.sub(r"\([^)]*\)", "", texto.split("°", 1)[1]))[0]
    trozos = [x.strip(" C") for x in resto.split(",")]
    m.cielo = next((x for x in trozos if x and not re.search(r"\d|sensaci|humedad|viento", x)), "sin más datos")


def modelo(app, datos, ahora: datetime, *, volumen: int | None = None) -> Modelo:
    """Todo lo que muestran los temas, a partir de ``DatosPanel`` (None: todavía no llegaron)."""
    import jarvis_dashboard
    import jarvis_hardware as hw

    m = Modelo(hora=ahora.strftime("%H:%M"))
    nombre = ini.nombre_usuario()
    m.saludo = jarvis_dashboard.saludo(ahora.hour) + (f", {nombre}" if nombre else "")
    m.momento = "mañana" if 5 <= ahora.hour < 13 else ("tarde" if 13 <= ahora.hour < 20 else "noche")
    m.dia = f"{ini.DIAS[ahora.weekday()]} {ahora.day}".capitalize()
    m.fecha = f"{m.dia} de {ini.MESES[ahora.month - 1]}"
    m.sol = getattr(datos, "sol", None)
    m.fraccion = ini.fraccion_del_dia(ahora, m.sol)
    m.de_dia = 0 <= m.fraccion <= 1
    if not m.de_dia:
        m.fraccion = ini.fraccion_de_la_noche(ahora, m.sol)
    m.fase = ini.fase_lunar(ahora)
    m.avisos = bandeja_de(app).no_leidas
    m.luces = app.__dict__.get("_aura_resumen") or (0, 0, None)
    m.volumen = volumen
    if datos is None:
        return m
    s = datos.salud

    def grados(valor) -> str:
        return "sin dato" if valor is None else f"{valor:.0f} °C"

    def entero(valor) -> int | None:
        return None if valor is None else max(0, min(100, round(valor)))

    m.cpu = Uso(entero(s.cpu_carga), grados(s.cpu), s.cpu is not None and s.cpu >= hw.LIMITE_CPU)
    m.gpu = Uso(entero(s.gpu_carga), grados(s.gpu), s.gpu is not None and s.gpu >= hw.LIMITE_GPU)
    m.ram = Uso(entero(datos.ram_pct), (datos.ram_texto or "").replace(" / ", " de ").replace("/", " de "), datos.ram_pct >= 80)
    vram = hw.vram_pct(s)
    if vram is not None:
        m.vram = f"{s.gpu_mem_usada / 1024:.1f} de {s.gpu_mem_total / 1024:.0f} GB".replace(".", ",", 1)
        m.vram_alerta = vram >= 90
    caliente = s.gpu_punto_caliente
    m.pico, m.pico_alerta = grados(caliente), caliente is not None and caliente >= hw.LIMITE_GPU_PUNTO_CALIENTE
    try:
        import psutil

        m.encendida = ini.tiempo_encendida(time.time() - psutil.boot_time())
    except Exception:
        logging.debug("Inicio: sin hora de arranque.", exc_info=True)
    m.ia = datos.modelos_cargados[0].split(":")[0] if datos.modelos_cargados else "en reposo"
    m.discos = [DiscoModelo(d.unidad, round(d.usado_pct), f"{d.libre / 1024**3:.0f} GB", d.usado_pct >= 90) for d in datos.discos]
    poner_clima(m, datos.clima)
    m.servicios = [(n.replace("App del celular", "Celular").replace(" · ", ": ").replace("Tele: ", "Tele "), ok)
                   for n, ok in ini.servicios(datos, app)]
    m.activos = sum(1 for _n, ok in m.servicios if ok)
    if datos.auriculares is None:
        m.auriculares = "no detectados"
    elif not datos.auriculares:
        m.auriculares = "apagados"
    else:
        m.auriculares, m.bateria = "encendidos", datos.bateria
    pendientes = [texto for _icono, texto in ini.proximos(datos.recordatorios, datos.rutinas)]
    if pendientes:
        m.proximo, m.proximo_resto = pendientes[0], pendientes[1:3]
    if datos.sonando_titulo:
        m.suena, m.titulo, m.artista = True, datos.sonando_titulo, datos.sonando_artista or ""
        m.programa, m.reproduciendo = datos.sonando_app or "", bool(datos.reproduciendo)
    try:
        import jarvis_buenos_dias
        import jarvis_core

        m.automatico = jarvis_core.obtener_preferencia(jarvis_buenos_dias.PREFERENCIA_ACTIVO) != "0"
    except Exception:
        logging.debug("Inicio: sin la preferencia del resumen.", exc_info=True)
    if hw.sensores.error:
        m.nota = f"Sensores no disponibles: {hw.sensores.error}"
    elif s.cpu is None and s.cpu_nombre:
        m.nota = "La temperatura de la CPU necesita el driver PawnIO (pawnio.eu)."
    return m


_NOMBRES = {n.lower(): n for n in ("Jarvis", "Docker", "Ollama", "Claude", "Brave", "Windows", "Smart TV", "Wi-Fi", "GPU", "CPU", "RAM", "IA", "PC")}


def en_minusculas(estado: str) -> str:
    """«●  LA CÁMARA DEL FRENTE DIO LA ALARMA» → «La cámara del frente dio la alarma»."""
    texto = estado.strip().lstrip("●").strip()
    if texto != texto.upper():
        return texto
    texto = texto.lower()
    for chico, bien in _NOMBRES.items():
        texto = re.sub(rf"\b{re.escape(chico)}\b", bien, texto)
    return texto[:1].upper() + texto[1:]


# --- Piezas que son widgets ------------------------------------------------------------------------------

class _Deslizante(kit.TextoDeslizante):
    """El estado y el título de lo que suena: del ancho de su texto, o del lugar que hay (y ahí se desliza)."""

    def __init__(self, vista: InicioTema, clave: str) -> None:
        self._vista, self._clave = vista, clave
        super().__init__(vista.lienzo, bg=vista.FONDO, fg=vista.TINTA)


class _Estado(_Deslizante):
    """``app.home_status``: recibe el texto en mayúsculas y los colores del tema de Jarvis, y los lleva a los de acá."""

    def __init__(self, vista: InicioTema) -> None:
        self._recibido, self._error = "●  LISTO", False
        super().__init__(vista, "estado")
        super().configure(text="Listo")

    def configure(self, cnf=None, **kw):
        opciones = {**(cnf or {}), **kw}
        if "text" in opciones:
            self._recibido = str(opciones["text"])
            opciones["text"] = en_minusculas(self._recibido)
        if "fg" in opciones and not opciones.pop("del_tema", False):
            self._error = str(opciones.pop("fg")).upper() == t.ERROR.upper()
        opciones.pop("del_tema", None)
        resultado = super().configure(**opciones)
        self._vista.acomodar_estado()
        return resultado

    config = configure

    def cget(self, clave: str):
        return self._recibido if clave == "text" else super().cget(clave)


class _Ancla:
    """El lugar de la campana, para que la caja de notificaciones se abra debajo (no es un widget)."""

    def __init__(self, vista: InicioTema) -> None:
        self.vista = vista

    def _zona(self):
        return self.vista.zonas.get("campana")

    def winfo_exists(self) -> bool:
        return not self.vista.retirada and bool(self.vista.lienzo.winfo_exists())

    def winfo_rootx(self) -> int:
        z = self._zona()
        return self.vista.lienzo.winfo_rootx() + (round(z.x) if z else 0)

    def winfo_rooty(self) -> int:
        z = self._zona()
        return self.vista.lienzo.winfo_rooty() + (round(z.y - self.vista.lienzo.canvasy(0)) if z else 0)

    def winfo_width(self) -> int:
        z = self._zona()
        return round(z.w) if z else 1

    def winfo_height(self) -> int:
        z = self._zona()
        return round(z.h) if z else 1


class _CampanaTema(Campana):
    def __init__(self, vista: InicioTema) -> None:
        self.app, self.e, self.vista = vista.app, vista.e, vista
        self.marco = self.boton = _Ancla(vista)
        vista.app._registrar_campana(self)

    def pintar(self) -> None:
        self.vista.refrescar()


@dataclass
class Zona:
    nombre: str
    x: float
    y: float
    w: float
    h: float
    accion: object = None
    redonda: bool = False
    arrastre: object = None  # f(fracción 0 a 1, soltó)
    rueda: object = None  # f(+1 / -1)

    def adentro(self, x: float, y: float) -> bool:
        return self.x <= x <= self.x + self.w and self.y <= y <= self.y + self.h


# --- La vista ---------------------------------------------------------------------------------------------

class LienzoTema:
    """Una vista entera en un ``tk.Canvas``: se dibuja en ``dibujar(m)`` con ``self.W`` y ``self.H``; los colores y las letras son
    suyos. La usan los temas del Inicio (``InicioTema``) y las tarjetas de Ajustes (``jarvis_ui_ajustes_tarjetas``)."""

    FONDO, TINTA, ALERTA, REALCE = "#000000", "#F0F0F0", "#FF7050", "#F0F0F0"
    ESTADO_NORMAL = ""  # color del estado cuando no es un error; vacío: TINTA
    # Letras: la primera que esté. Las del diseño van adelante por si algún día se suman a vendor/fonts.
    LETRAS: dict[str, tuple[str, ...]] = {"texto": ("Inter", "Segoe UI")}
    ORBE = 46

    def __init__(self, app, page: tk.Frame) -> None:
        self.app = app
        self.e = kit.escala(page)
        self.retirada = False
        self.m = None
        self.zonas: dict[str, Zona] = {}
        self.s, self.W, self.H, self.ox = 1.0, float(ANCHO), float(ALTO), 0.0
        self._letras: dict[tuple, tkfont.Font] = {}
        self._fotos: dict[tuple, object] = {}
        self._fotos_usadas: set[tuple] = set()
        self._ventanas: dict[str, int] = {}
        self._encima = self._apretada = ""
        self._foco = ""
        self._dibujado: tuple | None = None
        self.dibujos = 0  # cuántas veces se dibujó (tests)

        c = self.lienzo = tk.Canvas(page, bg=self.FONDO, highlightthickness=0, bd=0, takefocus=1)
        c.jarvis_tema_propio = True  # al cambiar el tema de Jarvis no se le tocan los colores
        c.pack(fill="both", expand=True)
        self.cuerpo = c
        self._desplazar = ttk.Scrollbar(page, orient="vertical", command=c.yview, style="Jarvis.Vertical.TScrollbar")
        c.configure(yscrollcommand=self._desplazar.set)
        self._teclas(c)
        self._preparar()
        c.bind("<Configure>", lambda _e: kit.postergar(c, self.dibujar_todo, 40, clave="tamano"), add="+")
        c.bind("<Map>", lambda _e: kit.postergar(c, self.refrescar, 60, clave="volver"), add="+")

    def _preparar(self) -> None:
        """Los datos y los widgets propios, con el lienzo ya armado."""

    def _medidas(self, ancho: int, alto: int) -> tuple[float, float, float]:
        return medidas(ancho, alto, self.e)

    def refrescar(self) -> None:
        raise NotImplementedError

    # --- Dibujo ----------------------------------------------------------------------------------------

    def dibujar_todo(self) -> None:
        c = self.lienzo
        if self.retirada or not c.winfo_exists() or c.winfo_width() < 50:
            return
        ancho, alto = c.winfo_width(), c.winfo_height()
        self.s, self.W, self.H = self._medidas(ancho, alto)
        self.ox = max(0.0, (ancho - self.W * self.s) / 2)
        c.delete("dib")
        self.zonas, self._fotos_usadas, colocadas = {}, set(), set(self._ventanas)
        self._colocadas: set[str] = set()
        self._al_dibujar()
        try:
            self.dibujar(replace(self.m))
        except Exception:
            logging.exception("%s no se pudo dibujar entero.", type(self).__name__)
        largo = round(self.H * self.s)  # ``dibujar`` puede necesitar más alto que la ventana
        for clave in colocadas - self._colocadas:
            c.itemconfigure(self._ventanas[clave], state="hidden")
        for clave in [k for k in self._fotos if k not in self._fotos_usadas]:
            del self._fotos[clave]
        c.configure(scrollregion=(0, 0, ancho, max(alto, largo)))
        if largo > alto + 2:
            self._desplazar.place(relx=1.0, rely=0, relheight=1.0, anchor="ne")
        else:
            self._desplazar.place_forget()
            c.yview_moveto(0)
        self._dibujado = (ancho, alto)
        self.dibujos += 1
        self._realzar()

    def dibujar(self, m: Modelo) -> None:
        raise NotImplementedError

    def px(self, x: float) -> float:
        return self.ox + x * self.s

    def letra(self, tam: float, fam: str = "texto", negrita: bool = False) -> tkfont.Font:
        medida = max(9, round(tam * self.s))
        clave = (fam, medida, negrita)
        if clave not in self._letras:
            familia = fu.familia(self.LETRAS.get(fam) or self.LETRAS["texto"])
            self._letras[clave] = tkfont.Font(root=self.lienzo, family=familia, size=-medida, weight="bold" if negrita else "normal")
        return self._letras[clave]

    def medir(self, texto: str, tam: float, fam: str = "texto", negrita: bool = False) -> float:
        return self.letra(tam, fam, negrita).measure(texto) / self.s

    def cortar(self, texto: str, ancho: float, tam: float, fam: str = "texto", negrita: bool = False) -> str:
        """``texto`` o, si no entra en ``ancho``, lo que entra y «…»."""
        if self.medir(texto, tam, fam, negrita) <= ancho:
            return texto
        bajo, alto = 0, len(texto)
        while bajo < alto:
            medio = (bajo + alto + 1) // 2
            if self.medir(texto[:medio].rstrip() + "…", tam, fam, negrita) <= ancho:
                bajo = medio
            else:
                alto = medio - 1
        return texto[:bajo].rstrip() + "…"

    def t(self, x: float, y: float, texto: str, tam: float, color: str | None = None, *, fam: str = "texto", b: bool = False,
          ancla: str = "w", ancho: float | None = None) -> float:
        """Una línea de texto centrada en ``y``. Devuelve cuánto mide."""
        if ancho is not None:
            texto = self.cortar(texto, ancho, tam, fam, b)
        self.lienzo.create_text(self.px(x), y * self.s, text=texto, font=self.letra(tam, fam, b), fill=color or self.TINTA,
                                anchor=ancla, tags="dib")
        return self.medir(texto, tam, fam, b)

    def renglones(self, texto: str, ancho: float, maximo: int, tam: float, fam: str = "texto", negrita: bool = False) -> list[str]:
        lineas, actual = [], ""
        palabras = texto.split()
        for i, palabra in enumerate(palabras):
            prueba = f"{actual} {palabra}".strip()
            if actual and self.medir(prueba, tam, fam, negrita) > ancho:
                lineas.append(actual)
                actual = palabra
                if len(lineas) == maximo - 1:
                    actual = " ".join(palabras[i:])
                    break
            else:
                actual = prueba
        return [self.cortar(x, ancho, tam, fam, negrita) for x in [*lineas, actual][:maximo] if x]

    def parrafo(self, x: float, y: float, ancho: float, texto: str, tam: float, alto: float, color: str | None = None, *,
                maximo: int = 2, fam: str = "texto", b: bool = False) -> float:
        """Varios renglones; ``y`` es el centro del primero. Devuelve el centro del que seguiría."""
        for linea in self.renglones(texto, ancho, maximo, tam, fam, b):
            self.t(x, y, linea, tam, color, fam=fam, b=b)
            y += alto
        return y

    def r(self, x: float, y: float, w: float, h: float, fondo: str = "", borde: str = "", grosor: float = 1) -> None:
        if w <= 0 or h <= 0:
            return
        g = max(1, round(grosor * self.s)) if borde else 0
        x0, y0, x1, y1 = round(self.px(x)), round(y * self.s), round(self.px(x + w)), round((y + h) * self.s)
        self.lienzo.create_rectangle(x0 + g // 2, y0 + g // 2, max(x0 + 1, x1 - (g + 1) // 2), max(y0 + 1, y1 - (g + 1) // 2),
                                     fill=fondo, outline=borde, width=g, tags="dib")

    def l(self, *puntos: float, color: str, g: float = 1, punteada=None) -> None:
        coords = [self.px(v) if i % 2 == 0 else v * self.s for i, v in enumerate(puntos)]
        self.lienzo.create_line(*coords, fill=color, width=max(1, round(g * self.s)), dash=punteada, tags="dib")

    def poligono(self, *puntos: float, color: str) -> None:
        self.lienzo.create_polygon(*[self.px(v) if i % 2 == 0 else v * self.s for i, v in enumerate(puntos)], fill=color, outline="", tags="dib")

    def figura(self, clave: tuple, x: float, y: float, w: float, h: float, pintar, suave: int = 3) -> None:
        """Una figura con bordes suaves: ``pintar(d, k)`` la dibuja en una imagen transparente donde una unidad mide ``k``
        píxeles. Se guarda por ``clave`` y tamaño: solo se rehace si cambian."""
        ancho, alto = max(1, round(w * self.s)), max(1, round(h * self.s))
        completa = (*clave, ancho, alto)
        foto = self._fotos.get(completa)
        if foto is None:
            from PIL import Image, ImageDraw, ImageTk

            if ancho * alto > 900_000:
                suave = min(suave, 2)
            imagen = Image.new("RGBA", (ancho * suave, alto * suave), (0, 0, 0, 0))
            pintar(ImageDraw.Draw(imagen), self.s * suave)
            foto = self._fotos[completa] = ImageTk.PhotoImage(imagen.resize((ancho, alto), Image.LANCZOS), master=self.lienzo)
        self._fotos_usadas.add(completa)
        self.lienzo.create_image(round(self.px(x)), round(y * self.s), image=foto, anchor="nw", tags="dib")

    def redondeado(self, x: float, y: float, w: float, h: float, radio: float, fondo: str, borde: str = "", grosor: float = 1) -> None:
        self.figura(("redondeado", radio, fondo, borde, grosor), x, y, w, h, lambda d, k: d.rounded_rectangle(
            (0, 0, w * k - 1, h * k - 1), radius=min(radio, w / 2, h / 2) * k, fill=fondo or None, outline=borde or None, width=round(grosor * k) if borde else 0))

    def disco(self, cx: float, cy: float, radio: float, color: str, borde: str = "", grosor: float = 1) -> None:
        self.figura(("disco", color, borde, grosor), cx - radio, cy - radio, radio * 2, radio * 2, lambda d, k: d.ellipse(
            (0, 0, radio * 2 * k - 1, radio * 2 * k - 1), fill=color or None, outline=borde or None, width=round(grosor * k) if borde else 0))

    def icono(self, nombre: str, cx: float, cy: float, tam: float, color: str) -> None:
        """Un ícono de línea de Jarvis (``jarvis_iconos``)."""
        try:
            self.lienzo.create_image(self.px(cx), cy * self.s, image=self.app._iconos().foto(nombre, color, max(10, round(tam * self.s))), tags="dib")
        except Exception:
            logging.debug("Sin ícono %s.", nombre, exc_info=True)

    def simbolo(self, nombre: str, cx: float, cy: float, tam: float, color: str) -> None:
        """Los de los botones: play, pausa, anterior, siguiente y la campana, llenos."""
        def pintar(d, k):
            u = tam * k / 20
            f = lambda *p: [(a * u, b * u) for a, b in p]
            if nombre == "play":
                d.polygon(f((5, 3), (17, 10), (5, 17)), fill=color)
            elif nombre == "pausa":
                for a in (5, 11.5):
                    d.rectangle((a * u, 3.5 * u, (a + 3.5) * u, 16.5 * u), fill=color)
            elif nombre in ("anterior", "siguiente"):
                v = (lambda a: a) if nombre == "siguiente" else (lambda a: 20 - a)
                d.polygon(f((v(4), 4), (v(13.5), 10), (v(4), 16)), fill=color)
                d.rectangle((min(v(14), v(16)) * u, 4 * u, max(v(14), v(16)) * u, 16 * u), fill=color)
            else:
                d.pieslice((4 * u, 2.5 * u, 16 * u, 14.5 * u), 180, 360, fill=color)
                d.rectangle((4 * u, 8.3 * u, 16 * u, 13.5 * u), fill=color)
                d.rounded_rectangle((2.5 * u, 13 * u, 17.5 * u, 15 * u), radius=u, fill=color)
                d.pieslice((8 * u, 14 * u, 12 * u, 18 * u), 0, 180, fill=color)
        self.figura(("simbolo", nombre, color), cx - tam / 2, cy - tam / 2, tam, tam, pintar)

    def arco_sol(self, x: float, y: float, w: float, h: float, trazo: str, astro: str, m: Modelo, grosor: float = 3, radio: float = 9,
                 fondo: str = "") -> None:
        """El recorrido del sol con el sol donde va la hora; de noche, la luna en su fase."""
        import math

        def pintar(d, k):
            cx, base, rx, ry = w / 2, h - radio - 1, w / 2 - radio - 1, h - 2 * radio - 3
            caja = ((cx - rx) * k, (base - ry) * k, (cx + rx) * k, (base + ry) * k)
            fin = 180 + 180 * m.fraccion
            d.arc(caja, 180, 360, fill=trazo, width=round(grosor * k))
            if m.de_dia:
                d.arc(caja, 180, fin, fill=astro, width=round(grosor * k))
            a = math.radians(fin)
            sx, sy = cx + rx * math.cos(a), base + ry * math.sin(a)
            self._astro(d, k, sx, sy, radio, astro, m, fondo or self.FONDO)
        self.figura(("sol", trazo, astro, round(m.fraccion, 3), m.de_dia, round(m.fase, 2), grosor, radio), x, y, w, h, pintar)

    @staticmethod
    def _astro(d, k: float, x: float, y: float, radio: float, color: str, m: Modelo, fondo: str) -> None:
        redondo = lambda cx, r: ((cx - r) * k, (y - r) * k, (cx + r) * k, (y + r) * k)
        d.ellipse(redondo(x, radio), fill=color)
        iluminada = 1 - abs(1 - 2 * m.fase)
        if not m.de_dia and iluminada <= 0.97:  # como se ve desde el hemisferio sur (jarvis_ui_inicio._dibujar_luna)
            lado = 1 if m.fase < 0.5 else -1
            corrida = x + lado * 2 * radio * iluminada
            for paso in range(int(-radio * k), int(radio * k) + 1):  # la sombra, solo adentro de la luna
                mitad = max(0.0, radio * radio - (paso / k) ** 2) ** 0.5
                a, b = max(x - mitad, corrida - mitad), min(x + mitad, corrida + mitad)
                if b > a:
                    d.line((a * k, y * k + paso, b * k, y * k + paso), fill=fondo)

    # --- Widgets adentro del lienzo ----------------------------------------------------------------------

    def _colocar(self, clave: str, widget: tk.Misc, x: float, y: float, w: float, h: float) -> None:
        """``x``, ``y``: la esquina, en unidades; ``w``, ``h``: en píxeles."""
        c = self.lienzo
        if clave not in self._ventanas:
            self._ventanas[clave] = c.create_window(0, 0, window=widget, anchor="nw", tags="fijo")
        c.coords(self._ventanas[clave], round(self.px(x)), round(y * self.s))
        c.itemconfigure(self._ventanas[clave], width=max(1, round(w)), height=max(1, round(h)), state="normal")
        self._colocadas.add(clave)

    def _al_dibujar(self) -> None:
        """Antes de cada dibujo."""

    def _accion(self, nombre: str):
        """Lo que hace una zona que no trae su acción."""
        return None

    # --- Zonas -------------------------------------------------------------------------------------------

    def zona(self, nombre: str, x: float, y: float, w: float, h: float, accion=None, *, redonda: bool = False, arrastre=None, rueda=None) -> None:
        self.zonas[nombre] = Zona(nombre, self.px(x), y * self.s, w * self.s, h * self.s, accion or self._accion(nombre), redonda, arrastre, rueda)

    def _teclas(self, c: tk.Canvas) -> None:
        self._caja_abierta = False
        c.bind("<Motion>", lambda ev: self._mover(ev.x, c.canvasy(ev.y)))
        c.bind("<Leave>", lambda _e: self._mover(-1, -1))
        c.bind("<Button-1>", self._apretar)
        c.bind("<B1-Motion>", self._arrastrar)
        c.bind("<ButtonRelease-1>", self._soltar)
        c.bind("<MouseWheel>", self._rueda)
        c.bind("<Tab>", lambda _e: self._siguiente(1))
        c.bind("<Shift-Tab>", lambda _e: self._siguiente(-1))
        c.bind("<Return>", lambda _e: self._activar(self._foco))
        c.bind("<space>", lambda _e: self._activar(self._foco))
        c.bind("<FocusOut>", lambda _e: self._enfocar(""))

    def _en(self, x: float, y: float) -> str:
        return next((z.nombre for z in reversed(list(self.zonas.values())) if z.adentro(x, y)), "")

    def _mover(self, x: float, y: float) -> None:
        nombre = self._en(x, y)
        if nombre != self._encima:
            self._encima = nombre
            self.lienzo.configure(cursor="hand2" if nombre else "")
            self._realzar()

    def _enfocar(self, nombre: str) -> None:
        if nombre != self._foco:
            self._foco = nombre
            self._realzar()

    def _realzar(self) -> None:
        c = self.lienzo
        c.delete("realce")
        for nombre, grosor in ((self._encima, 2), (self._foco, 3)):
            z = self.zonas.get(nombre)
            if z is None or (z.arrastre is not None and nombre != self._foco):
                continue
            g, dibujo = max(1, round(grosor * self.s)), c.create_oval if z.redonda else c.create_rectangle
            dibujo(z.x, z.y, z.x + z.w, z.y + z.h, outline=self.REALCE, width=g, tags="realce")

    def _siguiente(self, paso: int) -> str | None:
        nombres = [n for n, z in self.zonas.items() if z.accion is not None]
        lugar = nombres.index(self._foco) + paso if self._foco in nombres else (0 if paso > 0 else len(nombres) - 1)
        if not 0 <= lugar < len(nombres):
            self._enfocar("")
            return None  # sigue al próximo widget de la ventana
        self._enfocar(nombres[lugar])
        return "break"

    def _activar(self, nombre: str) -> str:
        z = self.zonas.get(nombre)
        if z is not None and z.accion is not None:
            self._caja_abierta = False
            z.accion()
        return "break"

    def _apretar(self, evento) -> None:
        x, y = evento.x, self.lienzo.canvasy(evento.y)
        self._apretada = self._en(x, y)
        self._enfocar("")
        caja = self.app.__dict__.get("_caja_notificaciones")
        self._caja_abierta = caja is not None and caja.abierta
        self._arrastrar(evento)

    def _arrastrar(self, evento, solto: bool = False) -> None:
        z = self.zonas.get(self._apretada)
        if z is not None and z.arrastre is not None:
            z.arrastre((evento.x - z.x) / max(1, z.w), solto)

    def _soltar(self, evento) -> None:
        self._arrastrar(evento, solto=True)
        nombre, self._apretada = self._apretada, ""
        z = self.zonas.get(nombre)
        if z is not None and z.accion is not None and z.adentro(evento.x, self.lienzo.canvasy(evento.y)):
            z.accion()

    def _rueda(self, evento) -> str:
        paso = 1 if evento.delta > 0 else -1
        z = self.zonas.get(self._en(evento.x, self.lienzo.canvasy(evento.y)))
        if z is not None and z.rueda is not None:
            z.rueda(paso)
        elif self.lienzo.winfo_height() + 2 < self.H * self.s:
            self.lienzo.yview_scroll(-paso, "units")
        return "break"


class InicioTema(LienzoTema):
    """Un tema del Inicio: los datos del panel, el orbe, el estado, el título de lo que suena y la campana."""

    def _preparar(self) -> None:
        app, c = self.app, self.lienzo
        self._datos = None
        self.m = Modelo()
        self._hueco_estado = None
        self._volumen: int | None = None
        self._volumen_previo: int | None = None
        self._volumen_tocado = 0.0
        self.orbe = tk.Canvas(c, bg=self.FONDO, highlightthickness=0, bd=0, cursor="hand2", width=1, height=1)
        self.orbe.bind("<Button-1>", app._on_orb_click)
        app.home_orb_canvas = self.orbe
        self.estado = app.home_status = _Estado(self)
        previo = getattr(app, "__dict__", {}).get("status")
        if previo is not None:
            try:
                self.estado.configure(text=previo.cget("text"), fg=str(previo.cget("fg")))
            except tk.TclError:
                pass
        self.titulo = _Deslizante(self, "titulo")
        self.campana = _CampanaTema(self)
        self.activa = False
        self.datos = self.m.luces
        app.__dict__.setdefault("_aura_insignias", []).append(self)

    def __init__(self, app, page: tk.Frame) -> None:
        super().__init__(app, page)
        self.reloj()

    # --- Lo que usa el resto de Jarvis -----------------------------------------------------------------

    def pintar(self, *argumentos) -> None:
        """``pintar(datos)``: los datos del panel. ``pintar(prendidas, total, color)``: las luces, como insignia de AURA."""
        if self.retirada or not self.lienzo.winfo_exists():
            raise tk.TclError("el Inicio se rehízo")
        if len(argumentos) == 3:
            self.datos = argumentos
        else:
            self._datos = argumentos[0]
            leido = getattr(self._datos, "volumen", None)
            if leido is not None and time.monotonic() - self._volumen_tocado > 3:
                self._volumen = leido
        self.refrescar()

    def marcar(self, activa: bool) -> None:
        self.activa = activa  # la sección AURA no está a la vista a la vez que Inicio: no hay nada que marcar

    def _al_dibujar(self) -> None:
        self._hueco_estado = None

    def reloj(self) -> None:
        if self.retirada or not self.lienzo.winfo_exists():
            return
        if datetime.now().strftime("%H:%M") != self.m.hora:
            self.refrescar()
        self.lienzo.after(1000, self.reloj)

    def refrescar(self) -> None:
        """Vuelve a dibujar solo si cambió algo de lo que se ve."""
        if self.retirada or not self.lienzo.winfo_exists():
            return
        nuevo = modelo(self.app, self._datos, datetime.now(), volumen=self._volumen)
        if nuevo != self.m or self._dibujado is None:
            self.m = nuevo
            self.dibujar_todo()

    def poner_orbe(self, cx: float, cy: float, fondo: str | None = None) -> None:
        lado = max(18, round(self.ORBE * self.s))
        self.orbe.configure(bg=fondo or self.FONDO, width=lado, height=lado)
        self._colocar("orbe", self.orbe, cx - lado / self.s / 2, cy - lado / self.s / 2, lado, lado)

    def poner_estado(self, x: float, y: float, ancho: float, tam: float, *, fondo: str | None = None, color: str | None = None,
                     alerta: str | None = None, fam: str = "texto", b: bool = False, ancla: str = "w") -> None:
        """El estado de Jarvis, centrado en ``y``, en el lugar que va de ``x`` a ``x + ancho``."""
        self._hueco_estado = (x, y, ancho, ancla)
        tinta = (alerta or self.ALERTA) if self.estado._error else (color or self.ESTADO_NORMAL or self.TINTA)
        self._colores_estado = (color or self.ESTADO_NORMAL or self.TINTA, alerta or self.ALERTA)
        letra = self.letra(tam, fam, b)
        kit.TextoDeslizante.configure(self.estado, bg=fondo or self.FONDO, fg=tinta, font=letra)
        self.acomodar_estado()

    def acomodar_estado(self) -> None:
        if self._hueco_estado is None or self.retirada:
            return
        x, y, ancho, ancla = self._hueco_estado
        self.estado._fg = self._colores_estado[1 if self.estado._error else 0]
        medidor = self.estado._medir()
        w = min(ancho * self.s, medidor.measure(self.estado._texto) + 2)
        h = medidor.metrics("linespace") + 2
        libre = ancho - w / self.s
        self._colocar("estado", self.estado, x + (libre / 2 if ancla == "center" else libre if ancla == "e" else 0), y - h / self.s / 2, w, h)
        self.estado._reiniciar()

    def poner_titulo(self, x: float, y: float, ancho: float, tam: float, texto: str, *, fondo: str | None = None, color: str | None = None,
                     fam: str = "texto", b: bool = False) -> None:
        """El título de lo que suena: si no entra, se desliza."""
        letra = self.letra(tam, fam, b)
        self.titulo.configure(text=texto, bg=fondo or self.FONDO, fg=color or self.TINTA, font=letra)
        h = letra.metrics("linespace") + 2
        self._colocar("titulo", self.titulo, x, y - h / self.s / 2, ancho * self.s, h)

    def _accion(self, nombre: str):
        app = self.app
        fijas = {"comandos": app._show_commands_help, "compacto": app._enter_compact_mode, "campana": self._tocar_campana,
                 "aura": lambda: app._show_page("aura"),
                 "resumen": lambda: app._start_direct_tool_action("morning_briefing", {}, "Inicio: escuchar el resumen de la mañana"),
                 "anterior": lambda: self._multimedia("previous"), "pausa": lambda: self._multimedia("toggle"),
                 "siguiente": lambda: self._multimedia("next")}
        if nombre in fijas:
            return fijas[nombre]
        if nombre.startswith("disco "):
            return lambda: app._discos_abrir(nombre[6:])
        if nombre in dict(SECCIONES):
            return lambda: app._show_page(nombre)
        return None

    def _multimedia(self, accion: str) -> None:
        self.app._start_direct_tool_action("media_control", {"action": accion}, f"Inicio: multimedia ({accion})")
        self.lienzo.after(1200, self.app._refresh_home_now)

    def _tocar_campana(self) -> None:
        # El clic que la cierra (está afuera de la caja) no la tiene que volver a abrir.
        if not self._caja_abierta:
            self.campana.alternar()

    def zona_volumen(self, x: float, y: float, w: float, h: float) -> None:
        self.zona("volumen", x, y, w, h, arrastre=self._volumen_arrastre,
                  rueda=lambda paso: self._volumen_aplicar(max(0, min(100, (self._volumen or 0) + 2 * paso))))

    def zona_silencio(self, x: float, y: float, w: float, h: float) -> None:
        self.zona("silencio", x, y, w, h, lambda: self._volumen_aplicar(0 if (self._volumen or 0) > 0 else (self._volumen_previo or 30)),
                  rueda=lambda paso: self._volumen_aplicar(max(0, min(100, (self._volumen or 0) + 2 * paso))))

    def _volumen_arrastre(self, fraccion: float, solto: bool) -> None:
        valor = round(max(0.0, min(1.0, fraccion)) * 100)
        self._volumen_tocado = time.monotonic()
        if solto:
            self._volumen_aplicar(valor)
        elif valor != self._volumen:
            self._volumen = valor
            self.refrescar()

    def _volumen_aplicar(self, valor: int) -> None:
        import threading

        import jarvis_audio_devices

        if valor == 0 and (self._volumen or 0) > 0:
            self._volumen_previo = self._volumen
        self._volumen, self._volumen_tocado = int(valor), time.monotonic()
        self.refrescar()

        def aplicar() -> None:
            try:
                jarvis_audio_devices.cambiar_volumen_sistema(int(valor))
            except Exception:
                logging.exception("No se pudo cambiar el volumen desde el inicio.")

        threading.Thread(target=aplicar, name="JarvisVolumenInicio", daemon=True).start()
