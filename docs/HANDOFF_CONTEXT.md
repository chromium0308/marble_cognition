# Handoff context: unpushed work from the old Chromium session

Collected by Conny (context-intake session) from chromium0308, 12 Dec 2026.
FACT = user said it or verified on GitHub. INFERENCE = my reading.

> Naming (FACT, owner correction): the product is called **Lychee**. Marble is the company that ran the challenge. Notes 1–3 below say "Marble" for the product; read it as Lychee. Code identifiers (`marble` command, `marble_cognition` package) are unchanged.

## Note 1 (≈21:30 UTC): status of the last Chromium/Omen threads

Source: user pasted the old Omen/Chromium chat log (15:25–20:42 local).

### Landed on main (FACT, verified)
- Marble Personal: contracts 7a9d3f2, A capture #80, B learner #83 (e952b0a), C app #82 (4d7b5df), D4 llm_assist #81 (b960d39).
- #82 was squash-merged from head d5723b5 of `t3/marble-personal-app-build`, so the Gmail/Slack/Linear demo fixes ARE on main:
  - 56192d2 abstain on fragment routes until a user action anchors the case (Gmail inbox vs thread look identical)
  - f983747 require confirmation for Enter in message composers (Slack auto-send)
  - 4306281 require an Undo path before automatic Chrome actions (Slack/Linear no-Undo actions could earn Do)
- Marble Glass #76 (a2faea4) and lychee + rounded corners #79 (dad6ad2). Trade-off: no blur on Windows, dense plum fill.
- Holdout #59 (diagnostic only; G-learn-4 fails 2/6), live learner #78 ($0.065 spent).

### NOT pushed: "attach to the Chrome you already have open" (FACT)
- User request at 20:42 local: "The current build can't attach to the Chrome window you already have open -> fix this. I want it to start running when I leave any work unfinished in chrome."
- Branch `omen/personal-attach-chrome` has ONLY the claim commit 35679cf (CLAIMS.md + LEDGER.md). No implementation was pushed.
- Claimed scope: "Personal explicit Chrome attach; app.py, capture.py, new scoped connection tests, dependencies and runbook" (Omen Slack builder, 19:44 UTC).
- Planned acceptance (LEDGER row Personal-Chrome-attach, SHA-18): disposable Chrome tests; denied origins get no hooks/history; new allowed tabs learn; quit disconnects but leaves Chrome and tabs alive; dedicated-profile baseline still works.
- INFERENCE: this is the main lost work. Current main opens a separate Marble Chrome profile (Chrome blocks automating the everyday profile); attaching likely means launching/using Chrome with a remote-debugging port and `connect_over_cdp`, scoped to allowed origins.

### Other context (FACT from the log)
- Linear: SHA-18 = Marble Personal (watch my own Chrome work). SHA-16 Done. SHA-8 = Daksh D1b classifier data. SHA-9 = L10 (#70 blocked on #54; 56 failing tests when merged with main).
- Leash: Leash Local on port 4141, `OPENAI_BASE_URL=http://127.0.0.1:4141/v1`, via shared `llm.py`. Reviewer said browser labels can still carry private text, so llm_assist stays disconnected from real Chrome (see also open PR #86 redaction).
- User will do the demo personally with Gmail, Slack and Linear in Chrome; priority is "a working product", not the Alex/Sam desk demo.
- Recording pin 4325850 (old in-page overlay) predates Marble Glass; moving it was offered, not decided.
- Open now: #84 Linear editors (Daksh), #85 Option+L act-now, #86 redaction, #87 submission draft, plus #70, #54, #36, #22.

## Note 2 (≈20:27 UTC): attach decisions

- FACT: the user is on Windows, with checkouts at `C:\Users\shaur\marble_cognition` and `C:\Users\shaur\marble_glass_try`.
- FACT (the user told the Chromium session): attach uses port 9222. The dedicated Marble Chrome profile stays the default, and attach is opt-in with `--attach`.
- FACT: the Chromium orchestrator is rebuilding attach on `claude/personal-attach-chrome` with connect_over_cdp. The builder stops at 21:30 UTC.
- OPEN: which sites Marble may watch. Until the user answers, the builder uses the existing deny_origins.

## Note 3: allowed sites

- FACT (user): Marble may watch "everything on a chrome tab", so there's no allowlist.
- INFERENCE: keep the existing deny_origins and secret-field redaction as safety floors, since the user didn't ask to remove them.

## Note 4 (≈22:23 UTC): north star

- FACT (from the Chromium orchestrator): the owner's north star is pinned in PR #94 (`docs/NORTH_STAR.md`). Lychee notices; Leash optimises and picks the model; a light GPT model autocompletes; the user merges Lychee's "pull request" into their main flow. An LLM connection is required. Use this as the frame for any further context.
