"""Cross-site handoffs: a message arrives on one site (a chat DM) and the person files it on another (an issue tracker).

Learned, not written (AGENTS.md §2b):
- The *routine* is mined from the person's own history: after a message from sender X, the same sequence of actions
  on the same other site, in >= 2 episodes.
- The *value provenance* is learned: a fill step's value becomes ``{{message.<field>}}`` only if, in every supporting
  episode, the value typed equals that field of the message that triggered the episode. Otherwise the value must be a
  constant across episodes, or the routine stops before that step (nothing is invented).

Hand-written on purpose: ``message_fields`` is perception (it reads a message the way a person would: first line,
the rest, ``Priority:`` / ``Label:`` lines), and ``is_commit`` holds back the final write (product invariant: Marble
pauses before any write; the person presses it).
"""
from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict
from urllib.parse import quote, urlsplit

from pydantic import BaseModel, Field

from .contracts import Episode, LearnedRoutine, PageEvent, Step, Suggestion, Target
from .routines import _segments, _step_from

# The owner's switch (one place): False = Merge fills the form and the person presses Create themselves (the pause
# before the write). True = Merge also presses Create; the person's Merge is then the consent to publish.
MERGE_CREATES = False
WINDOW_S = 900.0  # a filing that starts more than 15 minutes after the message is not about it
MIN_SUPPORT = 2
MSG = "{{message.%s}}"
_FIELD_LINE = re.compile(r"^\s*(priority|label|labels)\s*:\s*(.+?)\s*$", re.I)
_LABELLED = re.compile(r"^\s*(title|description|priority|label|labels)\s*:\s*(.*?)\s*$", re.I)
_COMMIT = re.compile(r"\b(create|submit|save|send|post|publish|file)\b", re.I)
_TEMPLATE = re.compile(r"\{\{message\.(\w+)\}\}")


# --- perception -----------------------------------------------------------------------------------------------------
def message_fields(text: str | None) -> dict[str, str]:
    """Two forms. Labelled: ``Title:`` / ``Description:`` (continues onto following unlabelled lines) / ``Priority:`` /
    ``Label:``. Plain: title = first non-empty line, description = the rest, plus optional Priority/Label lines."""
    lines = [ln.rstrip() for ln in (text or "").replace("\r", "").split("\n")]
    if any((m := _LABELLED.match(ln)) and m.group(1).lower() == "title" for ln in lines):
        out: dict[str, str] = {}
        cur = None
        for ln in lines:
            m = _LABELLED.match(ln)
            if m:
                cur = "label" if m.group(1).lower().startswith("label") else m.group(1).lower()
                out[cur] = m.group(2)
            elif cur == "description" and ln.strip():
                out[cur] = (out[cur] + "\n" + ln.strip()).strip()
        return {k: v.strip() for k, v in out.items() if v.strip()}
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        return {}
    out: dict[str, str] = {"title": lines[0].strip()}
    body: list[str] = []
    for ln in lines[1:]:
        m = _FIELD_LINE.match(ln)
        if m:
            out["label" if m.group(1).lower().startswith("label") else "priority"] = m.group(2)
        else:
            body.append(ln)
    desc = "\n".join(body).strip()
    if desc:
        out["description"] = desc
    return out


def parsed_cleanly(text: str | None) -> bool:
    """Perception: can ``message_fields`` read this without guessing? The labelled form, or a short first line (the
    title) followed by more lines. Anything else is what the LLM ladder's tier 1b is for."""
    lines = [ln.strip() for ln in (text or "").replace("\r", "").split("\n") if ln.strip()]
    if any((m := _LABELLED.match(ln)) and m.group(1).lower() == "title" for ln in lines):
        return True
    return len(lines) >= 2 and len(lines[0]) <= 80


def _norm(s: str | None) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("…", "")).strip().casefold()


def is_commit(step: Step) -> bool:
    t = step.target or Target()
    return step.kind in ("click", "submit") and t.role in ("button", "") and bool(_COMMIT.search(t.name or ""))


# --- the learned handoff --------------------------------------------------------------------------------------------
class Handoff(BaseModel):
    rule_id: str
    sender: str
    source_origin: str
    origin: str  # where the work is done
    start_url: str  # first page of the filing, e.g. https://linear.app/leash/team/LEA/active
    steps: list[Step]  # values may be {{message.<field>}}; the commit step is NOT here
    commit: Step | None = None  # the write the person presses themselves
    support: int
    evidence: list[str] = Field(default_factory=list)
    site_name: str = ""  # from the pages' own titles ("Issues - Linear" -> "Linear"); host name otherwise
    source_name: str = ""

    @property
    def workspace(self) -> str:
        parts = [p for p in urlsplit(self.start_url).path.split("/") if p]
        return parts[0] if parts else ""

    @property
    def site(self) -> str:
        return self.site_name or _site_name(self.origin)

    @property
    def source_site(self) -> str:
        return self.source_name or _site_name(self.source_origin)

    def routine(self) -> LearnedRoutine:
        trig = Step(kind="message", target=Target(role="message", name=self.sender))
        title = f"{self.source_site} issue from {self.sender} → {self.site} issue"
        return LearnedRoutine(rule_id=self.rule_id, origin=self.origin, title=title, trigger=[trig], steps=self.steps,
                              support=self.support, evidence=self.evidence, risky=True)


def _site_name(origin: str) -> str:
    host = (urlsplit(origin).hostname or "").removeprefix("www.").removeprefix("app.")
    return host.split(".")[0].capitalize() or "the other site"


def _title_site(titles: list[str]) -> str:
    """The app name most pages end their title with: "Issues - Linear", "Shaurya (DM) - Leash - Slack"."""
    names = Counter()
    for t in titles:
        last = re.split(r"\s+[-–—|·]\s+", (t or "").strip())[-1].strip() if t else ""
        if last and last != (t or "").strip() and 1 < len(last) <= 20 and re.fullmatch(r"[\w .]+", last):
            names[last] += 1
    return names.most_common(1)[0][0] if names else ""


def _hkey(t) -> tuple:
    """Like the routine key, but an option picked from a menu is one action whatever its name: provenance decides."""
    if t.kind == "click" and t.ev and t.ev.target and t.ev.target.role == "option":
        return ("click", "option", "*")
    return t.key


def _cases(events: list[PageEvent]) -> list[tuple[PageEvent, list[PageEvent]]]:
    evs = sorted(events, key=lambda e: e.ts)
    msgs = [e for e in evs if e.kind == "message" and e.value and e.target and e.target.name]
    out = []
    for i, m in enumerate(msgs):
        until = min(m.ts + WINDOW_S, msgs[i + 1].ts if i + 1 < len(msgs) else float("inf"))
        follow = [e for e in evs if m.ts < e.ts <= until and e.kind != "message" and e.origin != m.origin]
        if not follow:
            continue
        dest = Counter(e.origin for e in follow).most_common(1)[0][0]
        follow = [e for e in follow if e.origin == dest]
        # the filing ends at the first commit (the second issue filed in the same window is a different case)
        for j, e in enumerate(follow):
            if e.kind in ("click", "submit") and is_commit(Step(kind=e.kind, target=e.target)):
                follow = follow[:j + 1]
                break
        out.append((m, follow))
    return out


def _provenance(toks, msgs: list[PageEvent], kind: str) -> str | None:
    """The message field every episode's value equals, or None."""
    fields = [message_fields(m.value) for m in msgs]
    vals = [(t.value if kind == "input" else (t.ev.target.name if t.ev and t.ev.target else "")) for t in toks]
    for f in ("title", "description", "priority", "label"):
        if all(f in fs and v and _norm(v) == _norm(fs[f]) for fs, v in zip(fields, vals)):
            return f
    return None


def learn_handoffs(events: list[PageEvent]) -> list[Handoff]:
    groups: dict[tuple[str, str, str], list] = defaultdict(list)
    for m, follow in _cases(events):
        ep = Episode(id=f"msg-{m.ts:.3f}", tab_id=follow[0].tab_id, origin=follow[0].origin, started=follow[0].ts,
                     ended=follow[-1].ts, events=follow)
        toks = [t for seg in _segments(ep) for t in seg]
        if toks:
            groups[(m.target.name, m.origin, ep.origin)].append((m, ep, toks))
    out = []
    for (sender, src, dest), cases in sorted(groups.items()):
        seqs = Counter(tuple(_hkey(t) for t in toks) for _, _, toks in cases)
        seq, n = sorted(seqs.items(), key=lambda kv: (-kv[1], -len(kv[0]), repr(kv[0])))[0]
        if n < MIN_SUPPORT:
            continue
        good = [c for c in cases if tuple(_hkey(t) for t in c[2]) == seq]
        msgs = [m for m, _, _ in good]
        steps: list[Step] = []
        commit = None
        for j in range(len(seq)):
            toks = [c[2][j] for c in good]
            kind = toks[0].kind
            field = _provenance(toks, msgs, kind) if kind in ("input", "click") else None
            if kind == "input" and field:
                ev = toks[0].ev
                steps.append(Step(kind="input", target=ev.target if ev else None, value=MSG % field))
                continue
            if kind == "click" and field and toks[0].ev and toks[0].ev.target:
                steps.append(Step(kind="click", target=toks[0].ev.target.model_copy(update={"name": MSG % field})))
                continue
            step = _step_from(toks[0], toks)
            if step is None:
                break  # a value that is neither a message field nor a constant: don't invent it
            if is_commit(step):
                commit = step
                break
            steps.append(step)
        if not steps:
            continue
        start = good[-1][1].events[0].url
        rid = "ho_" + hashlib.sha1(repr([sender, src, dest, [s.model_dump() for s in steps]]).encode()).hexdigest()[:12]
        out.append(Handoff(rule_id=rid, sender=sender, source_origin=src, origin=dest, start_url=start, steps=steps,
                           commit=commit, support=len(good), evidence=[ep.id for _, ep, _ in good],
                           site_name=_title_site([e.title for _, ep, _ in good for e in ep.events]),
                           source_name=_title_site([m.title for m in msgs])))
    return out


# --- live ------------------------------------------------------------------------------------------------------------
def covers(h: Handoff, r: LearnedRoutine) -> bool:
    """A per-site routine that is only a slice of this handoff (same site, same targets): the handoff says it."""
    if r.origin != h.origin:
        return False
    names = {(s.target.name or "").casefold() for s in h.steps + ([h.commit] if h.commit else []) if s.target}
    for s in r.trigger + r.steps:
        if s.kind == "navigate":
            continue
        t = s.target or Target()
        if t.role != "option" and (t.name or "").casefold() not in names:
            return False
    return True


def topic(h: Handoff) -> str:
    return h.workspace.replace("-", " ").title() if h.workspace else h.site


def question(h: Handoff, sender: str) -> str:
    return f"{sender} has sent you an issue regarding {topic(h)}, do you want to create one in {h.site}?"


def explain_text(h: Handoff) -> str:
    return (f"You've turned {h.sender}'s {h.source_site} issues into {h.site} issues {h.support} times. "
            f"Values come from {h.sender}'s message.")


def filled_fields(h: Handoff, steps: list[Step]) -> int:
    """How many steps carry a value taken from the message (title, description, priority, label)."""
    n = 0
    for s in steps:
        if s.kind == "input" or (s.kind == "click" and s.target and s.target.role == "option"):
            n += 1
    return n


def fill(h: Handoff, fields: dict[str, str]) -> list[Step]:
    """Concrete steps for this message. A step whose field is absent is dropped, with the menu button just before it."""
    out: list[Step] = []
    for s in h.steps:
        src = (s.value or "") if s.kind == "input" else ((s.target.name if s.target else "") if s.kind == "click" else "")
        m = _TEMPLATE.fullmatch(src or "")
        if not m:
            out.append(s)
            continue
        v = fields.get(m.group(1))
        if not v:
            if out and out[-1].kind == "click" and not _TEMPLATE.search(out[-1].target.name if out[-1].target else ""):
                out.pop()  # the "Priority" button that opened the now-unneeded menu
            continue
        if s.kind == "input":
            out.append(s.model_copy(update={"value": v}))
        else:
            out.append(s.model_copy(update={"target": s.target.model_copy(update={"name": v})}))
    return out


def expects(handoffs: list[Handoff], event: PageEvent) -> bool:
    """A learned handoff is waiting for this sender on this site (only such messages may ever reach a model)."""
    return bool(event.kind == "message" and event.value and event.target) and any(
        h.sender.casefold() == event.target.name.casefold() and h.source_origin == event.origin for h in handoffs)


def suggest_handoff(handoffs: list[Handoff], event: PageEvent,
                    fields: dict[str, str] | None = None) -> tuple[Handoff, Suggestion] | None:
    if event.kind != "message" or not event.value or not event.target:
        return None
    fields = message_fields(event.value) if fields is None else fields
    if "title" not in fields:
        return None
    for h in handoffs:
        if h.sender.casefold() == event.target.name.casefold() and h.source_origin == event.origin:
            steps = fill(h, fields)
            conf = min(0.97, h.support / (h.support + 1.0))
            return h, Suggestion(routine=h.routine(), episode_id=f"msg-{event.ts:.3f}", confidence=round(conf, 4),
                                 question=question(h, event.target.name), steps=steps)
    return None


def prefill_url(h: Handoff, fields: dict[str, str]) -> str:
    """Fallback: Linear's issue-creation URL with title/description query params (inference, unverified live)."""
    base = f"{h.origin}/{h.workspace}/new" if h.workspace else f"{h.origin}/new"
    q = f"title={quote(fields.get('title', ''))}"
    if fields.get("description"):
        q += f"&description={quote(fields['description'])}"
    return f"{base}?{q}"


__all__ = ["Handoff", "message_fields", "learn_handoffs", "suggest_handoff", "fill", "question", "prefill_url",
           "is_commit"]
