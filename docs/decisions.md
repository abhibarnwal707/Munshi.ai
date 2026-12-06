# Decisions (ADR log)

## 2026-11-29: Plan approved, 3-day scope
- Project `munshi-ai-516211`, region `us-central1`, budget ₹9,000.
- Shortage flow: post received qty immediately; shortage exception goes to PM (deck version, deviates from CLAUDE.md §6.4 pending_approval-before-post).
- Numeric rules come from DB/config, not Vertex AI Search (deck said Search; CLAUDE.md wins). Search is only for "explain why" (cut for 3 days).
- Live UI updates: backend SSE fan-out; Firestore kept as durable store only (instead of client listeners).
- Frontend served by Cloud Run same-origin (instead of Firebase Hosting, which can't proxy WebSockets).
- Cut/deferred: FCM push (COULD), Cloud Workflows escalation, Looker Studio, Vertex AI Search, Agent Engine / Gemini Enterprise, full offline sync.

## 2026-11-29: Confirmed API details (block 1.2, verified against current docs and SDK source)

**Models**
- Live: `gemini-3.8-live` on Vertex. GA, released 2026-09-24. Standard PayGo location: `us-central1`; NOT `global`. 128K context. Thinking and structured output are unsupported, and affective dialog is ignored.
- Vision/text: `gemini-3.8-flash` (GA 2026-09-02). Supports image input and structured JSON. Location: **`global`** (or `us`/`eu`), so the vision client needs its own `VISION_LOCATION=global`. `thinking_level` LOW/MEDIUM/HIGH; we use LOW for latency.
- **Access risk:** forum reports show WebSocket close **1008** "model not found / no access" for `gemini-3.8-live` on Vertex, which may need project allowlisting (unverified; forum only). Fallback order: (1) Developer API with the same model (`GOOGLE_GENAI_USE_VERTEXAI=false` + API key), (2) `gemini-live-2.5-flash-native-audio` on Vertex, which retires 2026-12-13 and is acceptable only as an emergency for the 2026-12-02 submission.
- ADK's `LlmAgent.DEFAULT_LIVE_MODEL` is still the 2.5 model, so always pass `LIVE_MODEL` explicitly.

**Audio**: input `audio/pcm;rate=16000` (16-bit LE mono). Output 24 kHz 16-bit PCM. The docs recommend 50–100 ms chunks (100 ms = 3200 B). CLAUDE.md said 20–40 ms; **docs win**, so we use about 50 ms.

**Function calling**: in google-genai, `FunctionDeclaration.behavior = types.Behavior.BLOCKING | NON_BLOCKING`. Docs: "executes sequentially by default". In ADK (google-adk 2.15.1), set `tool.behavior = types.Behavior.BLOCKING` as an attribute after constructing `FunctionTool` (there is no constructor argument). We set BLOCKING **explicitly** on every verify/write tool rather than relying on the default (CLAUDE.md said the default is NON_BLOCKING; docs say sequential; explicit is safe either way). Async-generator tools are always non-blocking, so we don't use them for writes.

**Config (google-genai types)**
- `input_audio_transcription` / `output_audio_transcription = types.AudioTranscriptionConfig(...)` (ADK enables both by default).
- `realtime_input_config = types.RealtimeInputConfig(automatic_activity_detection=types.AutomaticActivityDetection(disabled, start_of_speech_sensitivity=START_SENSITIVITY_HIGH|LOW, end_of_speech_sensitivity=END_SENSITIVITY_HIGH|LOW, prefix_padding_ms, silence_duration_ms), activity_handling=START_OF_ACTIVITY_INTERRUPTS)`.
- PTT: `disabled=True` plus `LiveRequestQueue.send_activity_start()` / `send_activity_end()`.
- `session_resumption=types.SessionResumptionConfig(transparent=True)` (ADK auto-reconnects up to 5 times). `context_window_compression=types.ContextWindowCompressionConfig(trigger_tokens=..., sliding_window=types.SlidingWindow(target_tokens=...))`, which removes the 15-min audio session cap. One WebSocket lasts about 10 min, with GoAway 60 s before the end.
- Voice: `speech_config=types.SpeechConfig(voice_config=...prebuilt_voice_config(voice_name="Kore"...), language_code=...)`. hi-IN, ta-IN and en-IN are supported. 3.8 Live switches language on its own, so we **don't pin language_code** (we need code-switching) and steer it via the system instruction.
- Mid-session instruction changes go through `send_context_update`; don't send `system`-role content.

**ADK**: `google-adk` 2.15.1 (2026-11-25). `Runner.run_live(*, user_id, session_id, live_request_queue, run_config)`. `LiveRequestQueue.send_realtime(blob) / send_content(content) / send_activity_start() / send_activity_end() / close()`. Always `close()` in `finally` to avoid stranded quota. Event fields: `interrupted`, `turn_complete`, `partial`, `input_transcription`, `output_transcription`, `usage_metadata`, audio in `content.parts[].inline_data`. `RunConfig.response_modalities=["AUDIO"]`. Env: `GOOGLE_GENAI_USE_ENTERPRISE=TRUE` is the new flag; `GOOGLE_GENAI_USE_VERTEXAI` still works.

**Sample/doc moves**: `bidi-demo` was removed from adk-samples on 2026-07-23 (repo now `google/adk-recipes`). We follow its structure from commit `9bf35ee`: upstream/downstream tasks under `asyncio.gather`, binary WebSocket frames for audio, JSON for text/image, and AudioWorklets `pcm-recorder-processor` / `pcm-player-processor` with an `endOfAudio` flush on interrupt. The ADK streaming docs moved to `adk.dev/live/...`.

**Cloud Run WebSockets**: timeout up to 60 min (set to max), affinity is best-effort (the client must reconnect), keep end-to-end HTTP/2 off, and an open WebSocket keeps the instance billed.

## 2026-11-29: Build simplifications (domain)
- One line per delivery (delivery_lines folded into deliveries); multi-line challans are roadmap.
- `match_delivery` creates the draft directly when postable (merges CLAUDE.md's `prepare_entry`), saving one tool round-trip of latency.
- Schema via `Base.metadata.create_all` + seed script (no Alembic) for the 3-day build.
- Fuzzy scoring uses rapidfuzz WRatio only; token_set_ratio scored subsets ('cement' ⊂ 'ppc cement') as 100 and caused OPC/PPC ties.
- Generic cement/sariya words are resolved by the vendor's open PO lines; if still ambiguous → CLARIFY.

## 2026-11-29: Data model v2 (user feedback: names, multiple entries, duplicates, approver records)
- **users** table (supervisor / pm / accounts). The supervisor signs in by name on `/site` and Munshi greets them by name. Every GRN, approval, decision and audit row stores who did it.
- **GRN header + lines**: one challan can carry several items (`match_delivery(vendor, challan_no, lines[])`). **Session basket**: several deliveries in one utterance become several drafts, read back together, committed with one "haan" (`commit_entry(draft_ids="all")`). A new match with the same vendor and the same challan or the same items replaces its draft (a correction); otherwise it adds a draft.
- **PO schedules**: big POs with dated instalments. One truck closes one instalment, and a shortfall is a separate claim via the approval. Hence a second truck the same day with a NEW challan is a normal delivery. Previously it was compared against an exhausted PO and a stale "expected today".
- **Duplicates**: same vendor + same challan → BLOCK (names the original GRN, date, who). Same vendor + item + qty + truck within 24 h (3 h without a truck) under a NEW challan → **SUSPECTED_DUPLICATE** → PM (re-billing fraud pattern).
- **approvals** table: one request per GRN, assigned to the site PM, with reasons, value at risk, decided_by, decided_at and note. The PM screen has Pending + History tabs. **audit_events**: a durable business trail (posted, reversed, blocked, requested, approved/rejected, attendance, petty cash).
- **Stock** = opening + receipts − daily site issues (append-only `inventory_ledger`). Days left use the last 14 days of issues.
- Seed: 30 days of operations (88 GRNs, 6 PM decisions incl. one rejection with payment hold, daily issues, 14 days attendance, petty cash), 7 users; today's instalments open; next GRN #1027.
- Latency for the console is measured **server-side** (energy VAD on incoming audio → first agent audio byte). The browser figure is kept as `latency_client` for comparison (it failed to fire for the user).
- `drop_all` reflects the live schema so resets also remove tables from older versions.

## 2026-11-29: Accounts, AI usage limits, scope guard
- **Accounts:** email + password (scrypt, per-user salt), role supervisor / pm. PM signup needs the code `PM_SIGNUP_CODE` (from Secret Manager `munshi-pm-code`; no default, so PM signup is off if unset). Bearer tokens are HMAC-SHA256 signed (`AUTH_SECRET` from Secret Manager `munshi-auth-secret`). Browsers can't send headers on WebSocket or EventSource, so those take `?token=`. `/site` is supervisor-only, `/pm` is PM-only, and the console needs any login. The approval decider is always the logged-in PM; the client-sent name is ignored.
- **Per-user AI limits** (`services/quota.py`, `usage_daily` table, all env-configurable): daily voice minutes by role, daily tokens per user plus a project-wide daily token ceiling, one live session per user, a 10-min session cap with a 20 s spoken warning, a 90 s idle-mic close, 40 photo reads/day, and 5 signups per IP per hour. Usage is persisted when each session ends. The single-session lock is in-memory per Cloud Run instance (max 2 instances); a shared lock (Firestore) is roadmap.
- **Scope:** the prompt has a strict SCOPE section (refuse non-site questions in one sentence, no tools). The server also has a relevance classifier (`domain/relevance.py`) independent of the model: 3 consecutive off-topic user turns end the session. It can't stop the model's first spoken refusal (native audio streams), which is why both layers exist.
- Eval workers run with `QUOTA_ENABLED=false`, and scripts log in with demo accounts.

## 2026-11-30: Data foundation (from ENHANCEMENT.md): BigQuery, de-identification, row-level security
- **Built:** Pub/Sub → BigQuery subscription (`munshi-events` → `munshi_raw.events`, metadata + table schema, partitioned by publish_time, clustered by site/kind), ledger snapshot via free load jobs into `munshi` (de-identified, partitioned by day and clustered by site/vendor; stock moves clustered only, per the benchmark), eval results table, views (vendor scorecard, daily summary, stock days left, approval history, eval accuracy, latency, cost per transaction).
- **De-identification:** Sensitive Data Protection `deidentify_content` with `CryptoDeterministicConfig` (unwrapped AES key in Secret Manager `munshi-dlp-key`) tokenizes people's names, absent workers, truck plates and account emails, so the same person maps to the same token and joins still work. GPS is coarsened to ~1 km in code. Claim: PII de-identification, not PCI/PHI.
- **Access control:** raw events (transcripts) live in `munshi_raw` with no analyst access; two authorized views may read them. Analyst SAs `analyst-pnq` and `analyst-maa` have READER on `munshi` only, plus row access policies (`pune_only` / `chennai_only`), re-applied after every WRITE_TRUNCATE load. Verified by impersonation: the Pune SA sees 47/47 Pune GRNs and 0 Chennai; raw events are Forbidden for both.
- **Benchmark** (`docs/bigquery-benchmark.md`, synthetic): partition + cluster cuts bytes billed 84–90% on time-bounded queries, but day partitions don't help the all-history stock sum (0.9%, and slot time went up). A site/item cluster-only layout fixes it (−82.6%). The real `inventory_moves` table now uses that layout.
- **Deferred (cost / no hackathon value):** AlloyDB migration (needs approval: per-hour cost + Database Migration Service), PySpark on Managed Spark, Spanner.

## 2026-11-30: "Ask Munshi" analyst sub-agent (multi-agent, governed data)
- A second ADK agent (`app/agent/analyst.py`, Gemini Flash on `global` via `Gemini(client_kwargs=...)`, thinking LOW) answers management questions ONLY through `run_sql` over the curated BigQuery dataset. There are no write tools.
- **Access:** each request runs as the PM's site analyst SA (`analyst-pnq` / `analyst-maa`) via impersonation, so BigQuery row-level security enforces site isolation even if the model writes a bad query. Code guardrails: SELECT/WITH only, a single statement, curated dataset only (raw/bench/INFORMATION_SCHEMA/other projects rejected), LIMIT enforced, `maximum_bytes_billed` per query.
- **Surfaces:** PM screen "✨ Ask Munshi" tab (`POST /api/ask`, PM-only, 40 questions/day/account), and voice delegation: the live agent calls `ask_analyst`, which returns at once ("checking…"); the answer is injected as a `[SYSTEM EVENT]` and spoken. So it is never in the blocking voice path.
- **Golden set** (`eval/analyst_eval.py` → `docs/analyst-eval.md`): 40 questions (20 EN, 20 HI/Hinglish) with reference SQL under the same SA. **40/40 correct**, incl. 2 cross-site isolation and 2 refusal cases. p50 6.9 s, p95 19.2 s, ~3.2k/0.2k tokens per request. Cost uses an unverified price table.
- **Tracing:** OpenTelemetry spans → Cloud Trace (`TRACING_ENABLED`): `tool.<name>` per live tool call, `analyst.ask`, `analyst.run_sql`.
- **Correction:** the previous commit message said "2.6M synthetic rows"; the benchmark table actually has 2,277,883 rows (see `docs/bigquery-benchmark.md`).
- **Fixed:** `verified` detection in the price-table readers matched the comment text "set verified: true"; it now matches only a real `verified: true` line.

## 2026-12-06: Next phase, Phase 0 (security and data safety)
- **Site isolation (`app/access.py`).** Supervisors and PMs see only their own site (`users.site_id`); an `admin` role (created by `scripts/create_admin.py`, never by signup) sees all. Every bus event carries `site`; SSE and its replay are filtered per caller. Photos moved from an in-memory index to a `photos` table (site, uploader, SHA-256, 16-byte ids).
- **Alembic replaces "create_all for 3 days".** Baseline `0001` is autogenerated from the models; the container entrypoint runs `python -m app.db.migrate` (stamps a legacy create_all database at the baseline, then upgrades). Outside `DEMO_MODE` the app never drops tables and refuses to start if the DB isn't at head. A test checks that the migration head creates exactly the model tables.
- **Demo mode is explicit.** `DEMO_MODE` (default false) gates the reset endpoint and the schema-version rebuild. Reset also needs a PM/admin login and a `DEMO_PIN` from Secret Manager (`munshi-demo-pin`); the old default `1027` (the GRN number shown on the console) is rejected, and startup fails in demo mode without a real PIN. On Cloud Run, startup fails if `AUTH_SECRET` is the dev default.
- **One Cloud Run instance (NEXT_PHASE 3.3a).** Live sessions, the event bus and approval fan-out live in process memory, so `--max-instances=1` (concurrency 40). Moving fan-out to Pub/Sub/Firestore is the Phase 5 option.
- **Auth hardening (0.3).** `/ws/live` and `/api/events` take only a single-use ticket from `POST /api/ws-ticket` (30 s, purpose-bound), never `?token=`; the SSE client reconnects by hand with a fresh ticket. Failed logins are counted per IP and per email (10 per 15 min, then 30 s doubling back-off up to 15 min). Supervisors join with a PM-issued invite code (`site_invites`, migration `0002`), and the invite fixes the site; open self-signup stays only in `DEMO_MODE`. A middleware sets CSP, `nosniff`, `Referrer-Policy`, `X-Frame-Options` and `Permissions-Policy`. Photos are accepted by magic bytes only and re-encoded without EXIF (rotated upright first); GPS is kept on the `photos` row as evidence. HEIC is stored as is (no decoder in the image).
- **Eval split (2026-12-06).** `eval/testset/split.json`, seed 20261206, stratified by (lang, intent, variant), 40% dev (54) / 60% test (76). Prompt, VAD and guard tuning uses dev only; reported numbers come from test. With only 76 test cases, n per SNR is smaller than NEXT_PHASE §2.2.7 assumes (130); growing the case set is part of Phase 2.2.
- **Web Push instead of FCM; Scheduler sweep instead of Cloud Tasks (2026-12-06).** Standard VAPID Web Push reaches Chrome/Android/Edge/Firefox through each vendor's push service with no Firebase project, and is what FCM web push uses underneath. Escalation runs as a Cloud Scheduler job every 5 minutes that sweeps pending approvals (stage 0 → remind at 15 min → backup approver at 45 min). It's one job instead of one task per approval, has the same durability, and shares the cron secret with the daily report. Backup approvers get access to escalated approvals only.
