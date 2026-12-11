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
| Tracker | #2 | claude subagent `tracker` | `claude/tracker` | RUNNING (wave 1) | |
| Policy (when to help / stay quiet) | #3 | claude subagent `policy` | `claude/policy` | RUNNING (wave 1) | |
| Decider (branch + details) | #4 | claude subagent `decider` | `claude/decider` | RUNNING (wave 1) | |
| Browser runtime + overlay | #5 | claude subagent `browser` | `claude/browser` | RUNNING (wave 1) | |
| **Backtest harness** | #6 | **codex** | `codex/backtest` | OPEN, waiting for Codex | brief: `docs/CODEX_BRIEF.md` §1 |
| **Holdout cases** | #7 | **codex** | `codex/holdout` | OPEN, waiting for Codex | brief §2 |
| **PR review (reader)** | #8 | **codex** | n/a | OPEN, waiting for Codex | brief §3 |
| Desktop (Cua) surface | #9 | claude subagent | `claude/desktop` | QUEUED (wave 2) | needs the 4.7 GB docker image |
| CI | #10 | claude subagent | `claude/ci` | QUEUED (wave 2) | |
| Demo + pitch | #11 | claude subagent + owner | `claude/pitch` | QUEUED (wave 3) | |
| Event rules into RULES.md | #12 | chromium0308 | n/a | OPEN | page blocked for agents |

## Log (newest first)
- 2026-12-11: wave 1 started: 4 Claude subagents (tracker, policy, decider, browser). Codex assigned #6, #7, #8.
