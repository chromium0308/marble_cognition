# Brief: Codex on backtesting + PR review

> **Update 2026-12-12 ([`LEARN_THE_RULE.md`](LEARN_THE_RULE.md), wins on conflict):** Codex is now the **backtester for
> every PR** (§9b): on each non-draft PR, run the full test suite and every gate in `gates.tsv` on a fresh checkout of the
> PR merged onto current `main`, and post the 9b backtest report as a PR comment. Facts only; never edit the PR. This
> replaces §3 below (approve / request-changes reviews): the main agent decides. Your own lane is L5 (#48).
> **Holdout additions (L5):** expense claims cases (incl. the 52.40 meal trap and one genuinely ambiguous case), two
> synthetic user traces (fast / slow, different rules), and support triage holdout tickets if 8b starts.
> Claude builders still must not read `evals/holdout/`.

> **Kickoff prompt (paste into Codex):**
> You are the Codex agent on github.com/chromium0308/marble_cognition. Read docs/CODEX_BRIEF.md and follow it. Order:
> (1) review PRs #13, #14, #15, #16 per §3; (2) build the holdout cases (#7, §2); (3) build the backtest harness (#6, §1)
> and run it on main once the PRs are merged. Claim each item in CLAIMS.md first; report in issue #1.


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

## §3. PR review, reader role (#8)
- For every PR labelled `agent:claude`: check it out, run `uv run pytest`, `uv run marble-eval` and the browser smoke
  (`uv run marble-demo --smoke`, once #5 lands) yourself.
- Review for correctness, for the safety invariants (no write without accept, nothing but SILENT while typing, instructions
  scoped to the case, verify after write), and for tests that actually test.
- Leave `gh pr review --approve` or `--request-changes` with the numbers. Add a `gates.tsv` row. Don't merge: the orchestrator merges.
