"""抖音直播间弹幕（本地中继模式）。

说明：抖音官方没有对个人开发者开放"按房间号读取弹幕"的公开接口，
网页端的弹幕长连接需要签名参数（a_bogus / X-Bogus），一旦签名算法变化就会失效，
把它硬塞进一个轻量工具里既不干净也不稳定。

所以这里采用「中继」方案：本程序监听一个本地 HTTP 接口，
任何能拿到抖音弹幕的工具（自己写的采集脚本、直播伴侣插件、第三方中继服务）
按约定格式 POST 过来，就会走和 B 站完全一样的播报 / 答谢 / 点歌流程。

接口：POST http://127.0.0.1:<端口>/api/relay/douyin
格式：{"user": "昵称", "content": "弹幕内容", "type": "danmaku"}
      {"user": "昵称", "type": "gift", "gift": "小心心", "num": 3, "price": 1}
详见 README 与 tools/douyin_relay_example.py。
"""

from __future__ import annotations

import asyncio

from .base import DanmakuSource, make_event

_TYPE_ALIASES = {
    "danmaku": "danmaku",
    "comment": "danmaku",
    "chat": "danmaku",
    "live_comment": "danmaku",
    "msg": "danmaku",
    "gift": "gift",
    "live_gift": "gift",
    "enter": "enter",
    "member": "enter",
    "live_room_user_enter": "enter",
    "super_chat": "super_chat",
    "like": "like",
}


def normalize(payload: dict) -> dict | None:
    """把中继推送的各种字段写法归一化成标准事件；无法识别返回 None。"""
    if not isinstance(payload, dict):
        return None
    body = payload.get("data") if isinstance(payload.get("data"), dict) else payload

    raw_type = str(
        payload.get("type") or payload.get("event") or payload.get("msg_type") or body.get("type") or "danmaku"
    ).lower()
    kind = _TYPE_ALIASES.get(raw_type, "danmaku")

    user = str(
        body.get("user")
        or body.get("nickname")
        or body.get("uname")
        or body.get("user_name")
        or (body.get("user") if isinstance(body.get("user"), str) else "")
        or "观众"
    )
    content = str(body.get("content") or body.get("text") or body.get("msg") or body.get("comment") or "")
    gift = str(body.get("gift") or body.get("gift_name") or body.get("giftName") or "")
    try:
        num = int(body.get("num") or body.get("count") or body.get("gift_count") or 0)
    except (TypeError, ValueError):
        num = 0
    try:
        price = float(body.get("price") or body.get("diamond") or 0)
    except (TypeError, ValueError):
        price = 0.0

    if kind == "danmaku" and not content:
        return None
    if kind == "gift" and not gift:
        gift = "礼物"
    return make_event(kind, "douyin", user, content, gift=gift, num=num, price=price)


class DouyinRelaySource(DanmakuSource):
    platform = "douyin"

    def __init__(self, room_id: str, on_event, on_status=None) -> None:
        super().__init__(room_id, on_event, on_status)
        self._stop = asyncio.Event()

    async def close(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        if not self.room_id:
            self.status("error", "请先填写抖音直播间房间号（用于标记，弹幕由中继推送）")
            return
        self.status("waiting", f"抖音中继模式已就绪（房间 {self.room_id}），等待推送 …")
        while not self._stop.is_set():
            await asyncio.sleep(0.5)