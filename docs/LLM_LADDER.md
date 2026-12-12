# Lychee's LLM token ladder, through Leash

Owner's pipeline (`docs/NORTH_STAR.md`, which wins on any conflict): **Notice** (the local learner decides *when*) →
**Leash** (picks the model per task, `auto`) → **a light GPT model** writes the autocompletion → **a pull request** →
the person **merges**. Repeated work that Lychee has learned costs **0 tokens**. The model writes only what the learner
can't: titles and questions for new routines, values from a messy message, a moved element, the next step.

| Tier | Who answers | When | Cost |
|---|---|---|---|
| 0 | the local learner (`routines.py`, `handoff.py`) | everything repeated: what to do, when, how much to trust it | 0 tokens |
| 1 | a light model via Leash | (a) name a new routine or branch · (b) a messy chat message · (c) a learned element moved · (d) Option+L found nothing | N tokens, once (then cached) |
| 2 | a larger model, if Leash `auto` decides | Leash's choice; Lychee only sends `model=auto` | Leash's choice |

**On by default.** When `OPENAI_BASE_URL` is a Leash gateway on this machine and `OPENAI_API_KEY` is set, the ladder is
on. If either is missing, Lychee still runs tier 0 and says so: a startup line, a "Not connected to Leash" hint, a
marker on the dot, and the same words on every card's cost line. It never calls any host except Leash.
`MARBLE_LLM_OFF=1` is the kill switch (tests run with it, and CI never touches the network).

The model never decides *whether* or *when* Lychee acts, and never raises trust. Its risky opinion can only turn
"risky" **on** (`merge_risky`). Everything still goes through the exact-one-element, verify, Revert and same-site
checks. Nothing that writes, sends, pays, deletes or publishes happens before **Merge**.

## How it looks: like git

| git | Lychee |
|---|---|
| a pull request | the card: "Lychee opened a pull request: <title>", with a **diff** (`Title: (empty) → value`, `click: Labels`) and **Merge** (Tab) / **Close** (Esc) |
| merge | Lychee does it. The Done toast says "Merged: <title>" |
| revert | **Revert** (Ctrl+Z) inside the 5-second window. A reverted change never joins main |
| `main` | "What Lychee learned" lists **main**: the pull requests you merged and kept (`~/.marble/personal/main.json`) |

The Slack → Linear card reads "Lychee opened a pull request to create it in Linear: Merge?". Under it: "From Shaurya's
Slack message about Leash" (built from the sender, the source site and the workspace), four diff rows
(`Title/Description/Priority/Label: (empty) → value`), and the cost line. **Merge fills the Linear form, and you still
press Create.** One switch flips that: `handoff.MERGE_CREATES = False` (True = Merge also presses Create, then Lychee
checks the issue appeared).

## Setup on the demo machine (Leash Local at 127.0.0.1:4141)

macOS / Linux:
```sh
export OPENAI_BASE_URL=http://127.0.0.1:4141/app/marble/v1   # Leash only: any other host is refused
export MARBLE_LLM_MODEL=auto                                  # Leash picks small or large
export OPENAI_API_KEY=...                                     # from your .env, as Leash expects; never commit it
export MARBLE_ASSIST_BUDGET_USD=1                             # hard cap, default $1
uv run --extra llm python scripts/llm_ladder_live_check.py --live   # ≤3 real calls, prints tokens + model
uv run --extra llm --extra desktop marble
```

Windows PowerShell:
```powershell
$env:OPENAI_BASE_URL="http://127.0.0.1:4141/app/marble/v1"; $env:MARBLE_LLM_MODEL="auto"
$env:MARBLE_ASSIST_BUDGET_USD="1"
# $env:OPENAI_API_KEY from your .env
uv run --extra llm python scripts/llm_ladder_live_check.py --live
uv run --extra llm --extra desktop marble
```

`marble` prints `Lychee: connected to Leash at … (model auto; tiers name, handoff, locate, next).` or
`Lychee: NOT connected to Leash: <why>.` at startup. `--extra llm` installs `openai`. Without `--live` the check script
is a dry run: it prints the Leash check and exactly what would be sent.

### Flags

| Variable | Values | Effect |
|---|---|---|
| `LYCHEE_LLM` | unset = every tier · a comma list narrows it (`name,handoff`) · `0`/`off` = none | which tiers may call |
| `MARBLE_LLM_OFF` | `1` | kill switch: no ladder at all, the window looks as it did before this PR |
| `OPENAI_BASE_URL` | must be loopback (`127.0.0.1`, `localhost`, `::1`) | otherwise **no call**, and one log line says why |
| `MARBLE_LLM_MODEL` | `auto` | passed through as `model`. Lychee does no escalation itself |
| `MARBLE_ASSIST_BUDGET_USD` | default `1.00` | hard cap, cumulative in `~/.marble/personal/llm_cache/spend.json` (with `tokens`) |
| `MARBLE_ASSIST_MAX_CALLS` | default `50` | per process |
| `MARBLE_ASSIST_CACHE` | path | cache dir. A hit makes no call and shows "0 tokens · cached" |

## What the window shows (the pitch visual)

Every card and the Merged toast get a cost line at the bottom:
- `0 tokens`: learned work, with no model asked.
- `Leash · model: gpt-5.4-mini (simple request) · 1,100 tokens · saved $0.0004`: this step needed the model. N is
  `response.usage` (`prompt_tokens` + `completion_tokens`). The model is Leash's `x-leash-model` response header (what
  Leash `auto` picked), else `response.model`. The reason in brackets is `x-leash-reason`, and "saved" is
  `x-leash-saved-usd`; each appears only when Leash sent that header. Nothing is hard-coded. The same tokens are added
  to `spend.json`. A routine's naming cost is shown once, on its first card. After that it is learned work: `0 tokens`.
- `Leash · model: … · 0 tokens · cached`: the model's earlier answer, from the local cache.
- `Not connected to Leash`: local values only.

## Jury demo beat (13 Dec)

1. Shaurya's tidy DM arrives. Lychee opens a pull request: "…create it in Linear: Merge?", four diff rows,
   **"0 tokens"**. Press Tab (Merge), then Create.
   *"Lychee learned this from watching me. It's a pull request on my own work, and it cost zero tokens."*
2. A messy DM arrives ("hey can you file this… pretty urgent, it's a bug"). The same card appears, but the values came
   from a light model, and the footer reads **"Leash · model: <model> · N tokens"**.
   *"This one was new, so Leash picked a small model for it. N tokens, once."*
3. Open "What Lychee learned" and show **main**: *"Everything I merged. Next time it's learned, and it's back to zero."*

## What Lychee sends to Leash (for the Leash side to confirm)

- `POST {OPENAI_BASE_URL}/chat/completions` through the OpenAI SDK's `chat.completions.parse` (via
  `with_raw_response`, to read Leash's headers), for example `http://127.0.0.1:4141/app/marble/v1/chat/completions`,
  with `Authorization: Bearer $OPENAI_API_KEY`. Chat Completions with model `auto` is what Leash routes; the Responses
  API would pass through to OpenAI unrouted ([Leash](https://github.com/Daksh24v/Leash), `local/README.md`, "What Leash changes").
- Body: `model` = `MARBLE_LLM_MODEL` (`auto`) · `messages` = `[system, user]`, where user is compact JSON ·
  `response_format` = a strict JSON schema from the pydantic model (structured output) · `max_tokens` = 1,000 ·
  `store` = false · no temperature. What OpenAI then sees from Leash: `max_tokens` rewritten to
  `max_completion_tokens` (which counts reasoning tokens), `reasoning_effort: "low"` added, and `stream: false`.
  SDK retries are off. Lychee retries once at most, and only when no answer came
  back (timeout, network, rate limit). Each try is metered. Worst case per helper call: about $0.06 (largest prompt,
  2 attempts, priced at `FALLBACK_PRICE`), asserted in `tests/test_personal_llm_ladder.py`.
- Lychee reads back `choices[0].message.parsed`, `usage.prompt_tokens` / `completion_tokens` / `total_tokens`, the
  `x-leash-model` header (else `model`), and `x-leash-reason` / `x-leash-saved-usd` when present.
- An answer that was billed but can't be used (cut off at the token limit, refused by the content filter, or not the
  schema) is booked at its real `usage` (from the SDK error's `completion`, else the raw body), and the window shows
  its real token count. It is not retried: the same prompt would fail again at the same price.
- The user JSON holds only allow-listed keys (`llm_assist.ALLOWED_KEYS`): element role, name and tag, step kind,
  value class, named keys, support and the risky flag. It never holds an origin, URL, page title, selector, typed value
  or routine title. Names are redacted: emails, IBANs, Luhn cards and phones become placeholders (`privacy.redact`, from
  #86), URLs and bare hosts become `<link>`, 4+ digit numbers become `[number]`, and a field named like a password,
  code or card becomes `[secret field]`. Tier (b) also sends the chat message, redacted the same way and cut to 1,500
  characters, but only a message from a sender that a learned handoff is waiting for, and only when
  the local parser can't read it cleanly.
- Typical prompt size per call (asserted upper bounds in `tests/test_personal_llm_ladder.py`): name 1.5k chars, branch
  1.2–1.5k, message 0.7–2k, locate 2.2k, Option+L 3.7k. Roughly 300–1,200 tokens.

## What Leash adds (from Leash's own README; Daksh to confirm)

Source: [Leash](https://github.com/Daksh24v/Leash), `local/README.md` ("What Leash changes", "How savings are counted", "Point an app at Leash")
and `lib/leash.js`. Lychee adds nothing to these claims.

- **Routing, small vs large.** Chat Completions with model `auto` (or `gpt-5.4`) are routed: simple requests go to
  gpt-5.4-mini, hard ones stay on gpt-5.4. Every other model and endpoint (Responses API, embeddings, files) passes
  through to OpenAI unchanged.
- **What decides small vs large, for Lychee's calls.** Leash's `classify()` (`lib/leash.js`) reads only the last user
  message. A message over 220 characters, more than one `?`, or a "needs reasoning" keyword goes to gpt-5.4. Lychee's
  user message is compact JSON, so **messages over 220 chars go to gpt-5.4** ("long message"). In the backtest of #97,
  describe_routine (258 chars) and extract_message (286) went to gpt-5.4, pick_candidate with 3 candidates (163) and
  next_step (129) to gpt-5.4-mini. The typical sizes above (0.7–3.7k) are mostly over 220, so expect most cost lines
  to read `gpt-5.4 (long message) · … · saved $0.0000`. Lychee doesn't reshape its prompts to steer this: that is a
  Leash-side decision (Daksh).
- **Quality fallback: not for Lychee.** For plain chat, when a mini answer looks weak Leash asks gpt-5.4 again and
  returns that answer. `route()` skips that check for structured output (`response_format` other than `text`), and
  every Lychee call is structured. So Lychee's calls are never re-asked by Leash; Lychee validates each answer itself
  (`Plan.validate`, the grounding checks) and falls back to what the learner knows.
- **Cache-aware choice.** A conversation already cached on gpt-5.4 stays there when switching would lose OpenAI's prompt
  cache and cost more. (Separately, Lychee caches answers locally by sha256 of helper, model and sanitised input.)
- **Savings, an estimate.** For each routed request Leash compares what it paid with what the same tokens would have
  cost on gpt-5.4 at OpenAI's list prices; retries on gpt-5.4 count against the savings. It doesn't know discounts or
  credits. Each routed response carries `x-leash-model`, `x-leash-reason` and `x-leash-saved-usd`, which is what
  Lychee's cost line shows.
- **Per-app dashboard.** The dashboard groups usage by app, named by the base URL (`/app/<name>/v1`, so Lychee shows up
  as `marble`) or the `x-leash-app` header.
- **The key.** Your own OpenAI key is passed on to OpenAI and not stored. Or use the Leash key, with your OpenAI key
  saved once in the app.
- Budgets: Leash's README describes none; Lychee's own hard cap is `MARBLE_ASSIST_BUDGET_USD`.

## Status

- (a) names, branch questions and risky only ON, in `brain.relearn()`: done.
- (b) handoff extraction (on by default when connected; only for messages a learned handoff waits for): done.
- Pull request UX, main, token and model display, and "Not connected to Leash": done.
- (c) locate repair and (d) Option+L next step: see the PR.

Owner decision and pre-registered checks: `LEDGER.md` rows "LLM-ladder decision" and "LLM-ladder checks".
