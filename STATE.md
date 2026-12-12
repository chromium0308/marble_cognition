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

## E4 demo runner
- Fact: The current-build runner verifies two accepted actions and a bank-details question that leaves the invoice open. It prints nine skips for the learning arc and creates five captures.
- Next check-in: independent E4 backtest, then rehearse the recording against the integrated feature lanes.
- E4 branch: codex/e4-demo, based on main at 38b0e8d.
| .\docs\DEMO_V2.md | 27fe3c6e686fd5b26eb7c97fe612ecf2 | E4 #58 |
| .\scripts\demo_v2.py | a07e0b8f01ec76bd8f7d7b3e629de609 | E4 #58 |
