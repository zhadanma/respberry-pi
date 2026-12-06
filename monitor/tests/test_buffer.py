"""离线队列与断网补传测试（不依赖真实网络）。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from crea3_monitor.buffer import OfflineQueue  # noqa: E402
from crea3_monitor.comm import Delivery, PcClient  # noqa: E402


class OfflineQueueTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "queue.sqlite3"
        self.queue = OfflineQueue(self.path)

    def tearDown(self) -> None:
        self.queue.close()
        self.tmp.cleanup()

    def test_enqueue_pending_and_delete(self) -> None:
        self.queue.enqueue("report", {"a": 1})
        self.queue.enqueue("alert", {"b": 2})
        events = self.queue.pending()
        self.assertEqual([event.kind for event in events], ["report", "alert"])
        self.assertEqual(events[0].payload, {"a": 1})
        self.queue.delete([events[0].id])
        self.assertEqual(self.queue.count(), 1)

    def test_persists_across_reopen(self) -> None:
        self.queue.enqueue("report", {"a": 1})
        self.queue.close()
        reopened = OfflineQueue(self.path)
        self.assertEqual(reopened.count(), 1)
        self.assertEqual(reopened.pending()[0].payload, {"a": 1})
        reopened.close()
        self.queue = OfflineQueue(self.path)

    def test_prunes_oldest_rows(self) -> None:
        queue = OfflineQueue(Path(self.tmp.name) / "small.sqlite3", max_rows=100)
        try:
            for index in range(105):
                queue.enqueue("report", {"i": index})
            self.assertEqual(queue.count(), 100)
            self.assertEqual(queue.pending(limit=1)[0].payload["i"], 5)
        finally:
            queue.close()


class PcClientBufferTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.queue = OfflineQueue(Path(self.tmp.name) / "queue.sqlite3")
        self.client = PcClient("http://127.0.0.1:9", "token", "monitor-01", outbox=self.queue)
        self.client._post = lambda path, payload, log_failure=True: False

    def tearDown(self) -> None:
        self.client.close()
        self.queue.close()
        self.tmp.cleanup()

    def test_failed_alert_is_queued(self) -> None:
        result = self.client.send_alert("fall", 0.9, "test")
        self.assertIs(result, Delivery.QUEUED)
        self.assertEqual(self.queue.count(), 1)

    def test_flush_sends_in_order_and_clears(self) -> None:
        self.client.send_report("normal", "r")
        self.client.send_alert("fall", 0.9, "a")
        self.assertEqual(self.queue.count(), 2)

        calls: list[tuple[str, dict]] = []
        self.client._post = lambda path, payload, log_failure=True: calls.append((path, payload)) or True
        self.assertEqual(self.client.flush_outbox(), 2)
        self.assertEqual([path for path, _ in calls], ["/api/report", "/api/alert"])
        self.assertEqual(self.queue.count(), 0)

    def test_flush_stops_on_failure(self) -> None:
        self.client.send_report("normal", "r")
        self.client._post = lambda path, payload, log_failure=True: False
        self.assertEqual(self.client.flush_outbox(), 0)
        self.assertEqual(self.queue.count(), 1)


if __name__ == "__main__":
    unittest.main()
