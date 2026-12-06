# Demo video: complete recording guide

This guide assumes you have never done this before. Follow it top to bottom.

**What you'll make:** one continuous screen recording, about **4½ minutes**, on your Mac, with your voice. No video editing. If a take goes wrong, reset (30 seconds) and record again.

**What the video shows:** a site supervisor records a cement delivery by voice in loud site noise, corrects himself twice, uploads the challan, and confirms. The project manager approves the shortage. Then a clean delivery, an undo, a blocked duplicate, attendance, and the ops console with the measured results.

**You play two voices:**
- **Narrator:** you, in English, explaining to the judges. Munshi **cannot hear** the narrator (see "The one rule").
- **Supervisor:** you, in Hinglish, talking to Munshi.

---

## The one rule: hold Space to talk to Munshi

You'll record in **hold-to-talk** mode. Munshi listens **only while you hold the Space bar**.

- To say a **supervisor line**: press and **hold Space**, say the line, **release Space**.
- To **narrate**: just talk, without touching Space. Munshi ignores it.
- To **interrupt** Munshi while it's speaking: press and hold Space. Munshi goes silent at once, and you say your line.

In this guide:
- 🎙 **HOLD SPACE:** "…" means hold Space while you say it.
- 🗣 **NARRATOR:** "…" means just talk.

After clicking any button with the mouse, **click once on an empty part of the page** before using Space again. Otherwise Space may press the button you just clicked.

---

## Part 1: Get ready (about 25 minutes, the day you record)

### 1.1 The website and the two accounts

Website: **https://munshi-2yg7nwjczq-uc.a.run.app**

| Role | Email | Appears on screen as |
|---|---|---|
| Supervisor | `ramesh@munshi.demo` | Ramesh Kulkarni, Pune site (Tower B) |
| Project manager (PM) | `anita@munshi.demo` | Anita Desai, Pune site |

Both accounts use the **same password**. You'll get it in 1.2. These are ready-made demo accounts and they survive a data reset. An account you create yourself gets wiped when you reset, so don't use one.

### 1.2 Get the password and the reset PIN

1. Press `Cmd + Space`, type **Terminal**, press `Enter`. A window with a text prompt opens.
2. Copy this line, paste it into Terminal (`Cmd + V`), press `Enter`:
   ```
   gcloud secrets versions access latest --secret=munshi-demo-password; echo
   ```
   The line it prints is the **password**.
3. Do the same with this line. It prints the **reset PIN**:
   ```
   gcloud secrets versions access latest --secret=munshi-demo-pin; echo
   ```
4. Write both on paper. Don't paste them into any document, chat or the repo.

If Terminal says you're not logged in: type `gcloud auth login`, press `Enter`, sign in with your Google account in the browser page that opens, then repeat steps 2 and 3.

You do **not** need a "project manager code". It's only for creating a brand-new PM account, and you're using the ready-made one.

### 1.3 Put the challan photo on your Desktop

1. Open **Finder** → go to your project folder `Munshi.ai` → `eval` → `challans`.
2. Find **`challan_ambuja_4417_phone.jpg`**, a phone photo of a printed sample challan: Ambuja, challan 4417, 400 bags.
3. Drag it onto your **Desktop**.

### 1.4 Window 1: the PM, in an Incognito window

A login is shared by all tabs of one Chrome window, so the PM gets a separate **Incognito** window.

1. Open Chrome. Press `Cmd + Shift + N`. A dark **Incognito** window opens.
2. In its address bar type `https://munshi-2yg7nwjczq-uc.a.run.app/login` and press `Enter`.
3. Type the email `anita@munshi.demo` and the password, then click **Log in**.
4. The first time, a page **"What Munshi records, and why"** appears. Click **I understand, continue**.
5. You're on the **PM screen** (see the Screen map). A yellow bar "Get alerts for new approvals" may appear. Ignore it.
6. Press `Cmd + T` (new tab). Open `https://munshi-2yg7nwjczq-uc.a.run.app/console`. This tab is only for resetting.

### 1.5 Window 2: the supervisor, in a normal window

1. Press `Cmd + N` to open a normal (light) Chrome window.
2. Open `https://munshi-2yg7nwjczq-uc.a.run.app/login`.
   - If it goes straight to a supervisor screen with someone else's name, click the **log-out icon** (top right: an arrow leaving a box), then open the login page again.
3. Log in as `ramesh@munshi.demo` with the same password → **I understand, continue**. You're on the **supervisor screen**.
4. Turn on hold-to-talk: at the **bottom right**, click the **Hold-to-talk** switch so it turns dark. This must be done **before** starting; it's locked during a session.
5. Allow the microphone in advance: click the small icon at the **left end of the address bar** → **Microphone** → **Allow**.
6. Press `Cmd + T` and open `https://munshi-2yg7nwjczq-uc.a.run.app/console`. Then press `Cmd + 1` to go back to the supervisor tab.

### 1.6 Make it look good on video

In **both** windows:
- double-click the window's title bar so it fills the screen (don't use full-screen mode);
- press `Cmd + +` once (110% zoom) in each tab;
- press `Cmd + Shift + B` to hide the bookmarks bar.

Shortcuts you'll use:

| Keys | Does |
|---|---|
| `Cmd + `` ` `` | switch between the two windows (the key above Tab, left of 1) |
| `Cmd + 1`, `Cmd + 2` | switch to tab 1 or tab 2 in the current window |
| `Cmd + R` | reload the page |
| `Space` (tap) | start a Munshi session |
| `Space` (hold) | talk to Munshi |
| `Esc` | end the Munshi session |

### 1.7 Sound

- **Noise:** on your **phone**, open YouTube and search **"construction site noise"**. Put the phone next to the laptop. Raise the volume until it's clearly loud but you can still talk over it.
- **No earphones.** The laptop microphone records your voice, the noise, and Munshi's voice from the laptop speakers. Set the laptop volume to about 70%.
- Turn on **Do Not Disturb**: click the Control Centre icon (top-right of the menu bar) → **Focus** → **Do Not Disturb**.
- Quit other apps that make sounds (Slack, Mail, WhatsApp).

### 1.8 Before every take (30 seconds)

1. `Cmd + `` ` `` to the **Incognito** window → `Cmd + 2` (console) → click **Demo tools** (top right) → type the **PIN** → **Reset** → close the panel with **✕**.
2. Still in Incognito: `Cmd + 1` → `Cmd + R` (reload the PM screen).
3. `Cmd + `` ` `` to the **normal** window → `Cmd + 2` → `Cmd + R` → `Cmd + 1` → `Cmd + R`.
4. Check the supervisor screen shows **"Not started"** at the top right and the **Hold-to-talk** switch is **on** (dark).

After a reset the next receipt number is **GRN #1027**, and three trucks are due: Ambuja 400 bags, UltraTech 250 bags, Tata 3,000 kg.

### 1.9 Rehearse once

Do the whole of Part 3 once without recording. Then do 1.8 again and record.

Each supervisor account has **20 voice-minutes per day**. One take uses about 4. A rehearsal and two takes fit.

---

## Screen map (names used below)

**Supervisor screen** (normal window, tab 1):

| Where | What |
|---|---|
| Top bar | the AI MUNSHI logo, "Tower B · Pune", "Ramesh Kulkarni"; at right, the status (**Not started** / **Live**) |
| Left, large area | the **conversation**: your words in white bubbles, Munshi's in black |
| Right column, top | **Current entry**: the read-back slip appears here |
| Right column, middle | **Checks** (what Munshi verified), **Due today** (trucks expected), **Recent receipts** |
| Right column, bottom | the big round **mic button**, and the buttons **Type · Upload challan · Truck photo · End** |
| Pop-up | the **हाँ / नहीं** dialog: a green Yes and a red No |

**PM screen** (Incognito window, tab 1):

| Where | What |
|---|---|
| Top bar | "Pune · Tower B", how many are waiting and ₹ at risk; tabs **To decide · History · Ask · Report** |
| Left list | approvals waiting |
| Right | the selected approval: reason, ₹ at risk, quantities, challan photo, **Approve** / **Reject** |

**Console** (normal window, tab 2):

| Where | What |
|---|---|
| Top | site name, then four numbers: deliveries today, waiting for the PM, exceptions caught, response time |
| **Live entry** | a row of steps: Spoken → Understood → Verified → Read back → Posted → Confirmed → PM |
| **Conversation** | everything said, with a switch **Story / Tool calls and latency** |
| Right | **Trucks due today**, **Stock** |
| Bottom | **Goods receipts** table, **Audit trail** |

---

## Part 2: Start the recording

1. Do the **before-every-take** steps (1.8).
2. Go to the **normal window, tab 1** (the supervisor screen). Click once on the empty conversation area.
3. Start the construction noise on your phone.
4. Press `Cmd + Shift + 5`. A small control bar appears at the bottom of the screen.
   - Click the icon **Record Entire Screen** (a solid rectangle with a small circle).
   - Click **Options** → under **Microphone** choose **MacBook Microphone** → under **Save to** choose **Desktop** → tick **Show Mouse Clicks**.
   - Click **Record**. Recording has started; a small **■** stop button appears in the menu bar at the top.
5. Wait 2 seconds, then begin Beat 0.

---

## Part 3: The script, beat by beat

### Beat 0: Opening (about 20 seconds)

**Screen:** supervisor screen, status "Not started".

🗣 **NARRATOR:** "This is AI Munshi, a voice clerk for Indian construction sites, built on the Gemini Live API. On a real site, deliveries are written in a paper register and checked days later, so short supply and double billing get paid. With Munshi, the supervisor just speaks, in his own words, over the site noise, and every entry is checked before it's saved. Everything you'll see is live."

### Beat 1: A delivery with two corrections and an interruption (about 75 seconds)

**Screen:** supervisor screen.

1. **Tap** `Space` once (don't hold) to start.
   - **You'll hear:** "Namaste Ramesh ji. Aaj 3 truck aane hain. Boliye."
   - **You'll see:** status turns **Live** (red dot); the mic button turns red.

2. 🗣 **NARRATOR:** "A cement truck has arrived. First, the supervisor uploads the challan photo."

3. Click **Upload challan** (right column, bottom) → in the file window click **Desktop** → choose **challan_ambuja_4417_phone.jpg** → **Open**.
   - **You'll see:** "Challan photo sent" in the conversation. Munshi reads the photo with Gemini Flash.
   - Click once on the empty conversation area.

4. 🎙 **HOLD SPACE:** "**Ambuja ka truck aaya hai. 400 bag cement… nahi nahi, 380 bag. Challan number 4471.**" → release Space.
   - **You'll see:** your words appear in a white bubble; the **Checks** list fills in ("Checked against the PO …").
   - **You'll hear:** Munshi starts reading the entry back, or points out that the photo says 4417.

5. **Interrupt:** as soon as Munshi starts speaking the challan number, 🎙 **HOLD SPACE:** "**Ruko. Challan 4417 hai.**" → release.
   - **You'll see and hear:** Munshi stops instantly, then re-reads the challan digit by digit: "chaar chaar ek saat".
   - **On the right:** the **goods-receipt slip**: challan **~~4 4 7 1~~ 4 4 1 7**, quantity **~~400 bag~~ 380 bag** with **PO 400**, and a yellow **Shortage** line ("20 bag kam aaye…"). Status: **Needs PM approval**.

6. 🗣 **NARRATOR (while the slip is on screen):** "Two corrections: 400 became 380 mid-sentence, and I interrupted Munshi to fix the challan number. The read-back shows both, struck through. Munshi also matched the photo and the purchase order: 380 bags arrived against 400 ordered, so this needs the project manager."

7. The **हाँ / नहीं** dialog appears. 🎙 **HOLD SPACE:** "**Haan.**" → release.
   - **You'll see:** the dialog closes; the slip becomes **GRN #1027**, "Posted · PM approval pending", "Sent to the PM: Shortage. Munshi will tell you the decision."
   - **You'll hear:** Munshi confirms it's saved and sent to the PM.

8. 🗣 **NARRATOR:** "Nothing is saved until the supervisor says yes. Munshi checks his own words, not the model's guess."

> **If Munshi asks something else** (for example "Challan pe 400 likha hai, kitne aaye?"), answer it with Space held: "**380 hi aaye, 20 kam hain.**" Then continue from step 7.

### Beat 2: The project manager approves (about 40 seconds; keep it under a minute)

A Munshi session ends by itself after 90 seconds with no supervisor speech, so do this beat without pausing.

1. Press `Cmd + `` ` `` to switch to the **Incognito window** (PM screen).
   - **You'll see:** under **To decide**, a new item: **Short supply · ₹7,700**. It's selected on the right: Short supply, **₹7,700 at risk**, "380 bag Cement OPC 53 · PO 400", GRN #1027, Ambuja Cement, challan 4417, the challan photo, and "Confirmed with: 'haan'".

2. 🗣 **NARRATOR:** "The project manager sees the evidence: the photo, the quantity against the purchase order, and the supervisor's own confirmation."

3. Click the **challan photo** (it opens large), then click anywhere to close it.

4. Click in the **Note** box, type: **debit note raised**. Click **Approve** (green).

5. Press `Cmd + `` ` `` to go back to the **normal window** (supervisor).
   - **You'll hear:** Munshi says the PM approved, for example "PM ne approve kar diya."
   - **You'll see:** the slip shows a green **PM approved · debit note raised**.

6. 🗣 **NARRATOR:** "One click, and the decision is spoken back to the supervisor on site."

### Beat 3: A clean delivery, then undo (about 50 seconds)

**Screen:** supervisor screen. Click once on the empty conversation area.

1. 🎙 **HOLD SPACE:** "**UltraTech se 260 bag… nahi, 250 bag PPC cement aaya. Challan 6620.**" → release.
   - **You'll see:** a new slip: UltraTech Cement, Cement PPC, **~~260~~ 250 bag**, challan **6 6 2 0**, no warnings.

2. The **हाँ / नहीं** dialog appears. This time **click the green हाँ** with the mouse.
   🗣 **NARRATOR:** "In heavy noise, the supervisor can also just tap."
   - **You'll see:** **GRN #1028**, "Posted", and an **Undo** button counting down from 2:00.

3. Click once on the empty conversation area. 🎙 **HOLD SPACE:** "**Last entry undo karo.**" → release.
   - **You'll see:** the slip changes to **GRN #1028 · Reversed**.
   - If Munshi asks to confirm, 🎙 **HOLD SPACE:** "**Haan.**"

4. 🗣 **NARRATOR:** "Undo works for two minutes. It never deletes anything: it writes a reversing entry, so the ledger keeps the full history."

### Beat 4: The duplicate challan is blocked (about 25 seconds)

1. 🎙 **HOLD SPACE:** "**Ambuja ka ek aur truck aaya, 400 bag, challan 4417.**" → release.
   - **You'll see:** a slip **Not saved · Blocked**, "Duplicate", and **Already recorded as GRN #1027**.
   - **You'll hear:** Munshi says this challan is already entered.

2. 🗣 **NARRATOR:** "The same challan can't be entered or paid twice."

### Beat 5: Attendance (about 30 seconds)

1. 🎙 **HOLD SPACE:** "**Aaj 23 log aaye. 4 mistri. Sunil chhutti pe hai.**" → release.
   - **You'll see:** an **Attendance** slip: Present 23, Mistri 4, Absent Sunil.

2. The **हाँ / नहीं** dialog appears. 🎙 **HOLD SPACE:** "**Haan.**" → release. The slip shows **Saved**.

3. 🗣 **NARRATOR:** "Attendance and petty cash work the same way."

4. Press `Esc` (or click **End**) to end the Munshi session. The status returns to **Not started**.

### Beat 6: The ops console (about 40 seconds)

1. Press `Cmd + 2`. **Screen:** the **console**.

2. Move the mouse over each part as you speak:
   - **The four numbers at the top.** 🗣 "Today's deliveries and what's waiting for the PM."
   - **Live entry.** 🗣 "Each entry goes from spoken words to a confirmed transaction."
   - **Conversation.** Click **Tool calls and latency**. 🗣 "Every tool call Munshi made, with its timing. The model itself answers in a fraction of a second." Then click **Story**.
   - **Goods receipts** (scroll down a little). 🗣 "GRN 1027 approved by the PM, 1028 reversed."
   - **Audit trail.** 🗣 "And who did what, and when."

### Beat 7: Results and close (about 25 seconds)

**Screen:** stay on the console.

🗣 **NARRATOR:** "We tested Munshi with real voices on ordinary phones. It got 97.5% of the numbers right on the first pass, and 94.9% after the read-back. Across 377 test runs in construction noise, not a single wrong entry was posted. It costs about three and a half rupees per entry. AI Munshi: speak it on site, and it's verified, posted and approved."

Then:
1. Stop the noise on your phone.
2. Click the **■** stop button in the menu bar. The video is saved to your **Desktop**.

---

## Part 4: If something goes differently

| What happens | What to do (keep recording) |
|---|---|
| Munshi mishears a number | 🎙 hold Space: "**Nahi, 380.**" That's a correction, and it looks good on video. |
| Munshi asks a question | Answer it with Space held, in a few words. |
| Munshi doesn't react when you release Space | Hold Space and say the line again, a little slower. |
| The status shows **Not started** (the session ended) | Tap `Space` to start again, then repeat your last line. |
| The हाँ / नहीं dialog doesn't appear | Click **Yes, save it** on the slip instead. |
| The PM screen doesn't show the new approval | Press `Cmd + R` in the Incognito window. |
| Anything bigger | Stop the recording (■), do 1.8, record again from the start. |

---

## Part 5: After recording (no editing software needed)

1. On your Desktop, double-click the new video (`Screen Recording … .mov`). It opens in **QuickTime Player**. Watch it once.
2. Optional, to cut the start or end: **Edit → Trim** (`Cmd + T`), drag the yellow handles, click **Trim**, then **File → Save**.
3. Upload: open **youtube.com** → click **Create** (camera icon, top right) → **Upload video** → choose the file → Title: "AI Munshi: voice clerk for construction sites (Gemini Live)" → click **Next** until **Visibility** → choose **Unlisted** → **Save**. Copy the link.
4. Send me the link; I'll add it to the top of the README.
5. After judging, in Terminal (inside the `Munshi.ai` folder): `bash infra/pause.sh` to stop the cloud costs.

---

## Cue card (print this or keep it on your phone)

| Beat | Screen | 🎙 Hold Space and say |
|---|---|---|
| 1 | Supervisor | Tap Space to start → Upload challan → "Ambuja ka truck aaya hai. 400 bag cement… nahi nahi, 380 bag. Challan number 4471." → interrupt: "Ruko. Challan 4417 hai." → "Haan." |
| 2 | PM (`Cmd + `` ` ``) | open photo → note "debit note raised" → **Approve** → back (`Cmd + `` ` ``) |
| 3 | Supervisor | "UltraTech se 260 bag… nahi, 250 bag PPC cement aaya. Challan 6620." → click **हाँ** → "Last entry undo karo." |
| 4 | Supervisor | "Ambuja ka ek aur truck aaya, 400 bag, challan 4417." |
| 5 | Supervisor | "Aaj 23 log aaye. 4 mistri. Sunil chhutti pe hai." → "Haan." → `Esc` |
| 6 | Console (`Cmd + 2`) | narration only: top numbers → Live entry → Tool calls and latency → Story → Goods receipts → Audit trail |
| 7 | Console | closing narration → stop noise → ■ |
