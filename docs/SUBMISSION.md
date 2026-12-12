# Submission draft: Marble Personal

> **For Daksh and chromium0308 to edit, then submit.** Written by a Claude builder on 2026-12-12, from main @ `b960d39`.
> Every claim below is backed by code on main, a test on main, or a `LEDGER.md` row. Anything else is labelled
> **not yet** or **not merged**.
>
> **What the organisers ask for (`docs/RULES.md`):** the submission format, judging criteria and length limits are
> still **open**: they were never pasted from the event page. Known: deadline **22:59 UTC** (23:59 Berlin), and the
> qualifying round is a **recorded video** (from chromium0308, not organiser text). So this file has: the text fields
> most forms ask for (title, pitch, description), plus a 3-minute video script. Trim it to the form's limits when you
> see them.

---

## Title
Marble Personal

## One-line pitch
Marble watches your work in its own Chrome window, learns the routines you repeat, and offers to do the repeated
part, asking first and earning the right to act on its own.

## The problem
Marble's brief: a task autocomplete that knows when to help and when to stay quiet. Most assistants need you to stop
and explain the job. A coworker who has watched you do it twice doesn't. But a nudge in the middle of a task is a
distraction, and an agent that acts without earning trust is a risk.

## What it does
- You work as usual in **Marble Chrome**, a separate Chrome profile. Your everyday Chrome is not watched.
- Marble records what you do there: page addresses (no query string or fragment), page titles, clicks, values typed
  into ordinary fields, choices from lists, and a few keys (Enter, Escape, Ctrl+S). Not every keystroke.
- When you have done the same sequence of steps at least twice on one site, it becomes a **routine**.
- When you start that routine again and pause, a small window offers to finish it. Marble does the steps in the page,
  checks each one on screen, and hands back control.
- Everything stays on your computer in `~/.marble/personal/`. It needs no API key.

Run it: `uv run --extra desktop marble`.

## How it knows when to help and when to stay quiet
- **Quiet by default.** No routine, no window. A routine needs at least 2 matching episodes on one site
  (`MIN_SUPPORT = 2`, `personal/routines.py`).
- **Waits for a pause.** Marble only offers when you stop. The pause length is learned from your own rhythm
  (the 90th-percentile gap between your actions × 1.5, kept between 2.5 s and 12 s) once it has 30 gaps; before
  that, 4 s (`pause_after` in `personal/brain.py`). It never acts while you are typing, and any click or key in the page
  stops it mid-run.
- **Picks the window from confidence, trust and risk** (`view.decide` in `personal/view.py`):
  - Confidence under 0.5: a one-line **Hint** that fades away.
  - You don't always do the same thing at this point: **Ask** which ending you want.
  - New routine: **Ask**. After 3 clean approvals in a row: **Offer** (you press the button). After 3 more: **Do**,
    with 5 s to **Undo**. Saying no or undoing moves it back down (`trust.py`, `PROMOTE_STREAK = 3`).
  - Risky steps (send, pay, delete, publish, submit, credentials): never higher than **Offer**, however much trust the
    routine has. If it would have earned Do, Marble **Stops** and says it won't do that step alone.
- **Ignoring it costs nothing.** If you carry on working, the window goes away and the routine is not penalised.
- **Explains itself.** Press `?` to see the routine, how often you have done it, and its current step on the ladder.

## How it learns (learned, not hand-written)
- Routines come from your own episodes, not from rules we wrote. `personal/routines.py` mines action sequences
  repeated in ≥ 2 episodes on the same origin, splits each into a short **trigger** and the **steps** that follow, and
  stops a routine where your history diverges.
- Values are only kept if they were the same every time, or are today's date (stored as `{{today}}`). Marble never
  invents a value: if it varies, the routine stops before that step.
- Where one trigger leads to different endings, it is marked as a branch and Marble asks.
- Trust is learned per routine from your answers (Ask → Offer → Do and back down).
- Offline and deterministic: no model, no network, same input gives the same output.
- Hand-written on purpose: the safety checks (risky-step patterns, secret-field patterns, origin and undo checks) and
  the trust-ladder thresholds. These can only make Marble more careful, never pick an action.

## Privacy and safety
- **Pause before writes.** A new routine always asks first. Writing on its own (Do) has to be earned, and only for
  steps Marble can undo.
- **No secrets stored.** Password, card, CVV, one-time code, IBAN and PIN fields are detected in the page
  (`capture.js`) and again in Python (`capture.py`). Their values are never recorded, and Marble never fills them.
  Nothing is learned across a secret field.
- **Undo.** Filled fields, picked options, checkboxes and same-site navigation can be undone (Undo button for 5 s, or
  Ctrl+Z in the page). A plain button click can't be undone, so routines with such clicks stay at Offer: they never run
  by themselves (`personal/act.py`).
- **Origin boundary.** A routine only acts on the site where it was learned. If a step redirects to another origin,
  Marble stops before writing there and gives no trust credit for it. Sites can be excluded entirely with
  `deny_origins` in `~/.marble/personal/settings.json`.
- **Controls.** Pause, Forget one routine, Forget everything (with a confirm), Quit.
- **Honest limits.** The files in `~/.marble/personal/` are not encrypted.

## What's real and what's not yet
**Real (on main @ `b960d39`):**
- `marble` command: capture (#80), learner (#83), app with Glass views, act and undo (#82).
- `tests/test_personal_*`: **186 passed** in 31 s, headless, no API key, `MARBLE_LLM_OFF=1`; run 2026-12-12 ~20:24 UTC
  on main @ `b960d39`. The capture, act and wiring tests drive a real headless Chrome against local fixture pages.
- From `LEDGER.md` (offline, synthetic sites, builder numbers, with independent rechecks reported in issue #1):
  - **Origin boundary:** on the old code a redirect let a routine change a field on site B. With the fix, B is
    unchanged and the routine stops.
  - **Undo before Do:** on the old code Marble learned a toggle button and a bare-Enter send and ran both on its own
    with no undo. With the fix both stay at Offer. A native checkbox went 3 Ask, 3 Offer, then Do, and Undo restored it.
    A named Send button stayed at Offer through 7 approvals.
  - **Secret barrier and risky sends:** the old learner failed 8 of 9 new cases. With the fix, all 63 learner tests on main pass (included in the 186).
  - **Composer Enter:** plain Enter in a message box is treated as risky. The old code failed all 3 cases.
- Issue #1 (19:21 UTC): a combined run on installed Chrome with a throwaway profile captured 3 work episodes, learned a
  routine, asked before writing, checked both changes, and undid both.

**Not yet / not verified:**
- **Native Glass window on Windows is unverified** with Marble Personal (issue #1, 19:28 UTC). Earlier Glass corner
  checks passed on Windows (`LEDGER.md`, GLASS-corners), but not this app's flow.
- **Real sites with sign-in** (for example Gmail) were not exercised. Tests use fictional local pages.
- **Optional LLM helpers** (`personal/llm_assist.py`, #81, merged 20:22 UTC): naming a routine, explaining a branch, a
  second opinion on risk. On main but **not wired in**: nothing calls them yet. They can only make a step more risky,
  never less, and send no URLs, titles, values or selectors.
- **Linear rich-text editors and menus** (#84): **not merged**.
- It can't undo a plain click, act across sites or apps, work inside embedded frames, drag, upload files, or survive a
  site redesign (the routine has to be learned again). See `docs/PERSONAL.md`.

## How to run
```bash
git clone --recurse-submodules https://github.com/chromium0308/marble_cognition
cd marble_cognition
uv run --extra desktop marble          # opens Marble Chrome + the glass dot
uv run pytest -q tests/test_personal_*.py   # 186 tests, headless, no key
```
Needs `uv` and Chrome. Data goes to `~/.marble/personal/` (change with `--home <folder>`). No API key needed.

## Team
- chromium0308: owner. _(add name)_
- Daksh (Daksh24v): main orchestrator. _(add name)_
- _(add anyone else, e.g. the person behind "Omen" in issue #1)_
- Built with AI coding agents (Claude Code builders and backtesters; Codex earlier on), coordinated in issue #1. The
  owner decides spend, submission and access.

---

## 3-minute demo script (recorded video)
Use a fictional site (a local fixture page or a fake tracker), a fresh `--home` folder, and rehearse once on the
recording machine first: the native Glass window is not verified on Windows.

| Time | On screen | Say |
|---|---|---|
| 0:00–0:20 | Title card, then the desktop with Marble Chrome and the glass dot. | "Marble watches your work in its own Chrome window and offers to do the parts you repeat. It stays quiet until it has a reason." |
| 0:20–0:55 | Do a short routine by hand twice, e.g. open a ticket, set Priority, tick a box, type today's date. The dot stays quiet. | "First time, nothing. It needs to see you do something at least twice. It learns from you, not from rules we wrote." |
| 0:55–1:20 | Start the routine a third time, then pause. The **Ask** window opens. Press `?`. | "I paused, so it asks. `?` shows why: this routine, done twice on this site, at step Ask." |
| 1:20–1:50 | Accept. Marble fills the fields, checks each one, hands back. Repeat a few times (cut the repeats). It moves to **Offer**, then **Do**. | "Three clean approvals and it offers. Three more and it just does it." |
| 1:50–2:10 | On Do: the **Done, with Undo** window. Press Undo; the fields go back. | "Every automatic step has a real undo. If it can't undo it, it doesn't do it alone." |
| 2:10–2:30 | A routine ending in **Send**: it stays at Offer. Type mid-offer: the window goes away. | "Sending, paying, deleting: always your button. And if you just keep working, it gets out of the way." |
| 2:30–2:50 | Click the dot: **What Marble learned**, Forget, Pause. Show the password field it skipped. | "Everything is on this machine. Passwords and card numbers are never stored. Forget one routine or everything." |
| 2:50–3:00 | End card: "Notice. Recall. Ask. Finish." and the repo link. | "Marble Personal: it learns your routines and earns the right to do them." |
