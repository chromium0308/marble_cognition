# Lychee × Leash: how the token ladder works

> **Lychee** is the product (the code is still named `marble` / `marble_cognition`, and `personal/` is Lychee).
> **Leash** is the local LLM gateway that every model call from Lychee goes through.
> 📌 **North star:** [`NORTH_STAR.md`](NORTH_STAR.md) wins on any conflict. An **LLM connection through Leash is required**, and every
> autocompletion is a **pull request** the user **merges** into their **main** flow of work (git-style).
> Status as of 12 Dec 2026, ~22:55 UTC (main @ `a09bf09`, PR #95 merged). **Live** means it is in code on main and tested.
> **Unverified** means it depends on real Leash. **No real Leash call has been made yet.** Every LLM test uses a fake
> client with `OPENAI_API_KEY` unset. The first real check is `scripts/llm_ladder_live_check.py --live` on Daksh's
> machine before the jury. Until that runs, don't present Leash's side (routing, caching, which model `auto` picks) as
> verified.

---

## 1. The idea in one line

**Lychee spends zero tokens on what you already do, a few tokens on what's new, and a big model only when it has to.
Every token it does spend goes through Leash, which strips the request down, caches it, and routes it to the
smallest model that can do the job.**

### The pipeline: Notice → Optimise → Complete

| Stage | Who | What it does | Status |
|---|---|---|---|
| **1. Notice** | **Lychee** (built) | Watches your work locally, recognises a task you've done before, waits for your pause, and decides whether to stay quiet, ask, offer or do. Repeated work is completed here for **0 tokens**. | **Live** |
| **2. Optimise** | **Leash** | Takes whatever Lychee can't handle locally. Lychee strips the request down (`llm_assist` allow-list + redaction) and checks its own cache, then sends `model=auto` to Leash, which picks the model. | Lychee side **Live** on main (`personal/ladder.py`: loopback-only Leash URL, `model=auto`). Leash's side is **unverified** (no real call yet) |
| **3. Complete** | **Light GPT model** (hackathon OpenAI key, through Leash) | Produces the autocompletion: field values read from a message, a moved button found, or Option+L suggestions. | **Live** on main (#95), tested with fake clients only. Real model output is **unverified** |

| **4. Review** | **The user** | Lychee shows the result as a **pull request** (what it filled, clicked or would send). The user **merges** it into their main flow (Tab), **closes** it (Esc), or **reverts** it (Ctrl+Z). Nothing that writes, sends, pays, deletes or publishes happens before Merge. Slack → Linear: Merge fills the form and you still press Create (`handoff.MERGE_CREATES = False`). | **Live** on main (`personal/view.py` card, `brain.py` "main" list in `~/.marble/personal/main.json`) |

The team process doesn't change: every change still goes issue → claim → branch → PR → backtest → merge by the
main agent, with the owner's OK.

---

## 2. Architecture

```
            your work in Lychee's Chrome
                        │  clicks, fields, keys (secrets never stored)
                        ▼
   ┌───────────────────────────────────────────────┐
   │  LYCHEE LOCAL BRAIN (Tier 0: 0 tokens)  LIVE  │
   │  • learns routines you repeat (≥2 times)      │
   │  • spots where you choose (asks, not guesses) │
   │  • learns your pause rhythm (when to speak)   │
   │  • trust per routine: Ask → Offer → Do        │
   └───────────────────────┬───────────────────────┘
                           │ only when it CAN'T know something
                           ▼
   ┌───────────────────────────────────────────────┐
   │  LYCHEE LLM ASSIST (sanitise + cache + cap)   │  LIVE on main (#95)
   │  strips URLs, titles, typed values, selectors │  (llm_assist.py + ladder.py)
   │  cache hit → 0 tokens                         │
   └───────────────────────┬───────────────────────┘
                           │ OpenAI-compatible request
                           ▼
   ┌───────────────────────────────────────────────┐
   │  LEASH LOCAL GATEWAY  127.0.0.1:4141          │  Lychee side LIVE; gateway UNVERIFIED
   │  /app/marble/v1  ·  model = "auto"            │
   │  Tier 1: small model for routine asks         │
   │  Tier 2: large model only for hard cases      │
   └───────────────────────┬───────────────────────┘
                           ▼
              model answer ──► back to Lychee ──► still goes through
                                                  the SAME safety cage
                                                  (Offer, verify, Undo)
```

---

## 3. The token ladder

| Tier | When | Cost | Who decides | Status |
|---|---|---|---|---|
| **0: Local** | Anything you've done ≥2 times: recognise the task, fill the rest, Tab to accept | **0 tokens** | Lychee's learner (`personal/routines.py`) | **Live** |
| **Cache** | The same sanitised question was asked before | **0 tokens** | `llm_assist` sha256 cache | **Live** on main (called through `ladder.py`; the card shows "0 tokens · cached") |
| **1: Small model via Leash** | Something only language understanding can do: read a new Slack message, name a routine, word a question, find a moved button, Option+L with nothing learned | Few tokens | Leash `auto` → small model | **Live** on main, tiers (a)–(d). Fake clients only, so real tokens and model are **unverified** |
| **2: Large model via Leash** | Genuinely hard or new | More tokens, rare | Leash `auto` escalates | Leash's choice. Lychee only sends `model=auto` and does no escalation itself. **Unverified**: confirm with Daksh |

**Why this saves tokens:**
1. **Most work never reaches a model.** Repeated routines are pure local code.
2. **Requests are tiny.** An allow-list sanitiser (`sanitise_*`, `ALLOWED_KEYS` in `llm_assist.py`) sends only element
   role, name, kind and a few flags. No page HTML, no URLs, no titles, no typed values.
3. **Nothing is paid for twice.** Answers are cached on disk by a hash of the request.
4. **The right-sized model.** Leash `auto` picks small vs large per request, so you don't pay large-model prices for
   small questions.
5. **Hard caps.** A `$` budget (`MARBLE_ASSIST_BUDGET_USD`, default $1) and a calls-per-run limit
   (`MARBLE_ASSIST_MAX_CALLS`, default 50). At the cap, Lychee simply falls back to Tier 0.

---

## 4. Exactly when Lychee calls the LLM (Live on main via #95, in priority order)

On by default when connected (`OPENAI_BASE_URL` is a loopback Leash URL + `OPENAI_API_KEY` + `openai` installed).
`LYCHEE_LLM=name,handoff` narrows the tiers, and `MARBLE_LLM_OFF=1` is the kill switch. Code: `brain.py` calls
`ladder.describe`/`explain` (a), `extract` (b), `pick` (c) and `next_step` (d).

| # | Trigger | What is sent | What comes back | Safety |
|---|---|---|---|---|
| a | A new routine is learned | Sanitised steps (role, name, kind) | A human title + question, an extra "is this risky?" opinion, a clearer branch question | Risk opinion can only turn **risky ON**, never off (`merge_risky`) |
| b | A Slack message the local parser can't read cleanly (Slack → Linear handoff), only from a sender a learned handoff is waiting for | The message text, redacted and capped at 1,500 chars (demo data is fictional) | Title, description, priority as structured output, each grounded in the message (`grounded_fields`) | Still a pull request; Merge fills, you press **Create** |
| c | A learned button/field moved or was renamed | Visible candidates: role + name only | Which one it is | Must still be **exactly one** match, then verify + Undo. Never in automatic runs |
| d | Option+L and nothing learned fits, after the population prior (#92) | A sanitised outline of the page | One suggested click | Always a pull request (Offer); never earns trust; risky steps never auto-run |

---

## 5. What never changes (with or without the LLM)

- **The local learner stays the brain.** It decides *what*, *when*, and *how much you trust it*. The model only fills
  gaps the learner can't know.
- **Sending, paying, deleting or publishing always waits for your click** (`is_risky`, capped at Offer).
- **Every step is verified on screen and can be undone**, and Lychee won't follow a routine onto another site.
- **Passwords, card numbers, one-time codes and IBANs are never stored, filled or sent.**
- **The LLM connection is required.** When Leash and the key are present the ladder is on by default. If Leash is down, the
  key is missing or the budget is hit, Lychee says **"Not connected to Leash"** visibly and keeps only its local tier running.
  It never quietly pretends.

---

## 6. Configuration

```sh
# route every Lychee model call through Leash
export OPENAI_BASE_URL=http://127.0.0.1:4141/app/marble/v1
export MARBLE_LLM_MODEL=auto          # Leash picks small vs large per request
export OPENAI_API_KEY=...             # from your local .env, never committed
# optional limits
export MARBLE_ASSIST_BUDGET_USD=1.00
export MARBLE_ASSIST_MAX_CALLS=50
uv run --extra desktop marble
```
Install the client with `uv run --extra llm --extra desktop marble`. Flags (`personal/ladder.py`): `LYCHEE_LLM` (unset =
all tiers, a comma list narrows it, `0`/`off` = none) and `MARBLE_LLM_OFF=1` (kill switch). Any non-loopback
`OPENAI_BASE_URL` is refused with one log line. Startup prints `Lychee: connected to Leash at …` or
`Lychee: NOT connected to Leash: <why>.` First real check: `uv run --extra llm python scripts/llm_ladder_live_check.py --live`
(≤3 real calls; prints tokens + model). Full details: [`LLM_LADDER.md`](LLM_LADDER.md).

---

## 7. What to show and say

**On screen (the key visual, Live on main; the real numbers are unverified until the live check):** every card and the
Merged toast carry a cost line (`ladder.label`):
- a learned run → **"0 tokens"**
- a repeat question answered from cache → **"Leash · model: &lt;model&gt; · 0 tokens · cached"**
- an LLM-assisted step → **"Leash · model: &lt;model&gt; · N tokens"** (N = `response.usage`, model = `response.model`; neither hard-coded)
- no Leash → **"Not connected to Leash"**

Merged in #95 (`a09bf09`). Leash-only: any non-loopback URL is refused. Prompt sizes are bounded and tested.

**Pitch, ~20 seconds:**
> "Most assistants burn tokens on everything. Lychee burns none on what you already do: your repeated work is
> learned on your machine and runs for free. When it hits something it can't know, like a new message or a page that
> changed, it asks a model, but through Leash: the request is stripped down, cached, and sent to the smallest
> model that can handle it. Big models only when they're needed. Free for what you repeat, cheap for what's new, and
> quiet the rest of the time."

**If a judge asks "why not just use GPT for everything?":**
> "GPT already knows how to click buttons. It doesn't know how *you* do *your* job. That's what Lychee learns. Using a
> model for every step would be slower, cost more, be less predictable, and send your work off your machine. So
> the model is the backup, not the brain."

---

## 8. Status checklist (as of 12 Dec ~22:55 UTC, main @ `a09bf09`)

| Piece | Status |
|---|---|
| Local learner, trust ladder, Option+L, verify/Undo | ✅ Live (main) |
| Slack → Linear handoff demo (#90) and rehearsal fixes (#89) | ✅ Live (main, via #95) |
| Population prior for Option+L (#92) | ✅ Code live (main, via #95). Ships **empty**: Daksh builds it with real Mind2Web data (`scripts/build_population_prior.py`) |
| Leash routing (`OPENAI_BASE_URL` loopback only, `MARBLE_LLM_MODEL=auto`) | ✅ Live on Lychee's side (`ladder.py`). ⚠️ Real Leash never called |
| Sanitiser, cache, budget cap (`llm_assist.py`) | ✅ Live, called by Lychee through `ladder.py` |
| (a) LLM naming / questions / risk opinion (risky only ON) | ✅ Live (main), fake clients only |
| (b) Message extraction for handoff | ✅ Live (main), fake clients only |
| (c) Locate repair (manual runs only) | ✅ Live (main), fake clients only |
| (d) Option+L LLM fallback (after the prior) | ✅ Live (main), fake clients only |
| Token + model display on every card | ✅ Live (main). ⚠️ Real token counts and model name unverified |
| Pull-request UX (diff, Merge / Close / Revert, "main" list) | ✅ Live (main) |
| LLM on by default when connected; visible "Not connected to Leash" | ✅ Live (main) |
| Live check against real Leash (`llm_ladder_live_check.py --live`) | ⏳ Not run. To run on Daksh's machine before the jury |
| Leash's own features beyond `auto` routing (caching, budgets, stats) | ❓ TODO: Daksh to confirm (see "What Leash adds" in [`LLM_LADDER.md`](LLM_LADDER.md)) |

## 9. What Leash adds

TODO (Daksh): caching, budgets, logs and which models `auto` picks between. Lychee makes no claims here.
