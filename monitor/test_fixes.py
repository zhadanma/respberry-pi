"""本次代码审查修复 + 新功能的回归测试。

覆盖：
1. AudioHub 订阅/发布（修复前 threading.Queue 崩溃）
2. head_y 取最高置信度头部点 + 兜底
3. 跌倒警报冷却
4. 视觉/音频模式切换 DetectionMode
5. 定期报告邮件接口（未配置时安全跳过）
6. Settings 新增 report_email_seconds
"""

import sys
import os
import time
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

from crea3_monitor.stream.stream_server import AudioHub, FrameHub
from crea3_monitor.detect.vision import PersonPose
from crea3_monitor.judge.fall import FallDetector
from crea3_monitor.judge.mode import DetectionMode
from crea3_monitor.mail.notifier import MailNotifier, MailConfig
from crea3_monitor.config.settings import load_settings


def _make_person(bbox, head_y=50, head_conf=0.9):
    kpts = np.zeros((17, 3), dtype=np.float32)
    kpts[:, 0] = (bbox[0] + bbox[2]) / 2
    kpts[:, 1] = head_y
    kpts[:, 2] = head_conf
    return PersonPose(bbox=bbox, keypoints=kpts, confidence=0.9)


def test_audio_hub():
    print("测试 1：AudioHub 订阅/发布（原 threading.Queue 崩溃点）")
    hub = AudioHub()
    q = hub.subscribe()  # 修复前这里直接 AttributeError
    block = np.zeros(8000, dtype=np.float32)
    hub.publish(block)
    data = q.get_nowait()
    assert len(data) == 8000 * 4, "float32 字节数不对"
    # 塞满队列验证丢旧保新逻辑
    for _ in range(40):
        hub.publish(block)
    assert q.qsize() <= 32, "队列应该被限制在32以内"
    hub.unsubscribe(q)
    hub.publish(block)  # 无订阅者时不应报错
    print("  ✅ 通过")


def test_head_y():
    print("测试 2：head_y 取最高置信度头部点")
    # 鼻子置信度0（侧脸），左耳置信度0.9
    p = _make_person((100, 50, 140, 350), head_y=999, head_conf=0.0)
    p.keypoints[0] = [10, 10, 0.0]     # 鼻子：不可信
    p.keypoints[3] = [20, 80, 0.9]     # 左耳：可信，y=80
    assert p.head_y == 80.0, f"应取左耳y=80，实际{p.head_y}"
    # 全部头部点不可信 → 兜底 bbox 顶边
    p2 = _make_person((100, 50, 140, 350), head_conf=0.0)
    assert p2.head_y == 50.0, f"应兜底bbox顶边y=50，实际{p2.head_y}"
    print("  ✅ 通过")


def test_fall_cooldown():
    print("测试 3：跌倒警报冷却")
    det = FallDetector(fall_confirm_seconds=1, cooldown_seconds=60)
    fallen = _make_person((50, 200, 350, 250), head_y=210)
    base = 1000.0
    # 第一次确认
    assert not det.update([fallen], timestamp=base)
    assert det.update([fallen], timestamp=base + 1.5), "持续1.5秒应确认跌倒"
    # 冷却期内持续倒地：不应再报
    alerts = [det.update([fallen], timestamp=base + t) for t in (3, 5, 10, 30)]
    assert not any(alerts), "冷却期内不应重复报警"
    # 冷却结束后：倒地状态持续满足确认时长，下一次更新即再次报警
    assert det.update([fallen], timestamp=base + 62), "冷却结束后应能再次报警"
    print("  ✅ 通过")


def test_detection_mode():
    print("测试 4：视觉/音频模式切换")
    mode = DetectionMode(audio_fallback_seconds=10)
    base = 1000.0
    # 从未看到人 → 音频模式
    assert mode.audio_enabled(now=base), "启动无人应启用音频"
    # 看到人 → 视觉模式，音频挂起
    mode.person_seen(now=base)
    assert not mode.audio_enabled(now=base + 5), "人在画面5秒内音频应挂起"
    # 人离开超过10秒 → 切回音频
    assert mode.audio_enabled(now=base + 11), "离开10秒后应切回音频"
    # 人回来 → 立刻切回视觉
    mode.person_seen(now=base + 12)
    assert not mode.audio_enabled(now=base + 12.5)
    # mode 属性走真实时钟：刚看到人 → vision；20秒前看到人 → audio
    real = time.monotonic()
    mode.person_seen(now=real)
    assert mode.mode == "vision"
    mode.person_seen(now=real - 20)
    assert mode.mode == "audio"
    print("  ✅ 通过")


def test_periodic_report():
    print("测试 5：定期报告邮件接口")
    # 未配置SMTP：应安全跳过不报错
    notifier = MailNotifier(MailConfig("", 465, "", "", []))
    notifier.send_periodic_report("monitor-01", "normal", "系统运行正常", {"队列": 0})
    notifier.send_alert("monitor-01", "fall", 0.9, "测试")
    notifier.shutdown()
    print("  ✅ 通过（未配置时静默跳过）")


def test_settings():
    print("测试 6：Settings 新增 report_email_seconds")
    os.environ["REPORT_EMAIL_SECONDS"] = "60"  # 低于下限
    s = load_settings()
    assert s.report_email_seconds == 300.0, f"应夹紧到300，实际{s.report_email_seconds}"
    os.environ["REPORT_EMAIL_SECONDS"] = "7200"
    s = load_settings()
    assert s.report_email_seconds == 7200.0
    del os.environ["REPORT_EMAIL_SECONDS"]
    print("  ✅ 通过")


def main():
    print("=" * 60)
    print("  修复与新功能回归测试")
    print("=" * 60)
    test_audio_hub()
    test_head_y()
    test_fall_cooldown()
    test_detection_mode()
    test_periodic_report()
    test_settings()
    print("=" * 60)
    print("  ✅ 全部通过")
    print("=" * 60)


if __name__ == "__main__":
    main()
