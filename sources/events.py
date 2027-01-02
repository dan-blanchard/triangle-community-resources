"""Event dates: list the ones still to come, and find prose that promises a date already past."""
from __future__ import annotations

import calendar
import datetime as dt
import re

SHOW_NEXT = 4  # upcoming dates shown per listing


def when(day: dt.date) -> str:
    return f"{day:%a %b} {day.day}, {day.year}"


def days_since(iso: str, today: dt.date) -> int:
    return (today - dt.date.fromisoformat(iso)).days


_MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m} | {"spr": 5, "sum": 8, "fal": 11}  # not winter: it spans two years
_MONTH = (r"(?P<month>Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|"
          r"Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?|[Ss]pring|[Ss]ummer|[Ff]all)\b\.?")
_DATE = re.compile(rf"\b{_MONTH}(?: (?P<day>\d{{1,2}})(?!\d|:| ?[ap]\.?m))?(?:,? (?P<year>20\d\d))?")
_YEAR = re.compile(r"\b20\d\d\b")
_RANGE = re.compile(r"\s*(?:to|through|until|[-–])\s*")
# Words that make a date a promise about the future (or a list of event dates).
_AHEAD = re.compile(r"\b(?:upcoming|next|remaining|scheduled|lists?|listed|dates?|through|until|will|reopens?|"
                    r"expects? to|begins?|starts?|ends?|opens|deadline|due|expires?|closes|apply by|"
                    r"closed (?:some|on|until)|available in|including|starting|before)\b|\be\.g\.|\b20\d\d:", re.I)
# A month with no day ("May 2025") usually says when a source was published, so it only counts after these.
_UNTIL = re.compile(r"\b(?:through|until|by|(?:re)?opens? in|starts? in|begins? in)(?: (?:early|mid|late))?[ -]$", re.I)
# Dates that say when something was checked, published or last changed.
_BEHIND = re.compile(r"(?:\b(?:checked|updated|as of|since|dated|posted|article|story|guides?|lists?|page|ended|"
                     r"launched|moved|opened)[\s(:]*(?:in |on )?)$", re.I)
_ABBREV = "".join(rf"(?<!\b{re.escape(a)})" for a in (
    "e.g.", "St.", "Dr.", "Rd.", "N.", "S.", "E.", "W.", "Jan.", "Feb.", "Mar.", "Apr.", "Aug.", "Sept.", "Oct.",
    "Nov.", "Dec.", "Mon.", "Tue.", "Wed.", "Thu.", "Fri.", "Sat.", "Sun."))
_SENTENCE = re.compile(rf"(?<=[.!?;]){_ABBREV} +(?=[A-Z0-9])|\n")


def add_upcoming(e: dict, today: dt.date) -> bool:
    """Add an entry's `upcoming` dates that haven't passed to its notes.

    True if it has a date list but nothing left on it."""
    events = sorted(e.get("upcoming") or [], key=lambda x: x["date"])
    ahead = [x for x in events if dt.date.fromisoformat(x["date"]) >= today]
    if ahead:
        parts = []
        for x in ahead[:SHOW_NEXT]:
            day = when(dt.date.fromisoformat(x["date"]))
            parts.append(f"{day} ({x['text']})" if x.get("text") else day)
        e["notes"] = f"Upcoming: {'; '.join(parts)}. {e.get('notes') or ''}".strip()
    return bool(events) and not ahead


# "The 2027 schedule isn't posted yet": true when written, and worth looking for again later.
_NOT_YET = re.compile(r"(?:n['’]t|\bnot|\bno)\b[^.;]*\b(?:posted|announced|published|scheduled|set|listed)\b[^.;]*\b(?:yet|as of)\b"
                      r"|(?:n['’]t|\bnot) yet (?:been )?(?:posted|announced|published|scheduled|set|listed)\b", re.I)
LOOK_AGAIN_DAYS = 21


def look_again(e: dict, today: dt.date) -> list[str]:
    """Sentences saying something wasn't out yet, once the entry was last checked a few weeks ago."""
    if e.get("checked") and days_since(e["checked"], today) < LOOK_AGAIN_DAYS:
        return []
    return [s.strip() for f in ("description", "hours", "access", "notes")
            for s in _SENTENCE.split(e.get(f) or "") if _NOT_YET.search(s)]


def _last_day(m: re.Match, year: int) -> dt.date | None:
    month = _MONTHS[m["month"][:3].lower()]
    try:
        return dt.date(year, month, int(m["day"]) if m["day"] else calendar.monthrange(year, month)[1])
    except ValueError:
        return None


def expired_sentences(text: str, today: dt.date) -> list[str]:
    """Sentences that present a date as still to come when it has passed.

    A date without a year takes the nearest one after it in the sentence ("Nov 19 and Dec 17,
    2026"), else the nearest before ("2026: Feb 21, Jun 27"). With no year at all it's skipped,
    since it's probably a yearly season. A range counts as passed only when its end has."""
    out = []
    for sentence in _SENTENCE.split(text or ""):
        if not _AHEAD.search(sentence) or "outdated" in sentence:
            continue
        years = [(y.start(), int(y[0])) for y in _YEAR.finditer(sentence)]
        found = [m for m in _DATE.finditer(sentence) if m["day"] or m["year"]]
        for i, m in enumerate(found):
            before = sentence[:m.start()]
            if not years or _BEHIND.search(before) or not (m["day"] or _UNTIL.search(before)):
                continue
            if i + 1 < len(found) and _RANGE.fullmatch(sentence[m.end():found[i + 1].start()]):
                continue  # start of a range
            year = int(m["year"]) if m["year"] else next((y for at, y in years if at > m.start()), years[-1][1])
            day = _last_day(m, year)
            if day and day < today:
                out.append(sentence.strip())
                break
    return out


def expired(e: dict, today: dt.date) -> list[str]:
    return [s for f in ("description", "hours", "access", "notes") for s in expired_sentences(e.get(f, ""), today)]
