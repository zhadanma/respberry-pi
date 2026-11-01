"""A-2 非睡眠时段长时间静止判定。

以关键点位移作为「有没有动」的依据：位移低于阈值时持续累计，
超过 ``inactivity_minutes`` 且不在睡眠时段内则报警；任何明显位移都会重新计时。
"""

from __future__ import annotations

import math

import numpy as np

from ..detect.pose import PersonPose
from .posture import MIN_KEYPOINT_SCORE
from .types import ALERT_INACTIVITY, AlertEvent


class InactivityJudge:
    def __init__(
        self,
        displacement_ratio: float = 0.05,
        absence_grace_seconds: float = 5.0,
        min_keypoints: int = 4,
    ) -> None:
        self.displacement_ratio = displacement_ratio
        self.absence_grace_seconds = absence_grace_seconds
        self.min_keypoints = min_keypoints
        self._anchor: np.ndarray | None = None
        self._anchor_mask: np.ndarray | None = None
        self._anchor_scale: float = 1.0
        self._last_motion: float | None = None
        self._last_seen: float | None = None
        self._alerted = False

    def update(
        self,
        person: PersonPose | None,
        now: float,
        inactivity_seconds: float,
        is_sleeping: bool,
    ) -> AlertEvent | None:
        if person is None:
            if self._last_seen is not None and now - self._last_seen <= self.absence_grace_seconds:
                return None
            self._reset()
            return None

        self._last_seen = now
        if self._anchor is None:
            self._set_anchor(person, now)
        elif self._moved(person):
            self._set_anchor(person, now)

        if is_sleeping:
            # 睡眠时段不累计，醒来后重新计时
            self._last_motion = now
            self._alerted = False
            return None

        if self._last_motion is None:
            self._last_motion = now
        elapsed = now - self._last_motion
        if self._alerted or elapsed < inactivity_seconds:
            return None

        self._alerted = True
        confidence = min(1.0, 0.6 + 0.35 * min(1.0, (elapsed - inactivity_seconds) / max(inactivity_seconds, 1.0)))
        return AlertEvent(
            alert_type=ALERT_INACTIVITY,
            confidence=round(confidence, 3),
            message=f"非睡眠时段检测到长时间静止：已 {_duration_text(elapsed)}未检测到人体位移",
        )

    def inactive_seconds(self, now: float) -> float:
        if self._last_motion is None:
            return 0.0
        return max(0.0, now - self._last_motion)

    def _set_anchor(self, person: PersonPose, now: float) -> None:
        self._anchor = person.keypoints.copy()
        self._anchor_mask = person.keypoint_scores >= MIN_KEYPOINT_SCORE
        self._anchor_scale = max(person.height, 1.0)
        self._last_motion = now
        self._alerted = False

    def _moved(self, person: PersonPose) -> bool:
        if self._anchor is None or self._anchor_mask is None:
            return True
        mask = self._anchor_mask & (person.keypoint_scores >= MIN_KEYPOINT_SCORE)
        if int(mask.sum()) >= self.min_keypoints:
            distances = np.linalg.norm(person.keypoints[mask] - self._anchor[mask], axis=1)
            displacement = float(distances.mean())
        else:
            displacement = float(
                math.dist(_bbox_center(person), _bbox_center_from_keypoints(self._anchor, self._anchor_mask))
            )
        return displacement >= self.displacement_ratio * self._anchor_scale

    def reset(self) -> None:
        self._reset()

    def _reset(self) -> None:
        self._anchor = None
        self._anchor_mask = None
        self._last_motion = None
        self._last_seen = None
        self._alerted = False


def _bbox_center(person: PersonPose) -> tuple[float, float]:
    return (person.bbox[0] + person.bbox[2]) / 2.0, (person.bbox[1] + person.bbox[3]) / 2.0


def _bbox_center_from_keypoints(keypoints: np.ndarray, mask: np.ndarray) -> tuple[float, float]:
    points = keypoints[mask] if mask.any() else keypoints
    return float(points[:, 0].mean()), float(points[:, 1].mean())


def _duration_text(seconds: float) -> str:
    if seconds < 120:
        return f"{seconds:.0f} 秒"
    return f"{seconds / 60:.0f} 分钟"
