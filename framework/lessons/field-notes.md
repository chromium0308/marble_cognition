# Field notes: the evidence behind the rules

These are from one team's 2026 season, anonymised:
- **A**: a two-phase ML recommendation contest (an online click-prediction phase, then a live onsite final with
  four rounds against other teams' models). Result: 2nd overall.
- **B**: a 24 h hackathon; we took the sponsor's live insurance-pricing game, 100 rounds of 13 minutes. Result:
  2nd of 12.
- **C**: exact-scored Kaggle optimisation contests (packing, program synthesis) and an LLM-classification contest.
- **D**: a 42 h auto-scored speed buildathon.

Numbers are from that season's logs. Each note gives what happened, then the rule it produced.

| # | Event | What happened | Rule |
|---|---|---|---|
| F1 | A | The model of how local gains transfer to the leaderboard was built only on the last day. Validation-backed features transferred at ≈ 0.9, re-ranking tweaks ≈ 0.35, gains seen only on a later cut ≈ 0. Two late uploads lost on strong local gains. | Fit transfer per kind of change from the first submissions. |
| F2 | A | The coordinator broadcast two unchecked numbers ("eval has 2× light users", "70 % of eval ≥ 48 h"); the whole team chased wrong premises. The official score sat above our own estimate every round until we rebuilt the scorer on the final day. | Verify at the source before broadcasting; build the official-scale scorer first. |
| F3 | C | In an exact-scored contest, every early gain came from merging newly published public results. With one agent idle for 12 h, we fell from around rank 100 to ~640 (the field was also growing); one refresh recovered ~2,400 points within the hour. In the LLM contest, forks of public notebooks plus small tweaks never moved a 0.07 gap in three weeks. | Refresh public merges on a schedule; report honest odds; forks cap you at the frontier. |
| F4 | A | A "switch to what rivals offer" idea won only in our simulator; on real labels it scored −12.9 ± 3.8 on the slates it changed. Meanwhile "re-offer the user's past choice" had been rejected on the wrong kind of data, and turned out to be the event's key idea. | Simulator-only wins stay off; test on data shaped like what's scored. |
| F5 | A | Round 1's released labels showed a past choice won 61.8 % of decided slates; our taste model ignored this. Re-offering past choices took the score from ~27 to ~48. | Read the results after every round, by segment, before touching anything. |
| F6 | B | Replays took 15–25 min on 4 CPUs; several were wasted on a mis-passed setting and on a base config silently overridden. | Parallel replays; print the effective value of every setting per arm. |
| F7 | A | "The next rounds count double" reached the team second-hand at the round open. | Re-read the scoring rules at every round; get weightings from the organisers. |
| F8 | A | Round 3 brought a new dataset 5× larger. The rehearsal had used 75k rows; the build took ~170 s against a 240 s limit, and once hit the fallback. | Full-size timing run first every round; keep a fast path; expect change. |
| F9 | A | A practice run failed on the cheat sheet, not the code. A command chained "check && submit" could replace a good file with a bad one. Agents weren't allowed on the venue machine. | Linear runbooks, one command per step with expected output; never chain check and submit. |
| F10 | A | Machine-operator roles were never filled; the captain typed every venue command and every submission. | Name operators and a deputy before the event. |
| F11 | A | ~25 agents in a saturated space; ~4 of ~40 final-day lanes kept. Shared usage limits stopped overnight loops for 4–8 h each. Agent briefs still carried a lifted freeze time. | Fewer agents; budget usage; every brief carries the real deadline. |
| F12 | A, D | A suggestion to blend other teams' public predictions was refused. Rules elsewhere disqualify near-identical submissions even when caused by AI tools. | Use only public, licensed, permitted work, credited; never copy a rival's live submission. |
| F13 | B | Close on score but behind the winner on the jury: the sponsor's feedback asked for production-ready cloud design (containers, orchestration). The bot ran as plain services on one VM; the deploy kit we'd built in advance was never carried into the event repo. | Bring a deploy kit and use it from hour 1; production slide; rehearse. |
| F14 | B | Every deploy re-ran ~6–7 min of tests on the live machine inside a 13 min round gap; two fixes missed a round each. | Test off the live machine; ship tested images. |
| F15 | B | The event repo was described as private but had been public since creation, unchecked; strategy and trade history were readable all weekend. | Create private; verify visibility before saying so. |
| F16 | D | Official timings on the same image varied by ~20 % across scoring machines; a change measured +8 % locally scored worse. Rules: any student, remote OK, AI tools allowed, MIT code. | Don't spend submissions on changes below the board's noise; read the rules fully. |
| F17 | B | Final ranking was 70 % score + 30 % jury; on score alone we were 3rd, the jury lifted us to 2nd. | Know the final-ranking formula; the pitch is worth points. |
| F18 | B | Decisions queued behind the captain through the night. | Name a night deputy with authority over risk settings. |
| F19 | B | Memory matches ignored quantities and coverage; three lines were all priced at one value (≈ −20k), a known repeat case was mispriced (≈ −30k). Per-round line analysis found the three biggest fixes (+54k, +25k, a parser gap). | Read the costliest lines each round; match like with like. |
| F20 | B | Blanket price-level changes failed repeatedly (−68k, worst game −30k); line-level fixes won. Full gates cost 30–45 min per idea, too slow for narrow fixes. | Fix line-level faults first; size the gate to the change. |
| F21 | A | The final-round entry changed three times in 37 min; one rationale didn't reproduce, and whether the revert was submitted wasn't recorded. | Freeze at T−60 min; late changes only with their check; record the counted file's md5. |
| F22 | B | Under time pressure a measured +4.1k parser fix was reverted; a 30-second check showed the old parser failed identically. | Run the old-vs-new check before reverting. |
| F23 | B | We kept a strict no-downside bar while comfortably placed; the bets that later worked (+20–33k) went live ~10 rounds late. | Set risk appetite from the ranking maths each hour. |
| F24 | C | An LLM-contest idea could move ~10 rows (ceiling ≈ +0.004) against a 0.07 gap. The big bet lost ~60 h to free-accelerator queues and never produced a number. | Ceiling before pre-registration; start the long bet first. |
| F25 | A | About a third of ideas re-tested closed work; two people rebuilt the same component from the wrong branch. An append-only claims file fixed it: later overlaps were caught within minutes. | One ledger; claim before you work; re-read the channel before acting. |
| F26 | C | The same merge script certified 1,000 items in the pinned environment and 971 with slightly different library versions; the total went silently wrong. | Pin the environment and refuse to run outside it. |
