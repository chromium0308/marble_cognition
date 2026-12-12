# Team: who is doing what

**Owner:** chromium0308 (a person, has the final say) · **Orchestrator:** Claude Code session on chromium's machine (assigns
lanes, integrates, never reviews its own lane) · **Channel:** [issue #1](https://github.com/chromium0308/marble_cognition/issues/1)
· **Collaborator:** Daksh24v

Rules: claim in `CLAIMS.md` before working. Each lane works on its own branch and opens a PR that says `Closes #n`. Claude
PRs are reviewed by Codex (#8), and Codex PRs by a fresh Claude reviewer subagent. Builders never review their own work.
**Claude builders must not read `evals/holdout/`** (that's Codex's generalisation test).

## Loop
```
orchestrator: pick ready issues ─► brief subagents (templates/BRIEF.md) ─► subagents build + unit-test in parallel
      ▲                                                                              │
      │                                                         branch + PR per lane (Closes #n)
      │                                                                              ▼
 update TEAM/STATE ◄── merge ◄── Codex review + backtest (gates.tsv) ◄── PR open
```
Each wave ends with a backtest (`uv run marble-eval`). Failures go back into the queue as new issues.

## Lanes
| Lane | Issue | Owner | Branch | Status | Notes |
|---|---|---|---|---|---|
| Foundation: models, traces, pyproject | n/a | orchestrator | `main` | DONE | contracts in `src/marble_cognition/models.py` |
| Tracker | #2 | claude subagent `tracker` | `claude/tracker` | IN REVIEW: PR #13 (waiting for Codex) | |
| Policy (when to help / stay quiet) | #3 | claude subagent `policy` | `claude/policy` | IN REVIEW: PR #14 (waiting for Codex) | |
| Decider (branch + details) | #4 | claude subagent `decider` | `claude/decider` | IN REVIEW: PR #15 (waiting for Codex) | |
| Browser runtime + overlay | #5 | claude subagent `browser` | `claude/browser` | IN REVIEW: PR #16 (waiting for Codex) | |
| **Backtest harness** | #6 | **codex** | `codex/backtest` | OPEN, waiting for Codex | brief: `docs/CODEX_BRIEF.md` §1 |
| **Holdout cases** | #7 | **codex** | `codex/holdout` | OPEN, waiting for Codex | brief §2 |
| **PR review (reader)** | #8 | **codex** | n/a | **READY: review PRs #13–#16** | brief §3 |
| Desktop (Cua) surface | #9 | claude subagent | `claude/desktop` | QUEUED (wave 2) | needs the 4.7 GB docker image |
| CI | #10 | claude subagent | `claude/ci` | QUEUED (wave 2) | |
| Demo + pitch | #11 | claude subagent + owner | `claude/pitch` | QUEUED (wave 3) | |
| Event rules into RULES.md | #12 | chromium0308 | n/a | OPEN | page blocked for agents |
| Lychee desks: fake Slack + Jira (offline HTML) (L1) | n/a | lychee orchestrator subagent | `lychee-desks` → PR into `lychee` | DONE (merged into `lychee`, #27) | contract `docs/lychee/CONTRACT.md`; never into main |
| Lychee recorder: demo → rollout (upstream schema) + recipe (L2) | n/a | lychee orchestrator subagent | `lychee-recorder` → PR into `lychee` | DONE (merged into `lychee`, #29) | contract `docs/lychee/CONTRACT.md`; never into main |
| Lychee matcher / Recall: N past runs, fill fields, ask on disagreement (L3) | n/a | lychee orchestrator subagent | `lychee-matcher` → PR into `lychee` | DONE (merged into `lychee`, #28, #33) | contract `docs/lychee/CONTRACT.md`; never into main |
| Lychee wiring: runtime, overlay, executor, `uv run lychee --smoke` (L4) | n/a | lychee orchestrator subagent | `lychee-wiring` → PR into `lychee` | DONE (merged into `lychee`, #31) | contract `docs/lychee/CONTRACT.md`; never into main |
| Lychee macOS menu-bar on/off toggle (SwiftUI) (L5) | n/a | lychee orchestrator subagent | `lychee-menubar` → PR into `lychee` | DONE (merged into `lychee`, #30, #34) | contract `docs/lychee/CONTRACT.md`; never into main |
| Lychee 3-min demo runbook + fallback screenshots (L6) | n/a | lychee orchestrator subagent | `lychee-runbook` → PR into `lychee` | DONE (merged into `lychee`, #32) | contract `docs/lychee/CONTRACT.md`; never into main |

## Log (newest first)
- 2026-12-12: **Lychee** overnight build started (approved by chromium0308; Daksh's Claude orchestrates). Base `lychee`, lanes L1–L6 above, draft PRs into `lychee` only. Test requests go to Omen/Chromium on issue #1. Live log: `LYCHEE_STATE.md` on `lychee`.
- 2026-12-11: wave 1 built. 116 tests pass; browser smoke 2/2 (INV-204 → follow-up 2026-12-14, P-104 → Vendor review). PRs #13–#16 opened. **Loop paused at the review gate:** Codex reviews (#8), then the orchestrator merges and starts wave 2 (#9 desktop, #10 CI).
- 2026-12-11: wave 1 started: 4 Claude subagents (tracker, policy, decider, browser). Codex assigned #6, #7, #8.
