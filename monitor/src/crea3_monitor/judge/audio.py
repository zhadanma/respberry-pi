"""A-3 呼救/尖叫、A-4 异常声响判定。

连续 ``confirm_windows`` 个窗口超过阈值才报警，避免单帧噪声误报；
同类警报有冷却时间，防止持续声响反复发信。
"""

from __future__ import annotations

from ..detect.audio import AudioScores
from .types import ALERT_ABNORMAL_SOUND, ALERT_CRY, AlertEvent


class AudioJudge:
    def __init__(
        self,
        cry_threshold: float = 0.4,
        sound_threshold: float = 0.4,
        cry_confirm_windows: int = 2,
        sound_confirm_windows: int = 1,
        cooldown_seconds: float = 30.0,
    ) -> None:
        self.cry_threshold = cry_threshold
        self.sound_threshold = sound_threshold
        self.cry_confirm_windows = max(1, cry_confirm_windows)
        self.sound_confirm_windows = max(1, sound_confirm_windows)
        self.cooldown_seconds = cooldown_seconds
        self._streak = {ALERT_CRY: 0, ALERT_ABNORMAL_SOUND: 0}
        self._last_alert = {ALERT_CRY: float("-inf"), ALERT_ABNORMAL_SOUND: float("-inf")}

    def update(self, scores: AudioScores, now: float) -> list[AlertEvent]:
        events: list[AlertEvent] = []
        events.extend(
            self._check(
                ALERT_CRY,
                scores.cry,
                self.cry_threshold,
                self.cry_confirm_windows,
                now,
                "检测到呼救/尖叫声",
            )
        )
        events.extend(
            self._check(
                ALERT_ABNORMAL_SOUND,
                scores.abnormal_sound,
                self.sound_threshold,
                self.sound_confirm_windows,
                now,
                "检测到疑似玻璃碎裂/撞击声",
            )
        )
        return events

    def reset(self) -> None:
        self._streak = {ALERT_CRY: 0, ALERT_ABNORMAL_SOUND: 0}
        self._last_alert = {ALERT_CRY: float("-inf"), ALERT_ABNORMAL_SOUND: float("-inf")}

    def _check(
        self,
        alert_type: str,
        score: float,
        threshold: float,
        confirm_windows: int,
        now: float,
        message: str,
    ) -> list[AlertEvent]:
        if score < threshold:
            self._streak[alert_type] = 0
            return []

        self._streak[alert_type] += 1
        if self._streak[alert_type] < confirm_windows:
            return []
        if now - self._last_alert[alert_type] < self.cooldown_seconds:
            return []

        self._streak[alert_type] = 0
        self._last_alert[alert_type] = now
        return [
            AlertEvent(
                alert_type=alert_type,
                confidence=round(min(1.0, max(0.0, score)), 3),
                message=message,
            )
        ]
