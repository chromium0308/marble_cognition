# Lychee: popular answers for Option+L

Lychee normally learns only from you. When you press **Option+L** on a page where nothing of yours fits (no routine,
no routine seen once, no "which one?" spot), Lychee can fall back to the **popular answer**: the click most people
make next on this kind of page. It learns this offline from **public** web trajectories (Mind2Web). It is only ever
an **Offer**: nothing runs until you press Tab or the button.

**Status:** post-freeze. This is not part of the 12 Dec submission, and the owner must confirm before it is merged.
It is for the 13 Dec jury demo.

## Build it (one command, on your machine)

This needs a machine that can reach huggingface.co. The sandbox where this was built can't.

```bash
uv run --with ijson python scripts/build_population_prior.py
```

- It downloads the Mind2Web **train** split JSONs (`osunlp/Mind2Web`, `data/train/*.json`) once, into
  `~/.cache/lychee/mind2web/`. The files are large (the size wasn't checked from the sandbox). Re-runs use the cache.
  If Hugging Face asks you to accept terms, accept them on the dataset page, then `export HF_TOKEN=...` and re-run.
  If you already have the data: `--source ~/path/to/Mind2Web`.
- For a quick first try, add `--max-files 1`.
- It runs the pre-registered gate (LEDGER `POP-1`) and prints one line: held-out sites, top-1 accuracy against the
  baseline "nothing", coverage, precision when it offers, and how many risky top-1 steps were blocked. Paste that
  line into `LEDGER.md` as the POP-1 result, whether it passes or fails.
- **Output:** `src/marble_cognition/personal/population_prior.json`. This overwrites the empty file that ships in
  the package. Use `--out` to write somewhere else.

## How Lychee loads it, and how to check

- At start, `Marble` loads `population_prior.json` from the package (`personal/population.py`, `load()`).
- **Setting:** `~/.marble/personal/settings.json` → `{"population_prior": false}` turns it off, and `true` turns it
  on. With no setting it is on **only if the file is non-empty and built from real data** (a FICTIONAL fixture prior is
  never on by default). The shipped file is empty, so the tier is off until you build it.
- **Check:** `uv run python scripts/build_population_prior.py --status --show`. It prints `enabled=True`, the step
  count and source, plus the top popular click for each page type. Use that list to pick a demo page.
- Restart `uv run --extra desktop marble` after building.

## Demo beat (13 Dec)

1. Open a page you've **never worked on** in Lychee Chrome. Pick one whose page type has a popular click in the
   `--show` list, for example a search-results or product page on a shop.
2. Press **Option+L**. Instead of "Nothing I've learned fits here yet.", Lychee shows an Offer tagged
   **Popular answer · Offer**: "Nothing of yours fits here. Most people click 'Filters' next on a page like this. Do
   it?". Pressing `?` shows that it's a popular answer, not yours, and from how many sites.
3. Wait: **nothing happens**. Then press **Tab**. Lychee does that one click, with the usual Undo window where an undo
   exists (links, checkboxes).

What to say:
> "When Lychee knows nothing about you on a page, it doesn't guess silently. It offers what most people do next on a
> page like this, learned from a public dataset of real web sessions, not from anyone's private data. It never fills
> in your values and never sends, pays, deletes or publishes from crowd data. It only offers, and nothing happens until
> you say so."

Rehearse it first. If the chosen page shows "Nothing I've learned fits here yet.", the popular step isn't on that page
(or it's risky, and blocked). Try another page from the `--show` list.

## What it learns, and what it never does

- **Counted, not written.** For each (page type, previous action), Lychee counts what people did next, and how many
  different sites they did it on. A step must be seen on at least 3 sites to be kept (`--min-sites`). The page-type
  classifier (`population.page_type`) is small, hand-written perception. It reads the page's own words and controls.
- **Abstract only.** Steps are keyed by page type plus element role plus normalised name plus action kind. The
  converter drops URLs, typed values, selected values and task text before counting.
- **Clicks only.** Only named links, buttons, tabs, menu items, checkboxes, radios and options. **Never fills**: those
  need your own values.
- **Safety.** Every popular step goes through `routines.is_risky`. A risky one (send, pay, delete, publish, sign in,
  submit, ...) is **never offered** from population data. Lychee moves on to the next safe one, or says nothing fits. A
  popular step is always an Offer, never `automatic`, never earns trust, and is never stored as your routine. It only
  ever appears after Option+L, never on its own. Before offering, Lychee checks that the page has exactly one element
  with that role and name. Risk patterns (`_RISKY_NAME`, `_RISKY_FIELD`) are unchanged.
- **Offline.** No API calls. Fetching happens only in the build script, on your machine.

## Data and licences

| Dataset | Used | Licence | Verified? |
|---|---|---|---|
| Mind2Web (train split) | yes: the builder's source | data **CC BY 4.0**, code MIT | yes, from the README and LICENSE in github.com/OSU-NLP-Group/Mind2Web. Its README asks not to redistribute the unzipped **test** files; the builder never downloads them |
| WebLINX | no | code Apache-2.0; data licence is "the official dataset's", on its Hugging Face card | **not verified** (Hugging Face is unreachable here). Only one demo slice (`tests/demonstrations/candidates_unittest.jsonl`) is on GitHub |
| WebArena | no | code Apache-2.0 | the repo has task configs but no human trajectories |
| MiniWoB++ demos | no | no licence file in github.com/stanfordnlp/miniwob-plusplus-demos | **not verifiable**; also synthetic widget tasks, not real page types |

The built JSON carries Mind2Web's attribution in `source`. Whether to commit a built prior to the repo is the owner's
call (CC BY 4.0 allows sharing adapted material with attribution).
