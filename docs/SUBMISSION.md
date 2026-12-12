# Submission draft: Lychee

> **For Daksh and chromium0308 to edit, then submit.** Written by a Claude builder on 2026-12-12, from main @ `799aff2`.
> Every claim below is backed by code on main, a test on main, or a `LEDGER.md` row. Anything else is labelled
> **not yet** or **not merged**.
>
> **What the organisers ask for (`docs/RULES.md`):** the submission format, judging criteria and length limits are
> still **open**: they were never pasted from the event page. Known: deadline **22:59 UTC** (23:59 Berlin), and the
> qualifying round is a **recorded video** (from chromium0308, not organiser text). So this file has: the text fields
> most forms ask for (title, pitch, description), plus a 2-minute video script. Trim it to the form's limits when you
> see them.
>
> **Names.** The product is **Lychee**. Marble is the company that set the challenge. The code still uses older names:
> the `marble` command, the `marble_cognition` package, and on-screen labels such as "Marble Chrome" and "What Marble
> learned". Those are code names only.

---

## Title
Lychee

## One-line pitch
Lychee watches your work in its own Chrome window, learns the routines you repeat, and offers to do the repeated
part, asking first and earning the right to act on its own.

## The problem
Built for Marble's challenge: a task autocomplete that knows when to help and when to stay quiet. Most assistants need
you to stop and explain the job. A coworker who has watched you do it twice doesn't. But a nudge in the middle of a
task is a distraction, and an agent that acts without earning trust is a risk.

## What it does
- You work as usual in Lychee's own Chrome window, a separate Chrome profile. Your everyday Chrome is not watched.
- Lychee records what you do there: page addresses (no query string or fragment), page titles, clicks, values typed
  into ordinary fields and rich-text editors, choices from lists and menus, and a few keys (Enter, Escape, Ctrl+S).
  Not every keystroke.
- When you have done the same sequence of steps at least twice on one site, it becomes a **routine**.
- When you start that routine again and pause, a small corner window offers to finish it. Lychee does the steps in the
  page, checks each one on screen, and hands back control. **Option+L** (Alt+L on Windows) asks it to act right away.
- Everything stays on your computer in `~/.marble/personal/`. It needs no API key.

Run `uv run --extra desktop marble` to start Lychee.

## How it knows when to help and when to stay quiet
- **Quiet by default.** No routine, no window. A routine needs at least 2 matching episodes on one site
  (`MIN_SUPPORT = 2`, `personal/routines.py`).
- **Waits for a pause.** Lychee only offers when you stop. The pause length is learned from your own rhythm
  (the 90th-percentile gap between your actions × 1.5, kept between 2.5 s and 12 s) once it has 30 gaps; before
  that, 4 s (`pause_after` in `personal/brain.py`). It never acts while you are typing, and any click or key in the page
  stops it mid-run.
- **Picks the window from confidence, trust and risk** (`view.decide` in `personal/view.py`):
  - Confidence under 0.5: a one-line **Hint** that fades away.
  - You don't always do the same thing at this point: **Ask** which ending you want.
  - New routine: **Ask**. After 3 clean approvals in a row: **Offer** (you press the button). After 3 more: **Do**,
    with 5 s to **Undo**. Saying no or undoing moves it back down (`trust.py`, `PROMOTE_STREAK = 3`).
  - Risky steps (send, pay, delete, publish, submit, credentials): never higher than **Offer**, however much trust the
    routine has. If it would have earned Do, Lychee **Stops** and says it won't do that step alone. Option+L follows
    the same rule: it does the steps before a risky one, then waits for you.
- **Ignoring it costs nothing.** If you carry on working, the window goes away and the routine is not penalised.
- **Explains itself.** Press `?` to see the routine, how often you have done it, and its current step on the ladder.

## How it learns (learned, not hand-written)
- Routines come from your own episodes, not from rules we wrote. `personal/routines.py` mines action sequences
  repeated in ≥ 2 episodes on the same origin, splits each into a short **trigger** and the **steps** that follow, and
  stops a routine where your history diverges.
- Values are only kept if they were the same every time, or are today's date (stored as `{{today}}`). Lychee never
  invents a value: if it varies, the routine stops before that step.
- Where one trigger leads to different endings, it is marked as a branch and Lychee asks.
- Trust is learned per routine from your answers (Ask → Offer → Do and back down).
- Offline and deterministic: no model, no network, same input gives the same output.
- Hand-written on purpose: the safety checks (risky-step patterns, secret-field patterns, origin and undo checks) and
  the trust-ladder thresholds. These can only make Lychee more careful, never pick an action.

## Privacy and safety
- **Pause before writes.** A new routine always asks first. Writing on its own (Do) has to be earned, and only for
  steps Lychee can undo.
- **No secrets stored.** Password, card, CVV, one-time code, IBAN and PIN fields are detected in the page
  (`capture.js`) and again in Python (`capture.py`). Their values are never recorded, and Lychee never fills them.
  Nothing is learned across a secret field.
- **Undo.** Filled fields, picked options, checkboxes and same-site navigation can be undone (Undo button for 5 s, or
  Ctrl+Z in the page). A plain button click can't be undone, so routines with such clicks stay at Offer: they never run
  by themselves (`personal/act.py`).
- **Origin boundary.** A routine only acts on the site where it was learned. If a step redirects to another origin,
  Lychee stops before writing there and gives no trust credit for it. Sites can be excluded entirely with
  `deny_origins` in `~/.marble/personal/settings.json`.
- **Controls.** Pause, Forget one routine, Forget everything (with a confirm), Quit.
- **Honest limits.** The files in `~/.marble/personal/` are not encrypted.

## What's real and what's not yet
**Real (on main @ `799aff2`):**
- The app: capture (#80), learner (#83), corner window views plus act and undo (#82), Linear rich-text editors and
  menus (#84), Option+L (#85).
- `tests/test_personal_*`: **217 passed** in 43 s, headless, no API key, `MARBLE_LLM_OFF=1`; run 2026-12-12
  ~20:56 UTC on main @ `799aff2` (plus this docs branch). Capture, act, wiring and Linear tests drive a real headless
  Chrome against local fixture pages.
- From `LEDGER.md` (offline, synthetic sites, builder numbers, with independent rechecks reported in issue #1):
  - **Origin boundary:** on the old code a redirect let a routine change a field on site B. With the fix, B is
    unchanged and the routine stops.
  - **Undo before Do:** on the old code a toggle button and a bare-Enter send were learned and run alone with no undo.
    With the fix both stay at Offer. A native checkbox went 3 Ask, 3 Offer, then Do, and Undo restored it. A named
    Send button stayed at Offer through 7 approvals.
  - **Secret barrier and risky sends:** the old learner failed 8 of 9 new cases; the fix passes them.
  - **Composer Enter:** plain Enter in a message box is treated as risky. The old code failed all 3 cases.
- Issue #1 (19:21 UTC): a combined run on installed Chrome with a throwaway profile captured 3 work episodes, learned a
  routine, asked before writing, checked both changes, and undid both.

**Not yet / not verified:**
- **The video's Slack → Linear flow is not merged.** It is PR #90 (`claude/linear-leash-demo`: offer when the message
  arrives, fill from the message, seeded earlier examples). Until it lands, say so or drop the claim.
- **The native corner window on Windows is unverified** (issue #1, 19:28 UTC). Earlier corner-rendering checks passed
  on Windows (`LEDGER.md`, GLASS-corners), but this app's flow did not.
- **Real sites with sign-in** (Slack, Linear, Gmail) are not covered by tests. The tests use fictional local pages.
- **Optional LLM helpers** (`personal/llm_assist.py`, #81): naming a routine, explaining a branch, a second opinion on
  risk. They are on main but **not wired in**: nothing calls them yet. They can only make a step more risky, never
  less, and they send no URLs, titles, values or selectors.
- **Open PRs, not merged:** #88 (attach to the Chrome you already have open), #89 (rehearsal fixes).
- It can't undo a plain click, act across sites or apps, work inside embedded frames, drag, upload files, or survive a
  site redesign (the routine has to be learned again). See `docs/PERSONAL.md`.

## How to run
```bash
git clone --recurse-submodules https://github.com/chromium0308/marble_cognition
cd marble_cognition
uv run --extra desktop marble               # starts Lychee: its Chrome window + the corner dot
uv run pytest -q tests/test_personal_*.py   # headless, no key
```
You need `uv` and Chrome. Data goes to `~/.marble/personal/` (use `--home <folder>` to change it). No API key needed.

## Team
- chromium0308: owner. _(add name)_
- Daksh (Daksh24v): main orchestrator. _(add name)_
- Shaurya: _(add role; sends the Slack message in the video)_
- _(add anyone else)_
- Built with AI coding agents (Claude Code builders and backtesters; Codex earlier on), coordinated in issue #1. The
  owner decides spend, submission and access.

---

## Demo video script (one scenario, about 2:00): Slack → Linear
Source: `docs/demo-video/` on `claude/demo-video-scenarios`. **The code for this flow is PR #90, not merged yet.**
Recorded on Daksh's computer, in the Linear workspace `leash`. Shaurya sends the Slack DM off camera. All data is
fictional. Daksh keeps his hands off the keyboard and mouse between the message arriving and the prompt appearing:
any input stops Lychee. Before recording, seed two earlier examples with `scripts/seed_linear_demo.py` (from #90) into
a fresh `--home` folder.

The Slack message (suggested, Shaurya to confirm; keep the field lines exactly):
```
New issue for Leash 👇
Title: Budget alert fires twice when a call is retried
Description: When an agent call is retried after a 429, Leash sends the spend alert a second time and the dashboard counts the cost twice. Repro: set a $5 budget, force a 429, see two alerts.
Priority: High
Label: Bug
```

| Time | Shot | On screen | Say (suggested) |
|---|---|---|---|
| 0:00–0:15 | Intro | Desktop: Lychee's Chrome window with Slack and Linear tabs, corner dot bottom-right. | "Lychee watches how I work in my browser and notices what I repeat. It only learns from me, and nothing leaves this laptop." |
| 0:15–0:30 | Learned | Daksh clicks the dot: the learned list shows "Slack issue from Shaurya → Linear issue", seen 2 times. Close it. | "It has seen me turn Shaurya's Slack bugs into Linear issues twice." |
| 0:30–0:45 | Message arrives | Slack tab, hands off. Shaurya's DM arrives. | (pause) |
| 0:45–1:05 | Corner prompt | Corner window: **"Shaurya has sent you an issue regarding Leash. Do you want to create one in Linear?"** Buttons `Create in Linear` (Tab) · `Not now` (Esc). Daksh presses `?` for ~3 s. | "Shaurya just sent me a bug. Lychee recognises it and offers, the second it arrives." |
| 1:05–1:35 | Fill | Daksh presses Tab. Lychee opens New issue in `leash` and fills Title, Description, Priority High, Label Bug, then shows "Filled 4 fields from Shaurya's message. Review and press Create." | "It fills in every field from his message: title, description, priority, label." |
| 1:35–1:50 | Create | Daksh checks the issue and **presses Create** himself. Hold 2 s on the created issue. | "But it never presses Create for me. That's my call." |
| 1:50–2:05 | Close | The created issue, corner dot. | "It learns from you, offers at the right moment, and leaves the decisions to you. Lychee, built for Marble's challenge." |

**Why it stops before Create:** creating an issue publishes it, so it's a risky step and stays at Offer (see "How it
knows when to help").

**Fallbacks** (from `shot-list.md`): no prompt within ~4 s: cut and resend. A field fills wrong: Daksh fixes it on
camera or re-takes; never edit the video to fake a fill. Live Slack broken at the deadline: record the offline
rehearsal (`scripts/linear_demo_rehearse.py`, from #90) and say "replaying Shaurya's message".
