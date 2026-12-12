# Lychee: overnight state
updated: 2026-12-12 06:45 UTC   by: lychee orchestrator (Claude, for Daksh24v)

Goal: Slack bug report → Jira ticket, learned live from ONE demonstration (Notice / Recall / Ask / Finish), plus a macOS
menu-bar on/off toggle. Contract: [`docs/lychee/CONTRACT.md`](docs/lychee/CONTRACT.md). Base branch `lychee`; lane PRs
are drafts into `lychee`; nothing goes into `main` except one final draft PR for review.

## Lanes
| Lane | Branch | Status | PR | Review |
|---|---|---|---|---|
| L1 desks | `lychee-desks` | **MERGED** | #27 | Omen: RC → fixed → APPROVED |
| L2 recorder | `lychee-recorder` | **MERGED** (via #31) | #29 | Omen: APPROVED round 2; Chromium: RC ×2, approved pre-round-3; fresh Claude reviewer: RC round 3 → RC round 4 → **APPROVED round 5 (06af046)** |
| L3 matcher | `lychee-matcher`, `lychee-matcher-fix` | **MERGED** (#28; #33 via #31) | #28, #33 | Omen: APPROVED #28, tested #33; Chromium: RC #28; fresh Claude reviewer: **APPROVED #33** |
| L4 wiring | `lychee-wiring` | **MERGED** | #31 | Chromium: RC → **APPROVED ce61317**; Omen: smoke 12/12 |
| L5 menu bar | `lychee-menubar`, `lychee-menubar-2` | **MERGED** | #30, #34 | Chromium: APPROVED #30 ×2; Omen: APPROVED #34 |
| L6 runbook | `lychee-runbook` | **MERGED** | #32 | Omen: APPROVED 48665ae |
| polish | `lychee-polish` | **MERGED** | #35 | Omen: Windows acceptance passed; fresh Claude reviewer: RC (double-accept, S-2) → **APPROVED 0e1c0cb** |

## Verified on `lychee` @ c6c4691 (06:40 UTC, macOS)
- `uv run pytest -q` → 318 passed.
- `uv run lychee --smoke` → 13/13 steps, 47.6 s.
- `swift test` (macos/LycheeMenuBar) → 22 tests, 0 failures.
- Menu bar `--selftest-start-stop` against the real `uv run lychee --headless` → PASS, graceful stop 0.05 s, status `running=false`, no leftover process.

## Open follow-ups (not blocking)
- ~~Overlay: no `e.repeat` guard~~ fixed with F1/B-1 (overlay swallows repeats and a second Tab on the same card; the runtime's stage check was already in place).
- Recorder: `duration_ms` uses a stale `last_open` after a detour; a retake after the 10-minute timeout with no reopen is ignored.
- Executor: a silent Cancel failure in `_abandon_form`; Labels are not read back.
- Not tested: the headed side-by-side windows, the SwiftUI menu UI states in a real GUI session, and Windows liveness (tested only by Omen, on af07c4a).

## Blockers
- none open. **F1/B-1 fixed** (S-2): after "Send the reply" a stray `u` / Ctrl+Z deleted the confirmed ticket and reply, because the executor left focus on the desk's `#send-reply` button; `send_reply` now restores the person's focus (or blurs to body) in `finally`. Commit: see the top of the log.

## Log (newest first)
- 2026-12-12: F1/B-1 fixed on `lychee` (focus restored after the Slack reply write; repeated Tab swallowed in the overlay; 3 headless regression tests in `tests/test_lychee_overlay_keys.py`).
- 06:40 UTC: #35 merged after an independent re-review. `lychee` verified (318 passed, smoke 13/13, swift 22/22, menu-bar selftest PASS).
- 06:05 UTC: #31 merged (carries #29 and #33), then #32. Chromium did not reply within 2 h on #29 round 3, #33 or #35, so fresh Claude reviewer subagents reviewed them per the hand-off rule (noted on each PR). The #29 reviews found two more retake bugs; fixed in rounds 4–5.
- 03:15 UTC: #27 and #30 merged into lychee after independent approval. Chromium RC on #31 (keys in auto-focused fields, orphan on partial failure, drafts overwritten) and #29 round 2 (N1). Fixers running. Matcher fix PR #33 makes labels an Ask after one run (adds a second question in the live story).
- 03:00 UTC: L4 #31 open; combined tree 229 tests, smoke 11/11. Menu bar starts/stops the real runtime (selftest PASS). #28 merged into lychee after Omen's approval. Fixers addressed Omen on #27/#29. L6 runbook started.
- 02:45 UTC: L1/L2/L3/L5 draft PRs #27/#29/#28/#30 open; test + review requested on issue #1. L4 wiring started on `lychee-wiring` (stacked on L1–L3). Tracking-rows PR into main: #26.
- 02:35 UTC: incident: a commit with stray working-tree changes (PR #20's files) was pushed to `lychee`; reset `lychee` to c58c05e + clean rename commit (force-with-lease) before any lane branched from it.
- 02:35 UTC: lane branches renamed `lychee-<topic>` (git cannot hold `lychee` and `lychee/<topic>`).
- 02:30 UTC: contract written, lanes claimed, builders L1/L2/L3/L5 started.
