"""La sección RUTINAS en tarjetas con su ficha (2027-01-02): lo que dice, lo que guarda y que nada se corte ni se pise. Con una base
temporal. Los clics de punta a punta, en test_clics_ventana."""

import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import jarvis_core as core
import jarvis_costumbres
import jarvis_routine_form as form
import jarvis_routines
import jarvis_rutinas_textos as textos
import jarvis_ui_rutinas as ui
from jarvis_tools import crear_registro_herramientas


def paso(herramienta, **argumentos):
    return {"tool": herramienta, "arguments": argumentos}


LUZ, VOLUMEN = paso("lights_control", action="brightness", level=20), paso("set_system_volume", percentage=45)
EJEMPLOS = [  # nombre, disparador, frases, pasos, automática, activa
    ("Modo cine", "frase", ["modo cine"], [LUZ, paso("tv_control", action="hdmi1"), paso("configure_display", action="extend", monitor=3), VOLUMEN], False, True),
    ("Acomodar todas las ventanas del monitor de la izquierda", "frase", ["ordená todas las ventanas del monitor", "ordená todo"],
     [paso("move_window", app="Brave", monitor=2, position="left")], False, True),
    ("Muchas cosas", "frase", ["muchas cosas"], [VOLUMEN] * 15, False, False),
    ("Auriculares puestos", "headphones_connected", [], [paso("set_output_device", device="headphones")], True, True),
    ("Tele como monitor", "tv_left_input", ["HDMI 2"], [paso("configure_display", action="extend", monitor=3)], False, True),
    ("Dormir", "time", [], [paso("lights_control", action="off"), paso("power_control", action="sleep")], False, True),
    ("Inicio", "time", [], [VOLUMEN], False, False)]


class _ConBase(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        for parche in (patch.object(core, "DB_PATH", Path(carpeta.name) / "prueba.db"), patch.object(core, "_database_initialized", False)):
            parche.start()
            self.addCleanup(parche.stop)
        core.inicializar_base_datos()
        self.registry = crear_registro_herramientas(Mock())

    def crear(self, nombre, disparador, frases, pasos, automatica=False, activa=True):
        ident = jarvis_routines.crear_rutina(nombre, "09:00", "1,2,3,4,5", json.dumps(pasos), self.registry, trigger=disparador, phrases=frases, automatic=automatica)
        if not activa:
            jarvis_routines.cambiar_estado_rutina(ident, False)
        return ident

    def rutina(self, ident):
        return next(r for r in jarvis_routines.listar_automatizaciones() if r.identifier == ident)


class TextosTests(_ConBase):
    def test_estan_todos_los_disparadores_y_las_categorias(self):
        import jarvis_iconos

        self.assertEqual({t for g in textos.CUANDO for t, _n in g[3]}, {t for t, _n in form.DISPARADORES})
        self.assertEqual({c for c, _i, _n in textos.COSAS}, {a[0] for a in form.catalogo_acciones(self.registry)})
        for icono in {g[1] for g in textos.CUANDO} | {i for _c, i, _n in textos.COSAS} | {"mas", "lupa", "ajustes"}:
            self.assertIn(icono, jarvis_iconos.FIGURAS)
        for (herramienta, accion), campo in textos.NECESARIOS.items():
            propiedades = self.registry.get(herramienta).parameters["properties"]
            self.assertIn(accion, propiedades["action"]["enum"])
            self.assertIn(campo, [c for c, _d, falta in textos.campos_de(self.registry, herramienta, {"action": accion}) if falta])
        for herramienta, por_accion in textos.CAMPOS.items():
            propiedades = self.registry.get(herramienta).parameters["properties"]
            self.assertLessEqual({c for campos in por_accion.values() for c in campos}, set(propiedades))
            self.assertLessEqual(set(por_accion) - {""}, set(propiedades["action"]["enum"]))

    def test_los_pasos_en_palabras(self):
        for p, espera in ((LUZ, "Poner las luces al 20 %"), (VOLUMEN, "Poner el volumen al 45 %"), (paso("open_program", target=r"C:\Juegos\Steam\steam.exe"), "Abrir «steam»"),
                          (paso("configure_display", action="disable", monitor=2), "Desactivar el monitor 2"), (paso("power_control", action="shutdown"), "Apagar la PC"),
                          (paso("say_text", text="Hola"), "Decir «Hola»"), (paso("routine_wait", seconds=5), "Esperar 5 segundos"),
                          (paso("tv_control", action="volume_up", steps=3), "Subir el volumen de la tele (3 pasos)")):
            self.assertEqual(textos.paso_en_palabras(self.registry, p["tool"], p["arguments"]), espera)

    def test_como_se_hace_cada_una(self):
        dicen = {n: textos.como(self.rutina(self.crear(n, *resto)), self.registry) for n, *resto in EJEMPLOS}
        self.assertEqual(dicen, {"Modo cine": "", EJEMPLOS[1][0]: "", "Muchas cosas": "Pausada", "Auriculares puestos": "Sola", "Tele como monitor": "Pregunta",
                                 "Dormir": "Avisa", "Inicio": "Pausada"})
        buscar = lambda x: {r.name for r in jarvis_routines.listar_automatizaciones() if textos.coincide(r, x, self.registry)}  # noqa: E731
        self.assertEqual(buscar("pausada"), {"Muchas cosas", "Inicio"})
        self.assertEqual(buscar("SOLA"), {"Auriculares puestos"})
        self.assertEqual(buscar("monitor 3"), {"Modo cine", "Tele como monitor"})
        self.assertEqual(buscar("nada de eso"), set())

    def test_un_borrador_sin_cambios_guarda_lo_mismo(self):
        for ejemplo in EJEMPLOS:
            antes = self.rutina(self.crear(*ejemplo))
            b = textos.Borrador.de(antes)
            self.assertEqual(b, b.copia())
            b.guardar(self.registry)
            self.assertEqual(self.rutina(antes.identifier), antes)

    def test_lo_que_falta_se_dice_y_el_nombre_se_propone(self):
        b = textos.Borrador()
        for cambio, motivo in (({}, "cuándo"), ({"trigger": "time", "dias": ()}, "día"), ({"dias": (1,)}, "una cosa"), ({"pasos": [VOLUMEN], "hora": "25:00"}, "24 horas")):
            for clave, valor in cambio.items():
                setattr(b, clave, valor)
            with self.assertRaisesRegex(ValueError, motivo):
                b.guardar(self.registry)
        for trigger, frases, nombre in (("time", "", "Rutina de las 07:30"), ("frase", "a jugar, modo juego", "A jugar"), ("tv_on", "", "Al prender la tele"),
                                        ("tv_app_opened", "Netflix", "Al abrir Netflix en la tele")):
            creada = self.rutina(textos.Borrador(trigger=trigger, frases=frases, hora="07:30", automatica=True, pasos=[VOLUMEN]).guardar(self.registry))
            self.assertEqual(creada.name, nombre)
            self.assertEqual(creada.permission == jarvis_routines.PERMISO_AUTOMATICA, trigger != "frase")

    def test_los_datos_de_una_accion(self):
        datos = lambda h, **v: textos.argumentos(self.registry, h, {**textos.valores_iniciales(self.registry, h), **v})  # noqa: E731
        self.assertEqual(datos("lights_control", action="brightness", level="20", color="rojo"), {"action": "brightness", "level": 20})  # el color no va con el brillo
        self.assertEqual(datos("configure_display", monitor="2"), {"action": "disable", "monitor": 2})
        self.assertEqual(datos("tv_open_app", app="netflix"), {"app": "netflix"})
        for herramienta, valores, falta in (("lights_control", {"action": "brightness"}, "Nivel"), ("configure_display", {"action": "duplicate", "monitor": "1"}, "Segundo"),
                                            ("configure_display", {"monitor": "dos"}, "número"), ("say_text", {"text": " "}, "Texto")):
            with self.assertRaisesRegex(ValueError, falta):
                datos(herramienta, **valores)

    def test_las_frases_que_sugiere_arman_una_rutina(self):
        for frase in textos.FRASES:
            self.assertTrue(jarvis_routines.es_creacion(frase), frase)


class VistaTests(_ConBase):
    TAMANOS = (710, 936), (690, 560), (940, 820), (1110, 630), (1650, 930), (2300, 1300), (750, 1700), (3500, 1900)
    ALGUNOS = (710, 936), (1110, 630), (1650, 930), (3500, 1900)

    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Sin Tk: {error}")
        self.addCleanup(self.root.destroy)
        self.root.geometry("710x1010+0+0")
        self.ids = {ejemplo[0]: self.crear(*ejemplo) for ejemplo in EJEMPLOS}
        sugerencia = jarvis_costumbres.Sugerencia("pc_prendida", (), "lights_control", {"action": "on"}, "prender las luces", "Cuando prendés la PC", 6, 8, 6)
        parche = patch.object(jarvis_costumbres, "sugerencias", return_value=[sugerencia, sugerencia])
        parche.start()
        self.addCleanup(parche.stop)
        self.app = Mock(busy=False, tool_registry=self.registry)
        pagina = tk.Frame(self.root)
        pagina.pack(fill="both", expand=True)
        self.v = ui.construir(self.app, pagina)
        self.root.update()
        self.v.dibujar_todo()

    def revisar(self, caso, tamanos=TAMANOS):
        v, c = self.v, self.v.lienzo
        self.cortados = []
        for ancho, alto in tamanos:
            with self.subTest(caso=caso, ancho=ancho, alto=alto), patch.object(c, "winfo_width", return_value=ancho), \
                    patch.object(c, "winfo_height", return_value=alto), self.assertNoLogs(level="ERROR"):
                v.dibujar_todo()
                largo, zonas = v.H * v.s, list(v.zonas.values())
                for n, z in enumerate(zonas):
                    self.assertTrue(-1 <= z.x and z.x + z.w <= ancho + 1 and z.y + z.h <= largo + 1, z.nombre)
                    for otra in zonas[n + 1:]:
                        if z.nombre.startswith("rutina ") and otra.nombre == z.nombre.replace("rutina", "llave"):
                            continue  # el interruptor está adentro de su tarjeta
                        pisa = min(z.x + z.w, otra.x + otra.w) - max(z.x, otra.x) > 2 and min(z.y + z.h, otra.y + otra.h) - max(z.y, otra.y) > 2
                        self.assertFalse(pisa, (z.nombre, otra.nombre))
                textos_ = [(c.itemcget(t, "text"), c.bbox(t)) for t in c.find_withtag("dib") if c.type(t) == "text"]
                for n, (texto, (x0, y0, x1, y1)) in enumerate(textos_):
                    self.assertTrue(-1 <= x0 and x1 <= ancho + 1, texto)
                    for otro, (a0, b0, a1, b1) in textos_[n + 1:]:
                        self.assertFalse(min(x1, a1) - max(x0, a0) > 3 and min(y1, b1) - max(y0, b0) > 6 * max(1, v.s), (texto, otro))
                self.cortados += [t for t, _b in textos_ if t.endswith("…")]

    def test_nada_se_corta_ni_se_pisa(self):
        v = self.v
        self.revisar("lista")
        self.assertEqual(self.cortados, [])
        v._cambiar(buscar="nada de eso")
        self.revisar("sin resultados")
        v._cambiar(buscar="")
        for nombre in ("Modo cine", EJEMPLOS[1][0], "Muchas cosas", "Dormir", "Tele como monitor"):
            v._abrir(self.ids[nombre])
            self.revisar(nombre)
            self.assertEqual(self.cortados, [])
        v._cambiar(borrar=True, error="No se pudo guardar por algo bastante largo que ocupa más de un renglón en la ficha.")
        self.revisar("eliminar")
        v._cambiar(borrar=False, salir=lambda: None)
        self.revisar("salir")

    def test_las_opciones_tampoco(self):
        v = self.v
        v._abrir(self.ids["Auriculares puestos"])
        v._cambiar(agregando=True)
        self.revisar("categorias")
        for categoria, _i, _n in textos.COSAS:
            v._cambiar(categoria=categoria)
            self.revisar(categoria, self.ALGUNOS)
        v._cambiar(agregando=False, categoria="", cuando=True)
        for grupo in textos.CUANDO:
            v._elegir_grupo(grupo)
            for trigger, _n in grupo[3]:
                v._elegir_opcion(trigger)
                self.revisar(trigger, self.ALGUNOS)

    def test_los_campos_de_cada_accion(self):
        v, c = self.v, self.v.lienzo
        v.crear()
        v.m.borrador.pasos = [VOLUMEN]
        for _categoria, _titulo, _descripcion, herramienta in form.catalogo_acciones(self.registry):
            v.m.borrador.pasos = [VOLUMEN]
            v._elegir_accion(herramienta)
            if v.m.accion is None:  # no lleva datos: queda agregada
                self.assertEqual(v.m.borrador.pasos[-1], paso(herramienta))
                continue
            for valor in self.registry.get(herramienta).parameters["properties"].get("action", {}).get("enum", [None]):
                if valor is not None:
                    v._dato_de_accion("action", valor)
                with patch.object(c, "winfo_width", return_value=1650), patch.object(c, "winfo_height", return_value=930), self.assertNoLogs(level="ERROR"):
                    v.dibujar_todo()
                for clave, _d, _o in textos.campos_de(self.registry, herramienta, v.m.accion.valores):
                    self.assertTrue(any(z.startswith(f"valor {clave} ") for z in v.zonas) or f"dato {clave}" in v._colocadas, (herramienta, valor, clave))
            v._cambiar(accion=None)

    def test_buscar_y_abrir_con_enter(self):
        v = self.v
        v._entradas["buscar"][0].set("auriculares")
        self.assertEqual([r.name for r in v._visibles()], ["Auriculares puestos"])
        v._enter("buscar")
        self.assertEqual(v.m.borrador.nombre, "Auriculares puestos")

    def test_los_cambios_sin_guardar_no_se_pierden(self):
        v = self.v
        v.abrir(self.ids["Inicio"])
        self.assertFalse(v.sucia)
        v._editar(nombre="Otro nombre")
        v.leer()  # llegó un cambio de otro lado: la ficha queda como está
        self.assertEqual(v.m.borrador.nombre, "Otro nombre")
        v.cerrar()
        self.assertIsNotNone(v.m.borrador)
        v._salir("no")
        self.assertEqual(v.m.borrador.nombre, "Otro nombre")
        v.abrir(self.ids["Modo cine"])
        v._salir("guardar")
        self.assertEqual((v.m.borrador.nombre, self.rutina(self.ids["Inicio"]).name), ("Modo cine", "Otro nombre"))
        v._editar(frases="")
        v.cerrar()
        v._salir("guardar")  # no se puede: se queda y dice por qué
        self.assertEqual((v.m.borrador.nombre, "frase" in v.m.error), ("Modo cine", True))
        v._escape()
        v._salir("descartar")
        self.assertIsNone(v.m.borrador)
        self.assertEqual(self.rutina(self.ids["Modo cine"]).phrases, ("modo cine",))

    def test_si_la_borran_de_otro_lado_la_ficha_se_cierra(self):
        v = self.v
        v.abrir(self.ids["Inicio"])
        jarvis_routines.eliminar_rutina(self.ids["Inicio"])
        v.leer()
        self.assertIsNone(v.m.borrador)
        self.assertEqual(len(v.m.rutinas), len(EJEMPLOS) - 1)

    def test_mover_los_pasos(self):
        v = self.v
        v.abrir(self.ids["Modo cine"])
        v._cambiar_paso(0)
        v._mover_paso(0, 1)
        v._mover_paso(1, 1)
        self.assertEqual((v.m.accion.indice, [p["tool"] for p in v.m.borrador.pasos]), (2, ["tv_control", "configure_display", "lights_control", "set_system_volume"]))
        v._descartar()
        self.assertEqual(v.m.borrador.pasos[0]["tool"], "lights_control")

    def test_probar_con_jarvis_ocupado_lo_dice(self):
        v = self.v
        v.abrir(self.ids["Auriculares puestos"])
        self.app.busy = True
        v._probar()
        self.app._run_routine_from_mobile.assert_not_called()
        self.assertIn("Esperá", v.m.error)
        self.app.busy = False
        v._probar()
        self.app._run_routine_from_mobile.assert_called_once_with(self.ids["Auriculares puestos"], desde="desde Rutinas")

    def test_sin_rutinas(self):
        for ident in self.ids.values():
            jarvis_routines.eliminar_rutina(ident)
        self.v.leer()
        self.revisar("vacía")
        with patch.object(jarvis_routines, "listar_automatizaciones", side_effect=RuntimeError("base rota")), self.assertLogs(level="ERROR"):
            self.v.leer()
        self.revisar("con error")


if __name__ == "__main__":
    unittest.main()
