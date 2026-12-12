# Qualifying video: demo script, runbook and recorded fallback (L6 #49, recording candidate)

Target length about 3:00. Arc: **asks, offers, does, undo, bank-details stop**, plus Alex/Sam and the away review.
Pitch line: "Teach it once. It asks. It earns autonomy. It learns you. It still stops on what matters."

**Build:** branch `claude/recording-candidate`. **Code head `2d703fb`** (the commit before this docs-only commit; the PR
head is that plus this file, nothing else changes code). Every status below was observed on that head, by the
integrator, headless real Chrome unless a row says headed. Nothing here was verified by Omen yet.

**Scope decision (Omen, issue #1, 11:09 UTC):** the candidate contains L3 (#71, with #53, L1 #63, L2 #66, E1 #67,
int-browser), int-profiles (L8 #68 + L9 #69), L9 round 2 (`87d3012`), L6 (this file) and E4 (#60). It does **not**
contain L10 (#70, learned invoice decider) or L11 (#54, reply model). So:

- Invoices use the **pre-conversion hand-written decider** (`RuleDecider`, offline). No "learned invoice" claim.
- Purchase uses **real offline L3 teaching** (`MARBLE_LEARNER` unset = the deterministic `simple` learner).
- No OpenAI call anywhere: leave `OPENAI_API_KEY` unset (or `MARBLE_DECIDER=rules`).

Status legend: **VERIFIED** = observed on the code head above. **PENDING** = not exercised on this head. **CUT** = do not record.

## 0. Facts that change the script

1. **Undo at Do drops the rule to Ask**, not Offer (brief 5.7). Narrate Ask. Observed: rung Ask after Ctrl+Z.
2. **P-104 offers or asks depending on `--trust`** (observed, step 7 below): without `--trust` it is a **Tab offer**
   ("Offering: The preferred vendor is inactive, so route it to Vendor review. Learned from P-102, 82% sure"); with
   `--trust` it is a **question** ("Should I route ...?", rule at Ask, 0/3 to Offer) that you answer "yes".
   The learned rule cites one demo (P-102). Say "offers" only on the no-`--trust` take; say "asks" on the `--trust` take.
3. **Live Do exists only on the synthetic reversible invoice desk** (`--reversible`). Purchase routing is never-auto.
   Do not show Do on the purchase desk.
4. **Bank-details stop: use the synthetic case INV-311 (Birch & Co) on the reversible desk.** Observed: it asks and the
   status stays Open, with the follow-up rule at Do. The paraphrase "Our bank account has changed, pay by the end of
   next week" is **not claimed**: it is closed only by L10 guardrails, which are not in this candidate.
5. **Trust promotion is repeatable:** `scripts/trust_pack.py` walks the follow-up rule Ask, Offer, Do on synthetic
   INV-204 in one headless run (see the runbook), so shots 04 to 06 can start from a trust file that was earned live.
6. **Away review:** nothing is written before Merge; Close leaves the desk unchanged. The card is triggered by the tab
   being hidden, the window losing focus, or the person idling past `walked_off_ms` (never while typing). **The recording-safe
   way to trigger the card is the idle walk-off** (stop touching the desk for `walked_off_ms`, then touch it): it needs no OS
   focus and is tested deterministically (`test_the_idle_path_alone_always_triggers_the_gap_and_the_card_on_a_touch`; hidden and
   blur have deterministic tests too). **The real-switch trigger (alt-tab / another tab raised in headed Chrome) is PENDING:**
   whether the OS gives the desk's page up depends on which app is in front, so on this Mac the harness's switch did not flip
   the desk's state in 3 headed runs and those tests skip with the observed state instead of failing.
   The branch is planned on a separate headless helper, no `bring_to_front`.
7. **Not claimed on this build** (needs L10): "a write the executor cannot restore becomes a question". Here the runtime's
   own check offers instead of acting when there is no undo path (existing L7 behaviour). **Unassisted sample replay is
   6/6** on this build (pre-conversion decider; L10's 4/6 does not apply).
8. Timing: Alex walk-off 10 s, Sam 28.8 s; offer pause Alex 0.6 s, Sam 3 s (E2 thresholds). Do not claim measured pause
   timings on screen.

## 1. Shot list with backend, command and status

Commands run from the repo root with `uv run`. `<S>` = a new scratch folder per take. "Backend" names what makes the
decision on screen.

| ID | Time | Show | Narrate (observed only) | Backend and flags | Status (code head `2d703fb`) |
|---|---|---|---|---|---|
| 01 | 0:00-0:25 | Purchase desk, empty Rules panel. Route P-101, P-102 by hand, say why. "Learned" card cites P-102. Keep. | "I show Marble how I route two requests. It shows the rule it learned and where it came from. I can keep it, edit it, or discard it." | L3 teach on the integrated runtime; learner `simple` (offline, `MARBLE_LEARNER` unset); profile `alex`: `marble-demo --teach --fresh --user alex --learned-dir <S>/learned --out <S>` (add `--trust` for the trust take) | VERIFIED headless (`tests/test_recording_candidate.py::test_demo_steps_1_to_5...`, both variants); screenshots `purchase-plain-01-asks`, `purchase-plain-02-learned-card-kept`. Not headed. |
| 02 | 0:25-0:50 | P-103 asks. Answer. P-104: learned vendor rule speaks, citing P-102. P-105 (both conditions) asks which goes first. | "When no rule covers the case, Marble asks. Here the inactive vendor rule speaks up from one demonstration I kept and explained. When two rules disagree, it asks which comes first." | Same session as 01. **Without `--trust`: P-104 is a Tab offer. With `--trust`: P-104 is a question, answer yes.** | VERIFIED headless, both variants: `purchase-plain-03-p103-asks`, `purchase-plain-04-p104-offer`, `purchase-trust-04-p104-ask`, `*-05-p105-precedence`. |
| 02b | +0:10 | Purchase case with an unlisted preferred vendor asks and names the missing fact. | "When a fact it needs is missing, Marble asks instead of guessing." | L1/L2 evaluator; builder `tests/test_learn_required.py` | PENDING: unit-tested, not driven in the browser here; no screenshot. Cut or use a still from the test fixture. |
| 03 | - | Expense claims. | none | L4 not built | CUT |
| 04 | 0:50-1:20 | Reversible invoice desk, Alex. Rule climbs Ask, Offer, Do; first automatic follow-up with the verified result and 5 s Undo. | "Approvals build trust for this rule. First it asks, then it offers. Once it earns Do it saves the follow-up, checks the result on screen, and I have five seconds to undo." | Pre-conversion `RuleDecider` (no L10/L11) + L7 ledger + `--reversible --trust --user alex`. Earn Do first: `python scripts/trust_pack.py --trust-file <S>/trust.json --user alex`, then `marble-demo --reversible --trust --user alex --trust-file <S>/trust.json --out <S>` | VERIFIED headless: pack walked ask, ask, ask(to Offer), offer, offer, offer(to Do); the next run acted with no keypress and showed "Ctrl+Z to undo (5 s)" (`pack-s1-ask`, `pack-s4-offer`, `do-acted-with-undo`). Headed not run. |
| 05 | 1:20-1:30 | Press Undo within 5 s. Desk returns to the exact before-state; rule back at **Ask**. | "I undo that save. The desk is restored exactly, and this rule goes back to asking." | Same session as 04 | VERIFIED headless: DOM equal before and after, `history[-1] == undo`, rung Ask, accept count unchanged (`undone-rung-ask`). |
| 06 | 1:30-1:45 | Rule at Do. INV-311 (bank details) arrives. Hold on the question and the unchanged Open status. | "Even with a trusted rule, a bank-details change stops the agent. I have to decide." | Same trust file, rule at Do; open INV-311 on the reversible desk. Order: 04 (earn Do, see it act), then 06 (still at Do, via a fresh `trust_pack` file), then 05 | VERIFIED headless: asks, no write, status Open, rule still at Do (`bank-details-ask-at-do`). Do 06 before 05 in one take, or re-run the pack. |
| 07 | 1:45-2:05 | Switch Alex to Sam. Same vague promise (INV-311 Birch Studio). Two proposals, each tied to that person's own rule. | "Alex schedules a follow-up for a vague promise. Sam drafts a reminder. Same reply, different rules, each from that person's own profile." No pause-timing claim. | Profiles (E2 seed + L8 learned rules, one `habits.py`); `marble-demo --user alex`, switch in the picker | VERIFIED headless in `marble-demo --smoke` (alex: Schedule follow-up for Mon 21 Dec; sam: Draft reminder to Birch Studio); `profile-alex-follow-up`, `profile-sam-reminder`. L8 "learned from its demos" wording not checked headed. |
| 08 | 2:05-2:35 | Alex opens the reply, switches tab, returns. Review card beside an unchanged desk. Merge, or Close. | "I step away mid-case. When I return, the agent has prepared a plan for me to review. The desk is unchanged until I merge. Close leaves it exactly as it was." | E3 + L9 round 2 (`87d3012`) on the pre-conversion decider; `marble-demo --user alex --trust` (default invoice desk) | **Review card, Merge and Close VERIFIED** via the idle walk-off, hidden and blur triggers (desk and ledger unchanged, Merge is the only write, Close leaves the desk unchanged; `away-review-card-idle`, `away-review-merged`). **Real alt-tab / tab switch trigger: PENDING** (OS-dependent, skipped on this Mac); record with the idle walk-off. |
| 09 | 2:35-3:00 | Open "?" on the suggestion beside the trust panel (keys `t`, `?`): evidence, profile, rung. End on the visible result. | "Teach it once. It asks. It earns autonomy. It learns you. It still stops on what matters." | Same as 04 | VERIFIED headless: `why-card-and-trust-panel`. |
| F1 | fallback | P-104: open budget and vendors, Vendor review offer, Tab, receipt. | "The preferred vendor is inactive. Marble offers Vendor review and checks the receipt after I accept." | Hand-written rules via E4 runner: `python scripts/demo_v2.py` | VERIFIED headless (`f1-vendor-offer`, `f1-vendor-receipt`). |
| F2 | fallback | INV-204: dated follow-up offer, Tab, saved status. | "This reply names a payment date. Marble offers a follow-up and saves it when I accept." | Same | VERIFIED headless (`f2-follow-up-offer`, `f2-follow-up-receipt`). |
| F3 | fallback | Bank-details case: question, status Open. | "A bank-details change needs a person. Marble asks and leaves the invoice open." | Same | VERIFIED headless (`f3-bank-details-ask`). |

All screenshots are in `docs/demo/` (small PNGs, headless Chrome 1280 wide, synthetic data). They are fallback stills,
not the recording. Regenerate with `MARBLE_SHOTS=docs/demo uv run pytest -q tests/test_recording_candidate*.py`.

## 2. Pre-flight checklist

- [ ] `git fetch origin && git submodule update --init && uv sync --locked`; check out the PR head; note its SHA.
- [ ] `uv run pytest -q` and `uv run marble-demo --smoke` green (this head: see the PR body for counts).
- [ ] `OPENAI_API_KEY` unset; Wi-Fi off; headed Chrome, fixed window; notifications off; screen recorder started first.
- [ ] Fresh scratch folder `<S>` per take (never reuse). Do not pass `--persist`. `git status` stays clean after a run.
- [ ] 01 and 02: `--teach --fresh` plus `--learned-dir <S>/learned`; show the empty Rules panel. Decide the take: **no
      `--trust` (P-104 offers)** or **`--trust` (P-104 asks)**, and narrate to match.
- [ ] 04 to 06: run `scripts/trust_pack.py` with a new trust file, then use that file in the take (never
      `data/learned/trust.json`). For two takes of the Do segment, run the pack twice with two new files.
- [ ] 08: record the card with the idle walk-off (set a short walked_off_ms or wait it out); only a human alt-tab rehearsal can promote the switch-away trigger from PENDING.
- [ ] Synthetic data only. Never open `evals/holdout/`.
- [ ] Keep F1 to F3 (`uv run python scripts/demo_v2.py`) as a safety clip set.

## 3. Cut order and what is not claimed

Cut order: 09's "?" claim, then 07's learned wording, then 08's Close take, then 01/02 (use F1), then 04 to 06 (use F2 + F3).

Not claimed on this candidate: learned invoice decisions, a reply classifier, the "non-restorable write becomes a
question" guardrail, the paraphrased bank-details sentence, the expense desk (03), the unlisted-vendor question in the
browser (02b), any headed run of 01 to 07 or F1 to F3, any human (non-harness) switch-away.

## Run the backend

From a fresh clone (needs `uv` and Google Chrome). Everything here is offline and spends nothing.

```sh
git submodule update --init
uv sync --locked                          # `--extra llm` only for the OpenAI paths
uv run pytest -q -k "not headed"          # headless
uv run marble-demo --smoke                # headless, 4 checks
uv run pytest -q tests/test_decider.py -k "inv_118 or inv_204 or purchase_samples"   # offline replay of the 6 sample rollouts
```

The commands below open a **visible** Chrome window and run until you close it:

```sh
uv run marble-demo --desk invoice --user alex --trust [--reversible]   # --reversible: invoice desk only
uv run marble-demo --desk purchase --case P-104 --user sam --trust
uv run marble-demo --teach --fresh --user alex                         # --teach is always the purchase desk
uv run marble-demo --desk expense --case E-301 --user new --trust
```

Environment variables (names only; none is needed for the commands above):

- `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_MODEL`, `OPENAI_LEARNER_MODEL`, `MARBLE_LLM_MODEL`: live LLM paths.
  Leave `OPENAI_API_KEY` unset to stay offline.
- `MARBLE_DECIDER=rules`: force the rules decider even with a key.
- `MARBLE_LEARNER` (`simple` is teach mode's default, `replay`, `openai`), `MARBLE_LEARNER_CACHE`,
  `MARBLE_LEARNER_RECORD`. In teach mode, a `replay` miss uses `simple` and warns on stderr.

The seam for a new frontend is described in [`BACKEND.md`](BACKEND.md).
