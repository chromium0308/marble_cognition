# NORTH STAR: how Lychee works (pinned by the owner, 12 Dec 2026 ~22:25 UTC)

> **Every agent reads this first. If anything else in this repo disagrees, this file wins** (owner's decision;
> only chromium0308 can change it).

## The owner's words (verbatim)

> "the main pipeline is that lychee notices when the users work can be simplified and autocompleted or done when they
> arent doing anything. this is then token optimised by leash and autocompleted by a light gpt model (Open AI key from
> hackathon !!) now when leash is done its job it shows the user what its done and asks it if it should merge like
> github the main architechture of how this works on the user end is very similar to git. there is a main flow of work
> everything the user has done or approved. then lychee does pull requests where it autocompletes the persons work and
> asks them is this is a good way to do it !!! [...] we NEED to be connected to an LLM and LEASH is how we optimise
> which model is used for which task"

## The pipeline

1. **Notice: Lychee.** It watches the user's own work and notices when that work can be simplified, autocompleted, or
   done for them while they're not doing anything (idle or paused).
2. **Optimise: Leash.** Every model call goes through Leash, which optimises tokens and **decides which model handles
   which task** (`MARBLE_LLM_MODEL=auto`).
3. **Complete: a light GPT model** (the hackathon's OpenAI key, through Leash) produces the autocompletion.
4. **Review: a pull request.** Lychee shows the user what it did and asks whether to **merge** it.

## The user-facing model: it works like git

| git | Lychee |
|---|---|
| `main` | **The main flow of work:** everything the user has done or approved. |
| a pull request | **A Lychee autocompletion:** "here's how I'd finish this; is this a good way to do it?" It shows the change (what it filled, clicked or would send). |
| Merge | The user accepts: the change becomes part of main. |
| Close / request changes | The user declines or edits it, and Lychee learns from that. |
| Reverting a merge | Undo. |

## Hard requirements

- **An LLM connection is REQUIRED.** It is not an optional extra. Lychee is built to run connected to an LLM through
  Leash. If it isn't connected, it must say so visibly; it must not quietly pretend.
- **Leash is the only route to a model.** No direct OpenAI calls in the product path. Leash chooses the model per task.
- **The key** is the hackathon OpenAI key, kept only in the git-ignored `.env`, never in git, logs or chat. Spend
  rules from AGENTS.md still apply: log spend in LEDGER, and stop and ask chromium0308 when the total passes $50.
- **Nothing reaches main without the user's merge** for anything that writes, sends, pays, deletes or publishes. A
  pull request is the "pause before any write".
- The team's own process is the same shape: issue → claim → branch → PR → backtest → merge by the main agent (Daksh)
  with the owner's OK.

## What this changes in the build (as of 22:25 UTC)

- The LLM ladder (`claude/lychee-llm-ladder`) is **on by default when Leash and the key are present**, not opt-in-off.
  Tests still use fake clients, and CI never touches the network.
- An Offer is presented as a **pull request**: a title, the diff (field: before → after), and **Merge** (Tab) /
  **Close** (Esc). "What Lychee learned" also shows **main**: what the user did and approved.
- The local learner still notices and decides *when* to open a PR. That's Lychee's job. The LLM writes the
  autocompletion. Leash picks the model.
