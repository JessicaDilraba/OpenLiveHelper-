"""直播助手的核心：把弹幕事件翻译成播报、答谢和点歌。

线程模型：
- 弹幕源跑在独立 asyncio 循环里，只负责把事件丢进队列（不阻塞）
- 处理线程按顺序消费队列：限流 → 生成话术 → 交给 TTS 朗读
- HTTP 层只读写配置和状态，互不干扰
"""

from __future__ import annotations

import asyncio
import queue
import re
import threading
import time
from datetime import datetime
from pathlib import Path

from . import llm
from .config import music_dir
from .player import AudioPlayer
from .sources import BilibiliSource, DouyinRelaySource, SimulatorSource, normalize
from .tts import TtsEngine

SONG_RE = re.compile(r"^(?:点歌|求歌|放歌|来一首|放一首)[\s:：,，]*(.+)$")

AI_SYSTEM_PROMPT = (
    "你是直播间里的 AI 助播，名字叫小助。说话口语化、热情、简短，"
    "像真人主播一样自然，不要用表情符号，不要用括号描述动作，一句话说完，不超过 25 个字。"
)


class LiveEngine:
    def __init__(self, config, hub, tts: TtsEngine, player: AudioPlayer) -> None:
        self.config = config
        self.hub = hub
        self.tts = tts
        self.player = player

        self._loop: asyncio.AbstractEventLoop | None = None
        self._source = None
        self._source_future = None
        self._sim_source: SimulatorSource | None = None
        self._sim_future = None

        self._queue: queue.Queue = queue.Queue()
        self._worker = threading.Thread(target=self._run, name="live-processor", daemon=True)
        self._worker.start()

        self._state_lock = threading.Lock()
        self.status = {
            "running": False,
            "platform": "",
            "room_id": "",
            "state": "idle",
            "message": "未开播",
            "since": 0.0,
        }
        self.stats = {"danmaku": 0, "gift": 0, "speak": 0, "song": 0, "skipped": 0}
        self._speech_times: list[float] = []
        self._last_speak = 0.0
        self._llm_warned = False

    # ---------------- 生命周期 ----------------
    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def start(self, platform: str | None = None, room_id: str | None = None) -> dict:
        with self._state_lock:
            if self.status["running"]:
                raise RuntimeError("当前已经在直播中，请先结束")
        live = self.config.section("live")
        platform = (platform or live.get("platform") or "bilibili").lower()
        if platform not in ("bilibili", "douyin"):
            raise ValueError("请选择 B 站或抖音")
        room_id = str(room_id or live.get(f"{platform}_room_id") or "").strip()
        if not room_id:
            raise ValueError("还没有填写直播间房间号")
        if not self._loop:
            raise RuntimeError("服务尚未就绪，请稍后重试")

        if platform == "bilibili":
            source = BilibiliSource(room_id, self.emit, self._on_status)
        else:
            source = DouyinRelaySource(room_id, self.emit, self._on_status)

        self._source = source
        self._source_future = asyncio.run_coroutine_threadsafe(source.run(), self._loop)
        self._source_future.add_done_callback(self._on_source_done)

        self.config.update({"live": {"platform": platform, f"{platform}_room_id": room_id}})
        with self._state_lock:
            self.status.update(
                {
                    "running": True,
                    "platform": platform,
                    "room_id": room_id,
                    "state": "connecting",
                    "message": "正在连接 …",
                    "since": time.time(),
                }
            )
        name = "B 站" if platform == "bilibili" else "抖音"
        self.hub.publish("sys", f"开始接收{name}直播间 {room_id} 的弹幕")
        return self.snapshot()

    def stop(self) -> dict:
        source = self._source
        if source is not None and self._loop:
            try:
                asyncio.run_coroutine_threadsafe(source.close(), self._loop)
            except Exception:
                pass
        self._source = None
        self.player.stop()
        self.tts.stop()
        with self._state_lock:
            self.status.update(
                {"running": False, "state": "idle", "message": "已结束", "since": 0.0, "platform": "", "room_id": ""}
            )
        self.hub.publish("sys", "已结束本次直播")
        return self.snapshot()

    def _on_source_done(self, future) -> None:
        try:
            future.result()
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            self.hub.publish("error", f"弹幕连接已断开：{exc}")
            with self._state_lock:
                self.status["state"] = "error"
                self.status["message"] = str(exc)

    # ---------------- 模拟弹幕 ----------------
    def start_sim(self, interval: float | None = None, with_gift: bool | None = None) -> dict:
        if self._sim_future and not self._sim_future.done():
            raise RuntimeError("模拟弹幕已在运行")
        if not self._loop:
            raise RuntimeError("服务尚未就绪")
        sim_cfg = self.config.section("sim")
        interval = float(interval if interval is not None else sim_cfg.get("interval", 3))
        with_gift = bool(with_gift if with_gift is not None else sim_cfg.get("with_gift", True))
        self.config.update({"sim": {"interval": interval, "with_gift": with_gift}})
        self._sim_source = SimulatorSource(self.emit, interval, with_gift, self._on_sim_status)
        self._sim_future = asyncio.run_coroutine_threadsafe(self._sim_source.run(), self._loop)
        self.hub.publish("sys", f"模拟弹幕已开启（约 {interval:.1f} 秒一条）")
        return self.snapshot()

    def stop_sim(self) -> dict:
        if self._sim_source and self._loop:
            try:
                asyncio.run_coroutine_threadsafe(self._sim_source.close(), self._loop)
            except Exception:
                pass
        self._sim_source = None
        self._sim_future = None
        self.hub.publish("sys", "模拟弹幕已关闭")
        return self.snapshot()

    def sim_running(self) -> bool:
        return bool(self._sim_future and not self._sim_future.done())

    def send_test_event(self, payload: dict) -> dict:
        """界面上手动发一条测试弹幕 / 礼物。"""
        kind = str(payload.get("type") or "danmaku")
        event = {
            "type": kind if kind in ("danmaku", "gift", "enter", "super_chat") else "danmaku",
            "platform": "sim",
            "user": str(payload.get("user") or "测试观众"),
            "content": str(payload.get("content") or ""),
            "gift": str(payload.get("gift") or "小心心"),
            "num": int(payload.get("num") or 1),
            "price": float(payload.get("price") or 1),
            "ts": time.time(),
        }
        self.emit(event)
        return {"ok": True, "event": event}

    # ---------------- 抖音中继 ----------------
    def relay_douyin(self, payload: dict) -> dict:
        event = normalize(payload)
        if not event:
            raise ValueError("无法识别这条推送，至少需要 content 或 gift 字段")
        with self._state_lock:
            running = self.status["running"] and self.status["platform"] == "douyin"
        if not running:
            raise RuntimeError("当前没有以抖音模式开播")
        self.emit(event)
        return {"ok": True, "event": event}

    # ---------------- 事件入口 ----------------
    def emit(self, event: dict) -> None:
        self._queue.put(event)

    def _on_sim_status(self, state: str, message: str = "") -> None:
        """模拟弹幕只写日志，不覆盖真实直播的连接状态。"""
        if message:
            self.hub.publish("info", message)

    def _on_status(self, state: str, message: str = "") -> None:
        with self._state_lock:
            if self.status["platform"] == "" and state in ("live", "waiting", "error") and not self.status["running"]:
                # 模拟弹幕的状态更新不应影响直播连接状态
                if state == "error":
                    self.hub.publish("error", message or "连接失败")
                return
            if state in ("live", "connecting", "reconnect", "waiting", "error"):
                self.status["state"] = state
                self.status["message"] = message or self.status["message"]
        if state == "live":
            self.hub.publish("sys", message or "已连接直播间")
        elif state == "waiting":
            self.hub.publish("sys", message or "等待弹幕推送 …")
        elif state == "error":
            self.hub.publish("error", message or "连接出错")
        elif state == "reconnect":
            self.hub.publish("sys", message or "正在重连 …")

    # ---------------- 处理线程 ----------------
    def _run(self) -> None:
        while True:
            event = self._queue.get()
            if event is None:
                return
            try:
                self._process(event)
            except Exception as exc:  # 单条事件出错不能影响整体
                self.hub.publish("error", f"处理弹幕出错：{exc}")

    def _process(self, event: dict) -> None:
        kind = event.get("type", "danmaku")
        platform = event.get("platform", "")
        user = event.get("user") or "观众"
        content = event.get("content") or ""

        if kind == "danmaku":
            with self._state_lock:
                self.stats["danmaku"] += 1
            self.hub.publish("danmaku", f"{user}：{content}", platform=platform, user=user)
            self._on_danmaku(event)
        elif kind in ("gift", "super_chat"):
            with self._state_lock:
                self.stats["gift"] += 1
            gift = event.get("gift") or ("醒目留言" if kind == "super_chat" else "礼物")
            num = event.get("num") or 1
            self.hub.publish(
                "gift",
                f"{user} 送出 {gift} ×{num}" + (f"（{content}）" if content else ""),
                platform=platform,
                user=user,
            )
            self._on_gift(event)
        elif kind == "enter":
            if self.config.get("rules.greet_enter"):
                self.hub.publish("info", f"{user} 进入直播间", platform=platform)
                self._speak(f"欢迎{user}来到直播间", key="enter")

    # ---------------- 弹幕 ----------------
    def _on_danmaku(self, event: dict) -> None:
        rules = self.config.section("rules")
        user = event.get("user") or "观众"
        content = (event.get("content") or "").strip()
        if not content:
            return
        if user in (rules.get("ignore_users") or []):
            return
        for keyword in rules.get("ignore_keywords") or []:
            if keyword and keyword in content:
                return

        if rules.get("song_request", True):
            match = SONG_RE.match(content)
            if match:
                self._handle_song(user, match.group(1).strip())
                return

        if not rules.get("danmaku_speak", True):
            return

        limit = int(rules.get("max_chars", 40) or 40)
        shown = content if len(content) <= limit else content[:limit] + "…"
        text = str(rules.get("danmaku_template") or "「{user}」说：{content}").format(user=user, content=shown)

        if str(rules.get("reply_mode", "raw")) == "ai":
            reply = self._ask_llm(
                [
                    {"role": "system", "content": AI_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": f"观众昵称：{user}\n弹幕内容：{content}\n请自然地回应这位观众。",
                    },
                ]
            )
            if reply:
                text = f"回复「{user}」：{reply}"

        self._speak(text, key="danmaku")

    # ---------------- 礼物 ----------------
    def _on_gift(self, event: dict) -> None:
        rules = self.config.section("rules")
        if not rules.get("gift_thanks", True):
            return
        user = event.get("user") or "观众"
        gift = event.get("gift") or "礼物"
        try:
            num = int(event.get("num") or 1)
        except (TypeError, ValueError):
            num = 1
        thanks = str(rules.get("gift_thanks_text") or "谢谢老板！")

        if str(rules.get("reply_mode", "raw")) == "ai":
            reply = self._ask_llm(
                [
                    {"role": "system", "content": AI_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": f"观众「{user}」送出了「{gift}」×{num}，请用一句话热情地感谢他。",
                    },
                ]
            )
            if reply:
                thanks = reply

        if event.get("type") == "super_chat":
            text = f"感谢「{user}」的醒目留言，{thanks}"
        else:
            text = str(rules.get("gift_template") or "感谢「{user}」送出的{gift}{num}个，{thanks}").format(
                user=user, gift=gift, num=num, thanks=thanks
            )
        self._speak(text, key="gift", priority=event.get("type") == "super_chat", bypass_limit=True)

    # ---------------- 点歌 ----------------
    def _handle_song(self, user: str, query: str) -> None:
        if not query:
            self._speak(f"{user}，点歌请说“点歌 歌名”哦")
            return
        song = self.find_song(query)
        if not song:
            self.hub.publish("info", f"曲库里没有《{query}》", platform="sim")
            self._speak(f"曲库里还没有《{query}》这首歌")
            return
        with self._state_lock:
            self.stats["song"] += 1
        self._speak(f"好的，{user}点的《{song.stem}》，这就放给你听", priority=True)
        self.hub.publish("sys", f"点歌成功：{song.name}")
        self.player.play(song, volume=int(self.config.get("tts.volume", 100) or 100))

    def list_music(self) -> list[dict]:
        items = []
        for path in sorted(music_dir().iterdir()):
            if path.suffix.lower() in (".mp3", ".wav", ".m4a", ".flac", ".wma"):
                items.append({"name": path.stem, "file": path.name, "size": path.stat().st_size})
        return items

    def find_song(self, query: str) -> Path | None:
        files = [p for p in music_dir().iterdir() if p.suffix.lower() in (".mp3", ".wav", ".m4a", ".flac", ".wma")]
        target = _normalize(query)
        if not target:
            return None
        for path in files:
            if _normalize(path.stem) == target:
                return path
        for path in files:
            stem = _normalize(path.stem)
            if target in stem or stem in target:
                return path
        best, best_ratio = None, 0.0
        for path in files:
            ratio = _similarity(target, _normalize(path.stem))
            if ratio > best_ratio:
                best, best_ratio = path, ratio
        return best if best_ratio >= 0.6 else None

    # ---------------- 播报 ----------------
    def _speak(self, text: str, key: str = "general", priority: bool = False, bypass_limit: bool = False) -> None:
        text = (text or "").strip()
        if not text:
            return
        if not bypass_limit and not self._allow_speak():
            with self._state_lock:
                self.stats["skipped"] += 1
            self.hub.publish("info", f"跳过播报（限流）：{text[:20]}…")
            return
        self.tts.speak(text, priority=priority)
        with self._state_lock:
            self.stats["speak"] += 1
            self._last_speak = time.time()
            self._speech_times.append(self._last_speak)
        self.hub.publish("speak", text, key=key)

    def _allow_speak(self) -> bool:
        rules = self.config.section("rules")
        now = time.time()
        min_interval = float(rules.get("min_interval", 1.2) or 0)
        max_per_minute = int(rules.get("max_per_minute", 24) or 0)
        with self._state_lock:
            if now - self._last_speak < min_interval:
                return False
            self._speech_times = [t for t in self._speech_times if now - t < 60]
            if max_per_minute and len(self._speech_times) >= max_per_minute:
                return False
        return True

    # ---------------- 大模型 ----------------
    def _ask_llm(self, messages: list[dict]) -> str:
        cfg = self.config.section("llm")
        if not cfg.get("base_url") or not cfg.get("model"):
            if not self._llm_warned:
                self._llm_warned = True
                self.hub.publish("error", "AI 回复模式需要先配置大模型，本次已回退为直接播报")
            return ""
        if (cfg.get("provider") in ("qwen", "openai", "custom")) and not (cfg.get("api_key") or "").strip():
            if not self._llm_warned:
                self._llm_warned = True
                self.hub.publish("error", "AI 回复模式需要填写 API Key，本次已回退为直接播报")
            return ""
        try:
            return llm.chat(messages, cfg)
        except Exception as exc:
            self.hub.publish("error", f"大模型调用失败：{exc}")
            return ""

    # ---------------- 状态 ----------------
    def snapshot(self) -> dict:
        with self._state_lock:
            status = dict(self.status)
            stats = dict(self.stats)
        uptime = int(time.time() - status["since"]) if status.get("since") else 0
        return {
            "status": status,
            "stats": stats,
            "uptime": uptime,
            "sim_running": self.sim_running(),
            "music": len(self.list_music()),
            "now": datetime.now().strftime("%H:%M:%S"),
        }


def _normalize(text: str) -> str:
    text = re.sub(r"\s+", "", (text or "").lower())
    return re.sub(r"[《》\"'“”‘’()（）\[\]【】,，.。!！?？~～-]", "", text)


def _similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    common = sum(1 for ch in set(a) if ch in b)
    return common / max(len(set(a)), len(set(b)))