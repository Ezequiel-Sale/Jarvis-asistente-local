"""NEXUS (2026-12-06): contenedores de Docker e historial del equipo. Sin Docker real ni la base de Jarvis."""

import json
import queue
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import jarvis_docker as D
import jarvis_metricas as M

SALIDA = "\n".join(json.dumps(x) for x in (
    {"Names": "vortex-postgres", "Image": "postgres:16", "State": "exited", "HealthStatus": "none",
     "Status": "Exited (0) 3 days ago"},
    {"Names": "jarvis-frigate", "Image": "frigate", "State": "running", "HealthStatus": "healthy", "Status": "Up 1 hour"},
    {"Names": "jarvis-stt", "Image": "speaches", "State": "running", "HealthStatus": "unhealthy", "Status": "Up 2 hours"},
))


class DockerTests(unittest.TestCase):
    def setUp(self):
        self.lista = D.leer_lista(SALIDA)

    def test_lista_y_resumen(self):
        self.assertEqual([c.nombre for c in self.lista], ["jarvis-frigate", "jarvis-stt", "vortex-postgres"])
        self.assertEqual(self.lista[0].titulo, "Cámaras (Frigate)")
        self.assertEqual(self.lista[1].estado_texto, "andando (con problemas)")
        texto = D.resumen(self.lista)
        self.assertIn("Andando: Cámaras (Frigate) y Voz a texto (Whisper).", texto)
        self.assertIn("vortex-postgres (detenido)", texto)
        self.assertIn("Con problemas: Voz a texto (Whisper).", texto)

    def test_resolver_por_alias_y_nombre(self):
        self.assertEqual(D.resolver("Frigate", self.lista).nombre, "jarvis-frigate")
        self.assertEqual(D.resolver("la voz a texto", self.lista).nombre, "jarvis-stt")
        self.assertEqual(D.resolver("postgres", self.lista).nombre, "vortex-postgres")
        with self.assertRaises(LookupError):
            D.resolver("redis", self.lista)

    def test_frases(self):
        self.assertEqual(D.detectar("reiniciá Frigate"), ("docker_control", {"action": "restart", "container": "jarvis-frigate"}))
        self.assertEqual(D.detectar("¿qué contenedores están andando?"), ("docker_control", {"action": "list"}))
        self.assertEqual(D.detectar("detené grafana")[1], {"action": "stop", "container": "jarvis-graf"})
        self.assertEqual(D.detectar("iniciá el contenedor jarvis-prom")[1], {"action": "start", "container": "jarvis-prom"})
        for otra in ("prendé la luz de la cámara", "apagá la tele", "reiniciá Claude", "pará la música"):
            self.assertIsNone(D.detectar(otra), otra)

    def test_accion_valida_y_no_repite(self):
        llamadas = []

        def docker(*argumentos, timeout=60):
            llamadas.append(argumentos)
            if argumentos[0] == "ps":
                return subprocess.CompletedProcess(argumentos, 0, SALIDA, "")
            return subprocess.CompletedProcess(argumentos, 0, "", "")

        with patch.object(D, "_docker", side_effect=docker):
            self.assertEqual(D.accion("frigate", "restart"), "Reinicié Cámaras (Frigate).")
            self.assertEqual(D.accion("frigate", "start"), "Cámaras (Frigate) ya está andando.")
            self.assertEqual(D.accion("postgres", "start"), "Inicié vortex-postgres.")
            with self.assertRaises(ValueError):
                D.accion("frigate", "rm")
        self.assertIn(("restart", "-t", "20", "jarvis-frigate"), llamadas)
        self.assertIn(("start", "vortex-postgres"), llamadas)

    def test_docker_cerrado(self):
        with patch.object(D, "_docker", return_value=subprocess.CompletedProcess([], 1, "",
                                                                                 "error during connect: pipe")):
            with self.assertRaises(RuntimeError) as error:
                D.listar()
        self.assertEqual(str(error.exception), "Docker Desktop no está abierto.")


def _c(nombre, estado="running", salud="", detalle="Up 1 hour"):
    return D.Contenedor(nombre, "img", estado, salud, detalle)


class AvisosDockerTests(unittest.TestCase):
    """Avisos de Docker (2026-12-06): un contenedor que se cae solo avisa; lo que hace Jarvis, no."""

    def setUp(self):
        D._intencionales.clear()
        self.addCleanup(D._intencionales.clear)
        self.reloj = [1000.0]
        self.eventos = queue.Queue()
        self.fotos = []
        self.v = D.VigilanteDocker(self.eventos, listar_=lambda: self.fotos.pop(0), reloj=lambda: self.reloj[0])

    def _revisar(self, *contenedores):
        self.fotos.append(list(contenedores))
        self.v.revisar()
        avisos = []
        while not self.eventos.empty():
            avisos.append(self.eventos.get_nowait())
        return avisos

    def test_frigate_que_se_cae_avisa_una_vez_y_avisa_al_volver(self):
        self.assertEqual(self._revisar(_c("jarvis-frigate")), [])  # la primera foto no avisa
        avisos = self._revisar(_c("jarvis-frigate", "exited", detalle="Exited (137) 1 minute ago"))
        self.assertEqual(len(avisos), 1)
        self.assertEqual(avisos[0][0], "service_alert")
        self.assertIn("Cámaras (Frigate) se detuvo de golpe", avisos[0][1])
        self.assertIn("reiniciá Frigate", avisos[0][1])
        self.assertEqual(self._revisar(_c("jarvis-frigate", "exited", detalle="Exited (137) 2 minutes ago")), [])
        self.assertEqual(self._revisar(_c("jarvis-frigate")),
                         [("service_recovered", "Cámaras (Frigate) volvió a andar.")])

    def test_lo_que_detiene_jarvis_no_es_una_caida(self):
        self._revisar(_c("jarvis-graf"))
        D.marcar_intencional("jarvis-graf", reloj=lambda: self.reloj[0])
        self.assertEqual(self._revisar(_c("jarvis-graf", "exited", detalle="Exited (0) 5 seconds ago")), [])

    def test_uno_ajeno_que_termina_bien_no_avisa_y_con_error_si(self):
        self._revisar(_c("vortex-postgres"), _c("otro"))
        avisos = self._revisar(_c("vortex-postgres", "exited", detalle="Exited (0) 1 second ago"),
                               _c("otro", "exited", detalle="Exited (1) 1 second ago"))
        self.assertEqual(len(avisos), 1)
        self.assertIn("otro se detuvo solo (código 1)", avisos[0][1])

    def test_detenido_o_en_pausa_no_esta_enfermo(self):
        """Docker conserva la última salud: avisaba en cada arranque por uno apagado hacía dos días."""
        for estado in ("exited", "paused"):
            c = _c("ticketing-postgres-1", estado, salud="unhealthy", detalle="Exited (0) 2 days ago")
            self.assertEqual(c.salud, "")
            self._revisar(c)
            self.assertEqual(self._revisar(c), [])

    def test_no_saludable_y_reinicios_necesitan_dos_revisiones(self):
        self._revisar(_c("jarvis-frigate"), _c("x"))
        self.assertEqual(self._revisar(_c("jarvis-frigate", salud="unhealthy"), _c("x", "restarting")), [])
        avisos = self._revisar(_c("jarvis-frigate", salud="unhealthy"), _c("x", "restarting"))
        self.assertEqual(len(avisos), 2)
        self.assertIn("no saludable", avisos[0][1])
        self.assertIn("reiniciando una y otra vez", avisos[1][1])

    def test_la_voz_y_la_pausa_del_juego_no_avisan(self):
        self._revisar(_c("jarvis-stt"), _c("jarvis-frigate"))
        self.assertEqual(self._revisar(_c("jarvis-stt", "exited", detalle="Exited (1) now"),
                                       _c("jarvis-frigate", "paused")), [])

    def test_docker_cerrado_no_avisa(self):
        self._revisar(_c("jarvis-frigate"))
        self.v._listar = Mock(side_effect=RuntimeError("Docker Desktop no está abierto."))
        self.v.revisar()
        self.assertTrue(self.eventos.empty())

    def test_accion_marca_intencional(self):
        with patch.object(D, "listar", return_value=[_c("jarvis-graf")]),                 patch.object(D, "_docker", return_value=subprocess.CompletedProcess([], 0, "", "")):
            D.accion("grafana", "stop")
        self.assertTrue(D.fue_intencional("jarvis-graf"))


class HistorialTests(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.ahora = [1_000_000.0]
        self.h = M.Historial(Path(carpeta.name) / "metricas.db", reloj=lambda: self.ahora[0])

    def test_agrupa_por_tramo_con_la_maxima_temperatura(self):
        for minuto in range(60):
            self.h.guardar({"cpu_carga": 10.0 + minuto % 2 * 10, "cpu": 50.0 + minuto}, self.ahora[0] - 3600 + minuto * 60)
        puntos = self.h.consultar("1h", puntos=6)
        self.assertEqual(len(puntos), 6)
        self.assertAlmostEqual(puntos[0]["cpu_carga"], 15.0)
        self.assertEqual(puntos[0]["cpu"], 59.0)  # la máxima del tramo, no el promedio
        self.assertIsNone(puntos[0]["gpu"])

    def test_recorta_lo_viejo(self):
        self.h.guardar({"ram": 50.0}, self.ahora[0] - (M.DIAS + 1) * 86400)
        self.h.guardar({"ram": 60.0}, self.ahora[0] - 60)
        self.assertEqual(self.h.recortar(), 1)
        self.assertEqual(len(self.h.consultar("30d")), 1)

    def test_registrador_promedia_el_ultimo_minuto(self):
        lectura = SimpleNamespace(cpu_carga=20.0, gpu_carga=40.0, cpu=60.0, gpu=55.0, gpu_punto_caliente=70.0,
                                  gpu_mem_usada=4000, gpu_mem_total=16000)
        vigilante = SimpleNamespace(historial=[(100.0, lectura, 50.0), (150.0, lectura, 52.0), (10.0, lectura, 99.0)])
        registrador = M.Registrador(self.h, vigilante, monotono=lambda: 155.0)
        self.assertTrue(registrador.registrar())
        punto = self.h.consultar("1h")[-1]
        self.assertEqual((punto["cpu_carga"], punto["ram"], punto["gpu_caliente"]), (20.0, 51.0, 70.0))
        self.assertEqual(M.para_celular([punto])[0]["cpuLoad"], 20.0)

    def test_sin_lecturas_no_guarda(self):
        registrador = M.Registrador(self.h, SimpleNamespace(historial=[]), monotono=lambda: 0.0)
        self.assertFalse(registrador.registrar())


class CelularTests(unittest.TestCase):
    def setUp(self):
        import jarvis_mobile as m
        from test_movil import _pedir, _vincular

        self.acciones = []

        def actuar(nombre, accion):
            self.acciones.append((nombre, accion))
            if nombre == "redis":
                raise LookupError("No encontré el contenedor «redis».")
            return f"Reinicié {nombre}."

        guardado = {}
        self.servidor = m.ServidorMovil(queue.Queue(), m.Vinculacion(guardado.get, guardado.__setitem__),
                                        docker=(lambda: [{"name": "jarvis-frigate"}], actuar),
                                        historial=lambda rango: [{"t": 1.0, "cpuLoad": 5.0, "rango": rango}])
        token = _vincular(self.servidor)
        self.pedir = lambda metodo, ruta, cuerpo=None: _pedir(self.servidor, metodo, ruta, cuerpo, token)

    def test_docker(self):
        self.assertEqual(self.pedir("GET", "/api/docker"), (200, {"containers": [{"name": "jarvis-frigate"}]}))
        estado, datos = self.pedir("POST", "/api/docker", {"name": "jarvis-frigate", "action": "restart"})
        self.assertEqual((estado, datos["text"]), (200, "Reinicié jarvis-frigate."))
        self.assertEqual(self.pedir("POST", "/api/docker", {"name": "x; rm", "action": "restart"})[0], 400)
        self.assertEqual(self.pedir("POST", "/api/docker", {"name": "jarvis-frigate", "action": "rm"})[0], 400)
        estado, datos = self.pedir("POST", "/api/docker", {"name": "redis", "action": "start"})
        self.assertEqual((estado, datos["error"]), (409, "No encontré el contenedor «redis»."))

    def test_historial(self):
        estado, datos = self.pedir("GET", "/api/history?range=7d")
        self.assertEqual((estado, datos["points"][0]["rango"]), (200, "7d"))
        self.assertEqual(self.pedir("GET", "/api/history?range=siempre")[0], 400)


class HerramientaTests(unittest.TestCase):
    def test_lista_y_accion(self):
        from jarvis_app import JarvisApp

        host = Mock()
        with patch.object(D, "listar", return_value=D.leer_lista(SALIDA)):
            self.assertIn("Andando:", JarvisApp._tool_docker_control(host, "list"))
        with patch.object(D, "accion", return_value="Reinicié Cámaras (Frigate).") as accion:
            texto = JarvisApp._tool_docker_control(host, "restart", "frigate")
        accion.assert_called_once_with("frigate", "restart")
        self.assertIn("30 segundos", texto)
        with self.assertRaises(ValueError):
            JarvisApp._tool_docker_control(host, "stop")


if __name__ == "__main__":
    unittest.main()
