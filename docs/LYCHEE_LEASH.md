# Lychee × Leash: how the token ladder works

> **Lychee** is the product (the code is still named `marble` / `marble_cognition`, and `personal/` is Lychee).
> **Leash** is the local LLM gateway that every model call from Lychee goes through.
> 📌 **North star:** [`NORTH_STAR.md`](NORTH_STAR.md) wins on any conflict. An **LLM connection through Leash is required**, and every
> autocompletion is a **pull request** the user **merges** into their **main** flow of work (git-style).
> Status as of 12 Dec 2026, ~21:50 UTC (main @ `799aff2`). **Live** means it runs in code today.
> **Building** means it's requested and in progress for the jury demo. Don't present Building items as working.

---

## 1. The idea in one line

**Lychee spends zero tokens on what you already do, a few tokens on what's new, and a big model only when it has to.
Every token it does spend goes through Leash, which strips the request down, caches it, and routes it to the
smallest model that can do the job.**

### The pipeline: Notice → Optimise → Complete

| Stage | Who | What it does | Status |
|---|---|---|---|
| **1. Notice** | **Lychee** (built) | Watches your work locally, recognises a task you've done before, waits for your pause, and decides whether to stay quiet, ask, offer or do. Repeated work is completed here for **0 tokens**. | **Live** |
| **2. Optimise** | **Leash** | Takes whatever Lychee can't handle locally. The request is stripped down and checked against the cache, then Leash picks the smallest model that can do the job. | Routing live in `llm.py`; wiring to Lychee **building** |
| **3. Complete** | **Light GPT model** (hackathon OpenAI key, through Leash) | Produces the autocompletion: field values read from a message, a moved button found, or Option+L suggestions. | **Building** (`claude/lychee-llm-ladder`) |

| **4. Review** | **The user** | Lychee shows the result as a **pull request** (what it filled, clicked or would send). The user **merges** it into their main flow (Tab), **closes** it (Esc), or **reverts** it (Undo). Nothing that writes, sends, pays, deletes or publishes happens before Merge. | **Building** |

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
   │  LYCHEE LLM ASSIST (sanitise + cache + cap)   │  BUILDING
   │  strips URLs, titles, typed values, selectors │  (parts live in llm_assist.py)
   │  cache hit → 0 tokens                         │
   └───────────────────────┬───────────────────────┘
                           │ OpenAI-compatible request
                           ▼
   ┌───────────────────────────────────────────────┐
   │  LEASH LOCAL GATEWAY  127.0.0.1:4141          │  LIVE (routing wired in llm.py)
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
| **Cache** | The same sanitised question was asked before | **0 tokens** | `llm_assist` sha256 cache | Live (in `llm_assist.py`, not yet called by Lychee) |
| **1: Small model via Leash** | Something only language understanding can do: read a new Slack message, name a routine, word a question, find a moved button, Option+L with nothing learned | Few tokens | Leash `auto` → small model | **Building** |
| **2: Large model via Leash** | Genuinely hard or new | More tokens, rare | Leash `auto` escalates | **Building** (routing behaviour is on Leash's side; confirm with Daksh) |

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

## 4. Exactly when Lychee calls the LLM (Building, in priority order)

| # | Trigger | What is sent | What comes back | Safety |
|---|---|---|---|---|
| a | A new routine is learned | Sanitised steps (role, name, kind) | A human title + question, an extra "is this risky?" opinion, a clearer branch question | Risk opinion can only turn **risky ON**, never off (`merge_risky`) |
| b | A Slack message the local parser can't read cleanly (Slack → Linear handoff) | The message text (opt-in; demo data is fictional) | Title, description, priority as structured output | Still an Offer; stops before **Create** |
| c | A learned button/field moved or was renamed | Visible candidates: role + name only | Which one it is | Must still be **exactly one** match, then verify + Undo |
| d | Option+L and nothing learned fits | A sanitised outline of the page | Suggested next steps | Always an **Offer**; risky steps never auto-run; never commits |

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
(`OPENAI_BASE_URL`, `MARBLE_LLM_MODEL`: README "Using Leash" and `src/marble_cognition/llm.py`. The opt-in flag name
for the new Lychee LLM tier will come with the build.)

---

## 7. What to show and say

**On screen (the key visual, Building):** the Lychee window shows the cost of each action:
- a learned run → **"0 tokens"**
- a repeat question answered from cache → **"0 tokens · cached"**
- an LLM-assisted step → **"~N tokens · &lt;model Leash picked&gt;"** (the model name is read from the response)

Build: `claude/lychee-llm-ladder`. Leash-only: any non-Leash URL is refused. Prompt sizes are bounded and tested.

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

## 8. Status checklist (update before the jury)

| Piece | Status |
|---|---|
| Local learner, trust ladder, Option+L, verify/Undo | ✅ Live (main) |
| Slack → Linear handoff | ✅ Live on `claude/linear-leash-demo` |
| Leash routing (`OPENAI_BASE_URL`, `MARBLE_LLM_MODEL=auto`) | ✅ Live in `llm.py`, not yet used by Lychee |
| Sanitiser, cache, budget cap (`llm_assist.py`) | ✅ Built, not yet called by Lychee |
| (a) LLM naming / questions / risk opinion wired in | 🔨 Building |
| (b) Message extraction for handoff | 🔨 Building |
| (c) Locate repair | 🔨 Building (stretch) |
| (d) Option+L LLM fallback | 🔨 Building (stretch) |
| Token counter in the window | 🔨 Building |
| Pull-request UX (diff, Merge / Close / Revert, "main" list) | 🔨 Building |
| LLM on by default when connected; visible "Not connected to Leash" | 🔨 Building |
| Leash's own features beyond `auto` routing (caching, budgets, stats) | ❓ TODO: confirm with Daksh |
