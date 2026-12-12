import json
import logging
import shutil
from pathlib import Path

import pytest

from marble_cognition.lychee.recipe import Recipe, RecipeStore
from marble_cognition.lychee.recorder import LiveEvent, Recorder
from marble_cognition.lychee.validate import LYCHEE_DATA, validate_tree

SEEDS = LYCHEE_DATA / "slack-bug-to-jira" / "rollouts"
MSG = {"msg_id": "M-2", "author": "Ana", "permalink": "https://northwind.slack.test/archives/bugs/p2",
       "text": "Checkout button does nothing on Safari.\n1. Add item\n2. Click Place order. Regression since Tuesday."}
URL = "https://northwind.jira.test/browse/SHOP-101"


def ev(app, typ, target, t, value=None, **kw):
    return {"app": app, "type": typ, "target": target, "t_ms": 1_000_000 + t, "value": value, **kw}


def script(with_source=True, mid="M-2"):
    s = [ev("slack", "click", f"Open thread {mid}", 0, x=400, y=200, msg_id=mid)]
    if with_source:
        s.append(ev("slack", "observe", f"Message {mid}", 50, json.dumps(MSG)))
    s += [
        ev("slack", "focus", "Reply", 100),
        ev("jira", "click", "Create issue", 2000, x=1100, y=90),
        ev("jira", "type", "Summary", 5000, "Checkout butt"),
        ev("jira", "type", "Summary", 5200, "Checkout button does nothing on Safari"),
        ev("jira", "type", "Steps to reproduce", 9000, "1. Add item\n2. Click Place order"),
        ev("jira", "select", "Component", 11000, "Checkout"),
        ev("jira", "type", "Labels", 13000, "Safari, Regression , safari"),
        ev("jira", "type", "Slack link", 15000, MSG["permalink"]),
        ev("jira", "select", "Priority", 18000, "P2"),
        ev("jira", "click", "Create", 20000, x=700, y=5000),  # y outside the viewport: clamped
        ev("jira", "observe", "Created SHOP-101", 20300, URL),
        ev("slack", "type", "Reply", 24000, f"Filed SHOP-101: {URL}"),
        ev("slack", "click", "Send reply", 26000, x=1000, y=660),
    ]
    return s


def run(events, rec=None):
    rec = rec or Recorder()
    out = [r for e in events if (r := rec.feed(e))]
    return rec, out


def test_scripted_run_yields_one_recipe():
    rec, out = run(script())
    assert len(out) == 1
    r = out[0]
    assert r.workflow_id == "slack-bug-to-jira" and r.ticket == "SHOP-101" and r.provenance == "live"
    assert r.source == MSG
    assert r.fields == {"summary": "Checkout button does nothing on Safari",
                        "steps": "1. Add item\n2. Click Place order", "component": "Checkout",
                        "labels": ["safari", "regression"], "priority": "P2", "link": MSG["permalink"]}
    assert r.reply == f"Filed SHOP-101: {URL}"
    assert r.duration_ms == 26000
    assert r.steps[0] == {"app": "slack", "type": "click", "target": "Open thread M-2"}
    assert all(s["type"] != "observe" for s in r.steps)
    assert rec.stage == "idle"
    nodes = [e["node_id"] for e in rec.last_rollout["events"]]
    assert nodes == ["read", "open", "fill", "fill", "fill", "fill", "fill", "priority", "create", "create",
                     "reply", "reply"]
    assert nodes.count("fill") == 5  # Summary keystrokes were coalesced


def test_rollout_shape_and_validates(tmp_path):
    rec, _ = run(script())
    ro = rec.last_rollout
    assert ro["events"][0]["t_ms"] == 0 and ro["provenance"] == "consented-human"
    assert all(0 <= e["y"] < ro["viewport"]["height"] for e in ro["events"] if e["type"] == "click")
    wf = tmp_path / "slack-bug-to-jira"
    (wf / "rollouts").mkdir(parents=True)
    shutil.copy(LYCHEE_DATA / "slack-bug-to-jira" / "workflow.json", wf / "workflow.json")
    (wf / "rollouts" / f"{ro['rollout_id']}.json").write_text(json.dumps(ro))
    assert "OK" in validate_tree(wf)


def test_seeds_validate_and_load():
    assert "OK: 1 Workflow(s), 4 rollout(s)" in validate_tree(LYCHEE_DATA)
    recipes = RecipeStore([SEEDS]).all()
    assert [r.recipe_id for r in recipes] == ["seed-01", "seed-02", "seed-03", "seed-04"]
    assert all(r.provenance == "synthetic" and r.source["msg_id"].startswith("H-") for r in recipes)
    assert all(30_000 <= r.duration_ms <= 60_000 for r in recipes)
    checkout = [r for r in recipes if r.fields["component"] == "Checkout"]
    assert sorted(r.fields["priority"] for r in checkout) == ["P1", "P2"]
    assert sorted(r.fields["priority"] for r in recipes) == ["P1", "P1", "P2", "P2"]


def test_seed_replay_reproduces_recipe():
    for path in sorted(SEEDS.glob("*.json")):
        ro = json.loads(path.read_text())
        rec = Recorder(provenance="synthetic", rollout_id=ro["rollout_id"])
        rec.set_source(ro["source"])
        got = None
        for e in ro["events"]:
            got = rec.feed({**e, "t_ms": 5_000 + e["t_ms"]}) or got
        assert got is not None
        assert got.to_dict() == Recipe.from_rollout(ro).to_dict()


def test_labels_and_summary_derive_from_message():
    for r in RecipeStore([SEEDS]).all():
        text = r.source["text"]
        assert r.fields["steps"] in text
        assert ("regression" in r.fields["labels"]) == ("regression" in text.lower())


def test_abandoned_run_restarts():
    s = script(mid="M-3")
    prefix = [ev("slack", "click", "Open thread M-1", -5000, msg_id="M-1"),
              ev("jira", "click", "Create issue", -3000, x=10, y=10),
              ev("jira", "type", "Summary", -2000, "wrong bug")]
    rec, out = run(prefix + s)
    assert rec.restarts == 1 and len(out) == 1
    assert out[0].fields["summary"] == "Checkout button does nothing on Safari"
    assert out[0].source["msg_id"] == "M-3"
    assert out[0].duration_ms == 26000


def test_cancel_keeps_read_and_clears_form():
    events = script()
    i = next(n for n, e in enumerate(events) if e["target"] == "Summary")
    events[i:i] = [ev("jira", "type", "Summary", 2500, "junk"), ev("jira", "click", "Cancel", 2600, x=5, y=5),
                   ev("jira", "click", "Create issue", 2700, x=1100, y=90)]
    _, out = run(events)
    assert len(out) == 1 and out[0].fields["summary"].startswith("Checkout")
    assert [s["target"] for s in out[0].steps].count("Create issue") == 1


def test_rejected_create_is_not_recorded():
    events = script()
    i = next(n for n, e in enumerate(events) if e["target"] == "Summary")
    events[i:i] = []  # create without summary first
    events.insert(i, ev("jira", "click", "Create", 2500, x=700, y=700))
    _, out = run(events)
    assert len(out) == 1 and [s["target"] for s in out[0].steps].count("Create") == 1


def test_no_source_event_is_graceful():
    rec, out = run(script(with_source=False))
    r = out[0]
    assert r.source == {"msg_id": "M-2", "author": "", "text": "", "permalink": MSG["permalink"]}
    assert r.fields["link"] == MSG["permalink"]


def test_source_before_open_and_bad_source():
    rec = Recorder()
    rec.feed(ev("slack", "observe", "Message M-2", -10, json.dumps(MSG)))
    rec.feed(ev("slack", "observe", "Message M-2", -5, "not json"))
    rec.feed(ev("slack", "click", "Open thread M-2", 0))
    assert rec.source == MSG


def test_reply_without_key_does_not_complete():
    events = script()
    events[-2] = ev("slack", "type", "Reply", 24000, "on it")
    rec, out = run(events)
    assert out == [] and rec.stage == "created"


def test_malformed_events_ignored():
    bad = [None, 5, "x", {}, {"app": "mail", "type": "click", "target": "x", "t_ms": 1},
           {"app": "slack", "type": "hover", "target": "x", "t_ms": 1},
           {"app": "slack", "type": "click", "target": "  ", "t_ms": 1},
           {"app": "slack", "type": "click", "target": "Open thread M-2", "t_ms": "soon"},
           {"app": "slack", "type": "click", "target": 7, "t_ms": 1}]
    assert all(LiveEvent.from_raw(b) is None for b in bad)
    rec = Recorder()
    assert [rec.feed(b) for b in bad] == [None] * len(bad)
    junk = [{"app": "jira", "type": "type", "target": "Summary", "t_ms": 1, "value": "x"}]
    events = script()
    events[2:2] = bad + junk
    _, out = run(events)
    assert len(out) == 1 and out[0].ticket == "SHOP-101"


def test_from_raw_normalises():
    e = LiveEvent.from_raw({"app": "slack", "type": "click", "target": " Open thread M-2 ", "t_ms": 12.6,
                            "x": 3.4, "y": "no", "value": 5, "msg_id": "bogus"})
    assert (e.t_ms, e.x, e.y, e.value, e.msg_id, e.target) == (13, 3, None, None, None, "Open thread M-2")


def test_json_roundtrip_and_store(tmp_path, caplog):
    rec, out = run(script())
    r = out[0]
    assert Recipe.from_json(r.to_json()) == r
    assert Recipe.from_json(r.to_dict()) == r
    store = RecipeStore([tmp_path])
    paths = store.save(r, rec.last_rollout, tmp_path)
    assert len(paths) == 2
    (tmp_path / "broken.json").write_text("{nope")
    (tmp_path / "other.json").write_text(json.dumps({"hello": 1}))
    with caplog.at_level(logging.WARNING):
        got = RecipeStore([tmp_path, tmp_path / "missing"]).all()
    assert got == [r] and "broken.json" in caplog.text and "other.json" in caplog.text
    assert RecipeStore([tmp_path]).save(r, None, tmp_path / "sub")[0].name.endswith(".recipe.json")


def _without(events, target, typ=None):
    return [e for e in events if not (e["target"] == target and (typ is None or e["type"] == typ))]


def test_receipt_without_create_click_is_ignored():
    # no "Create" click: the "Created SHOP-101" observe must not advance the run
    rec, out = run(_without(script(), "Create", "click"))
    assert out == [] and rec.stage == "filling"
    # a receipt right after opening Create issue (stage filling) or while merely reading is ignored too
    rec, out = run([ev("slack", "click", "Open thread M-2", 0), ev("jira", "observe", "Created SHOP-101", 10, URL),
                    ev("slack", "type", "Reply", 20, f"Filed SHOP-101: {URL}"), ev("slack", "click", "Send reply", 30)])
    assert out == [] and rec.stage == "reading"


def test_receipt_after_cancel_is_ignored():
    events = script()
    i = next(n for n, e in enumerate(events) if e["target"] == "Create")
    events.insert(i + 1, ev("jira", "click", "Cancel", 20100, x=5, y=5))
    rec, out = run(events)
    assert out == [] and rec.stage == "reading"


def test_reply_in_other_thread_does_not_complete():
    # runtime tags the Send reply with another thread
    events = script()
    events[-2] = ev("slack", "type", "Reply", 24000, f"Filed SHOP-101: {URL}", msg_id="M-9")
    events[-1] = ev("slack", "click", "Send reply", 26000, x=1, y=1, msg_id="M-9")
    rec, out = run(events)
    assert out == [] and rec.stage == "created"
    # reply typed in the right thread but sent from another one
    events = script()
    events[-1] = ev("slack", "click", "Send reply", 26000, x=1, y=1, msg_id="M-9")
    rec, out = run(events)
    assert out == []
    # opening another thread after Create keeps the run, but a reply there cannot complete it
    events = script()
    events[-2:-2] = [ev("slack", "click", "Open thread M-9", 22000, x=5, y=5, msg_id="M-9")]
    rec, out = run(events)
    assert out == [] and rec.stage == "created"


def test_reply_with_partial_key_does_not_complete():
    for text in ("Filed SHOP-1010", "Filed SHOP-101x", "see XSHOP-101", "Filed SHOP-10",
                 "https://northwind.jira.test/browse/SHOP-1010"):
        events = script()
        events[-2] = ev("slack", "type", "Reply", 24000, text)
        rec, out = run(events)
        assert out == [] and rec.stage == "created", text


def test_reply_with_exact_key_or_url_completes():
    for text in ("SHOP-101", "Filed (SHOP-101).", URL, f"{URL}."):
        events = script()
        events[-2] = ev("slack", "type", "Reply", 24000, text)
        _, out = run(events)
        assert len(out) == 1, text


def test_live_sequence_with_reopen_still_completes():
    events = script()
    events[-2:-2] = [ev("slack", "click", "Open thread M-2", 22000, x=5, y=5, msg_id="M-2")]
    events[-2:] = [ev("slack", "type", "Reply", 24000, f"Filed SHOP-101: {URL}", msg_id="M-2"),
                   ev("slack", "click", "Send reply", 26000, x=1000, y=660, msg_id="M-2")]
    _, out = run(events)
    assert len(out) == 1 and out[0].ticket == "SHOP-101"


def test_other_thread_after_create_keeps_run():
    events = script()
    other = ev("slack", "click", "Open thread M-7", 22000, x=5, y=5, msg_id="M-7")
    # misclick, then reply in the wrong thread: not completed, run kept
    rec, out = run(events[:-2] + [other] + events[-2:])
    assert out == [] and rec.stage == "created" and rec.restarts == 0
    # ...then back to the original thread and reply there: completes with the original source
    back = ev("slack", "click", "Open thread M-2", 23000, x=5, y=5, msg_id="M-2")
    rec, out = run(events[:-2] + [other, back] + events[-2:])
    assert len(out) == 1 and out[0].ticket == "SHOP-101" and out[0].source["msg_id"] == "M-2"
    assert rec.restarts == 0


def test_probe_cases_return_none():
    form = [ev("slack", "click", "Open thread M-2", 0), ev("jira", "click", "Create issue", 100),
            ev("jira", "type", "Summary", 200, "Bug"), ev("jira", "select", "Priority", 300, "P2")]
    tail = lambda key, text, **kw: [ev("jira", "observe", f"Created {key}", 500),
                                    ev("slack", "type", "Reply", 600, text, **kw),
                                    ev("slack", "click", "Send reply", 700, **kw)]
    _, out = run(form[:1] + tail("SHOP-9", "Filed SHOP-9"))  # receipt without Create
    assert out == []
    _, out = run(form + [ev("jira", "click", "Create", 400)] + tail("SHOP-10", "Filed SHOP-101"))
    assert out == []
    _, out = run(form + [ev("jira", "click", "Create", 400)] + tail("SHOP-11", "Filed SHOP-11", msg_id="M-7"))
    assert out == []


def test_reply_typed_before_receipt_counts_at_send():
    events = script()
    reply = next(e for e in events if e["target"] == "Reply" and e["type"] == "type")
    events.remove(reply)
    i = next(n for n, e in enumerate(events) if e["target"] == "Create")
    events.insert(i, reply)  # typed while the form is still open, before the receipt
    _, out = run(events)
    assert len(out) == 1 and out[0].ticket == "SHOP-101" and out[0].reply == f"Filed SHOP-101: {URL}"
    assert [s["target"] for s in out[0].steps][-2:] == ["Reply", "Send reply"]
    # a pre-receipt reply without the key does not complete
    events2 = [dict(e, value="hello") if e is reply else e for e in events]
    _, out = run(events2)
    assert out == []


def test_recipe_file_wins_over_rollout(tmp_path):
    rec, out = run(script())
    store = RecipeStore([tmp_path])
    r = out[0]
    store.save(r, rec.last_rollout, tmp_path)
    edited = Recipe.from_json(r.to_json())
    edited.reply = "EDITED"
    (tmp_path / f"{r.recipe_id}.recipe.json").write_text(edited.to_json(), encoding="utf-8")
    (got,) = store.all()
    assert got.reply == "EDITED"


def test_provenance_validated():
    for bad in ("test", "synthtic", "consented-human", ""):
        with pytest.raises(ValueError):
            Recorder(provenance=bad)
        with pytest.raises(ValueError):
            Recipe(recipe_id="x", provenance=bad)
        with pytest.raises(ValueError):
            Recipe.from_dict({"recipe_id": "x", "provenance": bad})
    assert Recorder(provenance="synthetic") and Recorder(provenance="live")


# -- round 3 --------------------------------------------------------------------------------------------
def _m7_run(t0):
    return [ev("slack", "click", "Open thread M-7", t0, x=1, y=1, msg_id="M-7"),
            ev("jira", "click", "Create issue", t0 + 100, x=5, y=5),
            ev("jira", "type", "Summary", t0 + 200, "Second bug"),
            ev("jira", "click", "Create", t0 + 300, x=5, y=5),
            ev("jira", "observe", "Created SHOP-102", t0 + 400, "https://northwind.jira.test/browse/SHOP-102"),
            ev("slack", "type", "Reply", t0 + 500, "Filed SHOP-102", msg_id="M-7"),
            ev("slack", "click", "Send reply", t0 + 600, x=1, y=1, msg_id="M-7")]


def _m2_unreplied(reply):
    events = script()[:-2]
    if reply:
        events += [ev("slack", "type", "Reply", 24000, reply), ev("slack", "click", "Send reply", 26000)]
    return events


def test_n1_no_key_reply_then_new_run_yields_only_m7():
    rec, out = run(_m2_unreplied("Filed it") + _m7_run(40_000))
    assert [r.ticket for r in out] == ["SHOP-102"] and out[0].source["msg_id"] == "M-7"
    assert rec.restarts == 1 and rec.stage == "idle"


def test_n1_forgotten_reply_then_new_run():
    rec, out = run(_m2_unreplied(None) + _m7_run(40_000))
    assert [r.ticket for r in out] == ["SHOP-102"] and rec.restarts == 1


def test_n1_wrong_thread_reply_then_new_run():
    events = _m2_unreplied(None) + [ev("slack", "click", "Open thread M-9", 22000, msg_id="M-9"),
                                    ev("slack", "type", "Reply", 23000, "Filed SHOP-101", msg_id="M-9"),
                                    ev("slack", "click", "Send reply", 24000, msg_id="M-9")]
    rec, out = run(events + _m7_run(40_000))
    assert [r.ticket for r in out] == ["SHOP-102"] and rec.restarts == 1


def test_n1_back_to_original_thread_does_not_restart():
    events = script()[:-2] + [ev("slack", "click", "Open thread M-7", 22000, msg_id="M-7"),
                              ev("slack", "click", "Open thread M-2", 23000, msg_id="M-2"),
                              ev("jira", "click", "Create issue", 23500)]
    rec, _ = run(events)
    assert rec.restarts == 0 and rec.stage == "created"


def test_n1_created_run_times_out():
    from marble_cognition.lychee.recorder import CREATED_TIMEOUT_MS
    late = 26_000 + CREATED_TIMEOUT_MS + 1
    rec, out = run(_m2_unreplied(None) + [dict(e, t_ms=e["t_ms"] + late) for e in script()])
    assert len(out) == 1 and rec.restarts == 1 and out[0].ticket == "SHOP-101"
    rec, _ = run(_m2_unreplied(None) + [ev("slack", "type", "Reply", 20300 + CREATED_TIMEOUT_MS - 1, "x")])
    assert rec.restarts == 0 and rec.stage == "created"


def test_n2_rollout_provenance_is_strict():
    ro = json.loads(next(SEEDS.glob("*.json")).read_text())
    assert Recipe.from_rollout(ro).provenance == "synthetic"
    assert Recipe.from_rollout({**ro, "provenance": "consented-human"}).provenance == "live"
    assert Recipe.from_rollout({**ro, "provenance": "live"}).provenance == "live"
    for bad in ("synthtic", "", None, "Live", "human"):
        with pytest.raises(ValueError):
            Recipe.from_rollout({**ro, "provenance": bad})
    with pytest.raises(ValueError):
        Recipe.from_rollout({k: v for k, v in ro.items() if k != "provenance"})


def test_n2_store_skips_bad_provenance(tmp_path, caplog):
    ro = json.loads(next(SEEDS.glob("*.json")).read_text())
    (tmp_path / "bad.json").write_text(json.dumps({**ro, "rollout_id": "bad", "provenance": "synthtic"}))
    (tmp_path / "good.json").write_text(json.dumps(ro))
    with caplog.at_level(logging.WARNING):
        got = RecipeStore([tmp_path]).all()
    assert [r.recipe_id for r in got] == [ro["rollout_id"]] and "bad.json" in caplog.text


def test_n3_key_matches_case_insensitively_as_whole_token():
    for text in ("filed shop-101", "Shop-101", "Filed (sHoP-101)."):
        events = script()
        events[-2] = ev("slack", "type", "Reply", 24000, text)
        assert len(run(events)[1]) == 1, text
    for text in ("shop-1010", "xshop-101", "shop-101x", "shop-101-dup"):
        events = script()
        events[-2] = ev("slack", "type", "Reply", 24000, text)
        assert run(events)[1] == [], text
    from marble_cognition.lychee.recorder import _has_ref  # the URL stays case-sensitive
    assert _has_ref(f"see {URL}", URL) and not _has_ref(f"see {URL.lower()}", URL)


def test_n4_late_receipt_after_field_edit_keeps_create():
    events = script()
    i = next(n for n, e in enumerate(events) if e["target"] == "Create")
    events.insert(i + 1, ev("jira", "type", "Summary", 20200, "Checkout button does nothing on Safari!"))
    _, out = run(events)
    assert len(out) == 1 and out[0].ticket == "SHOP-101"
    assert [s["target"] for s in out[0].steps].count("Create") == 1
    events = script()  # an edit well after the click still means the Create was rejected
    events.insert(i + 1, ev("jira", "type", "Summary", 21000, "again"))
    rec, out = run(events)
    assert out == [] and rec.stage == "filling"


def test_n5_thread_ids_compared_canonically():
    events = script()
    events.insert(3, ev("slack", "click", "Open thread m-2", 500, msg_id="m-2"))  # while reading
    events.insert(6, ev("slack", "click", "Open thread m-2", 6000, msg_id="m-2"))  # while filling
    rec, out = run(events)
    assert len(out) == 1 and rec.restarts == 0 and out[0].duration_ms == 26000
    events = script()
    events[-2] = ev("slack", "type", "Reply", 24000, "Filed SHOP-101", msg_id="m-2")
    events[-1] = ev("slack", "click", "Send reply", 26000, msg_id="m-2")
    assert len(run(events)[1]) == 1
    events = script()  # lower-case reopen after create is the same thread
    events[-2:-2] = [ev("slack", "click", "Open thread m-2", 22000, msg_id="m-2")]
    assert len(run(events)[1]) == 1


# -- round 4: retake after an unreplied create -----------------------------------------------------------
def _retake(t0, reopen):
    s = [ev("slack", "click", "Open thread M-2", t0, x=1, y=1, msg_id="M-2")] if reopen else []
    return s + [ev("jira", "click", "Create issue", t0 + 100, x=5, y=5),
                ev("jira", "type", "Summary", t0 + 200, "Checkout button does nothing (retake)"),
                ev("jira", "click", "Create", t0 + 300, x=5, y=5),
                ev("jira", "observe", "Created SHOP-102", t0 + 400, "https://northwind.jira.test/browse/SHOP-102"),
                ev("slack", "type", "Reply", t0 + 500, "Filed SHOP-102", msg_id="M-2"),
                ev("slack", "click", "Send reply", t0 + 600, x=1, y=1, msg_id="M-2")]


def test_r4_retake_on_same_thread_with_reopen():
    rec, out = run(_m2_unreplied(None) + _retake(40_000, reopen=True))
    assert [r.ticket for r in out] == ["SHOP-102"] and rec.restarts == 1 and rec.stage == "idle"
    assert out[0].source["msg_id"] == "M-2" and out[0].source["author"] == "Ana"
    targets = [s["target"] for s in out[0].steps]
    assert targets.count("Create issue") == 1 and targets.count("Create") == 1
    assert out[0].steps[0]["target"] == "Open thread M-2"


def test_r4_retake_on_same_thread_without_reopen():
    rec, out = run(_m2_unreplied(None) + _retake(40_000, reopen=False))
    assert [r.ticket for r in out] == ["SHOP-102"] and rec.restarts == 1 and rec.stage == "idle"
    assert out[0].source["msg_id"] == "M-2"
    assert [s["target"] for s in out[0].steps].count("Create") == 1


def test_r4_retake_mid_run_stage_and_restart_count():
    rec, out = run(_m2_unreplied(None) + _retake(40_000, reopen=True)[:2])
    assert out == [] and rec.restarts == 0 and rec.stage == "created"  # Create issue alone: no restart yet
    rec, out = run(_m2_unreplied(None) + _retake(40_000, reopen=True)[:5])  # the new receipt restarts
    assert out == [] and rec.restarts == 1 and rec.stage == "created"


def test_r4_second_receipt_without_create_click_abandons():
    rec, out = run(_m2_unreplied(None)
                   + [ev("jira", "observe", "Created SHOP-102", 30_000)])
    assert out == [] and rec.restarts == 1 and rec.stage == "idle"
    rec, _ = run(_m2_unreplied(None) + [ev("jira", "observe", "Created SHOP-101", 30_000)])
    assert rec.restarts == 0 and rec.stage == "created"  # the same toast again is ignored


def test_r4_reply_sent_without_key_then_retake_completes():
    rec, _ = run(_m2_unreplied("Filed it") + [ev("jira", "click", "Create issue", 40_000)])
    assert rec.restarts == 0 and rec.stage == "created"  # a lone Create issue click does not restart
    rec, out = run(_m2_unreplied("Filed it") + _retake(40_000, reopen=True))
    assert [r.ticket for r in out] == ["SHOP-102"] and rec.restarts == 1 and rec.stage == "idle"
    assert out[0].source["author"] == "Ana"
    assert [s["target"] for s in out[0].steps].count("Create issue") == 1


def test_r5_detour_then_retake_completes():
    det = [ev("slack", "click", "Open thread M-7", 22000, msg_id="M-7"),
           ev("slack", "click", "Open thread M-2", 23000, msg_id="M-2")]
    rec, out = run(_m2_unreplied(None) + det + _retake(40_000, reopen=False))
    assert [r.ticket for r in out] == ["SHOP-102"] and rec.restarts == 1 and rec.stage == "idle"
    assert out[0].source["msg_id"] == "M-2"
    assert out[0].fields["summary"] == "Checkout button does nothing (retake)"


def test_r5_stray_create_issue_before_reply_keeps_demo():
    s = script()
    s.insert(-2, ev("jira", "click", "Create issue", 21000))
    s.insert(-2, ev("jira", "type", "Summary", 21100, "stray edit"))
    rec, out = run(s)
    assert [r.ticket for r in out] == ["SHOP-101"] and rec.restarts == 0
    assert out[0].fields["summary"] == "Checkout button does nothing on Safari"


def test_r4_rejected_create_without_edit_accepts_second_click():
    events = script()
    i = next(n for n, e in enumerate(events) if e["target"] == "Create")
    events[i + 1:i + 1] = [ev("jira", "click", "Create", 21_000, x=700, y=100)]  # no toast came, clicked again
    events = [e for e in events if e["target"] != "Created SHOP-101"]
    events.insert(i + 2, ev("jira", "observe", "Created SHOP-101", 21_300, URL))
    _, out = run(events)
    assert len(out) == 1 and out[0].ticket == "SHOP-101"
    assert [s["target"] for s in out[0].steps].count("Create") == 1


def test_r4_quick_double_create_click_is_one_create():
    events = script()
    i = next(n for n, e in enumerate(events) if e["target"] == "Create")
    events.insert(i + 1, ev("jira", "click", "Create", 20_100, x=700, y=100))  # within LATE_EDIT_MS: ignored
    _, out = run(events)
    assert len(out) == 1 and [s["target"] for s in out[0].steps].count("Create") == 1


def test_r4_reply_event_from_other_thread_does_not_move_run():
    events = script()
    # reply typed (before the receipt) tagged with another thread while filling: thread stays put
    events.insert(5, ev("slack", "type", "Reply", 3000, "draft", msg_id="M-9"))
    rec, out = run(events)
    assert len(out) == 1 and out[0].ticket == "SHOP-101" and out[0].source["msg_id"] == "M-2"
    # after create, a reply tagged M-9 neither completes the run nor turns a later Create issue into a restart
    events = script()[:-2] + [ev("slack", "type", "Reply", 24000, "Filed SHOP-101", msg_id="M-9"),
                              ev("slack", "click", "Send reply", 25000, msg_id="M-9")]
    rec, out = run(events)
    assert out == [] and rec.stage == "created" and rec._seg.thread == "M-2"
