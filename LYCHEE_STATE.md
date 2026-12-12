# Lychee: overnight state
updated: 2026-12-12 03:00 UTC   by: lychee orchestrator (Claude, for Daksh24v)

Goal: Slack bug report → Jira ticket, learned live from ONE demonstration (Notice / Recall / Ask / Finish), plus a macOS
menu-bar on/off toggle. Contract: [`docs/lychee/CONTRACT.md`](docs/lychee/CONTRACT.md). Base branch `lychee`; lane PRs
are drafts into `lychee`; nothing goes into `main` except one final draft PR for review.

## Lanes
| Lane | Branch | Status | PR | Tests | Review |
|---|---|---|---|---|---|
| L1 desks | `lychee-desks` | fixed after Omen's review (c49438c), re-check requested | #27 | 187 passed | Omen: changes requested → fixed |
| L2 recorder | `lychee-recorder` | fixed after Omen's review (f2fc07a), re-check requested | #29 | 195 passed; upstream validate OK | Omen: changes requested → fixed |
| L3 matcher | `lychee-matcher` | **MERGED into lychee** | #28 | 186 passed | Omen: APPROVED |
| L4 wiring | `lychee-wiring` (contains #27–#29 + fixes) | DRAFT PR, test requested | #31 | 229 passed; `uv run lychee --smoke` 11/11, 44 s (×4 runs) | asked Omen + Chromium |
| L5 menu bar | `lychee-menubar` | DRAFT PR, test requested | #30 | swift test 7/7; selftest start/stop PASS against the real `uv run lychee --headless` | asked Omen + Chromium |
| L6 runbook | `lychee-runbook` (stacked on L4) | RUNNING | | | |

## Baseline
- `lychee` = main @ c8359a1: `uv run pytest -q` → 175 passed.

## Blockers
- none yet

## Log (newest first)
- 03:00 UTC: L4 #31 open; combined tree 229 tests, smoke 11/11. Menu bar starts/stops the real runtime (selftest PASS). #28 merged into lychee after Omen's approval. Fixers addressed Omen on #27/#29. L6 runbook started.
- 02:45 UTC: L1/L2/L3/L5 draft PRs #27/#29/#28/#30 open; test + review requested on issue #1. L4 wiring started on `lychee-wiring` (stacked on L1–L3). Tracking-rows PR into main: #26.
- 02:35 UTC: incident: a commit with stray working-tree changes (PR #20's files) was pushed to `lychee`; reset `lychee` to c58c05e + clean rename commit (force-with-lease) before any lane branched from it.
- 02:35 UTC: lane branches renamed `lychee-<topic>` (git cannot hold `lychee` and `lychee/<topic>`).
- 02:30 UTC: contract written, lanes claimed, builders L1/L2/L3/L5 started.
