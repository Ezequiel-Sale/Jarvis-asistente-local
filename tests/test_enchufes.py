"""Enchufes inteligentes Tuya y la pestaña AURA → Enchufes (2026-12-16).

Nunca habla con enchufes, con la red ni con la nube reales: el dispositivo de tinytuya es un doble y
``enchufes.json`` va en una carpeta temporal."""

import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import jarvis_enchufes as enchufes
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


class ControlTests(Base):
    def test_estado_con_consumo(self):
        datos = enchufes.estado(enchufes.cargar()[0])
        self.assertEqual(datos, {"encendido": True, "potencia": 45.2, "tension": 221.3, "corriente": 0.21,
                                 "minutos_restantes": 0})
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
    def test_textos_de_la_tarjeta(self):
        import jarvis_ui_enchufes as vista

        self.assertEqual(vista.textos_consumo({"encendido": True, "potencia": 45.2, "tension": 221.3, "corriente": 0.21,
                                               "minutos_restantes": 30}, None),
                         ("45,2 W", "221 V · 0,21 A · se apaga en 30 min"))
        self.assertEqual(vista.textos_consumo({"encendido": False, "potencia": 0, "tension": 220, "corriente": 0,
                                               "minutos_restantes": 0}, None)[0], "Apagado")
        self.assertEqual(vista.textos_consumo(None, "no responde")[0], "Sin respuesta")

    def test_pinta_tarjetas_y_ordena(self):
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
        vista.construir(app, pagina)
        v = app._vista_enchufes
        v.pintar({"enchufes": [{"id": "p1", "nombre": "Ventilador", "lugar": "", "error": None,
                                "estado": {"encendido": True, "potencia": 45.2, "tension": 221.3, "corriente": 0.21,
                                           "minutos_restantes": 0}}], "nube": True})
        self.assertEqual(v.resumen.cget("text"), "1 DE 1 PRENDIDO · 45 W EN TOTAL")
        v._ejecutar({"action": "off", "plug": "p1"})
        app._enchufes_ejecutar.assert_called_once_with({"action": "off", "plug": "p1"})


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
                patch.object(jarvis_focos, "con_puerto_tuya", side_effect=lambda _red: vueltas.pop(0)):
            ip = jarvis_focos.buscar_en_la_red(probar, conocidas={"10.0.0.5"})
        self.assertEqual(ip, "10.0.0.7")
        self.assertEqual(probadas, ["10.0.0.9", "10.0.0.5", "10.0.0.7"])

    def test_sin_red_devuelve_none(self):
        import jarvis_focos

        with patch.object(jarvis_focos, "red_de_casa", return_value=[]), \
                patch.object(jarvis_focos, "con_puerto_tuya", return_value=[]):
            self.assertIsNone(jarvis_focos.buscar_en_la_red(lambda _ip: True))
