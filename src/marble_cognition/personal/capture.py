"""Marble Personal eyes: watch the owner's own Chrome and record what they do, locally.

- ``open_chrome`` opens a dedicated Marble Chrome profile (Chrome refuses automation on the default profile).
- ``attach_chrome`` (``marble --attach``) connects to a Chrome the person already started with remote debugging on this
  computer. Marble then only borrows it: ``PageHooks`` hooks each tab on its own, only on origins it may watch, and quitting
  disconnects without closing Chrome or any tab.
- ``Capture`` injects ``capture.js`` into every page and tab and turns reports into ``PageEvent``.
- ``EpisodeStore`` keeps an append-only ``events.jsonl`` under ``~/.marble/personal/`` and groups it into ``Episode``.

Privacy: secret-looking fields are classed ``"secret"`` with ``value=None`` (checked in the page and again here),
keystrokes are never captured, chrome:// and devtools pages are ignored, denied origins and a pause flag drop events
before they are stored. Nothing leaves this machine.
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import re
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, ValidationError

from .contracts import Episode, PageEvent, Target

HOME = Path.home() / ".marble" / "personal"
PROFILE_DIR = HOME / "chrome-profile"
SCRIPT = Path(__file__).with_name("capture.js")
IDLE_GAP_S = 90.0
CAPTURED_SCHEMES = ("http", "https", "file")
SECRET_WORDS = re.compile(r"pass ?(word|code)|\botp\b|\bcvv\b|\bcvc\b|\bcard\b|\biban\b|\bssn\b|\bpin\b", re.I)
SECRET_ROLES_OK = {"button", "link", "tab", "menuitem"}  # a "Pay by card" button is not a secret field

CHROME_ARGS = [
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-features=Translate,AutomationControlled",
]


async def open_chrome(pw: Any, profile_dir: Path | None = None, *, headless: bool = False,
                      channel: str | None = "chrome") -> Any:
    """Open the owner's dedicated Marble Chrome profile as a persistent BrowserContext."""
    profile_dir = Path(profile_dir or PROFILE_DIR)
    profile_dir.mkdir(parents=True, exist_ok=True)
    kwargs: dict[str, Any] = {"headless": headless, "no_viewport": True, "args": CHROME_ARGS,
                              "ignore_default_args": ["--enable-automation"]}
    if channel:
        kwargs["channel"] = channel
    return await pw.chromium.launch_persistent_context(str(profile_dir), **kwargs)


DEFAULT_CDP_URL = "http://127.0.0.1:9222"
LOOPBACK = {"127.0.0.1", "localhost", "::1"}


async def attach_chrome(pw: Any, cdp_url: str = DEFAULT_CDP_URL) -> Any:
    """Connect to the person's own, already running Chrome (started with --remote-debugging-port) and return its
    default BrowserContext: their tabs and sign-ins. Marble does not own it: never close it, only disconnect
    (``context.browser.close()`` on a connected browser disconnects and leaves Chrome and its tabs open)."""
    host = (urlsplit(cdp_url).hostname or "").lower()
    if host not in LOOPBACK:
        raise ValueError(f"Marble only attaches to a Chrome on this computer, not {cdp_url!r}")
    browser = await pw.chromium.connect_over_cdp(cdp_url)
    if not browser.contexts:
        await browser.close()
        raise RuntimeError(f"Chrome at {cdp_url} has no open window to attach to")
    return browser.contexts[0]


# --- settings -------------------------------------------------------------------------------------------------------
class Settings(BaseModel):
    deny_origins: list[str] = Field(default_factory=list)  # "bank.example", "https://bank.example"; subdomains too
    paused: bool = False


def load_settings(home: Path | None = None) -> Settings:
    path = Path(home or HOME) / "settings.json"
    try:
        return Settings.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValidationError, ValueError):
        return Settings()


def strip_url(url: str) -> tuple[str, str]:
    """(url without query/fragment, origin). Empty strings for pages Marble must not watch."""
    try:
        p = urlsplit(url)
    except ValueError:
        return "", ""
    if p.scheme not in CAPTURED_SCHEMES:
        return "", ""
    origin = f"{p.scheme}://{p.netloc}"
    return origin + p.path, origin


def denied(origin: str, deny: list[str]) -> bool:
    host = (urlsplit(origin).hostname or "").lower()
    for entry in deny:
        e = entry.strip().lower()
        if not e:
            continue
        if "://" in e:
            if origin.lower() == e.rstrip("/"):
                return True
            e = urlsplit(e).hostname or ""
        if host and (host == e or host.endswith("." + e)):
            return True
    return False


def _words(s: str | None) -> str:
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", s or "")
    return re.sub(r"[_\-.\[\]]+", " ", s)


def looks_secret(target: Target | None) -> bool:
    if target is None or target.role in SECRET_ROLES_OK:
        return False
    return bool(SECRET_WORDS.search(_words(target.name) + " " + _words(target.selector)))


# The same test as ``denied``, run in the page on every load, so a hooked tab that moves to a denied (or chrome://)
# page installs nothing there. Used only by attach mode.
_GUARD = """(() => {
  const deny = __DENY__;
  if (!/^(https?|file):$/.test(location.protocol)) return;
  const host = (location.hostname || "").toLowerCase();
  const origin = (location.protocol + "//" + location.host).toLowerCase();
  for (let e of deny) {
    e = String(e).trim().toLowerCase();
    if (!e) continue;
    if (e.includes("://")) {
      if (origin === e.replace(/\\/+$/, "")) return;
      try { e = new URL(e).hostname; } catch (_) { continue; }
    }
    if (host && (host === e || host.endsWith("." + e))) return;
  }
  window.__marbleDetached = false;
__SCRIPT__
})();"""


def guarded(script: str, deny: list[str]) -> str:
    """``script`` wrapped so it only runs on pages whose origin is not denied."""
    return _GUARD.replace("__DENY__", json.dumps([str(d) for d in deny])).replace("__SCRIPT__", script)


class PageHooks:
    """Attach mode: hook each tab of the person's Chrome on its own, and only on an origin Marble may watch.

    A context-wide init script would land in every tab, denied sites included. Here a tab gets Marble's bindings and
    scripts only once its page is on a watched origin (tabs open before Marble started, and new ones). The scripts check
    the origin again on every load (``guarded``), so a hooked tab that moves to a denied site installs nothing there,
    and Capture drops anything reported from one. ``release`` hands Ctrl+Z back before Marble disconnects.
    """

    def __init__(self, context: Any, settings: Settings):
        self.context = context
        self.settings = settings
        self.hooked: set[Any] = set()
        self._hooks: list[tuple[str, Callable[..., Any], str]] = []
        self._tasks: set[asyncio.Task] = set()

    def add(self, name: str, binding: Callable[..., Any], script: str) -> None:
        """Register a binding and its script; call before ``start``."""
        self._hooks.append((name, binding, script))

    async def start(self) -> None:
        self.context.on("page", self._watch)
        for page in list(self.context.pages):
            self._watch(page)
        await self.settle()

    async def settle(self) -> None:
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    def watched(self, page: Any) -> bool:
        _, origin = strip_url(page.url)
        return bool(origin) and not denied(origin, self.settings.deny_origins)

    async def release(self) -> None:
        """Before disconnecting: pages get their own keys back (Ctrl+Z, Alt+L) from a Marble that is gone."""
        for page in list(self.hooked):
            if page.is_closed() or not self.watched(page):
                continue  # nothing of Marble's runs on a denied page
            try:
                await page.evaluate("window.__marbleUndoArmed = false; window.__marbleDetached = true")
            except Exception:
                pass

    # internals
    def _watch(self, page: Any) -> None:
        page.on("framenavigated", lambda frame: self._consider(page) if frame == page.main_frame else None)
        page.on("close", lambda _p=None: self.hooked.discard(page))
        self._consider(page)

    def _consider(self, page: Any) -> None:
        if page in self.hooked or not self.watched(page):
            return
        self.hooked.add(page)
        task = asyncio.ensure_future(self._hook(page))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _hook(self, page: Any) -> None:
        deny = list(self.settings.deny_origins)
        for name, binding, _script in self._hooks:
            try:
                await page.expose_binding(name, binding)
            except Exception:  # the tab closed meanwhile
                pass
        for _name, _binding, script in self._hooks:
            wrapped = guarded(script, deny)
            try:
                await page.add_init_script(script=wrapped)  # every later load of this tab
            except Exception:
                pass
            try:  # the page already loaded: run it now (it checks the origin itself)
                await page.evaluate(wrapped)
            except Exception:  # mid-navigation: the init script covers the next document
                pass


# --- store ----------------------------------------------------------------------------------------------------------
class EpisodeStore:
    """Append-only local event log, grouped into episodes per tab (split on a new origin or an idle gap)."""

    def __init__(self, home: Path | None = None, idle_gap_s: float = IDLE_GAP_S):
        self.home = Path(home or HOME)
        self.home.mkdir(parents=True, exist_ok=True)
        self.path = self.home / "events.jsonl"
        self.idle_gap_s = idle_gap_s
        self._lock = threading.Lock()
        self._events: list[PageEvent] = []
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                try:
                    self._events.append(PageEvent.model_validate_json(line))
                except (ValidationError, ValueError):
                    continue  # a torn last line from a crash is skipped, not fatal

    def append(self, event: PageEvent) -> None:
        if event.value_class == "secret":
            event = event.model_copy(update={"value": None})
        with self._lock:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(event.model_dump_json() + "\n")
            self._events.append(event)

    def events(self) -> list[PageEvent]:
        with self._lock:
            return list(self._events)

    def episodes(self) -> list[Episode]:
        by_tab: dict[str, list[PageEvent]] = {}
        for ev in self.events():
            by_tab.setdefault(ev.tab_id, []).append(ev)
        out: list[Episode] = []
        for tab_id, evs in by_tab.items():
            evs.sort(key=lambda e: e.ts)
            cur: list[PageEvent] = []
            for ev in evs:
                if cur and (ev.origin != cur[0].origin or ev.ts - cur[-1].ts > self.idle_gap_s):
                    out.append(self._episode(tab_id, cur))
                    cur = []
                cur.append(ev)
            if cur:
                out.append(self._episode(tab_id, cur))
        out.sort(key=lambda e: e.started)
        return out

    def live_episode(self, tab_id: str, now: float | None = None) -> Episode | None:
        """The tab's open episode: its latest one, unless it has gone idle for longer than the gap."""
        now = time.time() if now is None else now
        mine = [e for e in self.episodes() if e.tab_id == tab_id]
        if not mine or now - mine[-1].ended > self.idle_gap_s:
            return None
        return mine[-1]

    def forget_all(self) -> None:
        with self._lock:
            self.path.write_text("", encoding="utf-8")
            self._events.clear()

    @staticmethod
    def _episode(tab_id: str, evs: list[PageEvent]) -> Episode:
        key = f"{tab_id}|{evs[0].ts:.3f}|{evs[0].origin}"
        return Episode(id="ep-" + hashlib.sha1(key.encode()).hexdigest()[:12], tab_id=tab_id,
                       origin=evs[0].origin, started=evs[0].ts, ended=evs[-1].ts, events=list(evs))


# --- capture --------------------------------------------------------------------------------------------------------
OnEvent = Callable[[PageEvent, Any], Any]


class Capture:
    """Attach to a BrowserContext and record the owner's actions in every page and new tab."""

    def __init__(self, context: Any, store: EpisodeStore, on_event: OnEvent | None = None,
                 settings: Settings | None = None, hooks: PageHooks | None = None):
        self.context = context
        self.hooks = hooks  # attach mode: hook tab by tab (PageHooks), never the whole context
        self.store = store
        self.on_event = on_event
        self.settings = settings or load_settings(store.home)
        self._paused = self.settings.paused
        self._tabs: dict[Any, str] = {}
        self._last_nav: dict[str, tuple[str, bool]] = {}
        self._tasks: set[asyncio.Task] = set()

    @property
    def paused(self) -> bool:
        return self._paused

    def pause(self, on: bool = True) -> None:
        self._paused = bool(on)

    def tab_id(self, page: Any) -> str:
        tid = self._tabs.get(page)
        if tid is None:
            tid = self._tabs[page] = "tab-" + uuid.uuid4().hex[:8]
        return tid

    async def start(self) -> None:
        script = SCRIPT.read_text(encoding="utf-8")
        if self.hooks is not None:  # attach mode: PageHooks installs it per watched tab when it starts
            self.hooks.add("__marble_event", self._on_binding, script)
        else:
            await self.context.expose_binding("__marble_event", self._on_binding)
            await self.context.add_init_script(script=script)
        self.context.on("page", self._attach)
        for page in list(self.context.pages):
            self._attach(page)
            if self.hooks is None:
                try:  # pages already open before start() get the script now
                    await page.evaluate(script)
                except Exception:
                    pass
            self._navigated(page, page.main_frame)

    # internals
    def _attach(self, page: Any) -> None:
        self.tab_id(page)
        page.on("framenavigated", lambda frame: self._navigated(page, frame))
        page.on("close", lambda _p=None: self._tabs.pop(page, None))
        if self.hooks is not None:  # a tab the person opened in their Chrome may have loaded before we saw it
            self._navigated(page, page.main_frame)

    def _navigated(self, page: Any, frame: Any) -> None:
        if frame != page.main_frame:
            return
        url, origin = strip_url(frame.url)
        if not url:
            return
        tid = self.tab_id(page)
        # Fragment-routed views can share one redacted URL. Record a boundary without retaining the fragment.
        has_fragment = bool(urlsplit(frame.url).fragment)
        previous = self._last_nav.get(tid)
        opaque = has_fragment or previous == (url, True)
        if previous == (url, False) and not opaque:
            return
        self._last_nav[tid] = (url, has_fragment)
        if self.hooks is not None and denied(origin, self.settings.deny_origins):
            return  # attach mode: don't even read a denied tab's title
        ts = time.time()

        async def emit() -> None:
            title = ""
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=3000)
                title = await page.title()
            except Exception:
                pass
            self._emit(PageEvent(ts=ts, tab_id=tid, url=url, origin=origin, title=title, kind="navigate",
                                 opaque_navigation=opaque), page)

        task = asyncio.ensure_future(emit())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _on_binding(self, source: dict, payload: dict) -> None:
        page = source.get("page")
        if page is None or not isinstance(payload, dict):
            return
        url, origin = strip_url(page.url)
        if not url:
            return
        try:
            target = Target(**payload["target"]) if payload.get("target") else None
            value_class = payload.get("value_class")
            value = payload.get("value")
            kind = payload.get("kind")
            if kind in ("input", "select") and (value_class == "secret" or looks_secret(target)):
                value_class, value = "secret", None
            if kind not in ("input", "select"):
                value_class, value = None, None
            ev = PageEvent(ts=float(payload.get("ts") or time.time()), tab_id=self.tab_id(page), url=url,
                           origin=origin, title=str(payload.get("title") or "")[:200], kind=kind, target=target,
                           value_class=value_class, value=value,
                           key=payload.get("key") if kind == "key" else None)
        except (ValidationError, KeyError, TypeError, ValueError):
            return
        self._emit(ev, page)

    def _emit(self, ev: PageEvent, page: Any) -> None:
        if self._paused or denied(ev.origin, self.settings.deny_origins):
            return
        self.store.append(ev)
        if self.on_event is not None:
            res = self.on_event(ev, page)
            if inspect.isawaitable(res):
                task = asyncio.ensure_future(res)
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)


__all__ = ["Capture", "EpisodeStore", "Settings", "load_settings", "open_chrome", "attach_chrome", "PageHooks",
           "guarded", "strip_url", "denied", "looks_secret", "HOME", "PROFILE_DIR", "IDLE_GAP_S", "DEFAULT_CDP_URL"]
