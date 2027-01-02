"""build.check_pages: what gets reported, to whom, and after how many days."""
import datetime as dt
import json

import pytest

import build
from sources import pages

DAY_0 = dt.date(2027, 1, 1)
PANTRY, LINK, SOURCE = "http://a.org/p", "http://b.org/deep/page", "http://s.org/src"
QUOTE = "Mondays 9 am – noon"
GOOD = pages.Page("ok", PANTRY, pages.squash("Open Mondays 9 am - Noon!"))
CHANGED = pages.Page("ok", PANTRY, "changed")
BLOCKED = pages.Page("blocked")
DEAD = pages.Page("dead")


class Site:
    """Two listings and a pretend web, checked day by day."""

    def __init__(self, category="Food"):
        self.state, self.web, self.category = {}, {PANTRY: GOOD}, category

    def check(self, day, live=True, checked="2026-12-20"):
        self.pantry = {"name": "Pantry", "city": "Durham", "url": PANTRY, "curated_file": "x", "source_url": SOURCE, "checked": checked,
                       "categories": [self.category], "description": ""}
        self.scraped = {"name": "Scraped", "city": "Durham", "url": LINK, "source_url": "http://list.org/", "categories": ["Food"], "description": ""}
        review = build.Review()
        build.check_pages([self.pantry, self.scraped], self.state, DAY_0 + dt.timedelta(days=day), review, live)
        self.review, self.urgent = review.ordinary, review.urgent
        return self

    def reported(self, word):
        return [x for k, v in self.review.items() if word in k for x in v]


@pytest.fixture
def site(tmp_path, monkeypatch):
    evidence = tmp_path / "evidence.json"
    evidence.write_text(json.dumps({"Pantry|Durham": [{"url": PANTRY, "quote": QUOTE}]}))
    monkeypatch.setattr(build, "EVIDENCE", evidence)
    s = Site()
    monkeypatch.setattr(pages, "fetch_all", lambda urls: {u: s.web.get(u, pages.Page("ok", u, "some text")) for u in urls if u})
    return s


def test_healthy_site_is_quiet(site):
    site.check(0)
    assert site.review == {} and site.urgent == {} and site.pantry["link_warning"] == ""


def test_fact_for_no_listing_is_reported(site):
    build.EVIDENCE.write_text(json.dumps({"Gone|Durham": [{"url": PANTRY, "quote": "x"}]}))
    assert site.check(0).reported("match no listing") == ["Gone|Durham"]


def test_missing_fact_waits_three_days_in_a_row(site):
    site.web[PANTRY] = CHANGED
    site.check(1)
    site.web[PANTRY] = GOOD
    site.check(2)  # back again, so the count restarts
    site.web[PANTRY] = CHANGED
    for day in (3, 5):
        assert not site.check(day).pantry["link_warning"]
    site.check(6)
    assert "changed since" in site.pantry["link_warning"] and site.reported("Facts")


def test_missing_fact_stays_reported_until_it_is_back(site):
    site.web[PANTRY] = CHANGED
    site.check(0).check(3)
    site.web[PANTRY] = BLOCKED
    assert "changed since" in site.check(4).pantry["link_warning"]
    assert "changed since" in site.check(4, live=False).pantry["link_warning"]
    site.web[PANTRY] = GOOD
    assert not site.check(5).pantry["link_warning"] and not site.state["facts_reported"]


def test_one_miss_then_days_we_could_not_read_is_not_reported(site):
    site.web[PANTRY] = CHANGED
    site.check(0)
    site.web[PANTRY] = BLOCKED
    for day in (1, 2, 3, 4):
        site.check(day)
    assert not site.pantry["link_warning"] and not site.reported("Facts")


def test_page_with_no_text_is_not_a_missing_fact(site):
    site.web[PANTRY] = pages.Page("ok", PANTRY, "")
    site.check(0).check(5)
    assert not site.pantry["link_warning"] and not site.reported("Facts")


def test_dead_page_falls_back_to_the_home_page(site):
    site.web |= {LINK: DEAD, SOURCE: DEAD, "http://s.org/": DEAD}
    site.check(0)
    assert site.scraped["url"] == "http://b.org/" and not site.scraped["link_warning"]
    site.check(3)
    assert len(site.reported("Dead")) == 2 and any(LINK in x for x in site.reported("Dead"))
    assert "home page" in site.scraped["link_warning"] and not site.pantry["link_warning"]
    site.check(3, live=False)
    assert "home page" in site.scraped["link_warning"] and site.scraped["url"] == "http://b.org/"


def test_dead_site(site):
    site.web |= {LINK: DEAD, "http://b.org/": BLOCKED}
    site.check(0).check(3)
    assert "hasn't loaded" in site.scraped["link_warning"] and site.scraped["url"] == LINK


def test_several_builds_in_one_day_count_once(site):
    site.web[LINK] = DEAD
    for _ in range(5):
        site.check(0)
    assert not site.scraped["link_warning"]


def test_moved_link_is_reported_with_its_target(site):
    site.web[LINK] = pages.Page("ok", "http://casino.biz/")
    site.check(0).check(3)
    assert "casino.biz" in site.reported("land somewhere else")[0]


def test_unreadable_page_matters_only_once_the_check_is_old(site):
    site.web[PANTRY] = BLOCKED
    assert not site.check(0).check(4).reported("can't read")
    assert len(site.check(100).reported("can't read")) == 1


def test_old_failure_counts_carry_over(site):
    site.state = {"link_fail_streak": {LINK: 31}}
    site.web[LINK] = DEAD
    site.check(0)
    assert "link_fail_streak" not in site.state and site.scraped["link_warning"]


def test_crisis_line_is_reported_on_the_first_day_and_only_in_its_own_issue(site):
    site.category = "Mental Health & Crisis"
    site.web |= {PANTRY: CHANGED, SOURCE: DEAD}
    site.check(0)
    assert site.review == {} and len(site.urgent) == 2
    assert not site.pantry["link_warning"]  # visitors still see nothing until it has lasted
    site.check(3)
    assert "changed since" in site.pantry["link_warning"] and site.review == {} and len(site.urgent) == 2


def test_crisis_line_report_clears(site):
    site.category = "Domestic & Sexual Violence"
    site.web[PANTRY] = CHANGED
    assert site.check(0).urgent
    site.web[PANTRY] = GOOD
    assert not site.check(1).urgent


@pytest.mark.parametrize("categories, description, urgent", [
    (["Mental Health & Crisis"], "", True), (["Domestic & Sexual Violence"], "", True),
    (["Housing & Shelter"], "Overnight shelter for men.", True), (["Housing & Shelter"], "Free home repairs.", False),
    (["Food"], "Meals at the shelter.", False),
])
def test_is_urgent(categories, description, urgent):
    assert build.is_urgent({"name": "X", "categories": categories, "description": description}) is urgent
