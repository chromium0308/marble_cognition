# Jury demo (13 Dec): Slack → Linear as a pull request

**FACT** (owner, `docs/NORTH_STAR.md`, PR #94): tonight's submission video stays as planned in [shot-list.md](shot-list.md). For tomorrow's live jury demo, the same Slack → Linear moment is framed in the north-star language:

- **Lychee notices.** It spots work it can autocomplete.
- **Leash optimises.** It cuts tokens and picks the model for the task.
- **A light GPT model** writes the autocompletion.
- **Lychee opens a pull request.** The user **merges** it into their main flow of work.

An LLM connection is required. The demo must show the tokens and the model Leash picked.

## The beat

Same setup and same Slack message as [scenario 1](scenario-1-slack-to-linear.md). Shaurya sends it, and Daksh keeps his hands off.

| Step | What happens | On screen |
|---|---|---|
| 1. Notice | The Slack message arrives. Lychee recognises the learned routine "Shaurya's Slack issue → Linear issue". | Slack DM |
| 2. Leash + light GPT | Lychee sends the message through Leash. Leash picks the model and the light GPT model turns the message into Linear fields. | Corner: a short "working" state (SUGGESTION) |
| 3. Pull request | The corner opens as a pull request. | See the card below |
| 4. Merge | Daksh presses **Merge** (Tab). Lychee fills the Linear new-issue form. | Linear → New issue (`leash`) |
| 5. Create | **Daksh presses Create.** | The created issue |

## The pull-request card

| Element | Copy |
|---|---|
| Title | **Lychee opened a pull request to create it in Linear: Merge?** (FACT, owner's wording via chromium) |
| Subtitle (SUGGESTION) | `From Shaurya's Slack message about Leash` |
| Diff (SUGGESTION, the North Star's "field: before → after") | `Title: (empty) → Budget alert fires twice when a call is retried`<br>`Description: (empty) → When an agent call is retried after a 429, …`<br>`Priority: No priority → High`<br>`Label: (none) → Bug` |
| Leash line (FACT that it's shown; layout is a SUGGESTION) | `Leash · model: <the model Leash picked> · <N> tokens` |
| Buttons | **Merge** (Tab) · **Close** (Esc) |

The model name and token count come from **Leash's live response**. Never type them into a script or a slide.

**SUGGESTION:** Merge fills the form, and Daksh still presses Linear's Create himself. That keeps the North Star rule that nothing is published without the user. If the owner wants Merge to create the issue directly, change step 5.

## Narration (SUGGESTION)

- "Shaurya just sent me a bug on Slack. Lychee has seen me file these in Linear before, so it notices it can do this one for me."
- "It goes through Leash. Leash cut the prompt to *N* tokens and picked *this model* for the job."
- "Lychee shows me what it would do, like a pull request: every field, before and after. I merge it into my work…"
- "…and I still press Create. Nothing goes out without me."

## Before the jury

- [ ] Leash running with the hackathon key, kept only in the git-ignored `.env`, never on screen. The LLM ladder is on by default.
- [ ] Do one live run, then check the token and model line shows real Leash output. Log the spend in LEDGER.
- [ ] If Lychee isn't connected to the LLM, it must **say so visibly** (North Star rule). Don't demo a fake connection. Fallback: show the submission video's beat and say plainly that the LLM step is offline.
- [ ] On-screen text says Lychee, not Marble (see the checklist in [shot-list.md](shot-list.md)).
- [ ] Pull-request card built? The pull-request card, the Leash model/token line and the "Not connected to Leash" state are owned by the builder on `claude/lychee-llm-ladder`. Check that branch has landed before the demo.

**OPEN:** how long the jury slot is, and whether Shaurya or Daksh narrates.
