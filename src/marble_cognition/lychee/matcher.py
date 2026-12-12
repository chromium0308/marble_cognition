"""Lychee Recall: decide whether a Slack message is this task, and fill the ticket from past runs.

Pure and deterministic: no I/O, no LLM, no hard-coded component table. Everything about *how* a ticket field relates
to its source message is inferred from recorded runs (recipes) and generalised to the new message. Where the runs
disagree and the message does not explain the field, the result is an ``Ask``, never a guess. A value seen in a single
run is never promoted to a fill unless the message itself states it.

Known limitation (by design): when the component has to be asked, priority is inferred over *all* runs, so if every run
agrees it is filled as ``learned_constant`` before the person has chosen a component.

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

# The component options the Jira desk offers; appended to a component Ask after the ones learned from runs.
NO_LABELS = "(none)"  # last option of every labels Ask; the runtime may show it as "(no labels)". Answering it = empty labels
DESK_COMPONENTS = ("Checkout", "Search", "Accounts", "Payments", "Notifications")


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

    def missing(self, answers: dict[str, Any] | None = None) -> list[str]:
        """Names of asked fields that still have no answer. The write must not run while this is non-empty."""
        answers = answers or {}
        return [a.field for a in self.asks if answers.get(a.field) in (None, "", [], ())]

    def to_proposal(self, answers: dict[str, Any] | None = None) -> Proposal:
        """A ``file_ticket`` proposal. ``answers`` maps an ask's field to the chosen value (e.g. ``{"priority": "P1"}``)
        and is merged into the params; answers for fields that were not asked are ignored.

        Asked fields are never in the params until answered, and ``question`` is set while any are open (``None`` once
        all are answered). A proposal with ``question`` set is therefore *not executable*: the runtime must ask first,
        then call ``to_proposal(answers)`` for the previewable write. ``missing(answers)`` is the guard to check."""
        answers = answers or {}
        params: dict[str, str] = {name: _as_text(fill.value) for name, fill in self.fields.items()}
        open_fields = self.missing(answers)
        for a in self.asks:
            if a.field not in open_fields:
                ans = _as_text(answers[a.field])
                params[a.field] = "" if a.field == "labels" and ans == NO_LABELS else ans
        question = " ".join(a.question for a in self.asks if a.field in open_fields) or None
        return Proposal(
            action=Action(kind="file_ticket", params=params, label="File as SHOP bug"),
            confidence=self.confidence,
            rationale=self.headline,
            evidence=tuple(self.recipe_ids),
            question=question,
        )


def _as_text(v: Any) -> str:
    return ", ".join(map(str, v)) if isinstance(v, (list, tuple)) else str(v)


# --------------------------------------------------------------------------- is_task

# Specific signals: one is enough on its own.
_SPECIFIC = [
    r"doesn'?t work", r"does not work", r"does nothing", r"not working", r"stopped working", r"broken", r"crash\w*",
    r"greyed out", r"grayed out", r"\bregression\b", r"\bexception\b", r"\bblank (page|screen)\b", r"\bfreez\w+",
    r"\bhangs?\b", r"can'?t (click|log|sign|check|open|see|find)",
    # "<thing> missing" ending the clause or followed by a place ("toggle missing in settings"), not "is missing a reviewer"
    r"\bmissing(?=\s*(?:[.!,;:]|$)|\s+(?:in|from|on|after|since|when)\b)",
]
# Generic signals are common in chatter: two distinct ones, or one plus any other signal, or one plus a learned area word.
_GENERIC = [
    r"(?<!\bno )(?<!\bnot a )\bbugs?\b", r"\berrors?\b", r"\bfail(s|ed|ing|ure)?\b", r"\b[45]\d\d\b",
    r"\bsteps?(\s+to\s+reproduce)?\s*:|(?:^|\s)1\s*[.)]\s+\S",
]
_WEAK = [
    r"\b(chrome|firefox|safari|edge|ios|android|windows|macos|linux|mobile|desktop)\b", r"\bsince\b",
    r"\bafter (the |a )?[\w. ]*(release|update|deploy\w*|upgrade)\b", r"\bworked (yesterday|before|fine)\b",
    r"\bstuck\b", r"\bcan'?t\b", r"\bcannot\b", r"\bwon'?t\b", r"\bnot (loading|showing|saving)\b",
    r"\bused to\b", r"\bno longer\b", r"\bstays?\b", r"\bnothing happens\b",
]
_SPECIFIC_RE = [re.compile(p, re.I) for p in _SPECIFIC]
_GENERIC_RE = [re.compile(p, re.I) for p in _GENERIC]
_WEAK_RE = [re.compile(p, re.I) for p in _WEAK]


def is_task(message_text: str, model: "LearnedModel | None" = None) -> tuple[bool, str]:
    """Is this message a bug report (the task Lychee has learned) rather than chatter?

    A specific signal ("doesn't work", "crashes", "greyed out", ...) is enough. A generic word ("bug", "error", "steps",
    a 3-digit code) needs a second signal of any kind, or, when ``model`` is given, one of the area words learned from
    the recorded runs. Weak context alone (a browser name, "since", "can't") never is."""
    if not isinstance(message_text, str):
        return False, "not a text message"
    text = message_text.strip()
    if not text:
        return False, "empty message"

    def hits(rxs: list[re.Pattern]) -> list[str]:
        return sorted({m.group(0).strip().lower() for r in rxs if (m := r.search(text))})

    def shown(sigs: list[str]) -> str:
        return "Bug-report signals: " + ", ".join(f'"{x}"' for x in sigs[:4])

    specific, generic, weak = hits(_SPECIFIC_RE), hits(_GENERIC_RE), hits(_WEAK_RE)
    if specific:
        return True, shown(specific + generic + weak)
    if generic and (len(generic) >= 2 or weak):
        return True, shown(generic + weak)
    if generic and model is not None:
        known = set(model.token_components) | {t for ts in model.component_names.values() for t in ts}
        words = sorted(set(_tok(_description(text))) & known)
        if words:
            return True, shown(generic) + f' + known area "{words[0]}"'
    if generic or weak:
        return False, f'Only a weak signal ("{(generic + weak)[0]}"): not enough to call it a bug report'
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
    f = _get(r, "fields", {})
    return dict(f) if isinstance(f, dict) else {}


def _clean(recipes: Iterable[Any] | None) -> list[Any]:
    """Usable runs only: with recorded ``fields`` and a ``source.text``; duplicates by ``recipe_id`` count once."""
    out: list[Any] = []
    seen: set[str] = set()
    for r in recipes or []:
        if r is None or not _rfields(r) or not _text(r).strip():
            continue
        rid = _rid(r)
        if rid and rid in seen:
            continue
        seen.add(rid)
        out.append(r)
    return out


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
    label_cues: dict[str, dict[str, list[str]]]  # cue -> label -> supporting recipe ids (>= 2 runs, all runs with the cue)
    cue_runs: dict[str, list[tuple[str, tuple[str, ...]]]]  # cue -> [(recipe id, its labels not spelled out in its text)]
    priorities: dict[str, list[tuple[str, str]]]  # component -> [(recipe_id, priority)]
    all_priorities: list[tuple[str, str]]


def _labels(f: dict[str, Any]) -> list[str]:
    v = f.get("labels") or []
    if isinstance(v, str):
        v = [x for x in re.split(r"[,\s]+", v) if x]
    return [str(x).lower() for x in v]


def learn(recipes: Iterable[Any]) -> LearnedModel:
    """Infer, from recorded runs, how each ticket field relates to its source message."""
    recipes = _clean(recipes)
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

    # A label is tied to a cue phrase only if every run showing the cue carries it AND at least two runs show the cue:
    # one run is an anecdote, not a pattern. Labels spelled out in a run's own text (e.g. "firefox") are not cue labels.
    cues: dict[str, dict[str, list[str]]] = {}
    cue_runs: dict[str, list[tuple[str, tuple[str, ...]]]] = {}
    for cue, rx in _REGRESSION_CUES:
        with_cue = [r for r in recipes if rx.search(_description(_text(r)))]
        if not with_cue:
            continue
        per_run = []
        for r in with_cue:
            d = _description(_text(r))
            per_run.append((_rid(r), tuple(l for l in _labels(_rfields(r)) if not re.search(rf"\b{re.escape(l)}\b", d, re.I))))
        cue_runs[cue] = per_run
        if len(with_cue) >= 2:
            for l in vocab:
                holders = [rid for rid, ls in per_run if l in ls]
                if holders and len(holders) == len(with_cue):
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
        components=comps, label_vocab=dict(vocab), label_cues=cues, cue_runs=cue_runs, priorities=dict(prios), all_priorities=allp,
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
    learned = sorted(model.components)
    # the Jira desk offers more components than the runs have used; a new area needs an option that fits
    options = learned + [c for c in DESK_COMPONENTS if c not in model.components]
    counts = {c: model.components[c] for c in learned}
    return None, Ask("component", options, "Which component? " + ", ".join(options) + "?", counts)


def _pos(desc: str, label: str) -> int:
    m = re.search(rf"\b{re.escape(label)}\b", desc, re.I)
    return m.start() if m else 10**6


def _infer_labels(model: LearnedModel, text: str) -> tuple[Fill | None, Ask | None]:
    """Labels spelled out in the message are filled from it. A label tied to a cue phrase ("since the 2.4 release") is
    filled only when >= 2 runs show the cue and all of them carry the label. When the runs with the cue carry labels
    that are not settled that way (seen in one run, or the runs disagree), the whole field is an Ask: nothing is guessed,
    and the options are complete label strings (message labels + settled ones + one run's extras)."""
    desc = _description(text)
    base: list[str] = []
    ev: list[str] = []
    for l, ids in sorted(model.label_vocab.items(), key=lambda kv: (_pos(desc, kv[0]), kv[0])):
        if _pos(desc, l) < 10**6:
            base.append(l)
            ev += ids
    learned = False
    open_runs: list[tuple[str, ...]] = []  # per run with a triggered cue: its labels that are not settled
    for cue, rx in _REGRESSION_CUES:
        if not rx.search(desc):
            continue
        tied = model.label_cues.get(cue, {})
        for l, ids in tied.items():
            if l not in base:
                base.append(l)
                ev += ids
                learned = True
        for _, ls in model.cue_runs.get(cue, []):
            open_runs.append(tuple(l for l in ls if l not in tied and l not in base))
    if any(open_runs):
        # `base` may have grown from a later cue; strip anything it now covers
        sets = [tuple(l for l in ls if l not in base) for ls in open_runs]
        counts = Counter(", ".join(s) or "none" for s in sets)
        options: list[str] = []
        for s in sorted(set(sets), key=lambda s: (-sets.count(s), s)):
            full = ", ".join(base + list(s))
            if full and full not in options:
                options.append(full)
        if base and ", ".join(base) not in options:
            options.append(", ".join(base))
        n = len(sets)
        extras = {s for s in sets if s}  # the label sets some runs added on top of the settled ones
        if len(extras) == 1:
            extra = ", ".join(next(iter(extras)))
            had = sum(1 for s in sets if s)
            why = "Only one past run had this wording." if n == 1 else f"{had} of your {n} past runs with this wording had {'it' if ',' not in extra else 'them'}."
            question = f"Add label{'s' if ',' in extra else ''} '{extra}'? {why}"
            full = ", ".join(base + list(next(iter(extras))))
            if full in options:  # the proposed option first, the alternatives after it
                options.remove(full)
                options.insert(0, full)
        else:
            question = f"Which labels? Your {n} past runs with this wording disagree."
        options.append(NO_LABELS)
        return None, Ask("labels", options, question, dict(sorted(counts.items())))
    if not base:
        return None, None
    seen: list[str] = []
    for e in ev:
        if e not in seen:
            seen.append(e)
    return Fill(base, "learned_keyword" if learned else "from_message", seen), None


def _join_opts(opts: list[str]) -> str:
    return opts[0] if len(opts) == 1 else ", ".join(opts[:-1]) + " or " + opts[-1]


_PRIORITY_IN_TEXT = re.compile(r"(?<![\w-])P([1-4])(?![\w-])")


def _infer_priority(model: LearnedModel, component: str | None, text: str = "") -> tuple[Fill | None, Ask | None]:
    stated = sorted({m.group(0) for m in _PRIORITY_IN_TEXT.finditer(text)})
    if len(stated) == 1:
        return Fill(stated[0], "from_message", []), None
    pool = model.priorities.get(component) if component else None
    scope = component.lower() if pool and component else None
    if not pool:
        pool, scope = model.all_priorities, None
    if not pool:
        opts = ["P1", "P2", "P3", "P4"]
        return None, Ask("priority", opts, "P1, P2, P3 or P4? No past run recorded a priority.", {})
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
    if not isinstance(message, dict):
        return None
    text = message.get("text")
    recipes = _clean(recipes)
    if not recipes or not isinstance(text, str):
        return None
    model = model or learn(recipes)
    if not is_task(text, model)[0]:
        return None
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
    lab, lab_ask = _infer_labels(model, text)
    if lab:
        fields["labels"] = lab
    if lab_ask:
        asks.append(lab_ask)
    link = message.get("permalink") or message.get("link")
    if link:
        fields["link"] = Fill(str(link), "link", [])
    pf, pa = _infer_priority(model, str(comp_fill.value) if comp_fill else None, _description(text))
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
