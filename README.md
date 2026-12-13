# Lychee

**Lychee notices the parts of your work you repeat, autocompletes them, and asks before anything goes out, the way a
pull request does.** Built for Marble's computer-use track at the CSEE × OpenAI hackathon (Munich, Dec 2026).
Marble is the challenge company; **Lychee** is our product. The code still uses the names `marble` / `marble_cognition`.

## How it works: Notice → Leash → light GPT → pull request → merge

```mermaid
flowchart LR
    U(["You work in Chrome<br/>or pause"]) --> N
    subgraph L1 ["1 · NOTICE: Lychee, local"]
        N["Lychee notices work it can<br/>simplify, autocomplete,<br/>or do while you're idle"]
        N --> K{"Already learned?"}
    end
    K -- "yes: 0 tokens" --> PR
    K -- "no: needs language" --> S
    subgraph L2 ["2 · OPTIMISE: Leash, required"]
        S["Sanitise + redact<br/>check cache"] --> R["Leash auto routing<br/>picks the model per task"]
    end
    R --> G
    subgraph L3 ["3 · COMPLETE: light GPT model"]
        G["Writes the autocompletion<br/>(hackathon OpenAI key, via Leash)"]
    end
    G --> PR
    subgraph L4 ["4 · REVIEW: you, like GitHub"]
        PR["Lychee opens a PULL REQUEST<br/>diff: field before → after<br/>tokens + model shown"]
        PR --> D{"Merge?"}
    end
    D -- "Merge (Tab)" --> V["Lychee does it,<br/>verifies on screen"]
    D -- "Close (Esc)" --> X["Dropped; trust goes down"]
    V -- "Revert (Ctrl+Z, 5 s)" --> X
    V -- "kept after 5 s" --> M[("MAIN<br/>everything you did<br/>+ the pull requests you merged")]
    M -. "3 approvals in a row: trust goes up" .-> N
```

On your end it works like git: **main** is your flow of work, and every autocompletion arrives as a **pull request**.

```mermaid
gitGraph
    commit id: "you: file issue"
    commit id: "you: file issue again"
    branch lychee-pr
    checkout lychee-pr
    commit id: "Lychee: autocomplete issue"
    checkout main
    merge lychee-pr id: "you: Merge"
    commit id: "you: keep working"
```


| Step | Who | What happens |
|---|---|---|
| **1. Notice** | **Lychee** (local, on your machine) | It watches your work in its own Chrome window and learns the routines you repeat (from 2 runs). It notices when what you're doing can be simplified, autocompleted, or done while you've paused, and decides *whether* and *when* to step in. Work it has already learned costs **0 tokens**. |
| **2. Optimise** | **Leash** (local LLM gateway, `127.0.0.1:4141`) | Every model call goes through Leash, and only through Leash. Lychee sends a small, allow-listed, redacted request (element roles and names, or a redacted chat message for the handoff; never typed values, URLs or secrets) and checks its own cache first. Leash's `auto` picks which model handles the task. |
| **3. Complete** | **A light GPT model** (OpenAI, through Leash) | It writes only what Lychee couldn't learn: a name and question for a new routine, values from a free-form message, a button that moved, or a next step when nothing learned fits. |
| **4. Review** | **You** | Lychee shows what it will do as a **pull request**: a title, a diff (`Title: (empty) → value`, `click: Labels`), and **Merge** (Tab) / **Close** (Esc). Merged work joins your **main** (everything you did plus the pull requests you merged and kept). **Revert** (Ctrl+Z, 5 s) undoes it. |

**It works like git.** `main` is your own flow of work. Lychee opens pull requests on top of it, and nothing that
sends, pays, deletes or publishes happens before you merge. Each card shows what it cost: `0 tokens` for
learned work, `Leash · model: <the model Leash picked> · N tokens` when a model helped (read from the response, never
hard-coded), `Leash · model: <model> · 0 tokens · cached` for a repeat, and **`Not connected to Leash`** when the LLM link is down (then only
learned work runs).

**Trust per routine:** Ask → Offer → Do. Ask puts a yes/no question first (**Do it**), Offer opens the pull
request, Do acts on its own and leaves you 5 s to Revert. Three approvals in a row (verified on screen) move a routine up one step; a Close or Revert moves it
down. Risky steps (send, pay, delete, publish) never go past Offer. The model's risk opinion can only turn "risky"
on, never off. Lychee waits for your pause, never acts while you type, verifies every step on screen, and stops if a
routine would leave its site.

## What Leash does (in plain words)

[Leash](https://github.com/Daksh24v/Leash) is a small helper that runs on your own computer and sits between Lychee
and the AI. Lychee never talks to the AI directly: every question goes through Leash first.

- **It picks the right-sized brain for each question.** Most of what Lychee asks is simple, like "what should this
  routine be called?" or "what's the title in this message?". Leash sends those to a small, fast, cheap model, and
  keeps the big model for the questions that really need it.
- **It double-checks the cheap answer.** If the small model's answer looks unsure, Leash quietly asks the big model
  instead, so saving money never costs you quality.
- **It doesn't switch when switching would cost more.** If a conversation is already warmed up on the big model,
  Leash stays there instead of starting over somewhere cheaper.
- **It shows you what you saved.** Leash keeps a running tally per app, with Lychee as its own app, of what each
  answer cost and what it would have cost on the big model. You can see where the money goes.
- **It keeps your key safe.** Your OpenAI key is either passed straight through and never stored, or saved once
  inside Leash so apps like Lychee never need to see it.

Together: **Lychee makes sure most of your work never needs the AI at all, and Leash makes sure the rest costs as
little as possible.**

## Run it

Needs [`uv`](https://docs.astral.sh/uv/) and Chrome. Clone with the submodule:
```sh
git clone --recurse-submodules https://github.com/chromium0308/marble_cognition && cd marble_cognition
```

Connect to the LLM through Leash (Leash Local running on this machine). These are required for steps 2–3:
```sh
export OPENAI_BASE_URL=http://127.0.0.1:4141/app/marble/v1   # Leash only: any non-local host is refused
export MARBLE_LLM_MODEL=auto                                  # Leash picks the model per task
export OPENAI_API_KEY=...                                     # from your git-ignored .env; never commit it
export MARBLE_ASSIST_BUDGET_USD=1                             # hard spend cap (default $1)
uv run --extra llm --extra desktop marble                     # starts Lychee
```
At startup it prints `Lychee: connected to Leash at …` or `Lychee: NOT connected to Leash: <why>`. On Windows
PowerShell, set the same variables with `$env:NAME="value"`. Optional checks:
- `uv run --extra llm python scripts/llm_ladder_live_check.py --live` makes at most 3 real calls and prints the
  tokens and model.
- `MARBLE_LLM_OFF=1` is the kill switch.

Two windows open: **Lychee Chrome** (a separate profile: sign into your sites there once) and a small glass dot in
the corner. Work as usual. **Option+L** (Alt+L on Windows) asks Lychee to act now: your own routines first, then
popular steps from public web data if you've built that table ([`docs/POPULATION_PRIOR.md`](docs/POPULATION_PRIOR.md)),
then the light model. Click the dot for **What Lychee learned** (your routines and **main**), **Pause**, **Forget
everything** and **Quit**. More: [`docs/PERSONAL.md`](docs/PERSONAL.md).

## The demo: a Slack message becomes a Linear issue

Shaurya sends Daksh a Slack DM about a bug in Leash. The moment it arrives, Lychee's corner opens: *"Lychee opened a
pull request to create it in Linear: Merge?"*, with the title, description, priority and label as a diff. Daksh
presses Tab. Lychee fills the new issue in the `leash` Linear workspace, then Daksh presses **Create** and Lychee checks
the issue appeared. A tidy message is read locally (0 tokens). A messy one is read by the light model through Leash,
and the card shows the model and tokens. The routine itself, and where each value comes from, is **learned** from past
filings (`personal/handoff.py`), not hard-coded. Runbook and message format: [`docs/DEMO_LINEAR.md`](docs/DEMO_LINEAR.md).
Offline rehearsal on local pages: `uv run python scripts/linear_demo_rehearse.py`.

## Privacy and safety

- Everything Lychee records stays in `~/.marble/personal/` on your machine. Only the small, redacted request in step 2
  leaves it, and only to Leash.
- Passwords, card numbers, one-time codes and IBANs are never stored, filled or sent. Emails, phone numbers and URLs
  are redacted before any model call.
- Block a site entirely with `~/.marble/personal/settings.json`: `{"deny_origins": ["bank.example"]}`.

## Tests

```sh
uv run pytest -q     # headless, no key needed: fake LLM clients, and CI never touches the network
```

## Where things are

| Path | What |
|---|---|
| `src/marble_cognition/personal/` | **Lychee**: `capture` (what it sees), `routines` + `handoff` (what it learns), `brain` (when to open a pull request, trust), `act` (fill/click, verify, Revert), `llm_assist` (the Leash calls), `app` (the `marble` command) |
| `src/marble_cognition/desktop/` | The glass corner window |
| `src/marble_cognition/llm.py` | The OpenAI client, routed through Leash |
| `docs/LLM_LADDER.md` | The token ladder through Leash, in detail |
| `docs/PERSONAL.md` · `docs/DEMO_LINEAR.md` | Using Lychee · the demo runbook |
| `upstream/make-it-hackathon/` | Marble's challenge repo (read-only submodule) |
| `AGENTS.md`, `CLAIMS.md`, `LEDGER.md`, `STATE.md`, `gates.tsv`, `framework/` | How our team of AI agents built it: claim → branch → PR → independent backtest → merge, with every result logged in `LEDGER.md` |

## Known limits

- Slack's and Linear's live page structure was checked only on local copies. On a real site, if Lychee can't find a
  field, you file twice by hand and it learns the real one.
- The native glass window on Windows is lightly tested. The popular-steps table ships empty until you build it from
  public data on your own machine.
