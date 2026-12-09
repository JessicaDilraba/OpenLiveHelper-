"""点歌播放器：用 Windows 自带 MCI（winmm）播放 mp3 / wav，
不依赖 ffmpeg、不依赖任何第三方播放器，真正做到解压即用。
"""

from __future__ import annotations

import ctypes
import shutil
import tempfile
import threading
import uuid
from pathlib import Path

IS_WINDOWS = __import__("sys").platform == "win32"


class AudioPlayer:
    def __init__(self, hub=None) -> None:
        self.hub = hub
        self._lock = threading.Lock()
        self._alias = ""
        self._thread: threading.Thread | None = None
        self._stop_flag = threading.Event()
        self.current: str = ""
        self._mci = ctypes.windll.winmm.mciSendStringW if IS_WINDOWS else None
        self._temp_files: list[str] = []

    # ---------------- 对外接口 ----------------
    def play(self, path: Path | str, volume: int = 100) -> None:
        self.stop()
        self._stop_flag.clear()
        self.current = Path(path).name
        self._thread = threading.Thread(
            target=self._play_worker, args=(str(path), volume), name="audio-player", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_flag.set()
        with self._lock:
            if self._alias and self._mci:
                self._mci(f"stop {self._alias}")
                self._mci(f"close {self._alias}")
            self._alias = ""
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2)
        self._thread = None
        self.current = ""

    def is_playing(self) -> bool:
        thread = self._thread
        return bool(thread and thread.is_alive())

    # ---------------- 内部实现 ----------------
    def _play_worker(self, path: str, volume: int) -> None:
        if not self._mci:
            if self.hub:
                self.hub.publish("error", "当前系统不支持音频播放（仅 Windows 可用）")
            return
        source = Path(path)
        if not source.exists():
            if self.hub:
                self.hub.publish("error", f"找不到音频文件：{source.name}")
            return

        playable = _ascii_copy(source, self._temp_files)
        alias = "olh_" + uuid.uuid4().hex[:8]
        kind = "waveaudio" if playable.suffix.lower() == ".wav" else "mpegvideo"
        with self._lock:
            self._alias = alias
        try:
            if self._mci(f'open "{playable}" type {kind} alias {alias}') != 0:
                raise OSError("无法打开音频文件，可能是编码不受支持")
            self._mci(f"setaudio {alias} volume to {max(0, min(1000, int(volume * 10)))}")
            if self._mci(f"play {alias}") != 0:
                raise OSError("播放失败")
            while not self._stop_flag.is_set():
                mode = self._status_mode(alias)
                if mode not in ("playing", "paused"):
                    break
                self._stop_flag.wait(0.4)
        except Exception as exc:
            if self.hub:
                self.hub.publish("error", f"点歌播放失败：{exc}")
        finally:
            with self._lock:
                try:
                    self._mci(f"close {alias}")
                except Exception:
                    pass
                if self._alias == alias:
                    self._alias = ""
            _cleanup(self._temp_files)

    def _status_mode(self, alias: str) -> str:
        buffer = ctypes.create_unicode_buffer(64)
        code = self._mci(f"status {alias} mode", buffer, 63, 0)
        if code != 0:
            return "stopped"
        return buffer.value.strip()


def _ascii_copy(source: Path, bag: list[str]) -> Path:
    """MCI 对中文路径不友好，统一复制成纯英文临时文件再播放。"""
    try:
        str(source).encode("ascii")
        return source
    except UnicodeEncodeError:
        pass
    temp_dir = Path(tempfile.gettempdir()) / "openlivehelper-audio"
    temp_dir.mkdir(parents=True, exist_ok=True)
    target = temp_dir / f"{uuid.uuid4().hex[:8]}{source.suffix.lower()}"
    shutil.copyfile(source, target)
    bag.append(str(target))
    return target


def _cleanup(files: list[str]) -> None:
    for item in files:
        try:
            Path(item).unlink(missing_ok=True)
        except Exception:
            pass
    files.clear()