"""Rutinas por el consumo de los enchufes (2026-12-21): «cuando el cargador termine de cargar, apagalo», «avisame cuando el
ventilador lleve prendido 2 horas». Sin enchufes, red ni base reales."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import jarvis_consumo as consumo
import jarvis_core as core
import jarvis_enchufes as enchufes
import jarvis_routines as rutinas
from jarvis_tools import crear_registro_herramientas

ENCHUFES = [enchufes.Enchufe("Cargador", "p1", "10.0.0.1", "k"), enchufes.Enchufe("Ventilador", "p2", "10.0.0.2", "k")]
APAGAR = json.dumps([{"tool": "plugs_control", "arguments": {"action": "off", "plug": "Cargador"}}])


class Base(unittest.TestCase):
    def setUp(self) -> None:
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        for parche in (patch.object(core, "DB_PATH", Path(carpeta.name) / "jarvis_memory.db"),
                       patch.object(core, "_database_initialized", False),
                       patch.object(enchufes, "cargar", lambda *_a, **_k: ENCHUFES)):
            parche.start()
            self.addCleanup(parche.stop)
        core.inicializar_base_datos()
        self.registro = crear_registro_herramientas(Mock())
        self.ahora = 1_000_000.0
        self.consumo = consumo.Consumo(Path(carpeta.name) / "metricas.db", reloj=lambda: self.ahora)


class CondicionTests(Base):
    def test_se_entiende_de_varias_formas_y_se_guarda_igual(self) -> None:
        for texto, trigger, guardado in (
                ("cargador, 2 W, 3 min", rutinas.DISPARADOR_CONSUMO_BAJO, "Cargador · menos de 2 W · 3 min"),
                ("Ventilador 100w", rutinas.DISPARADOR_CONSUMO_ALTO, "Ventilador · más de 100 W · 2 min"),
                ("ventilador 1,5 W durante 10 minutos", rutinas.DISPARADOR_CONSUMO_BAJO, "Ventilador · menos de 1,5 W · 10 min"),
                ("ventilador 2 horas", rutinas.DISPARADOR_ENCHUFE_PRENDIDO, "Ventilador · 2 h"),
                ("ventilador media hora", rutinas.DISPARADOR_ENCHUFE_PRENDIDO, "Ventilador · 30 min"),
                ("cargador", rutinas.DISPARADOR_CONSUMO_BAJO, "Cargador · menos de 2 W · 3 min")):  # «terminó de cargar»
            with self.subTest(texto=texto):
                self.assertEqual(json.loads(rutinas._validate_phrases([texto], trigger)), [guardado])
        for texto, trigger in (("ventilador", rutinas.DISPARADOR_CONSUMO_ALTO), ("heladera, 3 W", rutinas.DISPARADOR_CONSUMO_BAJO),
                               ("cargador, 3 W, 30 horas", rutinas.DISPARADOR_CONSUMO_BAJO), ("", rutinas.DISPARADOR_ENCHUFE_PRENDIDO)):
            with self.subTest(texto=texto), self.assertRaises(ValueError):
                rutinas._validate_phrases([texto], trigger)

    def test_se_describe_en_criollo(self) -> None:
        self.assertEqual(rutinas.describir_disparador(rutinas.DISPARADOR_CONSUMO_BAJO, "", (), ("Cargador · menos de 2 W · 3 min",)),
                         "cuando «Cargador» consume menos de 2 W durante 3 min")
        self.assertEqual(rutinas.describir_disparador(rutinas.DISPARADOR_ENCHUFE_PRENDIDO, "", (), ("Ventilador · 2 h",)),
                         "cuando «Ventilador» lleva prendido 2 h")

    def test_la_ia_la_puede_crear(self) -> None:
        self.assertIn("plug_power_below", self.registro.get("schedule_routine").parameters["properties"]["trigger"]["enum"])
        rutinas.crear_rutina("Cargador listo", "", "", APAGAR, self.registro, trigger="plug_power_below",
                             phrases=["cargador, 2 W, 3 min"])
        self.assertIn("cuando «Cargador» consume menos de 2 W", rutinas.resumen_rutinas())

    def test_la_condicion_de_la_ia_llega_en_program_o_en_phrases(self) -> None:
        """2026-12-22: la herramienta tiraba la condición y fallaba con «Decí qué enchufe vigilar»."""
        from jarvis_app_rutinas import RutinasMixin

        app = Mock(tool_registry=self.registro)
        app._routine_permission_text.return_value = "Pide permiso"
        RutinasMixin._tool_schedule_routine(app, "Cargador listo", steps_json=APAGAR, trigger="plug_power_below",
                                            program="cargador")
        RutinasMixin._tool_schedule_routine(app, "Ventilador mucho rato", steps_json=APAGAR,
                                            trigger="plug_on_for", phrases="ventilador, 2 horas")
        resumen = rutinas.resumen_rutinas()
        self.assertIn("cuando «Cargador» consume menos de 2 W durante 3 min", resumen)
        self.assertIn("cuando «Ventilador» lleva prendido 2 h", resumen)


class FrasesTests(Base):
    def test_frases(self) -> None:
        for frase, esperado in (
                ("cuando el cargador termine de cargar, apagalo",
                 (rutinas.DISPARADOR_CONSUMO_BAJO, "Cargador · menos de 2 W · 3 min", "apagalo", False)),
                ("avísame si el cargador deja de cargar", (rutinas.DISPARADOR_CONSUMO_BAJO, "Cargador · menos de 2 W · 3 min", "avisame", False)),
                ("avisame cuando el ventilador lleve prendido más de 2 horas",
                 (rutinas.DISPARADOR_ENCHUFE_PRENDIDO, "Ventilador · 2 h", "avisame", False)),
                ("cuando el ventilador consuma más de 100 W, apagalo automáticamente",
                 (rutinas.DISPARADOR_CONSUMO_ALTO, "Ventilador · más de 100 W · 2 min", "apagalo", True))):
            with self.subTest(frase=frase):
                self.assertEqual(rutinas.detectar_disparador(frase), esperado)
        self.assertIsNone(rutinas.detectar_disparador("cuando el auto termine de cargar, apagalo"))  # no es un enchufe

    def test_pasos(self) -> None:
        avisos, ordenes = rutinas.pasos_de_consumo(rutinas.DISPARADOR_CONSUMO_BAJO, "Cargador · menos de 2 W · 3 min", "apagalo y avisame")
        self.assertEqual(ordenes, ["apagá el Cargador"])
        self.assertEqual([p["tool"] for p in avisos], ["say_text", "notify_phone"])
        self.assertEqual(avisos[0]["arguments"]["text"], "«Cargador» terminó de cargar (ya casi no consume).")

    def test_la_app_arma_la_rutina(self) -> None:
        import banco_de_frases as banco

        # La segunda, tal como la escribió la voz el 2026-12-22 (con tilde y sin coma): iba a la IA.
        for dicha, herramientas in (("cuando el cargador termine de cargar, apagalo y avisame",
                                     ["plugs_control", "say_text", "notify_phone"]),
                                    ("Cuando el cargador termine de cargar apágalo", ["plugs_control"]),
                                    ("cuando el cargador termine de cargar, apágalo y avísame",
                                     ["plugs_control", "say_text", "notify_phone"])):
            with self.subTest(frase=dicha):
                frase = banco.limpiar_transcripcion_voz(dicha)
                with banco.aparatos_inventados(), patch.object(enchufes, "cargar", lambda *_a, **_k: ENCHUFES):
                    app = banco.Anfitrion()
                    self.assertIsNone(app._enrutar(frase))  # no es una orden para ahora
                    with self.assertRaises(ValueError):  # como en la app: el creador la deriva al armado con órdenes
                        app._rutina_pedida(frase)
                    pedido = app._rutina_de_evento_con_ordenes(frase)
                self.assertIsNotNone(pedido)
                self.assertEqual((pedido.trigger, pedido.program), ("plug_power_below", "Cargador · menos de 2 W · 3 min"))
                pasos = json.loads(pedido.steps_json)
                self.assertEqual([p["tool"] for p in pasos], herramientas)
                self.assertEqual(pasos[0]["arguments"].get("action"), "off")


class VigiaTests(Base):
    def setUp(self) -> None:
        super().setUp()
        self.saltos = []
        self.vigia = consumo.Vigia(self.consumo, lambda disparador, detalle: self.saltos.append((disparador, detalle)))

    def minuto(self, enchufe: str, vatios: float, encendido: bool = True) -> None:
        self.ahora += 60
        self.consumo.guardar(enchufe, vatios, encendido=encendido)

    def test_salta_una_vez_al_terminar_de_cargar(self) -> None:
        rutina = rutinas.crear_rutina("Cargador listo", "", "", APAGAR, self.registro, trigger="plug_power_below",
                                      phrases=["cargador, 2 W, 3 min"])
        for vatios in (1, 1, 1):  # ya estaba sin cargar al arrancar Jarvis: no avisa
            self.minuto("p1", vatios)
        self.assertEqual(self.vigia.revisar(), [])
        for vatios in (12, 11, 10):  # cargando
            self.minuto("p1", vatios)
            self.vigia.revisar()
        for vatios in (8, 1.5, 1.2):  # todavía no pasaron 3 minutos seguidos por debajo
            self.minuto("p1", vatios)
            self.assertEqual(self.vigia.revisar(), [])
        self.minuto("p1", 0.8)
        self.minuto("p1", 0.9)
        self.assertEqual(self.vigia.revisar(), [rutina])
        self.assertEqual(self.saltos, [(rutinas.DISPARADOR_CONSUMO_BAJO, f"Cargador|#{rutina}")])
        for _ in range(5):  # sigue igual: no vuelve a saltar
            self.minuto("p1", 0.5)
            self.assertEqual(self.vigia.revisar(), [])
        elegidas = rutinas.rutinas_para_evento(rutinas.DISPARADOR_CONSUMO_BAJO, f"Cargador|#{rutina}")
        self.assertEqual([r.name for r in elegidas], ["Cargador listo"])
        self.assertEqual(rutinas.rutinas_para_evento(rutinas.DISPARADOR_CONSUMO_BAJO, "Cargador|#999"), [])

    def test_apagado_o_sin_datos_no_cuenta(self) -> None:
        rutinas.crear_rutina("Cargador listo", "", "", APAGAR, self.registro, trigger="plug_power_below",
                             phrases=["cargador, 2 W, 3 min"])
        self.minuto("p1", 12)
        self.vigia.revisar()
        for _ in range(4):  # apagarlo a mano no es «terminó de cargar»
            self.minuto("p1", 0, encendido=False)
            self.assertEqual(self.vigia.revisar(), [])
        self.ahora += 600  # Jarvis estuvo cerrado: con un solo dato no alcanza
        self.minuto("p1", 0.5)
        self.assertEqual(self.vigia.revisar(), [])

    def test_prendido_mucho_rato_y_consumo_alto(self) -> None:
        prendido = rutinas.crear_rutina("Ventilador olvidado", "", "", APAGAR, self.registro, trigger="plug_on_for",
                                        phrases=["ventilador, 10 min"])
        alto = rutinas.crear_rutina("Ventilador a fondo", "", "", APAGAR, self.registro, trigger="plug_power_above",
                                    phrases=["ventilador, 50 W, 2 min"])
        self.minuto("p2", 0, encendido=False)
        self.vigia.revisar()
        saltaron = []
        for vatios in [40] * 8 + [60, 61, 62]:
            self.minuto("p2", vatios)
            saltaron += self.vigia.revisar()
        self.assertEqual(saltaron, [prendido, alto])

    def test_una_rutina_pausada_no_se_mira(self) -> None:
        rutina = rutinas.crear_rutina("Ventilador olvidado", "", "", APAGAR, self.registro, trigger="plug_on_for",
                                      phrases=["ventilador, 3 min"])
        with core.conexion_db() as db:
            db.execute("UPDATE rutinas SET activa = 0 WHERE id = ?", (rutina,))
        self.minuto("p2", 0, encendido=False)
        self.vigia.revisar()
        for _ in range(5):
            self.minuto("p2", 40)
            self.assertEqual(self.vigia.revisar(), [])

    def test_la_tabla_de_la_primera_version_gana_la_columna(self) -> None:
        import sqlite3

        ruta = Path(self.consumo.ruta).with_name("vieja.db")
        with sqlite3.connect(ruta) as db:
            db.execute("CREATE TABLE consumo (enchufe TEXT NOT NULL, momento REAL NOT NULL, vatios REAL NOT NULL, "
                       "PRIMARY KEY (enchufe, momento))")
            db.execute("INSERT INTO consumo VALUES ('p1', 999990, 5)")
        db.close()
        vieja = consumo.Consumo(ruta, reloj=lambda: self.ahora)
        self.assertEqual(vieja.ventana("p1", 5), [(999990, 5.0, True)])


if __name__ == "__main__":
    unittest.main()
