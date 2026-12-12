# Claims: append only. Claim before you work; close every claim.
# YYYY-MM-DD HH:MM UTC | who (agent, if an agent) | what, in one sentence | branch | CLAIMED / DONE <result> / DEAD <why> / DROPPED
2026-12-11 19:30 UTC | orchestrator (claude) | foundation: pyproject, models.py, traces.py, DESIGN/TEAM docs | main | DONE
2026-12-11 19:35 UTC | claude subagent tracker | #2 tracker | claude/tracker | DONE PR #13
2026-12-11 19:35 UTC | claude subagent policy | #3 policy | claude/policy | DONE PR #14
2026-12-11 19:35 UTC | claude subagent decider | #4 decider | claude/decider | DONE PR #15
2026-12-11 19:35 UTC | claude subagent browser | #5 browser runtime + overlay | claude/browser | DONE PR #16
2026-12-12 09:30 UTC | claude subagent l11 | #46 L11 learned reply classifier (data script, trainer, learn/text.py, guardrail tripwire) | claude/l11-classifier | CLAIMED
2026-12-12 09:32 UTC | claude builder L12 labels | L12 (#47): learned tracker label map replaces `_LABELS` (learn/labels.py, gate G-conv-4) | claude/l12-labels | CLAIMED
2026-12-12 09:36 UTC | claude builder L12 labels | L12 (#47): learned label map in, `_LABELS` deleted, G-conv-4 builder pass | claude/l12-labels | DONE PR #52 (awaiting backtest)
2026-12-12 09:35 UTC | builder (claude) for chromium | #37 land the learning brief: docs + models.py contract changes | orchestrator/land-learning-brief | CLAIMED
2026-12-12 UTC | claude builder L11 sync | #46 L11: merged main (#52) and #53 contracts; G-conv-2 still pending data (no key) | claude/l11-classifier | SYNCED PR #54 (awaiting backtest)
2026-12-12 UTC | claude builder L11 offline | #46 L11: template data + hand-written eval sets + committed model (no API) | claude/l11-classifier | PUSHED PR #54 (round 3, awaiting backtest)
2026-12-12 02:30 UTC | lychee orchestrator (claude, for Daksh24v) | L1 Lychee desks: fake Slack + Jira (offline HTML) | lychee-desks | DONE merged into lychee (#27), 2026-12-12 06:40 UTC
2026-12-12 02:30 UTC | lychee orchestrator (claude, for Daksh24v) | L2 Lychee recorder: demo → rollout (upstream schema) + recipe | lychee-recorder | DONE merged into lychee (#29), 2026-12-12 06:40 UTC
2026-12-12 02:30 UTC | lychee orchestrator (claude, for Daksh24v) | L3 Lychee matcher / Recall: N past runs, fill fields, ask on disagreement | lychee-matcher | DONE merged into lychee (#28 + #33), 2026-12-12 06:40 UTC
2026-12-12 02:30 UTC | lychee orchestrator (claude, for Daksh24v) | L4 Lychee wiring: runtime, overlay, executor, `uv run lychee --smoke` | lychee-wiring | DONE merged into lychee (#31), 2026-12-12 06:40 UTC
2026-12-12 02:30 UTC | lychee orchestrator (claude, for Daksh24v) | L5 Lychee macOS menu-bar on/off toggle (SwiftUI) | lychee-menubar | DONE merged into lychee (#30 + #34), 2026-12-12 06:40 UTC
2026-12-12 02:30 UTC | lychee orchestrator (claude, for Daksh24v) | L6 Lychee 3-min demo runbook + fallback screenshots | lychee-runbook | DONE merged into lychee (#32), 2026-12-12 06:40 UTC
2026-12-12 09:30 UTC | claude subagent expense | #41 L4 expense claims workflow (desk, workflow, E-301..E-304, features_expense) | claude/l4-expense | CLAIMED
2026-12-12 09:35 UTC | claude subagent expense | #41 L4 expense claims workflow | claude/l4-expense | DONE PR #51 (awaiting backtest)
2026-12-12 15:00 UTC | claude integrator | recording candidate: L3 + int-profiles + L9 round 2 + L6 + E4 (no L10, no L11, per Omen 11:09 UTC); 646 tests pass (chunked), smoke 4/4; do not merge without Chromium's decision | claude/recording-candidate | DONE (awaiting backtest)
2026-12-12 13:23 UTC | claude builder SHA-5 | SHA-5: route every OpenAI client through the Leash gateway (llm.py helper, OPENAI_BASE_URL, MARBLE_LLM_MODEL) | claude/sha-5-leash | CLAIMED
2026-12-12 13:30 UTC | claude builder SHA-5 | SHA-5: Leash routing; 699 tests pass | claude/sha-5-leash | DONE (PR open, awaiting review)
