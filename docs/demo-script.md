# Demo video: complete recording guide

This guide assumes you have never done this before. Follow it top to bottom.

**What you'll make:** one continuous screen recording, about **4½ minutes**, on your Mac, with your voice. No video editing. If a take goes wrong, reset (30 seconds) and record again.

## The story you're telling

A cement truck arrives at the site. The **challan says 400 bags**, but the supervisor **counts only 380** coming off the truck. Paper registers miss this, and the vendor gets paid for 400. On top of that, **10 bags are torn**, so the supervisor accepts only 370.

Munshi catches all of it by voice, in loud site noise:
1. It reads the challan photo, hears the supervisor's count, and flags the **shortage** against the challan and the purchase order.
2. The supervisor **interrupts** Munshi mid-sentence to reject the 10 torn bags. Munshi re-checks the new number digit by digit.
3. Nothing is saved until the supervisor says **"haan"**.
4. The **project manager** gets the shortage with the evidence, approves it, and Munshi tells the supervisor.
5. Then a clean delivery, an **undo**, a **duplicate challan** that gets blocked, **attendance**, and the **ops console** with the measured results.

**You play two voices:**
- **Narrator:** you, in English, explaining to the judges.
- **Supervisor:** you, in Hinglish, talking to Munshi.

---

## How Munshi listens (read this first)

Munshi is in **hold-to-talk** mode on a laptop: it listens **only while you hold the Space bar**.

- **Supervisor line:** press and **hold Space**, say the line, **release Space**.
- **Narration:** just talk. Munshi does not hear it.
- **Interrupting Munshi** while it speaks: press and hold Space. It goes silent at once; say your line.
- **Switching to another window or tab:** Munshi **pauses automatically** ("Paused while you were away") and resumes when you come back.

In this guide:
- 🎙 **HOLD SPACE:** "…" means hold Space while you say it.
- 🗣 **NARRATOR:** "…" means just talk, without touching Space.

After clicking any button with the mouse, **click once on an empty part of the conversation area** before using Space again. Otherwise Space may press the button you just clicked.

---

## Part 1: Get ready (about 25 minutes, the day you record)

### 1.1 The website and the two accounts

Website: **https://munshi-2yg7nwjczq-uc.a.run.app**

| Role | Email | Appears on screen as |
|---|---|---|
| Supervisor | `ramesh@munshi.demo` | Ramesh Kulkarni, Pune site (Tower B) |
| Project manager (PM) | `anita@munshi.demo` | Anita Desai, Pune site |

Both use the **same password** (step 1.2). These are ready-made demo accounts; they survive a data reset. An account you create yourself is wiped by a reset.

### 1.2 Get the password and the reset PIN

1. Press `Cmd + Space`, type **Terminal**, press `Enter`.
2. Paste this line (`Cmd + V`) and press `Enter`. It prints the **password**:
   ```
   gcloud secrets versions access latest --secret=munshi-demo-password; echo
   ```
3. Paste this line and press `Enter`. It prints the **reset PIN**:
   ```
   gcloud secrets versions access latest --secret=munshi-demo-pin; echo
   ```
4. Write both on paper. Don't paste them into any document, chat or the repo.

If Terminal says you're not logged in: type `gcloud auth login`, press `Enter`, sign in in the browser that opens, then repeat steps 2 and 3.

You do **not** need a "project manager code". It's only for creating a brand-new PM account.

### 1.3 Put the challan photo on your Desktop

1. Open **Finder** → your project folder `Munshi.ai` → `eval` → `challans`.
2. Drag **`challan_ambuja_4417_phone.jpg`** onto your **Desktop**. It's a phone photo of a printed sample challan: Ambuja Cement, challan **4417**, **400 bags** OPC 53, truck MH 12 AB 4321.

### 1.4 Window 1: the PM, in an Incognito window

A login is shared by all tabs of one Chrome window, so the PM needs a separate **Incognito** window.

1. In Chrome press `Cmd + Shift + N`. A dark **Incognito** window opens.
2. Open `https://munshi-2yg7nwjczq-uc.a.run.app/login`.
3. Email `anita@munshi.demo`, the password → **Log in**.
4. The first time, **"What Munshi records, and why"** appears → **I understand, continue**.
5. You're on the **PM screen**. If a yellow bar "Get alerts for new approvals" appears, ignore it.
6. Press `Cmd + T` and open `https://munshi-2yg7nwjczq-uc.a.run.app/console`. This tab is only for resetting.

### 1.5 Window 2: the supervisor, in a normal window

1. Press `Cmd + N` for a normal (light) Chrome window.
2. Open `https://munshi-2yg7nwjczq-uc.a.run.app/login`.
   - If it jumps to a supervisor screen with someone else's name, click the **log-out icon** (top right) and open the login page again.
3. Log in as `ramesh@munshi.demo` with the same password → **I understand, continue**.
4. Look at the **bottom right**: the **Hold-to-talk** switch must be **on** (dark). It's on by default on a laptop. If it's light, click it.
5. Allow the microphone: click the icon at the **left end of the address bar** → **Microphone** → **Allow**.
6. Press `Cmd + T`, open `https://munshi-2yg7nwjczq-uc.a.run.app/console`, then `Cmd + 1` to go back.

### 1.6 Make it look good on video

In **both** windows: double-click the title bar so the window fills the screen (not full-screen mode), press `Cmd + +` once (110%), and press `Cmd + Shift + B` to hide bookmarks.

| Keys | Does |
|---|---|
| `Cmd + `` ` `` | switch between the two windows (key above Tab) |
| `Cmd + 1` / `Cmd + 2` | tab 1 / tab 2 |
| `Cmd + R` | reload |
| `Space` (tap) | start a Munshi session |
| `Space` (hold) | talk to Munshi |
| `Esc` | end the Munshi session |

### 1.7 Sound

- **Noise:** on your **phone**, play YouTube **"construction site noise"**, placed next to the laptop. Loud, but you can still talk over it.
- **No earphones.** The laptop mic records your voice, the noise, and Munshi from the laptop speakers. Laptop volume about 70%.
- **Do Not Disturb** on (Control Centre → Focus). Quit Slack, Mail, WhatsApp.

### 1.8 Before every take (30 seconds)

1. `Cmd + `` ` `` to **Incognito** → `Cmd + 2` (console) → **Demo tools** (top right) → PIN → **Reset** → close with **✕**.
2. Incognito: `Cmd + 1` → `Cmd + R`.
3. `Cmd + `` ` `` to the **normal** window → `Cmd + 2` → `Cmd + R` → `Cmd + 1` → `Cmd + R`.
4. Check the supervisor screen: status **Not started** (top right), **Hold-to-talk on** (bottom right).

After a reset the next receipt is **GRN #1027**, and three trucks are due today: Ambuja 400 bags, UltraTech 250 bags, Tata 3,000 kg.

### 1.9 Rehearse once

Do Part 3 once without recording, then 1.8 again, then record. Each supervisor account has **20 voice-minutes a day**; a take uses about 4.

---

## Screen map

**Supervisor screen** (normal window, tab 1):

| Where | What |
|---|---|
| Top bar | AI MUNSHI logo, "Tower B · Pune", "Ramesh Kulkarni"; at right the status: **Not started**, **Ready** (session on, not listening), **Live** (listening, while Space is held) or **Paused** |
| Left, large | the **conversation**: your words in white bubbles, Munshi's in black |
| Right column, top | **Current entry**: the read-back slip, with **हाँ · Save** and **नहीं** buttons at the bottom. They're grey while Munshi reads back and turn active when Munshi asks "Confirm karoon?" |
| Right column, middle | **Checks**, **Due today**, **Recent receipts** |
| Right column, bottom | the round **mic button**, and **Type · Upload challan · Truck photo · End** |

**PM screen** (Incognito, tab 1): top bar with "Pune · Tower B" and tabs **To decide · History · Ask · Report**; a list of approvals on the left; the selected approval on the right with **Approve / Reject**.

**Console** (normal window, tab 2): four numbers at the top; **Live entry** (Spoken → … → Confirmed → PM); **Conversation** with a **Story / Tool calls and latency** switch; **Trucks due today**, **Stock**; **Goods receipts** and **Audit trail** at the bottom.

---

## Part 2: Start the recording

1. Do 1.8. Go to the **normal window, tab 1** (supervisor). Click on the empty conversation area.
2. Start the noise on your phone.
3. Press `Cmd + Shift + 5` → click **Record Entire Screen** → **Options**: Microphone **MacBook Microphone**, Save to **Desktop**, tick **Show Mouse Clicks** → click **Record**. A **■** stop button appears in the menu bar.
4. Wait 2 seconds and begin.

---

## Part 3: The script

### Beat 0: The problem (about 25 seconds)

**Screen:** supervisor screen, status **Not started**. Munshi isn't listening yet.

🗣 **NARRATOR:** "On Indian construction sites, deliveries are written in a paper register and checked days later. If a truck brings fewer bags than the challan says, nobody notices, and the vendor is paid in full. This is AI Munshi, a voice clerk built on the Gemini Live API. The supervisor just speaks, in his own words, over the site noise, and every entry is checked before it's saved. Everything you'll see is live."

### Beat 1: The short delivery (about 90 seconds)

**Screen:** supervisor screen.

1. 🗣 **NARRATOR:** "A cement truck has arrived. The supervisor uploads the challan. It says 400 bags."
2. Click **Upload challan** → **Desktop** → **challan_ambuja_4417_phone.jpg** → **Open**.
   - **You'll see:** "Challan photo ready. Munshi will read it when you start."
3. Click on the empty conversation area. **Tap** `Space` once to start.
   - **You'll hear:** "Namaste Ramesh ji. Aaj 3 truck aane hain. Boliye."
   - **You'll see:** the status shows **Ready** (green dot); Munshi reads the photo in the background. The mic button stays dark: it turns **red and pulses only while you hold Space**.
4. 🗣 **NARRATOR:** "But the supervisor has counted the bags coming off the truck."
5. 🎙 **HOLD SPACE:** "**Ambuja ka truck aaya hai. Challan pe 400 bag likha hai, lekin humne gine, sirf 380 bag utre.**" → release.
   - **You'll hear (roughly):** "Ambuja Cement ka 380 bag cement, challan number chaar chaar ek saat. Challan pe 400 tha, par 20 bag kam aaye hain, isliye PM approval ke liye jayega. Confirm karoon?"
   - **You'll see:** the slip on the right: challan **4 4 1 7**, **380 bag**, **PO 400**, **On the challan 400 bag**, and a yellow **Shortage** line. Munshi matched three sources: what was said, the photo, and the purchase order.
6. **Interrupt while Munshi is still speaking** (during "…20 bag kam aaye hain…"): 🎙 **HOLD SPACE:** "**Ruko ruko. 10 bag phate hue hain, woh wapas jayenge. 370 bag hi lenge.**" → release.
   - **You'll see and hear:** Munshi stops instantly. Then, because a number changed, it double-checks it (roughly): "Qty 370 hai? Ek-ek digit karke boliye."
7. 🎙 **HOLD SPACE:** "**Haan. Teen saat zero.**" → release.
   - **You'll hear (roughly):** "Ambuja Cement ka 370 bag, challan chaar chaar ek saat. Challan pe 400 tha par 370 mile hain, 30 bag kam hain, PM approval ke liye jayega. Confirm karoon?"
   - **You'll see:** the slip shows **~~380 bag~~ 370 bag**. The **हाँ · Save** and **नहीं** buttons turn active, and the slip gets a dark outline.
8. 🗣 **NARRATOR:** "He corrected himself mid-sentence and interrupted Munshi. Munshi re-checked the new number digit by digit. And nothing is saved until he says yes."
9. 🎙 **HOLD SPACE:** "**Haan.**" → release.
   - **You'll hear (roughly):** "Entry ho gayi hai, GRN number ek zero do saat. Shortage ki wajah se PM approval pending hai."
   - **You'll see:** the slip becomes **GRN #1027**, "Posted · PM approval pending", with an **Undo** button.

### Beat 2: The project manager approves (about 40 seconds)

1. Press `Cmd + `` ` `` → the **Incognito** window (PM screen). The supervisor window pauses automatically.
   - **You'll see:** under **To decide**, **Short supply** with the rupees at risk. On the right: "370 bag Cement OPC 53 · PO 400", GRN #1027, Ambuja Cement, challan 4417, the **challan photo**, and **Confirmed with: "Haan."**
2. 🗣 **NARRATOR:** "The project manager gets the shortage with the evidence: the challan photo, what was delivered against the order, and the supervisor's own confirmation."
3. Click the **challan photo** to show it full size; click again to close.
4. Click the **Note** box, type **debit note for 30 bags**, then click **Approve**.
5. Press `Cmd + `` ` `` → back to the **normal** window. Munshi resumes listening.
   - **You'll hear:** Munshi tells the supervisor the PM approved.
   - **You'll see:** the slip shows a green **PM approved · debit note for 30 bags**.
6. 🗣 **NARRATOR:** "One click, and the decision reaches the site by voice. The vendor gets paid for 370 bags, not 400."

### Beat 3: A clean delivery, then undo (about 45 seconds)

Click on the empty conversation area first.

1. 🎙 **HOLD SPACE:** "**Tata se 3000 kilo 12 mm sariya aaya, challan 3017.**" → release.
   - **You'll hear (roughly):** "Tata Tiscon ka teen hazar kilo TMT barah mm sariya, challan teen shoonya ek saat. Confirm karoon?"
   - **You'll see:** a new slip, no warnings: it matches the order.
2. 🗣 **NARRATOR:** "In heavy noise, the supervisor can also just tap."
   Click the green **हाँ · Save** on the slip.
   - **You'll see:** **GRN #1028 · Posted**, and an **Undo** button counting down from 2:00.
3. Click on the empty conversation area. 🎙 **HOLD SPACE:** "**Last entry undo karo.**" → release.
   - **You'll hear:** "Last entry undo kar di gayi hai." The slip shows **GRN #1028 · Reversed**.
4. 🗣 **NARRATOR:** "Undo works for two minutes, and it never deletes anything. It writes a reversing entry, so the ledger keeps the full history."

### Beat 4: The same challan again is blocked (about 25 seconds)

1. 🎙 **HOLD SPACE:** "**Ambuja ka ek aur truck aaya, 400 bag, challan 4417.**" → release.
   - **You'll hear (roughly):** "Challan number chaar chaar ek saat pehle hi GRN ek zero do saat mein post ho chuka hai, duplicate entry nahi kar sakta."
   - **You'll see:** a slip **Not saved · Blocked**, "Already recorded as GRN #1027".
2. 🗣 **NARRATOR:** "The same challan can't be billed twice."

### Beat 5: Attendance (about 30 seconds)

1. 🎙 **HOLD SPACE:** "**Aaj 23 log aaye, 4 mistri, Sunil chhutti pe hai.**" → release.
   - **You'll hear (roughly):** "Aaj 23 log present hain, jismein 4 mistri hain aur Sunil Pawar chhutti pe hain. Confirm karoon?"
2. 🎙 **HOLD SPACE:** "**Haan.**" → release. The slip shows **Saved**.
3. 🗣 **NARRATOR:** "Attendance and petty cash work the same way. It even knew Sunil's full name from the site's worker list."
4. Press `Esc` to end the session. The status returns to **Not started**.

### Beat 6: The ops console (about 40 seconds)

1. Press `Cmd + 2` (console).
2. Move the mouse over each part as you speak:
   - **Top numbers.** 🗣 "Today's deliveries, and what's waiting for the PM."
   - **Live entry.** 🗣 "Each entry goes from spoken words to a confirmed transaction."
   - **Conversation** → click **Tool calls and latency**. 🗣 "Every tool call Munshi made, with its timing." Then click **Story**.
   - Scroll down to **Goods receipts**. 🗣 "GRN 1027 approved with a shortage, 1028 reversed."
   - **Audit trail.** 🗣 "And who did what, and when."

### Beat 7: Results and close (about 25 seconds)

🗣 **NARRATOR:** "We tested Munshi with real voices on ordinary phones. It got 97.5% of the numbers right on the first pass, and 94.9% after the read-back. Across 377 test runs in construction noise, not a single wrong entry was posted. It costs about three and a half rupees per entry. AI Munshi: speak it on site, and it's verified, posted and approved."

Stop the noise on your phone. Click **■** in the menu bar. The video is on your Desktop.

---

## Part 4: If something goes differently (keep recording)

| What happens | What to do |
|---|---|
| Munshi mishears a number | 🎙 hold Space: "**Nahi, 370.**" A correction looks good on video. |
| Munshi asks something not in the script | Answer it in a few words with Space held. |
| Nothing happens after you release Space | Hold Space and say the line again, a little slower. |
| Status shows **Paused** | Click **Resume** in the grey bar, or click on the page. |
| Status shows **Not started** (session ended) | Tap `Space` to start again and repeat the last line. |
| हाँ · Save stays grey | Munshi hasn't finished the read-back. Wait for "Confirm karoon?". |
| The PM screen doesn't show the approval | Press `Cmd + R` in the Incognito window. |
| Anything bigger | Click **■**, do 1.8, record again from the start. |

## Part 5: After recording (no editing software needed)

1. Double-click the video on your Desktop (`Screen Recording … .mov`). It opens in **QuickTime Player**. Watch it once.
2. Optional, to cut the start or end: **Edit → Trim** (`Cmd + T`), drag the yellow handles, **Trim**, then **File → Save**.
3. **youtube.com** → **Create** → **Upload video** → choose the file → title "AI Munshi: voice clerk for construction sites (Gemini Live)" → **Next** until **Visibility** → **Unlisted** → **Save**. Copy the link.
4. Send me the link; I'll add it to the top of the README.
5. After judging: `bash infra/pause.sh` (in Terminal, inside the `Munshi.ai` folder) to stop the cloud costs.

---

## Cue card (keep this on your phone)

| Beat | Screen | Do / 🎙 hold Space and say |
|---|---|---|
| 0 | Supervisor | narration only |
| 1 | Supervisor | Upload challan → tap Space → 🎙 "Ambuja ka truck aaya hai. Challan pe 400 bag likha hai, lekin humne gine, sirf 380 bag utre." → interrupt 🎙 "Ruko ruko. 10 bag phate hue hain, woh wapas jayenge. 370 bag hi lenge." → 🎙 "Haan. Teen saat zero." → 🎙 "Haan." |
| 2 | PM (`Cmd + `` ` ``) | photo → note "debit note for 30 bags" → **Approve** → back (`Cmd + `` ` ``) |
| 3 | Supervisor | 🎙 "Tata se 3000 kilo 12 mm sariya aaya, challan 3017." → click **हाँ · Save** → 🎙 "Last entry undo karo." |
| 4 | Supervisor | 🎙 "Ambuja ka ek aur truck aaya, 400 bag, challan 4417." |
| 5 | Supervisor | 🎙 "Aaj 23 log aaye, 4 mistri, Sunil chhutti pe hai." → 🎙 "Haan." → `Esc` |
| 6 | Console (`Cmd + 2`) | top numbers → Live entry → Tool calls and latency → Story → Goods receipts → Audit trail |
| 7 | Console | closing narration → stop noise → ■ |
