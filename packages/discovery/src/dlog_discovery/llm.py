"""OpenAI-compatible chat client used by the discovery and rho workers."""
from __future__ import annotations

import os
import re

import httpx


class ChatModel:
    def __init__(self, base_url: str | None = None, model: str | None = None, api_key: str | None = None,
                 timeout: float = 300):
        self.base_url = (base_url or os.getenv("OPENAI_BASE_URL", "http://127.0.0.1:8000/v1")).rstrip("/")
        self.model = model or os.getenv("DLOG_MODEL", "qwen3.8-flash-next")
        key = api_key if api_key is not None else os.getenv("OPENAI_API_KEY", "")
        # Reasoning models can spend the whole budget thinking and return empty content; thinking is
        # off by default (set DLOG_LLM_THINKING=1 to enable it with a larger budget).
        self.thinking = os.getenv("DLOG_LLM_THINKING", "0") == "1"
        self.client = httpx.Client(timeout=timeout, headers={"Authorization": f"Bearer {key}"} if key else {})

    def close(self) -> None:
        self.client.close()

    def chat(self, system: str, user: str, temperature: float = 0.7, max_tokens: int = 4096) -> str:
        body = {"model": self.model, "temperature": temperature,
                "max_tokens": max_tokens * (4 if self.thinking else 1),
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if not self.thinking:
            body["chat_template_kwargs"] = {"enable_thinking": False}
        response = self.client.post(self.base_url + "/chat/completions", json=body)
        response.raise_for_status()
        content = response.json()["choices"][0]["message"].get("content") or ""
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        return re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip()
