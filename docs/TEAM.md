# Team: who is doing what

**Owner:** chromium0308 (a person, has the final say, can veto any merge) · **Main agent:** "chromium", the orchestrator
Claude Code session on chromium's machine (writes the issues, reviews and merges, builds nothing itself) ·
**Backtester:** Codex (runs every gate on every PR) · **Builders:** Claude and Codex agents, one per lane ·
**Channel:** [issue #1](https://github.com/chromium0308/marble_cognition/issues/1) · **Collaborator:** Daksh24v

Rules ([`LEARN_THE_RULE.md`](LEARN_THE_RULE.md) §9b, replacing the old Claude ↔ Codex cross-review): no issue, no work.
Claim in `CLAIMS.md` before working. Each lane works on its own branch (`claude/<lane>` / `codex/<lane>`) and opens a
non-draft PR with the 9b template that says `Closes #n`. The backtester posts a backtest report on every non-draft PR
(facts only, never edits it); the main agent merges, requests changes or closes from the issue, the diff and the report.
Nobody reviews their own work. Feature freeze 20:00 Europe/Berlin: after it, bug fixes only.
**Claude builders must not read `evals/holdout/`** (that's Codex's generalisation test).

## Loop
```
 main agent: issue (the request) ─► builder: claim → branch → work → self-check → PR (Closes #n)
      ▲                                                                              │
      │                                                                              ▼
 update STATE/TEAM ◄── merge / request changes / close ◄── main agent ◄── backtester: report (gates.tsv + tests)
```
The backtester runs on the PR merged onto current `main` (`uv run pytest`, `uv run marble-eval`, the gates in
`gates.tsv`). Failures go back to the builder; a closed PR keeps its branch and gets one line in `LEDGER.md`.

## Lanes
| Lane | Issue | Owner | Branch | Status | Notes |
|---|---|---|---|---|---|
| Foundation: models, traces, pyproject | n/a | orchestrator | `main` | DONE | contracts in `src/marble_cognition/models.py` |
| Tracker | #2 | claude subagent `tracker` | `claude/tracker` | DONE: PR #13 merged | |
| Policy (when to help / stay quiet) | #3 | claude subagent `policy` | `claude/policy` | DONE: PR #14 merged | |
| Decider (branch + details) | #4 | claude subagent `decider` | `claude/decider` | DONE: PR #15 merged | |
| Browser runtime + overlay | #5 | claude subagent `browser` | `claude/browser` | DONE: PR #16 merged, follow-ups #20 | |
| **Backtest harness** | #6 | **codex** | `codex/backtest` | OPEN | brief: `docs/CODEX_BRIEF.md` §1 |
| **Holdout cases** | #7 | **codex** | `codex/holdout` | OPEN | brief §2; expense + user traces now under L5 |
| **PR review (reader)** | #8 | **codex** | n/a | REPLACED by the 9b backtester role | brief §3 |
| Desktop (Cua) surface | #9 | claude subagent | `claude/desktop` | QUEUED (after the lanes below) | needs the 4.7 GB docker image |
| CI | #10 | claude subagent | `claude/ci` | DONE: PR #17 merged | |
| Demo + pitch | #11 | claude subagent + owner | `claude/pitch` | folded into L6 (#49) | |
| Event rules into RULES.md | #12 | chromium0308 | n/a | OPEN | deadline known; judging criteria still open |
| L1 Rule language + evaluator + features | #38 | claude | `claude/rules` | OPEN | brief 5.1–5.3; wave A |
| L11 Reply classifier | #46 | claude | `claude/classifier` | OPEN | brief 5.1b; G-conv-2; wave A |
| L12 Learned tracker label map | #47 | claude | `claude/labels` | OPEN | brief 5.1c; G-conv-4; wave A |
| L4 Expense claims workflow | #41 | claude | `claude/expense` | OPEN | brief 8a; G-learn-4 groundwork; wave A |
| L7 Trust ladder | #42 | claude | `claude/trust` | OPEN | brief 5.7; G-trust-1..6; wave A |
| L2 Learner + verifier + replay cache | #39 | claude | `claude/learner` | OPEN | brief 5.4, 5.5, 5.9; G-learn-1/3/5/6; wave B |
| L10 Convert purchase + invoice to learned rules | #45 | claude | `claude/convert` | OPEN | brief 2b, 6; G-conv-1/3/5, G-learn-2; wave B |
| L8 Personal profiles | #43 | claude | `claude/profiles` | OPEN | brief 5.8 §1–5; G-user-1/2/5/6; wave B |
| L3 Teach mode in browser | #40 | claude | `claude/teach` | OPEN | brief 5.6; demo steps 1–5; wave B |
| L9 Fill in the gaps | #44 | claude | `claude/resume` | OPEN | brief 5.8 §6; G-user-3/4/7; wave C |
| L5 Holdout + backtest of learned rules, trust, profiles | #48 | **codex** | `codex/backtest-learned` | OPEN | brief 7, 8a; all G-learn/G-trust/G-user; wave C |
| L6 Demo script + recorded fallback | #49 | orchestrator | `orchestrator/demo` | OPEN | brief 12, 5.9; after the freeze |
| S1 Support triage (stretch) | #50 | any idle builder | `stretch/support-triage` | OPEN | brief 8b; merges only through the 8b gate |

## Log (newest first)
- 2026-12-12: learning brief adopted ([`LEARN_THE_RULE.md`](LEARN_THE_RULE.md)). Review moves to the 9b loop (builders →
  Codex backtester → main agent decides). Lanes L1–L12 and S1 opened as #38–#50; contract changes land first (#37).
- 2026-12-12: wave 1 merged (#13–#16, follow-ups #20) and CI (#17). 207 tests pass.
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
- 2026-12-12: **Lychee** overnight build started (approved by chromium0308; Daksh's Claude orchestrates). Base `lychee`, lanes L1–L6 above, draft PRs into `lychee` only. Test requests go to Omen/Chromium on issue #1. Live log: `LYCHEE_STATE.md` on `lychee`.
- 2026-12-11: wave 1 built. 116 tests pass; browser smoke 2/2 (INV-204 → follow-up 2026-12-14, P-104 → Vendor review). PRs #13–#16 opened. **Loop paused at the review gate:** Codex reviews (#8), then the orchestrator merges and starts wave 2 (#9 desktop, #10 CI).
- 2026-12-11: wave 1 started: 4 Claude subagents (tracker, policy, decider, browser). Codex assigned #6, #7, #8.
