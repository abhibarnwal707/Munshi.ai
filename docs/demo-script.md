# Demo video: script and how to record it on a laptop

One continuous screen recording, about **4 minutes**, made on a Mac with Chrome. No video editing is needed. If something goes wrong, you start again (reset takes 10 seconds).

You play two people in the video: the **narrator** (English, calm) and the **site supervisor** (Hinglish, as you would speak on site). The project manager's part is a few clicks.

---

## Part 1: Set up once (20 minutes, the day you record)

The website: **https://munshi-2yg7nwjczq-uc.a.run.app**

### 1.1 The two accounts you will use

Use the ready-made demo accounts. They survive a data reset (accounts you create yourself are wiped by a reset).

| Role | Email | Shows on screen as |
|---|---|---|
| Supervisor | `ramesh@munshi.demo` | Ramesh Kulkarni, Pune site |
| Project manager (PM) | `anita@munshi.demo` | Anita Desai, Pune site |

Both use the **same password**. The password and the reset PIN are kept in Google Secret Manager, never in this repo.

### 1.2 Get the password and the reset PIN (Terminal, 2 minutes)

1. Press `Cmd + Space`, type **Terminal**, press `Enter`.
2. Paste this line and press `Enter`. It prints the **password**:
   ```
   gcloud secrets versions access latest --secret=munshi-demo-password; echo
   ```
3. Paste this line and press `Enter`. It prints the **reset PIN**:
   ```
   gcloud secrets versions access latest --secret=munshi-demo-pin; echo
   ```
4. Write both on a piece of paper. Don't paste them into any document or chat.

If Terminal says you're not logged in, run `gcloud auth login`, sign in with your Google account in the browser that opens, and repeat steps 2 and 3.

You do **not** need the "project manager code". It's only for creating a *new* PM account (Log in → New account → Project manager). With the demo PM account you skip that. If you ever need it: `gcloud secrets versions access latest --secret=munshi-pm-code; echo`

### 1.3 Window 1: the PM (Incognito), and reset the data

Only a PM can reset the data, so this window comes first.

1. In Chrome press `Cmd + Shift + N`. A dark **Incognito** window opens.
2. Type `https://munshi-2yg7nwjczq-uc.a.run.app/login` in the address bar, press `Enter`.
3. **Email:** `anita@munshi.demo` · **Password:** from 1.2 · click **Log in**.
4. A page "What Munshi records, and why" appears the first time: click **I understand, continue**. You're now on the PM screen (**To decide · History · Ask · Report** at the top).
5. Press `Cmd + T` for a new tab, open `https://munshi-2yg7nwjczq-uc.a.run.app/console`.
6. **Reset:** click **Demo tools** (top right) → type the **PIN** → click **Reset** → close the panel with the ✕. After a few seconds the console shows **0** deliveries today and three trucks due (Ambuja, UltraTech, Tata). The next receipt will be **GRN #1027**.
7. Press `Cmd + 1` to go back to the PM tab and press `Cmd + R` to reload it.

### 1.4 Window 2: the supervisor (normal Chrome window)

1. Press `Cmd + `` ` `` to switch to your normal Chrome window (or open one with `Cmd + N`).
2. Open `https://munshi-2yg7nwjczq-uc.a.run.app/login`.
   - If it jumps straight to a supervisor screen as someone else, click the **log-out icon** (top right, an arrow leaving a box) and open the login page again.
3. **Email:** `ramesh@munshi.demo` · **Password:** the same one · **Log in** → **I understand, continue**. You're on the supervisor screen: a conversation area on the left, a black mic button bottom right.
4. Chrome asks to use the microphone the first time you press Start. Click **Allow**. To set it in advance: click the icon left of the address bar → **Microphone** → **Allow**.
5. Press `Cmd + T`, open `https://munshi-2yg7nwjczq-uc.a.run.app/console`. Then press `Cmd + 1` to return to the supervisor tab.

You now have:

| Window | Tab 1 (`Cmd + 1`) | Tab 2 (`Cmd + 2`) |
|---|---|---|
| Normal (supervisor, Ramesh) | `/site`, where you talk | `/console`, shown in Beat 6 |
| Incognito (PM, Anita) | `/pm`, where you approve | `/console`, used only for Reset |

- Switch **between windows** with `Cmd + `` ` `` (the key above Tab). Switch **between tabs** with `Cmd + 1` and `Cmd + 2`.
- Make both windows full size: double-click each window's title bar.
- Zoom each tab to 110%: `Cmd + +` once. It reads better on video.
- Hide the bookmarks bar: `Cmd + Shift + B`.

### 1.5 The challan photo

The sample challan is in the project folder at `Munshi.ai/eval/challans/challan_ambuja_4417.png` (Ambuja, challan 4417, 400 bags). In Finder, drag it onto your Desktop so it's one click away in the file picker.

### 1.6 Before every take (30 seconds)

1. Incognito window → `Cmd + 2` (console) → **Demo tools** → PIN → **Reset** → ✕.
2. Incognito window → `Cmd + 1` → `Cmd + R` (reload the PM screen).
3. Normal window → `Cmd + 2` → `Cmd + R` (reload the console) → `Cmd + 1` → `Cmd + R` (reload the supervisor screen).

### 1.7 The room and the sound

- **Noise:** play construction-site noise from your **phone**, placed next to the laptop (search YouTube for "construction site noise"). Start at low volume and raise it until it is clearly audible but you can still talk over it. Real noise from a separate speaker is more convincing than noise from the laptop.
- **No earphones.** The recording uses the laptop microphone, which picks up your voice, Munshi's voice from the laptop speakers, and the site noise. Laptop volume about 70%.
- Turn on **Do Not Disturb** (Control Centre → Focus) so no notifications appear.
- Close other apps that might make sounds.

### 1.8 Rehearse once

Run the whole script below once without recording. Then do the **before-every-take steps (1.6)**.

Each supervisor account has **20 voice-minutes a day**; one full take uses about 4. Rehearsal plus two takes fits.

---

## Part 2: Start recording

1. Go to the **Normal window, Tab 1 (/site)**. Click once on an empty part of the page (not the address bar).
2. Press `Cmd + Shift + 5`. In the bar that appears:
   - choose **Record Entire Screen** (the icon with a solid rectangle and a dot),
   - **Options** → Microphone: **MacBook Microphone**; Save to: **Desktop**; tick **Show Mouse Clicks**.
3. Click **Record**, then click anywhere on the screen to start.
4. Start the noise on your phone.

To stop at the end: click the **stop button** (square) in the menu bar at the top of the screen. The video lands on your Desktop as a `.mov` file.

---

## Part 3: The script

Say the **bold lines** exactly. Times are approximate. Wait for Munshi to finish speaking before you talk, unless the script says to interrupt.

### Beat 0: Opening (0:00 to 0:15) · Normal window, Tab 1 (/site)

> **Narrator:** "This is AI Munshi, a voice clerk for construction sites, built on Gemini Live. A supervisor records deliveries by voice, in real site noise. Everything you'll see is live."

### Beat 1: A delivery with a correction and an interruption (0:15 to 1:15)

1. Press `Space` (or click **Start**). Munshi greets you.
2. **Supervisor:** "**Ambuja ka truck aaya hai, 400 bag cement… nahi nahi, 380 bag. Challan 4471.**"
3. Click **Upload challan** → choose `challan_ambuja_4417.png` from the Desktop.
4. While Munshi is reading the entry back, **interrupt**: "**Ruko, challan 4417 hai.**"
5. Munshi re-reads the challan digit by digit. On the right, the goods-receipt slip shows **~~4471~~ 4417** and **~~400~~ 380 bag** struck through, plus a **Shortage** warning: 380 arrived, the PO and the challan say 400.
6. The big **हाँ / नहीं** dialog appears. Say "**Haan.**" (or click हाँ).

> **Narrator (while it posts):** "Munshi caught both corrections, read the challan photo, and matched it against the purchase order. Nothing was saved until I said yes. Twenty bags are short, so it goes to the project manager."

### Beat 2: The project manager approves (1:15 to 1:50) · Incognito window (/pm)

1. Press `Cmd + `` ` `` to switch to the **Incognito window**.
2. The approval is at the top of **To decide**: **Short supply, ₹7,700 at risk**, with the challan photo, what was delivered against the PO, and the supervisor's own "haan".
3. Click the challan photo to show it, click to close. Type a note: "**debit note raised**". Click **Approve**.
4. Press `Cmd + `` ` `` to go back to the Normal window.

> Munshi tells the supervisor out loud that the PM approved. The slip turns green: **Posted · PM approved**.

> **Narrator:** "The PM sees the evidence: photo, quantities, and the supervisor's confirmation. One click, and the decision is spoken back on site."

Do this beat within about a minute: a live session closes after 90 seconds with no speech.

### Beat 3: A clean delivery, then undo (1:50 to 2:35)

1. **Supervisor:** "**UltraTech se 260 bag… nahi, 250 bag PPC cement aaya, challan 6620.**"
2. Munshi reads it back; it matches the PO exactly. Say "**Haan.**" It posts straight away as **GRN #1028**.
3. **Supervisor:** "**Last entry undo karo.**" Munshi reverses GRN #1028 (undo works for 2 minutes after posting).

> **Narrator:** "A clean delivery posts in seconds. Undo never deletes anything: it writes a reversing entry, so the ledger keeps the full history."

### Beat 4: The duplicate challan is blocked (2:35 to 3:00)

1. **Supervisor:** "**Ambuja ka ek aur truck, 400 bag, challan 4417.**"
2. Munshi **blocks** it: this challan is already recorded as **GRN #1027**. The slip says **Blocked**.

> **Narrator:** "The same challan can't be billed twice."

### Beat 5: Attendance (3:00 to 3:20)

1. **Supervisor:** "**Aaj 23 log aaye, 4 mistri, Sunil chhutti pe hai.**"
2. Munshi reads it back (23 present, 4 mistri, Sunil absent). Say "**Haan.**"
3. Press `Space` (or click the mic) to end the session.

### Beat 6: The ops console (3:20 to 3:50) · Normal window, Tab 2 (/console)

1. Press `Cmd + 2`.
2. Point the mouse at each part as you narrate:
   - the numbers at the top (deliveries today, waiting for the PM),
   - **Live entry**: the route from spoken words to a confirmed transaction,
   - **Conversation**: click **Tool calls and latency** to show every tool call with its timing, then click **Story** again,
   - **Goods receipts** and the **Audit trail**: GRN #1027 approved, #1028 reversed.

> **Narrator:** "Every step is logged: what was said, every check, and every human decision, with its timing."

### Beat 7: Close (3:50 to 4:10)

> **Narrator:** "We tested Munshi with real voices on ordinary phones. It got 97.5% of numbers right on the first pass, and 94.9% after read-back. Across 377 test runs in construction noise there were zero wrong entries posted. AI Munshi: speak it on site, and it's verified, posted and approved."

Stop the noise, then stop the recording (menu bar stop button).

---

## Part 4: If something goes wrong

- **Munshi mishears a number:** that's fine, and it shows the product working. Say the correction ("**nahi, 380**") and continue.
- **Munshi stops responding or the session ends:** press `Space` to start again and repeat the line.
- **A bigger problem:** stop recording, do the before-every-take steps (1.6), start a new recording. Don't edit; just use the clean take.

## Part 5: After recording (no editing software needed)

1. Double-click the `.mov` on your Desktop to open it in **QuickTime Player**.
2. Optional: cut the start and end. **Edit → Trim** (`Cmd + T`), drag the yellow handles, click **Trim**, then **File → Save**.
3. Upload to **YouTube** → **Create → Upload video** → choose the file. Set visibility to **Unlisted**.
4. Send me the link, and I'll add it to the top of the README.
5. After judging: `bash infra/pause.sh` to stop the cloud costs.

## Lines to keep handy (print or put on your phone)

| Beat | Supervisor says |
|---|---|
| 1 | Ambuja ka truck aaya hai, 400 bag cement… nahi nahi, 380 bag. Challan 4471. → (interrupt) Ruko, challan 4417 hai. → Haan. |
| 3 | UltraTech se 260 bag… nahi, 250 bag PPC cement aaya, challan 6620. → Haan. → Last entry undo karo. |
| 4 | Ambuja ka ek aur truck, 400 bag, challan 4417. |
| 5 | Aaj 23 log aaye, 4 mistri, Sunil chhutti pe hai. → Haan. |
