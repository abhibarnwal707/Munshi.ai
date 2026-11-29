# Progress

Evidence log per block of `plan.md` §6.

## Day 1 (2026-11-29)

### 1.1 Skeleton ✅
- Repo layout, `.gitignore` (secrets, eval audio), `.env.example`, `docker-compose.yml` (Postgres 16), `Makefile`, README stub, CLAUDE.md moved into repo.
- Eval recording prompt sheet: `eval/record/PROMPTS.md`.

### 1.2 Verify docs: pending
### 1.3 GCP setup: pending (needs `gcloud` installed + login)
### 1.4 Live smoke test: pending

### 1.2 Verify docs ✅
- Confirmed model IDs, BLOCKING syntax, VAD/transcription/resumption config and audio formats; recorded in `docs/decisions.md`.
- **Risk flagged:** `gemini-3.8-live` may need allowlisting on Vertex (forum reports of WebSocket 1008). Fallbacks are documented.

### 1.5a Domain (pure layer) ✅
- `numbers.py` (Hindi/Devanagari/Tamil/Tanglish/English parser, corrections, digit sequences, confusable pairs), `units.py` (brass/unit/ton/quintal/bag), `matching.py` (rapidfuzz, multi-script aliases, plates), `rules.py` (11 exception types → next_action; shortage auto-accept limit; confirmation guard).
- Evidence: `uv run pytest`: **125 passed**. Domain coverage **98%**. `ruff` clean. `mypy --strict app/domain` clean.
- Next: SQLAlchemy models + ledger (2-phase commit, undo, idempotency) + seed.
