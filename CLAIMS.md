# Claims: append only. Claim before you work; close every claim.
# YYYY-MM-DD HH:MM UTC | who (agent, if an agent) | what, in one sentence | branch | CLAIMED / DONE <result> / DEAD <why> / DROPPED
2026-12-11 19:30 UTC | orchestrator (claude) | foundation: pyproject, models.py, traces.py, DESIGN/TEAM docs | main | DONE
2026-12-11 19:35 UTC | claude subagent tracker | #2 tracker | claude/tracker | DONE PR #13
2026-12-11 19:35 UTC | claude subagent policy | #3 policy | claude/policy | DONE PR #14
2026-12-11 19:35 UTC | claude subagent decider | #4 decider | claude/decider | DONE PR #15
2026-12-11 19:35 UTC | claude subagent browser | #5 browser runtime + overlay | claude/browser | DONE PR #16
2026-12-12 09:32 UTC | claude builder L12 labels | L12 (#47): learned tracker label map replaces `_LABELS` (learn/labels.py, gate G-conv-4) | claude/l12-labels | CLAIMED
2026-12-12 09:36 UTC | claude builder L12 labels | L12 (#47): learned label map in, `_LABELS` deleted, G-conv-4 builder pass | claude/l12-labels | DONE PR #52 (awaiting backtest)
2026-12-12 10:19 UTC | Omen | Independent new-head backtests #53 #51 #62 #63 #64 #65; no build edits | omen/learning-backtest | CLAIMED
2026-12-12 10:22 UTC | Omen | Initial independent backtests of #53 #51 #62 #63 #64 #65 | omen/learning-backtest | DONE exact-head reports posted; integrated run pending
2026-12-12 10:36 UTC | Omen | Backtest #54 af925b5 (7649908655), #65 f4b8f0c (7649966393), #66 b8f15f6 (7650000856), integrated browser 38c59cc (7650012669) | omen/learning-backtest | CLAIMED
2026-12-12 10:39 UTC | Omen | Independent E1 backtest #67 8a55ccf (7650057744) | omen/learning-backtest | CLAIMED
2026-12-12 10:40 UTC | Omen | Round two #54 #65 #66 and int-browser 38c59cc | omen/learning-backtest | DONE exact reports and headed rehearsal
2026-12-12 10:42 UTC | Omen | E1 #67 8a55ccf (7650057744) independent backtest | omen/learning-backtest | DONE 399 tests, 3/3 smoke; integration pending
2026-12-12 10:50 UTC | Omen | Independent rollout backtests #63 7063446, #66 e105739, #68 314c567, #69 455e6d6 (7650147078), #70 4910821 (7650201345) | omen/learning-backtest | CLAIMED
2026-12-12 10:55 UTC | Omen | Round 3 #63 7063446 #66 e105739 #68 314c567 #69 455e6d6 #70 4910821 | omen/learning-backtest | DONE exact reports; integration and conversion blockers remain
2026-12-12 11:05 UTC | Omen | Independent #54 6355373 (7650356804), #70 d40007e (7650380630), #71 1bd19df (7650335545), #72 a18360c (7650349471), int-profiles db6bd00 (7650299837) | omen/learning-backtest | CLAIMED
