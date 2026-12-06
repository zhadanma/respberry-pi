"""主调度：串联采集、推流、视觉检测、上报与配置轮询。"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime

import cv2
import numpy as np

from .buffer import OfflineQueue
from .capture import MicrophoneSource, create_camera, create_microphone
from .comm import Delivery, PcClient
from .config import ConfigManager, Settings
from .detect.audio import SlidingWindow, YamnetAudioDetector
from .judge.audio import AudioJudge
from .judge.types import AlertEvent
from .mail import MailSender, create_mail_sender
from .stream import FrameHub, create_app, start_server
from .vision import VisionFrameResult, VisionPipeline

logger = logging.getLogger(__name__)


class MonitorApp:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.config = ConfigManager()
        self.hub = FrameHub()
        self.outbox = self._create_outbox()
        self.client = PcClient(
            base_url=settings.pc_base_url,
            token=settings.api_token,
            device_id=settings.device_id,
            timeout=settings.http_timeout_seconds,
            outbox=self.outbox,
        )
        self.mail: MailSender | None = create_mail_sender(settings)
        self.camera = create_camera(settings)
        self.vision = self._create_vision()
        self.audio_detector: YamnetAudioDetector | None = None
        self.audio_judge: AudioJudge | None = None
        self.audio_windows: SlidingWindow | None = None
        self.microphone: MicrophoneSource | None = None
        self._init_audio()
        self._latest_frame: np.ndarray | None = None
        self._latest_frame_at = 0.0
        self._frame_lock = threading.Lock()
        self._vision_failures = 0
        self._last_vision_log = 0.0
        self._last_posture: str | None = None
        self._stop = threading.Event()
        self._workers: list[threading.Thread] = []

    def _create_vision(self) -> VisionPipeline | None:
        if not self.settings.vision_enabled:
            logger.info("视觉检测未启用（VISION_ENABLED=false）")
            return None
        try:
            return VisionPipeline.from_settings(self.settings)
        except Exception as exc:
            logger.error("视觉检测初始化失败，将以纯推流模式运行：%s", exc)
            return None

    def _create_outbox(self) -> OfflineQueue | None:
        if not self.settings.offline_buffer_enabled:
            logger.info("离线缓冲未启用（OFFLINE_BUFFER_ENABLED=false）")
            return None
        try:
            queue = OfflineQueue(
                self.settings.offline_buffer_path,
                max_rows=self.settings.offline_buffer_max_rows,
            )
        except Exception as exc:
            logger.error("离线缓冲初始化失败，将不做断网补传：%s", exc)
            return None
        logger.info("离线缓冲已启用：%s（待补传 %s 条）", queue.path, queue.count())
        return queue

    def _init_audio(self) -> None:
        if not self.settings.audio_enabled:
            logger.info("音频检测未启用（AUDIO_ENABLED=false）")
            return
        try:
            detector = YamnetAudioDetector(
                self.settings.yamnet_model_path,
                self.settings.yamnet_class_map_path,
                sample_rate=self.settings.audio_sample_rate,
            )
            hop_samples = int(self.settings.audio_hop_seconds * self.settings.audio_sample_rate)
            windows = SlidingWindow(detector.window_samples, hop_samples)
            microphone = create_microphone(self.settings)
        except Exception as exc:
            logger.error("音频检测初始化失败，将不启用音频：%s", exc)
            return

        self.audio_detector = detector
        self.audio_windows = windows
        self.microphone = microphone
        self.audio_judge = AudioJudge(
            cry_threshold=self.settings.audio_cry_threshold,
            sound_threshold=self.settings.audio_sound_threshold,
            cry_confirm_windows=self.settings.audio_cry_confirm_windows,
            sound_confirm_windows=self.settings.audio_sound_confirm_windows,
            cooldown_seconds=self.settings.audio_cooldown_seconds,
        )

    def run(self) -> None:
        if self.settings.api_token == "change-me":
            logger.warning("API_TOKEN 仍是默认值 change-me，请与 PC 端一起修改")

        self.camera.start()
        app = create_app(self.hub, self.settings.api_token)
        server = start_server(app, self.settings.monitor_host, self.settings.monitor_port)

        logger.info("监控端启动：device_id=%s PC=%s", self.settings.device_id, self.settings.pc_base_url)
        logger.info("当前配置：%s", self.config.describe())

        self._spawn(self._config_loop, "config-poller")
        self._spawn(self._report_loop, "reporter")
        if self.outbox is not None:
            self._spawn(self._outbox_loop, "outbox")
        self._spawn(server.serve_forever, "mjpeg-server")
        if self.microphone is not None:
            try:
                self.microphone.start()
            except Exception as exc:
                logger.error("麦克风启动失败，音频检测停用：%s", exc)
                self.microphone = None
            else:
                self._spawn(self._audio_loop, "audio")
        if self.vision is not None:
            self._spawn(self._vision_loop, "vision")

        try:
            self._frame_loop()
        except KeyboardInterrupt:
            logger.info("收到中断，正在退出…")
        finally:
            self._shutdown(server)

    def send_demo_alert(self) -> bool:
        logger.info("发送一条演示警报…")
        report = self.client.send_report("normal", "演示前的连通性检查")
        alert = self.client.send_alert(
            alert_type="fall",
            confidence=0.88,
            message="演示警报：检测到跌倒（阶段一假数据）",
        )
        return report is Delivery.SENT and alert is Delivery.SENT

    def _frame_loop(self) -> None:
        interval = 1.0 / self.settings.video_fps
        encode_params = [cv2.IMWRITE_JPEG_QUALITY, self.settings.video_jpeg_quality]
        frames = 0
        last_log = time.monotonic()
        while not self._stop.is_set():
            started = time.monotonic()
            frame = self.camera.read()
            if frame is None:
                logger.warning("取帧失败，0.5 秒后重试")
                self._stop.wait(0.5)
                continue
            with self._frame_lock:
                self._latest_frame = frame
                self._latest_frame_at = time.monotonic()
            ok, buffer = cv2.imencode(".jpg", frame, encode_params)
            if ok:
                self.hub.publish(buffer.tobytes())
                frames += 1
            elapsed = time.monotonic() - started
            self._stop.wait(max(0.0, interval - elapsed))

            now = time.monotonic()
            if now - last_log >= 60:
                logger.info("采集正常：近 %d 秒 %d 帧（目标 %d fps）", int(now - last_log), frames, self.settings.video_fps)
                frames = 0
                last_log = now

    def _vision_loop(self) -> None:
        interval = 1.0 / self.settings.detect_fps
        while not self._stop.is_set():
            started = time.monotonic()
            with self._frame_lock:
                frame = self._latest_frame
                frame_at = self._latest_frame_at
            if frame is None or started - frame_at > 2.0:
                # 摄像头断流时不要用陈旧帧继续累计静止时间
                self.vision.reset()
            else:
                try:
                    result = self.vision.process(
                        frame,
                        now=started,
                        now_local=datetime.now(),
                        config=self.config.snapshot(),
                    )
                except Exception as exc:  # 单帧异常不能拖垮整个监控端
                    if self._vision_failures == 0 or self._vision_failures % 50 == 0:
                        logger.exception("视觉检测异常（继续运行）：%s", exc)
                    self._vision_failures += 1
                else:
                    if self._vision_failures:
                        logger.info("视觉检测已恢复（此前连续异常 %s 次）", self._vision_failures)
                        self._vision_failures = 0
                    self._handle_vision(result)
            self._stop.wait(max(0.0, interval - (time.monotonic() - started)))

    def _audio_loop(self) -> None:
        assert self.microphone is not None
        assert self.audio_detector is not None
        assert self.audio_judge is not None
        assert self.audio_windows is not None
        failures = 0
        last_log = 0.0
        while not self._stop.is_set():
            block = self.microphone.read(timeout=1.0)
            if block is None:
                # 采集停顿时清空窗口，避免把前后两段音频拼在一起
                self.audio_windows.reset()
                continue
            try:
                for window in self.audio_windows.push(block):
                    scores = self.audio_detector.score(window)
                    for event in self.audio_judge.update(scores, time.monotonic()):
                        self._dispatch_alert(event)
                    now = time.monotonic()
                    if now - last_log >= 60:
                        top = f"{scores.top[0][0]}({scores.top[0][1]:.2f})" if scores.top else "-"
                        logger.info(
                            "音频状态：呼救=%.2f 异常声响=%.2f 最高类=%s",
                            scores.cry,
                            scores.abnormal_sound,
                            top,
                        )
                        last_log = now
            except Exception as exc:  # 单块异常不能拖垮监控端
                failures += 1
                if failures == 1 or failures % 50 == 0:
                    logger.exception("音频检测异常（继续运行）：%s", exc)
            else:
                failures = 0

    def _handle_vision(self, result: VisionFrameResult) -> None:
        for event in result.events:
            self._dispatch_alert(event)

        if result.posture != self._last_posture:
            logger.info(
                "姿态变化：%s（人物=%s）",
                result.posture,
                "有" if result.person is not None else "无",
            )
            self._last_posture = result.posture

        now = time.monotonic()
        if result.ran_pose and now - self._last_vision_log >= 60:
            logger.info(
                "视觉状态：人物=%s 姿态=%s 静止=%.0f 秒 睡眠时段=%s",
                "有" if result.person is not None else "无",
                result.posture,
                result.inactive_seconds,
                "是" if result.sleeping else "否",
            )
            self._last_vision_log = now

    def _dispatch_alert(self, event: AlertEvent) -> None:
        logger.warning("检测到异常：%s（置信度 %.2f）", event.message, event.confidence)
        if self.mail is not None:
            self.mail.send_alert(
                self.settings.device_id,
                event.alert_type,
                event.confidence,
                event.message,
                _now_iso(),
            )
        if self.client.send_alert(event.alert_type, event.confidence, event.message) is Delivery.SENT:
            logger.info("警报已上报 PC：type=%s", event.alert_type)
        elif self.outbox is not None:
            logger.warning("警报已进入离线队列，网络恢复后补传：type=%s", event.alert_type)
        else:
            logger.error("警报上报失败：type=%s", event.alert_type)

    def _report_loop(self) -> None:
        last_sent = 0.0
        while not self._stop.is_set():
            interval = self.config.snapshot().report_interval_seconds
            now = time.monotonic()
            if now - last_sent >= interval:
                if self.client.send_report("normal", "系统运行正常") is Delivery.SENT:
                    logger.info("状态报告已上报（周期 %ss）", interval)
                elif self.outbox is not None:
                    logger.warning("状态报告已进入离线队列，网络恢复后补传（周期 %ss）", interval)
                else:
                    logger.error("状态报告上报失败（周期 %ss）", interval)
                if self.mail is not None and self.settings.mail_report_enabled:
                    self.mail.send_report(
                        self.settings.device_id,
                        "normal",
                        "系统运行正常",
                        _now_iso(),
                    )
                last_sent = now
            self._stop.wait(0.5)

    def _outbox_loop(self) -> None:
        assert self.outbox is not None
        interval = self.settings.offline_buffer_flush_seconds
        failures = 0
        while not self._stop.is_set():
            try:
                sent = self.client.flush_outbox()
            except Exception as exc:  # 单次补传异常不能拖垮监控端
                failures += 1
                if failures == 1 or failures % 12 == 0:
                    logger.exception("离线队列补传异常（继续运行）：%s", exc)
            else:
                pending = self.outbox.count()
                if sent:
                    logger.info("离线队列补传成功：%s 条，剩余 %s 条", sent, pending)
                    failures = 0
                elif pending:
                    failures += 1
                    if failures == 1 or failures % 12 == 0:
                        logger.warning("离线队列待补传 %s 条（网络仍未恢复）", pending)
                else:
                    failures = 0
            self._stop.wait(interval)

    def _config_loop(self) -> None:
        while not self._stop.is_set():
            payload = self.client.fetch_config()
            if payload is not None and self.config.apply(payload):
                logger.info("配置已更新：%s", self.config.describe())
            self._stop.wait(self.settings.config_poll_seconds)

    def _spawn(self, target, name: str) -> None:
        thread = threading.Thread(target=target, name=name, daemon=True)
        thread.start()
        self._workers.append(thread)

    def _shutdown(self, server) -> None:
        self._stop.set()
        self.hub.close()
        server.shutdown()
        self.camera.close()
        if self.vision is not None:
            self.vision.close()
        if self.microphone is not None:
            self.microphone.close()
        if self.audio_detector is not None:
            self.audio_detector.close()
        if self.mail is not None:
            self.mail.close()
        self.client.close()
        if self.outbox is not None:
            self.outbox.close()
        for thread in self._workers:
            thread.join(timeout=2.0)
        logger.info("监控端已退出（%s）", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")
