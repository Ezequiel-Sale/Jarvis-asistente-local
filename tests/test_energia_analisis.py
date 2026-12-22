"""El consumo con la PC apagada y el análisis de la energía (2026-12-22).

La nube de Tuya y el registro de Windows son dobles; la base va en una carpeta temporal."""

import datetime as dt
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import jarvis_consumo
import jarvis_energia as energia
import jarvis_energia_analisis as analisis
import jarvis_energia_huecos as huecos

POTENCIAS = {**energia.POTENCIAS, "monitores": {}, "foco": 10.0}


def momento(hora: int, minuto: int = 0, dia: int = 22) -> float:
    return time.mktime(dt.datetime(2026, 12, dia, hora, minuto).timetuple())


def informe_tuya(cuando: float, codigo: str | None, valor=None, tipo: int = 7) -> dict:
    return {"event_time": int(cuando * 1000), "event_id": tipo, "code": codigo, "value": valor}


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.ahora = momento(10)
        self.consumo = jarvis_consumo.Consumo(Path(carpeta.name) / "m.db", reloj=lambda: self.ahora)


class MinutosTests(unittest.TestCase):
    def test_enchufe_vale_el_ultimo_informe(self):
        """El ventilador del usuario: 41,8 W, lo apagan a las 8:42 y lo prenden a las 9:03."""
        eventos = [informe_tuya(momento(9, 3), "cur_power", "420"), informe_tuya(momento(9, 3), "switch_1", "true"),
                   informe_tuya(momento(8, 42), "cur_power", "0"), informe_tuya(momento(8, 42), "switch_1", "false")]
        filas = huecos.minutos_enchufe(momento(8), momento(10), eventos, 41.8, True)
        por_hora = {time.strftime("%H:%M", time.localtime(m)): (v, e) for m, v, e in filas}
        self.assertEqual((por_hora["08:30"], por_hora["08:50"], por_hora["09:30"]), ((41.8, True), (0.0, False), (42.0, True)))
        self.assertEqual(len(filas), 119)  # sin pisar las lecturas de los bordes

    def test_enchufe_sin_conexion_mucho_rato_no_se_inventa(self):
        eventos = [informe_tuya(momento(9), None, tipo=1), informe_tuya(momento(8, 30), None, tipo=2)]
        filas = huecos.minutos_enchufe(momento(8), momento(9, 30), eventos, 50.0, True)
        self.assertFalse([m for m, _v, _e in filas if momento(8, 30) <= m < momento(9)])
        corto = [informe_tuya(momento(8, 34), None, tipo=1), informe_tuya(momento(8, 30), None, tipo=2)]
        self.assertEqual(len(huecos.minutos_enchufe(momento(8), momento(9, 30), corto, 50.0, True)), 89)  # un parpadeo del Wi-Fi

    def test_foco_por_color_por_blanco_y_cortado(self):
        eventos = [informe_tuya(momento(9), None, tipo=2), informe_tuya(momento(8, 40), "bright_value_v2", "500"),
                   informe_tuya(momento(8, 40), "work_mode", "white"), informe_tuya(momento(8, 20), "colour_data_v2", "007803e803e8"),
                   informe_tuya(momento(8, 20), "work_mode", "colour"), informe_tuya(momento(8, 20), "switch_led", "true")]
        filas = huecos.minutos_foco(momento(8), momento(9, 30), eventos, 0.5, POTENCIAS)
        por_hora = {time.strftime("%H:%M", time.localtime(m)): v for m, v, _e in filas}
        self.assertEqual((por_hora["08:10"], por_hora["08:30"], por_hora["08:50"], por_hora["09:10"]), (0.5, 10.0, 5.6, 0.0))

    def test_brillo_de_es_la_inversa(self):
        for brillo in (0, 35, 100):
            vatios = energia.potencia_foco({"encendida": True, "brillo": brillo}, POTENCIAS)
            self.assertAlmostEqual(huecos.brillo_de(vatios, POTENCIAS), brillo, delta=0.2)


class WindowsTests(unittest.TestCase):
    def test_lee_el_registro(self):
        evento = ("<Event><System><Provider Name='Microsoft-Windows-Kernel-General' Guid='x'/><EventID>{}</EventID>"
                  "<TimeCreated SystemTime='2026-12-22T{}.5512843Z'/></System></Event>")
        eventos = huecos.leer_eventos(evento.format(12, "12:34:12") + evento.format(13, "09:27:26") + evento.format(1, "10:00:00"))
        self.assertEqual([p for _m, p in eventos], [False, True])
        self.assertEqual(eventos[1][0] - eventos[0][0], 3 * 3600 + 6 * 60 + 46)

    def test_ratos_apagada(self):
        eventos = [(momento(6, 27), False), (momento(9, 34), True)]
        self.assertEqual(huecos.apagada_en(momento(6, 26), momento(9, 35), eventos), eventos and [(momento(6, 27), momento(9, 34))])
        self.assertEqual(huecos.apagada_en(momento(7), momento(8), [(momento(7, 50), True)]), [(momento(7), momento(7, 50))])  # corte de luz
        self.assertEqual(huecos.apagada_en(momento(12), momento(13), eventos), [])  # solo estaba cerrado Jarvis


class RecuperadorTests(Base):
    def _recuperador(self, pedir, **extra):
        aparatos = [{"id": "pc", "clase": "pc"}, {"id": "monitores", "clase": "monitores"},
                    {"id": "tele", "clase": "enchufe", "tuya": "t", "escala": 1}]
        for aparato in aparatos:
            self.consumo.guardar(aparato["id"], 50.0, momento(6))
            self.consumo.guardar(aparato["id"], 50.0, momento(9))
        return huecos.Recuperador(self.consumo, lambda: aparatos, nube=lambda: pedir, monitores=lambda: 2, potencias=lambda: POTENCIAS,
                                  windows=lambda: [(momento(6), False), (momento(9), True)], reloj=lambda: self.ahora, **extra)

    def test_completa_una_sola_vez(self):
        pedidos, avisos = [], []
        recuperador = self._recuperador(lambda *a: pedidos.append(a) or [], al_recuperar=lambda: avisos.append(1))
        total = recuperador.recuperar()
        minutos = 179
        self.assertAlmostEqual(total, minutos * (3.0 + 1.0 + 50.0) / 60000)
        dia = self.consumo.kwh_por_dia("2026-12-22")
        self.assertAlmostEqual(dia["tele"]["2026-12-22"], (minutos + 2) * 50 / 60000)
        self.assertAlmostEqual(self.consumo.kwh_en_huecos("2026-12-21", ["tele"]), minutos * 50 / 60000)
        self.assertEqual((recuperador.recuperar(), len(pedidos), avisos), (0.0, 1, [1]))

    def test_sin_internet_prueba_de_nuevo(self):
        def caida(*_a):
            raise RuntimeError("sin internet")

        self._recuperador(caida).recuperar()
        self.assertEqual(self.consumo.huecos("tele", 0, 180), [(momento(6), momento(9))])
        self.assertEqual(self.consumo.huecos("pc", 0, 180), [])  # la PC no depende de la nube

    def test_un_reinicio_de_jarvis_no_es_un_hueco(self):
        self.consumo.guardar("x", 1, momento(9))
        self.consumo.guardar("x", 1, momento(9, 2))
        self.assertEqual(self.consumo.huecos("x", 0, huecos.HUECO_MINIMO), [])


class CambioDeIpTests(Base):
    def test_despues_de_cinco_fallas_lo_busca_en_la_red(self):
        enchufe = SimpleNamespace(id="e", nombre="Ventilador")
        leido = {"encendido": True, "potencia": 39.4}
        buscar = Mock(side_effect=RuntimeError("desenchufado"))
        with patch.object(jarvis_consumo.jarvis_enchufes, "cargar", return_value=[enchufe]), \
                patch.object(jarvis_consumo.jarvis_enchufes, "estado_rapido", side_effect=lambda _e: None) as rapido, \
                patch.object(jarvis_consumo.jarvis_enchufes, "estado", buscar), patch.object(jarvis_consumo, "ESPERA_MEDIDOR_S", 0):
            registrador = jarvis_consumo.Registrador(self.consumo)
            for _ in range(4):
                registrador.registrar()
            buscar.assert_not_called()  # un parpadeo del Wi-Fi no recorre la red
            for _ in range(10):
                registrador.registrar()
            buscar.assert_called_once()  # desenchufado: no insiste cada minuto
            registrador._buscado.clear()
            buscar.side_effect = lambda _e: rapido.configure_mock(side_effect=lambda _e2: leido) or leido
            self.assertEqual(registrador.registrar(), 1)
        self.assertEqual(self.consumo.ultimos(), {"e": 39.4})


class AnalisisTests(Base):
    APARATOS = [{"id": "pc", "nombre": "PC"}, {"id": "vent", "nombre": "Ventilador"}, {"id": "foco:1", "nombre": "Luz PC"}]
    HOY = dt.date(2026, 12, 22)  # martes

    def _dia(self, aparato, dia, kwh):
        cuando = momento(5, dia=dia)
        while kwh > 1e-9:
            self.consumo.guardar(aparato, min(kwh, 1) * 60000, cuando)
            kwh, cuando = kwh - 1, cuando + 60

    def _semanas(self):
        for dia in range(13, 23):
            self._dia("pc", dia, 4)
            self._dia("vent", dia, 2 if dia >= 21 else 1)
            self._dia("foco:1", dia, 0.5)

    def test_esta_semana_contra_la_anterior(self):
        self._semanas()
        texto = analisis.informe(self.consumo, self.APARATOS, "week", None, 200.0, self.HOY)
        self.assertIn("Esta semana gastaste 13,0 kWh ($ 2.600).", texto)
        self.assertIn("PC 8,00 kWh ($ 1.600), Ventilador 4,00 kWh", texto)
        self.assertIn("Sin contar la PC: 5,00 kWh ($ 1.000).", texto)
        self.assertIn("Es un 18 % más que la semana anterior a esta altura.", texto)

    def test_un_aparato_y_sus_errores(self):
        self._semanas()
        self.assertEqual(analisis.informe(self.consumo, self.APARATOS, "yesterday", "ventilador", 0, self.HOY),
                         "Ayer Ventilador gastó 2,00 kWh. Es un 100 % más que el día anterior.")
        self.assertIn("Luz PC gastó", analisis.informe(self.consumo, self.APARATOS, "month", "luz pc", 0, self.HOY))
        self.assertIn("Este mes PC gastó", analisis.informe(self.consumo, self.APARATOS, "month", "la compu", 0, self.HOY))
        self.assertIn("no tengo consumo anotado", analisis.informe(self.consumo, self.APARATOS, "last_month", None, 0, self.HOY))
        with self.assertRaises(ValueError):
            analisis.informe(self.consumo, self.APARATOS, "week", "heladera", 0, self.HOY)

    def test_sin_semana_anterior_no_compara_ni_proyecta(self):
        self._dia("pc", 22, 2)
        self.assertNotIn("Es un", analisis.informe(self.consumo, self.APARATOS[:1], "week", None, 0, self.HOY))
        renglones = {r["titulo"]: r["texto"] for r in analisis.lineas(self.consumo, self.APARATOS[:1], 0, self.HOY)}
        self.assertEqual(renglones, {"Esta semana": "2,00 kWh", "A este ritmo, un mes": "Falta medir un día entero"})

    def test_ritmo_del_mes(self):
        self._semanas()
        renglones = {r["titulo"]: r["texto"] for r in analisis.lineas(self.consumo, self.APARATOS, 100.0, self.HOY)}
        self.assertEqual(renglones["A este ritmo, un mes"], "169 kWh ($ 16.929)")  # 7 días: seis de 5,5 y uno de 6,5
        self.assertEqual(renglones["Contra la semana pasada"], "un 18 % más")

    def test_resumen_de_los_lunes(self):
        self.assertIsNone(analisis.resumen_semanal(self.consumo, self.APARATOS, 0, self.HOY))
        self._semanas()
        self.assertTrue(analisis.resumen_semanal(self.consumo, self.APARATOS, 0, self.HOY).startswith("Resumen de energía. La semana pasada gastaste"))
        lunes = dt.datetime(2026, 12, 28, 10, 30)
        self.assertTrue(analisis.toca_semanal(lunes, "2026-12-21", None, 5))
        for ultima, activo, inactivo, cuando in (("2026-12-28", None, 5, lunes), (None, "0", 5, lunes), (None, None, 900, lunes),
                                                 (None, None, 5, lunes.replace(hour=8))):
            self.assertFalse(analisis.toca_semanal(cuando, ultima, activo, inactivo))
        self.assertTrue(analisis.toca_semanal(lunes + dt.timedelta(days=2), "2026-12-21", None, 5))  # el lunes no la prendió


class FrasesTests(unittest.TestCase):
    NOMBRES = ["PC", "Monitores", "Tele", "Luz PC", "Luz Cuarto", "Cargador", "Ventilador"]

    def test_se_entienden(self):
        casos = {
            "¿Cuánto gasté esta semana?": {"period": "week"}, "cuánto gasté en luz este mes": {"period": "month"},
            "¿Cuánto llevo gastado hoy?": {"period": "today"}, "cuánta electricidad consumí ayer": {"period": "yesterday"},
            "esta semana cuánto gastamos": {"period": "week"}, "¿cuánto consumió el ventilador la semana pasada?": {"period": "last_week", "device": "ventilador"},
            "¿cuánto gastó la luz del cuarto este mes?": {"period": "month", "device": "luz cuarto"},
            "cuánto gastaron las luces hoy": {"period": "today", "device": "luces"}, "cuánto gastó la pc ayer": {"period": "yesterday", "device": "pc"},
            "¿Qué aparato consume más?": {"period": "week"}, "qué es lo que más gasta este mes": {"period": "month"},
            "resumen de energía": {"period": "week"}, "mostrame el análisis del consumo del mes": {"period": "month"},
            "activá el resumen semanal": {"weekly_summary": True},
        }
        for frase, argumentos in casos.items():
            with self.subTest(frase=frase):
                self.assertEqual(analisis.detectar(frase, self.NOMBRES), ("energy_report", argumentos))

    def test_no_son_de_esto(self):
        for frase in ("¿Cuánto consume el ventilador?", "¿qué consume más memoria?", "¿qué consume más?", "¿qué consume más CPU?",
                      "abrí el consumo", "ve a energía", "avisame cuando el ventilador consuma más de 100 W",
                      "¿cuánto gasté en el supermercado este mes?", "¿cuánto falta para el fin de semana?"):
            with self.subTest(frase=frase):
                self.assertIsNone(analisis.detectar(frase, self.NOMBRES))


class AppTests(Base):
    def test_herramienta_y_aviso(self):
        import jarvis_app_energia as modulo

        app = modulo.EnergiaMixin()
        app.consumo, app.busy, app.root, app._announce = self.consumo, False, Mock(), Mock()
        app._energia_aparatos = lambda: [{"id": "pc", "nombre": "PC"}]
        preferencias = {}
        with patch.object(modulo.core, "guardar_preferencia", preferencias.__setitem__), \
                patch.object(modulo.core, "obtener_preferencia", preferencias.get), \
                patch.object(modulo.jarvis_energia, "cargar_potencias", return_value={"precio_kwh": 0}), \
                patch.object(analisis, "toca_semanal", return_value=True), \
                patch.object(analisis, "resumen_semanal", return_value="Resumen de energía. X"):
            self.assertIn("ya no doy", app._tool_energy_report(weekly_summary=False))
            self.assertEqual(preferencias[analisis.PREFERENCIA_SEMANAL], "0")
            app._check_energy_week()
            app._announce.assert_called_once_with("Resumen de energía. X")
            self.assertIn(analisis.PREFERENCIA_ULTIMA, preferencias)
            app.games_watcher = SimpleNamespace(jugando={"x"})
            app._check_energy_week()
            app._announce.assert_called_once()  # jugando, no


if __name__ == "__main__":
    unittest.main()
