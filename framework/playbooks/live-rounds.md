# Live multi-round events

You submit, the round runs (often against other teams), results come back, and you adjust before the next round.
The rounds may be 13 minutes or 4 hours apart. The rules may change between them.

## Before round 1
- Quote the scoring and final-ranking rules into the repo, including round weights. **Re-read them at every round
  open**, and get weightings from the organisers directly, not second-hand. [F7, F17]
- Do a **full-size timing run** of your entry on the real hardware. Keep a fast fallback that always finishes. Expect
  the format, scale and dataset to change between rounds. [F8]
- Write a linear runbook for the machine that submits: one command per step, with its expected output. [F9]
- Name who operates the machine, who submits, and who decides at night. [F10, F18]

## The round loop
1. **Read the results the moment they arrive.** Score each segment separately (new vs returning users, big vs small
   cases). Find the 2–3 lines or segments that cost the most against the leader. [F5, F19]
2. **Find the largest, best-supported pattern.** In one event, round 1's labels showed users mostly returned to items
   they'd already chosen, while our model was predicting taste. Re-offering past choices took our score from ~27 to ~48. [F5]
3. **Test it on data shaped like what's scored,** not on your own simulator. An idea we'd rejected on the wrong kind
   of data turned out to be the most important one of the event. [F4]
4. **Ship it with a check sized to the change.** Narrow fixes get a short replay and a quick second read. [F20]
5. **Log the prediction, then the result.**

## Speed of iteration
- **Test off the live machine.** Running a full test suite on the submitting machine inside the round gap cost us 1–2
  rounds per fix. Ship tested images; the live machine only swaps them. [F14]
- Make replays parallel, and have them print the effective value of every setting for each arm. Wrong flags
  wasted replays. [F6]

## Risk
- Set your risk appetite from the ranking maths every hour. When a bad round can't cost you a place, take
  positive-expected-value bets. When you're ahead, de-risk. We stayed cautious too long, and the bets that worked
  could have run ~10 rounds earlier. [F23]
- **Blanket changes rarely survive:** "raise all prices 10%" style changes failed repeatedly, while line-level fixes
  won. Fix line-level faults first. [F20]

## Late changes
- In the final round, freeze 60 minutes before the end. A late change ships only after its independent check. [F21]
- Before reverting a suspected cause under pressure, run the 30-second old-vs-new check on the failing input. We
  reverted a measured fix for nothing. [F22]
- Record the md5 of the file that actually counts.
