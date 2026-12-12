# Preflight: CSEE x OpenAI Hackathon, Marble computer-use track, Munich (deadline 2026-12-12 22:59 UTC)

Mark each item `done`, `n/a: <reason>` or `open`. Not ready while anything is `open`. Checked by: <name>, <date>.
Full guidance: [`framework/playbooks/preflight.md`](framework/playbooks/preflight.md).

## 1. Rules and scoring
- [ ] Scoring rule and final-ranking rule quoted in `docs/RULES.md`: **open**. Event page unreachable on 2026-12-11; repo brief quoted.
- [ ] Prior-work / open-source / AI / team / eligibility rules quoted: **open**
- [x] Deadlines in UTC (and organiser time zone, Europe/Berlin = UTC+1 in December): done (chromium0308, 2026-12-12). Submission **22:59 UTC = 23:59 Berlin, Sat 12 Dec 2026**; internal: feature freeze 19:00 UTC (20:00 Berlin), submit by 22:00 UTC (23:00 Berlin). Qualifying = recorded video; finals live.
- [ ] Allowed outside work and how it's credited: **open**. Planned: Marble starters, openai-agents, Cua, Playwright, the public datasets in the README; credit them in the README and pitch.

## 2. Repos and secrets
- [x] Repos private, visibility verified: done. `gh api repos/chromium0308/marble_cognition -q .visibility` → `private` (2026-12-11).
- [ ] Public-by-rule repos: what goes there: **open** (depends on submission rules)
- [x] Where each key lives (names only): done. `OPENAI_API_KEY` in the git-ignored `.env` (names in `.env.example`).

## 3. Build and deploy
- [ ] Deploy kit copied in (Dockerfile, CI image per commit, one-command deploy/rollback, health check): **open**
- [ ] Tests run off the live machine: **open** (CI runs `scripts/validate.py` + our replay evals)
- [ ] Linear runbook, tested from a clean machine: **open**. Include `docker pull ghcr.io/trycua/linux@sha256:a54f40c5d5153d7d93b401081282d0aadc143bfb4352ea4efe65a3b135a0ae01` (4.7 GB, **before** the event), `uv`, Chrome, Cua Spaces.
- [ ] Full-size timing run on real hardware; fast fallback: **open**. Fallback = keyless replay mode / recorded demo video.

## 4. People and decisions
- [ ] Captain / night deputy / machine operators / submitter: **open**. Team of two people (chromium0308 + one more); builders are AI (Claude, Codex).
- [ ] Decision list (captain-only vs deputy/lead): **open**
- [ ] Agent usage budget for nights; restart plan: **open**. **$75 OpenAI API credit**, shared by everything; log spend in `LEDGER.md`; stop and ask chromium0308 past $50.
- [ ] Model ids the API credit can call: **open**. The first builder to touch the API pastes the `client.models.list()` result here. Until then read ids from `.env` (`OPENAI_LEARNER_MODEL`, `OPENAI_DATA_MODEL`, `OPENAI_MODEL`, `OPENAI_EMBED_MODEL`); never hard-code them.

## 5. Evidence and changes
- [ ] Official-scale scorer/replay built; first official number reconciled: **open**. For this judged track: `evals/` replays all six sample rollouts and checks branch/receipt; a rubric against the judging criteria once known.
- [ ] Post-round review of the 2–3 costliest cases (owner): **open**. For us: the trap cases (P-104, INV-118 vs INV-204).
- [ ] Gate size per change type agreed: **open**
- [ ] Late-change rule and T−60 min freeze: **open**
- [ ] Risk policy from the ranking maths: n/a: single judged round.

## 6. Pitch (judged events)
- [ ] Recording-first plan: **open**. The qualifying video is tonight's main deliverable: record from the real build 20:00–22:00 Berlin (seeded Alex/Sam profiles, teaching shown for real, several takes), edit and submit by 23:00. See `docs/LEARN_THE_RULE.md` §12.
- [ ] Pitch template with production slide: **open**. Architecture, how it plugs into Electron/Cua, privacy (local-first, fictional data), scaling.
- [ ] Pitch owner; two rehearsals scheduled: **open**

## 7. After
- [ ] Lessons file due (date): **open**. Copy `framework/templates/LESSONS.md` to `LESSONS.md` within 48 h.
- [ ] Cleanup plan (branches, repo visibility): **open**
