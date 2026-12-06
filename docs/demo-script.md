# Demo video: complete recording guide

This guide assumes you have never done this before. Follow it top to bottom.

**What you'll make:** one continuous screen recording, **under 2 minutes** (the submission limit), on your Mac, with your voice. No video editing. If a take goes wrong, reset (30 seconds) and record again.

## The story you're telling (one story, under 2 minutes)

A cement truck arrives. The **challan says 400 bags**, but the supervisor **counts only 380** coming off the truck. With a paper register nobody notices, and the vendor is paid for 400. On top of that, **10 bags are torn**, so he accepts only 370.

In under two minutes the video shows Munshi catching it by voice, in site noise:
1. It reads the challan photo, hears the supervisor's count, and flags the **shortage** against the challan and the purchase order.
2. The supervisor **corrects himself and interrupts Munshi** to reject the torn bags. Munshi re-checks the number digit by digit.
3. Nothing is saved until he says **"haan"**.
4. The **project manager** approves with one click, and Munshi tells the supervisor.
5. The **ops console** shows every step, and the closing line gives the measured accuracy.

Undo, duplicate blocking and attendance are in the app and the README; there's no room for them in 2 minutes.

**You play two voices:**
- **Narrator:** you, in English, explaining to the judges. Keep it to the short lines below, and say them **only while Munshi is silent**.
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

Do Part 3 once without recording and **time it with your phone's stopwatch**. It should end before 2:00. Then do 1.8 again and record. Each supervisor account has **20 voice-minutes a day**; a take uses about 2.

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

## Part 3: The script (target 1:50)

Times are where you should be on the stopwatch. If you're running late, shorten the narration, not Munshi's lines.

### 0:00 to 0:12 · The problem

**Screen:** supervisor screen, status **Not started**.

🗣 **NARRATOR:** "Construction sites lose money when trucks deliver less than the challan says. This is AI Munshi: the supervisor speaks, and every delivery is checked before it's saved. Everything here is live, on Gemini Live."

### 0:12 to 1:05 · The short delivery

1. Click **Upload challan** → **Desktop** → **challan_ambuja_4417_phone.jpg** → **Open**. Click on the empty conversation area.
   🗣 **NARRATOR (while uploading):** "The challan says 400 bags."
2. **Tap** `Space` once to start. Munshi: "Namaste Ramesh ji. Aaj 3 truck aane hain. Boliye." Status: **Ready**.
3. 🎙 **HOLD SPACE:** "**Ambuja ka truck aaya hai. Challan pe 400 bag likha hai, lekin humne gine, sirf 380 bag utre.**" → release.
   - Munshi (roughly): "…Challan pe 400 tha, par 20 bag kam aaye hain, isliye PM approval ke liye jayega. Confirm karoon?"
   - The slip on the right shows **380 bag**, **PO 400**, **On the challan 400 bag**, and a yellow **Shortage** line.
4. **Interrupt while Munshi is still speaking** (around "…20 bag kam…"): 🎙 **HOLD SPACE:** "**Ruko ruko. 10 bag phate hue hain. 370 bag hi lenge.**" → release.
   - Munshi stops at once, then double-checks: "Qty 370 hai? Ek-ek digit karke boliye."
5. 🎙 **HOLD SPACE:** "**Haan. Teen saat zero.**" → release.
   - Munshi reads back 370 bags, 30 short, PM approval, "Confirm karoon?". The slip shows **~~380 bag~~ 370 bag** and the **हाँ · Save** button turns active.
6. 🎙 **HOLD SPACE:** "**Haan.**" → release.
   - Munshi: "Entry ho gayi hai, GRN number ek zero do saat… PM approval pending." The slip shows **GRN #1027 · Posted · PM approval pending**.
7. 🗣 **NARRATOR:** "Photo, spoken count and purchase order, matched. A correction and an interruption, handled. Nothing saved until he said yes."

### 1:05 to 1:30 · The project manager approves

1. `Cmd + `` ` `` → **Incognito** window (PM). The approval is open: **Short supply**, rupees at risk, 370 bags against PO 400, the challan photo, and "Confirmed with: Haan".
   🗣 **NARRATOR:** "The project manager sees the evidence and approves."
2. Click **Approve** (skip the note to save time).
3. `Cmd + `` ` `` → back to the **normal** window. Munshi tells the supervisor the PM approved; the slip shows a green **PM approved**.

### 1:30 to 1:55 · The console and the results

1. Press `Cmd + 2` (console). Point at **Live entry** and the **Conversation** list, then click **Tool calls and latency** once.
2. 🗣 **NARRATOR:** "Every step is logged, with its timing. Tested with real voices on ordinary phones, Munshi got 97.5% of numbers right first time, and in 377 test runs in construction noise it never posted a wrong entry. AI Munshi: speak it on site, and it's verified."
3. Stop the noise. Click **■** in the menu bar.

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
2. **Check the length:** it must be **2:00 or less**. To cut the silent start or end: **Edit → Trim** (`Cmd + T`), drag the yellow handles, click **Trim**, then **File → Save**. If it's still over 2:00, record again with shorter narration.
3. **youtube.com** → **Create** → **Upload video** → choose the file → title "AI Munshi: voice clerk for construction sites (Gemini Live)" → **Next** until **Visibility** → **Unlisted** → **Save**. Copy the link.
4. Send me the link; I'll add it to the top of the README.
5. After judging: `bash infra/pause.sh` (in Terminal, inside the `Munshi.ai` folder) to stop the cloud costs.

---

## Cue card (keep this on your phone)

| Time | Screen | Do / 🎙 hold Space and say |
|---|---|---|
| 0:00 | Supervisor | 🗣 "Construction sites lose money when trucks deliver less than the challan says. This is AI Munshi…" |
| 0:12 | Supervisor | Upload challan 🗣 "The challan says 400 bags." → tap Space → 🎙 "Ambuja ka truck aaya hai. Challan pe 400 bag likha hai, lekin humne gine, sirf 380 bag utre." |
| ~0:35 | Supervisor | interrupt 🎙 "Ruko ruko. 10 bag phate hue hain. 370 bag hi lenge." → 🎙 "Haan. Teen saat zero." → 🎙 "Haan." → 🗣 "Photo, spoken count and purchase order, matched…" |
| 1:05 | PM (`Cmd + `` ` ``) | 🗣 "The project manager sees the evidence and approves." → **Approve** → back (`Cmd + `` ` ``) |
| 1:30 | Console (`Cmd + 2`) | Tool calls and latency → 🗣 "Every step is logged… 97.5%… 377 test runs… AI Munshi: speak it on site, and it's verified." → ■ |
