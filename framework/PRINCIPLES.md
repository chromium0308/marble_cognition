# The 12 principles

1. **Measure before you build.** Build a local scorer that behaves like the official one before you rank any idea.
   Reconcile your first official number with it within the hour.
2. **Pre-register.** Write the change, its settings and the pass rule *before* you look at the result. A setting
   picked after seeing results is fitting noise.
3. **Compare against a paired control,** not an old number: the same pipeline and seed with only the change off.
4. **Never ship on a local metric alone.** Estimate how much of a local gain survives on the official score, per
   *kind* of change, and price every submission with it.
5. **Verify before you broadcast.** One wrong number (a score, a deadline, "the repo is private") misdirects the
   whole team. Check it at the source first.
6. **The builder never reviews their own work.** A second person or agent re-runs every claimed gain with their
   own code.
7. **One shared ledger.** Every idea, test and result goes in one table. Check it before starting anything; a third
   of wasted effort is re-testing closed ideas.
8. **Claim before you work.** One owner per lane. No claim, no work; no two people on the same thing.
9. **Fewer, sharper lanes.** More people or agents in a saturated space produce duplicates, not gains. After ~15
   straight failures, stop tweaking: audit for bugs or find new information.
10. **Read the results after every round.** Look at the 2–3 cases that cost the most before you touch any setting.
11. **Production story from hour 1** (judged events). Containerise, deploy with one command, show how it scales,
    and rehearse the pitch twice.
12. **Write the lesson down and use it next time.** A lessons file nobody reads before the next event is wasted.
    Fill in the preflight.
