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
2026-12-12 11:40 UTC | builder (claude) for chromium | #43 L8 personal profiles: learned personal rules from seeded demos, habits, EWMA rhythm, layering pinned>personal>team, verifier, trust seam (stacked on claude/int-browser and #53) | claude/l8-profiles | CLAIMED
2026-12-12 12:40 UTC | builder (claude) for chromium | #43 L8 personal profiles: learned personal rules from seeded demos, habits, EWMA rhythm, layering pinned>personal>team, verifier, trust seam (stacked on claude/int-browser and #53) | claude/l8-profiles | DONE PR (awaiting backtest)
2026-12-12 10:00 UTC | claude builder E3 | E3 (#57): fill in the gaps lite, while-you-were-away review card (gaps.py + overlay card + runtime); stacked on #53 | claude/e3-gaps-lite | CLAIMED
2026-12-12 11:30 UTC | claude builder E3 | E3 (#57): walk-off detection, plan card, Merge / Check out / Close, timing_for seam (E2 if present) | claude/e3-gaps-lite | DONE PR (awaiting backtest)
2026-12-12 09:40 UTC | builder (claude) for chromium | #42 L7 trust ladder: trust.py ledger, policy rungs + Mode.ACT, overlay trust panel | claude/l7-trust | CLAIMED
2026-12-12 10:14 UTC | builder (claude) for chromium | #42 L7 trust ladder: trust.py ledger, policy rungs + Mode.ACT, runtime ACT/undo feedback, overlay trust panel | claude/l7-trust | DONE PR (see #42)
2026-12-12 12:00 UTC | claude integrator | int-browser: E2 + E3 + L7 shared browser integration (runtime/overlay/app); not a PR, head posted for backtest | claude/int-browser | DONE (awaiting backtest)
2026-12-12 12:30 UTC | claude builder L3 | L3 (#40): teach mode in the browser on the integrated runtime (per-user learned rules, async learner via make_learner + learn_and_verify, never-steal-focus test); stacked on #67, #66, int-browser | claude/l3-teach | CLAIMED
2026-12-12 13:10 UTC | claude builder L3 | L3 (#40): teach mode in the browser on the integrated runtime | claude/l3-teach | DONE PR (awaiting backtest)
2026-12-12 12:30 UTC | claude builder L9 | L9 (#44): fill in the gaps (branch + PR on walk-off): profile/resume.py hidden branch page, draft PR on gap, review outcomes feed ledger + habits, PAUSED in tracker; stacked on claude/int-browser | claude/l9-gaps | CLAIMED
2026-12-12 13:30 UTC | claude builder L9 | L9 (#44): hidden branch page (profile/resume.py), draft PR on a gap, habits, review outcomes feed trust ledger + habits, PAUSED owned by the tracker; stacked on claude/int-browser | claude/l9-gaps | DONE PR (awaiting backtest)
2026-12-12 14:00 UTC | claude integrator | int-profiles: L8 + L9 on int-browser (one habits.py: L8 model, L9 review outcomes + live accept/edit feed record_outcome); not a PR, head posted for backtest | claude/int-profiles | CLAIMED
2026-12-12 14:30 UTC | claude integrator | int-profiles: L8 + L9 on int-browser, one profile/habits.py, live accept/edit + review outcomes feed record_outcome; 409 tests pass, smoke 3/3; not a PR, head posted for backtest | claude/int-profiles | DONE (awaiting backtest)
2026-12-12 10:55 UTC | claude builder L6 demo | L6 (#49): docs/DEMO.md demo script + fallback plan (docs only) | claude/l6-demo | CLAIMED
2026-12-12 10:58 UTC | claude builder L6 demo | L6 (#49): docs/DEMO.md demo script + fallback plan (docs only; captures follow on the recording candidate) | claude/l6-demo | DONE PR (see GitHub)
