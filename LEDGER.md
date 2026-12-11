# Ledger: every idea and its result. Check before starting anything.
| id | date | hypothesis | ceiling / cost | test (pre-registered, link) | numbers (with SE/interval) | status (live / dead / shipped) | link |
|---|---|---|---|---|---|---|---|
| replay-6 | 2026-12-12 | Rules select all six sample branches with zero typing interruptions | Six traces at 250 ms cadence | Compare default with pause threshold disabled on same traces. Pass: six correct branches and no typing interruptions with default. | pending | live | #6 |
| replay-6-result | 2026-12-12 | Rules select all six sample branches with zero typing interruptions | Six traces at 250 ms cadence | replay-6 | Fact: both arms 6/6 branch and parameters, 0 typing interruptions, 0 obvious-step nudges, 0/6 asks. Mean first offer 1100 ms default vs 0 ms control. Fixed fixtures. | live | #22 |
| holdout-7 | 2026-12-12 | Rules generalize to unseen cases | 32 synthetic cases | Freeze labels before runs. Compare with always ask on same cases. Match kind and all expected parameters. Report misses separately; six-sample gate stays independent. | pending | live | #7 |
