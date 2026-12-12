# Queue: open work, ranked by expected gain ÷ cost
| id | owner | status (OPEN / RUNNING / DONE / DEAD) | spec | gate | result |
|---|---|---|---|---|---|
| L1 #38 | claude | DONE | LEARN_THE_RULE 5.1–5.3 (wave A) | groundwork for G-learn-1, G-conv-1 | DONE: landed via #73 (squash 4325850) |
| L11 #46 | claude | OPEN | LEARN_THE_RULE 5.1b (wave A) | G-conv-2 | PR #54 open, kept for after qualifying (G-conv-2 fails) |
| L12 #47 | claude | DONE | LEARN_THE_RULE 5.1c (wave A) | G-conv-4 | DONE: #52 merged |
| L4 #41 | claude | DONE | LEARN_THE_RULE 8a (wave A) | groundwork for G-learn-4 | DONE: #51 merged |
| L7 #42 | claude | DONE | LEARN_THE_RULE 5.7 (wave A) | G-trust-1..6 | DONE: landed via #73 (squash 4325850) |
| L2 #39 | claude | DONE | LEARN_THE_RULE 5.4, 5.5, 5.9 (wave B) | G-learn-1, G-learn-3, G-learn-5, G-learn-6 | DONE: landed via #73 (squash 4325850) |
| L10 #45 | claude | OPEN | LEARN_THE_RULE 2b, 5.1b (6), 6 (wave B) | G-conv-1, G-conv-3, G-conv-5, G-learn-2 | PR #70 open, kept for after qualifying |
| L8 #43 | claude | DONE | LEARN_THE_RULE 5.8 §1–5 (wave B) | G-user-1, G-user-2, G-user-5, G-user-6 | DONE: landed via #73 (squash 4325850) |
| L3 #40 | claude | DONE | LEARN_THE_RULE 5.6 (wave B) | browser tests; demo steps 1–5 of §3 | DONE: landed via #73 (squash 4325850) |
| L9 #44 | claude | DONE | LEARN_THE_RULE 5.8 §6 (wave C) | G-user-3, G-user-4, G-user-7 | DONE: landed via #73 (squash 4325850) |
| L5 #48 | codex | OPEN | LEARN_THE_RULE 7, 8a, 9b (wave C) | G-learn-1, G-learn-2, G-learn-3, G-learn-4, G-learn-5, G-learn-6, G-trust-1, G-trust-2, G-trust-3, G-trust-4, G-trust-5, G-trust-6, G-user-1, G-user-2, G-user-3, G-user-4, G-user-5, G-user-6, G-user-7 in the backtest (G-conv-1..5 are checked per lane PR; the 9b backtest runs all 24 section 7 IDs) | |
| L6 #49 | orchestrator | OPEN | LEARN_THE_RULE 12, 5.9 (20:00–22:00) | G-learn-6, G-trust-6 (pitch numbers) | runbook + fallback screenshots landed via #73; recording pending |
| S1 #50 | any idle builder | OPEN | LEARN_THE_RULE 8b (stretch, `stretch/support-triage`) | 8b merge gate | |
| L1 | lychee orchestrator (Daksh's Claude) | DONE (merged into `lychee`, #27) | Lychee desks: fake Slack + Jira (offline HTML); contract `docs/lychee/CONTRACT.md` | draft PR into `lychee` + independent review | branch `lychee-desks` |
| L2 | lychee orchestrator (Daksh's Claude) | DONE (merged into `lychee`, #29) | Lychee recorder: demo → rollout (upstream schema) + recipe; contract `docs/lychee/CONTRACT.md` | draft PR into `lychee` + independent review | branch `lychee-recorder` |
| L3 | lychee orchestrator (Daksh's Claude) | DONE (merged into `lychee`, #28 + #33) | Lychee matcher / Recall: N past runs, fill fields, ask on disagreement; contract `docs/lychee/CONTRACT.md` | draft PR into `lychee` + independent review | branch `lychee-matcher` |
| L4 | lychee orchestrator (Daksh's Claude) | DONE (merged into `lychee`, #31) | Lychee wiring: runtime, overlay, executor, `uv run lychee --smoke`; contract `docs/lychee/CONTRACT.md` | draft PR into `lychee` + independent review | branch `lychee-wiring` |
| L5 | lychee orchestrator (Daksh's Claude) | DONE (merged into `lychee`, #30 + #34) | Lychee macOS menu-bar on/off toggle (SwiftUI); contract `docs/lychee/CONTRACT.md` | draft PR into `lychee` + independent review | branch `lychee-menubar` |
| L6 | lychee orchestrator (Daksh's Claude) | DONE (merged into `lychee`, #32) | Lychee 3-min demo runbook + fallback screenshots; contract `docs/lychee/CONTRACT.md` | draft PR into `lychee` + independent review | branch `lychee-runbook` |
