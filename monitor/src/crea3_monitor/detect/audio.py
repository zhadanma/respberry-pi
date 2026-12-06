"""YAMNet 音频事件检测：把 16kHz 波形窗口映射为呼救/异常声响分数。

模型使用 MediaPipe 官方 YAMNet TFLite（输入固定 15600 采样点 ≈ 0.975 秒），
类别名从 yamnet_class_map.csv 读取，按 AudioSet display_name 匹配目标类别。
"""

from __future__ import annotations

import csv
import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np

logger = logging.getLogger(__name__)

# AudioSet 类别名（对应 YAMNet class map 的 display_name）
CRY_CLASSES = ("Screaming", "Shout", "Yell", "Crying, sobbing", "Whimper", "Groan")
ABNORMAL_SOUND_CLASSES = (
    "Glass",
    "Shatter",
    "Breaking",
    "Smash, crash",
    "Bang",
    "Thump, thud",
    "Slam",
)


@dataclass(frozen=True)
class AudioScores:
    cry: float
    abnormal_sound: float
    top: tuple[tuple[str, float], ...] = ()


class SlidingWindow:
    """把连续音频块切成固定长度、按 hop 滑动的窗口。"""

    def __init__(self, window_samples: int, hop_samples: int) -> None:
        if window_samples <= 0:
            raise ValueError("window_samples 必须大于 0")
        self.window_samples = window_samples
        self.hop_samples = max(1, min(hop_samples, window_samples))
        self._buffer = np.zeros(0, dtype=np.float32)

    def push(self, block: np.ndarray) -> list[np.ndarray]:
        block = np.asarray(block, dtype=np.float32).reshape(-1)
        if block.size == 0:
            return []
        self._buffer = np.concatenate([self._buffer, block])
        windows: list[np.ndarray] = []
        while self._buffer.size >= self.window_samples:
            windows.append(self._buffer[: self.window_samples].copy())
            self._buffer = self._buffer[self.hop_samples :]
        return windows

    def reset(self) -> None:
        self._buffer = np.zeros(0, dtype=np.float32)


class YamnetAudioDetector:
    def __init__(
        self,
        model_path: str | Path,
        class_map_path: str | Path,
        sample_rate: int = 16000,
    ) -> None:
        from ai_edge_litert.interpreter import Interpreter

        model = Path(model_path)
        class_map = Path(class_map_path)
        if not model.is_file():
            raise FileNotFoundError(
                f"YAMNet 模型不存在：{model}（可从 MediaPipe 官方地址下载 yamnet.tflite）"
            )
        if not class_map.is_file():
            raise FileNotFoundError(f"YAMNet 类别表不存在：{class_map}")

        with class_map.open(encoding="utf-8") as handle:
            self.names = [row["display_name"] for row in csv.DictReader(handle)]

        self.sample_rate = sample_rate
        self._interpreter = Interpreter(model_path=str(model))
        self._interpreter.allocate_tensors()
        input_detail = self._interpreter.get_input_details()[0]
        output_detail = self._interpreter.get_output_details()[0]
        self._input_index = input_detail["index"]
        self._output_index = output_detail["index"]
        self._input_shape = input_detail["shape"]
        self.window_samples = int(np.prod(self._input_shape))

        self._cry_indices = self._resolve(CRY_CLASSES)
        self._abnormal_indices = self._resolve(ABNORMAL_SOUND_CLASSES)
        if not self._cry_indices:
            logger.warning("YAMNet 类别表中没有呼救相关类别，A-3 将不会触发")
        if not self._abnormal_indices:
            logger.warning("YAMNet 类别表中没有异常声响类别，A-4 将不会触发")

        # 预热，避免首个窗口包含初始化开销
        self._interpreter.set_tensor(self._input_index, np.zeros(self._input_shape, dtype=np.float32))
        self._interpreter.invoke()
        logger.info(
            "YAMNet 已加载：%s（窗口 %.2f 秒）",
            model,
            self.window_samples / self.sample_rate,
        )

    def _resolve(self, names: tuple[str, ...]) -> list[int]:
        indices = [index for index, name in enumerate(self.names) if name in names]
        missing = set(names) - {self.names[index] for index in indices}
        if missing:
            logger.warning("YAMNet 类别表缺少：%s", "、".join(sorted(missing)))
        return indices

    def score(self, waveform: np.ndarray) -> AudioScores:
        wav = np.asarray(waveform, dtype=np.float32).reshape(-1)
        if wav.size < self.window_samples:
            wav = np.pad(wav, (0, self.window_samples - wav.size))
        elif wav.size > self.window_samples:
            wav = wav[-self.window_samples :]

        self._interpreter.set_tensor(self._input_index, wav.reshape(self._input_shape))
        self._interpreter.invoke()
        scores = self._interpreter.get_tensor(self._output_index).reshape(-1)

        cry = max((float(scores[index]) for index in self._cry_indices), default=0.0)
        abnormal = max((float(scores[index]) for index in self._abnormal_indices), default=0.0)
        top_indices = np.argsort(scores)[-3:][::-1]
        top = tuple((self.names[index], float(scores[index])) for index in top_indices)
        return AudioScores(cry=cry, abnormal_sound=abnormal, top=top)

    def close(self) -> None:
        self._interpreter = None
