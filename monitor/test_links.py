"""阶段A链路自动化验证（两端已在本机运行时执行）。

覆盖：配置下发、MJPEG直连、PC预览转发、鉴权401、音频WS、警报接收落库。
状态上报落库已由 MySQL 查询单独验证。
"""

import asyncio
import json
import sys
import time

import requests

PC = "http://127.0.0.1:8080"
MON = "http://127.0.0.1:8000"
TOKEN = "crea3-token-123"
HEADERS = {"X-Auth-Token": TOKEN}

results = []


def record(name, ok, detail):
    results.append((name, ok, detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}: {detail}")


def test_config_push():
    print("链路 2：配置下发")
    r = requests.put(f"{PC}/ui/config", json={
        "report_interval_seconds": 60,
        "inactivity_minutes": 45,
    }, timeout=5)
    r.raise_for_status()
    # 监控端拉取的接口应立刻反映新值
    cfg = requests.get(f"{PC}/api/config", headers=HEADERS, timeout=5).json()
    ok = cfg.get("report_interval_seconds") == 60 and cfg.get("inactivity_minutes") == 45
    record("PC配置更新", ok, f"version={cfg.get('version')} 周期={cfg.get('report_interval_seconds')}s 静止={cfg.get('inactivity_minutes')}min")


def _count_jpeg_frames(url, headers, seconds=3.0):
    """读MJPEG流若干秒，统计完整JPEG帧数（SOI标记 FFD8FF）。"""
    frames = 0
    total = 0
    deadline = time.time() + seconds
    with requests.get(url, headers=headers, stream=True, timeout=10) as r:
        if r.status_code != 200:
            return r.status_code, 0, 0
        for chunk in r.iter_content(chunk_size=8192):
            total += len(chunk)
            frames += chunk.count(b"\xff\xd8\xff")
            if time.time() > deadline:
                break
    return 200, frames, total


def test_mjpeg_direct():
    print("链路 5a：MJPEG 直连监控端")
    status, frames, total = _count_jpeg_frames(f"{MON}/stream/video", HEADERS)
    record("监控端MJPEG", status == 200 and frames >= 3,
           f"HTTP {status}, 3秒收到约{frames}帧 / {total}字节")


def test_mjpeg_preview():
    print("链路 5b：PC 预览转发")
    status, frames, total = _count_jpeg_frames(f"{PC}/ui/preview", {})
    record("PC预览转发", status == 200 and frames >= 3,
           f"HTTP {status}, 3秒收到约{frames}帧 / {total}字节")


def test_auth():
    print("链路 7：鉴权")
    r = requests.get(f"{MON}/stream/video", timeout=5, stream=True)
    code = r.status_code
    r.close()
    record("无token拒绝", code == 401, f"HTTP {code}（期望401）")
    r2 = requests.get(f"{PC}/api/config", timeout=5)
    record("PC接口无token拒绝", r2.status_code in (401, 403), f"HTTP {r2.status_code}")


def test_audio_ws():
    print("链路 6：音频 WebSocket 推流")
    import websockets

    async def run():
        total = 0
        blocks = 0
        async with websockets.connect(f"ws://127.0.0.1:8001/stream/audio?token={TOKEN}") as ws:
            deadline = time.time() + 5.0
            while time.time() < deadline:
                try:
                    data = await asyncio.wait_for(ws.recv(), timeout=3.0)
                    total += len(data)
                    blocks += 1
                except asyncio.TimeoutError:
                    break
        return total, blocks

    total, blocks = asyncio.run(run())
    # 16kHz float32 单声道 ≈ 64000字节/秒，5秒应约32万字节
    record("音频WS推流", total >= 100000, f"5秒收到{blocks}块 / {total}字节（期望约320000）")


def test_alert_receive():
    print("链路 3a：警报接收落库（通信路径，检测触发需真人模拟）")
    payload = {
        "device_id": "monitor-01",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "type": "fall",
        "confidence": 0.99,
        "message": "链路自测警报（非真实事件，验证通信路径）",
    }
    r = requests.post(f"{PC}/api/alert", json=payload, headers=HEADERS, timeout=5)
    body = r.json()
    ok = r.status_code == 200 and body.get("ok") is True
    record("警报POST", ok, f"HTTP {r.status_code} 响应={body}")
    alerts = requests.get(f"{PC}/ui/alerts", timeout=5).json()
    found = any("链路自测" in (a.get("message") or "") for a in alerts)
    record("警报界面可见", found, f"最近警报{len(alerts)}条，自测警报{'已' if found else '未'}出现")


def main():
    print("=" * 60)
    print("  阶段A 链路自动化验证")
    print("=" * 60)
    test_config_push()
    test_mjpeg_direct()
    test_mjpeg_preview()
    test_auth()
    test_audio_ws()
    test_alert_receive()
    print("=" * 60)
    failed = [r for r in results if not r[1]]
    print(f"  结果：{len(results) - len(failed)}/{len(results)} 通过")
    if failed:
        for name, _, detail in failed:
            print(f"  失败项：{name} — {detail}")
        sys.exit(1)
    print("  ✅ 全部通过")


if __name__ == "__main__":
    main()
