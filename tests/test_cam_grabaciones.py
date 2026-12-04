import datetime as dt
import struct
import unittest

import numpy as np

from jarvis_cam_archivos import Recording, _parse_recording, day_range
from jarvis_cam_xm import decode_alaw, parse_xm


def xm_iframe(payload, fps=12):
    return b"\x00\x00\x01\xfc" + bytes([0x52, fps, 0x20, 0x44]) + b"\x00" * 4 + struct.pack("<I", len(payload)) + payload


def xm_pframe(payload):
    return b"\x00\x00\x01\xfd" + struct.pack("<I", len(payload)) + payload


def xm_audio(payload):
    return b"\x00\x00\x01\xfa" + bytes([0x0E, 0x02]) + struct.pack("<H", len(payload)) + payload


def xm_info(payload):
    return b"\x00\x00\x01\xf9" + bytes([0x0E, 0x00]) + struct.pack("<H", len(payload)) + payload


class RecordingTests(unittest.TestCase):
    def test_parse_recording_from_camera_reply(self):
        recording = _parse_recording({
            "BeginTime": "2026-11-10 00:34:06",
            "EndTime": "2026-11-10 00:34:19",
            "FileLength": "0x000002c7",
            "FileName": "/idea0/2026-11-10/001/00.34.06-00.34.19[M][@362d][0].h264",
        })
        self.assertEqual(recording.size_bytes, 0x2C7 * 1024)
        self.assertEqual(recording.duration_seconds, 13)
        self.assertEqual(recording.kind, "Movimiento")
        self.assertTrue(recording.motion)

    def test_invalid_items_are_skipped(self):
        self.assertIsNone(_parse_recording({"FileName": "x"}))

    def test_day_range_covers_whole_day(self):
        begin, end = day_range(dt.date(2026, 11, 10))
        self.assertEqual(begin, dt.datetime(2026, 11, 10, 0, 0, 0))
        self.assertEqual(end, dt.datetime(2026, 11, 10, 23, 59, 59))


class XmParserTests(unittest.TestCase):
    def test_splits_video_and_audio_and_skips_info(self):
        nal_i = b"\x00\x00\x00\x01\x67\x01\x02"
        nal_p = b"\x00\x00\x00\x01\x41\x09"
        data = xm_info(b"meta") + xm_iframe(nal_i) + xm_audio(b"\xd5" * 320) + xm_pframe(nal_p) + b"junk" + xm_pframe(nal_p)
        streams = parse_xm(data)
        self.assertEqual(streams.video_frames, [nal_i, nal_p, nal_p])
        self.assertEqual(streams.fps, 12)
        self.assertEqual(len(streams.audio_alaw), 320)
        self.assertEqual(streams.audio_rate, 8000)

    def test_alaw_decoder_matches_reference_values(self):
        pcm = decode_alaw(bytes([0xD5, 0x55, 0xAA, 0x2A]))
        self.assertEqual(pcm.dtype, np.int16)
        self.assertEqual([int(value) for value in pcm], [8, -8, 32256, -32256])

    def test_alaw_round_trip_with_talkback_encoder(self):
        from jarvis_cam_dvrip import _encode_alaw

        samples = [0, 1000, -1000, 12000, -12000]
        decoded = decode_alaw(_encode_alaw(samples))
        for original, value in zip(samples, decoded):
            self.assertLessEqual(abs(int(value) - original), max(16, abs(original) // 16))


if __name__ == "__main__":
    unittest.main()
