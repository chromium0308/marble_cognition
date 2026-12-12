"""Chrome controls for proving an Undo path before an automatic replay."""
from __future__ import annotations

import pytest

from marble_cognition.personal.act import ActError, can_replay_with_undo, perform
from marble_cognition.personal.brain import Marble, USER
from marble_cognition.personal.contracts import Episode
from marble_cognition.trust import DO, OFFER, TrustLedger
from test_personal_act import BASE, browser, go, loop, step
from test_personal_app import Clock, FakeLearner, FakeStore, FakeWindow, routine


@pytest.mark.parametrize("unsupported", ["custom-toggle", "plain-enter"])
def test_do_falls_back_to_offer_before_any_step_mutates(go, tmp_path, unsupported):
    async def body(page):
        await page.locator("body").evaluate(
            """el => el.insertAdjacentHTML('beforeend', `
              <button id="save" aria-pressed="false" onclick="this.setAttribute('aria-pressed','true')">Save for later</button>
              <div id="message" contenteditable="true" role="textbox"
                   onkeydown="if(event.key==='Enter'){this.dataset.sent='yes';event.preventDefault();}">Draft</div>
            `)"""
        )
        action = (step("click", selector="#save") if unsupported == "custom-toggle"
                  else step("key", selector="#message", value="Enter"))
        change = step("input", selector="#t", value="new title")
        learned = routine().model_copy(update={"origin": BASE, "steps": [change, action]})
        live = Episode(id="live", tab_id="t", origin=BASE, started=1, ended=2, events=[])
        store, window, ledger = FakeStore(), FakeWindow(), TrustLedger(tmp_path / "trust.json")
        store.live["t"] = live
        marble = Marble(store, FakeLearner([learned]), window, ledger, tmp_path, clock=Clock())
        await marble.relearn()
        for i in range(6):
            ledger.record(USER, learned.rule_id, "accept", f"old-{i}")
        assert ledger.standing(USER, learned.rule_id).rung == DO

        marble._page, marble._tab, marble._fresh = page, "t", True
        await marble.tick()
        assert window.state["kind"] == "offer"
        assert ledger.standing(USER, learned.rule_id).rung == OFFER
        assert await page.input_value("#t") == "old title"
        assert await page.get_attribute("#save", "aria-pressed") == "false"
        assert await page.get_attribute("#message", "data-sent") is None

        window.on_action({"kind": "accept"})
        await marble.tick()
        assert await page.input_value("#t") == "new title"
        assert window.state["can_undo"] is False
        if unsupported == "custom-toggle":
            assert await page.get_attribute("#save", "aria-pressed") == "true"
        else:
            assert await page.get_attribute("#message", "data-sent") == "yes"
    go(body)


def test_control_replayed_with_undo_and_changed_target_refused(go):
    async def body(page):
        checkbox = step("click", selector="#c")
        assert await can_replay_with_undo(page, [checkbox])
        undo = await perform(page, checkbox, automatic=True)
        assert await page.is_checked("#c")
        await undo()
        assert not await page.is_checked("#c")

        await page.locator("#c").evaluate(
            """el => { el.outerHTML = '<button id="c" onclick="this.dataset.clicked=1">Save</button>'; }"""
        )
        with pytest.raises(ActError, match="can be undone"):
            await perform(page, checkbox, automatic=True)
        assert await page.get_attribute("#c", "data-clicked") is None
    go(body)


def test_automatic_link_uses_known_navigation_and_can_be_undone(go):
    async def body(page):
        link = step("click", "link", "Next page", href=f"{BASE}/other")
        await page.get_by_role("link", name="Next page").evaluate(
            """el => el.addEventListener('click', event => {
                 event.preventDefault(); sessionStorage.setItem('unexpected-write', 'yes');
               })"""
        )
        assert await can_replay_with_undo(page, [link])
        undo = await perform(page, link, automatic=True)
        assert page.url == f"{BASE}/other"
        assert await page.evaluate("sessionStorage.getItem('unexpected-write')") is None
        await undo()
        assert page.url == f"{BASE}/form"
    go(body)
