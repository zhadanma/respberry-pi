"""睡眠时段判断。"""

from __future__ import annotations

from datetime import datetime, time


def parse_hhmm(value: str) -> time | None:
    try:
        hour_text, minute_text = value.split(":")
        hour, minute = int(hour_text), int(minute_text)
    except (ValueError, AttributeError):
        return None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return time(hour, minute)


def is_sleeping(now: datetime, start: str, end: str) -> bool:
    """支持跨零点时段（如 22:00–07:00）；起止相同视为不启用。"""
    start_time = parse_hhmm(start)
    end_time = parse_hhmm(end)
    if start_time is None or end_time is None or start_time == end_time:
        return False
    current = now.time()
    if start_time < end_time:
        return start_time <= current < end_time
    return current >= start_time or current < end_time
