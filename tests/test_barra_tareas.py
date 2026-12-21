"""Barra de tareas mal dibujada: se reconoce por lo que hay adentro y se arregla sola (sin tocar Windows)."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import jarvis_app_monitores
import jarvis_barra_tareas as b
import jarvis_displays as d

MONITORES = [
    b.MonitorBarra(1, (0, 0, 2560, 1440), 100, 100),
    b.MonitorBarra(2, (-1920, 0, 0, 1080), 100, 100),
    b.MonitorBarra(3, (-1264, -2160, 2576, 0), 300, 300),
]
UNO = b.Barra((0, 1392, 2560, 1440), (0, 1392, 2560, 1440), (57, 1392, 675, 1432))
DOS = b.Barra((-1920, 1032, 0, 1080), (-1920, 1032, 0, 1080), (-1872, 1032, 0, 1080))
TELE = b.Barra((-1264, -144, 2576, 0), (-1264, -144, 2576, 0), (-1099, -144, 761, 0))
# Medidas reales del 2026-12-20, con la barra rota: la ventana bien y el contenido al 100 %, levantado.
TELE_ROTA = b.Barra((-1264, -144, 2576, 0), (-1264, -96, 2576, -48), (-1099, 0, 761, 144))


def revision(*barras, monitores=MONITORES, ciegas=False):
    return b.Revision(b.diagnosticar(list(barras), monitores), ciegas, monitores)


BIEN, MAL = revision(UNO, TELE, DOS), revision(UNO, TELE_ROTA, DOS)


class DiagnosticoTests(unittest.TestCase):
    def test_healthy_bars(self) -> None:
        self.assertEqual(BIEN.problemas, [])

    def test_real_broken_bar(self) -> None:
        self.assertEqual([p.numero for p in MAL.problemas], [3])
        self.assertIn("48 px en una barra de 144 px", MAL.problemas[0].motivo)

    def test_without_accessibility_uses_the_classic_buttons(self) -> None:
        sin = b.Barra(TELE_ROTA.rect, None, TELE_ROTA.lista)
        self.assertEqual([p.numero for p in b.diagnosticar([UNO, sin, DOS], MONITORES)], [3])
        self.assertEqual(b.diagnosticar([b.Barra(TELE.rect, None, TELE.lista)], MONITORES), [])

    def test_floating_or_lost_bar(self) -> None:
        flotante = b.Barra((-1264, -900, 2576, -756))
        self.assertEqual([p.numero for p in b.diagnosticar([flotante], MONITORES)], [3])
        perdida = b.Barra((5000, 5000, 6000, 5040))
        self.assertEqual([p.numero for p in b.diagnosticar([perdida], MONITORES)], [None])

    def test_whole_bar_drawn_at_another_scale(self) -> None:
        chica = b.Barra((-1264, -48, 2576, 0), (-1264, -48, 2576, 0))
        self.assertEqual([p.numero for p in b.diagnosticar([UNO, chica, DOS], MONITORES)], [3])

    def test_small_bar_chosen_by_the_user_is_fine(self) -> None:
        barras = [b.Barra(r, r) for r in ((0, 1408, 2560, 1440), (-1264, -96, 2576, 0), (-1920, 1048, 0, 1080))]
        self.assertEqual(b.diagnosticar(barras, MONITORES), [])

    def test_blind(self) -> None:
        self.assertTrue(b.a_ciegas([b.Barra(TELE.rect)]))
        self.assertFalse(b.a_ciegas([]))
        self.assertFalse(b.a_ciegas([TELE]))


class VigilanteTests(unittest.TestCase):
    def crear(self, revisiones, *, bien=True, puede=True, tapado=False, ocupada=False, activo=True):
        self.arreglos, self.rendidos, self.t = [], [], 0.0
        self.estado = SimpleNamespace(bien=bien, puede=puede, tapado=tapado, ocupada=ocupada, activo=activo)
        lecturas = iter(revisiones)
        ultima = {}

        def revisar():
            ultima["r"] = next(lecturas, ultima.get("r"))
            if isinstance(ultima["r"], Exception):
                raise ultima["r"]
            return ultima["r"]

        def arreglar(numero, _motivo):
            self.arreglos.append(numero)
            return self.estado.bien

        return b.VigilanteBarras(
            arreglar, lambda: self.estado.activo, puede=lambda: self.estado.puede,
            rendirse=lambda n, _m: self.rendidos.append(n), revisar=revisar, firma=lambda: (),
            tapado=lambda _r: self.estado.tapado, ocupada=lambda: self.estado.ocupada, reloj=lambda: self.t)

    def test_broken_before_jarvis_started(self) -> None:
        """2026-12-20: la tele ya estaba extendida y rota al abrir Jarvis; pasó más de media hora así."""
        v = self.crear([MAL])
        self.assertTrue(v.revisar_una_vez())  # pide confirmar enseguida
        self.assertEqual(self.arreglos, [])
        v.revisar_una_vez()
        self.assertEqual(self.arreglos, [3])

    def test_one_bad_reading_is_not_enough(self) -> None:
        v = self.crear([MAL, BIEN, MAL, BIEN])
        for _ in range(4):
            v.revisar_una_vez()
        self.assertEqual(self.arreglos, [])

    def test_breaks_again_later(self) -> None:
        v = self.crear([MAL, MAL, BIEN, MAL, MAL])
        for _ in range(5):
            v.revisar_una_vez()
        self.assertEqual(self.arreglos, [3, 3])

    def test_waits_without_forgetting(self) -> None:
        for campo in ("tapado", "ocupada"):
            with self.subTest(campo=campo):
                v = self.crear([MAL], **{campo: True})
                for _ in range(50):
                    v.revisar_una_vez()
                    self.t += 10
                self.assertEqual(self.arreglos, [])
                setattr(self.estado, campo, False)
                v.revisar_una_vez()
                self.assertEqual(self.arreglos, [3])
        v = self.crear([MAL], puede=False)
        v.revisar_una_vez(), v.revisar_una_vez()
        self.assertEqual(self.arreglos, [])
        self.estado.puede = True
        v.revisar_una_vez()
        self.assertEqual(self.arreglos, [3])

    def test_retries_spaced_and_then_warns_once(self) -> None:
        v = self.crear([MAL], bien=False)
        for _ in range(400):
            v.revisar_una_vez()
            self.t += 10
        self.assertEqual(len(self.arreglos), len(v.PAUSAS))
        self.assertEqual(self.rendidos, [3])
        v._olvidar()  # cambió algo de los monitores: vuelve a probar
        v.revisar_una_vez(), v.revisar_una_vez()
        self.assertEqual(len(self.arreglos), len(v.PAUSAS) + 1)

    def test_tv_at_the_wrong_scale_when_it_appears(self) -> None:
        mal = [*MONITORES[:2], b.MonitorBarra(3, MONITORES[2].rect, 175, 300)]
        v = self.crear([b.Revision([], False, mal)])
        v.revisar_una_vez(), v.revisar_una_vez()
        self.assertEqual(self.arreglos, [3])

    def test_scale_chosen_by_the_user_is_respected(self) -> None:
        elegida = [*MONITORES[:2], b.MonitorBarra(3, MONITORES[2].rect, 250, 300)]
        v = self.crear([BIEN, b.Revision([], False, elegida)])
        for _ in range(5):
            v.revisar_una_vez()
        self.assertEqual(self.arreglos, [])

    def test_blind_resets_a_new_monitor(self) -> None:
        sin_tele = b.Revision([], True, MONITORES[:2])
        v = self.crear([sin_tele, b.Revision([], True, MONITORES)])
        for _ in range(4):
            v.revisar_una_vez()
        self.assertEqual(self.arreglos, [3])

    def test_errors_and_disabled(self) -> None:
        v = self.crear([OSError("x"), MAL, MAL])
        self.assertFalse(v.revisar_una_vez())
        self.estado.activo = False
        for _ in range(3):
            v.revisar_una_vez()
        self.assertEqual(self.arreglos, [])

    def test_loop_survives_and_reacts_to_changes(self) -> None:
        v = self.crear([MAL])
        firmas = iter([(1,), (1,), (2,)])
        v._firma = lambda: next(firmas, (2,))
        self.assertFalse(v.cambio_algo())
        self.assertFalse(v.cambio_algo())
        self.assertTrue(v.cambio_algo())


class ArregloTests(unittest.TestCase):
    ESCALA = d.escala_desde_relativa(-7, 0, 1)
    TV = d.Pantalla("tv", "Smart TV Pro", (1, 0), 3, True, 3, 1, gdi=2)

    def arreglar(self, sana, poner=None):
        self.puestas = []

        def anotar(_p, porcentaje, _e):
            self.puestas.append(porcentaje)
            if poner is not None:
                poner(porcentaje)

        with patch.object(d, "listar_pantallas", return_value=([self.TV], {})), \
                patch.object(d, "leer_escala", return_value=self.ESCALA), patch.object(d, "poner_escala", anotar):
            return d.arreglar_escalado(3, {}, dormir=lambda _s: None, sana=sana)

    def test_one_pass_when_it_works(self) -> None:
        respuestas = iter([False, False, True])  # tarda un instante en redibujarse
        self.arreglar(lambda _n: next(respuestas))
        self.assertEqual(self.puestas, [200, 300])

    def test_tries_other_scales(self) -> None:
        self.arreglar(lambda _n: self.puestas[-2] == 100)
        self.assertEqual(self.puestas, [200, 300, 100, 300])

    def test_says_so_when_it_cannot(self) -> None:
        with self.assertRaisesRegex(d.ErrorPantalla, "Explorador"):
            self.arreglar(lambda _n: False)
        self.assertEqual(self.puestas[-1], 300)
        self.assertEqual(len(self.puestas), 6)

    def test_never_left_halfway(self) -> None:
        fallas = iter([True, True, False])

        def poner(porcentaje):
            if porcentaje == 300 and next(fallas, False):
                raise d.ErrorPantalla("ocupado")

        self.arreglar(lambda _n: True, poner)
        self.assertEqual(self.puestas, [200, 300, 300, 300])


class AppTests(unittest.TestCase):
    def app(self):
        app = jarvis_app_monitores.MonitoresMixin()
        app._closing = False
        app.llamadas = []
        app.tool_registry = SimpleNamespace(
            execute=lambda nombre, args, **k: app.llamadas.append((nombre, args, k["origin"])))
        return app

    def test_fix_does_not_depend_on_jarvis_being_free(self) -> None:
        app = self.app()
        app.busy = True
        self.assertTrue(app._puede_arreglar_barra())
        self.assertTrue(app._arreglar_barra(3, "x"))
        self.assertEqual(app.llamadas, [("fix_display_scaling", {"monitor": 3}, "vigilante")])

    def test_waits_for_a_display_change_in_progress(self) -> None:
        app = self.app()
        app._display_asking = True
        self.assertFalse(app._puede_arreglar_barra())
        app._display_asking = False
        app._display_batch = {}
        self.assertFalse(app._puede_arreglar_barra())

    def test_failure_is_reported_to_the_watcher(self) -> None:
        app = self.app()
        app.tool_registry = SimpleNamespace(execute=lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("no")))
        self.assertFalse(app._arreglar_barra(3, "x"))


if __name__ == "__main__":
    unittest.main()
