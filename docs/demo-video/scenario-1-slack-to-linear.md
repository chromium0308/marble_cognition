# Scenario 1: Slack message → Linear issue

## In one sentence

Shaurya sends Daksh an issue about Leash on Slack. Within a second, Marble shows a corner prompt offering to create it in Linear. Daksh accepts, Marble fills in the new issue from the message, and Daksh presses **Create** himself.

**FACT** (Shaurya's words): *"When Daksh creates an issue for the live demo, fill in the data that I send him on Slack. The second he gets the issue, a notification in the corner: Shaurya has sent you an issue regarding Leash, do you want to create one in Linear!"*

## Who and where

| Who | Screen | App |
|---|---|---|
| Daksh (on camera, recording) | Daksh's computer | **Marble Chrome** with two tabs: Slack and Linear (workspace `leash`). The Marble glass dot sits bottom-right. |
| Shaurya (off camera) | Shaurya's own laptop or phone | Slack, sending a DM to Daksh |

## The Slack message Shaurya sends

**SUGGESTION.** Shaurya needs to confirm or edit this. It is fictional, and sent as **one** message so there is a single thing to recognise:

```
New issue for Leash 👇
Title: Budget alert fires twice when a call is retried
Description: When an agent call is retried after a 429, Leash sends the spend alert a second time and the dashboard counts the cost twice. Repro: set a $5 budget, force a 429, see two alerts.
Priority: High
Label: Bug
```

Keep the `Title:` / `Description:` / `Priority:` / `Label:` lines exactly. The fill reads its values from them. The final format is whatever `docs/DEMO_LINEAR.md` on `claude/linear-leash-demo` says, so check that doc before recording.

## What Marble shows in the corner

**FACT:** the Glass window opens bottom-right as soon as the Slack message arrives. Daksh doesn't need to do anything first.

| Element | Copy |
|---|---|
| Caption | `Next step` |
| Title | **Shaurya has sent you an issue regarding Leash. Do you want to create one in Linear?** |
| Quote (SUGGESTION) | `Budget alert fires twice when a call is retried` |
| Buttons | `Create in Linear` (Tab) · `Not now` (Esc) |
| `?` (why) | `You've turned Shaurya's Slack issues into Linear issues 2 times. Values come from his message.` (SUGGESTION) |

The title wording is Shaurya's. The SUGGESTION only swaps his "!" for a "?", because it's a question. This is an **Offer**, not a **Do**: creating an issue publishes it, so Marble always leaves that last button to a person.

## What gets filled

After Daksh presses Tab or `Create in Linear`, Marble switches to the Linear tab, opens **New issue** in the `leash` team and fills in:

| Linear field | Value | Taken from |
|---|---|---|
| Title | Budget alert fires twice when a call is retried | `Title:` line of Shaurya's message |
| Description | the `Description:` text | `Description:` line |
| Priority | High | `Priority:` line |
| Label | Bug | `Label:` line |

**SUGGESTION:** Marble does not fill Assignee, Project or Cycle. That keeps the shot short and avoids picking the wrong person.

Then Marble **stops** and the corner shows `Filled 4 fields from Shaurya's message. Review and press Create.` **Daksh presses Create.** Hold on the created issue (e.g. `LEA-…`) for 2 seconds.

## How Marble "knows" this routine

Marble only offers routines it has seen at least twice (`docs/PERSONAL.md`). Before recording, the seed script `scripts/seed_linear_demo.py` (on `claude/linear-leash-demo`) gives the demo profile two earlier fictional examples of "Slack issue from Shaurya → new Linear issue". In the video we prove this with one quick shot of **What Marble learned**, which lists that routine, seen 2 times.

## Rules for the take

- Daksh does **not** touch the keyboard or mouse between the Slack message arriving and the corner prompt appearing. Any click or keystroke counts as "user is busy" and stops Marble.
- If the prompt doesn't appear within about 4 s, cut and do a new take. See the fallback in [shot-list.md](shot-list.md).
