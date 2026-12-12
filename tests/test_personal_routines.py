"""Marble Personal learner (B): synthetic episodes on fictional sites. Offline, deterministic, fast."""
from __future__ import annotations

import json
from datetime import datetime

import pytest

from marble_cognition.personal import routines
from marble_cognition.personal.contracts import Episode, LearnedRoutine, PageEvent, Step, Target

GH = "https://github.test"
SHOP = "https://shop.test"
T0 = datetime(2026, 12, 12, 12, 0).timestamp()  # midday: far from any date boundary in any zone we care about
DAY = 86400.0


def btn(name, role="button", **kw):
    return Target(role=role, name=name, tag="button", selector=f"role={role}[name=\"{name}\"]", **kw)


def box(name):
    return Target(role="textbox", name=name, tag="input", selector=f"input[name=\"{name.lower()}\"]")


def ev(origin, n, kind, target=None, *, url=None, value=None, vc=None, key=None, ts=0.0, tab="t1"):
    return PageEvent(ts=ts + n * 3.0, tab_id=tab, url=url or origin + "/", origin=origin, kind=kind, target=target,
                     value_class=vc, value=value, key=key)


def nav(origin, n, path, ts=0.0):
    return ev(origin, n, "navigate", url=origin + path, ts=ts)


def episode(eid, origin, events, ts=0.0):
    return Episode(id=eid, tab_id="t1", origin=origin, started=ts, ended=ts + len(events) * 3.0, events=events)


def issue_episode(i, number, *, ts=None, label="triage", extra=()):
    """Open an issue, click Labels, pick a label."""
    ts = T0 + i * DAY if ts is None else ts
    evs = [nav(GH, 0, f"/issues/{number}", ts), *extra,
           ev(GH, 1, "click", btn("Labels"), url=f"{GH}/issues/{number}", ts=ts),
           ev(GH, 2, "click", btn(label, role="menuitem"), url=f"{GH}/issues/{number}", ts=ts)]
    return episode(f"g{i}", GH, evs, ts)


def issues(n=3, **kw):
    return [issue_episode(i, 400 + i, **kw) for i in range(n)]


def names(steps):
    return [(s.kind, s.target.name if s.target else s.url) for s in steps]


# --- learn ---------------------------------------------------------------------------------------------------------
def test_learns_from_two_repeats_not_from_one():
    assert routines.learn(issues(1)) == []
    got = routines.learn(issues(2))
    assert len(got) == 1
    r = got[0]
    assert r.support == 2 and r.evidence == ["g0", "g1"] and r.origin == GH
    assert not r.risky


def test_trigger_and_steps_split():
    r = routines.learn(issues(4))[0]
    assert [s.kind for s in r.trigger] == ["navigate"]
    assert names(r.steps) == [("click", "Labels"), ("click", "triage")]
    assert r.support == 4
    assert r.title.startswith("Click 'Labels'") and "after you open /issues/" in r.title


def test_numbers_in_pages_and_names_do_not_block_matching():
    eps = [issue_episode(i, 100 + i * 37) for i in range(3)]
    assert len(routines.learn(eps)) == 1


def test_stable_rule_ids_and_ordering_regardless_of_input_order():
    eps = issues(3) + [episode(f"s{i}", SHOP, [
        nav(SHOP, 0, "/cart", T0 + i * DAY), ev(SHOP, 1, "click", btn("Add to cart"), ts=T0 + i * DAY),
        ev(SHOP, 2, "click", btn("Save for later"), ts=T0 + i * DAY)], T0 + i * DAY) for i in range(2)]
    a = routines.learn(eps)
    b = routines.learn(list(reversed(eps)))
    assert [r.model_dump() for r in a] == [r.model_dump() for r in b]
    assert routines.learn(eps) == a
    assert len({r.rule_id for r in a}) == len(a) == 2
    assert [r.support for r in a] == sorted((r.support for r in a), reverse=True)
    assert all(r.rule_id.startswith("rt_") for r in a)


def test_rule_id_changes_with_steps():
    a = routines.learn(issues(3))[0]
    b = routines.learn(issues(3, label="bug"))[0]
    assert a.rule_id != b.rule_id


def test_routines_never_cross_origins():
    eps = issues(1) + [episode("s1", SHOP, [nav(SHOP, 0, "/issues/1"), ev(SHOP, 1, "click", btn("Labels")),
                                            ev(SHOP, 2, "click", btn("triage", role="menuitem"))])]
    assert routines.learn(eps) == []


def form_episode(i, *, value, vc="text", date=None, ts=None):
    ts = T0 + i * DAY if ts is None else ts
    evs = [nav(GH, 0, "/new", ts), ev(GH, 1, "click", btn("New task"), ts=ts),
           ev(GH, 2, "input", box("Title"), value=value, vc=vc, ts=ts)]
    if date is not None:
        evs.append(ev(GH, 3, "input", box("Due"), value=date, vc="date", ts=ts))
    evs.append(ev(GH, 4, "click", btn("Archive"), ts=ts))
    return episode(f"f{i}", GH, evs, ts)


def test_constant_value_is_learned():
    r = routines.learn([form_episode(i, value="Weekly report") for i in range(3)])
    steps = [s for x in r for s in x.steps]
    assert any(s.kind == "input" and s.value == "Weekly report" for s in steps)


def test_varying_value_is_never_invented_and_routine_stops_before_it():
    eps = [form_episode(i, value=f"Task number {i} {'x' * i}") for i in range(3)]
    got = routines.learn(eps)
    assert got, "the part before the varying title is still a routine"
    for r in got:
        assert all(s.value is None or "Task number" not in s.value for s in r.steps)
        assert all(s.kind != "input" for s in r.steps)
        assert ("click", "Archive") not in names(r.steps)  # it is after the unknown title


def test_today_date_becomes_template():
    eps = []
    for i in range(3):
        day = datetime.fromtimestamp(T0 + i * DAY).date().isoformat()
        eps.append(form_episode(i, value="Weekly report", date=day))
    got = routines.learn(eps)
    steps = [s for r in got for s in r.steps]
    due = [s for s in steps if s.target and s.target.name == "Due"]
    assert due and all(s.value == "{{today}}" for s in due)


def test_fixed_old_date_is_not_today_and_varying_dates_stop_the_routine():
    eps = [form_episode(i, value="Weekly report", date=f"2026-01-{10 + i:02d}") for i in range(3)]
    steps = [s for r in routines.learn(eps) for s in r.steps]
    assert not any(s.target and s.target.name == "Due" for s in steps)


def login_episode(i):
    ts = T0 + i * DAY
    return episode(f"l{i}", SHOP, [
        nav(SHOP, 0, "/login", ts), ev(SHOP, 1, "input", box("Email"), value="me@mail.test", vc="email", ts=ts),
        ev(SHOP, 2, "input", box("Password"), value="hunter2-never-stored", vc="secret", ts=ts),
        ev(SHOP, 3, "click", btn("Sign in"), ts=ts)], ts)


def test_secret_values_never_appear():
    eps = []
    for e in (login_episode(0), login_episode(1), login_episode(2)):
        eps.append(e)
    got = routines.learn(eps)
    blob = json.dumps([r.model_dump() for r in got]) + json.dumps([b.model_dump() for b in routines.ambiguous(eps)])
    assert "hunter2" not in blob
    for r in got:
        for s in r.steps:
            assert not (s.target and s.target.name == "Password")
            assert s.kind != "input" or s.value is not None


def test_secret_looking_field_without_secret_class_is_still_a_barrier():
    def ep(i):
        ts = T0 + i * DAY
        return episode(f"p{i}", SHOP, [
            ev(SHOP, 0, "click", btn("Account"), ts=ts), ev(SHOP, 1, "input", box("Card number"), value="4111", vc="number", ts=ts),
            ev(SHOP, 2, "click", btn("Save"), ts=ts)], ts)
    got = routines.learn([ep(0), ep(1), ep(2)])
    assert "4111" not in json.dumps([r.model_dump() for r in got])
    assert all(s.kind != "input" for r in got for s in r.steps)


# --- risk ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["Pay now", "Send", "Send message", "Delete", "Delete account", "Publish", "Place order",
                                  "Submit order", "Confirm purchase", "Transfer funds", "Buy now", "Post", "Sign in"])
def test_risky_buttons(name):
    assert routines.is_risky([Step(kind="click", target=btn(name))])


@pytest.mark.parametrize("name", ["Labels", "triage", "Add to cart", "Save for later", "Next", "Filter", "Open", "Archive"])
def test_ordinary_buttons_are_not_risky(name):
    assert not routines.is_risky([Step(kind="click", target=btn(name))])


@pytest.mark.parametrize("target", [
    Target(role="form", selector="form#compose"),
    Target(role="form", name="Checkout", selector="form#checkout"),
    Target(role="form", name="Search", selector="form#q"),
    None,
])
def test_submits_are_risky_even_if_intent_is_unknown(target):
    assert routines.is_risky([Step(kind="submit", target=target)])


@pytest.mark.parametrize("key", ["Ctrl+Enter", "Cmd+Enter"])
def test_send_shortcuts_are_risky(key):
    assert routines.is_risky([Step(kind="key", target=box("Message"), value=key)])


@pytest.mark.parametrize("target", [
    box("Message #general"),
    box("Message Body"),
    Target(role="textbox", tag="div", selector="#chatComposer"),
])
def test_plain_enter_on_message_composers_is_risky(target):
    assert routines.is_risky([Step(kind="key", target=target, value="Enter")])


def test_plain_enter_in_search_remains_non_risky():
    target = Target(role="searchbox", name="Search messages", tag="input")
    assert not routines.is_risky([Step(kind="key", target=target, value="Enter")])


def test_forward_menu_action_is_risky_but_browser_navigation_is_not():
    assert routines.is_risky([Step(kind="click", target=btn("Forward", role="menuitem"))])
    assert not routines.is_risky([Step(kind="click", target=btn("Back", role="link"))])
    assert not routines.is_risky([Step(kind="navigate", url=GH + "/issues/412")])


def test_risky_credential_fields_and_sensitive_navigation():
    assert routines.is_risky([Step(kind="input", target=box("IBAN"), value="x")])
    assert routines.is_risky([Step(kind="navigate", url=SHOP + "/checkout")])
    assert not routines.is_risky([])


def test_learned_routine_risky_flag():
    def ep(i, last):
        ts = T0 + i * DAY
        return episode(f"r{i}", SHOP, [nav(SHOP, 0, "/cart", ts), ev(SHOP, 1, "click", btn("Review"), ts=ts),
                                       ev(SHOP, 2, "click", btn(last), ts=ts)], ts)
    assert routines.learn([ep(0, "Pay now"), ep(1, "Pay now")])[0].risky is True
    assert routines.learn([ep(0, "Send"), ep(1, "Send")])[0].risky is True
    assert routines.learn([ep(0, "Delete"), ep(1, "Delete")])[0].risky is True
    assert routines.learn([ep(0, "Save"), ep(1, "Save")])[0].risky is False


# --- suggest ------------------------------------------------------------------------------------------------------
def live_episode(events, eid="live", origin=GH):
    return Episode(id=eid, tab_id="t9", origin=origin, started=T0, ended=T0 + 30, events=events)


LIVE = T0 + 9 * DAY


def live_open(number=412, ts=LIVE, extra=()):
    return live_episode([nav(GH, 0, f"/issues/{number}", ts), *extra])


def test_suggest_strong_exact_match_is_above_the_app_threshold():
    rs = routines.learn(issues(5))
    s = routines.suggest(rs, live_open(), T0 + 9 * DAY)
    assert s is not None
    assert s.episode_id == "live" and s.routine.rule_id == rs[0].rule_id
    assert s.confidence >= 0.7
    assert names(s.steps) == [("click", "Labels"), ("click", "triage")]
    assert "like the last 5" in s.question and s.question.endswith("?")


@pytest.mark.parametrize(("field", "value_class"), [("Password", None), ("Message", "secret")])
def test_suggest_expires_the_trigger_at_the_live_secret_barrier(field, value_class):
    rs = routines.learn(issues(4))
    secret = ev(GH, 1, "input", box(field), vc=value_class, ts=LIVE)

    assert routines.suggest(rs, live_open(), LIVE) is not None
    assert routines.suggest(rs, live_open(extra=[secret]), LIVE) is None
    restarted = live_open(extra=[secret, nav(GH, 2, "/issues/413", LIVE)])
    assert routines.suggest(rs, restarted, LIVE) is not None


def test_opaque_navigation_cannot_be_a_trigger_and_expires_a_live_trigger():
    samples = issues(3)
    opaque = [ep.model_copy(update={"events": [
        ep.events[0].model_copy(update={"opaque_navigation": True}), *ep.events[1:]]
    }) for ep in samples]
    rules = routines.learn(opaque)
    assert all(rule.trigger[0].kind != "navigate" for rule in rules)
    assert routines.suggest(rules, live_open(), LIVE) is None
    ordinary = routines.learn(samples)
    assert routines.suggest(ordinary, live_open(), LIVE) is not None
    boundary = nav(GH, 1, "/issues/412", LIVE).model_copy(update={"opaque_navigation": True})
    assert routines.suggest(ordinary, live_open(extra=[boundary]), LIVE) is None
    restarted = live_open(extra=[boundary, nav(GH, 2, "/issues/413", LIVE)])
    assert routines.suggest(ordinary, restarted, LIVE) is not None


def test_confidence_grows_with_support_and_stays_in_range():
    c = [routines.suggest(routines.learn(issues(n)), live_open(), T0).confidence for n in (2, 3, 6, 12)]
    assert c == sorted(c) and all(0 < x <= 1 for x in c)
    assert c[0] < 0.7 <= c[1]


def test_weak_partial_trigger_match_is_below_hint_threshold():
    """Two-action trigger, but the live episode only shows the second action (it started part-way)."""
    r = LearnedRoutine(rule_id="x", origin=GH, title="t", support=5, evidence=["a"] * 5,
                       trigger=[Step(kind="navigate", url=GH + "/issues/{n}"), Step(kind="click", target=btn("Labels"))],
                       steps=[Step(kind="click", target=btn("triage", role="menuitem"))])
    part = live_episode([ev(GH, 0, "click", btn("Labels"))])
    full = live_episode([nav(GH, 0, "/issues/7", LIVE), ev(GH, 1, "click", btn("Labels"), ts=LIVE)])
    weak, strong = routines.suggest([r], part, T0), routines.suggest([r], full, T0)
    assert weak is not None and weak.confidence < 0.5
    assert strong is not None and strong.confidence >= 0.7 > weak.confidence


def test_selector_mismatch_lowers_confidence_a_little():
    rs = routines.learn(issues(4))
    exact = routines.suggest(rs, live_open(), T0).confidence
    odd = Target(role="button", name="Labels", tag="button", selector="#other")
    live = live_episode([nav(GH, 0, "/issues/9")])
    r = rs[0].model_copy(update={"trigger": [Step(kind="click", target=btn("Labels"))], "steps": rs[0].steps[1:]})
    a = routines.suggest([r], live_episode([ev(GH, 0, "click", btn("Labels"))]), T0).confidence
    b = routines.suggest([r], live_episode([ev(GH, 0, "click", odd)]), T0).confidence
    assert b < a and exact > 0


def test_no_suggestion_on_other_origin_or_no_match():
    rs = routines.learn(issues(4))
    other = live_episode([nav(SHOP, 0, "/issues/9")], origin=SHOP)
    assert routines.suggest(rs, other, T0) is None
    nothing = live_episode([nav(GH, 0, "/settings"), ev(GH, 1, "click", btn("Profile"))])
    assert routines.suggest(rs, nothing, T0) is None
    assert routines.suggest([], live_open(), T0) is None
    assert routines.suggest(rs, live_episode([]), T0) is None


def test_does_not_repeat_steps_already_done():
    rs = routines.learn(issues(4))
    half = live_open(extra=[ev(GH, 1, "click", btn("Labels"), url=f"{GH}/issues/412", ts=LIVE)])
    s = routines.suggest(rs, half, T0)
    assert s is not None and names(s.steps) == [("click", "triage")]
    done = live_open(extra=[ev(GH, 1, "click", btn("Labels"), ts=LIVE), ev(GH, 2, "click", btn("triage", role="menuitem"), ts=LIVE)])
    assert routines.suggest(rs, done, T0) is None


def test_suggest_fills_today_template():
    eps = [form_episode(i, value="Weekly report", date=datetime.fromtimestamp(T0 + i * DAY).date().isoformat())
           for i in range(3)]
    rs = [r for r in routines.learn(eps) if any(s.value == "{{today}}" for s in r.steps)]
    assert rs
    now = datetime(2027, 3, 9, 12, 0).timestamp()
    live = live_episode([nav(GH, 0, "/new", now)] + [ev(GH, 1, "click", btn("New task"), ts=now)][:0])
    s = routines.suggest(rs, live, now)
    assert s is not None
    filled = [x.value for x in s.steps if x.target and x.target.name == "Due"]
    assert filled == ["2027-03-09"]
    assert all("{{" not in (x.value or "") for x in s.steps)
    assert any(x.value == "{{today}}" for x in s.routine.steps)  # the routine itself keeps the template


def test_best_single_match_prefers_the_longer_trigger():
    rs = routines.learn(issues(4))
    base = rs[0]
    long_trigger = base.model_copy(update={"rule_id": "zz", "trigger": [Step(kind="navigate", url=GH + "/issues/{n}"),
                                                                       base.steps[0]], "steps": base.steps[1:]})
    live = live_open(extra=[ev(GH, 1, "click", btn("Labels"), ts=LIVE)])
    s = routines.suggest([base, long_trigger], live, T0)
    assert s.routine.rule_id == "zz" and names(s.steps) == [("click", "triage")]


# --- ambiguous ----------------------------------------------------------------------------------------------------
def branch_episodes(counts):
    eps, i = [], 0
    for label, n in counts.items():
        for _ in range(n):
            eps.append(issue_episode(i, 500 + i, label=label))
            i += 1
    return eps


def test_ambiguous_finds_a_two_way_branch():
    eps = branch_episodes({"triage": 3, "bug": 2})
    got = routines.ambiguous(eps)
    labels = [b for b in got if b.trigger[0].target and b.trigger[0].target.name == "Labels"]
    assert len(labels) == 1
    b = labels[0]
    assert b.origin == GH and len(b.options) == 2 and b.counts == [3, 2]
    assert [o[-1].target.name for o in b.options] == ["triage", "bug"]
    assert len(b.evidence) == 5
    assert b.question == "After you click 'Labels' you pick different things. Which should I do?"


def test_ambiguous_ignores_a_single_ending_and_free_text():
    assert routines.ambiguous(issues(4)) == []
    eps = [form_episode(i, value=f"unique text {i}") for i in range(3)]
    assert all(len(b.options) < 2 or b.trigger[0].target.name != "New task" for b in routines.ambiguous(eps))


def test_ambiguous_needs_the_trigger_twice():
    assert routines.ambiguous(branch_episodes({"triage": 1, "bug": 1})) != []  # twice: one each
    assert routines.ambiguous(branch_episodes({"triage": 1})) == []


def test_learn_stops_before_the_branch_so_the_app_can_ask():
    eps = branch_episodes({"triage": 3, "bug": 2})
    rs = routines.learn(eps)
    assert rs, "the shared part (open issue -> Labels) is still a routine"
    for r in rs:
        assert ("click", "triage") not in names(r.steps) and ("click", "bug") not in names(r.steps)
    assert names(rs[0].steps) == [("click", "Labels")]


def test_suggest_works_on_a_pseudo_routine_built_from_a_branch():
    eps = branch_episodes({"triage": 3, "bug": 2})
    b = [x for x in routines.ambiguous(eps) if x.trigger[0].target.name == "Labels"][0]
    live = live_open(extra=[ev(GH, 1, "click", btn("Labels"), ts=LIVE)])
    for steps, count in zip(b.options, b.counts):
        pseudo = LearnedRoutine(rule_id="amb_x", origin=b.origin, title="x", trigger=b.trigger, steps=steps,
                                support=max(2, count), evidence=b.evidence)
        s = routines.suggest([pseudo], live, T0)
        assert s is not None and names(s.steps) == names(steps)
        assert s.routine.rule_id == "amb_x" and 0.5 <= s.confidence <= 1


def test_dominant_habit_is_not_a_branch_when_context_decides():
    """Labels after 'issues' always means triage, after 'pulls' always bug: no question needed."""
    eps = []
    for i in range(4):
        page, label = ("issues", "triage") if i % 2 == 0 else ("pulls", "bug")
        ts = T0 + i * DAY
        eps.append(episode(f"c{i}", GH, [nav(GH, 0, f"/{page}", ts), ev(GH, 1, "click", btn(f"Open {page}"), ts=ts),
                                         ev(GH, 2, "click", btn("Labels"), ts=ts),
                                         ev(GH, 3, "click", btn(label, role="menuitem"), ts=ts)], ts))
    assert [b for b in routines.ambiguous(eps) if b.trigger[0].target and b.trigger[0].target.name == "Labels"] == []


# --- min_support (Option+L "do it now" learns from routines seen only once) -----------------------------------------
def test_learn_default_still_needs_two_episodes():
    assert routines.learn(issues(1)) == []
    assert routines.learn(issues(1), min_support=2) == []
    assert routines.learn(issues(2)) == routines.learn(issues(2), min_support=2)


def test_min_support_one_learns_what_was_seen_once():
    (r,) = [r for r in routines.learn(issues(1), min_support=1) if r.steps]
    assert r.support == 1 and r.evidence == ["g0"] and names(r.steps)[-1] == ("click", "triage")


def test_min_support_one_leaves_repeated_routines_alone():
    twice = routines.learn(issues(2))
    assert [(r.rule_id, r.support) for r in twice] == [(r.rule_id, r.support) for r in routines.learn(issues(2), min_support=1)
                                                       if r.support == 2]


def test_a_routine_seen_once_is_worded_without_a_count():
    rs = routines.learn(issues(1), min_support=1)
    s = routines.suggest(rs, live_open(), LIVE)
    assert s is not None and s.routine.support == 1 and "like last time" in s.question
