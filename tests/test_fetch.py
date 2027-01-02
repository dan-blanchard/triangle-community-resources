"""sources/pages.py against a small local web server."""
import http.server
import threading
import time

import pytest

from sources import pages

PAD = "<p>" + "Groceries for everyone in the county. " * 8 + "</p>"
PAGES = {
    "/ok": (200, "text/html", "<title>Hi</title><script>Mondays 9</script><p>Open <b>Mon</b>days&nbsp;9&ndash;5</p>" + PAD),
    "/soft-404": (200, "text/html", "<title>Page not found - Org</title>x"),
    "/404": (404, "text/html", "x"),
    "/403": (403, "text/html", "x"),
    "/pdf": (200, "application/pdf", "%PDF"),
    "/room-404": (200, "text/html", "<title>Room 404 Gallery</title>ok"),
    "/shell": (200, "text/html", "<title>Free groceries every Monday from 9 am to 5 pm at the church hall on Main Street</title><div id=app></div>"),
    "/bot-title": (200, "text/html", "<title>Just a moment...</title>" + PAD),
    "/bot-text": (200, "text/html", "<p>Verify you are human to continue</p>" + PAD),
    "/huge": (200, "text/html", PAD + "<script>" + "x" * 3_100_000 + "</script><p>Tuesdays 4 pm</p>"),
    "/login": (200, "text/html", "login"),
}


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/members":
            self.send_response(302)
            self.send_header("Location", "/login?next=members")
            self.end_headers()
            return
        if self.path == "/refuses-our-name":
            ours = "python-requests" not in self.headers.get("User-Agent", "")
            status, kind, body = (403, "text/html", "") if ours else (200, "text/html", "<p>fine</p>")
        else:
            status, kind, body = PAGES[self.path.split("?")[0]]
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def fetched():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    pause, pages.SAME_HOST_PAUSE = pages.SAME_HOST_PAUSE, 0
    got = pages.fetch_all([base + p for p in [*PAGES, "/members", "/refuses-our-name"]] + ["", "http://no-such-host.invalid/"])
    pages.SAME_HOST_PAUSE = pause
    server.shutdown()
    return {u.replace(base, ""): p for u, p in got.items()}


@pytest.mark.parametrize("path, status", [
    ("/ok", "ok"), ("/pdf", "ok"), ("/room-404", "ok"), ("/shell", "ok"), ("/refuses-our-name", "ok"),
    ("/404", "dead"), ("/soft-404", "dead"), ("http://no-such-host.invalid/", "dead"),
    ("/403", "blocked"), ("/members", "blocked"), ("/bot-title", "blocked"), ("/bot-text", "blocked"),
])
def test_status(fetched, path, status):
    assert fetched[path].status == status


@pytest.mark.parametrize("path, quote, gone", [
    ("/ok", "Mondays 9-5", False),       # markup, dashes and spacing don't matter
    ("/ok", "Tuesdays", True),
    ("/404", "anything", True),
    ("/pdf", "anything", None),          # None: we can't tell
    ("/shell", "Free groceries every Monday", None),
    ("/bot-title", "Mondays", None),
    ("/huge", "Groceries for everyone", False),
    ("/huge", "Tuesdays 4 pm", None),    # past the part we read
])
def test_gone(fetched, path, quote, gone):
    assert pages.gone(fetched[path], quote) is gone


@pytest.mark.parametrize("url, final, moved", [
    ("http://x.org/a", "https://www.x.org/a/", False),
    ("http://x.org", "https://x.org/home", False),
    ("http://x.org/a", "https://x.org/b", False),
    ("https://x.org/?p=1", "https://x.org/post", False),
    ("http://x.org/a", "https://x.org/", True),
    ("https://x.org/?p=1", "https://x.org/", True),
    ("http://x.org/", "https://y.com/", True),
])
def test_moved_to(url, final, moved):
    assert bool(pages.moved_to(url, final)) is moved


@pytest.mark.parametrize("url, skipped", [
    ("https://www.facebook.com/a", True), ("https://instagram.com/b", True), ("https://linktr.ee/c", True),
    ("https://x.com/d", True), ("https://docs.google.com/forms/1", True),
    ("https://dropbox.com/a", False), ("https://www.linux.com", False), ("https://foo.org/facebook.com", False),
])
def test_sites_we_cannot_test(url, skipped):
    assert bool(pages.SKIP.search(url)) is skipped


def test_a_site_that_hangs_does_not_hold_up_the_rest(monkeypatch):
    tried = []

    def hang(url, ua=None):
        tried.append(url)
        time.sleep(0.05)
        return pages.Page("blocked")

    monkeypatch.setattr(pages, "fetch", hang)
    monkeypatch.setattr(pages, "SITE_SECONDS", 0.01)
    got = pages.fetch_all([f"http://slow.invalid/{i}" for i in range(9)] + ["http://other.invalid/"])
    assert {p.status for p in got.values()} == {"blocked"} and len(got) == 10
    assert len(tried) == 4  # one page per site, in each of the two passes
