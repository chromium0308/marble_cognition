# State: marble_cognition
updated: 2026-12-12 09:34 UTC   by: chromium (orchestrator, claude) via builder on #37

## Done
- Foundation on main: `models.py` contracts, `traces.py`, DESIGN/TEAM/CODEX_BRIEF docs, issues #1–#12.
- Wave 1 merged: #13 tracker, #14 policy, #15 decider, #16 browser, follow-ups #20; CI #17. 207 tests pass, smoke 2/2.
- Learning brief adopted ([`docs/LEARN_THE_RULE.md`](docs/LEARN_THE_RULE.md)); lane issues #38–#50 opened.
## Running (what, where, started, expected end)
- #37 landing the brief (docs + contract changes), branch `orchestrator/land-learning-brief`, 2026-12-12 ~10:30 Berlin, PR open.
## Next
Lanes (one branch + PR each, `Closes #n`, 9b loop; ranked in `QUEUE.md`):
- **Wave A, 11:00–15:00 Berlin:** L1 rules/evaluator #38, L11 classifier #46, L12 label map #47, L4 expense desk #41, L7 trust ladder #42.
- **Wave B, 15:00–18:00:** L2 learner + verifier #39, L10 conversions (oracle gates) #45, L8 profiles #43, L3 teach mode #40.
- **Wave C, 18:00–20:00:** L9 fill in the gaps #44, L5 backtest of all gates #48 (Codex), bug fixes. **Feature freeze 20:00.**
- **20:00–22:00:** L6 demo script #49, seeded Alex/Sam profiles, record the qualifying video (several takes, real build).
- **22:00–23:00:** edit the video, write the submission text, submit (deadline 23:59 Berlin = 22:59 UTC).
- After qualifying: finals prep (live teaching run-through, replay cache, fallback video). S1 support triage #50 only for idle builders.
## Open questions / decisions waiting
- Which model ids the $75 API credit can call (chromium0308 checking; result goes in `PREFLIGHT.md`).
- #12 judging criteria (owner).
- Over budget + vendor inactive: decider picks Vendor review at 0.55 confidence, so the policy asks. Holdout should confirm.
## Files (path, md5)
| file | md5 | note |
|---|---|---|

| src/marble_cognition/sample_replay.py | a63f73e98e4540c3f6de2b825ad65a49 | Sample replay scorer |

## Sample replay update
- Fact: PR #22 adds the six-trace scorer. Default and no-pause control both matched all six branches and the four measured purchase parameters with zero typing interruptions. The two invoice parameter values are unmeasured because the traces omit them.
- Next check-in: independent review of #22, then replay on the integration head and extend with the separate #7 holdout.
| `docs/LEARN_THE_RULE.md` | 57d108c63556577fe7972efa2b2e47bd | #37 (md5 of the committed LF text) |
| `src/marble_cognition/models.py` | b18129286c853af71315cf8695060009 | #37 (md5 of the committed LF text) |
| `src/marble_cognition/policy.py` | 1ea9e82c639fe106c640ff757f9792f0 | #37 (md5 of the committed LF text) |
| `src/marble_cognition/decider.py` | 99cd0e44c9872edfa01b74cad19a7d95 | #37 (md5 of the committed LF text) |
| `gates.tsv` | cf1d1b0585fe7c330d920fc3c30d2bcb | #37 (md5 of the committed LF text) |
| `tests/test_contracts.py` | 5883a5c64c0696d7475a310285b0c720 | #37 (md5 of the committed LF text) |
| .\docs\DEMO_V2.md | 27fe3c6e686fd5b26eb7c97fe612ecf2 | E4 #58 |
| .\scripts\demo_v2.py | a07e0b8f01ec76bd8f7d7b3e629de609 | E4 #58 |

## E4 demo runner
- Fact: The current-build runner verifies two accepted actions and a bank-details question that leaves the invoice open. It prints nine skips for the learning arc and creates five captures.
- Next check-in: independent E4 backtest, then rehearse the recording against the integrated feature lanes.
- E4 branch: codex/e4-demo, based on main at 38b0e8d.
