# Design: Marble Cognition, a quiet coworker

**One line:** the agent watches the workflow you're already in. It stays silent while you're working, offers to take the
next step at natural pauses, and asks one focused question at the branch it can't settle alone. Before any write it shows
exactly what it will do, then does it in the same UI and verifies the result on screen.

> **Update 2026-12-12:** [`docs/LEARN_THE_RULE.md`](LEARN_THE_RULE.md) (approved by chromium0308) changes the decider,
> the policy and adds personal profiles. Where it and this file disagree, it wins. The sections below are brought in
> line with it; the brief has the detail.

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
Screen facts ──► Decider ──► Proposal (action + confidence + rationale + evidence + rule_id, or abstain + question)
Activity (typing, focus, dismissals, user_id) ──► Policy (+ trust rung, rhythm) ──► Nudge (silent / hint / offer / ask /
                                                                                        act / review, + reason)
Nudge ──► Overlay (Tab = accept, Esc = dismiss, ? = why) ──► Executor (preview → act → verify)
```
Tracker phases add `paused` (the person left mid-case). Waiting abstains carry `Proposal.waiting`, not a text prefix.
The contracts are in `src/marble_cognition/models.py`.

## When to help vs stay quiet (policy v1; v2 below replaces the thresholds, rows 1–2 stay)
| Situation | Mode | Why |
|---|---|---|
| Typing, or a keystroke in the last 2.5 s, or the caret is in a field | **SILENT** | "The same nudge … distracting halfway through it" |
| Mid linear segment (the next step is obvious) | **SILENT** or **HINT** | You don't need help to click the obvious thing |
| At a decision point, confidence ≥ 0.8, user idle ≥ 1 s | **OFFER** | A natural pause plus a confident proposal |
| At a decision point, confidence < 0.8, or the decider abstains | **ASK** | Don't guess at the branch. Ask one focused question |
| Case done / before the next case | **OFFER** ("next case: INV-204") | Help before a task is welcome |
| Dismissed twice this case | **SILENT** for the rest of the case | Respect the "no" |
| Dismissal rate high overall | Raise thresholds | Earn trust back slowly |

**Policy v2 (LEARN_THE_RULE §5.7–5.8):**
- **Per-person trust ladder per rule** (Ask → Offer → Do), keyed by `(user_id, rule_id)`, kept on disk. Promote one rung
  after 3 clean, verified outcomes in a row; demote at once on a dismissal, edit or undo. At a decision point: rung 0 →
  ASK; rung 1 → OFFER if confident, else ASK; rung 2 → **ACT** (new `Mode.ACT`: execute, verify, "Undo (5 s)") if
  confidence ≥ 0.9 and the rule isn't pinned / never-auto. The global dismissal rate stays only as a small extra bump.
- **Learned rhythm thresholds:** typing-quiet, idle-before-offer and hint-idle come from each person's own event stream
  (clamped; the v1 constants until ~20 samples), passed into the pure policy as a `PolicyConfig`.
- **`PAUSED`** (left mid-case): SILENT on the real desk. On return → **REVIEW** (new `Mode.REVIEW`) with the PR card.
- The hard-quiet rows (typing, caret in a field, mid-action) and "respect the no" still come first; ACT never fires there.

## Deciding the branch (decider)
**v2 (LEARN_THE_RULE §2b, §5.1–5.5):** the decider becomes **learned rule sets + a learned reply classifier +
guardrails**, not hand rules. An LLM learner proposes rule sets (JSON, pydantic schema) from demonstrations and the
operator's "why"; a pure verifier replays every demo and checks safety and ambiguity; a pure evaluator decides at
runtime (the LLM never decides at runtime). Invoice text features come from a trained scikit-learn classifier with an
LLM fallback; unsure → `UNKNOWN` → ask. Confidence comes from evidence (1 demo 0.7, 2 → 0.82, 3+ → 0.9), then
per-person calibration. Every proposal carries a `rule_id`. The v1 hand rules below stay until the oracle gates
(G-conv-1/3) pass, then move to `tests/oracle/`.

v1 (hand-written, being replaced):
- **Invoice:** read the reply. A concrete promised date leads to *schedule follow-up* (date = next business day after the
  promise). A vague promise or no date leads to *draft reminder*, with a pre-filled polite body. Anything else (dispute,
  "already paid", a new contact) leads to **abstain and ask**.
- **Purchase:** rules learned from the operators' feedback in the demonstrations, each citing the demo it came from:
  over budget → Budget review (P-103); preferred vendor inactive → Vendor review, *never switch to an active alternate*
  (P-102, P-104); in budget with the preferred vendor active → Purchasing (P-101). No rule matches → ask.
- Optional OpenAI backend when `OPENAI_API_KEY` is set. Its answer must agree with, or be stricter than, the rules. With
  no key, the rules alone run (that's how the demo and CI run).

## Personal profiles (LEARN_THE_RULE §5.8)
- Each (fictional) person has a profile under `data/profiles/<user_id>/`: their demos, their learned rules, their trust
  per rule, their rhythm and their habits. `Activity.user_id` says whose profile applies. Rules layer pinned safety →
  the person's own → team rules. A "what you know about me" panel shows all of it, each item with Forget.
- **Fill in the gaps, as a branch + PR:** when someone walks off mid-case (`PAUSED`), the agent finishes the case on a
  hidden branch copy of the desk with that person's rules and habits; the real desk is untouched. On return a PR-style
  card offers **Merge** (replay onto the real desk and verify), **Check out** (continue from the draft) or **Close**.
  A gap (no rule, unknown fact, guardrail) stops the branch and shows a draft PR with the open question.

## Surfaces
1. **Browser (primary demo):** Playwright opens Marble's desks unmodified and injects a shadow-DOM overlay. Our runtime
   listens to real DOM events from the person.
2. **Desktop (stretch):** the Cua + Agents SDK starter. `ask_operator` fires only when our policy says ASK. Otherwise the
   agent proposes, then acts after confirmation.

## Safety and trust
- **Guardrails can only stop, never choose.** `guardrails.py` is the only hand-written decision code (bank-details
  change, never switch to a non-preferred vendor without review, never act on facts not on screen, never write without
  an undo path); it can turn an action into a question and nothing else. Learned or personal rules never override it.
- Nothing reaches the Do rung without an undo path; pinned rules never auto-act; unverified outcomes never count.
- Writes happen only after an explicit accept. Every instruction applies to the current case only. We verify on screen (status text or
  receipt), and an undo hint stays on screen for 5 s.
- Fictional data only. No network in the browser runtime (`offline=True`), same as the starter.
