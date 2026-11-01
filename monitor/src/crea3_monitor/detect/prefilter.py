"""帧差运动预筛：画面没有变化时跳过姿态推理，节省算力。

只回答「这一帧相对上一帧有没有明显变化」，不判断人在不在。
无人或静止时由调用方的心跳机制定期补跑一次姿态模型，确认在场状态。
"""

from __future__ import annotations

import cv2
import numpy as np


class MotionPrefilter:
    def __init__(
        self,
        width: int = 64,
        height: int = 48,
        pixel_threshold: int = 15,
        changed_ratio: float = 0.01,
    ) -> None:
        self._size = (width, height)
        self.pixel_threshold = pixel_threshold
        self.changed_ratio = changed_ratio
        self._prev: np.ndarray | None = None

    def update(self, frame: np.ndarray) -> tuple[bool, float]:
        """返回 (是否判为有运动, 变化像素占比)。"""
        small = cv2.resize(frame, self._size, interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        previous, self._prev = self._prev, gray
        if previous is None:
            return True, 1.0
        diff = cv2.absdiff(gray, previous)
        changed = float(np.count_nonzero(diff > self.pixel_threshold)) / diff.size
        return changed >= self.changed_ratio, changed

    def reset(self) -> None:
        self._prev = None
