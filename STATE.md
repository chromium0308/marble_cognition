# State: marble_cognition
updated: 2026-12-11 21:15 UTC   by: orchestrator (claude)

## Done
- Foundation on main: `models.py` contracts, `traces.py`, DESIGN/TEAM/CODEX_BRIEF docs, issues #1–#12.
- Wave 1 built and verified on the combined tree (116 tests pass, smoke 2/2). PRs: #13 tracker, #14 policy, #15 decider, #16 browser.
- L5 #48 first delivery on `codex/l5-holdout`. Local self-check (fact): 209 tests passed initially and 233 passed after syncing main at `38b0e8d`. Upstream schema validation passed for all eight new rollouts.
## Running (what, where, started, expected end)
- Waiting for Codex review of #13–#16 (#8).
## Next
- L5 next check-in is the independent backtest after PR opening. Wire G-learn-4, G-trust and G-user checks after the corresponding lanes land.
- Merge #13 → #14 → #15 → #16 once reviewed. Then wave 2: #9 desktop (Cua), #10 CI. Codex: #7 holdout, #6 backtest.
- Wave 1 follow-ups (from the builders' reports): 5 s undo hint (DESIGN), decider runs synchronously (an LLM would stall the loop), document `t_ms` semantics and the purchase `reset(case_id)` in models.py, `Proposal.params` dict makes it unhashable.
## Open questions / decisions waiting
- #12 event rules and judging criteria (owner).
- Over budget + vendor inactive: decider picks Vendor review at 0.55 confidence, so the policy asks. Holdout should confirm.
## Files (path, md5)

L5 hashes cover Git blob bytes.

| file | md5 | note |
|---|---|---|
| `CLAIMS.md` | `d36986ef1b728da1a6cc9266c8a83276` | L5 #48 |
| `LEDGER.md` | `83015fdd5eff5bebf753389cb66d3cfd` | L5 #48 |
| `evals/holdout/README.md` | `4b6ae8fff61171268fbe44bdb4fbbe49` | L5 #48 |
| `evals/holdout/expense/expected.json` | `438b98841b4019c41eb82b4175d7f657` | Frozen labels, six cases |
| `evals/holdout/expense/rollouts/E-801.json` | `f5e41ab8f3e1a449c9055476d6661e6f` | L5 #48 |
| `evals/holdout/expense/rollouts/E-802.json` | `f051fbe41684f28482edcaef5f3f2a4f` | L5 #48 |
| `evals/holdout/expense/rollouts/E-803.json` | `c51722561aa6b5e5b6c69f6940a4a3d7` | L5 #48 |
| `evals/holdout/expense/rollouts/E-804.json` | `e79b2b687f6b843bdecf37379b156845` | L5 #48 |
| `evals/holdout/expense/rollouts/E-805.json` | `3837236e14deefa498bfbb2fe568ad84` | L5 #48 |
| `evals/holdout/expense/rollouts/E-806.json` | `98a4d8ecbf286425d4b4b6662b776aeb` | L5 #48 |
| `evals/holdout/users/alex.json` | `f85b186f335adfb2a86b73f7de80731f` | L5 #48 |
| `evals/holdout/users/sam.json` | `aa100af07b043f17e061ad835e9f7752` | L5 #48 |
| `evals/learning_backtest.py` | `72fdce48f06aaff1fed3999ec4aa7124` | L5 #48 |
| `tests/test_evals.py` | `62cb45a5aba12cf9fcdbf7c7e2f6a2d0` | L5 #48 |

### Frozen expense labels

Per-case MD5s cover UTF-8 JSON label objects with sorted keys, compact separators and no trailing newline.

- E-801 `8408905505555391a5bf913ba7fe55f7`
- E-802 `0cf24c3f655edb8d9daa3c9a0d0ac379`
- E-803 `5dfbd7836e4bc4a8ffdb1d8265615639`
- E-804 `3ded385dcd662f87706c78e765b66345`
- E-805 `8408905505555391a5bf913ba7fe55f7`
- E-806 `3ded385dcd662f87706c78e765b66345`
