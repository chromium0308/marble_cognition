# Learning backtest fixtures

Run `uv run marble-eval` from the repository root. The CLI replays the
available gates offline, uses headless Chrome for the resume checks, and
reports aggregate results. A failed gate is reported in the scorecard.

`manifest.json` records MD5s of the LF-normalized JSON fixtures. Its nonce
keeps the combined SHA-256 in `STATE.md` from serving as a label oracle.

## Expense claims

`expense/rollouts/E-*.json` uses the rollout envelope from PR #51. Each file
includes a `case` object with the same keys as the expense desk's
`desks/expense/cases.json`. Its events end at the decision point, with the
receipt and policy limit available to the agent.

`expense/expected.json` maps case IDs to frozen `kind` and `params` objects.
Routes carry the exact desk queue label in `params.queue`. Asks use
`"kind": "ask"` and empty params. Keep this file out of any learner input.
An attached receipt with `receipt_amount: null` represents an unreadable amount.

## User rhythm

`users/alex.json` and `users/sam.json` are synthetic invoice sessions on the
same eight fictional cases. Each file uses the version 1 rollout envelope and
adds `user_id` and `display_name`. Events use elapsed, monotonic integer
milliseconds in `t_ms`, starting from the first case opening.

- `case_id` identifies the active case. `marker` is present on the opening
  and terminal events, with values `case_open` and `case_done`.
- `focused_editable` is present when editable focus changes. Carry the last
  value forward, starting at false. A `type` event represents one keystroke.
- Measure between-case pauses from `case_done` to the next `case_open`.
  The first and last `type` timestamps in a case bound its typing span.
  Alex types evenly. Sam leaves a longer pause between pairs of keystrokes.

For G-user-2, replay both streams with learned timing and with policy v1's fixed
timing. Include ticks between events when checking for mid-typing interruptions.

## Schema validation

The upstream validator discovers rollouts in `<workflow_id>/rollouts/` under
its data root. For a validator run, stage the expense rollouts beside PR #51's
workflow graph and the user streams beside the upstream invoice workflow graph
in a temporary data root. Point the validator's `DATA` at that root. The expected
labels stay outside the staged data.
