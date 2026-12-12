# Lychee: 3-minute "learn it live" runbook

Presenter script for the demo in [`CONTRACT.md`](CONTRACT.md): Lychee watches you file one bug from Slack into Jira, learns
the task from that single demonstration, and next time offers to finish it. Everything is fictional (workspace
"Northwind", project SHOP), offline, and runs in two browser windows.

Deck words to land (PROBLEM.md §1a on `docs/marble-deck`): **Notice** (stay quiet while you work, offer at a pause),
**Recall** ("Matched to N past runs"), **Ask** (the one thing past runs disagree on), **Finish** (file, then reply on its own confirmation, verify,
undo). Marble's tagline: **"Task autocomplete for knowledge work."**

All on-screen strings below were checked against the code (`runtime.py`, `overlay.js`, `matcher.py`) and by running the
real flow headless: `uv run python scripts/lychee_screens.py` produced every screenshot in [`screens/`](screens/) and printed the
card strings quoted below. `uv run lychee --smoke` passes 12/12 on the same code.

---

## 0. Before you walk on stage

### Setup checklist

```sh
git checkout lychee-runbook            # or whichever branch has the demo (needs the lychee runtime + desks)
git submodule update --init
uv sync
uv run playwright install chromium     # only if Chrome is missing (see "What can go wrong")
uv run pytest -q                       # optional sanity check
uv run lychee --smoke                  # optional: scripted end-to-end run, headless, prints PASS/FAIL per step
```

Pick **one** of the two stories:

| | Command | What the audience sees | Offer line at 1:40 |
|---|---|---|---|
| **A. Purely live** (recommended) | `uv run lychee --fresh` | Lychee knows nothing; it learns only from your one demonstration | `Matched to 1 past run · N steps · about 1 min by hand` |
| **B. With seeded history** | `uv run lychee` | 4 synthetic past runs are loaded; your demonstration is the 5th | `Matched to 5 past runs · N steps · about 1 min by hand`, the labels question becomes `Add label 'regression'? 1 of your 2 past runs with this wording had it.` with a `firefox, regression` option, and the priority question becomes `P1 or P2? Your 3 past checkout bugs split 2–1.` |

(`N` is the number of recorded steps; the headless run showed 12. "about 1 min" is rounded from how long your own run took,
with a minimum of 1 min.)

Story A is the honest "learned live" story. Story B reproduces Marble's "Matched to 37 past runs" feel and shows the Ask
beat with real disagreement. Both are rehearsed by the same script; only the numbers differ.

### Reset state (do this before every run, including after each rehearsal)

Lychee saves each live demonstration to `out/lychee/runs/`. The next `uv run lychee` (without `--fresh`) loads it, and the
"Learned" line counts live runs (`from 2 demonstrations`), so a rehearsal pollutes the real thing.

```sh
rm -rf out/lychee/runs          # forget every live demonstration (keeps the log); or: rm -rf out/lychee   (everything)
```

`--fresh` ignores seeds and live runs for that launch but does not delete them: still delete the folder after rehearsing.
The desks themselves (messages, Jira issues SHOP-98..100) always reload from scratch, so ticket numbers restart: your
demonstration creates **SHOP-101**, the live run creates **SHOP-102**.

**Keep the stage clean while Lychee writes.** Lychee refuses to overwrite your unsent work: a half-filled Jira form
(`You have a half-filled Jira form; Lychee won't discard it`) or an unsent Slack draft (`You have an unsent draft in M-4;
Lychee won't overwrite it`) blocks the write. Before the live run, empty the Reply box and close any open Jira form.

### Windows

`uv run lychee` opens Chrome with Slack on the left half of the screen and Jira on the right half (it places the windows
itself; if it logs `could not place the windows side by side`, drag them yourself). Zoom both pages (Cmd +) so the
back row can read them. The Lychee
card appears bottom-right of each page.

### Menu bar (optional, for the 2:30 beat)

```sh
cd macos/LycheeMenuBar
swift build -c release
scripts/make_app.sh && open .build/app/LycheeMenuBar.app      # menu-bar item "Lychee", no Dock icon
```

Its **Lychee On** toggle runs `uv run lychee` in the repo (always with seeds: it cannot pass `--fresh`) and Off stops it.
The menu shows the mode (silent / hint / offer / ask), the last reason, and "Matched N past runs", read from
`out/lychee/status.json`. If you started Lychee from the terminal, the menu shows **Stop external Lychee (pid N)** instead:
use that to switch off, then **Lychee On** to bring it back. Switching back on reopens both windows from scratch (desks
reset) but keeps what Lychee learned. Details: `macos/LycheeMenuBar/README.md`. This beat was not verified headless;
rehearse it once on the stage machine.

**Fallback if the menu cannot detect the runtime** (no "Stop external Lychee" item, or the toggle says Off or is greyed
while the windows are still open): the menu only recognises a runtime whose status file was refreshed in the last 10 s and
whose process is the `lychee` script, so a slow headed run or a Lychee started another way can be missed. Do not fight the
menu: click the terminal that ran `uv run lychee` and press **Ctrl+C**. Both windows close and the runtime stops (the same
effect as Off). To bring it back, run `uv run lychee --fresh` (or `uv run lychee` for Story B) again; what it learned is
still on disk unless you reset.

### Cue card (keep it next to the keyboard)

For the hand demonstration on message **M-2** ("Checkout button does nothing on Safari…", Tomas Lindqvist):

| Jira field | Type |
|---|---|
| Summary | `Checkout button does nothing on Safari` |
| Steps to reproduce | `1. Add any item to the cart` / `2. Click Checkout` / `3. Nothing happens. Worked yesterday` |
| Component | Checkout |
| Labels | `safari, regression` |
| Priority | P2 |
| Slack link | paste it: **Copy link M-2** now fills the real clipboard, so Cmd+V works in the Jira field (checked headless). If a paste ever comes up empty, type `https://northwind.slack.test/archives/bugs/p2` |
| Reply in the thread | `Filed SHOP-101: https://northwind.jira.test/browse/SHOP-101` |

Rehearse the by-hand run until it takes about 40 seconds.

---

## 1. The script (3:00)

Keyboard cheat sheet (shown on the card): **Tab** accepts (the first Tab files the Jira ticket only, a second Tab sends the Slack
reply), **Esc** dismisses (on the reply card it skips the reply and keeps the ticket), **1 / 2 / 3** answer a question, **u** (or
Ctrl+Z) undoes, **?** says why Lychee is quiet or speaking. Inside a text field use **Ctrl+/** for why (it types nothing);
`?`, `u` and the digits only reach Lychee when no field has focus. While Lychee offers or asks something it releases a caret the
desk put in the Reply box by itself, so Tab and the digits work; a box you clicked into or typed in keeps its keys.

**Time budget.** The beats below add up to 3:00 with one-key answers. If you run long, cut in this order: (1) answer the labels
question with one key and say nothing about it (about 5 s back); (2) skip the chatter beat at 2:45 (10 s); (3) do not show the
Ctrl+/ moment at 1:20 to 1:40 (20 s back, but you lose the Notice proof, so do it last); (4) do not press **u**, let the countdown
run while you talk. Never cut the by-hand run or the two Tabs.

### 0:00 to 0:20: hook

Screen: both desks side by side, Lychee idle (no card).

> "Autocomplete finishes your sentence. Marble asked: what if it finished your *task*? Task autocomplete for knowledge
> work. It has to do four things: notice, recall, ask, finish. And the hardest one is knowing when to stay quiet."
> "I'll show it learning a job live, from one example. Nothing is pre-recorded."

(Story B: add "It also has a few past runs on file.")

### 0:20 to 1:10: do it once by hand (Notice what you do; Lychee learns)

Say little; narrate the clicks as you go, in this order (Slack left, Jira right):

1. Slack: click **Open thread M-2**.  "A teammate reports a checkout bug."
2. Click **Copy link M-2** (toast: `Link copied`).
3. Jira: click **Create issue**.
4. Fill **Summary**, **Steps to reproduce**, **Component** = Checkout, **Labels**, **Priority** = P2, and paste the **Slack link** with Cmd+V (cue card).
5. Click **Create** (green toast: `Created SHOP-101`, with `https://northwind.jira.test/browse/SHOP-101`).
6. Slack: in the **Reply** box type the filed message, click **Send reply**.

Within a moment the Lychee card on Slack says:

> **`Learned: Slack bug → SHOP ticket (from 1 demonstration)`**

Screenshot: [`screens/01-learned.png`](screens/01-learned.png). The line clears after about 4 s, so it is gone before the next scene.

> "That's it. One demonstration, nobody wrote a rule. It recorded the steps and which values came from the message."

### 1:10 to 2:45: the second message (Notice, Recall, Ask, Finish)

**1:10 to 1:20, deliver and read.** Click **Deliver next message** (top right of Slack). A new bug appears from Marcus Webb
(M-4, "Checkout page freezes on Firefox…"). Click **Open thread M-4** and read it aloud in one sentence.

**1:20 to 1:40, Notice: it stays quiet while you type.** Click the **Reply** box and start typing, e.g.
`checking the repro on my machine`. Lychee shows nothing. With the caret still in the box, press **Ctrl+/**:

> **`Why: Quiet: your cursor is in a text field`**

Screenshot: [`screens/02-quiet-typing-why.png`](screens/02-quiet-typing-why.png). Press **Ctrl+/** again to close the panel (it types nothing).

> "It could have jumped in the moment it recognised the bug. It didn't. A nudge while you type is a distraction. Ask it
> why: it tells you."

Clear the draft (select all in the Reply box, delete) and click an empty area of the thread pane. An unsent draft would make Lychee
refuse to reply later.

**1:40 to 1:50, Recall: the pause, then the offer.** Keep your hands off the keyboard for about three seconds. After 2.5 s
without typing the card appears:

> **`Tab to file this as a bug`**
> **`Matched to 1 past run · 12 steps · about 1 min by hand`** (Story B: `Matched to 5 past runs …`)
> `Esc dismiss · ? or Ctrl+/ why`

Screenshots: [`03-offer-matched.png`](screens/03-offer-matched.png) (A), [`12-offer-matched-5-seeded.png`](screens/12-offer-matched-5-seeded.png) (B).

> "It waited for the pause, and it tells me where this comes from: the run I just did."

Every card has buttons (**Review**, the answer options, **File it**, **Send the reply**, **Skip the reply**, **Undo**, **Not now**).
If your cursor is in a text box (Slack puts it in Reply when a thread opens) the keys type there; Lychee never moves your cursor
and says so on the card (`click outside it, then press the key, or use the buttons`), so a click on a button always works.

**1:50 to 2:05, Ask (two questions).** Press **Tab**. Lychee asks about labels first:

> **`Add label 'regression'? Only one past run had this wording.`** / `1 regression   2 (no labels)` / a `Not now` button
> `Press 1–2 to answer · Esc to cancel`

Screenshot: [`04-ask-labels.png`](screens/04-ask-labels.png). Press **1**. (Story B: `Add label 'regression'? 1 of your 2 past runs with this wording had it.`,
options `firefox, regression`, `firefox`, `(no labels)`, [`13-ask-labels-seeded.png`](screens/13-ask-labels-seeded.png);
press **1**.) Then priority:

> **`P1 or P2? You have one past checkout bug on record (P2).`** / `Past runs: P2 ×1` / `1 P1   2 P2`
> (Story B: **`P1 or P2? Your 3 past checkout bugs split 2–1.`** / `Past runs: P2 ×2 · P1 ×1`)
> `Press 1–2 to answer · Esc to cancel`

Screenshots: [`05-ask-priority.png`](screens/05-ask-priority.png), [`14-ask-priority-seeded-split.png`](screens/14-ask-priority-seeded-split.png).

> "Everything else it takes from the message or from past runs. Labels and priority are where the past is thin or disagrees,
> so it asks, one key each, instead of guessing."

Press **2** for P2.

**2:05 to 2:15, preview.** The card becomes **`Ready to file`** with every field, fully visible without scrolling: Summary,
Steps to reproduce, Component, Labels, Priority, Slack link, and the last row **`Reply in M-4`**:
`Filed SHOP-<n>: https://northwind.jira.test/browse/SHOP-<n> (n = the new ticket's number)`. Footer: `Tab to file, Esc to cancel`.

Screenshot: [`06-preview.png`](screens/06-preview.png).

> "I see the ticket and the exact text it will post in Slack. Nothing happens until I press Tab, and the two writes are two
> separate yeses."

**2:15 to 2:25, Finish, step 1: the ticket.** Press **Tab**. Lychee files **only the Jira ticket** (a new `SHOP-102` row, toast
`Created SHOP-102`). Then a separate card asks about Slack:

> **`Filed SHOP-102. Reply in thread M-4?`** / `“Filed SHOP-102: https://northwind.jira.test/browse/SHOP-102”`
> `Tab to send the reply, Esc to skip`

Screenshots: [`07-reply-confirm.png`](screens/07-reply-confirm.png), [`09-jira-new-ticket.png`](screens/09-jira-new-ticket.png).

> "The ticket is real now. Posting in the thread is its own decision."

(Pressing **Esc** here sends no reply and keeps the ticket; the card says `Filed SHOP-103 · reply skipped` (no `Done in` line) with the Undo
button: [`10-reply-skipped.png`](screens/10-reply-skipped.png). Show it only if you have 10 s to spare.)

**2:25 to 2:45, Finish, step 2: the reply and the undo.** Press **Tab** again. Lychee posts the reply in the M-4 thread, checks both
writes on screen, then the card shows:

> **`Filed SHOP-102 · replied in thread`** / **`Done in N s`** / an **`Undo (5 s)`** button
> `u or Ctrl+Z undoes it (click Undo if a field has focus)`

Screenshot: [`08-filed-undo.png`](screens/08-filed-undo.png). `Done in` runs from your accept to the verified write (0.3 s in the headless
run; the headed run is slowed on purpose, a few seconds).

**The 5 s undo window starts after the write is verified**, that is, once Lychee has seen the ticket row in Jira and the reply in
the thread, not when you press Tab; the button then counts down from 5. After a skipped reply it starts once the ticket is
confirmed. Undo with **u** when no field has focus, or click the **Undo** button (works with a caret in a field). It deletes the
reply and the ticket through their own Delete buttons (card: `Undoing…`, then `Undone: deleted the reply and SHOP-102`).

> "It filed the ticket, replied in the same thread with the link, checked both on screen, and gave control back. Five seconds to
> undo, counted from when it had checked." For the demo it is stronger to leave it filed and let the countdown end.

### 2:45 to 3:00: staying quiet, the switch, close

**2:45 to 2:50, chatter (cut first if you run long).** Once the countdown has ended and the status line has cleared, click **Deliver
next message**: M-5, Priya Raman, "lunch at 1?". No card appears. Press **?** (no field has focus):

> **`Why: Quiet: not a bug report: No bug-report signals (reads as chatter)`**

Screenshot: [`screens/11-chatter-silent-why.png`](screens/11-chatter-silent-why.png). Esc.

> "Knowing when *not* to help is half the product."

**The off switch (say it over the close, or do it if time allows).** In the menu bar click **Lychee** and switch it off (or **Stop
external Lychee**): the windows close. If the menu does not offer either, press **Ctrl+C** in the terminal that runs Lychee (see
the menu-bar fallback in section 0). Switching on brings the windows back, still knowing the task. The menu bar is not in the
headless screenshots.

> "You are always in control. One switch."

**2:50 to 3:00, close** on the four deck words:

> "**Notice**: it stayed quiet while I typed and spoke at the pause. **Recall**: it told me which past runs it matched.
> **Ask**: it asked one question per thing it could not know. **Finish**: it filed, asked before replying, verified and let me undo.
> Task autocomplete, learned from one example."

---

## 2. What can go wrong, and the recovery

| Symptom | Cause | Recovery |
|---|---|---|
| The offer never appears | the caret is still in the Reply box (that counts as typing), or a keystroke < 2.5 s ago, or you dismissed it | click an empty area of the page to move the caret out, keep your hands still for 3 s. After one Esc it waits for your next move and offers once more; after two Esc it stays silent for that message (`dismissed 2`): deliver the next bug, or restart |
| Card says `Quiet: this looks like a bug report, but I haven't learned the task yet. Do it once and I'll learn it` | no demonstration saved (story A before step 1:10), or you reset too early | do the by-hand run (0:20 beat) |
| No `Learned: …` line after Send reply | the reply text lacked the key or link, or the wrong thread was open | the reply must be sent in the M-2 thread and contain `SHOP-101` and its URL; retry from a reset |
| `?` or `u` does nothing | the caret is in a text field (a typed `?` stays a character) | **Ctrl+/** shows why inside a field; click the **Undo** button instead of `u`; or click an empty area first |
| `You have a half-filled Jira form; Lychee won't discard it` or `You have an unsent draft in M-4; Lychee won't overwrite it` | unsent work in the way (by design) | close the Jira form or clear the Reply box, then accept again |
| `SHOP-n created, reply not sent: you have an unsent draft in M-4 …` | you typed in the Reply box between the two Tabs | the ticket stays; clear the draft and reply by hand, or Undo |
| The menu bar cannot see or stop Lychee | status file older than 10 s, or Lychee not started as the `lychee` script | press **Ctrl+C** in the terminal that runs `uv run lychee` |
| `Matched to 2 past runs` / `from 2 demonstrations` on a fresh story | an earlier rehearsal is saved | `rm -rf out/lychee/runs`, restart |
| Ticket number is not SHOP-101/102 | desks were reloaded mid-demo, or you created extra issues | restart (`Ctrl+C`, relaunch); numbers restart at 101 |
| Windows overlap, not side by side | Chrome refused the window placement (log: `could not place the windows side by side`) | drag them; both are normal Chrome windows |
| Log says `[browser] Chrome not available …; using Playwright's Chromium` | no Google Chrome installed | works as is; if Chromium is missing too, `uv run playwright install chromium` |
| Something odd mid-demo | any | `Ctrl+C` in the terminal (or menu-bar Off), reset, relaunch; the whole story is 3 minutes. Last resort: show the screenshots below |
| Filing fails (card status turns red) | the desk did not show what was expected | Esc, tell the room "it verifies on screen and reports a failure instead of pretending", then click Undo (a ticket that was created keeps its key and stays undoable), delete by hand, or restart |

### Fallback screenshots (if the live demo is dead)

Walk the room through them in this order, with the same lines as above. They were generated by the real flow, headless:

1. [`01-learned.png`](screens/01-learned.png): after one demonstration, "Learned …".
2. [`02-quiet-typing-why.png`](screens/02-quiet-typing-why.png): quiet while typing, Ctrl+/ shows the reason.
3. [`03-offer-matched.png`](screens/03-offer-matched.png): the offer, "Matched to 1 past run …" (or [`12-…-5-seeded`](screens/12-offer-matched-5-seeded.png) for 5).
4. [`04-ask-labels.png`](screens/04-ask-labels.png): the labels question (Story B: [`13-ask-labels-seeded.png`](screens/13-ask-labels-seeded.png)).
5. [`05-ask-priority.png`](screens/05-ask-priority.png): the priority question (or [`14-…-split`](screens/14-ask-priority-seeded-split.png) for the 2–1 split).
6. [`06-preview.png`](screens/06-preview.png): every field and the Slack reply, no scrolling.
7. [`07-reply-confirm.png`](screens/07-reply-confirm.png): ticket filed, separate "Reply in thread M-4?" card.
8. [`09-jira-new-ticket.png`](screens/09-jira-new-ticket.png): the new row in Jira.
9. [`08-filed-undo.png`](screens/08-filed-undo.png): "Filed SHOP-102 · replied in thread", Undo (5 s).
10. [`10-reply-skipped.png`](screens/10-reply-skipped.png): Esc on the reply card, ticket stays, Undo.
11. [`11-chatter-silent-why.png`](screens/11-chatter-silent-why.png): a chatter message stays silent; `?` says why.

Regenerate any time: `uv run python scripts/lychee_screens.py` (about 60 s, headless, writes to `docs/lychee/screens/`).

---

## 3. Judges' questions: crib

**How does it learn?**
It records what you do in the two pages (clicks, typing, selections, the "Created SHOP-n" toast, your reply) and when a run
completes (thread opened, issue created, reply with the key sent) it stores a *recipe*: the steps, the field values, and
which of those values came from the message. That recipe is also written as a rollout in Marble's schema and passes
Marble's own validator. No hand-written component table: the matcher learns from recipes only (deterministic, no LLM
needed for this path).

**What if past runs disagree?**
It does not guess. A label it has seen only once, or any field whose recorded values disagree, and which the message does not explain, becomes a question
with counts: "P1 or P2? Your 3 past checkout bugs split 2–1." With a single run, a field seen only once that the message
does not explain is also asked (that is why the one-demonstration story asks labels and priority).

**What does it never do without asking?**
Write anything. Offer, then questions, then a full preview of the ticket and the exact Slack reply. The first Tab files only the Jira ticket; the Slack reply has its own confirmation card and its own Tab, and Esc there keeps the ticket and skips the reply. Esc cancels at every earlier step (nothing is filed). It never overwrites a half-filled Jira form or an unsent Slack draft. After two dismissals on a message it stays silent about it. It replies only in the thread of the message it is working on, verifies the ticket and the reply on screen after writing, and reports failure rather than
pretending. Undo is available for 5 s after the write is verified and works through the desks' own Delete buttons; it only undoes what the desk lets it.

**When does it stay quiet?**
While you type (caret in a field, or a keystroke in the last 2.5 s), when the message is not a bug report (chatter), when it
has not learned the task, when the message is already filed, and after you dismiss. `?` (or Ctrl+/ inside a field) always tells you the reason.

**Privacy?**
Fictional data only (Northwind, SHOP). The desks are static offline HTML, the browser context is offline (no network), no
external fonts or scripts, no API keys needed to run the demo. Recipes stay in `out/lychee/` on the machine (git-ignored)
and the menu bar only reads a local status file. Nothing is sent anywhere.

**Is this just a macro / RPA?**
A macro replays blindly and cannot tell when not to run. Lychee decides *when* (quiet policy), *what* (fills from the
message and from learned values), *what not to guess* (asks), and checks afterwards. It learned the workflow from one run.

**Does it generalise beyond this task?**
Honest answer: this demo learns one workflow family (Slack bug to Jira ticket) from demonstrations; the policy
(`QuietPolicy`) and the recipe format are generic, the matcher and the executor are specific to these desks. Next step is
the real desktop surface.

---

## 4. Issues found while running this (not fixed here: runtime code was out of scope)

Fixed since the first draft and removed from this list: "Copy link" now uses the real clipboard; the preview shows the reply row
without scrolling; `?` has a field-safe alternative (Ctrl+/); the "Learned" line clears after about 4 s; the Slack reply is a
separate confirmation; the Undo button is clickable; a skipped reply no longer
shows `Done in N s`; the seeded labels question reads `Add label 'regression'? 1 of your 2 past runs with this wording had it.`;
the preview card is placed so it does not cover the message being filed (beside or over the thread pane, or just above/below the
message); every step has a clickable button and the card never moves your cursor.

1. **Headline numbers are small in the live story**: after one demonstration the offer reads `Matched to 1 past run`, the labels
   question `Only one past run had this wording` and the priority question `You have one past checkout bug on record (P2)`;
   "about 1 min by hand" has a 1 min minimum. Correct, but weaker than the seeded story (`Matched to 5 past runs`). The menu
   bar cannot start Lychee with `--fresh`, so the purely live story must be launched from the terminal.
2. **`Done in 0.3 s`** appears in headless runs (no slow-down); the headed run adds 250 ms per action, so expect a few seconds.
   It runs from your accept to the verified write and includes both Tabs' work.
3. **The menu bar's external-runtime detection needs a fresh status file and the `lychee` script name**; when it misses, only
   Ctrl+C in the terminal stops the runtime (section 0). Not verified headless.
4. **Clipboard paste was verified headless with Cmd+V only** (macOS Chromium); Ctrl+V does not paste there, and Windows/Linux
   were not tested.

---

## 5. Running with Leash (optional LLM-drafted ticket text)

One real LLM step, off by default: when Lychee prepares the Jira ticket, an LLM drafts the **Summary** and the **Steps to
reproduce** box from the Slack message, routed through Leash Local. Labels, component and priority still come from the
learned recipe. The draft shows in the same preview card and nothing is filed until you press Tab on it, as today. It runs
only after you accepted the offer and answered the questions (the message is never sent just for being noticed).

| What | How |
|---|---|
| Turn it on (live call) | `uv run lychee --llm-draft` or `LYCHEE_LLM=1 uv run lychee` |
| Offline demo of recorded drafts | `LYCHEE_LLM=replay uv run lychee` (no key, no network) |
| Endpoint | `LYCHEE_LLM_BASE_URL`, default `http://127.0.0.1:4141/app/lychee/v1` (Leash Local, app `lychee`) |
| Model | `LYCHEE_LLM_MODEL`, default `auto` (Leash routes it; no `temperature` is sent) |
| Key | `OPENAI_API_KEY` in the environment (also the Bearer token for Leash's `/api/stats`) |
| Cache | `data/lychee_llm_cache/<hash of model + prompt>.json` (`LYCHEE_LLM_CACHE` to move it) |

Off, no key, a failed or slow call (8 s), or a replay miss: Lychee shows and files the deterministic title and steps exactly
as before. The preview shows one small line under "Ready to file", e.g. `Drafted via Leash · 412 tokens · $0.0003 · saved
$0.0002 (Leash)`. Those numbers are copied from the newest `lychee` entry in Leash's own `GET /api/stats` log; a field Leash
does not report is left out, and nothing is computed or estimated by Lychee. In replay the line carries the recorded numbers
and ends with `· recorded`.

Record the cache once with Leash running (`--dry-run` first; stops at `--max-calls` or when Leash's reported cost reaches
`--budget-usd`):

```sh
uv run python scripts/lychee_llm_record.py --dry-run
OPENAI_API_KEY=... uv run python scripts/lychee_llm_record.py --max-calls 5 --budget-usd 0.50
```

Measured (one recorded live run, 12 Dec 2026 18:40 UTC, Leash Local 0.4.0, 3 synthetic bug messages M-2/M-4/M-6):
- `model auto`: Leash refused all 3 calls with HTTP 400 "Auto routing is not available for this account". Nothing was charged; Lychee fell back to its deterministic title and steps, as designed.
- `LYCHEE_LLM_MODEL=gpt-4.1-mini`: 3 of 3 drafts recorded. Leash's log attributes all 3 to app `lychee` (status 200, `routed: false`, latency 2.3-3.5 s). The API's own usage for the 3 calls was 612 input and 233 output tokens.
- Leash reported **no** tokens, cost, baseline or savings for these calls (they were passed through, not routed), so the card shows "Drafted via Leash" with no numbers. We make no savings claim; that needs auto routing enabled on the Leash account.
