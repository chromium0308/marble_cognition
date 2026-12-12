"""Lychee L1: the offline fake Slack and Jira desks (headless Chrome, offline). Skips if Chrome can't launch."""
from __future__ import annotations

import json
import re

import pytest
from playwright.sync_api import sync_playwright

from marble_cognition.lychee.desks import DESKS_DIR, jira_url, slack_url


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        try:
            b = pw.chromium.launch(channel="chrome", headless=True)
        except Exception as e:  # pragma: no cover
            pytest.skip(f"Chrome can't launch: {e}")
        yield b
        b.close()


@pytest.fixture()
def slack(browser):
    ctx = browser.new_context(offline=True)
    page = ctx.new_page()
    page.goto(slack_url())
    yield page
    ctx.close()


@pytest.fixture()
def jira(browser):
    ctx = browser.new_context(offline=True)
    page = ctx.new_page()
    page.goto(jira_url())
    yield page
    ctx.close()


def test_messages_json_matches_inline_copy():
    data = json.loads((DESKS_DIR / "messages.json").read_text(encoding="utf-8"))
    html = (DESKS_DIR / "slack.html").read_text(encoding="utf-8")
    inline = re.search(r"/\*MESSAGES\*/(.*?)/\*END\*/", html, re.S).group(1)
    assert json.loads(inline) == data
    assert len(data["seed"]) == 3 and len(data["queue"]) == 3


def test_urls_are_file_urls():
    assert slack_url().startswith("file://") and slack_url().endswith("slack.html")
    assert jira_url().startswith("file://") and jira_url().endswith("jira.html")


def test_slack_seed_and_structure(slack):
    msgs = slack.evaluate("window.__slack.messages()")
    assert [m["id"] for m in msgs] == ["M-1", "M-2", "M-3"]
    art = slack.locator('article.msg[data-msg-id="M-2"]')
    assert art.get_attribute("data-permalink") == "https://northwind.slack.test/archives/bugs/p2"
    assert "Safari" in art.locator(".msg-text").inner_text()
    assert art.locator(".msg-author").inner_text() and art.locator(".msg-time").inner_text()


def test_slack_open_thread_copy_link_reply_delete(slack):
    assert slack.evaluate("window.__slack.openThreadId()") is None
    slack.get_by_role("button", name="Open thread M-2").click()
    assert slack.evaluate("window.__slack.openThreadId()") == "M-2"
    assert slack.locator("#thread").is_visible()

    slack.get_by_role("button", name="Copy link M-2").click()
    assert slack.evaluate("window.__slack.clipboard") == "https://northwind.slack.test/archives/bugs/p2"
    assert slack.get_by_text("Link copied").is_visible()

    slack.get_by_label("Reply", exact=True).fill("Filed SHOP-101: https://northwind.jira.test/browse/SHOP-101")
    slack.get_by_role("button", name="Send reply").click()
    assert slack.locator("#thread .reply").count() == 1
    assert "SHOP-101" in slack.locator("#thread .reply").inner_text()
    replies = slack.evaluate("window.__slack.replies('M-2')")
    assert [r["id"] for r in replies] == ["R-1"]

    slack.get_by_role("button", name="Delete reply R-1").click()
    assert slack.locator("#thread .reply").count() == 0
    assert slack.evaluate("window.__slack.replies('M-2')") == []


def test_slack_deliver_next_order_and_post(slack):
    slack.get_by_role("button", name="Deliver next message").click()
    ids = [m["id"] for m in slack.evaluate("window.__slack.messages()")]
    assert ids[-1] == "M-4"
    assert "Firefox" in slack.locator('article[data-msg-id="M-4"] .msg-text').inner_text()
    assert slack.evaluate("window.__slack.deliverNext()") == "M-5"
    assert slack.locator('article[data-msg-id="M-5"] .msg-text').inner_text() == "lunch at 1?"
    assert slack.evaluate("window.__slack.deliverNext()") == "M-6"
    assert "Search" in slack.locator('article[data-msg-id="M-6"] .msg-text').inner_text()
    assert slack.evaluate("window.__slack.deliverNext()") is None
    assert slack.get_by_role("button", name="Deliver next message").is_disabled()

    mid = slack.evaluate("window.__slack.post({author: 'Ada Test', text: 'hello'})")
    assert slack.locator(f'article[data-msg-id="{mid}"] .msg-author').inner_text() == "Ada Test"
    assert slack.locator(f'article[data-msg-id="{mid}"]').get_by_role("button", name=f"Open thread {mid}").count() == 1


def test_jira_seed(jira):
    keys = jira.locator("#issues tr[data-key]").evaluate_all("rows => rows.map(r => r.dataset.key)")
    assert sorted(keys) == ["SHOP-100", "SHOP-98", "SHOP-99"]
    assert jira.get_by_role("button", name="Delete SHOP-98").count() == 1
    assert jira.locator("#create-form").is_hidden()
    assert jira.evaluate("window.__jira.lastCreated()") is None


def test_jira_create_issue(jira):
    jira.get_by_role("button", name="Create issue").click()
    assert jira.locator("#create-form").is_visible()
    jira.get_by_label("Summary").fill("Checkout button does nothing on Safari")
    jira.get_by_label("Steps to reproduce").fill("1) add item 2) click Checkout")
    jira.get_by_label("Component").select_option("Checkout")
    jira.get_by_label("Labels").fill("safari, regression")
    jira.get_by_label("Priority").select_option("P2")
    jira.get_by_label("Slack link").fill("https://northwind.slack.test/archives/bugs/p2")
    jira.get_by_role("button", name="Create", exact=True).click()

    toast = jira.locator("#toast").inner_text()
    assert "Created SHOP-101" in toast and "https://northwind.jira.test/browse/SHOP-101" in toast
    row = jira.locator('#issues tr[data-key="SHOP-101"]')
    assert row.count() == 1 and "Checkout button does nothing" in row.inner_text()
    last = jira.evaluate("window.__jira.lastCreated()")
    assert last["key"] == "SHOP-101" and last["priority"] == "P2" and last["labels"] == ["safari", "regression"]
    assert last["link"] == "https://northwind.slack.test/archives/bugs/p2"
    assert len(jira.evaluate("window.__jira.issues()")) == 4

    # next key increments
    jira.get_by_role("button", name="Create issue").click()
    jira.get_by_label("Summary").fill("Second")
    jira.get_by_role("button", name="Create", exact=True).click()
    assert "Created SHOP-102" in jira.locator("#toast").inner_text()


def test_jira_validation_error(jira):
    jira.get_by_role("button", name="Create issue").click()
    jira.get_by_role("button", name="Create", exact=True).click()
    assert jira.locator("#summary-error").is_visible()
    assert jira.locator("#issues tr").count() == 3
    assert jira.evaluate("window.__jira.lastCreated()") is None
    assert jira.locator("#toast").is_hidden()


def test_jira_cancel_and_delete(jira):
    jira.get_by_role("button", name="Create issue").click()
    jira.get_by_role("button", name="Cancel").click()
    assert jira.locator("#create-form").is_hidden()

    jira.get_by_role("button", name="Create issue").click()
    jira.get_by_label("Summary").fill("Temp issue")
    jira.get_by_role("button", name="Create", exact=True).click()
    jira.get_by_role("button", name="Delete SHOP-101").click()
    assert jira.locator('#issues tr[data-key="SHOP-101"]').count() == 0
    assert jira.evaluate("window.__jira.lastCreated()") is None
    jira.get_by_role("button", name="Delete SHOP-99").click()
    assert jira.locator("#issues tr").count() == 2


def test_slack_reply_draft_is_scoped_per_thread(slack):
    box = slack.get_by_label("Reply", exact=True)
    slack.get_by_role("button", name="Open thread M-2").click()
    box.fill("draft for two")
    slack.get_by_role("button", name="Open thread M-1").click()
    assert box.input_value() == ""
    box.fill("draft for one")
    slack.get_by_role("button", name="Open thread M-2").click()
    assert box.input_value() == "draft for two"
    slack.get_by_role("button", name="Open thread M-1").click()
    assert box.input_value() == "draft for one"

    # sending clears only that thread's draft and posts to the right thread
    slack.get_by_role("button", name="Send reply").click()
    assert [r["text"] for r in slack.evaluate("window.__slack.replies('M-1')")] == ["draft for one"]
    assert slack.evaluate("window.__slack.replies('M-2')") == []
    assert box.input_value() == ""
    slack.get_by_role("button", name="Open thread M-2").click()
    assert box.input_value() == "draft for two"

    # closing keeps the draft for that thread; another thread never sees it
    slack.get_by_role("button", name="Close").click()
    slack.get_by_role("button", name="Open thread M-3").click()
    assert box.input_value() == ""
    slack.get_by_role("button", name="Open thread M-2").click()
    assert box.input_value() == "draft for two"


def test_slack_api_returns_copies(slack):
    slack.get_by_role("button", name="Open thread M-2").click()
    slack.get_by_label("Reply", exact=True).fill("first")
    slack.get_by_role("button", name="Send reply").click()
    replies, msgs = slack.evaluate(
        """() => {
            const r = window.__slack.replies('M-2'); r[0].text = 'tampered'; r.push({id: 'X'});
            const m = window.__slack.messages(); m[1].text = 'tampered'; m[1].replies = 99; m.pop();
            return [window.__slack.replies('M-2'), window.__slack.messages()];
        }"""
    )
    assert [r["text"] for r in replies] == ["first"]
    assert len(msgs) == 3 and msgs[1]["replies"] == 1 and "Safari" in msgs[1]["text"]
    assert "first" in slack.locator("#thread .reply").inner_text()


def test_jira_api_returns_copies(jira):
    jira.get_by_role("button", name="Create issue").click()
    jira.get_by_label("Summary").fill("Copy check")
    jira.get_by_label("Labels").fill("safari, regression")
    jira.get_by_role("button", name="Create", exact=True).click()
    last, issues = jira.evaluate(
        """() => {
            const l = window.__jira.lastCreated(); l.labels.push('evil'); l.labels[0] = 'changed'; l.summary = 'x';
            for (const i of window.__jira.issues()) { i.labels.push('evil'); i.labels.length = 0; }
            return [window.__jira.lastCreated(), window.__jira.issues()];
        }"""
    )
    assert last["labels"] == ["safari", "regression"] and last["summary"] == "Copy check"
    by_key = {i["key"]: i for i in issues}
    assert by_key["SHOP-101"]["labels"] == ["safari", "regression"]
    assert by_key["SHOP-98"]["labels"] == ["ios", "regression"]
    assert jira.locator('#issues tr[data-key="SHOP-101"] .pill').count() == 2


@pytest.mark.parametrize("granted", [True, False], ids=["clipboard-api", "execCommand-fallback"])
def test_slack_copy_link_reaches_the_system_clipboard(browser, granted):
    ctx = browser.new_context(offline=True)
    try:
        page = ctx.new_page()
        page.goto(slack_url())
        permalink = "https://northwind.slack.test/archives/bugs/p2"
        if not granted:  # no Clipboard API at all: the hidden-textarea + execCommand path must do it
            page.evaluate("Object.defineProperty(navigator, 'clipboard', {value: undefined})")
        ctx.grant_permissions(["clipboard-read", "clipboard-write"])
        page.get_by_role("button", name="Open thread M-2").click()
        page.get_by_role("button", name="Copy link M-2").click()
        assert page.evaluate("window.__slack.clipboard") == permalink
        assert page.get_by_text("Link copied").is_visible()
        # paste it into a real field with the keyboard, the way a person would into Jira's Slack link box
        page.evaluate("() => { const t = document.createElement('input'); t.id = 'paste-target'; document.body.append(t); t.focus(); }")
        page.keyboard.press("ControlOrMeta+V")
        assert page.locator("#paste-target").input_value() == permalink
    finally:
        ctx.close()


@pytest.mark.parametrize("sabotage", [
    "document.getElementById('priority').addEventListener('change', e => { e.target.value = ''; })",  # a pick that does not take
    "document.querySelector('#priority option:nth-child(2)').remove()",  # the option is missing (P1 gone)
])
def test_executor_refuses_when_a_select_pick_does_not_take(slack, jira, sabotage):
    from marble_cognition.lychee.executor import Executor
    jira.evaluate(sabotage)
    before = len(jira.evaluate("window.__jira.issues()"))
    res = Executor(slack, jira, timeout_ms=1500).file_issue(
        "M-4", {"summary": "Checkout is broken", "steps": "click it", "component": "Checkout", "priority": "P1", "labels": "x", "link": "https://x/p"})
    assert not res.ok and res.refused and not res.ticket and "Priority" in res.message and "P1" in res.message and "not filing" in res.message
    assert len(jira.evaluate("window.__jira.issues()")) == before  # Create was never clicked
    assert not jira.locator("#create-form").is_visible()  # and no half-filled form is left to block the next try
