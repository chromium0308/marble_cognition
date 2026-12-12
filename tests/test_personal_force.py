"""Option+L ("do it now"): Marble acts on the best match immediately, ignoring the pause, the hint threshold and the
trust rung, but never performs a risky step without the person's Tab. Headless: fake page, window and store."""
from __future__ import annotations

import asyncio

import pytest

from marble_cognition.personal import routines
from marble_cognition.personal.contracts import Episode
from marble_cognition.trust import ASK, OFFER
from test_personal_app import ORIGIN, Harness
from test_personal_routines import btn, ev, nav, T0


@pytest.fixture()
def h(tmp_path):
    harness = Harness(tmp_path)
    yield harness
    harness.loop.close()


def force(h, after=0.0):
    h.marble.activity(h.page, "force")
    h.tick(after=after)


def only_hint(h):
    return h.kind == "hint" and h.window.state["text"]


# --- with the fake learner ------------------------------------------------------------------------------------------
def test_force_performs_at_once_at_ask_rung_and_low_confidence(h):
    h.learner.confidence = 0.2  # normally only a hint
    h.event()  # no pause: the person has just clicked
    assert h.rung == ASK
    force(h)
    assert len(h.performed) == 2
    assert h.kind == "undo" and h.window.state["can_undo"]


def test_force_is_an_accepted_offer_for_trust(h):
    h.event()
    force(h)
    assert h.ledger.standing("me", "r1").accepts == 0  # still inside the undo window
    h.tick(after=6)
    assert h.ledger.standing("me", "r1").accepts == 1 and h.kind == "presence"


def test_force_is_never_an_automatic_run(h):
    seen = []
    original = h.marble.perform

    async def spy(page, step, *, guard=None, automatic=False):
        seen.append(automatic)
        return await original(page, step, guard=guard, automatic=automatic)

    h.marble.perform = spy
    h.event()
    force(h)
    assert seen == [False, False]


def test_force_relearns_right_away_ignoring_the_gap(h):
    h.event()
    h.learner.routines = [h.learner.routines[0].model_copy(update={"title": "Fresh"})]
    force(h)  # the clock has not moved since the last relearn
    assert h.marble.routines[0].title == "Fresh"
    assert h.learner.learned_with[1] == 2  # the normal relearn, not the support-1 one, found a match


def test_force_does_not_count_as_the_persons_activity(h):
    h.event()
    before = h.marble._last_input
    h.clock.t += 2
    h.marble.activity(h.page, "force")
    assert h.marble._last_input == before
    h.tick()
    assert len(h.performed) == 2  # not "took over" by its own key


def test_nothing_learned_shows_a_short_hint_and_does_nothing(h):
    h.learner.routines = []
    h.event()
    force(h)
    assert h.performed == [] and h.kind == "hint"
    assert h.window.state["text"] == "Nothing I've learned fits here yet."
    h.tick(after=7)
    assert h.kind == "presence"


def test_no_live_episode_is_nothing_learned_too(h):
    force(h)
    assert h.performed == [] and h.window.state["text"] == "Nothing I've learned fits here yet."


def test_paused_does_nothing_but_says_so(h):
    h.say("pause")
    h.event()
    force(h)
    assert h.performed == [] and h.kind == "hint" and h.window.state["text"] == "Lychee is paused."
    h.say("resume")
    h.tick(after=7)
    assert h.kind == "presence" and h.performed == []


def test_force_while_running_is_dropped(h):
    h.event()
    h.during = lambda: h.marble.activity(h.page, "force")
    force(h)
    assert len(h.performed) == 2 and not h.marble._inbox
    h.during = None
    h.tick(after=0.1)
    assert len(h.performed) == 2  # no second run queued up behind the first


def test_undo_after_a_forced_run_works_and_counts_as_undo(h):
    h.earn(OFFER)
    h.event()
    force(h)
    assert len(h.performed) == 2
    h.marble.activity(h.page, "undo")
    h.tick()
    assert h.undone == list(reversed(h.performed))
    assert h.rung < OFFER and h.ledger.standing("me", "r1").accepts == 3 * OFFER  # nothing earned by the undone run


def test_the_person_touching_the_page_stops_a_forced_run(h):
    h.event()
    def touch():
        h.clock.t += 1
        h.marble.activity(h.page, "key")

    h.during = touch
    force(h)
    assert len(h.performed) == 0 and h.ledger.standing("me", "r1").accepts == 0


# --- with the real learner ------------------------------------------------------------------------------------------
def run_episode(eid, i, *labels, last=None):
    """open an issue, click Labels, pick triage, then maybe a last click."""
    ts = T0 + i * 86400
    url = f"{ORIGIN}/issues/{400 + i}"
    evs = [nav(ORIGIN, 0, f"/issues/{400 + i}", ts), ev(ORIGIN, 1, "click", btn("Labels"), url=url, ts=ts),
           ev(ORIGIN, 2, "click", btn("triage", role="menuitem"), url=url, ts=ts)]
    if last:
        evs.append(ev(ORIGIN, 3, "click", btn(last), url=url, ts=ts))
    return Episode(id=eid, tab_id="t1", origin=ORIGIN, started=ts, ended=ts + 12, events=evs)


def live_labels(eid="live"):
    ts = T0 + 30 * 86400
    url = f"{ORIGIN}/issues/412"
    return Episode(id=eid, tab_id="t1", origin=ORIGIN, started=ts, ended=ts + 6, events=[
        nav(ORIGIN, 0, "/issues/412", ts), ev(ORIGIN, 1, "click", btn("Labels"), url=url, ts=ts)])


@pytest.fixture()
def real(tmp_path):
    harness = Harness(tmp_path)
    harness.marble.learner = routines
    yield harness
    harness.loop.close()


def setup_real(h, past, live):
    h.store.all = list(past)
    h.store.live = {"t1": live}
    h.marble.on_event(live.events[-1].model_copy(update={"ts": h.clock.t}), h.page)


def clicked(h):
    return [(s.kind, s.target.name) for s in h.performed]


def test_force_with_a_matching_routine_performs_its_steps(real):
    setup_real(real, [run_episode("a", 0), run_episode("b", 1), run_episode("c", 2)], live_labels())
    force(real)
    assert clicked(real) == [("click", "triage")]


def test_force_uses_a_routine_seen_only_once(real):
    setup_real(real, [run_episode("a", 0)], live_labels())
    real.run(real.marble.relearn())
    assert real.marble.routines == []  # nothing is learned the normal way
    force(real)
    assert clicked(real) == [("click", "triage")]
    assert real.marble.routines == []  # and the once-seen routine is not kept as "learned"
    assert real.kind == "undo"


def test_a_once_seen_routine_is_not_used_when_it_is_the_live_episode_itself(real):
    live = Episode(id="live", tab_id="t1", origin=ORIGIN, started=T0, ended=T0 + 20, events=[
        nav(ORIGIN, 0, "/issues/1", T0), ev(ORIGIN, 1, "click", btn("Labels"), ts=T0),
        ev(ORIGIN, 2, "click", btn("triage", role="menuitem"), ts=T0), nav(ORIGIN, 3, "/issues/2", T0)])
    # control: learned from itself, the live episode would suggest its own history back to itself
    assert routines.suggest(routines.learn([live], min_support=1), live, T0)
    setup_real(real, [live], live)
    force(real)
    assert real.performed == [] and real.window.state["text"] == "Nothing I've learned fits here yet."


def test_learner_gets_only_past_episodes_for_the_forced_learning(real, monkeypatch):
    calls = []
    real_learn = routines.learn
    monkeypatch.setattr(routines, "learn", lambda eps, **kw: (calls.append(([e.id for e in eps], kw)), real_learn(eps, **kw))[1])
    live = live_labels()
    setup_real(real, [run_episode("a", 0), live], live)
    force(real)
    assert calls[-1] == (["a"], {"min_support": 1})


def test_risky_routine_performs_the_safe_prefix_then_offers_the_rest(real):
    past = [run_episode(n, i, last="Delete") for i, n in enumerate("abc")]
    setup_real(real, past, live_labels())
    force(real)
    assert clicked(real) == [("click", "triage")]  # nothing risky was clicked
    real.tick(after=6)  # the Done window is over
    assert real.kind == "offer" and real.window.state["tag"] == "Offer"
    assert ("click", "Delete") not in clicked(real)
    real.say("accept")  # the person's Tab
    assert clicked(real) == [("click", "triage"), ("click", "Delete")]


def test_risky_first_step_performs_nothing_and_offers(real):
    def episode(eid, i):
        ts = T0 + i * 86400
        url = f"{ORIGIN}/issues/{400 + i}"
        return Episode(id=eid, tab_id="t1", origin=ORIGIN, started=ts, ended=ts + 9, events=[
            nav(ORIGIN, 0, f"/issues/{400 + i}", ts), ev(ORIGIN, 1, "click", btn("Labels"), url=url, ts=ts),
            ev(ORIGIN, 2, "click", btn("Delete"), url=url, ts=ts)])

    setup_real(real, [episode("a", 0), episode("b", 1)], live_labels())
    force(real)
    assert real.performed == [] and real.kind == "offer"
    assert real.rung == ASK


# --- the page script ------------------------------------------------------------------------------------------------
def test_option_l_is_caught_in_the_page_and_not_typed():
    from marble_cognition.personal import app

    async def body():
        from playwright.async_api import async_playwright

        async with async_playwright() as pw:
            try:
                browser = await pw.chromium.launch(channel="chrome", headless=True)
            except Exception as e:
                pytest.skip(f"Chrome can't launch: {e}")
            context = await browser.new_context()
            page = await context.new_page()
            seen = []
            await app.watch_activity(context, lambda _page, kind: seen.append(kind))
            html = '<input id="a"><script>window.pageKeys=[];addEventListener("keydown",e=>pageKeys.push(e.code),false)</script>'
            await page.route("http://marble.test/", lambda r: r.fulfill(content_type="text/html", body=html))
            await page.goto("http://marble.test/")
            await page.click("#a")
            seen.clear()
            await page.keyboard.press("Alt+KeyL")
            await page.wait_for_timeout(100)
            # the Alt keydown itself is ordinary activity; the L is only ever "force", once
            assert seen.count("force") == 1 and seen[-1] == "force" and seen.count("key") <= 1
            assert await page.input_value("#a") == ""  # not typed
            assert "KeyL" not in await page.evaluate("pageKeys")  # the site never saw the L
            seen.clear()
            await page.keyboard.press("KeyL")
            await page.keyboard.press("Control+Alt+KeyL")
            await page.wait_for_timeout(100)
            assert "force" not in seen and await page.input_value("#a") == "l"
            await browser.close()

    asyncio.run(body())
