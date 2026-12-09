"""事件总线：把运行日志、弹幕、播报记录统一成带序号的环形缓冲，
前端用 /api/events?since=<seq> 做增量拉取。"""

from __future__ import annotations

import threading
import time
from collections import deque
from datetime import datetime


class EventHub:
    def __init__(self, maxlen: int = 400) -> None:
        self._items: deque[dict] = deque(maxlen=maxlen)
        self._seq = 0
        self._lock = threading.Lock()

    def publish(self, kind: str, text: str, **extra) -> dict:
        """kind: info / danmaku / gift / speak / error / sys"""
        now = time.time()
        with self._lock:
            self._seq += 1
            item = {
                "seq": self._seq,
                "ts": now,
                "time": datetime.fromtimestamp(now).strftime("%H:%M:%S"),
                "kind": kind,
                "text": text,
            }
            item.update(extra)
            self._items.append(item)
            return item

    def since(self, seq: int) -> list[dict]:
        with self._lock:
            return [item for item in self._items if item["seq"] > seq]

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    @property
    def last_seq(self) -> int:
        with self._lock:
            return self._seq