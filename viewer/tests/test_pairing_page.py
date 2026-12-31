"""The page at Cloudflare that pairs a computer, introducer/page, in a real browser. The home's own code answers it."""
import json
import re
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from playwright.sync_api import expect

from app import keys, pairing
from conftest import LAPTOP, PHONE
from test_look import FAINT, SIZES

FOLDER = Path(__file__).parents[2] / "introducer" / "page"
VIEWER_PAGE = Path(__file__).parents[1] / "index.html"
HOST = "introducer-test.example.workers.dev"
TYPES = {"html": "text/html", "js": "text/javascript", "css": "text/css"}
CLOSED_REPLACED, CLOSED_REMOVED = 4000, 4004
AT_HOME = {"type": "home", "silent": False}
SILENT = {"type": "home", "silent": True, "since": 1_798_700_000_000}

FAULTS = r"""() => {
  const faults = new Set();
  const box = (each) => each.getBoundingClientRect();
  const seen = (each) => box(each).width > 0;
  if (document.documentElement.scrollWidth > innerWidth) faults.add("wider than the screen");
  for (const row of document.querySelectorAll("main, #brand, #box, #head, #fact, #foot")) {
    const parts = [...row.children].filter(seen);
    for (const part of parts) {
      if (box(part).left < box(row).left - 1 || box(part).right > box(row).right + 1) faults.add(part.id + " leaves its box");
      if (part.scrollWidth > part.clientWidth + 1 && part.clientWidth) faults.add("no room for " + part.id);
    }
    parts.forEach((one, at) => parts.slice(at + 1).forEach((two) => {
      const [a, b] = [box(one), box(two)];
      if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1) faults.add(one.id + " covers " + two.id);
    }));
  }
  for (const id of ["title", "state", "name", "value", "again"]) {
    const each = document.getElementById(id);
    const range = document.createRange();
    range.selectNodeContents(each);
    if (seen(each) && new Set([...range.getClientRects()].map((line) => Math.round(line.top))).size > 1) faults.add("two lines in " + each.textContent);
  }
  return [...faults];
}"""


class Introducer:
    """What the page meets: the files with their real headers, and a line on which the home answers."""

    def __init__(self, browser, **options):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.device = None
        # What the home does with a new device, and what a paired one hears: a message, or the code of the end
        self.decision = "add"
        self.news = AT_HOME
        self.lines = []
        self.faults = []
        self.context = browser.new_context(locale="en-GB", timezone_id="Europe/London", **{"viewport": LAPTOP, **options})
        self.context.set_default_timeout(8000)
        self.context.route("**/*", self.deliver)
        self.context.route_web_socket(f"wss://{HOST}/**", self.answer)
        self.page = self.context.new_page()
        self.page.on("pageerror", lambda error: self.faults.append(str(error)))
        # A breach of the content security policy is reported here
        self.page.on("console", lambda message: self.faults.append(message.text) if message.type == "error" else None)

    def deliver(self, route):
        name = route.request.url.removeprefix(f"https://{HOST}/").partition("?")[0] or "index.html"
        lines = (FOLDER / "_headers").read_text().splitlines()[1:]
        headers = dict(line.strip().split(": ", 1) for line in lines if line.strip())
        route.fulfill(body=(FOLDER / name).read_bytes(), headers={**headers, "Content-Type": TYPES[name.rpartition(".")[2]]})

    def code(self):
        self.pairing = pairing.Pairing(("admin", "session"), 1, HOST, "http://192.168.1.50:8000")
        return self.pairing.secret + pairing.fingerprint(keys.public_key_text(self.key))

    def answer(self, line):
        self.lines.append(line)
        if "pairing=" in line.url:
            assert line.url.endswith(f"pairing={self.pairing.shared.number}")
            if self.decision in ("code used", "code"):
                line.send(json.dumps({"type": "refused", "error": self.decision}))
            elif self.decision == "lost":
                line.close()
            else:
                line.on_message(lambda message: self.meet(line, json.loads(message)))
        elif isinstance(self.news, int):
            line.close(code=self.news)
        else:
            line.send(json.dumps(self.news))

    def meet(self, line, message):
        self.device = self.pairing.device = pairing.read_request(self.pairing.shared, message["data"])
        signer = ec.generate_private_key(ec.SECP256R1()) if self.decision == "stranger" else self.key
        line.send(json.dumps(self.pairing.message(signer, "waiting", {"key": keys.public_key_text(signer)})))
        if self.decision == "end":
            line.close()

    def decide(self, result):
        self.lines[-1].send(json.dumps(self.pairing.message(self.key, "result", result)))

    def open(self, code=""):
        self.page.goto(f"https://{HOST}/{code and '#' + code}")
        return self.page

    def pair(self):
        self.open(self.code())
        self.shows("Waiting for your home")
        self.decide({"id": "device-1", "home": [], "alerts": False})
        self.shows("Your home")

    def shows(self, title, state=""):
        expect(self.page.get_by_role("heading", level=1)).to_have_text(title)
        expect(self.page.locator("#state")).to_have_text(state) if state else None

    def close(self):
        self.context.close()
        assert not self.faults, "\n".join(self.faults)


@pytest.fixture
def introducer(browser):
    opened = []

    def begin(**options):
        opened.append(Introducer(browser, **options))
        return opened[-1]

    yield begin
    for each in opened:
        each.close()


def paired(news, title, state=""):
    def reach(self):
        self.pair()
        self.news = news
        self.open()
        self.shows(title, state)
    return reach


def new(decision, title):
    def reach(self):
        self.decision = decision
        self.open(self.code())
        self.shows(title)
        if decision == "refuse":
            self.decide({"refused": True})
            self.shows("This computer was not added")
    return reach


def unpaired(self):
    self.open()
    self.shows("This device is not paired")


STATES = {
    "not paired": unpaired,
    "waiting": new("add", "Waiting for your home"),
    "code used": new("code used", "Code already used"),
    "old code": new("code", "This code does not work"),
    "refused": new("refuse", "Waiting for your home"),
    "ended": new("end", "Pairing has ended"),
    "another server": new("stranger", "Pairing did not work"),
    "offline": new("lost", "No connection"),
    "connected": paired(AT_HOME, "Your home", "Connected"),
    "silent": paired(SILENT, "Your home", "Silent"),
    "silent for unknown time": paired({"type": "home", "silent": True}, "Your home", "Silent"),
    "no connection": paired(1001, "No connection"),
    "another window": paired(CLOSED_REPLACED, "Open in another window"),
    "removed": paired(CLOSED_REMOVED, "This device was removed"),
}


@pytest.mark.parametrize("name", STATES)
def test_every_state_fits_and_can_be_read(introducer, name):
    here = introducer()
    STATES[name](here)
    found = {}
    for letters in ("100%", "200%"):
        here.page.evaluate("(size) => { document.documentElement.style.fontSize = size; }", letters)
        for width, height in SIZES:
            here.page.set_viewport_size({"width": width, "height": height})
            for fault in here.page.evaluate(FAULTS):
                # Letters of double size may need a second line on a phone
                if letters == "100%" or "two lines" not in fault:
                    found.setdefault(fault, []).append((width, letters))
    assert not found
    for scheme in ("dark", "light"):
        here.page.emulate_media(color_scheme=scheme)
        assert here.page.evaluate(FAINT) == []


def test_a_computer_is_paired(introducer):
    here = introducer()
    here.open(here.code())
    here.shows("Waiting for your home")
    # The secret is gone from the address, and the name is the one that the viewer shows
    assert here.page.url == f"https://{HOST}/"
    assert here.device.kind == "computer"
    expect(here.page.locator("#fact")).to_have_text(f"This computer{here.device.name}")
    here.decide({"id": "device-1", "home": [], "alerts": False})
    here.shows("Your home", "Connected")
    expect(here.page.locator("#state")).to_have_class("good")
    assert "id=device-1&" in here.lines[-1].url
    # The line stays open, and the home falls silent and comes back
    here.lines[-1].send(json.dumps(SILENT))
    here.shows("Your home", "Silent")
    expect(here.page.locator("#state")).to_have_class("alert")
    expect(here.page.locator("#fact")).to_contain_text(re.compile(r"^Since.*\d\d:\d\d"))
    here.lines[-1].send(json.dumps(AT_HOME))
    here.shows("Your home", "Connected")
    expect(here.page.locator("#text")).to_be_hidden()


def test_a_try_can_be_made_at_once(introducer):
    here = introducer()
    here.pair()
    # The page would soon try again by itself, and nobody could tell whether the button did anything
    here.page.add_init_script("const wait = setTimeout; window.setTimeout = (then, ms) => (ms > 1000 ? 0 : wait(then, ms));")
    here.news = 1001
    here.open()
    here.shows("No connection")
    tries = len(here.lines)
    here.news = AT_HOME
    here.page.get_by_role("button", name="Try now").click()
    here.shows("Your home", "Connected")
    assert len(here.lines) == tries + 1
    expect(here.page.get_by_role("button")).to_have_count(0)


@pytest.mark.parametrize("news", [CLOSED_REPLACED, CLOSED_REMOVED])
def test_the_button_connects_again(introducer, news):
    here = introducer()
    here.pair()
    here.news = news
    here.open()
    button = here.page.get_by_role("button", name="Use it here" if news == CLOSED_REPLACED else "Try again")
    expect(button).to_be_visible()
    here.news = AT_HOME
    button.click()
    here.shows("Your home", "Connected")


def test_a_stranger_learns_nothing(introducer):
    here = introducer()
    here.open()
    here.shows("This device is not paired")
    assert here.page.locator("main").inner_text().strip() == "This device is not paired"
    assert here.page.title() == "Home"
    assert here.lines == []


def test_a_phone_is_sent_to_the_app(introducer):
    here = introducer(viewport=PHONE, user_agent="Mozilla/5.0 (Linux; Android 13) Chrome/140.0 Mobile Safari/537.36")
    here.open(here.code())
    here.shows("Use the app on this phone")
    assert here.lines == []
    assert here.page.evaluate(FAULTS) == []


def test_a_browser_without_storage_says_so(introducer):
    here = introducer()
    here.page.add_init_script("indexedDB.open = () => { throw new Error('not here'); };")
    here.open()
    here.shows("This browser cannot be paired")


def test_the_look_is_that_of_the_viewer():
    def colors(text, start):
        return dict(re.findall(r"--([a-z-]+): (#[0-9a-f]{6});", text.split(start, 1)[1].split("}")[0]))

    style, viewer = (FOLDER / "style.css").read_text(encoding="utf-8"), VIEWER_PAGE.read_text(encoding="utf-8")
    light = style.split("@media (prefers-color-scheme: light)", 1)[1]
    for own, wanted in ((colors(style, ":root {"), colors(viewer, "\n  :root {")), (colors(light, ":root {"), colors(viewer, "\n  :root.light {"))):
        assert len(own) == 11
        assert own == {name: wanted[name] for name in own}
    # No other colour stands in the rules
    assert not re.search(r"#[0-9a-f]{3,8}\b(?!.*\{)", re.sub(r":root \{.*?\}", "", style, flags=re.S).replace("#fact", ""))
    shield = re.search(r'\n  shield: "([^"]+)"', viewer)[1]
    assert shield in (FOLDER / "index.html").read_text(encoding="utf-8")
