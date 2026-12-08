"""HTTP server: web chat UI, REST API and OpenAI-compatible API."""

from __future__ import annotations

import json
import logging
import secrets
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from . import __version__
from .agent import Agent
from .config import Settings
from .embed import Embedder
from .llm import LLMClient, LLMError
from .memory import MemoryStore

log = logging.getLogger("gundil")
STATIC = Path(__file__).resolve().parent / "static"


class ChatIn(BaseModel):
    message: str
    session_id: str | None = None


class MemoryIn(BaseModel):
    content: str


def gpu_status() -> dict:
    if not shutil.which("nvidia-smi"):
        return {"available": False, "detail": "nvidia-smi not found"}
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu,driver_version",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, check=True,
        ).stdout.strip().splitlines()[0]
        name, used, total, util, driver = [x.strip() for x in out.split(",")]
        return {"available": True, "name": name, "memory_used_mib": int(used),
                "memory_total_mib": int(total), "utilization_pct": int(util), "driver": driver}
    except Exception as e:  # noqa: BLE001
        return {"available": False, "detail": str(e)}


def _text(content) -> str:
    """Flatten OpenAI message content (string or list of parts) to text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(p.get("text", "") for p in content if isinstance(p, dict))
    return ""


def create_app(settings: Settings | None = None, agent: Agent | None = None) -> FastAPI:
    settings = settings or Settings()
    if agent is None:
        store = MemoryStore(settings.db_path)
        agent = Agent(settings, store, LLMClient(settings), Embedder(settings))
    store = agent.store
    if not settings.api_token:
        log.warning("GUNDIL_API_TOKEN is empty: the API has no authentication.")

    app = FastAPI(title="Gundil AI Agent", version=__version__)
    threading.Thread(target=agent.embedder.embed, args=("startup probe",), daemon=True).start()

    def auth(request: Request) -> None:
        if not settings.api_token:
            return
        header = request.headers.get("authorization", "")
        token = header[7:] if header.lower().startswith("bearer ") else request.headers.get("x-api-key", "")
        if not secrets.compare_digest(token.encode(), settings.api_token.encode()):
            raise HTTPException(401, "Invalid or missing API token")

    @app.exception_handler(LLMError)
    def _llm_error(_: Request, exc: LLMError):
        return JSONResponse({"detail": str(exc)}, status_code=502)

    # ---- public ----
    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/health")
    def health():
        return {
            "status": "ok",
            "version": __version__,
            "provider": agent.llm.provider,
            "model": agent.llm.model,
            "key_set": agent.llm.provider == "ollama" or bool(
                settings.minimax_api_key if agent.llm.provider == "minimax" else settings.openrouter_api_key),
            "embeddings": {"model": settings.embed_model, "available": agent.embedder.available},
            "device": settings.device,
            "gpu": gpu_status() if settings.device != "cpu" else {"available": False, "detail": "CPU mode"},
        }

    # ---- REST API (web chat uses this too) ----
    @app.post("/api/chat", dependencies=[Depends(auth)])
    def api_chat(body: ChatIn, request: Request):
        source = "web" if request.headers.get("x-gundil-client") == "web" else "api"
        sid, reply = agent.chat(body.message, body.session_id, source)
        return {"session_id": sid, "reply": reply}

    @app.get("/api/sessions", dependencies=[Depends(auth)])
    def sessions():
        return store.list_sessions()

    @app.get("/api/sessions/{sid}/messages", dependencies=[Depends(auth)])
    def session_messages(sid: str):
        return store.get_messages(sid)

    @app.delete("/api/sessions/{sid}", dependencies=[Depends(auth)])
    def delete_session(sid: str):
        if not store.delete_session(sid):
            raise HTTPException(404, "Session not found")
        return {"deleted": sid}

    @app.get("/api/memories", dependencies=[Depends(auth)])
    def memories(q: str | None = None, kind: str | None = None):
        if q:
            return agent.recall(q)
        return store.list_memories(kind)

    @app.post("/api/memories", dependencies=[Depends(auth)])
    def add_memory(body: MemoryIn):
        mid = agent.remember(body.content, "fact", source="manual")
        return {"id": mid, "duplicate": mid is None}

    @app.delete("/api/memories/{mid}", dependencies=[Depends(auth)])
    def delete_memory(mid: int):
        if not store.delete_memory(mid):
            raise HTTPException(404, "Memory not found")
        return {"deleted": mid}

    # ---- OpenAI-compatible API ----
    @app.get("/v1/models", dependencies=[Depends(auth)])
    def models():
        return {"object": "list", "data": [
            {"id": "gundil", "object": "model", "created": 0, "owned_by": "gundil"}]}

    @app.post("/v1/chat/completions", dependencies=[Depends(auth)])
    async def completions(request: Request):
        body = await request.json()
        msgs = body.get("messages") or []
        if not msgs or msgs[-1].get("role") != "user":
            raise HTTPException(400, "The last message must have role 'user'")
        system = "\n".join(_text(m.get("content")) for m in msgs if m.get("role") == "system")
        history = [{"role": m["role"], "content": _text(m.get("content"))}
                   for m in msgs[:-1] if m.get("role") in ("user", "assistant")]
        sid = request.headers.get("x-session-id") or (
            f"api-{body['user']}" if body.get("user") else "api-default")
        sid, reply = await run_in_threadpool(
            agent.chat, _text(msgs[-1].get("content")), sid, "api", history, system)
        cid, created, model = f"chatcmpl-{uuid.uuid4().hex}", int(time.time()), "gundil"
        if body.get("stream"):
            def gen():
                for delta, finish in (({"role": "assistant", "content": reply}, None), ({}, "stop")):
                    chunk = {"id": cid, "object": "chat.completion.chunk", "created": created,
                             "model": model,
                             "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
                    yield f"data: {json.dumps(chunk)}\n\n"
                yield "data: [DONE]\n\n"
            return StreamingResponse(gen(), media_type="text/event-stream",
                                     headers={"X-Session-Id": sid})
        return JSONResponse({
            "id": cid, "object": "chat.completion", "created": created, "model": model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": reply},
                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        }, headers={"X-Session-Id": sid})

    return app


def main() -> None:
    import argparse

    import uvicorn

    p = argparse.ArgumentParser(description="Gundil AI Agent server")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8080)
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    uvicorn.run(create_app(), host=a.host, port=a.port)


if __name__ == "__main__":
    main()
