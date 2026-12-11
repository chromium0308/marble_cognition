# Experiments: what counts as a real gain

## Before the test
- **Pre-register:** write down the change, its settings, the metric and the pass rule *before* any read. Commit it with
  a timestamp. If you tune after looking, say so ("partly post hoc") and discount the result.
- **Know the ceiling:** rows or cases affected × value per case. If the best case can't matter, don't build it.
- **Check the ledger:** has anyone tested this, or something close to it, already?

## The gate
- **Paired control:** the same pipeline, data and seed, with only the change switched off. Compare against that, never
  against an old number.
- **Select / confirm:** choose any settings on one half of the data, then confirm on the other half. Expect the
  direction to hold on most halves (e.g. a bootstrap P ≥ 0.85).
- **Measure the noise cost:** shuffle the new input within groups and re-score. Adding a useless input still costs
  something. Require **net gain ≥ 2× the measured noise cost**.
- **Slices:** a gain that lives in one segment needs that segment in the scored set in similar proportion.
- **Substitutes:** a new piece highly correlated (> 0.8) with an existing one must be gated *given* that piece.
- **Real data over simulators:** a change that has only won in your own simulator stays off until it wins on real labels or results.

## Size the gate to the change
| Change | Gate |
|---|---|
| Narrow fix to a known failure | Short replay on affected cases + a 10-min second read |
| New feature, model or rule | Full gate above + an independent re-run |
| Late change near a deadline | Only with its independent check done; otherwise it waits |

## After the test
- Log it in the ledger: hypothesis, pre-registered test, numbers (with SEs or intervals), status
  (live / dead / shipped), link.
- **Negative results are results.** Log them; they stop the next person repeating the test.
- **Saturation rule:** after ~15 consecutive failures, stop. Audit the pipeline for bugs or train/test mismatches, or
  find a new information source.
