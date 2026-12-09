"""B 站直播间弹幕接收（官方公开的直播间长连接协议，自己实现，无第三方封装）。

流程：
1. 用房间短号换取真实房间号（room_init）
2. 尝试获取弹幕服务器地址与鉴权 token（getDanmuInfo），失败则使用默认服务器
3. WebSocket 建连 → 发送鉴权包（op=7）→ 每 30 秒心跳（op=2）→ 持续收包
4. 包体支持明文 JSON、zlib、brotli 三种压缩格式
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import ssl
import struct
import time
import urllib.parse
import urllib.request
import zlib

from .base import DanmakuSource, make_event

try:  # 新版 websockets 把客户端迁到了 websockets.asyncio.client
    from websockets.asyncio.client import connect as ws_connect
except Exception:  # pragma: no cover - 兼容旧版本
    from websockets import connect as ws_connect  # type: ignore

try:
    import brotli  # 可选依赖，用于 protover=3 的压缩包
except Exception:  # pragma: no cover
    brotli = None

DEFAULT_HOSTS = [
    "broadcastlv.chat.bilibili.com",
    "tx-bj-live-comet-02.chat.bilibili.com",
    "tx-gz-live-comet-03.chat.bilibili.com",
]

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

OP_HEARTBEAT = 2
OP_HEARTBEAT_REPLY = 3
OP_MESSAGE = 5
OP_AUTH = 7
OP_AUTH_REPLY = 8


def pack_packet(op: int, body: bytes, version: int = 1) -> bytes:
    header = struct.pack(">IHHII", 16 + len(body), 16, version, op, 1)
    return header + body


def iter_packets(buffer: bytearray):
    """从缓冲区里按 B 站协议切出完整包，返回 (op, version, body) 列表。"""
    packets = []
    while len(buffer) >= 16:
        total, header_len, version, op, _ = struct.unpack(">IHHII", bytes(buffer[:16]))
        if total < header_len or total > 16 * 1024 * 1024:
            buffer.clear()
            break
        if len(buffer) < total:
            break
        body = bytes(buffer[header_len:total])
        del buffer[:total]
        packets.append((op, version, body))
    return packets


def decode_body(version: int, body: bytes) -> list[dict]:
    """把通知包解开成若干条 JSON 消息，兼容 zlib / brotli 嵌套压缩。"""
    if version == 0 or version == 1:
        return _loads(body)
    try:
        if version == 2:
            raw = zlib.decompress(body)
        elif version == 3:
            if brotli is None:
                return []
            raw = brotli.decompress(body)
        else:
            return _loads(body)
    except Exception:
        return []
    # 解压后还是一堆完整的包，需要再切一次
    inner = bytearray(raw)
    messages: list[dict] = []
    for op, ver, payload in iter_packets(inner):
        if op == OP_MESSAGE:
            messages.extend(decode_body(ver, payload))
    return messages


def _loads(body: bytes) -> list[dict]:
    text = body.decode("utf-8", "ignore").strip("\x00").strip()
    if not text:
        return []
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    if isinstance(data, dict):
        return [data]
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    return []


def _http_json(url: str, timeout: int = 8) -> dict:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": UA, "Referer": "https://live.bilibili.com/"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8", "replace"))


# ---- WBI 签名（B 站 2023 年起对部分 Web 接口加的参数签名，公开算法） ----
# 取 img_key + sub_key 后按固定表重排，截 32 位得到 mixin key。
_MIXIN_KEY_ENC_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
    61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
    36, 20, 34, 44, 52,
]

_WBI_CACHE: dict = {"key": "", "ts": 0.0}


def _wbi_mixin_key() -> str:
    now = time.time()
    if _WBI_CACHE["key"] and now - _WBI_CACHE["ts"] < 6 * 3600:
        return _WBI_CACHE["key"]
    try:
        data = _http_json("https://api.bilibili.com/x/web-interface/nav")
        wbi = (data.get("data") or {}).get("wbi_img") or {}
        img_key = str(wbi.get("img_url", "")).rsplit("/", 1)[-1].split(".")[0]
        sub_key = str(wbi.get("sub_url", "")).rsplit("/", 1)[-1].split(".")[0]
        raw = img_key + sub_key
        if len(raw) < 64:
            return ""
        key = "".join(raw[i] for i in _MIXIN_KEY_ENC_TAB)[:32]
        _WBI_CACHE.update({"key": key, "ts": now})
        return key
    except Exception:
        return ""


def sign_query(params: dict) -> str:
    """给查询参数补上 wts 与 w_rid（拿不到 key 时退化为不带签名的普通查询）。"""
    params = {key: value for key, value in params.items()}
    params["wts"] = int(time.time())
    query = urllib.parse.urlencode(sorted(params.items()))
    mixin_key = _wbi_mixin_key()
    if mixin_key:
        params["w_rid"] = hashlib.md5((query + mixin_key).encode("utf-8")).hexdigest()
    return urllib.parse.urlencode(sorted(params.items()))


class BilibiliSource(DanmakuSource):
    platform = "bilibili"

    def __init__(self, room_id: str, on_event, on_status=None) -> None:
        super().__init__(room_id, on_event, on_status)
        self._stop = asyncio.Event()
        self.real_room_id = 0
        self.live_status = 0
        self._hosts: list[tuple[str, int]] = []
        self._token = ""
        self._host_index = 0
        self._auth_ok = False

    async def close(self) -> None:
        self._stop.set()

    # ---------------- 主循环 ----------------
    async def run(self) -> None:
        backoff = 2
        while not self._stop.is_set():
            try:
                self.status("connecting", "正在连接 B 站直播间 …")
                await self._connect_once()
                if self._stop.is_set():
                    break
                backoff = 2
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.status("error", f"连接异常：{exc}")
            if self._stop.is_set():
                break
            self.status("reconnect", f"{backoff} 秒后重连 …")
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=backoff)
            except asyncio.TimeoutError:
                pass
            backoff = min(backoff * 2, 60)

    async def _connect_once(self) -> None:
        if not self.room_id:
            raise ValueError("请先填写 B 站直播间房间号")
        if not self.real_room_id:
            self.real_room_id, self.live_status = await asyncio.to_thread(self._resolve_room)
        host, port, token = await asyncio.to_thread(self._resolve_danmu_server)

        self._auth_ok = False
        protover = 3 if brotli is not None else 2
        uri = f"wss://{host}:{port}/sub"
        self.status("connecting", f"正在连接弹幕服务器 {host} …")
        try:
            ws = await ws_connect(
                uri,
                ping_interval=None,
                max_size=None,
                close_timeout=5,
                ssl=ssl.create_default_context(),
            )
        except OSError:
            # 该域名解析/连接失败，剔除后换下一个，避免一直卡在同一个坏节点
            self._hosts = [item for item in self._hosts if item[0] != host]
            raise
        async with ws:
            auth = {
                "uid": 0,
                "roomid": self.real_room_id,
                "protover": protover,
                "platform": "web",
                "type": 2,
                "key": token,
            }
            await ws.send(pack_packet(OP_AUTH, json.dumps(auth).encode("utf-8")))
            heartbeat = asyncio.create_task(self._heartbeat(ws))
            try:
                await self._read_loop(ws)
            finally:
                heartbeat.cancel()
        if not self._auth_ok and not self._stop.is_set():
            raise RuntimeError("弹幕服务器未响应鉴权，稍后自动重连")

    async def _heartbeat(self, ws) -> None:
        payload = b"[object Object]"
        try:
            while not self._stop.is_set():
                await ws.send(pack_packet(OP_HEARTBEAT, payload))
                await asyncio.sleep(30)
        except (asyncio.CancelledError, Exception):
            return

    async def _read_loop(self, ws) -> None:
        buffer = bytearray()
        async for message in ws:
            if isinstance(message, str):
                message = message.encode("utf-8")
            buffer.extend(message)
            for op, version, body in iter_packets(buffer):
                if op == OP_MESSAGE:
                    for item in decode_body(version, body):
                        self._dispatch(item)
                elif op == OP_AUTH_REPLY:
                    code = 0
                    try:
                        code = int(json.loads(body.decode("utf-8", "replace") or "{}").get("code", 0))
                    except Exception:
                        code = 0
                    if code == 0:
                        self._auth_ok = True
                        suffix = "直播中" if self.live_status == 1 else "未开播"
                        self.status("live", f"已进入直播间 {self.real_room_id}（{suffix}，正在接收弹幕）")
                    else:
                        self.status("error", f"弹幕鉴权失败（code={code}），请稍后重试")
                elif op == OP_HEARTBEAT_REPLY:
                    continue

    # ---------------- 解析 ----------------
    def _dispatch(self, payload: dict) -> None:
        cmd = str(payload.get("cmd", "")).split(":")[0]
        data = payload.get("data") or {}
        try:
            if cmd == "DANMU_MSG":
                info = payload.get("info") or []
                text = str(info[1]) if len(info) > 1 else ""
                user = ""
                if len(info) > 2 and isinstance(info[2], list) and len(info[2]) > 1:
                    user = str(info[2][1])
                medal = ""
                if len(info) > 3 and isinstance(info[3], list) and info[3]:
                    medal = str(info[3][1]) if len(info[3]) > 1 else ""
                self.emit(make_event("danmaku", self.platform, user or "观众", text, medal=medal))
            elif cmd == "SEND_GIFT":
                self.emit(
                    make_event(
                        "gift",
                        self.platform,
                        str(data.get("uname", "观众")),
                        str(data.get("giftName", "礼物")),
                        gift=str(data.get("giftName", "礼物")),
                        num=int(data.get("num", 1) or 1),
                        price=float(data.get("price", 0) or 0) / 1000.0,
                    )
                )
            elif cmd == "SUPER_CHAT_MESSAGE":
                info = data.get("user_info") or {}
                self.emit(
                    make_event(
                        "super_chat",
                        self.platform,
                        str(info.get("uname", "观众")),
                        str(data.get("message", "")),
                        price=float(data.get("price", 0) or 0),
                    )
                )
            elif cmd == "GUARD_BUY":
                self.emit(
                    make_event(
                        "gift",
                        self.platform,
                        str(data.get("username", "观众")),
                        "",
                        gift=str(data.get("gift_name", "大航海")),
                        num=int(data.get("num", 1) or 1),
                    )
                )
            elif cmd == "INTERACT_WORD":
                self.emit(
                    make_event(
                        "enter",
                        self.platform,
                        str(data.get("uname", "观众")),
                        "",
                    )
                )
        except Exception:
            return

    # ---------------- 接口 ----------------
    def _resolve_room(self) -> tuple[int, int]:
        try:
            data = _http_json(f"https://api.live.bilibili.com/room/v1/Room/room_init?id={self.room_id}")
            info = data.get("data") or {}
            if data.get("code") == 0 and info.get("room_id"):
                return int(info["room_id"]), int(info.get("live_status", 0) or 0)
        except Exception:
            pass
        # 短号直接用、长号直接用，交给服务端判断
        return int(self.room_id), 0

    def _resolve_danmu_server(self) -> tuple[str, int, str]:
        if not self._hosts:
            try:
                query = sign_query({"id": self.real_room_id or self.room_id, "type": 0})
                data = _http_json(
                    "https://api.live.bilibili.com/xlive/web-room/v1/index/getDanmuInfo?" + query
                )
                info = data.get("data") or {}
                hosts = info.get("host_list") or []
                if hosts:
                    self._hosts = [
                        (str(item.get("host")), int(item.get("wss_port") or 443)) for item in hosts
                    ]
                self._token = str(info.get("token", ""))
            except Exception:
                pass

        if self._hosts:
            host, port = self._hosts[self._host_index % len(self._hosts)]
            self._host_index += 1
            return host, port, self._token

        host = DEFAULT_HOSTS[self._host_index % len(DEFAULT_HOSTS)]
        self._host_index += 1
        return host, 443, ""