# Gundil AI Agent

An AI agent for a headless Debian server with an NVIDIA Quadro P620.
It gives you a web chat and an HTTP API. Both use one shared memory.

## Architecture

| Part | Where it runs | What it does |
|------|---------------|--------------|
| Chat model (choose one) | See "Providers" | Writes the answers |
| `nomic-embed-text` in Ollama | Local NVIDIA GPU (~0.5 GB VRAM) | Makes embeddings for memory search |
| Gundil server (FastAPI) | Local, systemd service `gundil` | Web chat, REST API, OpenAI-compatible API |
| SQLite (`/var/lib/gundil/gundil.db`) | Local disk | Sessions, messages, shared memory |

### Providers

| Provider | Cost | Key | Quality | Where it runs |
|----------|------|-----|---------|---------------|
| `ollama` (default) | Free | None | Basic (small model) | Local GPU. Default `qwen3:1.7b` |
| `openrouter` | Free models | Free key from openrouter.ai | Good, agentic, with rate limits | Cloud. Default NVIDIA Nemotron 3 Ultra |
| `minimax` | Paid | MiniMax key with balance | Best | MiniMax cloud. `MiniMax-M4` |

MiniMax has no free model. The Quadro P620 has 2 GB of VRAM, so only small local models fit.
Other local models: `gemma3:1b` (faster), `qwen3:0.6b` (fastest).

### Shared memory

- Each chat turn is saved as an "exchange" memory with an embedding.
- After each turn, the model extracts durable "facts" (preferences, details, decisions).
- Before each answer, the agent finds the most relevant memories from **all** sessions,
  web and API, and adds them to the system prompt.
- If Ollama is down, search falls back to SQLite full-text (keyword) search.

## Install

Requirements: Debian 12 or 13, root access.

```bash
git clone https://github.com/monarsh/Gundil-AI-Agent.git
```

```bash
cd Gundil-AI-Agent
```

```bash
sudo ./scripts/install.sh --provider ollama
```

Other providers: `--provider openrouter --openrouter-key KEY` (model `nvidia/nemotron-3-ultra-550b-a55b:free`), or `--provider minimax --minimax-key KEY`.
Change the local model with `--ollama-model gemma3:1b`.

No GPU? Install in CPU mode. Models then run on the CPU (slower, no NVIDIA driver needed):

```bash
sudo ./scripts/install.sh --provider ollama --cpu
```

Run `sudo ./scripts/install.sh --gpu` to go back to the GPU.

If the NVIDIA driver is missing, add `contrib non-free non-free-firmware` to your APT sources, then:

```bash
sudo ./scripts/install.sh --with-nvidia-driver
```

Reboot, then run the installer again. Other options: `--cpu`, `--gpu`, `--model NAME` (MiniMax), `--port N`, `--bind ADDR`, `--no-ollama`.
Run the installer again to upgrade. It keeps the config and the data.

## Use

- Web chat: `http://SERVER_IP:8080/`. Enter the token from `/etc/gundil/gundil.env` (`GUNDIL_API_TOKEN`).
- Simple API:

```bash
curl -s http://SERVER_IP:8080/api/chat -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{"message":"Hello","session_id":"my-session"}'
```

- OpenAI-compatible API: base URL `http://SERVER_IP:8080/v1`, model `gundil`, API key = token.
  Set the header `X-Session-Id` (or the `user` field) to keep separate sessions.

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/health` | GET | Status, model, GPU, embeddings (no auth) |
| `/api/chat` | POST | `{message, session_id?}` → `{session_id, reply}` |
| `/api/sessions` | GET | List sessions (web and API) |
| `/api/sessions/{id}/messages` | GET | Messages of a session |
| `/api/sessions/{id}` | DELETE | Delete a session |
| `/api/memories` | GET | List memories (`?kind=fact`) or search (`?q=...`) |
| `/api/memories` | POST | Add a fact `{content}` |
| `/api/memories/{id}` | DELETE | Delete a memory |
| `/v1/models`, `/v1/chat/completions` | GET, POST | OpenAI-compatible API (`stream` supported) |

## Configure

Edit `/etc/gundil/gundil.env`, then run `sudo systemctl restart gundil`.
Main settings: `GUNDIL_LLM_PROVIDER`, `OLLAMA_CHAT_MODEL`, `OPENROUTER_API_KEY`, `OPENROUTER_MODEL`, `OPENROUTER_REASONING_EFFORT`,
`MINIMAX_API_KEY`, `MINIMAX_MODEL`, `GUNDIL_API_TOKEN`, `GUNDIL_PORT`.

Logs: `journalctl -u gundil -f`

## Uninstall

```bash
sudo /opt/gundil/uninstall.sh
```

Options: `--purge` deletes the config and the memory database. `--remove-ollama` removes Ollama. `-y` skips the prompt.

## Develop

```bash
pip install -r requirements-dev.txt && ruff check . && pytest -q
```
