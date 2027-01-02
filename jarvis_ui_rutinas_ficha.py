"""La ficha de una rutina y «Nueva rutina» (2027-01-02, los diseños D y A del lienzo «Rutinas de Jarvis: cinco diseños»).

Los cambios se hacen sobre un ``Borrador`` y recién se guardan con «Guardar». Las dos pantallas usan las mismas piezas: cuándo
(``_t_cuando``), los pasos en cadena (``_t_pasos``, con el buscador de acciones y los datos de cada una) y el permiso. ``Ficha`` es
parte de ``jarvis_ui_rutinas.Rutinas``: usa su estado (``self.m``) y sus campos de texto.
"""

from __future__ import annotations

import re
from tkinter import filedialog

import jarvis_routine_form as form
import jarvis_routines
import jarvis_rutinas_textos as textos
from jarvis_tool_registry import ToolError, ToolRisk
from jarvis_ui_ajustes_tarjetas import ALTO_C, BORDE, FONDO, HIELO, LINEA, NARANJA, PANEL, TENUE, TINTA

VERDE, ROJO = "#7FD6A8", "#FF9C8F"
DIAS = ("L", "M", "M", "J", "V", "S", "D")
HDMI = (("", "Cualquiera"), *((f"HDMI {n}", f"HDMI {n}") for n in range(1, 5)))
CERRADA = dict(borrador=None, cuando=False, agregando=False, categoria="", buscar_accion="", accion=None, borrar=False, salir=None, error="", aviso="")
RUTAS = {("open_program", "target"), ("open_file", "path")}  # se pueden elegir con «Examinar»


class Ficha:
    # --- Abrir, cerrar y guardar --------------------------------------------------------------------------

    @property
    def sucia(self) -> bool:
        """Hay algo sin guardar."""
        return self.m.borrador is not None and (self.m.borrador != self._original or self.m.accion is not None)

    def _si_puedo(self, hacer) -> None:
        """``hacer`` ahora o, con cambios sin guardar, después de preguntar."""
        if self.sucia:
            self._cambiar(salir=hacer)
            self._hasta("salir")
        else:
            hacer()

    def abrir(self, identifier: int) -> None:
        if self.m.borrador is None or self.m.borrador.identifier != identifier:
            self._si_puedo(lambda: self._abrir(identifier))

    def _abrir(self, identifier: int) -> None:
        rutina = next((r for r in self.m.rutinas if r.identifier == identifier), None)
        if rutina is None:
            return
        if not self.ancha:
            self._volver_a = self.lienzo.yview()[0]
            self.lienzo.yview_moveto(0)
        self._original = textos.Borrador.de(rutina)
        self._cambiar(**{**CERRADA, "borrador": self._original.copia()})

    def crear(self) -> None:
        def empezar() -> None:
            self._volver_a = self.lienzo.yview()[0]
            self.lienzo.yview_moveto(0)
            self._original = textos.Borrador()
            self._cambiar(**{**CERRADA, "borrador": textos.Borrador()})
        self._si_puedo(empezar)

    def _soltar_ficha(self) -> None:
        self._original = None
        for clave, valor in CERRADA.items():
            setattr(self.m, clave, valor)

    def cerrar(self) -> None:
        self._si_puedo(self._cerrar)

    def _cerrar(self) -> None:
        era_chica = not self.ancha
        self._soltar_ficha()
        self._cambiar()
        if era_chica:
            self.lienzo.yview_moveto(self.__dict__.pop("_volver_a", 0.0))

    def guardar(self) -> bool:
        b = self.m.borrador
        if self.m.accion is not None and not self._aceptar_accion():  # quedó una acción a medio completar
            return False
        nueva = b.identifier is None
        try:
            identifier = b.guardar(self.registry)
        except (ValueError, ToolError) as error:
            texto = str(error)
            self._cambiar(error=texto[:1].upper() + texto[1:])
            self._hasta("error")
            return False
        if nueva:
            self._soltar_ficha()
            self.leer()
            self._marcar(identifier)
        else:
            self._original = b.copia()
            self._cambiar(cuando=False, agregando=False, error="", aviso="Guardada.")
            self.leer()
        return True

    def _descartar(self) -> None:
        self._cambiar(borrador=self._original.copia(), cuando=False, agregando=False, accion=None, error="", aviso="", salir=None)

    def _salir(self, como: str) -> None:
        """La respuesta a «tenés cambios sin guardar»."""
        seguir = self.m.salir
        self._cambiar(salir=None)
        if como == "guardar":
            if self.guardar():
                seguir()
        elif como == "descartar":
            self._descartar()
            seguir()

    def _eliminar(self) -> None:
        jarvis_routines.eliminar_rutina(self.m.borrador.identifier)
        self._soltar_ficha()
        self.leer()

    def _probar(self) -> None:
        if self.app.busy:
            self._cambiar(error="Jarvis está con otra cosa. Esperá a que termine y probá de nuevo.")
            return
        self._cambiar(error="", aviso="La estoy haciendo.")
        self.app._run_routine_from_mobile(self.m.borrador.identifier, desde="desde Rutinas")

    def _escape_ficha(self) -> None:
        m = self.m
        if m.salir is not None or m.borrar:
            self._cambiar(salir=None, borrar=False)
        elif m.accion is not None:
            self._cambiar(accion=None)
        elif m.agregando:
            self._cambiar(agregando=False, categoria="", buscar_accion="")
        elif m.cuando:
            self._cambiar(cuando=False)
        else:
            self.cerrar()

    # --- Lo que se escribe ---------------------------------------------------------------------------------

    def _editar(self, **cambios) -> None:
        for clave, valor in cambios.items():
            setattr(self.m.borrador, clave, valor)
        self._cambiar(error="", aviso="", borrar=False)

    def _escribio_ficha(self, clave: str, valor: str) -> None:
        if self.m.borrador is None:
            return
        if clave in ("nombre", "frases", "hora"):
            self._editar(**{clave: valor})
        elif clave == "buscar_accion":
            self._cambiar(buscar_accion=valor)
        elif clave.startswith("dato ") and self.m.accion is not None:
            self._dato_de_accion(clave[5:], valor)

    def _enter_ficha(self, clave: str) -> None:
        if clave == "buscar_accion":
            encontradas = self._acciones()
            if encontradas:
                self._elegir_accion(encontradas[0][3])
        elif clave.startswith("dato "):
            self._aceptar_accion()
        else:
            self.lienzo.focus_set()

    # --- Cuándo ------------------------------------------------------------------------------------------

    def _elegir_grupo(self, grupo) -> None:
        if textos.grupo_de(self.m.borrador.trigger) is not grupo:
            self._editar(trigger=grupo[3][0][0], frases=next(iter(jarvis_routines.ACCIONES_PREVIAS.values())) if grupo[0] == "accion" else "")

    def _elegir_opcion(self, trigger: str) -> None:
        b = self.m.borrador
        campo = lambda t: form.TEXTOS_CAMPO.get(t, form.TEXTOS_PROGRAMA)[0][:8] if t in form.DISPARADORES_CON_TEXTO else ""
        self._editar(trigger=trigger, frases=b.frases if campo(trigger) == campo(b.trigger) else "")  # la app o la entrada sirven igual

    def _dia(self, dia: int) -> None:
        dias = set(self.m.borrador.dias) ^ {dia}
        self._editar(dias=tuple(sorted(dias)))

    # --- Acciones ------------------------------------------------------------------------------------------

    def _acciones(self) -> list:
        """Las que se ofrecen: las de lo buscado o las de la categoría abierta."""
        todas = form.catalogo_acciones(self.registry)
        if self.m.buscar_accion.strip():
            return form.filtrar_acciones(todas, self.m.buscar_accion, self.registry)
        return [a for a in todas if a[0] == self.m.categoria]

    def _abrir_categoria(self, categoria: str) -> None:
        self._cambiar(agregando=True, categoria=categoria, buscar_accion="")
        self._hasta("elegir")

    def _elegir_accion(self, herramienta: str) -> None:
        from jarvis_ui_rutinas import Accion

        valores = textos.valores_iniciales(self.registry, herramienta)
        self._cambiar(accion=Accion(None, herramienta, valores), agregando=False, categoria="", buscar_accion="", error="", aviso="")
        if not textos.campos_de(self.registry, herramienta, valores):
            self._aceptar_accion()
        else:
            self._hasta("accion")

    def _cambiar_paso(self, indice: int) -> None:
        from jarvis_ui_rutinas import Accion

        accion = self.m.accion
        if accion is not None and accion.indice == indice:
            self._cambiar(accion=None)
            return
        if accion is not None and not self._aceptar_accion():
            return
        paso = self.m.borrador.pasos[indice]
        valores = {**textos.valores_iniciales(self.registry, paso["tool"]), **paso["arguments"]}
        valores = {c: v if isinstance(v, bool) else str(v) if isinstance(v, int) else v for c, v in valores.items()}
        self._cambiar(accion=Accion(indice, paso["tool"], valores), agregando=False, error="", aviso="")
        self._hasta("accion")

    def _dato_de_accion(self, clave: str, valor) -> None:
        self.m.accion.valores[clave] = valor
        self.m.accion.error = ""
        self._cambiar(aviso="")

    def _aceptar_accion(self) -> bool:
        accion, b = self.m.accion, self.m.borrador
        try:
            if accion.indice is None and len(b.pasos) >= jarvis_routines.MAX_PASOS:
                raise ValueError(f"Como máximo {jarvis_routines.MAX_PASOS} acciones.")
            datos = textos.argumentos(self.registry, accion.herramienta, accion.valores)
        except (ValueError, ToolError) as error:
            accion.error = str(error)[:1].upper() + str(error)[1:]
            self._cambiar()
            self._hasta("accion")
            return False
        paso = {"tool": accion.herramienta, "arguments": datos}
        if accion.indice is None:
            b.pasos.append(paso)
        else:
            b.pasos[accion.indice] = paso
        self._cambiar(accion=None, error="", aviso="")
        return True

    def _sacar(self, indice: int) -> None:
        del self.m.borrador.pasos[indice]
        self._cambiar(accion=None, error="", aviso="")

    def _mover_paso(self, indice: int, hacia: int) -> None:
        if self._aceptar_accion():
            pasos = self.m.borrador.pasos
            pasos[indice], pasos[indice + hacia] = pasos[indice + hacia], pasos[indice]
            self._cambiar_paso(indice + hacia)

    def _examinar(self, clave: str) -> None:
        ruta = filedialog.askopenfilename(parent=self.lienzo, title="Elegí el programa o archivo", filetypes=[
            ("Programas y accesos directos", "*.exe *.lnk *.bat *.url"), ("Todos", "*.*")])
        if ruta and self.m.accion is not None:
            self._dato_de_accion(clave, ruta.replace("/", "\\"))

    # --- Las pantallas --------------------------------------------------------------------------------------

    def _dibujar_ficha_sola(self, x, w) -> float:
        """En una ventana angosta, la ficha ocupa la sección."""
        self._boton("volver", x, 18, 112, "Rutinas", self.cerrar)
        self.l(x + 17, 34, x + 11, 40, x + 17, 46, color=TINTA, g=2)
        return self._caja(self._t_ficha, x, 72, w)

    def _dibujar_nueva(self, x, w) -> float:
        m = self.m
        self.t(x, 40, "Nueva rutina", 26, HIELO, b=True)
        bw, cw = self._medida("Guardar"), self._medida("Cancelar")
        self._boton("guardar", x + w - bw, 18, bw, "Guardar", self.guardar, primario=True)
        self._boton("cancelar", x + w - bw - 10 - cw, 18, cw, "Cancelar", self.cerrar)
        y = 72
        if m.salir is not None:
            y = self._caja(self._t_salir, x, y, w, NARANJA) + 10
        if m.error:
            self._lugares["error"] = (y, 40)
            y = self._p(x, y + 4, w, m.error, ROJO) + 12
        cuando = lambda cx, cy, cw_: self._t_cuando(cx, self._titulo(cx, cy, cw_, "1. Cuándo"), cw_)
        que = lambda cx, cy, cw_: self._t_pasos(cx, self._titulo(cx, cy, cw_, "2. Qué hace") + 2, cw_)
        if self.ancha:
            mitad = (w - 12) / 2
            izquierda = self._caja(self._t_como, x, self._caja(cuando, x, y, mitad) + 10, mitad)
            return self._caja(self._t_queda, x, max(izquierda, self._caja(que, x + mitad + 12, y, mitad)) + 10, w)
        for pintar in (cuando, que, self._t_como, self._t_queda):
            y = self._caja(pintar, x, y, w) + 10
        return y

    def _t_como(self, x, y, w) -> float:
        b = self.m.borrador
        y = self._titulo(x, y, w, "3. Cómo")
        ancho = w if w < 560 else (w - 20) / 2
        self.t(x, y + 9, "Nombre", 15, TENUE)
        fin = self._caja_texto("nombre", b.nombre, x, y + 24, ancho, pista=b.nombre_propuesto() or "Opcional")
        if ancho == w:
            return self._t_permiso(x, fin + 12, w)
        return max(fin, self._t_permiso(x + ancho + 20, y, ancho))

    def _t_queda(self, x, y, w) -> float:
        """Cómo quedó, en una frase."""
        b = self.m.borrador
        pasos = [textos.paso_en_palabras(self.registry, p["tool"], p["arguments"]) for p in b.pasos]
        if not b.trigger or not pasos:
            texto = b.cuando() + ("; después, qué hace." if not b.trigger else ": falta elegir qué hace.")
        else:
            antes = {"frase": "Sin preguntar.", "cuenta": "Avisa antes, con una cuenta atrás."}.get(
                b.permiso(self.registry)[0], "Sin preguntar." if b.automatica else "Pregunta antes.")
            texto = f"{b.cuando()}: {'; '.join(p[:1].lower() + p[1:] for p in pasos)}. {antes}"
        return self._p(x, y + 4, w, texto, TINTA, 6, 16) + 2

    def _t_ficha(self, x, y, w) -> float:
        m, b, guardada = self.m, self.m.borrador, self._guardada()
        if m.salir is not None:
            y = self._t_salir(x, y, w) + 16
        libre = 66 + (46 if self.ancha else 0)
        self._en_campo("nombre", b.nombre, x, y + 24, w - libre, 24, "Nombre", PANEL)
        self.l(x, y + 46, x + w - libre - 8, y + 46, color=LINEA)
        if guardada is not None:
            self._interruptor(x + w - (46 if self.ancha else 0), y + 24, guardada.active)
            self.zona("llave", x + w - libre + 4, y + 3, 62, 42, lambda: self._alternar(guardada))
        if self.ancha:
            self._equis("cerrar ficha", x + w - 36, y + 2, self.cerrar)
        y += 64
        # El primer eslabón: cuándo
        bw = self._medida("Cambiar")
        renglones = self.renglones(b.cuando(), w - 56 - bw - 12, 4, 18, negrita=True)
        alto = max(62, 22 + 23 * len(renglones) + 18)
        self._eslabon(x, y, alto, textos.icono_cuando(b.trigger) if b.trigger else "rutinas", "", NARANJA)
        self.t(x + 56, y + 9, "Se activa", 15, TENUE)
        for i, linea in enumerate(renglones):
            self.t(x + 56, y + 31 + i * 23, linea, 18, b=True)
        self._boton("cambiar cuando", x + w - bw, y, bw, "Listo" if m.cuando else "Cambiar", lambda: self._cambiar(cuando=not m.cuando), elegido=m.cuando)
        y += alto
        if m.cuando:
            fin = self._alto_de(self._t_cuando, w - 56)
            self.l(x + 20, y, x + 20, y + fin + 16, color=LINEA, g=2)
            y = self._t_cuando(x + 56, y, w - 56) + 16
        y = self._t_pasos(x, y, w) + 16
        self.l(x, y, x + w, y, color=LINEA)
        y = self._t_permiso(x, y + 12, w) + 14
        return self._t_pie(x, y, w)

    def _t_pie(self, x, y, w) -> float:
        m = self.m
        if m.error:
            if not self._mudo:
                self._lugares["error"] = (y, 60)
            y = self._p(x, y, w, m.error, ROJO) + 10
        elif m.aviso:
            y = self._p(x, y, w, m.aviso, VERDE, 2) + 10
        if m.borrar:
            y = self._p(x, y, w, f"¿Elimino «{self._original.nombre}»? No se puede deshacer.", TINTA, 3, 16) + 10
            return self._botones(x, y, w, (("si eliminar", "Sí, eliminar", self._eliminar, "", True, True), ("no eliminar", "No", lambda: self._cambiar(borrar=False), "", False, True)))
        if self.sucia:
            return self._botones(x, y, w, (("guardar", "Guardar cambios", self.guardar, "", True, True), ("descartar", "Descartar", self._descartar, "", False, True)))
        cw = (w - 8) / 2
        self._boton("probar", x, y, cw, "Probar ahora", self._probar)
        self._boton("eliminar", x + cw + 8, y, cw, "Eliminar", lambda: self._cambiar(borrar=True, aviso="", error=""))
        return y + 44

    def _t_salir(self, x, y, w) -> float:
        if not self._mudo:
            self._lugares["salir"] = (y, 120)
        y = self._p(x, y + 2, w, "Tenés cambios sin guardar.", TINTA, 2, 17) + 10
        return self._botones(x, y, w, (("salir guardar", "Guardar", lambda: self._salir("guardar"), "", True, True), ("salir descartar", "Descartar", lambda: self._salir("descartar"), "", False, True),
                                       ("salir no", "Seguir editando", lambda: self._cambiar(salir=None), "", False, True)))

    # --- Piezas ------------------------------------------------------------------------------------------

    def _alto_de(self, pintar, w: float) -> float:
        previo, self._mudo = self._mudo, True
        try:
            return pintar(0, 0, w)
        finally:
            self._mudo = previo

    def _eslabon(self, x, y, alto, icono: str, numero: str, color: str, ultimo: bool = False) -> None:
        if not ultimo:
            self.l(x + 20, y + 40, x + 20, y + alto, color=LINEA, g=2)
        self.r(x, y, 40, 40, FONDO, color, 2)
        if numero:
            self.t(x + 20, y + 20, numero, 18, color, b=True, ancla="center")
        else:
            self.icono(icono, x + 20, y + 20, 22, color)

    def _equis(self, nombre: str, x, y, accion) -> None:
        """Un ✕ de 36 × 44."""
        cx, cy = x + 18, y + 22
        self.l(cx - 6, cy - 6, cx + 6, cy + 6, color=TENUE, g=2)
        self.l(cx + 6, cy - 6, cx - 6, cy + 6, color=TENUE, g=2)
        self.zona(nombre, x, y, 36, 44, accion)

    def _opciones(self, prefijo: str, opciones, elegidas, tocar, x, y, w) -> float:
        """[(clave, texto)] para tocar, de corrido y al renglón de abajo si no entran."""
        cx = x
        for clave, texto in opciones:
            bw = min(w, max(44, self.medir(texto, 15, negrita=True) + 26))
            if cx > x and cx + bw > x + w:
                cx, y = x, y + 50
            self._boton(f"{prefijo} {clave}", cx, y, bw, texto, lambda c=clave: tocar(c), elegido=clave in elegidas)
            cx += bw + 6
        return y + 44

    def _t_cuando(self, x, y, w) -> float:
        b = self.m.borrador
        actual = textos.grupo_de(b.trigger) if b.trigger else None
        columnas = 3 if w >= 560 else 2
        cw = (w - 6 * (columnas - 1)) / columnas
        for i, grupo in enumerate(textos.CUANDO):
            cx, cy, aca = x + (i % columnas) * (cw + 6), y + (i // columnas) * 60, grupo is actual
            self.r(cx, cy, cw, 54, HIELO if aca else FONDO, HIELO if aca else LINEA)
            self.icono(grupo[1], cx + 24, cy + 27, 22, FONDO if aca else HIELO)
            lineas = self.renglones(grupo[2], cw - 56, 2, 15, negrita=aca)
            for j, linea in enumerate(lineas):
                self.t(cx + 46, cy + 27 + (j - (len(lineas) - 1) / 2) * 19, linea, 15, FONDO if aca else TINTA, b=aca)
            self.zona(f"cuando {grupo[0]}", cx, cy, cw, 54, lambda g=grupo: self._elegir_grupo(g))
        y += ((len(textos.CUANDO) + columnas - 1) // columnas) * 60 - 6
        if actual is None:
            return y
        if len(actual[3]) > 1:
            y = self._opciones("opcion", actual[3], {b.trigger}, self._elegir_opcion, x, y + 12, w)
        if b.trigger == "time":
            return self._t_hora(x, y + 12, w)
        if b.trigger not in form.DISPARADORES_CON_TEXTO:
            return y
        etiqueta, ejemplo = form.TEXTOS_CAMPO.get(b.trigger, form.TEXTOS_PROGRAMA)
        y = self._p(x, y + 12, w, etiqueta.rstrip(":"), TINTA, 2) + 6
        if b.trigger == "after_action":
            acciones = [(t, t[:1].upper() + t[1:]) for t in jarvis_routines.ACCIONES_PREVIAS.values()]
            y = self._opciones("previa", acciones, {b.frases}, lambda t: self._editar(frases=t), x, y, w)
        elif b.trigger in ("tv_input", "tv_left_input"):
            y = self._opciones("entrada", HDMI, {b.frases}, lambda t: self._editar(frases=t), x, y, w)
        else:
            y = self._caja_texto("frases", b.frases, x, y, w)
        return self._p(x, y + 6, w, ejemplo, TENUE, 5, 14)

    def _t_hora(self, x, y, w) -> float:
        b = self.m.borrador
        self.t(x, y + 22, "Hora", 15, TENUE)
        self._caja_texto("hora", b.hora, x + 48, y, 92, "08:00")
        mal = re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?", b.hora) is None
        if mal:
            self.t(x + 152, y + 22, "Así: 08:30", 15, ROJO, ancho=w - 152)
        y += 52
        for i, letra in enumerate(DIAS):
            self._boton(f"dia {i + 1}", x + i * 48, y, 44, letra, lambda d=i + 1: self._dia(d), elegido=i + 1 in b.dias)
        y += 52
        self.t(x, y + 21, "Solo una vez, y después se pausa", 15, ancho=w - 66)
        self._interruptor(x + w, y + 21, b.una_vez)
        self.zona("una vez", x - 4, y, w + 8, 42, lambda: self._editar(una_vez=not b.una_vez))
        return y + 42

    def _t_pasos(self, x, y, w) -> float:
        m, b = self.m, self.m.borrador
        for i, paso in enumerate(b.pasos):
            abierta = m.accion is not None and m.accion.indice == i
            lineas = self.renglones(textos.paso_en_palabras(self.registry, paso["tool"], paso["arguments"]), w - 56 - 34 - 42, 3, 16)
            alto = max(56, 20 * len(lineas) + 28)
            extra = self._alto_de(self._t_accion, w - 56) + 14 if abierta else 0
            self._eslabon(x, y, alto + extra, "", str(i + 1), HIELO)
            self.icono(textos.icono_paso(paso["tool"]), x + 67, y + 20, 22, HIELO)
            for j, linea in enumerate(lineas):
                self.t(x + 90, y + 20 + j * 20, linea, 16)
            self.zona(f"paso {i}", x + 50, y - 2, w - 50 - 40, 44 + 20 * (len(lineas) - 1), lambda n=i: self._cambiar_paso(n))
            self._equis(f"sacar {i}", x + w - 36, y - 2, lambda n=i: self._sacar(n))
            y += alto
            if abierta:
                y = self._t_accion(x + 56, y, w - 56) + 14
        nueva = m.accion is not None and m.accion.indice is None
        self._eslabon(x, y, 40, "mas", "", BORDE, True)
        if nueva:
            return self._t_accion(x + 56, y, w - 56)
        if not m.agregando and b.pasos:
            self._boton("agregar", x + 56, y - 2, self._medida("Agregar una acción"), "Agregar una acción", lambda: (self._cambiar(agregando=True, accion=None), self._hasta("elegir")))
            return y + 42
        return self._t_elegir(x + 56, y, w - 56)

    def _t_elegir(self, x, y, w) -> float:
        """Qué más hace: se busca o se elige por categoría."""
        m, arriba = self.m, y
        self.r(x, y, w, 44, FONDO, HIELO)
        self.icono("lupa", x + 22, y + 22, 18, TENUE)
        self._en_campo("buscar_accion", m.buscar_accion, x + 42, y + 22, w - 54, pista="Buscar qué hacer: volumen, netflix, luz…")
        y += 52
        if m.categoria or m.buscar_accion.strip():
            if not m.buscar_accion.strip():
                self._boton("todas", x, y, 92, "Volver", lambda: self._cambiar(categoria=""))
                self.t(x + 106, y + 22, m.categoria, 16, HIELO, b=True, ancho=w - 106)
                y += 50
            encontradas = self._acciones()
            if not encontradas:
                y = self._p(x, y, w, "No hay ninguna acción así. Probá con otra palabra.") + 6
            for categoria, titulo, descripcion, nombre in encontradas:
                self.r(x, y, w, 58, FONDO, LINEA)
                self.icono(textos.icono_paso(nombre), x + 26, y + 29, 22, HIELO)
                self.t(x + 52, y + 20, titulo, 16, b=True, ancho=w - 64)
                self.t(x + 52, y + 41, descripcion or categoria, 14, TENUE, ancho=w - 64)
                self.zona(f"accion {nombre}", x, y, w, 58, lambda n=nombre: self._elegir_accion(n))
                y += 62
        else:
            columnas = max(3, min(7, int(w // 72)))
            columnas -= columnas > 4 and len(textos.COSAS) % columnas == 1  # que no quede una sola abajo
            cw = (w - 5 * (columnas - 1)) / columnas
            for i, (categoria, icono, texto) in enumerate(textos.COSAS):
                cx, cy = x + (i % columnas) * (cw + 5), y + (i // columnas) * 69
                self.r(cx, cy, cw, 64, ALTO_C, LINEA)
                self.icono(icono, cx + cw / 2, cy + 23, 22, HIELO)
                self.t(cx + cw / 2, cy + 48, texto, 14, ancla="center", ancho=cw - 6)
                self.zona(f"categoria {categoria}", cx, cy, cw, 64, lambda c=categoria: self._abrir_categoria(c))
            y += ((len(textos.COSAS) + columnas - 1) // columnas) * 69
        if not self._mudo:
            self._lugares["elegir"] = (arriba, y - arriba)
        return y

    def _t_accion(self, x, y, w) -> float:
        """Los datos de una acción: una lista para tocar o un campo por cada uno."""
        accion, arriba = self.m.accion, y
        self._y_accion = y
        definicion = self.registry.get(accion.herramienta)
        _categoria, titulo, descripcion = form.CATALOGO.get(accion.herramienta, ("", definicion.display_name, ""))
        y = self._p(x, y, w, titulo, HIELO, 2, 17) + 2
        y = self._p(x, y, w, f"{descripcion}{'' if definicion.risk is ToolRisk.LOW else ' Pide permiso, salvo en las rutinas por frase.'}", TENUE, 4) + 8
        for clave, campo, obligatorio in textos.campos_de(self.registry, accion.herramienta, accion.valores):
            y = self._t_dato(clave, campo, obligatorio, x, y, w) + 12
        if accion.error:
            y = self._p(x, y, w, accion.error, ROJO) + 10
        botones = [("accion lista", "Agregar" if accion.indice is None else "Listo", self._aceptar_accion, "", True, True), ("accion no", "Cancelar", lambda: self._cambiar(accion=None), "", False, True)]
        if accion.indice is not None:
            i, n = accion.indice, len(self.m.borrador.pasos)
            if i > 0:
                botones.append(("subir", "Subir", lambda: self._mover_paso(i, -1), "", False, True))
            if i < n - 1:
                botones.append(("bajar", "Bajar", lambda: self._mover_paso(i, 1), "", False, True))
        y = self._botones(x, y, w, botones)
        if not self._mudo:
            self._lugares["accion"] = (arriba - 50, y - arriba + 50)
        return y

    def _t_dato(self, clave: str, campo: dict, obligatorio: bool, x, y, w) -> float:
        herramienta, valores = self.m.accion.herramienta, self.m.accion.valores
        valor = valores.get(clave)
        y = self._p(x, y, w, form.ETIQUETAS_CAMPO.get(clave, clave) + ("" if obligatorio else " (opcional)"), TENUE, 2, 14) + 4
        elegir = lambda v: self._dato_de_accion(clave, v if obligatorio or v != valores.get(clave) else None)  # lo opcional se destilda
        if "enum" in campo:
            opciones = [(v, (e := form.etiqueta_valor(herramienta, v))[:1].upper() + e[1:]) for v in campo["enum"]]
            return self._opciones(f"valor {clave}", opciones, {valor}, elegir, x, y, w)
        if campo.get("type") == "boolean":
            return self._opciones(f"valor {clave}", ((True, "Sí"), (False, "No")), {valor}, elegir, x, y, w)
        texto = "" if valor is None else str(valor)
        if campo.get("type") == "integer":
            fin = self._caja_texto(f"dato {clave}", texto, x, y, 110)
            if "minimum" in campo and "maximum" in campo:
                self.t(x + 122, y + 22, f"De {campo['minimum']} a {campo['maximum']}", 15, TENUE, ancho=w - 122)
            return fin
        if "examples" in campo:
            sugeridos = list(textos.sugeridos_de(self.registry, herramienta).items())[:16]
            y = self._opciones(f"valor {clave}", [(v, e[:1].upper() + e[1:]) for e, v in sugeridos], {valor}, elegir, x, y, w) + 6
            return self._caja_texto(f"dato {clave}", next((e for e, v in sugeridos if v == valor), texto), x, y, w, "Otra")
        if (herramienta, clave) in RUTAS:
            bw = self._medida("Examinar")
            self._boton("examinar", x + w - bw, y, bw, "Examinar", lambda: self._examinar(clave))
            return self._caja_texto(f"dato {clave}", texto, x, y, w - bw - 8)
        return self._caja_texto(f"dato {clave}", texto, x, y, w)

    def _t_permiso(self, x, y, w) -> float:
        b = self.m.borrador
        clase, por_que = b.permiso(self.registry)
        self.t(x, y + 9, "Cuando la digas" if clase == "frase" else "Cuando pase", 15, TENUE)
        y += 24
        if clase == "frase":
            return self._p(x, y, w, "La hace enseguida, sin preguntar." + (" Antes de apagar la PC, sí pregunta." if any(p["tool"] == "power_control" for p in b.pasos) else ""), TINTA)
        if clase == "cuenta":
            return self._p(x, y, w, "Avisa con una cuenta atrás de un minuto y, si no la cancelás, la hace.", TINTA)
        if clase == "pregunta":
            return self._p(x, y, w, "Siempre pregunta, por " + ", ".join(f"«{n}»" for n in por_que) + ".", TINTA, 4)
        cw = (w - 4) / 2
        self._boton("preguntar", x, y, cw, "Preguntame", lambda: self._editar(automatica=False), elegido=not b.automatica)
        self._boton("sola", x + cw + 4, y, cw, "Hacela sola", lambda: self._editar(automatica=True), elegido=b.automatica)
        return y + 44


__all__ = ["Ficha"]
