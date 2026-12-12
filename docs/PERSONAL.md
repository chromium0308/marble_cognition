# Marble Personal

Marble watches the work you do in its own Chrome window, notices what you repeat, and offers to do the rest. It learns
only from you, keeps everything on this computer, and needs no API key.

## Run it

```bash
uv run --extra desktop marble
```

Two windows open: **Marble Chrome** (your browser for work Marble may watch) and a small glass dot, bottom-right.
Options: `--no-tray`, and `--home <folder>` to keep the data somewhere other than `~/.marble/personal`.

## Or: use the Chrome you already have open (`--attach`)

Instead of its own Marble Chrome, Marble can watch a Chrome you start yourself. This is opt-in: plain `marble` still
opens the dedicated Marble Chrome profile.

**Windows** (Command Prompt):

1. Quit every Chrome window. Check the system tray too: Chrome can keep running in the background.
2. Start Chrome with remote debugging:
   ```bat
   "C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222 --user-data-dir="%LOCALAPPDATA%\MarbleChrome"
   ```
   In PowerShell: `& "C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222 --user-data-dir="$env:LOCALAPPDATA\MarbleChrome"`
3. In your `marble_cognition` folder:
   ```bat
   uv run --extra desktop marble --attach
   ```

**macOS**:

1. Quit Chrome (Cmd+Q).
2. `"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --remote-debugging-port=9222 --user-data-dir="$HOME/MarbleChrome"`
3. `uv run --extra desktop marble --attach`

**Why `--user-data-dir`:** recent Chrome (version 136 and later, per Chrome's own announcement) ignores
`--remote-debugging-port` when Chrome runs on your normal, default profile, so Marble can't connect to it. Add
`--user-data-dir=<folder>` with a new folder (or a copy of your profile folder) as above. In plain words: the Chrome
Marble attaches to is a separate profile, and you sign into Gmail, Slack, Linear and so on in it once; the sign-ins are
remembered in that folder for next time. (Not tested on Windows or macOS Chrome here: the Chrome in our test machine is
"Chrome for Testing", which does not have this restriction. Treat the version number as Chrome's claim, not ours.)

To check that Chrome is listening, open `http://127.0.0.1:9222/json/version` in it: you should see a few lines of JSON.
Another port: start Chrome with `--remote-debugging-port=9333` and run `marble --attach --cdp-url http://127.0.0.1:9333`.
Marble only attaches to a Chrome on this computer.

What changes when attached:

- Marble watches every tab in that Chrome, including tabs that were open before it started and tabs you open later,
  **except sites in `deny_origins`** (see Privacy). A tab on a denied site gets nothing from Marble: no script, no
  listener, and nothing is written to `events.jsonl`, not even the address.
- Everything else is the same as in Marble Chrome: secret fields are never stored or filled, Marble pauses before any
  write and acts only on the site where it learned the routine, and Undo and Option+L (Alt+L) work the same.
- **Quit leaves Chrome open.** Quitting Marble (or closing its window) only disconnects: Chrome and every tab stay as they
  were, and Ctrl+Z and Alt+L belong to the page again. Quitting Chrome stops Marble.
- While Chrome runs with `--remote-debugging-port`, any program on this computer can control that Chrome, not just
  Marble. When you're done, quit Chrome and start it normally.

## First run

1. Sign into the sites you work in, **inside the Marble Chrome window**. It is a separate profile: your everyday Chrome
   and its sign-ins are untouched, and Marble sees nothing you do there. Sign-ins are remembered.
2. Work as usual. Marble says nothing until it has seen you do the same thing at least twice.
3. When you start that thing again and pause, the dot turns into a window.

## What it shows

| Window | When |
|---|---|
| Hint | It's only fairly sure. One line, gone after a few seconds. |
| Ask | A new routine, or a spot where you don't always do the same thing (you pick which). |
| Offer | You've approved it a few times, or it can send, pay, delete or publish. You press the button. |
| Done, with Undo | You've approved it enough that it just does it. 5 seconds: the Undo button, or Ctrl+Z in the page. |
| Stopped | It won't do that step alone, or the page wasn't what it expected. It says what it did and didn't do. |

It waits for a pause (your own typing rhythm once it has seen enough, otherwise about 4 seconds), never acts while you
are typing, and any click or keystroke in the page stops it mid-run. If you just carry on working, the window goes away
and nothing is held against the routine.

**Trust, per routine:** Ask, then Offer, then Do. Three approvals in a row move it up one step; saying no or undoing
moves it down. Press `?` in the window to see why: the routine, how often you've done it, and its current step.

In the window, `Tab` accepts and `Esc` dismisses (when the window has focus).

## Do it now: Option+L

Press **Option+L** (Alt+L on Windows) in Marble Chrome to make Marble do what it learned right now, without waiting for
a pause, for its confidence, or for you to have approved it enough times. It looks at what you just did on this page
and does the rest of the best matching routine. If nothing it has learned fits, it tries a routine it has seen you do
only once, from your earlier work (never from what you are doing now). If still nothing fits, it says "Nothing I've
learned fits here yet." and does nothing.

It is still your call for anything that can send, pay, delete or publish: Marble does the steps before that one, then
shows an Offer for the rest and waits for you to press Tab. Everything else you know still holds: the Undo button or
Ctrl+Z for 5 seconds, any click or keystroke in the page stops it, and a run you don't undo counts like an approval.
Option+L does nothing while Marble is already acting, and while paused it only says "Marble is paused."

## Controls

Click the dot (or use the tray icon):

- **What Marble learned**: every routine, each with **Forget**. A forgotten routine stays forgotten.
- **Pause**: stops watching, offering and acting until you resume.
- **Forget everything**: deletes what was watched, every routine and all trust, after a confirm. Your Chrome sign-ins
  stay (delete `~/.marble/personal/chrome-profile` to remove those too).
- **Quit**, or close Marble Chrome. (With `--attach`, Quit disconnects and your Chrome stays open.)

## Privacy

- Everything is in `~/.marble/personal/`: `events.jsonl` (what you did), `trust.json`, `forgotten.json` and the Chrome
  profile. Nothing is sent anywhere.
- Recorded: page addresses without the query string, page titles, what you clicked, what you typed into ordinary fields
  or picked from lists, and a few keys (Enter, Escape, Ctrl+S). Not every keystroke.
- **Passwords, card numbers, one-time codes and IBANs are never stored**, and Marble never fills such a field.
- Those files are not encrypted: anyone who can read your user folder can read them.
- To keep a site out entirely, create `~/.marble/personal/settings.json`:
  `{"deny_origins": ["bank.example"]}` (subdomains included), then restart.

## What it can and can't do

It can open a page, click, fill a field, pick from a list and press Enter, on the site where it learned the routine.
Before and after each step it checks the page; if it can't find exactly one matching element, or nothing changes, it
stops and tells you.

It can't:

- undo a click (a button press, a submit). Undo covers filled fields, picked options, checkboxes and going back;
- act across sites, in other apps, in a Chrome you did not start for `--attach`, or inside frames embedded in a page;
- drag, upload files, or use custom widgets that aren't real buttons, fields or lists;
- tell that two differently worded things are the same: it learns from what the page calls them;
- follow a site that redesigns its buttons. The routine stops matching and has to be learned again.
