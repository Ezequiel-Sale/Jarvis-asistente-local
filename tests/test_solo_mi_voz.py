"""«Solo mi voz»: huella del hablante y filtro de órdenes.

No abre el micrófono ni carga el modelo real: la red se reemplaza por una función que
devuelve un vector según el «hablante» simulado.
"""

import queue
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

import jarvis_hablante as h
from jarvis_app import JarvisApp


def _wav(carpeta: Path, nombre: str, muestras: np.ndarray) -> str:
    ruta = carpeta / nombre
    with wave.open(str(ruta), "wb") as archivo:
        archivo.setnchannels(1)
        archivo.setsampwidth(2)
        archivo.setframerate(h.FRECUENCIA)
        archivo.writeframes(np.clip(muestras, -32768, 32767).astype(np.int16).tobytes())
    return str(ruta)


def _voz(segundos: float, frecuencia: float = 220.0) -> np.ndarray:
    t = np.arange(int(segundos * h.FRECUENCIA)) / h.FRECUENCIA
    return 6000 * np.sin(2 * np.pi * frecuencia * t)


class FeatureTests(unittest.TestCase):
    def test_fbank_shape_and_mean_removed(self) -> None:
        bandas = h.bandas_mel(_voz(1.0))
        self.assertEqual(bandas.shape, (1 + (16000 - 400) // 160, 80))
        self.assertTrue(np.allclose(bandas.mean(axis=0), 0, atol=1e-3))
        self.assertEqual(h.bandas_mel(np.zeros(100)).shape, (0, 80))

    def test_mel_bank_is_ordered_and_covers_20hz_to_8khz(self) -> None:
        banco = h._BANCO
        self.assertEqual(banco.shape, (80, 257))
        picos = [int(np.argmax(fila)) for fila in banco]
        self.assertEqual(picos, sorted(picos))  # cada banda, más aguda que la anterior
        self.assertEqual(float(banco[:, 0].sum()), 0.0)  # 0 Hz queda fuera (empieza en 20 Hz)
        self.assertTrue(np.all(banco.max(axis=1) > 0.3))  # ninguna banda vacía (las graves son angostas)
        self.assertEqual(float(banco[:, 256].sum()), 0.0)  # el último bin no se usa (como Kaldi)

    def test_silence_is_removed(self) -> None:
        senal = np.concatenate([np.zeros(16000), _voz(1.0), np.zeros(16000)])
        voz, segundos = h.solo_voz(senal)
        self.assertAlmostEqual(segundos, 1.0, delta=0.05)
        self.assertEqual(h.solo_voz(np.zeros(32000))[1], 0.0)

    def test_quiet_microphone_still_counts_the_voice(self) -> None:
        """2026-12-04: voz de ~150 y ruido de ~20 (G533): con el umbral fijo de 300 daba 0 s."""
        rng = np.random.default_rng(1)
        ruido = rng.normal(0, 20, 32000)
        voz = rng.normal(0, 150, 16000)
        senal = np.concatenate([ruido[:16000], voz, ruido[16000:]])
        self.assertAlmostEqual(h.solo_voz(senal)[1], 1.0, delta=0.1)
        self.assertEqual(h.solo_voz(senal, umbral=300.0)[1], 0.0)

    def test_similarity_threshold_and_average(self) -> None:
        a, b = np.array([1.0, 0, 0]), np.array([0, 1.0, 0])
        self.assertAlmostEqual(h.similitud(a, a * 5), 1.0)
        self.assertAlmostEqual(h.similitud(a, b), 0.0)
        self.assertAlmostEqual(float(np.linalg.norm(h.promedio([a, b]))), 1.0)
        self.assertEqual(h.umbral_para("alta", 3.0), h.EXIGENCIAS["alta"])
        self.assertAlmostEqual(h.umbral_para("alta", 1.0), h.EXIGENCIAS["alta"] - h.DESCUENTO_CORTA)
        self.assertEqual(h.umbral_para("rara", 3.0), h.EXIGENCIAS["media"])


def _bandas_marcadas(voz: np.ndarray) -> np.ndarray:
    """En lugar de las bandas reales: los cruces por cero (un tono grave cruza pocas veces)."""
    cruces = float(np.mean(np.abs(np.diff(np.sign(voz))) > 0))
    return np.full((10, 80), cruces, dtype=np.float32)


class _Red:
    """Sustituye al modelo: voz grave = «yo», aguda = «otra persona»."""

    def run(self, _salidas, entradas):
        grave = float(entradas["feats"][0, 0, 0]) < 0.1
        return [np.array([[1.0, 0.1, 0.0] if grave else [0.0, 0.1, 1.0]])]


class VerifierTests(unittest.TestCase):
    def setUp(self) -> None:
        self.carpeta = Path(tempfile.mkdtemp())
        self.ver = h.Verificador(self.carpeta)
        self.ver._sesion = _Red()
        parche = patch.object(h, "bandas_mel", _bandas_marcadas)
        parche.start()
        self.addCleanup(parche.stop)

    def test_without_print_everything_passes(self) -> None:
        ruta = _wav(self.carpeta, "a.wav", _voz(2.0))
        self.assertEqual(self.ver.verificar(ruta, "alta"), h.Resultado(True, None, 0.0))

    def test_save_load_verify_and_delete(self) -> None:
        mia = self.ver.huella_de(_voz(2.0, 200))[0]
        coherencia = self.ver.guardar_huella([mia, mia])
        self.assertAlmostEqual(coherencia, 1.0, places=3)
        nuevo = h.Verificador(self.carpeta)  # se lee del archivo
        nuevo._sesion = _Red()
        self.assertTrue(nuevo.registrada())
        propia = nuevo.verificar(_wav(self.carpeta, "yo.wav", _voz(2.0, 200)), "media")
        ajena = nuevo.verificar(_wav(self.carpeta, "otro.wav", _voz(2.0, 5000)), "media")
        self.assertTrue(propia.aceptada)
        self.assertFalse(ajena.aceptada)
        self.assertLess(ajena.similitud, propia.similitud)
        # Muy poca voz para decidir: se descarta (2026-11-16: ruidos de 0,4 s de un ventilador o un
        # directo pasaban y Whisper los volvía órdenes), salvo en las confirmaciones («sí» seco).
        corta = _wav(self.carpeta, "eh.wav", _voz(0.2, 5000))
        self.assertEqual(nuevo.verificar(corta, "alta"), h.Resultado(False, None, 0.18))
        self.assertTrue(nuevo.verificar(corta, "alta", corta_pasa=True).aceptada)
        # 0,4 s ya alcanza para verificar: antes (mínimo 0,5) se dejaba pasar sin mirar.
        self.assertFalse(nuevo.verificar(_wav(self.carpeta, "ruido.wav", _voz(0.4, 5000)), "media").aceptada)
        nuevo.borrar_huella()
        self.assertFalse(nuevo.registrada())
        self.assertFalse((self.carpeta / h.ARCHIVO_HUELLA).exists())

    def test_finds_your_voice_inside_a_long_clip_with_other_voices(self) -> None:
        """2026-11-16: con la tele de fondo, trozos de 16–20 s; tu orden quedaba adentro y se descartaba."""
        mia = self.ver.huella_de(_voz(2.0, 200))[0]
        self.ver.guardar_huella([mia])
        clip = np.concatenate([_voz(5.0, 5000), _voz(2.0, 200), _voz(4.0, 5000)])
        tramo = self.ver.buscar_tramo(clip, "media")
        self.assertIsNotNone(tramo)
        inicio, fin, parecido = (tramo[0] / h.FRECUENCIA, tramo[1] / h.FRECUENCIA, tramo[2])
        self.assertLessEqual(inicio, 5.0)
        self.assertGreaterEqual(fin, 7.0)
        self.assertLess(fin - inicio, 5.0)  # solo tu tramo (con margen), no los 11 s
        self.assertIsNone(self.ver.buscar_tramo(_voz(8.0, 5000), "media"))  # sin tu voz: nada

    def test_accepted_clip_keeps_your_voice_from_first_to_last_window(self) -> None:
        """2026-12-13: una orden larga ya aceptada se cortaba en la primera pausa (3 s de 10)."""
        mia = self.ver.huella_de(_voz(2.0, 200))[0]
        self.ver.guardar_huella([mia])
        # Tu voz, una pausa con otro sonido en el medio y tu voz de nuevo; después, un video.
        clip = np.concatenate([_voz(3.0, 200), _voz(1.5, 5000), _voz(3.0, 200), _voz(4.0, 5000)])
        continuo = self.ver.buscar_tramo(clip, "media")
        entero = self.ver.buscar_tramo(clip, "media", de_punta_a_punta=True)
        self.assertLess(continuo[1] - continuo[0], 4.5 * h.FRECUENCIA)  # el de antes: solo un pedazo
        self.assertLessEqual(entero[0], 0.5 * h.FRECUENCIA)
        self.assertGreaterEqual(entero[1], 7.5 * h.FRECUENCIA)  # las dos partes de tu frase
        self.assertLess(entero[1], 10.0 * h.FRECUENCIA)  # sin el video del final

    def test_damaged_print_means_not_registered(self) -> None:
        (self.carpeta / h.ARCHIVO_HUELLA).write_text("{roto", encoding="utf-8")
        self.assertFalse(h.Verificador(self.carpeta).registrada())

    def test_missing_model_is_reported(self) -> None:
        sin = h.Verificador(self.carpeta)
        self.assertFalse(sin.modelo_disponible())
        with self.assertRaises(FileNotFoundError):
            sin.huella_de(_voz(2.0))


def _host(**estado) -> Mock:
    host = Mock()
    host._speaker_clip = lambda ruta: JarvisApp._speaker_clip(host, ruta)
    host.events = queue.Queue()
    host._speaker_filter = True
    host._speaker_strictness = "media"
    for clave, valor in estado.items():
        setattr(host, clave, valor)
    return host


class LearnedPrintTests(unittest.TestCase):
    """2026-12-22: la huella aprende de tus frases, sin pisar la registrada ni correrse hacia otra voz."""

    TUYA = np.array([1.0, 0, 0, 0])
    CORTA = np.array([0.6, 0.8, 0, 0])  # así suenan tus órdenes cortas: parecido 0,6 con la registrada
    OTRA = np.array([0.3, 0, 0.954, 0])

    def setUp(self) -> None:
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.v = h.Verificador(Path(carpeta.name))
        self.v.guardar_huella([self.TUYA] * 4)

    def test_short_orders_look_more_like_you_after_learning(self) -> None:
        dudosa = np.array([0.3, 0.954, 0, 0])
        antes = self.v.parecido(dudosa)
        for _ in range(h.APRENDIDAS_MINIMO - 1):
            self.assertTrue(self.v.aprender(np.array([0.75, 0.66, 0, 0]), 0.8))
        self.assertEqual(self.v.parecido(dudosa), antes)  # con pocas frases todavía no se usa
        self.v.aprender(np.array([0.75, 0.66, 0, 0]), 0.8)
        self.assertLess(antes, h.EXIGENCIAS["media"])
        self.assertGreater(self.v.parecido(dudosa), h.EXIGENCIAS["alta"])
        self.assertAlmostEqual(self.v.parecido(self.TUYA), 1.0)
        self.assertLess(self.v.parecido(self.OTRA), h.EXIGENCIAS["media"])
        otro = h.Verificador(self.v.carpeta)  # reiniciar Jarvis no lo pierde
        self.assertAlmostEqual(otro.parecido(dudosa), self.v.parecido(dudosa), places=4)
        self.v.guardar_huella([self.TUYA] * 4)  # volver a registrarse empieza de cero
        self.assertEqual(self.v.parecido(dudosa), antes)
        self.assertEqual(h.Verificador(self.v.carpeta).parecido(dudosa), antes)

    def test_never_learns_from_others_noise_or_long_chunks(self) -> None:
        for huella, segundos in ((self.OTRA, 1.0), (self.TUYA, 0.3), (self.TUYA, 12.0)):
            self.assertFalse(self.v.aprender(huella, segundos))
        # Aunque la aprendida ya se le parezca, manda la registrada: no se corre de a poco hacia otra voz.
        for _ in range(60):
            self.v.aprender(np.array([0.75, 0.66, 0, 0]), 1.0)
        corrida = np.array([0.4, 0.917, 0, 0])
        self.assertGreater(self.v.parecido(corrida), 0.9)
        self.assertFalse(self.v.aprender(corrida, 1.0))

    def test_a_learned_print_far_from_yours_is_not_used(self) -> None:
        for _ in range(60):
            self.v.aprender(self.CORTA, 1.0)  # todas iguales: 0,6 de la registrada, demasiado lejos
        self.assertAlmostEqual(self.v.parecido(np.array([0.0, 1.0, 0, 0])), 0.0)


class AppFilterTests(unittest.TestCase):
    def test_filter_off_never_checks(self) -> None:
        host = _host(_speaker_filter=False)
        self.assertFalse(JarvisApp._speaker_rejected(host, "a.wav"))
        host.speaker_verifier.verificar.assert_not_called()

    def test_rejects_other_voices_and_fails_open(self) -> None:
        host = _host()
        host.speaker_verifier.verificar.return_value = h.Resultado(False, 0.1, 2.0)
        self.assertTrue(JarvisApp._speaker_rejected(host, "a.wav"))
        host.speaker_verifier.verificar.return_value = h.Resultado(True, 0.7, 2.0)
        self.assertFalse(JarvisApp._speaker_rejected(host, "a.wav"))
        host.speaker_verifier.verificar.side_effect = RuntimeError("roto")
        self.assertFalse(JarvisApp._speaker_rejected(host, "a.wav"))  # ante un error, no bloquea

    @patch("audio_capture.limpiar_audio")
    @patch("jarvis_core.procesar_stt")
    def test_continuous_rejected_voice_is_not_transcribed_and_releases(self, stt: Mock, limpiar: Mock) -> None:
        """Regresión: un ``return`` dentro del ``try`` se saltaba ``continuous_result`` y la
        escucha continua quedaba «transcribiendo» para siempre."""
        host = _host()
        host._speaker_rejected = lambda _ruta, **_k: True
        host._voice_unsure = lambda: False  # claramente otra voz (la tele)
        JarvisApp._continuous_worker(host, "otro.wav", False)
        stt.assert_not_called()
        limpiar.assert_called_once_with("otro.wav")
        self.assertEqual(host.events.get_nowait(), ("continuous_result", None))

    def test_unsure_band(self) -> None:
        """2026-11-17: tus frases rechazadas en silencio quedaban en 0,19–0,32; la tele, ≤ 0,17."""
        host = _host()
        for resultado, dudosa in ((h.Resultado(False, 0.28, 0.5), True), (h.Resultado(False, 0.19, 0.3), True),
                                  (h.Resultado(False, 0.12, 0.6), False), (h.Resultado(True, 0.5, 1.0), False),
                                  (h.Resultado(False, None, 0.1), False), (None, False)):
            with self.subTest(resultado=resultado):
                host._last_speaker_check = resultado
                self.assertIs(JarvisApp._voice_unsure(host), dudosa)

    @patch("jarvis_core.procesar_stt", return_value="¿Qué consume más memoria?")
    def test_unsure_voice_with_a_known_order_is_accepted(self, _stt: Mock) -> None:
        host = _host(_last_speaker_check=h.Resultado(False, 0.28, 0.5))
        host._known_command = lambda texto: JarvisApp._known_command(host, texto)
        host._is_known_order = lambda _t: False
        decision = JarvisApp._unsure_voice_decision(host, "f.wav", False)
        self.assertEqual(decision[0], "orden")
        self.assertTrue(host.events.empty())  # sin aviso: se hace

    @patch("jarvis_core.procesar_stt", return_value="contame algo de historia")
    def test_unsure_voice_with_a_chat_is_dropped_with_a_warning(self, _stt: Mock) -> None:
        host = _host(_last_speaker_check=h.Resultado(False, 0.30, 0.6))
        host._known_command = lambda texto: JarvisApp._known_command(host, texto)
        host._is_known_order = lambda _t: False
        self.assertIsNone(JarvisApp._unsure_voice_decision(host, "f.wav", False))
        self.assertEqual(host.events.get_nowait(), ("speaker_unsure",))
        host._last_speaker_check = h.Resultado(False, 0.22, 0.6)  # la tele (2026-12-22): se descarta sin avisar
        self.assertIsNone(JarvisApp._unsure_voice_decision(host, "f.wav", False))
        self.assertTrue(host.events.empty())

    @patch("audio_capture.limpiar_audio")
    def test_worker_gives_the_unsure_voice_a_second_chance(self, _limpiar: Mock) -> None:
        host = _host()
        host._speaker_rejected = lambda _ruta, **_k: True
        host._voice_unsure = lambda: True
        host._unsure_voice_decision = Mock(return_value=("orden", "qué consume más memoria"))
        JarvisApp._continuous_worker(host, "f.wav", False)
        host._unsure_voice_decision.assert_called_once_with("f.wav", False)
        self.assertEqual(host.events.get_nowait(), ("continuous_result", ("orden", "qué consume más memoria")))

    @patch("audio_capture.limpiar_audio")
    def test_no_hint_for_whisper_with_little_voice(self, _limpiar: Mock) -> None:
        """2026-11-16: 0,4 s de ruido → «Maximiza agranda minimiza» (copiado de la pista)."""
        host = _host()
        host._speaker_rejected = lambda _ruta, **_k: False
        for segundos, con_pista in ((0.4, False), (1.5, True)):
            with self.subTest(segundos=segundos), \
                    patch("jarvis_hablante.leer_wav", return_value=np.zeros(10)), \
                    patch("jarvis_hablante.solo_voz", return_value=(np.zeros(10), segundos)), \
                    patch("jarvis_core.procesar_stt", return_value="pausa") as stt:
                JarvisApp._continuous_worker(host, "f.wav", False)
                self.assertEqual(stt.call_args.kwargs, {"pista": con_pista})

    @patch("audio_capture.limpiar_audio")
    @patch("jarvis_core.procesar_stt", return_value="Sí")
    def test_confirmations_accept_short_sounds(self, _stt: Mock, _limpiar: Mock) -> None:
        host = _host()
        host._approval_decision = Mock(return_value=True)
        JarvisApp._free_approval_worker(host, "si.wav", "plan", object())
        host._speaker_rejected.assert_called_once_with("si.wav", corta_pasa=True)

    @patch("audio_capture.limpiar_audio")
    def test_doubtful_voice_still_confirms_a_clear_yes_or_no(self, _limpiar: Mock) -> None:
        """2026-12-04: había que repetir los «sí» (0,4 s de voz, parecido 0,16–0,21)."""
        from types import SimpleNamespace

        for parecido, dicho, decision, esperado in ((0.20, "Sí", True, True), (0.20, "hola qué tal", None, None),
                                                     (0.10, "Sí", True, None)):
            with self.subTest(parecido=parecido, dicho=dicho), patch("jarvis_core.procesar_stt", return_value=dicho):
                host = _host()
                host._speaker_rejected = Mock(return_value=True)
                host._last_speaker_check = SimpleNamespace(aceptada=False, similitud=parecido, segundos_voz=0.4)
                host._voice_unsure = lambda h=host: JarvisApp._voice_unsure(h)
                host._approval_decision = Mock(return_value=decision)
                JarvisApp._free_approval_worker(host, "si.wav", "plan", "r")
                self.assertEqual(host.events.get_nowait()[1], esperado)

    @patch("audio_capture.limpiar_audio")
    def test_long_clip_transcribes_only_your_segment(self, limpiar: Mock) -> None:
        carpeta = Path(tempfile.mkdtemp())
        ruta = _wav(carpeta, "largo.wav", np.concatenate([_voz(5.0, 5000), _voz(2.0, 200), _voz(4.0, 5000)]))
        host = _host(TRAMO_DESDE=JarvisApp.TRAMO_DESDE)
        host._speaker_rejected = lambda _ruta, **_k: True  # el trozo entero no pasa
        host.speaker_verifier.buscar_tramo.return_value = (5 * 16000, 7 * 16000, 0.62)
        transcriptos = []

        def stt(ruta_audio, **_k):
            transcriptos.append(ruta_audio)
            return "arregla el escalado"

        with patch("jarvis_core.procesar_stt", side_effect=stt):
            JarvisApp._continuous_worker(host, ruta, False)
        self.assertEqual(len(transcriptos), 1)
        self.assertNotEqual(transcriptos[0], ruta)  # se transcribió el recorte, no el trozo
        evento = host.events.get_nowait()
        self.assertEqual((evento[0], evento[1][0], evento[1][1].lower()),
                         ("continuous_result", "orden", "arregla el escalado"))
        limpiados = {c.args[0] for c in limpiar.call_args_list}
        self.assertEqual(limpiados, {ruta, transcriptos[0]})  # se borran los dos

    @patch("audio_capture.limpiar_audio")
    def test_long_accepted_clip_with_a_video_keeps_only_your_part(self, _limpiar: Mock) -> None:
        """2026-12-05: un trozo de 25 s con un video de fondo que pasaba entero se transcribía entero."""
        import jarvis_hablante

        carpeta = Path(tempfile.mkdtemp())
        ruta = _wav(carpeta, "largo.wav", np.concatenate([_voz(3.0, 5000), _voz(9.0, 5000)]))
        host = _host(TRAMO_DESDE=JarvisApp.TRAMO_DESDE)
        host._speaker_rejected = lambda _ruta, **_k: False  # el trozo entero pasa
        host._last_speaker_check = jarvis_hablante.Resultado(True, 0.5, 12.0)
        host.speaker_verifier.buscar_tramo.return_value = (0, 3 * 16000, 0.6)  # tu voz, al principio
        host._continuous_cut = True
        transcriptos = []
        with patch("jarvis_core.procesar_stt", side_effect=lambda r, **_k: transcriptos.append(r) or "abrí brave"):
            JarvisApp._continuous_worker(host, ruta, False)
        self.assertNotEqual(transcriptos[0], ruta)  # solo tu parte
        self.assertFalse(host._continuous_cut)  # al final ya no eras vos: lo siguiente no se une sin filtro

    @patch("audio_capture.limpiar_audio")
    def test_long_clip_with_your_voice_until_the_end_still_continues(self, _limpiar: Mock) -> None:
        import jarvis_hablante

        carpeta = Path(tempfile.mkdtemp())
        ruta = _wav(carpeta, "largo.wav", _voz(12.0, 5000))
        host = _host(TRAMO_DESDE=JarvisApp.TRAMO_DESDE)
        host._speaker_rejected = lambda _ruta, **_k: False
        host._last_speaker_check = jarvis_hablante.Resultado(True, 0.5, 12.0)
        host.speaker_verifier.buscar_tramo.return_value = (0, 12 * 16000, 0.6)
        host._continuous_cut = True
        with patch("jarvis_core.procesar_stt", return_value="abrí brave"):
            JarvisApp._continuous_worker(host, ruta, False)
        self.assertTrue(host._continuous_cut)

    @patch("audio_capture.limpiar_audio")
    def test_wakeword_command_from_other_voice(self, limpiar: Mock) -> None:
        host = _host()
        host._speaker_rejected = lambda _ruta, **_k: True
        JarvisApp._wakeword_voice_worker(host, "o.wav", 0.0, "c", False, "plan", None)
        host._voice_worker.assert_not_called()
        limpiar.assert_called_once_with("o.wav")
        self.assertEqual(host.events.get_nowait(), ("speaker_rejected", False))
        host._speaker_rejected = lambda _ruta, **_k: False
        JarvisApp._wakeword_voice_worker(host, "yo.wav", 0.0, "c", False, "plan", None)
        host._voice_worker.assert_called_once_with("yo.wav", 0.0, "c", False, "plan", None)

    @patch("audio_capture.limpiar_audio")
    @patch("jarvis_core.procesar_stt")
    def test_other_voice_cannot_confirm(self, stt: Mock, _limpiar: Mock) -> None:
        host = _host()
        host._speaker_rejected = lambda _ruta, **_k: True
        host._voice_unsure = lambda: False  # claramente otra voz (no la franja dudosa)
        reply = object()
        JarvisApp._free_approval_worker(host, "si.wav", "power", reply)
        stt.assert_not_called()
        self.assertEqual(host.events.get_nowait(), ("free_approval_result", None, "", reply))

    def test_rejected_messages(self) -> None:
        host = _host(busy=True)
        JarvisApp._on_speaker_rejected(host, False)
        host._set_idle.assert_called_once()
        self.assertEqual(host._set_status.call_args.args[0], "NO RECONOCÍ TU VOZ")
        host = _host()
        JarvisApp._on_speaker_rejected(host, True)  # en una confirmación: sigue esperando
        self.assertEqual(host.events.get_nowait(), ("plan_voice_unrecognized",))

    @patch("threading.Thread")
    def test_which_recordings_are_filtered(self, thread: Mock) -> None:
        """Regresión 2026-11-16: el filtro había quedado en F9 y no en «Hey Jarvis»."""
        def host_libre():
            return _host(busy=False, _closing=False, recorder=None, _pending_plan_reply=None,
                         _pending_approval_kind=None, _interrupt_deadline=0.0)

        host = host_libre()
        JarvisApp._on_wakeword_command(host, "hey.wav")
        self.assertIs(thread.call_args.kwargs["target"], host._wakeword_voice_worker)
        host = host_libre()
        JarvisApp._on_wakeword_command(host, "celular.wav", verificar_voz=False)
        self.assertIs(thread.call_args.kwargs["target"], host._voice_worker)
        host = host_libre()
        host.recorder = Mock()
        host.recorder.detener.return_value = "f9.wav"
        host._recording_for_plan_approval = False
        JarvisApp._stop_recording(host)
        self.assertIs(thread.call_args.kwargs["target"], host._voice_worker)  # F9 no se filtra

    def test_not_listening_while_enrolling(self) -> None:
        host = _host(_closing=False, recorder=None, _enrolling=True)
        self.assertFalse(JarvisApp._can_listen_for_wakeword(host))


class SettingsTests(unittest.TestCase):
    def _host(self, registrada: bool, activo: bool = False) -> Mock:
        host = _host(_speaker_filter=activo, _PREFERENCIA_SOLO_MI_VOZ="solo_mi_voz",
                     _PREFERENCIA_EXIGENCIA="exigencia_voz")
        host.speaker_verifier.registrada.return_value = registrada
        host.speaker_verifier.modelo_disponible.return_value = True
        host._set_speaker_filter = lambda activo: JarvisApp._set_speaker_filter(host, activo)
        return host

    def test_first_activation_opens_enrollment(self) -> None:
        host = self._host(registrada=False)
        JarvisApp._toggle_speaker_filter(host)
        host._open_voice_enrollment.assert_called_once_with(activar_al_terminar=True)
        self.assertFalse(host._speaker_filter)

    def test_toggle_saves_preference(self) -> None:
        host = self._host(registrada=True)
        with patch("jarvis_core.guardar_preferencia") as guardar:
            JarvisApp._toggle_speaker_filter(host)
            self.assertTrue(host._speaker_filter)
            guardar.assert_called_with("solo_mi_voz", "1")
            JarvisApp._toggle_speaker_filter(host)
            self.assertFalse(host._speaker_filter)
            guardar.assert_called_with("solo_mi_voz", "0")

    def test_missing_model(self) -> None:
        host = self._host(registrada=True)
        host.speaker_verifier.modelo_disponible.return_value = False
        JarvisApp._toggle_speaker_filter(host)
        self.assertFalse(host._speaker_filter)
        self.assertIn("speaker-onnx", host._add_message.call_args.args[1])

    def test_strictness_cycles(self) -> None:
        host = self._host(registrada=True)
        with patch("jarvis_core.guardar_preferencia") as guardar:
            vistos = []
            for _ in range(3):
                JarvisApp._cycle_speaker_strictness(host)
                vistos.append(host._speaker_strictness)
        self.assertEqual(vistos, ["alta", "baja", "media"])
        guardar.assert_called_with("exigencia_voz", "media")

    def test_buttons(self) -> None:
        host = self._host(registrada=True, activo=True)
        JarvisApp._refresh_speaker_buttons(host)
        self.assertEqual(host.speaker_button.configure.call_args.kwargs["text"], "SOLO MI VOZ: SÍ")
        self.assertIn("VOLVER A REGISTRAR", host.speaker_enroll_button.configure.call_args.kwargs["text"])
        self.assertEqual(host.speaker_strictness_button.configure.call_args.kwargs["text"], "EXIGENCIA: MEDIA")


@unittest.skipUnless(h.Verificador().modelo_disponible(), "sin el modelo speaker-onnx (no está en GitHub)")
class RealModelTests(unittest.TestCase):
    def test_real_model_gives_a_256_vector(self) -> None:
        huella, segundos = h.Verificador().huella_de(_voz(2.0) + np.random.default_rng(0).normal(0, 300, 32000))
        self.assertEqual(huella.shape, (256,))
        self.assertGreater(segundos, 1.5)


if __name__ == "__main__":
    unittest.main()


class MantenerPantallasTests(unittest.TestCase):
    """2026-11-23: «¿Mantener esta configuración de pantallas?» pedía decir «sí» tres veces."""

    @patch("audio_capture.limpiar_audio")
    @patch("jarvis_core.procesar_stt", return_value="Sí")
    def test_display_keep_does_not_check_the_voice(self, _stt: Mock, _limpiar: Mock) -> None:
        host = Mock()
        host._speaker_rejected = Mock(return_value=True)  # un «sí» de 0,3 s no se parece a la huella
        host._approval_decision = Mock(return_value=True)
        reply = object()
        JarvisApp._free_approval_worker(host, "si.wav", "display", reply)
        host._speaker_rejected.assert_not_called()
        host.events.put.assert_called_once_with(("free_approval_result", True, "Sí", reply))

    @patch("audio_capture.limpiar_audio")
    def test_plans_still_check_the_voice(self, _limpiar: Mock) -> None:
        host = Mock()
        host._speaker_rejected = Mock(return_value=True)
        reply = object()
        JarvisApp._free_approval_worker(host, "si.wav", "plan", reply)
        host.events.put.assert_called_once_with(("free_approval_result", None, "", reply))
