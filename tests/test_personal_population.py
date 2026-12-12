"""Option+L's popular-answer tier (personal/population.py): learned from public trajectories, used only when the
person's own data has nothing, only ever a one-click Offer, never risky, never a fill, empty-safe.

Data here is a FICTIONAL fixture in Mind2Web's documented schema (tests/fixtures/population/), plus two real Mind2Web
action strings quoted from the dataset's own data_inspector.ipynb (CC BY 4.0) to pin the parser to the real format."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from marble_cognition.personal import population, routines
from marble_cognition.personal.brain import NOTHING_FITS
from marble_cognition.personal.contracts import Episode, LearnedRoutine, PageEvent, Step, Target
from test_personal_app import ORIGIN, Harness, routine
from test_personal_routines import T0, btn, ev, nav

FIXTURE = Path(__file__).parent / "fixtures" / "population" / "mind2web_FICTIONAL_sample.json"


def trajectories(**kw):
    return [population.from_mind2web(t, **kw) for t in json.loads(FIXTURE.read_text(encoding="utf-8"))]


def prior_from(trajs, sample_only=False, min_sites=3):
    return {"version": 1, "sample_only": sample_only, "source": {"name": "test data"},
            "contexts": population.learn(trajs, min_sites)}


def traj(site, *steps, page="product"):
    return {"site": site, "steps": [{"page": page, "page_id": 0, "kind": k, "role": r, "name": n} for k, r, n in steps]}


PRODUCT_CONTROLS = [["button", "Add to cart"], ["tab", "Reviews"], ["link", "Help"], ["button", "Send"]]


def product_prior(*first, sites=4):
    """On product pages, people click `first` (in order of popularity) right after arriving."""
    trajs = []
    for i, (role, name) in enumerate(first):
        trajs += [traj(f"s{i}-{k}", ("click", role, name)) for k in range(sites + len(first) - i)]
    return prior_from(trajs)


# --- format and conversion ------------------------------------------------------------------------------------------
def test_parses_real_mind2web_action_strings_and_drops_values():
    # quoted from Mind2Web's data_inspector.ipynb output (train_0.json, exploretock), CC BY 4.0
    assert population.parse_action_repr("[combobox]  Reservation type -> SELECT: Pickup") == \
        ("combobox", "Reservation type", "SELECT")
    assert population.parse_action_repr("[button]  Update search -> CLICK") == ("button", "Update search", "CLICK")
    assert population.parse_action_repr("[svg]   -> CLICK") == ("svg", "", "CLICK")
    assert population.parse_action_repr("not an action") is None


def test_converter_keeps_no_values_urls_or_task_text():
    raw = FIXTURE.read_text(encoding="utf-8")
    assert "FICTIONAL-SECRET-VALUE-42" in raw and "FICTIONAL message text" in raw
    out = json.dumps(trajectories())
    assert "FICTIONAL-SECRET-VALUE-42" not in out and "FICTIONAL message text" not in out
    assert "FICTIONAL task" not in out and "http" not in out
    assert all(set(s) == {"page", "page_id", "kind", "role", "name"} for t in trajectories() for s in t["steps"])


def test_page_types_from_page_controls():
    t = trajectories()[0]["steps"]
    assert [s["page"] for s in t[:5]] == ["search start", "search start", "search results", "search results", "product"]
    assert population.page_type("", [("textbox", "Password"), ("button", "Sign in")]) == "sign-in"
    assert population.page_type("/acme/repo/issues/new New issue", []) == "issue form"
    assert population.page_type("", [("textbox", "Write a message"), ("button", "Send")]) == "compose"
    assert population.page_type("", []) == "page"


def test_learn_counts_sites_and_keeps_only_named_clicks():
    contexts = prior_from(trajectories())["contexts"]
    for ctx in contexts.values():
        for e in ctx["next"]:
            assert e["kind"] == "click" and e["role"] in population.OFFERABLE_ROLES and e["name"]
            assert e["sites"] >= population.MIN_SITES and e["count"] >= e["sites"]
    assert contexts["product||arrive"]["next"][0]["name"] == "Reviews"


def test_min_sites_drops_one_sites_habit():
    trajs = [traj("only-site", ("click", "button", "Weird thing")) for _ in range(50)]
    assert population.learn(trajs, min_sites=3) == {}


# --- lookup safety --------------------------------------------------------------------------------------------------
def test_risky_popular_step_is_never_offered_next_safe_one_is():
    prior = product_prior(("button", "Send"), ("tab", "Reviews"))
    assert prior["contexts"]["product||arrive"]["next"][0]["name"] == "Send"  # most popular is risky
    step, entry, _ = population.lookup(prior, "product", population.ARRIVE)
    assert entry["name"] == "Reviews" and not routines.is_risky([step])
    only_risky = product_prior(("button", "Send"), ("button", "Delete"), ("button", "Pay now"))
    assert population.lookup(only_risky, "product", population.ARRIVE) is None


def test_never_a_fill_even_from_a_tampered_table():
    prior = {"version": 1, "sample_only": False, "contexts": {"form||arrive": {"total": 9, "next": [
        {"kind": "input", "role": "textbox", "name": "Email", "key": "input|textbox|email", "count": 9, "sites": 9,
         "value": "x@y.z"},
        {"kind": "click", "role": "textbox", "name": "Email", "key": "click|textbox|email", "count": 8, "sites": 8}]}}}
    assert population.lookup(prior, "form", population.ARRIVE) is None


def test_step_not_on_the_page_is_not_offered():
    prior = product_prior(("tab", "Reviews"), ("button", "Add to cart"))
    present = population.on_page([("button", "Add to cart")])
    _, entry, _ = population.lookup(prior, "product", population.ARRIVE, present)
    assert entry["name"] == "Add to cart"
    assert population.lookup(prior, "product", population.ARRIVE, population.on_page([])) is None


@pytest.mark.parametrize("prior", [None, {}, {"version": 1, "contexts": {}}, {"version": 99, "contexts": {"x": 1}}])
def test_empty_or_unknown_prior_is_safe(prior, tmp_path):
    assert population.lookup(prior, "product", population.ARRIVE) is None
    assert not population.enabled(prior, tmp_path)
    assert population.suggestion(prior, None, f"{ORIGIN}/x", {"controls": PRODUCT_CONTROLS}) is None


def test_load_missing_or_broken_file_is_empty(tmp_path):
    assert population.load(tmp_path / "nope.json") == {}
    (tmp_path / "bad.json").write_text("{not json", encoding="utf-8")
    assert population.load(tmp_path / "bad.json") == {}


def test_shipped_prior_is_empty_or_real_and_says_so():
    shipped = population.load()
    assert shipped.get("version") == 1
    if population.size(shipped) == 0:
        assert not population.enabled(shipped, None)
    else:  # once the owner builds it from Mind2Web
        assert shipped["sample_only"] is False and "CC BY 4.0" in shipped["source"]["licence"]


def test_setting_default_on_only_when_non_empty_and_real(tmp_path):
    real = product_prior(("tab", "Reviews"))
    assert population.enabled(real, tmp_path)
    assert not population.enabled({**real, "sample_only": True}, tmp_path)
    (tmp_path / "settings.json").write_text('{"population_prior": false}', encoding="utf-8")
    assert not population.enabled(real, tmp_path)
    (tmp_path / "settings.json").write_text('{"population_prior": true}', encoding="utf-8")
    assert population.enabled({**real, "sample_only": True}, tmp_path)
    assert not population.enabled({"version": 1, "contexts": {}}, tmp_path)


def test_gate_on_fictional_fixture_beats_nothing_and_blocks_risky():
    trajs = trajectories(keep_controls=True)
    train = [t for t in trajs if not population.held_out(t["site"])]
    held = [t for t in trajs if population.held_out(t["site"])]
    assert train and held and not {t["site"] for t in train} & {t["site"] for t in held}
    g = population.evaluate(prior_from(train), held)
    assert g["correct"] > g["baseline_correct"] == 0 and g["risky_top1_blocked"] > 0


# --- in the brain: the tier only after the person's own fallbacks ---------------------------------------------------
async def _read(controls):
    return {"title": "Fictional Lamp", "h1": "Fictional Lamp", "controls": controls}


@pytest.fixture()
def h(tmp_path):
    harness = Harness(tmp_path, routines=[])
    harness.marble.prior = product_prior(("button", "Send"), ("tab", "Reviews"))
    harness.controls = PRODUCT_CONTROLS
    harness.marble.read_page = lambda page: _read(harness.controls)
    harness.page.url = f"{ORIGIN}/products/7"
    yield harness
    harness.loop.close()


def arrive(h):
    e = PageEvent(ts=h.clock.t, tab_id="t1", url=h.page.url, origin=ORIGIN, kind="navigate")
    h.store.live["t1"] = Episode(id="ep1", tab_id="t1", origin=ORIGIN, started=e.ts, ended=e.ts, events=[e])
    h.marble.on_event(e, h.page)


def force(h):
    h.marble.activity(h.page, "force")
    h.tick()


def test_no_personal_history_option_l_shows_a_popular_offer_and_runs_nothing(h):
    arrive(h)
    force(h)
    assert h.performed == [] and h.kind == "offer"
    assert "Reviews" in h.window.state["title"] and "Popular answer" in h.window.state["tag"]
    assert "not yours" in h.window.state["why"]
    shown = h.marble._shown.suggestion
    assert shown.routine.rule_id.startswith(population.PREFIX)
    assert [(s.kind, s.target.role, s.target.name, s.value) for s in shown.steps] == [("click", "tab", "Reviews", None)]


def test_tab_runs_one_click_with_undo_window_and_never_earns_trust(h):
    seen = []
    original = h.marble.perform

    async def spy(page, step, *, guard=None, automatic=False):
        seen.append(automatic)
        return await original(page, step, guard=guard, automatic=automatic)

    h.marble.perform = spy
    arrive(h)
    force(h)
    rid = h.marble._shown.suggestion.routine.rule_id
    h.say("accept")
    assert [(s.kind, s.target.name, s.value) for s in h.performed] == [("click", "Reviews", None)]
    assert seen == [False]  # the person's own press, never automatic
    assert h.kind == "undo" and h.window.state["can_undo"]
    h.tick(after=6)
    assert h.ledger.standing("me", rid).accepts == 0 and h.ledger.standings("me") == []


def test_undo_after_a_popular_click_works_and_records_nothing(h):
    arrive(h)
    force(h)
    h.say("accept")
    h.marble.activity(h.page, "undo")
    h.tick()
    assert h.undone == h.performed and h.ledger.standings("me") == []


def test_dismiss_records_nothing(h):
    arrive(h)
    force(h)
    h.say("dismiss")
    assert h.performed == [] and h.ledger.standings("me") == []


def test_own_routine_wins_over_the_prior(h):
    h.learner.routines = [routine()]
    h.event()
    force(h)
    assert [s.target.name for s in h.performed] == ["Labels", "Filter"]  # the person's own routine ran


def test_own_branch_wins_over_the_prior(h):
    from marble_cognition.personal.routines import Branch
    trig = [Step(kind="click", target=Target(role="button", name="Labels"))]
    h.learner.branches = [Branch(origin=ORIGIN, trigger=trig, counts=[2, 2], options=[
        [Step(kind="click", target=Target(role="menuitem", name="bug"))],
        [Step(kind="click", target=Target(role="menuitem", name="triage"))]], question="Which?")]
    h.learner.routines = [LearnedRoutine(rule_id="x", origin=ORIGIN, title="t", trigger=trig, steps=trig, support=2,
                                         evidence=["a", "b"])]
    h.run(h.marble.relearn())
    h.learner.routines = []
    h.event()
    force(h)
    assert h.kind == "ask" and h.performed == []
    assert not h.marble._shown.suggestion.routine.rule_id.startswith(population.PREFIX)


def test_once_seen_routine_wins_over_the_prior(h):
    h.marble.learner = routines
    url = f"{ORIGIN}/products/1"
    once = Episode(id="a", tab_id="t1", origin=ORIGIN, started=T0, ended=T0 + 9, events=[
        nav(ORIGIN, 0, "/products/1", T0), ev(ORIGIN, 1, "click", btn("Add to cart"), url=url, ts=T0)])
    live = Episode(id="live", tab_id="t1", origin=ORIGIN, started=T0 + 86400, ended=T0 + 86400, events=[
        nav(ORIGIN, 0, "/products/7", T0 + 86400)])
    h.store.all, h.store.live = [once], {"t1": live}
    h.marble.on_event(live.events[-1].model_copy(update={"ts": h.clock.t}), h.page)
    force(h)
    assert [s.target.name for s in h.performed] == ["Add to cart"]  # the person's own once-seen step, not "Reviews"


@pytest.mark.parametrize("change", ["empty", "setting_off", "only_risky", "not_on_page", "unreadable_page"])
def test_nothing_fits_when_the_prior_cannot_help(h, change, tmp_path):
    if change == "empty":
        h.marble.prior = {"version": 1, "contexts": {}}
    elif change == "setting_off":
        (tmp_path / "settings.json").write_text('{"population_prior": false}', encoding="utf-8")
    elif change == "only_risky":
        h.marble.prior = product_prior(("button", "Send"))
    elif change == "not_on_page":
        h.controls = [["button", "Send"]]
    else:
        async def broken(page):
            return {}
        h.marble.read_page = broken
    arrive(h)
    force(h)
    assert h.performed == [] and h.kind == "hint" and h.window.state["text"] == NOTHING_FITS


def test_the_prior_never_speaks_without_option_l(h):
    arrive(h)
    h.tick(after=30)
    assert h.kind == "presence" and h.performed == []


def test_packaged_default_keeps_old_behaviour(tmp_path):
    harness = Harness(tmp_path, routines=[])
    try:
        assert harness.marble.prior == population.load()
        harness.event()
        harness.marble.activity(harness.page, "force")
        harness.tick()
        if population.size(harness.marble.prior) == 0:
            assert harness.window.state["text"] == NOTHING_FITS and harness.performed == []
    finally:
        harness.loop.close()


# --- regression: the Slack -> Linear handoff demo (PR #90) with an enabled, non-empty prior present ------------------
ROOT = Path(__file__).resolve().parents[1]
PAGE_TYPES = ["page", "compose", "issue form", "form", "search start", "search results", "product", "sign-in",
              "checkout"]


@pytest.mark.parametrize("fallback", [False, True])
def test_slack_to_linear_handoff_demo_still_passes_with_the_prior_on(tmp_path, monkeypatch, fallback):
    import asyncio
    import importlib.util

    script = ROOT / "scripts" / "linear_demo_rehearse.py"
    if not script.exists():
        pytest.skip("the handoff demo (PR #90) is not on this branch")
    trajs = [traj(f"site-{i}", ("click", "button", "Help"), ("click", "button", "Send"), page=pt)
             for pt in PAGE_TYPES for i in range(4)]
    path = tmp_path / "population_prior.json"
    path.write_text(json.dumps(prior_from(trajs)), encoding="utf-8")
    real_load, loaded = population.load, []

    def spy(p=None):
        loaded.append(population.size(real_load(p)))
        return real_load(p)

    monkeypatch.setattr(population, "PRIOR_PATH", path)
    monkeypatch.setattr(population, "load", spy)
    assert population.enabled(real_load(path), None)
    spec = importlib.util.spec_from_file_location("linear_demo_rehearse", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    try:
        checks = asyncio.run(mod.rehearse(tmp_path / "out", headed=False, fallback=fallback))
    except Exception as e:  # pragma: no cover
        if "Executable doesn't exist" in str(e) or "channel" in str(e):
            pytest.skip(f"Chrome can't launch: {e}")
        raise
    assert loaded and all(n > 0 for n in loaded)  # the demo's Marble really had the prior
    bad = [(c, d) for c, ok, d in checks if not ok]
    assert not bad, bad
