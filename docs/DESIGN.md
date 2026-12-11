# Design: Marble Cognition, a quiet coworker

**One line:** the agent watches the workflow you're already in. It stays silent while you're working, offers to take the
next step at natural pauses, and asks one focused question at the branch it can't settle alone. Before any write it shows
exactly what it will do, then does it in the same UI and verifies the result on screen.

## Why this answers the brief
The brief asks us to "show how your agent knows when to help and when to stay quiet". We make that decision **explicit,
testable and visible**:
- a deterministic **interruption policy** (`policy.py`) with a reason attached to every decision ("silent: you typed 0.8 s ago");
- a **"?" key** that shows that reason live, so judges can see the agent thinking about *when*, not just *what*;
- a **backtest** (Codex lane) that replays Marble's traces and checks two things: we never interrupt mid-action, and we
  pick the same branch the human did.

## Pipeline
```
UI events ──► Tracker ─────► TrackerState (phase: idle / in_task / at_decision / acting / done)
Screen facts ──► Decider ──► Proposal (action + confidence + rationale + evidence, or abstain + question)
Activity (typing, focus, dismissals) ──► Policy ──► Nudge (silent / hint / offer / ask, + reason)
Nudge ──► Overlay (Tab = accept, Esc = dismiss, ? = why) ──► Executor (preview → act → verify)
```
The contracts are in `src/marble_cognition/models.py`.

## When to help vs stay quiet (policy v1, to be tuned against the backtest)
| Situation | Mode | Why |
|---|---|---|
| Typing, or a keystroke in the last 2.5 s, or the caret is in a field | **SILENT** | "The same nudge … distracting halfway through it" |
| Mid linear segment (the next step is obvious) | **SILENT** or **HINT** | You don't need help to click the obvious thing |
| At a decision point, confidence ≥ 0.8, user idle ≥ 1 s | **OFFER** | A natural pause plus a confident proposal |
| At a decision point, confidence < 0.8, or the decider abstains | **ASK** | Don't guess at the branch. Ask one focused question |
| Case done / before the next case | **OFFER** ("next case: INV-204") | Help before a task is welcome |
| Dismissed twice this case | **SILENT** for the rest of the case | Respect the "no" |
| Dismissal rate high overall | Raise thresholds | Earn trust back slowly |

## Deciding the branch (decider)
- **Invoice:** read the reply. A concrete promised date leads to *schedule follow-up* (date = next business day after the
  promise). A vague promise or no date leads to *draft reminder*, with a pre-filled polite body. Anything else (dispute,
  "already paid", a new contact) leads to **abstain and ask**.
- **Purchase:** rules learned from the operators' feedback in the demonstrations, each citing the demo it came from:
  over budget → Budget review (P-103); preferred vendor inactive → Vendor review, *never switch to an active alternate*
  (P-102, P-104); in budget with the preferred vendor active → Purchasing (P-101). No rule matches → ask.
- Optional OpenAI backend when `OPENAI_API_KEY` is set. Its answer must agree with, or be stricter than, the rules. With
  no key, the rules alone run (that's how the demo and CI run).

## Surfaces
1. **Browser (primary demo):** Playwright opens Marble's desks unmodified and injects a shadow-DOM overlay. Our runtime
   listens to real DOM events from the person.
2. **Desktop (stretch):** the Cua + Agents SDK starter. `ask_operator` fires only when our policy says ASK. Otherwise the
   agent proposes, then acts after confirmation.

## Safety and trust
- Writes happen only after an explicit accept. Every instruction applies to the current case only. We verify on screen (status text or
  receipt), and an undo hint stays on screen for 5 s.
- Fictional data only. No network in the browser runtime (`offline=True`), same as the starter.
