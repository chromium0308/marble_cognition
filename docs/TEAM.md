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
| Tracker | #2 | claude subagent `tracker` | `claude/tracker` | MERGED: PR #13 | |
| Policy (when to help / stay quiet) | #3 | claude subagent `policy` | `claude/policy` | MERGED: PR #14 | |
| Decider (branch + details) | #4 | claude subagent `decider` | `claude/decider` | MERGED: PR #15 | |
| Browser runtime + overlay | #5 | claude subagent `browser` | `claude/browser` | MERGED: PR #16 | |
| **Backtest harness** | #6 | **codex** | `codex/backtest` | OPEN, waiting for Codex | brief: `docs/CODEX_BRIEF.md` §1 |
| **Holdout cases** | #7 | **codex** | `codex/holdout` | OPEN, waiting for Codex | brief §2 |
| **PR review (reader)** | #8 | **codex** (interim: claude reader subagent) | n/a | **READY: review #17, #20 and later PRs** | brief §3 |
| Desktop (Cua) surface | #9 | claude subagent | `claude/desktop` | BLOCKED: Docker Desktop not running | owner: start Docker Desktop, then pull the image |
| CI | #10 | orchestrator | `claude/ci` | IN REVIEW: PR #17 (GitHub run green) | reader: claude subagent |
| Wave 1 review follow-ups | #18, #19 | claude subagent `followups` | `claude/review-followups` | IN REVIEW: PR #20 | 200 tests, smoke 2/2 |
| Demo + pitch | #11 | claude subagent `pitch` + owner | `claude/pitch` | DRAFTED: refreshing screenshots | docs/DEMO.md, docs/PITCH.md |
| Event rules into RULES.md | #12 | chromium0308 | n/a | OPEN | page blocked for agents |

## Log (newest first)
- 2026-12-11: the reader re-checked the fixes and approved all 4, so #13–#16 were merged (main: 175 tests, smoke 2/2). Follow-ups #18 and #19 → PR #20 (200 tests). CI PR #17 green on GitHub. Pitch and demo drafted (#11). #9 desktop blocked: Docker Desktop not running.
- 2026-12-11: Codex not online yet, so a **fresh Claude reader subagent** reviewed #13–#16 (comments on each PR). Verdicts: #14 approve; #13, #15, #16 request changes (2 blockers in the browser runtime: re-offering over the person's own save, and answer offers ignoring ACTING/Esc). The builders are fixing their own findings; the reader re-checks. Codex keeps #6, #7 and review of all later PRs.
- 2026-12-11: wave 1 built. 116 tests pass; browser smoke 2/2 (INV-204 → follow-up 2026-12-14, P-104 → Vendor review). PRs #13–#16 opened. **Loop paused at the review gate:** Codex reviews (#8), then the orchestrator merges and starts wave 2 (#9 desktop, #10 CI).
- 2026-12-11: wave 1 started: 4 Claude subagents (tracker, policy, decider, browser). Codex assigned #6, #7, #8.
