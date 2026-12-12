# Marble Cognition qualifying video

Target length 3:00. Start with a synthetic desk and a clean demo profile. Use the actual UI for every product claim. The planned lines below are ready to read when their shots pass. Record the current-build clips separately if a required lane is still missing at the freeze.

Status is for the main checkout used by E4. **Missing** means the shot cannot currently be recorded end to end. Work on an open PR does not count as a working shot. The learning brief is on PR #53 under `docs/LEARN_THE_RULE.md`, especially sections 3 and 12.

## Learning arc

| Time | ID and what to show | Exact narration | Lane and status |
|---|---|---|---|
| 0:00–0:28 | **01** Open the purchase desk with an empty Rules panel. Route P-101 and P-102 by hand, briefly say why, then show the Learned card citing P-102. Keep the candidate rule. | “I show Marble how I route two requests. When a preferred vendor is inactive, I send the case to Vendor review before switching vendors. Marble shows me the rule it learned and where it came from. I can keep it, edit it, or discard it.” | E1 #55, L1 #38, L3 #40. **Missing** on main. |
| 0:28–0:54 | **02** P-103 shows a question because the new rule does not cover it. Answer Budget review. On P-104, show the Vendor review offer with P-102 as evidence. Reveal a synthetic case with both conditions and show the precedence question. | “When the rule doesn’t cover the case, Marble asks. On this one it remembers the inactive vendor and offers Vendor review. When two rules disagree, it asks which should take precedence.” | E1 #55, L1 #38, L3 #40. **Missing**. F1 can show the existing P-104 behavior alone. |
| 0:54–1:09 | **03** Cut from three verified expense demonstrations to the held-out demo case and a genuinely ambiguous fifth claim. Show the receipt and then the question. | “The same teaching flow works on expense claims. Three demonstrations cover this claim. This other one is ambiguous, so it asks.” | L4 #41 has an open desk PR #51. **Missing** end to end with E1 #55. |
| 1:09–1:33 | **04** Show a short batch of actual approvals, with the per-rule panel at Ask, Offer, then Do. On the first automatic draft, hold on the verified result and five-second Undo. | “Approvals build trust for this rule. First it asks, then it offers. Once it earns Do, it can draft the reminder and verify it on screen. I have five seconds to undo.” | L7 #42. **Missing**. F2 is a manually accepted follow-up. |
| 1:33–1:43 | **05** Undo within five seconds. Show the restored desk and the same rule back at Offer. | “I undo that draft, and this rule goes back to offering.” | L7 #42. **Missing**. |
| 1:43–1:57 | **06** Open a synthetic bank-details reply while the reminder rule is at Do. Hold on the question and unchanged invoice status. | “Even with a trusted rule, a bank-details change stops the agent. I have to decide what happens next.” | L7 #42, L10 #45, L11 #46. **Missing** at Do. F3 verifies the current rules-based stop. |
| 1:57–2:17 | **07** Switch Alex to Sam and replay the same vague payment promise. Show both proposals and their evidence. Time pauses under the same playback conditions before making a timing claim. | “Alex schedules a follow-up for a vague promise. Sam drafts a reminder. Same reply, different rules, each tied to its own profile.” | E2 #56, L8 #43. **Missing**. |
| 2:17–2:44 | **08** Leave the reply open, switch away, then return. Show the review card beside an unchanged desk. Merge, then show the verified receipt. If demonstrating Check out or Close, use a fresh take and show the unchanged saved status. | “I step away mid-case. When I come back, the agent has prepared a plan for me to review. The case is still unchanged. I can merge, check it out, or close the card.” | E3 #57, L9 #44. **Missing**. Use “prepared a plan” for E3. Show a hidden branch only when L9 ships. |
| 2:44–3:00 | **09** Open **?** and show evidence, profile and trust rung on the actual card. End on the visible result. | “Teach it once. It asks. It earns autonomy. It learns you. It still stops on what matters.” | L3 #40, L7 #42, E2 #56. **Missing**. Use this close when the preceding evidence is in the cut. |

Use an edited sequence for the trust batch. Keep the actual accept and Undo interactions on screen and leave the verification result readable. Confirm the guardrail case is actually at Do before recording shot 06. Show the empty rule state before recording shot 01.

## Current-build clips

| ID | Screen and action | Exact narration | Evidence and status |
|---|---|---|---|
| **F1** | P-104. Open budget and vendors, pause on Vendor review, press Tab and show the receipt. | “The preferred vendor is inactive. Marble offers Vendor review and checks the receipt after I accept.” | Browser #5 and follow-ups #18/#19. **Built**. Existing rules; optional replacement for the P-104 portion of 02. |
| **F2** | INV-204. Read the reply, pause on the dated follow-up offer, press Tab and hold on the saved status. | “This reply names a payment date. Marble offers a follow-up and saves it when I accept.” | Decider #4 and browser #5. **Built**. An accepted follow-up clip for use if 04 is unavailable. |
| **F3** | Synthetic bank-details case, with no account numbers. Read the reply, open **?**, and end with the question and status Open. | “A bank-details change needs a person. Marble asks and leaves the invoice open.” | Rules decider #4 and browser #5. **Built**. Replacement for 06 without the Do claim. |

Current-build close if using fallback clips: “Marble waits for a pause, asks when it needs a decision, and checks the desk after I accept.”

## Recording and checks

```sh
git submodule update --init
uv sync
uv run python scripts/demo_v2.py
```

The runner opens headed Chrome with offline contexts and the rules backend. Start screen recording before launching it. Each captured screen stays up for three seconds by default. Set `--pause-seconds` to leave more room for narration. The output is under `out/demo_v2/`. For a quick check, run `uv run python scripts/demo_v2.py --headless --pause-seconds 0`.

Each missing shot prints `SKIP` with its lane and the missing interaction. When a lane lands, add a driver for its real UI flow and verify its visible result before removing that skip. At the freeze, omit unverified footage and use the exact narration for whichever fallback clips remain.
