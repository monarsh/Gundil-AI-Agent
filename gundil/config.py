"""Configuration from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


OPENROUTER_DEFAULT_MODEL = "nvidia/nemotron-3-ultra-550b-a55b:free"  # NVIDIA Nemotron 3 Ultra, free, agentic


@dataclass
class Settings:
    # minimax (paid) | ollama (free, local GPU) | openrouter (free models, needs free key)
    llm_provider: str = field(default_factory=lambda: _env("GUNDIL_LLM_PROVIDER", "minimax").lower())
    openrouter_api_key: str = field(default_factory=lambda: _env("OPENROUTER_API_KEY"))
    openrouter_base_url: str = field(
        default_factory=lambda: _env("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
    )
    openrouter_model: str = field(
        default_factory=lambda: _env("OPENROUTER_MODEL", OPENROUTER_DEFAULT_MODEL) or OPENROUTER_DEFAULT_MODEL
    )
    # Reasoning effort for OpenRouter reasoning models: low | medium | high. Empty = model default.
    openrouter_reasoning_effort: str = field(
        default_factory=lambda: _env("OPENROUTER_REASONING_EFFORT", "low")
    )
    ollama_chat_model: str = field(
        default_factory=lambda: _env("OLLAMA_CHAT_MODEL", "qwen3:1.7b") or "qwen3:1.7b"
    )
    device: str = field(default_factory=lambda: _env("GUNDIL_DEVICE", "gpu").lower())
    ollama_num_ctx: int = field(default_factory=lambda: int(_env("OLLAMA_NUM_CTX", "4096")))
    minimax_api_key: str = field(default_factory=lambda: _env("MINIMAX_API_KEY"))
    minimax_base_url: str = field(
        default_factory=lambda: _env("MINIMAX_BASE_URL", "https://api.minimax.io/v1").rstrip("/")
    )
    minimax_model: str = field(default_factory=lambda: _env("MINIMAX_MODEL", "MiniMax-M4") or "MiniMax-M4")
    # low | medium | high | max. Empty = model default. MiniMax-M3 ignores it.
    reasoning_effort: str = field(default_factory=lambda: _env("MINIMAX_REASONING_EFFORT", "medium"))
    max_tokens: int = field(
        default_factory=lambda: int(_env("GUNDIL_MAX_TOKENS", _env("MINIMAX_MAX_TOKENS", "2048")))
    )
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
