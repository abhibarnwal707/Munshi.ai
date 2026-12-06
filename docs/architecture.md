# Architecture (as deployed)

One Cloud Run service (`munshi`, `us-central1`, **one instance**) serves the React PWA, the REST/SSE API and the `/ws/live` WebSocket from the same origin. Everything below is what runs today; roadmap items are listed at the end.

```mermaid
flowchart LR
  subgraph Phone["Supervisor phone (PWA, /site)"]
    MIC["Mic → AudioWorklet<br/>16 kHz PCM (FIR resampler)"]
    UI["Transcript · read-back slip<br/>हाँ / नहीं buttons"]
    SW["Service worker<br/>app shell + Web Push"]
    IDB[("IndexedDB<br/>offline entries")]
  end
  PMP["PM phone (/pm)<br/>approvals · report · Ask Munshi"]
  CON["Ops Console (/console)"]

  subgraph Run["Cloud Run: FastAPI (1 instance)"]
    WS["/ws/live<br/>ticket auth · watchdog · resume"]
    ADK["ADK Runner.run_live<br/>Munshi agent + BLOCKING tools"]
    DOM["Domain (Python)<br/>rules · guard · ledger · numbers"]
    API["REST + SSE (site-scoped)"]
    BUS["Event bus (in memory)"]
    OFF["Offline worker"]
    REP["Daily report"]
  end

  LIVE["Gemini Live<br/>gemini-3.8-live (Vertex)"]
  FLASH["Gemini Flash<br/>challan vision · offline extraction · report prose · analyst"]
  SQL[("Cloud SQL Postgres<br/>Alembic migrations")]
  GCS[("Cloud Storage<br/>photos · offline audio · greetings")]
  PS["Pub/Sub → BigQuery<br/>(SDP-tokenized)"]
  SCH["Cloud Scheduler<br/>report 19:00 · escalation /5 min · retention"]
  TTS["Cloud TTS<br/>greeting clip"]
  PUSH["Browser push services<br/>(VAPID Web Push)"]

  MIC -- "PCM + JSON (single-use ticket)" --> WS
  WS <--> ADK <--> LIVE
  ADK --> DOM --> SQL
  ADK --> FLASH
  UI <-- "audio 24 kHz · cards" --> WS
  IDB -- "POST /api/offline/entries" --> OFF --> FLASH
  OFF --> DOM
  API --> SQL
  PMP <--> API
  CON <-- SSE --> BUS
  WS --> BUS
  BUS --> PS
  SCH --> API
  REP --> FLASH
  API --> TTS
  API --> PUSH --> SW
  DOM --> GCS
```

## Request path for one delivery
1. The phone gets a 30-second single-use ticket and opens `/ws/live`; a cached TTS greeting plays at once while the Live session warms up.
2. Mic audio (16 kHz PCM, browser resampler or the worklet's FIR) streams to Gemini Live through ADK. Input and output transcription are on.
3. The model calls BLOCKING tools: `read_challan` (Flash, prefetched on upload) and `match_delivery` (fuzzy match, PO/schedule lookup, 12 exception rules → `next_action`). A draft GRN is created.
4. The model reads back (challan digit by digit). The server sends `await_confirm`; the हाँ / नहीं buttons on the read-back slip turn active. If nothing is heard 7 s after playback ends, Munshi asks "Haan ya nahi?" (at most twice).
5. `commit_entry` posts only if the **user's own transcript** is a clear yes with no conflicting number, or the user tapped HAAN on the read-back card. Numbers come from an atomic counter; ledgers are append-only.
6. Approval-type exceptions create an approval, Web Push the site PM, and are escalated by a Scheduler sweep (15 min reminder, 45 min backup approver). The PM's decision is spoken back in the live session.

## State that lives in process memory (why there is one instance)
| What | Where | Effect with more instances |
|---|---|---|
| Live sessions (`SESSIONS`) and the approval → session fan-out | `agent/state.py`, `services/approvals.py` | a PM decision on instance B would not reach a supervisor on instance A |
| Event bus (console SSE) | `services/events.py` | the console sees only its own instance's events |
| Single-session lock, parked sessions for resume | `services/quota.py`, `live/resume.py` | a reconnect landing on another instance starts fresh (drafts are in SQL, so they survive; the conversation doesn't) |
| WS tickets, login throttling | `auth.py` | per instance |

Cloud Run runs with `--max-instances=1 --concurrency=40` and session affinity. The path to more instances: Pub/Sub (or Firestore listeners) for approval fan-out and the bus, Firestore/Redis for the lock, tickets and parked sessions.

## Data stores
- **Cloud SQL Postgres:** the mock ERP (sites, users, vendors, items, POs and schedules, GRNs and lines, approvals, exceptions, attendance, petty cash, append-only inventory and cash ledgers, audit trail, photos metadata, offline entries, push subscriptions, counters). Schema via Alembic (`backend/alembic/`).
- **Cloud Storage:** photos (EXIF stripped), offline voice notes, greeting clips; lifecycle rules in `infra/retention.json`.
- **BigQuery:** raw events via a Pub/Sub subscription and curated snapshots, de-identified with Sensitive Data Protection; row-level security per site for the analyst.

## Scheduled jobs (Cloud Scheduler → secret-header endpoints)
| Job | Schedule (IST) | Endpoint |
|---|---|---|
| Daily bilingual report | 19:00 | `POST /api/reports/daily/run` |
| Approval escalation sweep | every 5 min | `POST /api/approvals/escalation-sweep` |
| Retention | 02:30 | `POST /api/maintenance/retention` |

## Also built (outside the diagram)
- **Vertex AI Search** over the fictional rate-contract documents (data store `munshi-contracts`, `infra/search.sh`): "explain why" answers attach the matching contract clause (`services/contract_search.py`). Numeric rules still come from the database.
- **Looker Studio** link to the BigQuery KPI views (`services/looker.py`, PM report tab).
- **Tally XML / SAP CSV export** of posted GRNs (`services/erp_export.py`, `GET /api/export/grns`).
- **WhatsApp fallback:** approval alerts and committed entries carry a `wa.me` share link (no WhatsApp Business API).
- **Agent Engine packaging** of Ask Munshi (`agent_engine/`, `infra/agent_engine.sh`); deploying it is a manual step.

## Roadmap (not built)
Gemini Enterprise publication of Ask Munshi (needs a licence), multi-instance fan-out, SMS fallback, WhatsApp Business API.
