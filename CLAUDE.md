# AI Munshi: Build Instructions for Claude Code

> **Read this whole file before writing any code.** It is the single source of truth for this project: what we are building, why, how it will be judged, the architecture, the order of work, and the rules you must not break.
>
> Keep this file at the repo root as `CLAUDE.md` so it loads automatically in every session. When a decision changes, update this file in the same commit.

---

## 0. TL;DR (the 60-second version)

**What:** AI Munshi is a **real-time, voice-to-voice agent for construction sites**. A site supervisor speaks in Hindi, Tamil, Hinglish or Tanglish (in loud site noise), and snaps a photo of the delivery challan. The agent:

1. understands the speech, including mid-sentence corrections and interruptions,
2. reads the challan photo,
3. runs a **3-way match**: spoken quantity vs challan vs open purchase order (PO),
4. checks business rules (duplicate challan, over-rate, unknown vendor, low confidence),
5. **reads the entry back by voice** and waits for a spoken "haan",
6. **posts** the goods receipt (GRN), inventory and ledger entries,
7. routes exceptions to the **project manager (PM) for approval**,
8. confirms by voice, with a **2-minute undo**.

Every step is shown in a **live action log with latency**.

**Hackathon:** Build with Google Gemini (YourStory × Google Cloud × Hack2Skill), **Problem Statement 2: voice-driven agentic workflow**. The idea is shortlisted; we are now building the **prototype**.

**The judges' explicit ask for this phase (top priority):**
> "Demonstrate **live Hindi/Tamil mid-sentence corrections under loud construction noise** and **validate the >95% number-accuracy target**."

Everything in this plan bends toward making that demonstration undeniable and backed by measured numbers.

---

## 1. Ground rules for Claude Code (how to work on this repo)

These are not optional.

1. **Plan before you build.** At the start of each phase (Section 12), write a short plan in `docs/internal/progress.md` (local, gitignored): what you'll build, the files you'll touch, and how you'll test it. Then build. Then tick it off with evidence (test output, a screenshot path, or a measured number).
2. **Verify every Google API detail against current docs before coding against it.** Model IDs, SDK method names and Live API config fields change often. Your training data may be stale. Check:
   - Vertex AI Live API: https://cloud.google.com/vertex-ai/generative-ai/docs/live-api
   - ADK Gemini Live API Toolkit (bidi-streaming): https://adk.dev/streaming/dev-guide/part1
   - ADK samples (bidi demo): https://github.com/google/adk-samples (`python/agents/bidi-demo`)
   - Gemini 3.8 Live model page: https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/gemini/3-8-live
   If something in this file conflicts with current docs, **the docs win**. Note the discrepancy in `docs/decisions.md`.
3. **Never hardcode model IDs, regions or project IDs.** Everything goes through config (`.env` / Secret Manager / Cloud Run env vars).
4. **Never commit secrets.** That includes service-account keys, API keys, `.env` files and the GCP coupon/redemption link. Add them to `.gitignore` on day one. Prefer Application Default Credentials (`gcloud auth application-default login`) locally and service-account identity on Cloud Run. Do not create service-account JSON keys.
5. **The LLM talks and extracts. Deterministic code verifies and writes.** The model must **never** write to the database directly or decide on its own whether a rule passed. Rules live in Python (`domain/rules.py`) and are unit-tested. (See Section 6.)
6. **No fake numbers.** Any metric shown in the UI, README or demo video (latency, accuracy, completion rate) must come from a real measurement in this codebase. Placeholders must be clearly marked `TBD`.
7. **Small, working increments.** Each phase ends with something that runs end to end. Commit after each working step with a clear message. Don't leave the main branch broken.
8. **Ask the user (Abhishek) when blocked on a real decision.** Examples: the GCP project ID, model access errors, budget, anything that costs money beyond the guardrails in Section 13. Don't silently pick an expensive option.
9. **Keep the demo path sacred.** Before adding any stretch feature, make sure the must-have demo (Section 10) works reliably. Stretch work happens on branches.

---

## 2. Context: problem, user, setting

**User:** site supervisor or storekeeper on a mid-size Indian construction project (residential tower, commercial building). Uses a low-to-mid-range Android phone. Hands dirty or busy, standing next to a truck, mixers, hammering, horns. Comfortable in Hindi or Tamil, mixes English words naturally ("truck aaya, 380 bag cement, challan number four four seven one").

**Secondary user:** project manager (PM) or site accounts person who approves exceptions on their phone, and the office team who reviews the day's entries.

**Today's process (the friction):** A *munshi* (site clerk) writes deliveries, labour attendance and petty cash in a paper register. Entries reach the ERP days later. Nobody checks the truck against the PO at the gate, so **short supply, duplicate challans and over-rate bills get paid**. Disputes have no evidence.

**What "done" looks like for one entry:** Spoken instruction → understood → verified against PO and rules → read back → confirmed → posted to GRN, inventory and ledger → exception (if any) approved by PM → outcome confirmed back by voice. Every step is visible in the action log.

---

## 3. How we will be judged: map every criterion to something demonstrable

The prototype is evaluated against PS2's requirements plus the shortlisting feedback. **Every row below must be visible in the demo video and verifiable in the repo.**

| # | Evaluation criterion (PS2 + feedback) | How AI Munshi demonstrates it | Where it lives |
|---|---|---|---|
| 1 | **Native real-time voice**, sub-second responses, natural turn-taking | Gemini Live API (native audio-to-audio) over WebSocket; per-turn latency shown on screen | `backend/app/live/`, frontend latency chip |
| 2 | **Mid-sentence interruptions and spoken corrections** | "400 bag… nahi nahi, 380 bag"; supervisor barges in during read-back ("ruko, challan 4417 hai") | Agent prompt + barge-in handling + demo beat 1 |
| 3 | **Vernacular and code-switched fluency** (Hindi, Tamil, Hinglish, Tanglish, regional names) | Site-context priming (vendor, item and worker names loaded into the session); replies in the user's language | `agent/prompts.py`, `agent/context.py` |
| 4 | **Tool/API calling** to ledgers, inventory and approvals | ADK tools → FastAPI domain services → Cloud SQL / Firestore / Pub/Sub | `agent/tools/`, `domain/` |
| 5 | **Multi-step orchestration** in one workflow | read_challan → match_po → check rules → prepare → confirm → commit → request_approval → notify | Section 7 |
| 6 | **Intelligent decision-making** (right next step) | Agent chooses: clarify vs. proceed vs. escalate, based on deterministic rule results | `domain/rules.py` outputs a `next_action` |
| 7 | **Exception handling** (incomplete, ambiguous, duplicate, out-of-policy, low-confidence or noisy input) | Exception engine with typed exceptions; low-confidence numbers trigger re-ask | `domain/rules.py`, Section 6.3 |
| 8 | **Human-in-the-loop** for approvals | PM approval screen with push alert; agent tells supervisor "PM ko bheja hai" and later speaks the outcome | `services/approvals.py`, `/pm` view |
| 9 | **Transaction safety**: read-back before execute, undo/correct | Two-phase commit (draft → confirmed → posted) enforced server-side; 2-minute undo with compensating entries | `domain/ledger.py` |
| 10 | **Workflow visibility**: actions taken and where a human intervened | Live action log (every tool call, rule result, approval, latency) on the Ops Console | `/console` view, Firestore `action_log` |
| 11 | **Acoustic and field resilience** | Noise suppression, VAD tuning, push-to-talk fallback, digit-wise read-back of numbers, **measured accuracy under noise** | Section 9 + `eval/` |
| 12 | **Spoken input in more than one language**, ideally with realistic noise | Demo beats in Hinglish + Tanglish over construction noise | Demo script, Section 10 |
| 13 | **Visible latency and a view of actions** | Latency chip per turn + p50/p95 on console; action log | Frontend |
| 14 | **Measurable value and commercial viability** | KPIs in BigQuery: completion rate, automation %, exceptions caught, time per entry, cost per transaction | `services/metrics.py`, Looker Studio |
| 15 | **Feedback item: validate the >95% number-accuracy target** | Reproducible noisy-speech eval harness with a published report (accuracy by language × noise level) | `eval/`, `docs/eval-report.md` |
| 16 | Bonus: classify, summarise or transform contributions for other audiences | Daily site report generated in English + the supervisor's language | Stretch, Section 12 P10 |

**Evidence map (updated 2026-12-06, next phase):**
- #2 corrections/barge-in: `tests/test_resume.py`, eval barge-in cases (`eval/build_barge.py`, report "Barge-in" line), live scenario `beat1` on the deployed service.
- #7 exceptions: 13 rule types incl. `DUPLICATE_PHOTO`, approximate quantities → CLARIFY (`tests/test_colloquial_numbers.py`).
- #8 HITL: Web Push alerts + escalation to a backup approver (`tests/test_escalation.py`, `infra/push.sh`).
- #9 transaction safety: guard table `tests/data/confirmations.jsonl` (192 cases), injection tests, atomic GRN numbering, undo of any entry, offline entries become drafts only.
- #11 field resilience: confirmation mode (HAAN/NAHI + one-word re-ask), resampler fix with tests, reconnect/resume, offline capture, loud-site hint; failure analysis kept locally in `docs/internal/` (gitignored).
- #13 latency: split into wait-for-end / tool / model (`latency_split`), instant greeting clip.
- #15 accuracy: frozen dev/test split, Wilson CIs, 3 seeds on the test split, real-voice results (`docs/eval-report.md`).
- #16 bonus: daily bilingual report with every number verified against the ledger (`tests/test_daily_report.py`).
- Security/data: `docs/security.md`; architecture as deployed: `docs/architecture.md`.

> ⚠️ **Highest-weight items:** #2, #3, #11 and #15, because the feedback names them explicitly. If time gets tight, protect these above everything else.

---

## 4. Tech stack (decided; change only with a note in `docs/decisions.md`)

### 4.1 Models: read this carefully

| Purpose | Model (configurable via env) | Notes |
|---|---|---|
| Real-time voice agent | **`gemini-3.8-live`** on Vertex AI (`LIVE_MODEL`) | GA on Vertex since 24 Sep 2026. Locations listed: multi-region `us`, `eu`, and `us-central1`. Supports function calling and multilingual switching. **Verify on the model page before coding.** |
| Challan / truck-number vision, structured extraction | Current GA **Gemini Flash** model on Vertex (`VISION_MODEL`) | Use structured output (JSON schema) here. **The Live model does not support structured outputs**, so do extraction in a separate Flash call. |
| Daily report / summaries (stretch) | Same Flash model (`TEXT_MODEL`) | |

**Critical model notes:**
- ❌ **Do NOT build on `gemini-live-2.5-flash-native-audio`.** It retires on Vertex on **13 Dec 2026**, likely before or around judging.
- `gemini-3.8-live` specifics to handle (confirm in docs):
  - `thinking_level` / `thinking_config` is **not supported**. Omit it from session config.
  - **Async (`NON_BLOCKING`) function calling is the default.** For our **verify and write tools you must set `behavior: BLOCKING`**. Otherwise the model may keep talking ("ho gaya!") before the tool result arrives, which breaks transaction safety. Non-blocking is fine only for pure logging tools.
  - Affective dialog was removed. Do not set `enable_affective_dialog`.
  - Audio is the only response modality. **Enable output audio transcription** (and input transcription) so the UI can show text and we can log transcripts.
- **Access fallback:** at least one developer has reported a "model not found / no access" error for `gemini-3.8-live` on Vertex. If that happens:
  1. tell the user immediately with the exact error,
  2. request access in the console,
  3. temporarily fall back to the **Gemini Developer API** (same model ID, API key in Secret Manager) by flipping `GOOGLE_GENAI_USE_VERTEXAI=false`.
  Keep both paths working behind config. Vertex remains the target for the submission ("built on Google Cloud").

### 4.2 Platform

| Layer | Choice |
|---|---|
| Agent framework | **Google ADK (Python)** with the **Gemini Live API Toolkit**: `Runner.run_live()`, `LiveRequestQueue`, `RunConfig(streaming_mode=StreamingMode.BIDI)`. Start from the `bidi-demo` sample's structure. |
| Backend | Python 3.12, **FastAPI** + WebSockets, `uv` for deps, `pydantic` v2 models, SQLAlchemy 2 (async) + Alembic |
| Hosting | **Cloud Run** (same region as the Live endpoint, default `us-central1`). Session affinity on; request timeout set to the max (WebSockets). |
| Database (mock ERP) | **Cloud SQL for PostgreSQL** (smallest shared-core tier). Local dev: Postgres in Docker. |
| Realtime state + action log | **Firestore** (native mode): `sessions`, `action_log`, `approvals`; the frontend subscribes live |
| Files | **Cloud Storage**: challan and truck photos, eval audio, run artifacts |
| Approvals pipeline | **Pub/Sub** topic `munshi-exceptions` → push subscription to Cloud Run → approval doc in Firestore → PM UI + **Firebase Cloud Messaging** web push. **Cloud Workflows** handles escalation (reminder if no decision in N minutes). |
| Policy / rate-contract grounding | **Vertex AI Search** (data store over PO PDFs, rate contracts and site rules) for the "explain why" answers. **Numeric rules still come from the DB/config, not from search.** |
| Analytics | **BigQuery** (Firestore/backend → BQ streaming insert of `turn_metrics`, `entries`, `eval_results`) + **Looker Studio** dashboard |
| Frontend | **React + Vite + TypeScript PWA**, Tailwind. Web Audio API + **AudioWorklet** for 16 kHz mono PCM capture and 24 kHz playback. Hosted on **Firebase Hosting**. |
| Ops | Cloud Logging (structured JSON logs), Cloud Trace, Secret Manager, IAM (least privilege), Cloud Build (CI deploy) |
| Office agent (stretch) | ADK "Site Ops" text agent on **Vertex AI Agent Engine**, published to **Gemini Enterprise** *if* the account has access. See P11. |

### 4.3 Audio formats (verify in docs)
- **Input to Live API:** raw 16-bit PCM, **16 kHz, mono**, little-endian, streamed in small chunks (~20–40 ms).
- **Output from Live API:** raw 16-bit PCM, **24 kHz**, mono.
- Browser capture: `getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } })`, then resample to 16 kHz in an AudioWorklet.

---

## 5. Architecture

```
 ┌──────────────── FIELD ────────────────┐        ┌────────────── CLOUD RUN: munshi-api ──────────────┐        ┌──── GEMINI (Vertex AI) ────┐
 │ Supervisor PWA (/site)                │  WS    │ FastAPI                                            │  bidi  │ gemini-3.8-live            │
 │  • mic → AudioWorklet 16k PCM         │◀──────▶│  • /ws/live  ── ADK Runner.run_live()  ───────────│◀──────▶│  (native audio, tools,     │
 │  • speaker ← 24k PCM                  │        │       LiveRequestQueue, RunConfig(BIDI))           │        │   barge-in, transcription) │
 │  • camera → challan / truck photo     │ HTTPS  │  • ADK root agent "Munshi" + tools  ──────────────│──────▶ │ Gemini Flash (vision,      │
 │  • offline queue (IndexedDB)          │──────▶ │  • Domain layer: rules, ledger, 2-phase commit     │        │   structured JSON)         │
 └───────────────────────────────────────┘        │  • Write guard + idempotency + undo                │        │ Vertex AI Search (policies)│
 ┌───────────────────────────────────────┐        │  • /api/* REST (photos, approvals, offline sync)   │        └────────────────────────────┘
 │ PM view (/pm): approvals, push (FCM)  │◀──┐    │  • metrics emitter (latency, outcomes)             │
 └───────────────────────────────────────┘   │    └───────┬───────────────┬──────────────┬─────────────┘
 ┌───────────────────────────────────────┐   │            │               │              │
 │ Ops Console (/console): action log,   │◀──┤      Cloud SQL (PG)   Firestore     Pub/Sub → Workflows → FCM
 │ latency p50/p95, ledger, exceptions   │   │      PO, GRN, ledger   action_log    (approvals, escalation)
 └───────────────────────────────────────┘   └──── Firestore realtime listeners      Cloud Storage (photos)   BigQuery → Looker Studio
```

**Request path for one delivery (happy path):** mic audio → `/ws/live` → ADK → Live model → tool call `read_challan` (Flash vision) → `match_delivery` (domain) → model speaks the read-back → user says "haan" → `commit_entry` (domain, DB transaction) → action log + metrics → model speaks the confirmation.

---

## 6. Domain design: the part that makes this trustworthy

### 6.1 Principle
**Gemini extracts and converses. Python decides and writes.** The model proposes structured facts (vendor, item, qty, challan no.) with confidence. Deterministic code matches them against the DB, evaluates rules, and returns a typed result including `next_action`. The model must follow `next_action`.

### 6.2 Data model (Postgres)

Use Alembic migrations. Seed realistic data (Section 6.6).

- `sites` (id, name, city, language_pref)
- `workers` (id, site_id, name, aliases[], role: mistri/mazdoor/helper/supervisor, daily_rate)
- `vendors` (id, name, aliases[] e.g. ["Ambuja", "Ambuja Cement", "ambuja wala"], gstin, reliability_score)
- `items` (id, name, aliases[] e.g. ["OPC 53", "cement", "siment"], uom: bag/kg/ton/cft/nos, category)
- `purchase_orders` (id, site_id, vendor_id, po_no, status: open/closed, created_at)
- `po_lines` (id, po_id, item_id, qty_ordered, qty_received, rate, tolerance_pct)
- `rate_contracts` (vendor_id, item_id, max_rate, valid_from, valid_to)
- `deliveries` (GRN header: id, site_id, vendor_id, po_id, challan_no, truck_no, photo_uri, status: `draft|confirmed|posted|pending_approval|rejected|reversed`, created_by, idempotency_key **UNIQUE (vendor_id, challan_no)**, created_at, posted_at, reversed_at)
- `delivery_lines` (delivery_id, item_id, qty_spoken, qty_challan, qty_po_open, qty_accepted, rate_challan)
- `inventory_ledger` (**append-only**: id, site_id, item_id, delta, ref_type, ref_id, created_at)
- `cash_ledger` (append-only: petty cash in/out with category, photo_uri)
- `attendance` (site_id, date, worker_id or role-count rows, status)
- `exceptions` (id, delivery_id, type, severity, details JSONB, status: open/approved/rejected, decided_by, decided_at, note)
- `voice_evidence` (entry_id, transcript_in, transcript_out, audio_uri optional)

> ⚠️ **Ledgers are append-only.** Undo creates **compensating entries** and sets `status=reversed`. Never `DELETE` or `UPDATE` a ledger row.

### 6.3 Exception engine (`domain/rules.py`)

Each rule is a pure function returning `RuleResult(type, passed, severity, message_hi, message_en, data)`. Unit test every rule with table-driven tests.

| Exception type | Trigger | `next_action` |
|---|---|---|
| `LOW_CONFIDENCE_FIELD` | Spoken qty/challan disagrees with the challan photo, or the model flags low confidence, or a number is ambiguous ("tees" vs "terah" in noise) | `CLARIFY`: re-ask that field only, digit by digit |
| `MISSING_FIELD` | Required field absent (vendor, item, qty, challan) | `CLARIFY` |
| `UNKNOWN_VENDOR` / `UNKNOWN_ITEM` | No fuzzy match ≥ threshold against aliases | `CLARIFY` (offer top-2 candidates), then `ESCALATE` |
| `NO_OPEN_PO` | Vendor+item has no open PO line | `ESCALATE` |
| `SHORTAGE` | qty_accepted < qty_challan (or < PO expected, if the delivery was meant to close the PO) beyond tolerance | `POST_WITH_APPROVAL` |
| `EXCESS` | qty exceeds open PO qty beyond tolerance | `ESCALATE` |
| `DUPLICATE_CHALLAN` | (vendor_id, challan_no) already posted | `BLOCK`: tell the user, show the original entry |
| `OVER_RATE` | rate_challan > rate_contract.max_rate | `POST_WITH_APPROVAL` |
| `TRUCK_MISMATCH` | Truck number on photo ≠ truck number on challan | `POST_WITH_APPROVAL` |
| `ITEM_MISMATCH` | Spoken item ≠ challan item | `CLARIFY` |

Order: blocking rules first (duplicate), then clarifications, then approval-type rules. Multiple approval-type exceptions combine into one approval request.

### 6.4 Two-phase commit + undo (`domain/ledger.py`)

State machine enforced **server-side**:

```
draft ──(user confirms by voice)──▶ confirmed ──▶ posted
  │                                      └──(has approval-type exceptions)──▶ pending_approval ──▶ posted | rejected
  └──(user cancels / corrects)──▶ discarded
posted ──(undo within 120 s, same user)──▶ reversed (compensating ledger rows)
```

- `prepare_entry` creates a **draft** and returns `draft_id` + a canonical **read-back payload**: `{vendor, item, qty, uom, challan_no_digits: "4 4 7 1", exceptions[]}`.
- `commit_entry(draft_id, confirmation_text)` succeeds only if the draft exists, belongs to this session, is not stale (> 5 min), and `confirmation_text` is a recognised affirmative (haan / haan ji / theek hai / yes / ok / aamaa / sari / podu…). **Server-side check, not the model's judgment.**
- Idempotency: unique `(vendor_id, challan_no)` plus a per-request idempotency key, so retries never double-post.
- `undo_last(session_user)` reverses the user's last posted entry if it is ≤ 120 s old.

### 6.5 Fuzzy matching and normalisation
- Vendor/item/worker matching: `rapidfuzz` against `name + aliases` (and transliterations: store Devanagari and Tamil-script aliases too, e.g. "अंबुजा", "அம்புஜா"). Return the top candidates with scores.
- Number normalisation: the model returns digits, but also keep the raw transcript. Add a **Hindi/Tamil number-word parser** (`domain/numbers.py`) as a cross-check for transcripts ("teen sau assi" → 380, "munnooru enbadhu" → 380). Disagreement → `LOW_CONFIDENCE_FIELD`.
- Challan numbers: always read back **digit by digit** in the user's language.

### 6.6 Seed data (make it feel real)
One site: **"Sunrise Residency – Tower B, Pune"** (plus a second site, "Tower C, Chennai", for Tamil demos). Include:
- Vendors: Ambuja Cement, UltraTech Cement, Tata Tiscon (TMT steel), Shree Ganesh Sand Suppliers, Balaji Bricks, Murugan Aggregates (Chennai).
- Items: Cement OPC 53 (bag), Cement PPC (bag), TMT 12 mm (kg), TMT 16 mm (kg), River sand (cft), M-sand (cft), Red bricks (nos), 20 mm aggregate (cft).
- Open POs with realistic quantities and rates, including **one PO set up to produce a shortage**, **one already-used challan number** (duplicate demo), and **one rate above contract** (over-rate demo).
- ~25 workers with Indian names and roles (Ramesh mistri, Sunil, Lakshmi, Murugan, Selvi…).
- Rate contracts and tolerance rules (e.g., bags 0%, sand/aggregate ±3% by volume).
- Two sample challan images (generate clean mock challans as PNG/PDF with a script; also take 2–3 real phone photos of printed mock challans for realism). **The mock challans must use the fictional vendor details from the seed, never a real company's actual document.**

---

## 7. The agent ("Munshi")

### 7.1 Tools (ADK function tools)

All tools are thin wrappers that call domain services and **log to the action log** (`tool_name, args, result summary, latency_ms, session_id, turn_id`). Mark verify/write tools **BLOCKING**.

| Tool | Blocking | Purpose / args → returns |
|---|---|---|
| `get_site_context()` | yes (called once at session start, or pre-injected) | Returns open POs, vendors, items, today's attendance status, the user's language |
| `read_challan(photo_id)` | yes | Calls Flash vision with a JSON schema → `{vendor_name, challan_no, date, truck_no, lines:[{item, qty, uom, rate}], confidence}` |
| `read_truck_plate(photo_id)` | yes | Flash vision → `{truck_no, confidence}` |
| `match_delivery(vendor, item, qty_spoken, uom, challan_no, truck_no?, photo_id?)` | yes | Fuzzy match + PO lookup + **all rules** → `{candidates, po_line, rule_results[], next_action, readback}` |
| `prepare_entry(match_id)` | yes | Creates the draft → `{draft_id, readback}` |
| `commit_entry(draft_id, confirmation_text)` | yes | 2-phase commit; posts or moves to `pending_approval`; publishes to Pub/Sub when needed → `{status, grn_no, approval_id?}` |
| `request_approval(draft_id, reason)` | yes | Explicit escalation (also called internally by commit) |
| `check_approval(approval_id)` | yes | Lets the agent tell the supervisor the PM's decision |
| `undo_last()` | yes | Reverse the last posting within 120 s |
| `mark_attendance(entries:[{name_or_role, count?, status}])` | yes | Stretch-must: Tamil demo beat |
| `log_expense(amount, category, note, photo_id?)` | yes | Petty cash (stretch) |
| `explain_policy(question)` | yes | Vertex AI Search over rate contracts / site rules → short grounded answer with source |

### 7.2 System prompt (starting point; put in `agent/prompts.py`, iterate with evals)

```
You are "Munshi", a voice assistant for a construction site supervisor in India.
You record material deliveries, labour attendance and petty cash by voice.

LANGUAGE
- Reply in the language and style the user speaks: Hindi, Tamil, English, Hinglish or Tanglish.
  Mirror their code-switching. Keep replies SHORT (one or two sentences). The user is busy and it is noisy.
- Say numbers clearly. Read challan numbers digit by digit ("chaar chaar saat ek").

CORRECTIONS & INTERRUPTIONS
- Users correct themselves mid-sentence ("400… nahi nahi, 380"). Always use the LAST stated value.
- If interrupted while speaking, stop and listen. Do not repeat what you already said unless asked.

TOOLS & SAFETY (MOST IMPORTANT)
- You NEVER decide on your own whether a delivery is correct. Call match_delivery and follow its next_action exactly:
  CLARIFY → ask only for the field(s) listed; PROCEED → prepare_entry then read back;
  POST_WITH_APPROVAL → read back AND say the PM will approve; ESCALATE → tell the user it needs the PM; BLOCK → explain why, do not post.
- Before commit_entry you MUST read the entry back and get an explicit yes. Pass the user's exact confirmation words.
- Never say an entry is saved, posted or approved unless the tool result says so.
- If you did not clearly hear a number, ask again. Never guess numbers.

SITE CONTEXT
{site_context}   ← open POs, vendors, items, worker names (+ aliases), injected at session start
```

### 7.3 Session handling
- **Site-context priming:** inject open POs, vendor/item/worker names and aliases into the system instruction at session start. This is a key accuracy lever for regional names. Keep it compact (well under a few thousand tokens).
- Enable **input and output audio transcription**. Store transcripts per turn.
- Live sessions have duration and context limits. Implement **session resumption** and **context window compression** per the current Live API docs. Reconnect transparently; the UI shows "reconnecting…".
- Configure **automatic activity detection (VAD)** sensitivity via the realtime input config. Expose start/end sensitivity and silence duration as env-tunable values, and tune them with the eval harness (Section 9).
- **Push-to-talk fallback** toggle in the UI for extreme noise (sends explicit activity start/end and disables automatic VAD). The demo should show auto-VAD first, with PTT as the "field-ready" fallback.

---

## 8. Frontend (React PWA), three views

Design for **phones, sunlight and gloves**: huge touch targets, high contrast, minimal text, icons, Hindi/Tamil/English UI strings (i18n JSON).

### 8.1 `/site`: supervisor (mobile-first)
- Header: site name, language chip (auto-detected), connection status, **latency chip** ("0.7 s"), colour-coded (<1 s green, 1–1.5 s amber, >1.5 s red).
- Live transcript bubbles (user/agent). Show corrections as strike-through ("~~400~~ 380").
- **Read-back card** whenever a draft exists: vendor, item, qty (with PO qty), challan digits, exception badges. Big **Confirm** / **Undo** buttons as a tap alternative to voice.
- Big mic button (tap to start the session; hold for PTT when PTT mode is on). Camera button → upload photo → returns `photo_id` and tells the agent ("photo bhej di").
- Offline banner and queued-entries counter when offline.

### 8.2 `/pm`: approvals (mobile)
- List of pending approvals (Firestore realtime). Each card: exception type(s), supervisor, vendor/item/qty vs PO, challan photo, agent note (e.g., "vendor short-supplied twice this month"), **Approve / Reject + optional note**.
- Web push via FCM (fallback: in-app realtime update).

### 8.3 `/console`: Ops Console (desktop; this is what the demo video shows beside the phone)
- **Action log** stream: timestamped rows `🎙 user turn → 🔧 tool (args) → ✅/⚠️ rule results → 🗣 agent turn → 👤 human decision`, with latency per step. Human-intervention rows highlighted.
- **Latency panel:** per-turn bar chart plus p50/p95 over the session/day.
- Ledger tables (deliveries, inventory, exceptions) updating live.
- KPI tiles: entries today, auto-completed %, exceptions caught, avg time per entry, est. cost per transaction.
- **Demo mode** toggle: plays a site-noise track through the speakers at a chosen level, with a visible dB indicator, so the noise is obviously present on video.

---

## 9. Acoustic resilience and the >95% number-accuracy validation

> ⚠️ **This is the feedback's explicit ask. Treat it as a first-class deliverable, not an afterthought.**

### 9.1 Field-resilience techniques (implement all)
1. Browser noise suppression + echo cancellation + AGC (constraints above).
2. Tuned VAD sensitivity; push-to-talk fallback.
3. **Site-context priming** (names and POs in the prompt).
4. **Cross-validation of numbers:** spoken qty vs challan photo vs PO; disagreement → re-ask. The photo is a second, independent channel for the same number.
5. **Digit-wise read-back** and explicit confirmation before any write.
6. Number-word parser cross-check on transcripts (Hindi + Tamil).

### 9.2 Eval harness (`eval/`)
Build a **reproducible** pipeline that produces `docs/eval-report.md` with real numbers.

1. **Test set (`eval/testset/cases.jsonl`):** ≥ 150 utterances spread across:
   - languages: Hindi, Hinglish, Tamil, Tanglish, English;
   - intents: delivery (with qty + challan no.), correction mid-sentence ("400… nahi 380"), attendance counts, petty-cash amounts;
   - ground truth: `{intent, vendor, item, qty, uom, challan_no, attendance_counts…}`.
2. **Audio sources:**
   - **Real voices (most important):** record the team and friends reading the scripts on phones (≥ 40 utterances, mixed speakers). Store consented recordings only.
   - **Synthetic voices:** Google Cloud Text-to-Speech (hi-IN, ta-IN, en-IN voices) for scale.
3. **Noise mixing:** mix with construction noise (mixer, jackhammer, angle grinder, truck reversing beeper, crowd) from **CC0/permissively licensed** sources (record attribution in `eval/noise/LICENSES.md`) or self-recorded. Mix at SNR **20, 10, 5 and 0 dB**.
4. **Runner:** stream each file through **the same live pipeline** (real-time pacing, same VAD config) and capture the **tool-call arguments** the agent produces, not just the transcript.
5. **Metrics** (per language × SNR):
   - **Number accuracy before read-back** (qty and challan exact match from the first tool call),
   - **Number accuracy after the confirmation loop** (the value finally committed; simulate the user's correction reply with a second scripted audio clip when the read-back is wrong),
   - intent accuracy, vendor/item match accuracy,
   - **task completion rate**, clarification rate, false-commit rate (**must be 0**),
   - latency p50/p95 (end of user speech → first agent audio byte).
6. Write results to BigQuery `eval_results` and render `docs/eval-report.md` (tables + a short honest analysis: where it fails and what was done about it).

> **Target to report honestly:** >95% numbers correct **after read-back** at realistic site noise (~5–10 dB SNR), and **0 wrong commits**. Report first-pass accuracy too. If a target is missed, say so and show the improvement trend across prompt/VAD iterations. Judges value honesty over inflated claims.

---

## 10. Demo script (design the build around this)

Target **3–4 minutes**, one continuous take where possible. Screen: phone mirror (left) + Ops Console (right). Site noise audible and the dB meter visible.

| Beat | What happens | Proves |
|---|---|---|
| 0. Hook (15 s) | One line on the problem + "everything you see is live" | Context |
| 1. Hinglish delivery under noise (60 s) | "Ambuja ka truck aaya hai, 400 bag cement… nahi nahi, **380** bag, challan 4471." Photo snapped. During the read-back, the supervisor **barges in**: "ruko, challan 4**417** hai." Agent re-reads digit by digit; supervisor says "haan". | Interruption, correction, vision, read-back, latency chip |
| 2. Exception + human-in-the-loop (45 s) | match_delivery flags **SHORTAGE (20 bags)**; entry goes to `pending_approval`. PM phone gets a push → opens the card with the photo → **Approve**. Agent: "PM ne approve kar diya, GRN 1027 ban gaya." | Multi-step orchestration, HITL, workflow visibility |
| 3. Tanglish attendance (30 s) | "Inniki 23 workers vandhaanga, 4 mason, Murugan leave." Agent replies in Tamil/Tanglish and confirms counts. | Second language, regional names |
| 4. Duplicate + undo (30 s) | Re-submitting challan 4417 → **BLOCK** (duplicate). Then "last entry undo karo" → reversed with compensating entries shown in the ledger. | Exception handling, transaction safety |
| 5. Numbers (30 s) | Console: session latency p50/p95, the action log, eval-report headline (accuracy by language × noise), cost per transaction. | Measurable value, the feedback's validation ask |

Record a backup take. Never depend on a single live run for the submission video.

---

## 11. Metrics and commercial viability (instrument from day one)

Emit a `turn_metrics` row per turn and an `entries` row per entry to BigQuery:
- **Latency:** client-measured `t_first_audio_out − t_user_speech_end` (client VAD timestamp). Also server-side breakdown: model time vs tool time.
- **Outcome:** completed automatically / completed with clarification / completed with approval / blocked / abandoned.
- **Automation %** = auto-completed ÷ all. **Human intervention %**. **Exceptions caught by type.**
- **Time per entry:** first utterance → posted.
- **Cost per transaction:** from Live API usage metadata (input/output audio tokens) + vision calls, multiplied by the configured price table (`config/pricing.yaml`, sourced from the current Vertex AI pricing page, with a date stamp). **Do not hardcode prices in code.**

Looker Studio dashboard: latency distribution, completion funnel, exceptions by type, cost per transaction trend, eval accuracy matrix.

---

## 12. Build plan: phases, priorities, acceptance criteria

Priority legend: **[MUST]** = required for the demo/judging · **[SHOULD]** = strongly expected (promised in the deck) · **[COULD]** = stretch.

**P0 – Setup [MUST]**
- Repo skeleton (Section 14), `.gitignore`, `README.md`, `docs/internal/progress.md` (local, gitignored), `docs/decisions.md`.
- `infra/setup.sh`: enable the APIs (Vertex AI, Cloud Run, Cloud SQL Admin, Firestore, Pub/Sub, Workflows, Cloud Storage, BigQuery, Secret Manager, Cloud Build, Discovery Engine/Vertex AI Search, Text-to-Speech), create the service accounts with least-privilege roles, create the buckets, the Firestore DB, the Pub/Sub topic and the BigQuery dataset.
- **Billing budget + alerts** at 50/80/100% (Section 13).
- Verify access to `gemini-3.8-live` with a 20-line Python smoke test (text in, audio out). ✅ Acceptance: smoke test prints the session setup and saves a WAV reply.

**P1 – Voice loop [MUST]**
- Browser mic → `/ws/live` → ADK `run_live` → audio back. Transcription on. Barge-in works (agent audio stops instantly on user speech; flush the client playback buffer on the interrupted event).
- Latency measured and shown. ✅ Acceptance: a Hinglish chat with an interruption; median latency displayed; works from a phone over the deployed URL.

**P2 – Domain + mock ERP [MUST]**
- Schema, migrations, seed, rules engine, ledger with 2-phase commit and undo, number parser, fuzzy matching. ✅ Acceptance: `pytest` green with table-driven tests for every rule and state transition (≥ 90% coverage on `domain/`).

**P3 – Agent tools + read-back + corrections [MUST]**
- Tools wired (BLOCKING), site-context priming, prompt v1. ✅ Acceptance: the beat 1 script works end to end by voice (without a photo), and the read-back happens before every commit. A false commit is impossible (test: say "nahi" → no post).

**P4 – Vision [MUST]**
- Photo upload → GCS → `read_challan` / `read_truck_plate` with JSON schema. Spoken vs photo cross-check. ✅ Acceptance: mock challan photos parsed correctly; a mismatch triggers CLARIFY.

**P5 – Human-in-the-loop [MUST]**
- Pub/Sub → approval doc → `/pm` realtime + FCM push; decision flows back; agent speaks the outcome; Workflows escalation reminder. ✅ Acceptance: beat 2 works across two devices.

**P6 – Ops Console + metrics [MUST]**
- Action log, latency p50/p95, ledgers, KPIs, BigQuery export, Looker Studio. ✅ Acceptance: every tool call and human decision appears within 1 s on the console.

**P7 – Noise resilience + eval harness [MUST, highest weight]**
- Section 9 in full. Iterate on the prompt / VAD / priming using the eval numbers. ✅ Acceptance: `docs/eval-report.md` generated from a reproducible command (`make eval`), with a language × SNR table.

**P8 – Tamil/Tanglish attendance [MUST]**
- `mark_attendance` + Chennai site seed. ✅ Acceptance: beat 3 works.

**P9 – Offline-first capture [SHOULD]** (promised in the deck)
- If the WS drops: record audio + photo to IndexedDB, show the queue, and on reconnect upload to `/api/offline` → batch processing with a Flash model (audio in, structured JSON out) → same rules engine → result via push and an in-app voice summary. ✅ Acceptance: airplane-mode demo of 1 entry that syncs later.

**P10 – Petty cash, vendor reliability score, daily report [SHOULD/COULD]**
- `log_expense`; reliability score updated on each exception; daily report (English + Hindi/Tamil) generated by Flash from the day's entries (bonus criterion).

**P11 – Gemini Enterprise "Site Ops" agent [COULD]** (promised in the deck, but depends on account access)
- ADK text agent on Agent Engine with read-only tools (`list_exceptions`, `site_summary`, `approve_exception`) over the same domain API.
- **First check with the user whether they have Gemini Enterprise access.** If not, ship the same agent as a chat panel in `/console` and state clearly in the README that it is "Gemini Enterprise-ready (deployed on Agent Engine)". Do not burn days on licensing.

**P12 – Deploy, harden, record [MUST]**
- Cloud Build deploy; Firebase Hosting; health checks; error states (mic denied, no network, model error) handled gracefully in the user's language. README with setup, architecture, metrics and the eval report. Record the demo + backup take.

> Sequencing advice: P0→P1→P2→P3 is the spine. Start **P7's test-set recording early** (it only needs scripts and phones), in parallel with P2–P4.

---

## 13. Cost guardrails (GCP credits are finite)

- Set a **budget with alerts** immediately; ask the user for the budget amount.
- Cloud Run `min-instances=0` during development; `1` only on demo days.
- Cloud SQL: smallest shared-core tier; stop the instance when idle for long periods (document the command). Optionally use local Postgres for dev.
- Vertex AI Search: one small data store only.
- Eval runs cost real Live API tokens. Run the full matrix deliberately (`make eval-full`), and keep a quick subset for iteration (`make eval-quick`, ~20 cases).
- Log token usage per session to see where the money goes.
- **Never** leave load tests or loops running unattended.

---

## 14. Repo structure

```
ai-munshi/
├── CLAUDE.md                  # this file
├── README.md                  # judges read this: what, demo video link, architecture, metrics, how to run
├── Makefile                   # dev, test, seed, eval-quick, eval-full, deploy
├── .env.example               # every config key, no secrets
├── backend/
│   ├── pyproject.toml         # uv
│   ├── app/
│   │   ├── main.py            # FastAPI app, routers
│   │   ├── config.py          # pydantic-settings (LIVE_MODEL, VISION_MODEL, REGION, ...)
│   │   ├── live/ws.py         # /ws/live: ADK run_live bridge, audio framing, latency marks
│   │   ├── api/               # photos, approvals, offline sync, console, health
│   │   ├── agent/
│   │   │   ├── munshi.py      # ADK root agent definition
│   │   │   ├── prompts.py
│   │   │   ├── context.py     # site-context priming builder
│   │   │   └── tools/         # one file per tool group; all log to action_log
│   │   ├── domain/
│   │   │   ├── models.py      # SQLAlchemy + pydantic schemas
│   │   │   ├── rules.py       # exception engine (pure functions)
│   │   │   ├── ledger.py      # 2-phase commit, undo, compensating entries
│   │   │   ├── matching.py    # rapidfuzz + transliteration aliases
│   │   │   └── numbers.py     # Hindi/Tamil number-word parser
│   │   ├── services/          # vision.py, approvals.py (Pub/Sub, FCM), action_log.py, metrics.py, search.py
│   │   └── db/                # alembic/, seed/
│   └── tests/
├── frontend/                  # React + Vite + TS PWA: /site, /pm, /console
│   └── src/audio/             # AudioWorklet capture (16k) + playback (24k), VAD timestamps
├── eval/
│   ├── testset/               # cases.jsonl, scripts for recording
│   ├── audio/                 # (gitignored; stored in GCS)
│   ├── noise/                 # LICENSES.md, fetch script
│   ├── mix_noise.py
│   ├── run_eval.py
│   └── report.py              # → docs/eval-report.md
├── infra/
│   ├── setup.sh               # APIs, SAs, buckets, Firestore, Pub/Sub, BQ, budget
│   ├── workflows/escalation.yaml
│   └── cloudbuild.yaml
└── docs/
    ├── internal/progress.md   # phase plans + evidence (local, gitignored)
    ├── decisions.md           # ADR-style log of choices and doc discrepancies
    ├── architecture.md
    ├── demo-script.md
    └── eval-report.md         # generated
```

---

## 15. Quality bar and testing

- **Backend:** `pytest` + `pytest-asyncio`; domain coverage ≥ 90%; `ruff` + `mypy --strict` on `domain/`.
- **Integration test:** a scripted session that feeds recorded audio into `/ws/live` and asserts the tool sequence and final DB state (runs in CI against a test DB; mark it as needing credentials).
- **Frontend:** TypeScript strict, ESLint; a Playwright smoke test of the three views.
- **Observability:** structured JSON logs with `session_id`, `turn_id`, `entry_id` on every line; Cloud Trace spans around model and tool calls.
- **Error UX:** every failure (mic permission, network loss, model error, tool error) gets a short spoken + visual message in the user's language, plus a recovery path.

---

## 16. Hard "DON'Ts"

- ❌ Don't use a speech-to-text → LLM → text-to-speech pipeline for the main loop. The hackathon requires **native audio-to-audio** (Gemini Live).
- ❌ Don't let the model write to the DB, mark rules passed, or claim success without a tool result.
- ❌ Don't post anything without a read-back and an explicit spoken or tapped confirmation.
- ❌ Don't delete or update ledger rows (append-only; undo = compensating entries).
- ❌ Don't build on `gemini-live-2.5-flash-native-audio` (retires 13 Dec 2026).
- ❌ Don't hardcode model IDs, prices, regions or secrets. Don't commit the GCP coupon link.
- ❌ Don't invent metrics or put unmeasured numbers in the README/UI.
- ❌ Don't use real companies' logos or real challan documents; seed data is fictional.
- ❌ Don't spend time on auth beyond a simple role picker (supervisor / PM / console) with a shared demo PIN.
- ❌ Don't start stretch work (P10–P11) until P0–P8 pass their acceptance criteria.

---

## 17. Definition of done (submission checklist)

- [ ] Deployed URLs work from a phone (supervisor + PM) and a laptop (console)
- [ ] Live Hinglish delivery with **mid-sentence correction and barge-in** under audible site noise
- [ ] **Tamil/Tanglish** interaction (attendance) working
- [ ] Challan photo parsed; 3-way match; ≥ 3 exception types demonstrated (shortage, duplicate, + one of over-rate / truck mismatch / low confidence)
- [ ] PM approval on a second device, with the decision spoken back to the supervisor
- [ ] Read-back before every write; undo demonstrated; 0 false commits in the eval
- [ ] Per-turn latency visible; p50/p95 reported
- [ ] `docs/eval-report.md`: number accuracy by language × SNR, before and after read-back, from `make eval-full`
- [ ] KPIs + cost per transaction in BigQuery/Looker Studio
- [ ] Offline capture + sync (SHOULD)
- [ ] README: problem, architecture diagram, how Gemini is used (Live + Flash + ADK + Vertex AI Search [+ Agent Engine / Gemini Enterprise]), metrics, setup, demo video link
- [ ] Demo video (3–4 min) + backup take recorded
- [ ] No secrets in the git history (`gitleaks` or similar run once)

---

## 18. First actions for Claude Code (do these in order)

1. Read this file fully. Ask the user for: the **GCP project ID**, the **billing budget amount**, whether they have **Gemini Enterprise access**, the **prototype submission deadline**, and the team's **languages for real voice recordings**.
2. Fetch and skim the current docs listed in Section 1.2. Record the model IDs, config field names and audio formats you confirmed in `docs/decisions.md`.
3. Do P0, including the `gemini-3.8-live` smoke test. Report the result to the user before moving on.
4. Proceed phase by phase, updating `docs/internal/progress.md` (local, gitignored) with evidence at each acceptance criterion.

---

## 19. Build-time deviations (3-day prototype, 2026-11-29; details in `docs/decisions.md`)
- Live UI updates use a backend **SSE** fan-out; Firestore is the durable `action_log` copy (no client listeners).
- Frontend is served **same-origin from Cloud Run** (Firebase Hosting can't proxy WebSockets).
- Shortage policy: **post received qty immediately**, send the shortage exception to the PM (deck version).
- `match_delivery` creates the draft directly (no separate `prepare_entry` round-trip).
- Commit guard: the **user's own transcript** must be affirmative with no conflicting numbers; the model's words only need to be non-negative.
- VAD tuned by eval: START_SENSITIVITY_HIGH, END_SENSITIVITY_LOW, prefix 400 ms, silence 1000 ms (user asked for a pause before replies).
- Built in the next phase (2026-12-06): offline sync; PM alerts via standard VAPID Web Push (not FCM); escalation via a Cloud Scheduler sweep (not Workflows); Alembic migrations (replacing create_all). Still roadmap: Looker Studio, Vertex AI Search, Agent Engine / Gemini Enterprise publication.
- One Cloud Run instance by design (in-memory sessions/bus); see `docs/architecture.md`.
