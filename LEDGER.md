# Ledger: every idea and its result. Check before starting anything.
| id | date | hypothesis | ceiling / cost | test (pre-registered, link) | numbers (with SE/interval) | status (live / dead / shipped) | link |
|---|---|---|---|---|---|---|---|
| L11 | 2026-12-12 | A TF-IDF + logistic-regression reply classifier trained on ~400 LLM-generated, double-labelled synthetic replies, plus the old keyword tripwire, reaches recall >= 0.95 on bank_details / already_paid / dispute (G-conv-2) | data <= $5 (hard cap in script) | pre-registered: gates.tsv G-conv-2; held-out 20% split, seed 1308, scripts/train_reply_model.py | pending: no OPENAI_API_KEY in this environment, data not generated yet | live | #46 |
