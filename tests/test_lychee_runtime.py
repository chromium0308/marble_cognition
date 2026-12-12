"""Lychee L4: runtime state machine (fake pages, fake clock, fake executor) and the headless end-to-end smoke story."""
from __future__ import annotations

import json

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
        self.filed, self.undone = [], []

    def file_ticket(self, msg_id, fields, progress=lambda _t: None):
        progress("Filing…")
        self.filed.append((msg_id, fields))
        return ExecResult(True, "Filed SHOP-102 · replied in thread", "SHOP-102", "u", "R-1", "Filed SHOP-102: u", 0.2)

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


def accept_all(rig, answer=0):
    rig.advance(3000)
    assert rig.rt.mode == "offer"
    rig.rt.handle({"kind": "accept"})
    assert rig.rt.mode == "ask"
    rig.rt.handle({"kind": "answer", "index": answer})
    assert rig.rt.mode == "preview"


def test_ask_preview_execute_and_undo(rig):
    accept_all(rig, answer=1)
    rows = dict(rig.slack.views[-1]["fields"])
    assert rows["Priority"] == "P2" and rows["Reply in M-4"].startswith("Filed SHOP-<n>: https://")
    assert list(rows)[:6] == ["Summary", "Steps to reproduce", "Component", "Labels", "Priority", "Slack link"]
    assert not rig.ex.filed  # nothing is written before the second Tab
    rig.rt.handle({"kind": "accept"})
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
    rig.rt.handle({"kind": "accept"})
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
