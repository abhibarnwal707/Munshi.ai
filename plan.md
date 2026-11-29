# AI Munshi: Build Plan

> Status: **APPROVED (2026-11-29).** Deadline: **3 days, so submission is ~2026-12-02.**
> Sources: `AI_Munshi_Idea_Submission.pdf` (shortlisted deck) and `CLAUDE.md` (build spec). This plan overrides CLAUDE.md where the 3-day deadline forces a cut. Each cut is logged in `docs/decisions.md`.

---

## 0. Decisions locked

| Item | Decision |
|---|---|
| GCP project | `munshi-ai-516211` |
| Region | `us-central1` (cheapest; also a listed `gemini-3.8-live` location) |
| Budget | **₹9,000** (assumed INR). Your alert is at ₹6,000. I'll add 50/80/100% alerts too. Target spend for the build is **under ₹3,000**. |
| Languages | **Hindi, English, Tamil**, plus the mixes Hinglish and Tanglish (from the feedback and the deck) |
| Shortage flow | **Post the received qty immediately** (GRN + inventory), then send the shortage exception to the PM. Approve means the shortage is accepted with a note. Reject means the vendor bill is put on hold and the supervisor is told. Matches the deck's dialogue. |
| Improvements A–G | All approved (§2) |
| Gemini Enterprise | "Probably have access". This is a COULD and only gets touched if day 3 has slack. |
| Git | I commit and push to this repo. **No co-author or Claude attribution lines** in commits. |

### Prerequisites you need to do (about 10 min, before I can touch GCP)
`gcloud` is not installed on this Mac. Please run:
```
brew install --cask google-cloud-sdk
gcloud auth login
gcloud auth application-default login
gcloud config set project munshi-ai-516211
```
Docker, `uv` and Node 24 are already present. `uv` will fetch Python 3.12.

---

## 1. What we're building (one paragraph)

A **real-time voice-to-voice agent** on **Gemini Live (native audio)** for Indian construction sites. A supervisor speaks Hindi, Tamil, Hinglish or Tanglish over site noise and snaps a challan photo. Munshi handles mid-sentence corrections and barge-in, reads the challan with Gemini Flash, runs a **3-way match (spoken × challan × open PO)**, applies deterministic rules, **reads the entry back and waits for "haan"**, posts GRN, inventory and ledger entries, routes exceptions to the **PM**, and supports a **2-minute undo**. Every step appears in a **live action log with latency**.

**What the judges asked for:** live Hindi/Tamil corrections under loud noise, and **validating the >95% number-accuracy target**. These outrank everything else.

---

## 2. Strategy

1. **De-risk on day 1, morning:** check access to `gemini-3.8-live`, ADK `run_live`, BLOCKING tools and barge-in before building anything else.
2. **The model talks and Python decides and writes.** Rules, matching and the ledger are pure, tested Python.
3. **One deployable service.** FastAPI on Cloud Run serves the API, the `/ws/live` WebSocket **and** the built React app from the same origin. That means no CORS, no WebSocket proxy issues and one deploy.
4. **Make the demo deterministic.** `make demo-reset` restores the seed data, and a demo checklist runs before each take.
5. **Measure, don't claim.** The eval harness is built in parallel from day 1.

### Approved improvements
- **A. The commit guard checks the server-side input transcript** (or a tapped Confirm). It never trusts only the model's `confirmation_text`. The model can't fake a "haan".
- **B. Text-mode scenario tests** of the agent's tool sequence. Cheap and deterministic.
- **C. Action-log sub-steps use the deck's names** (`lookup_vendor`, `match_po`, `check_duplicate`, `check_rate_policy`, `create_grn`, `update_inventory`, `request_approval`).
- **D. Client-side energy-VAD end-of-speech timestamp** drives the latency chip.
- **E. `make demo-reset`** plus a demo-checklist panel on the console.
- **F. Real acoustic noise** played through a speaker near the phone, with a dB meter.
- **G. Correction diff in the transcript** ("~~400~~ 380", "~~4471~~ 4417").

---

## 3. Product features from real site use (new)

These come from how a site store actually runs, beyond the deck. I picked the ones that are **cheap to build and visibly valuable**. The rest are roadmap.

### Shipping in the 3 days (cheap, high-signal)
| # | Feature | Real-world problem it solves | Cost |
|---|---|---|---|
| F1 | **Evidence bundle per GRN**: challan photo + transcript of the confirmation turn + timestamp + **GPS geotag** + who confirmed | Vendor disputes ("we delivered 400") and fake entries made away from site. One tap shows the proof. | Low |
| F2 | **Indian site units + conversion**: *brass* (100 cft) for sand and aggregate, *ton ↔ kg* for TMT, *bag* = 50 kg for cement | Supervisors say "2 brass reti" and "1.5 ton sariya". POs are in cft or kg. A mismatch here is a classic source of leakage. | Low (domain) |
| F3 | **Expected-deliveries greeting**: on session start, "Aaj 2 delivery expected: Ambuja cement, Tata TMT" | The agent knows what is due. That improves recognition and lets the supervisor check the gate list. | Low |
| F4 | **Stock-low nudge after posting**: "Cement ab 3 din ka bacha hai" (from the average daily consumption in the seed) | Work stoppages from running out of material. This is the store's biggest real pain after leakage. | Low |
| F5 | **Approval thresholds in ₹ (delegation of authority)**: a shortage under ₹X is auto-accepted with a note, above ₹X it goes to the PM. Config-driven. | PMs get alert fatigue. Real firms have approval limits. Shows "humans only where judgement is needed". | Low (rules) |
| F6 | **Challan photo quality check**: Flash returns legibility. Blur or glare → "Photo saaf nahi hai, dobara lo" | Bad photos are the norm on site. Re-asking up front beats failing silently. | Low |
| F7 | **Voice-triggered camera**: "photo le lo" opens the camera, so hands stay free | Gloves and full hands. Fewer taps. | Low |
| F8 | **Haptic + earcon feedback**: a distinct vibration and tone for *posted*, *needs PM* and *blocked* | In 90 dB noise the supervisor may not hear or read the reply. The phone buzz says it. | Very low |
| F9 | **"Aaj kya kya aaya?" voice summary** (`today_summary` tool): deliveries, exceptions and attendance for the day, spoken in the user's language | Shift handover and the evening call with the PM. Partly covers the bonus "transform for another audience" criterion. | Low |
| F10 | **Confusable-number guard**: pairs like *tees/terah* (30/13), *sattar/satrah* (70/17), *pachaas/pachees*, and Tamil *muppadhu/padhimoonu*, trigger a targeted digit-wise re-ask if the transcript, the photo and the PO disagree | This is exactly where noise breaks numbers. Directly supports the >95% claim. | Low (rules + parser) |

### Roadmap (on a README slide, not built)
- Multi-line challans (cement + steel on one truck): partly supported if time allows.
- WhatsApp GRN receipt to the vendor and the PM.
- Phone-call (IVR) channel for supervisors without smartphones.
- Labour wage computation from attendance × rates. Driver OTP / e-sign at the gate.
- Tally / SAP posting connectors. Telugu, Marathi and Bengali.
- Full offline queue + batch sync (P9 in CLAUDE.md, see §6).

---

## 4. Architecture (3-day version)

```
Phone PWA (/site) ─┐                         ┌─▶ gemini-3.8-live (Vertex, us-central1)  [BLOCKING tools, transcription]
PM phone (/pm) ────┼─ HTTPS + WSS (same ─▶ Cloud Run "munshi" ──┼─▶ Gemini Flash (challan/truck vision, JSON schema; daily summary)
Laptop (/console) ─┘   origin)            FastAPI + ADK run_live │
                                          + static React build   ├─▶ Cloud SQL Postgres (mock ERP, append-only ledgers)
                                          + SSE event bus ───────┤   (local: Docker Postgres)
                                                                 ├─▶ Firestore (action_log, sessions, approvals: durable copy)
                                                                 ├─▶ Pub/Sub munshi-exceptions → push to /api/approvals/pubsub → PM
                                                                 ├─▶ Cloud Storage (photos, eval audio)
                                                                 └─▶ BigQuery (turn_metrics, entries, eval_results)
```

**Changes from CLAUDE.md for the 3 days** (logged in `docs/decisions.md`):
- **Live UI updates use a backend SSE fan-out** instead of Firestore client listeners. That avoids Firebase web config and security rules. Firestore stays as the durable action-log store.
- **Same-origin serving from Cloud Run** instead of Firebase Hosting, because Hosting can't proxy WebSockets.
- **FCM web push → COULD.** The PM view updates in realtime over SSE, with a browser notification plus sound while the tab is open. That is enough for a two-device demo.
- **Cloud Workflows escalation, Looker Studio, Vertex AI Search, Agent Engine → cut or last.** KPIs live on the console. BigQuery tables still get written.

---

## 5. Repo layout

```
Munshi.ai/
├── CLAUDE.md  plan.md  README.md  Makefile  .env.example  .gitignore  docker-compose.yml  Dockerfile
├── backend/   pyproject.toml · app/{main,config}.py · live/ws.py · api/ · agent/{munshi,prompts,context}.py, tools/
│              domain/{models,rules,ledger,matching,numbers,units}.py · services/{vision,approvals,action_log,events,metrics}.py
│              db/{alembic,seed} · scripts/smoke_live.py · tests/
├── frontend/  React+Vite+TS+Tailwind · routes /site /pm /console · src/audio/{capture,playback}.worklet.ts · src/i18n/{hi,ta,en}.json
├── eval/      testset/cases.jsonl · record/ (prompt sheet) · tts_gen.py · noise/{fetch.sh,LICENSES.md} · mix_noise.py · run_eval.py · report.py
├── infra/     setup.sh · budget.sh · deploy.sh
└── docs/      progress.md · decisions.md · demo-script.md · eval-report.md (generated)
```

---

## 6. The 3-day schedule

Each block ends with a commit and push and a progress entry with evidence. ⏱ = rough hours.

### Day 1 (Sun 29 Nov): spine: model access, voice loop, domain

| # | Block | ⏱ | Done when |
|---|---|---|---|
| 1.1 | **P0 skeleton**: move CLAUDE.md in, `.gitignore`, `.env.example`, docs stubs, Makefile, docker-compose (Postgres) | 0.5 | pushed |
| 1.2 | **Verify current docs**: Live API, ADK streaming, `bidi-demo`, `gemini-3.8-live` page. Record model IDs, BLOCKING syntax, transcription, VAD, resumption and audio formats in `decisions.md` | 1 | decisions.md filled |
| 1.3 | **GCP setup** (`infra/setup.sh`, needs your gcloud login): enable APIs, SA, bucket, Firestore, Pub/Sub, BQ dataset, budget alerts | 1 | script ran |
| 1.4 | **Smoke test** `gemini-3.8-live`: text in → WAV out. Developer API fallback if Vertex access fails | 0.5 | WAV saved ✅ **check-in with you** |
| 1.5 | **Domain**: schema + seed (Pune Tower B, Chennai Tower C, demo fixtures), `rules.py` (all exception types + F5 + F10), `ledger.py` (2-phase, undo, idempotency, shortage-posts-immediately), `matching.py`, `numbers.py` (hi + ta), `units.py` (F2). Table-driven pytest | 4 | pytest green, ≥90% domain coverage |
| 1.6 | **Voice loop**: `/ws/live` ↔ ADK `run_live`, AudioWorklet 16k capture / 24k playback, flush on interrupt, latency chip (D) | 3 | Hinglish chat with barge-in, latency shown |
| ‖ | **You and the team, in parallel:** record eval prompts on phones (I'll hand you the prompt sheet in block 1.1) | | |

### Day 2 (Mon 30 Nov): the agent does real work end to end

| # | Block | ⏱ | Done when |
|---|---|---|---|
| 2.1 | **Agent tools** (BLOCKING) + action-log sub-steps (C) + site-context priming + expected deliveries (F3) + prompt v1 + commit guard (A) | 3 | beat 1 by voice without a photo |
| 2.2 | **Text-mode scenario tests (B)**: nahi → no post, 400→380, duplicate → BLOCK, unknown vendor → CLARIFY, shortage → posted + approval | 1 | tests green |
| 2.3 | **Vision**: mock challan generator (fictional vendors), photo upload → GCS, `read_challan` / `read_truck_plate`, quality check (F6), voice camera (F7) | 2.5 | challan parsed; mismatch → CLARIFY |
| 2.4 | **PM loop**: Pub/Sub → approval → `/pm` realtime cards (photo, vendor-reliability note, evidence F1) → decision → agent speaks the outcome | 2.5 | beat 2 on two devices |
| 2.5 | **Tamil attendance** `mark_attendance` + Chennai roster, F9 `today_summary`, F4 stock nudge, F8 haptics | 2 | beat 3 by voice |
| 2.6 | **First deploy** to Cloud Run (same-origin), tested from a phone | 1 | phone over HTTPS works |

### Day 3 (Tue 1 Dec): prove it, show it, ship it (submission ~2 Dec)

| # | Block | ⏱ | Done when |
|---|---|---|---|
| 3.1 | **Ops Console**: action log, latency p50/p95, ledgers, KPI tiles, cost per transaction, noise player + dB meter (F), demo checklist (E), correction diff (G) | 3 | every event on screen in under 1 s |
| 3.2 | **Eval**: TTS clips (hi-IN / ta-IN / en-IN) + team recordings → noise mix at 20/10/5/0 dB → `run_eval.py` through the live pipeline → `eval-report.md` + BQ. `make eval-quick` / `eval-full` | 4 (runs in the background while 3.1 is built) | report generated |
| 3.3 | **Iterate** on prompt, VAD and priming using the eval-quick numbers. Re-run the full eval | 1.5 | trend recorded |
| 3.4 | **Harden**: error UX in hi/ta/en, `gitleaks`, README (architecture, metrics, eval, features, roadmap) | 1.5 | README done |
| 3.5 | **Rehearse + record** the demo + a backup take (you record, I support) | 2 | video |

**Cut order if we slip:** FCM push → BigQuery export (keep the local metrics) → F9/F4 → truck-plate check → Tamil attendance becomes a simpler Tanglish delivery. **Never cut:** barge-in/correction, read-back + commit guard, 3-way match + shortage/duplicate/over-rate, PM approval, Tamil beat, eval report.

---

## 7. Eval design (the validation the judges asked for)

- **Test set:** about 120 cases = 40 Hindi/Hinglish deliveries (incl. 15 mid-sentence corrections) + 30 Tamil/Tanglish (deliveries + attendance) + 20 English + 30 F10 confusable-number cases. Ground truth includes qty, uom, challan_no, vendor, item and counts.
- **Audio:** Cloud TTS (several voices per language, speaking-rate jitter) + **real team recordings** (aim for at least 30, reported separately because they are what's most credible).
- **Noise:** CC0 construction noise (mixer, grinder, jackhammer, truck beeper, crowd), recorded in `LICENSES.md`, at SNR 20 / 10 / 5 / 0 dB.
- **Runner:** real-time streaming through the same `/ws/live` path and VAD config. Captures tool-call args. Simulated user correction clip after a wrong read-back.
- **Reported metrics** by language × SNR: first-pass number accuracy, **after-read-back accuracy (target >95%)**, **false commits (must be 0)**, completion, clarification rate, latency p50/p95, cost per transaction. Shortfalls are reported honestly, with the iteration trend.
- **Spend control:** eval-quick (20 cases) for iteration, eval-full roughly once or twice. Estimated well under ₹1,000 in total.

---

## 8. Demo script (3–4 min, phone left + console right, real noise audible)

1. Hook (15 s): "everything you see is live".
2. Hinglish delivery under noise: "400 bag… nahi nahi, 380", photo, barge-in "ruko, challan 4417 hai", digit-wise re-read, "haan". The phone buzzes and the GRN is posted.
3. Shortage of 20 bags → PM phone gets the card with evidence → Approve → the agent speaks the outcome. The stock nudge plays.
4. Tanglish attendance: "Inniki 23 workers vandhaanga, 4 mason, Murugan leave".
5. Duplicate challan blocked, then "last entry undo karo" → compensating entries appear in the ledger.
6. Numbers: latency p50/p95, the eval matrix, cost per transaction, "aaj kya aaya" summary.

---

## 9. Risks

| Risk | Mitigation |
|---|---|
| `gemini-3.8-live` not accessible on Vertex | Smoke test in the first hours; Developer API fallback behind config; tell you immediately |
| Model says "ho gaya" before the tool returns | BLOCKING on all verify/write tools + prompt rule + commit guard (A) + a test |
| Noise or echo causes self-barge-in | AEC/NS constraints, tuned VAD, push-to-talk toggle, earphones backup |
| 3-day crunch | Single service, SSE instead of Firestore listeners, cut order above, check-ins at the end of each day |
| Credit burn | min-instances=0, smallest Cloud SQL tier (stop it after the demo), eval-quick by default, budget alerts |
| Doc drift | Verify before each integration; log discrepancies in `decisions.md` |
