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

## Demo handoff update
- Fact: Claude's pitch outline and demo runbook are on codex/demo-handoff, based on PR #20.
- Fact: INV-204 and P-104 passed normal and offline-dependency smoke runs. All 11 runbook images exist.
- Next check-in: when PR #20 lands, update the demo branch and repeat smoke. The two presenter rehearsals are pending.

| Demo file | MD5 |
|---|---|
| .\docs\DEMO.md | 38b0f858cbefdf87603de3f4fe55c32f |
| .\docs\PITCH.md | 789c249641b5d762109b9f4abb8c25fd |
| .\docs\demo-pack.json | 48c63a35ea4573a00b2c5f73f2ae6bb4 |
| .\docs\img\1-quiet-typing.png | ec624834476cb481f3c744ac6e22aca5 |
| .\docs\img\1c-waiting-for-pause.png | 3996bba3426a07ee48c1776952b16ebb |
| .\docs\img\2-offer-why.png | 4b36d3ad397906ac03260633559fe8d7 |
| .\docs\img\2b-verified.png | d892193f0e9433cb048f053717062b78 |
| .\docs\img\2e-undone.png | 11d2c212ff05dd7554b26aa98141bead |
| .\docs\img\3-p104-why.png | aa78bd78e577389e018ab5224748d2c2 |
| .\docs\img\3b-p104-receipt.png | 4cb1183c4a75e4a72eb599ce8250e14c |
| .\docs\img\4-dispute-ask.png | b8da579c75f1470610dcf64a8c679f01 |
| .\docs\img\4b-answer-offer.png | 1dedca5e71c062ea54ff99034c740f69 |
| .\docs\img\4c-answer-verified.png | 84af8215c73737d6893ea0da4e1919b6 |
| .\docs\img\4d-next-case-own-decision.png | 4f364efe751bc3253318c847f3bd3c3f |
