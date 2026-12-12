# Demo runbook (Lychee): Slack DM → Linear issue (workspace `leash`)

Owner-requested live demo. Shaurya sends Daksh a Slack DM describing a Leash issue. The corner window opens **by
itself**: "Shaurya has sent you an issue regarding Leash, do you want to create one in Linear?" `Tab` (Create in
Linear) fills Linear's new-issue form from the message and **stops before "Create issue"**. Daksh presses it and
Lychee checks that the issue appeared. `Esc` (Not now) does nothing.

Nothing is hard-coded to Shaurya, Leash or Linear. The sender comes from the message. "Leash" comes from the Linear
workspace in the address. Lychee learned the routine and the value sources from episodes (seeded below, or real ones).

**Verified vs not.** The whole flow passes headless on local fixtures (`scripts/linear_demo_rehearse.py`: 14/14,
plus 10/10 for the fallback). The fixtures only imitate the real sites. **Real Slack's and Linear's page structure is
unverified** (this sandbox can't reach either). That's why step 5 (rehearse first) matters.

> **Demo gotchas**
> 1. A message with the same text as one already seen in that Slack tab is ignored. **Reload the Slack tab** between
>    the dry run and the take, or change the title text.
> 2. `--sender` must equal Shaurya's Slack display name exactly (case is ignored), and Slack must be at
>    `app.slack.com`.
> 3. **Any** message from Shaurya raises the Offer, so he sends only the issue message, with **Shift+Enter** between
>    lines. Wait 5 s after the Slack page loads, and don't switch channels or scroll up before the take.
> 4. If the fallback kicks in and you file real issues, **delete `events.jsonl` first** so the 5 seeded episodes
>    don't outvote the real ones. Then re-seed, or let Lychee learn from the real ones.
> 5. Messages containing "OTP", a run of 13–19 digits, or IBAN-like tokens are dropped (treated as secret).

## 1. Get the branch

macOS / Linux:
```bash
cd marble_cognition && git fetch origin && git checkout claude/linear-leash-demo && git pull
```
Windows (PowerShell):
```powershell
cd marble_cognition; git fetch origin; git checkout claude/linear-leash-demo; git pull
```

## 2. Seed the fake history (5 fictional filings)

macOS / Linux:
```bash
uv run python scripts/seed_linear_demo.py --home ~/.marble/personal --workspace leash --sender Shaurya
```
Windows:
```powershell
uv run python scripts/seed_linear_demo.py --home "$env:USERPROFILE\.marble\personal" --workspace leash --sender Shaurya
```
It prints `learned: Slack issue from Shaurya → Linear issue  support=5  steps=8  hold=Create issue`.
`--sender` must be **Shaurya's display name exactly as Slack shows it** in the DM (e.g. `"Shaurya Singh"` if that is
what Slack shows). Re-running appends again; to start over, delete `events.jsonl` in that folder first.

## 3. Optional: rehearse offline (30 s, no network)

```bash
uv run python scripts/linear_demo_rehearse.py --out rehearsal-out
uv run python scripts/linear_demo_rehearse.py --fallback --out rehearsal-out
```
Both must end with `N/N checks passed`. Screenshots are written to `rehearsal-out/`.

## 4. Start Lychee and open the two tabs

```bash
uv run --extra desktop marble
```
This starts Lychee. The command is still called `marble`, and it's the same on Windows. Lychee's data folder stays
`~/.marble/personal` (Windows: `%USERPROFILE%\.marble\personal`), so existing sign-ins are kept.

In the **Lychee Chrome** window (not your everyday Chrome):
1. Sign into Slack (`https://app.slack.com`) and open the **DM with Shaurya**. Leave it open and in view.
2. In a second tab, sign into Linear and open the `leash` workspace (`https://linear.app/leash`).
3. Click the glass dot → **What Lychee learned**. It must list **"Slack issue from Shaurya → Linear issue"**. Close it.
4. Go back to the Slack DM tab and **wait about 5 seconds** before Shaurya sends. Messages already on screen are
   history and are ignored on purpose.

## 5. Rehearse first, with 1–2 real messages (strongly recommended)

Have Shaurya send one test message (template below). Press `Tab`.
- **The form fills and the corner says "Filled 4 fields from Shaurya's message. Review and press Create."** You're
  ready. Discard that draft, or create it and delete it.
- **The corner says "…I opened the new-issue form with the title and description…"**: a target on real Linear has a
  different name than the seeded guess ("Issue title", "Add description…", "Priority", "Labels", "Create issue").
  Lychee fell back to Linear's issue-creation address (`https://linear.app/leash/new?title=…&description=…`, also an
  unverified inference). Title and description still arrive, but priority and label don't. To get all four, **file 2
  real issues by hand from 2 real Slack messages**: message arrives, then in the Linear tab you click New issue, type
  the title and description exactly as in the message, set Priority and Label, and press Create issue. Lychee learns
  the real targets from those 2 filings. That is the product working as intended. Optionally delete the seeded
  history first (`events.jsonl`) so only real filings count, then restart `marble`.

**Timing.** The live trigger doesn't depend on episodes or pauses. Lychee learns handoffs from the raw event stream
and reacts to an arriving message within about a second, even while you type. New filings are only picked up when
Lychee relearns, though, so after filing the 2 real issues in step 5, **restart `marble`** (or wait about 3 minutes)
before the demo message. Seeded history is learned at start-up.

## 6. The live demo

1. Shaurya sends the DM.
2. The corner window opens by itself: **"Shaurya has sent you an issue regarding Leash, do you want to create one in
   Linear?"**, quoting the issue title. `?` shows: "You've turned Shaurya's Slack issues into Linear issues 5 times.
   Values come from Shaurya's message."
3. `Tab` / **Create in Linear**: Lychee switches to the Linear tab and fills Title, Description, Priority and Label.
4. Corner: **"Filled 4 fields from Shaurya's message. Review and press Create."** Lychee never presses it.
5. Daksh presses **Create issue**. Corner: "Created and checked: <title>".
6. (Control) `Esc` / **Not now** on a message: nothing happens. A message from anyone else asks nothing.

The window takes keys when it has focus. If `Tab` lands in Chrome, click the corner window first or use its buttons.

## Message template for Shaurya

```
Title: <one-line issue title>
Description: <what happens, how to reproduce>
Priority: <Urgent | High | Medium | Low>
Label: <Bug | Feature | Improvement>
```
Priority and Label are optional. A plain form also works: first line = title, the rest = description.

Example (send exactly this):
```
Title: Budget alert fires twice when a call is retried
Description: When an agent call is retried after a 429, Leash sends the spend alert a second time and the dashboard counts the cost twice. Repro: set a $5 budget, force a 429, see two alerts.
Priority: High
Label: Bug
```
In Slack, use **Shift+Enter** between lines so it arrives as **one** message. Don't put passwords, card numbers or
codes in it: a message that looks like it contains one is recorded as secret and ignored.

## If something goes wrong

| Symptom | Fix |
|---|---|
| No window when the DM arrives | The DM must be the open, visible conversation in **Lychee Chrome**. Check that the sender name matches `--sender`. Lychee must not be paused. |
| Window appears but nothing fills | Look at the corner message. Run step 5 (file 2 real issues by hand). |
| Wrong workspace opens | Re-seed with `--workspace <slug from linear.app/<slug>>`. |
| Need to reset | Quit Lychee, delete `events.jsonl` and `trust.json` in the home folder, then run step 2 again. |

## Optional: Leash LLM (off by default)

Nothing in this demo calls a model. The `marble` loop doesn't import `personal/llm_assist.py` at all (checked on
this branch). That helper could route naming and ambiguity questions through Leash
(`OPENAI_BASE_URL=http://127.0.0.1:4141/v1`), but only when a caller uses it and `OPENAI_API_KEY` is set.
`MARBLE_LLM_OFF=1` forces it off. Leave it off on stage.
