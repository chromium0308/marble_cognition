# State: marble_cognition (product: **Lychee**, code name marble)
updated: 2026-12-12 ~22:55 UTC   by: Claude builder (status docs), for Daksh

Labels: **Fact** = checked in the repo or on GitHub at the time above. **Inference** = a reading of the facts, not checked.
**Coordinator** = stated by the orchestrator in the task brief and not independently checked.

## Roles
- **Daksh** (owner, chromium0308 / Daksh24v) is the main orchestrator. He decides, approves merges and runs anything that
  needs his machine or keys.
- **Claude agents** are the builders and coordinators. They replaced Codex: Codex-era notes below are history.
- Process is unchanged: issue → claim (`CLAIMS.md`) → branch → PR → backtest → merge by the main agent with the owner's OK.
  Every idea and result goes in `LEDGER.md`.

## North star (PR #94, `docs/NORTH_STAR.md`; owner-pinned 12 Dec ~22:25 UTC; wins on any conflict)
- Pipeline: **Notice** (Lychee spots work it can simplify or finish while you're idle) → **Optimise** (Leash picks the
  model per task, `MARBLE_LLM_MODEL=auto`) → **Complete** (a light GPT model, hackathon OpenAI key, through Leash) →
  **Review** (a pull request the user merges).
- It works like git: **main** = everything the user did or approved, an autocompletion = a **pull request**, Merge /
  Close / Revert.
- An **LLM connection through Leash is required**. If it's not connected, Lychee says so visibly. Leash is the only
  route to a model. The key lives only in the git-ignored `.env`.
- Fact: PR #94 is still open, so `docs/NORTH_STAR.md` is not on main yet. Docs on main and on #93 already link to it.

## On main (Fact: `a09bf09` = PR #95; merged ~22:50 UTC by the owner's approval, per Coordinator)
- Marble Personal / Lychee base: capture (#80), learner (#83), `marble` command + Glass window + act with Undo (#82),
  rich-text and combobox fill (#84), Option+L acts now (#85), optional LLM helpers `llm_assist.py` (#81).
- #95, the **LLM token ladder through Leash** (`personal/ladder.py`, wired in `brain.py`):
  - tiers (a) naming/branch questions/risky-only-ON, (b) messy-message extraction for the handoff, (c) locate repair
    (manual runs only), (d) Option+L next step after the population prior;
  - pull-request card with diff and Merge (Tab) / Close (Esc) / Revert (Ctrl+Z), the **main** list
    (`~/.marble/personal/main.json`), a token + model cost line on every card;
  - on by default when Leash is connected (loopback `OPENAI_BASE_URL` + key), a visible "Not connected to Leash" otherwise,
    and the `MARBLE_LLM_OFF=1` kill switch.
- #95 also brought in the Slack → Linear demo (#90; Fact: `docs/DEMO_LINEAR.md` identical on main), the population prior
  (#92; Fact: `personal/population.py` identical on main; the shipped prior JSON is **empty**), and the rehearsal fixes
  (#89; Coordinator).
- Fact: **no real Leash call has ever been made.** All LLM tests use fake clients with `OPENAI_API_KEY` unset.
- Tests (Fact, from the `LEDGER.md` "LLM-ladder result" row): the full suite was last fully green at **1088 passed**,
  4 skipped, one commit before the final #95 head. On the final commit, 139 targeted tests passed and the full suite was
  not re-run.

## Open PRs (Fact: `gh api repos/chromium0308/marble_cognition/pulls?state=open`, ~22:55 UTC)
| PR | Branch | What | Note |
|---|---|---|---|
| #94 | claude/sharp-hawking-4e8f3c | 📌 North star (owner) | Owner's doc; merge next (Inference) |
| #93 | claude/lychee-leash-doc | Docs: Lychee × Leash token ladder | This branch: main merged in, status flipped, STATE + LEDGER updated |
| #92 | claude/population-prior | Popular-step prior for Option+L | Content on main via #95 (Fact). Can be closed as superseded (Inference; owner's call) |
| #91 | claude/personal-secret-words | Treat API tokens and other secret labels as secrets | Not on main |
| #90 | claude/linear-leash-demo | Slack → Linear demo | Content on main via #95 (Fact). Can be closed (Inference) |
| #89 | claude/personal-rehearsal-fixes | Rehearsal fixes | On main via #95 (Coordinator). Can be closed (Inference) |
| #88 | claude/personal-attach-chrome | SHA-18: attach to the Chrome already open | Not on main |
| #87 | claude/submission-draft | Submission draft: Lychee | Needs updating for #95 and the north star (Inference) |
| #86 | daksh/marble-steal | Redaction before LLM calls, private sites, measured impact | Daksh's branch. `docs/LLM_LADDER.md` cites `privacy.redact` "from #86" |
| #70 | claude/l10-convert | L10: purchase + invoice decisions → learned rules | Pre-Lychee lane |
| #54 | claude/l11-classifier | L11: learned reply classifier | Pre-Lychee lane |
| #36 | lychee (draft) | Learn-it-live Slack→Jira demo | Draft, older demo |
| #22 | codex/backtest (draft) | Replay the six Marble sample workflows | Draft, Codex era |

## Next: jury demo, 13 Dec
1. **Live Leash check on Daksh's machine** (first real call ever): set `OPENAI_BASE_URL=http://127.0.0.1:4141/app/marble/v1`,
   `MARBLE_LLM_MODEL=auto`, the key from `.env`, then `uv run --extra llm python scripts/llm_ladder_live_check.py --live`
   (≤3 calls, prints tokens + model). Record the result in `LEDGER.md`. Until then, real token counts and model names are
   unverified.
2. **Build the population prior with real data** on Daksh's machine: `uv run --with ijson python scripts/build_population_prior.py`
   (Mind2Web, CC BY 4.0; huggingface.co is blocked in the sandbox). That run prints the POP-1 gate line → `LEDGER.md`.
3. Re-run the **full suite** on main `a09bf09` (Inference: it was not run on #95's final commit).
4. Rehearse the jury beat (`docs/LLM_LADDER.md` "Jury demo beat"): tidy DM → "0 tokens"; messy DM → "Leash · model: … ·
   N tokens"; show **main**.
5. Merge #94 (north star). Close #89/#90/#92 if the owner agrees. Decide on #91, #88 and #86. Update #87 submission text.
6. Daksh: fill "What Leash adds" (caching, budgets, logs, which models `auto` picks) in `docs/LLM_LADDER.md` and
   `docs/LYCHEE_LEASH.md` §9.

## Open questions / decisions waiting
- Owner: `handoff.MERGE_CREATES` stays False (Merge fills Linear, you press Create)? (Fact: False on main.)
- Owner: close #89/#90/#92 as superseded by #95?
- Daksh: what Leash itself adds beyond `auto` routing (TODO).

## History (Codex era, kept for reference; not current)

### Done (as of 14:39 UTC)
- Foundation on main: `models.py` contracts, `traces.py`, DESIGN/TEAM/CODEX_BRIEF docs, issues #1–#12.
- Wave 1 merged: #13 tracker, #14 policy, #15 decider, #16 browser, follow-ups #20; CI #17. 207 tests pass, smoke 2/2.
- Learning brief adopted ([`docs/LEARN_THE_RULE.md`](docs/LEARN_THE_RULE.md)); lane issues #38–#50 opened.
- L5 #48 first delivery on `codex/l5-holdout`. Local self-check (fact): 209 tests passed initially and 233 passed after syncing main at `38b0e8d`. Upstream schema validation passed for all eight new rollouts.
- Fact: PR #59 includes main through `f83e673`, the sealed manifest, and offline scoring for the 14 original gates.
- Fact: The expense gate handled 33% with zero wrong actions. Its pass threshold is 60%.
- Fact: 701 tests passed headless and three headed variants were deselected.
### Running (what, where, started, expected end)
- #37 landing the brief (docs + contract changes), branch `orchestrator/land-learning-brief`, 2026-12-12 ~10:30 Berlin, PR open.
### Next (old plan)
Lanes (one branch + PR each, `Closes #n`, 9b loop; ranked in `QUEUE.md`):
- **Wave A, 11:00–15:00 Berlin:** L1 rules/evaluator #38, L11 classifier #46, L12 label map #47, L4 expense desk #41, L7 trust ladder #42.
- **Wave B, 15:00–18:00:** L2 learner + verifier #39, L10 conversions (oracle gates) #45, L8 profiles #43, L3 teach mode #40.
- **Wave C, 18:00–20:00:** L9 fill in the gaps #44, L5 backtest of all gates #48 (Codex), bug fixes. **Feature freeze 20:00.**
- **20:00–22:00:** L6 demo script #49, seeded Alex/Sam profiles, record the qualifying video (several takes, real build).
- **22:00–23:00:** edit the video, write the submission text, submit (deadline 23:59 Berlin = 22:59 UTC).
- After qualifying: finals prep (live teaching run-through, replay cache, fallback video). S1 support triage #50 only for idle builders.
- L5 next check-in: independent sealed re-check after PR #59 is updated.
- Wave 1 follow-ups from the builders: undo hint, asynchronous decider, model timing and reset semantics, and proposal hashability.
### Open questions (old)
- Which model ids the $75 API credit can call (chromium0308 checking; result goes in `PREFLIGHT.md`).
- #12 judging criteria (owner).
- Over budget + vendor inactive: decider picks Vendor review at 0.55 confidence, so the policy asks. Holdout should confirm.
## Files (path, md5)

| file | md5 | note |
|---|---|---|
| `docs/LEARN_THE_RULE.md` | 57d108c63556577fe7972efa2b2e47bd | #37 (md5 of the committed LF text) |
| `src/marble_cognition/models.py` | b18129286c853af71315cf8695060009 | #37 (md5 of the committed LF text) |
| `src/marble_cognition/policy.py` | 1ea9e82c639fe106c640ff757f9792f0 | #37 (md5 of the committed LF text) |
| `src/marble_cognition/decider.py` | 99cd0e44c9872edfa01b74cad19a7d95 | #37 (md5 of the committed LF text) |
| `gates.tsv` | cf1d1b0585fe7c330d920fc3c30d2bcb | #37 (md5 of the committed LF text) |
| `tests/test_contracts.py` | 5883a5c64c0696d7475a310285b0c720 | #37 (md5 of the committed LF text) |
| .\docs\DEMO_V2.md | 27fe3c6e686fd5b26eb7c97fe612ecf2 | E4 #58 |
| .\scripts\demo_v2.py | a07e0b8f01ec76bd8f7d7b3e629de609 | E4 #58 |
| `evals/learning_backtest.py` | bd1e83a636447ae01110be2fa0fe0f35 | PR #59 |
| `src/marble_cognition/evals.py` | eab89d186d268ad0a45c4c826b832397 | PR #59 |
| `src/marble_cognition/learning_gates.py` | d201c8758cb394cae3201a7bbe13f992 | PR #59 |
| `src/marble_cognition/learning_gap_gates.py` | 41f94dac4337faed916a4122c02a0b28 | PR #59 |
| `src/marble_cognition/learn/features.py` | 9a3094c8519d36b6abb5db788046ca86 | PR #59 |
| `src/marble_cognition/learn/features_expense.py` | 44ba20d023d3deae7a10a43059223914 | PR #59 |
| `src/marble_cognition/browser/answers.py` | 00efbc26382e8f785f69cfd3693b9a74 | PR #59 |
| `tests/test_evals.py` | 85ac4e4acca36f98b954b823df4ad537 | PR #59 |
| `tests/test_recording_candidate_away.py` | 1d8faf194c9b1b088b40ff743812f98c | PR #59 headless selection |
| `CLAIMS.md` | 361bd89c4ffbaa30de693de5327dab9d | PR #59 |
| `LEDGER.md` | 542f0002a1e6bd2777fddc250cd1f50e | PR #59 |

Sealed fixture manifest SHA-256 (LF-normalized): `79e5a99cb74e6fc05962e30cc1bb31e6aca35693183313437bf8e452793bce92`.

## E4 demo runner
- Fact: The current-build runner verifies two accepted actions and a bank-details question that leaves the invoice open. It prints nine skips for the learning arc and creates five captures.
- Next check-in: independent E4 backtest, then rehearse the recording against the integrated feature lanes.
- E4 branch: codex/e4-demo, based on main at 38b0e8d.
