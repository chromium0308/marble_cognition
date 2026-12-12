# Shot list (~2:00, one scenario)

**FACT:** the video has one scenario only, Slack → Linear (Shaurya's call, because of time). There is no scenario 2.

Recorded on Daksh's computer. Record the whole display so the bottom-right Glass corner is always in frame. Shaurya sends the Slack message from his own device, off camera.

| Time | Shot | Who does what | Screen | What Lychee shows |
|---|---|---|---|---|
| 0:00–0:15 | **Intro** | Voice-over over the desktop: Lychee Chrome open, glass dot bottom-right. | Desktop | Dot only |
| 0:15–0:30 | **Learned** | Daksh clicks the dot → **What Lychee learned**, then closes it. | Glass panel | Routine "Slack issue from Shaurya → Linear issue", seen 2 times |
| 0:30–0:45 | **Message arrives** | Daksh sits on the Slack tab, hands off. Shaurya sends the message (see scenario 1). | Slack DM | Nothing yet |
| 0:45–1:05 | **Corner prompt** | Daksh reads it, presses `?` for ~3 s, then closes the `?` view. | Slack + corner | *Shaurya has sent you an issue regarding Leash. Do you want to create one in Linear?* + the why text |
| 1:05–1:35 | **Fill** | Daksh presses Tab. Hands off. | Linear → New issue (`leash`) | Fields fill one by one: Title, Description, Priority High, Label Bug. Then `Filled 4 fields… press Create.` |
| 1:35–1:50 | **Create** | Daksh checks the issue and **presses Create**. Hold 2 s on the created issue. | Linear issue page | Corner closes |
| 1:50–2:05 | **Close** | Voice-over over the created issue. | Linear | Dot |

Narration lines (SUGGESTION):
- 0:00 "Lychee watches how I work in my browser and notices what I repeat. It only learns from me, and nothing leaves this laptop."
- 0:15 "It has seen me turn Shaurya's Slack bugs into Linear issues twice."
- 0:45 "Shaurya just sent me a bug. Lychee recognises it and offers, the second it arrives."
- 1:05 "It fills in every field from his message: title, description, priority, label."
- 1:35 "But it never presses Create for me. That's my call."
- 1:50 "It learns from you, offers at the right moment, and leaves the decisions to you."

## Recording checklist

- [ ] Latest build with `claude/linear-leash-demo` merged into the branch we record from. Run `uv run --extra desktop marble` (starts Lychee).
- [ ] Use a fresh `--home` folder, then run `scripts/seed_linear_demo.py` (fictional data only).
- [ ] Logged into Slack and Linear (`leash`) **inside Lychee Chrome**, not everyday Chrome.
- [ ] `scripts/linear_demo_rehearse.py` passes offline before going live.
- [ ] One full dry run with Shaurya actually sending the message.
- [ ] Notifications from other apps off (Do Not Disturb). Only fictional issues visible in the `leash` sidebar.
- [ ] Screen recorder captures the full display at 1080p+. Cursor is visible.
- [ ] Shaurya has the exact message ready to paste. **Confirm the final message text.**
- [ ] No API keys, tokens or real customer data anywhere on screen.
- [ ] On-screen text says **Lychee**, not Marble: the "What Lychee learned" panel title and button (currently "What Marble learned" in `src/marble_cognition/desktop/ui/renderer.js`), and the browser window name. Check this in the dry run.
- [ ] If any shot teaches a routine live, do each repetition in a **new tab (Ctrl+T)**. Repeats in the same tab within 90 s count as one episode and are never learned. Use a build that includes PR #89, otherwise Lychee may stay silent on the third run. Scenario 1 uses seeded episodes, so it isn't affected.

## Fallback plan

| If… | Then |
|---|---|
| The corner prompt doesn't appear within ~4 s | Cut. Check Daksh didn't touch input. Send the message again (second take). |
| A field fills wrong or is skipped | Keep the take if Daksh fixes it by hand (it's honest), or re-take. Never edit the video to fake a fill. |
| Live Slack perception is broken at the deadline | Record the offline rehearsal (`scripts/linear_demo_rehearse.py`) and say "replaying Shaurya's message" in the voice-over. |
| The take runs long | Trim the intro and the `?` shot. Keep the full fill and Daksh pressing Create. |
