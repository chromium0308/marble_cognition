"""Cross-site handoff: Slack-like message perception, learned value provenance, the Linear demo copy.

Pre-registered expectations (before running):
- message_fields reads both the labelled form and the plain first-line form.
- From 5 seeded episodes the learner finds ONE handoff, support 5, whose title/description/priority/label steps take
  their values from the message (learned, not written), and holds back "Create issue".
- Paired control: when the typed values do NOT equal the message, no {{message.*}} provenance is learned.
- Capture: a message already on the page (history) is never reported; one that arrives later is, with its sender.
"""
from __future__ import annotations

import asyncio
import functools
import http.server
import importlib.util
import threading
import time
from pathlib import Path

import pytest

from marble_cognition.personal.capture import Capture, EpisodeStore, message_value
from marble_cognition.personal.contracts import PageEvent, Target
from marble_cognition.personal.handoff import (fill, learn_handoffs, message_fields, prefill_url, question,
                                               suggest_handoff)
from marble_cognition.personal.routines import learn

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("seed_linear_demo", ROOT / "scripts" / "seed_linear_demo.py")
seed_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seed_mod)

LABELLED = ("Title: Budget alert fires twice when a call is retried\n"
            "Description: When an agent call is retried after a 429, Leash sends the spend alert a second time.\n"
            "Repro: set a $5 budget, force a 429, see two alerts.\n"
            "Priority: High\nLabel: Bug")


def test_message_fields_labelled_form():
    f = message_fields(LABELLED)
    assert f["title"] == "Budget alert fires twice when a call is retried"
    assert f["description"].startswith("When an agent call is retried") and f["description"].endswith("two alerts.")
    assert f["priority"] == "High" and f["label"] == "Bug"


def test_message_fields_plain_form():
    f = message_fields("\nGateway returns 502\nIt fails after 30s.\nMore detail.\nPriority: Urgent")
    assert f == {"title": "Gateway returns 502", "description": "It fails after 30s.\nMore detail.",
                 "priority": "Urgent"}
    assert message_fields("") == {}


def _events(n=5, **kw):
    return seed_mod.episodes("Shaurya", "leash", "https://app.slack.com", "https://linear.app",
                             "/client/T0DEMO/D0DEMO", "", 1_700_000_000.0, n)


def test_provenance_is_learned_from_episodes():
    hs = learn_handoffs(_events())
    assert len(hs) == 1
    h = hs[0]
    assert h.support == 5 and h.sender == "Shaurya" and h.origin == "https://linear.app"
    assert h.commit is not None and h.commit.target.name == "Create issue"
    vals = [s.value for s in h.steps if s.kind == "input"]
    assert vals == ["{{message.title}}", "{{message.description}}"]
    opts = [s.target.name for s in h.steps if s.kind == "click" and s.target.role == "option"]
    assert opts == ["{{message.priority}}", "{{message.label}}"]
    assert h.routine().title == "Slack issue from Shaurya → Linear issue"
    assert not any(s.target and s.target.name == "Create issue" for s in h.steps)


def test_control_values_not_from_message_get_no_provenance():
    evs = _events()
    for e in evs:  # the person typed something else than the message each time
        if e.kind == "input":
            e.value = f"unrelated {e.ts}"
    hs = learn_handoffs(evs)
    assert all("{{message." not in (s.value or "") for h in hs for s in h.steps)
    assert all(not any(s.kind == "input" for s in h.steps) for h in hs)


def test_one_episode_is_not_enough():
    assert learn_handoffs(_events(1)) == []


def test_messages_do_not_disturb_per_site_routines():
    evs = _events()
    without = [e for e in evs if e.kind != "message"]
    from marble_cognition.personal.capture import EpisodeStore as _S  # noqa: F401
    import tempfile
    with tempfile.TemporaryDirectory() as d1, tempfile.TemporaryDirectory() as d2:
        a, b = EpisodeStore(Path(d1)), EpisodeStore(Path(d2))
        for e in evs:
            a.append(e)
        for e in without:
            b.append(e)
        assert [r.rule_id for r in learn(a.episodes())] == [r.rule_id for r in learn(b.episodes())]


def test_live_suggestion_copy_and_filled_values():
    h = learn_handoffs(_events())[0]
    ev = PageEvent(ts=1_800_000_000.0, tab_id="t", url="https://app.slack.com/client/T0DEMO/D0DEMO",
                   origin="https://app.slack.com", kind="message", target=Target(role="message", name="Shaurya"),
                   value_class="text", value=LABELLED)
    hit = suggest_handoff([h], ev)
    assert hit is not None
    _, s = hit
    assert s.question == "Shaurya has sent you an issue regarding Leash, do you want to create one in Linear?"
    inputs = [st.value for st in s.steps if st.kind == "input"]
    assert inputs[0] == "Budget alert fires twice when a call is retried"
    assert [st.target.name for st in s.steps if st.kind == "click" and st.target.role == "option"] == ["High", "Bug"]
    other = ev.model_copy(update={"target": Target(role="message", name="Someone Else")})
    assert suggest_handoff([h], other) is None
    assert question(h, "Ana") == "Ana has sent you an issue regarding Leash, do you want to create one in Linear?"


def test_missing_priority_drops_its_menu_steps():
    h = learn_handoffs(_events())[0]
    steps = fill(h, {"title": "T", "description": "D", "label": "Bug"})
    names = [st.target.name for st in steps if st.target]
    assert "Priority" not in names and "Labels" in names and "Bug" in names


def test_prefill_url_and_secret_messages():
    h = learn_handoffs(_events())[0]
    url = prefill_url(h, {"title": "A b", "description": "c&d"})
    assert url == "https://linear.app/leash/new?title=A%20b&description=c%26d"
    assert message_value("my password: hunter2") == ("secret", None)
    assert message_value("card 4111 1111 1111 1111") == ("secret", None)
    assert message_value("x" * 5000)[1] == "x" * 2000


# --- capture.js on a Slack-like page --------------------------------------------------------------------------------
class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def server():
    d = ROOT / "tests" / "fixtures" / "personal" / "chat"
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=str(d)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def test_capture_reports_only_arriving_messages(server, tmp_path):
    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as pw:
            try:
                browser = await pw.chromium.launch(channel="chrome", headless=True)
            except Exception as e:  # pragma: no cover
                pytest.skip(f"Chrome can't launch: {e}")
            try:
                context = await browser.new_context()
                store = EpisodeStore(tmp_path)
                await Capture(context, store).start()
                page = await context.new_page()
                await page.goto(server + "/dm.html")
                await page.wait_for_timeout(3300)  # past the history settle window
                await page.evaluate("() => __arrive('Shaurya', 'Gateway returns 502\\nOn streamed calls.')")
                await page.evaluate("() => __arrive('Shaurya', 'and one more thing', true)")
                end = time.monotonic() + 5
                while time.monotonic() < end and len([e for e in store.events() if e.kind == "message"]) < 2:
                    await asyncio.sleep(0.05)
                msgs = [e for e in store.events() if e.kind == "message"]
                assert [m.target.name for m in msgs] == ["Shaurya", "Shaurya"]
                assert msgs[0].value == "Gateway returns 502\nOn streamed calls."
                assert msgs[1].value == "and one more thing"
                assert not any("history" in (m.value or "") for m in msgs)
            finally:
                await browser.close()

    asyncio.run(main())


# --- level 6: the whole demo, headless, on the fixtures ------------------------------------------------------------
@pytest.mark.parametrize("fallback", [False, True])
def test_rehearsal_end_to_end(tmp_path, fallback):
    spec = importlib.util.spec_from_file_location("linear_demo_rehearse", ROOT / "scripts" / "linear_demo_rehearse.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    try:
        checks = asyncio.run(mod.rehearse(tmp_path, headed=False, fallback=fallback))
    except Exception as e:  # pragma: no cover
        if "Executable doesn't exist" in str(e) or "channel" in str(e):
            pytest.skip(f"Chrome can't launch: {e}")
        raise
    bad = [(c, d) for c, ok, d in checks if not ok]
    assert not bad, bad


def test_rerendered_history_is_not_a_new_message(server, tmp_path):
    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as pw:
            try:
                browser = await pw.chromium.launch(channel="chrome", headless=True)
            except Exception as e:  # pragma: no cover
                pytest.skip(f"Chrome can't launch: {e}")
            try:
                context = await browser.new_context()
                store = EpisodeStore(tmp_path)
                await Capture(context, store).start()
                page = await context.new_page()
                await page.goto(server + "/dm.html")
                await page.wait_for_timeout(3300)
                # the list re-renders the history item (virtual scrolling), then a genuinely new message arrives
                await page.evaluate("() => __arrive('Shaurya', 'Old message from history: should never be reported')")
                await page.evaluate("() => __arrive('Shaurya', 'New one')")
                await page.wait_for_timeout(800)
                assert [e.value for e in store.events() if e.kind == "message"] == ["New one"]
            finally:
                await browser.close()

    asyncio.run(main())
