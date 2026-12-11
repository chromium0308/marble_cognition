# Instructions for AI agents in this repo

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
- Never put secrets in git, issues, logs or chat. `OPENAI_API_KEY` lives only in a git-ignored `.env`.
- Don't poll; wait with background commands. Keep a next check-in scheduled and `STATE.md` current.

## Project
- **Who does what:** `docs/TEAM.md`. Design: `docs/DESIGN.md`. Codex brief: `docs/CODEX_BRIEF.md`.
- **Claude builders must not read `evals/holdout/`.** It's Codex's generalisation test.
- **Goal:** a computer-use agent that lives on the desktop or in the browser, anticipates the next step of a knowledge-work
  task, and **knows when to help and when to stay quiet**. Judged, not auto-scored. See `PROBLEM.md`.
- **Scoring / deadline (UTC):** unknown: the event page couldn't be fetched. See `docs/RULES.md` (`open`).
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
