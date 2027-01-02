"""Lo que la sección RUTINAS dice y guarda, sin Tk (2027-01-02): cuándo se activa y qué hace cada rutina, en palabras; las
categorías para elegir; y ``Borrador``, la rutina que se está creando o cambiando."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import PureWindowsPath

import jarvis_cards
import jarvis_costumbres
import jarvis_routine_form as form
import jarvis_routines as rutinas
from jarvis_tool_registry import ToolError

# (clave, ícono, texto, [(disparador del formulario, opción)]): primero qué pasa y después los detalles.
CUANDO = (
    ("frase", "mic", "Digo una frase", (("frase", ""),)),
    ("hora", "rutinas", "Es una hora", (("time", ""),)),
    ("tele", "tele", "Pasa algo en la tele", (
        ("tv_on", "Se prende"), ("tv_off", "Se apaga"), ("tv_app_opened", "Abro una app"), ("tv_app_closed", "Salgo de una app"),
        ("tv_input", "Pasa a HDMI"), ("tv_left_input", "Sale de HDMI"), ("tv_screensaver", "Protector de pantalla"))),
    ("auriculares", "auriculares", "Uso los auriculares o el micrófono", (
        ("headphones_connected", "Los conecto"), ("headphones_disconnected", "Los desconecto"), ("noise_suppression_stuck", "Se traba el micrófono"))),
    ("juego", "juegos", "Abro o cierro un juego", (("game_started", "Lo abro"), ("game_stopped", "Lo cierro"))),
    ("programa", "ventana", "Abro o cierro un programa", (("program_started", "Lo abro"), ("program_stopped", "Lo cierro"))),
    ("enchufe", "enchufe", "Un enchufe gasta mucho o poco", (
        ("plug_power_below", "Consume poco"), ("plug_power_above", "Consume mucho"), ("plug_on_for", "Lleva mucho rato prendido"))),
    ("camara", "camaras", "Una cámara ve a alguien", (("camera_detection", ""),)),
    ("pc", "encendido", "Prendo la PC", (("pc_started", ""),)),
    ("usb", "usb", "Conecto un USB", (("usb_connected", "Lo conecto"), ("usb_disconnected", "Lo saco"))),
    ("internet", "mundo", "Se corta o vuelve internet", (("internet_lost", "Se corta"), ("internet_restored", "Vuelve"))),
    ("accion", "despues", "Jarvis hace otra cosa", (("after_action", ""),)),
)
# Categoría del catálogo de acciones → (ícono, nombre corto), en el orden en que se ofrecen.
COSAS = (
    ("Luces", "luz", "Luces"), ("Tele", "tele", "Tele"), ("Monitores y pantalla", "copiar", "Monitores"), ("Audio", "sonido", "Sonido"),
    ("Música y vídeo", "musica", "Música"), ("Programas, juegos y ventanas", "ventana", "Programas"), ("Enchufes", "enchufe", "Enchufes"),
    ("Básicas", "chat", "Avisos"), ("Navegador", "mundo", "Navegador"), ("Cámaras", "camaras", "Cámaras"),
    ("Equipo y energía", "sistema", "La PC"), ("Avisos e información", "info", "Informes"), ("Jarvis", "aura", "Jarvis"),
)
_ICONO = {categoria: icono for categoria, icono, _n in COSAS}
# Las acciones con varios datos opcionales: cuáles sirven según lo elegido en «Acción». Las que no están los muestran todos.
CAMPOS = {
    "lights_control": {"on": ("light",), "off": ("light",), "toggle": ("light",), "brightness": ("light", "level"), "brighter": ("light",),
                       "dimmer": ("light",), "color": ("light", "color", "level"), "white": ("light", "temperature", "level"),
                       "scene": ("light", "scene", "speed"), "timer": ("light", "minutes"), "do_not_disturb": ("enabled",),
                       "music": ("light", "style"), "music_add": ("light",), "music_remove": ("light",), "game": ("enabled",)},
    "plugs_control": {"on": ("plug",), "off": ("plug",), "toggle": ("plug",), "timer": ("plug", "minutes")},
    "tv_control": {"set_volume": ("level",), **{a: ("steps",) for a in ("volume_up", "volume_down", "up", "down", "left", "right", "channel_up",
                                                                     "channel_down", "forward", "rewind")}, "": ()},
    "configure_display": {"duplicate": ("monitor", "second_monitor"), "": ("monitor",)},
    "browser_tab": {"number": ("number",), "go": ("title",), "close": ("title",), "": ()},
}
# Lo que el esquema deja opcional pero sin eso la acción no hace nada.
NECESARIOS = {("lights_control", "brightness"): "level", ("lights_control", "color"): "color", ("lights_control", "scene"): "scene",
              ("lights_control", "timer"): "minutes", ("plugs_control", "timer"): "minutes", ("tv_control", "set_volume"): "level",
              ("configure_display", "duplicate"): "second_monitor", ("browser_tab", "number"): "number", ("browser_tab", "go"): "title"}
FRASES = ("Cuando conecte los auriculares, cambiá la salida a auriculares automáticamente",
          "Cuando prenda la tele, apagá la luz", "Programá una rutina llamada Inicio a las 09:00 de lunes a viernes y poné el volumen al 30 %")


def de_frase(r) -> bool:
    return r.trigger == rutinas.DISPARADOR_FRASE


def grupo_de(trigger: str):
    """El renglón de ``CUANDO`` de un disparador (el del formulario o el de la base)."""
    clave = form._DB_A_FORM.get(trigger, trigger)
    return next((g for g in CUANDO if any(clave == t for t, _n in g[3])), None)


def icono_cuando(trigger: str) -> str:
    grupo = grupo_de(trigger)
    return grupo[1] if grupo else "rutinas"


def _mayuscula(texto: str) -> str:
    return texto[:1].upper() + texto[1:]


def cuando(r) -> str:
    """Entero: «Al decir «modo cine»», «A las 09:00, de lunes a viernes, una sola vez»."""
    try:
        texto = rutinas.describir_disparador(r.trigger, r.time, r.days, r.phrases)
    except (ValueError, TypeError, IndexError):
        texto = "no se pudo leer cuándo"
    return _mayuscula(texto + (", una sola vez" if r.once else ""))


def cuando_corto(r) -> str:
    """Para la tarjeta: en las de frase, solo la frase."""
    if de_frase(r):
        otras = len(r.phrases) - 1
        return (f"«{r.phrases[0]}»" if r.phrases else "Sin frase") + (f" y {otras} más" if otras > 0 else "")
    return cuando(r)


def categoria_de(herramienta: str) -> str:
    return form.CATALOGO.get(herramienta, ("", "", ""))[0]


def icono_paso(herramienta: str) -> str:
    return _ICONO.get(categoria_de(herramienta), "ajustes")


def paso_en_palabras(registry, herramienta: str, argumentos: Mapping[str, object]) -> str:
    """«Apagar la luz «PC»» en vez de «Controlar las luces (Apagar, PC)»."""
    argumentos = dict(argumentos)
    for tool, clave in (("open_program", "target"), ("open_file", "path")):
        if herramienta == tool and argumentos.get(clave):
            return f"Abrir «{PureWindowsPath(str(argumentos[clave])).stem}»"  # la ruta entera no entra ni dice más
    if herramienta == "say_text":
        return f"Decir «{argumentos.get('text', '')}»"
    if herramienta == "notify_phone":
        return f"Avisar al celular: «{argumentos.get('text', '')}»"
    if herramienta == "routine_wait":
        return f"Esperar {argumentos.get('seconds', '?')} segundos"
    if herramienta == "power_control":
        return {"shutdown": "Apagar la PC", "restart": "Reiniciar la PC", "sleep": "Suspender la PC"}.get(str(argumentos.get("action")), "Energía")
    if herramienta == "press_window_button":
        return f"Apretar «{argumentos.get('button', '')}» en {argumentos.get('program', '')}"
    if herramienta == "fix_display_scaling":
        return "Arreglar el escalado" + (f" del monitor {argumentos['monitor']}" if argumentos.get("monitor") else "")
    try:
        texto = jarvis_costumbres.texto_accion(herramienta, argumentos) or jarvis_cards._frase_especifica(herramienta, argumentos)
    except (KeyError, ValueError, TypeError):
        texto = None
    return _mayuscula(texto or form.describir_paso(registry, {"tool": herramienta, "arguments": argumentos}))


def permiso(trigger: str, herramientas, registry) -> tuple[str, tuple[str, ...]]:
    """Cómo se hace: («frase», ()) apenas se dice; («cuenta», ()) avisa con cuenta atrás; («pregunta», (por qué…)) siempre;
    («libre», ()) lo elige el usuario."""
    herramientas = list(herramientas)
    if form._DB_A_FORM.get(trigger, trigger) == "frase":
        return "frase", ()
    if "power_control" in herramientas:
        return "cuenta", ()
    try:
        bloqueantes = rutinas.acciones_con_permiso(herramientas, registry)
    except ToolError:
        bloqueantes = ["una acción que ya no existe"]
    return ("pregunta", tuple(bloqueantes)) if bloqueantes else ("libre", ())


def como(r, registry) -> str:
    """Una palabra para la tarjeta."""
    if not r.active:
        return "Pausada"
    clase, _por = permiso(r.trigger, (s.tool for s in r.steps), registry)
    if clase == "frase":
        return ""  # el grupo ya lo dice
    if clase == "cuenta":
        return "Avisa"  # con cuenta atrás
    return "Sola" if clase == "libre" and r.permission == rutinas.PERMISO_AUTOMATICA else "Pregunta"


def coincide(r, buscado: str, registry) -> bool:
    """Por el nombre, cuándo, lo que hace o cómo está («pausada», «sola»)."""
    texto = form._sin_acentos(" ".join((r.name, cuando(r), como(r, registry), *(paso_en_palabras(registry, s.tool, s.arguments) for s in r.steps))))
    return all(p in texto for p in form._sin_acentos(buscado).split())


def campos_de(registry, herramienta: str, valores: Mapping[str, object]) -> list[tuple[str, dict, bool]]:
    """[(campo, su definición, obligatorio)] que tienen sentido para lo que ya se eligió."""
    esquema = registry.get(herramienta).parameters
    obligatorios = set(esquema.get("required", ()))
    por_accion = CAMPOS.get(herramienta)
    accion = str(valores.get("action") or "")
    sirven = None if por_accion is None else por_accion.get(accion, por_accion.get("", ()))
    obligatorios.add(NECESARIOS.get((herramienta, accion)))
    return [(clave, definicion, clave in obligatorios)
            for clave, definicion in esquema.get("properties", {}).items()
            if sirven is None or clave in ("action", *sirven)]


def valores_iniciales(registry, herramienta: str) -> dict[str, object]:
    """Lo obligatorio que se elige de una lista arranca con la primera opción."""
    esquema = registry.get(herramienta).parameters
    return {clave: definicion["enum"][0] if "enum" in definicion else True
            for clave, definicion in esquema.get("properties", {}).items()
            if clave in esquema.get("required", ()) and ("enum" in definicion or definicion.get("type") == "boolean")}


def argumentos(registry, herramienta: str, valores: Mapping[str, object]) -> dict[str, object]:
    """Lo elegido, validado. ValueError o ToolError con el motivo."""
    sugeridos = {etiqueta.casefold(): valor for etiqueta, valor in sugeridos_de(registry, herramienta).items()}
    limpios = {}
    for clave, definicion, obligatorio in campos_de(registry, herramienta, valores):
        valor = valores.get(clave)
        if "examples" in definicion and isinstance(valor, str):
            valor = sugeridos.get(valor.strip().casefold(), valor)
        if obligatorio and valor in ("", None):
            raise ValueError(f"Falta «{form.ETIQUETAS_CAMPO.get(clave, clave)}».")
        limpios[clave] = valor
    return dict(registry.validate_arguments(herramienta, form.argumentos_desde_campos(registry.get(herramienta).parameters, limpios)))


def sugeridos_de(registry, herramienta: str) -> dict[str, str]:
    """Lo que se ofrece para tocar en el campo que también admite escribir: las apps de la tele, la salida de audio…"""
    for definicion in registry.get(herramienta).parameters.get("properties", {}).values():
        if "examples" in definicion:
            return form._sugerencias(herramienta) or {form.etiqueta_valor(herramienta, v): v for v in definicion["examples"]}
    return {}


@dataclass
class Borrador:
    """La rutina abierta. ``trigger``: el nombre del formulario («frase», «time», «tv_on»…); vacío: todavía no se eligió."""

    identifier: int | None = None
    nombre: str = ""
    trigger: str = ""
    frases: str = ""
    hora: str = "08:00"
    dias: tuple[int, ...] = (1, 2, 3, 4, 5, 6, 7)
    una_vez: bool = False
    automatica: bool = False
    pasos: list[dict] = field(default_factory=list)

    @classmethod
    def de(cls, r) -> Borrador:
        return cls(r.identifier, r.name, form._DB_A_FORM.get(r.trigger, r.trigger), ", ".join(r.phrases), r.time or "08:00", tuple(r.days), r.once,
                   r.permission == rutinas.PERMISO_AUTOMATICA, [{"tool": s.tool, "arguments": dict(s.arguments)} for s in r.steps])

    def copia(self) -> Borrador:
        return Borrador(**{**self.__dict__, "pasos": json.loads(json.dumps(self.pasos))})

    def lista_de_frases(self) -> list[str]:
        """Separadas por comas, salvo «cargador, 2 W, 3 min», que es una sola cosa."""
        if self.trigger in ("plug_power_below", "plug_power_above", "plug_on_for"):
            return [self.frases.strip()] if self.frases.strip() else []
        return [f.strip() for f in self.frases.split(",") if f.strip()]

    def permiso(self, registry) -> tuple[str, tuple[str, ...]]:
        return permiso(self.trigger, (p["tool"] for p in self.pasos), registry)

    def cuando(self) -> str:
        """Como va a quedar, aunque todavía falte algo."""
        if not self.trigger:
            return "Elegí cuándo se activa"
        try:
            dias = rutinas._parse_days(",".join(map(str, self.dias)))
            texto = rutinas.describir_disparador(rutinas._validate_trigger(self.trigger), self.hora, dias, tuple(self.lista_de_frases()))
        except (ValueError, TypeError, IndexError):
            texto = "elegí al menos un día" if self.trigger == "time" else "falta completar cuándo"
        return _mayuscula(texto + (", una sola vez" if self.trigger == "time" and self.una_vez else ""))

    def nombre_propuesto(self) -> str:
        """El que se le pone si se deja vacío."""
        frases = self.lista_de_frases()
        if self.trigger == "frase":
            return _mayuscula(frases[0]) if frases else ""
        if self.trigger == "time":
            return rutinas._nombre_libre(f"Rutina de las {self.hora}")
        return rutinas._event_routine_name(rutinas._validate_trigger(self.trigger), frases[0] if frases else "") if self.trigger else ""

    def guardar(self, registry) -> int:
        """La crea o la cambia; devuelve su número. ValueError o ToolError con el motivo."""
        if not self.trigger:
            raise ValueError("Elegí cuándo se activa.")
        if self.trigger == "time" and not self.dias:
            raise ValueError("Marcá al menos un día.")
        if not self.pasos:
            raise ValueError("Agregá al menos una cosa para hacer.")
        nombre = " ".join(self.nombre.split()) or self.nombre_propuesto()
        datos = (nombre, self.hora, ",".join(map(str, sorted(self.dias))), json.dumps(self.pasos, ensure_ascii=False), registry)
        extras = dict(trigger=self.trigger, automatic=self.automatica and self.permiso(registry)[0] == "libre",
                      once=self.trigger == "time" and self.una_vez, phrases=self.lista_de_frases())
        if self.identifier is None:
            return rutinas.crear_rutina(*datos, **extras)
        rutinas.actualizar_rutina(self.identifier, *datos, **extras)
        return self.identifier
