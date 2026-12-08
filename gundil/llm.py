"""MiniMax chat client (OpenAI-compatible API)."""

from __future__ import annotations

import logging
import re

import httpx

from .config import Settings

log = logging.getLogger(__name__)

DEFAULT_MODEL = "MiniMax-M4"
# Models MiniMax has retired. A config that still names one is switched to DEFAULT_MODEL.
RETIRED_MODEL_RE = re.compile(r"^(abab[\w.-]*|MiniMax-(Text-01|M1|M2)([.-][\w.-]*)?)$", re.IGNORECASE)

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
        if RETIRED_MODEL_RE.match(self.s.minimax_model):
            log.warning("Model %s is retired by MiniMax. Using %s. Update MINIMAX_MODEL in the config.",
                        self.s.minimax_model, DEFAULT_MODEL)
            self.s.minimax_model = DEFAULT_MODEL

    def _post(self, body: dict) -> httpx.Response:
        try:
            return self._http.post(
                f"{self.s.minimax_base_url}/chat/completions",
                json=body,
                headers={"Authorization": f"Bearer {self.s.minimax_api_key}"},
            )
        except httpx.HTTPError as e:
            raise LLMError(f"MiniMax request failed: {e}") from e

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
        r = self._post(body)
        if r.status_code == 404 and "no longer available" in r.text and body["model"] != DEFAULT_MODEL:
            log.warning("Model %s is no longer available. Switching to %s. Update MINIMAX_MODEL.",
                        body["model"], DEFAULT_MODEL)
            self.s.minimax_model = body["model"] = DEFAULT_MODEL
            r = self._post(body)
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
