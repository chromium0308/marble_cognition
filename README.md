# marble_cognition

CSEE x OpenAI hackathon, **Marble's computer-use track** (Munich): a computer-use agent that knows when to help and when to stay quiet.

- **The problem:** [`PROBLEM.md`](PROBLEM.md)
- **Agent / team instructions:** [`AGENTS.md`](AGENTS.md)
- **Build brief (learn the rule, earn trust, learn the person):** [`docs/LEARN_THE_RULE.md`](docs/LEARN_THE_RULE.md)
- **Working standard:** [`framework/`](framework/README.md) (12 principles, playbooks, standards)
- **Coordination:** [`PREFLIGHT.md`](PREFLIGHT.md) · [`STATE.md`](STATE.md) · [`CLAIMS.md`](CLAIMS.md) · [`LEDGER.md`](LEDGER.md) · [`QUEUE.md`](QUEUE.md) · [`gates.tsv`](gates.tsv)
- **Organisers' rules (quoted):** [`docs/RULES.md`](docs/RULES.md)

## Using Leash
Every OpenAI client is built by [`src/marble_cognition/llm.py`](src/marble_cognition/llm.py). To route calls through a running Leash Local gateway (OpenAI-compatible, `http://127.0.0.1:4141/v1`), export `OPENAI_BASE_URL=http://127.0.0.1:4141/app/marble/v1` (the `/app/marble` part names this app) and, if you want Leash to pick a small or large model per request, `MARBLE_LLM_MODEL=auto`, which overrides `OPENAI_MODEL` and `OPENAI_LEARNER_MODEL`. Both are optional: unset, calls go to OpenAI directly with the usual models. Structured outputs and Responses API calls pass through unchanged; `OPENAI_API_KEY` is still required. `.env` is not loaded automatically, so export the variables in your shell (or use `uv run --env-file .env`).

## Offline purchase rule pilot

Set `MARBLE_DECIDER=learned-purchase` before running `uv run marble-demo --desk purchase` to try the L10 purchase rules.
The pilot uses the committed rules derived from the four sample requests. Invoice decisions keep their existing rules.
When only one demonstration supports a purchase rule, it may ask where the default would offer.

## Setup
```sh
git clone --recurse-submodules https://github.com/chromium0308/marble_cognition
cd marble_cognition
cp .env.example .env        # add OPENAI_API_KEY; never commit it
docker pull ghcr.io/trycua/linux@sha256:a54f40c5d5153d7d93b401081282d0aadc143bfb4352ea4efe65a3b135a0ae01   # 4.7 GB, do it before the event

# Marble's starters (need uv; the first also needs Chrome)
uv run upstream/make-it-hackathon/starter/first_run.py
uv run upstream/make-it-hackathon/starter/openai_first_run.py            # keyless replay
uv run upstream/make-it-hackathon/starter/openai_first_run.py --live     # sends synthetic screenshots to OpenAI
python upstream/make-it-hackathon/scripts/validate.py
```
