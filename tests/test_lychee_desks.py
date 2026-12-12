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
