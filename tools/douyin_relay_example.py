"""抖音弹幕中继示例（可选工具）。

OpenLiveHelper 的抖音模式使用「本地中继」：只要有人把弹幕按约定格式 POST 过来，
就能走完整的播报、答谢、点歌流程。本脚本演示如何推送，方便对接你自己的采集脚本。

用法一：手动推一条
    python tools/douyin_relay_example.py --user 小明 --content "主播好"

用法二：从标准输入逐行读 JSON 再转发
    type events.jsonl | python tools/douyin_relay_example.py --stdin

用法三：发一串演示数据（配合界面上的“抖音”模式看效果）
    python tools/douyin_relay_example.py --demo
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

DEFAULT_URL = "http://127.0.0.1:8765/api/relay/douyin"


def push(url: str, payload: dict) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            data = json.loads(response.read().decode("utf-8", "replace"))
        print("OK ", data)
    except urllib.error.HTTPError as exc:
        print("HTTP", exc.code, exc.read().decode("utf-8", "replace"))
    except Exception as exc:
        print("推送失败：", exc)


def main() -> int:
    parser = argparse.ArgumentParser(description="抖音弹幕中继示例")
    parser.add_argument("--url", default=DEFAULT_URL, help="中继地址")
    parser.add_argument("--user", default="测试观众")
    parser.add_argument("--content", default="主播晚上好")
    parser.add_argument("--stdin", action="store_true", help="从标准输入逐行读取 JSON")
    parser.add_argument("--demo", action="store_true", help="发送一组演示数据")
    args = parser.parse_args()

    if args.stdin:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                push(args.url, json.loads(line))
            except json.JSONDecodeError:
                print("跳过非 JSON 行：", line[:60])
        return 0

    if args.demo:
        demo = [
            {"type": "danmaku", "user": "抖音小王", "content": "这个助手哪里下载"},
            {"type": "danmaku", "user": "夜风", "content": "点歌 夜曲"},
            {"type": "gift", "user": "西瓜太郎", "gift": "小心心", "num": 5, "price": 5},
            {"type": "danmaku", "user": "阿茶", "content": "声音挺好听的"},
        ]
        for item in demo:
            push(args.url, item)
            time.sleep(1.5)
        return 0

    push(args.url, {"type": "danmaku", "user": args.user, "content": args.content})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())