# Resource entry schema (JSON)

Each research file is a JSON array of objects:

```json
{
  "name": "Durham Community Fridge – Main St",
  "city": "Durham",
  "categories": ["Food"],
  "org_type": "mutual_aid",
  "description": "24/7 take-what-you-need, leave-what-you-can fridge + pantry shelf.",
  "address": "123 Main St, Durham, NC 27701",
  "url": "https://example.org/",
  "phone": "(919) 555-0100",
  "hours": "24/7",
  "access": "No ID, no questions asked",
  "cost": "free",
  "source_url": "https://page-where-you-verified-this/",
  "checked": "2026-11-10",
  "notes": ""
}
```

One entry per program. A field left "" stays blank on the site, even when a scraped list has a value for it,
so type the value in once you've confirmed it.

## Allowed values

city (pick the one where it physically operates; use "Triangle-wide" only when there is no single
place to visit: hotlines, online, mobile, funds). A program with several sites gets one entry per site.
A county-wide service with no single place goes under the county's main town (Durham County: Durham; Orange: Chapel Hill;
Wake: Raleigh):
  Durham, Raleigh, Chapel Hill, Carrboro, Hillsborough, Cary, Apex, Morrisville, Garner,
  Wake Forest, Knightdale, Fuquay-Varina, Holly Springs, Wendell, Zebulon, Rolesville, Pittsboro, Triangle-wide

categories (one or more):
  Food, Clothing & Household, Housing & Shelter, Showers, Laundry & Hygiene, Health Care & Harm Reduction,
  Mental Health & Crisis, Borrow Things, Make & Fix, Transportation,
  Free Stuff, Gardens & Seeds, Money & Bills, Legal & Immigration, Community Centers,
  Domestic & Sexual Violence, Mutual Aid & Organizing, Kids & Families, Pet Care, Classes, Computers & Wi-Fi

region_wide (optional): true when a place in one town also serves people across the whole Triangle.
  It is listed and mapped under its town, tagged, and town filters never hide it. Must be the JSON value true.
  For a scraped listing, set it (and the town) in data/overrides.json. The exported CSV/JSON has serves_region instead:
  true for these and for every "Triangle-wide" entry. "Triangle-wide" entries don't need it.
formerly (optional): "Old name|Old town" when you rename, move or split an entry, so it keeps its first-seen
  date instead of showing as new.
upcoming (optional): one-off event dates, as [{"date": "2027-01-09", "text": "Cary: Kirk of Kildaire"}] (text is
  optional). The build adds the next few to the notes as "Upcoming: ..." and drops each once it passes. Put event
  dates here, not in notes or hours. When none are left, the entry goes on the build-review issue.
unconfirmed (optional): fields the program's own page (or another current source) doesn't back up, from: hours, address,
  phone, access, cost, services, or ["all"] when no page could be read. The card says "We couldn't confirm the hours. Call
  before you go." List only what would matter to someone about to go, and remove it once confirmed.
org_type: mutual_aid | cooperative | community_org | nonprofit | faith_based | public | business (only for
  something free that a business lets anyone use, such as overnight parking; see README "Inclusion criteria")
cost: free | some_free | pay_what_you_can | sliding_scale | low_cost_membership (shown as "Low cost"; small fees as well as memberships) (some_free: several services, some free and some paid; say which in notes)
checked: YYYY-MM-DD date the entry was last compared with its sources, all fields, on live 2025+ pages. Update it every time
  you do that, including when you correct something. List what the sources don't back up in `unconfirmed`.
confirmed_by (data/overrides.json only): whose list or story backs a scraped listing up when the program's own page doesn't,
  worded to follow "from": "End Hunger Durham's list". Never the list it was copied from.

## Calendars (data/calendars.json)

One entry per calendar the daily build reads:

```json
{
 "url": "https://example.org/events/?ical=1",
 "page": "https://example.org/events/",
 "max_events": 30,
 "ignore": "choir",
 "listings": {
  "Name|Town": [{"event": "Food Distribution", "like": "food", "times": ["2nd Sat 08:30-14:00"], "show": "food"}]
 },
 "_why": "Kept up by hand."
}
```

url: an iCal feed the site's robots.txt allows. Not Google's.
page: the calendar as people see it, for the review issue. Open it first: some redirect somewhere else.
max_events (optional): how many events the feed stops at (30 for many WordPress sites). Dates past the end of a full feed
  are unknown, so they aren't reported as taken off.
ignore (optional): a pattern (regex, any case) for event titles, and phrases in descriptions, that sound like a closure and aren't.
  Anything else that sounds like one is reported, and dates that day stay off the cards.
listings: each listing the calendar covers, by the name on the site.
event: the program's usual event title, in full.
like: a broader pattern for titles that might be about the program. One that matches this but isn't `event` is reported, and its
  day stays off the card: "Food Distribution CANCELLED", "Food distribution moved to the gym".
times: every time that agrees with the listing's hours, as the calendar has it: "Sat 08:30-14:00", "2nd Sat 08:30-14:00" when
  the listing names a week of the month, "Mon 11:30" with no end time, or "Mon" for all day. Any other time is treated like
  an unusual title. When a time changes, fix the listing's hours and this together.
show (optional): put the dates on the card as "Upcoming: ...", with this text after each ("" for none). Only for a calendar someone
  keeps up. Events that repeat by themselves for years don't prove a program is running. Times are left off because
  they often include setup. These replace dates typed into the listing's `upcoming`, which only show until the calendar
  has listed the program once.
