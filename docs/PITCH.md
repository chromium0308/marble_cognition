# Pitch: Marble Cognition, a quiet coworker

8 slides, about 5 minutes with the 3-minute live demo inside slide 3 (runbook: [`DEMO.md`](DEMO.md)).
Every claim below is checked against the code as of 2026-12-11 (branch `claude/review-followups`, PR #20). Items marked **[pending]** depend on work that hasn't
landed; drop or reword them if it still hasn't by T-3 h.

> **Judging criteria are unknown** (`docs/RULES.md` is `open`: the event page couldn't be fetched). This deck is built
> on the brief's own ask plus the playbook's advice for judged tracks (show it running; a production slide). If the
> organisers publish criteria, map each criterion to a slide before rehearsal and cut whatever doesn't map.

---

## Slide 1: The problem

**On the slide:** "The same nudge can be helpful before a task and distracting halfway through it." (Marble's brief)
Below it: two screenshots side by side. A chat window that needs the job explained from scratch, and a coworker who
already knows what you're doing.

**Speaker notes:** Assistants today either wait to be asked, which means stopping and explaining the job, or they
interrupt whenever they have something to say. Marble asked for an agent that lives where people already work and
knows when to help and when to stay quiet. The hard part isn't the clicking. It's the timing, and the branch: the
moment in a workflow where the next step depends on what you just read.

## Slide 2: The insight: timing is the product

**On the slide:** one line: *We treat "when" as a first-class decision, with a reason you can see.*
Three bullets: Quiet while you work · Offer at natural pauses · Ask at the branch it can't settle alone.

**Speaker notes:** Most agents optimise *what* to do. We made *when* an explicit, deterministic, testable policy. Every
moment, the agent decides silent, hint, offer or ask, and attaches a human-readable reason. Press "?" and you see it:
"Quiet: you typed 1.0 s ago." That's what makes it trustworthy: you can audit the silence, not just the help.

## Slide 3: Live demo (3 minutes)

**On the slide:** nothing but the desk. Run [`DEMO.md`](DEMO.md) beats 1 to 4.

**Speaker notes:** (Follow the runbook lines.) Quiet while I work, "?" says why → offer at the branch, Tab, verified
on screen → P-104: won't switch to the active alternate vendor, cites the operator → a dispute: one focused
question, answer applies to this case only. Fallback: `docs/img/` screenshots in order, or `uv run marble-demo --smoke`.

## Slide 4: How it decides *when*

**On the slide:** the policy table (from `src/marble_cognition/policy.py`; first match wins):

| Situation | Mode | Reason shown |
|---|---|---|
| Agent is acting, caret in a text field, or a keystroke < 2.5 s ago | SILENT (no exceptions) | "you typed 1.0 s ago" |
| Dismissed 2× on this case | SILENT for the rest of the case | "you dismissed 2 suggestions…" |
| Mid linear segment (obvious next click) | SILENT; HINT only if ≥ 90 % sure and you've paused ≥ 4 s | "you're on an obvious step" |
| At the branch, paused ≥ 1 s, confident (≥ 80 %) | OFFER | the rationale + confidence |
| At the branch, unsure or no rule applies | ASK one focused question | "the reply raises a dispute…" |
| Case done, paused ≥ 1 s | OFFER the next case | "INV-118 is saved; INV-204 is still open" |

Trust adaptation: offer bar = 80 % + up to 15 points, scaled by your dismissal rate (smoothed with 2 pseudo-accepts,
so one early Esc only moves it +5). Accepts earn trust back. A proposal that misses the raised bar becomes a question.

Numbers strip **[pending #6]**: "Replayed Marble's traces: interruptions while typing **0** · branch agreement **6/6**."
Until #6 lands, show instead: "Unit test sweeps every phase × timing: never speaks while you're working" and "200 unit
tests pass" (count on PR #20; re-count before the event).

**Speaker notes:** The policy is pure: no clock, no I/O, so it's unit-testable and replayable. The invariant "never
interrupt someone who is working" is checked by a sweep test across every phase and timing, including deliberately
aggressive configs. The trust curve is deliberately slow: one Esc shouldn't make it go mute, but a pattern of Esc
should raise the bar. And when it isn't sure, it asks rather than offers, because a question is cheaper to ignore than
a wrong action.

## Slide 5: How it decides *what*

**On the slide:** two columns.

*Invoice (reads the reply):* concrete future date → follow-up on the next business day after it · vague promise →
reminder with a drafted body · dispute, already paid, not received, wrong amount, copy request, partial payment, new
contact, bank-details change, past date → **abstain** with a question specific to that issue.

*Purchase (rules from operator feedback, each citing its demo):*
`preferred vendor inactive → Vendor review, never switch` (P-102, P-104) · `over budget → Budget review` (P-103) ·
`in budget + preferred active → Purchasing` (P-101) · two rules conflict → low confidence + a question · nothing
matches → ask.

**Speaker notes:** The click trace alone can't decide the branch; the content can. So the decider reads what's on
screen: the reply text, the budget, the vendor list. For purchases, each rule is written from the operator's own words
in Marble's four demonstrations, and the proposal carries that quote as evidence, so "why Vendor review?" is answered
with "P-104: an active alternative is not approval to switch vendors." Be precise if asked: we distilled these rules
by hand from the feedback; they are not machine-learned. The optional LLM (with an API key) is a second opinion that
can only make the answer stricter, turning an action into a question, never adding or swapping an action. The demo
and CI run rules-only.

## Slide 6: Safety: it never writes without you

**On the slide:** five icons:
1. **Accept before write.** Nothing changes until you press Tab on an offer. Esc dismisses; Esc on a question means
   "stay out of this case".
2. **Case-scoped answers.** Your answer becomes an offer for *this* case only, and the card says so ("applies to
   INV-310 only"). Ambiguous answer → it asks once more; still ambiguous → it stays quiet. It never guesses.
3. **Verify on screen.** After acting, it reads the status or receipt back off the page, and reports "Done · verified"
   only if it matches. It refuses to act if a different case is on screen.
4. **Undo for 5 s.** After a write the card says "Ctrl+Z to undo (5 s)". Invoice: restores the prior saved
   result; if the case was Open, it clears the field and says the desk can't set the case back to Open. Purchase:
   the desk locks once routed, so the card says so up front: "Routing can't be undone here: ask Purchasing".
5. **Your clicks stay yours.** Its own clicks are tagged and never mistaken for yours; it never re-offers an action on
   a case you've already saved.

**Speaker notes:** These are Marble's starter behaviours (pause before write, ask at the branch, scope to the case,
verify) made into product features. On undo, claim exactly what it does: it never pretends. Where the desk can't
reverse a write (routing; returning a case to Open), the card says so instead of faking it.

## Slide 7: Production: how this ships inside Marble

**On the slide:** architecture diagram:

```
 Person's own app (browser tab today; Electron/Cua desktop next)
   │ DOM events (click / type / select / focus)          ▲ same-UI actions (click, fill)
   ▼                                                     │
 Tracker ── workflow.json → node + phase           Executor ── act → read back → verified
   │                                                     ▲
 Decider ── screen facts → proposal + evidence      Tab = accept
   │      (rules; optional LLM can only be stricter)     │
 Policy  ── activity → silent / hint / offer / ask ──► Overlay (shadow DOM card, "?" why-line)
```

Bullets:
- **Plugs into Marble's stack.** The core (`tracker`, `decider`, `policy`) is pure Python with typed contracts
  (`models.py`) and no UI dependency. Browser surface today (Playwright + a shadow-DOM overlay on unmodified pages).
  Desktop surface: Marble's Cua + Agents SDK starter, where `ask_operator` fires only when our policy says ASK.
  **[pending #9: blocked on Docker; not built yet.]** Plan (not built): in Electron the overlay would be the same card in a frameless
  always-on-top window, with events from Cua's observations instead of DOM listeners.
- **Local-first privacy.** The demo runs offline (`offline=True` browser context, rules-only decider). Nothing leaves
  the machine unless you set an API key; then only the case's text facts and the proposed action go to the LLM
  reviewer, not screenshots.
- **CI.** Schema check of the traces, unit tests, a headless browser smoke of both desks, and the backtest once it
  exists. Runs on every PR (#17: green on GitHub; not merged to `main` yet, so say "runs on every PR", not "on main").
- **Scales across workflows.** A new desk = its `workflow.json` (Marble's own schema) + a few demonstrations with
  operator feedback. The tracker maps events to nodes from the workflow's own labels plus a small alias table; the
  policy is workflow-agnostic and needs no change. What you write per workflow today: label aliases, a fact reader
  for the page, the branch rules, and the executor's actions for that desk.

**Speaker notes:** Juries reward a credible path to production. The policy, the part that answers Marble's question, is
the part that doesn't change per workflow. Be honest about what is per-workflow today (branch rules, fact reading,
executor); the next step is generating the branch rules from the demonstrations' feedback with an LLM and keeping them
only if the backtest agrees. Ask Marble what "production-ready" means to them at the presentation (open question in
`PROBLEM.md` §7) and adjust this slide.

## Slide 8: What's next

**On the slide:**
- Backtest numbers in CI on every change (#6) and a holdout of unseen cases (#7), so the policy is tuned on evidence.
- Desktop surface on Cua inside Marble's Electron app (#9).
- Full undo where the desk can't reverse today (reopen a case, un-route), via the app's own API rather than the UI.
- Rules from demonstrations: propose branch rules from operator feedback, keep them only if the replay agrees.
- Per-person timing: learn each person's natural pause length instead of a fixed 1 s.

**Speaker notes:** Close on the question Marble asked: what would it take for an agent to earn trust? Our answer:
make the silence as deliberate and visible as the help, ask at the branch, and never write without a yes.

---

## Likely Q&A

1. **"Isn't this just hard-coded rules for two demos?"** The *what* is rules today, on purpose: deterministic, cited,
   testable. The *when* is generic and doesn't know which workflow it's in. The invoice rules already handle replies
   beyond the two samples (disputes, already paid, past dates, bank-detail changes) by asking. Per-workflow rule
   generation from demonstrations is the next step, gated by the replay.

2. **"How do you know it's not interrupting?"** Two hard invariants are checked by tests: never while the agent is
   acting, the caret is in a field, or you typed in the last 2.5 s; and silent for the rest of a case after two
   dismissals. A sweep test runs every phase and timing, including deliberately aggressive settings. **[pending #6]**
   The trace backtest counts interruptions on Marble's recordings.

3. **"Where's the AI?"** The core is deterministic so it's auditable. An LLM is an optional reviewer that can only
   veto (turn an offer into a question). That's the right shape for trust: the model can make the agent more careful,
   never more eager.

4. **"Why 2.5 s and 1 s?"** Starting values from the design, chosen so the typing cue covers a mid-sentence pause and an
   offer appears at a natural stop. They're one config object (`PolicyConfig`); the backtest is how we'd tune them,
   and per-person timing is on the roadmap.

5. **"What if it's wrong at the branch?"** It only offers when confident, and you accept with Tab, so a wrong offer
   costs one Esc. Esc raises its bar a little; two on one case and it goes quiet for that case. Below the bar, it asks
   instead of offering.

6. **"What happens with an instruction like 'always do X'?"** It applies your answer to the current case only, and
   says so on the card. The next case gets its own decision (we show this live with INV-311). Standing rules would
   need an explicit, reviewable rule change, not a side effect of answering a question.

7. **"Does it work on the desktop / in Marble's Electron app?"** The browser surface works today on Marble's
   unmodified desks. The desktop surface on Marble's Cua starter is designed (the policy gates `ask_operator`) but not
   built: our Docker setup was blocked. The core has no browser dependency.

8. **"What data leaves the machine?"** In the demo, none: the browser context is offline and the rules run locally.
   With an API key, the LLM reviewer receives the case's text fields and the proposed action, not screenshots. All
   data in this project is fictional, per Marble's rules.

9. **"How would you add a third workflow?"** Drop in its `workflow.json` and a few demonstrations with operator
   feedback, add label aliases and a fact reader for its page, write (later: generate) the branch rules, and map its
   actions in the executor. The policy and overlay don't change.

10. **"Can I undo what it did?"** Yes, for 5 s: Ctrl+Z. On the invoice desk it restores the prior saved result. Two
    honest limits, both stated on the card: the desk can't set a case back to Open (we clear the field and say so), and
    a purchase route is locked once saved ("Routing can't be undone here: ask Purchasing"). And every write needed your
    Tab first.
