"""YOLO 姿态推理：帧 → 人体框 + 17 个关键点。

只做推理，不做业务判断；跌倒 / 静止规则在 judge/ 中实现。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np

logger = logging.getLogger(__name__)

# COCO-17 关键点索引
LEFT_SHOULDER = 5
RIGHT_SHOULDER = 6
LEFT_HIP = 11
RIGHT_HIP = 12

KEYPOINT_COUNT = 17


@dataclass(frozen=True)
class PersonPose:
    """一个人的姿态检测结果（像素坐标，原点在左上角）。"""

    bbox: tuple[float, float, float, float]  # x1, y1, x2, y2
    confidence: float
    keypoints: np.ndarray  # (17, 2)
    keypoint_scores: np.ndarray  # (17,)

    @property
    def width(self) -> float:
        return max(1.0, self.bbox[2] - self.bbox[0])

    @property
    def height(self) -> float:
        return max(1.0, self.bbox[3] - self.bbox[1])

    @property
    def aspect(self) -> float:
        """宽高比：站立约 0.3~0.6，横躺通常 > 1.2。"""
        return self.width / self.height

    @property
    def area(self) -> float:
        return self.width * self.height


class PoseDetector:
    """对单帧运行 YOLO 姿态模型，返回画面中所有人（按面积从大到小）。"""

    def __init__(
        self,
        model_path: str | Path,
        imgsz: int = 640,
        person_conf: float = 0.35,
        device: str = "cpu",
    ) -> None:
        from ultralytics import YOLO

        path = Path(model_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._model = YOLO(str(path))
        self.imgsz = imgsz
        self.person_conf = person_conf
        self.device = device
        # 首次推理包含初始化开销，先跑一次空帧预热
        self._model.predict(np.zeros((imgsz, imgsz, 3), np.uint8), imgsz=imgsz, verbose=False, device=device)
        logger.info("姿态模型已加载：%s（imgsz=%s, conf=%.2f）", path, imgsz, person_conf)

    def detect(self, frame: np.ndarray) -> list[PersonPose]:
        results = self._model.predict(
            frame,
            imgsz=self.imgsz,
            conf=self.person_conf,
            verbose=False,
            device=self.device,
        )
        result = results[0]
        if result.boxes is None or result.keypoints is None or len(result.boxes) == 0:
            return []

        boxes = result.boxes.xyxy.cpu().numpy()
        confidences = result.boxes.conf.cpu().numpy()
        keypoints = result.keypoints.xy.cpu().numpy()
        scores = result.keypoints.conf
        if scores is None:
            scores = np.ones(keypoints.shape[:2], dtype=np.float32)
        else:
            scores = scores.cpu().numpy()

        persons = [
            PersonPose(
                bbox=tuple(float(v) for v in box),
                confidence=float(conf),
                keypoints=keypoints[index],
                keypoint_scores=scores[index],
            )
            for index, (box, conf) in enumerate(zip(boxes, confidences))
        ]
        persons.sort(key=lambda person: person.area, reverse=True)
        return persons

    def close(self) -> None:
        """释放模型（ultralytics 无显式接口，交给 GC）。"""
        self._model = None
