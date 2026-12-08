# Handover

## Current state
- Version: 0.3.0 (see `VERSION`). Branch: `main`.
- Git tags: the remote rejects tag push. Put `vX.Y.Z` at the start of each commit message.
- The agent works. Unit tests pass with a mocked MiniMax and Ollama.
- Not tested yet: a real MiniMax API key, and the real Quadro P620 host.
- User saw HTTP 404 "MiniMax-M2 is no longer available" on the host. This repo never set M2,
  so the host config or an older copy named it. v0.3.0 migrates retired models to `MiniMax-M4`.
  The error text "MiniMax request failed: HTTP 404" does not match this code ("MiniMax HTTP 404").
  If it comes back, check `/health` version and `/etc/gundil/gundil.env` on the host.

## Target system
- Headless Debian 12/13, NVIDIA Quadro P620 (2 GB VRAM, Pascal, compute 6.1).
- MiniMax models are too big for 2 GB. The model runs on the MiniMax cloud API.
- The GPU runs Ollama `nomic-embed-text` for memory embeddings.

## Code map
- `gundil/config.py`: settings from environment variables (`/etc/gundil/gundil.env`).
- `gundil/llm.py`: MiniMax client. `RETIRED_MODEL_RE` + 404 fallback to `DEFAULT_MODEL`.
  OpenAI-compatible `POST {base}/chat/completions`.
  Sends `reasoning_split: true`. Strips `<think>` blocks as a fallback.
- `gundil/embed.py`: Ollama `/api/embed` client. Sets `available=False` when down.
- `gundil/memory.py`: SQLite store. Tables: `sessions`, `messages`, `memories` (+ FTS5).
  Vector search with numpy cosine. Keyword fallback with FTS5.
- `gundil/agent.py`: builds the prompt (system + recalled memories + history), calls the model,
  saves the exchange, extracts facts in a background thread.
- `gundil/server.py`: FastAPI app. Web UI, `/api/*`, `/v1/*`, `/health`. Bearer token auth.
- `gundil/static/index.html`: web chat (no build step).
- `scripts/install.sh`, `scripts/uninstall.sh`: Debian install to `/opt/gundil`, systemd unit `gundil`.
- `.github/workflows/ci.yml`: GitHub-hosted runner. Lint, shellcheck, pytest, install/uninstall e2e.

## MiniMax API facts (from platform.minimax.io docs, 2026-12-08)
- Base URL: `https://api.minimax.io/v1`. Auth: `Authorization: Bearer <key>`.
- Models: `MiniMax-M4` (default), `MiniMax-M3.1-Flash`, `MiniMax-M3` (legacy).
- `reasoning_effort`: low|medium|high|max. Temperature and top_p are fixed by the API.
- Thinking returns in `reasoning_content`. `content` holds only the answer.
- China base URL: not checked.

## Working rules (from user — apply every session)
1. Reply in English. Use Simplified Technical English:
   - Answer first. Then reason. Then steps.
   - Fit one screen. Maximum 15 lines.
   - One idea per sentence. Maximum 20 words.
   - Use active voice. Write steps as commands.
   - One word for one meaning. No synonyms.
   - No preamble, proverbs or empty sentences.
   - Do not repeat the user's question.
2. Every fix or change: bump version with SemVer. Start commit message with `vX.Y.Z`.
3. Every version: add release notes to `update.md`.
4. Every version: update this file (`handover.md`).
5. Every fix or change: commit and push to `main`.
6. Use GitHub-hosted runners (GitHub Actions) if CI is needed.

## Next steps
- User: install on the P620 host and test with a real MiniMax key.
- Possible: token streaming to the web UI, tool use (web search, shell), memory size limits.
