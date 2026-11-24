"""跌倒检测模型：直接识别画面中的 down（倒地）目标。

与姿态模型互补：关键点被遮挡、躯干角度不可信时，用该模型的检测结果
作为「横躺」的第二证据。只提供证据，是否报警仍由 FallJudge 的时序规则决定。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np

logger = logging.getLogger(__name__)

# 与训练时 data/yolo_falldown/dataset.yaml 保持一致：0=person, 1=down
DOWN_CLASS_INDEX = 1


@dataclass(frozen=True)
class DownDetection:
    bbox: tuple[float, float, float, float]  # x1, y1, x2, y2
    confidence: float


class DownDetector:
    def __init__(
        self,
        model_path: str | Path,
        imgsz: int = 640,
        confidence: float = 0.5,
        device: str = "cpu",
        class_index: int = DOWN_CLASS_INDEX,
    ) -> None:
        from ultralytics import YOLO

        path = Path(model_path)
        if not path.is_file():
            raise FileNotFoundError(f"跌倒检测模型不存在：{path}")
        self._model = YOLO(str(path))
        self.imgsz = imgsz
        self.confidence = confidence
        self.device = device
        self.class_index = class_index
        self._model.predict(np.zeros((imgsz, imgsz, 3), np.uint8), imgsz=imgsz, verbose=False, device=device)
        logger.info("跌倒检测模型已加载：%s（imgsz=%s, conf=%.2f）", path, imgsz, confidence)

    def detect(self, frame: np.ndarray) -> list[DownDetection]:
        results = self._model.predict(
            frame,
            imgsz=self.imgsz,
            conf=self.confidence,
            classes=[self.class_index],
            verbose=False,
            device=self.device,
        )
        result = results[0]
        if result.boxes is None or len(result.boxes) == 0:
            return []
        boxes = result.boxes.xyxy.cpu().numpy()
        confidences = result.boxes.conf.cpu().numpy()
        return [
            DownDetection(bbox=tuple(float(v) for v in box), confidence=float(conf))
            for box, conf in zip(boxes, confidences)
        ]

    def close(self) -> None:
        self._model = None
