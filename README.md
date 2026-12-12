# marble_cognition

CSEE x OpenAI hackathon, **Marble's computer-use track** (Munich): a computer-use agent that knows when to help and when to stay quiet.

- **The problem:** [`PROBLEM.md`](PROBLEM.md)
- **Agent / team instructions:** [`AGENTS.md`](AGENTS.md)
- **Build brief (learn the rule, earn trust, learn the person):** [`docs/LEARN_THE_RULE.md`](docs/LEARN_THE_RULE.md)
- **Working standard:** [`framework/`](framework/README.md) (12 principles, playbooks, standards)
- **Coordination:** [`PREFLIGHT.md`](PREFLIGHT.md) · [`STATE.md`](STATE.md) · [`CLAIMS.md`](CLAIMS.md) · [`LEDGER.md`](LEDGER.md) · [`QUEUE.md`](QUEUE.md) · [`gates.tsv`](gates.tsv)
- **Organisers' rules (quoted):** [`docs/RULES.md`](docs/RULES.md)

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
