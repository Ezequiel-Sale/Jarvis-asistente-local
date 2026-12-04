import json
import struct
import threading
import unittest

from types import SimpleNamespace

from jarvis_cam_video import AudioState, TalkCoordinator, TalkState
from jarvis_cam_dvrip import (
    CameraTalkSession,
    _encode_alaw,
    _pack_frame,
    _resample_to_packet,
    _sofia_hash,
)


class RecordingSocket:
    def __init__(self):
        self.frames = []

    def sendall(self, frame):
        self.frames.append(frame)


class BufferedSocket:
    def __init__(self, response):
        self.response = bytearray(response)
        self.frames = []

    def recv(self, size):
        chunk = bytes(self.response[:size])
        del self.response[:size]
        return chunk

    def sendall(self, frame):
        self.frames.append(frame)


class FakeAudioPlayer:
    def __init__(self):
        self.stop_calls = 0

    def stop(self):
        self.stop_calls += 1


class FakeTalkSession:
    def __init__(self):
        self.start_calls = 0
        self.stop_calls = 0

    def start(self):
        self.start_calls += 1

    def stop(self):
        self.stop_calls += 1


class CameraTalkTests(unittest.TestCase):
    def test_sofia_password_hash_matches_mobile_implementation(self):
        self.assertEqual(_sofia_hash("admin"), "6QNMIQGe")

    def test_alaw_encoder_matches_mobile_sample_vectors(self):
        self.assertEqual(
            _encode_alaw([0, 1000, -1000, 32767, -32768]),
            bytes((0xD5, 0xFA, 0x7A, 0xAA, 0x2A)),
        )

    def test_native_headset_sample_rate_is_resampled_to_one_g711_packet(self):
        samples = [0, 1000, 2000, 3000] * 441

        encoded = _resample_to_packet(samples, 44100)

        self.assertEqual(len(encoded), 320)
        self.assertNotEqual(set(encoded), {0xD5})

    def test_stereo_input_is_mixed_to_mono_before_g711_encoding(self):
        stereo_samples = [1000, -1000] * 1920

        encoded = _resample_to_packet(stereo_samples, 48000, channels=2)

        self.assertEqual(len(encoded), 320)
        self.assertEqual(set(encoded), {0xD5})

    def test_dvrip_frame_uses_expected_little_endian_header(self):
        frame = _pack_frame(0x12345678, 0x10203, 1432, b"\x01\x02")

        self.assertEqual(len(frame), 22)
        self.assertEqual(frame[0], 0xFF)
        self.assertEqual(struct.unpack_from("<I", frame, 4)[0], 0x12345678)
        self.assertEqual(struct.unpack_from("<I", frame, 8)[0], 0x10203)
        self.assertEqual(struct.unpack_from("<H", frame, 14)[0], 1432)
        self.assertEqual(struct.unpack_from("<I", frame, 16)[0], 2)
        self.assertEqual(frame[20:], b"\x01\x02")

    def test_login_sends_mobile_auth_and_reads_session_id(self):
        response_body = b'{"Ret":100,"SessionID":"0x00001234"}\n\x00'
        response_frame = _pack_frame(0x1234, 0, 1001, response_body)
        connection = BufferedSocket(response_frame)
        statuses = []
        session = CameraTalkSession(
            "127.0.0.1", "camera-user", "admin", statuses.append
        )

        session._login(connection)

        login_frame = connection.frames[0]
        self.assertEqual(struct.unpack_from("<H", login_frame, 14)[0], 1000)
        login_payload = json.loads(login_frame[20:].rstrip(b"\n\x00"))
        self.assertEqual(login_payload["UserName"], "camera-user")
        self.assertEqual(login_payload["PassWord"], "6QNMIQGe")
        self.assertEqual(session._session_id, 0x1234)

    def test_talkback_claim_and_start_use_mobile_op_talk_commands(self):
        response = _pack_frame(
            0x1234,
            0,
            1435,
            b'{"Ret":100}\n\x00',
        )
        connection = BufferedSocket(response)
        statuses = []
        session = CameraTalkSession("127.0.0.1", "camera-user", "admin", statuses.append)
        session._session_id = 0x1234

        session._claim_talk_channel(connection)
        session._start_talk(connection)

        claim = connection.frames[0]
        start = connection.frames[1]
        self.assertEqual(struct.unpack_from("<H", claim, 14)[0], 1434)
        self.assertEqual(struct.unpack_from("<H", start, 14)[0], 1430)
        claim_body = json.loads(claim[20:].rstrip(b"\n\x00"))
        start_body = json.loads(start[20:].rstrip(b"\n\x00"))
        self.assertEqual(claim_body["OPTalk"]["Action"], "Claim")
        self.assertEqual(start_body["OPTalk"]["Action"], "Start")
        self.assertEqual(session._format_session_id(), "0x00001234")

    def test_audio_packet_contains_op_talk_media_header_and_alaw_audio(self):
        statuses = []
        session = CameraTalkSession("127.0.0.1", "user", "pass", statuses.append)
        session._session_id = 0x1234
        connection = RecordingSocket()
        audio = bytes((0xD5,)) * 320

        session._send_audio_packet(connection, audio)

        frame = connection.frames[0]
        self.assertEqual(struct.unpack_from("<H", frame, 14)[0], 1432)
        payload = frame[20:]
        self.assertEqual(payload[:8], b"\x00\x00\x01\xfa\x0e\x02\x40\x01")
        self.assertEqual(payload[8:], audio)

    def test_coordinator_allows_one_talk_session_and_stops_camera_listening(self):
        coordinator = TalkCoordinator()

        def make_tile():
            return SimpleNamespace(
                audio=AudioState(listening=True, status="Escuchando cámara"),
                talk=TalkState(),
                audio_player=FakeAudioPlayer(),
                talk_session=FakeTalkSession(),
            )

        first_camera = make_tile()
        second_camera = make_tile()
        tiles = [first_camera, second_camera]

        coordinator.toggle(first_camera, tiles)

        self.assertIs(coordinator.owner, first_camera)
        self.assertTrue(first_camera.talk.connecting)
        self.assertEqual(first_camera.talk_session.start_calls, 1)
        self.assertFalse(first_camera.audio.listening)
        self.assertFalse(second_camera.audio.listening)
        self.assertEqual(first_camera.audio_player.stop_calls, 1)
        self.assertEqual(second_camera.audio_player.stop_calls, 1)

        coordinator.toggle(second_camera, tiles)

        self.assertEqual(second_camera.talk_session.start_calls, 0)
        self.assertIn("Detén la transmisión activa", second_camera.talk.status)

        coordinator.toggle(first_camera, tiles)
        self.assertTrue(first_camera.talk.stopping)
        self.assertEqual(first_camera.talk_session.stop_calls, 1)
        coordinator.set_status(first_camera, "Transmisión de voz detenida.")
        self.assertIsNone(coordinator.owner)

    def test_push_to_talk_start_and_stop(self):
        coordinator = TalkCoordinator()
        tile = SimpleNamespace(
            audio=AudioState(), talk=TalkState(),
            audio_player=FakeAudioPlayer(), talk_session=FakeTalkSession(),
        )
        coordinator.start(tile, [tile])
        coordinator.start(tile, [tile])  # autorepetición: no reinicia
        self.assertEqual(tile.talk_session.start_calls, 1)
        coordinator.stop(tile)
        coordinator.stop(tile)
        self.assertEqual(tile.talk_session.stop_calls, 1)


if __name__ == "__main__":
    unittest.main()
