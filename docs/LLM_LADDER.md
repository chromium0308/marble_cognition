# Lychee's LLM token ladder (opt-in, through Leash)

Lychee learns your repeated work locally and does it for **0 tokens**. A model is asked only where the learner can't
know, and only through **Leash**. All flags are off by default. With them off, Lychee behaves exactly as before.

| Tier | Who answers | When | Cost |
|---|---|---|---|
| 0 | the local learner (`routines.py`, `handoff.py`) | everything repeated: what to do, when, how much to trust it | 0 tokens |
| 1 | a small model via Leash | (a) name a new routine or branch · (b) a messy chat message · (c) a learned element moved · (d) Option+L found nothing | ~N tokens, once (then cached) |
| 2 | a larger model, if Leash `auto` decides | Leash's choice; Lychee only sends `model=auto` | Leash's choice |

The model never decides *whether* or *when* Lychee acts, and never raises trust. Its risky opinion can only turn
"risky" **on** (`merge_risky`). Everything it proposes still goes through the same exact-one-element, verify, Undo and
same-site checks. Anything risky is only ever an Offer.

## Setup on the demo machine (Leash Local at 127.0.0.1:4141)

macOS / Linux:
```sh
export OPENAI_BASE_URL=http://127.0.0.1:4141/app/marble/v1   # Leash only: any other host is refused
export MARBLE_LLM_MODEL=auto                                  # Leash picks small or large
export OPENAI_API_KEY=...                                     # from your .env, as Leash expects; never commit it
export LYCHEE_LLM=all                                         # (a) names, (c) locate repair, (d) Option+L
export LYCHEE_LLM_HANDOFF=1                                   # (b) sends chat message text (redacted): its own yes
export MARBLE_ASSIST_BUDGET_USD=1                             # hard cap, default $1
uv run --extra llm python scripts/llm_ladder_live_check.py --live   # ≤3 real calls, prints tokens + model
uv run --extra llm --extra desktop marble
```

Windows PowerShell:
```powershell
$env:OPENAI_BASE_URL="http://127.0.0.1:4141/app/marble/v1"; $env:MARBLE_LLM_MODEL="auto"
$env:LYCHEE_LLM="all"; $env:LYCHEE_LLM_HANDOFF="1"; $env:MARBLE_ASSIST_BUDGET_USD="1"
# $env:OPENAI_API_KEY from your .env
uv run --extra llm python scripts/llm_ladder_live_check.py --live
uv run --extra llm --extra desktop marble
```

`--extra llm` installs `openai`. Without it, or without a key, every helper quietly does nothing and Lychee runs on
tier 0. Without `--live` the check script is a dry run: it prints the Leash check and exactly what would be sent.

### Flags

| Variable | Values | Effect |
|---|---|---|
| `LYCHEE_LLM` | unset (off) · `1`/`on` = `name` · `all` = `name,locate,next` · a comma list | tiers (a), (c), (d) |
| `LYCHEE_LLM_HANDOFF` | `1` | tier (b): chat message text leaves the machine (redacted). Never part of `all` |
| `MARBLE_LLM_OFF` | `1` | beats every flag |
| `OPENAI_BASE_URL` | must be loopback (`127.0.0.1`, `localhost`, `::1`) | otherwise **no call**, and one log line says why |
| `MARBLE_LLM_MODEL` | `auto` | passed through as `model`. Lychee does no escalation itself |
| `MARBLE_ASSIST_BUDGET_USD` | default `1.00` | hard cap, cumulative in `~/.marble/personal/llm_cache/spend.json` (with `tokens`) |
| `MARBLE_ASSIST_MAX_CALLS` | default `50` | per process |
| `MARBLE_ASSIST_CACHE` | path | cache dir. A hit makes no call and shows "0 tokens · cached" |

## What the window shows (the pitch visual)

Only when a tier is on, every window gets a small line at the bottom:
- `0 tokens`: a learned run, or a learned offer.
- `~1,100 tokens · gpt-4.1-nano via Leash`: this step needed the model. N is `response.usage` (input + output) and the
  model is `response.model` (what Leash `auto` picked). The same tokens are added to `spend.json`. A routine's naming cost
  is shown once, on its first window. After that it is learned work: `0 tokens`.
- `0 tokens · cached`: the model's earlier answer, from the local cache.

## Jury demo beat (13 Dec)

1. Do the Slack → Linear handoff that Lychee has already learned. The window says **"0 tokens"**.
   *"This one Lychee learned from watching me. It runs on my laptop and costs nothing: zero tokens."*
2. A new, messy message arrives ("hey can you file this… pretty urgent, it's a bug"), or you press Option+L on a page
   Lychee hasn't seen. The window says **"~N tokens · <model> via Leash"**.
   *"This is new, so Lychee asks a small model, once, through Leash, which picks the model and caps the spend."*
3. *"Next time it's learned, and it's back to zero. The model helps with what's new. What it learns makes it cheap."*

## What Lychee sends to Leash (for the Leash side to confirm)

- `POST {OPENAI_BASE_URL}/responses` through the OpenAI SDK's `responses.parse`, for example
  `http://127.0.0.1:4141/app/marble/v1/responses`, with `Authorization: Bearer $OPENAI_API_KEY`.
- Body: `model` = `MARBLE_LLM_MODEL` (`auto`) · `input` = `[system, user]`, where user is compact JSON ·
  `text.format` = a strict JSON schema (structured output) · `max_output_tokens` = 300 · `store` = false · no temperature.
  SDK retries are off. Lychee retries once at most, and each try is metered.
- Lychee reads back `output_parsed`, `usage.input_tokens` / `output_tokens` / `total_tokens`, and `model`.
- The user JSON holds only allow-listed keys (`llm_assist.ALLOWED_KEYS`): element role, name and tag, step kind,
  value class, named keys, support and the risky flag. It never holds an origin, URL, page title, selector, typed value
  or routine title. Names are redacted: emails, IBANs, Luhn cards and phones become placeholders (`privacy.redact`, from
  #86), URLs and bare hosts become `<link>`, 4+ digit numbers become `[number]`, and a field named like a password,
  code or card becomes `[secret field]`. Tier (b) also sends the chat message, redacted the same way, cut to 1,500
  characters.
- Typical prompt size per call (asserted upper bounds in `tests/test_personal_llm_ladder.py`): name 1.5k chars, branch
  1.2–1.5k, message 0.7–2k, locate 2.2k, Option+L 3.7k. Roughly 300–1,200 tokens.

## What Leash adds (Daksh to confirm; Lychee makes no claims here)

- Caching: TODO (does Leash cache identical requests? Lychee already caches locally by sha256 of helper, model and
  sanitised input.)
- Budgets: TODO (per-app budget for `/app/marble`? Lychee's own hard cap is `MARBLE_ASSIST_BUDGET_USD`.)
- Logs: TODO (where to see the requests and tokens on Leash's side for the demo.)
- `auto` routing: TODO (which models `auto` picks between, and on what signal.)
- Anything else for the pitch: TODO

## Status

- (a) names, branch questions and risky only ON, in `brain.relearn()`: done.
- Token display (window + `spend.json` tokens): done.
- (b) handoff extraction (`LYCHEE_LLM_HANDOFF=1`): see the PR.
- (c) locate repair: see the PR.
- (d) Option+L next step: see the PR.

Owner decision and pre-registered checks: `LEDGER.md` rows "LLM-ladder decision" and "LLM-ladder checks".
