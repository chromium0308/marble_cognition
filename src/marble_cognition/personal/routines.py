"""Marble Personal learner (part B): the owner's own episodes -> routines, and a live episode -> a suggestion.

Offline and deterministic: no model, no network, same input -> same output. The app calls four module functions:

- ``learn(episodes)``: action sequences repeated in >= 2 episodes on one origin, split into a short ``trigger`` and the
  ``steps`` that follow.
- ``suggest(routines, live, now)``: the best routine whose trigger the live episode just did, with what is left to do.
- ``ambiguous(episodes)``: spots where one trigger is followed by different endings (the app asks which).
- ``is_risky(steps)``: sends, pays, deletes, publishes, submits, or handles credentials.

How it works, in short:
- An action is matched by ``kind + role + name`` (digits in names and paths are ignored, so "Issue 412" and
  "Issue 413" are the same action); selector and href only break ties or serve as the name when there is none.
- Repeated contiguous runs of actions (closed n-grams) seen in >= 2 episodes are candidates. The trigger is the
  shortest prefix that is reliably followed by the rest; steps stop where the person's own history diverges, where a
  value varies without being today's date, or where the target is not the same element each time.
- Values: identical across the evidence -> a constant; an ISO date equal to the day of the event -> ``"{{today}}"``;
  anything else is not invented, the routine stops before it. Secret fields are barriers: nothing is learned across
  them and their (absent) values never reach a Step. A redacted fragment navigation also starts a new run.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field

from .contracts import Episode, LearnedRoutine, PageEvent, Step, Suggestion, Target

MAX_PATTERN = 8  # longest run of actions mined
MIN_SUPPORT = 2
FOLLOW_SHARE = 0.7  # a step stays only if this share of the history that reached it did the same next
MIN_PRECISION = 0.5
MAX_EXTRA_LIVE = 2  # unrelated live actions tolerated between the trigger and the steps already done
TODAY_OFFSETS_H = (-8, -5, 0, 1, 2, 8)  # time zones within which a typed date still counts as "today"
TODAY = "{{today}}"

# --- risk ---------------------------------------------------------------------------------------------------------
_RISKY_NAME = re.compile(
    r"\b(send|reply|reply all|forward|submit|publish|post|tweet|share publicly|delete|remove|erase|destroy|"
    r"pay|pay now|payment|purchase|buy|buy now|checkout|check out|place (your )?order|confirm( order| purchase| payment)?|"
    r"approve|authori[sz]e|transfer|wire|donate|refund|charge|withdraw|"
    r"sign ?in|sign ?up|log ?in|unsubscribe|close account|deactivate)\b", re.I)
_RISKY_FIELD = re.compile(
    r"pass ?(word|code)|\botp\b|\bcvv\b|\bcvc\b|card ?(number|no)?\b|\biban\b|\bswift\b|\bssn\b|\bpin\b|account ?number|"
    r"routing ?number|\bamount\b|credential", re.I)
_MESSAGE_COMPOSER = re.compile(r"\b(message|composer?|chat editor)\b", re.I)
_LINKLIKE_OK = re.compile(r"^(payment|payments|orders?|posts?|sent|shares?)$", re.I)  # nav labels, not actions


def _words(s: str | None) -> str:
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", s or "")
    return re.sub(r"[_\-.\[\]]+", " ", s)


def _step_risky(step: Step) -> bool:
    # Form metadata cannot determine whether a submit is just a search or makes a write.
    if step.kind == "submit":
        return True
    t = step.target or Target()
    name = _words(t.name)
    field = name + " " + _words(t.selector)
    if step.kind == "key":
        key = (step.value or "").casefold()
        if key in {"ctrl+enter", "cmd+enter"}:
            return True
        if key == "enter" and t.role != "searchbox" and _MESSAGE_COMPOSER.search(field):
            return True
    if step.kind in ("input", "select") and _RISKY_FIELD.search(field):
        return True
    if step.kind in ("click", "key"):
        if t.role in ("link", "tab", "menuitem") and _LINKLIKE_OK.match(name.strip()):
            return False
        if _RISKY_NAME.search(name):
            return True
        if step.kind == "key" and _RISKY_FIELD.search(field):
            return True
    if step.kind == "navigate" and re.search(r"/(checkout|pay|payment|transfer|delete)\b", step.url or "", re.I):
        return True
    return False


def is_risky(steps: list[Step]) -> bool:
    """True if any step could send, pay, delete, publish, submit, or handle credentials."""
    return any(_step_risky(s) for s in steps)


# --- normalising actions --------------------------------------------------------------------------------------------
def _norm_text(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\d+", "#", (s or "").casefold())).strip()


def _path_of(url: str) -> str:
    rest = url.split("://", 1)[-1]
    path = "/" + rest.split("/", 1)[1] if "/" in rest else "/"
    return path.split("?", 1)[0].split("#", 1)[0]


def _path_key(url: str) -> str:
    segs = []
    for seg in _path_of(url).split("/"):
        if re.fullmatch(r"[0-9a-fA-F-]{8,}", seg) and re.search(r"\d", seg):
            seg = "{n}"
        segs.append(re.sub(r"\d+", "{n}", seg))
    return "/".join(segs)


def _target_key(t: Target | None) -> tuple[str, str]:
    t = t or Target()
    name = _norm_text(t.name)
    if name:
        return (t.role.casefold(), name)
    if t.selector:
        return (t.role.casefold(), "sel:" + _norm_text(t.selector))
    if t.href:
        return (t.role.casefold(), "href:" + _path_key(t.href))
    return (t.role.casefold(), "")


def _key(kind: str, target: Target | None, url: str | None, value: str | None) -> tuple:
    if kind == "navigate":
        return ("navigate", _path_key(url or ""))
    role, name = _target_key(target)
    if kind == "key":
        return ("key", (value or "").casefold(), role, name)
    return (kind, role, name)


def _looks_secret_target(t: Target | None) -> bool:
    if t is None or t.role in ("button", "link", "tab", "menuitem"):
        return False
    return bool(re.search(r"pass ?(word|code)|\botp\b|\bcvv\b|\bcvc\b|\bcard\b|\biban\b|\bssn\b|\bpin\b",
                          _words(t.name) + " " + _words(t.selector), re.I))


def _iso_today(value: str | None, ts: float) -> bool:
    """A typed ISO date (YYYY-MM-DD) equal to the event's own day, in any time zone from UTC-8 to UTC+8."""
    if not value or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        return False
    base = datetime.fromtimestamp(ts, tz=timezone.utc)
    return value.strip() in {(base + timedelta(hours=h)).date().isoformat() for h in TODAY_OFFSETS_H}


@dataclass(frozen=True)
class Tok:
    key: tuple
    ident: tuple  # the concrete action: key + exact name + value
    kind: str
    ev: PageEvent | None
    ep: str
    value: str | None  # constant candidate ({{today}} already applied); None for secret / empty


def _tok(ev: PageEvent, ep: str) -> Tok:
    value = ev.value if ev.kind in ("input", "select") else (ev.key if ev.kind == "key" else None)
    if ev.kind in ("input", "select") and _iso_today(value, ev.ts):
        value = TODAY
    key = _key(ev.kind, ev.target, ev.url, value)
    name = (ev.target.name if ev.target else "").casefold()
    sel = (ev.target.selector if ev.target else "") if not name else ""
    ident = (key, name, sel, value, ev.url if ev.kind == "navigate" else "")
    return Tok(key, ident, ev.kind, ev, ep, value)


def _segments(ep: Episode, *, keep_trailing_barrier: bool = False) -> list[list[Tok]]:
    """Split at redacted navigation and secret fields, and collapse repeated edits of the same field."""
    events = sorted(ep.events, key=lambda e: e.ts)  # stable for equal timestamps
    runs: list[list[Tok]] = [[]]
    for ev in events:
        if ev.kind == "message":
            continue  # someone else's message is not the person's action (cross-site handoffs: handoff.py)
        opaque = ev.kind == "navigate" and ev.opaque_navigation
        secret = ev.kind in ("input", "select") and (ev.value_class == "secret" or _looks_secret_target(ev.target))
        if opaque or secret:
            if runs[-1]:
                runs.append([])
            continue
        tok = _tok(ev, ep.id)
        run = runs[-1]
        if run and run[-1].key == tok.key and tok.kind in ("input", "select", "navigate"):
            run[-1] = tok  # the person edited the same field again: the last value counts
            continue
        run.append(tok)
    return runs if keep_trailing_barrier else [r for r in runs if r]


def _corpus(episodes: list[Episode]) -> dict[str, list[tuple[Episode, list[list[Tok]]]]]:
    out: dict[str, list[tuple[Episode, list[list[Tok]]]]] = defaultdict(list)
    for ep in sorted(episodes, key=lambda e: (e.started, e.id)):
        segs = _segments(ep)
        if segs:
            out[ep.origin].append((ep, segs))
    return dict(out)


# --- mining ---------------------------------------------------------------------------------------------------------
def _occurrences(pattern: tuple, items) -> list[tuple[Episode, list[Tok], int]]:
    n, out = len(pattern), []
    for ep, segs in items:
        for seg in segs:
            keys = [t.key for t in seg]
            for i in range(len(seg) - n + 1):
                if tuple(keys[i:i + n]) == pattern:
                    out.append((ep, seg, i))
    return out


def _closed_patterns(items, min_support: int = MIN_SUPPORT) -> dict[tuple, set[str]]:
    grams: dict[tuple, set[str]] = defaultdict(set)
    for ep, segs in items:
        for seg in segs:
            keys = [t.key for t in seg]
            for n in range(2, MAX_PATTERN + 1):
                for i in range(len(keys) - n + 1):
                    grams[tuple(keys[i:i + n])].add(ep.id)
    grams = {g: s for g, s in grams.items() if len(s) >= min_support}
    closed = {}
    for g, s in grams.items():
        if len(g) < MAX_PATTERN and any(len(grams.get(g2, ())) == len(s) for g2 in _extensions(g, grams)):
            continue
        closed[g] = s
    return closed


def _extensions(g: tuple, grams: dict[tuple, set[str]]):
    # all known one-step extensions of g (left or right); the dict is small, scanning is fine at hackathon scale
    for h in grams:
        if len(h) == len(g) + 1 and (h[:-1] == g or h[1:] == g):
            yield h


def _step_from(tok: Tok, occ_toks: list[Tok]) -> Step | None:
    """The Step for an action, or None when it is not the same concrete action each time."""
    first = occ_toks[0]
    ev = first.ev
    if ev is None:
        return None
    if tok.kind == "navigate":
        urls = {t.ev.url for t in occ_toks if t.ev}
        return Step(kind="navigate", url=sorted(urls)[0]) if len(urls) == 1 else None
    names = {(t.ev.target.name if t.ev.target else "").casefold() for t in occ_toks if t.ev}
    sels = {(t.ev.target.selector if t.ev.target else "") for t in occ_toks if t.ev}
    hrefs = {(t.ev.target.href if t.ev.target else "") for t in occ_toks if t.ev}
    if len(names) > 1 or (not next(iter(names)) and len(sels) > 1 and len(hrefs) > 1):
        return None
    counts = Counter((t.ev.target.model_dump_json() if t.ev.target else "") for t in occ_toks if t.ev)
    best = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
    target = Target.model_validate_json(best) if best else None
    values = {t.value for t in occ_toks}
    if tok.kind in ("input", "select"):
        if len(values) != 1 or None in values or "" in values:
            return None
        return Step(kind=tok.kind, target=target, value=next(iter(values)))
    if tok.kind == "key":
        return Step(kind="key", target=target, value=next(iter(values)) if len(values) == 1 else None)
    return Step(kind=tok.kind, target=target)


def _trigger_step(tok: Tok, occ_toks: list[Tok]) -> Step:
    step = _step_from(tok, occ_toks)
    if step is not None:
        return step
    ev = occ_toks[0].ev
    if tok.kind == "navigate":
        return Step(kind="navigate", url=(ev.origin + _path_key(ev.url)) if ev else None)
    return Step(kind=tok.kind, target=ev.target if ev else None)  # type: ignore[arg-type]


def _follow_stats(prefix: tuple, items):
    """Next-action identities after every occurrence of this key prefix (ignoring ends of episodes)."""
    keys_next: Counter = Counter()
    idents: Counter = Counter()
    eps_with_next: set[str] = set()
    for ep, seg, i in _occurrences(prefix, items):
        j = i + len(prefix)
        if j < len(seg):
            keys_next[seg[j].key] += 1
            idents[seg[j].ident] += 1
            eps_with_next.add(ep.id)
    return keys_next, idents, eps_with_next


def _build(pattern: tuple, items, min_support: int = MIN_SUPPORT) -> LearnedRoutine | None:
    n = len(pattern)
    occs = _occurrences(pattern, items)
    for k in range(1, n):
        keys_next, _, _ = _follow_stats(pattern[:k], items)
        total = sum(keys_next.values())
        precision = keys_next[pattern[k]] / total if total else 0.0
        if precision < FOLLOW_SHARE and k < n - 1:
            continue
        if precision < MIN_PRECISION:
            continue
        steps: list[Step] = []
        for j in range(k, n):
            toks = [seg[i + j] for _, seg, i in occs]
            step = _step_from(toks[0], toks)
            if step is None:
                break
            _, idents, _ = _follow_stats(pattern[:j], items)
            if not idents or idents[toks[0].ident] / sum(idents.values()) < FOLLOW_SHARE:
                break
            steps.append(step)
        if not steps:
            continue
        return _finish(pattern[:k + len(steps)], k, steps, items, min_support)
    return None


def _finish(pattern: tuple, k: int, steps: list[Step], items, min_support: int = MIN_SUPPORT) -> LearnedRoutine | None:
    occs = _occurrences(pattern, items)
    # the support of the (possibly shortened) routine: episodes that did the same steps with the same values
    want = [_ident_of_step(s, pattern[k + j]) for j, s in enumerate(steps)]
    good: dict[str, Episode] = {}
    for ep, seg, i in occs:
        if all(_ident_matches(seg[i + k + j], want[j]) for j in range(len(steps))):
            good.setdefault(ep.id, ep)
    if len(good) < min_support:
        return None
    origin = next(iter(good.values())).origin
    trig_toks = [[seg[i + j] for ep, seg, i in occs if ep.id in good] for j in range(k)]
    trigger = [_trigger_step(t[0], t) for t in trig_toks]
    evidence = [e.id for e in sorted(good.values(), key=lambda e: (e.started, e.id))]
    return LearnedRoutine(rule_id=_rule_id(origin, trigger, steps), origin=origin, title=_title(trigger, steps),
                          trigger=trigger, steps=steps, support=len(good), evidence=evidence,
                          risky=is_risky(steps))


def _ident_of_step(step: Step, key: tuple):
    return (key, step.value)


def _ident_matches(tok: Tok, want) -> bool:
    key, value = want
    return tok.key == key and (value is None or tok.value == value)


def _rule_id(origin: str, trigger: list[Step], steps: list[Step]) -> str:
    def one(s: Step):
        return [s.kind, list(_key(s.kind, s.target, s.url, s.value)), s.value, s.url if s.kind == "navigate" else None]

    blob = repr([origin, [one(s) for s in trigger], [one(s) for s in steps]])
    return "rt_" + hashlib.sha1(blob.encode()).hexdigest()[:12]


# --- words ----------------------------------------------------------------------------------------------------------
def _label(t: Target | None) -> str:
    t = t or Target()
    return t.name or t.selector or t.role or "item"


def _phrase(s: Step, fill: str | None = None) -> str:
    v = s.value
    if v == TODAY:
        v = "today's date" if fill is None else fill
        q = v
    else:
        q = f"'{v}'" if v else ""
    if s.kind == "navigate":
        return "open " + (_path_of(s.url or "").replace("{n}", "…") or "the page")
    if s.kind == "click":
        return f"click '{_label(s.target)}'"
    if s.kind == "submit":
        return f"submit '{_label(s.target)}'"
    if s.kind == "key":
        return f"press {s.value or 'a key'}"
    if s.kind == "select":
        return f"choose {q} in '{_label(s.target)}'" if q else f"choose in '{_label(s.target)}'"
    return f"type {q} in '{_label(s.target)}'" if q else f"type in '{_label(s.target)}'"


def _phrases(steps: list[Step], fill: str | None = None, cap: int = 3) -> str:
    ps = [_phrase(s, fill) for s in steps]
    if len(ps) > cap:
        ps = ps[:cap - 1] + [f"{len(ps) - cap + 1} more steps"]
    return ps[0] if len(ps) == 1 else ", ".join(ps[:-1]) + " and " + ps[-1]


def _title(trigger: list[Step], steps: list[Step]) -> str:
    text = f"{_phrases(steps)} after you {_phrases(trigger, cap=2)}"
    text = text[0].upper() + text[1:]
    return text if len(text) <= 120 else text[:117].rstrip() + "..."


# --- learn ----------------------------------------------------------------------------------------------------------
def learn(episodes: list[Episode], min_support: int = MIN_SUPPORT) -> list[LearnedRoutine]:
    """Routines the person repeated in >= ``min_support`` (default 2) episodes on one origin. Stable order and rule_ids.

    ``min_support=1`` is only for the person's explicit "do it now" (Option+L): it also returns what was seen once."""
    min_support = max(1, int(min_support))
    found: dict[str, LearnedRoutine] = {}
    for origin in sorted(corpus := _corpus(episodes)):
        items = corpus[origin]
        patterns = _closed_patterns(items, min_support)
        for pattern in sorted(patterns, key=lambda p: (-len(patterns[p]), -len(p), repr(p))):
            r = _build(pattern, items, min_support)
            if r is not None and (r.rule_id not in found or r.support > found[r.rule_id].support):
                found[r.rule_id] = r
    routines = _drop_contained(list(found.values()))
    return sorted(routines, key=lambda r: (-r.support, r.origin, r.title, r.rule_id))


def _seq(r: LearnedRoutine) -> tuple:
    return tuple(_key(s.kind, s.target, s.url, s.value) for s in r.trigger + r.steps)


def _drop_contained(routines: list[LearnedRoutine]) -> list[LearnedRoutine]:
    """A routine that is just a slice of a longer one with about as much support adds nothing."""
    keep = []
    for r in routines:
        a = _seq(r)
        covered = False
        for o in routines:
            b = _seq(o)
            if o is r or o.origin != r.origin or len(b) <= len(a) or o.support < 0.6 * r.support:
                continue
            if any(b[i:i + len(a)] == a for i in range(len(b) - len(a) + 1)):
                covered = True
                break
        if not covered:
            keep.append(r)
    return keep


# --- ambiguous ------------------------------------------------------------------------------------------------------
class Branch(BaseModel):
    """One trigger followed by different endings."""

    origin: str
    trigger: list[Step]
    options: list[list[Step]]
    counts: list[int]
    evidence: list[str] = Field(default_factory=list)
    question: str = ""


def _ending_step(tok: Tok) -> Step | None:
    ev = tok.ev
    if ev is None:
        return None
    if tok.kind == "navigate":
        return Step(kind="navigate", url=ev.url)
    if tok.kind in ("input", "select"):
        return Step(kind=tok.kind, target=ev.target, value=tok.value)
    if tok.kind == "key":
        return Step(kind="key", target=ev.target, value=ev.key)
    return Step(kind=tok.kind, target=ev.target)


def ambiguous(episodes: list[Episode]) -> list[Branch]:
    """Triggers seen in >= 2 episodes that are followed by >= 2 different endings."""
    out: list[Branch] = []
    for origin, items in sorted(_corpus(episodes).items()):
        by_trigger: dict[tuple, list[tuple[Episode, Tok, Tok, Tok | None]]] = defaultdict(list)
        for ep, segs in items:
            for seg in segs:
                for i in range(len(seg) - 1):
                    prev = seg[i - 1] if i > 0 else None
                    by_trigger[seg[i].key].append((ep, seg[i], seg[i + 1], prev))
        for tkey in sorted(by_trigger, key=repr):
            occ = by_trigger[tkey]
            if len({o[0].id for o in occ}) < MIN_SUPPORT:
                continue
            endings: dict[tuple, dict] = {}
            input_counts: Counter = Counter((o[2].key, o[2].value) for o in occ if o[2].kind == "input")
            for ep, trig, nxt, prev in occ:
                if nxt.kind == "input" and (nxt.value in (None, "") or input_counts[(nxt.key, nxt.value)] < 2):
                    continue  # free text is not a choice
                step = _ending_step(nxt)
                if step is None:
                    continue
                ident = (nxt.key, nxt.value)
                slot = endings.setdefault(ident, {"step": step, "eps": set(), "ctx": set()})
                slot["eps"].add(ep.id)
                slot["ctx"].add(prev.key if prev else None)
            if len(endings) < 2:
                continue
            if _explained_by_context(occ, endings):
                continue
            ordered = sorted(endings.items(), key=lambda kv: (-len(kv[1]["eps"]), repr(kv[0])))
            first_tok = next(o[1] for o in occ)
            trig_toks = [o[1] for o in occ if o[1].key == tkey]
            trigger = [_trigger_step(first_tok, trig_toks)]
            starts = {e.id: (e.started, e.id) for e, _ in items}
            ev_ids = sorted({i for _, v in ordered for i in v["eps"]}, key=lambda i: starts[i])
            out.append(Branch(
                origin=origin, trigger=trigger, options=[[v["step"]] for _, v in ordered],
                counts=[len(v["eps"]) for _, v in ordered], evidence=ev_ids,
                question=f"After you {_phrases(trigger)} you pick different things. Which should I do?"))
    return out


def _explained_by_context(occ, endings) -> bool:
    """If what came just before always decides the ending, it is a habit, not a choice."""
    ctx_ends: dict[tuple | None, set] = defaultdict(set)
    for ep, trig, nxt, prev in occ:
        ident = (nxt.key, nxt.value)
        if ident in endings:
            ctx_ends[prev.key if prev else None].add(ident)
    return len(ctx_ends) >= 2 and None not in ctx_ends and all(len(v) == 1 for v in ctx_ends.values())


# --- suggest --------------------------------------------------------------------------------------------------------
def _step_tok_key(s: Step) -> tuple:
    return _key(s.kind, s.target, s.url, s.value)


def _tok_exact(tok: Tok, step: Step) -> float:
    """1.0 when the element matches fully, a little less when only role and name agree."""
    if step.target is None or tok.ev is None or tok.ev.target is None:
        return 1.0
    a, b = step.target, tok.ev.target
    same = (not a.selector or not b.selector or a.selector == b.selector) and \
           (not a.href or not b.href or a.href == b.href)
    return 1.0 if same else 0.9


def _fill(step: Step, now: float) -> Step:
    if step.value == TODAY:
        return step.model_copy(update={"value": datetime.fromtimestamp(now).date().isoformat()})
    return step


def _match(r: LearnedRoutine, live: list[Tok], now: float) -> tuple[float, list[Step]] | None:
    trig = [_step_tok_key(s) for s in r.trigger]
    m, L = len(trig), len(live)
    if not trig or not r.steps:
        return None
    for j in range(L - 1, -1, -1):  # latest alignment first
        if live[j].key != trig[-1]:
            continue
        full = j - m + 1 >= 0 and [t.key for t in live[j - m + 1:j + 1]] == trig
        if full:
            factor = sum(_tok_exact(live[j - m + 1 + q], r.trigger[q]) for q in range(m)) / m
        else:
            factor = 0.55  # only the last trigger action was seen: the episode started part-way
        p, extra = 0, 0  # steps the person already did after the trigger
        for t in live[j + 1:]:
            s = r.steps[p] if p < len(r.steps) else None
            same = s is not None and t.key == _step_tok_key(s) and (
                s.kind not in ("input", "select") or s.value is None or t.value == s.value)
            if same:
                p += 1
            else:
                extra += 1
        if extra > MAX_EXTRA_LIVE:
            continue
        remaining = r.steps[p:]
        if not remaining:
            return None
        n = max(r.support, MIN_SUPPORT)
        conf = (n / (n + 1.0)) * factor * (0.95 if m == 1 else 1.0) * (0.93 ** extra)
        return min(conf, 0.97), [_fill(s, now) for s in remaining]
    return None


def suggest(routines: list[LearnedRoutine], live: Episode, now: float) -> Suggestion | None:
    """The best routine the live episode just triggered, with only the steps still to do."""
    if live is None or not live.events:
        return None
    # Never match a stale trigger across a secret field or an opaque navigation.
    toks = _segments(live, keep_trailing_barrier=True)[-1]
    if not toks or toks[-1].ev is None:
        return None
    best: tuple[tuple, LearnedRoutine, float, list[Step]] | None = None
    for r in routines:
        if r.origin != live.origin:
            continue
        hit = _match(r, toks, now)
        if hit is None:
            continue
        conf, steps = hit
        rank = (round(conf, 6), len(r.trigger), r.support)
        if best is None or rank > best[0] or (rank == best[0] and r.rule_id < best[1].rule_id):
            best = (rank, r, conf, steps)
    if best is None:
        return None
    _, r, conf, steps = best
    since = "like last time" if r.support == 1 else f"like the last {r.support}"
    question = f"{_phrases(steps, fill=None)} {since}?"
    return Suggestion(routine=r, episode_id=live.id, confidence=round(conf, 4),
                      question=question[0].upper() + question[1:], steps=steps)


__all__ = ["learn", "suggest", "ambiguous", "is_risky", "Branch"]
