"""视觉检测调试工具：在画面上叠加姿态与判定状态，便于调参和演示。

用法（在 monitor/ 目录下）：
    python vision_check.py                      # 本机摄像头
    python vision_check.py --source fall.mp4    # 播放录制视频（按原速）
    python vision_check.py --inactivity-seconds 60
    python vision_check.py --no-show --save checked.mp4
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from crea3_monitor.config import RuntimeConfig, load_settings  # noqa: E402
from crea3_monitor.judge.types import ALERT_FALL  # noqa: E402
from crea3_monitor.vision import VisionFrameResult, VisionPipeline  # noqa: E402

SKELETON = (
    (5, 6), (5, 7), (7, 9), (6, 8), (8, 10),
    (5, 11), (6, 12), (11, 12), (11, 13), (13, 15),
    (12, 14), (14, 16),
)
COLOR_OK = (80, 200, 80)
COLOR_ALERT = (60, 60, 220)
COLOR_TEXT = (240, 240, 240)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="视觉检测调试工具")
    parser.add_argument("--source", default="0", help="摄像头编号或视频文件路径")
    parser.add_argument("--inactivity-seconds", type=float, default=None, help="覆盖静止阈值（秒），便于短时间验证")
    parser.add_argument("--fall-confirm-seconds", type=float, default=None, help="覆盖跌倒确认时长（秒）")
    parser.add_argument("--detect-fps", type=float, default=None, help="覆盖检测频率")
    parser.add_argument("--save", default=None, help="把叠加后的画面写入视频文件")
    parser.add_argument("--no-show", action="store_true", help="不打开预览窗口（配合 --save 或纯日志）")
    parser.add_argument("--loop", action="store_true", help="视频文件播放结束后循环")
    return parser.parse_args()


def open_source(source: str) -> cv2.VideoCapture:
    cap = cv2.VideoCapture(int(source) if source.isdigit() else source)
    if not cap.isOpened():
        raise SystemExit(f"无法打开视频源：{source}")
    return cap


def draw_overlay(frame, result: VisionFrameResult | None, fps: float, threshold: float):
    annotated = frame.copy()
    if result is not None and result.person is not None:
        x1, y1, x2, y2 = (int(v) for v in result.person.bbox)
        color = COLOR_ALERT if result.posture == "lying" else COLOR_OK
        cv2.rectangle(annotated, (x1, y1), (x2, y2), color, 2)
        keypoints = result.person.keypoints
        scores = result.person.keypoint_scores
        for first, second in SKELETON:
            if scores[first] >= 0.3 and scores[second] >= 0.3:
                p1 = tuple(int(v) for v in keypoints[first])
                p2 = tuple(int(v) for v in keypoints[second])
                cv2.line(annotated, p1, p2, (200, 200, 60), 2)
        for index in range(len(keypoints)):
            if scores[index] >= 0.3:
                cv2.circle(annotated, tuple(int(v) for v in keypoints[index]), 3, (60, 180, 240), -1)

    if result is not None and result.down is not None:
        x1, y1, x2, y2 = (int(v) for v in result.down.bbox)
        cv2.rectangle(annotated, (x1, y1), (x2, y2), (0, 140, 255), 2)
        cv2.putText(
            annotated,
            f"DOWN {result.down.confidence:.2f}",
            (x1, max(16, y1 - 6)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (0, 140, 255),
            2,
            cv2.LINE_AA,
        )

    lines = ["NO PERSON", "POSTURE: -", "STILL: -", "SLEEP: -", "MOTION: -"]
    alert = False
    if result is not None:
        alert = bool(result.events) or result.posture == "lying"
        down_text = f"{result.down.confidence:.2f}" if result.down is not None else "-"
        lines = [
            f"PERSON: {'YES' if result.person is not None else 'NO'}",
            f"POSTURE: {result.posture}",
            f"DOWN: {down_text}",
            f"STILL: {result.inactive_seconds:.0f}s / {threshold:.0f}s",
            f"SLEEP: {'YES' if result.sleeping else 'NO'}",
            f"MOTION: {result.motion:.3f}  POSE: {'RUN' if result.ran_pose else 'SKIP'}",
        ]
    lines.append(f"FPS: {fps:.1f}")
    for index, text in enumerate(lines):
        y = 24 + index * 22
        cv2.putText(annotated, text, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(annotated, text, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.55, COLOR_ALERT if alert else COLOR_TEXT, 1, cv2.LINE_AA)
    return annotated


def main() -> int:
    args = parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S")
    settings = load_settings()
    config = RuntimeConfig()
    if args.fall_confirm_seconds is not None:
        config = replace(config, fall_confirm_seconds=max(1, int(round(args.fall_confirm_seconds))))
    detect_fps = args.detect_fps or settings.detect_fps
    inactivity_seconds = args.inactivity_seconds if args.inactivity_seconds is not None else config.inactivity_minutes * 60.0

    pipeline = VisionPipeline.from_settings(settings)
    pipeline.inactivity_seconds_override = inactivity_seconds
    cap = open_source(args.source)
    is_file = not args.source.isdigit()
    source_fps = cap.get(cv2.CAP_PROP_FPS) or 0
    if source_fps <= 1 or source_fps > 240:
        source_fps = 25.0

    writer = None
    if args.save:
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or 640
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or 480
        writer = cv2.VideoWriter(args.save, cv2.VideoWriter_fourcc(*"mp4v"), source_fps, (width, height))

    print(f"视频源：{args.source}（{source_fps:.0f} fps）  检测频率：{detect_fps} fps  静止阈值：{inactivity_seconds:.0f}s")
    print("按 q 或 Esc 退出。")
    detect_interval = 1.0 / detect_fps
    last_detect = 0.0
    last_frame_time = time.monotonic()
    fps = source_fps if is_file else 0.0
    result: VisionFrameResult | None = None
    frame_interval = 1.0 / source_fps if is_file else 0.0
    next_frame_at = time.monotonic()

    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                if is_file and args.loop:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    pipeline.prefilter.reset()
                    next_frame_at = time.monotonic()
                    continue
                break
            now = time.monotonic()
            if now - last_detect >= detect_interval:
                result = pipeline.process(frame, now=now, now_local=datetime.now(), config=config)
                last_detect = now
                for event in result.events:
                    prefix = "跌倒" if event.alert_type == ALERT_FALL else "静止"
                    print(f"[{datetime.now():%H:%M:%S}] 触发 {prefix}警报：{event.message}（置信度 {event.confidence:.2f}）")

            measured = now - last_frame_time
            if measured > 0:
                fps = 0.9 * fps + 0.1 * (1.0 / measured) if fps else 1.0 / measured
            last_frame_time = now
            annotated = draw_overlay(frame, result, fps, inactivity_seconds)
            if writer is not None:
                writer.write(annotated)
            if not args.no_show:
                cv2.imshow("crea3 vision check", annotated)
                if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                    break

            if is_file:
                next_frame_at += frame_interval
                delay = next_frame_at - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
                elif delay < -1.0:
                    next_frame_at = time.monotonic()
    finally:
        cap.release()
        pipeline.close()
        if writer is not None:
            writer.release()
        cv2.destroyAllWindows()
    return 0


if __name__ == "__main__":
    sys.exit(main())
