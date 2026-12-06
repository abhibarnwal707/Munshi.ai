# Demo video script (NEXT_PHASE 2.4)

**Goal:** show, live and in real noise, what the judges asked for: Hindi and Tamil mid-sentence corrections under loud construction noise, and the measured number accuracy. 3–4 minutes, one continuous take where possible. Keep the raw footage.

## Setup checklist (do in this order, 30 minutes before)

- [ ] Resume the service: `bash infra/resume.sh`, then deploy with one warm instance: `bash infra/deploy.sh 1`.
- [ ] Push alerts and escalation are set up (`infra/scheduler.sh`, `infra/push.sh`), and the PM phone has tapped **🔔 Enable alerts** on `/pm`.
- [ ] Reset the demo data: Console → Demo tools → Reset (needs a PM login and the `DEMO_PIN` from Secret Manager).
- [ ] Warm-up: open `/site` on the supervisor phone, start a session, say "namaste", stop it. (The first session of a cold model is slower.)
- [ ] **Location:** a real site or a loud road, not a laptop playing noise. Put a phone SPL meter app in frame showing **≥ 85 dB(A)**.
- [ ] Screen layout: supervisor phone mirrored (left), Ops Console on the laptop (right), PM phone held in frame for beat 3.
- [ ] Earphones ready for fallback take B; PTT toggle ready for fallback take C.
- [ ] Phone: screen brightness up, Do Not Disturb on (alerts from the app still show), volume high.
- [ ] After recording: `bash infra/pause.sh` (public repo; avoid credit misuse).

## Main take (≈ 3:30)

| # | Time | Who / what | Exact words | Must be visible |
|---|---|---|---|---|
| 0 | 0:00–0:15 | Narrator | "AI Munshi records site deliveries by voice in Hindi and Tamil, in real noise. Everything you see is live." | dB meter ≥ 85 |
| 1 | 0:15–1:15 | Supervisor (Hindi, Pune) | "Ambuja ka truck aaya hai, **400 bag cement… nahi nahi, 380 bag**, challan **4471**." Snap the challan photo. While Munshi reads back, **barge in**: "**Ruko**, challan **4417** hai." Munshi re-reads digit by digit; the HAAN/NAHI screen appears; say "**haan**". | Live transcript with ~~400~~ 380, the agent stopping mid-sentence, latency chip, action log rows |
| 2 | 1:15–2:00 | Exception + PM | Munshi flags **SHORTAGE 20 bags** and says the PM will approve. The PM phone (locked) shows the push; tap it, it opens the card with the photo, tap **Approve**. Munshi says "PM ne approve kar diya". | Push on the lock screen, card with ₹ at risk, "human decision" row on the console |
| 3 | 2:00–2:35 | Supervisor (Tamil/Tanglish, Chennai) | "Murugan Aggregates, **250 cft… illa, 240 cft**, challan **1 2 3**." Then "aamaa". Then attendance: "Inniki 23 workers vandhaanga, 4 mason, Murugan leave." | Tamil reply, corrected value in the read-back |
| 4 | 2:35–3:05 | Duplicate + undo | Repeat challan 4417 → **BLOCK** naming the original GRN. "Last entry undo karo" → reversed, compensating rows in the ledger. | Console ledger rows |
| 5 | 3:05–3:30 | Narrator over the console | Session p50/p95 latency, the action log, and the eval table **with confidence intervals** from `docs/eval-report.md`. Say the after-read-back number and its CI exactly as the report states it, including if the target is not met. | Eval matrix with CIs |

## Fallback takes

- **B: earphones.** Same lines with wired or Bluetooth earphones (the mic is closer to the mouth; agent audio doesn't leak into the mic). Use this if barge-in triggers on the agent's own voice in take A.
- **C: push-to-talk.** Turn PTT on (`/site` toggle) and hold the mic button for each utterance. Use this if automatic VAD keeps cutting sentences in extreme noise. Say on camera that this is the field fallback.
- **D: offline.** Airplane mode on: record one entry in Offline mode (voice + photo), airplane mode off: it syncs, the next session reads it back, say "haan". Shows the offline queue the judges credited.

## Rules for the video

- No numbers on screen or in narration that aren't in `docs/eval-report.md` or the live console at that moment.
- If something fails live, keep it in the raw footage and use a fallback take; don't edit a failure into a success.
- Upload unlisted and link it at the top of the README.
