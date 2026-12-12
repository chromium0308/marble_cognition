# Qualifying video: demo script and recorded fallback (L6, #49)

Target length about 3:00. Arc: **asks, offers, does, undo, bank-details stop**, plus Alex/Sam and the away review.
Pitch line: "Teach it once. It asks. It earns autonomy. It learns you. It still stops on what matters."

Written against the heads listed below as of 2026-12-12 ~11:00 UTC (incl. L3 PR #71 `1bd19df`). Brief: `docs/LEARN_THE_RULE.md` (section 3 is the
target demo, section 12 the decisions; on `orchestrator/land-learning-brief`, PR #53). Evidence comes from the
verified-behaviour reports on issue #1. **Narrate only what is in the "Narrate" column. If a shot is not VERIFIED on
the recording build, use its fallback or cut it.** Re-check every head against issue #1 before recording; this file
goes stale as lanes move.

Status legend: **VERIFIED** = observed working on the stated head by the named verifier. **PENDING** = built but not
verified on the recording build, or verified only at an older head. **CUT** = do not record.

## 0. Facts that change the script (override brief section 3 where they differ)

1. **Undo at Do drops the rule to Ask**, not Offer (brief 5.7; section 3 step 9 says Offer). Narrate Ask.
2. **P-104's offer cites one demo** (P-102), made stronger by an explicit Keep plus the stated reason (E1 #67). Do not
   say "two demos".
3. **Live Do exists only on the synthetic reversible invoice desk** (`--reversible`). Purchase routing is
   never-auto; it never reaches Do. Do not show Do on the purchase desk.
4. **Bank-details stop: use INV-311 on the reversible desk** ("We have changed our bank details. Please send the
   payment instructions to the new account number."). Do **not** use "Our bank account has changed, pay by the end of
   next week": on `main` (pre-existing finding by L8, issue #1) that sentence schedules a follow-up instead of stopping. It is closed
   only by L10 #70 guardrails (`0f2c86e`, tests for that exact sentence). Use the sentence only if the recording
   build contains #70.
5. **Invoice offers and Do need a reply classifier; learned invoice offer/Do shots are PENDING.** Without an L11 model (not trained; PR #54 has no artifact), every
   invoice case Asks under L10 #70 and none offers or acts. Every shot marked **[INVOICE-OFFER]** below therefore
   needs one of:
   - (a) the **L11 offline model** (being trained on `claude/l11-classifier`, no API, template data, must be
     independently measured before any claim), or
   - (b) the **pre-conversion invoice behaviour on `claude/int-browser`** (`38c59cc`), headed-verified by Omen. This is
     a clearly scoped fallback: narrate the hand-written decider's behaviour, make no "learned" claim for invoices.
6. **Away review:** nothing is written before Merge, and Close changes nothing (headed-verified on `int-browser`,
   E3-lite "prepared a plan" card). **Real switch-away (the trigger) is not verified**: Omen's real-tab probe did not
   trigger a gap by visibility alone, and L9 branch setup currently steals focus (fix in progress). The L9 branch tab is
   not verified in a headed window; do not show or mention a hidden branch.
7. **Flags decide whether P-104 offers or asks.** On L3 (PR #71, `claude/l3-teach` `1bd19df`, teach on the integrated
   runtime) a new learned rule starts at the Ask rung, so **with `--trust` P-104 first asks "Should I route...?"** (answer
   yes) instead of offering on Tab; the answer records a quiet new demo. The offer-on-Tab behaviour was verified by Omen
   on E1 (`8a55ccf`, no trust ladder). Whether the Tab offer appears on L3 **without `--trust`** is not covered by any test or
   report: check it in pre-flight and write the result into shot 02. Narrate "asks" or "offers" strictly per what the
   chosen flags show. Learned rules are per person under `data/learned/<user>/`; Forget me deletes them.
8. **Missing required fact asks (safe shot).** An unlisted preferred vendor (or any missing required fact) now makes
   the evaluator ask, naming the missing fact, before any learned rule runs (L1 #63 `7063446`, L2 #66 `e105739`; builder
   regression `tests/test_learn_required.py`, Omen independently confirmed the counterexample is resolved). Shot 02b.
9. **L10 #70 caveats:** unassisted sample replay is 4/6 (both invoice samples ask without a reply model). The L10
   "never write without undo" guardrail is **not yet demonstrated**; do not claim it.
10. Timing: Alex walk-off 10 s, Sam 28.8 s (E2 thresholds, `int-browser`). Do not claim offer-pause timings (0.6 s vs 3 s
   in brief step 10); nobody has measured them on screen.

## 1. Shot list

IDs follow PR #60's `docs/DEMO_V2.md` (01 to 09, F1 to F3). Times are the target cut. Commands run from the repo root
with `uv run`. "Scratch" flags: see pre-flight.

| ID | Time | Show | Narrate (observed only) | Lane / PR | Head and verifier | Launch | Status |
|---|---|---|---|---|---|---|---|
| 01 | 0:00-0:25 | Purchase desk, empty Rules panel. Route P-101, P-102 by hand, say why. "Learned" card cites P-102. Keep. | "I show Marble how I route two requests. It shows the rule it learned and where it came from. I can keep it, edit it, or discard it." | E1 #55 (PR #67), L1 #38 (PR #63) | `claude/e1-teach-lite` `2d88678` (E1 alone); integrated on L3 PR #71 `1bd19df` (builder: 557 tests, smoke 4/4; no Omen backtest, no headed run yet). Omen verified the offline P-101 to P-105 Chrome teaching test at `8a55ccf` (399 tests, 3/3 smoke); builder re-ran at `2d88678` (409, 3/3). Omen's re-backtest of `2d88678` not yet posted. Not on the combined browser head. | E1: `uv run marble-demo --desk purchase --teach --fresh --out <scratch>`. L3 build: same plus `--user alex --learned-dir <scratch>/learned`; add `--trust` only if you want P-104 to ask first | PENDING |
| 02 | 0:25-0:50 | P-103 asks. Answer. P-104: learned vendor rule speaks, citing P-102 (a Tab **offer** without `--trust`; a "Should I route...? yes" **question** with `--trust` on L3). Synthetic P-105 (both conditions) asks which goes first. | "When no rule covers the case, Marble asks. Here the inactive vendor rule speaks up from one demonstration I kept and explained. When two rules disagree, it asks which comes first." Say "offers" only if the take shows a Tab offer. | E1 #55, L1 #38 | Same as 01. Omen review: P-104 offer is one demo plus Keep plus explanation. | Same session as 01 (continue P-103 to P-105). | PENDING (offer: verified on E1 `8a55ccf`; with `--trust` on L3 it asks, builder test only) |
| 02b | +0:10 | Purchase case with an unlisted preferred vendor (a missing required fact): it asks and names the missing fact instead of routing. | "When a fact it needs is missing, Marble asks instead of guessing." | L1 #38, L2 #39 | `7063446` / `e105739`: builder `tests/test_learn_required.py` (exact scenario plus a hypothesis property); Omen independent check resolved the counterexample (#63 393 tests, #66 439). Not headed. Per the #1 report, rules learned from P-101..P-104 now ask on an unlisted vendor; a user-taught vendor rule can still fire. | Needs L1/L2/E1/L3 together on the recording build; pick the exact unlisted-vendor case from `tests/test_learn_required.py` | PENDING (no headed run; fallback: still of the question) |
| 03 | - | Expense claims: teach 3, handle 4th, ask on 5th. | none | L4 #41 (PR #51) | No E1 + L4 end-to-end; learned expense not built. | - | CUT |
| 04 | 0:50-1:20 | Reversible invoice desk, Alex. Batch of approvals; per-rule panel Ask, Offer, Do. First automatic draft: hold on the verified result and the 5 s Undo. **[INVOICE-OFFER]** | "Approvals build trust for this rule. First it asks, then it offers. Once it earns Do it drafts the reminder, checks the result on screen, and I have five seconds to undo." | L7 #42 (PR #65) | `claude/l7-trust` `f4b8f0c`: builder tests (5 new real-Chrome: Do fires, shows Ctrl+Z). On `claude/int-browser` `38c59cc`: Omen headed Chrome, 12/12 fixture checks, reversible Do. | `uv run marble-demo --reversible --trust --user alex --trust-file <scratch>/trust.json --out <scratch>` | VERIFIED on `int-browser` (option b). With #70 (learned invoices) or L11: PENDING until a reply classifier is measured; the undo guardrail of #70 is not demonstrated. |
| 05 | 1:20-1:30 | Press Undo within 5 s. Desk returns to the exact before-state. Panel shows the rule back at **Ask**. | "I undo that draft. The desk is restored exactly, and this rule goes back to asking." | L7 #42 | Builder: undo restores exact DOM, drops Do to Ask (PR #65). Omen headed on `int-browser` `38c59cc`: undo restoration and demotion. | Same session as 04. | VERIFIED on `int-browser` (same caveat as 04) |
| 06 | 1:30-1:45 | Rule still at Do. INV-311 (bank details) arrives. Hold on the question and the unchanged Open status. | "Even with a trusted rule, a bank-details change stops the agent. I have to decide." | L7 #42 (pinned), L10 #45 (PR #70) | Builder test: bank details still Asks at Do (PR #65). Omen headed on `int-browser` `38c59cc`: pinned bank-details ask at Do. | Same session as 04, open INV-311. Order: take 04, then 06 while the rule is still at Do, then 05; or redo 04 after 05 to climb back to Do. | VERIFIED on `int-browser`. Do not use the "end of next week" phrasing (fact 4). |
| 07 | 1:45-2:05 | Switch profile Alex to Sam via the picker. Same vague promise. Two proposals, each tied to that person's own rule. | "Alex schedules a follow-up for a vague promise. Sam drafts a reminder. Same reply, different rules, each from that person's own profile." No pause-timing claim. | E2 #56 (PR #62), L8 #43 (PR #68) | `int-browser` `38c59cc`: Omen headed, profile isolation, trust follows the person. E2 rules are hand-written stand-ins. L8 learned rules (`314c567`): builder tests, Omen individual backtest 395 tests; combined `int-profiles` `db6bd00` builder-only (409 tests, 3/3 smoke), not headed. | `uv run marble-demo --user alex` then switch in the picker (also `--user sam`) | VERIFIED on `int-browser` (hand-written rules). L8 "learned" wording PENDING; do not say "learned from its demos" unless the recording build has #68 verified. |
| 08 | 2:05-2:35 | Alex opens the reply, switches tab, returns after the walk-off time. Review card beside an unchanged desk. Merge, show the verified receipt. Optionally a fresh take of Close showing the unchanged status. | "I step away mid-case. When I return, the agent has prepared a plan for me to review. The desk is unchanged until I merge. Close leaves it exactly as it was." | E3 #57 (PR #64), L9 #44 (PR #69) | E3-lite on `int-browser` `38c59cc`: Omen headed (fixture checks), no writes before Merge, Close changes nothing. L9 `455e6d6`: builder real-Chrome tests only; branch tab not verified headed; Omen: visibility alone did not trigger a gap in the real tab probe, and branch setup brings the desk to front. | `uv run marble-demo --user alex` (E3 review rides the same flags). Walk-off: Alex 10 s. | Merge-only and Close-only claims ("nothing written before Merge, Close changes nothing"): VERIFIED on `int-browser`. The switch-away trigger and L9 branch tab: PENDING (not verified; focus steal being fixed). Until then, cut the "switches tab" beat and begin on the review card, unless a take actually shows the walk-off trigger. |
| 09 | 2:35-3:00 | Open "?" on a suggestion: evidence, profile, trust rung. End on the visible result. | "Teach it once. It asks. It earns autonomy. It learns you. It still stops on what matters." | L3 #40, L7 #42, E2 #56 | L3 not built. The trust panel exists on `int-browser`; "?" on the card has no verifier. | Same sessions as 04 and 07. | PENDING |
| F1 | fallback | P-104: open budget and vendors, pause on Vendor review, Tab, receipt. | "The preferred vendor is inactive. Marble offers Vendor review and checks the receipt after I accept." | Browser #5, follow-ups #18/#19 | `main` `38b0e8d`, E4 runner `scripts/demo_v2.py` (PR #60 `f7505a6`): Omen headed and headless pass. | `uv run python scripts/demo_v2.py` (purchase scene) | VERIFIED. Replaces the P-104 part of 02. |
| F2 | fallback | INV-204: dated follow-up offer, Tab, saved status. | "This reply names a payment date. Marble offers a follow-up and saves it when I accept." | Decider #4, browser #5 | Same as F1 (invoice scene). | `uv run python scripts/demo_v2.py` (invoice scene) | VERIFIED. Stand-in for 04 if Do is unavailable. |
| F3 | fallback | Synthetic bank-details case, no account numbers: read, open "?", end on the question and status Open. | "A bank-details change needs a person. Marble asks and leaves the invoice open." | Decider #4, browser #5 | Same as F1 (bank_details scene). | `uv run python scripts/demo_v2.py` (bank_details scene) | VERIFIED. Replaces 06 without the Do claim. |

### How PR #60 (E4) scenes map

`scripts/demo_v2.py` (branch `codex/e4-demo`, `f7505a6`, not edited here) drives three scenes on `main` and skips nine
learning-arc shots with a printed reason. Mapping: `purchase` scene = F1 (stand-in for the P-104 half of 02);
`invoice` scene = F2 (stand-in for 04); `bank_details` scene = F3 (stand-in for 06). E4 has no driver for 01, 03, 04
to 05 (Do and undo), 07, 08, 09. Per issue #1, integrate verified UI drivers into E4 only after the recording
candidate exists; until then, record 04 to 08 by hand on `int-browser`.

## 2. Recording fallback for every PENDING shot

Capture into `out/demo_fallback/` (git-ignored; keep copies in the team drive). Capture is a later step; the plan:

| Shot | Fallback if the live take fails or stays PENDING | How to capture |
|---|---|---|
| 01 | Stills: empty Rules panel; the "Learned" card citing P-102; Keep pressed. Replay the same flow headless with the E1 teach test and screenshot each step. | E1 branch: `uv run pytest -q tests -k teach` captures the flow; or the `--smoke` run on that branch (its smoke has a teach P-102 case) |
| 02 | Stills: P-103 question; P-104 Vendor review offer citing P-102; P-105 precedence question. If E1 is not on the candidate, use F1 for P-104 only and drop P-103 and P-105. | Same; or `demo_v2.py` purchase scene |
| 04, 05 | Screen recording of one clean reversible-desk run: Offer, Do, Undo, rule at Ask. Stills of the Undo toast and the rule at Ask. If the invoice classifier is missing and `int-browser` is not available, fall back to F2 (manual accept) and cut 05. | Record 2 or more takes on `int-browser` (`--reversible --trust`); keep the best |
| 07 | Stills: Alex proposal and Sam proposal, side by side, with the profile name visible. | Same session, two screenshots |
| 02b | Still of the "missing fact" question. | Screenshot from the E1/L3 build |
| 08 | Screen recording of review card appears, Merge, receipt; still of the desk unchanged before Merge. A Close take on a fresh run. | `int-browser`, Alex |
| 09 | Still of the trust panel with the rule's rung and the card text. Narrate over it; do not claim "?" unless it was seen on screen. | Screenshot |

Cut order if time runs out (matches brief section 11): drop 09's "?" claim, then 07's learned wording, then 08's
Close take, then 01/02 (use F1), then the whole of 04 to 06 (use F2 + F3). Every cut still leaves the pitch line,
because the four fallback clips need no learning lanes.

## 3. Pre-flight checklist (do all before the first take)

Recording window: **20:00-22:00 Berlin** (19:00-21:00 UTC), after the 20:00 Berlin feature freeze. Edit and submit
22:00-23:00; deadline 23:59 Berlin.

- [ ] Decide the recording build and write its exact SHA at the top of this file (a candidate PR is expected; if there
      is none, use `claude/int-browser` `38c59cc` for 04 to 08 and `claude/e1-teach-lite` for 01 to 02, recorded as
      separate sessions).
- [ ] `git fetch origin && git submodule update --init && uv sync --locked`
- [ ] `uv run pytest -q` and `uv run marble-demo --smoke` both green on that build. Re-read issue #1 for any newer
      "verified" or "broken" reports and change statuses above.
- [ ] Run `--teach` on the L3 build twice, with and without `--trust`, on P-104; record whether it offers (Tab) or asks, and set the flags and the shot 02 narration to match.
- [ ] Decide invoice path: L11 model measured (option a) or pre-L10 `int-browser` (option b). Record the choice here.
- [ ] **Seeded profiles:** Alex and Sam come from `data/profiles/{alex,sam}/` (tracked). The demo works on a scratch
      copy under `--out` by default; do not pass `--persist`. Confirm `git status` stays clean after a run.
- [ ] **Fresh learned store:** for 01 and 02 pass `--teach --fresh` and a scratch `--learned-dir <scratch>/learned`, so
      no rule from a rehearsal leaks in. Show the empty Rules panel on camera.
- [ ] **Trust reset:** for 04 to 06 pass `--trust-file <scratch>/trust.json` pointing to a new empty file (or use the
      panel's Reset trust). Do not use `data/learned/trust.json`. Rehearsal trust must not carry over, but within the
      session do 04 before 06 so the rule is at Do.
- [ ] **Scratch output:** every run gets its own `--out /tmp/...` or `out/take-N`; never reuse a previous take's
      folder. Out folders are git-ignored; do not commit screenshots.
- [ ] Offline: turn Wi-Fi off or leave `OPENAI_API_KEY` unset. No paid calls, no unattended API spend. The learner
      replay cache is not built; do not claim "learned by the LLM".
- [ ] Headed Chrome, window fixed, same size every take, notifications off, screen recorder started before launch.
- [ ] Synthetic data only. No real account numbers. Never open `evals/holdout/`.
- [ ] Do 2 takes minimum of 04 to 06 (brief section 12 asks for extra takes of the Do segment).
- [ ] Keep F1 to F3 (`uv run python scripts/demo_v2.py`) recorded as a safety clip set, even if the arc succeeds.

## 4. Open items for the integration step

- Screenshots and fallback capture follow on the recording candidate (this PR is script and plan only).
- If the recording build has L10 #70: re-test 06 with the exact "bank account has changed ... end of next week"
  sentence before allowing it on camera; otherwise keep INV-311.
- If L11 or an invoice path changes the invoice offers: update the **[INVOICE-OFFER]** shots 04, 05, 06.
- If L9 gets a headed verification (branch tab, no desk raise, a real switch-away trigger): upgrade 08 and update its
  narration; until then keep "prepared a plan".
- If L3 (#40) lands with a verified "?": upgrade 09.
- INV-311 is two different cases: Birch Studio ("end of next week") in the Alex/Sam profile demo (07) and Birch & Co
  (bank details) on the reversible desk (06). Do not mix them in narration.
