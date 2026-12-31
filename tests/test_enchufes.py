"""Enchufes inteligentes Tuya y la pestaña AURA → Enchufes (2026-12-16).

Nunca habla con enchufes, con la red ni con la nube reales: el dispositivo de tinytuya es un doble y
``enchufes.json`` va en una carpeta temporal."""

import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import jarvis_consumo
import jarvis_enchufes as enchufes
import jarvis_focos
from jarvis_tool_registry import ToolRisk
from jarvis_tools import crear_registro_herramientas


class EnchufeFalso:
    """Imita ``tinytuya.OutletDevice`` de un tomacorriente con medidor (DP 1, 9, 18, 19 y 20)."""

    def __init__(self, responde=True):
        self.responde = responde
        self.ordenes = []
        self.dps = {"1": True, "9": 0, "18": 210, "19": 452, "20": 2213}

    def updatedps(self, indices, nowait=False):
        self.ordenes.append(("refrescar", tuple(indices), nowait))

    def set_sendWait(self, segundos):
        self.espera = segundos

    def status(self):
        if not self.responde:
            return {"Error": "Network Error: Device Unreachable", "Err": "905"}
        return {"dps": dict(self.dps)}

    def set_value(self, indice, valor):
        if not self.responde:
            return {"Error": "Network Error: Device Unreachable", "Err": "905"}
        self.ordenes.append((indice, valor))
        self.dps[str(indice)] = valor
        if indice == 1 and not valor:
            self.dps["19"] = 0
        return {"dps": {str(indice): valor}}


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.archivo = Path(carpeta.name) / "enchufes.json"
        for parche in (patch.object(enchufes, "ruta", return_value=self.archivo),
                       patch.object(enchufes, "ESPERA_REINTENTO_S", 0)):
            parche.start()
            self.addCleanup(parche.stop)
        self.archivo.write_text(json.dumps({"enchufes": [
            {"nombre": "Ventilador", "lugar": "cuarto", "id": "p1", "ip": "10.0.0.8", "clave": "k", "version": 3.5}]}),
            encoding="utf-8")
        jarvis_focos.buscar_de_nuevo()  # los que no contestaron en otra prueba
        self.falso = EnchufeFalso()
        parche = patch.object(enchufes, "_dispositivo", return_value=self.falso)
        parche.start()
        self.addCleanup(parche.stop)


class ArchivoTests(Base):
    def test_combinar_suma_enchufes_con_su_mapa_y_respeta_el_nombre(self):
        mapa = {"1": {"code": "switch_1", "type": "Boolean", "values": {}},
                "22": {"code": "cur_power", "type": "Integer", "values": {"unit": "W", "scale": 1}},
                "23": {"code": "cur_voltage", "type": "Integer", "values": "{\"scale\": 1}"}}
        aparatos = [{"name": "Enchufe 2", "id": "p2", "key": "k2", "category": "cz", "ip": "10.0.0.9", "mapping": mapa},
                    {"name": "Foco", "id": "f1", "key": "kf", "category": "dj"},
                    {"name": "Ventilador nuevo", "id": "p1", "key": "k-nueva", "category": "cz"}]
        nuevos, actualizados = enchufes.combinar(aparatos)
        self.assertEqual([e.nombre for e in nuevos], ["Enchufe 2"])
        self.assertEqual([e.nombre for e in actualizados], ["Ventilador"])  # el nombre del usuario queda
        guardados = {e.id: e for e in enchufes.cargar()}
        self.assertEqual(set(guardados), {"p1", "p2"})
        self.assertEqual(guardados["p1"].clave, "k-nueva")
        self.assertEqual((guardados["p2"].dp("cur_power"), guardados["p2"].dp("cur_voltage"),
                          guardados["p2"].dp("cur_current")), ("22", "23", "18"))

    def test_archivo_roto_o_incompleto_se_ignora(self):
        self.archivo.write_text("{roto", encoding="utf-8")
        self.assertEqual(enchufes.cargar(), [])
        self.archivo.write_text(json.dumps({"enchufes": [{"nombre": "x"}]}), encoding="utf-8")
        self.assertEqual(enchufes.cargar(), [])

    def test_editar_y_quitar(self):
        self.assertEqual(enchufes.editar("p1", nombre="Estufa", lugar="living").lugar, "living")
        with self.assertRaises(ValueError):
            enchufes.editar("p1", nombre="  ")
        enchufes.quitar("p1")
        self.assertEqual(enchufes.cargar(), [])
        with self.assertRaises(enchufes.EnchufeNoEncontrado):
            enchufes.quitar("p1")


class SoloMedirTests(Base):
    """2026-12-22: el enchufe de la tele es solo para medir; cortarle la corriente la deja sin prenderse por la red."""

    def setUp(self):
        super().setUp()
        datos = json.loads(self.archivo.read_text(encoding="utf-8"))
        datos["enchufes"].append({"nombre": "Tele", "lugar": "", "id": "p2", "ip": "10.0.0.9", "clave": "k", "version": 3.5})
        self.archivo.write_text(json.dumps(datos), encoding="utf-8")
        enchufes.editar("p2", aparato="tele")  # el de la tele siempre es solo para medir

    def test_se_guarda(self):
        tele = enchufes.cargar()[1]
        self.assertEqual((tele.solo_medir, tele.aparato), (True, "tele"))
        with self.assertRaises(ValueError):
            enchufes.editar("p2", aparato="heladera")

    def test_nunca_se_apaga(self):
        for accion, minutos in (("off", None), ("toggle", None), ("timer", 30)):
            with self.assertRaises(RuntimeError) as error:
                enchufes.controlar(accion, "tele", minutos=minutos)
            self.assertIn("solo para medir", str(error.exception))
        self.assertEqual(self.falso.ordenes, [])  # no se le mandó nada
        self.assertEqual(enchufes.controlar("on", "tele"), "Prendí el enchufe «Tele».")
        self.assertIn("Cancelé", enchufes.controlar("timer", "tele", minutos=0))

    def test_uno_que_no_contesta_no_deja_a_los_demas_sin_la_orden(self):
        enchufes.editar("p2", aparato="", solo_medir=False)
        falsos = {"p1": EnchufeFalso(responde=False), "p2": EnchufeFalso()}
        with patch.object(enchufes, "_dispositivo", side_effect=lambda e: falsos[e.id]), patch.object(enchufes, "_buscar_ip", return_value=None) as buscar:
            self.assertEqual(enchufes.controlar("off", "todos"), "Apagué el enchufe «Tele». El enchufe «Ventilador» no responde. "
                                                                 "¿Está enchufado a la pared?")
            self.assertFalse(falsos["p2"].dps["1"])
            self.assertTrue(enchufes.comprobar({"action": "off", "plug": "todos"})[0])
            self.assertIn("«Tele» está apagado", enchufes.describir_estado())
            self.assertEqual(buscar.call_count, 1)  # en las lecturas de después no se lo busca otra vez

    def test_anticipar_no_apaga_el_que_es_solo_para_medir(self):
        estado = {"encendido": True, "potencia": 40.0, "corriente": 0.2, "minutos_restantes": 0}
        self.assertEqual(enchufes.anticipar(estado, {"action": "off"}, solo_medir=True), estado)
        self.assertEqual(enchufes.anticipar(estado, {"action": "toggle"}),
                         {"encendido": False, "potencia": 0, "corriente": 0, "minutos_restantes": 0})
        self.assertEqual(enchufes.anticipar(estado, {"action": "timer", "minutes": 30})["minutos_restantes"], 30)

    def test_todos_lo_saltea(self):
        texto = enchufes.controlar("off", "todos")
        self.assertEqual(texto, "Apagué el enchufe «Ventilador» («Tele» no: es solo para medir).")
        self.assertEqual(enchufes.comprobar({"action": "off", "plug": "todos"})[0], True)

    def test_estado_al_volver_la_luz(self):
        self.falso.dps["38"] = "off"
        self.assertEqual(enchufes.estado(enchufes.cargar()[1])["al_volver_la_luz"], "off")
        self.assertIn("prendido al volver la luz", enchufes.al_volver_la_luz("p2", "on"))
        self.assertEqual(self.falso.dps["38"], "on")
        with self.assertRaises(ValueError):
            enchufes.al_volver_la_luz("p2", "cualquiera")

    def test_energia_usa_el_enchufe_para_la_tele(self):
        from types import SimpleNamespace

        import jarvis_app_energia as modulo

        app = modulo.EnergiaMixin()
        app.tv = SimpleNamespace(estado=SimpleNamespace(configurada=True, encendida=True))
        with patch.object(modulo.jarvis_focos, "cargar", return_value=[]):
            filas = [(a["id"], a["nombre"], a["tipo"]) for a in app._energia_aparatos()]
        self.assertIn(("p2", "Tele", "medido"), filas)
        self.assertNotIn("tele", [f[0] for f in filas])  # sin la estimación
        self.assertEqual([f[0] for f in filas].count("p2"), 1)
        self.assertIsNone(app._energia_tele())  # ya no se anota la estimada


class ControlTests(Base):
    def test_estado_con_consumo(self):
        datos = enchufes.estado(enchufes.cargar()[0])
        self.assertEqual(datos, {"encendido": True, "potencia": 45.2, "tension": 221.3, "corriente": 0.21,
                                 "minutos_restantes": 0, "al_volver_la_luz": None})
        self.assertIn(("refrescar", (18, 19, 20), True), self.falso.ordenes)  # sin esperar respuesta
        self.assertEqual(enchufes.texto_consumo(datos), "45,2 W · 221 V · 0,21 A")
        self.assertEqual(enchufes.describir_estado(), "«Ventilador» está prendido, consumiendo 45,2 W · 221 V · 0,21 A.")

    def test_prender_apagar_alternar_y_temporizador(self):
        self.assertEqual(enchufes.controlar("off"), "Apagué el enchufe «Ventilador».")
        self.assertFalse(self.falso.dps["1"])
        self.assertEqual(enchufes.describir_estado("ventilador"), "«Ventilador» está apagado.")
        enchufes.controlar("toggle", "cuarto")
        self.assertTrue(self.falso.dps["1"])
        self.assertEqual(enchufes.controlar("timer", minutos=30), "El enchufe «Ventilador» se va a apagar en 30 minutos.")
        self.assertEqual(self.falso.dps["9"], 1800)
        self.assertEqual(enchufes.estado(enchufes.cargar()[0])["minutos_restantes"], 30)
        self.assertEqual(enchufes.controlar("timer", minutos=0), "Cancelé el apagado programado del enchufe «Ventilador».")
        with self.assertRaises(ValueError):
            enchufes.controlar("explotar")

    def test_el_temporizador_nunca_lo_prende(self):
        """2026-12-21: el temporizador del aparato invierte el estado: con el enchufe apagado, «apagalo en 30» lo prendía."""
        enchufes.controlar("timer", minutos=30)
        enchufes.controlar("off")
        self.assertEqual(self.falso.dps["9"], 0)  # el pendiente lo hubiera vuelto a prender
        self.assertEqual(enchufes.controlar("timer", minutos=30), "El enchufe «Ventilador» ya está apagado.")
        self.assertEqual(self.falso.dps["9"], 0)
        self.assertTrue(enchufes.comprobar({"action": "timer", "minutes": 30})[0])

    def test_lectura_rapida_sin_buscar_en_la_red(self):
        self.assertEqual(enchufes.estado_rapido(enchufes.cargar()[0])["potencia"], 45.2)
        self.falso.responde = False
        with patch.object(enchufes, "_buscar_ip") as buscar:
            self.assertIsNone(enchufes.estado_rapido(enchufes.cargar()[0]))
            self.assertIsNone(enchufes.estado_rapido(enchufes.Enchufe("Sin IP", "p9", "", "k")))
        buscar.assert_not_called()

    def test_comprobar_para_el_verificador(self):
        enchufes.controlar("on")
        self.assertTrue(enchufes.comprobar({"action": "on"})[0])
        self.assertFalse(enchufes.comprobar({"action": "off"})[0])

    def test_sin_respuesta_lo_busca_en_la_red(self):
        self.falso.responde = False
        with patch.object(enchufes, "_buscar_ip", return_value="10.0.0.99") as buscar:
            with self.assertRaises(RuntimeError) as error:
                enchufes.controlar("on")
        buscar.assert_called_once()
        self.assertIn("no responde", str(error.exception))
        self.assertEqual(enchufes.cargar()[0].ip, "10.0.0.99")  # guardó la IP nueva

    def test_sin_ip_lo_busca_antes(self):
        enchufes.guardar([enchufes.Enchufe("Ventilador", "p1", "", "k")])
        with patch.object(enchufes, "_buscar_ip", return_value="10.0.0.7"):
            self.assertTrue(enchufes.estado(enchufes.cargar()[0])["encendido"])
        self.assertEqual(enchufes.cargar()[0].ip, "10.0.0.7")
        enchufes.guardar([enchufes.Enchufe("Ventilador", "p1", "", "k")])
        with patch.object(enchufes, "_buscar_ip", return_value=None), self.assertRaises(RuntimeError):
            enchufes.controlar("on")

    def test_elegir(self):
        lista = enchufes.cargar()
        self.assertEqual(len(enchufes.elegir(None, lista)), 1)
        self.assertEqual(len(enchufes.elegir("todos", lista)), 1)
        with self.assertRaises(enchufes.EnchufeNoEncontrado):
            enchufes.elegir("heladera", lista)
        with self.assertRaises(enchufes.EnchufesNoConfigurados):
            enchufes.elegir(None, [])


class OrdenesTests(Base):
    def test_ordenes_directas(self):
        casos = {
            "prendé el enchufe": ("plugs_control", {"action": "on"}),
            "apagá el ventilador": ("plugs_control", {"plug": "ventilador", "action": "off"}),
            "Jarvis, apagá el enchufe del ventilador": ("plugs_control", {"plug": "ventilador", "action": "off"}),
            "apagá todos los enchufes": ("plugs_control", {"plug": "todos", "action": "off"}),
            "apagá el enchufe en 30 minutos": ("plugs_control", {"action": "timer", "minutes": 30}),
            "apagá el ventilador en 2 horas": ("plugs_control", {"plug": "ventilador", "action": "timer", "minutes": 120}),
            "¿cuánto consume el enchufe?": ("plugs_status", {}),
            "¿está prendido el ventilador?": ("plugs_status", {"plug": "ventilador"}),
        }
        for texto, esperado in casos.items():
            with self.subTest(texto=texto):
                self.assertEqual(enchufes.detectar(texto), esperado)

    def test_no_roba_ordenes_ajenas(self):
        for texto in ("apagá la tele", "apagá la luz", "apagá la pc", "prendé la luz del cuarto", "apagá el monitor"):
            with self.subTest(texto=texto):
                self.assertIsNone(enchufes.detectar(texto))

    def test_sin_enchufes_no_detecta(self):
        self.archivo.unlink()
        self.assertIsNone(enchufes.detectar("apagá el enchufe"))


class HerramientasTests(Base):
    def test_registro(self):
        host = Mock()
        host._tool_plugs_control.return_value = "Prendí el enchufe «Ventilador»."
        import jarvis_verifiers

        verificadores = jarvis_verifiers.crear_verificadores(host)
        registro = crear_registro_herramientas(host, verificadores=verificadores)
        definicion = registro.get("plugs_control")
        self.assertEqual(definicion.risk, ToolRisk.LOW)
        self.assertIs(definicion.verifier, verificadores["plugs_control"])
        self.assertTrue(definicion.label and definicion.timeout_seconds)
        self.assertIsNotNone(registro.get("plugs_status"))

    def test_mixin(self):
        from jarvis_app_enchufes import EnchufesMixin

        host = EnchufesMixin()
        host.events = Mock()
        self.assertEqual(host._tool_plugs_control("on", "ventilador"), "Prendí el enchufe «Ventilador».")
        self.assertIn("consumiendo", host._tool_plugs_status())
        with self.assertRaises(RuntimeError):
            host._tool_plugs_control("on", "heladera")
        with patch("jarvis_focos_nube.configurada", return_value=False):
            datos = host._plugs_for_mobile()
        self.assertEqual(datos["plugs"][0]["name"], "Ventilador")
        self.assertEqual(datos["plugs"][0]["state"]["potencia"], 45.2)
        self.assertFalse(datos["cloud"])


class MovilTests(unittest.TestCase):
    """``/api/plugs``: la pestaña AURA → Enchufes de la app del celular."""

    def setUp(self):
        import queue

        import jarvis_mobile as m
        from test_movil import _pedir, _vincular

        self.ordenes = []

        def ordenar(argumentos):
            self.ordenes.append(argumentos)
            if argumentos["action"] == "explotar":
                raise ValueError("Acción de enchufes desconocida.")
            return "hecho"

        guardado = {}
        self.servidor = m.ServidorMovil(queue.Queue(), m.Vinculacion(guardado.get, guardado.__setitem__),
                                        enchufes=(lambda: {"plugs": []}, ordenar))
        self.token = _vincular(self.servidor)
        self.pedir = lambda metodo, cuerpo=None, token=self.token: _pedir(self.servidor, metodo, "/api/plugs",
                                                                          cuerpo, token=token)

    def test_estado_ordenes_y_errores(self):
        self.assertEqual(self.pedir("GET"), (200, {"plugs": []}))
        estado, datos = self.pedir("POST", {"action": "timer", "minutes": 30, "plug": "p1", "otra": "x"})
        self.assertEqual((estado, datos["text"]), (200, "hecho"))
        self.assertEqual(self.ordenes[-1], {"action": "timer", "minutes": 30, "plug": "p1"})
        self.assertEqual(self.pedir("POST", {"action": "explotar"})[0], 409)
        self.assertEqual(self.pedir("POST", {"action": "rm -rf"})[0], 400)
        self.assertEqual(self.pedir("GET", token=None)[0], 401)


class VistaTests(Base):
    @staticmethod
    def _enchufe(id_="p1", nombre="Ventilador", *, error=None, hora=(), **estado):
        return {"id": id_, "nombre": nombre, "lugar": "", "error": error, "hora": list(hora), "estado": None if error else {
            "encendido": True, "potencia": 45.2, "tension": 221.3, "corriente": 0.21, "minutos_restantes": 0, **estado}}

    def _vista(self):
        import jarvis_ui_enchufes as vista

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
        return app, app._vista_enchufes

    def test_textos(self):
        import jarvis_ui_enchufes as vista

        self.assertEqual(vista.textos(self._enchufe(minutos_restantes=30)), ("45,2 W", "Se apaga en 30 min"))
        self.assertEqual(vista.textos(self._enchufe(potencia=None)), ("Prendido", "Prendido"))
        self.assertEqual(vista.textos(self._enchufe(encendido=False)), ("Apagado", "Apagado"))
        self.assertEqual(vista.textos(self._enchufe(encendido=False, minutos_restantes=5))[1], "Se prende en 5 min")
        self.assertEqual(vista.textos(self._enchufe(error="No responde.")), ("Sin respuesta", "No responde."))
        self.assertEqual([vista.tope_para(v) for v in ([], [None, 3], [39.7, 46], [2100], [9000])], [10, 10, 50, 3500, 3500])
        self.assertEqual(vista.tramos([None, 1, 2, None, None, 3]), [[(1, 1), (2, 2)], [(5, 3)]])  # sin dato, un hueco

    def test_pinta_y_ordena(self):
        app, v = self._vista()

        def ejecutar(argumentos):  # lo que hace ``EnchufesMixin``: se ve ya, sin esperar al enchufe
            for item in v.datos["enchufes"]:
                if item["id"] == argumentos["plug"]:
                    item["estado"] = enchufes.anticipar(item["estado"], argumentos)
            v.pintar(v.datos)

        app._enchufes_ejecutar.side_effect = ejecutar
        self.assertEqual(v.nombre.cget("text"), "Sin enchufes todavía")
        lista = [self._enchufe("p0", "Cargador", encendido=False, potencia=0, corriente=0), self._enchufe(hora=[None] * 30 + [40.0] * 30)]
        v.pintar({"enchufes": lista, "nube": True})
        self.assertEqual(v.seleccion, "p1")  # el que está prendido
        self.assertEqual(v.resumen.cget("text"), "1 DE 2 PRENDIDOS · 45 W EN TOTAL")
        self.assertEqual({c: f.detalle.cget("text") for c, f in v.filas.items()}, {"p0": "Apagado", "p1": "45,2 W"})
        self.assertEqual((v.total.cget("text"), v.medidor.lienzo.itemcget(v.numero, "text"), v.escala.cget("text"), v.boton.cget("text"),
                          v.medidas["tension"].cget("text"), v.medidas["corriente"].cget("text")),
                         ("45,2 W", "45,2", "hasta 50 W", "Apagar", "221 V", "0,21 A"))
        self.assertEqual((len(v.grafico.valores), v.grafico.valores[-1], v.grafico.aviso), (61, 45.2, ""))
        fila = v.filas["p1"]
        v.chips_minutos[30].invoke()
        app._enchufes_ejecutar.assert_called_with({"action": "timer", "minutes": 30, "plug": "p1"})
        v.boton.invoke()
        app._enchufes_ejecutar.assert_called_with({"action": "off", "plug": "p1"})
        self.assertIs(v.filas["p1"], fila)  # las filas se actualizan, no se rearman
        self.assertEqual((fila.detalle.cget("text"), v.boton.cget("text"), v.total.cget("text")), ("Apagado", "Prender", "0 W"))  # ya
        self.assertEqual({str(c.cget("state")) for c in v.chips_minutos.values()}, {"disabled"})  # apagado no se programa
        v.filas["p0"].interruptor.jarvis_alternar()
        app._enchufes_ejecutar.assert_called_with({"action": "on", "plug": "p0"})

    def test_sin_respuesta_o_sin_medidor(self):
        app, v = self._vista()
        v.pintar({"enchufes": [self._enchufe(error="El enchufe «Ventilador» no responde.", hora=[40.0] * 60)], "nube": True})
        self.assertEqual((str(v.boton.cget("state")), v.medidor.lienzo.itemcget(v.numero, "text"), v.medidas["tension"].cget("text")),
                         ("disabled", "—", "—"))
        self.assertEqual(len(v.grafico.valores), 61)  # lo que se anotó antes se sigue viendo
        v._alternar()
        app._enchufes_ejecutar.assert_not_called()
        v.pintar({"enchufes": [self._enchufe(potencia=None, corriente=None)], "nube": True})
        self.assertIn("no mide", v.grafico.aviso)
        v.pintar({"enchufes": [self._enchufe()], "nube": True})
        self.assertIn("se va llenando", v.grafico.aviso)


class ConsumoTests(Base):
    def setUp(self):
        super().setUp()
        self.ahora = 1_000_000.0
        self.consumo = jarvis_consumo.Consumo(self.archivo.parent / "metricas.db", reloj=lambda: self.ahora)
        self.registrador = jarvis_consumo.Registrador(self.consumo)
        parche = patch.object(jarvis_consumo, "ESPERA_MEDIDOR_S", 0)
        parche.start()
        self.addCleanup(parche.stop)

    def test_la_ultima_hora_minuto_a_minuto(self):
        for minuto in range(90):
            self.consumo.guardar("p1", minuto, self.ahora - 90 * 60 + minuto * 60 + 30)
        self.consumo.guardar("p2", 500, self.ahora - 10)
        self.assertEqual(self.consumo.ultima_hora("p1"), [float(m) for m in range(30, 90)])
        self.assertEqual(self.consumo.ultima_hora("p2")[-2:], [None, 500])
        self.assertEqual(self.consumo.ultima_hora("otro"), [None] * 60)

    def test_un_minuto_suelto_no_es_un_hueco_pero_varios_si(self):
        for hace in (5, 3, 0):
            self.consumo.guardar("p1", 40, self.ahora - hace * 60 - 30)
        self.assertEqual(self.consumo.ultima_hora("p1")[-6:], [40, 40, 40, None, None, 40])

    def test_anota_lo_que_consume_cada_uno(self):
        self.assertEqual(self.registrador.registrar(), 1)
        self.falso.dps["1"], self.ahora = False, self.ahora + 60
        self.registrador.registrar()
        self.assertEqual(self.consumo.ultima_hora("p1")[-2:], [45.2, 0.0])  # apagado: cero, no el último valor
        self.falso.responde, self.ahora = False, self.ahora + 60
        with patch.object(enchufes, "_buscar_ip") as buscar:
            self.assertEqual(self.registrador.registrar(), 0)
        buscar.assert_not_called()  # sin respuesta: un hueco, sin recorrer la red
        self.assertIsNone(self.consumo.ultima_hora("p1")[-1])

    def test_recorta_lo_viejo(self):
        self.consumo.guardar("p1", 1, self.ahora - 31 * 86400)
        self.consumo.guardar("p1", 2, self.ahora - 60)
        self.assertEqual(self.consumo.recortar(), 1)

    def test_llega_a_la_vista(self):
        from jarvis_app_enchufes import EnchufesMixin

        host = EnchufesMixin()
        host.events, host.consumo = Mock(), self.consumo
        self.registrador.registrar()
        with patch("jarvis_focos_nube.configurada", return_value=False):
            self.assertEqual(host._enchufes_leer()["enchufes"][0]["hora"][-1], 45.2)


if __name__ == "__main__":
    unittest.main()


class BusquedaTests(unittest.TestCase):
    """``jarvis_focos.buscar_en_la_red``: equipos con el puerto de Tuya y la clave probada (sin red real)."""

    def test_prueba_primero_las_desconocidas_y_da_una_segunda_vuelta(self):
        import jarvis_focos

        vueltas = [["10.0.0.5", "10.0.0.9"], ["10.0.0.7"]]
        probadas = []

        def probar(ip):
            probadas.append(ip)
            return ip == "10.0.0.7"

        with patch.object(jarvis_focos, "red_de_casa", return_value=["10.0.0.5", "10.0.0.7", "10.0.0.9"]), \
                patch.object(jarvis_focos, "con_puerto_tuya", side_effect=lambda _red, _espera: vueltas.pop(0)):
            ip = jarvis_focos.buscar_en_la_red(probar, conocidas={"10.0.0.5"})
        self.assertEqual(ip, "10.0.0.7")
        self.assertEqual(probadas, ["10.0.0.9", "10.0.0.5", "10.0.0.7"])

    def test_sin_red_devuelve_none(self):
        import jarvis_focos

        with patch.object(jarvis_focos, "red_de_casa", return_value=[]), \
                patch.object(jarvis_focos, "con_puerto_tuya", return_value=[]):
            self.assertIsNone(jarvis_focos.buscar_en_la_red(lambda _ip: True))
