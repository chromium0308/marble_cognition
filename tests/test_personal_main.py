"""Lychee's "main" (docs/NORTH_STAR.md): everything the person did (their own completed episodes, as captured) plus the
pull requests they merged and kept, in time order. Reverted or closed pull requests never appear. Each entry is a short
summary (site, routine or step names, time): never a typed value, never anything secret.

Pre-registered before the code (claude/main-is-your-work): own episode in main; merged PR in main; reverted / closed
PR not; no values or secrets stored; the cap holds; time order; forget everything clears it; old main.json still reads.
"""
from __future__ import annotations

import json

import pytest

from marble_cognition.personal import brain
from marble_cognition.personal.contracts import Episode, PageEvent, Target
from test_personal_app import ORIGIN, Harness, routine

TYPED = "Quarterly numbers for ACME, do not share"
SECRET = "hunter2-correct-horse"


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    monkeypatch.setenv("MARBLE_LLM_OFF", "1")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


def episode(ep_id, start, tab="t9", origin=ORIGIN, names=("Labels", "Filter")):
    evs = [PageEvent(ts=start, tab_id=tab, url=f"{origin}/issues", origin=origin, kind="navigate")]
    for i, n in enumerate(names):
        kind = "input" if n == "Filter" else "click"
        evs.append(PageEvent(ts=start + 1 + i, tab_id=tab, url=f"{origin}/issues", origin=origin, kind=kind,
                             target=Target(role="textbox" if kind == "input" else "button", name=n),
                             value_class="text" if kind == "input" else None, value=TYPED if kind == "input" else None))
    return Episode(id=ep_id, tab_id=tab, origin=origin, started=start, ended=evs[-1].ts, events=evs)


def relearn(h):
    h.run(h.marble.relearn())


def merged_pr(h, episode_id="ep1"):
    h.pause_after_event(episode=episode_id)
    h.say("accept")
    h.tick(after=6)  # past the Revert window: kept


def test_your_own_completed_episode_is_in_main(tmp_path):
    h = Harness(tmp_path, routines=[])
    h.store.all = [episode("ep-a", h.clock.t - 600)]
    relearn(h)
    assert [(m["who"], m["text"]) for m in h.marble._main] == [("you", "github.test: Labels → Filter")]
    assert h.marble._main[0]["at"] == pytest.approx(h.clock.t - 598)
    relearn(h)  # learning again does not add it twice
    assert len(h.marble._main) == 1


def test_a_routine_title_that_quotes_typed_values_never_reaches_main(tmp_path):
    """Regression (#96 backtest): a learned routine's title quotes values ("type '...' in 'Vendor'")."""
    leaky = f"Type '{TYPED}' in 'Filter'"
    r = routine(title=leaky).model_copy(update={"evidence": ["ep-a"]})
    h = Harness(tmp_path, routines=[r])
    h.store.all = [episode("ep-a", h.clock.t - 600)]
    relearn(h)
    assert h.marble._main[-1]["text"] == "github.test: Labels → Filter"
    raw = (tmp_path / "main.json").read_text(encoding="utf-8")
    assert TYPED not in raw and "Type '" not in raw


def test_the_episode_still_going_on_is_not_in_main_yet(tmp_path):
    h = Harness(tmp_path, routines=[])
    h.store.all = [episode("ep-live", h.clock.t - 5)]
    relearn(h)
    assert h.marble._main == []
    h.store.all.append(episode("ep-next", h.clock.t - 2, origin="https://linear.test"))  # moved on in that tab
    relearn(h)
    assert [m["text"] for m in h.marble._main] == ["github.test: Labels → Filter"]


def test_merged_pull_request_is_in_main_labelled(tmp_path):
    h = Harness(tmp_path)
    merged_pr(h)
    assert [(m["who"], m["text"]) for m in h.marble._main] == [("pr", "github.test: Labels → Filter")]
    h.say("learned")
    assert h.window.state["main"][0]["who"] == "Lychee PR, merged"


def test_a_merged_pr_never_stores_its_title_or_values(tmp_path):
    """Regression (#96 re-backtest D): the merged PR's routine title quotes typed values."""
    h = Harness(tmp_path, routines=[routine(title=f"Type '{TYPED}' in 'Filter'")])
    h.learner.routines[0].steps[1].value = TYPED
    merged_pr(h)
    raw = (tmp_path / "main.json").read_text(encoding="utf-8")
    assert h.marble._main[-1]["text"] == "github.test: Labels → Filter"
    assert TYPED not in raw and "Type '" not in raw


def test_reverted_pull_request_never_appears(tmp_path):
    h = Harness(tmp_path)
    h.pause_after_event()
    h.say("accept")
    h.say("undo")
    h.tick(after=6)
    assert h.marble._main == []


def test_closed_pull_request_never_appears(tmp_path):
    h = Harness(tmp_path)
    h.pause_after_event()
    h.say("dismiss")
    h.tick(after=6)
    assert h.marble._main == []


def test_main_is_in_time_order_with_both_kinds_and_shown_newest_first(tmp_path):
    h = Harness(tmp_path)
    h.store.all = [episode("ep-a", h.clock.t - 600)]
    relearn(h)
    merged_pr(h)
    h.store.all.append(episode("ep-b", h.clock.t - 300, tab="t8", names=("Close issue",)))  # older than the PR
    relearn(h)
    assert [m["who"] for m in h.marble._main] == ["you", "you", "pr"]
    assert [m["at"] for m in h.marble._main] == sorted(m["at"] for m in h.marble._main)
    h.say("learned")
    shown = h.window.state["main"]
    assert [m["who"] for m in shown] == ["Lychee PR, merged", "you", "you"]
    assert shown[1]["text"] == "github.test: Close issue"
    assert all(set(m) == {"who", "text", "tokens"} for m in shown)


def test_no_typed_values_or_secrets_are_stored(tmp_path):
    h = Harness(tmp_path, routines=[])
    ep = episode("ep-a", h.clock.t - 600)
    ep.events.append(PageEvent(ts=ep.ended + 1, tab_id="t9", url=f"{ORIGIN}/login", origin=ORIGIN, kind="input",
                               target=Target(role="textbox", name="Password"), value_class="secret", value=None))
    ep.events.append(PageEvent(ts=ep.ended + 2, tab_id="t9", url=f"{ORIGIN}/login", origin=ORIGIN, kind="input",
                               target=Target(role="textbox", name=SECRET), value_class="text", value=SECRET))
    h.store.all = [ep]
    relearn(h)
    raw = (tmp_path / "main.json").read_text(encoding="utf-8")
    assert TYPED not in raw and "Password" not in raw and "hunter2" not in raw
    entry = json.loads(raw)[0]
    assert set(entry) <= {"who", "id", "text", "tokens", "at"}
    assert entry["text"] == "github.test: Labels → Filter"


def _clicks(h, origin, clicks, tab="ts"):
    t = h.clock.t - 600
    evs = [PageEvent(ts=t, tab_id=tab, url=f"{origin}/x", origin=origin, kind="navigate")]
    evs += [PageEvent(ts=t + 1 + i, tab_id=tab, url=f"{origin}/x", origin=origin, kind="click",
                      target=Target(role=role, name=name)) for i, (role, name) in enumerate(clicks)]
    h.store.all.append(Episode(id=f"ep-{tab}", tab_id=tab, origin=origin, started=t, ended=evs[-1].ts, events=evs))


def test_links_and_long_names_are_page_content_so_only_the_step_type_is_kept(tmp_path):
    """Regression (#96 re-backtest A): capture names a link by its text: a chat message, an issue title."""
    h = Harness(tmp_path, routines=[])
    _clicks(h, "https://app.slack.test", [("link", "Can you file the Q3 vendor invoice bug"), ("button", "Reply")])
    _clicks(h, "https://linear.test", [("link", "LEA-12"), ("", "Budget alert fires twice when a call is retried"),
                                       ("button", "A very long button name over thirty")], tab="tl")
    relearn(h)
    assert [m["text"] for m in h.marble._main] == ["app.slack.test: click link → Reply",
                                                   "linear.test: click link → click → click button"]
    raw = (tmp_path / "main.json").read_text(encoding="utf-8")
    assert "invoice" not in raw and "Budget" not in raw and "LEA-12" not in raw and "thirty" not in raw


def test_short_typed_values_are_filtered_too(tmp_path):
    """Regression (#96 backtest): values under 3 characters skipped the filter."""
    h = Harness(tmp_path, routines=[])
    ep = episode("ep-a", h.clock.t - 600, names=("Labels",))
    for i, (name, value) in enumerate([("Qty", "42"), ("42", None), ("Pay 42 now", None), ("Seat", "B"),
                                       ("B", None), ("Book", None)]):
        ep.events.append(PageEvent(ts=ep.ended + 1 + i, tab_id="t9", url=f"{ORIGIN}/x", origin=ORIGIN,
                                   kind="input" if value else "click", target=Target(role="button", name=name),
                                   value_class="text" if value else None, value=value))
    h.store.all = [ep]
    relearn(h)
    assert h.marble._main[0]["text"] == "github.test: Labels → Qty → Seat → Book"  # "Labels" kept: "b" is no word
    raw = (tmp_path / "main.json").read_text(encoding="utf-8")
    assert "42" not in raw and "→ B " not in raw


@pytest.mark.parametrize("value, name", [("$5", "Pay $5"), ("C#", "Learn C#"), ("+1", "Vote +1"),
                                         ("7%", "Discount 7%"), ("$5", "Pay (5)")])
def test_short_values_with_punctuation_are_filtered(tmp_path, value, name):
    """Regression (#96 re-backtest B): \\w+ tokens never matched "$5", "C#", "+1" or "7%"."""
    h = Harness(tmp_path, routines=[])
    ep = episode("ep-a", h.clock.t - 600, names=("Labels",))
    ep.events += [PageEvent(ts=ep.ended + 1, tab_id="t9", url=f"{ORIGIN}/x", origin=ORIGIN, kind="input",
                            target=Target(role="textbox", name="Amount"), value_class="text", value=value),
                  PageEvent(ts=ep.ended + 2, tab_id="t9", url=f"{ORIGIN}/x", origin=ORIGIN, kind="click",
                            target=Target(role="button", name=name))]
    h.store.all = [ep]
    relearn(h)
    assert h.marble._main[0]["text"] == "github.test: Labels → Amount"


def test_a_value_typed_in_another_episode_is_filtered_too(tmp_path):
    """Regression (#96 re-backtest C): only values typed in the same episode were filtered."""
    h = Harness(tmp_path, routines=[])
    h.store.all = [episode("ep-1", h.clock.t - 900, tab="t1", names=("Filter",)),  # types TYPED into Filter
                   episode("ep-2", h.clock.t - 600, tab="t2", names=("Labels", "Quarterly numbers"))]
    relearn(h)
    assert [m["text"] for m in h.marble._main] == ["github.test: Filter", "github.test: Labels"]
    assert "Quarterly" not in (tmp_path / "main.json").read_text(encoding="utf-8")


def test_the_cap_holds(tmp_path):
    h = Harness(tmp_path, routines=[])
    h.store.all = [episode(f"ep-{i:03d}", h.clock.t - 10_000 + 100 * i, tab=f"t{i}") for i in range(70)]
    relearn(h)
    assert len(h.marble._main) == brain.MAIN_MAX == 50
    assert h.marble._main[-1]["id"] == "ep-069" and h.marble._main[0]["id"] == "ep-020"
    assert len(json.loads((tmp_path / "main.json").read_text())) == 50
    relearn(h)  # the 20 dropped ones do not come back
    assert len(h.marble._main) == 50 and h.marble._main[0]["id"] == "ep-020"


def test_the_cap_is_stable_for_ties_and_main_json_is_not_rewritten(tmp_path):
    """Regression (#96 backtest): entries ending in the same 0.1 s swapped in and out at the cap on every relearn."""
    h = Harness(tmp_path, routines=[])
    h.store.all = [episode(f"ep-{i:03d}", h.clock.t - 600, tab=f"t{i}") for i in range(60)]
    relearn(h)
    ids = [m["id"] for m in h.marble._main]
    assert ids == [f"ep-{i:03d}" for i in range(10, 60)]
    (tmp_path / "main.json").unlink()
    relearn(h)
    assert [m["id"] for m in h.marble._main] == ids
    assert not (tmp_path / "main.json").exists()  # content unchanged: not written again


def test_forget_everything_empties_main(tmp_path):
    h = Harness(tmp_path, routines=[])
    h.store.all = [episode("ep-a", h.clock.t - 600)]
    relearn(h)
    h.say("forget_all_confirm")
    assert h.marble._main == [] and not (tmp_path / "main.json").exists()


def test_an_old_main_json_reads_as_merged_pull_requests(tmp_path):
    (tmp_path / "main.json").write_text(json.dumps([{"text": "Triage new issues", "tokens": "0 tokens", "at": 5.0}]))
    h = Harness(tmp_path, routines=[])
    h.say("learned")
    assert h.window.state["main"] == [{"who": "Lychee PR, merged", "text": "Triage new issues", "tokens": "0 tokens"}]


def test_a_created_handoff_issue_is_in_main_without_the_message_text(tmp_path):
    """Regression (#96 re-backtest D): "Created in Linear: <title from the Slack message>" put Slack text in main."""
    from marble_cognition.personal.contracts import Suggestion
    from marble_cognition.personal.handoff import Handoff

    title = "Budget alert fires twice when a call is retried"

    class Shown:
        async def count(self):
            return 1

    class Page:
        def get_by_text(self, *_a, **_k):
            return Shown()

        async def evaluate(self, *_a):
            return True

    h = Harness(tmp_path, routines=[])
    ho = Handoff(rule_id="ho_x", sender="Shaurya", source_origin="https://app.slack.test", origin="https://linear.test",
                 start_url="https://linear.test/leash/team/LEA/active", steps=[], support=2, site_name="Linear",
                 source_name="Slack")
    h.marble.handoffs = [ho]
    s = Suggestion(routine=ho.routine(), episode_id="ep-h", confidence=1.0, question="?", steps=[])
    h.run(h.marble._verify({"page": Page(), "s": s, "title": title, "site": ho.site, "at": h.clock.t}))
    assert [(m["who"], m["text"]) for m in h.marble._main] == [("pr", "Created in Linear from a Slack message")]
    raw = (tmp_path / "main.json").read_text(encoding="utf-8")
    assert "Budget" not in raw and "Shaurya" not in raw
