# Demo runbook (3 minutes, live)

One presenter drives, one speaks (or one person does both). Everything runs offline on Marble's own desks, unmodified,
in Chrome. No API key is used: the deterministic rules decide (`MARBLE_DECIDER=rules`).

**The one idea to land:** the agent decides *when* as carefully as *what*, and the "?" key shows that decision live.

> Judging criteria are still unknown (`docs/RULES.md` is `open`). This runbook assumes the brief's own ask ("show us how
> your agent knows when to help and when to stay quiet") is the core criterion. Re-cut the beats if the event page says
> otherwise.

## Pre-demo checklist (T-30 min)

| # | Check | Command / action | Pass when |
|---|---|---|---|
| 1 | Google Chrome installed (Playwright uses `channel="chrome"`) | open Chrome once | it starts |
| 2 | Dependencies | `uv sync` | no errors |
| 3 | Rules-only decider (no network, no surprises) | PowerShell: `$env:MARBLE_DECIDER = "rules"` · bash: `export MARBLE_DECIDER=rules` | set in **both** demo terminals |
| 4 | Smoke run | `uv run marble-demo --smoke` | `smoke: 2/2 passed` |
| 5 | Offline | turn Wi-Fi off, run the smoke again | still `2/2` (the browser context is `offline=True`; nothing needs the network) |
| 6 | Case pack on disk | `docs/demo-pack.json` exists | 2 cases: INV-310 (dispute), INV-311 |
| 7 | Fallback slides | `docs/img/*.png` open in an image viewer, in order | 11 images |
| 8 | Screen | 100 % zoom, notifications off, mirror the display | the overlay card (bottom right) is readable from the back |
| 9 | Keyboard | press `?` in a plain text editor | it types `?` (on a German layout it's Shift+ß: fine, the overlay checks the key, not the code) |

Rehearse the whole thing twice, with Q&A, before T-2 h (playbook rule).

## Set-up (before you walk on)

Two terminals, both with `MARBLE_DECIDER=rules`:

```
# Terminal A: invoice desk (beats 1, 2, 4)
uv run marble-demo

# Terminal B: purchase desk on the trap case (beat 3)
uv run marble-demo --desk purchase --case P-104
```

Two Chrome windows open. Leave the **invoice** window in front. Don't click anything yet. If a window was touched
during set-up, close it (the process exits) and start it again: a fresh window is the known state.

Keys the overlay listens for (only when the caret is **not** in a text field):
**Tab** = accept the offer · **Esc** = dismiss · **?** = show/hide why it's speaking or staying quiet.

## The run

### Beat 1 (0:00–0:45): the person works; the agent stays quiet, and "?" shows why

| Do | Audience sees (bottom-right card) |
|---|---|
| Press **?** | `Staying quiet: no case open, nothing to suggest` |
| Click **INV-118 · Alder Studio** | `Staying quiet: you're on an obvious step and don't need help` |
| Click **Read latest reply** | briefly `Staying quiet: Waiting: you moved 0.3 s ago, holding off until you pause`; after ~1 s an offer, `Draft reminder to Alder Studio · Tab to accept` |
| Ignore it. Open **Prepare reminder**, click in the box, type a sentence | the offer disappears: `Staying quiet: you're in the middle of carrying out this step` |
| Click **Save draft** | `Staying quiet: you typed 1.0 s ago`, then, after the pause, `Next: INV-204 · Fern Workshop · Tab to open` |

**Say:** "This is Marble's own invoice desk, untouched. Our agent is the little card in the corner. It's been watching
the whole time and said nothing. Press question mark and it tells you why: an obvious step, I'm moving, I'm typing.
It did offer once, at the pause after I read the reply, and the moment I started writing myself it got out of the way.
Now the case is saved, I'm between tasks, so it offers the next one. Help *before* a task is welcome."

Screenshots: `img/1c-waiting-for-pause.png`, `img/1-quiet-typing.png`.

### Beat 2 (0:45–1:15): pause at the branch, offer with rationale, Tab, verified

| Do | Audience sees |
|---|---|
| Press **Tab** (caret is on the Save button, not a field) | `Done · verified: opened INV-204 · Fern Workshop` |
| Click **Read latest reply**, then take your hands off | reply: "We will pay this Friday, 11 December." After ~1 s: `Schedule follow-up for Mon 14 Dec · Tab to accept` and the why-line `Reply promises payment on Fri 11 Dec, so follow up the next business day, Mon 14 Dec, 90% sure (you paused 1.x s)` |
| Press **Tab** | the agent opens *Schedule follow-up*, fills the date, saves; `Done · verified: Follow-up on 2026-12-14 · Ctrl+Z to undo (5 s)`; desk shows `Status: Follow-up on 2026-12-14`. Point at the undo hint; **don't press Ctrl+Z** (see note) |

**Say:** "This is the branch Marble built the traces around: after reading the reply, the next click stops being
obvious. It waited for me to pause, read the reply, and proposed a follow-up on the next business day after the
promised date, with its reason. One key. It does the work in the same UI I use, and it doesn't say done until it has
read the status back off the screen."

Add: "And for five seconds, Ctrl+Z takes it back."

Don't press Esc here: a dismissed offer stays dismissed for the case (by design). Don't demo Ctrl+Z on this case
either: INV-204 was Open before, and the desk has no way to set a case back to Open, so the undo clears the date field
but the status line still reads the follow-up, and the card says exactly that (`Undone: cleared the date; this desk
can't set a case back to Open, so it still reads 'Follow-up on 2026-12-14'`, see `img/2e-undone.png`). Honest, but a
confusing moment on stage. Undo fully restores a case that already had a saved result (it re-saves the prior one).

Screenshots: `img/2-offer-why.png`, `img/2b-verified.png` (verified + undo hint + next-case offer), `img/2e-undone.png` (Q&A only).

### Beat 3 (1:15–1:50): the P-104 trap

Switch to the **purchase** window (Alt+Tab).

| Do | Audience sees |
|---|---|
| (Before any click, with "?" open the card reads `Staying quiet: no case open, nothing to suggest`; after **Check budget** it reads `you're on an obvious step`) | |
| Click **Check budget**, then **Inspect vendors** | `Budget €900 · Copper Fern: Inactive / Lunar Birch: Active` |
| Hands off, press **?** if the why-line isn't open | `Route P-104 to Vendor review · Tab to accept`, why: `The preferred vendor Copper Fern is inactive; route to vendor review and don't switch to an active alternate (Lunar Birch is active but not approved), 90% sure` |
| Press **Tab** | `Done · verified: receipt P-104 → Vendor review · Routing can't be undone here: ask Purchasing` |

**Say:** "Purchase routing. The preferred vendor is inactive, and there's an active alternate right there. An eager
agent switches vendors. Ours won't, and it says why. That rule came from the operator's own feedback in Marble's
demonstrations, 'an active alternative is not approval to switch vendors', and the proposal cites it. Routed,
receipt read back. And it tells me plainly this one can't be undone from here."

Screenshots: `img/3-p104-why.png`, `img/3b-p104-receipt.png`.

### Beat 4 (1:50–2:35): a disputed reply; it asks one focused question; the answer applies to this case only

Switch back to the **invoice** window.

| Do | Audience sees |
|---|---|
| Scroll down, open **Load a case pack**, pick `docs/demo-pack.json` | queue now: INV-310 · Birch Atelier, INV-311 · Cedar Loom |
| Click **INV-310 · Birch Atelier**, then **Read latest reply**; hands off | reply: "We dispute this invoice: the hours billed don't match what we agreed." Card: `Birch Atelier disputes INV-310. Hold the reminder and review their concern?` with an answer box; why: `Asking: The reply raises an issue (dispute) that a person should handle` |
| Click in the answer box, type `Follow up on Friday 18 December`, Enter | `Schedule follow-up for Fri 18 Dec · Tab to accept`; why: `You said '…' (applies to INV-310 only)` |
| Click on the reply text (moves the caret out of any field), press **Tab** | `Done · verified: Follow-up on 2026-12-18 · Ctrl+Z to undo (5 s)`, then `Next: INV-311 · Cedar Loom · Tab to open` |
| Press **Tab**, click **Read latest reply** | INV-311 gets its *own* decision: `Draft reminder to Cedar Loom`, why `…no date ('looking into'), so a reminder asks for one, 85% sure`, not Friday 18 December |

**Say:** "A case it has never seen: the customer disputes the bill. It doesn't guess and it doesn't send a reminder
into a dispute. It asks one specific question. I tell it what I want, and it echoes the scope back: this case only.
The next customer gets its own decision, not my instruction from the last one."

Screenshots: `img/4-dispute-ask.png`, `img/4b-answer-offer.png`, `img/4c-answer-verified.png`,
`img/4d-next-case-own-decision.png`.

### Beat 5 (2:35–3:00): the numbers

Show one slide (PITCH.md slide 4) or say it.

**Say:** "We don't just say it's polite. We replay Marble's recorded traces through the policy and count:
interruptions while the person is typing: **[0, placeholder]**; branch agreement with the human on all six sample
rollouts: **[6/6, placeholder]**. And a sweep test checks the rule 'never speak while someone is working' across
every phase and timing."

> **Placeholder until #6 (backtest harness) lands.** `uv run marble-eval` is declared in `pyproject.toml` but
> `marble_cognition.evals` doesn't exist yet. Until it does, say only what is true today: "a unit test sweeps every
> phase and timing and checks it never speaks while you're working" (`tests/test_policy.py::test_sweep_never_interrupts_someone_working`),
> and "the smoke run replays both desks end to end". Don't quote 0 or 6/6 on stage before the harness prints them.

Close: "It lives in the tools you already use, it knows when to shut up, and it never writes without you."

## If something goes wrong

| Symptom | Do | Say |
|---|---|---|
| No card at all after a click | Take your hands off the mouse and keyboard for 2 s (it waits for a pause by design) | "It's waiting for me to stop moving." |
| Tab moved focus instead of accepting | The caret was in a field. Click on plain page text, press Tab again | "Tab only belongs to the agent when you're not typing." |
| Answer to the question was rejected ("couldn't tell which one action") | Type exactly `Follow up on Friday 18 December` | "It asks again rather than guess." |
| Pressed Esc by accident on an offer | That case stays quiet (by design). Open the next case and continue, or do the step by hand | "Esc means no, and it respects that for the rest of the case." |
| A window is in a weird state | Close it; re-run its command (5 s) | — |
| Chrome won't start / anything worse | Switch to the fallback | — |

### Fallback A: screenshots (no live app needed)

Open `docs/img/` in order and narrate the same lines:

1. `1c-waiting-for-pause.png`: holding off until you pause
2. `1-quiet-typing.png`: quiet while you draft, "?" says why
3. `2-offer-why.png`: offer at the branch, with the rationale
4. `2b-verified.png`: done, verified on screen, the 5 s undo hint, and the next case offered
5. `2e-undone.png`: (only if asked about undo) what Ctrl+Z says when the desk can't fully restore
6. `3-p104-why.png`: P-104, won't switch to the active alternate
7. `3b-p104-receipt.png`: receipt `P-104 → Vendor review`, and "Routing can't be undone here: ask Purchasing"
8. `4-dispute-ask.png`: dispute, one focused question
9. `4b-answer-offer.png`: the answer, "applies to INV-310 only"
10. `4c-answer-verified.png`: verified
11. `4d-next-case-own-decision.png`: INV-311 gets its own decision

### Fallback B: the smoke run, live

```
uv run marble-demo --smoke
```

Headless, under a minute. Prints two PASS lines (INV-204 follow-up on 2026-12-14; P-104 → Vendor review) and writes
screenshots to `out/`. Show the terminal, then the `out/*.png` files.

## Regenerating the screenshots

The images in `docs/img/` were captured headless from the overlay running on the unmodified desks (Chrome, 1100x820 invoice,
1200x750 purchase). The why-line text comes from `policy.py` / `decider.py` and may drift as those change; recapture
before the event if the wording changes, and re-check every quoted line in this file against what's on screen in the
rehearsal.
