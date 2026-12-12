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

## Sample replay update
- Fact: PR #22 adds the six-trace scorer. Default and no-pause control both matched all six branches and parameters with zero typing interruptions.
- Next check-in: independent review of #22, then replay on the integration head and extend with the separate #7 holdout.
| src/marble_cognition/evals.py | 923e873904ca3c40a98b34f411163eac | Sample replay scorer |

## Holdout update
- Fact: The fixed 32-case holdout scored 30/32 for visible decisions, 24/32 for raw rules, and 13/32 for always ask.
- Labeling decision: simultaneous budget and preferred-vendor conflicts require a question because the workflow gives no precedence.
- Next check-in: independent review of the holdout branch, followed by the next integration replay.
| .\src\marble_cognition\evals.py | c0fac5002b050f4ebd4ef2c164c8c3cf | Holdout scoring |
| .\evals\holdout\invoice.json | 0e13c85e28b6f726a950e3a8b31b112a | Holdout scoring |
| .\evals\holdout\purchase.json | 47cb8d9f6b9017d6b191616def14d920 | Holdout scoring |

