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

## Learning build handoff and independent backtest
- Fact: Daksh owns the remaining implementation queue in issue #1 comment 7649831179. Main control is 38b0e8d.
- Fact: #53 be39d7a, #51 b7d34c0, #62 42b7032, #63 137dd32, #64 a287888 and #65 43f535d passed their individual Windows suites and the paired browser/sample checks. Exact-head reports are on the PRs.
- Blockers: #51 and the #53/#63 line conflict in CLAIMS.md. Pairwise #62/#64/#65 conflicts overlap browser runtime and overlay, so a combined acceptance run is pending. #65 cannot show live Do on the current desks. Feature lanes E1/L2/L3/L10 and recording integration remain open.
- Next check-in: the 15-minute learning build schedule. Feature freeze 20:00 Europe/Berlin per the owner brief.
