"""异常事件类型：判定模块的输出，由上层负责上报与落盘。"""

from __future__ import annotations

from dataclasses import dataclass

ALERT_FALL = "fall"
ALERT_INACTIVITY = "inactivity"
ALERT_CRY = "cry"
ALERT_ABNORMAL_SOUND = "abnormal_sound"


@dataclass(frozen=True)
class AlertEvent:
    alert_type: str
    confidence: float
    message: str
