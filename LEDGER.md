# Ledger: every idea and its result. Check before starting anything.
| id | date | hypothesis | ceiling / cost | test (pre-registered, link) | numbers (with SE/interval) | status (live / dead / shipped) | link |
|---|---|---|---|---|---|---|---|
| B-1 | 2026-12-12 | Adopt `docs/LEARN_THE_RULE.md`: learn the rule from demos, per-rule trust ladder, per-person profiles | ~13 h of lanes L1–L12 + S1 / owner-approved | gates.tsv G-learn-1..6, G-trust-1..6, G-conv-1..5, G-user-1..7 (pre-registered 2026-12-12) | none yet | live | #37 |
| L12 / G-conv-4 | 2026-12-12 | The tracker label table can be learned from rollout `target` + `node_id` (brief 5.1c, #47) | no API spend; offline | G-conv-4: learned map vs old `_LABELS` on every tracker test (`tests/test_labels_oracle.py`, oracle `tests/oracle/old_tracker.py`) | learned tables equal the hand-written ones on both desks; 38/38 tracker test runs and 6000 seeded random sequences give identical states; suite 231/231; smoke 2/2. One difference: "Reset practice desk" now also resets the purchase desk, which has no such button. md5 (git blobs): labels.py 88c7ef09, tracker.py 7bc2e16c, test_labels_oracle.py ec65fa49. Builder numbers, not yet backtested | live | #47 |

## API spend (OpenAI, $75 credit; stop and ask chromium0308 past $50 total)
| date (UTC) | who | what | model | cost ($) | running total ($) |
|---|---|---|---|---|---|
