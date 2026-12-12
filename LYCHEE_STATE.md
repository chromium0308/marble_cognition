# Lychee: overnight state
updated: 2026-12-12 02:30 UTC   by: lychee orchestrator (Claude, for Daksh24v)

Goal: Slack bug report → Jira ticket, learned live from ONE demonstration (Notice / Recall / Ask / Finish), plus a macOS
menu-bar on/off toggle. Contract: [`docs/lychee/CONTRACT.md`](docs/lychee/CONTRACT.md). Base branch `lychee`; lane PRs
are drafts into `lychee`; nothing goes into `main` except one final draft PR for review.

## Lanes
| Lane | Branch | Status | PR | Tests | Review |
|---|---|---|---|---|---|
| L1 desks | `lychee/desks` | RUNNING | | | |
| L2 recorder | `lychee/recorder` | RUNNING | | | |
| L3 matcher | `lychee/matcher` | RUNNING | | | |
| L4 wiring | `lychee/wiring` | QUEUED (needs L1–L3) | | | |
| L5 menu bar | `lychee/menubar` | RUNNING | | | |
| L6 runbook | `lychee/runbook` | QUEUED (needs L4) | | | |

## Baseline
- `lychee` = main @ c8359a1: `uv run pytest -q` → 175 passed.

## Blockers
- none yet

## Log (newest first)
- 02:30 UTC: contract written, lanes claimed, builders L1/L2/L3/L5 started.
