"""
Opens the viewer in a real browser. Every test has a home of its own, and it also fails when the page throws an error, when
the server answers with one that the test did not name, or when the page asks for anything outside this home.
"""
import os
import time

import pytest
from playwright.sync_api import expect, sync_playwright

from home import ADMIN, ADMIN_PASSWORD, VIEWER, VIEWER_PASSWORD, Home, noon_zone

expect.set_options(timeout=8000)

# What the Viewer app offers to the page
APP = "window.OnlyGuarderApp = { openSettings() { window.appSettingsOpened = true; } };"
LAPTOP, PHONE = {"width": 1280, "height": 900}, {"width": 390, "height": 844}


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        yield browser
        browser.close()


@pytest.fixture
def empty_home(tmp_path):
    home = Home(tmp_path / "data", admins_need_second_factor=False)
    yield home
    home.stop()


@pytest.fixture
def home(tmp_path):
    home = Home(tmp_path / "data", admin_password=ADMIN_PASSWORD, admins_need_second_factor=False).furnish()
    yield home
    home.stop()


@pytest.fixture
def strict_home(tmp_path):
    """As installed: an admin needs a second factor before anything can be changed."""
    home = Home(tmp_path / "data", admin_password=ADMIN_PASSWORD)
    yield home
    home.stop()


def until(page, words, seconds=8):
    """Waits until these words of JavaScript are true. Playwright's own way runs a text inside of the page, which the page forbids."""
    ends = time.monotonic() + seconds
    while not page.evaluate(words):
        assert time.monotonic() < ends, f"never true: {words}"
        page.wait_for_timeout(30)


class Visit:
    """One browser at one home. expected holds the answers that a test provokes, such as (401, "/login")."""

    def __init__(self, browser, home, size=LAPTOP, app=False, **options):
        self.home = home
        self.expected = set()
        # Set when a test ends the login of an open page. What the page has just asked for is then refused
        self.login_ended = False
        self.faults = []
        # Without movement the tests need not wait. One test looks at the movement itself
        options = {"reduced_motion": "reduce", **options}
        self.context = browser.new_context(base_url=home.url, viewport=size, timezone_id=noon_zone(), locale="en-GB", **options)
        self.context.set_default_timeout(8000)
        if app:
            self.context.add_init_script(APP)
        self.page = self.context.new_page()
        self.page.on("pageerror", lambda error: self.faults.append(f"the page threw: {error}"))
        # The server tells the browser what the page may do. Something new in the page may need a change in page_rules()
        self.page.on("console", lambda line: self.faults.append(line.text) if "Content Security Policy" in line.text else None)
        self.page.on("response", self.check_answer)
        self.page.on("request", self.check_address)

    def check_answer(self, response):
        path = response.url.removeprefix(self.home.url).partition("?")[0]
        if response.status == 401 and response.request.method == "GET" and self.login_ended:
            return
        if response.status >= 400 and (response.status, path) not in self.expected:
            self.faults.append(f"{response.request.method} {path} answered {response.status}")

    def check_address(self, request):
        if not request.url.startswith((self.home.url, "data:", "blob:")):
            self.faults.append(f"the page asked for {request.url}")

    def log_in(self, username, password):
        reply = self.context.request.post("/login", data={"username": username, "password": password})
        assert reply.ok, reply.text()
        return self

    def open(self, address=""):
        self.page.goto(f"/{address}")
        return self.page

    def close(self):
        self.context.close()
        assert not self.faults, "\n".join(self.faults)


@pytest.fixture
def visit(browser):
    """Makes visits and checks at the end that none of them saw a fault."""
    visits = []

    def begin(home, **options):
        visits.append(Visit(browser, home, **options))
        return visits[-1]

    yield begin
    for each in visits:
        each.close()


@pytest.fixture
def admin(visit, home):
    return visit(home).log_in(ADMIN, ADMIN_PASSWORD)


@pytest.fixture
def viewer(visit, home):
    return visit(home).log_in(VIEWER, VIEWER_PASSWORD)


@pytest.fixture
def phone(visit, home):
    """The page inside the Viewer app."""
    return visit(home, size=PHONE, app=True).log_in(ADMIN, ADMIN_PASSWORD)


def pytest_terminal_summary(terminalreporter):
    """Names every failed test as an annotation of GitHub, because the log there can be read only after a login."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    for report in terminalreporter.stats.get("failed", []) + terminalreporter.stats.get("error", []):
        crash = getattr(report.longrepr, "reprcrash", None)
        reason = (crash.message if crash else str(report.longrepr))[:1000]
        for char, code in (("%", "%25"), ("\r", "%0D"), ("\n", "%0A")):
            reason = reason.replace(char, code)
        terminalreporter.write_line(f"::error title={report.nodeid.replace(':', '%3A').replace(',', '%2C')}::{reason}")


def drawn_lines(page):
    """How many subtitles Chromium draws over the videos. The page cannot see them, and textTracks does not tell either."""
    def count(node):
        is_line = "-webkit-media-text-track-display" in node.get("attributes", [])[1::2]
        return is_line + sum(count(child) for child in node.get("children", []) + node.get("shadowRoots", []))

    session = page.context.new_cdp_session(page)
    lines = count(session.send("DOM.getDocument", {"depth": -1, "pierce": True})["root"])
    session.detach()
    return lines
