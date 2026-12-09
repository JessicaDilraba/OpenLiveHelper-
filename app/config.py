"""配置读写。

便携版原则：所有配置都保存在程序目录下的 data/config.json，
不会写入注册表、用户目录或任何系统位置，删掉文件夹即彻底卸载。
"""

from __future__ import annotations

import copy
import json
import sys
import threading
from pathlib import Path

APP_NAME = "OpenLiveHelper"
APP_VERSION = "1.0.0"

# 内置音色为空表示跟随系统默认音色
DEFAULT_CONFIG: dict = {
    "llm": {
        "provider": "qwen",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "api_key": "",
        "model": "qwen-plus",
        "temperature": 0.7,
        "max_tokens": 120,
        "timeout": 20,
    },
    "tts": {
        "engine": "auto",      # auto / sapi / powershell
        "voice": "",           # 空 = 系统默认
        "rate": 0,             # -10 ~ 10
        "volume": 100,         # 0 ~ 100
    },
    "live": {
        "platform": "bilibili",
        "bilibili_room_id": "",
        "douyin_room_id": "",
    },
    "rules": {
        "danmaku_speak": True,
        "gift_thanks": True,
        "song_request": True,
        "greet_enter": False,
        "reply_mode": "raw",           # raw = 直接读弹幕; ai = 大模型生成一句回复
        "danmaku_template": "「{user}」说：{content}",
        "gift_template": "感谢「{user}」送出的{gift}{num}个，{thanks}",
        "gift_thanks_text": "谢谢老板，爱你！",
        "max_chars": 40,
        "min_interval": 1.2,           # 两条播报之间的最小间隔（秒）
        "max_per_minute": 24,          # 每分钟最多播报条数
        "ignore_users": [],
        "ignore_keywords": ["签到", "打卡", "欢迎", "我来啦"],
    },
    "sim": {
        "interval": 3.0,
        "with_gift": True,
    },
}


class Config:
    """线程安全的配置对象，支持点路径读写与深度合并。"""

    def __init__(self, path: Path | None = None) -> None:
        self._lock = threading.RLock()
        self.path = path or default_config_path()
        self.data = copy.deepcopy(DEFAULT_CONFIG)
        self.load()

    # ---------------- 基础 ----------------
    def load(self) -> None:
        try:
            if self.path.exists():
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    with self._lock:
                        self.data = _deep_merge(copy.deepcopy(DEFAULT_CONFIG), raw)
        except Exception:
            # 配置损坏时不阻塞启动，直接使用默认值
            self.data = copy.deepcopy(DEFAULT_CONFIG)

    def save(self) -> None:
        with self._lock:
            snapshot = copy.deepcopy(self.data)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    # ---------------- 读取 ----------------
    def get(self, dotted: str, default=None):
        node = self.data
        for key in dotted.split("."):
            if not isinstance(node, dict) or key not in node:
                return default
            node = node[key]
        return node

    def section(self, name: str) -> dict:
        with self._lock:
            return copy.deepcopy(self.data.get(name, {}))

    def snapshot(self) -> dict:
        with self._lock:
            return copy.deepcopy(self.data)

    # ---------------- 写入 ----------------
    def update(self, patch: dict) -> None:
        """按分区合并用户提交的配置；只接受已存在的分区，避免写入垃圾字段。"""
        if not isinstance(patch, dict):
            return
        with self._lock:
            for section, values in patch.items():
                if section not in DEFAULT_CONFIG or not isinstance(values, dict):
                    continue
                self.data[section] = _deep_merge(self.data.get(section, {}), values)
        self.save()


def _deep_merge(base: dict, patch: dict) -> dict:
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            base[key] = _deep_merge(base[key], value)
        elif isinstance(value, (str, int, float, bool, list, type(None))):
            base[key] = value
    return base


def app_dir() -> Path:
    """程序目录：打包后是 exe 所在目录，开发时是项目根目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def default_config_path() -> Path:
    return app_dir() / "data" / "config.json"


def music_dir() -> Path:
    path = app_dir() / "music"
    path.mkdir(parents=True, exist_ok=True)
    return path