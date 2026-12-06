# Design decisions

The choices behind AI Munshi, and why. The deployed system is described in [`architecture.md`](architecture.md); security in [`security.md`](security.md).

## Models and the voice loop

- **Live voice:** `gemini-3.8-live` on Vertex AI, `us-central1`. Native audio in and out, function calling, input and output transcription. Thinking and structured output are not supported by the Live model, so all structured extraction is done by a separate Gemini Flash call.
- **Vision and text:** `gemini-3.8-flash` (location `global`, with `us` as an alternate endpoint) with JSON-schema output for challans and truck plates, offline voice notes, the daily report and the analyst. `thinking_level` LOW for latency. Calls retry on 403/429/5xx, alternating endpoints.
- **Model IDs, regions and prices are configuration** (`backend/app/config.py`, env vars, `config/pricing.yaml`), never constants in code. ADK's default live model is older, so `LIVE_MODEL` is always passed explicitly.
- **Audio framing:** 16 kHz 16-bit mono PCM up, 24 kHz down, about 50 ms chunks (the documented 50–100 ms range). Binary WebSocket frames carry audio; JSON frames carry everything else.
- **Turn-taking:** automatic activity detection with start sensitivity HIGH, end sensitivity LOW, 400 ms prefix and a 1000 ms end-of-speech pause (supervisors asked for a moment before Munshi replies). Hold-to-talk disables automatic detection and sends explicit activity start/end, which also makes interruptions instant.
- **Language:** the language code is not pinned, so the model follows code-switching; the system instruction steers replies into the speaker's style.
- **Long sessions:** transparent session resumption and context-window compression; on a network drop or a clean end of the model stream, the server resumes with the saved handle while the phone stays connected.

## Transaction safety: "the model talks, Python decides"

- **Every verify and write tool is `BLOCKING`**, set explicitly on each ADK `FunctionTool`, so the model can't say "saved" before the result arrives. Async-generator tools (always non-blocking) are never used for writes.
- **Deterministic rules** (`backend/app/domain/rules.py`) return one `next_action` (`PROCEED | POST_WITH_APPROVAL | CLARIFY | ESCALATE | BLOCK`) that the agent must follow; the model never decides whether a rule passed.
- **Commit guard:** `commit_entry` posts only if the user's own transcript (from the server, not the model's account of it) is a clear yes with no negation and no conflicting number, or the user tapped the confirm button after a fresh read-back. 192 table-driven cases cover it.
- **Drafts first.** `match_delivery` creates the draft directly when it is postable, saving one tool round-trip. Several deliveries in one utterance become a basket of drafts confirmed with one yes. A new match with the same vendor and challan replaces its draft (a correction).
- **Append-only ledgers.** Undo (2 minutes, any entry type) writes compensating rows. GRN numbers come from an atomic counter.
- **Shortages post immediately** for the quantity received, and the shortage goes to the PM as an approval. Work on site isn't blocked waiting for a decision.
- **Number handling:** an independent parser for digits, Hindi and Tamil number words and colloquial forms ("dedh sau", "sava", "paune") cross-checks the tool arguments; approximate quantities ("lagbhag 400") are re-asked, never posted. Sound-alike numbers (13/30, 17/70) are re-asked digit by digit when the PO or the challan says the other one.

## Data model

- **Users** (supervisor, PM, accounts, admin) with a site. Every GRN, approval, decision and audit row records who did it.
- **GRN header and lines**, so one challan can carry several items.
- **PO schedules** with dated instalments: one truck closes one instalment, and a shortfall is a separate claim through the approval. A second truck the same day with a new challan is a normal delivery.
- **Duplicates:** same vendor and challan is blocked, naming the original GRN. The same vendor, item, quantity and truck within 24 hours under a new challan is a **suspected duplicate** sent to the PM (a re-billing pattern). A reused photo is flagged too.
- **Approvals** carry reasons, value at risk, decider, time and note; **audit events** are the durable business trail.
- **Stock** is opening + receipts − site issues from the append-only inventory ledger; days left use the last 14 days of issues.
- **Schema** is managed by Alembic migrations; the container runs them on start. Outside demo mode the app never drops tables and refuses to start if the database isn't at the migration head.

## Live updates, alerts and escalation

- **Server-Sent Events** fan out the action log to the console and PM screens, filtered per site; Firestore keeps a durable copy of the action log.
- **One origin:** the PWA, REST API and WebSocket are served by one Cloud Run service (a static host can't proxy WebSockets).
- **Web Push (VAPID)** reaches the PM with the app closed, on Chrome, Android, Edge and Firefox, with no extra SDK.
- **Escalation** is one Cloud Scheduler job every 5 minutes that sweeps pending approvals: a reminder at 15 minutes, a backup approver at 45. Backup approvers can open escalated approvals only.
- **One Cloud Run instance** on purpose: live sessions, the event bus and the approval fan-out live in process memory. The path to more instances is Pub/Sub (or Firestore listeners) for fan-out and a shared store for locks and tickets.

## Accounts, limits and scope

- Email and password (scrypt), signed bearer tokens; the signing secret, PM signup code and demo PIN live in Secret Manager.
- The WebSocket and SSE streams accept only a **single-use, 30-second ticket**, so tokens never appear in URLs.
- Supervisors join with a PM-issued **invite code** that fixes their site.
- **Per-user AI limits:** daily voice minutes by role, daily tokens per user and a project-wide ceiling, one live session per user, a 10-minute session cap with a spoken warning, an idle close after 150 s without speech, and daily photo reads.
- **Scope guard in two layers:** the prompt refuses non-site requests, and an independent relevance check ends a session after three off-topic turns.

## Analytics and "Ask Munshi"

- **Streaming:** action-log events go Pub/Sub → BigQuery subscription (no consumer code). The operational ledger is snapshotted into a curated dataset with free load jobs.
- **De-identification:** Sensitive Data Protection deterministic tokens replace names, absent workers, truck plates and account emails before export, so joins still work; GPS is coarsened to about 1 km.
- **Access control:** raw events (with transcripts) are readable only through authorized views. Per-site analyst service accounts have row-level security, verified by impersonation.
- **Layout from a benchmark** ([`bigquery-benchmark.md`](bigquery-benchmark.md)): partition and cluster for time-bounded queries; cluster-only for the all-history stock sum.
- **Ask Munshi** is a second ADK agent that answers PM questions only through guarded, read-only SQL (SELECT only, one statement, curated dataset, enforced LIMIT and a bytes cap), running as the PM's site analyst account. The voice agent delegates history questions to it without blocking and speaks the answer when it arrives. 40/40 on the golden set ([`analyst-eval.md`](analyst-eval.md)).
- **Tracing:** OpenTelemetry spans for every live tool call and analyst query go to Cloud Trace.

## Evaluation

- A **frozen split** (`eval/testset/split.json`, seed 20261206): 54 dev cases for tuning, 76 test cases used only for reported numbers.
- Every clip is streamed in real time through the same `/ws/live` path, VAD settings and tools as production, with construction noise that keeps playing after the speech.
- Results are reported with Wilson 95% confidence intervals ([`eval-report.md`](eval-report.md)), and a CI check keeps the README's figures in line with the report.
