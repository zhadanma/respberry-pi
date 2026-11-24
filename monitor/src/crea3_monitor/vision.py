"""视觉检测管线：帧差预筛 → 姿态推理 → A-1 / A-2 判定。

预筛判为静止时不每帧跑模型，但会按心跳周期补跑一次，
以便确认「人在不在画面内」以及累计静止时长。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np

from .config import RuntimeConfig, Settings
from .detect.down import DownDetection, DownDetector
from .detect.pose import PersonPose, PoseDetector
from .detect.prefilter import MotionPrefilter
from .judge.fall import FallJudge
from .judge.inactivity import InactivityJudge
from .judge.posture import NEUTRAL, classify_posture
from .judge.sleep import is_sleeping
from .judge.types import AlertEvent

logger = logging.getLogger(__name__)


@dataclass
class VisionFrameResult:
    ran_pose: bool
    events: list[AlertEvent] = field(default_factory=list)
    person: PersonPose | None = None
    posture: str = NEUTRAL
    down: DownDetection | None = None
    motion: float = 0.0
    inactive_seconds: float = 0.0
    sleeping: bool = False


class VisionPipeline:
    def __init__(
        self,
        detector: PoseDetector,
        prefilter: MotionPrefilter | None = None,
        fall_judge: FallJudge | None = None,
        inactivity_judge: InactivityJudge | None = None,
        down_detector: DownDetector | None = None,
        down_interval_seconds: float = 2.0,
        down_iou_min: float = 0.3,
        heartbeat_seconds: float = 2.0,
        inactivity_seconds_override: float | None = None,
    ) -> None:
        self.detector = detector
        self.prefilter = prefilter or MotionPrefilter()
        self.fall_judge = fall_judge or FallJudge()
        self.inactivity_judge = inactivity_judge or InactivityJudge()
        self.down_detector = down_detector
        self.down_interval_seconds = max(0.0, down_interval_seconds)
        self.down_iou_min = down_iou_min
        self.heartbeat_seconds = heartbeat_seconds
        self.inactivity_seconds_override = inactivity_seconds_override
        self._last_pose: float | None = None
        self._last_person: PersonPose | None = None
        self._last_posture: str = NEUTRAL
        self._last_down: float | None = None
        self._last_down_hit: DownDetection | None = None

    @classmethod
    def from_settings(cls, settings: Settings) -> "VisionPipeline":
        down_detector: DownDetector | None = None
        if settings.down_model_enabled:
            if Path(settings.down_model_path).is_file():
                try:
                    down_detector = DownDetector(
                        settings.down_model_path,
                        imgsz=settings.down_imgsz,
                        confidence=settings.down_confidence,
                    )
                except Exception:
                    logger.exception("跌倒检测模型加载失败，仅使用姿态规则")
            else:
                logger.warning("DOWN_MODEL_ENABLED=true 但模型不存在：%s（仅使用姿态规则）", settings.down_model_path)

        return cls(
            detector=PoseDetector(
                settings.vision_model_path,
                imgsz=settings.vision_imgsz,
                person_conf=settings.vision_person_conf,
            ),
            down_detector=down_detector,
            down_interval_seconds=settings.down_detect_interval_seconds,
            heartbeat_seconds=settings.pose_heartbeat_seconds,
        )

    def process(self, frame: np.ndarray, now: float, now_local: datetime, config: RuntimeConfig) -> VisionFrameResult:
        motion_detected, motion_score = self.prefilter.update(frame)
        heartbeat_due = self._last_pose is None or now - self._last_pose >= self.heartbeat_seconds
        sleeping = is_sleeping(now_local, config.sleep_start, config.sleep_end)

        if not (motion_detected or heartbeat_due):
            return VisionFrameResult(
                ran_pose=False,
                person=self._last_person,
                posture=self._last_posture,
                down=self._last_down_hit,
                motion=motion_score,
                inactive_seconds=self.inactivity_judge.inactive_seconds(now),
                sleeping=sleeping,
            )

        self._last_pose = now
        persons = self.detector.detect(frame)
        person = persons[0] if persons else None
        posture = classify_posture(person) if person is not None else NEUTRAL

        down_hit: DownDetection | None = None
        if (
            self.down_detector is not None
            and person is not None
            and (self._last_down is None or now - self._last_down >= self.down_interval_seconds)
        ):
            self._last_down = now
            down_hit = self._match_down(person, self.down_detector.detect(frame))
        self._last_down_hit = down_hit

        events: list[AlertEvent] = []
        fall_event = self.fall_judge.update(
            person,
            now,
            config.fall_confirm_seconds,
            config.fall_confidence,
            down_confidence=down_hit.confidence if down_hit is not None else None,
        )
        if fall_event is not None:
            events.append(fall_event)

        inactivity_seconds = (
            self.inactivity_seconds_override
            if self.inactivity_seconds_override is not None
            else config.inactivity_minutes * 60.0
        )
        inactivity_event = self.inactivity_judge.update(person, now, inactivity_seconds, sleeping)
        if inactivity_event is not None:
            events.append(inactivity_event)

        self._last_person = person
        self._last_posture = posture
        return VisionFrameResult(
            ran_pose=True,
            events=events,
            person=person,
            posture=posture,
            down=down_hit,
            motion=motion_score,
            inactive_seconds=self.inactivity_judge.inactive_seconds(now),
            sleeping=sleeping,
        )

    def _match_down(self, person: PersonPose, detections: list[DownDetection]) -> DownDetection | None:
        """选出与当前人物框重叠、置信度最高的 down 检测。"""
        best: DownDetection | None = None
        for detection in detections:
            if _iou(person.bbox, detection.bbox) < self.down_iou_min:
                continue
            if best is None or detection.confidence > best.confidence:
                best = detection
        return best

    def reset(self) -> None:
        """摄像头断流或恢复后清空时序状态，避免用陈旧数据累计时间。"""
        self.prefilter.reset()
        self.fall_judge.reset()
        self.inactivity_judge.reset()
        self._last_pose = None
        self._last_person = None
        self._last_posture = NEUTRAL
        self._last_down = None
        self._last_down_hit = None

    def close(self) -> None:
        self.detector.close()
        if self.down_detector is not None:
            self.down_detector.close()


def _iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    ix1 = max(a[0], b[0])
    iy1 = max(a[1], b[1])
    ix2 = min(a[2], b[2])
    iy2 = min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0
