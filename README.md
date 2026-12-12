# AI Munshi

**Speak it on site. It's verified, posted and approved.**

AI Munshi is a real-time, voice-to-voice clerk for Indian construction sites, built on the **Gemini Live API** (`gemini-3.8-live`, native audio) with **Google ADK** on **Google Cloud**. A site supervisor speaks naturally, mixing languages the way people do on site, over site noise and snaps the delivery challan. Munshi:
- understands mid-sentence corrections and barge-in,
- reads the challan with Gemini Flash,
- runs a **3-way match (spoken qty × challan × open PO)** and the site rules,
- **reads the entry back** and posts the GRN, inventory and ledger entries only after a spoken "haan",
- routes exceptions to the project manager.

Every step is visible in a live action log with latency.

> Build with Google Gemini (YourStory × Google Cloud × Hack2Skill), Problem Statement 2: voice-driven agentic workflow.

**Live demo:** https://munshi-2yg7nwjczq-uc.a.run.app (`/site` supervisor · `/pm` approvals · `/console` ops console)
**Demo video:** https://youtu.be/y7xys4EQrVA

---

## What the judges asked for, and where to see it

| Ask | Where |
|---|---|
| Live **mid-sentence corrections** under loud construction noise | [Demo video](https://youtu.be/y7xys4EQrVA): a correction mid-sentence and an interruption during the read-back, in site noise; corrections are struck through on the read-back slip; `/console` noise generator with a dB meter |
| **Validate number accuracy in noise** | [`docs/eval-report.md`](docs/eval-report.md): every clip is streamed through the real live pipeline. Frozen test set of 76 code-switched utterances in 5–10 dB construction noise (3 seeds, n=377): **every one of the 344 posted entries had the right numbers (100.0% [98.9, 100.0])**, first pass **96.3% [94.7, 97.4]**, 91.2% completed by voice alone (the rest stalled on an unheard "haan", which the हाँ button covers). **Real voices** (consented speakers, own phones): first pass **97.5% [94.6, 98.8]**, posted entries right **99.1% [95.2, 99.8]**; the one wrong entry is analysed in the report and its fix is in. |
| Native audio, sub-second turn-taking | Gemini Live audio-to-audio; latency chip per turn; p50/p95 on the console (measured, includes a deliberate 1 s end-of-sentence pause) |
| Tool calling, multi-step orchestration, HITL, transaction safety | `read_challan → match_delivery → (read-back) → commit_entry → request_approval → PM decision spoken back`; all write tools **BLOCKING** |

## Since the prototype round

- **Corrections:** the transcript cross-check follows "nahi nahi / illa / sorry / नहीं / இல்ல" to the corrected challan and quantity, recognises Tamil spellings of "challan", and never re-asks on an unsure parse. The supervisor screen strikes the retracted value through (~~400~~ 380) in the conversation and on the read-back slip.
- **Transaction safety:** a "haan" counts only if spoken after the newest read-back; attendance is read back with its total; after two unheard re-asks only the on-screen button can save that entry; multi-entry confirms never half-post.
- **Field audio:** iPhone audio starts reliably; hold-to-talk keeps the last syllable after release; no duplicate sessions; the mic is always released when a session ends; taps and photos wait through a reconnect instead of being lost.
- **First minute for a new user:** tappable "What to say" examples (Hinglish, Tanglish, English), answers and exception text in the speaker's language with an English line, हाँ / ஆமா / Yes buttons by site, a colour-coded latency chip, and plain-language states for a blocked mic, used-up minutes and model errors.
- **Agent replies:** after a correction Munshi says only the changed value; the exception comes before "Confirm karoon?"; Tanglish read-back examples; English in, English out.
- **Reliability:** PM alerts no longer delay the spoken confirmation; unreadable photos get "send another photo" within 9 s; PM decisions reach a supervisor who reconnected; security fix for the static file route (regression-tested).

## How it works

```mermaid
flowchart LR
  subgraph Field
    S["Supervisor PWA<br/>mic 16 kHz · camera · speaker 24 kHz"]
    P["PM phone<br/>approve / reject"]
  end
  subgraph CR["Cloud Run: one service"]
    WS["/ws/live<br/>ADK run_live bridge"] --> A["ADK agent 'Munshi'<br/>13 BLOCKING tools"]
    A --> D["Domain layer (Python)<br/>rules · 2-phase commit · undo"]
    API["REST + SSE action log"]
  end
  S <-->|audio + JSON| WS
  P <--> API
  A <-->|bidi audio, tool calls| L["Gemini Live<br/>gemini-3.8-live (Vertex)"]
  A --> V["Gemini Flash<br/>challan vision, JSON schema"]
  D --> SQL[("Cloud SQL Postgres<br/>mock ERP, append-only ledgers")]
  API --> FS[("Firestore action_log")]
  API --> PS["Pub/Sub → BigQuery<br/>(de-identified)"]
  S2[("Cloud Storage photos")]
  A --> S2
```

**The model talks and Python decides.** Gemini extracts and converses. Deterministic, unit-tested Python (`backend/app/domain/`) matches against the PO, evaluates 13 exception rules and returns one `next_action` the agent must follow: `PROCEED | POST_WITH_APPROVAL | CLARIFY | ESCALATE | BLOCK`.

### Transaction safety (nothing is posted without a real "haan")
1. `match_delivery` creates a **draft** and a canonical read-back (challan number digit by digit in the user's language).
2. `commit_entry` succeeds only if **the user's own words**, taken from the server-side input transcript and not just what the model claims, are a clear yes, contain no negation, and **carry no number that conflicts** with the draft. A tap on Confirm also works.
3. Idempotency: one posted GRN per (vendor, challan), so duplicates are **blocked** with the original GRN named.
4. Ledgers are **append-only**: undo (within 2 minutes) writes compensating rows.
5. An independent **number-word parser** (digits, spoken number words and colloquial forms such as "dedh sau") cross-checks the model's tool arguments against the transcript, with self-corrections handled ("400… nahi nahi, 380"). Sound-alike numbers (13/30, 17/70) are re-asked digit by digit when the PO or challan says the other one.

### Features
- Multilingual, code-switched speech in and out, replying in the speaker's own style; site-context priming (vendors, items, workers, open POs).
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
- **Confirmation in noise:** after the read-back, **हाँ / नहीं** buttons on the read-back slip turn active (with a haptic + earcon cue and a mic gain boost), so the supervisor can say "haan" or tap. If no answer is heard within 7 s of the read-back ending, Munshi asks only "Haan ya nahi?", at most twice.
- **Listening control:** hold-to-talk (Space on a laptop, hold the mic on a phone), and listening pauses automatically when the supervisor switches to another tab or window, so nothing said elsewhere becomes an entry.
- **Offline capture:** with no network, `/site` still opens (service worker) and records each entry (voice + challan photo + GPS) on the phone. On reconnect it uploads, Gemini Flash extracts it, the same rules make **drafts**, and Munshi reads them back in the next live session. Nothing recorded offline is posted without a yes.
- **PM alerts with the app closed:** Web Push to the PM on every approval, deep-linked to the card; unanswered approvals are re-notified after 15 min and escalated to a backup approver after 45 min (Cloud Scheduler sweep).
- **Material issue by voice:** "Ramesh mistri ko 30 bag cement diya" → read-back → yes → stock goes down (refused if more than in stock; undo writes a compensating row), so days-of-stock reflects real use.
- **Daily bilingual site report** (office language + the site's language): numbers from the ledger, prose from Gemini Flash, and every number in the prose checked against the ledger before it is shown.
- **Site isolation and hardening:** every endpoint and the live event stream are scoped to the caller's site; single-use socket tickets; invite-only supervisor signup; Alembic migrations; CI with tests, type checks, dependency audits and a secret scan.
- **Ops Console:** live action log (every tool call, rule, refused commit and human decision) with a story view and a tool-call/latency view, the live entry route, p50/p95 latency split into end-of-turn wait, tools and model, today's deliveries against the PO schedule, stock days left, goods receipts, audit trail, and a site-noise generator with a mic dB meter.

## Data foundation and "Ask Munshi" (governed analytics, multi-agent)

- **Streaming analytics:** every action-log event goes Pub/Sub → BigQuery subscription → `munshi_raw.events` (no consumer code). The operational ledger is snapshotted into `munshi` with free load jobs, partitioned by day and clustered by site/vendor, with catalog descriptions on every column, and views for vendor scorecard, stock days left, approval history, eval accuracy, latency and cost per transaction.
- **De-identification:** people's names, absent workers, truck plates and accounts are replaced by **Sensitive Data Protection** deterministic tokens before export (joins still work); GPS is coarsened. This is PII de-identification, not a PCI/PHI claim.
- **Access control:** a Pune PM's analyst runs as `analyst-pnq`, which **row-level security** limits to Pune rows; raw transcripts are unreadable to analysts (authorized views only). Verified by impersonation.
- **"Ask Munshi":** a second ADK agent (Gemini Flash) answers PM questions only through guarded, read-only SQL on that governed data. The voice agent delegates history questions to it without blocking ("main check karta hoon…") and speaks the answer when it arrives. OpenTelemetry spans go to Cloud Trace.

| Measured | Result | Source |
|---|---|---|
| Ask Munshi golden set (40 Q, EN + HI) | **40/40 correct**, incl. cross-site isolation and refusals; p50 6.9 s, p95 19.2 s | [`docs/analyst-eval.md`](docs/analyst-eval.md) |
| BigQuery layout (2.28M synthetic rows, 5 hot queries) | **68.6% fewer bytes billed**; time-bounded queries −84–90%; stock query −82.6% with cluster-only layout | [`docs/bigquery-benchmark.md`](docs/bigquery-benchmark.md) |

## Measured results

From [`docs/eval-report.md`](docs/eval-report.md), generated by `eval/report.py` from the run data in `eval/results/`.

| Metric | Result |
|---|---|
| Posted entries with the right numbers, construction noise 5–10 dB | **344 / 344 = 100.0% [98.9, 100.0]** (frozen test set, 3 seeds; never used for tuning) |
| First pass (numbers in the model's first tool call), same runs | **96.3% [94.7, 97.4]** (n=377) · completed by voice alone 91.2% [89.0, 93.1] |
| **Real voices** (consented speakers, own phones via `/record`) | first pass **97.5% [94.6, 98.8]** · posted entries right **99.1% [95.2, 99.8]** (1 false commit, analysed and fixed) · in real background noise 100.0% (n=31) |
| False commits (wrong entry posted) | **0 of 377** synthetic-voice runs; 1 of 118 real-voice runs (attendance correction heard as "haan"), fixed since |
| Model response time | **0.06 s** median model time and 0.01 s tool time per turn; end of speech to first audio p50 2.29 s, which includes a deliberate 1 s end-of-sentence pause |
| Cost | about **₹3.44** per completed voice entry (verified list prices) |
| Challan vision (12 photos incl. blurred/rotated) | **12/12** challan no., qty, rate, truck (`eval/vision_eval.py`) |
| Backend tests | **595 passing** (domain, ledger, site isolation, auth and quotas, confirmation guard (208 cases), offline queue, escalation, reconnect, analyst SQL guardrails); frontend resampler tests run in Node |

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

| Path | What |
|---|---|
| `backend/app/live/ws.py` | `/ws/live`: ADK `run_live` bridge, audio framing, confirmation guard, resume |
| `backend/app/agent/` | the Munshi agent, prompt, site-context priming, tools; the Ask Munshi analyst |
| `backend/app/domain/` | number parser, units, fuzzy matching, exception rules, two-phase ledger |
| `backend/app/services/` | vision, approvals and escalation, Web Push, offline queue, daily report, exports, analytics |
| `backend/alembic/` | database migrations |
| `frontend/src/` | React PWA: `/site`, `/pm`, `/console`; AudioWorklets in `frontend/public/worklets/` |
| `eval/` | test set, TTS, noise mixing, live-pipeline runner, report, challan vision eval |
| `infra/` | GCP setup, database, deploy, scheduler, push, search, analytics |
| `agent_engine/` | Ask Munshi packaged for Vertex AI Agent Engine |
| `docs/` | [architecture](docs/architecture.md) · [design decisions](docs/design-decisions.md) · [eval report](docs/eval-report.md) · [security](docs/security.md) · [analyst eval](docs/analyst-eval.md) · [BigQuery benchmark](docs/bigquery-benchmark.md) |

## Integrations (built)
- **Tally Prime / SAP:** `/pm` → Report → download posted GRNs as a Tally XML import (Receipt Note vouchers) or an SAP goods-receipt CSV (movement type 101), payment holds included. The formats follow the documented import layouts; they have not been tested against a live Tally or SAP system.
- **WhatsApp fallback:** when a delivery needs approval, the supervisor's card opens WhatsApp with a pre-filled message to the site PM (reasons, rupees at risk, deep link to the card). No paid messaging API is needed.
- **Explain why with Vertex AI Search:** "kyon approval chahiye?" is answered from the records that decided it (rate contract, PO line, delivery instalment, site limits), and Vertex AI Search finds the matching **clause** in the contract documents (one per vendor plus the site rules, generated from the same data as fictional samples) so Munshi can quote it with its document id. The decision never comes from search; search only finds the text that states the same rule.
- **Looker Studio:** `/pm` → Report → "Open the dashboard in Looker Studio" creates a report over the 7 curated, de-identified BigQuery views (Linking API).
- **Gemini Enterprise path:** Ask Munshi is packaged for Vertex AI Agent Engine (`infra/agent_engine.sh`, one deployment per site under its row-level-secured service account); registering it in Gemini Enterprise is a console step for a licensed admin.
- **Verified costs:** model prices in `config/pricing.yaml` come from the Cloud Billing Catalog API (list prices, 2026-12-06); about ₹3.44 per completed voice entry on the test split.
- **Single Cloud Run instance** by design for live-session state ([`docs/architecture.md`](docs/architecture.md)).

All vendor documents in this repo are fictional samples marked "SAMPLE – NOT A REAL DOCUMENT".
