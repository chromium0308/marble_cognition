# Backend seam (for a new frontend)

What exists today. There is **no HTTP or socket API**: Python drives a Chrome page through Playwright, injects the overlay
scripts, and talks to them through one binding. Paths are under `src/marble_cognition/`.

## Entry points

| Entry | What it is |
|---|---|
| `marble-demo` (`browser/app.py:main`) | CLI. Opens a desk (`--desk invoice\|purchase\|expense`), headed, until the window closes. `--smoke` is headless |
| `browser.app.open_desk(browser, desk, case_id, out=, reversible=, teach=, **DeskRuntime parts)` | Programmatic: offline context, installs the bridge, loads the desk, returns a started `DeskRuntime` |
| `browser.runtime.DeskRuntime` | The loop. `attach()` before `goto`, `start()` after, then `run(until=, timeout_s=)` |
| `browser.teach.TeachController.per_user(root)` | Teach mode, passed as `teach=` (purchase desk) |
| `scripts/demo_v2.py`, `scripts/trust_pack.py` | Scripted recording shots; earns trust rungs into a given `--trust-file` |

`uv run marble-eval` scores the offline learning gates; `uv run marble-eval replay-samples` replays the bundled sample rollouts
and writes `out/backtest.json`.

## The bridge

- Page to Python: `window.marbleBridge({kind, ...})` (`browser/overlay.py`). Messages queue in `rt.inbox`;
  `DeskRuntime.handle(msg)` processes them.
- Python to page: `window.__marble.render(view)` and `window.__teach.render(view)`.
- A new frontend replaces `browser/overlay.js` and `browser/teach.js` and keeps these messages and views. A frontend
  outside the page needs its own transport that fills `rt.inbox` and reads the views (`DeskRuntime._push`,
  `TeachController._push`); that does not exist today.
- `overlay.js` also ignores the agent's own DOM events between `__marble.execBegin()` and `execEnd()`, and exposes
  `__marble.state()`, which the tests and smoke read.

## State the overlay consumes

`__marble.render(view)`, sent only when it changes:

| Key | Meaning |
|---|---|
| `mode` | `silent`, `hint`, `offer`, `ask`, `act`, `review` (`models.Mode`) |
| `label`, `verb` | the proposed action, and `accept` or `open` |
| `question` | shown in `ask` |
| `reason` | why, for the `?` card |
| `status`, `ok` | short result line and whether it succeeded |
| `undo` | true while the 5 s Ctrl+Z window is open |
| `card` | review card in `review`: `case`, `kind` (`ready`/`draft`), `title`, `steps[{label,meta,why}]`, `diff[{field,before,after}]`, `checks[{name,ok,detail}]`, `question`, `buttons` (`gaps.ReviewCard.view`) |
| `profiles`, `user`, `know` | people picker (`{id,name}`), current id, learned items (`{text,kind,key}`) |
| `trust` | rows `{say, badge, progress, recent}` (empty without `--trust`) |

`__teach.render(view)`: `stage` (`idle`, `why`, `thinking`, `learned`, `problem`), `lines`, `case`, `cases`,
`rules` (`{id,text,support,source,endorsed}`), `pinned`, `notice`, `ok`, `why_default`.

## Calls back into Python

| `kind` (payload) | Does |
|---|---|
| `hello` | page (re)loaded: reset the desk state and repaint |
| `event` (`event: {t_ms,type,target,value}`) | the person's `click`, `type`, `select`, `focus`, `blur`, `observe` |
| `activity` (`last_key_ms, last_pointer_ms, editable`) | quiet-policy inputs |
| `visibility` (`hidden`), `focus` (`focused`) | away detection (fill in the gaps) |
| `accept`, `dismiss`, `answer` (`text`) | Tab on an offer, Esc, reply to a question |
| `undo` | Ctrl+Z inside the window: restore the desk, and the rule loses trust |
| `why` (`open`) | log only |
| `profile` (`user_id`) | switch person (`new` for a fresh one) |
| `forget` (`what`, `key`) | forget one learned item, or `what="me"` |
| `reset_trust` | clear this person's ladder |
| `review` (`choice`: `merge`, `checkout`, `close`) | fill in the gaps: write and verify, fill without saving, or drop |
| `teach_why` (`text`), `teach_edit` (`text`), `teach_skip` | learn or relearn from the demonstration with that reason |
| `teach_keep`, `teach_discard` | save or drop the learned card |
| `teach_forget` (`id`), `teach_goto` (`case`) | forget a rule; open a case |

Trust has no "set rung" call: it moves from outcomes (accept, dismiss, edit, undo, unverified) and `reset_trust`.

## State on disk

- `data/profiles/<user>/`: seeded people. The CLI works on a copy under `--out` unless `--persist`.
- `data/learned/` (git-ignored): teach rules and demos per person (`--learned-dir`), `trust.json` (`--trust-file`).
- `data/learner_cache/`: replay entries (the two tracked ones are fake-client output, not model responses).
- `out/`: desk pages and screenshots.
