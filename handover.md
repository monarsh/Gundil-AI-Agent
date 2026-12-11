# Handover

## Current state
- Version: 0.6.1-rc.2 (see `VERSION`). Branch: `main`. Repository is public.
- The agent works. Unit tests pass with mocked providers.
- CI runs a real chat with Ollama `qwen3:0.6b` on a GitHub-hosted runner (CPU).
- User's MiniMax account returned HTTP 402 (no balance). User wants a free model.
  v0.4.0 adds providers `ollama` (free, local GPU, default) and `openrouter` (free models).
  MiniMax has no free model, on its API or on OpenRouter (checked 2026-12-08).
- Not tested yet: a real MiniMax API key, and the real Quadro P620 host.
- User saw HTTP 404 "MiniMax-M2 is no longer available" on the host. This repo never set M2,
  so the host config or an older copy named it. v0.3.0 migrates retired models to `MiniMax-M4`.
  The error text "MiniMax request failed: HTTP 404" does not match this code ("MiniMax HTTP 404").
  If it comes back, check `/health` version and `/etc/gundil/gundil.env` on the host.

## User host (debian13trixie-aiagent-ip7)
- Debian 13, Quadro P620, driver 580.173.02, Ollama client 0.40.21.
- `lspci` shows the GPU without a name (likely a VM with GPU passthrough). Fixed in v0.5.1.
- Ollama binary existed, but its service did not answer. v0.5.1 creates or starts the service.
  If it still fails, ask the user for the installer diagnostics output.
- User then got "model qwen3.5:2b-q4_K_ is not pulled": a typo, missing the final "M".
  v0.5.2 suggests the closest pulled model name in that error.
- User then got "llama-server binary not found": Ollama binary was copied without `/usr/local/lib/ollama`.
  v0.5.3 installer detects this with an embed test and reinstalls Ollama (official script).
  CI reproduced the same error and the repair worked.

## CPU / GPU mode (`--cpu`, `--gpu`)
- CPU mode writes `/etc/systemd/system/ollama.service.d/gundil-cpu.conf` with `CUDA_VISIBLE_DEVICES=-1`.
- GPU mode removes it. No flag = keep the current mode. Config `GUNDIL_DEVICE` records it for `/health`.
- `--cpu` with `--with-nvidia-driver` is refused.

## Providers (`GUNDIL_LLM_PROVIDER`)
- `ollama`: native `/api/chat`, `think: false`, `OLLAMA_CHAT_MODEL` (default `qwen3:1.7b`), `OLLAMA_NUM_CTX` 4096.
  If the model rejects `think`, the client retries without it.
- `openrouter`: OpenAI-compatible, `OPENROUTER_API_KEY`, `OPENROUTER_MODEL` (default `nvidia/nemotron-3-ultra-550b-a55b:free`,
  NVIDIA Nemotron 3 Ultra, user's choice). Sends `reasoning: {effort, exclude}`; `OPENROUTER_REASONING_EFFORT` default `low`.
  Not tested with a real OpenRouter key yet.
- `minimax`: paid. `MINIMAX_API_KEY`, `MINIMAX_MODEL` (default `MiniMax-M4`).
- Code default is `minimax` (old configs have no provider key). Installer default for new installs is `ollama`.

## Target system
- Headless Debian 12/13, NVIDIA Quadro P620 (2 GB VRAM, Pascal, compute 6.1).
- MiniMax models are too big for 2 GB. Only small local models fit (qwen3:1.7b ~1.4 GB).
- The GPU runs Ollama `nomic-embed-text` for memory embeddings, and the local chat model.
- qwen3:1.7b + nomic + 4096 context may not fit fully in 2 GB. Ollama then puts some layers on the CPU.

## Code map
- `gundil/config.py`: settings from environment variables (`/etc/gundil/gundil.env`).
- `gundil/llm.py`: `LLMClient` for ollama, openrouter and minimax. `RETIRED_MODEL_RE` + 404 fallback to `DEFAULT_MODEL`.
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
2. Follow Semantic Versioning.
3. Every fix or change: publish a pre-release version `X.Y.Z-rc.N` in `VERSION`.
4. Every pre-release: create and push git tag `vX.Y.Z-rc.N`. Add notes to `update.md`.
5. Production release `X.Y.Z`: only when the user asks. It concludes the pre-releases before it.
   Write all concluded changes into `releases.md` with the version.
6. After every fix or change: update this file (`handover.md`).
7. After every fix or change: commit and push to `main`.
8. CI: GitHub-hosted runner if the repository is public (it is). Self-hosted runner if private.

## Release procedure
- This session cannot push tags. The proxy refuses `git push` of tags and tag creation via the API.
- So CI (`release` job in `.github/workflows/ci.yml`) creates the tag and the GitHub Release.
1. Set `VERSION` (for example `0.6.2-rc.1`). Next rc of the same version: `-rc.2`.
2. Add the entry to `update.md` (heading `## vX.Y.Z-rc.N — date`). Update this file.
3. Commit with message `vX.Y.Z-rc.N: <summary>`. Push `main`.
4. CI runs tests. If they pass, it creates tag `vX.Y.Z-rc.N` and a GitHub pre-release.
   If the tag exists, CI publishes nothing. So bump `VERSION` for every change.
5. Production: set `VERSION` to `X.Y.Z`, write `releases.md` (heading `## vX.Y.Z — date`),
   commit, push. CI tags `vX.Y.Z` and publishes it as the latest release.

## Next steps
- User: run `sudo ./scripts/install.sh --provider ollama` on the P620 host and test.
- Possible: token streaming to the web UI, tool use (web search, shell), memory size limits.
