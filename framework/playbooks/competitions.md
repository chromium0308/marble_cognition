# Leaderboard competitions (days to months)

For Kaggle-style contests and optimisation challenges: a hidden test set or official verifier, limited submissions,
a final ranking that may differ from the public board.

## Day 1: measurement before models
1. **Read before you build.** Collect papers on the problem, winning write-ups from similar past competitions, and
   the competition's public notebooks and discussions. Keep them in `docs/LITREVIEW.md`, one entry per source: the
   claim, its evidence, how far it transfers to your task, and the idea it suggests.
2. **Gap analysis:** where does the leader's advantage come from (which segment, which mechanism)? That decides what
   to read and build first.
3. **Build a local validation that mimics the scored set:** the same population, time gap and selection rule. List
   every remaining difference.
4. **Keep two independent validations** (e.g. an earlier and a later cut). If they disagree, trust neither until you
   know why.
5. **Log every official result next to its prediction**, in one table: file, md5, what changed, local delta,
   official delta.

## The transfer model
Official gain ≈ f × local gain − noise cost. Measure **f per kind of change** from your first few submissions, not on
the last day. In one contest, validation-backed features transferred at f ≈ 0.9, re-ranking tweaks at ≈ 0.35, and
gains seen only on a later cut at ≈ 0. Building this late was our most expensive mistake that season. [F1]

## Gating: what counts as a real gain
See [`standards/experiments.md`](../standards/experiments.md). In short:
- pre-register;
- use a paired control;
- select on one half, confirm on the other;
- require net gain ≥ 2× the measured noise cost;
- check slices and substitutes.

## Submissions are scarce: spend them like money
- Price each candidate by its expected official gain **and** downside (for example on the private split). Never trade
  expected private score for public score.
- Know which file counts: best, last, or chosen.
- **Combine** independent validated pieces into one submission rather than many small ones.
- Choose submissions that teach you something, e.g. a clean test of whether a new kind of change transfers.
- If scoring is exact (an official verifier, no hidden split), a verified local gain *is* the gain: submit it the same
  hour and use your daily allowance.

## Public work
- Public, licensed work that the rules allow is fair game. Credit it in the ledger and any write-up.
- **Re-merge public outputs regularly.** In one exact-scored contest, every gain in the first week came from merging
  newly published public results, and after one 12-hour gap without a refresh we fell from around rank 100 to ~640. [F3]
- Forking public work caps you at the public frontier. To get ahead of it you need your own method. Check honestly
  whether you have one. [F3]

## Research process
- **Kill fast.** Every idea gets a 10–30 minute kill test before a full build.
- **Saturation:** after ~15 straight failures, stop tweaking. Audit the pipeline for bugs, or find new information.
- **Diagnose before generating ideas:** look at where you lose (by segment), and target that.
- **Know the ceiling first:** rows affected × value per row. If an idea's best case is smaller than the gap you're
  trying to close, don't build it. [F24]
- **Start the long bet first.** On shared free accelerators, queue time is the real budget. [F24]

## Verification before every submission
See [`standards/verification.md`](../standards/verification.md): md5, a byte-identical rebuild, an independent
precheck, a semantic alignment check, and a manifest per file.

## Honest odds
Report the odds of reaching the goal in every status update. If the gap to the prize zone hasn't moved in two weeks
and your work is worth ±0.1% of it, say so, and stop or change approach. [F3]
