"""Check the web pages behind the listings: dead links, links that now land somewhere else, and facts
that have disappeared from the page they came from (data/evidence.json)."""
from __future__ import annotations

import html
import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from urllib.parse import urlparse

import requests

from . import common

# These answer bots with a login wall or an empty shell whatever the real state of the page.
SKIP = re.compile(r"//(?:[\w-]+\.)*(?:facebook|instagram|linktr|x|twitter|tiktok)\.(?:com|ee)(?:[/:?]|$)|//docs\.google\.com/", re.I)
MAX_BYTES = 3_000_000
MIN_TEXT = 150  # fewer letters than this is an empty shell waiting for a script
WORKERS = 16
SAME_HOST_PAUSE = 0.5  # seconds between requests to one site
SITE_SECONDS = 240  # per pass; one site that hangs on every page can't run the daily job past its time limit
_NOT_FOUND = re.compile(r"\b(?:page|content|file|site) (?:was |is |could |can ?)?not (?:be )?found\b|^\W*404\b|"
                        r"\b404 (?:error|not found|page)|\berror 404\b|\bnothing found\b|page (?:doesn|does no)['’]?t exist", re.I)
_BOT_CHECK = re.compile(r"just a moment|checking your browser|verify(?:ing)? (?:that )?you are (?:a )?human|are you a robot|"
                        r"enable javascript and cookies|attention required", re.I)
_LOGIN = re.compile(r"/(?:login|signin|sign-in|sso|captcha|challenge)\b", re.I)


@dataclass
class Page:
    status: str       # ok | dead (404, 410, no such site) | blocked (refused, timed out, error) | skip (never tested)
    final: str = ""   # where the link ended up after redirects
    text: str = ""    # letters and digits of the visible text, for contains(); "" if there was nothing to read
    cut: bool = False  # the page was too big to read to the end


def squash(s: str) -> str:
    """Letters and digits only, so markup, spacing and punctuation can't hide a match."""
    return "".join(c for c in unicodedata.normalize("NFKC", s).lower() if c.isalnum())


def visible_text(markup: str) -> str:
    markup = re.sub(r"(?is)<(script|style|noscript|template|title)\b.*?</\1\s*>|<!--.*?-->", " ", markup)
    return html.unescape(re.sub(r"<[^>]*>", " ", markup))


def contains(page: Page, quote: str) -> bool:
    return squash(quote) in page.text


def gone(page: Page, quote: str) -> bool | None:
    """Has the quote disappeared from the page? None when we can't tell."""
    if page.status == "dead":
        return True
    if contains(page, quote):
        return False
    return True if page.status == "ok" and page.text and not page.cut else None


def fetch(url: str, ua: str | None = common.UA) -> Page:
    """ua=None sends the requests library's own user agent."""
    if not url or SKIP.search(url):
        return Page("skip")
    try:
        with requests.get(url, headers={"User-Agent": ua} if ua else None, timeout=15, stream=True) as r:
            if r.status_code in (404, 410):
                return Page("dead", r.url)
            if r.status_code >= 400 or _LOGIN.search(urlparse(r.url).path):
                return Page("blocked", r.url)
            if "html" not in r.headers.get("Content-Type", "html"):
                return Page("ok", r.url)
            body = b""
            for chunk in r.iter_content(65536):
                body += chunk
                if len(body) >= MAX_BYTES:
                    break
            markup = body.decode(r.encoding if r.encoding and r.encoding.lower() != "iso-8859-1" else "utf-8", "replace")
            title = re.search(r"(?is)<title[^>]*>(.*?)</title>", markup)
            if title and _NOT_FOUND.search(html.unescape(title[1]).strip()):
                return Page("dead", r.url)  # "Page not found", served as a normal page
            text = visible_text(markup)
            if _BOT_CHECK.search(text) or title and _BOT_CHECK.search(title[1]):
                return Page("blocked", r.url)
            text = squash(text)
            return Page("ok", r.url, text if len(text) >= MIN_TEXT else "", len(body) >= MAX_BYTES)
    except requests.exceptions.ConnectionError as ex:
        return Page("dead" if re.search(r"NameResolution|getaddrinfo", repr(ex)) else "blocked")
    except Exception:
        return Page("blocked")


def fetch_all(urls) -> dict[str, Page]:
    """Fetch every URL. A page that refuses or fails gets one more try, as a plain script: several
    sites turn away our named user agent, and others just had a bad moment."""
    pages = _pass(urls, common.UA)
    pages.update(_pass([u for u, p in pages.items() if p.status == "blocked"], None))
    return pages


def _pass(urls, ua: str | None) -> dict[str, Page]:
    """Many sites at once, but one request at a time per site."""
    by_host: dict[str, list[str]] = {}
    for u in sorted({u for u in urls if u}):
        by_host.setdefault(urlparse(u).netloc.lower().removeprefix("www."), []).append(u)

    def one_site(site: list[str]) -> list[tuple[str, Page]]:
        out, start = [], time.monotonic()
        for i, u in enumerate(site):
            if time.monotonic() - start > SITE_SECONDS:
                out.append((u, Page("blocked")))
                continue
            if i and not SKIP.search(u):
                time.sleep(SAME_HOST_PAUSE)
            out.append((u, fetch(u, ua)))
        return out

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        return dict(x for xs in pool.map(one_site, sorted(by_host.values(), key=len, reverse=True)) for x in xs)


def home(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}/"


def _site(url: str) -> str:
    return ".".join(urlparse(url).netloc.lower().split(":")[0].split(".")[-2:])


def moved_to(url: str, final: str) -> str:
    """Where a link lands, if that's no longer the page we meant: another site, or the home page
    when we linked to something deeper. "" when it's fine."""
    if not final:
        return ""
    a, b = urlparse(url), urlparse(final)
    deep = bool(a.path.strip("/") or a.query)
    if _site(url) != _site(final) or (deep and not b.path.strip("/") and not b.query):
        return final
    return ""
