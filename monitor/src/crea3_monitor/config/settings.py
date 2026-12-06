"""监控端启动配置：默认值 < .env < 环境变量。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

MONITOR_DIR = Path(__file__).resolve().parents[3]
ENV_FILE = MONITOR_DIR / ".env"

DEFAULTS: dict[str, str] = {
    "DEVICE_ID": "monitor-01",
    "PC_BASE_URL": "http://127.0.0.1:8080",
    "API_TOKEN": "change-me",
    "CAMERA_BACKEND": "opencv",
    "CAMERA_INDEX": "0",
    "VIDEO_WIDTH": "640",
    "VIDEO_HEIGHT": "480",
    "VIDEO_FPS": "10",
    "VIDEO_JPEG_QUALITY": "70",
    "MONITOR_HOST": "0.0.0.0",
    "MONITOR_PORT": "8000",
    "CONFIG_POLL_SECONDS": "10",
    "HTTP_TIMEOUT_SECONDS": "5",
    "OFFLINE_BUFFER_ENABLED": "true",
    "OFFLINE_BUFFER_PATH": "buffer_queue.sqlite3",
    "OFFLINE_BUFFER_MAX_ROWS": "10000",
    "OFFLINE_BUFFER_FLUSH_SECONDS": "5",
    "AUDIO_SAMPLE_RATE": "16000",
    "AUDIO_DEVICE": "",
    "AUDIO_ENABLED": "false",
    "YAMNET_MODEL_PATH": "models/yamnet/yamnet.tflite",
    "YAMNET_CLASS_MAP_PATH": "models/yamnet/yamnet_class_map.csv",
    "AUDIO_BLOCK_SECONDS": "0.5",
    "AUDIO_HOP_SECONDS": "0.5",
    "AUDIO_CRY_THRESHOLD": "0.4",
    "AUDIO_SOUND_THRESHOLD": "0.4",
    "AUDIO_CRY_CONFIRM_WINDOWS": "2",
    "AUDIO_SOUND_CONFIRM_WINDOWS": "1",
    "AUDIO_COOLDOWN_SECONDS": "30",
    "VISION_ENABLED": "true",
    "POSE_MODEL_PATH": "models/yolo11n-pose.pt",
    "POSE_IMGSZ": "640",
    "POSE_PERSON_CONF": "0.35",
    "DETECT_FPS": "5",
    "POSE_HEARTBEAT_SECONDS": "2",
    "DOWN_MODEL_ENABLED": "true",
    "DOWN_MODEL_PATH": "models/falldown_yolo11n.pt",
    "DOWN_IMGSZ": "640",
    "DOWN_CONFIDENCE": "0.5",
    "DOWN_DETECT_INTERVAL_SECONDS": "2",
    "MAIL_ENABLED": "false",
    "SMTP_HOST": "",
    "SMTP_PORT": "465",
    "SMTP_USER": "",
    "SMTP_AUTH_CODE": "",
    "SMTP_SECURITY": "ssl",
    "SMTP_FROM": "",
    "MAIL_TO": "",
    "MAIL_REPORT_ENABLED": "true",
    "MAIL_TIMEOUT_SECONDS": "10",
}


def _load_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


@dataclass(frozen=True)
class Settings:
    device_id: str
    pc_base_url: str
    api_token: str
    camera_backend: str
    camera_index: int
    video_width: int
    video_height: int
    video_fps: int
    video_jpeg_quality: int
    monitor_host: str
    monitor_port: int
    config_poll_seconds: float
    http_timeout_seconds: float
    offline_buffer_enabled: bool
    offline_buffer_path: str
    offline_buffer_max_rows: int
    offline_buffer_flush_seconds: float
    audio_sample_rate: int
    audio_device: int | None
    audio_enabled: bool
    yamnet_model_path: str
    yamnet_class_map_path: str
    audio_block_seconds: float
    audio_hop_seconds: float
    audio_cry_threshold: float
    audio_sound_threshold: float
    audio_cry_confirm_windows: int
    audio_sound_confirm_windows: int
    audio_cooldown_seconds: float
    vision_enabled: bool
    vision_model_path: str
    vision_imgsz: int
    vision_person_conf: float
    detect_fps: float
    pose_heartbeat_seconds: float
    down_model_enabled: bool
    down_model_path: str
    down_imgsz: int
    down_confidence: float
    down_detect_interval_seconds: float
    mail_enabled: bool
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_auth_code: str
    smtp_security: str
    smtp_from: str
    mail_to: tuple[str, ...]
    mail_report_enabled: bool
    mail_timeout_seconds: float


def _as_bool(value: str) -> bool:
    return value.strip().lower() in ("1", "true", "yes", "on")


def _parse_recipients(value: str) -> tuple[str, ...]:
    normalized = value.replace(";", ",")
    return tuple(part.strip() for part in normalized.split(",") if part.strip())


def load_settings() -> Settings:
    file_values = _load_env_file(ENV_FILE)

    def get(key: str) -> str:
        return os.environ.get(key, file_values.get(key, DEFAULTS[key])).strip()

    device = get("AUDIO_DEVICE")
    model_path = Path(get("POSE_MODEL_PATH"))
    if not model_path.is_absolute():
        model_path = MONITOR_DIR / model_path
    down_model_path = Path(get("DOWN_MODEL_PATH"))
    if not down_model_path.is_absolute():
        down_model_path = MONITOR_DIR / down_model_path
    yamnet_model_path = Path(get("YAMNET_MODEL_PATH"))
    if not yamnet_model_path.is_absolute():
        yamnet_model_path = MONITOR_DIR / yamnet_model_path
    yamnet_class_map_path = Path(get("YAMNET_CLASS_MAP_PATH"))
    if not yamnet_class_map_path.is_absolute():
        yamnet_class_map_path = MONITOR_DIR / yamnet_class_map_path
    offline_buffer_path = Path(get("OFFLINE_BUFFER_PATH"))
    if not offline_buffer_path.is_absolute():
        offline_buffer_path = MONITOR_DIR / offline_buffer_path
    smtp_security = get("SMTP_SECURITY").lower() or "ssl"
    if smtp_security not in ("ssl", "starttls", "none"):
        smtp_security = "ssl"
    return Settings(
        device_id=get("DEVICE_ID"),
        pc_base_url=get("PC_BASE_URL").rstrip("/"),
        api_token=get("API_TOKEN"),
        camera_backend=get("CAMERA_BACKEND").lower(),
        camera_index=int(get("CAMERA_INDEX")),
        video_width=int(get("VIDEO_WIDTH")),
        video_height=int(get("VIDEO_HEIGHT")),
        video_fps=max(1, int(get("VIDEO_FPS"))),
        video_jpeg_quality=min(100, max(1, int(get("VIDEO_JPEG_QUALITY")))),
        monitor_host=get("MONITOR_HOST"),
        monitor_port=int(get("MONITOR_PORT")),
        config_poll_seconds=max(1.0, float(get("CONFIG_POLL_SECONDS"))),
        http_timeout_seconds=max(1.0, float(get("HTTP_TIMEOUT_SECONDS"))),
        offline_buffer_enabled=_as_bool(get("OFFLINE_BUFFER_ENABLED")),
        offline_buffer_path=str(offline_buffer_path),
        offline_buffer_max_rows=max(100, int(get("OFFLINE_BUFFER_MAX_ROWS"))),
        offline_buffer_flush_seconds=max(1.0, float(get("OFFLINE_BUFFER_FLUSH_SECONDS"))),
        audio_sample_rate=int(get("AUDIO_SAMPLE_RATE")),
        audio_device=int(device) if device else None,
        audio_enabled=_as_bool(get("AUDIO_ENABLED")),
        yamnet_model_path=str(yamnet_model_path),
        yamnet_class_map_path=str(yamnet_class_map_path),
        audio_block_seconds=min(2.0, max(0.1, float(get("AUDIO_BLOCK_SECONDS")))),
        audio_hop_seconds=min(5.0, max(0.1, float(get("AUDIO_HOP_SECONDS")))),
        audio_cry_threshold=min(1.0, max(0.0, float(get("AUDIO_CRY_THRESHOLD")))),
        audio_sound_threshold=min(1.0, max(0.0, float(get("AUDIO_SOUND_THRESHOLD")))),
        audio_cry_confirm_windows=max(1, int(get("AUDIO_CRY_CONFIRM_WINDOWS"))),
        audio_sound_confirm_windows=max(1, int(get("AUDIO_SOUND_CONFIRM_WINDOWS"))),
        audio_cooldown_seconds=max(0.0, float(get("AUDIO_COOLDOWN_SECONDS"))),
        vision_enabled=_as_bool(get("VISION_ENABLED")),
        vision_model_path=str(model_path),
        vision_imgsz=min(1280, max(160, int(get("POSE_IMGSZ")))),
        vision_person_conf=min(1.0, max(0.0, float(get("POSE_PERSON_CONF")))),
        detect_fps=min(30.0, max(0.5, float(get("DETECT_FPS")))),
        pose_heartbeat_seconds=max(0.5, float(get("POSE_HEARTBEAT_SECONDS"))),
        down_model_enabled=_as_bool(get("DOWN_MODEL_ENABLED")),
        down_model_path=str(down_model_path),
        down_imgsz=min(1280, max(160, int(get("DOWN_IMGSZ")))),
        down_confidence=min(1.0, max(0.0, float(get("DOWN_CONFIDENCE")))),
        down_detect_interval_seconds=max(0.0, float(get("DOWN_DETECT_INTERVAL_SECONDS"))),
        mail_enabled=_as_bool(get("MAIL_ENABLED")),
        smtp_host=get("SMTP_HOST"),
        smtp_port=int(get("SMTP_PORT")),
        smtp_user=get("SMTP_USER"),
        smtp_auth_code=get("SMTP_AUTH_CODE"),
        smtp_security=smtp_security,
        smtp_from=get("SMTP_FROM") or get("SMTP_USER"),
        mail_to=_parse_recipients(get("MAIL_TO")),
        mail_report_enabled=_as_bool(get("MAIL_REPORT_ENABLED")),
        mail_timeout_seconds=max(1.0, float(get("MAIL_TIMEOUT_SECONDS"))),
    )
