"""What ends up on a card: corrections, call links, and the notes about what we couldn't confirm."""
import datetime as dt
import re

import pytest

import build
from sources import events

TODAY = dt.date(2027, 1, 1)


def scraped(**fields):
    return {"name": "Example Church", "city": "Raleigh", "hours": "2nd Saturday", "address": "1 Old St", "phone": "919-555-0100",
            "access": "", "description": "Pantry", "notes": "", "categories": ["Food"]} | fields


CORRECTION = {"_if": {"hours": "2nd Saturday", "address": "1 Old St", "phone": "919-555-0100"}, "_why": "x",
              "hours": "1st Saturday 9 am", "address": "2 New St", "checked": "2027-01-01"}


def test_correction_applies_while_the_source_is_unchanged():
    e = scraped()
    assert build.apply_override(e, CORRECTION) == []
    assert (e["hours"], e["address"], e["checked"]) == ("1st Saturday 9 am", "2 New St", "2027-01-01")
    assert "unconfirmed" not in e and "_why" not in e


def test_only_the_field_the_source_changed_goes_back():
    e = scraped(hours="Every Friday")
    assert build.apply_override(e, CORRECTION) == ["hours"]
    assert (e["hours"], e["address"]) == ("Every Friday", "2 New St")
    assert build.confirm_note(e) == "We couldn't confirm the hours."


def test_a_changed_field_we_never_corrected_is_marked_too():
    e = scraped(phone="919-555-0199")
    assert build.apply_override(e, CORRECTION | {"unconfirmed": ["access"]}) == ["phone"]
    assert e["phone"] == "919-555-0199" and e["hours"] == "1st Saturday 9 am"
    assert build.confirm_note(e) == "We couldn't confirm the phone number or who can use it."


def test_source_that_adopts_our_correction_needs_no_warning():
    e = scraped(hours="1st  Saturday 9 am")
    assert build.apply_override(e, CORRECTION) == ["hours"]  # still listed for review, so the override gets trimmed
    assert build.confirm_note(e) == ""


def test_an_address_we_removed_never_comes_back():
    e = scraped(address="1 Old Street, Raleigh")
    assert build.apply_override(e, CORRECTION | {"address": ""}) == ["address"]
    assert e["address"] == ""


def test_our_note_is_in_doubt_when_the_hours_or_address_change():
    e = scraped(address="952 Church Rd")
    build.apply_override(e, CORRECTION | {"notes": "A temporary site during construction."})
    assert build.confirm_note(e) == "We couldn't confirm the address or the note."


def test_another_place_with_the_same_name_gets_none_of_the_correction():
    e = scraped(address="99 Elsewhere Ave", phone="919-555-0177")
    assert build.apply_override(e, CORRECTION | {"url": "https://example.org"}) == ["address", "phone"]
    assert e == scraped(address="99 Elsewhere Ave", phone="919-555-0177")
    assert build.confirm_note(e) == "Not confirmed with the program."


def test_a_removed_address_stays_out_even_then():
    e = scraped(address="99 Elsewhere Ave", phone="919-555-0177")
    build.apply_override(e, CORRECTION | {"address": ""})
    assert e["address"] == ""


@pytest.mark.parametrize("entry, note", [
    ({"curated_file": "x", "checked": "2026-11-10"}, ""),
    ({"checked": "2027-01-01"}, ""),
    ({}, "Not confirmed with the program."),
    ({"curated_file": "x", "unconfirmed": ["all"]}, "Not confirmed with the program."),
    ({"curated_file": "x", "unconfirmed": ["phone", "hours"]}, "We couldn't confirm the hours or the phone number."),
])
def test_confirm_note(entry, note):
    assert build.confirm_note(entry) == note


def test_card_source_names_whose_list_confirmed_it():
    e = {"source_links": [{"name": "County map", "url": "http://list.org"}], "checked": "2027-01-01", "confirmed_by": "End Hunger Durham's list"}
    assert "checked with End Hunger Durham's list Jan 2027" in build.render_sources(e).striptags()


@pytest.mark.parametrize("text, links", [
    ("988", ["988"]),
    ("(919) 555-0100", ["+19195550100"]),
    ("919-555-0100 ext. 4", ["+19195550100"]),
    ("1-800-555-0100", ["+18005550100"]),
    ("24/7 crisis line: 919-555-0100", ["+19195550100"]),
    ("919-555-0100 or 919-555-0101", ["+19195550100", "+19195550101"]),
    ("Call the front desk", []),
    ("+19195551234", ["+19195551234"]),
])
def test_call_links(text, links):
    html = build.phone_links(text)
    assert re.findall(r'href="tel:([^"]*)"', html) == links
    assert html.striptags() == text


@pytest.mark.parametrize("sentence, expired", [
    ("Registration ends December 15, 2026.", True),
    ("The application deadline is December 18, 2026.", True),
    ("The application deadline is January 18, 2027.", False),
    ("They held a plot open house on April 11, 2026.", False),
    ("Booking opens around December 20, 2026.", True),
    ("No food distribution through December 31, 2026.", True),
    ("No food distribution through January 31, 2027.", False),
    ("By appointment, through fall 2026.", True),
    ("By appointment, through spring 2027.", False),
    ("Launched in fall 2026.", False),
    ("Nobody loses coverage before December 1, 2026.", True),
    ("Mondays 5–7 pm starting February 1, 2027.", False),
])
def test_expired_dates(sentence, expired):
    assert bool(events.expired_sentences(sentence, TODAY)) is expired


@pytest.mark.parametrize("notes, checked, again", [
    ("The 2027 schedule isn't posted yet.", "2026-11-10", True),
    ("The 2027 schedule isn't posted yet.", "2026-12-31", False),
    ("The 2027 schedule is not yet posted.", "2026-11-10", True),
    ("Dates haven't yet been announced.", "2026-11-10", True),
    ("2027 dates weren't posted as of Dec 30, 2026", "2026-11-10", True),
    ("Hours aren't posted.", "2026-11-10", False),
    ("No ID needed yet.", "2026-11-10", False),
])
def test_look_again(notes, checked, again):
    assert bool(events.look_again({"notes": notes, "checked": checked}, TODAY)) is again
