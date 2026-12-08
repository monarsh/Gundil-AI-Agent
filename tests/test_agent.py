import hashlib
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from gundil.agent import Agent, parse_fact_list
from gundil.config import Settings
from gundil.embed import Embedder
from gundil.llm import LLMClient, LLMError, MiniMaxClient, strip_think
from gundil.memory import MemoryStore
from gundil.server import create_app

TOKEN = "test-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def fake_embedding(text: str, dim: int = 64) -> list[float]:
    vec = [0.0] * dim
    for w in text.lower().split():
        w = "".join(c for c in w if c.isalnum())
        if w:
            vec[int(hashlib.md5(w.encode()).hexdigest(), 16) % dim] += 1.0
    return vec


class FakeBackends:
    """Mock MiniMax and Ollama HTTP APIs."""

    def __init__(self):
        self.requests: list[dict] = []
        self.ollama_up = True

    def minimax(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        assert request.headers["authorization"] == "Bearer mm-key"
        assert body["reasoning_split"] is True
        system = body["messages"][0]["content"]
        if "Extract durable facts" in system:
            found = "green" in body["messages"][1]["content"]
            content = '["User favourite colour is green"]' if found else "[]"
        else:
            content = "<think>hidden</think>Reply to: " + body["messages"][-1]["content"]
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": content}}]})

    def ollama(self, request: httpx.Request) -> httpx.Response:
        if not self.ollama_up:
            raise httpx.ConnectError("down")
        body = json.loads(request.content)
        return httpx.Response(200, json={"embeddings": [fake_embedding(body["input"])]})


@pytest.fixture
def env(tmp_path):
    s = Settings(minimax_api_key="mm-key", api_token=TOKEN, db_path=str(tmp_path / "t.db"),
                 extract_facts=False)
    fb = FakeBackends()
    agent = Agent(s, MemoryStore(s.db_path),
                  MiniMaxClient(s, httpx.MockTransport(fb.minimax)),
                  Embedder(s, httpx.MockTransport(fb.ollama)))
    return s, fb, agent, TestClient(create_app(s, agent))


def test_strip_think():
    assert strip_think("<think>a\nb</think>\nHello") == "Hello"
    assert strip_think("abc</think>Hi") == "Hi"
    assert strip_think("plain") == "plain"


def test_parse_fact_list():
    assert parse_fact_list('Sure: ["a", "b"]') == ["a", "b"]
    assert parse_fact_list("nothing") == []


def test_auth_required(env):
    _, _, _, c = env
    assert c.post("/api/chat", json={"message": "hi"}).status_code == 401
    assert c.get("/health").status_code == 200
    assert c.get("/").status_code == 200


def test_web_chat_keeps_session_history(env):
    _, fb, _, c = env
    r = c.post("/api/chat", json={"message": "hello there"}, headers={**AUTH, "X-Gundil-Client": "web"})
    assert r.status_code == 200
    data = r.json()
    assert data["reply"] == "Reply to: hello there"
    c.post("/api/chat", json={"message": "second", "session_id": data["session_id"]}, headers=AUTH)
    roles = [m["role"] for m in fb.requests[-1]["messages"]]
    assert roles == ["system", "user", "assistant", "user"]
    sessions = c.get("/api/sessions", headers=AUTH).json()
    assert sessions[0]["source"] == "web"


def test_memory_shared_between_web_and_api(env):
    _, fb, _, c = env
    c.post("/api/chat", json={"message": "my server hostname is tarantula"},
           headers={**AUTH, "X-Gundil-Client": "web"})
    r = c.post("/v1/chat/completions", headers=AUTH,
               json={"model": "gundil",
                     "messages": [{"role": "user", "content": "what is my server hostname"}]})
    assert r.status_code == 200
    assert r.json()["choices"][0]["message"]["content"] == "Reply to: what is my server hostname"
    system = fb.requests[-1]["messages"][0]["content"]
    assert "tarantula" in system  # recalled from the web session


def test_keyword_fallback_when_ollama_down(env):
    _, fb, _, c = env
    fb.ollama_up = False
    c.post("/api/chat", json={"message": "project codename is falcon"}, headers=AUTH)
    c.post("/api/chat", json={"message": "remind me the codename falcon"}, headers=AUTH)
    assert "falcon" in fb.requests[-1]["messages"][0]["content"]


def test_openai_stream_and_models(env):
    _, _, _, c = env
    assert c.get("/v1/models", headers=AUTH).json()["data"][0]["id"] == "gundil"
    r = c.post("/v1/chat/completions", headers={**AUTH, "X-Session-Id": "s1"},
               json={"stream": True, "messages": [{"role": "user", "content": "yo"}]})
    assert r.status_code == 200
    assert "Reply to: yo" in r.text and r.text.strip().endswith("data: [DONE]")
    assert r.headers["x-session-id"] == "s1"


def test_manual_memory_crud(env):
    _, _, _, c = env
    r = c.post("/api/memories", headers=AUTH, json={"content": "I like tea"}).json()
    assert r["id"] and not r["duplicate"]
    assert c.post("/api/memories", headers=AUTH, json={"content": "I like tea"}).json()["duplicate"]
    facts = c.get("/api/memories?kind=fact", headers=AUTH).json()
    assert facts[0]["content"] == "I like tea"
    assert c.delete(f"/api/memories/{r['id']}", headers=AUTH).status_code == 200


def test_fact_extraction(env):
    _, _, agent, _ = env
    agent._extract_facts("my favourite colour is green", "Nice", "sid", "web")
    facts = agent.store.list_memories("fact")
    assert facts[0]["content"] == "User favourite colour is green"


def test_llm_error_returns_502(tmp_path):
    s = Settings(minimax_api_key="", api_token=TOKEN, db_path=str(tmp_path / "x.db"))
    c = TestClient(create_app(s))
    r = c.post("/api/chat", json={"message": "hi"}, headers=AUTH)
    assert r.status_code == 502
    assert "MINIMAX_API_KEY" in r.json()["detail"]


def test_retired_model_in_config_is_replaced(tmp_path):
    s = Settings(minimax_api_key="mm-key", minimax_model="MiniMax-M2", db_path=str(tmp_path / "r.db"))
    MiniMaxClient(s)
    assert s.minimax_model == "MiniMax-M4"
    for name in ("MiniMax-M2.7", "MiniMax-M1", "abab6.5s-chat", "MiniMax-Text-01"):
        s.minimax_model = name
        MiniMaxClient(s)
        assert s.minimax_model == "MiniMax-M4"
    s.minimax_model = "MiniMax-M3.1-Flash"
    MiniMaxClient(s)
    assert s.minimax_model == "MiniMax-M3.1-Flash"


def test_model_not_available_falls_back(tmp_path):
    seen = []

    def handler(request):
        model = json.loads(request.content)["model"]
        seen.append(model)
        if model != "MiniMax-M4":
            return httpx.Response(404, json={"type": "error", "error": {
                "type": "not_found_error", "message": f'The model "{model}" is no longer available. (2069)'}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    s = Settings(minimax_api_key="mm-key", minimax_model="MiniMax-M9-Old", db_path=str(tmp_path / "f.db"))
    client = MiniMaxClient(s, httpx.MockTransport(handler))
    assert client.chat([{"role": "user", "content": "hi"}]) == "ok"
    assert seen == ["MiniMax-M9-Old", "MiniMax-M4"]
    assert s.minimax_model == "MiniMax-M4"


def test_ollama_provider(tmp_path):
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append((request.url.path, body))
        if "think" in body and body["model"] == "gemma3:1b":
            return httpx.Response(400, json={"error": '"gemma3:1b" does not support thinking'})
        return httpx.Response(200, json={"message": {"role": "assistant", "content": "<think>x</think>hey"}})

    s = Settings(llm_provider="ollama", db_path=str(tmp_path / "o.db"))
    client = LLMClient(s, httpx.MockTransport(handler))
    assert client.model == "qwen3:1.7b"
    assert client.chat([{"role": "user", "content": "hi"}]) == "hey"
    path, body = seen[-1]
    assert path == "/api/chat" and body["think"] is False and body["options"]["num_ctx"] == 4096
    assert "authorization" not in {k.lower() for k in body}
    s.ollama_chat_model = "gemma3:1b"
    assert client.chat([{"role": "user", "content": "hi"}]) == "hey"
    assert "think" not in seen[-1][1]


def test_openrouter_provider(tmp_path):
    def handler(request):
        assert request.headers["authorization"] == "Bearer or-key"
        assert request.url.path == "/api/v1/chat/completions"
        body = json.loads(request.content)
        assert body["model"] == "nvidia/nemotron-3-ultra-550b-a55b:free" and "reasoning_split" not in body
        assert body["reasoning"] == {"effort": "low", "exclude": True}
        return httpx.Response(200, json={"choices": [{"message": {"content": "free answer"}}]})

    s = Settings(llm_provider="openrouter", openrouter_api_key="or-key", db_path=str(tmp_path / "r.db"))
    client = LLMClient(s, httpx.MockTransport(handler))
    assert client.chat([{"role": "user", "content": "hi"}]) == "free answer"
    s.openrouter_api_key = ""
    with pytest.raises(LLMError, match="OPENROUTER_API_KEY"):
        LLMClient(s).chat([{"role": "user", "content": "hi"}])


def test_minimax_402_gives_clear_error(tmp_path):
    def handler(request):
        return httpx.Response(402, json={"type": "error", "error": {
            "type": "insufficient_balance_error", "message": "insufficient balance (1008)"}})

    s = Settings(minimax_api_key="mm-key", db_path=str(tmp_path / "b.db"))
    with pytest.raises(LLMError, match=r"no balance.*--provider ollama"):
        LLMClient(s, httpx.MockTransport(handler)).chat([{"role": "user", "content": "hi"}])


def test_openrouter_empty_answer_is_error(tmp_path):
    def handler(request):
        choice = {"message": {"content": ""}, "finish_reason": "length"}
        return httpx.Response(200, json={"choices": [choice]})

    s = Settings(llm_provider="openrouter", openrouter_api_key="k", db_path=str(tmp_path / "e.db"))
    with pytest.raises(LLMError, match="empty answer"):
        LLMClient(s, httpx.MockTransport(handler)).chat([{"role": "user", "content": "hi"}])


def test_ollama_missing_model_suggests_name(tmp_path):
    def handler(request):
        if request.url.path == "/api/tags":
            models = [{"name": "qwen3.5:2b-q4_K_M"}, {"name": "nomic-embed-text:latest"}]
            return httpx.Response(200, json={"models": models})
        return httpx.Response(404, json={"error": "model 'qwen3.5:2b-q4_K_' not found"})

    s = Settings(llm_provider="ollama", ollama_chat_model="qwen3.5:2b-q4_K_", db_path=str(tmp_path / "m.db"))
    with pytest.raises(LLMError, match=r"Did you mean qwen3\.5:2b-q4_K_M\?.*Pulled models"):
        LLMClient(s, httpx.MockTransport(handler)).chat([{"role": "user", "content": "hi"}])
