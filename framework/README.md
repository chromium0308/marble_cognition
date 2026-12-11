# Framework: a working standard for competitions, hackathons and AI-agent teams

A practical playbook for small teams (people plus AI coding agents) entering:
- **leaderboard competitions** (Kaggle-style, optimisation challenges);
- **hackathons** (24–48 h, judged or auto-scored);
- **live multi-round events**, where you resubmit between rounds.

Every rule here came from a real event: a mistake that cost points, or a habit that won them. The evidence is in
[`lessons/field-notes.md`](lessons/field-notes.md).

## Start here (10 minutes)
1. Read [`PRINCIPLES.md`](PRINCIPLES.md): the 12 rules, one page.
2. Before your event, copy [`templates/`](templates/) into your repo and fill in **`PREFLIGHT.md`**.
3. Read the playbook for your event type:

| Event | Playbook |
|---|---|
| Any event (before day 1) | [`playbooks/preflight.md`](playbooks/preflight.md) |
| Leaderboard competition (days to months) | [`playbooks/competitions.md`](playbooks/competitions.md) |
| Hackathon (24–48 h) | [`playbooks/hackathons.md`](playbooks/hackathons.md) |
| Live rounds (submit, see results, adjust, repeat) | [`playbooks/live-rounds.md`](playbooks/live-rounds.md) |
| Using AI agents on any of these | [`playbooks/ai-agents.md`](playbooks/ai-agents.md) |
| After the event | [`playbooks/debrief.md`](playbooks/debrief.md) |

4. Keep the standards to hand while you work:
   - [`standards/experiments.md`](standards/experiments.md): what counts as a real gain;
   - [`standards/verification.md`](standards/verification.md): files, submissions, md5s;
   - [`standards/coordination.md`](standards/coordination.md): claims, ledger, channel, git;
   - [`standards/security.md`](standards/security.md): keys and repos.

## What's in the box
```
PRINCIPLES.md        the 12 rules
playbooks/           what to do, by event type
standards/           how to do it, for any event
templates/           files to copy into a new project repo
lessons/             field notes: what happened, what it cost, the rule it produced
```

## How to adapt it
- It doesn't care which hardware, cloud or AI tool you use. Where it says "agent", read "any AI coding assistant or
  person working a lane".
- The templates are deliberately small. Delete what doesn't apply to your event and write down why (`n/a: …`).
- When your event teaches you something, add a row to your own lessons file. If it's general, send a PR here.

## Credits and use
Distilled from one team's 2026 season: an ML recommendation contest (2nd overall), a 24 h quantitative hackathon
(2nd of 12), leaderboard optimisation competitions, and an auto-scored speed buildathon. The source material was
written with AI agents.
