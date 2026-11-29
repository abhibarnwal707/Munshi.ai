# How to test AI Munshi

**Live app:** https://munshi-130520644672.us-central1.run.app

| Screen | Open on | Who |
|---|---|---|
| `/site` | phone (Chrome, allow mic + camera) | supervisor: pick your name, then talk |
| `/pm` | a second phone or laptop tab | project manager: sign in as Anita Desai (Pune) / Priya Raman (Chennai) |
| `/console` | laptop (big screen) | ops view: flow graphic, conversation, stock, audit trail |

**Reset before each run:** Console → 🎛 Demo tools → PIN → Reset. This restores 30 days of history; the next GRN is #1027 and today's trucks are open.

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

## Re-billing fraud check (SUSPECTED_DUPLICATE)
After test 4, say: "Ambuja ka truck aaya, 380 bag, challan 4 9 9 9". It's the same vendor, item and qty within 3 hours under a new challan, so it is posted **with PM approval**, flagged "possible double billing".

## Automated checks
```bash
make test                                                   # 183 domain tests
uv run --project backend python backend/scripts/text_scenario.py   # live agent scenarios (typed turns)
make eval-quick                                             # 20 noisy voice cases through the real pipeline
```
