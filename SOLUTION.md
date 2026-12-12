# Solution: ideas for what we demo

Working notes on *what* our agent should do in the demo. The brief is in [`PROBLEM.md`](PROBLEM.md) (see §1a for
Marble's deck: Notice, Recall, Ask, Finish). The architecture is in [`docs/DESIGN.md`](docs/DESIGN.md). Everything here
is a **proposal**, not a decision: decisions go to chromium0308.

## What we have today
The browser demo covers Marble's two sample workflows (invoice follow-up, purchase routing). It is strong on **Notice**
and **Ask**, partly does **Finish** (browser only), and does not yet **Recall** (rules are hand-written, not learned from
traces). See PROBLEM.md §1a.

## Idea 1: bug report in Slack → Jira ticket (proposed 2026-12-12)

**Why it fits the deck:** it's back-office knowledge work, it spans **two apps** (like Marble's own "invoice email →
AP spreadsheet" demo), and there's a real moment where the agent should ask instead of guessing.

**The story (one run):**
1. A teammate posts in Slack: "Checkout button does nothing on Safari since this morning, steps: …".
2. **Notice:** the person reads the message and opens Jira (or hovers "Create issue"). The agent recognises the task
   "file a bug from a Slack report". It stays quiet while they're reading or typing and offers at a pause:
   "Tab to file this as a bug".
3. **Recall:** the overlay says where the suggestion comes from, e.g. "Matched to 23 past runs · 7 steps · about 3 min
   by hand". From those runs it fills in: title, steps to reproduce (from the message), component (`Checkout`),
   labels (`safari`, `regression`), reporter, link back to the Slack thread.
4. **Ask:** the one field past runs disagree on is **priority** (sometimes P1, sometimes P2 for similar reports), so it
   asks a single question: "P1 or P2? Past checkout bugs split 50/50." It does not guess.
5. **Finish:** it shows a preview, creates the ticket after Tab, checks that the ticket number appears on screen, replies
   in the Slack thread with the link, and hands control back. Undo is available for 5 s.

**What it needs from us:**
- A Slack-like and a Jira-like page (fictional data only, like Marble's desks), or the real apps on the desktop surface
  (MAR-6 / #9).
- A small set of synthetic "past runs" (rollouts in the upstream schema) so **Recall** is learned, not hard-coded. This
  is also the gap PROBLEM.md §1a flags.
- New tracker labels and a decider for this workflow; the policy can stay as it is.

**Open questions:** build fake Slack/Jira pages in the browser, or wait for the desktop surface? How many synthetic past
runs make "matched to N runs" honest?
