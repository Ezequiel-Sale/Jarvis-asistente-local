"""AURA 3D (2026-12-16): la habitación en three.js (aura3d/). Sin navegador: revisa que habitacion.json y la
escena estén de acuerdo y que three.js esté guardado dentro de Jarvis (sin internet)."""

import json
import math
import re
import unittest
from pathlib import Path

CARPETA = Path(__file__).resolve().parent.parent / "aura3d"


class HabitacionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = json.loads((CARPETA / "habitacion.json").read_text(encoding="utf-8"))
        cls.escena = (CARPETA / "escena.js").read_text(encoding="utf-8")

    def test_medidas_de_la_habitacion(self):
        hab = self.config["habitacion"]
        self.assertEqual((hab["ancho"], hab["fondo"]), (4.0, 3.0))  # 4 m de oeste a este, 3 m de norte a sur
        self.assertGreater(hab["alto"], 2)

    def test_cada_tipo_tiene_con_que_armarse(self):
        muebles = set(re.findall(r"^  (\w+)\(g\) \{", self.escena, re.M))
        aparatos = set(re.findall(r"^  (\w+)\(a\) \{", self.escena, re.M))
        for m in self.config["muebles"]:
            self.assertIn(m["tipo"], muebles)
        for a in self.config["aparatos"]:
            self.assertIn(a["tipo"], aparatos)

    def test_aparatos_unicos_con_vista_y_fuente(self):
        ids = [a["id"] for a in self.config["aparatos"]]
        self.assertEqual(len(ids), len(set(ids)))
        for a in self.config["aparatos"]:
            self.assertIn(a["vista"], {"luces", "enchufes", "tele", "camaras"})
            self.assertIn(a["fuente"], {"luz", "enchufe", "tele", "camara"})
        # Pedido del usuario: tele, foco, enchufe y las dos cámaras se pueden tocar.
        self.assertEqual({a["tipo"] for a in self.config["aparatos"]}, {"foco", "torre", "enchufe", "tele", "camara"})
        self.assertEqual(sum(a["tipo"] == "camara" for a in self.config["aparatos"]), 2)

    def test_todo_adentro_de_la_casa_menos_las_camaras(self):
        hab = self.config["habitacion"]
        for cosa in self.config["muebles"] + [a for a in self.config["aparatos"] if a["tipo"] != "camara"]:
            self.assertTrue(0 <= cosa["x"] <= hab["ancho"] and 0 <= cosa["z"] <= hab["fondo"], cosa)
        for camara in (a for a in self.config["aparatos"] if a["tipo"] == "camara"):
            self.assertLess(camara["z"], 0)  # afuera, del lado norte

    def test_vistas_rapidas(self):
        self.assertEqual(set(self.config["vistas"]), {"general", "cama", "arriba"})
        for v in self.config["vistas"].values():
            self.assertEqual((len(v["posicion"]), len(v["mira"])), (3, 3))

    def test_el_cartelito_queda_dentro_de_la_vista(self):
        """2026-12-31: desde arriba, el del foco de la cama se cortaba contra el borde izquierdo."""
        html = (CARPETA / "index.html").read_text(encoding="utf-8")
        estilo = re.search(r"#globo \{(.*?)\}", html, re.S).group(1)
        self.assertNotIn("transform", estilo)  # lo ubica moverGlobo con su tamaño real
        self.assertIn("max-width: calc(100% - 16px)", estilo)
        mover = self.escena.split("function moverGlobo() {")[1].split("\n}\n")[0]
        for lado in ("left", "top"):
            self.assertRegex(mover, rf"globo\.style\.{lado} = `\$\{{entra\(")

    def test_cada_ambiente_arma_los_mismos_muebles(self):
        """2026-12-31: los ambientes cambian el aspecto, no lo que hay en el cuarto ni dónde está."""
        ambientes = (CARPETA / "ambientes.js").read_text(encoding="utf-8")
        nombres = re.findall(r"^  (\w+): \{ nombre: '", ambientes, re.M)
        self.assertEqual(nombres, ["arcade", "hangar", "refugio"])
        tipos = {m["tipo"] for m in self.config["muebles"]}
        for nombre in nombres:
            cuerpo = ambientes.split(f"  const {nombre} = () => {{")[1].split("\n  };\n")[0]
            for tipo in tipos:
                self.assertRegex(cuerpo, rf"(?m)^        {tipo}[:(]", f"{nombre}: {tipo}")
        self.assertIn("encender", ambientes)  # la decoración se apaga con la luz real

    def test_los_homenajes_no_son_obligatorios_ni_van_a_github(self):
        raiz = CARPETA.parent
        self.assertIn("aura3d/homenajes.js", (raiz / ".gitignore").read_text(encoding="utf-8").splitlines())
        for archivo in ("escena.js", "ambientes.js", "elegido.js", "index.html"):
            codigo = (CARPETA / archivo).read_text(encoding="utf-8")
            self.assertNotRegex(codigo, r"(?m)^import .*homenajes\.js", archivo)  # sin el archivo, la página tiene que abrir igual

    def test_three_guardado_en_jarvis(self):
        html = (CARPETA / "index.html").read_text(encoding="utf-8")
        self.assertNotRegex(html + self.escena, r"https?://")  # nada de internet
        for archivo in ("three.module.min.js", "three.core.min.js", "OrbitControls.js", "RoundedBoxGeometry.js",
                        "RoomEnvironment.js", "LICENSE-three.txt"):
            self.assertTrue((CARPETA / "vendor" / archivo).is_file(), archivo)


class ServidorTests(unittest.TestCase):
    """``jarvis_aura3d.Servidor``: sirve la página y recibe los toques (127.0.0.1, sin red de afuera)."""

    def setUp(self):
        import jarvis_aura3d

        self.toques = []
        self.servidor = jarvis_aura3d.Servidor(lambda vista, clave: self.toques.append((vista, clave)),
                                               al_alternar=lambda fuente, clave: self.toques.append(("alternar", fuente, clave)))
        self.addCleanup(self.servidor.cerrar)

    def pedir(self, metodo, ruta, cuerpo=None, clave=None):
        import http.client

        conexion = http.client.HTTPConnection("127.0.0.1", self.servidor.puerto, timeout=5)
        self.addCleanup(conexion.close)
        cabeceras = {"Content-Type": "application/json"}
        if clave:
            cabeceras["X-Aura-Clave"] = clave
        conexion.request(metodo, ruta, body=json.dumps(cuerpo) if cuerpo is not None else None, headers=cabeceras)
        respuesta = conexion.getresponse()
        return respuesta.status, respuesta.read()

    def test_sirve_la_pagina_y_nada_de_afuera(self):
        estado, cuerpo = self.pedir("GET", "/index.html?clave=x")
        self.assertEqual(estado, 200)
        self.assertIn(b"escena.js", cuerpo)
        self.assertEqual(self.pedir("GET", "/habitacion.json")[0], 200)
        self.assertEqual(self.pedir("GET", "/../jarvis_app.py")[0], 404)
        self.assertEqual(self.pedir("GET", "/vendor/LICENSE-three.txt")[0], 200)

    def test_el_color_en_vivo_de_la_musica(self):
        from unittest.mock import patch

        import jarvis_focos_musica

        vivo = {"a": {"color": "#ff0000", "brillo": 80}}
        with patch.object(jarvis_focos_musica.SINCRO, "en_vivo", return_value=vivo):
            estado, cuerpo = self.pedir("GET", "/vivo.json")
        self.assertEqual((estado, json.loads(cuerpo)), (200, {"luces": vivo}))

    def test_el_ambiente_elegido_se_recuerda(self):
        """2026-12-31: el botón «Ambiente» de la habitación."""
        import tempfile
        from unittest.mock import patch

        import jarvis_aura3d

        with tempfile.TemporaryDirectory() as carpeta, \
                patch.object(jarvis_aura3d, "ruta_ambiente", return_value=Path(carpeta) / "ambiente.json"):
            leer = lambda: json.loads(self.pedir("GET", "/ambiente.json")[1])
            self.assertEqual(leer()["ambiente"], "original")
            self.assertEqual(self.pedir("POST", "/ambiente", {"clave": "hangar"})[0], 403)
            self.assertEqual(self.pedir("POST", "/ambiente", {"clave": "hangar"}, clave=self.servidor.clave)[0], 204)
            self.assertEqual(leer(), {"ambiente": "hangar", "homenajes": (CARPETA / "homenajes.js").is_file()})
            for malo in ("", "../x", "Hangar 2", "a" * 30):
                self.assertEqual(self.pedir("POST", "/ambiente", {"clave": malo}, clave=self.servidor.clave)[0], 400, malo)
            self.assertEqual(leer()["ambiente"], "hangar")
            for roto in ("no es json", "[]", '{"ambiente": 3}'):
                jarvis_aura3d.ruta_ambiente().write_text(roto, encoding="utf-8")
                self.assertEqual(leer()["ambiente"], "original", roto)

    def test_toques_solo_con_la_clave_y_vistas_conocidas(self):
        self.assertEqual(self.pedir("POST", "/abrir", {"vista": "tele"})[0], 403)
        self.assertEqual(self.pedir("POST", "/abrir", {"vista": "tele"}, clave="otra")[0], 403)
        self.assertEqual(self.pedir("POST", "/abrir", {"vista": "borrar"}, clave=self.servidor.clave)[0], 400)
        self.assertEqual(self.pedir("POST", "/abrir", {"vista": "camaras", "clave": "frente"}, clave=self.servidor.clave)[0], 204)
        self.assertEqual(self.toques, [("camaras", "frente")])
        self.assertIn(self.servidor.clave, self.servidor.url)

    def test_clic_con_la_rueda_solo_focos_y_enchufes(self):
        self.assertEqual(self.pedir("POST", "/alternar", {"fuente": "luz", "clave": "f1"})[0], 403)
        self.assertEqual(self.pedir("POST", "/alternar", {"fuente": "tele"}, clave=self.servidor.clave)[0], 400)
        self.assertEqual(self.pedir("POST", "/alternar", {"fuente": "enchufe", "clave": "p1"}, clave=self.servidor.clave)[0], 204)
        self.assertEqual(self.toques, [("alternar", "enchufe", "p1")])


class EstadoTests(unittest.TestCase):
    def test_estado_para_la_escena(self):
        from types import SimpleNamespace

        import jarvis_aura3d

        luces = {"focos": [{"id": "a", "estado": {"encendida": True, "modo": "color", "color": "#ff0000", "brillo": 40}, "error": None},
                           {"id": "b", "estado": None, "error": "no responde"}]}
        enchufes = {"enchufes": [{"id": "p", "estado": {"encendido": True, "potencia": 9.2}, "error": None}]}
        tele = SimpleNamespace(vinculada=True, conectada=True, encendida=True, app="com.google.android.youtube.tv")
        frigate = {"cameras": {"frente": {"camera_fps": 12.0}, "salon": {"camera_fps": 0.0}}}
        import tempfile

        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        archivo = Path(carpeta.name) / "ubicaciones.json"
        datos = jarvis_aura3d.estado_para_pagina(luces, enchufes, tele, frigate, archivo_ubicaciones=archivo)
        self.assertEqual([a["id"] for a in datos["aparatos"]], ["a", "b", "p"])
        self.assertEqual(datos["aparatos"][1]["plantilla"], "foco-ambiental")
        self.assertTrue(archivo.is_file())
        self.assertEqual(datos["luces"][0], {"id": "a", "encendida": True, "brillo": 40, "color": "#ff0000", "detalle": "Color · 40 %"})
        self.assertFalse(datos["luces"][1]["encendida"])
        self.assertEqual(datos["enchufes"], [{"id": "p", "encendido": True, "potencia": 9.2}])
        self.assertTrue(datos["tele"]["encendida"])
        self.assertEqual(datos["camaras"], {"frente": {"vivo": True}, "salon": {"vivo": False}})
        apagada = SimpleNamespace(vinculada=True, conectada=True, encendida=False, app="")
        self.assertFalse(jarvis_aura3d.estado_para_pagina(None, None, apagada)["tele"]["encendida"])
        self.assertNotIn("aparatos", jarvis_aura3d.estado_para_pagina(None, None, apagada))  # sin datos no ubica nada
        self.assertNotIn("tele", jarvis_aura3d.estado_para_pagina(None, None, SimpleNamespace(vinculada=False)))

    def test_las_luces_como_en_la_vista(self):
        """2026-12-24: cualquier escena se pintaba de violeta fijo, y con la música el color era el de hacía 5 segundos."""
        import jarvis_aura3d
        import jarvis_focos

        def luz(id_, **estado):
            return {"id": id_, "error": None, "estado": {"encendida": True, "brillo": 100, "temperatura": 0, "color": None,
                                                         "escena": None, "minutos_restantes": 0, **estado}}

        datos = jarvis_focos.datos_escena("policia", 100)
        luces = {"focos": [luz("a", modo="escena", escena="policia", escena_datos=datos, brillo=60), luz("b", modo="escena", escena="oceano"),
                           luz("c", modo="musica", color="#00ff00"), luz("d", modo="escena", escena="fuego", encendida=False),
                           luz("e", modo="escena")], "musica": {"activa": True, "focos": ["c"]}}
        a, b, c, d, e = jarvis_aura3d.estado_para_pagina(luces, None)["luces"]
        self.assertEqual((a["escena"]["pasos"], a["escena"]["salta"], a["brillo"], a["detalle"]),
                         (["#ff0000", "#0000ff"], True, 60, "Escena Policía · 60 %"))
        self.assertEqual(len(b["escena"]["pasos"]), 4)
        self.assertEqual((c["en_vivo"], c["detalle"]), (True, "Siguiendo la música"))
        self.assertNotIn("escena", d)
        self.assertNotIn("escena", e)  # una escena de Smart Life que no trae sus datos

    def test_javascript_sin_cortes(self):
        import jarvis_aura3d

        script = jarvis_aura3d.a_javascript({"tele": {"app": "</script><b>"}})
        self.assertNotIn("</script>", script)
        self.assertTrue(script.startswith("window.aura ? (window.aura.estado("))


class ReabrirTests(unittest.TestCase):
    def test_el_cargador_de_webview2_se_configura_una_sola_vez(self):
        """2026-12-17: al reabrir la vista (cerrada a los 10 min) se configuraba de nuevo y WebView2 daba error."""
        from unittest import mock

        import jarvis_ui_habitacion

        entorno = mock.Mock()
        with mock.patch.object(jarvis_ui_habitacion, "_cargador_listo", False):
            jarvis_ui_habitacion.configurar_cargador(entorno, Path("x"))
            jarvis_ui_habitacion.configurar_cargador(entorno, Path("x"))
        entorno.SetLoaderDllFolderPath.assert_called_once_with("x")


class AbrirTests(unittest.TestCase):
    def test_tocar_abre_la_vista_y_amplia_la_camara(self):
        from unittest.mock import Mock, patch

        from jarvis_app_habitacion import HabitacionMixin

        host = HabitacionMixin()
        host._show_page = Mock()
        host._vista_camaras = Mock()
        frente = {"nombre": "GEOTEK 77", "ip": "x"}
        host._camaras = Mock(return_value=Mock(camaras=[{"nombre": "GEOTEK 91", "ip": "y"}, frente]))
        with patch("jarvis_frigate.nombre_frigate", side_effect=lambda c: "frente" if "77" in c["nombre"] else "salon"):
            host._on_aura3d_abrir("camaras", "frente")
        host._show_page.assert_called_once_with("camaras")
        host._vista_camaras.ampliar.assert_called_once_with(frente)
        host._on_aura3d_abrir("tele", "")
        host._show_page.assert_called_with("tele")

    def test_clic_con_la_rueda_prende_o_apaga(self):
        from unittest.mock import Mock

        from jarvis_app_habitacion import HabitacionMixin

        host = HabitacionMixin()
        host._luces_ejecutar, host._enchufes_ejecutar = Mock(), Mock()
        host._on_aura3d_alternar("luz", "f1")
        host._on_aura3d_alternar("enchufe", "")
        host._luces_ejecutar.assert_called_once_with({"action": "toggle", "light": "f1"})
        host._enchufes_ejecutar.assert_called_once_with({"action": "toggle"})


class MovilTests(unittest.TestCase):
    """La habitación en el celular: los archivos y el estado salen del servidor del celular, con su token."""

    def setUp(self):
        import queue

        import jarvis_mobile as m
        from test_movil import _pedir, _vincular

        guardado = {}
        self.servidor = m.ServidorMovil(queue.Queue(), m.Vinculacion(guardado.get, guardado.__setitem__),
                                        aura3d=lambda: {"luces": [], "enchufes": [], "camaras": {"frente": {"vivo": True}}})
        self.token = _vincular(self.servidor)
        self.pedir = lambda metodo, ruta, token=self.token: _pedir(self.servidor, metodo, ruta, None, token=token)

    def test_estado_y_archivos_con_token(self):
        from unittest.mock import patch

        import jarvis_aura3d

        self.assertEqual(self.pedir("GET", "/api/aura3d/estado"),
                         (200, {"luces": [], "enchufes": [], "camaras": {"frente": {"vivo": True}}}))
        self.assertEqual(self.pedir("GET", "/api/aura3d/estado", token=None)[0], 401)
        self.assertEqual(self.pedir("GET", "/api/aura3d/archivos/../jarvis_app.py")[0], 404)
        self.assertEqual(self.pedir("GET", "/api/aura3d/archivos/nada.html")[0], 404)
        estado, cuerpo = self.pedir("GET", "/api/aura3d/archivos/index.html")
        self.assertEqual(estado, 200)
        self.assertIn(b"escena.js", cuerpo)
        self.assertIn(b'rel="icon" href="data:,"', cuerpo)  # sin esto algunos WebView piden favicon.ico, que no existe
        self.assertEqual(self.pedir("GET", "/api/aura3d/archivos/vendor/three.module.min.js")[0], 200)
        with patch.object(jarvis_aura3d, "ambiente_para_pagina", return_value={"ambiente": "hangar", "homenajes": False}):
            self.assertEqual(self.pedir("GET", "/api/aura3d/archivos/ambiente.json"), (200, {"ambiente": "hangar", "homenajes": False}))


class UbicacionesTests(unittest.TestCase):
    """Fase 5: cada foco y enchufe real con su lugar; los nuevos, en un lugar provisorio."""

    def setUp(self):
        import tempfile

        import jarvis_aura3d

        self.aura = jarvis_aura3d
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.archivo = Path(carpeta.name) / "ubicaciones.json"
        self.config = json.loads((CARPETA / "habitacion.json").read_text(encoding="utf-8"))

    def test_el_primero_toma_el_lugar_del_cuarto_y_el_nuevo_uno_provisorio(self):
        ubicaciones = {}
        luces = [{"id": "f1", "nombre": "Cuarto", "lugar": "techo"}, {"id": "f2", "nombre": "Nuevo", "lugar": ""},
                 {"id": "f3", "nombre": "Otro más", "lugar": ""}]
        enchufes = [{"id": "e1", "nombre": "Enchufe", "lugar": ""}, {"id": "e2", "nombre": "Otro", "lugar": ""}]
        aparatos, cambio = self.aura.plan_de_aparatos(self.config, luces, enchufes, ubicaciones)
        self.assertTrue(cambio)
        por_id = {a["id"]: a for a in aparatos}
        self.assertEqual((por_id["f1"]["plantilla"], por_id["f1"]["provisorio"]), ("foco", False))
        self.assertEqual(por_id["e1"]["plantilla"], "enchufe")
        self.assertEqual((por_id["e1"]["x"], por_id["e1"]["y"]), (0.42, 0.5))  # sobre la mesa de luz
        # El segundo foco va a la luz ambiental reservada (pared este, detrás de los monitores; pedido del usuario).
        self.assertEqual((por_id["f2"]["plantilla"], por_id["f2"]["pared"], por_id["f2"]["provisorio"]),
                         ("foco-ambiental", "este", False))
        self.assertEqual(por_id["f1"]["pared"], "")
        for nuevo in ("f3", "e2"):
            self.assertTrue(por_id[nuevo]["provisorio"])
            self.assertNotIn("plantilla", por_id[nuevo])
        self.assertNotEqual((por_id["f3"]["x"], por_id["f3"]["z"]), (por_id["f1"]["x"], por_id["f1"]["z"]))
        # La segunda vez ya están ubicados: nada cambia.
        otra_vez, cambio = self.aura.plan_de_aparatos(self.config, luces, enchufes, ubicaciones)
        self.assertFalse(cambio)
        self.assertEqual(otra_vez, aparatos)

    def test_un_provisorio_tapado_por_otro_se_vuelve_a_ubicar(self):
        """2026-12-22 (lo notó el usuario): movieron la torre de la PC encima del enchufe del ventilador y no se veía."""
        ubicaciones = {"torre": {"plantilla": "torre-pc", "x": 3.77, "y": 0.0, "z": 2.735, "pared": ""},
                       "e2": {"x": 3.85, "y": 0.0, "z": 2.85, "provisorio": True},
                       "e3": {"x": 3.8, "y": 0.0, "z": 2.8, "pared": ""}}  # este lo puso el usuario ahí: no se mueve
        enchufes = [{"id": "e1", "nombre": "Cargador", "lugar": ""}, {"id": "e2", "nombre": "Ventilador", "lugar": ""},
                    {"id": "e3", "nombre": "Otro", "lugar": ""}]
        aparatos, cambio = self.aura.plan_de_aparatos(self.config, [], enchufes, ubicaciones)
        por_id = {a["id"]: a for a in aparatos}
        self.assertTrue(cambio)
        self.assertTrue(por_id["e2"]["provisorio"])
        self.assertGreaterEqual(math.dist((por_id["e2"]["x"], por_id["e2"]["z"]), (3.77, 2.735)), self.aura.SEPARACION_MINIMA)
        self.assertEqual((por_id["e3"]["x"], por_id["e3"]["z"]), (3.8, 2.8))
        self.assertFalse(self.aura.plan_de_aparatos(self.config, [], enchufes, ubicaciones)[1])  # ya quedó

    def test_el_nombre_y_el_lugar_son_los_de_la_vista_de_luces(self):
        """2026-12-18 (lo notó el usuario): la tarjeta de la habitación decía «Foco del techo» y en Luces, «Cuarto»."""
        import jarvis_aura3d

        config = jarvis_aura3d.habitacion()
        ubicaciones = {"f1": {"plantilla": "foco", "x": 0.0, "y": 1.5, "z": 1.5, "pared": "oeste"}}
        plan = lambda lugar: jarvis_aura3d.plan_de_aparatos(
            config, [{"id": "f1", "nombre": "Cuarto", "lugar": lugar}], [], ubicaciones)[0][0]
        self.assertEqual((plan("cama")["nombre"], plan("cama")["lugar"]), ("Cuarto", "CAMA"))
        self.assertEqual(plan("")["lugar"], "")  # lo movió del techo: no puede seguir diciendo TECHO
        escena = (CARPETA / "escena.js").read_text(encoding="utf-8")
        self.assertIn("ap.nombre = a.nombre || ap.nombre; ap.lugar = a.lugar ?? ap.lugar;", escena)
        self.assertNotIn("if (!a.plantilla) { ap.nombre", escena)

    def test_mover_guarda_el_lugar_y_deja_de_ser_provisorio(self):
        ubicaciones = {}
        self.aura.plan_de_aparatos(self.config, [], [{"id": "e1"}, {"id": "e2"}], ubicaciones)
        self.aura.guardar_ubicaciones(ubicaciones, self.archivo)
        self.aura.mover("e2", 4.0, 0.3, 1.2, self.archivo, pared="este")
        self.aura.mover("e1", 0.3, 0.5, 2.4, self.archivo)
        self.aura.mover("e1", 0.3, 0.5, 2.4, self.archivo, pared="cualquiera")  # una pared que no existe: ninguna
        leidas = self.aura.leer_ubicaciones(self.archivo)
        self.assertEqual(leidas["e2"], {"x": 4.0, "y": 0.3, "z": 1.2, "pared": "este"})
        self.assertEqual(leidas["e1"]["pared"], "")
        self.assertEqual(leidas["e1"]["plantilla"], "enchufe")  # sigue con su velador
        aparatos, _ = self.aura.plan_de_aparatos(self.config, [], [{"id": "e1"}, {"id": "e2"}], leidas)
        self.assertEqual({a["id"]: (a["x"], a["pared"], a["provisorio"]) for a in aparatos},
                         {"e1": (0.3, "", False), "e2": (4.0, "este", False)})

    def test_archivo_roto_se_ignora(self):
        self.archivo.write_text("{roto", encoding="utf-8")
        self.assertEqual(self.aura.leer_ubicaciones(self.archivo), {})

    def test_servidor_ubicar(self):
        from unittest.mock import patch

        servidor = self.aura.Servidor(lambda *_a: None)
        self.addCleanup(servidor.cerrar)
        import http.client

        def pedir(cuerpo, clave=servidor.clave):
            conexion = http.client.HTTPConnection("127.0.0.1", servidor.puerto, timeout=5)
            self.addCleanup(conexion.close)
            conexion.request("POST", "/ubicar", body=json.dumps(cuerpo), headers={"X-Aura-Clave": clave})
            return conexion.getresponse().status

        with patch.object(self.aura, "ruta_ubicaciones", return_value=self.archivo):
            self.assertEqual(pedir({"clave": "e2", "x": 1, "y": 0, "z": 2}, clave="otra"), 403)
            self.assertEqual(pedir({"clave": "e2", "x": "mucho", "y": 0, "z": 2}), 400)
            self.assertEqual(pedir({"clave": "e2", "x": 50, "y": 0, "z": 2}), 400)
            self.assertEqual(pedir({"clave": "e2", "x": 1, "y": 0, "z": 2, "pared": "techo-raro"}), 400)
            self.assertEqual(pedir({"clave": "e2", "x": 1, "y": 0, "z": 2}), 204)
            self.assertEqual(pedir({"clave": "f2", "x": 4, "y": 1.2, "z": 1.6, "pared": "este"}), 204)
        leidas = self.aura.leer_ubicaciones(self.archivo)
        self.assertEqual(leidas["e2"], {"x": 1.0, "y": 0.0, "z": 2.0, "pared": ""})
        self.assertEqual(leidas["f2"]["pared"], "este")


if __name__ == "__main__":
    unittest.main()


class CieloTests(unittest.TestCase):
    """El cielo de afuera (2026-12-17): el clima de Open-Meteo de la ciudad guardada, sin internet en los tests."""

    def setUp(self):
        from plugins import clima

        self.clima = clima
        self.addCleanup(clima._preferencias.clear)
        clima._cielo.update(momento=None, datos=None)
        self.addCleanup(clima._cielo.update, momento=None, datos=None)

    @staticmethod
    def _respuesta():
        from unittest import mock

        respuesta = mock.Mock()
        respuesta.json.return_value = {
            "current": {"weather_code": 63, "is_day": 0, "cloud_cover": 88, "wind_speed_10m": 14.5, "temperature_2m": 17.2},
            "daily": {"sunrise": ["2026-12-17T06:05"], "sunset": ["2026-12-17T20:21"]},
        }
        return respuesta

    def test_datos_del_cielo(self):
        datos = self.clima.datos_del_cielo(self._respuesta().json(), {"latitude": -30.0, "longitude": -60.0})
        self.assertEqual(datos, {"codigo": 63, "texto": "lluvia", "dia": False, "nubes": 88, "viento": 14.5,
                                 "temperatura": 17.2, "salida": "06:05", "puesta": "20:21", "sur": True})

    def test_se_consulta_cada_15_minutos(self):
        from unittest import mock

        self.clima._preferencias["obtener"] = lambda clave: json.dumps({"name": "X", "latitude": -30.0, "longitude": -60.0})
        with mock.patch.object(self.clima.requests, "get", return_value=self._respuesta()) as pedir:
            self.assertEqual(self.clima.cielo_actual(ahora=1000)["codigo"], 63)
            self.clima.cielo_actual(ahora=1000 + 60)
            self.assertEqual(pedir.call_count, 1)
            self.clima.cielo_actual(ahora=1000 + self.clima.CACHE_CIELO + 1)
            self.assertEqual(pedir.call_count, 2)

    def test_sin_ciudad_o_sin_internet_no_hay_cielo(self):
        from unittest import mock

        self.assertIsNone(self.clima.cielo_actual(ahora=1000))
        self.clima._preferencias["obtener"] = lambda clave: json.dumps({"name": "X", "latitude": -30.0, "longitude": -60.0})
        self.clima._cielo.update(momento=None)
        with mock.patch.object(self.clima.requests, "get", side_effect=self.clima.requests.ConnectionError("sin red")) as pedir:
            self.assertIsNone(self.clima.cielo_actual(ahora=2000))
            self.assertIsNone(self.clima.cielo_actual(ahora=2000 + 60))  # no reintenta enseguida
            self.assertEqual(pedir.call_count, 1)

    def test_va_a_la_escena(self):
        import jarvis_aura3d

        cielo = {"codigo": 0, "dia": True}
        self.assertEqual(jarvis_aura3d.estado_para_pagina(None, None, cielo=cielo)["cielo"], cielo)
        self.assertNotIn("cielo", jarvis_aura3d.estado_para_pagina(None, None))
        escena = (CARPETA / "escena.js").read_text(encoding="utf-8")
        self.assertIn("from './cielo.js'", escena)
        self.assertTrue((CARPETA / "cielo.js").is_file())

    def test_la_luz_de_pared_sale_del_foco(self):
        """2026-12-18: una SpotLight de three.js nace en (0, 1, 0); con solo la x puesta, la luz salía un metro más
        arriba que el foco. Se fijan las tres coordenadas."""
        escena = (CARPETA / "escena.js").read_text(encoding="utf-8")
        for nombre in re.findall(r"const (\w+) = new THREE\.(?:SpotLight|DirectionalLight)", escena):
            self.assertRegex(escena, rf"\b{nombre}\.position\.set\(")

    def test_la_lluvia_no_tapa_los_clics(self):
        """2026-12-18: con tormenta no se podía tocar ningún aparato. Lo que cae va en la escena de la habitación y
        no puede frenar el rayo del clic (el resto del cielo está en su propia escena)."""
        cielo = (CARPETA / "cielo.js").read_text(encoding="utf-8")
        en_la_habitacion = set(re.findall(r"scene\.add\((\w+)\)", cielo))
        self.assertEqual(en_la_habitacion, {"lluvia", "nieve"})
        self.assertIn("lluvia.raycast = nieve.raycast = () => {};", cielo)
