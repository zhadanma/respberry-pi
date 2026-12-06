"""SQLite 离线队列：断网时暂存文本事件，网络恢复后按入队顺序补传。

只缓冲文本（报告/警报），音视频不落盘；队列上限可按配置裁剪最旧事件。
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PendingEvent:
    id: int
    kind: str
    payload: dict


class OfflineQueue:
    def __init__(self, db_path: str | Path, max_rows: int = 10000) -> None:
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.max_rows = max(100, max_rows)
        self._lock = threading.Lock()
        self._conn: sqlite3.Connection | None = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS pending_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL,
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )
        self._conn.commit()

    def enqueue(self, kind: str, payload: dict) -> int:
        with self._lock:
            connection = self._require_connection()
            cursor = connection.execute(
                "INSERT INTO pending_events(kind, payload) VALUES (?, ?)",
                (kind, json.dumps(payload, ensure_ascii=False)),
            )
            connection.commit()
            event_id = int(cursor.lastrowid or 0)
            count = self._count_locked()
            if count > self.max_rows:
                connection.execute(
                    "DELETE FROM pending_events WHERE id IN "
                    "(SELECT id FROM pending_events ORDER BY id LIMIT ?)",
                    (count - self.max_rows,),
                )
                connection.commit()
        logger.warning("事件已进入离线队列：kind=%s id=%s（待补传 %s 条）", kind, event_id, count)
        return event_id

    def pending(self, limit: int = 50) -> list[PendingEvent]:
        with self._lock:
            rows = self._require_connection().execute(
                "SELECT id, kind, payload FROM pending_events ORDER BY id LIMIT ?",
                (max(1, limit),),
            ).fetchall()
        return [
            PendingEvent(id=int(row[0]), kind=str(row[1]), payload=json.loads(row[2]))
            for row in rows
        ]

    def delete(self, ids: Iterable[int]) -> None:
        values = [(int(event_id),) for event_id in ids]
        if not values:
            return
        with self._lock:
            connection = self._require_connection()
            connection.executemany("DELETE FROM pending_events WHERE id = ?", values)
            connection.commit()

    def count(self) -> int:
        with self._lock:
            return self._count_locked()

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def _count_locked(self) -> int:
        row = self._require_connection().execute("SELECT COUNT(*) FROM pending_events").fetchone()
        return int(row[0]) if row else 0

    def _require_connection(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("离线队列已关闭")
        return self._conn
