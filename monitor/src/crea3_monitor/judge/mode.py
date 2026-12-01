"""视觉/音频模式切换（Proposal P3）。

规则：人在画面内走视觉判定；连续 N 秒没看到人，才启用音频判定。
避免双通道并行导致的误报（人在画面里拍手触发异常声响、
人正常说话触发呼救等）。

线程模型：视觉线程调用 person_seen() 写入，
音频线程调用 audio_enabled() 读取，用锁保护。
"""

from __future__ import annotations

import threading
import time

DEFAULT_AUDIO_FALLBACK_SECONDS = 10.0  # 连续多久没看到人切到音频模式


class DetectionMode:
    """检测模式管理器：vision（人在画面）/ audio（人不在画面）。"""

    def __init__(self, audio_fallback_seconds: float = DEFAULT_AUDIO_FALLBACK_SECONDS) -> None:
        self.audio_fallback_seconds = audio_fallback_seconds
        self._lock = threading.Lock()
        self._last_person_seen: float | None = None  # None = 启动以来从未看到人

    def person_seen(self, now: float | None = None) -> None:
        """视觉线程每次检测到人时调用。"""
        now = now if now is not None else time.monotonic()
        with self._lock:
            self._last_person_seen = now

    def audio_enabled(self, now: float | None = None) -> bool:
        """音频判定是否启用：从未看到人，或人已离开画面超过阈值。"""
        now = now if now is not None else time.monotonic()
        with self._lock:
            if self._last_person_seen is None:
                return True
            return now - self._last_person_seen >= self.audio_fallback_seconds

    @property
    def mode(self) -> str:
        return "audio" if self.audio_enabled() else "vision"
