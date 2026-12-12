# Instructions for AI agents in this repo

> **📌 PINNED NORTH STAR (owner, read first, wins over everything else): [`docs/NORTH_STAR.md`](docs/NORTH_STAR.md).**
> Lychee **notices** work that can be autocompleted or done while the user is idle → **Leash** optimises tokens and picks
> the model per task → a **light GPT model** (hackathon OpenAI key, through Leash) autocompletes → Lychee opens a
> **pull request** showing what it did, and the user **merges** it into their **main** flow of work (git-style).
> **An LLM connection through Leash is REQUIRED, not optional.**

Follow the framework ([`framework/PRINCIPLES.md`](framework/PRINCIPLES.md), [`framework/standards/`](framework/standards/),
[`framework/playbooks/hackathons.md`](framework/playbooks/hackathons.md), [`framework/playbooks/ai-agents.md`](framework/playbooks/ai-agents.md)).
Project rules below override it only where stated.

## Before you start
- Read `PROBLEM.md`, `PREFLIGHT.md`, `STATE.md`, `CLAIMS.md` and `LEDGER.md`. If your work overlaps a live claim or a closed ledger row, don't start: ask.
- Append your claim to `CLAIMS.md` and push it before writing code.

## Always
- Pre-register tests; paired controls; log every result (negative ones too) in `LEDGER.md`.
- md5 on every file you claim; label facts vs inference.
- Results, blockers and decisions only, in issue #1. Decisions go to chromium0308 with options, a recommendation and a deadline.
- Never review your own work. Never submit, post publicly, spend money or widen access without chromium0308.
- **Feature freeze 20:00 Europe/Berlin (19:00 UTC), Sat 12 Dec 2026.** After it the main agent merges bug fixes only,
  each still backtested. Anything not merged and green by 20:00 is cut (cut order: `docs/LEARN_THE_RULE.md` §11).
- **API spend:** $75 of OpenAI credit, shared by everything. Log spend in `LEDGER.md` after each batch; **stop and ask
  chromium0308 once total spend passes $50.** Never loop API calls unattended.
- Never put secrets in git, issues, logs or chat. `OPENAI_API_KEY` lives only in a git-ignored `.env`.
- Don't poll; wait with background commands. Keep a next check-in scheduled and `STATE.md` current.

## How work gets merged (`docs/LEARN_THE_RULE.md` §9b)
- **Roles from 2026-12-12 20:30 UTC (owner's decision):** Daksh (Daksh24v, with Daksh's Claude orchestrator) is the
  **main agent**. Chromium's Claude session no longer merges: it runs Claude builders and Claude backtesters for Daksh.
  Codex is retired; its backtester and builder roles are taken by Claude agents.
- **Builders** (Claude, one per lane): issue → claim → own branch (`claude/<lane>`) →
  self-check → non-draft PR with the 9b template (`Closes #n`). Opening the PR asks "is this done?". Never merge,
  review or run the official backtest on their own PR.
- **Backtester** (a Claude agent that did not build the PR; was Codex): runs every gate in `gates.tsv` plus the full test suite on the PR merged onto current `main`,
  posts the 9b backtest report as a PR comment. Facts only; never edits the PR.
- **Main agent** (Daksh / Daksh's Claude orchestrator; was "chromium" until 20:30 UTC): reads the issue, the diff and the backtest report, then
  merges, requests changes or closes. Never merges without a report on the latest commit; builds nothing itself.
- **Owner** (chromium0308): final say, can veto any merge; decides spend, submission and access.

## Learned by default (`docs/LEARN_THE_RULE.md` §2b)
- **If a behaviour can be learned from demonstrations or feedback, it must be learned, not written.** Decision logic
  lives in `learn/`; anything else hand-written needs the owner's OK.
- Hand-written on purpose, and only these: (1) **guardrails** in `guardrails.py` (they can only turn an action into a
  question, never pick a branch); (2) the **product invariants** below; (3) **perception** (`dates.py`, money parsing);
  (4) the **rule language and verifier** (`learn/rules.py`, `learn/verify.py`).

## Project
- **Who does what:** `docs/TEAM.md`. Design: `docs/DESIGN.md`. Learning brief (newest, wins on conflict):
  [`docs/LEARN_THE_RULE.md`](docs/LEARN_THE_RULE.md). Codex brief: `docs/CODEX_BRIEF.md`.
- **Builders must not read `evals/holdout/`.** It's the generalisation test; backtesters run the gates on it but never
  open, print or copy its files.
- **Goal:** a computer-use agent that lives on the desktop or in the browser, anticipates the next step of a knowledge-work
  task, and **knows when to help and when to stay quiet**. Judged, not auto-scored. See `PROBLEM.md`.
- **Deadline:** 23:59 Europe/Berlin, Sat 12 Dec 2026 (**22:59 UTC**); submit by 23:00. Judging criteria: still
  `open` in `docs/RULES.md`.
- **Layout:**
  - `PROBLEM.md`: the challenge explained
  - `docs/RULES.md`: organisers' rules, quoted exactly
  - `upstream/make-it-hackathon/`: Marble's challenge repo (git submodule, **read-only**: copy starters out, never edit in place)
  - `framework/`: vendored working standard (source: github.com/Lukallo/framework @ 299422a)
  - `src/`: our code
  - `evals/`: replay checks against the sample traces (our local "scorer")
  - root `PREFLIGHT.md`, `STATE.md`, `CLAIMS.md`, `LEDGER.md`, `QUEUE.md`, `gates.tsv`: coordination files
- **Project-specific rules:**
  - Fictional or synthetic data only. Live mode sends screenshots to OpenAI. New traces must pass `upstream/make-it-hackathon/scripts/validate.py`'s schema.
  - The agent pauses before any write, asks at branch points, scopes each instruction to the current case, and verifies on screen. These are product requirements, not just safety.
  - Local "scorer" = replay every sample rollout (invoice demo-01/02, purchase P-101..P-104) and check the agent picks the same branch / receipt. Build it before ranking ideas (Principle 1).
  - Run Python with `uv run`; pin dependencies with inline script metadata or `pyproject.toml`.
