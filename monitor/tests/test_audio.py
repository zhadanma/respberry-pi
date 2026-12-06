"""音频检测测试：滑动窗口、判定规则与 YAMNet 推理。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from crea3_monitor.detect.audio import AudioScores, SlidingWindow, YamnetAudioDetector  # noqa: E402
from crea3_monitor.judge.audio import AudioJudge  # noqa: E402

MODEL_DIR = Path(__file__).resolve().parents[1] / "models" / "yamnet"


def scores(cry: float = 0.0, abnormal: float = 0.0) -> AudioScores:
    return AudioScores(cry=cry, abnormal_sound=abnormal)


class SlidingWindowTest(unittest.TestCase):
    def test_windows_and_hop(self) -> None:
        window = SlidingWindow(window_samples=4, hop_samples=2)
        self.assertEqual(window.push(np.array([1, 2, 3], dtype=np.float32)), [])
        windows = window.push(np.array([4, 5], dtype=np.float32))
        self.assertEqual(len(windows), 1)
        np.testing.assert_array_equal(windows[0], [1, 2, 3, 4])
        windows = window.push(np.array([6], dtype=np.float32))
        self.assertEqual(len(windows), 1)
        np.testing.assert_array_equal(windows[0], [3, 4, 5, 6])

    def test_reset(self) -> None:
        window = SlidingWindow(window_samples=4, hop_samples=2)
        window.push(np.array([1, 2, 3], dtype=np.float32))
        window.reset()
        self.assertEqual(window.push(np.array([1], dtype=np.float32)), [])

    def test_hop_is_clamped_to_window(self) -> None:
        self.assertEqual(SlidingWindow(4, 10).hop_samples, 4)


class AudioJudgeTest(unittest.TestCase):
    def test_requires_consecutive_windows(self) -> None:
        judge = AudioJudge(cry_threshold=0.5, cry_confirm_windows=2, cooldown_seconds=10)
        self.assertEqual(judge.update(scores(cry=0.9), 0.0), [])
        events = judge.update(scores(cry=0.9), 1.0)
        self.assertEqual([event.alert_type for event in events], ["cry"])
        self.assertAlmostEqual(events[0].confidence, 0.9)

    def test_below_threshold_resets_streak(self) -> None:
        judge = AudioJudge(cry_threshold=0.5, cry_confirm_windows=2, cooldown_seconds=10)
        judge.update(scores(cry=0.9), 0.0)
        judge.update(scores(cry=0.1), 1.0)
        self.assertEqual(judge.update(scores(cry=0.9), 2.0), [])

    def test_cooldown_blocks_repeat(self) -> None:
        judge = AudioJudge(cry_threshold=0.5, cry_confirm_windows=1, cooldown_seconds=10)
        self.assertEqual(len(judge.update(scores(cry=0.9), 0.0)), 1)
        self.assertEqual(judge.update(scores(cry=0.9), 5.0), [])
        self.assertEqual(len(judge.update(scores(cry=0.9), 11.0)), 1)

    def test_abnormal_sound_is_independent(self) -> None:
        judge = AudioJudge(cry_threshold=0.5, sound_threshold=0.5,
                           cry_confirm_windows=1, sound_confirm_windows=1, cooldown_seconds=10)
        events = judge.update(scores(cry=0.1, abnormal=0.8), 0.0)
        self.assertEqual([event.alert_type for event in events], ["abnormal_sound"])

    def test_abnormal_sound_triggers_on_single_window(self) -> None:
        judge = AudioJudge(sound_threshold=0.4, sound_confirm_windows=1, cooldown_seconds=10)
        events = judge.update(scores(abnormal=0.85), 0.0)
        self.assertEqual([event.alert_type for event in events], ["abnormal_sound"])


@unittest.skipUnless(
    (MODEL_DIR / "yamnet.tflite").is_file() and (MODEL_DIR / "yamnet_class_map.csv").is_file(),
    "YAMNet 模型未下载",
)
class YamnetDetectorTest(unittest.TestCase):
    def test_silence_scores(self) -> None:
        detector = YamnetAudioDetector(
            MODEL_DIR / "yamnet.tflite",
            MODEL_DIR / "yamnet_class_map.csv",
        )
        try:
            result = detector.score(np.zeros(detector.window_samples, dtype=np.float32))
        finally:
            detector.close()
        self.assertGreaterEqual(result.cry, 0.0)
        self.assertLessEqual(result.cry, 1.0)
        self.assertGreaterEqual(result.abnormal_sound, 0.0)
        self.assertLessEqual(result.abnormal_sound, 1.0)
        self.assertEqual(result.top[0][0], "Silence")


if __name__ == "__main__":
    unittest.main()
