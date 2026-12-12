# Ledger: every idea and its result. Check before starting anything.
| id | date | hypothesis | ceiling / cost | test (pre-registered, link) | numbers (with SE/interval) | status (live / dead / shipped) | link |
|---|---|---|---|---|---|---|---|
| L5-fixtures | 2026-12-12 09:38 UTC | Frozen expense inputs and matched rhythm streams are replayable | 6 cases and 2 traces; no API | Before scoring: suite green on base and head, all new rollouts pass upstream validator, fixture ID sets match, Alex gaps 550-650 ms, Sam gaps 2800-3200 ms, no lane gate claims a pass without a check | pending | live | #48 |
| L5-fixtures result | 2026-12-12 09:42 UTC | Builder self-check (fact) | 0 API calls | L5-fixtures pre-registration at 16b0459 | pytest control 207/207, head 209/209; upstream validator control 2 workflows/6 rollouts, staged treatment 2 workflows/8 rollouts; paired gaps Alex 590/610 ms and Sam 2910/3090 ms; CLI 14/14 unavailable as expected | live; independent backtest pending | #48 |
