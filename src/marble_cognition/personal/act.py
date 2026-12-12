"""Do one learned step on a real page, verify it, and hand back an Undo where there is a true one.

Rules: find exactly one element (role + name first, then the stored selector) or stop; never fill a secret field;
check the result on screen or stop. A click has no undo, except a checkbox (click it back) and a link (go back).
"""
from __future__ import annotations

import asyncio
import time
from typing import Any, Awaitable, Callable
from urllib.parse import urlsplit, urlunsplit

from playwright.async_api import Error as PlaywrightError

from .contracts import Step, Target

Undo = Callable[[], Awaitable[None]]
MARK = "data-marble-acting"  # set on the target while Marble acts, so its own input is not read as the person's
_SETTLE_MS = 1500

_SECRET_JS = """el => el.type === 'password'
    || /(^|\\s)(cc-|one-time-code|current-password|new-password)/.test(el.getAttribute('autocomplete') || '')"""
_WATCH_JS = """() => {
  window.__marbleChanged = false;
  if (window.__marbleObserver) window.__marbleObserver.disconnect();
  window.__marbleObserver = new MutationObserver(all => {
    if (all.some(m => m.attributeName !== 'data-marble-acting')) window.__marbleChanged = true;
  });
  window.__marbleObserver.observe(document.documentElement,
    { subtree: true, childList: true, attributes: true, characterData: true });
}"""


class ActError(Exception):
    """Marble stopped: it couldn't find the element, or the result on screen wasn't the expected one."""


def plain_url(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/"), "", ""))


def describe(step: Step) -> str:
    if step.kind == "navigate":
        return f"open {step.url}"
    t = step.target
    thing = f"“{t.name}” {t.role}".strip() if t and (t.name or t.role) else (t.selector if t else "the page")
    verb = {"click": "click", "input": "fill", "select": "choose in", "submit": "submit", "key": "press on"}
    return f"{verb[step.kind]} {thing}"


async def locate(page: Any, target: Target | None, timeout_ms: int = 3000) -> Any:
    if target is None:
        raise ActError("I couldn't find what to act on: the step has no target")
    candidates = []
    if target.role and target.name:
        # Names are stored trimmed to 80 characters, so a long one can only match as a prefix.
        candidates.append(page.get_by_role(target.role, name=target.name, exact=len(target.name) < 80))
    if target.selector:
        candidates.append(page.locator(target.selector))
    deadline = time.monotonic() + timeout_ms / 1000
    while True:
        for loc in candidates:
            try:
                if await loc.count() == 1:
                    return loc
            except PlaywrightError:  # a selector the page can't parse
                continue
        if time.monotonic() >= deadline:
            raise ActError(f"I couldn't find exactly one {target.role or 'element'} “{target.name or target.selector}”")
        await asyncio.sleep(0.1)


async def perform(page: Any, step: Step, *, guard: Callable[[], None] | None = None,
                  timeout_ms: int = 3000) -> Undo | None:
    """Do `step`. -> an Undo, or None when there is no way back. `guard` runs right before anything is changed and
    raises to stop (the person started typing, or Marble was paused)."""
    guard = guard or (lambda: None)
    try:
        if step.kind == "navigate":
            guard()
            return await _navigate(page, step)
        loc = await locate(page, step.target, timeout_ms)
        await loc.evaluate(f"el => el.setAttribute('{MARK}', '')", timeout=timeout_ms)
        try:
            guard()
            if step.kind == "input":
                return await _fill(loc, step, timeout_ms)
            if step.kind == "select":
                return await _select(loc, step, timeout_ms)
            return await _press(page, loc, step, timeout_ms)
        finally:
            try:
                if await loc.count() == 1:
                    await loc.evaluate(f"el => el.removeAttribute('{MARK}')", timeout=500)
            except PlaywrightError:  # the page moved on
                pass
    except PlaywrightError as e:
        raise ActError(f"I couldn't {describe(step)}: {str(e).splitlines()[0]}") from e


def _value_of(step: Step) -> str:
    if step.value is None or "{{" in step.value:
        raise ActError(f"I have no value to {describe(step)}")
    return step.value


async def _navigate(page: Any, step: Step) -> Undo:
    if not step.url:
        raise ActError("I have no address to open")
    before = page.url
    await page.goto(step.url)
    await page.wait_for_load_state("load")
    await asyncio.sleep(0.2)  # a redirect written in script runs just after load
    if plain_url(page.url) != plain_url(step.url):
        raise ActError(f"I asked for {plain_url(step.url)} and landed on {plain_url(page.url)}")
    return _back_to(page, before)


def _back_to(page: Any, url: str) -> Undo:
    async def undo() -> None:
        await page.go_back()
        if plain_url(page.url) != plain_url(url):
            await page.goto(url)

    return undo


async def _refuse_secret(loc: Any, timeout_ms: int) -> None:
    if await loc.evaluate(_SECRET_JS, timeout=timeout_ms):
        raise ActError("I never fill a password, code or card field")


async def _fill(loc: Any, step: Step, timeout_ms: int) -> Undo:
    value = _value_of(step)
    await _refuse_secret(loc, timeout_ms)
    kind = await loc.evaluate("el => el.type || ''", timeout=timeout_ms)
    if kind in ("checkbox", "radio"):
        return await _check(loc, value.casefold() in ("true", "on", "yes", "1"), timeout_ms)
    editable = await loc.evaluate("el => el.isContentEditable", timeout=timeout_ms)

    async def read() -> str:
        return (await loc.inner_text() if editable else await loc.input_value(timeout=timeout_ms)).rstrip("\n")

    old = await read()
    await loc.fill(value, timeout=timeout_ms)
    if await read() != value.rstrip("\n"):
        raise ActError(f"I tried to {describe(step)}, but the field doesn't show what I wrote")

    async def undo() -> None:
        await loc.fill(old, timeout=timeout_ms)

    return undo


async def _check(loc: Any, on: bool, timeout_ms: int) -> Undo:
    old = await loc.is_checked(timeout=timeout_ms)
    await loc.set_checked(on, timeout=timeout_ms)
    if await loc.is_checked(timeout=timeout_ms) != on:
        raise ActError("I tried to tick a box, but it didn't change")

    async def undo() -> None:
        await loc.set_checked(old, timeout=timeout_ms)

    return undo


async def _select(loc: Any, step: Step, timeout_ms: int) -> Undo:
    value = _value_of(step)
    if await loc.evaluate("el => el.tagName", timeout=timeout_ms) != "SELECT":
        raise ActError(f"I couldn't {describe(step)}: it isn't a list I can set safely")
    old = await loc.evaluate("el => [...el.selectedOptions].map(o => o.value)", timeout=timeout_ms)
    await loc.select_option(value, timeout=timeout_ms)
    now = await loc.evaluate("el => [...el.selectedOptions].flatMap(o => [o.value, o.label])", timeout=timeout_ms)
    if value not in now:
        raise ActError(f"I tried to {describe(step)}, but the choice didn't stick")

    async def undo() -> None:
        await loc.select_option(old, timeout=timeout_ms)

    return undo


async def _press(page: Any, loc: Any, step: Step, timeout_ms: int) -> Undo | None:
    """click, submit and key: act, then see that the page reacted."""
    kind = await loc.evaluate("el => el.type || ''", timeout=timeout_ms)
    if step.kind == "click" and kind == "checkbox":
        return await _check(loc, not await loc.is_checked(timeout=timeout_ms), timeout_ms)
    is_link = step.kind == "click" and await loc.evaluate("el => !!el.closest('a[href]')", timeout=timeout_ms)
    before, pages = page.url, len(page.context.pages)
    await page.evaluate(_WATCH_JS)
    key = None
    if step.kind == "key":
        key = (step.value or "").replace("Ctrl+", "Control+")
        if not key:
            raise ActError("I don't know which key to press")
        await loc.press(key, timeout=timeout_ms)
    elif step.kind == "submit" and await loc.evaluate("el => el.tagName", timeout=timeout_ms) == "FORM":
        await loc.evaluate("el => el.requestSubmit()", timeout=timeout_ms)
    else:
        await loc.click(timeout=timeout_ms)
    if key not in (None, "Enter"):
        return None  # a shortcut such as Ctrl+S need not show anything
    href = step.target.href if step.target else ""
    if not await _reacted(page, loc, before, pages, href if is_link else ""):
        raise ActError(f"I tried to {describe(step)}, but nothing changed")
    return _back_to(page, before) if is_link and plain_url(page.url) != plain_url(before) else None


async def _reacted(page: Any, loc: Any, before: str, pages: int, href: str) -> bool:
    deadline = time.monotonic() + _SETTLE_MS / 1000
    while time.monotonic() < deadline:
        if href:
            if plain_url(page.url) == plain_url(href) or len(page.context.pages) > pages:
                return True
        elif plain_url(page.url) != plain_url(before) or len(page.context.pages) > pages:
            return True
        else:
            try:
                if await page.evaluate("window.__marbleChanged !== false"):  # undefined: a new document
                    return True
                # Clicking into a field changes nothing but the focus.
                if await page.evaluate("() => !!document.activeElement?.matches('input,textarea,select')"):
                    return True
            except PlaywrightError:  # navigating
                return True
        await asyncio.sleep(0.05)
    return False
