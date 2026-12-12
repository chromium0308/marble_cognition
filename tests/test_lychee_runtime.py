"""Lychee L4: runtime state machine (fake pages, fake clock, fake executor) and the headless end-to-end smoke story."""
from __future__ import annotations

import json
import os
import sys
import time

import pytest

from marble_cognition.lychee.desks import DESKS_DIR
from marble_cognition.lychee.executor import ExecResult
from marble_cognition.lychee.recipe import Recipe, RecipeStore
from marble_cognition.lychee.runtime import SEEDS, UNDO_MS, LycheeRuntime

MSGS = json.loads((DESKS_DIR / "messages.json").read_text(encoding="utf-8"))
BUG = {"id": "M-4", "author": "Marcus Webb", "time": "10:47", "text": MSGS["queue"][0]["text"],
       "permalink": "https://northwind.slack.test/archives/bugs/p4", "replies": 0}
CHAT = {"id": "M-5", "author": "Priya", "time": "11:03", "text": "lunch at 1?", "permalink": "https://x/p5", "replies": 0}


def live_recipe() -> Recipe:
    m2 = MSGS["seed"][1]
    return Recipe.from_dict({
        "recipe_id": "live-1", "provenance": "live", "source": {**m2, "msg_id": "M-2"}, "ticket": "SHOP-101",
        "fields": {"summary": "Checkout button does nothing on Safari", "steps": "1. add item\n2. click Checkout",
                   "component": "Checkout", "labels": ["safari", "regression"], "priority": "P2", "link": "https://x/p2"},
        "steps": [{"app": "slack", "type": "click", "target": "x"}] * 8, "duration_ms": 40000})


class FakePage:
    def __init__(self, data=None):
        self.data, self.views = data, []

    def is_closed(self):
        return False

    def wait_for_timeout(self, ms):
        pass

    def evaluate(self, script, arg=None):
        if "window.__slack" in script:
            return self.data
        self.views.append(arg)


class FakeExecutor:
    def __init__(self):
        self.filed, self.undone, self.replied = [], [], []
        self.refuse = ""  # a draft / half-filled form is in the way
        self.fail_reply = ""  # the reply step breaks after the ticket exists

    def file_issue(self, msg_id, fields, progress=lambda _t: None):
        if self.refuse:
            return ExecResult(False, self.refuse, refused=True)
        progress("Filing…")
        self.filed.append((msg_id, fields))
        return ExecResult(True, "Filed SHOP-102", "SHOP-102", "https://northwind.jira.test/browse/SHOP-102", elapsed_s=0.1)

    def send_reply(self, msg_id, key, progress=lambda _t: None):
        if self.fail_reply:
            return ExecResult(False, f"{key} created, reply failed: {self.fail_reply}", key, "u")
        self.replied.append((msg_id, key))
        return ExecResult(True, f"Filed {key} · replied in thread", key, "u", "R-1", f"Filed {key}: u", 0.1)

    def undo(self, msg_id, ticket, reply_id):
        self.undone.append((msg_id, ticket, reply_id))
        return ExecResult(True, f"Undone: deleted the reply and {ticket}", ticket)


class Rig:
    def __init__(self, tmp_path, messages, recipes=None):
        self.t = 1_000_000
        self.slack = FakePage({"messages": messages, "open": None})
        self.jira = FakePage()
        self.ex = FakeExecutor()
        recipes = RecipeStore([SEEDS]).all() + [live_recipe()] if recipes is None else recipes
        self.rt = LycheeRuntime(self.slack, self.jira, recipes, out_dir=tmp_path, executor=self.ex, clock=lambda: self.t,
                                validate=False, log=lambda _t: None)
        self.rt.tick()

    def act(self, key=None, pointer=None, editable=False, app="slack"):
        self.rt.handle({"kind": "activity", "app": app, "last_key_ms": key, "last_pointer_ms": pointer, "editable": editable})

    def advance(self, ms):
        self.t += ms
        self.rt.tick()


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path, [BUG])  # first read: M-4 is the only message, so it is the one in view


def test_waits_for_a_pause_then_offers(rig):
    rig.act(pointer=rig.t)
    rig.advance(300)
    assert rig.rt.mode == "silent" and "moved" in rig.rt.reason
    rig.advance(1200)
    assert rig.rt.mode == "offer" and rig.rt.headline.startswith("Matched to 5 past runs")
    assert rig.slack.views[-1]["chip"] == "Tab to file this as a bug"


def test_never_offers_while_typing_or_with_a_caret_in_a_field(rig):
    rig.act(key=rig.t, pointer=rig.t, editable=True)
    rig.advance(5000)
    assert rig.rt.mode == "silent" and "text field" in rig.rt.reason
    rig.act(key=rig.t, pointer=rig.t, editable=False)
    rig.advance(1000)
    assert rig.rt.mode == "silent" and "typed" in rig.rt.reason
    rig.advance(2000)
    assert rig.rt.mode == "offer"


def test_chatter_stays_silent_and_says_why(tmp_path):
    r = Rig(tmp_path, [CHAT])
    r.advance(5000)
    assert r.rt.mode == "silent" and "not a bug report" in r.rt.reason


def test_no_recipes_means_no_offer(tmp_path):
    r = Rig(tmp_path, [BUG], recipes=[])
    r.advance(5000)
    assert r.rt.mode == "silent" and "haven't learned" in r.rt.reason


def accept_msg(rt):
    """What the overlay sends: an accept naming the card it was pressed on (the offer, or the flow's stage)."""
    return {"kind": "accept", "stage": rt.flow.stage if rt.flow is not None else "offer"}


def accept_all(rig, answer=0):
    rig.advance(3000)
    assert rig.rt.mode == "offer"
    rig.rt.handle(accept_msg(rig.rt))
    assert rig.rt.mode == "ask"
    asked = []
    while rig.rt.mode == "ask":  # every question, in order: the first option for labels, `answer` for priority
        field = rig.rt.flow.open_ask().field
        asked.append(field)
        rig.rt.handle({"kind": "answer", "index": answer if field == "priority" else 0})
    assert rig.rt.mode == "preview" and asked and "priority" in asked


def file_and_reply(rig, t_ms=None):
    """Tab on the preview files the Jira issue; the card then asks about the reply; Tab again sends it."""
    rig.rt.handle(accept_msg(rig.rt))
    assert rig.rt.mode == "reply" and not rig.ex.replied
    rig.rt.handle({**accept_msg(rig.rt), **({"t_ms": t_ms} if t_ms else {})})


def test_ask_preview_execute_and_undo(rig):
    accept_all(rig, answer=1)
    rows = dict(rig.slack.views[-1]["fields"])
    assert rows["Priority"] == "P2" and rows["Reply in M-4"].startswith("Filed SHOP-<n>: https://")
    assert list(rows)[:6] == ["Summary", "Steps to reproduce", "Component", "Labels", "Priority", "Slack link"]
    assert not rig.ex.filed  # nothing is written before the Tab on the preview
    rig.rt.handle(accept_msg(rig.rt))
    v = rig.slack.views[-1]
    assert v["mode"] == "reply" and not rig.ex.replied  # Jira is filed; Slack waits for its own confirmation
    assert v["chip"] == "Filed SHOP-102. Reply in thread M-4?" and "Filed SHOP-102: https://northwind.jira.test/browse/SHOP-102" in v["sub"]
    assert v["hint"] == "Tab to send the reply, Esc to skip"
    rig.rt.handle(accept_msg(rig.rt))
    assert rig.ex.replied == [("M-4", "SHOP-102")]
    msg_id, fields = rig.ex.filed[0]
    assert msg_id == "M-4" and fields["priority"] == "P2" and fields["component"] == "Checkout"
    assert "firefox" in fields["labels"] and fields["link"].endswith("p4")
    assert rig.rt.mode == "done" and rig.slack.views[-1]["undo"] == 5
    rig.advance(2000)
    assert rig.slack.views[-1]["undo"] == 3
    rig.rt.handle({"kind": "undo"})
    assert rig.ex.undone == [("M-4", "SHOP-102", "R-1")]
    assert "M-4" not in rig.rt.filed


def test_undo_window_closes_after_five_seconds(rig):
    accept_all(rig)
    file_and_reply(rig)
    rig.advance(UNDO_MS + 100)
    rig.rt.handle({"kind": "undo"})
    assert not rig.ex.undone and rig.rt.mode == "silent" and rig.rt.filed["M-4"] == "SHOP-102"


def test_esc_dismisses_this_message_and_two_dismissals_silence_it(rig):
    rig.advance(3000)
    rig.rt.handle({"kind": "dismiss"})
    rig.advance(3000)
    assert rig.rt.mode == "silent" and "dismissed" in rig.rt.reason  # waits for the next move
    rig.rt.handle({"kind": "activity", "app": "slack", "last_action_ms": rig.t, "last_pointer_ms": rig.t})
    rig.advance(3000)
    assert rig.rt.mode == "offer"
    rig.rt.handle({"kind": "dismiss"})
    rig.rt.handle({"kind": "activity", "app": "slack", "last_action_ms": rig.t + 1, "last_pointer_ms": rig.t + 1})
    rig.advance(6000)
    assert rig.rt.mode == "silent" and "dismissed 2" in rig.rt.reason
    assert not rig.ex.filed


def test_esc_in_preview_cancels_without_writing(rig):
    accept_all(rig)
    rig.rt.handle({"kind": "dismiss"})
    assert rig.rt.flow is None and not rig.ex.filed and rig.rt.dismissals_case["M-4"] == 1


def test_events_during_execution_are_not_a_demonstration(rig):
    rt = rig.rt
    rt._exec_window = (rig.t - 10, rig.t + 10)
    rt._on_event({"app": "jira", "type": "click", "target": "Create issue", "t_ms": rig.t, "value": None})
    assert rt.recorder.stage == "idle"
    rt._on_event({"app": "slack", "type": "click", "target": "Open thread M-4", "t_ms": rig.t + 5000, "value": None})
    assert rt.recorder.stage == "reading" and rt.demo_msg == "M-4"


def test_status_file_is_atomic_and_marks_exit(rig, tmp_path):
    rig.advance(3000)
    data = json.loads((tmp_path / "status.json").read_text())
    assert data["running"] is True and data["mode"] == "offer" and data["matched_runs"] == 5 and data["pid"]
    assert not list(tmp_path.glob("*.tmp"))
    rig.rt.close()
    assert json.loads((tmp_path / "status.json").read_text())["running"] is False


def test_end_to_end_smoke_story(tmp_path, capfd):
    from marble_cognition.lychee.smoke import smoke

    try:
        code = smoke(tmp_path)
    except Exception as e:  # no browser at all
        if "Executable doesn't exist" in str(e):
            pytest.skip(f"no browser: {e}")
        raise
    out = capfd.readouterr().out
    assert code == 0, out
    assert "FAIL" not in out


# --- round 2: heartbeat, parent watch, learned line, accept-to-reply timing ----------------------------------------------
def test_status_file_heartbeat_keeps_updated_fresh(rig, tmp_path):
    rig.advance(3000)
    f = tmp_path / "status.json"
    first = f.stat().st_mtime_ns
    rig.rt._status_at = time.monotonic()  # just written, nothing changed: no rewrite
    rig.rt.write_status()
    assert f.stat().st_mtime_ns == first
    rig.rt._status_at = time.monotonic() - 2.0  # 2 s of nothing: rewritten anyway
    rig.rt.write_status()
    assert f.stat().st_mtime_ns > first
    assert json.loads(f.read_text())["running"] is True and not list(tmp_path.glob("*.tmp"))


posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals / process model: Windows has no SIGTERM delivery")


@posix_only
def test_parent_pid_gone_stops_the_loop(tmp_path, monkeypatch):
    import subprocess
    import sys

    from marble_cognition.lychee import runtime

    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()  # reaped: the pid no longer exists
    r = Rig(tmp_path, [BUG])
    r.rt.parent_pid = os.getpid()
    assert not r.rt.parent_gone()
    r.rt.parent_pid = p.pid
    assert r.rt.parent_gone()
    monkeypatch.setattr(runtime, "PARENT_CHECK_S", 0.0)
    r.rt.run(timeout_s=5)
    assert r.rt.stopped and "parent process" in r.rt.stop_reason


def test_learned_line_clears_when_the_next_message_arrives(tmp_path):
    r = Rig(tmp_path, [CHAT])
    r.rt._flash("Learned: x", ms=4000, kind="learned")
    r.advance(500)
    assert r.slack.views[-1].get("status") == "Learned: x"
    r.slack.data = {"messages": [CHAT, BUG], "open": None}
    r.advance(300)
    assert "status" not in r.slack.views[-1]


def test_learned_line_expires_after_four_seconds(tmp_path):
    from marble_cognition.lychee.runtime import LEARNED_MS

    assert LEARNED_MS == 4000
    r = Rig(tmp_path, [CHAT])
    r.rt._flash("Learned: x", ms=LEARNED_MS, kind="learned")
    r.advance(3500)
    assert r.slack.views[-1].get("status") == "Learned: x"
    r.advance(1000)
    assert "status" not in r.slack.views[-1]


def test_done_in_counts_from_the_accept_keypress(rig):
    accept_all(rig)
    file_and_reply(rig, t_ms=rig.t - 3000)  # second Tab pressed 3 s ago (page clock); the first write took 0.1 s
    assert 3.0 <= rig.rt.results[-1].elapsed_s < 3.5
    assert rig.slack.views[-1]["sub"] in ("Done in 3.1 s", "Done in 3.0 s")


def test_why_hint_names_the_key_that_works_in_a_text_field(rig):
    rig.advance(3000)
    assert "Ctrl+/" in rig.slack.views[-1]["hint"]


# --- stopping: SIGTERM must be a clean exit 0 with running:false, every time ------------------------------------------------
def _descendants(pid):
    import subprocess

    rows = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True).stdout.split()
    kids = {}
    for a, b in zip(rows[::2], rows[1::2]):
        kids.setdefault(int(b), []).append(int(a))
    out, todo = [], [pid]
    while todo:
        for c in kids.get(todo.pop(), []):
            out.append(c)
            todo.append(c)
    return out


def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


@posix_only
@pytest.mark.parametrize("round_", range(10))
def test_sigterm_is_a_clean_exit_with_running_false(tmp_path, round_):
    import signal
    import subprocess
    import sys

    status = tmp_path / "status.json"
    p = subprocess.Popen([sys.executable, "-m", "marble_cognition.lychee.app", "--headless", "--status-file", str(status),
                          "--out", str(tmp_path / "out")], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and p.poll() is None:
            try:
                if json.loads(status.read_text()).get("running") is True:
                    break
            except (OSError, ValueError):
                pass
            time.sleep(0.1)
        else:
            out = p.communicate(timeout=5)[0] if p.poll() is not None else ""
            if "Executable doesn't exist" in out:
                pytest.skip("no browser")
            pytest.fail(f"never reached running:true: {out[-400:]}")
        time.sleep(0.1 * (round_ % 5))  # land the signal at different points of the loop
        kids = _descendants(p.pid)
        p.send_signal(signal.SIGTERM)
        out = p.communicate(timeout=5)[0]
        assert p.returncode == 0, out[-600:]
        assert "reentrant" not in out and "Traceback" not in out, out[-600:]
        assert json.loads(status.read_text())["running"] is False
        time.sleep(0.5)
        assert not [k for k in kids if _alive(k)], f"leftover browser processes: {[k for k in kids if _alive(k)]}"
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()


def test_labels_and_priority_are_both_asked_and_none_means_no_labels(rig):
    rig.advance(3000)
    rig.rt.handle(accept_msg(rig.rt))
    seen = []
    while rig.rt.mode == "ask":
        v = rig.slack.views[-1]
        seen.append((rig.rt.flow.open_ask().field, v["options"]))
        rig.rt.handle(accept_msg(rig.rt))  # Tab during a question never files
        assert not rig.ex.filed
        ask = rig.rt.flow.open_ask()
        pick = len(ask.options) - 1 if ask.field == "labels" else 0
        rig.rt.handle({"kind": "answer", "index": pick})
    fields = [f for f, _ in seen]
    assert fields[0] == "labels" and "priority" in fields, seen
    assert seen[0][1][-1] == "(no labels)"
    rig.rt.handle(accept_msg(rig.rt))  # preview -> Jira
    assert rig.ex.filed[0][1]["labels"] == ""


# --- review round: separate reply confirmation, partial failure, drafts, thread switch, races, errors -------------------------
def test_esc_on_the_reply_skips_it_keeps_the_ticket_and_offers_undo(rig):
    accept_all(rig)
    rig.rt.handle(accept_msg(rig.rt))
    rig.rt.handle({"kind": "dismiss"})  # Esc on the reply card
    assert not rig.ex.replied and rig.rt.filed["M-4"] == "SHOP-102"
    v = rig.slack.views[-1]
    assert v["mode"] == "done" and v["undo"] == 5 and "reply skipped" in v["status"]
    rig.rt.handle({"kind": "undo"})
    assert rig.ex.undone == [("M-4", "SHOP-102", "")]  # no reply to delete: only the ticket
    assert rig.rt.dismissals == 0  # skipping a reply is not a dismissal of the offer


def test_reply_failure_keeps_the_key_marks_filed_and_offers_undo(rig):
    rig.ex.fail_reply = "stopped at 'open the thread'"
    accept_all(rig)
    file_and_reply(rig)
    assert rig.rt.filed["M-4"] == "SHOP-102"  # never re-offered: the next Tab cannot file a duplicate
    v = rig.slack.views[-1]
    assert v["mode"] == "done" and "SHOP-102 created, reply failed" in v["status"] and v["undo"] == 5
    rig.advance(6000)
    assert rig.rt.mode == "silent" and "already filed" in rig.rt.reason
    rig.rt.handle(accept_msg(rig.rt))
    assert len(rig.ex.filed) == 1


def test_refusal_to_overwrite_work_shows_a_clear_card_and_writes_nothing(rig):
    rig.ex.refuse = "You have an unsent draft in M-4; Lychee won't overwrite it"
    accept_all(rig)
    rig.rt.handle(accept_msg(rig.rt))
    v = rig.slack.views[-1]
    assert rig.rt.flow is None and not rig.ex.filed and not rig.rt.filed
    assert v["status"] == "Not done: You have an unsent draft in M-4; Lychee won't overwrite it" and v["ok"] is False


def test_opening_another_thread_cancels_the_flow(rig):
    accept_all(rig)
    rig.slack.data = {"messages": [BUG, CHAT], "open": "M-5"}
    rig.advance(300)
    assert rig.rt.flow is None and not rig.ex.filed
    rig.rt.handle(accept_msg(rig.rt))
    assert not rig.ex.filed


def test_opening_another_thread_on_the_reply_card_skips_the_reply(rig):
    accept_all(rig)
    rig.rt.handle(accept_msg(rig.rt))
    rig.slack.data = {"messages": [BUG, CHAT], "open": "M-5"}
    rig.advance(300)
    assert rig.rt.flow is None and not rig.ex.replied and rig.rt.filed["M-4"] == "SHOP-102"
    assert rig.slack.views[-1]["undo"] > 0


def test_open_thread_and_tab_in_one_batch_never_mix_messages(tmp_path):
    other = {**BUG, "id": "M-7", "text": "Search results page crashes when I filter by price", "permalink": "https://x/p7"}
    r = Rig(tmp_path, [other, BUG])  # the newest message (M-4) is the one decided on
    r.advance(3000)
    assert r.rt.mode == "offer" and r.rt.match_msg == "M-4"
    r.slack.data = {"messages": [other, BUG], "open": "M-7"}
    r.rt._read_slack()  # an Open thread click in the same pump moves the focus to M-7, but nothing is re-decided yet
    assert r.rt.focus == "M-7"
    r.rt.handle(accept_msg(r.rt))  # Tab in the same batch: must not build M-7's flow from M-4's match
    assert r.rt.flow is None and not r.ex.filed


def test_message_text_changing_under_a_flow_cancels_the_write(rig):
    accept_all(rig)
    rig.slack.data = {"messages": [{**BUG, "text": BUG["text"] + " (edited)"}], "open": None}
    rig.rt._read_slack()
    rig.rt.handle(accept_msg(rig.rt))
    assert not rig.ex.filed and rig.rt.flow is None


def test_a_policy_error_goes_silent_with_the_reason_and_drops_the_offer(rig):
    rig.advance(3000)
    assert rig.rt.mode == "offer"

    def boom(*a, **k):
        raise ValueError("kaput")

    rig.rt.policy.decide = boom
    rig.advance(300)
    assert rig.rt.mode == "silent" and rig.rt.reason.startswith("error: ValueError: kaput")
    rig.rt.handle(accept_msg(rig.rt))
    assert rig.rt.flow is None
    assert json.loads((rig.rt.status_file).read_text())["mode"] == "silent"


def test_executor_refuses_a_half_filled_form_and_an_unsent_draft(tmp_path):
    """The real executor against the real desks: nothing of the person's is discarded or overwritten."""
    from playwright.sync_api import sync_playwright

    from marble_cognition.lychee.desks import jira_url, slack_url
    from marble_cognition.lychee.executor import Executor

    fields = {"summary": "Checkout button does nothing", "steps": "1. click", "component": "Checkout", "labels": "x",
              "priority": "P2", "link": "https://northwind.slack.test/archives/bugs/p2"}
    with sync_playwright() as pw:
        try:
            b = pw.chromium.launch(channel="chrome", headless=True)
        except Exception as e:
            pytest.skip(f"no browser: {e}")
        ctx = b.new_context(offline=True)
        slack, jira = ctx.new_page(), ctx.new_page()
        slack.goto(slack_url())
        jira.goto(jira_url())
        ex = Executor(slack, jira)
        # a half-filled Jira form
        jira.get_by_role("button", name="Create issue", exact=True).click()
        jira.get_by_label("Summary", exact=True).fill("My own half-written ticket about search")
        r = ex.file_issue("M-2", fields)
        assert r.refused and "half-filled Jira form" in r.message
        assert jira.get_by_label("Summary", exact=True).input_value() == "My own half-written ticket about search"
        assert jira.evaluate("window.__jira.issues().length") == 3
        jira.get_by_role("button", name="Cancel", exact=True).click()
        # S-2: only a choice (Priority, or a Component other than the default) is also the person's work
        for label, value in (("Priority", "P1"), ("Component", "Accounts")):
            jira.get_by_role("button", name="Create issue", exact=True).click()
            jira.get_by_label(label, exact=True).select_option(value)
            r = ex.file_issue("M-2", fields)
            assert r.refused and "half-filled Jira form" in r.message, (label, r)
            assert jira.get_by_label(label, exact=True).input_value() == value
            assert jira.evaluate("window.__jira.issues().length") == 3
            jira.get_by_role("button", name="Cancel", exact=True).click()
        # an unsent draft in the message's thread
        slack.get_by_role("button", name="Open thread M-2").click()
        slack.get_by_label("Reply", exact=True).fill("looking into it, one sec")
        r = ex.file_issue("M-2", fields)
        assert r.refused and "unsent draft in M-2" in r.message
        assert jira.evaluate("window.__jira.issues().length") == 3
        # clear again: it files, then the reply refuses to overwrite a draft written in the meantime
        slack.get_by_label("Reply", exact=True).fill("")
        r = ex.file_issue("M-2", fields)
        assert r.ok and r.ticket
        slack.get_by_label("Reply", exact=True).fill("second thoughts")
        r2 = ex.send_reply("M-2", r.ticket)
        assert r2.refused and r2.ticket == r.ticket and "unsent draft" in r2.message
        assert slack.get_by_label("Reply", exact=True).input_value() == "second thoughts"
        # B2: the reply step fails after Create (the Open thread button is gone): the key survives in the result
        slack.get_by_label("Reply", exact=True).fill("")
        slack.evaluate("() => [...document.querySelectorAll('button')].find(b => b.textContent.trim() === 'Open thread M-2').remove()")
        ex.timeout_ms = 800
        r3 = ex.send_reply("M-2", r.ticket)
        assert not r3.ok and r3.ticket == r.ticket and "reply failed" in r3.message and "open the thread" in r3.message
        ctx.close()
        b.close()


@posix_only
@pytest.mark.parametrize("delay", [1.2, 1.6, 2.0, 2.4])
def test_sigterm_during_startup_still_writes_running_false(tmp_path, delay):
    import signal
    import subprocess
    import sys

    status = tmp_path / "status.json"
    p = subprocess.Popen([sys.executable, "-m", "marble_cognition.lychee.app", "--headless", "--status-file", str(status),
                          "--out", str(tmp_path / "out")], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        time.sleep(delay)
        if p.poll() is not None:
            pytest.skip("exited before the signal")
        p.send_signal(signal.SIGTERM)
        out = p.communicate(timeout=15)[0]
        assert p.returncode == 0, out[-600:]
        assert status.exists(), f"no status file after SIGTERM at {delay}s: {out[-300:]}"
        assert json.loads(status.read_text())["running"] is False
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()


# --- polish round ---------------------------------------------------------------------------------------------------------
def test_pid_alive_never_signals_and_sees_a_finished_process():
    import subprocess

    from marble_cognition.lychee.runtime import _pid_alive

    assert _pid_alive(os.getpid())
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    assert not _pid_alive(p.pid)


def test_open_thread_and_tab_in_one_batch_at_the_preview_does_not_file(rig):
    accept_all(rig)
    # "Open thread M-5" and Tab arrive together: no tick has seen the switch yet
    rig.slack.data = {"messages": [BUG, CHAT], "open": "M-5"}
    rig.rt.handle(accept_msg(rig.rt))
    assert not rig.ex.filed and rig.rt.flow is None and not rig.rt.filed


def test_open_thread_and_tab_in_one_batch_at_the_reply_card_does_not_send(rig):
    accept_all(rig)
    rig.rt.handle(accept_msg(rig.rt))  # Jira filed, the reply awaits its own Tab
    rig.slack.data = {"messages": [BUG, CHAT], "open": "M-5"}
    rig.rt.handle(accept_msg(rig.rt))
    assert not rig.ex.replied and rig.rt.flow is None and rig.rt.filed["M-4"] == "SHOP-102"
    assert rig.slack.views[-1]["mode"] == "done" and "reply skipped" in rig.slack.views[-1]["status"]


def test_the_own_thread_open_does_not_block_the_accept(rig):
    accept_all(rig)
    rig.slack.data = {"messages": [BUG], "open": "M-4"}  # the person opened the thread of the message being filed
    rig.rt.handle(accept_msg(rig.rt))
    assert rig.ex.filed and rig.rt.mode == "reply"


def test_every_step_has_a_clickable_button(rig):
    rig.advance(3000)
    v = rig.slack.views[-1]
    assert v["mode"] == "offer" and [b["label"] for b in v["buttons"]] == ["Review", "Dismiss"] and v["msg_id"] == "M-4"
    rig.rt.handle(accept_msg(rig.rt))
    v = rig.slack.views[-1]
    assert v["mode"] == "ask" and v["options"] and [b["label"] for b in v["buttons"]] == ["Not now"]
    while rig.rt.mode == "ask":
        rig.rt.handle({"kind": "answer", "index": 0})  # what clicking an option sends
    v = rig.slack.views[-1]
    assert [b["label"] for b in v["buttons"]] == ["File it", "Cancel"] and v["buttons"][0]["kind"] == "accept"
    rig.rt.handle(accept_msg(rig.rt))  # the "File it" click
    v = rig.slack.views[-1]
    assert [b["label"] for b in v["buttons"]] == ["Send the reply", "Skip the reply"] and v["buttons"][1]["kind"] == "dismiss"
    rig.rt.handle(accept_msg(rig.rt))  # "Send the reply"
    assert rig.ex.replied and rig.slack.views[-1]["sub"].startswith("Done in")


def test_a_skipped_reply_does_not_claim_done_in(rig):
    accept_all(rig)
    rig.rt.handle(accept_msg(rig.rt))
    rig.rt.handle({"kind": "dismiss"})
    v = rig.slack.views[-1]
    assert v["status"] == "Filed SHOP-102 · reply skipped" and "Done in" not in v["sub"] and v["sub"] == "Undo deletes the issue"


def test_the_seeded_labels_question_reads_naturally(rig):
    rig.advance(3000)
    rig.rt.handle(accept_msg(rig.rt))
    v = rig.slack.views[-1]
    assert v["chip"] == "Add label 'regression'? 1 of your 2 past runs with this wording had it."
    assert v["options"] == ["firefox, regression", "firefox", "(no labels)"] and v["sub"] == ""


def test_double_accept_on_the_preview_files_but_never_replies(rig):
    accept_all(rig)
    rig.rt.inbox += [{"kind": "accept", "stage": "preview"}, {"kind": "accept", "stage": "preview"}]  # a double-click / held Tab
    rig.rt.pump()
    assert len(rig.ex.filed) == 1 and rig.ex.replied == []
    assert rig.rt.mode == "reply"  # the reply card is waiting for its own, deliberate accept


def test_an_accept_without_the_current_stage_is_ignored(rig):
    accept_all(rig)
    rig.rt.handle({"kind": "accept"})
    rig.rt.handle({"kind": "accept", "stage": "reply"})
    rig.rt.handle({"kind": "accept", "stage": "offer"})
    assert not rig.ex.filed and rig.rt.mode == "preview"
    rig.rt.handle({"kind": "accept", "stage": "preview"})
    rig.rt.handle({"kind": "accept", "stage": "preview"})  # stale
    assert len(rig.ex.filed) == 1 and rig.ex.replied == []
    rig.rt.handle({"kind": "accept", "stage": "reply"})
    assert rig.ex.replied == [("M-4", "SHOP-102")]
