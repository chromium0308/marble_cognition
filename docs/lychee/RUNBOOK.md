# Lychee: 3-minute "learn it live" runbook

Presenter script for the demo in [`CONTRACT.md`](CONTRACT.md): Lychee watches you file one bug from Slack into Jira, learns
the task from that single demonstration, and next time offers to finish it. Everything is fictional (workspace
"Northwind", project SHOP), offline, and runs in two browser windows.

Deck words to land (PROBLEM.md §1a on `docs/marble-deck`): **Notice** (stay quiet while you work, offer at a pause),
**Recall** ("Matched to N past runs"), **Ask** (the one thing past runs disagree on), **Finish** (file, reply, verify,
undo). Marble's tagline: **"Task autocomplete for knowledge work."**

All on-screen strings below were checked against the code (`runtime.py`, `overlay.js`, `matcher.py`) and by running the
real flow headless: `uv run python scripts/lychee_screens.py` produced every screenshot in [`screens/`](screens/).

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
| **B. With seeded history** | `uv run lychee` | 4 synthetic past runs are loaded; your demonstration is the 5th | `Matched to 5 past runs · N steps · about 1 min by hand`, and the question becomes `P1 or P2? Your 3 past checkout bugs split 2–1.` |

(`N` is the number of recorded steps; the headless run showed 12. "about 1 min" is rounded from how long your own run took,
so a slow demonstration says 1 min, a very fast one also says 1 min, since the minimum is 1.)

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

### Windows

`uv run lychee` opens Chrome with Slack on the left half of the screen and Jira on the right half (it places the windows
itself; if it logs `could not place the windows side by side`, drag them yourself). Zoom both pages (Cmd +) so the
back row can read them. The Lychee
card appears bottom-right of each page.

### Menu bar (optional, for the 2:30 beat)

```sh
cd macos/LycheeMenuBar                 # lives on branch origin/lychee-menubar until it is merged
swift build -c release
scripts/make_app.sh && open .build/app/LycheeMenuBar.app      # menu-bar item "Lychee", no Dock icon
```

Its **Lychee On** toggle runs `uv run lychee` in the repo (always with seeds: it cannot pass `--fresh`) and Off stops it.
The menu shows the mode (silent / hint / offer / ask), the last reason, and "Matched N past runs", read from
`out/lychee/status.json`. If you started Lychee from the terminal, the menu shows **Stop external Lychee (pid N)** instead:
use that to switch off, then **Lychee On** to bring it back. Switching back on reopens both windows from scratch (desks
reset) but keeps what Lychee learned. Details: `macos/LycheeMenuBar/README.md`. This beat was not verified headless;
rehearse it once on the stage machine.

### Cue card (keep it next to the keyboard)

For the hand demonstration on message **M-2** ("Checkout button does nothing on Safari…", Tomas Lindqvist):

| Jira field | Type |
|---|---|
| Summary | `Checkout button does nothing on Safari` |
| Steps to reproduce | `1. Add any item to the cart` / `2. Click Checkout` / `3. Nothing happens. Worked yesterday` |
| Component | Checkout |
| Labels | `safari, regression` |
| Priority | P2 |
| Slack link | `https://northwind.slack.test/archives/bugs/p2` (type it: see Issues, "Copy link" does not reach the system clipboard) |
| Reply in the thread | `Filed SHOP-101: https://northwind.jira.test/browse/SHOP-101` |

Rehearse the by-hand run until it takes about 40 seconds.

---

## 1. The script (3:00)

Keyboard cheat sheet (shown on the card): **Tab** accepts, **Esc** dismisses, **?** says why Lychee is quiet or speaking,
**1 / 2** answer a question, **u** (or Ctrl+Z) undoes. `?` and `u` only work when the caret is *not* in a text field.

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
4. Fill **Summary**, **Steps to reproduce**, **Component** = Checkout, **Labels**, **Priority** = P2, **Slack link** (cue card).
5. Click **Create** (green toast: `Created SHOP-101`, with `https://northwind.jira.test/browse/SHOP-101`).
6. Slack: in the **Reply** box type the filed message, click **Send reply**.

Within a moment the Lychee card on Slack says:

> **`Learned: Slack bug → SHOP ticket (from 1 demonstration)`**

Screenshot: [`screens/01-learned.png`](screens/01-learned.png). The card stays for about 6 s.

> "That's it. One demonstration, nobody wrote a rule. It recorded the steps and which values came from the message."

### 1:10 to 2:30: the second message (Notice, Recall, Ask, Finish)

**1:10 to 1:25, deliver and read.** Click **Deliver next message** (top right of Slack). A new bug appears from Marcus Webb
(M-4, "Checkout page freezes on Firefox…"). Click **Open thread M-4** and read it aloud in one sentence.

**1:25 to 1:45, Notice: it stays quiet while you type.** Click the **Reply** box and start typing, e.g.
`checking the repro on my machine`. Lychee shows nothing. Stop typing and click an empty area of the thread pane (the
caret must leave the box), then press **?** within about two seconds:

> **`Why: Quiet: you typed 1.3 s ago`** (the number is live)

Screenshot: [`screens/02-quiet-typing-why.png`](screens/02-quiet-typing-why.png). Press **Esc** to close the panel.

> "It could have jumped in the moment it recognised the bug. It didn't. A nudge while you type is a distraction. Ask it
> why: it tells you."

(Clear the draft: select all in the Reply box, delete, click away.)

**1:45 to 1:55, Recall: the pause, then the offer.** Leave your hands off the keyboard for about three seconds. After
2.5 s without typing, the card appears:

> **`Tab to file this as a bug`**
> **`Matched to 1 past run · N steps · about 1 min by hand`** (Story B: `Matched to 5 past runs …`)
> `Esc dismiss · ? why`

Screenshots: [`03-offer-matched.png`](screens/03-offer-matched.png) (A), [`09-offer-matched-5-seeded.png`](screens/09-offer-matched-5-seeded.png) (B).

> "It waited for the pause, and it tells me where this comes from: the run I just did."

**1:55 to 2:05, Ask.** Press **Tab**. The card turns into a question:

> **`P1 or P2? You have one past checkout bug on record (P2).`** / `Past runs: P2 ×1` / `1 = P1   2 = P2`
> (Story B: **`P1 or P2? Your 3 past checkout bugs split 2–1.`** / `Past runs: P2 ×2 · P1 ×1`)
> `Press 1–2 to answer · Esc to cancel`

Screenshots: [`04-ask-priority.png`](screens/04-ask-priority.png), [`09b-ask-priority-seeded-split.png`](screens/09b-ask-priority-seeded-split.png).

> "Everything else it can take from the message or from past runs. Priority it can't, because the past disagrees. So it
> asks one question instead of guessing."

Press **2**.

**2:05 to 2:15, preview.** The card becomes **`Ready to file`** with every field: Summary, Steps to reproduce, Component,
Labels, Priority, Slack link, and the last row **`Reply in M-4`**:
`Filed SHOP-<n>: https://northwind.jira.test/browse/SHOP-<n> (n = the new ticket's number)`. Footer: `Tab to file, Esc to cancel`.

Screenshots: [`05-preview.png`](screens/05-preview.png) and, scrolled to the reply row, [`05b-preview-reply-row.png`](screens/05b-preview-reply-row.png).
The field list scrolls: the Slack reply row is below the fold, so scroll the card with the mouse wheel to show it (see Issues).

> "Both writes are shown first: the ticket, and the exact text it will post in Slack. Nothing happens until I press Tab."

**2:15 to 2:30, Finish.** Press **Tab**. Watch Jira (a new `SHOP-102` row appears, toast `Created SHOP-102`) and Slack (the
reply appears in the M-4 thread). Lychee verifies each on screen, then the card shows:

> **`Done in N s`** / **`Filed SHOP-102 · replied in thread`** / **`Undo (5 s) · press u`** / `u or Ctrl+Z undoes it`

(The headless screenshots say `Done in 0.1 s`; the headed run is slowed on purpose so people can follow, a few seconds.)

Screenshots: [`06-filed-undo.png`](screens/06-filed-undo.png), [`07-jira-new-ticket.png`](screens/07-jira-new-ticket.png).

> "It filed the ticket, replied in the same thread with the link, checked both on screen, and gave control back. Five
> seconds to undo." Either press **u** now (it deletes the reply and the ticket through their own Delete buttons; card
> says `Undoing…`) or let the window close. Do **not** undo if the next beat needs SHOP-102 visible; for the demo it is
> stronger to **leave it filed** and say "I can undo for five seconds, a sent Slack message it can only delete, so it only
> does that where the desk lets it."

### 2:30 to 3:00: staying quiet, the switch, close

**2:30 to 2:40, chatter.** Wait for the undo countdown to end (about 5 s after Tab). Click **Deliver next message**: M-5,
Priya Raman, "lunch at 1?". No card appears. Press **?**:

> **`Why: Quiet: not a bug report: No bug-report signals (reads as chatter)`**

Screenshot: [`screens/08-chatter-silent-why.png`](screens/08-chatter-silent-why.png). Esc.

> "Knowing when *not* to help is half the product."

**2:40 to 2:50, the off switch.** In the menu bar click **Lychee** and switch it off (or **Stop external Lychee**): the
windows close and the menu shows it is off. Switch it on: windows return, still knowing the task (learned runs are on disk).
Menu-bar item: a "Lychee" entry with the **Lychee On** toggle, current mode, last reason, "Matched N past runs", Open log
and Quit. It is not in the headless screenshots.

> "You are always in control. One switch."

**2:50 to 3:00, close** on the four deck words:

> "**Notice**: it stayed quiet while I typed and spoke at the pause. **Recall**: it told me which past runs it matched.
> **Ask**: it asked one question where the past disagreed. **Finish**: it filed, replied, verified and let me undo.
> Task autocomplete, learned from one example."

---

## 2. What can go wrong, and the recovery

| Symptom | Cause | Recovery |
|---|---|---|
| The offer never appears | the caret is still in the Reply box (that counts as typing), or a keystroke < 2.5 s ago, or you dismissed it | click an empty area of the page to move the caret out, keep your hands still for 3 s. After one Esc it waits for your next move and offers once more; after two Esc it stays silent for that message (`dismissed 2`): deliver the next bug, or restart |
| Card says `Quiet: this looks like a bug report, but I haven't learned the task yet. Do it once and I'll learn it` | no demonstration saved (story A before step 1:10), or you reset too early | do the by-hand run (0:20 beat) |
| No `Learned: …` line after Send reply | the reply text lacked the key or link, or the wrong thread was open | the reply must be sent in the M-2 thread and contain `SHOP-101` and its URL; retry from a reset |
| `?` does nothing | the caret is in a text field (Lychee deliberately ignores `?` and `u` while you type) | click an empty area first |
| `Matched to 2 past runs` / `from 2 demonstrations` on a fresh story | an earlier rehearsal is saved | `rm -rf out/lychee/runs`, restart |
| Ticket number is not SHOP-101/102 | desks were reloaded mid-demo, or you created extra issues | restart (`Ctrl+C`, relaunch); numbers restart at 101 |
| Windows overlap, not side by side | Chrome refused the window placement (log: `could not place the windows side by side`) | drag them; both are normal Chrome windows |
| Log says `[browser] Chrome not available …; using Playwright's Chromium` | no Google Chrome installed | works as is; if Chromium is missing too, `uv run playwright install chromium` |
| Something odd mid-demo | any | `Ctrl+C` in the terminal (or menu-bar Off), reset, relaunch; the whole story is 3 minutes. Last resort: show the screenshots below |
| Filing fails (card status turns red) | the desk did not show what was expected | Esc, tell the room "it verifies on screen and reports a failure instead of pretending", then undo manually (Delete buttons) or restart |

### Fallback screenshots (if the live demo is dead)

Walk the room through them in this order, with the same lines as above. They were generated by the real flow, headless:

1. [`01-learned.png`](screens/01-learned.png): after one demonstration, "Learned …".
2. [`02-quiet-typing-why.png`](screens/02-quiet-typing-why.png): quiet while typing, `?` shows the reason.
3. [`03-offer-matched.png`](screens/03-offer-matched.png): the offer, "Matched to 1 past run …" (or [`09-…-5-seeded`](screens/09-offer-matched-5-seeded.png) for 5).
4. [`04-ask-priority.png`](screens/04-ask-priority.png): the priority question (or [`09b-…-split`](screens/09b-ask-priority-seeded-split.png) for the 2–1 split).
5. [`05-preview.png`](screens/05-preview.png) and [`05b-preview-reply-row.png`](screens/05b-preview-reply-row.png): every field and the Slack reply.
6. [`06-filed-undo.png`](screens/06-filed-undo.png): "Filed SHOP-102 · replied in thread", Undo (5 s).
7. [`07-jira-new-ticket.png`](screens/07-jira-new-ticket.png): the new row in Jira.
8. [`08-chatter-silent-why.png`](screens/08-chatter-silent-why.png): a chatter message stays silent; `?` says why.

Regenerate any time: `uv run python scripts/lychee_screens.py` (about 30 s, headless, writes to `docs/lychee/screens/`).

---

## 3. Judges' questions: crib

**How does it learn?**
It records what you do in the two pages (clicks, typing, selections, the "Created SHOP-n" toast, your reply) and when a run
completes (thread opened, issue created, reply with the key sent) it stores a *recipe*: the steps, the field values, and
which of those values came from the message. That recipe is also written as a rollout in Marble's schema and passes
Marble's own validator. No hand-written component table: the matcher learns from recipes only (deterministic, no LLM
needed for this path).

**What if past runs disagree?**
It does not guess. A field whose recorded values disagree, and which the message does not explain, becomes a question
with counts: "P1 or P2? Your 3 past checkout bugs split 2–1." With a single run, a field seen only once that the message
does not explain is also asked (that is why the one-demonstration story still asks priority).

**What does it never do without asking?**
Write anything. Offer, then question, then a full preview of the ticket and the exact Slack reply, and only a Tab files
it. Esc cancels at every step (nothing is filed). After two dismissals on a message it stays silent about it. It replies only in the thread of the message it is working on, verifies the ticket and the reply on screen after writing, and reports failure rather than
pretending. Undo is available for 5 s and works through the desks' own Delete buttons; it only undoes what the desk lets it.

**When does it stay quiet?**
While you type (caret in a field, or a keystroke in the last 2.5 s), when the message is not a bug report (chatter), when it
has not learned the task, when the message is already filed, and after you dismiss. `?` always tells you the reason.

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

1. **"Copy link" does not reach the system clipboard.** `slack.html` stores the permalink in `window.__slack.clipboard` and
   shows `Link copied`, but Cmd+V into Jira's **Slack link** field pastes nothing. The presenter has to type the link.
   Suggest writing to `navigator.clipboard` too, or changing the toast.
2. **The preview card hides the Slack reply row.** The field list has `max-height:190px; overflow:auto` (`overlay.js`), so
   the row `Reply in M-n` (the second write the deck promises to preview) is below the fold: Summary through Slack link fill
   the box. A viewer sees "every field" but not the reply unless the presenter scrolls (see `05b-preview-reply-row.png`).
3. **`?` is ignored while the caret is in a text field**, which is exactly when the audience wants to see why Lychee is
   quiet while typing. The presenter must leave the field first, and has about 2.5 s before the quiet reason changes. A
   hint such as "click outside the box, then press ?" would help, or let `?` work with a modifier inside fields.
4. **The "Learned …" line lingers about 6 s** and is still visible in the next scenes (it appears in the quiet and offer
   screenshots next to the new card text). Harmless, but it can read as noise.
5. **Headline numbers are small in the live story**: after one demonstration the offer reads `Matched to 1 past run` and
   the question `You have one past checkout bug on record (P2)`; the "about 1 min by hand" figure is rounded up to a
   minimum of 1 min. Correct, but weaker than the seeded story (`Matched to 5 past runs`). The menu bar cannot start
   Lychee with `--fresh`, so the purely live story must be launched from the terminal.
6. **`Done in 0.1 s`** appears in headless runs (no slow-down); the headed run adds 250 ms per action, so expect a few seconds.
