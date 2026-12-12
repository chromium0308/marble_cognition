# State: marble_cognition
updated: 2026-12-11 21:15 UTC   by: orchestrator (claude)

## Done
- Foundation on main: `models.py` contracts, `traces.py`, DESIGN/TEAM/CODEX_BRIEF docs, issues #1–#12.
- Wave 1 built and verified on the combined tree (116 tests pass, smoke 2/2). PRs: #13 tracker, #14 policy, #15 decider, #16 browser.
- Black and blue overlay palette on `codex/overlay-black-blue`. Builder verification: 32 browser tests on base and head, minimum 5.52:1 overlay text contrast.
## Running (what, where, started, expected end)
- Waiting for Codex review of #13–#16 (#8).
## Next
- Independent review for the overlay palette branch.
- Merge #13 → #14 → #15 → #16 once reviewed. Then wave 2: #9 desktop (Cua), #10 CI. Codex: #7 holdout, #6 backtest.
- Wave 1 follow-ups (from the builders' reports): 5 s undo hint (DESIGN), decider runs synchronously (an LLM would stall the loop), document `t_ms` semantics and the purchase `reset(case_id)` in models.py, `Proposal.params` dict makes it unhashable.
## Open questions / decisions waiting
- #12 event rules and judging criteria (owner).
- Over budget + vendor inactive: decider picks Vendor review at 0.55 confidence, so the policy asks. Holdout should confirm.
## Files (path, md5)
| file | md5 | note |
|---|---|---|
| `CLAIMS.md` | `3e11c4684c374823076677b6cee9e889` | Overlay palette, Git blob |
| `LEDGER.md` | `5cd3f047730392c2e403edc70ff0c29c` | Overlay palette, Git blob |
| `src/marble_cognition/browser/overlay.js` | `43bfccf6beddec775240eba5358e0728` | Overlay palette, Git blob |
