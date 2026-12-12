# Ledger: every idea and its result. Check before starting anything.
| id | date | hypothesis | ceiling / cost | test (pre-registered, link) | numbers (with SE/interval) | status (live / dead / shipped) | link |
|---|---|---|---|---|---|---|---|
| review-8 | 2026-12-12 | CI and runtime follow-ups preserve browser behavior | Existing tests, schema, smoke and sample replay | Compare isolated heads against previously checked main with the same six-trace scorer. Require zero typing interruptions, 6/6 decisions and 2/2 smoke. | pending | live | #8 |
| review-8-result | 2026-12-12 | CI and runtime follow-ups preserve normal browser behavior | Exact PR heads | review-8 | Fact: #17 175 tests, #20 200 tests, both schema pass, smoke 2/2, replay 6/6 and zero typing interruptions. #20 enables undo after snapshot failure. | live | #8 |
