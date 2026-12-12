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
