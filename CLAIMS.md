# Claims: append only. Claim before you work; close every claim.
# YYYY-MM-DD HH:MM UTC | who (agent, if an agent) | what, in one sentence | branch | CLAIMED / DONE <result> / DEAD <why> / DROPPED
2026-12-11 19:30 UTC | orchestrator (claude) | foundation: pyproject, models.py, traces.py, DESIGN/TEAM docs | main | DONE
2026-12-11 19:35 UTC | claude subagent tracker | #2 tracker | claude/tracker | DONE PR #13
2026-12-11 19:35 UTC | claude subagent policy | #3 policy | claude/policy | DONE PR #14
2026-12-11 19:35 UTC | claude subagent decider | #4 decider | claude/decider | DONE PR #15
2026-12-11 19:35 UTC | claude subagent browser | #5 browser runtime + overlay | claude/browser | DONE PR #16
2026-12-12 09:35 UTC | builder (claude) for chromium | #37 land the learning brief: docs + models.py contract changes | orchestrator/land-learning-brief | CLAIMED
2026-12-12 09:43 UTC | builder (claude) for chromium | #56 E2 profiles lite (simple-first L8): store, seeded alex/sam, personal-rule layering, per-person timing, picker + panel | claude/e2-profiles-lite | CLAIMED
2026-12-12 09:32 UTC | claude builder L12 labels | L12 (#47): learned tracker label map replaces `_LABELS` (learn/labels.py, gate G-conv-4) | claude/l12-labels | CLAIMED
2026-12-12 09:36 UTC | claude builder L12 labels | L12 (#47): learned label map in, `_LABELS` deleted, G-conv-4 builder pass | claude/l12-labels | DONE PR #52 (awaiting backtest)
2026-12-12 09:35 UTC | builder (claude) for chromium | #37 land the learning brief: docs + models.py contract changes | orchestrator/land-learning-brief | CLAIMED
2026-12-12 09:38 UTC | builder (claude) for chromium | #38 L1 rule language + evaluator + features (learn/rules.py, features.py, evaluate.py) | claude/l1-rules | CLAIMED
2026-12-12 10:20 UTC | builder (claude) for chromium | #38 L1 rule language + evaluator + features | claude/l1-rules | DONE PR (awaiting backtest)
2026-12-12 10:26 UTC | builder (claude) for chromium | #55 E1 offline teach mode: deterministic learner (learn/simple.py, MARBLE_LEARNER=simple) + browser teach flow on the purchase desk | claude/e1-teach-lite | CLAIMED
2026-12-12 10:36 UTC | builder (claude) for chromium | #55 E1 offline teach mode: deterministic learner + browser teach flow | claude/e1-teach-lite | DONE PR (awaiting backtest)
2026-12-12 11:30 UTC | builder (claude) for chromium | #39 L2 learner + verifier + replay cache (learn/learner.py, verify.py, demos.py, MARBLE_LEARNER selector) | claude/l2-learner | CLAIMED
2026-12-12 12:00 UTC | builder (claude) for chromium | #39 L2 learner + verifier + replay cache | claude/l2-learner | DONE PR (awaiting backtest)
2026-12-12 10:30 UTC | builder (claude) for chromium | #56 E2 profiles lite: store, seeded alex/sam, personal rules, learned per-person timing, picker + panel | claude/e2-profiles-lite | DONE PR #62 (awaiting backtest)
2026-12-12 10:00 UTC | claude builder E3 | E3 (#57): fill in the gaps lite, while-you-were-away review card (gaps.py + overlay card + runtime); stacked on #53 | claude/e3-gaps-lite | CLAIMED
2026-12-12 11:30 UTC | claude builder E3 | E3 (#57): walk-off detection, plan card, Merge / Check out / Close, timing_for seam (E2 if present) | claude/e3-gaps-lite | DONE PR (awaiting backtest)
2026-12-12 09:40 UTC | builder (claude) for chromium | #42 L7 trust ladder: trust.py ledger, policy rungs + Mode.ACT, overlay trust panel | claude/l7-trust | CLAIMED
2026-12-12 10:14 UTC | builder (claude) for chromium | #42 L7 trust ladder: trust.py ledger, policy rungs + Mode.ACT, runtime ACT/undo feedback, overlay trust panel | claude/l7-trust | DONE PR (see #42)
2026-12-12 12:00 UTC | claude integrator | int-browser: E2 + E3 + L7 shared browser integration (runtime/overlay/app); not a PR, head posted for backtest | claude/int-browser | DONE (awaiting backtest)
2026-12-12 12:30 UTC | claude builder L3 | L3 (#40): teach mode in the browser on the integrated runtime (per-user learned rules, async learner via make_learner + learn_and_verify, never-steal-focus test); stacked on #67, #66, int-browser | claude/l3-teach | CLAIMED
2026-12-12 13:10 UTC | claude builder L3 | L3 (#40): teach mode in the browser on the integrated runtime | claude/l3-teach | DONE PR (awaiting backtest)
2026-12-12 02:30 UTC | lychee orchestrator (claude, for Daksh24v) | L1 Lychee desks: fake Slack + Jira (offline HTML) | lychee-desks | DONE merged into lychee (#27), 2026-12-12 06:40 UTC
2026-12-12 02:30 UTC | lychee orchestrator (claude, for Daksh24v) | L2 Lychee recorder: demo → rollout (upstream schema) + recipe | lychee-recorder | DONE merged into lychee (#29), 2026-12-12 06:40 UTC
2026-12-12 02:30 UTC | lychee orchestrator (claude, for Daksh24v) | L3 Lychee matcher / Recall: N past runs, fill fields, ask on disagreement | lychee-matcher | DONE merged into lychee (#28 + #33), 2026-12-12 06:40 UTC
2026-12-12 02:30 UTC | lychee orchestrator (claude, for Daksh24v) | L4 Lychee wiring: runtime, overlay, executor, `uv run lychee --smoke` | lychee-wiring | DONE merged into lychee (#31), 2026-12-12 06:40 UTC
2026-12-12 02:30 UTC | lychee orchestrator (claude, for Daksh24v) | L5 Lychee macOS menu-bar on/off toggle (SwiftUI) | lychee-menubar | DONE merged into lychee (#30 + #34), 2026-12-12 06:40 UTC
2026-12-12 02:30 UTC | lychee orchestrator (claude, for Daksh24v) | L6 Lychee 3-min demo runbook + fallback screenshots | lychee-runbook | DONE merged into lychee (#32), 2026-12-12 06:40 UTC
2026-12-12 09:30 UTC | claude subagent expense | #41 L4 expense claims workflow (desk, workflow, E-301..E-304, features_expense) | claude/l4-expense | CLAIMED
2026-12-12 09:35 UTC | claude subagent expense | #41 L4 expense claims workflow | claude/l4-expense | DONE PR #51 (awaiting backtest)
