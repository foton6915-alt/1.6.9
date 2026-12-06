import json
import tempfile
import unittest
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import recording_core as r


class RecordingCoreTests(unittest.TestCase):
    def test_command_prefers_window_title_and_maps_video_only(self):
        cmd = r.build_video_command("ffmpeg.exe", "out.mp4",
                                    window_title="War Thunder")
        self.assertIn("title=War Thunder", cmd)
        self.assertIn("-an", cmd)
        self.assertIn("h264_nvenc", cmd)
        self.assertNotIn("desktop", cmd)

    def test_command_uses_crop_when_title_missing(self):
        cmd = r.build_video_command("ffmpeg.exe", "out.mp4",
                                    region=(10, 20, 1280, 720))
        self.assertIn("1280x720", cmd)
        self.assertIn("desktop", cmd)

    def test_command_allows_explicit_manual_desktop_capture(self):
        cmd = r.build_video_command("ffmpeg.exe", "out.mp4",
                                    capture_desktop=True)
        self.assertIn("desktop", cmd)

    def test_command_rejects_unbounded_capture(self):
        with self.assertRaises(ValueError):
            r.build_video_command("ffmpeg.exe", "out.mp4")

    def test_safe_filename(self):
        self.assertEqual(r.safe_filename("P-61C / test"), "P-61C_test")

    def test_sidecar_has_monotonic_sync_and_audio_privacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "life.mp4"
            life = {"n": 2, "army": "air", "type": "P-61C",
                    "start": 100.0, "end": 140.0, "duration": 40.0,
                    "kept": True, "reason": "гибель", "death_time": 125}
            sidecar = r.write_life_metadata(video, life, 101.0, 141.0,
                                            "start", "stop", "life_end")
            data = json.loads(sidecar.read_text(encoding="utf-8"))
            self.assertEqual(data["recording"]["start_lag_seconds"], 1.0)
            self.assertEqual(data["recording"]["stop_lag_seconds"], 1.0)
            self.assertFalse(data["audio"]["captured"])


if __name__ == "__main__":
    unittest.main()
