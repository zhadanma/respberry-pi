"""A-1 / A-2 判定逻辑测试（合成姿态数据，不依赖摄像头与模型）。"""

from __future__ import annotations

import sys
import unittest
from datetime import datetime
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from crea3_monitor.config import RuntimeConfig  # noqa: E402
from crea3_monitor.detect.down import DownDetection  # noqa: E402
from crea3_monitor.detect.pose import PersonPose  # noqa: E402
from crea3_monitor.judge.fall import FallJudge  # noqa: E402
from crea3_monitor.judge.inactivity import InactivityJudge  # noqa: E402
from crea3_monitor.judge.posture import LYING, UPRIGHT, classify_posture, torso_angle_deg  # noqa: E402
from crea3_monitor.judge.sleep import is_sleeping  # noqa: E402
from crea3_monitor.vision import VisionPipeline  # noqa: E402

UPRIGHT_BOX = (100.0, 50.0, 200.0, 400.0)
LYING_BOX = (100.0, 320.0, 500.0, 400.0)


def make_person(
    bbox: tuple[float, float, float, float],
    confidence: float = 0.9,
    offset: float = 0.0,
    torso_conf: float = 0.9,
) -> PersonPose:
    keypoints = np.zeros((17, 2), dtype=np.float32)
    scores = np.full(17, 0.9, dtype=np.float32)
    scores[[5, 6, 11, 12]] = torso_conf
    x1, y1, x2, y2 = bbox
    if (x2 - x1) > (y2 - y1):  # 横躺
        y = (y1 + y2) / 2
        keypoints[0] = (x1 + 40, y)
        keypoints[5] = (x1 + 80, y)
        keypoints[6] = (x1 + 120, y)
        keypoints[7] = (x1 + 60, y)
        keypoints[8] = (x1 + 140, y)
        keypoints[9] = (x1 + 40, y)
        keypoints[10] = (x1 + 160, y)
        keypoints[11] = (x1 + 280, y)
        keypoints[12] = (x1 + 320, y)
        keypoints[13] = (x1 + 240, y)
        keypoints[14] = (x1 + 360, y)
        keypoints[15] = (x1 + 200, y)
        keypoints[16] = (x1 + 380, y)
    else:  # 直立
        keypoints[0] = (x1 + 50, y1 + 30)
        keypoints[5] = (x1 + 25, y1 + 100)
        keypoints[6] = (x1 + 75, y1 + 100)
        keypoints[7] = (x1 + 20, y1 + 180)
        keypoints[8] = (x1 + 80, y1 + 180)
        keypoints[9] = (x1 + 20, y1 + 250)
        keypoints[10] = (x1 + 80, y1 + 250)
        keypoints[11] = (x1 + 35, y1 + 230)
        keypoints[12] = (x1 + 65, y1 + 230)
        keypoints[13] = (x1 + 35, y1 + 300)
        keypoints[14] = (x1 + 65, y1 + 300)
        keypoints[15] = (x1 + 35, y1 + 350)
        keypoints[16] = (x1 + 65, y1 + 350)
    keypoints += offset
    return PersonPose(bbox=bbox, confidence=confidence, keypoints=keypoints, keypoint_scores=scores)


def upright(offset: float = 0.0) -> PersonPose:
    return make_person(UPRIGHT_BOX, offset=offset)


def lying(offset: float = 0.0) -> PersonPose:
    return make_person(LYING_BOX, offset=offset)


def wide_sitting() -> PersonPose:
    """坐在桌前、髋部关键点缺失，张开手臂导致宽高比偏大。"""
    return make_person((0.0, 116.0, 430.0, 479.0), torso_conf=0.1)


class PostureTest(unittest.TestCase):
    def test_classify_upright_and_lying(self) -> None:
        self.assertEqual(classify_posture(upright()), UPRIGHT)
        self.assertEqual(classify_posture(lying()), LYING)

    def test_close_up_upright_uses_torso_angle(self) -> None:
        # 下半身出框时 bbox 接近正方形，但躯干仍然竖直
        close_up = PersonPose(
            bbox=(283.0, 265.0, 492.0, 480.0),
            confidence=0.92,
            keypoints=upright().keypoints,
            keypoint_scores=upright().keypoint_scores,
        )
        self.assertGreater(close_up.aspect, 0.9)
        self.assertEqual(classify_posture(close_up), UPRIGHT)

    def test_torso_angle(self) -> None:
        self.assertLess(torso_angle_deg(upright()), 45)
        self.assertGreater(torso_angle_deg(lying()), 60)


class FallJudgeTest(unittest.TestCase):
    def test_fall_after_confirm_seconds(self) -> None:
        judge = FallJudge()
        self.assertIsNone(judge.update(upright(), 0.0, 5, 0.6))
        self.assertIsNone(judge.update(upright(), 1.0, 5, 0.6))
        self.assertIsNone(judge.update(lying(), 2.0, 5, 0.6))
        self.assertIsNone(judge.update(lying(), 6.9, 5, 0.6))
        event = judge.update(lying(), 7.0, 5, 0.6)
        self.assertIsNotNone(event)
        self.assertEqual(event.alert_type, "fall")
        self.assertIsNone(judge.update(lying(), 8.0, 5, 0.6))  # 同一事件不重复报警

    def test_lying_at_start_does_not_alert(self) -> None:
        judge = FallJudge()
        for second in range(0, 20):
            self.assertIsNone(judge.update(lying(), float(second), 5, 0.6))

    def test_getting_up_cancels_confirmation(self) -> None:
        judge = FallJudge()
        judge.update(upright(), 0.0, 5, 0.6)
        judge.update(lying(), 1.0, 5, 0.6)
        judge.update(lying(), 3.0, 5, 0.6)
        judge.update(upright(), 4.0, 5, 0.6)
        self.assertIsNone(judge.update(upright(), 10.0, 5, 0.6))

    def test_confidence_threshold_blocks_weak_result(self) -> None:
        judge = FallJudge()
        judge.update(upright(), 0.0, 5, 0.9)
        weak = make_person(LYING_BOX, confidence=0.3)
        judge.update(weak, 1.0, 5, 0.9)
        self.assertIsNone(judge.update(weak, 10.0, 5, 0.9))

    def test_brief_detection_gap_does_not_reset(self) -> None:
        judge = FallJudge()
        judge.update(upright(), 0.0, 5, 0.6)
        judge.update(lying(), 1.0, 5, 0.6)
        self.assertIsNone(judge.update(None, 2.0, 5, 0.6))
        self.assertIsNone(judge.update(lying(), 3.0, 5, 0.6))
        self.assertIsNone(judge.update(lying(), 5.9, 5, 0.6))
        self.assertIsNotNone(judge.update(lying(), 6.0, 5, 0.6))

    def test_wide_arms_while_sitting_does_not_alert(self) -> None:
        judge = FallJudge()
        judge.update(upright(), 0.0, 5, 0.6)
        for second in range(1, 12):
            self.assertIsNone(judge.update(wide_sitting(), float(second), 5, 0.6))

    def test_lying_without_torso_keypoints_uses_aspect_and_height(self) -> None:
        judge = FallJudge()
        flat = make_person((100.0, 350.0, 500.0, 450.0), torso_conf=0.1)
        judge.update(upright(), 0.0, 5, 0.6)
        self.assertIsNone(judge.update(flat, 1.0, 5, 0.6))
        self.assertIsNone(judge.update(flat, 5.9, 5, 0.6))
        self.assertIsNotNone(judge.update(flat, 6.0, 5, 0.6))

    def test_weak_lying_without_down_evidence_does_not_alert(self) -> None:
        # 髋部关键点缺失、宽高比 1.22 达不到 1.4 的兜底条件
        weak = make_person((100.0, 250.0, 380.0, 480.0), torso_conf=0.1)
        judge = FallJudge()
        judge.update(upright(), 0.0, 5, 0.6)
        self.assertIsNone(judge.update(weak, 1.0, 5, 0.6))
        self.assertIsNone(judge.update(weak, 6.0, 5, 0.6))

    def test_down_evidence_confirms_weak_lying(self) -> None:
        weak = make_person((100.0, 250.0, 380.0, 480.0), torso_conf=0.1)
        judge = FallJudge()
        judge.update(upright(), 0.0, 5, 0.6)
        self.assertIsNone(judge.update(weak, 1.0, 5, 0.6, down_confidence=0.85))
        self.assertIsNone(judge.update(weak, 5.9, 5, 0.6, down_confidence=0.85))
        event = judge.update(weak, 6.0, 5, 0.6, down_confidence=0.85)
        self.assertIsNotNone(event)
        self.assertEqual(event.alert_type, "fall")

    def test_weak_down_evidence_does_not_confirm(self) -> None:
        weak = make_person((100.0, 250.0, 380.0, 480.0), torso_conf=0.1)
        judge = FallJudge()
        judge.update(upright(), 0.0, 5, 0.6)
        for second in (1.0, 6.0, 12.0):
            self.assertIsNone(judge.update(weak, second, 5, 0.6, down_confidence=0.2))


class InactivityJudgeTest(unittest.TestCase):
    def test_alerts_after_threshold(self) -> None:
        judge = InactivityJudge()
        person = upright()
        self.assertIsNone(judge.update(person, 0.0, 60, False))
        self.assertIsNone(judge.update(person, 59.0, 60, False))
        event = judge.update(person, 60.0, 60, False)
        self.assertIsNotNone(event)
        self.assertEqual(event.alert_type, "inactivity")
        self.assertIsNone(judge.update(person, 120.0, 60, False))

    def test_movement_resets_timer(self) -> None:
        judge = InactivityJudge()
        self.assertIsNone(judge.update(upright(), 0.0, 60, False))
        self.assertIsNone(judge.update(upright(), 30.0, 60, False))
        self.assertIsNone(judge.update(upright(offset=80.0), 50.0, 60, False))
        self.assertIsNone(judge.update(upright(offset=80.0), 109.0, 60, False))
        self.assertIsNotNone(judge.update(upright(offset=80.0), 110.0, 60, False))

    def test_sleep_time_does_not_accumulate(self) -> None:
        judge = InactivityJudge()
        person = upright()
        for second in range(0, 181, 10):
            self.assertIsNone(judge.update(person, float(second), 60, True))
        # 醒来后重新计时（最后一次睡眠判定在 t=180）
        self.assertIsNone(judge.update(person, 190.0, 60, False))
        self.assertIsNone(judge.update(person, 239.0, 60, False))
        self.assertIsNotNone(judge.update(person, 240.0, 60, False))

    def test_person_absence_resets_timer(self) -> None:
        judge = InactivityJudge()
        person = upright()
        self.assertIsNone(judge.update(person, 0.0, 60, False))
        self.assertIsNone(judge.update(None, 10.0, 60, False))
        self.assertIsNone(judge.update(person, 11.0, 60, False))
        self.assertIsNone(judge.update(person, 70.0, 60, False))
        self.assertIsNotNone(judge.update(person, 71.0, 60, False))


class FakeDetector:
    """按调用次数返回预设姿态，替代真实模型。"""

    def __init__(self, poses: list[PersonPose | None]) -> None:
        self.poses = poses
        self.calls = 0

    def detect(self, frame) -> list[PersonPose]:
        pose = self.poses[min(self.calls, len(self.poses) - 1)]
        self.calls += 1
        return [] if pose is None else [pose]

    def close(self) -> None:
        pass


class FakeDownDetector:
    """固定返回给定 down 检测结果，替代真实模型。"""

    def __init__(self, detections: list[DownDetection]) -> None:
        self.detections = detections
        self.calls = 0

    def detect(self, frame) -> list[DownDetection]:
        self.calls += 1
        return self.detections

    def close(self) -> None:
        pass


class VisionPipelineTest(unittest.TestCase):
    def setUp(self) -> None:
        self.frame = np.zeros((480, 640, 3), dtype=np.uint8)
        self.config = RuntimeConfig()

    def test_fall_event_flows_through_pipeline(self) -> None:
        detector = FakeDetector([upright(), upright()] + [lying()] * 10)
        pipeline = VisionPipeline(detector=detector, heartbeat_seconds=0.0)
        events = []
        for second in range(0, 12):
            result = pipeline.process(self.frame, float(second), datetime(2026, 1, 1, 12, 0), self.config)
            events.extend(event.alert_type for event in result.events)
        self.assertEqual(events, ["fall"])

    def test_prefilter_skips_pose_until_heartbeat(self) -> None:
        detector = FakeDetector([upright()])
        pipeline = VisionPipeline(detector=detector, heartbeat_seconds=2.0)
        results = [
            pipeline.process(self.frame, float(second), datetime(2026, 1, 1, 12, 0), self.config)
            for second in range(0, 3)
        ]
        self.assertEqual([result.ran_pose for result in results], [True, False, True])
        self.assertEqual(detector.calls, 2)

    def test_inactivity_override_triggers_event(self) -> None:
        detector = FakeDetector([upright()])
        pipeline = VisionPipeline(
            detector=detector,
            heartbeat_seconds=0.0,
            inactivity_seconds_override=60.0,
        )
        events = []
        for second in range(0, 62):
            result = pipeline.process(self.frame, float(second), datetime(2026, 1, 1, 12, 0), self.config)
            events.extend(event.alert_type for event in result.events)
        self.assertEqual(events, ["inactivity"])

    def test_down_detector_evidence_flows_through_pipeline(self) -> None:
        weak = make_person((100.0, 250.0, 380.0, 480.0), torso_conf=0.1)
        detector = FakeDetector([upright()] + [weak] * 10)
        down = FakeDownDetector([DownDetection(bbox=(100.0, 250.0, 380.0, 480.0), confidence=0.9)])
        pipeline = VisionPipeline(
            detector=detector,
            down_detector=down,
            heartbeat_seconds=0.0,
            down_interval_seconds=0.0,
        )
        events = []
        for second in range(0, 8):
            result = pipeline.process(self.frame, float(second), datetime(2026, 1, 1, 12, 0), self.config)
            events.extend(event.alert_type for event in result.events)
        self.assertEqual(events, ["fall"])
        self.assertGreater(down.calls, 0)

    def test_non_overlapping_down_detection_is_ignored(self) -> None:
        weak = make_person((100.0, 250.0, 380.0, 480.0), torso_conf=0.1)
        detector = FakeDetector([upright()] + [weak] * 10)
        down = FakeDownDetector([DownDetection(bbox=(600.0, 50.0, 700.0, 150.0), confidence=0.9)])
        pipeline = VisionPipeline(
            detector=detector,
            down_detector=down,
            heartbeat_seconds=0.0,
            down_interval_seconds=0.0,
        )
        events = []
        for second in range(0, 8):
            result = pipeline.process(self.frame, float(second), datetime(2026, 1, 1, 12, 0), self.config)
            events.extend(event.alert_type for event in result.events)
        self.assertEqual(events, [])


class SleepWindowTest(unittest.TestCase):
    def test_overnight_window(self) -> None:
        self.assertTrue(is_sleeping(datetime(2026, 1, 1, 23, 0), "22:00", "07:00"))
        self.assertTrue(is_sleeping(datetime(2026, 1, 1, 6, 30), "22:00", "07:00"))
        self.assertFalse(is_sleeping(datetime(2026, 1, 1, 7, 0), "22:00", "07:00"))
        self.assertFalse(is_sleeping(datetime(2026, 1, 1, 12, 0), "22:00", "07:00"))

    def test_daytime_window(self) -> None:
        self.assertTrue(is_sleeping(datetime(2026, 1, 1, 13, 30), "13:00", "14:00"))
        self.assertFalse(is_sleeping(datetime(2026, 1, 1, 14, 0), "13:00", "14:00"))

    def test_equal_bounds_means_disabled(self) -> None:
        self.assertFalse(is_sleeping(datetime(2026, 1, 1, 23, 0), "22:00", "22:00"))


if __name__ == "__main__":
    unittest.main()
