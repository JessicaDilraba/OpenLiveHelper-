"""OpenLiveHelper / 开源直播助手 —— 启动入口。

用法：
    python main.py                # 启动并自动打开浏览器
    python main.py --port 8790    # 指定端口
    python main.py --no-browser   # 只启动服务，不打开浏览器
"""

from __future__ import annotations

import argparse
import asyncio
import socket
import sys
import threading
import time
import webbrowser

from app.config import APP_NAME, APP_VERSION, Config, app_dir
from app.engine import LiveEngine
from app.events import EventHub
from app.player import AudioPlayer
from app.server import Api, create_server, run_server_in_thread
from app.tts import TtsEngine


def _find_free_port(host: str, preferred: int, tries: int = 20) -> int:
    for offset in range(tries):
        port = preferred + offset
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((host, port))
            except OSError:
                continue
            return port
    raise RuntimeError(f"{preferred}-{preferred + tries - 1} 端口都被占用了，请用 --port 指定其他端口")


def _start_asyncio_loop() -> asyncio.AbstractEventLoop:
    loop = asyncio.new_event_loop()

    def runner() -> None:
        asyncio.set_event_loop(loop)
        loop.run_forever()

    threading.Thread(target=runner, name="asyncio-loop", daemon=True).start()
    return loop


def _banner(url: str) -> None:
    lines = [
        "",
        f"  {APP_NAME} v{APP_VERSION}  开源直播助手",
        "  --------------------------------------------",
        f"  控制台地址：{url}",
        "  关闭本窗口即可退出程序（配置会自动保存）",
        "",
    ]
    print("\n".join(lines), flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OpenLiveHelper 开源直播助手")
    parser.add_argument("--port", type=int, default=8765, help="本地控制台端口，默认 8765")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址，默认仅本机")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    args = parser.parse_args(argv)

    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:
        pass

    config = Config()
    hub = EventHub()
    tts = TtsEngine(config, hub)
    player = AudioPlayer(hub)
    engine = LiveEngine(config, hub, tts, player)
    loop = _start_asyncio_loop()
    engine.attach_loop(loop)

    port = _find_free_port(args.host, args.port)
    api = Api(config, hub, engine, tts, args.host, port)
    try:
        httpd = create_server(args.host, port, api)
    except OSError as exc:
        print(f"启动失败：{exc}")
        return 1
    run_server_in_thread(httpd)

    url = f"http://{args.host}:{port}/"
    _banner(url)
    hub.publish("sys", f"{APP_NAME} 已启动，配置目录：{config.path.parent}")
    print(f"  程序目录：{app_dir()}", flush=True)

    # 后台预热一次音色列表，避免第一次点"试听"有延迟
    threading.Thread(target=lambda: tts.voices(), name="tts-probe", daemon=True).start()

    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()

    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\n正在退出 …")
    finally:
        try:
            engine.stop()
            tts.stop()
            player.stop()
            httpd.shutdown()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())