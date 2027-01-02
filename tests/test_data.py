"""The hand-written data files: a typo in one of these drops or mislabels a listing."""
import datetime as dt
import json
import re
from pathlib import Path

import pytest

import build
from sources import common, curated

DATA = build.ROOT / "data"
CURATED = [(p.name, e) for p in sorted(curated.DIR.glob("*.json")) for e in json.loads(p.read_text())]
OVERRIDES = {k: v for k, v in json.loads(build.OVERRIDES.read_text()).items() if not k.startswith("_")}
FIELDS = {"name", "city", "categories", "org_type", "description", "address", "url", "phone", "hours", "access", "cost", "source_url", "checked",
          "notes", "region_wide", "formerly", "upcoming", "unconfirmed", "confirmed_by", "lat", "lon"}


def problems(e: dict) -> list[str]:
    """What's wrong with the fields an entry or a correction sets."""
    out = [f"unknown field {f}" for f in e if f not in FIELDS and not f.startswith("_")]
    if e.get("city", "Durham") not in common.CITIES:
        out.append(f"unknown town {e['city']}")
    out += [f"unknown category {c}" for c in e.get("categories", []) if c not in common.CATEGORIES]
    out += [f"unknown unconfirmed field {f}" for f in e.get("unconfirmed") or [] if f not in build.UNCONFIRMED]
    if e.get("cost") and e["cost"] not in build.COST_LABEL:
        out.append(f"unknown cost {e['cost']}")
    if e.get("org_type") and e["org_type"] not in build.ORG_TYPE_LABEL:
        out.append(f"unknown org_type {e['org_type']}")
    for d in [e.get("checked"), *(x["date"] for x in e.get("upcoming") or [])]:
        try:
            dt.date.fromisoformat(d or "2027-01-01")
        except ValueError:
            out.append(f"bad date {d}")
    if re.search(r"\b20\d\d-\d\d-\d\d\b", e.get("notes") or ""):
        out.append("date in notes that isn't written for readers")
    return out


def test_each_program_is_researched_once():
    """The build merges two entries for one program and shows only the first, so a fix to the second is lost."""
    entries = [build.normalize(e) for e in curated.collect()[0]]
    kept = {id(e) for e in build.dedupe(entries)}
    assert [f"{e['curated_file']}: {e['name']}" for e in entries if id(e) not in kept] == []


def test_researched_entries():
    bad = [f"{file}: {e.get('name')}: {p}" for file, e in CURATED for p in problems(e)]
    assert not bad, "\n".join(bad)


def test_corrections():
    bad = [f"{k}: {p}" for k, o in OVERRIDES.items() for p in problems(o)]
    bad += [f"{k}: `_why` is missing" for k, o in OVERRIDES.items() if not o.get("_why")]
    bad += [f"{k}: key should be Name|Town" for k in OVERRIDES if k.rsplit("|", 1)[-1] not in common.CITIES]
    assert not bad, "\n".join(bad)


def test_every_number_gets_a_call_link():
    """A phone number that isn't a link, or a link that dials something else, is useless to someone in crisis."""
    for name, phone in [(e["name"], e.get("phone") or "") for _, e in CURATED] + [(k, o.get("phone") or "") for k, o in OVERRIDES.items()]:
        html = str(build.phone_links(phone))
        linked = re.findall(r'href="tel:([^"]*)"', html)
        assert all(re.fullmatch(r"\+1[2-9]\d{2}[2-9]\d{6}|\d{3}", n) for n in linked), f"{name}: {phone}"
        assert len(linked) == len(re.findall(r"\(?\d{3}\)?[ .-]?\d{3}[ .-]?\d{4}|^\d{3}$", phone)), f"{name}: {phone}"


def test_recorded_quotes():
    for key, facts in json.loads(build.EVIDENCE.read_text()).items():
        assert facts and all(x["url"].startswith("http") and x["quote"].strip() for x in facts), key


def test_calendars():
    for cal in json.loads(build.CALENDARS.read_text()):
        assert set(cal) <= {"url", "page", "max_events", "ignore", "listings", "_why"} and cal["_why"] and cal["listings"], cal["url"]
        assert cal["url"].startswith("https://") and cal["page"].startswith("https://"), cal["url"]
        assert not cal["url"].startswith("https://calendar.google.com/"), "Google blocks bots from these"
        for listing, programs in cal["listings"].items():
            assert listing.rsplit("|", 1)[-1] in common.CITIES, listing
            for p in programs:
                assert set(p) <= {"event", "like", "times", "show"}, listing
                assert re.search(p["like"], p["event"], re.I), f"{listing}: `like` should match `event`"
                assert p["times"] and all(re.fullmatch(r"((1st|2nd|3rd|4th|5th) )?(Mon|Tue|Wed|Thu|Fri|Sat|Sun)( \d\d:\d\d(-\d\d:\d\d)?)?", t) for t in p["times"]), listing


def test_exclusions():
    for r in json.loads(build.EXCLUDE.read_text()):
        re.compile(r["pattern"])
        assert r.get("kind") in build.EXCLUDE_KINDS and r.get("reason"), r["pattern"]


@pytest.mark.parametrize("path", sorted(DATA.rglob("*.json")), ids=lambda p: str(p.relative_to(DATA)))
def test_valid_json(path: Path):
    json.loads(path.read_text())


def test_a_field_we_left_blank_stays_blank():
    ours = build.normalize({"name": "Free Pet Food", "city": "Durham", "phone": "(919) 555-0100", "hours": "", "cost": "", "curated_file": "pets.json"})
    listed = build.normalize({"name": "Free Pet Food", "city": "Durham", "phone": "(919) 555-0100", "hours": "Mon 9 am", "description": "free food", "source": "A list"})
    merged, = build.dedupe([ours, listed])
    assert (merged["hours"], merged["cost"], merged["sources"][-1]) == ("", "unknown", "A list")


def test_an_alias_beats_a_shared_website(monkeypatch, tmp_path):
    (tmp_path / "aliases.json").write_text('{"Org": "Org – Drop-in Center"}')
    monkeypatch.setattr(build, "ALIASES", tmp_path / "aliases.json")
    url = "https://org.example/"
    shelter, center, row = (build.normalize({"name": n, "city": "Durham", "url": url, **x}) for n, x in (
        ("Org – Men's Shelter", {"curated_file": "a.json"}), ("Org – Drop-in Center", {"curated_file": "a.json"}), ("Org", {"source": "A list"})))
    assert [e["sources"][-1] for e in build.dedupe([shelter, center, row])] == ["", "A list"]
