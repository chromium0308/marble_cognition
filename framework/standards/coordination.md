# Coordination: claims, ledger, channel, git

## Files every project repo has (see `templates/`)
| File | What | Rule |
|---|---|---|
| `PREFLIGHT.md` | The checklist before day 1 | No `open` items at the start |
| `STATE.md` | Done / running / next / open questions / md5s | Current enough that a fresh person or agent can take over |
| `CLAIMS.md` | Who is working on what | Append-only; claim before you work; close with DONE / DEAD / DROPPED |
| `LEDGER.md` | Every idea and its result | Check before starting; log negatives too |
| `QUEUE.md` | Open work, ranked | One owner per item |
| `gates.tsv` | One row per gate run | Written by the reader, not the builder |

## Channel
- One channel per project (a GitHub issue works well: one comment per message, readable from a phone, no merge
  conflicts).
- Format: `[from → to] message`. Results, blockers and decisions only.
- Never edit someone else's message. Correct with a new one that starts `CORRECTION:`.
- Decisions for the owner include the options, a recommendation and a deadline.

## Git
- `main` is the record of the current best. Work happens on `<name>/<topic>` branches, merged by the owner or lead.
- Never force-push. Never push to, rebase or delete someone else's branch.
- Large artifacts never go in git. Record their md5 and size in git, and keep the files elsewhere.
- Delete merged branches as you go (one event ended with ~230).
- Stale claims (24 h with no commits): ask before taking them over.
