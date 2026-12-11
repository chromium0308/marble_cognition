"""Find a promised payment date in free text, relative to the desk's simulated "today".

General rules, not fitted to the samples:
- Explicit day + month ("11 December", "Dec 11th", "Friday 11 Dec"), ISO ("2026-12-11"), numeric ("11/12", read
  day/month because the desk writes dates the British way; month/day ("12/31") only when day/month is impossible),
  dotted day.month ("11.12." or "11.12.2026").
- Day of month only ("on the 15th"): this month if not yet past, else next month.
- Weekdays ("this Friday", "by Friday", "Friday"): the next such day on or after today. "next Tuesday" is ambiguous
  (this coming Tuesday or the one after?), so it's resolved to next week's Tuesday and flagged as ambiguous.
- Relative words: "today", "tomorrow", "end of the week" (this Friday), "end of next week", "end of the month",
  "in N days/weeks".
- A month/day without a year that would be more than ~6 months in the past is taken as next year (e.g. "5 January"
  said in December). Anything else in the past stays in the past so the caller can ask.

Every match records the exact phrase it came from (for evidence) and any issues (weekday mismatch, ambiguity).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

__all__ = ["DateMatch", "find_dates", "next_business_day", "is_holiday", "fmt_short", "HOLIDAYS"]

MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4, "may": 5,
    "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
WEEKDAYS = {
    "mon": 0, "monday": 0, "tue": 1, "tues": 1, "tuesday": 1, "wed": 2, "wednesday": 2, "thu": 3, "thur": 3,
    "thurs": 3, "thursday": 3, "fri": 4, "friday": 4, "sat": 5, "saturday": 5, "sun": 6, "sunday": 6,
}
NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                "eight": 8, "nine": 9, "ten": 10, "fourteen": 14, "thirty": 30}
# UK desk assumption: follow-ups skip weekends and these England & Wales bank holidays around the desk's dates.
# Explicit for 2026-2027 (including substitute days when the holiday falls on a weekend). Outside that range only
# the fixed dates in FIXED_HOLIDAYS are skipped; moveable holidays (Easter, May, August) are out of scope.
HOLIDAYS: frozenset[date] = frozenset({
    date(2026, 1, 1),
    date(2026, 12, 25),  # Christmas Day (Fri)
    date(2026, 12, 26),  # Boxing Day (Sat)
    date(2026, 12, 28),  # Boxing Day substitute (Mon)
    date(2027, 1, 1),
    date(2027, 12, 25), date(2027, 12, 26),  # Sat, Sun
    date(2027, 12, 27), date(2027, 12, 28),  # substitutes (Mon, Tue)
})
HOLIDAY_YEARS = {2026, 2027}
FIXED_HOLIDAYS = {(12, 25), (12, 26), (1, 1)}


def is_holiday(d: date) -> bool:
    if d.year in HOLIDAY_YEARS:
        return d in HOLIDAYS
    return (d.month, d.day) in FIXED_HOLIDAYS

_MON = r"(?P<mon>" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?"
_WD = r"(?P<wd>" + "|".join(sorted(WEEKDAYS, key=len, reverse=True)) + r")\.?"
_DAY = r"(?P<day>[0-3]?\d)(?:st|nd|rd|th)?"
_YEAR = r"(?:,?\s+(?P<year>20\d\d))?"
_PRE = r"(?:(?:this|next|on|by|before|until)\s+)?"

RE_ISO = re.compile(r"\b(?P<year>20\d\d)-(?P<m>\d\d)-(?P<d>\d\d)\b")
RE_DAY_MON = re.compile(rf"\b(?:{_PRE}{_WD},?\s+)?(?:the\s+)?{_DAY}(?:\s+of)?\s+{_MON}{_YEAR}\b", re.I)
RE_MON_DAY = re.compile(rf"\b(?:{_PRE}{_WD},?\s+)?{_MON}\s+(?:the\s+)?{_DAY}\b{_YEAR}", re.I)
RE_NUMERIC = re.compile(r"(?<![\d/])(?P<a>[0-3]?\d)/(?P<b>[0-3]?\d)(?:/(?P<year>(?:20)?\d\d))?(?![\d/])")
# German/European style day.month: "11.12." or "11.12.2026" (a trailing dot or year is required, so "1.20" isn't one)
RE_DOTTED = re.compile(r"(?<![\d.])(?P<d>[0-3]?\d)\.(?P<m>[01]?\d)\.(?:(?P<year>20\d\d)(?![\d.])|(?![\d]))")
RE_ORDINAL = re.compile(r"\b(?:on|by|before|until|for)\s+the\s+(?P<day>[0-3]?\d)(?:st|nd|rd|th)\b", re.I)
# Bare weekdays: full names (plus unambiguous abbreviations) only, so "it sat in our inbox" isn't Saturday.
_WD_BARE = [w for w in WEEKDAYS if len(w) > 4 or w in ("tues", "thurs", "fri")]
RE_WEEKDAY = re.compile(rf"\b(?P<pre>this|next|on|by|before|until|coming)?\s*(?P<wd2>"
                        + "|".join(sorted(_WD_BARE, key=len, reverse=True)) + r")\b", re.I)
RE_RELATIVE = re.compile(
    r"\b(?P<rel>today|tomorrow|end of (?:the |this )?week|end of next week|end of (?:the |this )?month|"
    r"close of business|eod|cob)\b", re.I)
RE_IN_N = re.compile(r"\b(?:in|within)\s+(?P<n>\d+|" + "|".join(NUMBER_WORDS) + r")\s+(?P<unit>days?|weeks?)\b",
                     re.I)


@dataclass
class DateMatch:
    date: date
    phrase: str  # exact text it came from
    start: int
    issues: list[str] = field(default_factory=list)  # human-readable reasons to doubt it
    explicit: bool = True  # names a calendar date (vs a weekday / relative word)


def fmt_short(d: date) -> str:
    """'Mon 14 Dec' (cross-platform, no %-d)."""
    return f"{d.strftime('%a')} {d.day} {d.strftime('%b')}"


def next_business_day(d: date) -> date:
    n = d + timedelta(days=1)
    while n.weekday() >= 5 or is_holiday(n):
        n += timedelta(days=1)
    return n


def _safe_date(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _infer_year(m: int, d: int, today: date) -> date | None:
    cand = _safe_date(today.year, m, d)
    if cand is None:
        return None
    if (today - cand).days > 183:  # "5 January" said in December means next January
        cand = _safe_date(today.year + 1, m, d) or cand
    return cand


def _check_weekday(m: re.Match, dt: date, issues: list[str]) -> None:
    wd = m.groupdict().get("wd")
    if wd:
        want = WEEKDAYS[wd.lower().rstrip(".")]
        if dt.weekday() != want:
            issues.append(f"weekday mismatch: '{wd}' but {dt.day} {dt.strftime('%B')} is a {dt.strftime('%A')}")


def find_dates(text: str, today: date | str) -> list[DateMatch]:
    """Every date mentioned in ``text``, resolved relative to ``today`` (a ``date`` or ISO "YYYY-MM-DD" string).

    Returns ``DateMatch`` objects in text order. Each has ``date``, the exact ``phrase`` it came from, its ``start``
    offset, ``issues`` (reasons to doubt it: weekday mismatch, day/month ambiguity, "next <weekday>") and
    ``explicit`` (True for a calendar date, False for weekdays/relative words). Overlapping weaker matches are
    dropped (e.g. "Friday" inside "Friday 11 Dec"). Past dates are returned too; callers decide what to do with them.
    Pure function, no I/O: safe to reuse for parsing a person's typed answers.
    """
    if isinstance(today, str):
        today = date.fromisoformat(today)
    found: list[DateMatch] = []
    taken: list[tuple[int, int]] = []

    def add(m: re.Match, dt: date | None, issues: list[str] | None = None, explicit: bool = True) -> None:
        if dt is None:
            return
        s, e = m.span()
        if any(s < te and ts < e for ts, te in taken):
            return
        taken.append((s, e))
        found.append(DateMatch(dt, m.group(0).strip(), s, issues or [], explicit))

    for m in RE_ISO.finditer(text):
        add(m, _safe_date(int(m["year"]), int(m["m"]), int(m["d"])))

    for rx in (RE_DAY_MON, RE_MON_DAY):
        for m in rx.finditer(text):
            mon = MONTHS[m["mon"].lower().rstrip(".")]
            day = int(m["day"])
            dt = _safe_date(int(m["year"]), mon, day) if m["year"] else _infer_year(mon, day, today)
            issues: list[str] = []
            if dt is not None:
                _check_weekday(m, dt, issues)
            add(m, dt, issues)

    for m in RE_NUMERIC.finditer(text):
        a, b = int(m["a"]), int(m["b"])
        y = m["year"]
        year = (2000 + int(y) if len(y) == 2 else int(y)) if y else None

        def mk(d: int, mo: int) -> date | None:
            return _safe_date(year, mo, d) if year else _infer_year(mo, d, today)

        dm, md = mk(a, b), mk(b, a)
        issues = []
        if dm is not None and md is not None and dm != md:
            dt = dm  # British desk: day/month
            if dt < today <= md:
                dt = md
            issues.append(f"'{m.group(0)}' could be {fmt_short(dm)} or {fmt_short(md)}")
        else:
            dt = dm or md
        add(m, dt, issues)

    for m in RE_DOTTED.finditer(text):
        d, mo = int(m["d"]), int(m["m"])
        add(m, _safe_date(int(m["year"]), mo, d) if m["year"] else _infer_year(mo, d, today))

    for m in RE_ORDINAL.finditer(text):
        day = int(m["day"])
        dt = _safe_date(today.year, today.month, day)
        if dt is None or dt < today:
            nm = date(today.year + (today.month == 12), today.month % 12 + 1, 1)
            dt = _safe_date(nm.year, nm.month, day)
        add(m, dt)

    for m in RE_RELATIVE.finditer(text):
        rel = m["rel"].lower()
        friday = today + timedelta(days=(4 - today.weekday()) % 7)
        if rel in ("today", "close of business", "eod", "cob"):
            dt = today
        elif rel == "tomorrow":
            dt = today + timedelta(days=1)
        elif rel == "end of next week":
            dt = friday + timedelta(days=7)
        elif "month" in rel:
            nm = date(today.year + (today.month == 12), today.month % 12 + 1, 1)
            dt = nm - timedelta(days=1)
        else:
            dt = friday
        add(m, dt, explicit=False)

    for m in RE_IN_N.finditer(text):
        n = m["n"].lower()
        k = int(n) if n.isdigit() else NUMBER_WORDS[n]
        days = k * 7 if m["unit"].lower().startswith("week") else k
        add(m, today + timedelta(days=days), explicit=False)

    for m in RE_WEEKDAY.finditer(text):
        wd = WEEKDAYS[m["wd2"].lower()]
        pre = (m["pre"] or "").lower()
        ahead = (wd - today.weekday()) % 7
        dt = today + timedelta(days=ahead)
        issues = []
        if pre == "next":
            # "next Tuesday": UK usage leans to next week's Tuesday, but people also mean this coming one.
            alt = dt if ahead else dt + timedelta(days=7)
            dt = today + timedelta(days=ahead + 7) if ahead else today + timedelta(days=7)
            if alt != dt:
                issues.append(f"'next {m['wd2']}' could be {fmt_short(alt)} or {fmt_short(dt)}")
        add(m, dt, issues, explicit=False)

    found.sort(key=lambda x: x.start)
    return found
