"""大模型调用：统一使用 OpenAI 兼容协议，通义千问 / OpenAI / 本地模型都能直接接。

- 通义千问：DashScope 提供 OpenAI 兼容模式，base_url 用 compatible-mode/v1
- OpenAI：https://api.openai.com/v1
- 本地模型：Ollama / LM Studio / vLLM 等，base_url 一般形如 http://127.0.0.1:11434/v1
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request


class LLMError(RuntimeError):
    pass


PROVIDERS = [
    {
        "id": "qwen",
        "label": "通义千问（DashScope 兼容模式）",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "models": ["qwen-plus", "qwen-turbo", "qwen-max", "qwen2.5-7b-instruct"],
        "need_key": True,
        "hint": "在阿里云百炼控制台创建 API Key，形如 sk-xxx",
    },
    {
        "id": "openai",
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "models": ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini"],
        "need_key": True,
        "hint": "需要可访问 api.openai.com 的网络环境",
    },
    {
        "id": "ollama",
        "label": "本地模型（Ollama / LM Studio）",
        "base_url": "http://127.0.0.1:11434/v1",
        "models": ["qwen2.5:7b", "qwen2.5:3b", "llama3.1:8b", "deepseek-r1:7b"],
        "need_key": False,
        "hint": "本地模型不校验 Key，随便填一个或留空即可",
    },
    {
        "id": "custom",
        "label": "自定义（任意 OpenAI 兼容接口）",
        "base_url": "",
        "models": [],
        "need_key": True,
        "hint": "填入完整的兼容接口地址，例如 https://your-host/v1",
    },
]


def chat(messages: list[dict], cfg: dict, timeout: int | None = None) -> str:
    base_url = (cfg.get("base_url") or "").strip().rstrip("/")
    if not base_url:
        raise LLMError("还没有填写接口地址（Base URL）")
    model = (cfg.get("model") or "").strip()
    if not model:
        raise LLMError("还没有填写模型名称")

    payload = {
        "model": model,
        "messages": messages,
        "temperature": float(cfg.get("temperature", 0.7)),
        "max_tokens": int(cfg.get("max_tokens", 120)),
        "stream": False,
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    api_key = (cfg.get("api_key") or "").strip()
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    request = urllib.request.Request(f"{base_url}/chat/completions", data=body, headers=headers, method="POST")
    timeout = timeout or int(cfg.get("timeout", 20))
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:400]
        raise LLMError(f"接口返回 {exc.code}：{_extract_error(detail) or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise LLMError(f"连不上接口：{exc.reason}") from exc
    except TimeoutError as exc:
        raise LLMError("接口超时，请检查网络或把超时时间调大") from exc

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise LLMError(f"返回内容不是合法 JSON：{raw[:200]}") from exc

    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError(f"返回结构异常：{raw[:200]}") from exc
    if isinstance(content, list):  # 部分厂商返回分段内容
        content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
    text = (content or "").strip()
    if not text:
        raise LLMError("模型返回了空内容")
    return text


def test_connection(cfg: dict) -> dict:
    reply = chat(
        [
            {"role": "system", "content": "你是一个简洁的助手，只输出一句话。"},
            {"role": "user", "content": "请回复：连接成功"},
        ],
        cfg,
        timeout=min(int(cfg.get("timeout", 20)), 30),
    )
    return {"ok": True, "reply": reply}


def _extract_error(detail: str) -> str:
    try:
        data = json.loads(detail)
    except Exception:
        return ""
    error = data.get("error")
    if isinstance(error, dict):
        return str(error.get("message") or error.get("code") or "")
    if isinstance(error, str):
        return error
    return str(data.get("message") or "")