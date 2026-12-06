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

**Live demo:** https://munshi-130520644672.us-central1.run.app (`/site` supervisor · `/pm` approvals · `/console` ops console)
**Demo video:** to be linked here (script: [`docs/demo-script.md`](docs/demo-script.md))

---

## What the judges asked for, and where to see it

| Ask | Where |
|---|---|
| Live **mid-sentence corrections** under loud construction noise | Demo beat 1 + 3; `/console` noise generator with dB meter; corrections struck through on the read-back card |
| **Validate the >95% number-accuracy target** | [`docs/eval-report.md`](docs/eval-report.md): 76 frozen test utterances (5 language styles) streamed through the real live pipeline in construction noise, 3 seeds. **Qty/challan correct after read-back at 5–10 dB: 91.2% [89.0, 93.1] (n=377): target not met**; first pass 96.3% [94.7, 97.4]; **0 false commits** on synthetic voices. **Real voices** (2 speakers, 118 runs): after read-back 94.9% [91.3, 97.1], first pass 97.5% [94.6, 98.8], **1 false commit** (a spoken correction misheard as "haan" at 5 dB). Why the rest fail: [`docs/failure-analysis.md`](docs/failure-analysis.md). |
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
- **Confirmation mode for noise:** after a read-back the phone shows two huge HAAN / NAHI buttons (haptic + earcon, mic gain boost); if no answer is heard in 4 s, Munshi asks only "Haan ya nahi?", at most twice.
- **Offline capture:** with no network, `/site` still opens (service worker) and records each entry (voice + challan photo + GPS) on the phone. On reconnect it uploads, Gemini Flash extracts it, the same rules make **drafts**, and Munshi reads them back in the next live session. Nothing recorded offline is posted without a yes.
- **PM alerts with the app closed:** Web Push to the PM on every approval, deep-linked to the card; unanswered approvals are re-notified after 15 min and escalated to a backup approver after 45 min (Cloud Scheduler sweep).
- **Material issue by voice:** "Ramesh mistri ko 30 bag cement diya" → read-back → yes → stock goes down (refused if more than in stock; undo writes a compensating row), so days-of-stock reflects real use.
- **Daily bilingual site report** (office language + the site's language): numbers from the ledger, prose from Gemini Flash, and every number in the prose checked against the ledger before it is shown.
- **Site isolation and hardening:** every endpoint and the live event stream are scoped to the caller's site; single-use socket tickets; invite-only supervisor signup; Alembic migrations; CI with tests, type checks, dependency audits and a secret scan.
- Ops Console: live action log (every tool call, rule, refused commit, human decision), per-turn latency chart with p50/p95, GRNs, stock, a demo noise generator with a mic dB meter, and a demo checklist.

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

From [`docs/eval-report.md`](docs/eval-report.md) and `docs/progress.md`. Numbers are filled in only from real runs.

| Metric | Result |
|---|---|
| **Qty/challan correct after read-back @ 5–10 dB** (frozen test split, never tuned on) | **91.2% [89.0, 93.1]** (Wilson 95% CI, n=377, runs `run-20261206-161315-test-final-s0` + `run-20261206-163034-test-final-s1` + `run-20261206-174238-test-final-s2b`): **the >95% target is not met** |
| By noise level, after read-back | 10 dB: 91.4% [88.0, 93.8] · 5 dB: 91.1% [87.9, 93.6] |
| Number accuracy, first pass (before any read-back) | 96.3% [94.7, 97.4] (point estimate above 95%, lower bound below) |
| False commits (wrong entry posted) | **0 of 377** synthetic-voice runs on the test split (and 0 in every dev, barge-in and competing-talker run); **1 of 118** real-voice runs (below) |
| **Real voices** (2 consented speakers, own phones, `/record`; follow-ups synthetic) | After read-back **94.9% [91.3, 97.1]**, first pass 97.5% [94.6, 98.8] (n=118). Recorded in real background noise: 100.0% [94.2, 100.0] (n=31). Quiet clips + construction noise: 89.7% [79.2, 95.2] at both 10 and 5 dB (n=29 each). **1 false commit**: at 5 dB a spoken correction ("Nahi, 42 hai") was transcribed as only "हां" and an attendance entry was committed. [`docs/field-feedback.md`](docs/field-feedback.md) |
| Voice latency, end of speech → first audio | p50 2.29 s, p95 6.38 s. Split (p50): **1.71 s waiting for end of turn** (includes the deliberate 1 s pause), tools 0.01 s, model 0.06 s |
| Why the rest fail | 33 failures in 377: 17 confirmations lost in noise (13 never transcribed, 2 transcribed but no commit, 2 transcribed as something other than yes and correctly refused), 14 wrong numbers (5 misheard by speech recognition, 1 model error, 8 transcript too unclear to tell), 2 clarification loops ([`docs/failure-analysis.md`](docs/failure-analysis.md)). The guard never refused a transcript that was a yes. |
| Trend (dev split, after read-back) | 88.0% (re-ask off) → 91.7% / 86.1% / 88.0% (re-ask variants): differences within noise at n=108; see `docs/progress.md` |
| Barge-in during the read-back (24 cases, 10 dB) | Agent stopped talking in 16/24, stop time p50 1.14 s / p95 1.92 s (**0 under the 400 ms target**); corrected challan committed 18/24 = 75.0% [55.1, 88.0]; 0 false commits |
| Competing talker (second voice saying other numbers, 10 dB, 76 cases) | After read-back **21.1% [15.3, 28.2]**, first pass 68.4% [60.7, 75.3]; 0 false commits. Munshi mostly fails safe (asks again or doesn't commit); a second person speaking numbers nearby is not solved |
| Challan vision (12 photos incl. blurred/rotated) | **12/12** challan no., qty, rate, truck (`eval/vision_eval.py`) |
| Backend tests | **525 passing** (domain, ledger, site isolation, auth and quotas, confirmation guard (192 cases), offline queue, escalation, reconnect, analyst SQL guardrails); frontend resampler tests run in Node |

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

## Integrations (built)
- **Tally Prime / SAP:** `/pm` → Report → download posted GRNs as a Tally XML import (Receipt Note vouchers) or an SAP goods-receipt CSV (movement type 101), payment holds included. The formats follow the documented import layouts; they have not been tested against a live Tally or SAP system.
- **WhatsApp fallback:** when a delivery needs approval, the supervisor's card opens WhatsApp with a pre-filled message to the site PM (reasons, rupees at risk, deep link to the card). No paid messaging API is needed.
- **Explain why with Vertex AI Search:** "kyon approval chahiye?" is answered from the records that decided it (rate contract, PO line, delivery instalment, site limits), and Vertex AI Search finds the matching **clause** in the contract documents (one per vendor plus the site rules, generated from the same data as fictional samples) so Munshi can quote it with its document id. The decision never comes from search; search only finds the text that states the same rule.
- **Looker Studio:** `/pm` → Report → "Open the dashboard in Looker Studio" creates a report over the 7 curated, de-identified BigQuery views (Linking API).
- **Gemini Enterprise path:** Ask Munshi is packaged for Vertex AI Agent Engine (`infra/agent_engine.sh`, one deployment per site under its row-level-secured service account); registering it in Gemini Enterprise is a console step for a licensed admin.
- **Verified costs:** model prices in `config/pricing.yaml` come from the Cloud Billing Catalog API (list prices, 2026-12-06); about ₹3.44 per completed voice entry on the test split.

## Known limits (being closed)
- **Real voices:** the pilot is small (2 speakers, 60 clips) and only the first utterance of each case is a real voice; its 1 false commit came from a correction misheard as "haan". Candidate fix (not built): require the on-screen HAAN tap after two unheard re-asks.
- **Competing talker and barge-in:** another voice saying numbers nearby drops completion to 21%; barge-in stops the agent in about 1.1 s, not under 400 ms.
- **Accuracy target:** 91.2% [89.0, 93.1] after read-back at 5–10 dB on synthetic voices, below the 95% target; 0 false commits there. The failures are confirmations and numbers lost in noise ([`docs/failure-analysis.md`](docs/failure-analysis.md)).
- **Latency:** about 1.7 s of the 2.3 s p50 is the end-of-sentence wait, a deliberate 1 s pause supervisors asked for; the model itself responds in about 0.1 s.
- One Cloud Run instance by design ([`docs/architecture.md`](docs/architecture.md)).

All vendor documents in this repo are fictional samples marked "SAMPLE – NOT A REAL DOCUMENT".
