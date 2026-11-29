# Progress

Evidence log per block of `plan.md` §6.

## Day 1 (2026-11-29)

### 1.1 Skeleton ✅
- Repo layout, `.gitignore` (secrets, eval audio), `.env.example`, `docker-compose.yml` (Postgres 16), `Makefile`, README stub, CLAUDE.md moved into repo.
- Eval recording prompt sheet: `eval/record/PROMPTS.md`.

### 1.2 Verify docs: pending
### 1.3 GCP setup ✅
- `infra/setup.sh` ran: APIs enabled; SA `munshi-api` with least-privilege roles; bucket `gs://munshi-ai-516211-media`; Firestore native (us-central1); Pub/Sub `munshi-exceptions`; BQ dataset `munshi`. Budget alert at ₹6,000 was set by the user in the console.

### 1.4 Live smoke test ✅ (2026-11-29)
- `uv run python scripts/smoke_live.py` → Vertex `gemini-3.8-live` in us-central1 works (**no 1008 access error**). Session open 3.9 s, **first audio byte 0.81 s**, reply in Hinglish: "Haan, 380 bags cement aur challan 4417 confirm hai."
- `--tool`: a BLOCKING `match_delivery` call came back with correct args `{vendor: Ambuja, qty: 380, challan_no: 4417}`. The model waited for the result and spoke it: "PO mein 400 bags the, 380 aaye hain. 20 bag kam hain, approval lena padega." First audio 1.63 s, including the tool round-trip.
- Note: `google-adk` 2.15.1 pins `google-genai` <3 (2.34.0 installed). Fine.

### 1.2 Verify docs ✅
- Confirmed model IDs, BLOCKING syntax, VAD/transcription/resumption config and audio formats; recorded in `docs/decisions.md`.
- **Risk flagged:** `gemini-3.8-live` may need allowlisting on Vertex (forum reports of WebSocket 1008). Fallbacks are documented.

### 1.5a Domain (pure layer) ✅
- `numbers.py` (Hindi/Devanagari/Tamil/Tanglish/English parser, corrections, digit sequences, confusable pairs), `units.py` (brass/unit/ton/quintal/bag), `matching.py` (rapidfuzz, multi-script aliases, plates), `rules.py` (11 exception types → next_action; shortage auto-accept limit; confirmation guard).
- Evidence: `uv run pytest`: **125 passed**. Domain coverage **98%**. `ruff` clean. `mypy --strict app/domain` clean.
- Next: SQLAlchemy models + ledger (2-phase commit, undo, idempotency) + seed.

### 1.5b Domain (DB + ledger + seed) ✅
- `models.py` (portable SQLAlchemy 2), `ledger.py` (match → draft → guarded commit → posted; undo with compensating rows; PM approve/reject with payment hold; attendance/expense drafts; site context; today summary; stock nudge), `db/seed.py` (Pune Tower B + Chennai Tower C, demo fixtures, next GRN 1027).
- Smart touches: the item is inferred or disambiguated from the vendor's open PO ("Ambuja ka 380 bag" → Cement OPC 53; "Tata sariya" → asks 12 mm or 16 mm), and units convert (1.5 ton → 1500 kg, 2 brass → 200 cft).
- Evidence: **154 tests pass** (29 ledger scenarios on SQLite), domain coverage **97%**, mypy strict clean. Postgres 16 (Docker): seeded, beat-1 flow `POST_WITH_APPROVAL → GRN 1027 posted (pending SHORTAGE) → stock 3.8 days (low) → undo reversed −380`.
- Decision: `create_all` instead of Alembic for the 3-day build (logged).
