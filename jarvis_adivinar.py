"""Adivina lo que se está escribiendo (2026-12-31, pedido del usuario: «al escribir acomo… que Jarvis me autocomplete»).

Lógica sin Tk y sin la IA: contesta en menos de un milisegundo por tecla. Las frases salen de lo que el usuario ya le pidió a
Jarvis (el historial del chat, solo en esta PC; pesa más lo reciente y lo repetido), de los comandos de sus rutinas y de la guía
de comandos. ``Adivino.completar(texto)`` devuelve lo que falta escribir, o «» si no está claro:

1. la frase entera que empieza igual (sin importar tildes ni mayúsculas);
2. si no hay, lo mismo con la última orden de una frase con varias («bajá el volumen y acomo…»);
3. si no hay, la palabra que se está escribiendo, según la anterior.

Lo que no conviene ver aparecer solo (claves, correos, números largos, mensajes para otras personas) no se aprende.
"""

from __future__ import annotations

import logging
import re
import threading
import time
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable

MINIMO = 2  # letras para empezar a adivinar una frase
MINIMO_PALABRA = 3
LARGO = 90  # más largas no son órdenes que se repitan
MEDIA_VIDA = 30.0  # días en que una frase pesa la mitad
PESO_RUTINA, PESO_GUIA = 0.6, 0.15
HISTORIAL = 6000  # mensajes

_PRIVADO = re.compile(
    r"@|https?:|\d{5,}|\b(?:clave|claves|contrasena|password|pin|token|tarjeta|cbu|cvu|dni|codigo)\b"
    r"|^(?:recorda|recuerda|acordate|acuerdate|anota|olvida|olvidate)\b"
    r"|\b(?:mandale|decile|dile|escribile|enviale|respondele|contestale|avisale|whatsapp a|mensaje a|correo a|mail a)\b|^claude\b")
_LLAMADO = re.compile(r"^\W*(?:(?:hey|oye|ey|che|hola)\W+)?jarvis\b\W*", re.IGNORECASE)
_UNION = re.compile(r"(?:,\s*(?:y\s+)?(?:despu[eé]s\s+|luego\s+)?|\s+y\s+(?:despu[eé]s\s+|luego\s+)?|;\s*)", re.IGNORECASE)
_PALABRA = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")


def plano(texto: str) -> str:
    """Sin tildes ni mayúsculas, **con el mismo largo**: la posición N es la misma letra."""
    salida = []
    for c in texto:
        base = unicodedata.normalize("NFD", c)[0].lower()
        salida.append(base if len(base) == 1 else c)
    return "".join(salida)


def limpia(texto: str) -> str:
    """La orden sola: sin «Hey Jarvis», signos de los bordes ni espacios de más."""
    return _LLAMADO.sub("", " ".join(texto.split())).strip(" .,;:!¡?¿…«»\"'")


def sirve(texto: str) -> bool:
    return 4 <= len(texto) <= LARGO and not _PRIVADO.search(plano(texto)) and _PALABRA.search(texto) is not None


class _Indice:
    """Lo aprendido. Se arma entero en un hilo y se cambia de una vez."""

    def __init__(self) -> None:
        self.pesos: dict[str, float] = defaultdict(float)  # frase plana → peso
        self.formas: dict[str, Counter] = defaultdict(Counter)  # frase plana → cómo se escribió
        self.seguras: set[str] = set()  # de las rutinas y la guía: bien escritas
        self.palabras: Counter = Counter()
        self.pares: dict[str, Counter] = defaultdict(Counter)
        self.como: dict[str, Counter] = defaultdict(Counter)  # palabra plana → cómo se escribe
        self.orden: list[tuple[str, str]] = []

    def sumar(self, texto: str, peso: float, segura: bool = False) -> None:
        texto = limpia(texto)
        if not sirve(texto):
            return
        clave = plano(texto)
        self.pesos[clave] += peso
        if segura:
            self.seguras.add(clave)
        self.formas[clave][texto] += 1
        previa = ""
        for palabra in _PALABRA.findall(texto):
            p = plano(palabra)
            self.palabras[p] += 1
            self.como[p][palabra.lower()] += 1
            if previa:
                self.pares[previa][p] += 1
            previa = p

    def cerrar(self) -> "_Indice":
        """Lo que se dijo una sola vez y tiene una palabra que nadie más usó suele ser una transcripción errada: afuera."""
        buenas = [(peso, clave) for clave, peso in self.pesos.items()
                  if sum(self.formas[clave].values()) > 1 or clave in self.seguras
                  or all(self.palabras[plano(p)] > 1 for p in _PALABRA.findall(clave))]
        buenas.sort(key=lambda x: (-x[0], len(x[1])))
        # Con tilde si alguna vez se escribió con tilde: lo que falta queda bien escrito.
        self.orden = [(clave, max(self.formas[clave].items(), key=lambda f: (f[0] != clave and plano(f[0]) != f[0].lower(), f[1]))[0]) for _peso, clave in buenas]
        return self

    # --- Consultas -------------------------------------------------------------------------------------

    def frase(self, escrito: str) -> str:
        clave = plano(escrito)
        for candidata, forma in self.orden:
            if len(candidata) > len(clave) and candidata.startswith(clave):
                return forma[len(clave):]
        return ""

    def palabra(self, escrito: str) -> str:
        encontrada = re.search(r"([^\W\d_]{%d,})$" % MINIMO_PALABRA, escrito)
        if encontrada is None:
            return ""
        empieza = plano(encontrada.group(1))
        anteriores = _PALABRA.findall(plano(escrito[:encontrada.start()]))
        juntas = self.pares.get(anteriores[-1], {}) if anteriores else {}
        mejores = [(juntas.get(p, 0) * 5 + n, p) for p, n in self.palabras.items() if n > 1 and len(p) >= len(empieza) + 2 and p.startswith(empieza)]
        if not mejores:
            return ""
        elegida = max(mejores)[1]
        return self.como[elegida].most_common(1)[0][0][len(empieza):]


class Adivino:
    def __init__(self) -> None:
        self._indice = _Indice()
        self._nuevas: list[str] = []  # lo escrito desde la última carga
        self._cerrojo = threading.Lock()
        self.cargado = 0.0

    def cargar(self, mensajes: Iterable[tuple[str, float]], rutinas: Iterable[str] = (), guia: Iterable[str] = ()) -> None:
        """``mensajes``: (texto, hace cuántos días). Se puede llamar desde un hilo."""
        indice = _Indice()
        for texto, dias in mensajes:
            indice.sumar(texto, 0.5 ** (max(0.0, dias) / MEDIA_VIDA))
        for texto in rutinas:
            indice.sumar(texto, PESO_RUTINA, segura=True)
        for texto in guia:
            indice.sumar(texto, PESO_GUIA, segura=True)
        with self._cerrojo:
            self._nuevas = []
            self._indice, self.cargado = indice.cerrar(), time.monotonic()

    def aprender(self, texto: str) -> None:
        """Lo que se acaba de mandar escrito, sin esperar a la próxima carga."""
        texto = limpia(texto)
        if sirve(texto):
            with self._cerrojo:
                self._nuevas = [texto, *(n for n in self._nuevas if n != texto)][:50]

    def completar(self, escrito: str) -> str:
        """Lo que falta escribir después de ``escrito`` («» si no se sabe)."""
        if "\n" in escrito or len(escrito) > 200:
            return ""
        llamado = _LLAMADO.match(escrito)
        resto = escrito[llamado.end():] if llamado else escrito.lstrip(" ¿¡")
        if len(resto.strip()) < MINIMO:
            return ""
        with self._cerrojo:
            indice, nuevas = self._indice, self._nuevas
        falta = self._frase(indice, nuevas, resto)
        if falta:
            return falta
        cortes = list(_UNION.finditer(resto))
        if cortes and len(ultima := resto[cortes[-1].end():].lstrip()) >= MINIMO and (falta := self._frase(indice, nuevas, ultima)):
            return falta
        return indice.palabra(resto)

    @staticmethod
    def _frase(indice: _Indice, nuevas: list[str], escrito: str) -> str:
        de_antes = indice.frase(escrito)
        if de_antes:
            return de_antes
        clave = plano(escrito)
        return next((n[len(clave):] for n in nuevas if len(n) > len(clave) and plano(n).startswith(clave)), "")


# --- De dónde salen --------------------------------------------------------------------------------------------

def de_la_guia() -> list[str]:
    """Los ejemplos de la guía de comandos que se pueden escribir tal cual."""
    from jarvis_comandos import CATALOGO

    frases = []
    for seccion in CATALOGO:
        for comando in seccion.comandos:
            frases += [f for f in comando.frase.split(" / ") if " " in f.strip() and not re.search(r"[…(]|\bF9\b", f)]  # «Mayús + F9» no se escribe
    return frases


def del_historial() -> list[tuple[str, float]]:
    import jarvis_core as core

    with core.conexion_db() as connection:
        filas = connection.execute(
            "SELECT contenido, julianday('now') - julianday(creado) FROM mensajes WHERE rol = 'user' AND length(contenido) <= ? "
            "ORDER BY id DESC LIMIT ?", (LARGO + 30, HISTORIAL)).fetchall()
    return [(str(texto), float(dias or 0.0)) for texto, dias in filas]


def de_las_rutinas() -> list[str]:
    import jarvis_routines

    return [frase for rutina in jarvis_routines.listar_automatizaciones()
            if rutina.active and rutina.trigger == jarvis_routines.DISPARADOR_FRASE for frase in rutina.phrases]


def cargar_todo(adivino: Adivino) -> None:
    """En un hilo: lee todo y lo deja listo."""
    partes = []
    for leer in (del_historial, de_las_rutinas, de_la_guia):
        try:
            partes.append(leer())
        except Exception:
            logging.exception("Autocompletar: no pude leer las frases (%s).", leer.__name__)
            partes.append([])
    adivino.cargar(*partes)
