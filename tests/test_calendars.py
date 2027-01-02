"""Programs' calendars: which dates reach a card, and which changes get reported."""
import datetime as dt
import json
import time

import pytest

import build
from sources import calendars

DAY_0 = dt.date(2027, 1, 2)
LISTING = "Pantry|Durham"
FOOD = {"event": "Food giveaway", "like": "food", "times": ["Mon 08:00-09:00"], "show": "food"}
CHOIR = ("20270112T130000Z", "20270112T140000Z", "Choir practice")


def ics(*events) -> bytes:
    """A calendar file from (start, end, title, extra line...)."""
    out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:test"]
    for n, (start, end, title, *extra) in enumerate(events):
        kind = ";VALUE=DATE" if len(start) == 8 else ""
        out += ["BEGIN:VEVENT", f"UID:{n}", "DTSTAMP:20270101T000000Z", f"DTSTART{kind}:{start}", f"DTEND{kind}:{end}", f"SUMMARY:{title}", *extra, "END:VEVENT"]
    return "\r\n".join([*out, "END:VCALENDAR", ""]).encode()


def food(day: str, title="Food giveaway", *extra, hour=13):
    return (f"202701{day}T{hour}0000Z", f"202701{day}T{hour + 1}0000Z", title, *extra)


class Calendar:
    """One calendar and its listings, checked day by day."""

    def __init__(self, path):
        self.state, self.path = {}, path
        self.setup({LISTING: [FOOD]})

    def setup(self, listings, **settings):
        self.path.write_text(json.dumps([{"url": "http://a.org/cal.ics", "page": "http://a.org/cal", "listings": listings, **settings}]))

    def check(self, day, *events, live=True, readable=True, names=(LISTING,), **fields):
        calendars.fetch = lambda url: ics(*events) if readable else None
        entries = [{"name": n.split("|")[0], "city": n.split("|")[1], "categories": ["Food"], "description": "", **fields} for n in names]
        review = build.Review()
        build.check_calendars(entries, self.state, DAY_0 + dt.timedelta(days=day), review, live)
        self.review = review.ordinary
        self.upcoming = [e.get("upcoming") or [] for e in entries]
        self.dates = [x["date"][5:] for x in self.upcoming[0]]
        return self


@pytest.fixture
def cal(tmp_path, monkeypatch):
    monkeypatch.setattr(build, "CALENDARS", tmp_path / "calendars.json")
    monkeypatch.setattr(calendars, "fetch", calendars.fetch)  # put back afterward
    return Calendar(build.CALENDARS)


@pytest.mark.parametrize("event, last, time", [
    (("20270111T130000Z", "20270111T140000Z", "x"), 11, "Mon 08:00-09:00"),
    (("20270112T010000Z", "20270112T020000Z", "x"), 11, "Mon 20:00-21:00"),
    (("20270111T113000", "20270111T113000", "x"), 11, "Mon 11:30"),
    (("20270111", "20270112", "x"), 11, "Mon"),
    (("20270111", "20270114", "x"), 13, "Mon"),
    (("20270111T000000", "20270112T000000", "x"), 11, "Mon 00:00-00:00"),
])
def test_event_times(event, last, time):
    [ev] = calendars.read(ics(event), DAY_0).events
    assert (ev.day.day, ev.last.day, ev.time) == (11, last, time)


def test_repeating_events_are_spelled_out():
    feed = calendars.read(ics(food("11", "Food", "RRULE:FREQ=WEEKLY;COUNT=3", "EXDATE:20270118T130000Z")), DAY_0)
    assert [ev.day.day for ev in feed.events] == [11, 25]


def test_dates_reach_the_card(cal):
    cal.check(0, food("11"), food("25"), CHOIR)
    assert cal.upcoming == [[{"date": "2027-01-11", "text": "food"}, {"date": "2027-01-25", "text": "food"}]] and not cal.review


def test_dates_stay_off_the_card_unless_the_calendar_is_kept_up(cal):
    cal.setup({LISTING: [{k: v for k, v in FOOD.items() if k != "show"}]})
    assert cal.check(0, food("11")).dates == []


@pytest.mark.parametrize("event", [
    *(food("11", title) for title in ("CANCELLED: Food giveaway", "No food today", "Food giveaway moved to Jan 12", "Food giveaway (rescheduled from Jan 9)",
                                      "Food giveaway volunteer training")),
    *(food("11", "Food giveaway", f"DESCRIPTION:{text}") for text in ("This week will be cancelled", "There will be no food giveaway this week", "Hi!\\nCANCELLED due to snow")),
    food("11", "Food giveaway", "STATUS:cancelled"), food("11", hour=15),
])
def test_anything_unusual_is_reported_and_kept_off_the_card(cal, event):
    cal.check(0, food("11"), food("25"))
    cal.check(1, event, food("25"))
    assert cal.dates == ["01-25"] and list(cal.review) == [calendars.ODD]


def test_ruled_out_by_an_entry_for_something_else(cal):
    cal.check(0, food("11"), food("25"), ("20270111", "20270112", "Holiday", "DESCRIPTION:No food giveaway today"))
    assert cal.dates == ["01-25"] and list(cal.review) == [calendars.ODD]


def test_cancelled_by_a_second_event_over_several_days(cal):
    cal.check(0, food("11"), food("25"), ("20270108", "20270115", "No food giveaway"))
    assert cal.dates == ["01-25"] and list(cal.review) == [calendars.ODD]


@pytest.mark.parametrize("title", ["Church closed", "Church closing at noon", "Thanksgiving - Closed", "Christmas break: church closure", "All activities canceled - snow", "No programs this week"])
def test_closures(cal, title):
    cal.check(0, food("11"), food("25"), ("20270110", "20270113", title))
    assert cal.dates == ["01-25"] and cal.review == {calendars.CLOSED: [f"Pantry (Durham): `{title}` on Sun Jan 10, 2027. http://a.org/cal"]}


def test_closure_in_another_events_description(cal):
    cal.check(0, food("11"), ("20270111", "20270112", "Staff day", "DESCRIPTION:All activities cancelled"))
    assert cal.dates == [] and list(cal.review) == [calendars.CLOSED]


@pytest.mark.parametrize("events", [
    [food("11", "Rent help"), ("20270111", "20270112", "Church closed, no food giveaway")],
    [food("11", "Rent help", "DESCRIPTION:Church closed\\, all activities cancelled"), food("11")],
], ids=["title", "description"])
def test_whole_place_closed_in_one_programs_event_covers_the_others(cal, events):
    cal.setup({LISTING: [{**FOOD, "event": "Rent help", "like": "rent"}, FOOD]})
    cal.check(0, *events)
    assert cal.dates == [] and list(cal.review) == [calendars.ODD]


def test_separate_changes_are_reported_separately(cal):
    cal.check(0, food("11", "Food giveaway", "DESCRIPTION:Cancelled"), food("18", "Food giveaway", "DESCRIPTION:Cancelled"),
              food("25", "Food giveaway", "DESCRIPTION:Moved to the gym"))
    assert [x.split(" on ")[1] for x in cal.review[calendars.ODD]] == [
        "Mon Jan 11, 2027; Mon Jan 18, 2027 (Mon 08:00-09:00). http://a.org/cal", "Mon Jan 25, 2027 (Mon 08:00-09:00). http://a.org/cal"]


def test_closure_ending_at_midnight(cal):
    assert cal.check(0, food("11"), ("20270110T000000", "20270111T000000", "Church closed")).dates == ["01-11"]


def test_ignored_wording(cal):
    cal.setup({LISTING: [FOOD]}, ignore="closed aa meeting|closed accounts")
    cal.check(0, food("11", "Food giveaway", "DESCRIPTION:No help with closed accounts"), food("11", "Closed AA meeting"))
    assert cal.dates == ["01-11"] and not cal.review


def test_one_program_off_leaves_the_others(cal):
    south = {**FOOD, "event": "Food giveaway - south", "like": "food.*south"}
    cal.setup({LISTING: [{**FOOD, "event": "Food giveaway - north", "like": "food.*north"}], "South|Durham": [south]})
    cal.check(0, food("11", "No food giveaway - north"), food("11", "Food giveaway - south"), names=(LISTING, "South|Durham"))
    assert [len(x) for x in cal.upcoming] == [0, 1] and len(cal.review[calendars.ODD]) == 1


def test_a_closure_is_reported_once_for_a_calendar_with_many_listings(cal):
    cal.setup({LISTING: [FOOD], "South|Durham": [FOOD]})
    cal.check(0, food("25"), ("20270111", "20270112", "Church closed"), names=(LISTING, "South|Durham"))
    assert cal.review == {calendars.CLOSED: ["Pantry (Durham) and 1 more: `Church closed` on Mon Jan 11, 2027. http://a.org/cal"]}


def test_titles_cannot_ping_or_break_the_issue(cal):
    cal.check(0, food("11", "No food`, ask @sam\\n::error::x"))
    assert "`No food', ask @sam ::error::x` on Mon Jan 11" in cal.review[calendars.ODD][0]


def test_week_of_the_month(cal):
    cal.setup({LISTING: [{**FOOD, "times": ["2nd Mon 08:00-09:00"]}]})
    cal.check(0, food("11"), food("18"))
    assert cal.dates == ["01-11"] and "Jan 18" in cal.review[calendars.ODD][0]


def test_date_taken_off_and_put_back(cal):
    cal.check(0, food("11"), food("25"))
    for day in (1, 8):
        cal.check(day, food("25"))
        assert cal.dates == ["01-25"] and cal.review == {calendars.GONE: ["Pantry (Durham): Food giveaway on Mon Jan 11, 2027. http://a.org/cal"]}
    assert not cal.check(8, food("11"), food("25")).review


def test_todays_event_can_drop_off_once_its_over(cal):
    cal.check(0, food("11"), food("25"))
    assert not cal.check(9, food("25")).review


def test_date_taken_off_a_repeating_event(cal):  # the feed itself has one event, in 2025
    weekly = ("20250804T080000", "20250804T090000", "Food giveaway", "RRULE:FREQ=WEEKLY")
    cal.check(0, weekly)
    assert "Jan 18" in cal.check(1, (*weekly, "EXDATE:20270118T080000")).review[calendars.GONE][0]


def test_dates_past_the_end_of_a_full_feed_are_kept(cal):
    cal.setup({LISTING: [FOOD]}, max_events=2)
    cal.check(0, food("11"), food("25"))
    cal.check(1, food("11"), CHOIR)
    assert cal.dates == ["01-11", "01-25"] and not cal.review
    cal.check(2, food("11"), ("20270120", "20270130", "Church closed"))
    assert cal.dates == ["01-11"]


def test_program_missing_for_weeks(cal):
    rent = {"event": "Rent help", "like": "rent", "times": ["Tue 08:00-09:00"]}
    cal.setup({LISTING: [FOOD, rent]})
    later = ("20270222T130000Z", "20270222T140000Z", "Food giveaway")
    assert not cal.check(0, later).review
    assert not cal.check(calendars.QUIET_DAYS - 1, later).review
    cal.check(calendars.QUIET_DAYS, later)
    assert cal.review == {calendars.QUIET: ["Pantry (Durham): no Rent help listed since Sat Jan 2, 2027. http://a.org/cal"]}


@pytest.mark.parametrize("trouble", [{"readable": False}, {}], ids=["refused", "empty"])
def test_unreadable(cal, trouble):
    typed = [{"date": "2027-01-18"}]
    cal.check(0, food("11"), food("25", "Food giveaway cancelled"))
    was = cal.review
    cal.check(1, **trouble, upcoming=typed)
    assert cal.dates == ["01-11"] and cal.review == was, "a bad morning changes nothing"
    cal.check(1 + build.WAIT_DAYS, **trouble, upcoming=typed)
    assert cal.dates == ["01-11"] and any("can't read" in k for k in cal.review) and calendars.ODD in cal.review
    cal.check(5, food("11"), upcoming=typed)
    assert cal.dates == ["01-11"] and not cal.review


def test_typed_dates_are_used_until_the_calendar_has_been_read(cal):
    typed = [{"date": "2027-01-11"}, {"date": "2027-01-25"}]
    assert cal.check(0, readable=False, upcoming=typed).dates == ["01-11", "01-25"]
    assert cal.check(1, food("11", "Food giveaway cancelled"), food("25"), upcoming=typed).dates == ["01-25"]


@pytest.mark.parametrize("event", [("20270111", "20270112", "Church closed"), ("20270111", "20270112", "Holiday", "DESCRIPTION:No food giveaway today")])
def test_typed_dates_the_calendar_rules_out(cal, event):
    typed = [{"date": "2027-01-11"}, {"date": "2027-01-25"}]
    assert cal.check(0, event, upcoming=typed).dates == ["01-25"] and len(cal.review) == 1
    assert cal.check(1, readable=False, upcoming=typed).dates == ["01-25"]


def test_typed_dates_dont_come_back_once_the_calendars_dates_have_passed(cal):
    cal.check(0, food("11"), CHOIR)
    assert cal.check(12, CHOIR, upcoming=[{"date": "2027-01-25"}]).dates == []


@pytest.mark.parametrize("later", [{"readable": False}, {}], ids=["unreadable", "deleted"])
def test_a_cancelled_date_never_comes_back(cal, later):
    typed = [{"date": "2027-01-11"}]
    cal.check(0, food("11", "Food giveaway cancelled"), CHOIR, upcoming=typed)
    for day in (1, 1 + build.WAIT_DAYS):
        assert cal.check(day, CHOIR, **later, upcoming=typed).dates == []


def test_not_live_repeats_what_we_last_saw(cal):
    cal.check(0, food("11"), food("25", "Food giveaway cancelled"))
    before, was = json.dumps(cal.state), cal.review
    cal.check(1, live=False)
    assert cal.dates == ["01-11"] and cal.review == was and json.dumps(cal.state) == before


def test_typed_dates_stay_when_the_calendar_has_never_listed_the_program(cal):
    cal.check(0, CHOIR, upcoming=[{"date": "2027-01-11"}])
    assert cal.dates == ["01-11"]
    cal.setup({LISTING: [{**FOOD, "event": "Food truck"}]})
    assert cal.check(1, live=False, upcoming=[{"date": "2027-01-11"}]).dates == ["01-11"]


def test_renamed_listing(cal):
    cal.check(0, food("11"), names=("New name|Durham",))
    assert "match no listing" in next(iter(cal.review)) and not cal.dates


def test_slow_calendar_is_left_behind(monkeypatch):
    monkeypatch.setattr(calendars, "MAX_SECONDS", 0.2)
    monkeypatch.setattr(calendars, "fetch", lambda url: time.sleep(5) if "slow" in url else ics(food("11")))
    started = time.monotonic()
    assert list(calendars.fetch_all([{"url": "slow"}, {"url": "quick"}], DAY_0)) == ["quick"] and time.monotonic() - started < 2
