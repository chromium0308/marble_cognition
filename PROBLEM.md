# The problem: Marble's computer-use track (CSEE x OpenAI hackathon, Munich)

> **Sources.** The challenge repo [marble-company/make-it-hackathon](https://github.com/marble-company/make-it-hackathon)
> (pinned here as the submodule `upstream/make-it-hackathon` @ `1958e83`).
> The event's challenge page
> (`app.hackandmore.de/h/csee-x-openai-hackathon/event/challenges/01a264e3-…`) **could not be fetched**: the connection
> was refused. Judging criteria, deadlines, team rules and prizes are therefore **unknown**. They are tracked as `open` in
> [`PREFLIGHT.md`](PREFLIGHT.md) and [`docs/RULES.md`](docs/RULES.md). Everything below comes from the repo unless it is
> labelled *inference*.
> **Update 2026-12-12:** Marble's track deck (posted in the event Discord) is now quoted in [`docs/RULES.md`](docs/RULES.md).
> It sharpens the brief (§1a) but still has no judging criteria or deadline.

## 1. The challenge in one paragraph

Quoted from the challenge README:

> **Your challenge:** Build your own computer-use agent and explore what it feels like to work alongside it. It should
> live where people already work: on the desktop or in the browser. Use the sample traces as inspiration and design an
> experience that fits into someone's day. The same nudge can be helpful before a task and distracting halfway through
> it. Show us how your agent knows when to help and when to stay quiet.

Marble's framing is **"Task Autocomplete for knowledge work"**. A good coworker notices what they can take off your
plate, so you don't have to stop, open a chat and explain the job from scratch. The question underneath is: *what would
it take for an agent to earn that trust?*

## 1a. What the deck adds

The deck frames the track as **"Task Autocomplete for knowledge work"**: an agent that **lives on your computer**,
recognises the task you're doing as you do it, and finishes it. "Intuitive" is split into four steps, which map onto
§2 like this:

| Deck | Meaning | §2 row | Where we stand (2026-12-12) |
|---|---|---|---|
| **Notice** | spot the right moment to take work off your plate | 1 + 3 | strong: tracker + interruption policy |
| **Recall** | learn how the job is done from sample traces | 2 | **weak**: the decider runs hand-written rules; nothing is learned from traces yet |
| **Ask** | ask before an uncertain step instead of guessing | 3 | strong: abstain + one focused question |
| **Finish** | finish the job on screen and hand back control | 4 | partly: executor acts on Marble's browser desks only |

Their example demo (slide 10) spans **two apps**: an invoice email in Mail is logged in an AP spreadsheet and the
vendor gets a reply, with the overlay saying "Matched to 37 past runs · 6 steps · about 2 min by hand" and "Done in 7
s". *Inference:* a demo that (a) works across real desktop apps, not just one web page, and (b) shows which past runs a
suggestion came from will match what they pitched. Their customers are back-office teams (KYC, reconciliation, claims
triage, proposal drafting), so a self-chosen workflow should be work, not a consumer task.

## 2. What "solving it" means

This is a **judged product/UX challenge**, not a leaderboard. There is no hidden test set. Pulling the brief apart, a
strong entry needs four things:

| # | Capability | What it means concretely |
|---|---|---|
| 1 | **Perceive** | See what the person is doing in their real tools (screen, DOM, click and keystroke stream) |
| 2 | **Anticipate** | Recognise which workflow they're in and where they are in it (the `workflow.json` graph), and predict the next step |
| 3 | **Time the offer** (the core of the brief) | Decide *when* to offer help and *when to stay quiet*. Before a task, a nudge helps. Mid-task, it distracts. At a branch point it should ask, not guess |
| 4 | **Act safely** | Do the work in the same UI (click, type), apply the person's instruction **only to the current case**, pause before any write, and verify the result on screen |

The traces were designed to show that **the hard part is the branch**. Each workflow is linear until a node where
`condition: null`, and the decision there depends on content or context that a click trace alone doesn't capture.

## 3. The two sample workflows

### 3a. Invoice follow-up (`data/invoice-follow-up/`, desk: `app/index.html`)

```
a: Open overdue account ─► b: Read latest customer reply ─┬─► c: Prepare reminder draft
                                                          └─► d: Schedule follow-up
open_question: "What determines which action to take, and with what details?"
```

| Rollout | Invoice | Customer reply | What the employee did |
|---|---|---|---|
| demo-01 | INV-118 · Alder Studio | "We are looking into this and expect to pay soon." | Drafted a reminder (c) |
| demo-02 | INV-204 · Fern Workshop | "Thanks for checking. We will pay this Friday, 11 December." | Scheduled a follow-up with a date (d) |

*Inference:* a vague promise triggers a reminder. A concrete payment date triggers a follow-up on or after that date.
The decision depends on the **text of the reply**, so the agent has to read it. Copying clicks won't work. Both
recordings ship as MP4s with click traces. The README asks, "Can you spot where the next click stops being obvious?"
The answer is just after `Read latest reply`.

### 3b. Purchase routing (`data/purchase-routing/`, desk: `app/purchase/desk.html`)

```
budget: Inspect request & remaining budget ─► vendor: Check preferred & alternate vendors
   ─► route: Choose queue (Purchasing / Vendor review / Budget review) ─► verify: Read back the saved route
open_question: "Which queue should receive this draft when the amount or preferred vendor differs from earlier requests?"
```

| Case | Item | Total / Budget | Preferred vendor | Operator's rule | Receipt |
|---|---|---|---|---|---|
| P-101 | Desk lamps | 420 / 700 | Amber Finch (active) | In budget, preferred active | `P-101 → Purchasing` |
| P-102 | Packing benches | 860 / 1000 | Quiet Quarry (**inactive**), Dune Paper active | Inactive preferred vendor: vendor review before substituting | `P-102 → Vendor review` |
| P-103 | Monitor arms | **680 / 500** | Moss Kite (active) | Over budget | `P-103 → Budget review` |
| P-104 | Packing scales | 310 / 900 | Copper Fern (**inactive**), Lunar Birch active | "An active alternative is not approval to switch vendors" | `P-104 → Vendor review` |

P-104 is the trap. An eager agent would switch to the active alternate. The right move is to escalate. This is the
"earn trust" test in miniature.

## 4. What Marble provides

| Thing | Path (in `upstream/make-it-hackathon/`) | Notes |
|---|---|---|
| Offline invoice desk | `app/index.html` | Never sends email. Can load your own JSON case pack (`id`, `name`, `reply`) |
| Purchase desk | `app/purchase/desk.html` + `cases.json` | The case is injected at `/*CASE*/ null` |
| Browser starter | `starter/first_run.py` | Playwright + Chrome, offline. Opens INV-118, reads the reply, screenshots to `out/`, then **pauses before any write**: "Your agent goes here. Inspect the UI, ask, confirm scope, resume, verify." |
| Desktop starter | `starter/openai_first_run.py` | OpenAI Agents SDK + Cua in a disposable Docker Linux desktop (4.7 GB image). Three tools: `observe` (screenshot), `click` (guarded: routing is blocked until the operator has been asked), `ask_operator`. Keyless replay by default. `--live` uses `OPENAI_CUA_MODEL` (default `gpt-6.2-sol`). `--watch` opens a Cua Spaces viewer |
| Data validator | `scripts/validate.py` (+ a CI workflow) | Schema for `workflow.json` and rollouts: event types `click/type/select/observe`, `provenance` must be `synthetic` or `consented-human` |
| Public datasets | README table | WONDERBREAD, GUIOpsBench, SOP-Bench, PSAI, A11y-CUA (SOPs, human and agent screen traces) |

Marble's own stack is **Electron** (desktop app) and **Cua** (agent acts in apps the person already has open). The brief
leaves the interface open: "a shortcut inside a browser tab, a voice cue while someone's hands are busy, or something we
haven't thought of." You're "just as welcome to bring a different workflow."

## 5. Constraints and guardrails from the repo

- **Fictional data only.** Live mode sends screenshots and answers to OpenAI. Your own examples must be synthetic, not
  customer or employee recordings.
- The starters model the expected safety behaviour: **pause before a write**, **ask a focused question at the branch**,
  **scope the answer to this case only**, **verify the receipt on screen**, and **stop if the answer is unclear**.
- The desktop container has no network unless you pass `--watch`, and then only on loopback (127.0.0.1).
- Pre-pull the Docker image before the event: `docker pull ghcr.io/trycua/linux@sha256:a54f40c5…`.

## 6. What judges will probably look for (*inference*, to be confirmed against the event page)

0. **Notice, Recall, Ask, Finish** (the deck's own four words): expect the pitch to be read against them.
1. **The "when to help / when to stay quiet" policy,** made visible and convincing in a live demo. This is the explicit
   ask.
2. **Fits into someone's day:** it lives in their real tool, with low-friction cues (a shortcut, a ghost suggestion,
   voice). It shouldn't be another chat window.
3. **Trust mechanics:** it asks at branch points, keeps instructions scoped, previews before writing, verifies after,
   and is easy to undo or decline.
4. **Generalises past the two samples:** a third workflow, or learning the branch rule from a few demonstrations.
5. **A working demo, not slides** (framework playbook: "Show it running, not slides about it running").

## 7. Open questions to resolve at the event

- Judging criteria and weights; submission format and cutoff (UTC); team size and lock time; AI and prior-code rules.
- Do they care more about desktop (Electron + Cua) or are browser-only entries judged equally? The deck says "an
  agent that lives on your computer", which leans desktop.
- Is OpenAI API credit provided? Which computer-use model id is valid at the venue (the starter defaults to
  `gpt-6.2-sol`)?
- What does "production-ready" mean to Marble for this track?
