"""Text embeddings through a local Ollama server (runs on the NVIDIA GPU)."""

from __future__ import annotations

import logging

import httpx

from .config import Settings

log = logging.getLogger(__name__)


class Embedder:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None):
        self.s = settings
        self._http = httpx.Client(timeout=60.0, transport=transport)
        self.available = False  # set by the first embed() call

    def embed(self, text: str) -> list[float] | None:
        """Return an embedding, or None if Ollama is not reachable."""
        if not self.s.ollama_url:
            return None
        try:
            r = self._http.post(
                f"{self.s.ollama_url}/api/embed",
                json={"model": self.s.embed_model, "input": text[:8000]},
            )
            r.raise_for_status()
            vec = r.json()["embeddings"][0]
            self.available = True
            return vec
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
            if self.available or not getattr(self, '_warned', False):
                self._warned = True
                log.warning("Embeddings unavailable, fall back to keyword search: %s", e)
            self.available = False
            return None
