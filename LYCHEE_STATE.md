# Lychee: overnight state
updated: 2026-12-12 02:45 UTC   by: lychee orchestrator (Claude, for Daksh24v)

Goal: Slack bug report → Jira ticket, learned live from ONE demonstration (Notice / Recall / Ask / Finish), plus a macOS
menu-bar on/off toggle. Contract: [`docs/lychee/CONTRACT.md`](docs/lychee/CONTRACT.md). Base branch `lychee`; lane PRs
are drafts into `lychee`; nothing goes into `main` except one final draft PR for review.

## Lanes
| Lane | Branch | Status | PR | Tests | Review |
|---|---|---|---|---|---|
| L1 desks | `lychee-desks` | DRAFT PR, test requested | #27 | 184 passed | asked Omen + Chromium 02:20 |
| L2 recorder | `lychee-recorder` | DRAFT PR, test requested | #29 | 189 passed; seeds validate | asked Omen + Chromium 02:40 |
| L3 matcher | `lychee-matcher` | DRAFT PR, test requested | #28 | 186 passed | asked Omen + Chromium 02:30 |
| L4 wiring | `lychee-wiring` (merges #27–#29) | RUNNING | | combined base 209 passed | |
| L5 menu bar | `lychee-menubar` | DRAFT PR, test requested | #30 | swift test 7/7; headless start/stop selftest PASS | asked Omen + Chromium 02:45 |
| L6 runbook | `lychee-runbook` | QUEUED (needs L4) | | | |

## Baseline
- `lychee` = main @ c8359a1: `uv run pytest -q` → 175 passed.

## Blockers
- none yet

## Log (newest first)
- 02:45 UTC: L1/L2/L3/L5 draft PRs #27/#29/#28/#30 open; test + review requested on issue #1. L4 wiring started on `lychee-wiring` (stacked on L1–L3). Tracking-rows PR into main: #26.
- 02:35 UTC: incident: a commit with stray working-tree changes (PR #20's files) was pushed to `lychee`; reset `lychee` to c58c05e + clean rename commit (force-with-lease) before any lane branched from it.
- 02:35 UTC: lane branches renamed `lychee-<topic>` (git cannot hold `lychee` and `lychee/<topic>`).
- 02:30 UTC: contract written, lanes claimed, builders L1/L2/L3/L5 started.
