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

## Integration review
- PR #17 passed independent checks. PR #20 passed normal checks but enables undo with a missing snapshot.
- Next check-in: re-run the independent browser and replay checks on the #20 fix.
