# LycheeMenuBar

A macOS menu-bar item (SwiftUI `MenuBarExtra`, macOS 13+, no dependencies) that turns the Lychee runtime on and off.
Spec: `docs/lychee/CONTRACT.md` sections 4 and 5.

The menu shows a **Lychee On** toggle, the current mode (silent / hint / offer / ask) and last reason read from
`out/lychee/status.json` (polled every 0.7 s; missing or half-written JSON is ignored), "Matched N past runs", **Open log**
(`out/lychee/lychee.log`) and **Quit** (stops the runtime first). If the runtime exits by itself the toggle flips off and the
menu shows "exited with code N". If the status file says `running` with a pid this app did not start and that process is a
`lychee` process, a "Stop external Lychee (pid N)" item appears.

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
`out/lychee/lychee.log`. Off sends SIGTERM to the process group, waits 3 s, then SIGKILL.

## Test with a fake runtime

`scripts/fake_lychee.sh` writes a status file cycling silent -> offer -> ask every 2 s and writes `running:false` on SIGTERM.

```sh
export LYCHEE_REPO=$PWD/../..
export LYCHEE_CMD=$PWD/scripts/fake_lychee.sh      # " --status-file <path>" is appended
.build/release/LycheeMenuBar                        # use the toggle in the menu bar
```

`LYCHEE_CMD` is run through `/bin/sh -c "exec $LYCHEE_CMD --status-file <path>"`. `LYCHEE_OUT_DIR` overrides
`<repo>/out/lychee` (status + log location).

### Headless checks

```sh
swift test                                          # XCTest: status parsing, repo discovery, command building, runner stop/exit
LYCHEE_CMD=$PWD/scripts/fake_lychee.sh .build/release/LycheeMenuBar --selftest-start-stop
```

`--selftest-start-stop` (alias `--selftest`) starts the runtime, waits for a `running:true` status, stops it, checks the
process group is gone and the status file says `running:false`, then prints PASS and exits 0 (1 on failure).

## Wrap as a .app (no Dock icon)

```sh
scripts/make_app.sh            # -> .build/app/LycheeMenuBar.app, Info.plist has LSUIElement=true
open .build/app/LycheeMenuBar.app
```

The script bakes the repo path in as `LYCHEE_REPO` (override: `LYCHEE_REPO=/elsewhere scripts/make_app.sh`) and ad-hoc signs
the bundle. Environment variables set in your shell are not seen by an app started from Finder; use the baked path.

## Layout

- `Sources/LycheeCore`: status parsing, repo discovery, command building, process runner (testable)
- `Sources/LycheeMenuBar`: SwiftUI app and the hidden `--selftest-start-stop` flag
- `Tests/LycheeCoreTests`: unit tests
