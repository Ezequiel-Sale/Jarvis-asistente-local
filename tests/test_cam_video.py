import time
import unittest
from unittest import mock

import numpy as np

import jarvis_cam_video
from jarvis_cam_video import CaptureWorker, StreamPhase, fit_frame, ordered_urls, split_lenses

ICSEE = "rtsp://u:p@10.0.0.5:554/cam/realmonitor?channel=1&subtype=1"


class FakeCapture:
    def __init__(self, opened, frames):
        self.opened = opened
        self.frames = frames

    def isOpened(self):
        return self.opened

    def read(self):
        if self.frames > 0:
            self.frames -= 1
            time.sleep(0.005)
            return True, np.zeros((90, 160, 3), dtype=np.uint8)
        return False, None

    def release(self):
        pass


def wait_for(predicate, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


class CaptureWorkerTests(unittest.TestCase):
    def test_ordered_urls_prefers_requested_quality(self):
        self.assertIn("subtype=1", ordered_urls(ICSEE, "sub")[0])
        self.assertIn("subtype=0", ordered_urls(ICSEE, "main")[0])
        self.assertEqual(ordered_urls("rtsp://h/live", "main"), ["rtsp://h/live"])

    def test_split_lenses_modes(self):
        stacked = np.zeros((2592, 2304, 3), dtype=np.uint8)
        stacked[1296:] = 255
        self.assertEqual(split_lenses(stacked, "top").shape[:2], (1296, 2304))
        self.assertEqual(int(split_lenses(stacked, "bottom").mean()), 255)
        self.assertEqual(split_lenses(stacked, "side").shape[:2], (1296, 4608))
        single = np.zeros((720, 1280, 3), dtype=np.uint8)
        self.assertIs(split_lenses(single, "top"), single)

    def test_fit_frame_letterboxes_to_target_size(self):
        out = fit_frame(np.zeros((90, 160, 3), dtype=np.uint8), 300, 300)
        self.assertEqual(out.shape[:2], (300, 300))

    def test_falls_back_to_main_and_publishes_resized_rgb_frames(self):
        opened = []

        def fake_open(url, timeout_ms):
            opened.append(url)
            # El substream no abre; el main entrega muchos cuadros.
            return FakeCapture("subtype=0" in url, 10_000)

        with mock.patch.object(jarvis_cam_video, "_open_rtsp_stream", fake_open):
            worker = CaptureWorker(ICSEE, "test")
            worker.set_target_size(320, 240)
            worker.start()
            try:
                self.assertTrue(wait_for(lambda: worker.phase is StreamPhase.LIVE))
                self.assertEqual(worker.quality, "main")
                self.assertTrue(worker.using_fallback)
                image, frame_id = worker.latest_frame()
                self.assertEqual(image.shape, (240, 320, 3))
                self.assertGreater(frame_id, 0)
            finally:
                worker.stop()
        self.assertIn("subtype=1", opened[0])

    def test_backoff_when_nothing_opens_and_retry_now(self):
        calls = []

        def fake_open(url, timeout_ms):
            calls.append(url)
            return FakeCapture(False, 0)

        with mock.patch.object(jarvis_cam_video, "_open_rtsp_stream", fake_open):
            worker = CaptureWorker(ICSEE, "test")
            worker.start()
            try:
                self.assertTrue(wait_for(lambda: worker.phase is StreamPhase.RECONNECTING))
                self.assertIsNotNone(worker.retry_in_seconds)
                before = len(calls)
                worker.retry_now()
                self.assertTrue(wait_for(lambda: len(calls) > before))
            finally:
                worker.stop()


if __name__ == "__main__":
    unittest.main()
