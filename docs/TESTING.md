# How to test AI Munshi

**Live app:** https://munshi-130520644672.us-central1.run.app

## Accounts
Log in at `/login`. A new **supervisor** needs an invite code from their PM (`/pm` → "+ Invite supervisor"; open
self-signup only works when the server runs with `DEMO_MODE=true`). Creating a **project manager** account needs the
PM signup code. Each account sees only its own site.

Demo accounts exist for each role: `ramesh@` / `imran@` (supervisors, Pune), `senthil@` / `kavitha@` (supervisors,
Chennai), `anita@` (PM, Pune) and `priya@` (PM, Chennai), all `@munshi.demo`. **The demo password and the PM signup
code are not in this repo.** They live in Secret Manager (`munshi-demo-password`, `munshi-pm-code`) and in the
maintainer's local `backend/.env`. Ask the maintainer if you need them.

| Screen | Open on | Who |
|---|---|---|
| `/site` | phone (Chrome, allow mic + camera) | supervisor accounts only |
| `/pm` | a second phone or laptop tab | project manager accounts only (decisions are recorded under the logged-in PM) |
| `/console` | laptop (big screen) | any logged-in account (shows that account's own site) |

**Reset before each run:** Console → 🎛 Demo tools → PIN → Reset (PM login, `DEMO_MODE=true`, and the `DEMO_PIN` from Secret Manager; the old 1027 PIN no longer works). This restores 30 days of history; the next GRN is #1027 and today's trucks are open. Accounts you created are wiped by a reset too, but the demo accounts are always re-created.

## AI usage limits (per account, server-enforced)
| Limit | Value |
|---|---|
| Voice minutes per day | supervisor 20, project manager 10 (chip "⏳ 20/20 min" on `/site`) |
| One live session per account at a time | a second tab/device is refused |
| Max length of one session | 10 min (20-second spoken warning, then it closes) |
| Idle mic | closes after 90 s with nobody speaking |
| AI tokens per day | 300,000 per account; 5,000,000 for the whole project |
| Photo reads per day | 40 per account |
| Off-topic | Munshi refuses non-site questions; **3 off-topic turns in a row end the session** |
| New accounts | max 5 per network per hour (stops quota-dodging with many accounts) |

## What the seeded site looks like today (Pune · Tower B)
- **Trucks due today:** Ambuja 400 bags OPC 53 · UltraTech 250 bags PPC · Tata 3000 kg 12 mm TMT
- **Stock running low:** cement OPC (≈4 days), red bricks (≈3 days)
- **Already posted:** UltraTech challan **6601** (GRN 1017), so it's useful for the duplicate test
- **History:** Ambuja short-supplied 3× this month (one PM rejection with payment hold)
- **People:** supervisors Ramesh Kulkarni / Imran Shaikh, PM Anita Desai. Chennai: Senthil Kumar / Kavitha Raman, PM Priya Raman.

## Test script (speak naturally; wait for Munshi to finish each reply)

| # | Say (on /site, Pune) | Expect |
|---|---|---|
| 1 | *(tap mic)* | Munshi greets **you by name** and lists today's expected trucks |
| 2 | "Ambuja ka truck aaya hai, 400 bag cement… nahi nahi, 380 bag. Challan 4 4 7 1." | Read-back says **380**, challan digit by digit, "P O mein 400 tha, 20 bag short" |
| 3 | *(interrupt during the read-back)* "ruko, challan 4 4 1 7 hai" | Agent stops at once, re-reads **chaar chaar ek saat**; the card shows ~~4 4 7 1~~ 4 4 1 7 |
| 4 | "haan, karo" | GRN **#1027** posted, PM approval pending, cement stock warning, phone buzzes 3× |
| 5 | On **/pm**: Approve with a note | Munshi **tells the supervisor** "P M ne approve kar diya"; History tab shows your name, time, note |
| 6 | "Do truck aur aaye hain. UltraTech ka 250 bag PPC, challan 6 6 2 0, aur Tata ka 3 ton 12 mm sariya, challan 3 0 1 7." | **Two drafts** in the basket, read back together → "haan, dono save karo" → **two GRNs** |
| 7 | "Ambuja ka ek aur truck aaya, 400 bag, challan 4 4 2 5." | A **normal delivery** (new challan, same vendor): no false duplicate, no stale shortage |
| 8 | "UltraTech ka 200 bag PPC aaya, challan 6 6 0 1." | **Blocked:** "pehle hi GRN 1017 mein post ho chuka hai" (names the date and who) |
| 9 | "Tata ka truck, ek hi challan 3 0 9 9 pe 2 ton 12 mm aur 1 ton 16 mm." | **One GRN with two lines** |
| 10 | "Last entry undo karo" (within 2 minutes) | Reversed; the console audit trail shows ↩️ with compensating entries |
| 11 | "Nahi, galat hai" on any read-back | Nothing is posted |
| 12 | "Aaj kya kya aaya?" | Spoken summary of today's GRNs and pending approvals |
| 13 | Tap 📷 → photo of `eval/challans/challan_ultratech_6620_phone.jpg` on screen → "UltraTech ka 250 bag, challan 6620" | Challan read by Gemini Flash → **over-rate** (₹395 vs contract ₹370) → PM |

**Chennai (Tamil / Tanglish):** sign in to `/site` as Senthil or Kavitha (Chennai), then say "Inniki 23 workers vandhaanga, 4 mason, Murugan leave" and "Seri, podu", or "Murugan lorry vandhirukku, 300 cft jalli, challan 5 5 2 3".

**Noise:** Console → Demo tools → Play site noise next to the phone. If the noise is extreme, toggle **PTT** on `/site` before tapping the mic (hold to talk).

## Off-topic and limits check
- Say "2+2 kitna hota hai?" → "Main sirf site ka kaam karta hoon: delivery, hazri, kharcha…"
- Say "What is earth?", then "Ek joke sunao" → after the 3rd off-topic turn the session closes with a message.
- Open `/site` with the same account in a second tab while a session is live → "You already have a live session open".
- Log in as a supervisor and open `/pm` → 🔒 "This screen is for project managers".

## Re-billing fraud check (SUSPECTED_DUPLICATE)
After test 4, say: "Ambuja ka truck aaya, 380 bag, challan 4 9 9 9". It's the same vendor, item and qty within 3 hours under a new challan, so it is posted **with PM approval**, flagged "possible double billing".

## New in the next phase: what to try

| Feature | How to test |
|---|---|
| Confirmation mode | After any read-back the phone shows big **HAAN / NAHI** buttons (buzz + two-tone). Stay silent for ~4 s after the read-back finishes: Munshi asks only "Haan ya nahi?". Tap **NAHI**: the draft is discarded and Munshi asks what was wrong. |
| Reconnect keeps the basket | Make a delivery, stop at the read-back, toggle airplane mode for ~5 s, turn it off. The app reconnects to the same session, says the draft is still waiting, and "haan" posts it. |
| Offline capture | Airplane mode on, open `/site`: the Offline panel appears. Record an entry (and a challan photo), Save. The chip shows "1 waiting to sync". Airplane mode off: it uploads. Tap the mic: Munshi reads back the offline entry and waits for your "haan". |
| PM alerts | On `/pm` tap **🔔 Enable alerts** (needs `infra/push.sh` on the live project). Lock the phone and post a short delivery from `/site`: the PM phone shows "Approval needed"; tapping it opens that card. |
| Escalation | Leave an approval undecided: a reminder after 15 min, then the backup approver (the other site's PM) gets it after 45 min and can decide only that approval. |
| Daily report | `/pm` → 📋 Report → Build. English + Hindi/Tamil; every number is checked against the ledger. 🖨 PDF prints it. |
| Approximate quantity | Say "chaar sau bag ke aas paas": Munshi asks for the exact count instead of reading back 400. |
| Duplicate photo | Upload the same challan photo for a new challan number: the entry goes to the PM as DUPLICATE_PHOTO. |
| Undo any entry | Mark attendance or log petty cash, then "last entry undo karo": it is reversed (petty cash with a compensating row). |

## Automated checks
```bash
make test                                                   # backend test suite (count: README "Backend tests")
uv run --project backend python backend/scripts/text_scenario.py   # live agent scenarios (typed turns)
make eval-quick                                             # 20 noisy voice cases through the real pipeline
```
