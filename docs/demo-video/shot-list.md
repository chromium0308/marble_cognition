# Shot list (~3:00)

Recorded on Daksh's computer. Screen recording of the whole display so the bottom-right Glass corner is always in frame. Shaurya sends Slack messages from his own device, off camera.

| Time | Shot | Who does what | Screen | What Marble shows |
|---|---|---|---|---|
| 0:00–0:15 | **Intro** | Voice-over over the desktop: Marble Chrome open, glass dot bottom-right. | Desktop | Dot only |
| 0:15–0:25 | **Learned** | Daksh clicks the dot → **What Marble learned**. | Glass panel | Routine "Slack issue from Shaurya → Linear issue", seen 2 times |
| 0:25–0:40 | **S1: message arrives** | Daksh sits on the Slack tab, hands off. Shaurya sends the message (see scenario 1). | Slack DM | Nothing yet |
| 0:40–0:55 | **S1: corner prompt** | Daksh reads it. Optionally presses `?` for 3 s. | Slack + corner | *Shaurya has sent you an issue regarding Leash. Do you want to create one in Linear?* |
| 0:55–1:25 | **S1: fill** | Daksh presses Tab. Hands off. | Linear → New issue (`leash`) | Fields fill one by one: Title, Description, Priority High, Label Bug. Then `Filled 4 fields… press Create.` |
| 1:25–1:40 | **S1: Create** | Daksh checks the issue and **presses Create**. | Linear issue page | Corner closes |
| 1:40–2:40 | **Scenario 2** | OPEN: see [scenario-2.md](scenario-2.md). Option A: reply offer in Slack, Daksh presses Enter. Option B: typing → quiet → Do → Undo. | Slack (+ Linear for B) | Offer (A) / Done + Undo, trust back to Offer (B) |
| 2:40–3:00 | **Close** | Voice-over over the created issue and the Slack thread. | Split or cut | Dot |

Narration lines (SUGGESTION):
- 0:00 "Marble watches how I work in my browser and notices what I repeat. It only learns from me, and nothing leaves this laptop."
- 0:40 "Shaurya just sent me a bug. Marble recognises it: I always file these in Linear, so it offers."
- 0:55 "It fills in every field from his message: title, description, priority, label."
- 1:25 "But it never presses Create for me. That's my call."
- 2:40 "It learns from you, offers at the right moment, and leaves the decisions to you."

## Recording checklist

- [ ] Latest build with `claude/linear-leash-demo` merged into the branch we record from. Marble runs with `uv run --extra desktop marble`.
- [ ] Use a fresh `--home` folder, then run `scripts/seed_linear_demo.py` (fictional data only).
- [ ] Logged into Slack and Linear (`leash`) **inside Marble Chrome**, not everyday Chrome.
- [ ] `scripts/linear_demo_rehearse.py` passes offline before going live.
- [ ] One full dry run with Shaurya actually sending the message.
- [ ] Notifications from other apps off (Do Not Disturb). Only fictional issues visible in the `leash` sidebar.
- [ ] Screen recorder captures the full display at 1080p+. Cursor is visible.
- [ ] Shaurya has the exact message ready to paste. **Confirm the final message text.**
- [ ] No API keys, tokens or real customer data anywhere on screen.
- [ ] If any shot teaches a routine live (e.g. scenario 2 seeding on camera), do each repetition in a **new tab (Ctrl+T)**. Repeats in the same tab within 90 s count as one episode and are never learned. Use a build that includes PR #89, otherwise Marble may stay silent on the third run. Scenario 1 uses seeded episodes, so it isn't affected.

## Fallback plan

| If… | Then |
|---|---|
| The corner prompt doesn't appear within ~4 s | Cut. Check Daksh didn't touch input. Send the message again (second take). |
| A field fills wrong or is skipped | Keep the take if Daksh fixes it by hand (it's honest), or re-take. Never edit the video to fake a fill. |
| Live Slack perception is broken at the deadline | Record the offline rehearsal (`scripts/linear_demo_rehearse.py`) and say "replaying Shaurya's message" in the voice-over. |
| Scenario 2 isn't ready | Use 1:40–2:40 for a longer scenario 1: open `?`, show the learned panel, press **Forget** on an unrelated routine. Then close. |
| Running past 3:00 | Drop the 0:15 learned shot, and trim the fill to the first and last field. |
