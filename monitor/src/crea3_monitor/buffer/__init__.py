"""本地缓冲模块：断网时不丢数据。

使用 SQLite 队列暂存文本数据（报告 / 警报），网络恢复后按顺序补传。
音视频不在此缓冲——断网时直接中断推流。
"""

from .queue import OfflineQueue, PendingEvent

__all__ = ["OfflineQueue", "PendingEvent"]
