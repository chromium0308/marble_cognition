# LycheeMenuBar

A macOS menu-bar item (SwiftUI `MenuBarExtra`, macOS 13+, no dependencies) that turns the Lychee runtime on and off.
Spec: `docs/lychee/CONTRACT.md` sections 4 and 5.

The menu shows a **Lychee On** toggle, the current mode (silent / hint / offer / ask) and last reason read from
`out/lychee/status.json` (polled every 0.7 s; missing or half-written JSON is ignored), "Matched N past runs", **Open log**
(`out/lychee/lychee.log`) and **Quit** (stops the runtime first). If the runtime exits by itself the toggle flips off and the
menu shows "exited with code N". While Off the menu shows only "Off" and our own exit note ("Stopped"), never a leftover
runtime reason.

**External runtime.** A process counts as an external Lychee runtime only if all of these hold: it is alive and is the pid
named in our `status.json`; its argv (read via sysctl `KERN_PROCARGS2`, no substring matching) contains the `lychee` console
script (or `-m marble_cognition.lychee...`); and the value after `--status-file` is an absolute path that `realpath`-resolves
to our status file. Then the **Lychee On** toggle is disabled with an explanation, and `start()` re-checks this at launch time.
That gate does **not** need a fresh status: a wrong block is only an inconvenience.

**Stop external** is the dangerous direction and is stricter. It additionally needs `running:true` with `updated` less than
10 s old (so the runtime should keep refreshing `updated`; the real runtime does every 2 s), and it records the process start
time (`proc_pidinfo` `PROC_PIDTBSDINFO`) when it is detected. Immediately before SIGTERM, and again before the SIGKILL fallback
(after 3 s), start time, argv and path are re-verified, so a recycled pid is never signalled. Only that one pid is signalled,
never its process group. If the process is alive but its status is stale, the menu says so and tells the user to stop it
themselves; the Stop item is disabled.

**Quitting.** Quit, logout/restart, `killall LycheeMenuBar` and SIGTERM/SIGINT all stop the runtime first (an
`NSApplicationDelegate.applicationShouldTerminate` returning `.terminateLater`, plus a dispatch-source signal handler). Only
SIGKILL or a crash of the app can orphan it; the runtime can detect that with `LYCHEE_PARENT_PID`.

## Build

```sh
cd macos/LycheeMenuBar
swift build -c release
```

## Run

```sh
LYCHEE_REPO=/path/to/marble_cognition swift run -c release LycheeMenuBar
# or the built binary
LYCHEE_REPO=/path/to/marble_cognition .build/release/LycheeMenuBar
```

`LYCHEE_REPO` is optional when the binary lives inside the repo: the app walks up from the executable (then the
current directory) to the first `pyproject.toml` that contains `marble-cognition`.

Toggling On runs `/usr/bin/env uv run lychee --status-file <repo>/out/lychee/status.json` with cwd = repo root, a PATH that
includes `/opt/homebrew/bin:/usr/local/bin:~/.local/bin:~/.cargo/bin`, and stdout/stderr appended to
`out/lychee/lychee.log`. Off sends SIGTERM to the process group, waits 3 s, then SIGKILL. The child gets only fds 0/1/2
(stdin `/dev/null`, stdout/stderr the log; `POSIX_SPAWN_CLOEXEC_DEFAULT`) and these extra variables:

- `LYCHEE_STATUS_FILE`: the status path (same as `--status-file`).
- `LYCHEE_PARENT_PID`: pid of the menu-bar app. The runtime may poll it (for example `os.kill(pid, 0)`) and exit when the
  app has died without stopping it (crash, SIGKILL). Not used by the Python side yet.

## Test with a fake runtime

`scripts/fake_lychee.sh` writes a status file cycling silent -> hint -> offer -> ask every 2 s and writes `running:false` on SIGTERM.

```sh
export LYCHEE_REPO=$PWD/../..
export LYCHEE_CMD=$PWD/scripts/fake_lychee.sh      # " --status-file <path>" is appended
.build/release/LycheeMenuBar                        # use the toggle in the menu bar
```

`LYCHEE_CMD` is run through `/bin/sh -c "exec $LYCHEE_CMD --status-file <path>"`. `LYCHEE_OUT_DIR` overrides
`<repo>/out/lychee` (status + log location).

### Headless checks

```sh
swift test                                          # XCTest: status parsing/freshness, external-process matcher, repo discovery, command building, runner stop/exit
LYCHEE_CMD=$PWD/scripts/fake_lychee.sh .build/release/LycheeMenuBar --selftest-start-stop
LYCHEE_CMD=$PWD/scripts/fake_lychee.sh .build/release/LycheeMenuBar --selftest-signal   # SIGTERM to the app stops the runtime
```

`--selftest-start-stop` (alias `--selftest`) starts the runtime, waits for a `running:true` status, stops it, checks the
process group is gone and the status file says `running:false`, then prints PASS and exits 0 (1 on failure).
`--selftest-signal` starts the runtime, sends SIGTERM to the app itself and checks the same things after the handler ran.

## Wrap as a .app (no Dock icon)

```sh
scripts/make_app.sh            # -> .build/app/LycheeMenuBar.app, Info.plist has LSUIElement=true
open .build/app/LycheeMenuBar.app
```

The script bakes the repo path in as `LYCHEE_REPO` (written with `plutil -replace`, so `&`, `<` or quotes in the path are safe; override: `LYCHEE_REPO=/elsewhere scripts/make_app.sh`) and ad-hoc signs
the bundle. Environment variables set in your shell are not seen by an app started from Finder; use the baked path.

## Layout

- `Sources/LycheeCore`: status parsing, repo discovery, command building, process runner (testable)
- `Sources/LycheeMenuBar`: SwiftUI app and the hidden `--selftest-start-stop` flag
- `Tests/LycheeCoreTests`: unit tests
