"""Frases reales que fueron a la IA (2026-11-24/25) y ahora son órdenes directas."""
import unittest

import jarvis_commands
import jarvis_pestanas
import jarvis_tv


class OrdenesDeLaIADirectasTests(unittest.TestCase):
    def test_vea_la_pestana(self):
        for frase in ("Vea la pestaña de Twitch", "Vean la pestaña de Twitch"):
            with self.subTest(frase=frase):
                self.assertEqual(jarvis_pestanas.detectar(frase),
                                 ("browser_tab", {"action": "go", "title": "twitch"}))

    def test_hdmi_sin_verbo(self):
        self.assertEqual(jarvis_tv.detectar("HDMI 3 en la tele"), ("tv_control", {"action": "hdmi3"}))
        self.assertEqual(jarvis_tv.detectar("pon la tele en HDMI 2"), ("tv_control", {"action": "hdmi2"}))

    def test_maximice_breve(self):
        self.assertEqual(jarvis_commands.detectar_accion_ventana("maximice breve"), "brave_maximize")
        self.assertIsNone(jarvis_commands.detectar_comando_ventanas("maximice breve"))

    def test_ajarvis_abre(self):
        self.assertEqual(jarvis_commands.detectar_comando_juego("Ajarvis abre el navegador"), "navegador")
        self.assertEqual(jarvis_commands.detectar_comando_juego("A Jarvis, abre el navegador"), "navegador")

    # 2026-11-26/27
    def test_cable_de_red(self):
        import jarvis_red

        for frase, estado in (("Desactiva el cable Internet", "off"), ("Desactive el cable Ethernet", "off"),
                              ("Activa el cable Internet", "on"), ("habilita la placa de red", "on")):
            with self.subTest(frase=frase):
                self.assertEqual(jarvis_red.detectar(frase), ("network_adapter", {"name": "Ethernet", "state": estado}))
        self.assertIsNone(jarvis_red.detectar("desactiva el wifi"))  # eso es de jarvis_ajustes
        self.assertIsNone(jarvis_red.detectar("desactiva el monitor 3"))

    def test_cable_sin_placa_llamada_ethernet(self):
        import jarvis_red
        from jarvis_red import Interfaz

        placas = [Interfaz("Wi-Fi", True, True), Interfaz("Ethernet 2", True, True)]
        self.assertIs(jarvis_red._buscar_placa("Ethernet", placas), placas[1])
        self.assertIs(jarvis_red._buscar_placa("Wi-Fi", placas), placas[0])
        self.assertIsNone(jarvis_red._buscar_placa("otra", placas))

    def test_monitores(self):
        self.assertEqual(jarvis_commands.detectar_comando_monitores("Extiendo el monitor 3"),
                         ("configure_display", {"action": "extend", "monitor": 3}))
        self.assertEqual(jarvis_commands.detectar_comando_monitores("Monitor 1 como principal"),
                         ("configure_display", {"action": "set_primary", "monitor": 1}))

    def test_ventanas_en_infinitivo(self):
        self.assertEqual(jarvis_commands.detectar_comando_ventanas("Traer WhatsApp al frente"),
                         ("window_control", {"app": "whatsapp", "action": "window_focus"}))
        self.assertEqual(jarvis_commands.detectar_comando_monitores("Mover WhatsApp a la izquierda del monitor 2"),
                         ("arrange_windows", {"windows": [{"app": "whatsapp", "position": "left"}], "monitor": 2}))

    # 2026-11-28/30
    def test_recargar_pantalla_y_navegador(self):
        for frase in ("Recarga la pantalla", "Recargue el navegador", "Recarga el navegador", "Recargue la página"):
            with self.subTest(frase=frase):
                self.assertEqual(jarvis_commands.detectar_comando_ventanas(frase),
                                 ("browser_history", {"action": "reload"}))
        for frase in ("actualiza el navegador", "recarga el modelo", "recarga la pantalla del celular"):
            with self.subTest(frase=frase):
                self.assertIsNone(jarvis_commands.detectar_comando_ventanas(frase))

    def test_cable_en_primera_persona(self):
        import jarvis_red

        for frase, estado in (("Desconecto el cable Ethernet", "off"), ("Desactivo el cable Internet", "off"),
                              ("Apago la placa de red", "off"), ("Conecto el cable Ethernet", "on"),
                              ("Activo el cable Internet", "on")):
            with self.subTest(frase=frase):
                self.assertEqual(jarvis_red.detectar(frase), ("network_adapter", {"name": "Ethernet", "state": estado}))

    # 2026-12-02
    def test_pagina_atras_en_monitor(self):
        for frase, args in (("Vuelven a página atrás en el monitor 1", {"action": "back", "monitor": 1}),
                            ("vuelve a la página anterior en el monitor dos", {"action": "back", "monitor": 2}),
                            ("recarga la página del monitor 3", {"action": "reload", "monitor": 3}),
                            ("vuelve a la página anterior", {"action": "back"})):
            with self.subTest(frase=frase):
                self.assertEqual(jarvis_commands.detectar_comando_ventanas(frase), ("browser_history", args))

    def test_servicios_activos(self):
        import jarvis_sistema_avanzado

        for frase in ("que servicios tengo activos?", "qué servicios hay corriendo en mi pc",
                      "cuales servicios estan activos"):
            with self.subTest(frase=frase):
                self.assertEqual(jarvis_sistema_avanzado.detectar(frase), ("service_status", {"only_running": True}))

    def test_navegar_historial_en_monitor(self):
        from types import SimpleNamespace
        from unittest import mock

        import jarvis_windows

        v1 = SimpleNamespace(hwnd=1, programa="brave")
        v2 = SimpleNamespace(hwnd=2, programa="brave")
        user32 = mock.Mock()
        user32.GetForegroundWindow.return_value = 1
        user32.MonitorFromWindow.side_effect = lambda h, _f: {1: 10, 2: 20}[h]
        enviados = []
        with mock.patch.object(jarvis_windows, "_user32", return_value=user32), \
                mock.patch.object(jarvis_windows, "listar_ventanas", return_value=[v1, v2]), \
                mock.patch.object(jarvis_windows, "_monitor_destino", return_value=20), \
                mock.patch.object(jarvis_windows, "enfocar") as enfocar, \
                mock.patch("jarvis_vision.listar_monitores", return_value=[]), \
                mock.patch("jarvis_vision.elegir_monitor", return_value=object()):
            jarvis_windows.navegar_historial("back", monitor=2, enviar=enviados.append, esperar=0)
        enfocar.assert_called_once_with(2, user32)
        self.assertEqual(len(enviados), 1)

    # 2026-12-09/10
    def test_hdmi_mal_oido(self):
        for frase in ("Pon HDMI 2 en el tel", "Con HDMI 2 en la tele"):
            with self.subTest(frase=frase):
                self.assertEqual(jarvis_tv.detectar(frase), ("tv_control", {"action": "hdmi2"}))

    def test_ajuste_el_volumen(self):
        self.assertEqual(jarvis_commands.detectar_comando_volumen("Ajuste el volumen al 15 por ciento"), 15)

    def test_minimista_y_se_activa_los_gestos(self):
        limpiar = jarvis_commands.limpiar_transcripcion_voz
        self.assertEqual(jarvis_commands.detectar_comando_ventanas(limpiar("El minimista WhatsApp")),
                         ("window_control", {"app": "whatsapp", "action": "window_minimize"}))
        self.assertEqual(jarvis_commands.detectar_comando_gestos(limpiar("Se activa los gestos")), "on")
        self.assertEqual(jarvis_commands.detectar_comando_gestos(limpiar("Se desactiva los gestos")), "off")

    def test_reanisia_claude(self):
        import jarvis_reiniciar_claude

        self.assertEqual(jarvis_reiniciar_claude.detectar("Reanisia Claude"), ("restart_claude", {}))


    # 2026-12-13
    def test_extienden_monitor(self):
        self.assertEqual(jarvis_commands.detectar_comando_monitores("Extienden monitor 2"),
                         ("configure_display", {"action": "extend", "monitor": 2}))

    def test_pantalla_completo_y_con_pausa_en_monitor(self):
        self.assertEqual(jarvis_commands.detectar_comando_multimedia("Un pantalla completo del monitor 3"),
                         ("video_fullscreen", {"enabled": True, "monitor": 3}))
        self.assertEqual(jarvis_commands.detectar_comando_multimedia("Con pausa en el monitor 1"),
                         ("media_control", {"action": "pause", "monitor": 1}))

    def test_botones_de_la_idm(self):
        import jarvis_idm

        self.assertEqual(jarvis_idm.detectar("Cierra los botones de la IDM"), ("close_idm_buttons", {}))

    def test_desactivate_cable(self):
        import jarvis_red

        self.assertEqual(jarvis_red.detectar("Desactivate cable Ethernet"),
                         ("network_adapter", {"name": "Ethernet", "state": "off"}))
        self.assertEqual(jarvis_red.detectar("Activate cable Ethernet"),
                         ("network_adapter", {"name": "Ethernet", "state": "on"}))

    def test_que_climase(self):
        from plugins import clima

        self.assertEqual(clima.detectar_comando("Que climase?"), ("get_weather", {}))

    # 2026-12-15/17
    def test_trae_al_frente_a_la_app(self):
        self.assertEqual(jarvis_commands.detectar_comando_ventanas("Trae al frente a Claude Code"),
                         ("window_control", {"app": "claude code", "action": "window_focus"}))
        self.assertEqual(jarvis_commands.detectar_comando_ventanas("Pon al frente WhatsApp"),
                         ("window_control", {"app": "whatsapp", "action": "window_focus"}))

    def test_exquiende_monitor(self):
        self.assertEqual(jarvis_commands.detectar_comando_monitores("Exquiende el monitor 3"),
                         ("configure_display", {"action": "extend", "monitor": 3}))

    def test_bon_hdmi(self):
        self.assertEqual(jarvis_tv.detectar("Bon HDMI 2 en la tele"), ("tv_control", {"action": "hdmi2"}))
        # 2026-12-18: «dos en la tele» → «12 en…»; la IA puso HDMI 1 y hubo que repetir.
        for frase in ("Bond HDMI 2 en la tele", "Bon HDMI 12 en la tele", "Bon HDMI 12 en Atelier"):
            with self.subTest(frase=frase):
                self.assertEqual(jarvis_tv.detectar(frase), ("tv_control", {"action": "hdmi2"}))
        self.assertEqual(jarvis_tv.detectar("Bon HDMI 1 en la tele"), ("tv_control", {"action": "hdmi1"}))
        self.assertIsNone(jarvis_tv.detectar("Bon HDMI 12"))  # ¿1 o 2? que decida la IA

    def test_luz_a_sol(self):
        from unittest.mock import patch

        import jarvis_focos

        with patch.object(jarvis_focos, "cargar", return_value=[object()]):
            self.assertEqual(jarvis_focos.detectar("Luz a sol"), ("lights_control", {"action": "color", "color": "azul"}))
            self.assertEqual(jarvis_focos.detectar("Luz azul"), ("lights_control", {"action": "color", "color": "azul"}))

    def test_clima_a_c(self):
        from plugins import clima

        for frase in ("Clima A C", "Clima hace", "Que climase?"):
            with self.subTest(frase=frase):
                self.assertEqual(clima.detectar_comando(frase), ("get_weather", {}))

    # 2026-12-18
    def test_color_antes_de_la_luz(self):
        from unittest.mock import patch

        import jarvis_focos

        focos = [jarvis_focos.Foco("Cuarto", "a", "", "k", 3.5, "techo"), jarvis_focos.Foco("PC", "b", "", "k", 3.5, "pc")]
        with patch.object(jarvis_focos, "cargar", return_value=focos):
            self.assertEqual(jarvis_focos.detectar("Coloca un color azul en la luz de la PC"),
                             ("lights_control", {"action": "color", "light": "la pc", "color": "azul"}))
            self.assertEqual(jarvis_focos.detectar("Poné rojo en todas las luces"),
                             ("lights_control", {"action": "color", "light": "todas", "color": "rojo"}))
            self.assertEqual(jarvis_focos.detectar("Coloca la luz de la PC en verde"),
                             ("lights_control", {"action": "color", "light": "la pc", "color": "verde"}))
            self.assertIsNone(jarvis_focos.detectar("Coloca un color azul en la luz de la cámara"))

    def test_cable_y_luego_otra_orden(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        import jarvis_routines
        from jarvis_app import JarvisApp

        app = JarvisApp.__new__(JarvisApp)
        texto = jarvis_commands.limpiar_transcripcion_voz("Desactiva el cable Ethernet y luego hable el navegador")
        with patch.object(jarvis_routines, "buscar_rutina_por_frase",
                          side_effect=lambda t: SimpleNamespace(steps=()) if t == "abre el navegador" else None):
            self.assertEqual(app._split_orders(texto), ["Desactiva el cable Ethernet", "abre el navegador"])


if __name__ == "__main__":
    unittest.main()
