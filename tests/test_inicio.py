"""Inicio «Puente de mando» (2026-12-04): la lógica de las tarjetas, sin la ventana real."""

import unittest
from datetime import datetime
from types import SimpleNamespace

import jarvis_ui_inicio as inicio


class LogicaTests(unittest.TestCase):
    def test_date_uptime_and_weather(self) -> None:
        self.assertEqual(inicio.fecha_larga(datetime(2026, 12, 4, 9, 42)), "VIERNES 4 DE DICIEMBRE")
        self.assertEqual(inicio.tiempo_encendida(3 * 3600 + 21 * 60), "3 h 21 min")
        self.assertEqual(inicio.tiempo_encendida(50 * 3600), "2 d 2 h")
        self.assertEqual(inicio.clima_para_tarjeta(None)[0], "Sin datos del clima.")
        texto = ("Ahora en Rosario, Santa Fe, Argentina: 19 °C (sensación 20 °C), nublado, humedad 73 %, "
                 "viento 4 km/h. Hoy: mínima 16 °C y máxima 23 °C, probabilidad de lluvia 31 %.")
        self.assertEqual(inicio.clima_para_tarjeta(texto),
                         ("19 °C (sensación 20 °C), nublado, humedad 73 %, viento 4 km/h.",
                          "Rosario · Hoy: mínima 16 °C y máxima 23 °C, probabilidad de lluvia 31 %"))

    def test_short_forecast_for_a_narrow_window(self) -> None:
        self.assertEqual(inicio.pronostico_corto("Rosario · Hoy: mínima 16 °C y máxima 23 °C, probabilidad de lluvia 25 %"),
                         "Mín 16 °C · Máx 23 °C · Lluvia 25 %")
        self.assertEqual(inicio.pronostico_corto("otra cosa"), "otra cosa")

    def test_name_for_the_greeting(self) -> None:
        from unittest.mock import patch

        with patch("jarvis_core.obtener_preferencia", return_value=None),                 patch.dict("os.environ", {"USERNAME": "Ezequiel Sale"}):
            self.assertEqual(inicio.nombre_usuario(), "Ezequiel")
        with patch("jarvis_core.obtener_preferencia", return_value="Eze"):
            self.assertEqual(inicio.nombre_usuario(), "Eze")

    def test_upcoming_and_battery(self) -> None:
        self.assertEqual(inicio.proximos(["Llamar · 18:00"], ["Noche · hoy 23:30"]),
                         [("⏰", "Llamar · 18:00"), ("⏱", "Noche · hoy 23:30")])
        self.assertEqual(inicio.segmentos_bateria(72), 7)
        self.assertEqual(inicio.segmentos_bateria(None), 0)
        self.assertEqual(inicio.segmentos_bateria(130), 10)

    def test_sun_position_and_times(self) -> None:
        sol = ("06:00", "20:00")
        self.assertAlmostEqual(inicio.fraccion_del_dia(datetime(2026, 12, 4, 13, 0), sol), 0.5)
        self.assertLess(inicio.fraccion_del_dia(datetime(2026, 12, 4, 5, 0), sol), 0)
        self.assertGreater(inicio.fraccion_del_dia(datetime(2026, 12, 4, 21, 0), sol), 1)
        self.assertAlmostEqual(inicio.fraccion_del_dia(datetime(2026, 12, 4, 13, 0), None), 0.5)  # sin datos

    def test_sun_times_from_open_meteo(self) -> None:
        from plugins import clima

        datos = {"daily": {"sunrise": ["2026-12-04T06:12", "2026-12-05T06:12"],
                           "sunset": ["2026-12-04T20:01", "2026-12-05T20:02"]}}
        self.assertEqual(clima.horas_de_sol(datos), ("06:12", "20:01"))
        self.assertIsNone(clima.horas_de_sol({"daily": {}}))

    def test_services_states(self) -> None:
        tele = SimpleNamespace(vinculada=True, conectada=True, encendida=False)
        app = SimpleNamespace(_voice_services_ready=None, mobile=SimpleNamespace(activo=lambda: True),
                              tv=SimpleNamespace(estado=tele), _central_camaras=SimpleNamespace(camaras=[1, 2]))
        lista = dict(inicio.servicios(SimpleNamespace(ollama_ok=False), app))
        self.assertIs(lista["Ollama"], False)
        self.assertIsNone(lista["Voz"])  # iniciando
        self.assertIs(lista["App del celular"], True)
        self.assertIs(lista["Cámaras · 2"], True)
        self.assertIsNone(lista["Tele · apagada"])


class LunaTests(unittest.TestCase):
    """2026-12-06: de noche el sol quedaba quieto en el medio del arco; ahora va la luna de la puesta a la salida."""

    def test_fraccion_de_la_noche(self):
        from datetime import datetime

        from jarvis_ui_inicio import fraccion_de_la_noche

        sol = ("06:19", "20:05")
        self.assertEqual(fraccion_de_la_noche(datetime(2026, 12, 6, 20, 5), sol), 0.0)
        self.assertEqual(fraccion_de_la_noche(datetime(2026, 12, 7, 6, 19), sol), 1.0)
        self.assertAlmostEqual(fraccion_de_la_noche(datetime(2026, 12, 7, 1, 12), sol), 0.5, places=2)

    def test_fase_lunar(self):
        from datetime import timedelta

        from jarvis_ui_inicio import MES_LUNAR, _LUNA_NUEVA, fase_lunar

        self.assertAlmostEqual(fase_lunar(_LUNA_NUEVA), 0.0)
        self.assertAlmostEqual(fase_lunar(_LUNA_NUEVA + timedelta(days=MES_LUNAR / 2)), 0.5, places=3)
        self.assertAlmostEqual(fase_lunar(_LUNA_NUEVA + timedelta(days=MES_LUNAR * 300 + 1)), 1 / MES_LUNAR, places=3)

    def test_tamano_del_saludo_segun_el_ancho(self):
        # 2026-12-11: el saludo se achica para que el reloj no lo tape; medida falsa de 10 px por letra y punto.
        def medir(texto, tam):
            return len(texto) * tam * 10

        texto = "Buenas noches."  # 14 letras
        self.assertEqual(inicio.tamano_saludo(medir, texto, 10_000), inicio.SALUDO_MAX)
        self.assertEqual(inicio.tamano_saludo(medir, texto, 14 * 20 * 10), 20)
        self.assertEqual(inicio.tamano_saludo(medir, texto, 14 * 20 * 10 + 9), 20)
        self.assertEqual(inicio.tamano_saludo(medir, texto, 5), inicio.SALUDO_MIN)
        self.assertLess(inicio.SALUDO_MAX, 40)  # más chico que antes aun con lugar de sobra


if __name__ == "__main__":
    unittest.main()
