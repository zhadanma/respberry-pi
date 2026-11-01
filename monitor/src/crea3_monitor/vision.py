"""视觉检测管线：帧差预筛 → 姿态推理 → A-1 / A-2 判定。

预筛判为静止时不每帧跑模型，但会按心跳周期补跑一次，
以便确认「人在不在画面内」以及累计静止时长。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np

from .config import RuntimeConfig, Settings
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
        heartbeat_seconds: float = 2.0,
        inactivity_seconds_override: float | None = None,
    ) -> None:
        self.detector = detector
        self.prefilter = prefilter or MotionPrefilter()
        self.fall_judge = fall_judge or FallJudge()
        self.inactivity_judge = inactivity_judge or InactivityJudge()
        self.heartbeat_seconds = heartbeat_seconds
        self.inactivity_seconds_override = inactivity_seconds_override
        self._last_pose: float | None = None
        self._last_person: PersonPose | None = None
        self._last_posture: str = NEUTRAL

    @classmethod
    def from_settings(cls, settings: Settings) -> "VisionPipeline":
        return cls(
            detector=PoseDetector(
                settings.vision_model_path,
                imgsz=settings.vision_imgsz,
                person_conf=settings.vision_person_conf,
            ),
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
                motion=motion_score,
                inactive_seconds=self.inactivity_judge.inactive_seconds(now),
                sleeping=sleeping,
            )

        self._last_pose = now
        persons = self.detector.detect(frame)
        person = persons[0] if persons else None
        posture = classify_posture(person) if person is not None else NEUTRAL

        events: list[AlertEvent] = []
        fall_event = self.fall_judge.update(person, now, config.fall_confirm_seconds, config.fall_confidence)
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
            motion=motion_score,
            inactive_seconds=self.inactivity_judge.inactive_seconds(now),
            sleeping=sleeping,
        )

    def reset(self) -> None:
        """摄像头断流或恢复后清空时序状态，避免用陈旧数据累计时间。"""
        self.prefilter.reset()
        self.fall_judge.reset()
        self.inactivity_judge.reset()
        self._last_pose = None
        self._last_person = None
        self._last_posture = NEUTRAL

    def close(self) -> None:
        self.detector.close()
