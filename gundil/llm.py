"""Chat model client. Providers: MiniMax (paid), Ollama (free, local GPU), OpenRouter (free models)."""

from __future__ import annotations

import logging
import re

import httpx

from .config import Settings

log = logging.getLogger(__name__)

PROVIDERS = ("minimax", "ollama", "openrouter")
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


class LLMClient:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None):
        self.s = settings
        self.provider = settings.llm_provider
        if self.provider not in PROVIDERS:
            log.warning("Unknown GUNDIL_LLM_PROVIDER %r. Using minimax.", self.provider)
            self.provider = "minimax"
        self._http = httpx.Client(timeout=httpx.Timeout(300.0, connect=15.0), transport=transport)
        if self.provider == "minimax" and RETIRED_MODEL_RE.match(self.s.minimax_model):
            log.warning("Model %s is retired by MiniMax. Using %s. Update MINIMAX_MODEL in the config.",
                        self.s.minimax_model, DEFAULT_MODEL)
            self.s.minimax_model = DEFAULT_MODEL

    @property
    def model(self) -> str:
        return {
            "minimax": self.s.minimax_model,
            "ollama": self.s.ollama_chat_model,
            "openrouter": self.s.openrouter_model,
        }[self.provider]

    def _post(self, url: str, body: dict, key: str = "") -> httpx.Response:
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        try:
            return self._http.post(url, json=body, headers=headers)
        except httpx.HTTPError as e:
            raise LLMError(f"{self.provider} request failed: {e}") from e

    def chat(self, messages: list[dict], reasoning_effort: str | None = None,
             max_tokens: int | None = None) -> str:
        max_tokens = max_tokens or self.s.max_tokens
        if self.provider == "ollama":
            return self._chat_ollama(messages, max_tokens)
        if self.provider == "openrouter":
            return self._chat_openrouter(messages, reasoning_effort, max_tokens)
        return self._chat_minimax(messages, reasoning_effort, max_tokens)

    # ---- MiniMax ----
    def _chat_minimax(self, messages: list[dict], reasoning_effort: str | None, max_tokens: int) -> str:
        if not self.s.minimax_api_key:
            raise LLMError("MINIMAX_API_KEY is not set. Edit /etc/gundil/gundil.env.")
        body: dict = {"model": self.s.minimax_model, "messages": messages,
                      "max_tokens": max_tokens, "reasoning_split": True}
        effort = self.s.reasoning_effort if reasoning_effort is None else reasoning_effort
        if effort:
            body["reasoning_effort"] = effort
        url = f"{self.s.minimax_base_url}/chat/completions"
        r = self._post(url, body, self.s.minimax_api_key)
        if r.status_code == 404 and "no longer available" in r.text and body["model"] != DEFAULT_MODEL:
            log.warning("Model %s is no longer available. Switching to %s. Update MINIMAX_MODEL.",
                        body["model"], DEFAULT_MODEL)
            self.s.minimax_model = body["model"] = DEFAULT_MODEL
            r = self._post(url, body, self.s.minimax_api_key)
        if r.status_code == 402:
            raise LLMError("MiniMax account has no balance (HTTP 402). Top up at platform.minimax.io, "
                           "or switch to a free provider: sudo ./scripts/install.sh --provider ollama")
        return self._openai_content(r, "MiniMax")

    # ---- OpenRouter ----
    def _chat_openrouter(self, messages: list[dict], reasoning_effort: str | None, max_tokens: int) -> str:
        if not self.s.openrouter_api_key:
            raise LLMError("OPENROUTER_API_KEY is not set. Get a free key at openrouter.ai, "
                           "then edit /etc/gundil/gundil.env.")
        body: dict = {"model": self.s.openrouter_model, "messages": messages, "max_tokens": max_tokens}
        effort = self.s.openrouter_reasoning_effort if reasoning_effort is None else reasoning_effort
        if effort:
            # Limit thinking so it does not use all max_tokens. Do not return the thinking text.
            body["reasoning"] = {"effort": effort, "exclude": True}
        r = self._post(f"{self.s.openrouter_base_url}/chat/completions", body, self.s.openrouter_api_key)
        if r.status_code == 429:
            raise LLMError("OpenRouter free-model rate limit reached (HTTP 429). Wait and try again.")
        content = self._openai_content(r, "OpenRouter")
        if not content:
            raise LLMError("OpenRouter returned an empty answer (thinking used all tokens). "
                           "Increase GUNDIL_MAX_TOKENS or set OPENROUTER_REASONING_EFFORT=low.")
        return content

    # ---- Ollama (native API, so thinking can be turned off for speed on a small GPU) ----
    def _chat_ollama(self, messages: list[dict], max_tokens: int) -> str:
        body: dict = {"model": self.s.ollama_chat_model, "messages": messages, "stream": False,
                      "think": False,
                      "options": {"num_ctx": self.s.ollama_num_ctx, "num_predict": max_tokens}}
        url = f"{self.s.ollama_url}/api/chat"
        r = self._post(url, body)
        if r.status_code == 400 and "think" in r.text.lower():
            body.pop("think")  # model has no thinking mode
            r = self._post(url, body)
        if r.status_code == 404:
            raise LLMError(self._ollama_missing_model_message())
        if r.status_code != 200:
            raise LLMError(f"Ollama HTTP {r.status_code}: {r.text[:500]}")
        try:
            content = r.json()["message"].get("content") or ""
        except (KeyError, TypeError, ValueError) as e:
            raise LLMError(f"Unexpected Ollama response: {r.text[:500]}") from e
        return strip_think(content)

    def _ollama_missing_model_message(self) -> str:
        name = self.s.ollama_chat_model
        msg = f"Ollama model {name} is not pulled."
        try:
            pulled = [m["name"] for m in self._http.get(f"{self.s.ollama_url}/api/tags").json()["models"]]
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            pulled = []
        close = [m for m in pulled if m.startswith(name) or name.startswith(m.removesuffix(":latest"))]
        if close:
            msg += f" Did you mean {close[0]}? Set OLLAMA_CHAT_MODEL={close[0]} in /etc/gundil/gundil.env."
        else:
            msg += f" Check the name, then run: ollama pull {name}"
        if pulled:
            msg += " Pulled models: " + ", ".join(pulled)
        return msg

    @staticmethod
    def _openai_content(r: httpx.Response, name: str) -> str:
        if r.status_code != 200:
            raise LLMError(f"{name} HTTP {r.status_code}: {r.text[:500]}")
        data = r.json()
        base = data.get("base_resp") or {}
        if base.get("status_code"):
            raise LLMError(f"{name} error {base.get('status_code')}: {base.get('status_msg')}")
        if data.get("error"):
            raise LLMError(f"{name} error: {str(data['error'])[:500]}")
        try:
            content = data["choices"][0]["message"].get("content") or ""
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError(f"Unexpected {name} response: {str(data)[:500]}") from e
        return strip_think(content)


MiniMaxClient = LLMClient  # backward-compatible name
