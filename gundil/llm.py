"""MiniMax chat client (OpenAI-compatible API)."""

from __future__ import annotations

import re

import httpx

from .config import Settings

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


class LLMError(RuntimeError):
    pass


def strip_think(text: str) -> str:
    """Remove <think> blocks. Fallback if reasoning is not split by the API."""
    text = _THINK_RE.sub("", text or "")
    if "</think>" in text:  # unclosed opening tag at start
        text = text.split("</think>", 1)[1]
    return text.strip()


class MiniMaxClient:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None):
        self.s = settings
        self._http = httpx.Client(timeout=httpx.Timeout(300.0, connect=15.0), transport=transport)

    def chat(self, messages: list[dict], reasoning_effort: str | None = None,
             max_tokens: int | None = None) -> str:
        if not self.s.minimax_api_key:
            raise LLMError("MINIMAX_API_KEY is not set. Edit /etc/gundil/gundil.env.")
        body: dict = {
            "model": self.s.minimax_model,
            "messages": messages,
            "max_tokens": max_tokens or self.s.max_tokens,
            "reasoning_split": True,
        }
        effort = self.s.reasoning_effort if reasoning_effort is None else reasoning_effort
        if effort:
            body["reasoning_effort"] = effort
        try:
            r = self._http.post(
                f"{self.s.minimax_base_url}/chat/completions",
                json=body,
                headers={"Authorization": f"Bearer {self.s.minimax_api_key}"},
            )
        except httpx.HTTPError as e:
            raise LLMError(f"MiniMax request failed: {e}") from e
        if r.status_code != 200:
            raise LLMError(f"MiniMax HTTP {r.status_code}: {r.text[:500]}")
        data = r.json()
        base = data.get("base_resp") or {}
        if base.get("status_code"):
            raise LLMError(f"MiniMax error {base.get('status_code')}: {base.get('status_msg')}")
        try:
            content = data["choices"][0]["message"].get("content") or ""
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError(f"Unexpected MiniMax response: {str(data)[:500]}") from e
        return strip_think(content)
