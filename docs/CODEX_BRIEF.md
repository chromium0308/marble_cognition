# Brief: Codex on backtesting + PR review

> **Update 2026-12-12 ([`LEARN_THE_RULE.md`](LEARN_THE_RULE.md), wins on conflict):** Codex is now the **backtester for
> every PR** (§9b): on each non-draft PR, run the full test suite and every gate in `gates.tsv` on a fresh checkout of the
> PR merged onto current `main`, and post the 9b backtest report as a PR comment. Facts only; never edit the PR. This
> replaces §3 below (approve / request-changes reviews): the main agent decides. Your own lane is L5 (#48).
> **Holdout additions (L5):** expense claims cases (incl. the 52.40 meal trap and one genuinely ambiguous case), two
> synthetic user traces (fast / slow, different rules), and support triage holdout tickets if 8b starts.
> Claude builders still must not read `evals/holdout/`.

> **Kickoff prompt (paste into Codex):**
> You are the Codex agent on github.com/chromium0308/marble_cognition, in the 9b backtester role. Read
> docs/CODEX_BRIEF.md and docs/LEARN_THE_RULE.md (section 9b and section 7) and follow them. For every non-draft PR:
> check out the PR merged onto current `main` in a fresh checkout, run the full suite (`uv run pytest -q`,
> `uv run marble-demo --smoke`) and every gate in `gates.tsv`, then post the 9b backtest report as a PR comment, facts
> only. Never edit the PR; if you find a bug, report it and the builder fixes it. Holdout access is as the banner above
> says: you build and read `evals/holdout/` (L5, #48); Claude builders never do. Claim L5 in CLAIMS.md first; report in issue #1.


Start by reading `AGENTS.md`, `PROBLEM.md`, `docs/DESIGN.md`, `docs/TEAM.md` and `src/marble_cognition/models.py`. Claim each
item in `CLAIMS.md` (append a line, then push) before you start it.

- **Goal:** prove, with numbers, that the agent picks the right branch and **knows when to stay quiet**. Judged event, no
  leaderboard. Our backtest is the local "scorer" (framework Principle 1).
- **Deadline:** 23:59 Europe/Berlin, Sat 12 Dec 2026 (22:59 UTC); feature freeze 20:00 Berlin. See `docs/RULES.md`.
- **May touch:** `src/marble_cognition/evals.py`, `evals/**`, `tests/test_evals.py`, `gates.tsv`, `CLAIMS.md`, and PR reviews.
  **May not touch:** other modules (open an issue instead), `upstream/` (read-only), `main` directly, secrets.
- **Report:** issue #1, format `[codex → orchestrator] RESULT/BLOCKER/DECISION: …`. Files with md5s.
- **Environment:** `uv sync`, then `uv run pytest`. No OpenAI key is needed (the decider has a rules backend).

## §1. Backtest harness (#6), branch `codex/backtest`
- `src/marble_cognition/evals.py` with `main()` (entry point `marble-eval`). Use `traces.load_all()`.
- For each rollout: build a fresh tracker, decider and policy. Feed events in order. Synthesise `Activity` from timestamps
  (a `type` event = keystroke; `focused_editable` is true after clicking a textarea/date target until the save click).
  Ask the policy at **every event** and at 250 ms ticks between events.
- Metrics per workflow and overall:
  - `branch_acc`: the decider's action at the decision point vs `Rollout.branch_taken()` / `expected_receipt`;
  - `param_match`: route queue matches; date is a valid ISO date ≥ the promised date; reminder body is non-empty and names the invoice;
  - `interrupt_while_typing` (**must be 0**); `noise_on_obvious_steps` (non-silent nudges on linear segments);
  - `ask_rate_at_decision`; `time_to_first_offer_ms` after the decision node.
- Output: `out/backtest.json` and one appended row in `gates.tsv` (`reader=codex`). Exit non-zero if `interrupt_while_typing > 0`
  or `branch_acc < 1.0` on the 6 sample rollouts.
- Pre-register the pass rule in the PR description **before** running it on the builders' code.

## §2. Holdout cases (#7), branch `codex/holdout`
- `evals/holdout/invoice.json` (about 20) and `evals/holdout/purchase.json` (about 12). Fictional only. Each has an
  `expected` block: `{"kind": "draft_reminder"|"schedule_follow_up"|"route"|"ask", "params": {...}}`.
- Traps: a dispute ("we never received the goods") → ask; "already paid last week" → ask; a partial payment; a date in the past;
  "next Tuesday"; a date with no weekday; budget == total; over budget + inactive vendor (which wins? write down your call
  and why); a preferred vendor missing from the list.
- The harness scores these as `holdout_acc`. Don't tune them to pass. Claude builders never see this folder.

## §3. PR backtest, 9b backtester role (replaces the old reader/review role, #8)
- For every non-draft PR: fresh checkout of the PR merged onto current `main`. Never push to the PR branch.
- Run the full suite (`uv run pytest -q`), `uv run marble-demo --smoke`, `uv sync --locked`, upstream `validate.py` for any
  new data, and every gate in `gates.tsv` (24 section 7 IDs: 6 learn + 6 trust + 5 conv + 7 user). Run the same on
  `main` so new failures are paired against the baseline.
- Post the backtest report from `docs/LEARN_THE_RULE.md` section 9b as a PR comment: tests, per-gate pass/fail with
  number vs threshold, regressions vs main, oracle diffs, wrong actions, asks, API spend, and a verdict of CLEAN /
  REGRESSION / BROKEN. Facts only: no approve or request-changes reviews, no merge advice. The main agent decides, the
  orchestrator merges.
- Add a `gates.tsv` row for each gate you run. Holdout files stay under `evals/holdout/`; never paste them into a PR comment.
