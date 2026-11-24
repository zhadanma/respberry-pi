"""A-1 跌倒判定。

规则：先看到直立姿态，短时间内转为横躺（宽高比变大 / 躯干倾倒 / 髋部骤降），
并持续 ``fall_confirm_seconds`` 没有起身，才判为跌倒。
只对「刚倒下」报警，因此开始时就已经躺着（床、沙发）不会触发。
"""

from __future__ import annotations

from ..detect.pose import PersonPose
from .posture import LYING, UPRIGHT, classify_posture, hip_center, torso_angle_deg
from .types import ALERT_FALL, AlertEvent


class FallJudge:
    def __init__(
        self,
        transition_seconds: float = 3.0,
        drop_ratio: float = 0.25,
        aspect_jump: float = 0.3,
        absence_grace_seconds: float = 1.5,
        cooldown_seconds: float = 60.0,
        lying_aspect_without_angle: float = 1.4,
        down_confirm_confidence: float = 0.5,
    ) -> None:
        self.transition_seconds = transition_seconds
        self.drop_ratio = drop_ratio
        self.aspect_jump = aspect_jump
        self.absence_grace_seconds = absence_grace_seconds
        self.cooldown_seconds = cooldown_seconds
        self.lying_aspect_without_angle = lying_aspect_without_angle
        self.down_confirm_confidence = down_confirm_confidence
        self._reset()

    def reset(self) -> None:
        self._reset()

    def _reset(self) -> None:
        self._last_seen: float | None = None
        self._upright_at: float | None = None
        self._baseline_hip_y: float | None = None
        self._baseline_height: float | None = None
        self._baseline_aspect: float | None = None
        self._fall_started: float | None = None
        self._alerted = False
        self._last_alert = float("-inf")

    def update(
        self,
        person: PersonPose | None,
        now: float,
        confirm_seconds: float,
        confidence_threshold: float,
        down_confidence: float | None = None,
    ) -> AlertEvent | None:
        if person is None:
            # 检测偶尔漏一帧不重置状态，避免倒地时被误打断
            if self._last_seen is not None and now - self._last_seen <= self.absence_grace_seconds:
                return None
            self._reset()
            return None

        self._last_seen = now
        posture = classify_posture(person)
        hip = hip_center(person)

        if posture == UPRIGHT:
            self._upright_at = now
            self._baseline_hip_y = hip[1] if hip is not None else person.bbox[3]
            self._baseline_height = person.height
            self._baseline_aspect = person.aspect
            self._fall_started = None
            self._alerted = False
            return None

        if posture != LYING:
            # 中间态（坐下、弯腰）：保留正在确认的跌倒，不重新计时
            return None

        if self._fall_started is None:
            if self._upright_at is None or now - self._upright_at > self.transition_seconds:
                return None
            if not self._lying_is_convincing(person, down_confidence) or not self._looks_like_a_drop(person, hip):
                return None
            self._fall_started = now

        if self._alerted or now - self._fall_started < confirm_seconds:
            return None
        if now - self._last_alert < self.cooldown_seconds:
            return None

        confidence = self._confidence(person)
        if confidence < confidence_threshold:
            return None

        self._alerted = True
        self._last_alert = now
        seconds = int(round(now - self._fall_started))
        return AlertEvent(
            alert_type=ALERT_FALL,
            confidence=round(confidence, 3),
            message=f"检测到疑似跌倒：人体由直立转为横躺，持续 {seconds} 秒未起身",
        )

    def _lying_is_convincing(self, person: PersonPose, down_confidence: float | None = None) -> bool:
        """确认「横躺」不是坐着或张开手臂造成的假象。

        关键点可用时以躯干角度为准；髋部被遮挡（例如坐在桌前）导致角度
        无法计算时，优先采用跌倒检测模型的 down 证据，否则要求宽高比
        明显偏大且人体框高度相比站立时明显变矮。
        """
        angle = torso_angle_deg(person)
        if angle is not None:
            return angle >= 70.0
        if down_confidence is not None and down_confidence >= self.down_confirm_confidence:
            return True
        if person.aspect < self.lying_aspect_without_angle:
            return False
        if self._baseline_height is not None and person.height > 0.75 * self._baseline_height:
            return False
        return True

    def _looks_like_a_drop(self, person: PersonPose, hip: tuple[float, float] | None) -> bool:
        if self._baseline_aspect is not None and person.aspect - self._baseline_aspect >= self.aspect_jump:
            return True
        if (
            hip is not None
            and self._baseline_hip_y is not None
            and self._baseline_height is not None
            and hip[1] - self._baseline_hip_y >= self.drop_ratio * self._baseline_height
        ):
            return True
        return self._baseline_aspect is None

    def _confidence(self, person: PersonPose) -> float:
        aspect_score = min(1.0, max(0.0, (person.aspect - 1.0) / 1.5))
        return min(1.0, 0.5 + 0.3 * person.confidence + 0.2 * aspect_score)
