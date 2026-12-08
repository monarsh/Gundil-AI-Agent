"""Agent: joins chat history, shared memory and the MiniMax model."""

from __future__ import annotations

import json
import logging
import re
import threading

from .config import Settings
from .embed import Embedder
from .llm import MiniMaxClient
from .memory import MemoryStore

log = logging.getLogger(__name__)

FACT_PROMPT = (
    "Extract durable facts worth remembering for future conversations from this exchange: "
    "user preferences, personal details the user shared, decisions, project details, tasks. "
    "Ignore small talk and generic knowledge. Return ONLY a JSON array of short strings. "
    "Return [] if there is nothing to remember."
)


class Agent:
    def __init__(self, settings: Settings, store: MemoryStore, llm: MiniMaxClient,
                 embedder: Embedder):
        self.s = settings
        self.store = store
        self.llm = llm
        self.embedder = embedder

    # ---- memory helpers ----
    def recall(self, query: str, exclude_session: str | None = None) -> list[dict]:
        emb = self.embedder.embed(query)
        hits = self.store.search(query, emb, k=self.s.memory_top_k + 4)
        # Exchanges from the current session are already in the chat history.
        hits = [h for h in hits if not (h["kind"] == "exchange" and h["session_id"] == exclude_session)]
        return hits[: self.s.memory_top_k]

    def remember(self, content: str, kind: str = "fact", session_id: str | None = None,
                 source: str | None = None) -> int | None:
        content = content.strip()
        if not content:
            return None
        emb = self.embedder.embed(content)
        if kind == "fact" and self.store.is_duplicate(emb, content):
            return None
        return self.store.add_memory(kind, content, emb, session_id, source)

    def _system_message(self, memories: list[dict]) -> dict:
        text = self.s.system_prompt
        if memories:
            lines = "\n".join(f"- [{m['kind']}] {m['content']}" for m in memories)
            text += (
                "\n\nShared memory from earlier conversations (web chat and API). "
                "Use it only if relevant:\n" + lines
            )
        return {"role": "system", "content": text}

    # ---- chat ----
    def chat(self, message: str, session_id: str | None = None, source: str = "web",
             history: list[dict] | None = None, extra_system: str = "") -> tuple[str, str]:
        """Answer one user message. Return (session_id, reply).

        history: optional client-side history (OpenAI-style clients). If None,
        the stored history of the session is used.
        """
        sid = self.store.ensure_session(session_id, source)
        self.store.set_title_if_empty(sid, message.strip().splitlines()[0] if message.strip() else "")
        if history is None:
            history = [
                {"role": m["role"], "content": m["content"]}
                for m in self.store.get_messages(sid, self.s.history_limit)
            ]
        memories = self.recall(message, exclude_session=sid)
        system = self._system_message(memories)
        if extra_system:
            system["content"] += "\n\nClient instructions:\n" + extra_system
        msgs = [system, *history, {"role": "user", "content": message}]
        reply = self.llm.chat(msgs)

        self.store.add_message(sid, "user", message)
        self.store.add_message(sid, "assistant", reply)
        self.remember(f"User: {message}\nAssistant: {reply}"[:4000], "exchange", sid, source)
        if self.s.extract_facts:
            threading.Thread(
                target=self._extract_facts, args=(message, reply, sid, source), daemon=True
            ).start()
        return sid, reply

    def _extract_facts(self, message: str, reply: str, sid: str, source: str) -> None:
        try:
            out = self.llm.chat(
                [
                    {"role": "system", "content": FACT_PROMPT},
                    {"role": "user", "content": f"User: {message}\n\nAssistant: {reply}"[:6000]},
                ],
                reasoning_effort="low",
                max_tokens=1024,
            )
            for fact in parse_fact_list(out):
                self.remember(fact, "fact", sid, source)
        except Exception as e:  # noqa: BLE001 - never break chat because of memory extraction
            log.warning("Fact extraction failed: %s", e)


def parse_fact_list(text: str) -> list[str]:
    m = re.search(r"\[.*\]", text or "", re.DOTALL)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return []
    return [str(x).strip() for x in data if isinstance(x, (str, int, float)) and str(x).strip()][:10]
