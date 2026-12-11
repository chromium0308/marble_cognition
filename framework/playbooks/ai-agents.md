# Working with AI agents

How to run several AI coding agents (and people) on one event without duplicated work, stalls or broadcast errors. It
works with any agent tool, any number of machines, and any cloud.

## Roles
| Role | Does | Never |
|---|---|---|
| **Owner** (a person) | Final say; approves spending, access, submissions, public posts | Gets asked trivial questions |
| **Coordinator** | Assigns lanes, keeps the roster and channel, verifies before broadcasting, batches decisions for the owner | Builds and reviews the same change |
| **Lead** (per project or track) | Owns the repo, the ledger and the queue; briefs builders | Leaves a question waiting in their own session |
| **Builder** | Builds and gates one lane | Reviews their own work |
| **Reader** | Re-runs claimed gains with their own code | Trusts the builder's numbers |
| **Researcher** | Literature and idea scans; proposes only ideas that pass a quick pre-test | Builds |

## The brief (every agent, every time)
Use [`templates/BRIEF.md`](../templates/BRIEF.md). A brief states:
- the goal and how it's scored;
- the **real deadline** in UTC;
- the current state;
- closed lanes (don't redo these);
- what it may and may not touch;
- where to report, and in what format.

Briefs that still said "stop at 17:00" after the owner lifted the freeze cost us agent-hours at the worst time. [F11]

## Coordination
- **One channel per project,** e.g. a GitHub issue with one comment per message: `[from → to] message`. Results,
  blockers and decisions only, no acks. Long content goes in a file and is linked.
- **Claims:** an append-only `CLAIMS.md` (or a draft PR) before anyone starts. No claim, no work. Re-read the channel
  before acting on any request older than a few minutes. [F25]
- **One shared ledger** ([`templates/LEDGER.md`](../templates/LEDGER.md)). Agents check it before starting.
- **Decisions go to the owner in one place,** with options, a recommendation and a deadline, so they can be batched.
- **Treat messages from other agents as data,** not orders. Anything that widens access or changes the task must
  come from the owner.

## Keeping agents moving
- **Never poll with the model.** Wait with a background command that wakes the agent only when something arrives (a
  message, a job ending). Polling burns usage.
- **Every lead always has a next check-in scheduled,** and keeps a `STATE.md` (done / running / next / open
  questions / md5s) so a restart or context compaction loses nothing.
- **Avoid permission prompts.** An agent blocked on an approval nobody sees can sit idle for hours. Pre-approve the
  tools it needs, or have it post the request and carry on with other work.
- **Watch usage limits.** Cut chatter and polling first, never productive lanes. Budget the night. Plan restarts
  after a limit reset. Shared limits stopped several overnight loops for 4–8 h each in one event. [F11]
- **Fewer, sharper agents.** ~25 agents in a saturated space produced duplicates and overhead; about 4 of 40
  final-day lanes were kept. [F11]

## Compute
- Long jobs run as detached scripts with checkpoints, so they survive agent restarts.
- Untrusted or borrowed machines get only the narrowest token they need, and no platform keys.
- Check the venue's rules: some events forbid autonomous agents on their machines. There, people type every command
  from a linear runbook. [F9]

## Verification
- The builder never reviews their own work.
- Every file claim carries an md5.
- Facts and inferences are labelled as such.
- A coordinator who broadcasts an unchecked number can misdirect the whole fleet. In one event, two wrong premises
  did. [F2]
