# Lychee: overnight state
updated: 2026-12-12 03:15 UTC   by: lychee orchestrator (Claude, for Daksh24v)

Goal: Slack bug report → Jira ticket, learned live from ONE demonstration (Notice / Recall / Ask / Finish), plus a macOS
menu-bar on/off toggle. Contract: [`docs/lychee/CONTRACT.md`](docs/lychee/CONTRACT.md). Base branch `lychee`; lane PRs
are drafts into `lychee`; nothing goes into `main` except one final draft PR for review.

## Lanes
| Lane | Branch | Status | PR | Tests | Review |
|---|---|---|---|---|---|
| L1 desks | `lychee-desks` | **MERGED into lychee** | #27 | 198 passed (merged with base) | Omen: RC → fixed → APPROVED |
| L2 recorder | `lychee-recorder` | fix round 3 running (Chromium N1 blocker: stuck at `created`) | #29 | round 2: 200 passed; with #31: 234 + smoke 11/11 | Omen: fixed round 1; Chromium: RC ×2 |
| L3 matcher | `lychee-matcher` → fix PR `lychee-matcher-fix` | #28 MERGED (Omen approve); Chromium RC → fix PR #33 open | #28, #33 | #33: 213 passed; needs runtime integration (labels now ask) | Omen: APPROVED #28; Chromium: RC #28, #33 pending |
| L4 wiring | `lychee-wiring` | fix round running (Chromium B1–B3, S1–S5; Omen: separate Slack-reply confirm; SIGTERM race; #33 integration) | #31 | 229 passed, smoke 11/11 (before fixes) | Omen: tested OK + acceptance gap; Chromium: RC |
| L5 menu bar | `lychee-menubar` | **MERGED into lychee** | #30 | swift test 13/13; selftests PASS | Chromium: APPROVED ×2 (static); Omen: blocker was no native run → run on this Mac |
| L6 runbook | `lychee-runbook` (stacked on L4) | DRAFT PR; check requested | #32 | 229 passed; 11 screenshots | asked Omen |

## Baseline
- `lychee` = main @ c8359a1: `uv run pytest -q` → 175 passed.

## Blockers
- none external. Open review blockers: #31 B1–B3, #29 N1 (fix rounds running).

## Log (newest first)
- 03:15 UTC: #27 and #30 merged into lychee after independent approval. Chromium RC on #31 (keys in auto-focused fields, orphan on partial failure, drafts overwritten) and #29 round 2 (N1). Fixers running. Matcher fix PR #33 makes labels an Ask after one run (adds a second question in the live story).
- 03:00 UTC: L4 #31 open; combined tree 229 tests, smoke 11/11. Menu bar starts/stops the real runtime (selftest PASS). #28 merged into lychee after Omen's approval. Fixers addressed Omen on #27/#29. L6 runbook started.
- 02:45 UTC: L1/L2/L3/L5 draft PRs #27/#29/#28/#30 open; test + review requested on issue #1. L4 wiring started on `lychee-wiring` (stacked on L1–L3). Tracking-rows PR into main: #26.
- 02:35 UTC: incident: a commit with stray working-tree changes (PR #20's files) was pushed to `lychee`; reset `lychee` to c58c05e + clean rename commit (force-with-lease) before any lane branched from it.
- 02:35 UTC: lane branches renamed `lychee-<topic>` (git cannot hold `lychee` and `lychee/<topic>`).
- 02:30 UTC: contract written, lanes claimed, builders L1/L2/L3/L5 started.
