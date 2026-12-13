"""Lychee's "main" (docs/NORTH_STAR.md): everything the person did (their own completed episodes, as captured) plus the
pull requests they merged and kept, in time order. Reverted or closed pull requests never appear. Each entry is a short
summary built only from structure (site host, counts of step kinds, time): no page-derived text at all, so never a typed
value, a message, a title or anything secret (#96 round 3: safe by construction, not by filtering).

Pre-registered before the code (claude/main-is-your-work): own episode in main; merged PR in main; reverted / closed
PR not; no page text, values or secrets stored; the cap holds; time order; forget everything clears it; an old
main.json is dropped, not shown.
"""
from __future__ import annotations

import json
import os

import pytest

from marble_cognition.personal import brain
from marble_cognition.personal.contracts import Episode, PageEvent, Suggestion, Target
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


YOURS = "github.test: 2 steps (1 click, 1 field)"
PR = "github.test: 2 steps (1 click, 1 field)"


def test_your_own_completed_episode_is_in_main(tmp_path):
    h = Harness(tmp_path, routines=[])
    h.store.all = [episode("ep-a", h.clock.t - 600)]
    relearn(h)
    assert [(m["who"], m["text"]) for m in h.marble._main] == [("you", YOURS)]
    assert h.marble._main[0]["at"] == pytest.approx(h.clock.t - 598)
    relearn(h)  # learning again does not add it twice
    assert len(h.marble._main) == 1


def test_a_routine_title_that_quotes_typed_values_never_reaches_main(tmp_path):
    """Regression (#96 backtest): a learned routine's title quotes values ("type '...' in 'Vendor'")."""
    r = routine(title=f"Type '{TYPED}' in 'Filter'").model_copy(update={"evidence": ["ep-a"]})
    h = Harness(tmp_path, routines=[r])
    h.store.all = [episode("ep-a", h.clock.t - 600)]
    relearn(h)
    assert h.marble._main[-1]["text"] == YOURS
    raw = (tmp_path / "main.json").read_text(encoding="utf-8")
    assert TYPED not in raw and "Type '" not in raw


def test_the_episode_still_going_on_is_not_in_main_yet(tmp_path):
    h = Harness(tmp_path, routines=[])
    h.store.all = [episode("ep-live", h.clock.t - 5)]
    relearn(h)
    assert h.marble._main == []
    h.store.all.append(episode("ep-next", h.clock.t - 2, origin="https://linear.test"))  # moved on in that tab
    relearn(h)
    assert [m["text"] for m in h.marble._main] == [YOURS]


def test_merged_pull_request_is_in_main_labelled(tmp_path):
    h = Harness(tmp_path)
    merged_pr(h)
    assert [(m["who"], m["text"]) for m in h.marble._main] == [("pr", PR)]
    h.say("learned")
    assert h.window.state["main"][0]["who"] == "Lychee PR, merged"


def test_a_merged_pr_never_stores_its_title_names_or_values(tmp_path):
    """Regression (#96 re-backtest D, round 3): the title quotes typed values; step names are page text."""
    from marble_cognition.personal.contracts import Step

    r = routine(title=f"Type '{TYPED}' in 'Filter'")
    r.steps.append(Step(kind="click", target=Target(role="link", name="Nightjar Q3 budget thread")))
    r.steps[1].value = TYPED
    h = Harness(tmp_path, routines=[r])
    merged_pr(h)
    raw = (tmp_path / "main.json").read_text(encoding="utf-8")
    assert h.marble._main[-1]["text"] == "github.test: 3 steps (2 clicks, 1 field)"
    assert TYPED not in raw and "Type '" not in raw and "Nightjar" not in raw and "Labels" not in raw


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
    assert shown[1]["text"] == "github.test: 1 step (1 click)"
    assert all(set(m) == {"who", "text", "tokens"} for m in shown)


@pytest.mark.parametrize("role, name", [
    ("button", "Nightjar budget cut approved"), ("button", "Ship Nightjar Friday"), ("option", "Fix login crash"),
    ("menuitem", "Dana's raise is 8%"), ("link", "Can you file the Q3 vendor invoice bug for Dana"),
    ("button", "Labels"), ("textbox", "Vendor"),
])
def test_no_page_text_at_all_is_stored(tmp_path, role, name):
    """Regression (#96 round 3, A1): short page text in buttons, options, menus and links was stored verbatim."""
    h = Harness(tmp_path, routines=[])
    t = h.clock.t - 600
    slack = "https://app.slack.test"
    evs = [PageEvent(ts=t, tab_id="ts", url=f"{slack}/x", origin=slack, kind="navigate"),
           PageEvent(ts=t + 1, tab_id="ts", url="https://app.slack.test/x", origin="https://app.slack.test",
                     kind="click", target=Target(role=role, name=name))]
    h.store.all = [Episode(id="ep-s", tab_id="ts", origin="https://app.slack.test", started=t, ended=t + 1, events=evs)]
    relearn(h)
    assert h.marble._main[0]["text"] == "app.slack.test: 1 step (1 click)"
    assert name not in (tmp_path / "main.json").read_text(encoding="utf-8")


def test_no_typed_values_or_secrets_are_stored(tmp_path):
    """Includes one word of a multi-word typed value (#96 round 3, C1) and short values with punctuation."""
    h = Harness(tmp_path, routines=[])
    ep = episode("ep-a", h.clock.t - 600)
    extra = [("input", "Password", "secret", None), ("input", SECRET, "text", SECRET),
             ("click", "Quarterly", None, None),
             ("input", "Amount", "text", "$5"), ("click", "Pay $5", None, None), ("select", "Seat", "text", "B")]
    for i, (kind, name, vclass, value) in enumerate(extra):
        ep.events.append(PageEvent(ts=ep.ended + 1 + i, tab_id="t9", url=f"{ORIGIN}/x", origin=ORIGIN, kind=kind,
                                   target=Target(role="textbox", name=name), value_class=vclass, value=value))
    h.store.all = [ep]
    relearn(h)
    raw = (tmp_path / "main.json").read_text(encoding="utf-8")
    for leak in (TYPED, "Quarterly", "Password", "hunter2", "Pay", "$5", "Seat", "Labels", "Filter"):
        assert leak not in raw
    assert h.marble._main[0]["text"] == "github.test: 8 steps (3 clicks, 4 fields, 1 choice)"
    assert set(h.marble._main[0]) == {"who", "id", "text", "tokens", "at"}
    assert json.loads(raw)["version"] == brain.MAIN_VERSION


def test_no_episode_is_dropped_because_of_message_or_typed_text(tmp_path):
    """Regression (#96 round 3, E): a cross-episode text filter dropped ordinary labels and whole episodes."""
    msg = "Hey, can you check the Labels, Filter by triage, then Close issue and Save. Also Create a new project."
    h = Harness(tmp_path, routines=[])
    t = h.clock.t - 2000
    slack = "https://app.slack.test"
    m = PageEvent(ts=t + 1, tab_id="ts", url=f"{slack}/x", origin=slack, kind="message",
                  target=Target(role="message", name="Shaurya"), value_class="text", value=msg)
    typed = PageEvent(ts=t + 2, tab_id="ts", url=f"{slack}/x", origin=slack, kind="input",
                      target=Target(role="textbox", name="Message"), value_class="text", value="Save")
    h.store.all = [Episode(id="ep-m", tab_id="ts", origin=slack, started=t + 1, ended=t + 2, events=[m, typed]),
                   episode("ep-g", t + 900, tab="tg", names=("Labels", "Close issue", "Save"))]
    relearn(h)
    assert [(m["id"], m["text"]) for m in h.marble._main] == [("ep-m", "app.slack.test: 1 step (1 field)"),
                                                             ("ep-g", "github.test: 3 steps (3 clicks)")]
    assert not hasattr(brain, "_contains_value") and not hasattr(h.marble, "_typed")


def test_the_cap_holds(tmp_path):
    h = Harness(tmp_path, routines=[])
    h.store.all = [episode(f"ep-{i:03d}", h.clock.t - 10_000 + 100 * i, tab=f"t{i}") for i in range(70)]
    relearn(h)
    assert len(h.marble._main) == brain.MAIN_MAX == 50
    assert h.marble._main[-1]["id"] == "ep-069" and h.marble._main[0]["id"] == "ep-020"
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


def test_a_created_handoff_issue_is_in_main_without_any_page_text(tmp_path):
    """Regression (#96 re-backtest D): "Created in Linear: <title from the Slack message>" put Slack text in main.
    Round 3: hosts only, not the site names read from page titles."""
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
                 start_url="https://linear.test/leash/team/LEA/active", steps=[], support=2,
                 site_name="Linear Nightjar", source_name="Slack")
    h.marble.handoffs = [ho]
    s = Suggestion(routine=ho.routine(), episode_id="ep-h", confidence=1.0, question="?", steps=[])
    h.run(h.marble._verify({"page": Page(), "s": s, "title": title, "site": ho.site, "at": h.clock.t}))
    assert [(m["who"], m["text"]) for m in h.marble._main] == [
        ("pr", "Created an issue in linear.test from a message in app.slack.test")]
    raw = (tmp_path / "main.json").read_text(encoding="utf-8")
    assert "Budget" not in raw and "Shaurya" not in raw and "Nightjar" not in raw


@pytest.mark.parametrize("old", [
    [{"text": "Created in Linear: Budget alert fires twice when a call is retried", "tokens": "", "at": 5.0},
     {"text": "Type 'Project Nightjar budget' in 'Vendor'", "tokens": "", "at": 6.0}],  # main.json before this PR
    [{"who": "you", "id": "ep-a", "text": "github.test: Nightjar budget", "tokens": "", "at": 5.0}],  # an earlier draft
    {"version": 1, "main": [{"who": "pr", "id": "x", "text": "Nightjar budget", "tokens": "", "at": 5.0}]},
    "not json {",
])
def test_an_old_main_json_is_dropped_and_rewritten_once(tmp_path, old):
    """Regression (#96 round 3, F): old entries (titles, Slack text) were read back and shown unchanged."""
    path = tmp_path / "main.json"
    path.write_text(old if isinstance(old, str) else json.dumps(old), encoding="utf-8")
    h = Harness(tmp_path, routines=[])
    h.say("learned")
    assert h.window.state.get("main") == [] and h.marble._main == []
    assert json.loads(path.read_text()) == {"version": brain.MAIN_VERSION, "main": []}  # rewritten once
    os.utime(path, (1, 1))
    Harness(tmp_path, routines=[])  # a restart reads the new format: no second rewrite
    assert path.stat().st_mtime == 1


def test_a_current_main_json_keeps_its_good_entries_and_drops_bad_ones(tmp_path):
    good = {"who": "pr", "id": "pr-1", "text": "github.test: 2 steps (1 click, 1 field)", "tokens": "", "at": 5.0}
    bad = {"who": "pr", "id": "pr-2", "text": "Nightjar", "tokens": "", "at": 6.0, "title": "Nightjar"}
    (tmp_path / "main.json").write_text(json.dumps({"version": brain.MAIN_VERSION, "main": [good, bad]}))
    h = Harness(tmp_path, routines=[])
    assert h.marble._main == [good]
    assert "Nightjar" not in (tmp_path / "main.json").read_text()


@pytest.mark.parametrize("origin, host", [("https://alice:hunter2@intranet.test", "intranet.test"),
                                          ("http://alice@10.0.0.7:8080", "10.0.0.7:8080"), ("file://", "this site")])
def test_credentials_in_an_origin_never_reach_main(tmp_path, origin, host):
    """Regression (#96 round 4, G): the site in an entry came from the whole netloc, user:password@ included."""
    from marble_cognition.personal.contracts import Suggestion

    r = routine().model_copy(update={"origin": origin})
    h = Harness(tmp_path, routines=[r])
    h.store.all = [episode("ep-a", h.clock.t - 600, origin=origin)]
    relearn(h)
    h.marble._to_main(h.marble._pr_summary(Suggestion(routine=r, episode_id="e", confidence=1.0, question="?",
                                                      steps=r.steps)), None)
    assert [m["text"] for m in h.marble._main] == [f"{host}: 2 steps (1 click, 1 field)"] * 2
    raw = (tmp_path / "main.json").read_text(encoding="utf-8")
    assert "hunter2" not in raw and "alice" not in raw


@pytest.mark.parametrize("text, tokens, ok", [
    ("github.test: 2 steps (1 click, 1 field)", "", True),
    ("127.0.0.1:4141: 1 step (1 key press)", "0 tokens", True),
    ("[::1]:8080: 3 steps", "Leash · model: gpt-4.1-nano-2025-04-14 · 1,100 tokens", True),
    ("Created an issue in linear.test from a message in app.slack.test", "Not connected to Leash", True),
    ("Created in Linear: Budget alert fires twice when a call is retried", "", False),
    ("github.test: Labels → Filter", "", False),
    ("github.test: 2 steps (1 click, 1 field) Nightjar", "", False),
    ("alice:hunter2@intranet.test: 1 step (1 click)", "", False),
    ("Nightjar budget: 1 step (1 click)", "", False),
    ("github.test: 1 step (1 click)", "Nightjar budget", False),
    ("github.test: 1 step (1 click)", "Leash · model: x · 5 tokens · Nightjar budget", False),
])
def test_entry_text_and_tokens_must_have_the_fixed_shapes(tmp_path, text, tokens, ok):
    """Regression (#96 round 4, H): a v2 entry was accepted on fields and types alone, whatever its text said."""
    entry = {"who": "pr", "id": "pr-1", "text": text, "tokens": tokens, "at": 5.0}
    (tmp_path / "main.json").write_text(json.dumps({"version": brain.MAIN_VERSION, "main": [entry]}))
    h = Harness(tmp_path, routines=[])
    assert h.marble._main == ([entry] if ok else [])
    h.marble._main_add([{**entry, "id": "pr-2", "at": 6.0}])  # the same check when an entry is added
    assert len(h.marble._main) == (2 if ok else 0)


@pytest.mark.parametrize("origin, host", [("http://my_app.localhost:3000", "my_app.localhost:3000"),
                                          ("https://bücher.test", "bücher.test"),
                                          ("http://[fe80::1%25eth0]:9", "[fe80::1%25eth0]:9"),
                                          ("http://[fe80::1%eth0]", "[fe80::1%eth0]"), ("file://", "this site")])
def test_every_host_capture_writes_is_a_valid_entry(tmp_path, origin, host):
    """Regression (#96 round 5, 1): a letters-digits-hyphens host pattern dropped my_app.localhost, IDN, IPv6 zones."""
    h = Harness(tmp_path, routines=[])
    h.store.all = [episode("ep-a", h.clock.t - 600, origin=origin)]
    relearn(h)
    h.marble._to_main(f"Created an issue in {host} from a message in {host}", None)
    assert [m["text"] for m in h.marble._main] == [f"{host}: 2 steps (1 click, 1 field)",
                                                   f"Created an issue in {host} from a message in {host}"]
    assert Harness(tmp_path, routines=[]).marble._main == h.marble._main  # and they survive a restart


@pytest.mark.parametrize("text", ["Nightjar: 1 step (1 click)", "alice:pw@h.test: 1 step (1 click)",
                                  "h.test/budget: 1 step (1 click)", "Created an issue in Linear from a message in Slack"])
def test_a_site_that_is_not_a_host_as_capture_writes_it_is_dropped(text):
    assert not brain._main_entry_ok({"who": "pr", "id": "pr-1", "text": text, "tokens": "", "at": 1.0})


@pytest.mark.parametrize("page_url", ["https://alice:pw@github.test/issues/412", "https://alice@github.test/issues/412"])
def test_a_routine_learned_on_a_user_password_url_is_offered_there_and_revertable(tmp_path, page_url):
    """Regression (#96 round 5, 2): routines are learned with capture's origin (no user:password@), but the live page
    was matched on its full netloc, so nothing was offered and Revert was off."""
    from marble_cognition.personal import act, population
    from marble_cognition.personal.capture import origin_of, strip_url

    assert strip_url(page_url)[1] == origin_of(page_url) == ORIGIN
    h = Harness(tmp_path)  # routine() was learned on ORIGIN = https://github.test, as capture stores it
    h.page.url = page_url
    h.pause_after_event()
    assert h.kind in ("ask", "offer")
    h.say("accept")
    assert h.window.state["undo_label"] == "Revert" and h.window.state.get("can_undo", True)
    assert h.marble._done is not None and h.marble._done.can_undo
    assert act.plain_url(page_url) == act.plain_url("https://github.test/issues/412/")
    assert act._same_origin_address(page_url, "https://github.test/issues/413")
    assert population.origin_of is origin_of


@pytest.mark.parametrize("site, ok", [
    ("my_app.localhost:3000", True), ("bücher.test", True), ("xn--bcher-kva.test", True), ("[::1]:8080", True),
    ("[fe80::1%25eth0]:9", True), ("[fe80::1%eth0]", True), ("this site", True), ("127.0.0.1:4141", True),
    ("budget%20alert%20fires%20twice", False), ("shaurya's_dm,priority=high", False), ("a=b.test", False),
    ("h.test:99999x", False), ("[fe80::1]x", False),
])
def test_a_site_must_be_made_of_host_characters(site, ok):
    """Hardening (#96 round 6, 1): urlsplit round-trips %-escapes, quotes and commas, so they passed as hosts."""
    for text in (f"{site}: 1 step (1 click)", f"Created an issue in {site} from a message in {site}"):
        assert brain._main_entry_ok({"who": "pr", "id": "pr-1", "text": text, "tokens": "", "at": 1.0}) is ok, text


@pytest.mark.parametrize("url", ["https://evil.test\\@github.test/x", "https://github.test\\x", "https://github.test/\tx",
                                 "https://github.te\nst/x", "https://github.test/\x00", "https://github.test/\x7f",
                                 "https://github.test/\x85"])
def test_a_url_with_a_backslash_or_control_character_has_no_origin(url):
    """Hardening (#96 round 6, 2): urlsplit reads "https://evil.test\\@github.test/x" as github.test; browsers open
    evil.test. Such a URL has no known origin and is never same-origin."""
    from marble_cognition.personal import act
    from marble_cognition.personal.capture import origin_of

    assert origin_of(url) == ""
    assert not act._same_origin_address("https://github.test/a", url)
    assert not act._same_origin_address(url, "https://github.test/a")
    assert not brain.Marble._on_origin(url, Suggestion(routine=routine(), episode_id="e", confidence=1.0,
                                                       question="?", steps=routine().steps))
    assert origin_of("https://github.test/x") == ORIGIN
    assert act._same_origin_address("https://github.test/a", "https://github.test/b")
