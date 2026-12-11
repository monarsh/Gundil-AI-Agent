# Pre-release Notes

Every fix or change is published as a pre-release `vX.Y.Z-rc.N` with a git tag.
Production releases (`vX.Y.Z`) are made only when the user asks. They are listed in `releases.md`.
Versions v0.1.0 to v0.6.0 were made before this rule. They have no tags.

## v0.6.1-rc.2 — 2026-12-11
- Fix tagging: this session cannot push tags (the proxy refuses tag push and tag creation via API).
  CI now creates the tag `v$VERSION` and the GitHub Release after all tests pass on `main`.
- v0.6.1-rc.1 has no tag. It was replaced by this version.

## v0.6.1-rc.1 — 2026-12-11
- Adopt the pre-release workflow: each change gets a `vX.Y.Z-rc.N` version and a git tag.
- Add `releases.md` for production release notes.
- CI: also run on `v*` tags. After the tests pass, publish a GitHub Release for the tag.
  A tag with `-` (for example `-rc.1`) is published as a pre-release.

## v0.6.0 — 2026-12-08
- Add CPU mode. `install.sh --cpu` runs local models on the CPU only. No GPU or NVIDIA driver needed.
- Add `install.sh --gpu` to go back to the GPU. Without a flag, an upgrade keeps the current mode.
- CPU mode hides the GPU from Ollama with `/etc/systemd/system/ollama.service.d/gundil-cpu.conf`.
- Config: add `GUNDIL_DEVICE` (gpu | cpu). `/health` and the web UI show it.
- Uninstall `--remove-ollama` also removes the Ollama systemd drop-in folder.
- CI: install in CPU mode and check `ollama ps` shows 100% CPU. Then switch back with `--gpu`.

## v0.5.3 — 2026-12-08
- Fix "llama-server binary not found" (Ollama HTTP 500). The installer now tests that Ollama can run
  a model. If the Ollama install is incomplete (binary without `/usr/local/lib/ollama`), it reinstalls
  Ollama with the official installer.
- Installer loads the chat model once to test it, then shows `ollama ps` (GPU/CPU split).
- CI: test the repair of a copied Ollama binary with no service and no lib folder.

## v0.5.2 — 2026-12-08
- Ollama "model is not pulled" error now lists the pulled models and suggests the closest name.
  Example: `qwen3.5:2b-q4_K_` (typo) suggests `qwen3.5:2b-q4_K_M`.

## v0.5.1 — 2026-12-08
- Fix installer: "could not connect to ollama server" when the Ollama binary exists but its service
  does not. The installer now creates the Ollama systemd service, starts it and waits up to 60 s.
- If Ollama still does not start, the installer prints the service status, the log and the port check.
- Fix false warning "No NVIDIA GPU found". Detect the GPU by PCI vendor ID 10de, not by name.
- CI: test reinstall when the Ollama service is missing.

## v0.5.0 — 2026-12-08
- OpenRouter default model is now NVIDIA Nemotron 3 Ultra (`nvidia/nemotron-3-ultra-550b-a55b:free`). It is free and agentic.
- OpenRouter: send `reasoning: {effort, exclude: true}`. `OPENROUTER_REASONING_EFFORT` defaults to `low`.
- OpenRouter: an empty answer (thinking used all tokens) now gives a clear error.
- Installer: add `--openrouter-model ID`. On upgrade, change `openrouter/free` to Nemotron 3 Ultra.

## v0.4.0 — 2026-12-08
- Add free chat providers. Set `GUNDIL_LLM_PROVIDER` to `ollama`, `openrouter` or `minimax`.
- `ollama`: free local model on the GPU, no key. Default `qwen3:1.7b`, thinking off, `num_ctx` 4096.
- `openrouter`: free cloud models with a free key. Default model `openrouter/free`.
- MiniMax HTTP 402 (no balance) now gives a clear message with the free-provider command.
- Installer: add `--provider`, `--ollama-model`, `--openrouter-key`. New installs default to `ollama`.
- `/health` and the web UI show the provider and model.
- CI: the install test now runs a real chat on a free local model (`qwen3:0.6b`) and checks shared memory.

## v0.3.0 — 2026-12-08
- Fix HTTP 404 "model MiniMax-M2 is no longer available". Retired models (`abab*`, `MiniMax-Text-01`,
  `MiniMax-M1`, `MiniMax-M2*`) in the config now switch to `MiniMax-M4` at startup.
- If MiniMax returns "no longer available" for any model, the agent retries once with `MiniMax-M4`.
- Installer: on upgrade, change a retired `MINIMAX_MODEL` in `/etc/gundil/gundil.env` to `MiniMax-M4`.
- Installer: add `--model NAME`.
- CI: test the retired-model migration in the install end-to-end job.

## v0.2.1 — 2026-12-08
- Fix CI: `pytest` could not import `gundil`. Add `pythonpath` to `pyproject.toml`.

## v0.2.0 — 2026-12-08
- Add the Gundil AI agent (Python, FastAPI). The MiniMax API (`MiniMax-M4`) writes the answers.
- Add shared memory in SQLite for all web and API sessions: exchanges and extracted facts.
- Add GPU embeddings with Ollama `nomic-embed-text`. Fall back to keyword search if Ollama is down.
- Add web chat UI at `/`. It has sessions, a memory panel and token login.
- Add REST API (`/api/*`) and OpenAI-compatible API (`/v1/chat/completions`, `/v1/models`).
- Add `scripts/install.sh` for Debian: systemd service, Ollama, optional NVIDIA driver.
- Add `scripts/uninstall.sh` with `--purge` and `--remove-ollama`.
- Add CI on GitHub-hosted runners: lint, shellcheck, unit tests, install/uninstall end-to-end test.

## v0.1.1 — 2026-12-08
- Fix `handover.md`: remote rejects tag push. Commit message holds the version.

## v0.1.0 — 2026-12-08
- Initialize repository.
- Add `VERSION`, `update.md` (release notes) and `handover.md` (session handover).
