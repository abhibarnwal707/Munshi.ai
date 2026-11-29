# Decisions (ADR log)

## 2026-11-29: Plan approved, 3-day scope
- Project `munshi-ai-516211`, region `us-central1`, budget ₹9,000.
- Shortage flow: post received qty immediately; shortage exception goes to PM (deck version, deviates from CLAUDE.md §6.4 pending_approval-before-post).
- Numeric rules come from DB/config, not Vertex AI Search (deck said Search; CLAUDE.md wins). Search is only for "explain why" (cut for 3 days).
- Live UI updates: backend SSE fan-out; Firestore kept as durable store only (instead of client listeners).
- Frontend served by Cloud Run same-origin (instead of Firebase Hosting, which can't proxy WebSockets).
- Cut/deferred: FCM push (COULD), Cloud Workflows escalation, Looker Studio, Vertex AI Search, Agent Engine / Gemini Enterprise, full offline sync.

## Confirmed API details (from current docs)
_To be filled in block 1.2._
