"""本地 HTTP 服务：既提供网页界面，也提供 JSON 接口。

只监听 127.0.0.1，不对外网暴露；用浏览器打开就是一个"桌面软件"。
"""

from __future__ import annotations

import json
import mimetypes
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import llm
from .config import APP_NAME, APP_VERSION, app_dir, music_dir


def ui_dir() -> Path:
    base = Path(getattr(sys, "_MEIPASS", app_dir()))
    return base / "ui"


class Api:
    """把各个模块组装成 HTTP 层能用的动作集合。"""

    def __init__(self, config, hub, engine, tts, host: str, port: int) -> None:
        self.config = config
        self.hub = hub
        self.engine = engine
        self.tts = tts
        self.host = host
        self.port = port
        self.started_at = time.time()

    # ---------------- 读 ----------------
    def state(self) -> dict:
        return {
            "ok": True,
            "app": {"name": APP_NAME, "version": APP_VERSION},
            "config": self.config.snapshot(),
            "providers": llm.PROVIDERS,
            "voices": self.tts.voices(),
            "tts_status": self.tts.status(),
            "engine": self.engine.snapshot(),
            "music": self.engine.list_music(),
            "relay_url": f"http://{self.host}:{self.port}/api/relay/douyin",
            "paths": {
                "data": str(self.config.path.parent),
                "music": str(music_dir()),
            },
        }

    # ---------------- 写 ----------------
    def save_config(self, payload: dict) -> dict:
        self.config.update(payload.get("config") if "config" in payload else payload)
        return {"ok": True, "config": self.config.snapshot()}

    def tts_test(self, payload: dict) -> dict:
        text = str(payload.get("text") or "你好，我是开源直播助手，语音播报已经就绪。")
        self.tts.test(text)
        return {"ok": True, "text": text, "backend": self.tts.status()}

    def tts_stop(self, payload: dict) -> dict:
        self.tts.stop()
        return {"ok": True}

    def llm_test(self, payload: dict) -> dict:
        cfg = self.config.section("llm")
        override = payload.get("llm") or {}
        cfg.update({k: v for k, v in override.items() if k in cfg})
        result = llm.test_connection(cfg)
        self.hub.publish("sys", f"大模型连通性测试通过：{result['reply'][:40]}")
        return {"ok": True, **result}

    def live_start(self, payload: dict) -> dict:
        snapshot = self.engine.start(payload.get("platform"), payload.get("room_id"))
        return {"ok": True, "engine": snapshot}

    def live_stop(self, payload: dict) -> dict:
        return {"ok": True, "engine": self.engine.stop()}

    def sim_start(self, payload: dict) -> dict:
        snapshot = self.engine.start_sim(payload.get("interval"), payload.get("with_gift"))
        return {"ok": True, "engine": snapshot}

    def sim_stop(self, payload: dict) -> dict:
        return {"ok": True, "engine": self.engine.stop_sim()}

    def sim_send(self, payload: dict) -> dict:
        return self.engine.send_test_event(payload)

    def relay_douyin(self, payload: dict) -> dict:
        return self.engine.relay_douyin(payload)

    def events(self, since: int) -> dict:
        return {
            "ok": True,
            "events": self.hub.since(since),
            "last_seq": self.hub.last_seq,
            "engine": self.engine.snapshot(),
        }

    def music_list(self) -> dict:
        return {"ok": True, "music": self.engine.list_music(), "dir": str(music_dir())}

    def music_play(self, payload: dict) -> dict:
        name = str(payload.get("name") or "")
        song = self.engine.find_song(name) if name else None
        if not song:
            raise ValueError("曲库里没有这首歌")
        self.engine.player.play(song)
        return {"ok": True, "name": song.stem}

    def music_stop(self, payload: dict) -> dict:
        self.engine.player.stop()
        return {"ok": True}


class Handler(BaseHTTPRequestHandler):
    server_version = f"{APP_NAME}/{APP_VERSION}"
    protocol_version = "HTTP/1.1"

    api: Api  # 由 create_server 注入

    # ---------------- 路由表 ----------------
    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)
        try:
            if path.startswith("/api/"):
                self._handle_get_api(path, query)
                return
            self._serve_static(path)
        except BrokenPipeError:
            pass
        except Exception as exc:  # pragma: no cover
            self._json({"ok": False, "error": str(exc)}, status=500)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        try:
            payload = self._read_json()
            self._handle_post_api(parsed.path, payload)
        except BrokenPipeError:
            pass
        except ValueError as exc:
            self._json({"ok": False, "error": str(exc)}, status=400)
        except RuntimeError as exc:
            self._json({"ok": False, "error": str(exc)}, status=400)
        except Exception as exc:  # pragma: no cover
            self._json({"ok": False, "error": f"服务器错误：{exc}"}, status=500)

    # ---------------- API ----------------
    def _handle_get_api(self, path: str, query: dict) -> None:
        api = self.api
        if path == "/api/state":
            self._json(api.state())
        elif path == "/api/events":
            since = int((query.get("since") or ["0"])[0] or 0)
            self._json(api.events(since))
        elif path == "/api/music":
            self._json(api.music_list())
        elif path == "/api/tts/voices":
            self._json({"ok": True, "voices": api.tts.voices(refresh=True)})
        elif path == "/api/ping":
            self._json({"ok": True, "uptime": round(time.time() - api.started_at, 1)})
        else:
            self._json({"ok": False, "error": "接口不存在"}, status=404)

    def _handle_post_api(self, path: str, payload: dict) -> None:
        api = self.api
        routes = {
            "/api/config": lambda p: api.save_config(p),
            "/api/tts/test": api.tts_test,
            "/api/tts/stop": api.tts_stop,
            "/api/llm/test": api.llm_test,
            "/api/live/start": api.live_start,
            "/api/live/stop": api.live_stop,
            "/api/sim/start": api.sim_start,
            "/api/sim/stop": api.sim_stop,
            "/api/sim/send": api.sim_send,
            "/api/relay/douyin": api.relay_douyin,
            "/api/music/play": api.music_play,
            "/api/music/stop": api.music_stop,
        }
        handler = routes.get(path)
        if not handler:
            self._json({"ok": False, "error": "接口不存在"}, status=404)
            return
        self._json(handler(payload))

    # ---------------- 静态文件 ----------------
    def _serve_static(self, path: str) -> None:
        if path in ("/", "/index.html"):
            target = ui_dir() / "index.html"
        else:
            safe = path.lstrip("/").replace("..", "")
            target = ui_dir() / safe
        if not target.is_file():
            self._json({"ok": False, "error": "页面不存在"}, status=404)
            return
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in ("application/javascript", "application/json"):
            content_type += "; charset=utf-8"
        body = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    # ---------------- 工具 ----------------
    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        raw = self.rfile.read(length)
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"请求内容不是合法 JSON：{exc}") from exc
        return data if isinstance(data, dict) else {}

    def _json(self, data: dict, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args) -> None:  # 关掉每条请求的控制台噪声
        return


def create_server(host: str, port: int, api: Api) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {"api": api})
    httpd = ThreadingHTTPServer((host, port), handler)
    httpd.daemon_threads = True
    return httpd


def run_server_in_thread(httpd: ThreadingHTTPServer) -> threading.Thread:
    thread = threading.Thread(target=httpd.serve_forever, name="http-server", daemon=True)
    thread.start()
    return thread