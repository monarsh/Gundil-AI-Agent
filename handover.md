# Handover

## Current state
- Version: 0.1.1 (see `VERSION`).
- Git tags: the remote rejects tag push. Put `vX.Y.Z` at the start of each commit message.
- Repository has only baseline files. No application code yet.
- Project goal (from repo name): AI agent for NVIDIA Quadro P620. Scope not defined yet.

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
- Get the first task from the user.
