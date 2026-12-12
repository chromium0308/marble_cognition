# Lychee: shared contract for the overnight lanes

**Lychee** (like the fruit) learns a back-office task live from **one demonstration** and offers to finish it the next
time. Demo: a bug report in a Slack-like channel → a ticket in a Jira-like tracker → a reply in Slack with the link.
Deck steps (PROBLEM.md §1a on `docs/marble-deck`): **Notice** (stay quiet while you work, offer at a pause), **Recall**
("Matched to N past runs", fields filled from the message), **Ask** (priority, where past runs disagree), **Finish**
(preview → file → reply → verify on screen → 5 s undo).

Base branch `lychee`. Each lane: branch `lychee-<topic>` (not `lychee/<topic>`: git cannot hold both `lychee` and `lychee/x`), **draft PR into `lychee`** (never `main`). Fictional data only.
Do **not** edit files that PR #20 touches: `tracker.py`, `decider.py`, `policy.py`, `browser/*` (import them, never edit).
New code lives in `src/marble_cognition/lychee/` (+ `tests/test_lychee_*.py`, `macos/`, `docs/lychee/`, `data/lychee/`).

## 1. Desks (lane `lychee-desks`)
Static offline HTML, no network, no external fonts/scripts. Path: `src/marble_cognition/lychee-desks/`.

### `slack.html` (workspace "Northwind", channel `#bugs`)
- Seed: 3–4 fictional messages already in the channel (one is a bug report, others chatter). A queue of further
  messages (at least 2 bug reports + 1 non-bug) is delivered by `window.__slack.deliverNext()` or the small header button
  **"Deliver next message"** (presenter's clicker).
- Each message: `<article class="msg" data-msg-id="M-<n>" data-permalink="https://northwind.slack.test/archives/bugs/p<n>">`
  with `.msg-author`, `.msg-time`, `.msg-text`. Buttons inside: **"Open thread M-<n>"** (opens the thread pane) and
  **"Copy link M-<n>"** (writes the permalink into `window.__slack.clipboard` and shows "Link copied").
- Thread pane: `#thread` showing the message, its replies (`.reply`), a textarea labelled **"Reply"** and a button
  **"Send reply"**. Each sent reply has a button **"Delete reply R-<n>"** (for undo).
- JS API (for tests and the runtime to *read*; actions go through the UI): `window.__slack = { messages(), replies(msgId),
  deliverNext(), post({author, text}) -> msgId, openThreadId(), clipboard }`.

### `jira.html` (project "SHOP", tracker "Northwind Issues")
- Issue list `#issues` (2–3 seeded fictional issues SHOP-98..100, rows `tr[data-key]`, each with a **"Delete SHOP-<n>"**
  button), and a **"Create issue"** button that opens the form `#create-form`.
- Form fields, each a real `<label for>`: **Summary** `#summary` (input), **Steps to reproduce** `#steps` (textarea),
  **Component** `#component` (select: Checkout, Search, Accounts, Payments, Notifications), **Labels** `#labels` (input,
  comma-separated), **Priority** `#priority` (select: "" placeholder, P1, P2, P3, P4), **Slack link** `#link` (input).
  Buttons **"Create"** and **"Cancel"**. Create without Summary shows an inline error and creates nothing.
- On Create: new key `SHOP-<n>` (101, 102, …), toast `#toast` with text `Created SHOP-<n>` and the issue URL
  `https://northwind.jira.test/browse/SHOP-<n>`, a new row in `#issues`.
- JS API: `window.__jira = { issues(), lastCreated() }` (read only).

## 2. Events, workflow and rollouts (lane `lychee-recorder`)
Workflow id **`slack-bug-to-jira`**, stored at `data/lychee/slack-bug-to-jira/workflow.json` (upstream schema):
nodes `read` "Read bug report in Slack", `open` "Open Create issue in Jira", `fill` "Fill ticket fields",
`priority` "Choose priority", `create` "Create issue", `reply` "Reply in Slack with the link"; edges linear, with
`fill → priority` marked `"condition": null` (the judgment step).

Live event (what the overlay sends, per page): `{"app": "slack"|"jira", "t_ms": epoch ms, "type":
"click"|"type"|"select"|"focus"|"blur"|"observe", "target": accessible label, "value": str|None, "x", "y",
"msg_id": "M-n"|None}`. A rollout (`data/lychee/slack-bug-to-jira/rollouts/<rollout_id>.json`) is the upstream shape
(`version, workflow_id, rollout_id, provenance, viewport, recording: null, events[{t_ms (from 0), type, node_id,
target, x, y}]`) plus extra keys the upstream validator ignores: per event `app`, `value`; top level `source`
(the Slack message) and `result` (ticket key + fields). It **must pass** `upstream/make-it-hackathon/scripts/validate.py`
(run it against a temp copy laid out as `<tmp>/scripts/validate.py` + `<tmp>/data/<wid>/...`; never edit upstream).

Seed past runs (synthetic, committed): 4 rollouts `seed-01..04` on different fictional bug reports; priority split 2×P1
/ 2×P2 for checkout-like bugs so Recall has something to disagree on. Live runs go to `out/lychee/` (git-ignored).

### Recipe (`lychee/recipe.py`, JSON, one per demonstration)
```json
{"version": 1, "recipe_id": "<rollout_id>", "workflow_id": "slack-bug-to-jira", "provenance": "synthetic|live",
 "source": {"msg_id": "M-2", "author": "…", "text": "…", "permalink": "https://northwind.slack.test/…"},
 "fields": {"summary": "…", "steps": "…", "component": "Checkout", "labels": ["safari", "regression"],
            "priority": "P2", "link": "https://northwind.slack.test/…"},
 "ticket": "SHOP-101", "reply": "Filed SHOP-101: https://northwind.jira.test/browse/SHOP-101",
 "steps": [{"app": "slack", "type": "click", "target": "Open thread M-2"}, …], "duration_ms": 41000}
```
API: `Recipe.from_rollout(dict)`, `Recipe.to_json()`, `RecipeStore(dirs).all()`, `Recorder.feed(event) -> Recipe|None`
(returns a recipe when a run completes: message opened → issue created → reply sent with the key).

## 3. Matcher / Recall (lane `lychee-matcher`)
`match(message: dict, recipes: list[Recipe]) -> Match | None` (pure, no I/O). `None` when the message is not this
task (chatter, no bug signal) or there are no recipes. `Match` has: `recipe_ids`, `n_runs`, `n_steps`,
`est_manual_s` (median duration), `confidence` (0..1), `fields: dict[str, Fill]` with `Fill(value, how, evidence)`
where `how ∈ {"from_message", "learned_constant", "learned_keyword", "link"}`, and `asks: list[Ask]` with
`Ask(field, options, question, counts)`. A field whose recorded values disagree across matched runs and that the
message doesn't explain becomes an **Ask**, never a guess (e.g. `"P1 or P2? Your 4 past checkout bugs split 2–2."`).
With one run, a field seen once that isn't explained by the message is also an Ask. Learning is from recipes only
(no hard-coded component table); keep it deterministic. `match.headline` = `"Matched to 5 past runs · 6 steps · about
3 min by hand"`.

## 4. Runtime, overlay, executor, CLI (lane `lychee-wiring`)
`uv run lychee` opens both desks (headed, offline Playwright, Chrome), installs a new `lychee/overlay.js` (copy ideas
from `browser/overlay.js`, don't edit it), records the first manual run as a recipe, then on a new matching message
offers at a pause using `marble_cognition.policy.QuietPolicy` (imported). Nothing is written without an explicit accept,
and **each write has its own confirmation**. An accept (Tab or a card button) names the card it was given on (`stage`: `offer`, `preview` or `reply`); the runtime ignores one that does not match the current stage, so a double-click or held Tab cannot confirm the next card. Before Create, the executor reads Component and Priority back and refuses (no ticket) if they differ:

1. **Offer** (at a pause, never while the person types). Tab (or the **Review** button) accepts, Esc (or **Dismiss**) dismisses,
   `?` shows why (**Ctrl+/** works inside a text field, where `?` would type).
2. **Asks**, one at a time, never a guess: where past runs disagree or a field was seen once, the card asks and each option
   is a key (1-9) and a button. *Labels* ("Add label 'regression'? 1 of your 2 past runs with this wording had it." with the
   options "firefox, regression" / "firefox" / "(no labels)"; labels named in the message are kept in every option),
   then *priority* ("P1 or P2? Your 3 past checkout bugs split 2-1."), then *component* when its past values disagree.
3. **Preview** of every field and of the reply text. **Tab (or File it) files the Jira ticket only**: it drives the UI, then
   verifies the toast and the row on screen. Nothing goes to Slack yet.
4. **Reply card**: "Filed SHOP-n. Reply in thread M-n?" shows the exact text. **A second Tab (or Send the reply) sends it**
   in the Slack thread and verifies it. **Esc (or Skip the reply) skips the reply**: the ticket stays filed, no reply is
   written, and the card says "Filed SHOP-n · reply skipped" (no "Done in" claim).
5. **Undo (5 s)** after the verified write: `u` / Ctrl+Z outside text fields, or the clickable **Undo** button anywhere.
   It deletes the reply (if one was sent), then the issue, through their Delete buttons.

**The person's caret is never touched.** Lychee does not move or blur the focus (the desk puts the caret in Reply when a
thread opens). Its keys (Tab, 1-9, `u`, `?`) act only when no text control is focused; otherwise they type or move the
caret as in any page, and the card says "click outside it, then press the key, or use the buttons". Every step has a
clickable button, which works with the caret in a field and leaves it there. Esc and Ctrl+/ never type. The card sits where
it does not cover the message being filed (beside or over the thread pane, or just above/below the message).

Safety checks at write time: nothing is filed over the person's work (typed text in the Jira form, a Component or
Priority other than the form's default, or an unsent draft in that message's thread); opening another thread cancels the
flow (preview) or skips the reply (reply card), even when "Open thread" and Tab arrive in the same batch; the message text
is re-checked against the preview. If the reply step fails after the ticket exists, the key is kept, the message is marked
filed (never re-offered), and Undo is offered.

`uv run lychee --smoke` runs the whole story headless and exits 0/1 (13 steps, incl. typing in Reply after the offer
paints). Flags: `--fresh` (ignore seed runs), `--status-file PATH`, `--headless`, `--out DIR`.

### Process control
SIGTERM / SIGINT only set a flag (installed first thing in `main()`, before the slow imports and the browser launch); the loop
closes the browser, writes `running: false` and exits 0, also when the signal arrives during startup. If the menu bar sets
`LYCHEE_PARENT_PID`, Lychee exits when that process is gone (a liveness check that never signals: `os.kill(pid, 0)` on POSIX,
`OpenProcess`/`GetExitCodeProcess` on Windows). Signals are POSIX-only: on Windows the tests that send SIGTERM are skipped.

### Status file (for the menu bar)
Default `out/lychee/status.json` (`--status-file PATH`), written atomically (tmp file + replace) on every change **and at
least every 1.5 s** (heartbeat: the menu bar treats an `updated` older than 10 s as stale; filing also writes progress):
`{"running": true, "pid": 123, "mode": "silent|offer|ask", "reason": "Quiet: you typed 0.8 s ago",
"matched_runs": 5, "recipes": 5, "updated": "2026-12-12T03:04:05Z"}`; on exit (also an interrupted startup) `running: false`.
`mode` is `ask` while a question is open, `offer` for an offer, the preview and the reply card (a flow the person
accepted), and `silent` otherwise; `hint` is reserved and never emitted. `recipes` is the number of runs Lychee knows.

## 5. Menu bar (lane `lychee-menubar`)
`macos/LycheeMenuBar/` SwiftUI `MenuBarExtra` (Swift package, `swift build`), title "Lychee". Toggle On starts
`uv run lychee` in the repo (path from env `LYCHEE_REPO` or the package's location), Off sends SIGTERM. Shows mode
and last reason from the status file. Launch instructions in `macos/LycheeMenuBar/README.md`.

## 6. Runbook (lane `lychee-runbook`)
`docs/lychee/RUNBOOK.md`: a 3-minute "learn it live" script + fallback screenshots in `docs/lychee/screens/`.
