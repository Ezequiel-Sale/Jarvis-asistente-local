"""Las luces de los ventiladores de la PC (``jarvis_ventiladores``) con una placa falsa: nunca se abre la real."""

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import jarvis_aura3d as aura3d
import jarvis_enchufes as enchufes
import jarvis_focos as focos
import jarvis_focos_juego as juego
import jarvis_focos_musica as musica
import jarvis_focos_nube as nube
import jarvis_ventiladores as ventiladores


class ChipFalso:
    """Entiende los informes del IT5702: qué color está mostrando el conector D_LED1."""

    TEXTO = b"IT5702-GIGABYTE V2.0.10.0"

    def __init__(self):
        self.roto = False
        self.abierto = True
        self.fijo = self.fijo_pendiente = None
        self.leds = bytearray(57 * 3)
        self.directo = False
        self.historia = []  # (qué se ve, primer LED)
        self.otros = set()  # órdenes que no son de luces

    def send_feature_report(self, datos):
        assert len(datos) == 64 and datos[0] == 0xCC
        if self.roto:
            return -1
        orden = datos[1]
        if orden == 0x25:
            azul, verde, rojo = datos[14:17]
            self.fijo_pendiente = (rojo, verde, azul)
        elif orden == 0x28:
            self.fijo = self.fijo_pendiente
        elif orden == 0x32:
            self.directo = bool(datos[2] & 1)
        elif orden == 0x58:
            desde, largo = int.from_bytes(datos[2:4], "little"), datos[4]
            self.leds[desde:desde + largo] = datos[5:5 + largo]
        else:
            self.otros.add(orden)
        self.historia.append(self.color(0))
        return 64

    def get_feature_report(self, _informe, _largo):
        datos = bytearray(64)
        datos[0], datos[12:12 + len(self.TEXTO)] = 0xCC, self.TEXTO
        datos[44:47] = bytes([2, 0, 1])  # como la del usuario: verde, rojo, azul
        return list(datos)

    def color(self, led):
        if not self.directo:
            return self.fijo
        verde, rojo, azul = self.leds[led * 3:led * 3 + 3]
        return rojo, verde, azul

    def close(self):
        self.abierto = False


class Base(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.carpeta = Path(carpeta.name)
        self.chips = []
        self.hay_placa = True
        self.motor = self.nuevo_motor()
        for parche in (patch.object(focos, "ruta", return_value=self.carpeta / "focos.json"),
                       patch.object(nube, "ruta", return_value=self.carpeta / "tuya_nube.json"),
                       patch.object(enchufes, "ruta", return_value=self.carpeta / "enchufes.json"),
                       patch.object(ventiladores, "ruta", return_value=self.carpeta / "ventiladores.json"),
                       patch.object(ventiladores, "presente", lambda: self.hay_placa),
                       patch.object(ventiladores, "MOTOR", self.motor),
                       patch.object(ventiladores, "REINTENTO_S", 0.05)):
            parche.start()
            self.addCleanup(parche.stop)
        self.addCleanup(self.motor.cerrar)
        self.addCleanup(musica.SINCRO.detener, False)

    def nuevo_motor(self):
        def abrir():
            if not self.hay_placa:
                raise ventiladores.PlacaNoEncontrada("no encuentro el chip de luces de la placa madre")
            self.chips.append(ChipFalso())
            return self.chips[-1]

        self.reinicios = []
        return ventiladores.Motor(ventiladores.Placa(abrir), reiniciar=lambda: self.reinicios.append(1))  # nunca el real

    @property
    def chip(self):
        return self.chips[-1]

    def con_focos(self, *otros):
        focos.guardar([focos.Foco(n, f"id{i}", f"10.0.0.{i + 5}", "clave", 3.5, l) for i, (n, l) in enumerate(otros)]
                      + [focos.Foco(ventiladores.NOMBRE, ventiladores.ID, "", "usb", 1.0, ventiladores.LUGAR)])

    def hasta(self, condicion, segundos=4):
        limite = time.monotonic() + segundos
        while not condicion():
            self.assertLess(time.monotonic(), limite)
            time.sleep(0.005)


class ControlTests(Base):
    def setUp(self):
        super().setUp()
        self.con_focos()

    def test_color_brillo_blanco_y_apagado(self):
        self.assertEqual(focos.controlar("color", "ventiladores", color="rojo"),
                         "Puse las luces de «Ventiladores PC» en rojo.")
        self.assertEqual(self.chip.color(0), (255, 0, 0))
        self.assertFalse(self.chip.directo)  # un color fijo lo mantiene el chip: Jarvis no le manda nada más
        focos.controlar("brightness", nivel=40)
        self.assertEqual(self.chip.color(0), (102, 0, 0))
        self.assertEqual(focos.comprobar({"action": "brightness", "level": 40})[0], True)
        focos.controlar("off")
        self.assertEqual(self.chip.color(0), (0, 0, 0))
        self.assertTrue(focos.comprobar({"action": "off"})[0])
        focos.controlar("on")
        self.hasta(lambda: self.chip.color(0) == (102, 0, 0))  # vuelve al color que tenía
        focos.controlar("white", temperatura=0)
        rojo, verde, azul = self.chip.color(0)
        self.assertTrue(rojo > verde > azul)
        estado = focos.estado(focos.cargar()[0])
        self.assertEqual((estado["modo"], estado["brillo"], estado["no_molestar"]), ("blanco", 100, None))
        self.assertIn("están prendidas en blanco", focos.describir_estado())
        self.assertLessEqual(self.chip.otros, {0x60, 0x31})  # nunca se le pide guardar en la placa

    def test_prender_en_un_color_no_muestra_el_de_antes(self):
        focos.controlar("color", color="azul")
        focos.controlar("off")
        del self.chip.historia[:]
        focos.controlar("color", color="rojo")
        self.assertNotIn((0, 0, 255), self.chip.historia)
        self.assertEqual(self.chip.color(0), (255, 0, 0))

    def test_escenas_que_giran_y_escenas_quietas(self):
        focos.controlar("scene", escena="arcoiris")
        self.assertTrue(self.chip.directo)
        self.assertGreater(len({self.chip.color(i) for i in range(16)}), 8)  # varios colores a la vez
        self.assertEqual(self.chip.color(3), self.chip.color(19))  # el dibujo se repite en cada vuelta
        antes = self.chip.color(0)
        self.hasta(lambda: self.chip.color(0) != antes)
        self.assertEqual(focos.estado(focos.cargar()[0])["escena"], "arcoiris")
        focos.controlar("scene", escena="respirar", color="rojo")
        self.assertEqual(len({self.chip.color(i) for i in range(57)}), 1)  # late entero
        focos.controlar("scene", escena="lectura")
        self.assertFalse(self.chip.directo)
        for nombre in focos.TODAS_LAS_ESCENAS:
            escena = ventiladores.Escena(focos.datos_escena(nombre))
            for t in (0.0, 1.3, 77.7):
                for color in escena.cuadro(t):
                    self.assertTrue(all(0 <= c <= 255 for c in color), nombre)

    def test_cada_escena_se_mueve_a_su_manera(self):
        """2026-12-27: aurora sube, Matrix baja, la galaxia chispea y la tormenta es un relámpago entero."""
        escena = lambda nombre: ventiladores.Escena(focos.datos_escena(nombre))
        self.assertTrue(set(focos.MOVIMIENTOS) <= set(focos.EFECTOS))
        for nombre in ("aurora", "matrix"):
            colores = escena(nombre).cuadro(1.0)
            self.assertEqual([colores[i] for i in range(1, 8)], [colores[16 - i] for i in range(1, 8)])  # igual a los dos lados
        aurora = escena("aurora")  # lo de abajo llega arriba un rato después
        self.assertEqual(aurora.cuadro(3.0)[8], aurora.cuadro(3.0 + 0.7 * aurora.vuelta_s)[0])
        matrix = escena("matrix")
        self.assertEqual(matrix.cuadro(3.0)[0], matrix.cuadro(3.0 + 0.7 / 1.6 * matrix.vuelta_s)[8])
        tormenta = escena("tormenta")
        self.assertEqual(len(tormenta.cuadro(0.0)), 1)
        pasos = 2000
        blancos = sum(min(tormenta.cuadro(i / pasos * tormenta.vuelta_s)[0]) > 150 for i in range(pasos)) / pasos
        self.assertTrue(0.1 < blancos < 0.25, blancos)

    def test_se_apagan_solos(self):
        focos.controlar("color", color="rojo")
        avisos = threading.Event()
        self.motor.al_cambiar = avisos.set
        self.assertEqual(focos.controlar("timer", minutos=2), "Las luces de «Ventiladores PC» se van a apagar en 2 minutos.")
        self.assertIn(focos.estado(focos.cargar()[0])["minutos_restantes"], (1, 2))
        self.motor._apagar_a = time.time() + 0.05
        self.motor.ordenar({})
        self.assertTrue(avisos.wait(3))
        self.hasta(lambda: self.chip.color(0) == (0, 0, 0))

    def test_no_molestar_no_es_para_los_ventiladores(self):
        with self.assertRaisesRegex(ValueError, "no tienen"):
            focos.controlar("do_not_disturb", "ventiladores", activado=True)

    def test_sin_la_placa_avisa_y_se_recupera_solo(self):
        focos.controlar("color", color="rojo")
        self.hay_placa = False
        self.chip.roto = True
        with self.assertLogs(level="WARNING"), self.assertRaisesRegex(RuntimeError, "Ventiladores PC.*no encuentro el chip"):
            focos.controlar("color", color="verde")
        self.hay_placa = True
        self.hasta(lambda: len(self.chips) == 2 and self.chip.color(0) == (0, 255, 0))
        self.hasta(lambda: self.motor.error is None)

    def test_un_chip_colgado_se_reinicia_y_vuelve(self):
        """2026-12-27: 8 horas sin responder; reabrir la conexión no alcanzaba."""
        focos.controlar("color", color="rojo")
        colgado = [True]
        self.motor._reiniciar = lambda: (self.reinicios.append(1), colgado.clear())
        original = ChipFalso.send_feature_report
        with patch.object(ventiladores, "REINICIAR_CHIP_S", 0.1), self.assertLogs(level="WARNING"), \
                patch.object(ChipFalso, "send_feature_report", lambda chip, d: -1 if colgado else original(chip, d)):
            with self.assertRaises(RuntimeError):
                focos.controlar("color", color="verde")
            self.hasta(lambda: self.motor.error is None)
            self.assertEqual(self.chip.color(0), (0, 255, 0))
        self.assertEqual(self.reinicios, [1])

    def test_si_reiniciarlo_no_alcanza_avisa_una_sola_vez(self):
        focos.controlar("color", color="rojo")
        avisos = []
        self.motor.al_fallar = avisos.append
        with patch.object(ventiladores, "REINICIAR_CHIP_S", 0.1), self.assertLogs(level="WARNING"), \
                patch.object(ChipFalso, "send_feature_report", lambda *_: -1):
            self.motor.ordenar({"24": "007803e803e8"}, esperar=False)
            self.hasta(lambda: avisos)
            time.sleep(0.3)
        self.assertEqual((len(avisos), self.reinicios), (1, [1]))
        self.assertIn("corriente", avisos[0])

    def test_otro_chip_no_se_toca(self):
        with patch.object(ChipFalso, "TEXTO", b"IT5702-OTRA COSA"), self.assertLogs(level="WARNING"):
            with self.assertRaisesRegex(RuntimeError, "no es el que conozco"):
                focos.controlar("color", color="rojo")
        self.assertIsNone(self.chips[0].fijo)

    def test_al_volver_de_una_suspension_se_repone(self):
        focos.controlar("color", color="rojo")
        with patch.object(ventiladores, "SUSPENSION_S", -1), self.assertLogs(level="INFO"):
            self.motor.ordenar({})
        self.assertGreater(len(self.chips), 1)
        self.assertEqual(self.chip.color(0), (255, 0, 0))


class GuardadoTests(Base):
    def test_al_arrancar_quedan_como_estaban(self):
        self.motor.restaurar()  # nunca se usaron: no se tocan
        self.assertEqual(self.chips, [])
        self.con_focos()
        focos.controlar("color", color="violeta", nivel=50)
        self.motor.cerrar()
        otro = self.nuevo_motor()
        self.addCleanup(otro.cerrar)
        otro.restaurar()
        self.hasta(lambda: len(self.chips) == 2 and self.chip.fijo)
        self.assertEqual(self.chip.color(0), self.chips[0].color(0))

    def test_al_cerrar_una_escena_queda_en_un_color(self):
        self.con_focos()
        focos.controlar("scene", escena="fuego")
        self.motor.cerrar()
        self.assertFalse(self.chip.directo)
        self.assertFalse(self.chip.abierto)
        self.assertEqual(json.loads((self.carpeta / "ventiladores.json").read_text(encoding="utf-8"))["dps"]["21"], "scene")

    def test_un_archivo_roto_no_molesta(self):
        for texto in ("{", '{"dps": {"24": "zz"}}', "[]"):
            (self.carpeta / "ventiladores.json").write_text(texto, encoding="utf-8")
            motor = self.nuevo_motor()
            with self.assertLogs(level="WARNING"):
                self.assertEqual(motor.dps()["21"], "colour")


class NombresTests(Base):
    """El usuario tiene un foco «PC» y un enchufe «Ventilador»: no se mezclan con los ventiladores."""

    def setUp(self):
        super().setUp()
        self.con_focos(("Cuarto", "Cama"), ("PC", "pc"))

    def _ids(self, nombre):
        return [f.nombre for f in focos.elegir(nombre, focos.cargar())]

    def test_elegir(self):
        for nombre in ("pc", "la luz de la pc", "PC"):
            self.assertEqual(self._ids(nombre), ["PC"], nombre)
        for nombre in ("ventiladores", "Ventiladores PC", "los ventiladores de la pc", "ventiladores del gabinete", "torre",
                       ventiladores.ID):
            self.assertEqual(self._ids(nombre), ["Ventiladores PC"], nombre)
        self.assertEqual(self._ids("cuarto y ventiladores"), ["Cuarto", "Ventiladores PC"])
        self.assertEqual(self._ids("ventiladores y pc"), ["PC", "Ventiladores PC"])
        self.assertEqual(self._ids("todas"), ["Cuarto", "PC", "Ventiladores PC"])

    def test_frases(self):
        for frase, accion, extra in (
                ("prendé los ventiladores", "on", {}), ("apagá los ventiladores de la PC", "off", {}),
                ("apagá las luces de los ventiladores", "off", {}), ("poné los ventiladores en rojo", "color", {"color": "rojo"}),
                ("ventiladores pc en azul", "color", {"color": "azul"}), ("poné color verde en los ventiladores", "color", {"color": "verde"}),
                ("poné los ventiladores al 30%", "brightness", {"level": 30}), ("los ventiladores en modo fuego", "scene", {"scene": "fuego"}),
                ("poné los ventiladores en arcoíris", "scene", {"scene": "arcoiris"}),
                ("apagá los ventiladores en 30 minutos", "timer", {"minutes": 30}),
                ("sincronizá los ventiladores con la música", "music", {"enabled": True})):
            herramienta, argumentos = focos.detectar(frase)
            self.assertEqual(herramienta, "lights_control", frase)
            self.assertEqual({k: v for k, v in argumentos.items() if k != "light"}, {"action": accion, **extra}, frase)
            self.assertEqual(self._ids(argumentos["light"]), ["Ventiladores PC"], frase)
        self.assertEqual(focos.detectar("apagá la luz de la pc"), ("lights_control", {"light": "la pc", "action": "off"}))
        self.assertEqual(focos.detectar("¿están prendidos los ventiladores?")[0], "lights_status")
        for frase in ("apagá el ventilador", "¿a qué velocidad giran los ventiladores?", "subí la velocidad de los ventiladores",
                      "limpiá los ventiladores"):
            self.assertIsNone(focos.detectar(frase), frase)

    def test_sin_las_luces_de_la_placa_ventiladores_no_es_nada(self):
        focos.quitar(ventiladores.ID)
        self.assertIsNone(focos.detectar("apagá los ventiladores"))

    def test_se_suman_una_sola_vez(self):
        focos.quitar(ventiladores.ID)
        self.assertEqual(nube.buscar_nuevos(), "Agregué «Ventiladores PC».")
        self.assertEqual([f.nombre for f in focos.cargar()], ["Cuarto", "PC", "Ventiladores PC"])
        with self.assertRaises(nube.NubeNoConfigurada):
            nube.buscar_nuevos()
        focos.quitar(ventiladores.ID)
        self.hay_placa = False
        self.assertIsNone(focos.sumar_placa())

    def test_en_la_habitacion_son_una_torre_y_no_un_foco_del_techo(self):
        lista = [{"id": f.id, "nombre": f.nombre, "lugar": f.lugar} for f in focos.cargar()]
        for orden in (lista, lista[::-1]):
            aparatos, _ = aura3d.plan_de_aparatos(aura3d.habitacion(), orden, [], {})
            por_nombre = {a["nombre"]: a for a in aparatos}
            self.assertEqual((por_nombre["Ventiladores PC"]["tipo"], por_nombre["Ventiladores PC"]["plantilla"]), ("torre", "torre-pc"))
            self.assertEqual({por_nombre[n]["tipo"] for n in ("Cuarto", "PC")}, {"foco"})


class MusicaYJuegoTests(Base):
    def setUp(self):
        super().setUp()
        self.con_focos()
        focos.controlar("color", color="violeta")
        self.violeta = self.chip.color(0)

    @staticmethod
    def _capturar(detener):
        import numpy as np

        frecuencia, n = 48_000, 960
        yield frecuencia.to_bytes(4, "big") + (1).to_bytes(2, "big")
        i = 0
        while not detener.is_set():
            t = (np.arange(n) + i * n) / frecuencia
            yield (np.sin(2 * np.pi * 60 * t) * 20_000).astype("<i2").tobytes()
            i += 1
            time.sleep(0.02)

    def test_la_musica_es_un_ecualizador_y_despues_vuelve(self):
        with patch("jarvis_audio_movil.capturar", self._capturar):
            self.assertEqual(focos.controlar("music", "ventiladores", activado=True),
                             "Las luces de «Ventiladores PC» siguen la música (estilo ritmo).")
            self.hasta(lambda: self.chip.directo and max(self.chip.color(8)) > 200)  # los graves, en un punto…
            self.assertLess(max(self.chip.color(0)), 40)  # … y los agudos, que no suenan, en el opuesto
            self.assertEqual(self.chip.color(3), self.chip.color(13))  # igual por los dos lados
            self.assertEqual(self.motor.dps()["24"], focos.hsv_a_hex(273, 1000, 1000))  # lo de antes sigue guardado
            focos.controlar("music", activado=False)
        self.hasta(lambda: not self.chip.directo and self.chip.color(0) == self.violeta)

    def test_una_orden_a_mano_corta_la_musica_sin_mostrar_lo_de_antes(self):
        with patch("jarvis_audio_movil.capturar", self._capturar):
            focos.controlar("music", activado=True)
            self.hasta(lambda: self.chip.directo)
            del self.chip.historia[:]
            focos.controlar("color", color="rojo")
        self.assertFalse(musica.SINCRO.activa)
        self.assertEqual(self.chip.color(0), (255, 0, 0))
        self.assertNotIn(self.violeta, self.chip.historia[2:])

    def test_reparto_del_juego(self):
        techo, pc = focos.Foco("Cuarto", "a", "", ""), focos.Foco("PC", "b", "", "")
        placa = focos.cargar()[0]
        # 2026-12-26: la vida pasó del techo a los ventiladores; el techo queda como estaba.
        self.assertEqual(juego.repartir([techo, pc, placa]), {"b": "golpe", ventiladores.ID: "vida"})
        self.assertEqual(juego.repartir([placa, techo]), {ventiladores.ID: "vida"})
        self.assertEqual(juego.repartir([placa]), {ventiladores.ID: "vida"})

    def test_la_vida_del_juego_en_los_ventiladores(self):
        """2026-12-26 (pedido del usuario): verde, amarillo y rojo según la vida; apagados al morir; en verde al reaparecer."""
        placa = focos.cargar()[0]
        guion = juego.GuionJuego(juego.PERFILES[0], juego.repartir([placa, focos.Foco("Cuarto", "a", "", "")]))
        vida = [1.0]

        def correr(sincro, detener, emisores):
            self.assertEqual(list(emisores), [ventiladores.ID])
            while not detener.is_set():
                ahora = time.monotonic()
                guion.marcador.vida, guion.marcador.muerto = vida[0], vida[0] == 0
                guion.pintar(sincro, emisores, 0.0, ahora)
                detener.wait(0.03)

        with patch.object(guion, "correr", correr):
            musica.SINCRO.iniciar_guion([placa], guion)
            for valor, es in ((1.0, lambda c: c[1] > 200 and c[0] < 10), (0.5, lambda c: c[0] > 200 and 130 < c[1] < 190),
                              (0.1, lambda c: c[0] > 200 and c[1] < 10), (0.0, lambda c: c == (0, 0, 0)),
                              (1.0, lambda c: c[1] > 200 and c[0] < 10)):
                vida[0] = valor
                self.hasta(lambda: self.chip.directo and es(self.chip.color(0)))
            musica.SINCRO.detener()
        self.hasta(lambda: self.chip.color(0) == self.violeta)

    def test_un_pulso_rojo_por_golpe_y_vuelve_al_verde(self):
        placa = focos.cargar()[0]
        guion = juego.GuionJuego(juego.PERFILES[0], juego.repartir([placa]))
        listo, golpe = threading.Event(), threading.Event()

        def correr(sincro, detener, emisores):
            while not detener.is_set():
                ahora = time.monotonic()
                guion.marcador.anotar(1.0, ahora, False)
                fuerza = 0.5 if golpe.is_set() else 0.0
                golpe.clear()
                guion.pintar(sincro, emisores, fuerza, ahora)
                listo.set()
                detener.wait(0.03)

        with patch.object(guion, "correr", correr):
            musica.SINCRO.iniciar_guion([placa], guion)
            self.assertTrue(listo.wait(3))
            es_verde = lambda c: c[1] > 60 and c[0] < 10
            self.hasta(lambda: self.chip.directo and es_verde(self.chip.color(0)))
            time.sleep(0.2)
            del self.chip.historia[:]
            golpe.set()
            self.hasta(lambda: any(c[0] > 150 and c[1] < 10 for c in self.chip.historia))
            self.hasta(lambda: es_verde(self.chip.color(0)))
            rojos = [c[0] > 60 and c[1] < 10 for c in self.chip.historia]
            self.assertEqual(sum(b and not a for a, b in zip([False, *rojos], rojos)), 1)  # un solo pulso
            musica.SINCRO.detener()
        self.hasta(lambda: self.chip.color(0) == self.violeta)

    def test_a_oscuras_y_de_vuelta_en_el_color_pedido(self):
        aparato = ventiladores.Dispositivo()
        aparato.status()
        aparato.set_socketPersistent(True)
        aparato.set_value("28", musica.valor_control(120, 1000, 400, 1), nowait=True)
        self.hasta(lambda: self.chip.color(0) == (0, 102, 0))
        aparato.set_multiple_values({"20": False})
        self.assertEqual(self.chip.color(0), (0, 0, 0))
        self.assertFalse(aparato.status()["dps"]["20"])
        aparato.set_multiple_values({"20": True, "21": "colour", "24": focos.hsv_a_hex(0, 1000, 1000)})
        self.assertEqual(self.chip.color(0), (255, 0, 0))
        aparato.close()
        self.hasta(lambda: self.chip.color(0) == self.violeta)


if __name__ == "__main__":
    unittest.main()
