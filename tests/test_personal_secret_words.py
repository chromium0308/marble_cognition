"""Secret-looking labels (API token, client secret, private key, PIN, CVV, SSN...) are never stored, learned or filled.

Regression for the PR #88 backtest: a field labelled "API token" was stored in plain text. Matching is by whole words,
so "Tokenizer docs" and "Pinned" stay ordinary fields.
"""
from __future__ import annotations

import asyncio

import pytest

from marble_cognition.personal import routines
from marble_cognition.personal.act import ActError, can_replay_with_undo, perform
from marble_cognition.personal.capture import EpisodeStore, looks_secret
from marble_cognition.personal.contracts import PageEvent, Step, Target
from test_personal_capture import one, server, session  # noqa: F401  (pytest fixtures)

SECRET_LABELS = ["API token", "API key", "apiKey", "access_token", "Access token", "Token", "Client secret",
                 "clientSecret", "Private key", "Bearer", "Auth code", "Authorization code", "Recovery code",
                 "Passphrase", "PIN", "pinCode", "CVV", "CVC", "Security code", "SSN", "Social security number",
                 "x-api-key", "Password", "Card number", "IBAN", "OTP"]
ORDINARY_LABELS = ["Tokenizer docs", "Pinned", "Pinned note", "Shipping address", "Secretary", "Customer",
                   "Keyboard layout", "Spinner", "Postcode", "Bearing"]


@pytest.mark.parametrize("label", SECRET_LABELS)
def test_secret_labels_are_secret_for_capture_and_the_learner(label):
    target = Target(role="textbox", name=label)
    assert looks_secret(target)
    assert routines._looks_secret_target(target)
    assert looks_secret(Target(role="textbox", selector=f"input[name=\"{label}\"]"))


@pytest.mark.parametrize("label", ORDINARY_LABELS)
def test_whole_words_only(label):
    assert not looks_secret(Target(role="textbox", name=label))
    assert not routines._looks_secret_target(Target(role="textbox", name=label))


def test_a_tokens_link_is_not_a_secret_field():
    assert not looks_secret(Target(role="link", name="API tokens"))


def test_the_store_never_writes_a_secret_labelled_value(tmp_path):
    store = EpisodeStore(tmp_path)
    store.append(PageEvent(ts=1, tab_id="t", url="https://a.example/x", origin="https://a.example", kind="input",
                           target=Target(role="textbox", name="API token"), value_class="text", value="sk-fixture-123"))
    ev = store.events()[0]
    assert ev.value_class == "secret" and ev.value is None
    assert "sk-fixture-123" not in (tmp_path / "events.jsonl").read_text(encoding="utf-8")


def test_the_learner_learns_nothing_across_an_api_token_field():
    def episode(i):
        o = "https://a.example"
        evs = [PageEvent(ts=i * 100 + j, tab_id=f"t{i}", url=o + "/s", origin=o, kind="input",
                         target=Target(role="textbox", name=name), value_class="text", value=value)
               for j, (name, value) in enumerate([("Name", "ci"), ("API token", "sk-1"), ("Note", "x")])]
        from marble_cognition.personal.contracts import Episode
        return Episode(id=f"e{i}", tab_id=f"t{i}", origin=o, started=evs[0].ts, ended=evs[-1].ts, events=evs)

    learned = routines.learn([episode(1), episode(2)])
    assert all(s.value != "sk-1" for r in learned for s in r.trigger + r.steps)


def test_act_never_fills_a_secret_labelled_field():
    step = Step(kind="input", target=Target(role="textbox", name="API token", selector="#a1"), value="sk-1")
    with pytest.raises(ActError, match="never fill"):
        asyncio.run(perform(None, step))  # refused before the page is touched
    with pytest.raises(ActError, match="never fill"):
        asyncio.run(perform(None, step, automatic=True))
    assert asyncio.run(can_replay_with_undo(None, [step])) is False


@session
async def test_capture_redacts_new_secret_labels_in_chrome(server, context, cap, store, seen):
    page = await context.new_page()
    await page.goto(server + "/secrets.html")
    values = {"#a1": "sk-fixture-1", "#a2": "cs-fixture-2", "#a3": "ak-fixture-3", "#a4": "pk-fixture-4",
              "#a5": "rc-fixture-5", "#a6": "sc-fixture-6", "#a7": "pp-fixture-7", "#n1": "see wiki", "#n2": "lunch"}
    for sel, val in values.items():
        await page.fill(sel, val)
        await page.locator(sel).blur()
    await one(store, "input", "Pinned note")
    inputs = {e.target.name: e for e in store.events() if e.kind == "input"}
    raw = (store.home / "events.jsonl").read_text(encoding="utf-8")
    for sel, val in values.items():
        if sel.startswith("#a"):
            assert val not in raw, sel
    secret = [e for e in inputs.values() if e.value_class == "secret"]
    assert len(secret) == 7 and all(e.value is None for e in secret)
    assert inputs["Tokenizer docs"].value == "see wiki" and inputs["Pinned note"].value == "lunch"
