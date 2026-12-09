"""内置免费语音合成（TTS）。

设计目标：不需要任何密钥、不需要联网、不需要额外安装语音包就能直接说话。
优先级：
1. Windows 自带 SAPI5 语音（通过 COM 调用，最稳、延迟最低）；
2. 如果 COM 方式不可用，则退回到 PowerShell 的 System.Speech（同样使用系统语音）。

支持中文系统常见的 Microsoft Huihui / Kangkang / Yaoyao 等音色，
默认会自动挑选一个中文音色，避免用英文音色读中文。
"""

from __future__ import annotations

import queue
import re
import shutil
import subprocess
import threading

POWERSHELL = shutil.which("powershell") or shutil.which("pwsh") or "powershell"

_CJK_HINTS = ("chinese", "中文", "huihui", "kangkang", "yaoyao", "xiaoxiao", "yunxi", "晓晓", "云希")


class BaseBackend:
    name = "base"

    def list_voices(self) -> list[dict]:
        raise NotImplementedError

    def speak(self, text: str, rate: int, volume: int, voice: str, purge: bool = False) -> None:
        raise NotImplementedError

    def stop(self) -> None:
        pass


class SapiBackend(BaseBackend):
    """通过 COM 直接驱动 SAPI5。"""

    name = "sapi"

    def __init__(self) -> None:
        import comtypes.client  # noqa: F401  (延迟导入，便于优雅降级)

        self._comtypes = __import__("comtypes")
        self._client = __import__("comtypes.client", fromlist=["client"])
        self._voice = self._create_voice()

    def _create_voice(self):
        # dynamic=True：不生成 comtypes.gen 代码，便于 PyInstaller 打包
        return self._client.CreateObject("SAPI.SpVoice", dynamic=True)

    def _tokens(self):
        return self._voice.GetVoices()

    def list_voices(self) -> list[dict]:
        voices: list[dict] = []
        try:
            tokens = self._tokens()
            total = int(tokens.Count)
            for i in range(total):
                token = tokens.Item(i)
                description = str(token.GetDescription())
                voices.append({"id": description, "name": description, "source": "sapi"})
        except Exception:
            return []
        return voices

    def _pick_voice(self, name: str):
        tokens = self._tokens()
        total = int(tokens.Count)
        candidates = []
        for i in range(total):
            token = tokens.Item(i)
            description = str(token.GetDescription())
            candidates.append((description.lower(), token))
        if name:
            lowered = name.lower()
            for description, token in candidates:
                if description == lowered or lowered in description:
                    return token
        # 默认优先中文音色
        for description, token in candidates:
            if any(hint in description for hint in _CJK_HINTS):
                return token
        return None

    def speak(self, text: str, rate: int, volume: int, voice: str, purge: bool = False) -> None:
        target = self._pick_voice(voice)
        if target is not None:
            self._voice.Voice = target
        self._voice.Rate = max(-10, min(10, int(rate)))
        self._voice.Volume = max(0, min(100, int(volume)))
        flags = 2 if purge else 0  # SVSFPurgeBeforeSpeak = 2
        self._voice.Speak(text, flags)

    def stop(self) -> None:
        try:
            self._voice.Speak("", 3)  # 异步 + 清空队列
        except Exception:
            pass


def _ps_script(body: str) -> list[str]:
    prefix = "$OutputEncoding=[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
    return [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", prefix + body]


class PowerShellBackend(BaseBackend):
    """兜底方案：每次调用拉起一个 PowerShell 进程调用 System.Speech。"""

    name = "powershell"

    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None

    def list_voices(self) -> list[dict]:
        script = (
            "Add-Type -AssemblyName System.Speech;"
            "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
            "$s.GetInstalledVoices()|ForEach-Object{$_.VoiceInfo.Name}"
        )
        try:
            out = subprocess.run(
                _ps_script(script),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=25,
                creationflags=_no_window(),
            )
            names = [line.strip() for line in out.stdout.splitlines() if line.strip()]
        except Exception:
            return []
        return [{"id": n, "name": n, "source": "powershell"} for n in names]

    def speak(self, text: str, rate: int, volume: int, voice: str, purge: bool = False) -> None:
        if purge:
            self.stop()
        safe_text = text.replace("'", "''")
        lines = [
            "Add-Type -AssemblyName System.Speech;",
            "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;",
        ]
        if voice:
            safe_voice = voice.split(" - ")[0].replace("'", "''")
            lines.append(
                f"try{{$s.SelectVoice('{safe_voice}')}}catch{{}};"
            )
        lines.append(f"$s.Rate={max(-10, min(10, int(rate)))};")
        lines.append(f"$s.Volume={max(0, min(100, int(volume)))};")
        lines.append(f"$s.Speak('{safe_text}');")
        self._proc = subprocess.Popen(
            _ps_script("".join(lines)),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=_no_window(),
        )
        self._proc.wait()

    def stop(self) -> None:
        proc = self._proc
        if proc and proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass
        self._proc = None


def _no_window() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


class TtsEngine:
    """带队列的后台朗读引擎，所有合成都在独立线程里完成，不阻塞 HTTP 服务。"""

    def __init__(self, config, hub=None) -> None:
        self.config = config
        self.hub = hub
        self._queue: queue.Queue = queue.Queue()
        self._backend: BaseBackend | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._voice_cache: list[dict] = []
        self._last_error = ""

    # ---------------- 对外接口 ----------------
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._worker, name="tts-worker", daemon=True)
        self._thread.start()

    def voices(self, refresh: bool = False) -> list[dict]:
        with self._lock:
            if self._voice_cache and not refresh:
                return list(self._voice_cache)
        voices = self._probe_voices()
        with self._lock:
            self._voice_cache = voices
        return list(voices)

    def speak(self, text: str, priority: bool = False) -> None:
        text = (text or "").strip()
        if not text:
            return
        self.start()
        self._queue.put(("speak", text, priority))

    def test(self, text: str = "你好，我是开源直播助手，语音功能正常。") -> None:
        self.speak(text or "你好，我是开源直播助手。", priority=True)

    def stop(self) -> None:
        self._queue.put(("stop", "", False))

    def status(self) -> dict:
        backend = self._backend
        return {
            "backend": backend.name if backend else "未初始化",
            "error": self._last_error,
            "queue": self._queue.qsize(),
        }

    # ---------------- 内部实现 ----------------
    def _probe_voices(self) -> list[dict]:
        """在调用线程里临时初始化 COM，只为了拿音色列表。"""
        want = (self.config.get("tts.engine") or "auto").lower()
        if want in ("auto", "sapi"):
            voices = _with_com(lambda: SapiBackend().list_voices())
            if voices:
                return voices
        if want in ("auto", "powershell"):
            voices = PowerShellBackend().list_voices()
            if voices:
                return voices
        return []

    def _create_backend(self) -> BaseBackend:
        want = (self.config.get("tts.engine") or "auto").lower()
        if want in ("auto", "sapi"):
            try:
                return SapiBackend()
            except Exception as exc:  # COM 不可用（极少数精简系统）
                self._last_error = f"SAPI 不可用：{exc}"
        try:
            return PowerShellBackend()
        except Exception as exc:
            self._last_error = f"PowerShell 语音不可用：{exc}"
            return PowerShellBackend()

    def _worker(self) -> None:
        try:
            import comtypes  # noqa: F401

            comtypes.CoInitialize()
        except Exception:
            pass
        self._backend = self._create_backend()
        if self.hub:
            self.hub.publish("sys", f"语音引擎就绪：{self._backend.name}")
        while True:
            try:
                action, text, priority = self._queue.get()
            except Exception:
                continue
            if action == "stop":
                try:
                    self._backend.stop()
                except Exception:
                    pass
                continue
            if action != "speak":
                continue
            tts = self.config.section("tts")
            cleaned = clean_for_speech(text)
            if not cleaned:
                continue
            try:
                self._backend.speak(
                    cleaned,
                    rate=int(tts.get("rate", 0)),
                    volume=int(tts.get("volume", 100)),
                    voice=str(tts.get("voice", "")),
                    purge=priority,
                )
            except Exception as exc:
                self._last_error = str(exc)
                if self.hub:
                    self.hub.publish("error", f"语音合成失败：{exc}")


def _with_com(func):
    try:
        import comtypes

        comtypes.CoInitialize()
        try:
            return func()
        finally:
            try:
                comtypes.CoUninitialize()
            except Exception:
                pass
    except Exception:
        return []


_EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF\uFE0F\u200d]"
)
_BRACKETS = re.compile(r"\[[^\[\]]{1,12}\]")


def clean_for_speech(text: str) -> str:
    """清掉表情、B 站表情代码、多余空白，避免语音引擎读出奇怪字符。"""
    text = _BRACKETS.sub("", text or "")
    text = _EMOJI.sub("", text)
    text = re.sub(r"https?://\S+", "链接", text)
    text = re.sub(r"[~〜]+", "，", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:300]