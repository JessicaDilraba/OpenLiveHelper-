"""模拟弹幕：不开直播也能完整测试播报、答谢、点歌效果。"""

from __future__ import annotations

import asyncio
import random

from .base import DanmakuSource, make_event

USERS = ["小王同学", "夜风", "木子", "阿茶", "北岛", "西瓜太郎", "摸鱼侠", "青柠", "猫猫头", "老张"]

DANMAKU = [
    "主播晚上好呀",
    "这个功能太好用了",
    "第一次来，已关注",
    "求个背景音乐",
    "主播声音好听",
    "点歌 夜曲",
    "点歌 稻香",
    "这个软件开源的吗",
    "电脑配置要求高不高",
    "弹幕播报好有意思",
    "刚刚那个礼物好闪",
    "我在上班偷偷看",
    "能接抖音吗",
    "这个 AI 回答有点东西",
]

GIFTS = [("小心心", 1, 1), ("辣条", 5, 5), ("小花花", 1, 2), ("牛哇", 1, 10), ("火箭", 1, 500)]

SONGS = ["点歌 夜曲", "点歌 稻香", "点歌 海阔天空", "点歌 起风了"]


class SimulatorSource(DanmakuSource):
    platform = "sim"

    def __init__(self, on_event, interval: float = 3.0, with_gift: bool = True, on_status=None) -> None:
        super().__init__("simulator", on_event, on_status)
        self.interval = max(0.5, float(interval or 3.0))
        self.with_gift = bool(with_gift)
        self._stop = asyncio.Event()

    async def close(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        self.status("live", "模拟弹幕已启动")
        while not self._stop.is_set():
            await asyncio.sleep(self.interval * random.uniform(0.6, 1.4))
            if self._stop.is_set():
                break
            self.emit(self.next_event())

    def next_event(self) -> dict:
        roll = random.random()
        if self.with_gift and roll < 0.18:
            gift, num, price = random.choice(GIFTS)
            return make_event(
                "gift",
                "sim",
                random.choice(USERS),
                gift,
                gift=gift,
                num=num,
                price=price,
            )
        if roll < 0.26:
            return make_event("enter", "sim", random.choice(USERS), "")
        if roll < 0.36:
            return make_event("danmaku", "sim", random.choice(USERS), random.choice(SONGS))
        return make_event("danmaku", "sim", random.choice(USERS), random.choice(DANMAKU))