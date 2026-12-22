"""AURA → Energía (2026-12-22): el consumo de PC, monitores, tele, focos y enchufes.

Nunca lee sensores, pantallas, la tele ni focos reales: cada lectura es una función falsa, la base va en una carpeta
temporal y ``energia.json`` también."""

import datetime as dt
import sqlite3
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import jarvis_consumo
import jarvis_energia as energia

POTENCIAS = energia.cargar_potencias(Path(tempfile.gettempdir()) / "no-existe-energia.json")


class Base(unittest.TestCase):
    def setUp(self):
        self.carpeta = Path(tempfile.mkdtemp())
        self.reloj = {"t": time.mktime(dt.datetime(2026, 12, 22, 10, 0, 30).timetuple())}
        self.consumo = jarvis_consumo.Consumo(self.carpeta / "metricas.db", reloj=lambda: self.reloj["t"])


class CalculosTests(unittest.TestCase):
    def test_pc_medida_y_estimada(self):
        vatios, tipo = energia.potencia_pc({"cpu_potencia": 40.0, "gpu_potencia": 60.0}, POTENCIAS)
        self.assertEqual(tipo, energia.MIXTO)
        self.assertAlmostEqual(vatios, (40 + 60 + 40) / 0.88, places=1)
        vatios, tipo = energia.potencia_pc({"cpu_carga": 50.0, "gpu_carga": 0.0}, POTENCIAS)
        self.assertEqual(tipo, energia.ESTIMADO)  # sin sensores: por la carga
        self.assertAlmostEqual(vatios, (55 + 20 + 40) / 0.88, places=1)

    def test_monitores_sin_la_tele_y_con_la_pantalla_apagada(self):
        potencias = {**POTENCIAS, "monitores": {"Monitor grande": 32.0}}
        pantallas = [("Monitor grande", True), ("Monitor chico", True), ("Smart TV Pro", True), ("Otro", False)]
        self.assertEqual(energia.potencia_monitores(pantallas, potencias), 32 + 25)
        self.assertEqual(energia.potencia_monitores(pantallas, potencias, pantalla_apagada=True), 0)
        self.assertTrue(energia.es_tele("Smart TV Pro"))
        self.assertFalse(energia.es_tele("Stvx monitor"))

    def test_tele_y_focos(self):
        self.assertEqual(energia.potencia_tele(True, POTENCIAS), 110)
        self.assertEqual(energia.potencia_tele(False, POTENCIAS), 0)
        self.assertIsNone(energia.potencia_tele(None, POTENCIAS))
        self.assertEqual(energia.potencia_foco({"encendida": True, "brillo": 100}, POTENCIAS), 9)
        self.assertAlmostEqual(energia.potencia_foco({"encendida": True, "brillo": 50}, POTENCIAS), 9 * 0.56, places=2)
        self.assertEqual(energia.potencia_foco({"encendida": False}, POTENCIAS), 0.5)
        self.assertEqual(energia.potencia_foco(None, POTENCIAS), 0)  # cortado de la llave

    def test_potencias_guardadas(self):
        archivo = Path(tempfile.mkdtemp()) / "energia.json"
        energia.guardar_potencias({"tele": 95, "monitores": {"Monitor chico": 20}, "raro": 1, "foco": "x"}, archivo)
        datos = energia.cargar_potencias(archivo)
        self.assertEqual((datos["tele"], datos["monitores"], datos["foco"]), (95, {"Monitor chico": 20.0}, 9.0))
        self.assertNotIn("raro", datos)
        archivo.write_text("{roto", encoding="utf-8")
        self.assertEqual(energia.cargar_potencias(archivo)["tele"], 110)

    def test_pesos_de_la_boleta(self):
        # Una boleta inventada: cargo de 200 $/kWh; 130.000 en total sobre 100.000 antes de impuestos.
        precio = energia.precio_desde_boleta(200.0, 130000.0, 100000.0)
        self.assertEqual(precio, 260.0)
        self.assertEqual(energia.plata(energia.pesos(12.5, 235.4)), "$ 2.943")  # 2.942,5: redondeo normal
        self.assertIsNone(energia.pesos(12.5, 0))  # sin boleta
        self.assertEqual(energia.plata(None), "—")
        archivo = Path(tempfile.mkdtemp()) / "energia.json"
        energia.guardar_potencias({"precio_kwh": precio, "boleta": "Boleta de prueba"}, archivo)
        datos = energia.cargar_potencias(archivo)
        self.assertEqual((datos["precio_kwh"], datos["boleta"]), (precio, "Boleta de prueba"))

    def test_textos(self):
        self.assertEqual((energia.kwh(2.345), energia.kwh(18.44), energia.kwh(312.2)), ("2,35 kWh", "18,4 kWh", "312 kWh"))
        self.assertEqual((energia.vatios(None), energia.vatios(5.0), energia.vatios(5.4), energia.vatios(186.4)),
                         ("—", "5 W", "5,4 W", "186 W"))

    def test_promedio_del_minuto(self):
        t = SimpleNamespace
        historial = [(100.0, t(cpu_potencia=30.0, gpu_potencia=None, cpu_carga=10.0, gpu_carga=5.0), 0),
                     (150.0, t(cpu_potencia=50.0, gpu_potencia=70.0, cpu_carga=30.0, gpu_carga=15.0), 0),
                     (10.0, t(cpu_potencia=999.0, gpu_potencia=999.0, cpu_carga=99.0, gpu_carga=99.0), 0)]  # viejo
        self.assertEqual(energia.promedio_pc(historial, 155.0),
                         {"cpu_potencia": 40.0, "gpu_potencia": 70.0, "cpu_carga": 20.0, "gpu_carga": 10.0})


class SensoresTests(unittest.TestCase):
    def test_lee_la_potencia_de_cpu_y_gpu(self):
        import jarvis_hardware as hw

        t = hw.interpretar([("Cpu", "Ryzen", "Power", "Package", 48.5), ("Cpu", "Ryzen", "Power", "Core #1 (SMU)", 5.0),
                            ("GpuAmd", "RX", "Power", "GPU Package", 64.0)])
        self.assertEqual((t.cpu_potencia, t.gpu_potencia), (48.5, 64.0))


class RegistroTests(Base):
    def test_cada_lectura_suma_un_minuto_al_dia_sin_duplicar(self):
        self.consumo.guardar("pc", 120.0)
        self.consumo.guardar("pc", 180.0)  # la misma lectura corregida
        self.reloj["t"] += 60
        self.consumo.guardar("pc", 60.0)
        dias = self.consumo.kwh_por_dia("2026-12-01")
        self.assertAlmostEqual(dias["pc"]["2026-12-22"], (180 + 60) / 60000)
        self.assertEqual(self.consumo.ultimos(), {"pc": 60.0})
        self.reloj["t"] += 600
        self.assertEqual(self.consumo.ultimos(), {})  # de hace más de 3 minutos: no es «ahora»

    def test_la_primera_vez_arma_los_dias_con_lo_que_habia(self):
        ruta = self.carpeta / "vieja.db"
        with sqlite3.connect(ruta) as db:
            db.execute("CREATE TABLE consumo (enchufe TEXT NOT NULL, momento REAL NOT NULL, vatios REAL NOT NULL, "
                       "encendido INTEGER NOT NULL DEFAULT 1, PRIMARY KEY (enchufe, momento))")
            db.executemany("INSERT INTO consumo VALUES ('enchufe', ?, 30, 1)", [(self.reloj["t"] + i * 60,) for i in range(4)])
        db.close()
        consumo = jarvis_consumo.Consumo(ruta, reloj=lambda: self.reloj["t"])
        self.assertAlmostEqual(consumo.kwh_por_dia("2026-12-22")["enchufe"]["2026-12-22"], 4 * 30 / 60000)

    def test_el_registrador_anota_pc_monitores_tele_y_focos(self):
        # El historial de los sensores va con el reloj monótono, no con la hora (2026-12-22: así quedaba vacío).
        historial = [(500.0, SimpleNamespace(cpu_potencia=40.0, gpu_potencia=60.0, cpu_carga=5.0, gpu_carga=3.0), 0)]
        registrador = energia.Registrador(
            self.consumo, historial_pc=lambda: historial, pantallas=lambda: [("A", True), ("Smart TV Pro", True)],
            tele=lambda: True, focos=lambda: [{"id": "f1", "estado": {"encendida": True, "brillo": 100}, "error": None},
                                              {"id": "f2", "estado": None, "error": "no responde"}],
            inactivo=lambda: 10.0, apagado=lambda: 600.0, potencias=lambda: POTENCIAS, reloj=lambda: self.reloj["t"],
            monotono=lambda: 505.0)
        anotado = registrador.registrar()
        self.assertEqual(anotado, {"pc": round(140 / 0.88, 1), "monitores": 25.0, "tele": 110.0, "foco:f1": 9.0, "foco:f2": 0.0})
        self.assertEqual(registrador.tipo_pc, energia.MIXTO)
        registrador._inactivo = lambda: 900.0  # Windows ya apagó la pantalla
        self.reloj["t"] += 60
        self.assertEqual(registrador.registrar()["monitores"], 0.0)

    def test_una_lectura_que_falla_no_frena_las_demas(self):
        def rota():
            raise OSError("sin pantallas")

        registrador = energia.Registrador(self.consumo, historial_pc=lambda: [], pantallas=rota, tele=lambda: None,
                                          focos=lambda: None, apagado=lambda: 0.0, potencias=lambda: POTENCIAS,
                                          reloj=lambda: self.reloj["t"])
        self.assertEqual(set(registrador.registrar()), {"pc"})  # sin tele configurada ni focos recientes


class ResumenTests(Base):
    def test_ahora_hoy_mes_horas_y_dias(self):
        ayer = self.reloj["t"] - 86400
        self.consumo.guardar("pc", 600.0, ayer)
        self.consumo.guardar("pc", 120.0, self.reloj["t"] - 3600)  # a las 9
        self.consumo.guardar("pc", 180.0)  # a las 10, ahora
        self.consumo.guardar("vent", 40.0)
        datos = energia.resumen(self.consumo, [{"id": "pc", "nombre": "PC", "tipo": "medido + estimado"},
                                               {"id": "vent", "nombre": "Ventilador", "tipo": "medido"},
                                               {"id": "tele", "nombre": "Tele", "tipo": "estimado"}], self.reloj["t"])
        pc, vent, tele = datos["aparatos"]
        self.assertEqual((pc["ahora"], vent["ahora"], tele["ahora"]), (180.0, 40.0, None))
        self.assertAlmostEqual(pc["hoy"], 300 / 60000, places=4)
        self.assertAlmostEqual(pc["mes"], 900 / 60000, places=4)
        self.assertEqual(len(pc["horas"]), 24)
        self.assertAlmostEqual(pc["horas"][9], 120 / 60000, places=4)
        self.assertAlmostEqual(pc["horas"][10], 180 / 60000, places=4)
        self.assertEqual((len(pc["dias7"]), len(pc["dias30"])), (7, 30))
        self.assertAlmostEqual(pc["dias30"][-2], 600 / 60000, places=4)  # ayer
        self.assertEqual((datos["ahora"], datos["dia_del_mes"], datos["dias"][-1]), (220.0, 22, "2026-12-22"))


class MovilTests(unittest.TestCase):
    def test_api_energy(self):
        import queue

        import jarvis_mobile as m
        from test_movil import _pedir, _vincular

        guardado = {}
        servidor = m.ServidorMovil(queue.Queue(), m.Vinculacion(guardado.get, guardado.__setitem__),
                                   energia=lambda: {"devices": [], "now": 0})
        token = _vincular(servidor)
        self.assertEqual(_pedir(servidor, "GET", "/api/energy", None, token=token), (200, {"devices": [], "now": 0}))
        self.assertEqual(_pedir(servidor, "GET", "/api/energy", None, token=None)[0], 401)
        sin = m.ServidorMovil(queue.Queue(), m.Vinculacion(guardado.get, guardado.__setitem__))
        self.assertEqual(_pedir(sin, "GET", "/api/energy", None, token=_vincular(sin))[0], 501)

    def test_lo_que_manda_la_pc(self):
        import jarvis_app_energia

        app = SimpleNamespace(_energia_leer=lambda: {
            "aparatos": [{"id": "pc", "nombre": "PC", "tipo": "medido + estimado", "ahora": 180.0, "hoy": 1.2, "mes": 30.5,
                          "horas": [0.1] * 24, "dias7": [1.0] * 7, "dias30": [1.0] * 30}],
            "ahora": 180.0, "hoy": 1.2, "mes": 30.5, "dia_del_mes": 22, "dias": ["2026-12-22"]})
        datos = jarvis_app_energia.EnergiaMixin._energy_for_mobile(app)
        self.assertEqual(datos["devices"][0]["kind"], "medido + estimado")
        self.assertEqual((datos["now"], datos["month"], datos["dayOfMonth"]), (180.0, 30.5, 22))


class AparatosTests(unittest.TestCase):
    def test_lista_de_la_vista_y_focos_recientes(self):
        import jarvis_app_energia as modulo
        from unittest.mock import patch

        app = modulo.EnergiaMixin()
        app.tv = SimpleNamespace(estado=SimpleNamespace(configurada=True, encendida=False))
        app.energia_registrador = SimpleNamespace(tipo_pc=energia.MIXTO)
        foco = SimpleNamespace(id="f1", nombre="Techo", es_placa=False)
        placa = SimpleNamespace(id=modulo.jarvis_ventiladores.ID, nombre="Ventiladores PC", es_placa=True)
        with patch.object(modulo.jarvis_focos, "cargar", return_value=[foco, placa]), \
                patch.object(modulo.jarvis_enchufes, "cargar", return_value=[SimpleNamespace(id="e1", nombre="Cargador", aparato="")]):
            ids = [(a["id"], a["tipo"]) for a in app._energia_aparatos()]
        self.assertEqual((modulo.nombre_de_luz("PC"), modulo.nombre_de_luz("Foco del techo")), ("Luz PC", "Foco del techo"))
        self.assertEqual(ids, [("pc", energia.MIXTO), ("monitores", "estimado"), ("tele", "estimado"),
                               ("foco:f1", "estimado"), ("e1", "medido")])
        app._luces_ultimos = {"focos": [{"id": "f1"}, {"id": modulo.jarvis_ventiladores.ID}]}
        app._luces_ultimos_momento = time.time()
        self.assertEqual(app._energia_focos(), [{"id": "f1"}])
        app._luces_ultimos_momento = time.time() - 600
        self.assertIsNone(app._energia_focos())  # vieja: mejor no anotar


class NavegacionTests(unittest.TestCase):
    def test_ir_a_energia(self):
        import jarvis_commands

        for frase in ("ve a energía", "abrí el consumo", "mostrame el consumo de la casa"):
            self.assertEqual(jarvis_commands.detectar_navegacion(frase), "energia", frase)


class VistaTests(Base):
    def test_arma_y_pinta(self):
        import jarvis_ui_energia as vista

        try:
            raiz = tk.Tk()
        except tk.TclError:
            self.skipTest("Sin pantalla para Tk.")
        self.addCleanup(raiz.destroy)
        raiz.withdraw()
        app = Mock()
        app._ui_button.side_effect = lambda padre, texto, comando, **_k: tk.Button(padre, text=texto, command=comando)
        pagina = tk.Frame(raiz)
        pagina.pack(fill="both", expand=True)
        vista.construir(app, pagina)
        v = app._vista_energia
        self.consumo.guardar("pc", 180.0)
        self.consumo.guardar("e1", 24.0)
        datos = energia.resumen(self.consumo, [{"id": "pc", "nombre": "PC", "tipo": energia.MIXTO},
                                               {"id": "e1", "nombre": "Cargador", "tipo": energia.MEDIDO}], self.reloj["t"])
        v.pintar(datos)
        raiz.update()
        self.assertEqual(list(v.filas), ["pc", "e1"])
        self.assertEqual(v.seleccion, "pc")
        self.assertEqual(v.filas["pc"].ahora.cget("text"), "180 W")
        self.assertEqual(v.filas["pc"].detalle.cget("text"), "medido + est.")
        self.assertIn("2 DE 2 CONSUMIENDO", v.resumen.cget("text"))
        self.assertEqual(v.plata.cget("text"), "Falta la boleta")
        v.pintar({**datos, "precio_kwh": 235.4})
        self.assertEqual(v.plata.cget("text"), energia.plata(datos["mes"] * 235.4))
        v._elegir("e1")
        self.assertEqual(v.elegido_texto.cget("text"), "Cargador · este mes")
        self.assertIn("$", v.elegido_valor.cget("text"))
        for rango in ("7d", "30d", "hoy"):
            v._cambiar_rango(rango)
            raiz.update()
            self.assertEqual(len(v.barras.barras), {"hoy": 24, "7d": 7, "30d": 30}[rango])
        self.assertEqual(vista.eje("7d", datos["dias"])[2], "hoy")


if __name__ == "__main__":
    unittest.main()
