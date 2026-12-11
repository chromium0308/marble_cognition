# State: marble_cognition
updated: 2026-12-11 UTC   by: setup (Claude)

## Done
- Repo scaffolded with the framework (github.com/Lukallo/framework @ 299422a, vendored in `framework/`).
- Challenge repo added as a submodule: `upstream/make-it-hackathon` @ 1958e83.
- `PROBLEM.md` written from the challenge repo.
## Running (what, where, started, expected end)
- none
## Next
- Paste the event page's rules and judging criteria into `docs/RULES.md`; close the PREFLIGHT §1 items.
- Name the roles (PREFLIGHT §4) and open the project channel (a GitHub issue).
- Build `evals/`: a replay check over the 6 sample rollouts (Principle 1, before ranking ideas).
- Run both starters once: `uv run upstream/make-it-hackathon/starter/first_run.py`, and the keyless replay of `openai_first_run.py`.
## Open questions / decisions waiting
- Interface choice: browser (Playwright) vs desktop (Electron + Cua). Decide after reading the judging criteria.
- See `PROBLEM.md` §7.
## Files (path, md5)
| file | md5 | note |
|---|---|---|
