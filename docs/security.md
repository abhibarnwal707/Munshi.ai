# Security and data handling

What the prototype protects, how, and what it does **not** cover. Code references are given so each claim can be checked.

## Accounts and authentication
- Email + password (scrypt, per-user salt, constant-time compare), HMAC-signed bearer tokens with expiry (`app/auth.py`). `AUTH_SECRET` comes from Secret Manager; on Cloud Run the app refuses to start with the dev default (`config.check_startup`).
- Roles: `supervisor`, `pm`, `admin`. Admins are created only by `backend/scripts/create_admin.py`, never by signup.
- Supervisors join with a **PM-issued invite code** that fixes their site (`site_invites`). PM signup needs a code from Secret Manager. Open self-signup exists only when `DEMO_MODE=true`.
- Failed logins are throttled per IP and per email (10 per 15 minutes, then a doubling back-off up to 15 minutes, with `Retry-After`).
- WebSocket and SSE never carry the bearer token. The browser exchanges it for a **30-second, single-use, purpose-bound ticket** (`POST /api/ws-ticket`), so tokens stay out of URLs and request logs.

## Site isolation
- Every read path is scoped to the caller's site (`app/access.py`): approvals, audit trail, console state, users, photos, and the live SSE stream, including its replay. A request for another site gets 403.
- PMs decide only their own site's approvals. A **backup approver** sees and decides only approvals escalated to them (and those approvals' photos), not the rest of that site.
- Live-session tools only use photos the same user uploaded for that site, and `check_approval` only looks up the session's own site.
- Tests: `tests/test_access.py`, `tests/test_escalation.py`.

## Transaction safety (the model can't post on its own)
- The model only proposes; `commit_entry` checks **the user's own transcript** server-side (a clear yes, no negation, not a question, not an echo of the agent, no conflicting numbers). A tap needs the explicit draft ids that were read back.
- Server events in the conversation carry a per-session random marker; text imitating a server event is defused and can never count as a confirmation (`tests/test_injection.py`).
- Offline entries become drafts only and go through the same read-back and confirmation.
- Ledgers are append-only; undo writes compensating rows.

## Destructive operations
- The demo reset (drop and reseed) needs `DEMO_MODE=true`, a PM/admin login and a non-default `DEMO_PIN` from Secret Manager. Outside demo mode the app never drops tables: schema changes go through Alembic migrations run at container start, and the app refuses to start if the schema is behind.

## Uploads
- Photos are accepted only by magic bytes (JPEG/PNG/WebP/HEIC), re-encoded to strip EXIF (phone model, timestamps), rotated upright first; GPS is kept separately as delivery evidence. HEIC is stored as is.
- Offline audio must be WAV, at most 8 MB. Each upload counts against a per-user daily extraction cap.
- Photo ids are 16-byte random tokens; reads check the site.

## Transport and browser
- HTTPS on Cloud Run. Responses set a Content-Security-Policy (same-origin scripts, no framing), `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `X-Frame-Options: DENY` and a `Permissions-Policy` limited to camera, mic and location on this origin. API responses are `no-store`.

## AI usage limits
- Per-user daily voice minutes, tokens, sessions, photos/extractions and analyst questions, a project-wide daily token cap, idle and session time limits, and an off-topic guard that closes sessions used for unrelated questions (`app/services/quota.py`, `app/domain/relevance.py`).

## Analytics data
- Names, absent workers, truck plates and accounts are replaced by Sensitive Data Protection deterministic tokens before export to BigQuery; GPS is coarsened. Analysts run as per-site service accounts limited by row-level security; raw transcripts are reachable only through authorized views.

## Retention and consent
- A daily job (`POST /api/maintenance/retention`, Cloud Scheduler) removes voice transcripts from GRN evidence after 90 days and deletes offline voice notes after 30 days. The posting, photo, GPS and the fact of a voice/tap confirmation stay as dispute evidence. Bucket lifecycle rules (`infra/retention.json`): offline audio and greeting clips 30 days, photos 3 years.
- A data notice (what is recorded, why, how long, with short summaries in the site languages) is shown once per account per device; acceptance is written to the audit trail.

## Secrets and supply chain
- Secrets live in Secret Manager (`munshi-auth-secret`, `munshi-db-url`, `munshi-demo-password`, `munshi-pm-code`, `munshi-demo-pin`, `munshi-dlp-key`, `munshi-cron-secret`, `munshi-vapid-*`) and the gitignored `backend/.env` for local development. No service-account keys exist.
- CI runs gitleaks over the full git history, `pip-audit` and `npm audit` on runtime dependencies, plus ruff, `mypy --strict` on the domain layer and the test suites (`.github/workflows/ci.yml`).
- Scheduler endpoints (daily report, escalation sweep) need the `X-Cron-Secret` header and are off when no secret is set.

## Not covered (known limits)
- One Cloud Run instance (`--max-instances=1`): live sessions, the event bus and the single-session lock are in process memory.
- No MFA, password reset or account lockout UI; no admin user-management screen.
- Rate limits and tickets are in memory and reset on restart.
- No penetration test or formal threat model has been done.
