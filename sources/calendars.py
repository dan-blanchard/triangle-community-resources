"""Programs' public calendars (data/calendars.json): a listing's next dates, and changes a person should look at.

A date goes on a card only when it's exactly what we expect: the program's usual event title, at a time that
agrees with the listing's hours, with nothing that day looking closed or cancelled. Anything else stays off the
card and goes to a person, who can tell what "moved to the gym" means. An event missing from a calendar never
hides or changes a listing, because plenty of programs run for years without anyone updating theirs."""
from __future__ import annotations

import datetime as dt
import re
import threading
import time
from dataclasses import dataclass

import icalendar
import recurring_ical_events
import requests

from . import common
from .events import days_since, when

DAYS_AHEAD = 60
QUIET_DAYS = 45  # how long a program can be missing from its calendar before someone looks: longer than a month's gap
MAX_BYTES = 5_000_000
MAX_SECONDS = 60  # for all the calendars together

CLOSED = "Calendars that say something is closed or cancelled (fix the listing, or add it to `ignore` in data/calendars.json)"
ODD = "Calendar events that aren't as usual: cancelled, moved, or at another time (check, then fix the listing and data/calendars.json)"
GONE = "Dates taken off a program's calendar (it may be cancelled, so check)"
QUIET = f"Programs missing from their own calendar for {QUIET_DAYS} days (check they still run)"

# Broad on purpose. A false alarm costs a look and a line in `ignore`; a miss sends someone out for nothing.
_TROUBLE = re.compile(r"\bclos(?:ed|es|ing|ure)\b|\bcancel|\bpostpon|\bsuspend|\breschedul|\bdelay|\bmoved to\b|\bwill not\b|\bwon['’]t\b|"
                      r"\bno (?:programs?|activities|services?|class(?:es)?|events?|meetings?)\b|\bnot (?:meeting|happening|open|available)\b", re.I)

# In a program's own event, this covers everything else there too: "Church closed, no food distribution".
_ALL = re.compile(r"\b(?:church|building|campus|center|we(?:['’]re| are)?) (?:is |will be )?clos|\ball (?:programs|activities|services)\b", re.I)


@dataclass
class Event:
    day: dt.date
    last: dt.date  # the same as `day` unless it runs for several
    time: str  # "Sat 08:30-14:00", "Mon 11:30" with no end time, or "Mon" for all day
    title: str
    text: str = ""
    cancelled: bool = False

    def __str__(self) -> str:
        """For the review issue, as code so that an @name or Markdown in the title does nothing."""
        return f"`{self.title[:100].replace('`', chr(39))}` on {when(self.day)}"

    def says(self, pattern: re.Pattern, ignore: re.Pattern) -> bool:
        return bool(pattern.search(ignore.sub("", f"{self.title}\n{self.text}")))

    def trouble(self, ignore: re.Pattern) -> bool:
        return self.cancelled or self.says(_TROUBLE, ignore)

    def days(self) -> set[dt.date]:
        return {self.day + dt.timedelta(days=n) for n in range((self.last - self.day).days + 1)}

    def about(self, p: dict) -> bool:
        return self.title.casefold() == p["event"].casefold() or bool(re.search(p["like"], self.title, re.I))

    def rules_out(self, p: dict, ignore: re.Pattern) -> bool:
        """Does it say "no food distribution today", even if it's an entry for something else, like a holiday?"""
        return self.says(re.compile(rf"\bno (?:\w+ )?(?:{p['like']})", re.I), ignore)

    def as_usual(self, p: dict, ignore: re.Pattern) -> bool:
        """Is this the program's normal event? "2nd Sat 08:30-14:00" in `times` also means the right week."""
        nth = ("1st", "2nd", "3rd", "4th", "5th")[(self.day.day - 1) // 7]
        return (self.title.casefold() == p["event"].casefold() and (self.time in p["times"] or f"{nth} {self.time}" in p["times"])
                and not self.trouble(ignore) and not self.rules_out(p, ignore))


@dataclass
class Feed:
    events: list[Event]
    until: dt.date | None = None  # set when the feed is full: it may list nothing from this day on


def fetch(url: str) -> bytes | None:
    """The calendar file, or None. A refusal gets one more try as a plain script, as in pages.py."""
    for ua in (common.UA, None):
        try:
            with requests.get(url, headers={"User-Agent": ua} if ua else None, timeout=15, stream=True) as r:
                body = b""
                for chunk in r.iter_content(65536):
                    body += chunk
                    if len(body) > MAX_BYTES:
                        return None
                if r.ok and b"BEGIN:VCALENDAR" in body[:1000]:
                    return body
        except requests.RequestException:
            pass
    return None


def fetch_all(cals: list[dict], today: dt.date) -> dict[str, Feed]:
    """{url: feed} for the calendars we could read. One that trickles in is left behind, not waited for."""
    feeds = {}

    def one(cal: dict) -> None:
        try:
            ics = fetch(cal["url"])
            feed = read(ics, today, cal.get("max_events")) if ics else None
            if feed:
                feeds[cal["url"]] = feed
        except Exception as ex:  # a malformed calendar is one we can't read
            print(f"  calendar {cal['url']}: {type(ex).__name__}: {ex}")

    threads = [threading.Thread(target=one, args=(c,), daemon=True) for c in cals]
    stop = time.monotonic() + MAX_SECONDS
    for t in threads:
        t.start()
    for t in threads:
        t.join(max(0, stop - time.monotonic()))
    return dict(feeds)


def _local(d: dt.date) -> dt.datetime:
    """A calendar's date or time as a local time. An all-day date starts at midnight."""
    if not isinstance(d, dt.datetime):
        return dt.datetime.combine(d, dt.time())
    return d.astimezone(common.TZ).replace(tzinfo=None) if d.tzinfo else d


def read(ics: bytes, today: dt.date, max_events: int | None = None) -> Feed | None:
    """The next DAYS_AHEAD days of a calendar. None if it's empty, which is more likely a fault than the truth."""
    cal = icalendar.Calendar.from_ical(ics)
    everything = cal.walk("VEVENT")
    if not everything:
        return None
    events = []
    for e in recurring_ical_events.of(cal).between(today, today + dt.timedelta(days=DAYS_AHEAD)):
        start, end = _local(e.start), _local(e.end)
        slot = f"{start:%a}"
        if isinstance(e.start, dt.datetime):
            slot += f" {start:%H:%M}" + (f"-{end:%H:%M}" if end > start else "")
        last = (end - dt.timedelta(microseconds=1)).date() if end > start else start.date()  # ending at midnight isn't another day
        events.append(Event(start.date(), last, slot, " ".join(str(e.get("SUMMARY") or "").split()), str(e.get("DESCRIPTION") or ""),
                            str(e.get("STATUS") or "").upper() == "CANCELLED"))
    full = max_events and len(everything) >= max_events
    return Feed(sorted(events, key=lambda ev: (ev.day, ev.time)), max(_local(e.start).date() for e in everything) if full else None)


def compare(cal: dict, old: dict, feed: Feed, today: dt.date) -> dict:
    """What to remember about a calendar: each program's days, and what a person should look at.

    `found` is [section, listing or None for the whole calendar, what, last day it matters or None]."""
    ignore = re.compile(cal.get("ignore", r"(?!)"), re.I)  # by default, matches nothing
    events = [ev for ev in feed.events if not ignore.search(ev.title)]
    everyone = [p for listed in cal["listings"].values() for p in listed]
    trouble = [ev for ev in events if ev.trouble(ignore) and not any(ev.about(p) for p in everyone)]
    closed = {day for ev in events if ev in trouble or ev.says(_ALL, ignore) for day in ev.days()}
    found = [[CLOSED, None, str(ev), ev.last.isoformat()] for ev in trouble]
    programs = {}
    for listing, listed in cal["listings"].items():
        programs[listing] = {}
        for p in listed:
            was = old.get("programs", {}).get(listing, {}).get(p["event"], {})
            mine = [(ev, ev.as_usual(p, ignore)) for ev in events if ev.about(p) or ev.rules_out(p, ignore)]
            programs[listing][p["event"]], notes = _program(p, was, mine, closed, feed.until, today)
            found += [[section, listing, what, day] for section, what, day in notes]
    return {"programs": programs, "found": found}


def _program(p: dict, was: dict, mine: list[tuple[Event, bool]], closed: set[dt.date], until: dt.date | None, today: dt.date) -> tuple[dict, list]:
    """One program's days: "on" the card, "off" it (not as usual, or closed), or "gone" from the calendar."""
    odd = [ev for ev, usual in mine if not usual]
    not_on = closed.union(*(ev.days() for ev in odd))
    days = {ev.day.isoformat(): "off" if ev.day in not_on else "on" for ev, _ in mine}
    same = {}  # a repeating one is reported once, with its dates
    for ev in odd:
        same.setdefault((ev.title, ev.time, ev.text, ev.cancelled), []).append(ev)
    notes = [(ODD, "; ".join([str(evs[0]), *(when(ev.day) for ev in evs[1:])]) + f" ({evs[0].time})", evs[-1].last.isoformat()) for evs in same.values()]

    gone = []
    for day, status in was.get("days", {}).items():
        d = dt.date.fromisoformat(day)
        if day in days or d <= today:  # some feeds drop today's event once it's over
            continue
        if status == "off" or d in not_on:
            days[day] = "off"
        elif until and d >= until:
            days[day] = status  # past the end of a full feed, so nothing has changed that we know of
        else:
            days[day] = "gone"
            gone.append(d)
    if gone:
        notes.append((GONE, f"{p['event']} on " + "; ".join(when(d) for d in sorted(gone)), max(gone).isoformat()))

    listed = any(ev.about(p) for ev, _ in mine)
    quiet = None if listed else was.get("quiet_since") or today.isoformat()
    if quiet and days_since(quiet, today) >= QUIET_DAYS:
        notes.append((QUIET, f"no {p['event']} listed since {when(dt.date.fromisoformat(quiet))}", None))
    return {"days": days, "not_on": sorted(d.isoformat() for d in not_on), "quiet_since": quiet, "seen": listed or was.get("seen", False)}, notes


def upcoming(cal: dict, saved: dict, listing: str, typed: list[dict]) -> list[dict]:
    """The dates for a listing's card: the calendar's if it's one we show (`show`) and it has ever listed the program,
    else the ones typed into the entry, without any the calendar rules out."""
    programs = saved["programs"].get(listing, {})
    shown = [(p["show"], programs[p["event"]]) for p in cal["listings"][listing] if "show" in p and p["event"] in programs]
    if any(seen["seen"] for _, seen in shown):
        return [{"date": day, "text": text} for text, seen in shown for day, status in seen["days"].items() if status == "on"]
    # A typed date doesn't say which program it's for, so one that's off takes it down: better a missing date than a wrong one.
    not_on = {day for seen in programs.values() for day in seen["not_on"]}
    return [x for x in typed if x["date"] not in not_on]
