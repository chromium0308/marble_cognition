"""Do one learned step on a real page, verify it, and hand back an Undo where there is a true one.

Rules: find exactly one element (role + name first, then the stored selector) or stop; never fill a secret field;
check the result on screen or stop. A click has no undo, except a checkbox (click it back) and a link (go back).
"""
from __future__ import annotations

import asyncio
import contextvars
import time
from typing import Any, Awaitable, Callable
from urllib.parse import urlsplit, urlunsplit

from playwright.async_api import Error as PlaywrightError

from .capture import host_port, looks_secret, unsafe_url
from .contracts import Step, Target

Undo = Callable[[], Awaitable[None]]
MARK = "data-marble-acting"  # set on the target while Marble acts, so its own input is not read as the person's
_SETTLE_MS = 1500

_SECRET_JS = """el => el.type === 'password'
    || /(^|\\s)(cc-|one-time-code|current-password|new-password)/.test(el.getAttribute('autocomplete') || '')"""
# What the page calls the element (aria-label, aria-labelledby, <label>, name, id, placeholder), for the same
# secret-word check capture uses. A rich-text editor labelled "Card number" has no type to give it away.
_LABEL_JS = """el => [el.getAttribute('aria-label'),
    (el.getAttribute('aria-labelledby') || '').split(/\\s+/).map(i => document.getElementById(i)?.textContent || ''),
    [...(el.labels || [])].map(l => l.textContent), el.getAttribute('name'), el.id, el.getAttribute('placeholder'),
    el.getAttribute('data-placeholder')].flat().filter(Boolean).join(' ')"""
_WATCH_JS = """() => {
  window.__marbleChanged = false;
  if (window.__marbleObserver) window.__marbleObserver.disconnect();
  window.__marbleObserver = new MutationObserver(all => {
    if (all.some(m => m.attributeName !== 'data-marble-acting')) window.__marbleChanged = true;
  });
  window.__marbleObserver.observe(document.documentElement,
    { subtree: true, childList: true, attributes: true, characterData: true });
}"""


# LLM ladder tier 1c (personal/ladder.py): set by the brain ONLY for a run the person merged (never automatic, never
# the can-replay check). async (page, target) -> a locator that matches exactly one element, or None.
REPAIR: contextvars.ContextVar = contextvars.ContextVar("lychee_locate_repair", default=None)
MAX_CANDIDATES = 40
_CANDIDATES_JS = """(want) => {
  const roleOf = (el) => el.getAttribute('role') || ({A: 'link', BUTTON: 'button', SELECT: 'combobox', TEXTAREA: 'textbox'}[el.tagName])
    || (el.tagName === 'INPUT' ? ({checkbox: 'checkbox', radio: 'radio', button: 'button', submit: 'button'}[el.type] || 'textbox') : '')
    || (el.isContentEditable ? 'textbox' : '');
  const nameOf = (el) => (el.getAttribute('aria-label') || [...(el.labels || [])].map(l => l.textContent).join(' ')
    || (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' ? '' : el.innerText) || el.getAttribute('placeholder')
    || el.getAttribute('title') || '').replace(/\\s+/g, ' ').trim().slice(0, 80);
  const out = [];
  for (const el of document.querySelectorAll('a[href],button,input,select,textarea,[role],[contenteditable]')) {
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height || getComputedStyle(el).visibility === 'hidden') continue;
    const role = roleOf(el), name = nameOf(el);
    if (role && name && (!want || role === want)) out.push([role, name]);
  }
  return out;
}"""


async def visible_candidates(page: Any, role: str = "") -> list[Target]:
    """Visible controls as (role, name), the target's role first. Only these two fields ever reach the model."""
    seen: list[Target] = []
    for want in ([role, ""] if role else [""]):
        for r, n in await page.evaluate(_CANDIDATES_JS, want):
            t = Target(role=r, name=n)
            if t not in seen:
                seen.append(t)
        if seen:
            break
    return seen[:MAX_CANDIDATES]


async def exactly_one(page: Any, target: Target) -> Any:
    """The repaired target, held to the same rule as any other: exactly one element, or None."""
    loc = page.get_by_role(target.role, name=target.name, exact=True)
    try:
        return loc if await loc.count() == 1 else None
    except PlaywrightError:
        return None


class ActError(Exception):
    """Marble stopped: it couldn't find the element, or the result on screen wasn't the expected one."""


def plain_url(url: str) -> str:
    """For comparing addresses: host as capture writes it (no user:password@), no query or fragment."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, host_port(parts), parts.path.rstrip("/"), "", ""))


def describe(step: Step) -> str:
    if step.kind == "navigate":
        return f"open {step.url}"
    t = step.target
    thing = f"“{t.name}” {t.role}".strip() if t and (t.name or t.role) else (t.selector if t else "the page")
    verb = {"click": "click", "input": "fill", "select": "choose in", "submit": "submit", "key": "press on"}
    return f"{verb[step.kind]} {thing}"


def _css_str(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


async def locate(page: Any, target: Target | None, timeout_ms: int = 3000) -> Any:
    if target is None:
        raise ActError("I couldn't find what to act on: the step has no target")
    candidates = []
    if target.role and target.name:
        # Names are stored trimmed to 80 characters, so a long one can only match as a prefix.
        candidates.append(page.get_by_role(target.role, name=target.name, exact=len(target.name) < 80))
        if target.role == "textbox":
            # Rich-text editors (contenteditable) often have only a placeholder, which gives no accessible name.
            n = _css_str(target.name)
            candidates.append(page.locator(
                f'[contenteditable]:not([contenteditable="false"]):is([aria-label="{n}"], [aria-placeholder="{n}"], '
                f'[data-placeholder="{n}"], [placeholder="{n}"], [title="{n}"]), '
                f'[contenteditable]:not([contenteditable="false"]):has([data-placeholder="{n}"])'))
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
            repair = REPAIR.get()
            if repair is not None and timeout_ms > 0:
                loc = await repair(page, target)
                if loc is not None:
                    return loc
            raise ActError(f"I couldn't find exactly one {target.role or 'element'} “{target.name or target.selector}”")
        await asyncio.sleep(0.1)


def _same_origin_address(current: str, destination: str) -> bool:
    if unsafe_url(current) or unsafe_url(destination):
        return False  # a backslash or control character: never "same origin"
    before, after = urlsplit(current), urlsplit(destination)
    return (
        after.scheme in ("http", "https")
        and bool(after.hostname)
        and (before.scheme, host_port(before)) == (after.scheme, host_port(after))
        and plain_url(current) != plain_url(destination)
    )


async def _reversible_target(page: Any, step: Step, element: Any) -> tuple[bool, str]:
    """Recognize only live, native controls that the actuator can restore."""
    tag, kind, editable, href, blocked = await element.evaluate(
        f"""el => [el.tagName, el.type || '', el.isContentEditable,
                  el.tagName === 'A' ? el.href : '', el.readOnly || ({_SECRET_JS})(el)]"""
    )
    if blocked or not await element.is_visible() or not await element.is_enabled():
        return False, ""
    if step.kind == "input":
        if await _is_secret(element, step):
            return False, ""
        allowed = editable or tag == "TEXTAREA" or (
            tag == "INPUT" and kind in ("text", "search", "url", "tel", "email", "date", "number", "checkbox")
        )
        return allowed, ""
    if step.kind == "select":
        return tag == "SELECT", ""
    if step.kind == "click" and tag == "INPUT" and kind == "checkbox":
        return True, ""
    if step.kind == "click" and href and _same_origin_address(page.url, href):
        learned_href = step.target.href if step.target else None
        return (not learned_href or plain_url(learned_href) == plain_url(href)), href
    return False, ""


async def can_replay_with_undo(page: Any, steps: list[Step]) -> bool:
    """Check all current targets before any automatic write. Navigation can only be the final step."""
    for index, step in enumerate(steps):
        try:
            if step.kind == "navigate":
                return bool(index == len(steps) - 1 and step.url and _same_origin_address(page.url, step.url))
            if step.kind not in ("click", "input", "select"):
                return False
            if step.kind in ("input", "select"):
                _value_of(step)
            loc = await locate(page, step.target, timeout_ms=0)
            element = await loc.element_handle(timeout=100)
            if element is None:
                return False
            try:
                supported, href = await _reversible_target(page, step, element)
            finally:
                await element.dispose()
            if not supported or (href and index != len(steps) - 1):
                return False
        except (ActError, PlaywrightError, ValueError):
            return False
    return bool(steps)


async def perform(page: Any, step: Step, *, guard: Callable[[], None] | None = None,
                  timeout_ms: int = 3000, automatic: bool = False) -> Undo | None:
    """Do `step`. -> an Undo, or None when there is no way back. `guard` runs right before anything is changed and
    raises to stop (the person started typing, or Marble was paused)."""
    guard = guard or (lambda: None)
    try:
        if step.kind == "navigate":
            if automatic and (not step.url or not _same_origin_address(page.url, step.url)):
                raise ActError("I can't prove this navigation can be undone")
            guard()
            return await _navigate(page, step)
        loc = await locate(page, step.target, timeout_ms)
        # Pin the target to this document. A locator could resolve again after a navigation.
        element = await loc.element_handle(timeout=timeout_ms)
        try:
            if automatic:
                supported, href = await _reversible_target(page, step, element)
                if not supported:
                    raise ActError("I can't prove this action can be undone")
                if href:
                    # Follow the known address directly. The click handler could make a separate write.
                    guard()
                    return await _navigate(page, Step(kind="navigate", url=href))
            guard()
            await element.evaluate(f"el => el.setAttribute('{MARK}', '')")
            guard()
            if step.kind == "input":
                return await _fill(loc, element, step, timeout_ms, guard)
            if step.kind == "select":
                return await _select(loc, element, step, timeout_ms, guard)
            return await _press(page, loc, element, step, timeout_ms, guard)
        finally:
            try:
                await element.evaluate(f"el => el.removeAttribute('{MARK}')")
            except PlaywrightError:  # the page moved on
                pass
            finally:
                await element.dispose()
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


async def _is_secret(element: Any, step: Step) -> bool:
    """Guardrail: a field typed, autocompleted or named like a password, code, card, IBAN... (input or editor)."""
    if await element.evaluate(_SECRET_JS) or looks_secret(step.target):
        return True
    return looks_secret(Target(name=str(await element.evaluate(_LABEL_JS) or "")))


async def _refuse_secret(element: Any, step: Step) -> None:
    if await _is_secret(element, step):
        raise ActError("I never fill a password, code or card field")


async def _undo_target(loc: Any, address: str, timeout_ms: int) -> Any:
    if loc.page.url != address:
        raise ActError("The page moved since I changed this field")
    element = await loc.element_handle(timeout=timeout_ms)
    if loc.page.url != address:
        raise ActError("The page moved since I changed this field")
    return element

async def _fill(loc: Any, element: Any, step: Step, timeout_ms: int, guard: Callable[[], None]) -> Undo:
    value = _value_of(step)
    await _refuse_secret(element, step)
    kind = await element.evaluate("el => el.type || ''")
    if kind in ("checkbox", "radio"):
        return await _check(loc, element, value.casefold() in ("true", "on", "yes", "1"), timeout_ms, guard)
    editable = await element.evaluate("el => el.isContentEditable")

    async def read() -> str:
        return (await element.inner_text() if editable else await element.input_value()).rstrip("\n")

    old = await read()
    address = loc.page.url
    guard()
    await element.fill(value, timeout=timeout_ms)
    if await read() != value.rstrip("\n"):
        raise ActError(f"I tried to {describe(step)}, but the field doesn't show what I wrote")

    async def undo() -> None:
        target = await _undo_target(loc, address, timeout_ms)
        await target.fill(old, timeout=timeout_ms)

    return undo


async def _check(loc: Any, element: Any, on: bool, timeout_ms: int, guard: Callable[[], None]) -> Undo:
    old = await element.is_checked()
    address = loc.page.url
    guard()
    await element.set_checked(on, timeout=timeout_ms)
    if await element.is_checked() != on:
        raise ActError("I tried to tick a box, but it didn't change")

    async def undo() -> None:
        target = await _undo_target(loc, address, timeout_ms)
        await target.set_checked(old, timeout=timeout_ms)

    return undo


async def _select(loc: Any, element: Any, step: Step, timeout_ms: int, guard: Callable[[], None]) -> Undo:
    value = _value_of(step)
    if await element.evaluate("el => el.tagName") != "SELECT":
        raise ActError(f"I couldn't {describe(step)}: it isn't a list I can set safely")
    old = await element.evaluate("el => [...el.selectedOptions].map(o => o.value)")
    address = loc.page.url
    guard()
    await element.select_option(value, timeout=timeout_ms)
    now = await element.evaluate("el => [...el.selectedOptions].flatMap(o => [o.value, o.label])")
    if value not in now:
        raise ActError(f"I tried to {describe(step)}, but the choice didn't stick")

    async def undo() -> None:
        target = await _undo_target(loc, address, timeout_ms)
        await target.select_option(old, timeout=timeout_ms)

    return undo


async def _press(page: Any, loc: Any, element: Any, step: Step, timeout_ms: int, guard: Callable[[], None]) -> Undo | None:
    """click, submit and key: act, then see that the page reacted."""
    kind = await element.evaluate("el => el.type || ''")
    if step.kind == "click" and kind == "checkbox":
        return await _check(loc, element, not await element.is_checked(), timeout_ms, guard)
    is_link = step.kind == "click" and await element.evaluate("el => !!el.closest('a[href]')")
    before, pages = page.url, len(page.context.pages)
    guard()
    await element.evaluate(_WATCH_JS)
    key = None
    if step.kind == "key":
        key = (step.value or "").replace("Ctrl+", "Control+")
        if not key:
            raise ActError("I don't know which key to press")
        guard()
        await element.press(key, timeout=timeout_ms)
    elif step.kind == "submit" and await element.evaluate("el => el.tagName") == "FORM":
        guard()
        await element.evaluate("el => el.requestSubmit()")
    else:
        guard()
        await element.click(timeout=timeout_ms)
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
