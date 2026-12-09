"""弹幕源公共接口。

所有平台最终都归一化成同一种事件结构，方便上层统一处理播报逻辑：

    {
      "type": "danmaku" | "gift" | "enter" | "super_chat" | "system",
      "platform": "bilibili" | "douyin" | "sim",
      "user": "观众昵称",
      "content": "弹幕内容",
      "gift": "礼物名",
      "num": 1,
      "price": 0,
      "ts": 1700000000.0
    }
"""

from __future__ import annotations

import time


def make_event(
    kind: str,
    platform: str,
    user: str = "",
    content: str = "",
    gift: str = "",
    num: int = 0,
    price: float = 0,
    **extra,
) -> dict:
    event = {
        "type": kind,
        "platform": platform,
        "user": user or "观众",
        "content": (content or "").strip(),
        "gift": gift,
        "num": num,
        "price": price,
        "ts": time.time(),
    }
    event.update(extra)
    return event


class DanmakuSource:
    """弹幕源基类：子类实现 run()，通过 on_event / on_status 向外汇报。"""

    platform = "base"

    def __init__(self, room_id: str, on_event, on_status=None) -> None:
        self.room_id = str(room_id or "").strip()
        self.on_event = on_event
        self.on_status = on_status or (lambda *a, **k: None)

    async def run(self) -> None:  # pragma: no cover - 由子类实现
        raise NotImplementedError

    def emit(self, event: dict) -> None:
        try:
            self.on_event(event)
        except Exception:
            pass

    def status(self, state: str, message: str = "") -> None:
        try:
            self.on_status(state, message)
        except Exception:
            pass