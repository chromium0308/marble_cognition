"""Lychee Recall: decide whether a Slack message is this task, and fill the ticket from past runs.

Pure and deterministic: no I/O, no LLM, no hard-coded component table. Everything about *how* a ticket field relates
to its source message is inferred from recorded runs (recipes) and generalised to the new message. Where the runs
disagree and the message does not explain the field, the result is an ``Ask``, never a guess.

Recipes may be objects with attributes or plain dicts in the contract's JSON shape (``recipe_id``, ``source``,
``fields``, ``steps``, ``duration_ms``); see ``RecipeLike``.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from statistics import median
from typing import Any, Iterable, Protocol

from ..models import Action, Proposal

__all__ = ["Ask", "Fill", "LearnedModel", "Match", "RecipeLike", "is_task", "learn", "match"]

Message = dict[str, Any]


class RecipeLike(Protocol):
    """Minimal view of a Recipe (lane L2). A plain dict with the same keys works too."""

    recipe_id: str
    source: Any  # dict or object with ``text`` / ``permalink``
    fields: dict[str, Any]
    steps: list[Any]
    duration_ms: int


@dataclass
class Fill:
    value: Any
    how: str  # "from_message" | "learned_constant" | "learned_keyword" | "link"
    evidence: list[str] = field(default_factory=list)  # recipe ids


@dataclass
class Ask:
    field: str
    options: list[str]
    question: str
    counts: dict[str, int] = field(default_factory=dict)


@dataclass
class Match:
    recipe_ids: list[str]
    n_runs: int
    n_steps: int
    est_manual_s: float
    confidence: float
    fields: dict[str, Fill]
    asks: list[Ask]
    headline: str

    def to_proposal(self) -> Proposal:
        """A ``file_ticket`` proposal. When ``asks`` exist the action is still set, but ``question`` is too: the
        runtime must ask before offering the write, and merge the answers into the params."""
        params: dict[str, str] = {}
        for name, fill in self.fields.items():
            v = fill.value
            params[name] = ", ".join(map(str, v)) if isinstance(v, (list, tuple)) else str(v)
        question = " ".join(a.question for a in self.asks) or None
        return Proposal(
            action=Action(kind="file_ticket", params=params, label="File as SHOP bug"),
            confidence=self.confidence,
            rationale=self.headline,
            evidence=tuple(self.recipe_ids),
            question=question,
        )


# --------------------------------------------------------------------------- is_task

_STRONG = [
    r"doesn'?t work", r"does not work", r"does nothing", r"not working", r"stopped working",
    r"broken", r"\berrors?\b", r"crash\w*", r"\bfail(s|ed|ing|ure)?\b", r"greyed out", r"grayed out", r"\bmissing\b",
    r"\bsteps?\b", r"(?:^|\s)1\s*[.)]\s+\S", r"\bregression\b", r"\bbug\b", r"\bexception\b", r"\b[45]\d\d\b",
    r"\bblank (page|screen)\b", r"\bfreez\w+", r"\bhangs?\b", r"can'?t (click|log|sign|check|open|see|find)",
]
_WEAK = [
    r"\b(chrome|firefox|safari|edge|ios|android|windows|macos|linux|mobile|desktop)\b", r"\bsince\b",
    r"\bafter (the |a )?[\w. ]*(release|update|deploy\w*|upgrade)\b", r"\bworked (yesterday|before|fine)\b",
    r"\bstuck\b", r"\bcan'?t\b", r"\bcannot\b", r"\bwon'?t\b", r"\bnot (loading|showing|saving)\b",
    r"\bused to\b", r"\bno longer\b", r"\bstays?\b", r"\bnothing happens\b",
]
_STRONG_RE = [re.compile(p, re.I) for p in _STRONG]
_WEAK_RE = [re.compile(p, re.I) for p in _WEAK]


def is_task(message_text: str) -> tuple[bool, str]:
    """Is this message a bug report (the task Lychee has learned) rather than chatter?"""
    text = (message_text or "").strip()
    if not text:
        return False, "empty message"
    strong = sorted({m.group(0).strip().lower() for r in _STRONG_RE if (m := r.search(text))})
    weak = sorted({m.group(0).strip().lower() for r in _WEAK_RE if (m := r.search(text))})
    if strong or len(weak) >= 2:
        sig = (strong + weak)[:4]
        return True, "Bug-report signals: " + ", ".join(f'"{s}"' for s in sig)
    if weak:
        return False, f'Only a weak signal ("{weak[0]}"): not enough to call it a bug report'
    return False, "No bug-report signals (reads as chatter)"


# --------------------------------------------------------------------------- helpers

def _get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _rid(r: Any) -> str:
    return str(_get(r, "recipe_id", "") or "")


def _text(r: Any) -> str:
    return str(_get(_get(r, "source"), "text", "") or "")


def _rfields(r: Any) -> dict[str, Any]:
    return dict(_get(r, "fields", {}) or {})


_STOP = set(
    """the a an and or but for with from into onto that this these those there here then than when while where which who
    what why how not does doesn did doing done has have had was were are been being its our your their his her you they
    them she him can could should would will just also very still only any all some none per via out off over under again
    work works working doesnt dont didnt cant wont isnt arent wasnt button page click clicks clicked press open opens
    screen error errors broken bug issue problem since after before release update deploy deployment version steps step
    nothing happens happen stays stay shows show showing seems seem get gets got use using used user users on in at to
    of is it as by be we us me my if so no yes ok thanks please see yesterday today now new old""".split()
)
_REGRESSION_CUES = [
    ("since", re.compile(r"\bsince\b", re.I)),
    ("worked", re.compile(r"\bworked\s+(fine\s+|perfectly\s+)?(yesterday|before|last\s+\w+|until)\b|\bused to work\b", re.I)),
    ("after-release", re.compile(r"\bafter\s+(the\s+|a\s+)?[\w.\- ]{0,20}?(release|update|deploy\w*|upgrade)\b", re.I)),
    ("stopped", re.compile(r"\bstopped working\b|\bno longer\b", re.I)),
]
_STEPS_MARKER = re.compile(r"\bsteps?(\s+to\s+reproduce)?\s*:", re.I)
_NUM_ITEM = re.compile(r"(?:^|\s)(\d{1,2})\s*[.)]\s+")


def _tok(text: str) -> list[str]:
    out = []
    for t in re.findall(r"[a-z][a-z0-9]+", text.lower()):
        if len(t) > 4 and t.endswith("s") and not t.endswith("ss"):
            t = t[:-1]
        if len(t) >= 3 and t not in _STOP:
            out.append(t)
    return out


def _split_steps_section(text: str) -> tuple[str, str]:
    """(description, steps_text); steps_text is '' when the message has no steps."""
    m = _STEPS_MARKER.search(text)
    if m:
        return text[: m.start()], text[m.end():]
    m = re.search(r"(?:^|\s)1\s*[.)]\s+\S", text)
    if m:
        return text[: m.start()], text[m.start():]
    return text, ""


def _description(text: str) -> str:
    return _split_steps_section(text)[0]


def _parse_steps(text: str) -> list[str]:
    seg = _split_steps_section(text)[1]
    if not seg.strip():
        return []
    first = re.search(r"(?:^|\s)1\s*[.)]\s+", seg)
    if first:
        parts = _NUM_ITEM.split(seg[first.start():])  # ['', '1', 'a', '2', 'b', ...]
        items = parts[2::2]
    else:
        items = re.split(r"[;\n]+", seg)
    cleaned = [i.strip().strip(";,").strip().rstrip(".").strip() for i in items]
    return [i for i in cleaned if i]


_STEP_FORMATS = {
    "lines": lambda items: "\n".join(f"{i}. {s}" for i, s in enumerate(items, 1)),
    "inline": lambda items: " ".join(f"{i}) {s}" for i, s in enumerate(items, 1)),
    "semicolon": lambda items: "; ".join(items),
}

_REGRESSION_TRIM = [
    re.compile(r"\s*,?\s*\b(since|after)\s+(the\s+)?v?\d[\w.\-]*(\s+(release|update|deploy\w*|upgrade|version|build))?", re.I),
    re.compile(r"\s*,?\s*\b(since|after)\s+(the\s+)?(last|latest|this|that|today'?s|yesterday'?s)\s+(release|update|deploy\w*|upgrade)", re.I),
    re.compile(r"\s*,?\s*\bsince\s+(yesterday|today|this\s+morning|last\s+\w+|monday|tuesday|wednesday|thursday|friday)\b", re.I),
    re.compile(r"\s*,?\s*\bworked\s+(fine\s+)?(yesterday|before|last\s+\w+)\b", re.I),
]
MAX_SUMMARY = 80


def _first_clause(text: str) -> str:
    desc = _description(text).strip()
    desc = re.split(r"(?<=[.!?])\s+|\n", desc, maxsplit=1)[0]
    return desc.strip().rstrip(".!?:,;").strip()


def _trim_regression(s: str) -> str:
    for rx in _REGRESSION_TRIM:
        s = rx.sub("", s)
    return s.strip(" ,;-")


def _fit(s: str) -> str:
    s = (s[:1].upper() + s[1:]) if s else s
    if len(s) <= MAX_SUMMARY:
        return s
    return s[: MAX_SUMMARY - 1].rsplit(" ", 1)[0].rstrip(" ,;-") + "…"


_SUMMARY_TEMPLATES = {
    "first_clause_trimmed": lambda t: _fit(_trim_regression(_first_clause(t))),
    "first_clause": lambda t: _fit(_first_clause(t)),
}


# --------------------------------------------------------------------------- learn

@dataclass
class LearnedModel:
    recipe_ids: list[str]
    summary_template: str
    summary_evidence: list[str]
    steps_format: str
    steps_evidence: list[str]
    token_components: dict[str, dict[str, list[str]]]  # token -> component -> recipe ids
    component_names: dict[str, set[str]]  # component -> its own name tokens
    components: Counter
    label_vocab: dict[str, list[str]]  # label -> recipe ids
    label_cues: dict[str, dict[str, list[str]]]  # cue -> label -> supporting recipe ids
    priorities: dict[str, list[tuple[str, str]]]  # component -> [(recipe_id, priority)]
    all_priorities: list[tuple[str, str]]


def _labels(f: dict[str, Any]) -> list[str]:
    v = f.get("labels") or []
    if isinstance(v, str):
        v = [x for x in re.split(r"[,\s]+", v) if x]
    return [str(x).lower() for x in v]


def learn(recipes: Iterable[Any]) -> LearnedModel:
    """Infer, from recorded runs, how each ticket field relates to its source message."""
    recipes = list(recipes)
    ids = [_rid(r) for r in recipes]

    best_t, best_ids = "first_clause_trimmed", []
    for name, fn in _SUMMARY_TEMPLATES.items():
        ok = [_rid(r) for r in recipes if _rfields(r).get("summary") and fn(_text(r)) == str(_rfields(r)["summary"])]
        if len(ok) > len(best_ids):
            best_t, best_ids = name, ok

    best_f, best_fids = "lines", []
    for name, fn in _STEP_FORMATS.items():
        ok = []
        for r in recipes:
            items = _parse_steps(_text(r))
            if items and _rfields(r).get("steps") and fn(items) == str(_rfields(r)["steps"]):
                ok.append(_rid(r))
        if len(ok) > len(best_fids):
            best_f, best_fids = name, ok

    label_words = {l for r in recipes for l in _labels(_rfields(r))}
    tc: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    names: dict[str, set[str]] = {}
    comps: Counter = Counter()
    for r in recipes:
        comp = _rfields(r).get("component")
        if not comp:
            continue
        comp = str(comp)
        comps[comp] += 1
        names.setdefault(comp, set()).update(_tok(comp))
        for t in sorted(set(_tok(_description(_text(r)))) - label_words):
            tc[t][comp].append(_rid(r))

    vocab: dict[str, list[str]] = defaultdict(list)
    for r in recipes:
        for l in _labels(_rfields(r)):
            vocab[l].append(_rid(r))

    # a label is tied to a cue phrase if every run showing the cue carries the label (and it isn't just in the text)
    cues: dict[str, dict[str, list[str]]] = {}
    for cue, rx in _REGRESSION_CUES:
        with_cue = [r for r in recipes if rx.search(_description(_text(r)))]
        if not with_cue:
            continue
        for l in vocab:
            holders = [_rid(r) for r in with_cue if l in _labels(_rfields(r))]
            literal = all(re.search(rf"\b{re.escape(l)}\b", _description(_text(r)), re.I) for r in with_cue)
            if holders and len(holders) == len(with_cue) and not literal:
                cues.setdefault(cue, {})[l] = holders

    prios: dict[str, list[tuple[str, str]]] = defaultdict(list)
    allp: list[tuple[str, str]] = []
    for r in recipes:
        p = _rfields(r).get("priority")
        if p in (None, ""):
            continue
        allp.append((_rid(r), str(p)))
        prios[str(_rfields(r).get("component") or "")].append((_rid(r), str(p)))

    return LearnedModel(
        recipe_ids=ids, summary_template=best_t, summary_evidence=best_ids, steps_format=best_f,
        steps_evidence=best_fids, token_components={t: dict(c) for t, c in tc.items()}, component_names=names,
        components=comps, label_vocab=dict(vocab), label_cues=cues, priorities=dict(prios), all_priorities=allp,
    )


# --------------------------------------------------------------------------- fields

def _infer_component(model: LearnedModel, desc: str) -> tuple[Fill | None, Ask | None]:
    toks = set(_tok(desc))
    score: Counter = Counter()
    hits: dict[str, set[str]] = defaultdict(set)
    for t in toks:
        by_comp = model.token_components.get(t)
        if not by_comp:
            continue
        total_runs = len({rid for ids in by_comp.values() for rid in ids})
        strength = 1.0 if total_runs >= 2 else 0.5
        total = sum(len(v) for v in by_comp.values())
        for comp, ids in by_comp.items():
            w = len(ids) / total
            bonus = 3.0 if t in model.component_names.get(comp, ()) else 0.0
            score[comp] += w * (strength + bonus)
            hits[comp].update(ids)
    ranked = score.most_common()
    if ranked and ranked[0][1] >= 1.0 and (len(ranked) == 1 or ranked[0][1] > ranked[1][1]):
        comp = ranked[0][0]
        return Fill(comp, "learned_keyword", [rid for rid in model.recipe_ids if rid in hits[comp]]), None
    options = sorted(model.components)
    if not options:
        return None, None
    counts = {c: model.components[c] for c in options}
    return None, Ask("component", options, "Which component? " + ", ".join(options) + "?", counts)


def _pos(desc: str, label: str) -> int:
    m = re.search(rf"\b{re.escape(label)}\b", desc, re.I)
    return m.start() if m else 10**6


def _infer_labels(model: LearnedModel, text: str) -> Fill | None:
    desc = _description(text)
    out: list[str] = []
    ev: list[str] = []
    learned = False
    for l, ids in sorted(model.label_vocab.items(), key=lambda kv: (_pos(desc, kv[0]), kv[0])):
        if _pos(desc, l) < 10**6:
            out.append(l)
            ev += ids
    for cue, rx in _REGRESSION_CUES:
        if rx.search(desc):
            for l, ids in model.label_cues.get(cue, {}).items():
                if l not in out:
                    out.append(l)
                    ev += ids
                    learned = True
    if not out:
        return None
    seen: list[str] = []
    for e in ev:
        if e not in seen:
            seen.append(e)
    return Fill(out, "learned_keyword" if learned else "from_message", seen)


def _join_opts(opts: list[str]) -> str:
    return opts[0] if len(opts) == 1 else ", ".join(opts[:-1]) + " or " + opts[-1]


def _infer_priority(model: LearnedModel, component: str | None) -> tuple[Fill | None, Ask | None]:
    pool = model.priorities.get(component) if component else None
    scope = component.lower() if pool and component else None
    if not pool:
        pool, scope = model.all_priorities, None
    if not pool:
        return None, None
    counts = Counter(p for _, p in pool)
    n = len(pool)
    if len(counts) == 1 and n >= 2:
        return Fill(next(iter(counts)), "learned_constant", [rid for rid, _ in pool]), None
    options = sorted(set(counts) | {"P1", "P2"})
    noun = f"past {scope} bug" if scope else "past bug"
    if n == 1:
        q = f"{_join_opts(options)}? You have one {noun} on record ({next(iter(counts))})."
    else:
        split = "–".join(str(counts[k]) for k in sorted(counts, key=lambda k: (-counts[k], k)))
        q = f"{_join_opts(options)}? Your {n} {noun}s split {split}."
    return None, Ask("priority", options, q, dict(sorted(counts.items())))


# --------------------------------------------------------------------------- match

def _headline(n: int, steps: int, manual_s: float) -> str:
    minutes = max(1, int(manual_s / 60 + 0.5))
    return (f"Matched to {n} past run{'s' if n != 1 else ''} · {steps} step{'s' if steps != 1 else ''}"
            f" · about {minutes} min by hand")


def match(message: Message, recipes: Iterable[Any], model: LearnedModel | None = None) -> Match | None:
    """Recall: fill a ticket for ``message`` from past runs, or ``None`` if it isn't this task / nothing recorded."""
    recipes = list(recipes or [])
    message = message or {}
    text = str(message.get("text", "") or "")
    if not recipes or not is_task(text)[0]:
        return None
    model = model or learn(recipes)
    fields: dict[str, Fill] = {}
    asks: list[Ask] = []

    summary = _SUMMARY_TEMPLATES[model.summary_template](text)
    if summary:
        fields["summary"] = Fill(summary, "from_message", list(model.summary_evidence))
    items = _parse_steps(text)
    if items:
        fields["steps"] = Fill(_STEP_FORMATS[model.steps_format](items), "from_message", list(model.steps_evidence))

    comp_fill, comp_ask = _infer_component(model, _description(text))
    if comp_fill:
        fields["component"] = comp_fill
    if comp_ask:
        asks.append(comp_ask)
    lab = _infer_labels(model, text)
    if lab:
        fields["labels"] = lab
    link = message.get("permalink") or message.get("link")
    if link:
        fields["link"] = Fill(str(link), "link", [])
    pf, pa = _infer_priority(model, str(comp_fill.value) if comp_fill else None)
    if pf:
        fields["priority"] = pf
    if pa:
        asks.append(pa)

    n = len(recipes)
    n_steps = max(1, int(median([len(_get(r, "steps", []) or []) for r in recipes]) + 0.5))
    est = float(median([float(_get(r, "duration_ms", 0) or 0) for r in recipes])) / 1000.0
    conf = min(0.96, 0.82 + 0.025 * (n - 1)) - (0.12 if comp_ask else 0.0)
    return Match(
        recipe_ids=[_rid(r) for r in recipes], n_runs=n, n_steps=n_steps, est_manual_s=est,
        confidence=round(max(0.0, conf), 3), fields=fields, asks=asks, headline=_headline(n, n_steps, est),
    )
