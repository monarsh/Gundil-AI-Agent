"""Configuration from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass
class Settings:
    minimax_api_key: str = field(default_factory=lambda: _env("MINIMAX_API_KEY"))
    minimax_base_url: str = field(
        default_factory=lambda: _env("MINIMAX_BASE_URL", "https://api.minimax.io/v1").rstrip("/")
    )
    minimax_model: str = field(default_factory=lambda: _env("MINIMAX_MODEL", "MiniMax-M4") or "MiniMax-M4")
    # low | medium | high | max. Empty = model default. MiniMax-M3 ignores it.
    reasoning_effort: str = field(default_factory=lambda: _env("MINIMAX_REASONING_EFFORT", "medium"))
    max_tokens: int = field(default_factory=lambda: int(_env("MINIMAX_MAX_TOKENS", "2048")))
    api_token: str = field(default_factory=lambda: _env("GUNDIL_API_TOKEN"))
    db_path: str = field(default_factory=lambda: _env("GUNDIL_DB_PATH", "./gundil.db"))
    ollama_url: str = field(
        default_factory=lambda: _env("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    )
    embed_model: str = field(default_factory=lambda: _env("GUNDIL_EMBED_MODEL", "nomic-embed-text"))
    history_limit: int = field(default_factory=lambda: int(_env("GUNDIL_HISTORY_LIMIT", "20")))
    memory_top_k: int = field(default_factory=lambda: int(_env("GUNDIL_MEMORY_TOP_K", "6")))
    extract_facts: bool = field(
        default_factory=lambda: _env("GUNDIL_EXTRACT_FACTS", "true").lower() in ("1", "true", "yes")
    )
    system_prompt: str = field(
        default_factory=lambda: _env(
            "GUNDIL_SYSTEM_PROMPT",
            "You are Gundil, a helpful AI assistant. Use the shared memory when it is relevant. "
            "Answer clearly and concisely.",
        )
    )
