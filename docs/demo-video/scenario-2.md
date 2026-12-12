# Scenario 2: OPEN, Shaurya to choose

Both options are **SUGGESTIONS**. They follow straight on from scenario 1, so the video tells one story: *an issue arrives, it gets filed, the reporter is told.*

## Option A: close the loop in Slack (Offer)

Right after Daksh presses Create in Linear, he goes back to the Slack DM with Shaurya and pauses. Marble offers:

> **Reply to Shaurya with the issue?** `Filed as LEA-123: Budget alert fires twice when a call is retried`

Daksh presses Tab and Marble types the reply into the message box. **Daksh presses Enter himself**, because sending is something Marble never does on its own.

- **Shows:** a second learned routine on a second site; a value carried across apps (the issue ID from Linear goes into Slack); risky steps (send) stop at Offer.
- **New code (probably):** perception of the just-created Linear issue ID, plus Slack composer fill with value provenance from the Linear page. To be confirmed against `claude/linear-leash-demo` before a builder is assigned.

## Option B: waits while you type, then Do + Undo

Daksh writes his own Slack reply to Shaurya. **While he types, Marble shows nothing.** When he stops, Marble just does a trusted, non-risky step (for example, adding the `:eyes:` reaction or setting the new Linear issue's status to `In Progress`). The corner shows `Done` with a 5-second **Undo**. Daksh presses Undo once, and the `?` panel shows the routine moving from Do back to Offer.

- **Shows:** staying quiet while you type; Ask→Offer→Do trust; Undo, and trust going down after it.
- **New code:** likely none for the trust and Undo parts, which already exist in Personal. The routine has to be seeded at Do (three approvals in a row) before recording.

**Agent's pick: A.** It's the natural ending to scenario 1, and the "it won't press Send for you" line is a strong close. B is the safer choice if there's no time for new code.
