# Queue: open work, ranked by expected gain ÷ cost
| id | owner | status (OPEN / RUNNING / DONE / DEAD) | spec | gate | result |
|---|---|---|---|---|---|
| L1 | lychee orchestrator (Daksh's Claude) | RUNNING | Lychee desks: fake Slack + Jira (offline HTML); contract `docs/lychee/CONTRACT.md` | draft PR into `lychee` + independent review | branch `lychee/desks` |
| L2 | lychee orchestrator (Daksh's Claude) | RUNNING | Lychee recorder: demo → rollout (upstream schema) + recipe; contract `docs/lychee/CONTRACT.md` | draft PR into `lychee` + independent review | branch `lychee/recorder` |
| L3 | lychee orchestrator (Daksh's Claude) | RUNNING | Lychee matcher / Recall: N past runs, fill fields, ask on disagreement; contract `docs/lychee/CONTRACT.md` | draft PR into `lychee` + independent review | branch `lychee/matcher` |
| L4 | lychee orchestrator (Daksh's Claude) | QUEUED (after L1–L3) | Lychee wiring: runtime, overlay, executor, `uv run lychee --smoke`; contract `docs/lychee/CONTRACT.md` | draft PR into `lychee` + independent review | branch `lychee/wiring` |
| L5 | lychee orchestrator (Daksh's Claude) | RUNNING | Lychee macOS menu-bar on/off toggle (SwiftUI); contract `docs/lychee/CONTRACT.md` | draft PR into `lychee` + independent review | branch `lychee/menubar` |
| L6 | lychee orchestrator (Daksh's Claude) | QUEUED (after L1–L3) | Lychee 3-min demo runbook + fallback screenshots; contract `docs/lychee/CONTRACT.md` | draft PR into `lychee` + independent review | branch `lychee/runbook` |
