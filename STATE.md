# State: marble_cognition
updated: 2026-12-11 21:15 UTC   by: orchestrator (claude)

## Done
- Foundation on main: `models.py` contracts, `traces.py`, DESIGN/TEAM/CODEX_BRIEF docs, issues #1–#12.
- Wave 1 built and verified on the combined tree (116 tests pass, smoke 2/2). PRs: #13 tracker, #14 policy, #15 decider, #16 browser.
## Running (what, where, started, expected end)
- Waiting for Codex review of #13–#16 (#8).
## Next
- Merge #13 → #14 → #15 → #16 once reviewed. Then wave 2: #9 desktop (Cua), #10 CI. Codex: #7 holdout, #6 backtest.
- Wave 1 follow-ups (from the builders' reports): 5 s undo hint (DESIGN), decider runs synchronously (an LLM would stall the loop), document `t_ms` semantics and the purchase `reset(case_id)` in models.py, `Proposal.params` dict makes it unhashable.
## Open questions / decisions waiting
- #12 event rules and judging criteria (owner).
- Over budget + vendor inactive: decider picks Vendor review at 0.55 confidence, so the policy asks. Holdout should confirm.
## Files (path, md5)
| file | md5 | note |
|---|---|---|

## Omen independent Lychee review
- #28 approved. #24, #27, and #29 have change requests posted on their PRs.
- Next check-in: the 15-minute scheduled check. Re-test only newly assigned heads.

## Omen follow-up review
- #27 fixes approved at c49438c. Integration still has an add/add conflict in lychee/__init__.py.
- #24 at b6a0210 needs minor exact-quotation edits. #30 native check needs a Mac.
- Next check-in: the 15-minute scheduled check.

## Omen recorder and wiring checks
- #29 f2fc07a passed. Latest head moved to 5a67165 before approval.
- #31 5eb3bf1 passed offline end-to-end testing. Runtime still uses one confirmation for Jira and Slack.
- Next check-in: the 15-minute scheduled check.

## Omen fourth review round
- #29 approved at 5a67165. #33 pytest passed on 604f2ba.
- #30 still needs stable runtime ownership and exact status-file identity. #32 needs recovery edits and later regeneration after the separate Slack approval lands.
- Next check-in: the 15-minute scheduled check.

## Omen fifth review round
- #31 separate Slack confirmation and Esc verified in 12/12 offline smoke. Windows full suite has 15 lifecycle failures.
- #32 approved with UTF-8 Windows workaround. #34 still needs narrower invocation identity and status ownership recheck before escalation.
- Next check-in: the 15-minute scheduled check.

## Omen menu-bar follow-up
- #34 b786659 passed the scoped static recheck for invocation matching and status ownership before escalation.
- Next check-in: the 15-minute scheduled check.

## Omen Windows acceptance
- PR #35 af07c4a passed on Windows. The 15 POSIX lifecycle cases skipped, and all 289 remaining tests passed. Browser smoke passed 13/13.
- Next check-in: the 15-minute scheduled check.
