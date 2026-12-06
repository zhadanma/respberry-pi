"""音频标定工具：分析 WAV 文件或实时麦克风，输出呼救/异常声响分数分布。

用法（monitor/ 目录下）：
    python audio_check.py --file scream.wav --file glass.wav
    python audio_check.py --mic 10
    python audio_check.py --file glass.wav --verbose
"""

from __future__ import annotations

import argparse
import sys
import time
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from crea3_monitor.config import load_settings  # noqa: E402
from crea3_monitor.detect.audio import SlidingWindow, YamnetAudioDetector  # noqa: E402

TARGET_RATE = 16000


def load_wav(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as handle:
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        rate = handle.getframerate()
        frames = handle.readframes(handle.getnframes())

    if width == 2:
        data = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 4:
        data = np.frombuffer(frames, dtype="<i4").astype(np.float32) / 2147483648.0
    elif width == 1:
        data = (np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    else:
        raise ValueError(f"不支持的采样位宽：{width * 8} bit")

    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    return resample(data, rate, TARGET_RATE).astype(np.float32), rate


def resample(signal: np.ndarray, source_rate: int, target_rate: int) -> np.ndarray:
    if source_rate == target_rate:
        return signal
    duration = signal.size / source_rate
    target_length = max(1, int(round(duration * target_rate)))
    source_times = np.arange(signal.size) / source_rate
    target_times = np.arange(target_length) / target_rate
    return np.interp(target_times, source_times, signal).astype(np.float32)


def percentile(values: list[float], q: float) -> float:
    return float(np.percentile(values, q)) if values else 0.0


def print_summary(name: str, duration: float, scores, threshold: float) -> None:
    cries = [score.cry for score in scores]
    abnormal = [score.abnormal_sound for score in scores]
    cry_hits = sum(value >= threshold for value in cries)
    abnormal_hits = sum(value >= threshold for value in abnormal)
    best = max(range(len(scores)), key=lambda index: max(scores[index].cry, scores[index].abnormal_sound)) if scores else 0

    print(f"\n[{name}] 时长 {duration:.1f}s，窗口 {len(scores)} 个")
    print(f"  呼救   max={max(cries, default=0):.3f}  mean={percentile(cries, 50):.3f}  p95={percentile(cries, 95):.3f}  超阈值 {cry_hits}/{len(scores)}")
    print(f"  异常声 max={max(abnormal, default=0):.3f}  mean={percentile(abnormal, 50):.3f}  p95={percentile(abnormal, 95):.3f}  超阈值 {abnormal_hits}/{len(scores)}")
    if scores:
        top = scores[best].top[0] if scores[best].top else ("-", 0.0)
        print(f"  最高窗口 top1：{top[0]}（{top[1]:.3f}）")


def analyze_file(detector: YamnetAudioDetector, path: Path, hop_seconds: float, threshold: float, verbose: bool) -> None:
    signal, source_rate = load_wav(path)
    windows = SlidingWindow(detector.window_samples, int(hop_seconds * TARGET_RATE)).push(signal)
    scores = []
    for index, window in enumerate(windows):
        score = detector.score(window)
        scores.append(score)
        if verbose:
            top = score.top[0] if score.top else ("-", 0.0)
            print(f"  t={index * hop_seconds:5.1f}s  cry={score.cry:.3f}  abnormal={score.abnormal_sound:.3f}  top={top[0]}({top[1]:.2f})")
    print_summary(f"{path.name}  ({source_rate}Hz→16kHz)", len(signal) / TARGET_RATE, scores, threshold)


def analyze_mic(detector: YamnetAudioDetector, seconds: float, hop_seconds: float, threshold: float, verbose: bool) -> None:
    from crea3_monitor.capture import create_microphone

    settings = load_settings()
    microphone = create_microphone(settings)
    window = SlidingWindow(detector.window_samples, int(hop_seconds * TARGET_RATE))
    microphone.start()
    print(f"开始采集 {seconds:.0f} 秒，请对麦克风发出目标声音…")
    scores = []
    started = time.monotonic()
    try:
        while time.monotonic() - started < seconds:
            block = microphone.read(timeout=1.0)
            if block is None:
                continue
            for chunk in window.push(block):
                score = detector.score(chunk)
                scores.append(score)
                if verbose:
                    top = score.top[0] if score.top else ("-", 0.0)
                    print(f"  t={time.monotonic() - started:5.1f}s  cry={score.cry:.3f}  abnormal={score.abnormal_sound:.3f}  top={top[0]}({top[1]:.2f})")
    finally:
        microphone.close()
    print_summary("实时麦克风", seconds, scores, threshold)


def main() -> int:
    parser = argparse.ArgumentParser(description="YAMNet 音频分数标定工具")
    parser.add_argument("--file", action="append", default=[], help="待分析 WAV，可重复")
    parser.add_argument("--mic", type=float, default=None, help="实时麦克风采集秒数")
    parser.add_argument("--hop", type=float, default=0.5, help="窗口步进（秒）")
    parser.add_argument("--threshold", type=float, default=0.4, help="统计超阈值窗口数")
    parser.add_argument("--verbose", action="store_true", help="逐窗口打印")
    args = parser.parse_args()

    if not args.file and args.mic is None:
        parser.error("至少指定 --file 或 --mic")

    settings = load_settings()
    detector = YamnetAudioDetector(
        settings.yamnet_model_path,
        settings.yamnet_class_map_path,
        settings.audio_sample_rate,
    )
    try:
        for item in args.file:
            analyze_file(detector, Path(item), args.hop, args.threshold, args.verbose)
        if args.mic is not None:
            analyze_mic(detector, args.mic, args.hop, args.threshold, args.verbose)
    finally:
        detector.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
