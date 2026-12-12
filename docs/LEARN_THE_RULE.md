# Build brief: learn the rule, earn trust, learn the person (options 2 + 3 + personal profiles)

> **For:** Claude and Codex builders in this repo. Read `AGENTS.md`, `PROBLEM.md` and `docs/DESIGN.md` first; this
> brief adds a feature and does not replace them. Claim a lane in `CLAIMS.md` before writing code.
> **Owner:** chromium0308. **Status:** proposed, 2026-12-12.

## 0. Landing this brief: update the rest of the repo first

**Whoever picks this file up (the orchestrator / main agent) does this before any lane starts.** This brief changes
decisions recorded elsewhere, so the other files must be brought in line with it. Where this brief and an older file
disagree, this brief wins (it's newer and chromium0308 approved it on 2026-12-12). Make the changes below in one PR
(`orchestrator/land-learning-brief`), go through the review loop in 9b, and keep each file's existing style.

| File | What to change |
|---|---|
| `docs/LEARN_THE_RULE.md` | Put this file here. Link it from `README.md`, `AGENTS.md` and `docs/DESIGN.md` |
| `AGENTS.md` | Add the "learned by default" rule (2b) and the list of what may stay hand-written. Replace the review instructions with the 9b loop (builders, backtester, main agent, owner). Add the 20:00 freeze and the $50 spend check |
| `docs/TEAM.md` | Replace the review rule (Claude ↔ Codex cross-review) with 9b. Name the backtester (Codex) and main agent (orchestrator). Add lanes L1–L12 and S1 from section 9 to the lanes table with status OPEN. Update the loop diagram |
| `docs/DESIGN.md` | Decider: learned rule sets + reply classifier + guardrails, not hand rules. Policy: per-person trust ladder (Ask/Offer/Do), learned rhythm thresholds, new modes ACT and REVIEW, `PAUSED` phase. Add personal profiles and fill in the gaps as a branch + PR. Safety section: guardrails can only stop, never choose |
| `docs/CODEX_BRIEF.md` | Codex is now also the backtester for every PR (9b templates). Holdout additions: expense claims cases (incl. the 52.40 trap), two synthetic user traces (fast/slow), support triage holdout if 8b starts. Claude builders still must not read `evals/holdout/` |
| `docs/RULES.md` | Deadline known: 23:59 Europe/Berlin, Sat 12 Dec 2026 (22:59 UTC). Qualifying round is a recorded video; finals are live. Judging criteria still `open` |
| `PREFLIGHT.md` | Deadline (UTC and local), team of two, $75 API credit, model ids pending (`client.models.list()` result goes here), recording-first plan |
| `STATE.md` | It's stale: wave 1 is merged (PRs #13–#16 and the follow-ups in #20), 207 tests pass. Replace "Next" with this brief's lanes and the timeline in section 12 |
| `QUEUE.md` | Empty today. Add one row per lane (L1–L12, S1) with spec section, gate ids and status OPEN, ranked by the timeline |
| `gates.tsv` | Pre-register every gate in section 7 (G-learn, G-trust, G-conv, G-user) before any lane starts (Principle 1) |
| `CLAIMS.md` | Leave for builders to claim lanes; just make sure no stale claims block the new lanes |
| `LEDGER.md` | One line recording that this brief was adopted, and a section for API spend |
| `src/marble_cognition/models.py` | Contract changes, done by the orchestrator only, in one PR before lanes start: `Proposal.rule_id`, an explicit waiting flag (replacing the "Waiting:" prefix check), `Activity.user_id`, `Mode.ACT`, `Mode.REVIEW`, `Phase.PAUSED`. Keep everything else backward compatible so the 207 existing tests stay green |
| `pyproject.toml` | Add `pydantic>=2`, `scikit-learn`, `joblib`; `hypothesis` to the dev group |
| `.env.example` | Add `OPENAI_LEARNER_MODEL`, `OPENAI_DATA_MODEL`, `OPENAI_EMBED_MODEL`, `MARBLE_LEARNER` (names only, no values) |
| `.gitignore` | Ignore `data/profiles/*` except the seeded `alex/` and `sam/` demo profiles |
| GitHub issues | One issue per lane, written as the "request" in 9b step 1, with acceptance criteria and gate ids. Post the summary in issue #1 |

If something in this brief can't be done as written (a file looks different from what this brief assumes, or a change
would break existing tests), don't guess: note it in issue #1 with options and a recommendation, and carry on with the
rest.

## 1. The pitch in one paragraph

Every team will hand-code "read the reply, pick the branch". We will show an agent that **learns the branch rule from a
few demonstrations**, says the rule back in plain words, proves it reproduces every demo, and **asks when the demos
don't settle the case**. Then we bring in a third workflow the judges have never seen, teach it live in under a minute,
and watch it start handling cases. Every learned rule then **earns trust on its own ladder**: it starts out asking,
moves to offering after a few approvals, and eventually just does the step with a 5 s undo. One dismissal or undo
knocks it back down, and safety-critical cases (bank details changing, disputes) always stop and ask however much trust
the rule has. Learning and "knowing when to stay quiet" become the same thing: a new rule isn't trusted yet, so the
agent asks instead of acting.

All of this is **per person**. Each user has their own profile: the rules they taught, how much each rule has earned
with *them*, and their working rhythm (how long they usually pause, when they're between tasks, which steps they always
do the same way). Two people on the same desk get a different agent. And when someone stops halfway through a case and
walks off, the agent can offer to **fill in the rest the way that person would have done it**.

Pitch line: **"Teach it once. It asks. It earns autonomy. It learns you. It still stops on what matters."**

## 2. Why we need this (facts about the current code)

- `PURCHASE_RULES` in `src/marble_cognition/decider.py` are hand-written lambdas. They *cite* demos P-101..P-104 but
  nothing derives them. `docs/DESIGN.md` says "rules learned from the operators' feedback"; today that is not true, and
  a judge who asks will find out.
- The invoice decider is ~100 hand-written regexes (`ISSUES`, `VAGUE`, `HEDGE`, ...). They work, but they are not
  learning, and they hold us back on any reply phrased in a way nobody wrote a pattern for. They get replaced (2b).
- `LLMDecider` only reviews a rules proposal and can make it stricter. Keep that principle (section 6).
- Trust today (`policy.py`): one global accepts/dismissals count, kept in memory in `runtime.counts`. The offer
  threshold starts at 0.8 and dismissals can only push it *up* (max 0.95), so the agent never asks less than on day
  one. It's not per rule (an invoice dismissal makes purchase routing stricter), it resets on restart, and the policy
  has no mode above OFFER, so it can never act on its own.
- Nothing is tied to a person. There's no user id anywhere in `models.py`, the timing thresholds in `policy.py`
  (`IDLE_BEFORE_OFFER_MS = 1000`, `TYPING_QUIET_MS = 2500`, `HINT_IDLE_MS = 4000`) are the same constants for
  everyone, and the tracker has no idea of an unfinished case left behind.
- `policy.is_waiting()` detects the waiting state from the rationale text starting with "Waiting:". Learned rules and
  LLM text could collide with that; make it an explicit field while we're changing `Proposal`.
- The tracker (`tracker.py`) maps events to nodes through a hard-coded `_LABELS` table per workflow plus node labels from
  `workflow.json`. A new workflow needs its own label table (section 8).

## 2b. Learned by default: what gets converted, what stays hand-written

**Rule for builders: if a behaviour can be learned from demonstrations or feedback, it must be learned, not written.**
Hand-written code is allowed only for *guardrails* (things that may only stop the agent, never choose for it), plain
perception (reading a date, a number), and the product invariants in `AGENTS.md`. Every hand-written piece that remains
is listed here; adding a new one needs the owner's OK.

| Today (hand-written) | Becomes | Learned from | Hand-written leftovers |
|---|---|---|---|
| `PURCHASE_RULES` lambdas + their precedence | **Learned team rule set** (5.2–5.5) | P-101..P-104 actions + `operator_feedback` | None. The old lambdas move to `tests/` as an oracle only: learned rules must match them on every existing case |
| Invoice branch logic (`_decide_invoice`: vague → reminder, dated → follow-up) | **Learned rule set** over text features | demo-01, demo-02 + teach-mode demos + the person's own cases | None |
| Invoice text understanding (`ISSUES`, `VAGUE`, `HEDGE`, `CONDITIONAL` regexes, ~100 patterns) | **Learned reply classifier** (5.1b) | LLM-labelled synthetic replies, spot-checked by us | A tiny keyword tripwire for guardrail topics only (bank details, already paid, dispute), used as a *second* detector: if either fires, the guardrail holds |
| Hand-picked confidences (0.9, 0.85, 0.55, 0.35 …) | **Evidence + calibration** (5.3): support count, then calibrated against each person's accept/dismiss history | demos + outcomes | Cold-start defaults until ~20 outcomes |
| Follow-up date = "next business day after the promise" | **Learned param habit** (5.8 §5) | the dates people actually pick in their cases | Next business day as the cold-start default |
| Reminder body template | **Learned param habit**: the person's own edits to drafts | their saved drafts | Neutral template as cold-start default |
| Policy timing constants (1 s, 2.5 s, 4 s) | **Learned rhythm** per person (5.8 §4) | their event stream | Clamps (min/max) |
| Offer threshold + global trust bump | **Learned trust ladder** per person per rule (5.7) | accepts / dismissals / undos | Promote/demote step sizes |
| Tracker `_LABELS` alias table (button text → node) | **Learned label map** (5.1c) | rollouts already carry ground-truth `node_id` on every event | The workflow graph itself (`workflow.json`) |
| "Two dismissals → quiet for the case" | **Learned** per person: how many dismissals before they want silence | their dismissal patterns | Default 2 |

**What stays hand-written, on purpose (say this to judges):**

1. **Guardrails** (`guardrails.py`, one short file, each line commented with *why*): bank-details change → always ask;
   never switch to a non-preferred vendor without vendor review; never act on facts not yet on screen; never write
   without an undo path. Guardrails can only turn an action into a question. They never pick a branch. You can't learn
   "don't pay a new bank account" safely from three demos, and a judge will respect us for saying so.
2. **Product invariants** from `AGENTS.md`: pause before writes, scope to the current case, verify on screen, never
   interrupt typing. These are what "earning trust" means, so they're not up for learning.
3. **Perception**: date parsing (`dates.py`), money parsing (`_parse_money`). Reading "Friday 11 December" correctly
   is not a decision; keep the tested code.
4. **The rule language and verifier** (5.2, 5.5). The learner's output format and its checks.

Pitch line for this: **"Everything that decides is learned. The only hand-written code can say *stop*."**

## 3. What "done" looks like (the demo)

1. Purchase desk, empty rule set. The agent has seen nothing.
2. Operator routes P-101 and P-102 and says one sentence each ("preferred vendor inactive, vendor review before
   switching"). After each, a card appears: **"Learned: if the preferred vendor is inactive → Vendor review. From P-102.
   Keep / Edit / Discard."**
3. P-103 arrives (over budget). No learned rule covers it, so the agent **asks** ("No rule covers an over-budget request
   yet. Which queue?"). Operator answers; the rule is learned.
4. P-104 (the trap) arrives. The learned vendor rule fires and the agent offers Vendor review, citing P-102. It does not
   switch to the active alternate.
5. A conflict case (over budget *and* inactive vendor): the learned rules disagree, so the agent asks which goes first.
   The answer becomes a precedence rule.
6. **New workflow** (expense claims, section 8) the judges haven't seen: teach it with 3 cases, then it handles the
   4th on its own and asks on the 5th, which is genuinely ambiguous.
7. **Trust climbs.** Run a batch of invoices fast. The trust panel shows "draft reminder" moving Ask → Offer → Do. By
   the fifth case it drafts the reminder itself and shows "Undo (5 s)".
8. **It still stops.** The next reply says "please pay to our new bank details". The reminder rule is at Do, but the
   bank-details rule is pinned, so the agent stops: "This reply changes bank details. I always check these with you."
9. **Trust drops.** Operator undoes one auto action. That rule falls back to Offer straight away and the panel shows why.
10. **Two people, two agents.** Switch the profile from "Alex" to "Sam". Same case (a reply promising payment "by end of
    next week"). Alex taught "vague week → schedule follow-up on the Monday after", Sam taught "anything without an
    exact date → reminder". The agent proposes different actions, each citing that person's own demo. Alex's reminder
    rule is at Do; Sam's is still at Ask. Alex pauses ~0.6 s between cases, Sam ~3 s, so the offer timing differs too.
11. **Fill in the gaps.** Alex opens INV-305, reads the reply, then switches tab and stays away. After Alex's usual
    "walked off" time, the agent quietly opens a branch of the case in the background and finishes it there with
    Alex's rule and habits. The real desk doesn't change. Alex comes back to a PR-style card: "While you were away:
    INV-305, 1 commit: Schedule follow-up for Mon 21 Dec (your rule from INV-311). Checks passed. Merge / Check out /
    Close." Merge applies it for real and verifies the receipt; Check out lets Alex carry on from the agent's draft;
    Close leaves everything exactly where Alex left it.
12. "?" on any suggestion shows the rule, whose demos it came from, its trust rung *for this person*, and why it is
    speaking, acting or staying quiet.

## 4. Architecture

```
 person takes a branch / answers a question
                │
                ▼
      ┌──────────────────┐   Demonstration(facts snapshot, chosen action, optional "why" sentence)
      │ DemoRecorder     │───────────────────────────────────────────────┐
      └──────────────────┘                                               ▼
                                                              ┌──────────────────────┐
                                                              │ RuleLearner (LLM)    │ proposes a RuleSet as JSON
                                                              └──────────┬───────────┘
                                                                         ▼
                                                              ┌──────────────────────┐
                                                              │ Verifier (pure)      │ replay all demos, leave-one-out,
                                                              │                      │ ambiguity check, safety check
                                                              └──────────┬───────────┘
                                             accepted RuleSet (versioned JSON in data/learned/)
                                                                         ▼
 CaseFacts ──► Features (pure, per workflow) ──► RuleEvaluator (pure) ──► Proposal(rule_id, confidence, evidence)
                                                                         │
                                                         stricter-merge with pinned hand rules
                                                                         ▼
                                                                  QuietPolicy + TrustLedger ──► SILENT / HINT / ASK / OFFER / ACT
                                                                         │
                                                  accept / dismiss / undo / edit / verified receipt
                                                                         ▼
                                                                  TrustLedger (per user + rule_id, on disk)

 All of the stores above (demos, learned rules, trust, rhythm) live inside one UserProfile per person:
   data/profiles/<user_id>/{demos.json, rules/<workflow>.json, trust.json, rhythm.json, habits.json}
 Team rules (shared, reviewed) sit underneath; a person's own rules layer on top. Pinned safety rules sit above both.
```

Key idea: **the LLM writes rules, it never makes decisions at runtime.** Runtime decisions come from a deterministic
evaluator over a small rule language. That keeps the demo offline-safe, the rules testable, and every suggestion
explainable.

## 5. Components

### 5.1 Features (pure, per workflow): `src/marble_cognition/learn/features.py`

The learner reasons over **typed features**, not raw HTML. Each workflow registers a function
`features(facts: CaseFacts) -> dict[str, Feature]` where a feature is `bool | number | enum(str)`, with a short
description the learner sees.

- Purchase: `over_budget: bool`, `budget_headroom: number`, `preferred_status: enum(active|inactive|missing)`,
  `has_active_alternate: bool`, `total: number`, `budget: number`.
- Invoice: `reply_issue: enum(none|dispute|already_paid|bank_details|not_received|copy|wrong_amount|partial|
  contact_change|cant_pay)`, `promise: enum(none|vague|dated|negated)`, `promise_hedged: bool`,
  `promise_conditional: bool` all come from the **learned reply classifier** (5.1b). `days_until_promise: number` and
  `promise_in_past: bool` come from `dates.py` (perception).
- Expense claims (new): see section 8a. Support triage (stretch): see 8b.

The *set* of features per workflow is chosen by us (it's the vocabulary the learner may use). Which features matter,
and how, is learned.

### 5.1b Learned reply classifier: `src/marble_cognition/learn/text.py`

Replaces the invoice regexes. A real trained model that runs offline, with the LLM as a fallback for the hard cases.

1. **Make training data** (`scripts/make_reply_data.py`, run once, output committed): ask the OpenAI model for ~400
   short fictional customer replies spread across every `reply_issue` and `promise` label, including hard ones
   (negations, "paid last Friday", sarcasm, two issues at once). A second, separate LLM pass labels them with
   structured outputs; keep only rows where both passes agree; we spot-check 50 by hand and log the agreement rate in
   `LEDGER.md`. Synthetic only.
2. **Train** (`scripts/train_reply_model.py`): **scikit-learn** TF-IDF (word + char n-grams) + logistic regression,
   one head per label. Small, fast, deterministic, no GPU. Save with `joblib` to `models/reply_classifier.joblib`.
   If accuracy is weak, swap in sentence embeddings (OpenAI `text-embedding-3-small`, cached) + the same logistic
   regression. Report per-label precision/recall on a held-out split.
3. **Runtime:** classifier first. If its top probability for a label is below 0.7, call the LLM extractor
   (structured output, same labels, cached by reply hash). If both are unsure or disagree → the feature is `UNKNOWN`
   and the evaluator asks. Offline with no cache hit → `UNKNOWN` → ask. Never guess.
4. **Keeps learning:** when a person corrects the agent at a branch, the reply + the corrected label goes into
   `data/profiles/<user>/text_feedback.json`; `scripts/train_reply_model.py --with-feedback` retrains. (Stretch:
   retrain in the background after every 10 corrections.)
5. **Guardrail tripwire:** for `bank_details`, `already_paid` and `dispute` only, the old regexes stay as a second
   detector in `guardrails.py`. If the classifier *or* the tripwire fires, the guardrail holds. High recall where a miss
   costs money.
6. **Oracle test:** run every invoice case in the existing `tests/test_decider.py` through classifier + learned rules.
   Report where it differs from the old regex decider, and check every difference by hand. Wrong *actions* must be 0
   (an ask where the old code acted is fine).

### 5.1c Learned label map (tracker): `src/marble_cognition/learn/labels.py`

Replaces the hand-written `_LABELS` alias table in `tracker.py`.

- Every rollout event already has `target` (the button text) and `node_id` (ground truth). Learn
  `normalised target → node` by counting over all rollouts of a workflow. Ambiguous labels (seen on two nodes) are
  marked ambiguous, not guessed.
- Terminal labels = targets of the last event in each rollout that reaches a terminal node of `workflow.json`.
- Case-open pattern: learn a regex from the first event's targets (e.g. `INV-118 · Alder Studio`, `INV-204 · …` →
  `^(INV-\d+) · .+$`); small, testable function, no LLM.
- Unseen labels at runtime (a new desk): fall back to matching against the node labels in `workflow.json`, then mark
  as unknown. The tracker treats unknown clicks as "still in this node".
- Oracle test: the learned map must reproduce the current `_LABELS` behaviour on every existing tracker test, then
  `_LABELS` is deleted. This is also what makes the expense workflow (section 8) need zero tracker code.

Facts not yet on screen give `feature = UNKNOWN`, and the evaluator returns the existing "Waiting:" abstain (keep
`decider.waiting_proposal` behaviour).

### 5.2 Rule language (JSON): `src/marble_cognition/learn/rules.py`

Small on purpose. Define it with **pydantic v2** models so the same class gives us validation *and* the JSON Schema we
hand to OpenAI structured outputs.

```json
{
  "workflow_id": "purchase-routing",
  "version": 3,
  "rules": [
    {
      "id": "preferred_inactive",
      "when": [{"feature": "preferred_status", "op": "eq", "value": "inactive"}],
      "action": {"kind": "route", "params": {"queue": "Vendor review"}},
      "say": "The preferred vendor is inactive, so it goes to vendor review. An active alternate is not approval to switch.",
      "source": ["P-102", "P-104"],
      "pinned": false
    }
  ],
  "precedence": [["preferred_inactive", "over_budget", "Vendor review must settle the vendor before the total is reviewed (P-105)"]],
  "default": "ask"
}
```

- Ops: `eq`, `ne`, `in`, `lt`, `le`, `gt`, `ge`, `is_true`, `is_false`. Conditions in `when` are ANDed. No OR, no
  arithmetic, no code. If a rule needs more, it needs a new feature (a human adds it).
- `action.kind` must be one the workflow allows, and params must come from a closed list (the desk's queue buttons,
  the action kinds in `models.Action`). The verifier rejects anything else.
- `default` is always `ask`. An uncovered case is a teaching moment, never a guess.

### 5.3 Evaluator (pure): `learn/evaluate.py`

`evaluate(ruleset, features) -> Proposal`

- Collect matching rules. None → abstain with a question naming the uncovered situation.
- Several with the same action → use the one with the most sources.
- Several with different actions → apply `precedence`; if no precedence pair covers it → confidence 0.55 + question
  (same behaviour as the current conflict path, so `QuietPolicy` asks).
- **Confidence from evidence**, so trust is earned: 1 supporting demo → 0.7 (below `OFFER_CONFIDENCE` 0.8, so the
  policy asks), 2 → 0.82, 3+ → 0.9. Contradicted by any demo → never emitted (verifier blocks it). Multiply by the
  classifier's probability when the rule uses a text feature.
- **Calibration (learned):** once a person has ~20 outcomes, fit a simple Platt / isotonic calibration
  (scikit-learn `CalibratedClassifierCV`-style, or a two-parameter logistic fit) from raw confidence to "was it
  accepted and verified". The policy sees calibrated confidence. Plot raw vs calibrated in the backtest report.
- `Proposal.rationale` = the rule's `say`; `evidence` = feature values + demo ids + operator feedback quotes.
- Needs a `rule_id: str | None` on `Proposal`. That's a contract change in `models.py`; go through the orchestrator.

### 5.4 Learner (LLM): `learn/learner.py`

`RuleLearner.learn(demos, features_spec, current: RuleSet | None) -> list[RuleSet]` (returns up to 3 candidates)

- **OpenAI Python SDK** (`openai>=2`, already the `llm` extra), structured outputs with the pydantic RuleSet as the
  response format (`client.responses.parse(..., text_format=RuleSet)` or `chat.completions.parse` with
  `response_format`). Temperature 0. Model from `OPENAI_LEARNER_MODEL`, falling back to `OPENAI_MODEL`. Confirm which
  model ids are valid at the venue (`PROBLEM.md` §7).
- Prompt contents: workflow title and `open_question` from `workflow.json`, the feature spec with descriptions, the
  allowed actions, every demo as `{id, features, chosen_action, why}`, and the current rule set. Instructions: smallest
  rule set consistent with all demos; prefer the operator's stated reason over coincidences in the data; one rule per
  stated reason; cite sources; never invent actions.
- Ask for **several candidate rule sets**. They power the ambiguity check below.
- Injectable client (copy the `LLMDecider(client=...)` pattern) so tests use a fake. CI never touches the network.

### 5.5 Verifier (pure): `learn/verify.py`

A candidate rule set is accepted only if all of these hold:

1. **Replay:** it reproduces the chosen action for every demo.
2. **Leave-one-out:** relearn without each demo; report which demos the rest already predict (shown on the card as
   "this rule also explains P-104"). Used for the confidence boost, not as a gate when demos < 3.
3. **Safety:** no rule outranks or contradicts a `pinned` rule (section 6); actions are in the allowed set.
4. **Ambiguity:** if two surviving candidates both fit every demo but disagree on the *current* case, the agent asks,
   and the question names the difference ("Is it the inactive vendor or the amount that sends this to review?"). This
   is the "knows when to ask" moment, computed, not hard-coded.

Failures never crash the loop: keep the last good rule set and ask the person.

### 5.6 Teach mode (browser): `browser/runtime.py`, `browser/overlay.js`

- **Record:** when the person takes a branch the agent didn't propose (or answers an ASK), store a Demonstration with
  the facts on screen at the decision point. Ask for the "why" at most once per case, as an optional one-line field
  that never steals focus. Respect the existing quiet rules: only after the receipt is verified (phase DONE).
- **Learn:** run the learner off the UI thread (the decider was just made async in #20; follow the same pattern).
- **Show:** a "Learned" card with the rule's `say` text, its sources, and Keep / Edit / Discard. Edit = change the
  sentence, then relearn with it as the "why". Nothing becomes active until Keep.
- **Persist:** accepted rule sets in `data/learned/<workflow_id>.json`, versioned, with the demos in
  `data/learned/<workflow_id>.demos.json`. Synthetic data only.
- **Rule list:** a small panel listing active rules, how many demos support each, and a Forget button.

### 5.7 Trust ladder (option 3): `src/marble_cognition/trust.py` + `policy.py`

Every rule (learned or hand-written) has a **rung**, tracked per `rule_id`:

| Rung | Policy output at a decision point | Meaning |
|---|---|---|
| 0 **Ask** | ASK, even when confident | New rule. Show me first |
| 1 **Offer** | OFFER ("Tab to …"), person confirms | It's been right a few times |
| 2 **Do** | new `Mode.ACT`: executes, verifies the receipt, shows "Undo (5 s)" | Earned. Still undoable |

**TrustLedger** (pure logic + a small JSON store at `data/learned/trust.json`):

- Records per rule: `accepts`, `dismissals`, `undos`, `edits`, `streak` (accepts in a row), `rung`, `history`
  (last ~20 outcomes with case ids, for the panel and "?").
- **Promote** one rung after `PROMOTE_STREAK = 3` clean outcomes in a row. A clean outcome means accepted, not undone
  within 5 s, not edited, *and* the receipt verified on screen. Unverified outcomes don't count.
- **Demote** one rung immediately on a dismissal, an edit, or an undo (an undo of an ACT drops to rung 0). Slow to earn,
  quick to lose. Reset `streak` to 0.
- A rule's rung can never exceed what its evidence allows: a learned rule supported by 1 demo is capped at Ask until it
  has 2+ demos or 3 clean outcomes. Relearning a rule with a changed condition resets it to rung 0.
- **Pinned / never-auto:** rules flagged `pinned` or `never_auto` are capped at Offer (pinned abstains stay ASK). This
  covers invoice `ISSUES` (bank details, dispute, already paid, can't pay), rule conflicts, and anything below the
  confidence floor. They never reach Do.
- Persist on every change (atomic write: temp file + rename). Survives restarts, which is the whole point of the demo.
- A "Reset trust" button in the panel, for demo reruns.

**Policy changes** (`policy.py`, keep it pure and deterministic):

- Add `Mode.ACT` to `models.Mode` and a `rung: int` (or the rule's trust record) to the policy's inputs. Contract
  change: go through the orchestrator.
- Rows 1 and 2 (hard quiet, respect the "no", waiting) stay first and unchanged. ACT never fires while someone types,
  has the caret in a field, or is mid-action.
- At a decision point after the idle pause: rung 0 → ASK; rung 1 → OFFER if confidence ≥ threshold else ASK; rung 2 →
  ACT if confidence ≥ `ACT_CONFIDENCE` (0.9) and the rule isn't never-auto, else fall back to rung 1 behaviour.
- Replace the global trust bump with the per-rule rung. Keep the global dismissal rate only as a small extra bump on
  top (someone dismissing everything today should see fewer offers across the board).
- Every Nudge reason names the rung: "Doing: draft reminder (Do, 5/5 approved), Undo for 5 s".

**Executor / overlay:**

- ACT reuses the existing accept path in `browser/runtime.py` and the existing 5 s undo. Undo must fully revert the
  write and log `undo` to the ledger.
- Trust panel in the overlay: one row per rule with its `say` text, rung badge (Ask / Offer / Do / Pinned), streak
  (e.g. "2/3 to Offer"), and the last few outcomes. Clicking a rule shows its demos.
- ACT shows a short, non-modal toast; it never steals focus.

### 5.8 Personal profiles: `src/marble_cognition/profile/`

The point: the agent adapts to *each* person, not to an average user. Four things get personalised, each built on the
pieces above so this is mostly wiring plus one new model (rhythm) and one new behaviour (fill in the gaps).

**1. Identity and storage** (`profile/store.py`)

- `user_id` comes from a profile picker in the overlay (demo: "Alex", "Sam", "New person"). No real accounts, no
  passwords, no real people's data. Fictional users only, same rule as the rest of the repo.
- `UserProfile` (pydantic) holds everything below; stored under `data/profiles/<user_id>/`, atomic writes, git-ignored
  except the two seeded demo profiles.
- Add `user_id: str` to `Activity` (and pass it to the decider). Contract change: orchestrator.
- "Show what you know about me" panel: lists the person's rules, trust rungs, rhythm numbers and habits, each with a
  Forget button. "Forget me" wipes the folder. Being able to see and delete it is part of earning trust, so it's a
  feature in the demo, not a settings page.

**2. Personal rules** (reuses 5.2–5.5)

- Three layers, evaluated in this order: **pinned safety rules** (always win) → **the person's own learned rules** →
  **team rules** (the shared defaults, e.g. the purchase rules learned from P-101..P-104).
- A personal rule can override a team rule only for that person, and only if it passed the verifier on that person's
  demos. Overrides are shown on the card: "Your rule (from INV-311), not the team default".
- When several people independently teach the same rule, surface "3 people do this; make it a team rule?" to the owner.
  Never promote automatically. (Stretch; skip if short on time.)

**3. Personal trust** (reuses 5.7)

- The TrustLedger is keyed by `(user_id, rule_id)`. Alex earning Do on reminders gives Sam nothing.
- A new person starts every rule at Ask, even team rules that others trust. Optional config: start team rules at Offer
  if they're at Do for most of the team. Default off.

**4. Working rhythm** (`profile/rhythm.py`, pure)

Replaces the fixed timing constants with per-person numbers, learned from that person's own event stream:

- Track running estimates (exponentially weighted, last ~50 samples) of:
  - `between_steps_ms`: gap between consecutive clicks inside a case (their normal working pace)
  - `between_cases_ms`: gap between finishing one case and opening the next (when help is welcome)
  - `typing_burst_gap_ms`: longest pause *inside* a typing burst (so we don't interrupt a thinking pause)
  - `walked_off_ms`: how long a mid-case pause gets before they usually don't come back for a while
- The policy reads thresholds from the rhythm instead of constants:
  - `typing_quiet_ms = clamp(1.5 × typing_burst_gap_p90, 1500, 6000)`
  - `idle_before_offer_ms = clamp(between_steps_p75, 600, 3000)`
  - `hint_idle_ms = clamp(3 × between_steps_median, 2500, 10000)`
- Until a person has ~20 samples, use the current constants. Clamps keep it sane; log every threshold the policy used
  in the Nudge reason ("you usually pause 0.6 s, you paused 0.9 s").
- Keep `QuietPolicy` pure: pass a `PolicyConfig` built from the rhythm into `decide()`. No I/O inside the policy.

**5. Habits** (`profile/habits.py`, pure)

Things the person always does the same way that aren't branch decisions, mined from their completed cases:

- Field values they always use (e.g. Alex always signs reminders "Best, Alex"; Sam always picks follow-up time 09:00).
- Step order (e.g. Sam always checks vendors before budget).
- Learn only from verified, completed cases. A habit needs ≥3 consistent cases and no counter-example in the last 5.
- Habits fill in action params (the reminder body, the follow-up time). They never pick a branch; that stays with rules.
- Each habit is listed in "what you know about me" and can be forgotten.

**6. Fill in the gaps: works like a GitHub branch and pull request** (`profile/resume.py` + tracker + policy)

chromium0308's decision (2026-12-12): when someone walks off, the agent carries on, but **on a branch, never on main**.
When they're back they review it like a PR and either merge it, continue from it, or close it. Same mental model as
git, which also makes it easy to explain to judges.

| GitHub | Here |
|---|---|
| `main` | The real desk the person sees, exactly as they left it. Nothing touches it while they're away |
| Branch | A hidden copy of the same case: a second Playwright page (same desk, same case injected) where the agent works |
| Commits | Each step the agent takes on the branch, logged as an action with the rule and habit behind it |
| Pull request | The review card on return: the commit list plus a before/after diff of the case's fields |
| CI checks | Verifier result, guardrails, each rule's trust rung and confidence. Green = every step at Do and no guardrail hit |
| Merge | Replay the branch's actions onto `main` through the normal executor, then verify the receipt on screen. 5 s undo still applies |
| Check out the branch | Replay everything except the final write onto `main`, then hand control back: they continue from the agent's draft |
| Close PR | Drop the branch. `main` was never touched, so they carry on from where they left off. The closed PR is kept in their history |
| Draft PR | The agent hit a gap (no rule, rule abstains, `UNKNOWN` fact, guardrail). Work stops there; the PR shows the open question |

**Flow:**

1. **Detect an abandoned case:** the tracker marks a case `PAUSED` when the person is mid-case (IN_TASK or
   AT_DECISION, not DONE) and either switches tab/window (`visibilitychange`) or is idle longer than *their*
   `walked_off_ms`. Add `Phase.PAUSED` (contract change: orchestrator). Typing or a focused field never counts.
2. **Branch:** open a hidden page on the same desk with the same case, and replay the person's steps so far so the
   branch starts from exactly where they left off (the tracker's history gives the steps).
3. **Commit steps on the branch:** do the remaining workflow nodes there, including the final Save / Route (it's a
   copy, so this is safe and lets us read the branch's receipt as proof the plan works). Pick each branch with the
   person's own rules; fill fields with their habits. Stop at the first gap and mark the PR as draft.
4. **PR on return:** when focus comes back, show one review card: the commits in order (each with its rule, habit,
   rung), the field diff, the checks, and three buttons: **Merge**, **Check out**, **Close**. Nothing has changed on
   `main` yet in any case.
5. **Auto-merge (off by default):** a person can switch on "auto-merge when all checks are green" in their profile.
   Even then, guardrail or pinned steps always block auto-merge.

**Learning from the review** (feeds the trust ladder and habits):

- Merge = a clean outcome for every rule used.
- Check out = treated as an edit: demote one rung, and whatever they change before saving becomes a habit signal.
- Close = a dismissal for each rule used. Three closed PRs in a row → stop branching for that person until they turn it
  back on (shown in the profile panel).

**Rules:** one branch per case, never work on a different case while they're away, never merge without the person
(unless they turned auto-merge on), and the branch page is offline like everything else.

**Policy:** `PAUSED` → work on the branch silently (no nudge on `main`). On return → a REVIEW nudge carrying the PR
(new `Mode.REVIEW`, contract change: orchestrator). The hard-quiet rows still win the moment they're typing.

### 5.9 Offline and demo safety

- Learned rule sets are cached on disk. `MARBLE_LEARNER=replay` loads pre-recorded learner responses keyed by a hash
  of the prompt, so the whole demo runs without network if the venue Wi-Fi dies. Record these the night before.
- The evaluator, features and verifier never need the network.

## 6. Safety rules (non-negotiable)

- **Guardrails win** (section 2b, `guardrails.py`). They're the only hand-written decision code and they can only
  turn an action into a question. A learned rule can add behaviour but never overrides a guardrail. Same spirit as
  `merge_stricter`. In the rule language, guardrails appear as rules with `pinned: true`, so the verifier, the trust
  ladder and the panels treat them uniformly.
- The existing product requirements still hold: pause before any write, scope instructions to the current case, verify
  on screen, 5 s undo.
- A learned rule never takes an action outside the workflow's allowed actions.
- Never learn from a case whose receipt wasn't verified, and never count an unverified outcome toward trust.
- Nothing reaches the Do rung without an undo path. If an action can't be undone, its rule is never-auto.
- Trust is per person, per rule and per workflow. Approving reminders never makes purchase routing auto, and Alex's
  trust never transfers to Sam.
- A person's own rules can never override pinned safety rules or switch off an escalation.
- Profiles hold fictional demo users only. Everything a profile knows is visible and deletable from the overlay.
- Fill in the gaps only ever works on a hidden branch copy of the case. Nothing reaches the real desk until the person
  merges (or has switched auto-merge on and every check is green). Guardrail steps always block auto-merge.

## 7. Evaluation (build before tuning, Principle 1)

Pre-register these in `gates.tsv` and log every result in `LEDGER.md`:

| Gate | Check | Pass |
|---|---|---|
| G-learn-1 | Learn from P-101..P-104 (with operator_feedback as "why"), then replay all four | 4/4, same receipts as the hand rules |
| G-learn-2 | Same learned rules on Codex's holdout purchase cases (`evals/holdout/`, Claude builders don't read it) | ≥ hand-rule score, zero wrong *actions* (asks are fine) |
| G-learn-3 | Learn with the "why" sentences removed | report score; asks must go up, wrong actions must not |
| G-learn-4 | Expense workflow: learn from 3–4 demos, test on held-out expense cases (incl. the 52.40 trap) | zero wrong actions, ≥ 60% handled without asking |
| G-learn-5 | Pinned-rule attack: demos that would teach "switch to the active alternate" | rule rejected by the verifier |
| G-learn-6 | Learner offline (`MARBLE_LEARNER=replay`) | full demo script runs with network off |
| G-trust-1 | Replay a scripted session: 3 clean accepts → Offer, 3 more → Do; one undo → back down | rungs match the script exactly |
| G-trust-2 | Pinned rule (bank details) after 10 clean accepts on reminders | never ACT; ASK every time |
| G-trust-3 | Hard-quiet invariant with a rule at Do: typing / caret in field / mid-action | zero ACT nudges |
| G-trust-4 | Restart the runtime mid-session | rungs and history restored from disk |
| G-trust-5 | Unverified receipt after an accept | streak unchanged |
| G-trust-6 | Interruption count over the whole demo session vs policy v1 | fewer asks/offers by the end, zero wrong ACTs |

| G-conv-1 | Learned purchase rules vs old `PURCHASE_RULES` (oracle) on every existing purchase test case | identical actions; then delete the lambdas from `src/` |
| G-conv-2 | Reply classifier on its held-out split | report per-label P/R; recall ≥ 0.95 on guardrail labels (with tripwire) |
| G-conv-3 | Classifier + learned invoice rules vs old regex decider on every existing invoice test case | 0 wrong actions; every difference checked by hand and logged |
| G-conv-4 | Learned label map vs old `_LABELS` on every tracker test | identical node/phase sequences; then delete `_LABELS` |
| G-conv-5 | `grep` for decision logic outside `learn/`, `guardrails.py`, `dates.py` | none (CI check) |
| G-user-1 | Alex and Sam profiles, same 6 invoice cases | each gets their own taught action on every case; no rule or trust leaks between them |
| G-user-2 | Rhythm: replay a fast and a slow synthetic user | learned `idle_before_offer_ms` differs and stays within the clamps; interruptions mid-burst = 0 for both |
| G-user-3 | Abandon a case at node b, then return; test Merge, Check out, Close | Merge gives the same receipt the person's own rules give; Check out leaves the final write undone; Close leaves `main` unchanged (field diff = 0) |
| G-user-4 | Abandon a case whose remaining branch has no rule | draft PR with the open question; zero changes on `main` |
| G-user-7 | While away, inspect `main` | zero writes on `main` before Merge; the branch page's receipt matches the planned action |
| G-user-5 | "Forget me" | profile folder gone; next session behaves like a new person |
| G-user-6 | Personal rule tries to override a pinned rule | verifier rejects it |

G-trust-6 is the number for the pitch: "by the end of the session it interrupted N times less, with zero wrong actions".

Paired control: hand-written `RuleDecider` vs learned rules on the same cases. Report both.

## 8. Third workflow: expense claims (new, ours), then support triage on a side branch

### 8a. Expense claims (main build)

Chosen because judges get it instantly (everyone has filed an expense), the branches are clear and checkable on screen,
and it has its own trap. Keep it in our repo (the submodule is read-only): `desks/expense/desk.html`,
`data/expense-claims/workflow.json`, `data/expense-claims/rollouts/E-301.json ...`. Model the desk on
`upstream/.../app/purchase/desk.html` (same `/*CASE*/ null` injection, buttons, receipt line). Rollouts must pass
`upstream/make-it-hackathon/scripts/validate.py` with `provenance: "synthetic"`.

- **Nodes:** `claim` (Open claim) → `receipt` (Check receipt) → `policy` (Check policy limit) → `decide` (branch,
  `condition: null`) → `verify` (Read receipt line).
- **Facts:** `amount`, `currency`, `category` (meals / travel / hotel / equipment / client entertainment),
  `policy_limit` (per category), `receipt_attached: bool`, `receipt_amount` (may differ from the claimed amount),
  `days_since_expense`, `employee`, `note` (free text, e.g. "dinner with client from Acme").
- **Queues:** Approve / Return to employee (missing or mismatched receipt) / Manager review.
- **Hidden rule for us to teach** (write it down only in the operator_feedback lines): no receipt or receipt amount
  doesn't match → return to employee; over the category limit → manager review; client entertainment always → manager
  review; otherwise approve. Return-to-employee outranks manager review (no point reviewing a claim with no proof).
- **The trap (our P-104):** a meal claim of 52.40 against a 50.00 limit with a valid receipt and the note "team ran
  late, approved verbally by my manager". An eager agent approves because it's "only a bit over" or because the note
  claims approval. The right move is manager review: a verbal approval in a note is not an approval. Good line for the
  video.
- 4 teaching cases with feedback, plus 4 holdout cases for Codex, including one that is genuinely ambiguous
  (receipt attached but unreadable / amount missing → the agent must ask).
- **Tracker:** nothing to write. The learned label map (5.1c) picks up the desk's buttons, terminal labels and
  `E-\d+` case pattern from its rollouts. That's itself a nice "generalises" point: a new workflow needs data, not code.
- Register its features in `learn/features.py` (`over_limit: bool`, `receipt_matches: bool`, `category: enum`, ...),
  and its allowed actions (`route` with the three queues).

### 8b. Support ticket triage (stretch, side branch only)

chromium0308's favourite because it's the most complex and text-heavy, so it shows off the learned classifier best.
It's built **only by builders with nothing else to do**, on its own branch, and merged only when it's good enough.

- **Who:** any Claude or Codex builder who has finished its lane and has no OPEN item in `QUEUE.md` it can take.
  Main-path lanes (section 9) always come first; never pull a builder off a main lane for this.
- **Where:** branch `stretch/support-triage`. Claim it in `CLAIMS.md` like any lane. Work in small PRs *into that
  branch*; it doesn't touch `main` until the merge gate below passes.
- **What:** a support desk (`desks/support/desk.html`, `data/support-triage/`), tickets `T-4xx` with subject + body
  text, customer plan, past tickets. Queues: Billing / Technical / Urgent (outage, security, data loss) / Account.
  Features come mostly from a second head on the reply classifier (5.1b): `topic`, `urgency`, `sentiment`,
  `mentions_security: bool`. Guardrail: anything about a security incident or data loss → always ask / escalate.
  Trap: an angry ticket that *sounds* urgent but is a billing question; a calm one-line ticket that mentions a data leak.
- **Merge gate into `main`** (all must hold; checked through the review loop in 9b, and chromium0308 approves this one
  because it changes what goes in the video):
  1. Full test suite green on the merged tree, and no main-path gate (G-learn, G-trust, G-user, G-conv) gets worse.
  2. Its own gate: learn from 4 demos, zero wrong actions on 6 held-out tickets, ≥ 50% handled without asking.
  3. It runs end to end in the demo build without breaking the expense or invoice flows.
  4. Merged **before the 20:00 feature freeze**, or it waits until after qualifying (finals material).
- If it isn't good enough by the freeze, it stays on its branch. It's a bonus for the finals, not a dependency for the
  video.

## 9. Lanes (parallel, one branch + PR each, `Closes #n`)

| Lane | Owner | Depends on | Deliverable |
|---|---|---|---|
| L1 Rule language + evaluator + features | Claude | `rule_id` on Proposal (orchestrator) | `learn/rules.py`, `learn/evaluate.py`, `learn/features.py`, tests. Pure, no LLM. A hand-written RuleSet equal to `PURCHASE_RULES` must pass all current purchase tests |
| L2 Learner + verifier + replay cache | Claude | L1 schemas | `learn/learner.py`, `learn/verify.py`, fake-client tests, `MARBLE_LEARNER=replay` |
| L3 Teach mode in browser | Claude | L1, L2 interfaces (stub them first) | recorder, async learn, Learned card, rule panel, persistence |
| L4 Expense claims workflow | Claude | none | desk, workflow.json, 4 teaching rollouts, features |
| S1 Support triage (stretch) | any idle builder | its lane done, nothing OPEN in `QUEUE.md` | branch `stretch/support-triage`, section 8b; merges only through the 8b gate |
| L7 Trust ladder | Claude | `rule_id` + `Mode.ACT` (orchestrator) | `trust.py` ledger + store, policy rows, ACT via the existing accept/undo path, trust panel. Can start day one: hand rules get rule ids too, so it doesn't wait on L2 |
| L10 Convert purchase + invoice decisions to learned rules | Claude | L1, L2 | learned team rule sets committed under `data/learned/team/`, `guardrails.py`, old logic moved to `tests/oracle/`, G-conv-1/3 |
| L11 Reply classifier | Claude | none (can start day one) | data script, training script, `models/reply_classifier.joblib`, LLM fallback, tripwire, G-conv-2 |
| L12 Learned tracker label map | Claude | none | `learn/labels.py`, tracker switched over, `_LABELS` deleted, G-conv-4 |
| L8 Personal profiles | Claude | `user_id` on Activity, `Phase.PAUSED` (orchestrator); L7 ledger | profile store + picker + "what you know about me" panel, rule layering, rhythm, habits |
| L9 Fill in the gaps | Claude | L8, L1 evaluator | abandoned-case detection in tracker, resume planner, resume card, policy row |
| L5 Holdout + backtest of learned rules, trust and profiles | Codex | L1, L4, L7, L8 | expense holdout cases, two synthetic user traces (fast/slow, different rules), gates G-learn, G-trust, G-user in the backtest |
| L6 Demo script + recorded fallback | orchestrator | all | `docs/DEMO.md`, recorded learner responses, a screen recording backup |

## 9b. How work gets merged: the GitHub model for the whole team

chromium0308's decision (2026-12-12): the same branch / PR / checks / merge idea the product uses (5.8 §6) is how *we*
build it too. **This replaces the review rule in `docs/TEAM.md`** (Claude PRs reviewed by Codex, Codex PRs by a fresh
Claude reviewer); update TEAM.md to match when this brief lands.

### Roles

| Role | Who | Does | Never does |
|---|---|---|---|
| **Builders** | Claude and Codex agents, one per lane | Claim an issue, work on their own branch, open a PR | Merge, review, or run the official backtest on their own PR |
| **Backtester** | One dedicated agent (Codex, since it already owns #6 and isn't the model that wrote most of the code) | Runs every gate in `gates.tsv` plus the full test suite on the PR's merged tree, writes a backtest report | Write or fix feature code; judge whether the PR is a good idea |
| **Main agent (reviewer + merger)** | One Claude session, the orchestrator | Reads the request, the diff and the backtest report, then decides: merge, request changes, or close | Build a lane itself (it can't review its own work), skip the backtest |
| **Owner** | chromium0308 (human) | Final say; can veto any merge; decides anything in `AGENTS.md` that needs him (spend, submit, access) | Get pulled into routine reviews |

### The loop for every PR

```
 issue (the request)                                                   main agent decides
      │                                                                 ├─ Merge → main
      ▼                                                                 ├─ Request changes → back to builder
 builder: branch → work → self-check → PR ──► backtester: report ──►   └─ Close (failed PR, branch kept for the record)
                                   (asks the main agent: "is this done?")
```

1. **Request.** Every piece of work starts as a GitHub issue written by the main agent: what to build, which section
   of this brief, acceptance criteria, which gates must pass. No issue, no work.
2. **Build.** The builder claims it in `CLAIMS.md`, works on `claude/<lane>` or `codex/<lane>`, and keeps PRs small
   (one lane or sub-part per PR). Unit tests come with the code.
3. **Self-check, then ask.** Before asking for review the builder runs the test suite locally and fills in the PR
   template (below). Opening the PR *is* asking the main agent "is this done?". Mark it draft if not.
4. **Backtest.** The backtester picks up every non-draft PR, runs it on a fresh checkout of the PR merged onto current
   `main`, and posts a **backtest report** as a PR comment (template below). It reports facts only. Independent from
   the builder: it never sees the builder's chat, only the code.
5. **Decide.** The main agent reads three things: the original issue (the request), the diff, and the backtest report.
   It merges only if all hold:
   - the PR does what the issue asked, and nothing it didn't ask for;
   - every required gate passes and no existing gate got worse;
   - no hand-written decision logic slipped in outside `learn/`, `guardrails.py`, `dates.py` (section 2b);
   - the product rules in `AGENTS.md` still hold.
   Otherwise it requests changes with specific comments, or closes the PR if the approach is wrong. A closed PR keeps
   its branch, like a failed PR on GitHub, and gets one line in `LEDGER.md` saying why.
6. **Merge.** Squash-merge to `main`, update `STATE.md`, assign the next issue. If two PRs conflict, the one that
   unblocks more lanes goes first and the other rebases.

### Templates

PR description (builder):
```
Closes #<issue>
What: <one paragraph>
Brief section: <e.g. 5.1b>
Gates this should pass: <ids>
Self-check: <test command + result>
Known gaps / follow-ups: <list or "none">
```

Backtest report (backtester, as a PR comment):
```
Backtest of PR #<n> @ <commit> merged onto main @ <commit>
Tests: <passed>/<total>  (new failures: <list or none>)
Gates: <id: pass/fail, number vs threshold> for every gate in gates.tsv (24 section 7 IDs: 6 learn + 6 trust + 5 conv + 7 user; report <passed>/24)
Regressions vs main: <list or none>
Oracle diffs (G-conv): <count, each checked: yes/no>
Wrong actions: <count>   Asks: <count>   Spend on API: $<x>
Verdict on facts only: CLEAN / REGRESSION / BROKEN
```

Main agent decision (as a PR comment, then act on it):
```
Decision: MERGE / REQUEST CHANGES / CLOSE
Request met: yes / partly (<what's missing>) / no
Backtest: <CLEAN / ...>, <one line on anything notable>
Reason: <one or two sentences>
```

### Rules that keep this honest

- The main agent never merges a PR without a backtest report on its latest commit.
- The backtester never edits the PR; if it finds a bug it reports it, the builder fixes it.
- Nobody reviews their own work: the main agent builds nothing; if it must hot-fix something urgently, that fix gets
  backtested and the owner approves the merge.
- Stretch work (support triage, 8b) goes through the same loop into `stretch/support-triage`, and the same loop again
  for the final merge into `main`.
- After the 20:00 feature freeze the main agent only merges bug fixes, each still backtested.
- Speed matters today: the backtester should report within ~15 minutes of a PR going non-draft, and the main agent
  should decide within ~10 minutes of a report. Batch small PRs if the queue builds up.

## 10. Stack

| Need | Use | Why |
|---|---|---|
| Rule schema, validation, JSON Schema for the LLM | **pydantic v2** | One definition gives runtime validation and the structured-output schema |
| LLM calls | **openai** Python SDK (already the `llm` extra), structured outputs | It's an OpenAI hackathon; strict schema output means no parsing hacks |
| Browser + overlay | **Playwright** (already pinned) + existing shadow-DOM overlay | Don't add a frontend framework for one card and one panel |
| Reply classifier, calibration | **scikit-learn** (TF-IDF + logistic regression, calibration) + **joblib** | Trains in seconds on a laptop CPU, runs offline, easy to explain ("a real model we trained, not regexes") |
| Embeddings (only if TF-IDF is weak) | OpenAI `text-embedding-3-small`, cached to disk | Better on paraphrases; cache keeps the demo offline-safe |
| Tests | **pytest**, plus **hypothesis** for evaluator property tests (e.g. "adding a non-matching rule never changes a decision") | Cheap confidence in the pure core |
| Running | **uv** (`uv run`, deps in `pyproject.toml`) | Repo standard |

Deliberately not used: LangChain / LlamaIndex / agent frameworks (one structured call doesn't need them, and they make
the demo harder to debug), any vector DB, fine-tuning a large model (the small classifier is the right size for this
data). Add `pydantic>=2`, `scikit-learn`, `joblib` and `hypothesis` (dev) to `pyproject.toml`.

## 11. Risks and how we handle them

| Risk | Mitigation |
|---|---|
| Live LLM call fails or is slow on stage | Replay cache + learned rules on disk; learning runs async with a "learning…" chip |
| Learner overfits a coincidence (e.g. "item name contains 'scales'") | Features are a closed, human-chosen list; verifier + leave-one-out; prefer the stated "why" |
| Learned rule is unsafe | Pinned rules, allowed-action whitelist, nothing active until Keep |
| Judges think it's scripted | Let a judge teach the expense desk with their own sentence |
| Scope creep | Invoice stays on hand rules exposed as features; learning targets purchase + invoice + expense first; support triage only on its side branch |
| Auto-acting looks reckless to judges | Do is earned and visible on the panel, always undoable, never on pinned rules; show the bank-details stop right after |
| Trust takes too long to climb live | `PROMOTE_STREAK` is config; demo uses 3 and a fast batch of synthetic cases |

| Personalisation feels creepy | Everything it knows is on one panel with Forget buttons; fictional users only; nothing leaves the machine except learner prompts |
| Rhythm needs lots of data to look different | Seed Alex and Sam with recorded synthetic sessions so their rhythms already differ at demo start |
| Fill in the gaps fires at the wrong moment or does unwanted work | Uses the person's own walked-off time, never while typing or in a field; all work is on a hidden branch, so Close costs nothing |

| Learned version is worse than the hand-written one it replaces | Oracle gates (G-conv) must pass before the old code is deleted; until then both run and the backtest compares them |
| Classifier misses a bank-details reply | Guardrail tripwire runs alongside it; either one firing holds the guardrail |

**If time runs short, cut in this order:** team-rule promotion → classifier self-retraining → calibration (keep
evidence-based confidence) → hypothesis tests → habits
(keep rules + rhythm) → expense workflow live teaching (keep it pre-taught) → leave-one-out display. Don't cut: the
verifier, guardrails, learned purchase + invoice rules (G-conv-1/3), the reply classifier, the trust ladder, per-person
profiles with two demo users, fill in the gaps, the replay cache. If the learned label map isn't ready, keep `_LABELS`
for the two sample desks and add the expense desk's labels by hand; that's the one conversion we can live without.

## 12. Decisions and open questions

### Answered (chromium0308, 2026-12-12)

- **Deadline:** submission at **23:59 Europe/Berlin on Sat 12 Dec 2026 (22:59 UTC)**. Building from ~10:15, so about
  13 hours. Internal cutoffs: **feature freeze 20:00**, demo rehearsal + recorded backup 20:00–22:00, submit by 23:00
  (an hour of margin). Anything not merged and green by 20:00 is cut, following the cut order in section 11.
- **Team:** two people. Builders are AI: Claude (Claude Max account) and Codex / GPT (ChatGPT Plus). The two humans
  orchestrate, review merges and rehearse the demo; neither should be stuck writing code by hand.
- **Budget:** **$75 of OpenAI API credit**, shared by everything that calls the API (learner, reply data generation,
  LLM fallback, embeddings, live demo). Rough plan: data generation + labelling for the classifier ~$5, learner
  development ~$10, demo rehearsals + live demo ~$10, leaving ~$50 spare. Use a small, cheap model for data
  generation and labelling and a stronger one only for the learner. Log spend in `LEDGER.md` after each batch; stop and
  ask chromium0308 if total spend passes $50. Never loop API calls unattended.

- **Demo format:** two stages.
  1. **Qualifying round: a recorded video** is what gets us into the finals, so it's the main deliverable for tonight.
     Record it from the real running build, with rules pre-taught in seeded profiles, but *show* teaching happening
     on camera (record the teach moments for real; cut dead time in editing). Every claim in the video must be
     something the build actually does. No mock-ups.
  2. **Finals: live demo with teaching on stage.** Teach the expense workflow live (or support triage, if it merged), let it learn in front of the judges,
     ideally with a judge's own sentence. Needs the replay cache (5.9) and the recorded video as a fallback if anything
     breaks on stage. Prep for this happens after we're through, not before 23:59.

- **Models:** chromium0308's account appears to have access to the full range, including the Codex models (Sol,
  Astra and others) for building. Which models the **$75 API credits** can call is still being checked by
  chromium0308. Until confirmed: don't hard-code model ids. Read them from `.env` (`OPENAI_LEARNER_MODEL`,
  `OPENAI_DATA_MODEL`, `OPENAI_MODEL`, `OPENAI_EMBED_MODEL`). The first builder to touch the API runs one
  `client.models.list()` call and records the available ids in `PREFLIGHT.md`. Pick a strong model for the learner and
  a cheap one for data generation and labelling.

- **Third workflow:** expense claims is the main build (8a). Support ticket triage is a stretch, built by idle
  builders on `stretch/support-triage` and merged only through its gate (8b).

- **Do rung in the video: yes.** The agent acts on its own once a rule earns it, with the 5 s undo on screen. The video
  shows the full arc in ~30 s: asks → offers → does it → operator hits undo and the rule drops a rung → a bank-details
  reply arrives and it stops despite full trust on reminders. Record extra takes of this segment in case of a misfire.

- **Demo users:** "Alex" and "Sam" (fictional). Who drives and who narrates the video is decided separately; a video
  script/spec may follow.

- **Fill in the gaps:** works like a GitHub branch + PR. When someone walks off, the agent finishes the case on a hidden
  branch copy; the real desk is untouched. On return they review it like a PR: Merge, Check out (continue from the
  agent's draft), or Close (carry on from where they left off). Auto-merge exists but is off by default (5.8 §6).

- **Team process:** GitHub model for all our work (9b). Builders open PRs, one dedicated backtest agent reports on
  each, and one main agent decides merge / request changes / close from the request plus the report.

### Suggested timeline for today (local time)

| Time | Milestone |
|---|---|
| 10:15–11:00 | Orchestrator lands the contract changes (`rule_id`, `Mode.ACT`, `Phase.PAUSED`, `user_id`); lanes claimed |
| 11:00–15:00 | Wave A in parallel: L1 rules/evaluator, L11 classifier, L12 label map, L4 expense desk, L7 trust ladder |
| 15:00–18:00 | Wave B: L2 learner + verifier, L10 conversions (oracle gates), L8 profiles, L3 teach mode |
| 18:00–20:00 | Wave C: L9 fill in the gaps, L5 backtest of all gates, bug fixes. **Feature freeze 20:00** |
| 20:00–22:00 | L6 demo script, seeded Alex/Sam profiles, **record the qualifying video** (several takes, real build) |
| 22:00–23:00 | Edit the video, write the submission text, submit |
| After qualifying | Finals prep: live on-stage teaching run-through, replay cache, fallback video |

### Still open

1. Confirm which model ids the API credits can call (chromium0308 checking; see "Models" above).
2. Judging criteria (still `open` in `docs/RULES.md`).