"""Lychee's popular-step prior for Option+L: what most people click next on a page like this one.

Used only by Option+L, and only when the person's own data has nothing for the page (no routine, no once-seen
routine, no branch). The table is counted offline from PUBLIC web-interaction trajectories (Mind2Web train split,
CC BY 4.0) by ``scripts/build_population_prior.py`` and ships as ``population_prior.json`` next to this file. No
personal data goes in, and nothing here touches the network.

What is kept, and what never is:
- Steps are keyed by **page type** (a small hand-written perception classifier, ``page_type``), the **previous action**
  (kind + role + normalised name) and the **next action** (kind + role + normalised name), with counts and the number
  of distinct sites. No URLs, no typed values: the converter drops them before counting.
- The prior only ever suggests **clicks** on named links, buttons, tabs, menu items, checkboxes, radios or options.
  Fills need the person's own values, so they are never suggested.
- Every popular step goes through ``routines.is_risky``; a risky one (send, pay, delete, publish, sign in...) is never
  offered from population data. What is left is always an Offer: the person presses the button, never ``automatic``.

The decision (which step) is learned from counts. Hand-written here, on purpose and small: the page-type perception,
the role vocabulary, and the safety filters.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urlsplit

from .contracts import Episode, LearnedRoutine, Step, Suggestion, Target
from .routines import _norm_text, is_risky

PRIOR_PATH = Path(__file__).with_name("population_prior.json")
PREFIX = "pop_"  # rule ids of population suggestions: never earn trust, never stored as the person's routine
ARRIVE = "arrive"  # the previous "action" when the person has just opened the page
ANY = "*"
MIN_SITES = 3  # a step must be seen on at least this many different sites to be kept
TOP_K = 5  # candidates kept per context (the first that is safe and on the page wins)
VERSION = 1

# Roles a popular click may target: things a person recognises by name and that act.py can find by role + name.
OFFERABLE_ROLES = {"link", "button", "tab", "menuitem", "menuitemcheckbox", "menuitemradio", "checkbox", "radio",
                   "option", "switch", "treeitem"}
# Dataset element labels (ARIA roles or tags) -> the role capture.js would record. Other tags have no role.
_ROLE_OF_TAG = {"a": "link", "button": "button", "select": "combobox", "textarea": "textbox", "summary": "button",
                "searchbox": "searchbox", "textbox": "textbox", "combobox": "combobox", "listbox": "listbox",
                "spinbutton": "spinbutton", "img": "", "svg": "", "span": "", "div": "", "li": "", "label": "",
                "p": "", "i": "", "td": "", "th": "", "tr": "", "h1": "", "h2": "", "h3": "", "h4": "", "h5": "",
                "h6": "", "strong": "", "b": "", "em": "", "ul": "", "path": "", "use": "", "text": "",
                "heading": "", "generic": "", "statictext": "", "image": "", "gridcell": "", "cell": "",
                "row": "", "listitem": "", "paragraph": ""}
_KINDS = {"CLICK": "click", "TYPE": "input", "SELECT": "select", "HOVER": "click", "ENTER": "key"}


def role_of(label: str, input_type: str = "") -> str:
    """The role capture.js would give an element the dataset labels ``label`` (an ARIA role or a tag)."""
    label = (label or "").strip().casefold()
    if label == "input":
        t = (input_type or "text").casefold()
        return {"checkbox": "checkbox", "radio": "radio", "button": "button", "submit": "button", "reset": "button",
                "image": "button", "search": "searchbox", "number": "spinbutton"}.get(t, "textbox")
    if label in _ROLE_OF_TAG:
        return _ROLE_OF_TAG[label]
    return label if re.fullmatch(r"[a-z]+", label) else ""


def action_key(kind: str, role: str, name: str) -> str:
    """kind|role|name, with the personal learner's own normalisation (case, spaces, digits -> #)."""
    return f"{kind}|{(role or '').casefold()}|{_norm_text(name or '')[:80]}"


# --- perception: what kind of page is this? -------------------------------------------------------------------------
_FIELD_ROLES = {"textbox", "combobox", "searchbox", "spinbutton", "listbox"}


def page_type(hints: str, controls: Iterable[tuple[str, str]]) -> str:
    """A coarse page type from the page's own words (url path, title, h1) and its controls [(role, name)].

    Perception, hand-written on purpose and kept small. Same function for dataset pages and the live page."""
    controls = [((r or "").casefold(), _norm_text(n)) for r, n in controls]
    hints = _norm_text(hints)
    names = [n for _r, n in controls]
    buttons = [n for r, n in controls if r == "button"]
    fields = [n for r, n in controls if r in _FIELD_ROLES]
    links = sum(1 for r, _n in controls if r == "link")
    if any(re.search(r"\bpass ?(word|code)\b", n) for n in names) or re.search(r"\b(log ?in|sign ?in)\b", hints):
        return "sign-in"
    if any(re.search(r"\b(place (your )?order|pay now|complete (purchase|order)|review order)\b", n) for n in buttons) \
            or re.search(r"\bcheckout\b", hints):
        return "checkout"
    if re.search(r"\b(new issue|create issue|report a bug|issues/new)\b", hints) or \
            any(re.fullmatch(r"(submit new issue|create issue)", n) for n in buttons):
        return "issue form"
    if any(re.search(r"\b(message|compose|reply|comment|write)\b", n) for n in fields) and \
            any(re.match(r"(send|post|reply|comment)\b", n) for n in buttons):
        return "compose"
    if any(re.search(r"\badd to (cart|bag|basket|trolley)\b", n) for n in buttons):
        return "product"
    if re.search(r"\b(search|results?)\b", hints) or (
            links >= 15 and any(re.search(r"\b(sort by|sort|filter|filters|refine)\b", n) for n in names)):
        return "search results"
    if len(fields) >= 3:
        return "form"
    if any(r == "searchbox" or re.search(r"\b(search|find|where|destination)\b", n) for r, n in controls
           if r in _FIELD_ROLES):
        return "search start"
    return "page"


class _Controls(HTMLParser):
    """Named controls in a page's HTML, the way capture.js sees them: [(role, name)] plus the h1 text."""

    _CONTROL = {"a", "button", "input", "select", "textarea", "summary"}
    _VOID = {"input", "img", "br", "hr", "meta", "link", "area", "base", "col", "embed", "source", "track", "wbr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.controls: list[tuple[str, str]] = []
        self.h1 = ""
        self._open: list[dict] = []  # controls whose text is still being read
        self._in_h1 = 0

    def handle_starttag(self, tag, attrs):
        a = {k.replace("_", "-"): (v or "") for k, v in attrs}
        if tag == "h1":
            self._in_h1 += 1
        explicit = a.get("role", "").split(" ")[0]
        if tag not in self._CONTROL and not explicit:
            return
        role = explicit.casefold() or role_of(tag, a.get("type", ""))
        if tag == "a" and not explicit:
            role = "link"
        name = a.get("aria-label") or a.get("title") or ""
        fallback = a.get("placeholder") or a.get("value") or a.get("alt") or ""
        if tag in self._VOID:
            self.controls.append((role, (name or fallback).strip()[:80]))
            return
        self._open.append({"tag": tag, "role": role, "name": name, "fallback": fallback, "text": []})

    def handle_endtag(self, tag):
        if tag == "h1" and self._in_h1:
            self._in_h1 -= 1
        for i in range(len(self._open) - 1, -1, -1):
            if self._open[i]["tag"] == tag:
                c = self._open.pop(i)
                text = re.sub(r"\s+", " ", " ".join(c["text"])).strip()
                self.controls.append((c["role"], (c["name"] or text or c["fallback"]).strip()[:80]))
                break

    def handle_data(self, data):
        for c in self._open:
            c["text"].append(data)
        if self._in_h1 and len(self.h1) < 120:
            self.h1 += data


def controls_from_html(html: str) -> tuple[list[tuple[str, str]], str]:
    """-> ([(role, name)], h1 text) for a dataset page."""
    parser = _Controls()
    try:
        parser.feed(html or "")
        parser.close()
    except Exception:  # malformed dataset HTML: whatever was read so far
        pass
    return [c for c in parser.controls if c[0]], re.sub(r"\s+", " ", parser.h1).strip()


READ_PAGE_JS = r"""() => {
  const role = el => {
    const r = (el.getAttribute('role') || '').trim().split(/\s+/)[0];
    if (r) return r;
    const tag = el.tagName.toLowerCase();
    if (tag === 'a') return 'link';
    if (tag === 'button' || tag === 'summary') return 'button';
    if (tag === 'select') return el.multiple ? 'listbox' : 'combobox';
    if (tag === 'textarea') return 'textbox';
    if (tag === 'input') {
      const t = (el.getAttribute('type') || 'text').toLowerCase();
      if (t === 'hidden') return '';
      if (t === 'checkbox' || t === 'radio') return t;
      if (['button', 'submit', 'reset', 'image'].includes(t)) return 'button';
      if (t === 'search') return 'searchbox';
      if (t === 'number') return 'spinbutton';
      return 'textbox';
    }
    return '';
  };
  const name = el => (el.getAttribute('aria-label') || el.getAttribute('title') || (el.innerText || '').trim()
    || el.getAttribute('placeholder') || (el.type === 'password' ? '' : el.getAttribute('value')) || el.getAttribute('alt')
    || '').replace(/\s+/g, ' ').trim().slice(0, 80);
  const out = [];
  for (const el of document.querySelectorAll('a,button,input,select,textarea,summary,[role]')) {
    if (out.length >= 400) break;
    const r = role(el);
    if (r) out.push([r, name(el)]);
  }
  const h1 = document.querySelector('h1');
  return { title: document.title || '', h1: h1 ? (h1.innerText || '').trim().slice(0, 120) : '', controls: out };
}"""


async def read_page(page: Any) -> dict:
    """The live page's title, h1 and named controls. Read-only; {} if the page can't be read."""
    try:
        got = await page.evaluate(READ_PAGE_JS)
        return got if isinstance(got, dict) else {}
    except Exception:
        return {}


def live_hints(url: str, seen: dict) -> str:
    path = urlsplit(url or "").path
    return " ".join([re.sub(r"[/_\-.]+", " ", path), str(seen.get("title", "")), str(seen.get("h1", ""))])


def live_previous(live: Episode | None) -> str:
    """The last thing the person did in the live episode, as a context key. A page open (or nothing) is ARRIVE."""
    if live is None or not live.events:
        return ARRIVE
    ev = max(live.events, key=lambda e: e.ts)
    if ev.kind == "navigate" or ev.target is None:
        return ARRIVE
    return action_key("key" if ev.kind == "key" else ev.kind, ev.target.role, ev.target.name)


# --- learning: count trajectories -----------------------------------------------------------------------------------
def _ctx(pt: str, prev: str) -> str:
    return f"{pt}||{prev}"


def learn(trajectories: Iterable[dict], min_sites: int = MIN_SITES, top_k: int = TOP_K) -> dict:
    """Count next actions per (page type, previous action) and per page type alone. -> the prior's ``contexts``.

    A trajectory is {"site": str, "steps": [{"page": page type, "page_id": int, "kind", "role", "name"}]}. Only steps
    seen on >= ``min_sites`` different sites are kept; ``total`` counts every next action (fills included), so a share
    is honest even though only clicks are ever offered."""
    counts: dict[str, Counter] = defaultdict(Counter)
    sites: dict[tuple[str, str], set] = defaultdict(set)
    shown: dict[tuple[str, str], Counter] = defaultdict(Counter)
    for t in trajectories:
        prev, page = ARRIVE, None
        for st in t["steps"]:
            if st.get("page_id") != page:
                prev, page = ARRIVE, st.get("page_id")
            key = action_key(st["kind"], st["role"], st["name"])
            for ctx in (_ctx(st["page"], prev), _ctx(st["page"], ANY)):
                counts[ctx][key] += 1
                sites[(ctx, key)].add(t["site"])
                shown[(ctx, key)][(st["role"], st["name"])] += 1
            prev = key
    contexts: dict[str, dict] = {}
    for ctx in sorted(counts):
        total = sum(counts[ctx].values())
        keep = []
        for key, n in sorted(counts[ctx].items(), key=lambda kv: (-len(sites[(ctx, kv[0])]), -kv[1], kv[0])):
            kind, role, _norm = key.split("|", 2)
            if kind != "click" or role not in OFFERABLE_ROLES or not _norm:
                continue
            if len(sites[(ctx, key)]) < min_sites:
                continue
            (role_shown, name_shown), _ = sorted(shown[(ctx, key)].items(), key=lambda kv: (-kv[1], kv[0]))[0]
            keep.append({"kind": "click", "role": role, "name": name_shown, "key": key, "count": n,
                         "sites": len(sites[(ctx, key)])})
            if len(keep) >= top_k:
                break
        if keep:
            contexts[ctx] = {"total": total, "next": keep}
    return contexts


# --- using it -------------------------------------------------------------------------------------------------------
def _contexts(prior: Any) -> dict[str, dict]:
    """The prior's contexts, or {} for anything that is not a well-formed prior of this version (empty-safe)."""
    if not isinstance(prior, dict) or prior.get("version") != VERSION or not isinstance(prior.get("contexts"), dict):
        return {}
    return {k: v for k, v in prior["contexts"].items()
            if isinstance(v, dict) and isinstance(v.get("next"), list)}


def _step(entry: dict) -> Step:
    return Step(kind="click", target=Target(role=entry["role"], name=entry["name"]))


def lookup(prior: dict | None, pt: str, prev: str,
           present: Callable[[str, str], bool] | None = None) -> tuple[Step, dict, int] | None:
    """The most popular safe click for this page type after ``prev``, backing off to the page type alone.

    -> (step, entry, total next actions seen in that context) or None. Risky steps are skipped (never offered), and
    when ``present`` is given, so are steps the page doesn't have."""
    contexts = _contexts(prior)
    for ctx in (_ctx(pt, prev), _ctx(pt, ANY)):
        found = contexts.get(ctx)
        if not found:
            continue
        for entry in found["next"]:
            if not isinstance(entry, dict) or not isinstance(entry.get("name"), str) or entry.get("kind") != "click" or entry.get("role") not in OFFERABLE_ROLES or not entry.get("name"):
                continue
            step = _step(entry)
            if is_risky([step]):
                continue
            if present is not None and not present(entry["role"], entry["name"]):
                continue
            total = found.get("total")
            return step, entry, total if isinstance(total, int) else 0
    return None


def on_page(controls: Iterable[tuple[str, str]]) -> Callable[[str, str], bool]:
    """present(role, name) for a page's controls: exactly one element with that role and (normalised) name."""
    seen = Counter((r.casefold(), _norm_text(n)) for r, n in controls)
    return lambda role, name: seen[(role.casefold(), _norm_text(name))] == 1


def suggestion(prior: dict | None, live: Episode | None, url: str, seen: dict) -> Suggestion | None:
    """Option+L's last resort: a one-step Offer from the prior for the live page, or None."""
    if live is None or not seen:
        return None
    controls = [(str(r), str(n)) for r, n in seen.get("controls", []) if r]
    pt = page_type(live_hints(url, seen), controls)
    hit = lookup(prior, pt, live_previous(live), on_page(controls))
    if hit is None:
        return None
    step, entry, total = hit
    address = urlsplit(url)
    origin = f"{address.scheme}://{address.netloc}"
    key = action_key("click", entry["role"], entry["name"])
    rid = PREFIX + hashlib.sha1(json.dumps([pt, key]).encode()).hexdigest()[:12]
    count = entry.get("count") if isinstance(entry.get("count"), int) else 0
    share = count / total if total else 0.0
    title = f"Click '{entry['name']}' (popular on {pt} pages)"
    routine = LearnedRoutine(rule_id=rid, origin=origin, title=title, trigger=[], steps=[step],
                             support=int(entry.get("sites") or 0), evidence=[], risky=False)
    question = f"Nothing of yours fits here. Most people click '{entry['name']}' next on a page like this. Do it?"
    return Suggestion(routine=routine, episode_id=live.id, confidence=round(min(share, 0.97), 4), question=question,
                      steps=[step])


def why(s: Suggestion, prior: dict | None) -> str:
    src = ((prior or {}).get("source") or {}).get("name", "public web data")
    return (f"Popular answer, not yours: seen on {s.routine.support} sites in {src}. "
            f"I only offer it; nothing runs until you press the button.")


# --- loading and the setting ----------------------------------------------------------------------------------------
def load(path: Path | None = None) -> dict:
    """The prior from ``path`` (default: the packaged JSON). {} if missing or unreadable."""
    try:
        data = json.loads(Path(path or PRIOR_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) and data.get("version") == VERSION else {}


def size(prior: dict | None) -> int:
    return sum(len(c["next"]) for c in _contexts(prior).values())


def enabled(prior: dict | None, home: Path | None) -> bool:
    """settings.json ``"population_prior": true/false`` wins; otherwise on exactly when the prior is non-empty and
    built from real data (a ``sample_only`` fixture prior is never on by default)."""
    setting = None
    if home is not None:
        try:
            setting = json.loads((Path(home) / "settings.json").read_text(encoding="utf-8")).get("population_prior")
        except (OSError, ValueError, AttributeError):
            setting = None
    if isinstance(setting, bool):
        return setting and size(prior) > 0
    return size(prior) > 0 and not (prior or {}).get("sample_only", True)


def status(home: Path | None = None, path: Path | None = None) -> str:
    prior = load(path)
    src = prior.get("source") or {}
    return (f"population prior: {size(prior)} steps in {len(_contexts(prior))} contexts; "
            f"source={src.get('name', 'none')}; sample_only={prior.get('sample_only', True)}; "
            f"enabled={enabled(prior, home)}; file={Path(path or PRIOR_PATH)}")


# --- the gate: top-1 next-step accuracy on held-out sites ------------------------------------------------------------
def held_out(site: str, folds: int = 5) -> bool:
    return int(hashlib.sha1(site.encode()).hexdigest(), 16) % folds == 0


def evaluate(prior: dict, trajectories: Iterable[dict]) -> dict:
    """Replay held-out trajectories step by step. Baseline "nothing" is right 0 times by construction.

    A step counts as correct when the prior's offer (with the page's own controls as the presence check) is exactly
    the action the person took next."""
    steps = fires = correct = blocked = 0
    for t in trajectories:
        prev, page = ARRIVE, None
        for st in t["steps"]:
            if st.get("page_id") != page:
                prev, page = ARRIVE, st.get("page_id")
            key = action_key(st["kind"], st["role"], st["name"])
            steps += 1
            controls = st.get("controls")
            hit = lookup(prior, st["page"], prev, on_page(controls) if controls is not None else None)
            raw = lookup_unfiltered(prior, st["page"], prev)
            if raw is not None and is_risky([_step(raw)]):
                blocked += 1
            if hit is not None:
                fires += 1
                correct += action_key("click", hit[1]["role"], hit[1]["name"]) == key
            prev = key
    return {"steps": steps, "fires": fires, "correct": correct, "baseline_correct": 0,
            "accuracy": round(correct / steps, 4) if steps else 0.0,
            "coverage": round(fires / steps, 4) if steps else 0.0,
            "precision_when_offered": round(correct / fires, 4) if fires else 0.0,
            "risky_top1_blocked": blocked}


def lookup_unfiltered(prior: dict | None, pt: str, prev: str) -> dict | None:
    """The raw top-1 click for a context, before the safety filter (for reporting what the filter blocks)."""
    for ctx in (_ctx(pt, prev), _ctx(pt, ANY)):
        found = _contexts(prior).get(ctx)
        if found and found.get("next"):
            return found["next"][0]
    return None


# --- converter: Mind2Web (https://github.com/OSU-NLP-Group/Mind2Web, data CC BY 4.0) --------------------------------
_REPR = re.compile(r"^\s*\[(?P<label>[^\]]*)\]\s*(?P<name>.*?)\s*->\s*(?P<op>[A-Z]+)(?::.*)?$", re.S)


def parse_action_repr(text: str) -> tuple[str, str, str] | None:
    """'[button]  Search -> CLICK' -> ('button', 'Search', 'CLICK'). The value after 'OP:' is dropped, never kept."""
    m = _REPR.match(text or "")
    if not m:
        return None
    return m.group("label").strip(), m.group("name").strip(), m.group("op").strip()


def _jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a or b else 1.0


def from_mind2web(task: dict, *, keep_controls: bool = False) -> dict | None:
    """One Mind2Web task record (documented schema: website, action_reprs, actions[].operation/cleaned_html) ->
    an abstract trajectory. Typed and selected values, URLs and the task text are dropped here."""
    site = str(task.get("website") or "")
    reprs = task.get("action_reprs") or []
    actions = task.get("actions") or []
    if not site or not reprs:
        return None
    steps, page_id, before = [], 0, None
    for i, text in enumerate(reprs):
        parsed = parse_action_repr(text)
        if parsed is None:
            continue
        label, name, op_repr = parsed
        action = actions[i] if i < len(actions) and isinstance(actions[i], dict) else {}
        op = ((action.get("operation") or {}).get("op") or op_repr).upper()
        controls, h1 = controls_from_html(action.get("cleaned_html") or action.get("raw_html") or "")
        names = {(r, _norm_text(n)) for r, n in controls}
        if before is not None and _jaccard(names, before) < 0.5:
            page_id += 1  # a different page: the previous action led somewhere new
        before = names
        role = role_of(label)
        steps.append({"page": page_type(h1, controls), "page_id": page_id, "kind": _KINDS.get(op, "click"),
                      "role": role, "name": name[:80], **({"controls": controls} if keep_controls else {})})
    return {"site": site, "steps": steps} if steps else None
