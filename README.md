# AI Munshi

**Speak it on site. It's verified, posted and approved.**

AI Munshi is a real-time, voice-to-voice clerk for Indian construction sites, built on the **Gemini Live API** (`gemini-3.8-live`, native audio) with **Google ADK** on **Google Cloud**. A site supervisor speaks Hindi, Tamil, English, Hinglish or Tanglish over site noise and snaps the delivery challan. Munshi:
- understands mid-sentence corrections and barge-in,
- reads the challan with Gemini Flash,
- runs a **3-way match (spoken qty × challan × open PO)** and the site rules,
- **reads the entry back** and posts the GRN, inventory and ledger entries only after a spoken "haan",
- routes exceptions to the project manager.

Every step is visible in a live action log with latency.

> Build with Google Gemini (YourStory × Google Cloud × Hack2Skill), Problem Statement 2: voice-driven agentic workflow.

**Live demo:** https://munshi-130520644672.us-central1.run.app (`/site` supervisor · `/pm` approvals · `/console` ops console)
**Demo video:** coming soon (recording in progress)

---

## What the judges asked for, and where to see it

| Ask | Where |
|---|---|
| Live Hindi/Tamil **mid-sentence corrections** under loud construction noise | Demo beat 1 + 3; `/console` noise generator with dB meter; corrections struck through on the read-back card |
| **Validate the >95% number-accuracy target** | [`docs/eval-report.md`](docs/eval-report.md): 130-utterance test set × 4 noise levels, streamed through the real live pipeline. Headline: **95.8% first-pass number accuracy at 5–10 dB, 0 false commits** in 520 runs |
| Native audio, sub-second turn-taking | Gemini Live audio-to-audio; latency chip per turn; p50/p95 on the console (measured, includes a deliberate 1 s end-of-sentence pause) |
| Tool calling, multi-step orchestration, HITL, transaction safety | `read_challan → match_delivery → (read-back) → commit_entry → request_approval → PM decision spoken back`; all write tools **BLOCKING** |

## How it works

```mermaid
flowchart LR
  subgraph Field
    S["Supervisor PWA<br/>mic 16 kHz · camera · speaker 24 kHz"]
    P["PM phone<br/>approve / reject"]
  end
  subgraph CR["Cloud Run: one service"]
    WS["/ws/live<br/>ADK run_live bridge"] --> A["ADK agent 'Munshi'<br/>10 BLOCKING tools"]
    A --> D["Domain layer (Python)<br/>rules · 2-phase commit · undo"]
    API["REST + SSE action log"]
  end
  S <-->|audio + JSON| WS
  P <--> API
  A <-->|bidi audio, tool calls| L["Gemini Live<br/>gemini-3.8-live (Vertex)"]
  A --> V["Gemini Flash<br/>challan vision, JSON schema"]
  D --> SQL[("Cloud SQL Postgres<br/>mock ERP, append-only ledgers")]
  API --> FS[("Firestore action_log")]
  D --> PS["Pub/Sub munshi-exceptions"]
  S2[("Cloud Storage photos")]
  A --> S2
```

**The model talks and Python decides.** Gemini extracts and converses. Deterministic, unit-tested Python (`backend/app/domain/`) matches against the PO, evaluates 11 exception rules and returns one `next_action` the agent must follow: `PROCEED | POST_WITH_APPROVAL | CLARIFY | ESCALATE | BLOCK`.

### Transaction safety (nothing is posted without a real "haan")
1. `match_delivery` creates a **draft** and a canonical read-back (challan number digit by digit in the user's language).
2. `commit_entry` succeeds only if **the user's own words**, taken from the server-side input transcript and not just what the model claims, are a clear yes, contain no negation, and **carry no number that conflicts** with the draft. A tap on Confirm also works.
3. Idempotency: one posted GRN per (vendor, challan), so duplicates are **blocked** with the original GRN named.
4. Ledgers are **append-only**: undo (within 2 minutes) writes compensating rows.
5. An independent Hindi/Tamil/English **number-word parser** cross-checks the model's tool arguments against the transcript, with self-corrections handled ("400… nahi nahi, 380"). Sound-alike numbers (13/30, 17/70) are re-asked digit by digit when the PO or challan says the other one.

### Features
- Hindi, Hinglish, Tamil, Tanglish and English in and out; site-context priming (vendors, items, workers, open POs).
- Barge-in with an instant playback flush; push-to-talk fallback for extreme noise.
- Challan photo → Gemini Flash structured JSON (vendor, challan, truck, lines, rates). The photo is read **as soon as it's uploaded**.
- 3-way match + exceptions: shortage, over-rate, duplicate, truck mismatch, item mismatch, excess, no PO, unknown vendor/item, low confidence.
- PM approval in real time with challan photo, vendor reliability and shortage history; the decision is **spoken back** to the supervisor.
- Real-site features:
  - Evidence bundle per GRN (photo, confirmation words, GPS, time).
  - Indian units (brass, unit, ton, bag) and the item inferred from the vendor's open PO.
  - Today's expected deliveries in the greeting.
  - Low-stock warning after posting.
  - ₹ approval limits: small shortages are auto-accepted with a note.
  - Blurry-photo re-ask.
  - "photo le lo" opens the camera hands-free.
  - Haptic outcome patterns.
  - "aaj kya aaya?" daily summary.
- **Confirmation mode for noise:** after a read-back the phone shows two huge HAAN / NAHI buttons (haptic + earcon, mic gain boost); if no answer is heard in 4 s, Munshi asks only "Haan ya nahi?", at most twice.
- **Offline capture:** with no network, `/site` still opens (service worker) and records each entry (voice + challan photo + GPS) on the phone. On reconnect it uploads, Gemini Flash extracts it, the same rules make **drafts**, and Munshi reads them back in the next live session. Nothing recorded offline is posted without a yes.
- **PM alerts with the app closed:** Web Push to the PM on every approval, deep-linked to the card; unanswered approvals are re-notified after 15 min and escalated to a backup approver after 45 min (Cloud Scheduler sweep).
- **Material issue by voice:** "Ramesh mistri ko 30 bag cement diya" → read-back → yes → stock goes down (refused if more than in stock; undo writes a compensating row), so days-of-stock reflects real use.
- **Daily bilingual site report** (English + Hindi/Tamil): numbers from the ledger, prose from Gemini Flash, and every number in the prose checked against the ledger before it is shown.
- **Site isolation and hardening:** every endpoint and the live event stream are scoped to the caller's site; single-use socket tickets; invite-only supervisor signup; Alembic migrations; CI with tests, type checks, dependency audits and a secret scan.
- Ops Console: live action log (every tool call, rule, refused commit, human decision), per-turn latency chart with p50/p95, GRNs, stock, a demo noise generator with a mic dB meter, and a demo checklist.

## Data foundation and "Ask Munshi" (governed analytics, multi-agent)

- **Streaming analytics:** every action-log event goes Pub/Sub → BigQuery subscription → `munshi_raw.events` (no consumer code). The operational ledger is snapshotted into `munshi` with free load jobs, partitioned by day and clustered by site/vendor, with catalog descriptions on every column, and views for vendor scorecard, stock days left, approval history, eval accuracy, latency and cost per transaction.
- **De-identification:** people's names, absent workers, truck plates and accounts are replaced by **Sensitive Data Protection** deterministic tokens before export (joins still work); GPS is coarsened. This is PII de-identification, not a PCI/PHI claim.
- **Access control:** a Pune PM's analyst runs as `analyst-pnq`, which **row-level security** limits to Pune rows; raw transcripts are unreadable to analysts (authorized views only). Verified by impersonation.
- **"Ask Munshi":** a second ADK agent (Gemini Flash) answers PM questions in Hindi or English only through guarded, read-only SQL on that governed data. The voice agent delegates history questions to it without blocking ("main check karta hoon…") and speaks the answer when it arrives. OpenTelemetry spans go to Cloud Trace.

| Measured | Result | Source |
|---|---|---|
| Ask Munshi golden set (40 Q, EN + HI) | **40/40 correct**, incl. cross-site isolation and refusals; p50 6.9 s, p95 19.2 s | [`docs/analyst-eval.md`](docs/analyst-eval.md) |
| BigQuery layout (2.28M synthetic rows, 5 hot queries) | **68.6% fewer bytes billed**; time-bounded queries −84–90%; stock query −82.6% with cluster-only layout | [`docs/bigquery-benchmark.md`](docs/bigquery-benchmark.md) |

## Measured results

From [`docs/eval-report.md`](docs/eval-report.md) and `docs/progress.md`. Numbers are filled in only from real runs.

| Metric | Result |
|---|---|
| Number accuracy, first pass @ 5–10 dB SNR (clean / 0 dB) | **95.8%** (98.5% / 88.5%), 520 noisy runs ([`docs/eval-report.md`](docs/eval-report.md)) |
| Entries completed correctly after read-back @ 5–10 dB (clean) | 90.0–90.8% (99.2%): **below the 95% target in noise**, mostly missed short confirmations |
| False commits (wrong entry posted) | **0 of 520** |
| Voice latency, end of speech → first audio | p50 2.12 s, p95 2.56 s (includes the deliberate 1 s pause) |
| Challan vision (12 photos incl. blurred/rotated) | **12/12** challan no., qty, rate, truck (`eval/vision_eval.py`) |
| Backend tests | **516 passing** (domain, ledger, site isolation, auth and quotas, confirmation guard (192 cases), offline queue, escalation, reconnect, analyst SQL guardrails); frontend resampler tests run in Node |

## Run it

```bash
# prerequisites: gcloud (ADC login), Docker, uv, Node 24
cp .env.example .env                 # project / models / VAD are config, never hardcoded
make db-up && make seed              # Postgres in Docker + demo data (next GRN 1027)
cd frontend && npm ci && npm run build && cd ..
make dev                             # http://localhost:8080  (/site, /pm, /console)
make test                            # domain tests
uv run --project backend python backend/scripts/text_scenario.py   # live agent scenarios (typed)
make eval-quick                      # 20 noisy cases through the live pipeline
make eval-full                       # 130 cases × {clean, 10, 5, 0 dB} → docs/eval-report.md
bash infra/setup.sh && bash infra/db.sh && bash infra/deploy.sh   # GCP
```

Auth uses Vertex AI with Application Default Credentials locally and the `munshi-api` service account on Cloud Run. There are no API keys.

## Repo map

`backend/app/live/ws.py` (live bridge) · `backend/app/agent/` (agent, prompt, tools) · `backend/app/domain/` (numbers, units, matching, rules, ledger) · `frontend/src/` (PWA: AudioWorklets, views) · `eval/` (test set, TTS, noise, runner, report) · `infra/` (setup, db, deploy) · `docs/` (progress log with evidence, decisions, eval report)

## Honest limitations
- The eval audio is synthetic TTS plus generated noise. Real phone recordings from the team will be added (`eval/record/PROMPTS.md`).
- The latency figures include a deliberate 1 s pause so supervisors can finish their sentence (requested in testing).
- Cost per transaction uses **unverified** list prices from the idea deck (`config/pricing.yaml`) × measured tokens.
- **Roadmap, not built:**
  - **Gemini Enterprise office agent.** "Ask Munshi" (a working ADK agent on Gemini Flash over governed BigQuery, on `/pm`) is the functional equivalent today. Publishing it to Gemini Enterprise needs an Agent Engine deployment plus a Gemini Enterprise licence and registration of the agent; neither is done.
  - **Vertex AI Search** over rate contracts and PO PDFs ("explain why" answers). Rule numbers already come from the database, so nothing depends on it.
  - **Looker Studio dashboard.** The curated BigQuery tables and views exist; the dashboard itself does not.
  - **Tally / SAP export.**
  - WhatsApp/SMS fallback for PM alerts.
- Push alerts, escalation and the 19:00 daily report need `infra/scheduler.sh` and `infra/push.sh` to be run once on the live project; until then alerts fall back to the in-app realtime card.

All vendor documents in this repo are fictional samples marked "SAMPLE – NOT A REAL DOCUMENT".
