# Claims: append only. Claim before you work; close every claim.
# YYYY-MM-DD HH:MM UTC | who (agent, if an agent) | what, in one sentence | branch | CLAIMED / DONE <result> / DEAD <why> / DROPPED
2026-12-11 19:30 UTC | orchestrator (claude) | foundation: pyproject, models.py, traces.py, DESIGN/TEAM docs | main | DONE
2026-12-11 19:35 UTC | claude subagent tracker | #2 tracker | claude/tracker | DONE PR #13
2026-12-11 19:35 UTC | claude subagent policy | #3 policy | claude/policy | DONE PR #14
2026-12-11 19:35 UTC | claude subagent decider | #4 decider | claude/decider | DONE PR #15
2026-12-11 19:35 UTC | claude subagent browser | #5 browser runtime + overlay | claude/browser | DONE PR #16
2026-12-12 01:56 UTC | Daksh (claude session) | quote Marble's track deck in RULES.md, map it in PROBLEM.md | docs/marble-deck | DONE (this PR)
2026-12-12 02:30 UTC | lychee orchestrator (claude, for Daksh24v) | L1 Lychee desks: fake Slack + Jira (offline HTML) | lychee-desks | DONE merged into lychee (#27), 2026-12-12 06:40 UTC
2026-12-12 02:30 UTC | lychee orchestrator (claude, for Daksh24v) | L2 Lychee recorder: demo → rollout (upstream schema) + recipe | lychee-recorder | DONE merged into lychee (#29), 2026-12-12 06:40 UTC
2026-12-12 02:30 UTC | lychee orchestrator (claude, for Daksh24v) | L3 Lychee matcher / Recall: N past runs, fill fields, ask on disagreement | lychee-matcher | DONE merged into lychee (#28 + #33), 2026-12-12 06:40 UTC
2026-12-12 02:30 UTC | lychee orchestrator (claude, for Daksh24v) | L4 Lychee wiring: runtime, overlay, executor, `uv run lychee --smoke` | lychee-wiring | DONE merged into lychee (#31), 2026-12-12 06:40 UTC
2026-12-12 02:30 UTC | lychee orchestrator (claude, for Daksh24v) | L5 Lychee macOS menu-bar on/off toggle (SwiftUI) | lychee-menubar | DONE merged into lychee (#30 + #34), 2026-12-12 06:40 UTC
2026-12-12 02:30 UTC | lychee orchestrator (claude, for Daksh24v) | L6 Lychee 3-min demo runbook + fallback screenshots | lychee-runbook | DONE merged into lychee (#32), 2026-12-12 06:40 UTC
2026-12-12 09:32 UTC | claude builder L12 labels | L12 (#47): learned tracker label map replaces `_LABELS` (learn/labels.py, gate G-conv-4) | claude/l12-labels | CLAIMED
2026-12-12 09:36 UTC | claude builder L12 labels | L12 (#47): learned label map in, `_LABELS` deleted, G-conv-4 builder pass | claude/l12-labels | DONE PR #52 (awaiting backtest)
2026-12-12 09:38 UTC | Codex | #48 L5 first PR: expense holdout, G-user-2 traces and gate entry point under evals/ | codex/l5-holdout | CLAIMED
2026-12-12 09:42 UTC | Codex | #48 L5 first PR: 6 frozen cases, 2 rhythm traces, 14 gate slots | codex/l5-holdout | DONE fixture self-check; independent review pending
2026-12-12 09:30 UTC | claude subagent expense | #41 L4 expense claims workflow (desk, workflow, E-301..E-304, features_expense) | claude/l4-expense | CLAIMED
2026-12-12 09:35 UTC | claude subagent expense | #41 L4 expense claims workflow | claude/l4-expense | DONE PR #51 (awaiting backtest)
2026-12-12 15:00 UTC | claude integrator | recording candidate: L3 + int-profiles + L9 round 2 + L6 + E4 (no L10, no L11, per Omen 11:09 UTC); 646 tests pass (chunked), smoke 4/4; do not merge without Chromium's decision | claude/recording-candidate | DONE (awaiting backtest)
2026-12-12 13:54 UTC | claude backend builder | SHA-4/SHA-15 backend end-to-end from main, replay teach, demo_v2 utf-8 | sha4-15-backend | CLAIMED
2026-12-12 13:23 UTC | claude builder SHA-5 | SHA-5: route every OpenAI client through the Leash gateway (llm.py helper, OPENAI_BASE_URL, MARBLE_LLM_MODEL) | claude/sha-5-leash | CLAIMED
2026-12-12 13:30 UTC | claude builder SHA-5 | SHA-5: Leash routing; 699 tests pass | claude/sha-5-leash | DONE (PR open, awaiting review)
2026-12-12 14:22 UTC | Codex | PR #59 sealed review remediation and offline gate wiring | codex/l5-holdout | CLAIMED
2026-12-12 14:06 UTC | claude builder (SHA-16) | SHA-16 Marble Glass desktop window (src/marble_cognition/desktop/, marble-glass, OverlaySink seam) | sha-16-marble-glass | CLAIMED
2026-12-12 14:23 UTC | claude builder (SHA-16) | SHA-16 Marble Glass desktop window | sha-16-marble-glass | DONE PR #76
2026-12-12 14:30 UTC | claude backend builder | SHA-4/SHA-15 backend end-to-end; 699 tests pass | sha4-15-backend | DONE PR #77
2026-12-12 14:39 UTC | Codex | PR #59 sealed review remediation and offline gate wiring | codex/l5-holdout | DONE 701 headless tests passed, sealed re-check pending
2026-12-12 15:50 UTC | claude builder D3 | D3: live LLM learner end to end, zero-cost preparation (scripts/live_learn.py); paid run pending | daksh/d3-live-learner | CLAIMED
2026-12-12 15:31 UTC | Omen | #76 Pause/Quit ordering patch | sha-16-marble-glass | CLAIMED
2026-12-12 15:33 UTC | Omen | #76 Pause/Quit ordering patch | sha-16-marble-glass | DONE pending independent review
2026-12-12 18:02 UTC | claude builder (glass corners) | Marble Glass: clean rounded corners (clip WebView2 children, drop acrylic) | fix/glass-clean-corners | CLAIMED
2026-12-12 18:15 UTC | claude builder (glass corners) | Marble Glass lychee palette + clean rounded corners | fix/glass-clean-corners | DONE
2026-12-12 19:10 UTC | claude builder D4 | D4: personal/llm_assist.py optional LLM helpers via Leash (name, ambiguity, risky) + scripts/assist_live_check.py; live check pending, spend $0 | daksh/d4-llm-assist | CLAIMED
2026-12-12 19:40 UTC | claude builder D4 | D4: llm_assist helpers + 37 offline tests; spend $0, live check pending (coordinator) | daksh/d4-llm-assist | DONE PR open
2026-12-12 18:50 UTC | claude builder C (Marble Personal) | personal/act.py + app.py + `marble` command | t3/marble-personal-app-build | CLAIMED
2026-12-12 18:46 UTC | claude builder A (personal) | Marble Personal A: capture owner's Chrome actions (personal/capture.py, capture.js, EpisodeStore) | marble-personal-a | CLAIMED
2026-12-12 19:23 UTC | Omen (personal_origin_fix) | #82 prevent Personal routines writing outside learned Chrome origin | t3/marble-personal-app-build | CLAIMED
2026-12-12 19:27 UTC | Omen (personal_origin_fix) | #82 prevent Personal routines writing outside learned Chrome origin | t3/marble-personal-app-build | DONE pending independent review
2026-12-12 19:04 UTC | claude builder (Marble Personal B) | Marble Personal B: personal/routines.py (offline deterministic learner: learn/suggest/ambiguous/is_risky) | daksh/marble-personal-b | CLAIMED
2026-12-12 19:18 UTC | claude builder (Marble Personal B) | Marble Personal B: personal/routines.py; 46 own tests, C+A+B 125 passed (scratch merge), full suite 856 passed 4 skipped | daksh/marble-personal-b | DONE (PR open, awaiting backtest)
2026-12-12 19:21 UTC | Omen subagent | #83 live secret barrier and submit/send risk review fix | daksh/marble-personal-b | CLAIMED
2026-12-12 19:22 UTC | Omen subagent | #83 live secret barrier and submit/send risk review fix | daksh/marble-personal-b | DONE pending independent review
2026-12-12 19:38 UTC | Omen Slack builder | Personal app runtime reversible-only Do (#82); act.py, brain.py, new test_personal_auto_undo.py | t3/marble-personal-app-build | CLAIMED
2026-12-12 19:42 UTC | Omen Slack builder | Personal app runtime reversible-only Do (#82); act.py, brain.py, test_personal_app.py, test_personal_auto_undo.py | t3/marble-personal-app-build | DONE pending independent review
2026-12-12 19:39 UTC | Omen (gmail_chrome) | SHA-18 Gmail-style opaque fragment context and composer Enter risk | omen/gmail-route-context | CLAIMED
2026-12-12 19:41 UTC | Omen (gmail_chrome) | SHA-18 Gmail-style opaque fragment context and composer Enter risk | omen/gmail-route-context | DONE pending independent review
2026-12-12 20:11 UTC | claude builder (Option+L force) | Marble Personal: Option+L makes Marble act now; personal/brain.py, activity.js, routines.py (min_support), view.py, app.py, docs/PERSONAL.md, tests/test_personal_force.py | daksh/personal-force-key | CLAIMED
2026-12-12 20:24 UTC | claude builder (Option+L force) | Marble Personal: Option+L makes Marble act now; 170 personal tests, full suite 977 passed 4 skipped | daksh/personal-force-key | DONE (PR open, awaiting backtest)
2026-12-12 20:00 UTC | claude builder (Marble Personal Linear) | Marble Personal on Linear: contenteditable capture/fill in capture.js, act.py + fixture/tests | daksh/personal-linear | CLAIMED
2026-12-12 20:25 UTC | claude builder (Marble Personal Linear) | Marble Personal on Linear: contenteditable capture/fill, option/combobox actions, fixture + 9 tests; personal suite 157 passed | daksh/personal-linear | DONE (PR open, awaiting backtest)
2026-12-12 20:35 UTC | claude builder linear-demo | owner-requested demo: Slack DM → Linear issue (leash), seed, rehearsal, runbook | claude/linear-leash-demo | CLAIMED
2026-12-12 20:24 UTC | claude builder (personal rehearsal) | rehearse Marble Personal demo headless from origin/main; fix demo-breaking bugs only | claude/personal-rehearsal-fixes | CLAIMED
2026-12-12 20:48 UTC | claude builder (personal rehearsal) | rehearse Marble Personal demo headless from origin/main; fix demo-breaking bugs only | claude/personal-rehearsal-fixes | DONE PR #89: 4 fixes (brain.py relearn on tab switch + re-check after relearn, app.py no-GUI message, act.py secret-labelled editor refused); 955→960 passed, 4 skipped; awaiting backtest
2026-12-12 20:55 UTC | claude builder linear-demo | owner-requested demo: Slack DM → Linear issue (leash); rehearsal 14/14 + fallback 10/10, 235 personal tests | claude/linear-leash-demo | DONE PR #90 (Daksh decides)
2026-12-12 22:11 UTC | claude builder (LLM ladder) | Lychee LLM token ladder via Leash (opt-in): llm_assist in brain.relearn, token display, handoff extraction, locate repair, Option+L | claude/lychee-llm-ladder | CLAIMED
2026-12-12 21:17 UTC | claude builder (population-prior, for Daksh24v) | Option+L popular-step prior learned from public web trajectories (Mind2Web etc.), Offer-only, behind a setting; post-freeze, for 13 Dec jury demo | claude/population-prior | CLAIMED
2026-12-12 21:41 UTC | claude builder (population-prior, for Daksh24v) | Option+L popular-step prior; shipped prior empty (HF blocked), owner builds locally; suite 1074 passed vs control 1042; post-freeze, owner confirms before merge | claude/population-prior | DONE (PR open, awaiting backtest)
2026-12-12 22:42 UTC | claude builder (LLM ladder) | Lychee LLM token ladder via Leash: (a) names, token+model display, PR card + main, on-by-default + Not connected to Leash, (b) message extraction, (c) locate repair, (d) Option+L after #92 prior | claude/lychee-llm-ladder | DONE PR #95 (needs backtest + owner OK; depends on #90, includes #92)
2026-12-12 23:12 UTC | claude builder (leash-chat-routing) | Lychee LLM calls -> Leash's routed Chat Completions (model auto) + x-leash-* headers in the cost line; docs What Leash adds | claude/leash-chat-routing | CLAIMED
2026-12-12 23:22 UTC | claude builder (leash-chat-routing) | Lychee LLM calls -> Leash's routed Chat Completions (model auto) + x-leash-* headers in the cost line; docs What Leash adds; 1131 passed, 4 skipped, rehearsal 15/15 | claude/leash-chat-routing | DONE PR #97 (awaiting backtest)
