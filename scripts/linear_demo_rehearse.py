"""Offline rehearsal of the Slack -> Linear demo, headless, on local fixtures (no Slack, no Linear, no API key).

    uv run python scripts/linear_demo_rehearse.py [--out rehearsal-out] [--headed]

seed -> a message arrives in the chat fixture -> the corner window asks -> accept (Tab) -> Marble fills the Linear
fixture -> paused before "Create issue" -> the person presses it -> Marble verifies the issue appeared.
Then the control: a second message, Esc -> nothing is filled. Screenshots and every window state go to --out.
Exit code 0 only if every check passed.
"""
from __future__ import annotations

import argparse
import asyncio
import functools
import http.server
import json
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from marble_cognition.personal import routines  # noqa: E402
from marble_cognition.personal.app import watch_activity  # noqa: E402
from marble_cognition.personal.brain import Marble  # noqa: E402
from marble_cognition.personal.capture import Capture, EpisodeStore  # noqa: E402
from marble_cognition.trust import TrustLedger  # noqa: E402
import seed_linear_demo  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "personal"
MESSAGE = ("Title: Budget alert fires twice when a call is retried\n"
           "Description: When an agent call is retried after a 429, Leash sends the spend alert a second time and the "
           "dashboard counts the cost twice. Repro: set a $5 budget, force a 429, see two alerts.\n"
           "Priority: High\nLabel: Bug")


def serve(page: Path, prefix: str = "") -> tuple[str, http.server.ThreadingHTTPServer]:
    class H(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def translate_path(self, path):  # every address is the one fixture page (like a single-page app)
            return str(page)

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{httpd.server_address[1]}", httpd


class Window:
    def __init__(self):
        self.on_action = None
        self.states: list[dict] = []

    def render(self, state: dict) -> None:
        self.states.append({"t": round(time.time(), 2), **{k: state.get(k) for k in
                            ("kind", "caption", "title", "quote", "why", "accept", "tag", "text", "body", "rows",
                                                "diff", "dismiss_label", "tokens", "leash")}})

    def last(self) -> dict:
        return self.states[-1] if self.states else {}


async def until(marble, cond, timeout=15.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        await marble.tick()
        if cond():
            return True
        await asyncio.sleep(0.1)
    return False


async def rehearse(out: Path, headed: bool, fallback: bool = False) -> list[tuple[str, bool, str]]:
    from playwright.async_api import async_playwright

    out.mkdir(parents=True, exist_ok=True)
    slack, s1 = serve(FIX / "chat" / "dm.html")
    linear, s2 = serve(FIX / "linear" / "new_issue.html")
    home = Path(tempfile.mkdtemp(prefix="marble-rehearse-"))
    checks: list[tuple[str, bool, str]] = []

    def check(name, ok, detail=""):
        checks.append((name, bool(ok), detail))
        print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""), flush=True)

    n = seed_linear_demo.seed(home, "leash", "Shaurya", slack=slack, linear=linear, slack_path="/client/T0DEMO/D0DEMO")
    check("seed wrote the episodes", n == 50, f"{n} events in {home}")
    if fallback:  # a learned title target the live page doesn't have: Marble must fall back to the prefill address
        ev = home / "events.jsonl"
        ev.write_text(ev.read_text(encoding="utf-8").replace('"Issue title"', '"Issue name (not on this page)"'),
                      encoding="utf-8")

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel="chrome", headless=not headed)
        context = await browser.new_context(viewport={"width": 1100, "height": 700})
        store = EpisodeStore(home)
        win = Window()
        marble = Marble(store=store, learner=routines, window=win, ledger=TrustLedger(home / "trust.json"), home=home)
        append = store.append
        store.append = lambda e: None if marble.muted(e.tab_id, e.ts) else append(e)
        await watch_activity(context, marble.activity)
        await Capture(context, store, marble.on_event).start()
        await marble.relearn()
        hs = marble.handoffs
        check("handoff learned from the seeded episodes", len(hs) == 1 and hs[0].support == 5,
              hs[0].routine().title if hs else "none")
        win.on_action({"kind": "learned"})
        await marble.tick()
        rows = win.last().get("rows") or []
        check("listed in 'What Marble learned'", any("Slack issue from Shaurya → Linear issue" == r["text"] for r in rows),
              "; ".join(r["text"] for r in rows))
        win.on_action({"kind": "keep_all"})
        await marble.tick()

        lin = await context.new_page()
        await lin.goto(linear + "/leash")
        chat = await context.new_page()
        await chat.goto(slack + "/client/T0DEMO/D0DEMO")
        await chat.bring_to_front()
        await chat.wait_for_timeout(3300)  # history settle window in capture.js
        await chat.screenshot(path=str(out / "1_chat_before.png"))

        t0 = time.monotonic()
        await chat.evaluate("m => __arrive('Shaurya', m)", MESSAGE)
        ok = await until(marble, lambda: win.last().get("kind") == "offer")
        st = win.last()
        check("corner window opens on its own when the DM arrives", ok, f"{time.monotonic() - t0:.1f}s")
        check("copy", st.get("title") == "Lychee opened a pull request to create it in Linear: Merge?",
              st.get("title", ""))
        diff = {d.get("field"): (d.get("before"), d.get("after")) for d in st.get("diff") or []}
        check("pull request: subtitle, diff, Merge / Close",
              st.get("caption") == "Pull request" and st.get("accept") == "Merge" and st.get("dismiss_label") == "Close"
              and st.get("quote") == "From Shaurya's Slack message about Leash"
              and diff.get("Title") == ("(empty)", "Budget alert fires twice when a call is retried")
              and diff.get("Priority") == ("(empty)", "High") and diff.get("Label") == ("(empty)", "Bug")
              and set(diff) == {"Title", "Description", "Priority", "Label"}, json.dumps(st)[:200])
        check("cost line", st.get("tokens") in (None, "0 tokens", "Not connected to Leash")
              or str(st.get("tokens", "")).startswith("Leash · model: "), str(st.get("tokens")))
        await chat.screenshot(path=str(out / "2_message_arrived.png"))

        win.on_action({"kind": "accept"})  # Tab
        ok = await until(marble, lambda: (win.last().get("title") or "").startswith("Filled"), 25)
        st = win.last()
        check("filled, paused before Create", ok and st.get("tag") == "Paused before write", st.get("title", ""))
        if fallback:
            await lin.wait_for_load_state("load")
            vals = await lin.evaluate("""() => ({title: document.getElementById('title').innerText.trim(),
                desc: document.getElementById('desc').innerText.trim(), url: location.pathname,
                created: document.querySelectorAll('#issues li').length})""")
            check("fallback: opened the prefill address", vals["url"] == "/leash/new" and "address" in st.get("body", ""),
                  vals["url"])
            check("fallback: title and description prefilled", vals["title"] ==
                  "Budget alert fires twice when a call is retried" and vals["desc"].startswith("When an agent"))
            check("fallback: Marble did NOT press Create", vals["created"] == 0)
            await lin.screenshot(path=str(out / "3b_fallback_prefilled.png"))
            await browser.close()
            s1.shutdown()
            s2.shutdown()
            (out / "window_states_fallback.json").write_text(json.dumps(win.states, indent=1), encoding="utf-8")
            return checks
        vals = await lin.evaluate("""() => ({title: document.getElementById('title').innerText.trim(),
            desc: document.getElementById('desc').innerText.trim(),
            prio: document.getElementById('priority-btn').dataset.value || '',
            label: document.getElementById('labels-btn').dataset.value || '',
            created: document.querySelectorAll('#issues li').length})""")
        check("title from the message", vals["title"] == "Budget alert fires twice when a call is retried", vals["title"])
        check("description from the message", vals["desc"].startswith("When an agent call is retried"), vals["desc"][:50])
        check("priority and label from the message", (vals["prio"], vals["label"]) == ("High", "Bug"),
              f"{vals['prio']}/{vals['label']}")
        check("Marble did NOT press Create", vals["created"] == 0)
        await lin.screenshot(path=str(out / "3_filled_paused.png"))

        await lin.wait_for_timeout(1700)  # past Marble's own mute grace, as a person would be
        await lin.click("#create")  # the person presses Create
        ok = await until(marble, lambda: (win.last().get("text") or "").startswith("Created and checked"), 15)
        check("verified on screen after the person's Create", ok, win.last().get("text", ""))
        await lin.screenshot(path=str(out / "4_created_verified.png"))

        # control: Esc dismisses, nothing happens
        await until(marble, lambda: marble._done is None, 8)
        await chat.bring_to_front()
        await chat.evaluate("m => __arrive('Shaurya', m)", "Stats page shows wrong model for auto\nRouted calls show "
                            "the default model.\nPriority: Medium\nLabel: Bug")
        ok = await until(marble, lambda: win.last().get("kind") == "offer")
        win.on_action({"kind": "dismiss"})  # Esc
        await until(marble, lambda: False, 2)
        n_issues = await lin.evaluate("() => document.querySelectorAll('#issues li').length")
        dlg_hidden = await lin.evaluate("() => document.getElementById('dlg').hidden")
        check("Esc: dismissed, nothing filled or created", ok and n_issues == 1 and dlg_hidden and
              win.last().get("kind") != "offer")
        others = await chat.evaluate("() => 1")
        await chat.evaluate("() => __arrive('Someone Else', 'Lunch?')")
        ok = await until(marble, lambda: win.last().get("kind") == "offer", 3)
        check("a message from someone else asks nothing", not ok and others == 1)

        await browser.close()
    s1.shutdown()
    s2.shutdown()
    (out / "window_states.json").write_text(json.dumps(win.states, indent=1), encoding="utf-8")
    (out / "checks.json").write_text(json.dumps([{"check": c, "ok": o, "detail": d} for c, o, d in checks], indent=1),
                                     encoding="utf-8")
    return checks


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--out", type=Path, default=Path("rehearsal-out"))
    p.add_argument("--headed", action="store_true")
    p.add_argument("--fallback", action="store_true", help="rehearse the prefill-address fallback instead")
    a = p.parse_args(argv)
    checks = asyncio.run(rehearse(a.out, a.headed, a.fallback))
    bad = [c for c, ok, _ in checks if not ok]
    print(f"{len(checks) - len(bad)}/{len(checks)} checks passed; evidence in {a.out}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
