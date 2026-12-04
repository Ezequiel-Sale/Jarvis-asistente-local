import struct
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import jarvis_cam_controles
from jarvis_cam_controles import CameraSirenSession, SirenGenerator, WhiteLightController
from jarvis_cam_video import AudioState, TalkCoordinator, TalkState
import jarvis_cam_ptz
from jarvis_cam_ptz import PtzPresetClient
from jarvis_cam_dvrip import PACKET_SAMPLES


class FakeConnection:
    def __init__(self):
        self.frames = []
        self.closed = False

    def settimeout(self, _value):
        pass

    def sendall(self, frame):
        self.frames.append(frame)

    def close(self):
        self.closed = True


class FakeClient:
    def __init__(self, config):
        self.config = config

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def get_config(self, _name):
        return dict(self.config)

    def set_config(self, _name, value):
        self.config.clear()
        self.config.update(value)


class FakeSession:
    def __init__(self):
        self.start_calls = 0
        self.stop_calls = 0

    def start(self):
        self.start_calls += 1

    def stop(self):
        self.stop_calls += 1


class ImmediateThread(threading.Thread):
    def start(self):
        self.run()


class SirenTests(unittest.TestCase):
    def test_generator_makes_full_loud_packets(self):
        generator = SirenGenerator()
        samples = generator.next_samples()
        self.assertEqual(len(samples), PACKET_SAMPLES)
        self.assertGreater(abs(int(samples.max())), 20000)
        self.assertEqual(len(generator.next_packet()), PACKET_SAMPLES)

    def test_session_sends_audio_then_stops_talk_channel(self):
        connection = FakeConnection()
        statuses = []
        session = CameraSirenSession("10.0.0.5", "u", "p", statuses.append, seconds=0.08)
        with mock.patch.object(jarvis_cam_controles.socket, "create_connection", return_value=connection), \
             mock.patch.object(session, "_login"), mock.patch.object(session, "_claim_talk_channel"):
            session._run()
        commands = [struct.unpack_from("<H", frame, 14)[0] for frame in connection.frames]
        self.assertEqual(commands[0], 1430)
        self.assertEqual(commands.count(1432), 2)
        self.assertEqual(commands[-1], 1430)
        self.assertTrue(connection.closed)
        self.assertEqual(statuses, ["Conectando sirena…", "Transmitiendo sirena…", "Sirena detenida."])

    def test_coordinator_uses_siren_session_and_releases_owner(self):
        coordinator = TalkCoordinator()
        siren = FakeSession()
        tile = SimpleNamespace(
            audio=AudioState(listening=True),
            talk=TalkState(),
            audio_player=SimpleNamespace(stop=lambda: None),
            talk_session=FakeSession(),
        )
        coordinator.toggle(tile, [tile], siren)
        self.assertEqual((siren.start_calls, tile.talk_session.start_calls), (1, 0))
        coordinator.set_status(tile, "Transmitiendo sirena…")
        self.assertTrue(tile.talk.active)
        coordinator.toggle(tile, [tile], siren)
        self.assertEqual(siren.stop_calls, 1)
        coordinator.set_status(tile, "Sirena detenida.")
        self.assertIsNone(coordinator.owner)
        self.assertIsNone(coordinator.session)


class WhiteLightTests(unittest.TestCase):
    def test_toggle_turns_on_and_restores_previous_mode(self):
        config = {"WorkMode": "Timing", "Brightness": 50}
        light = WhiteLightController({"ip": "1.2.3.4", "user": "u", "pass": "p", "label": "Cam"})
        with mock.patch.object(jarvis_cam_controles, "DvripClient", lambda *_args: FakeClient(config)), \
             mock.patch.object(jarvis_cam_controles.threading, "Thread", ImmediateThread):
            light.toggle()
            self.assertTrue(light.on)
            self.assertEqual(config, {"WorkMode": "KeepOpen", "Brightness": 50})
            light.toggle()
        self.assertFalse(light.on)
        self.assertEqual(config["WorkMode"], "Timing")


class PresetTests(unittest.TestCase):
    """Posiciones por SOAP a mano (sin onvif-zeep, como la app del celular)."""

    XML = (
        '<tptz:GetPresetsResponse><tptz:Preset token="0"><tt:Name>Port&amp;n</tt:Name></tptz:Preset>'
        '<tptz:Preset token="1"></tptz:Preset><tptz:Preset token="100"><tt:Name>100</tt:Name></tptz:Preset>'
        "</tptz:GetPresetsResponse>"
    )

    def _cliente(self):
        sesion = jarvis_cam_ptz.SesionPtz("http://cam/ptz", "perfil", "u", "p", "text")
        return PtzPresetClient({"ip": "10.0.0.5"}), sesion

    def test_lists_named_presets_and_hides_reserved_one(self):
        client, sesion = self._cliente()
        with mock.patch.object(jarvis_cam_ptz, "conectar", return_value=sesion),                 mock.patch.object(jarvis_cam_ptz, "pedir", return_value=self.XML):
            self.assertEqual(client.list(), [("0", "Port&n"), ("1", "Posición 1")])

    def test_goto_and_remove_use_profile_and_token(self):
        client, sesion = self._cliente()
        with mock.patch.object(jarvis_cam_ptz, "conectar", return_value=sesion),                 mock.patch.object(jarvis_cam_ptz, "pedir", return_value="<ok/>") as pedir:
            client.goto("3")
            client.remove("3")
        acciones = [c.args[1].rsplit("/", 1)[1] for c in pedir.call_args_list]
        self.assertEqual(acciones, ["GotoPreset", "RemovePreset"])
        for c in pedir.call_args_list:
            self.assertIn("<tptz:ProfileToken>perfil</tptz:ProfileToken>", c.args[3])
            self.assertIn("<tptz:PresetToken>3</tptz:PresetToken>", c.args[3])


if __name__ == "__main__":
    unittest.main()
