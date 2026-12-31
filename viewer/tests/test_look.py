"""The themes, and every page in the new look on every size: nothing overflows, breaks into two lines or overlaps."""
import pytest
from playwright.sync_api import expect

from conftest import LAPTOP, PHONE
from home import ADMIN, ADMIN_PASSWORD, VIEWER, VIEWER_PASSWORD
from states import NOW, draw, from_outside
from test_pages import SECTIONS
from test_settings import dialog, row

# As long as the server allows
LONG = "The camera behind the old cellar staircase"[:40]
LIGHT, DARK = "rgb(236, 239, 236)", "rgb(15, 17, 16)"
SIZES = [(320, 640), (360, 740), (390, 844), (640, 360), (768, 1024), (899, 700), (900, 700), (1024, 768), (1280, 860), (1920, 1080)]

# Names every fault of the frame, the pages in the new look and the player. A short name may be cut only on the smallest phones
FAULTS = r"""(long) => {
  const faults = new Set();
  const box = (each) => each.getBoundingClientRect();
  const name = (each) => (each.className || each.id || each.tagName) + ": " + each.textContent.trim().slice(0, 24);
  const seen = (each) => box(each).width > 0 && box(each).height > 0 && !each.closest("[aria-hidden=true]");
  if (document.documentElement.scrollWidth > innerWidth) faults.add("the page is wider than the screen");
  const all = [...document.querySelectorAll(".topbar *, .nav *, .dash *, .camera-page *, .list-page *, .modal *, .settings-shell *, .save-bar *, .settings-dialog *, .login *, .notif-panel *")].filter(seen);
  for (const each of all) {
    const text = [...each.childNodes].find((node) => node.nodeType === 3 && node.data.trim());
    if (!text || each.closest("svg, .watch-only, .tl-ticks, option, select, p.muted, .live-frame, .modal-note, .settings-help, .settings-error, .box-note, .setup-step, .settings-dialog h2, .settings-password-value, .code, .log, .notif-text")) continue;
    if (getComputedStyle(each).clipPath !== "none") continue;
    const shortens = getComputedStyle(each).textOverflow === "ellipsis";
    if (each.clientWidth && each.scrollWidth > each.clientWidth + 1 && !(shortens && (long || innerWidth < 390))) faults.add("no room for " + name(each));
    const range = document.createRange();
    range.selectNodeContents(text);
    if (new Set([...range.getClientRects()].map((line) => Math.round(line.top))).size > 1) faults.add("two lines in " + name(each));
  }
  for (const each of document.querySelectorAll(".filter :is(select, input)")) {
    const style = getComputedStyle(each);
    const pen = document.createElement("canvas").getContext("2d");
    pen.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
    const room = each.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
    // A date is never cut, and a sign for the calendar stands beside it
    if (each.type === "date" && pen.measureText("30/12/2026").width + 26 > room) faults.add("no room for the date");
    if (each.selectedOptions && pen.measureText(each.selectedOptions[0].text).width > room && !long && innerWidth >= 390) faults.add("no room for the choice " + each.selectedOptions[0].text);
  }
  for (const row of document.querySelectorAll(".topbar, .topbar-tools, .nav-bar, .figure, .wall, .wall-foot, .box-head, .lane, .moment, .dash, .dash-lower, .camera-page, .stage, .cam-side, .day-box, .stage-bar, .stage-bar > div, .tl-bar, .choice, .day-choice, .moments:not(.tiles) > .moment-row, .facts, .control, .more-row, .list-page, .filters, .camera-wall, .event-days, .moments.tiles, .modal, .modal-actions, .settings-shell, .settings, .settings-column, .box, .item, .stepper, .stepper-value, .theme-choice, .readings, .stack, .form-field, .save-bar, .copy-line, .settings-dialog:not(:has(.box-head + .stack > .cleanup-list)), .settings-dialog-actions, .login, .door-brand, .door-send, .login form, .notif-panel, .notif-row")) {
    // What floats over the page has no place of its own there
    const parts = [...row.children].filter((each) => seen(each) && getComputedStyle(each).position !== "fixed");
    parts.forEach((one, at) => parts.slice(at + 1).forEach((two) => {
      const [a, b] = [box(one), box(two)];
      const across = Math.min(a.right, b.right) - Math.max(a.left, b.left);
      if (across > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1) faults.add(name(one) + " covers " + name(two));
    }));
    for (const part of parts) {
      if (box(part).right > box(row).right + 1 || box(part).left < box(row).left - 1) faults.add(name(part) + " leaves its box");
    }
  }
  const edges = (parts, side) => new Set([...parts].filter(seen).map((part) => Math.round(box(part)[side])));
  // A single camera stands beside its day on a wide screen
  const beside = innerWidth >= 900 && document.querySelector('.dash[data-count="1"]');
  const page = document.querySelector(".camera-page") ? ".stage, .day-box" : beside ? ".dash > :not(.dash-lower)" : ".dash > *, .list-page > *";
  if (edges(document.querySelectorAll(page), "left").size > 1) faults.add("the left edges differ");
  const last = document.querySelector(".camera-page") ? ".cam-side, .day-box" : beside ? ".dash > :not(.wall)" : ".dash > *, .list-page > *";
  if (edges(document.querySelectorAll(last + ", .topbar-tools"), "right").size > 1) faults.add("the right edges differ");
  for (const parts of [".stage-bar > div > :is(.btn, select)", ".tl-bar > :is(.btn, .choice, .day-choice)", ".filters > *", ".modal-actions .btn", ".settings-dialog-actions .btn", ".save-bar .btn", ".stepper", ".login :is(.door-send .btn, .stack > .btn, .form-field input, .choice)"]) {
    if (edges(document.querySelectorAll(parts), "height").size > 1) faults.add("not equally high: " + parts);
  }
  if (edges(document.querySelectorAll(".bell, .mode-switch .segmented, .pause-camera, #page-back, #settings-back"), "height").size > 1) faults.add("the controls of the bar differ in height");
  for (const each of document.querySelectorAll(".topbar :is(a, button), .nav :is(a, button), .dash :is(a, button), .camera-page :is(a, button), .list-page :is(a, button), .modal :is(a, button), .settings-shell :is(a, button, input[type=checkbox]), .settings-dialog :is(a, button, input[type=checkbox]), .login :is(a, button, input)")) {
    if (seen(each) && !each.closest(".watch-only") && Math.min(box(each).width, box(each).height) < 18) faults.add("too small: " + name(each));
  }
  return [...faults];
}"""


# Names every text that is too close to the colour behind it, by the rule of the WCAG for normal text
FAINT = r"""() => {
  const parse = (color) => color.match(/[\d.]+/g).map(Number);
  const light = ([red, green, blue]) => {
    const [r, g, b] = [red, green, blue].map((each) => each / 255).map((each) => each <= 0.04045 ? each / 12.92 : ((each + 0.055) / 1.055) ** 2.4);
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const behind = (each) => {
    for (let at = each; at; at = at.parentElement) {
      const color = parse(getComputedStyle(at).backgroundColor);
      if (color.length === 3 || color[3] > 0.6) return color;
    }
    return [255, 255, 255];
  };
  const faults = new Set();
  for (const each of document.querySelectorAll("body *")) {
    const text = [...each.childNodes].some((node) => node.nodeType === 3 && node.data.trim());
    const box = each.getBoundingClientRect();
    if (!text || !box.width || !box.height || each.closest("script, style, option, svg, :disabled")) continue;
    const [a, b] = [light(parse(getComputedStyle(each).color)), light(behind(each))];
    const contrast = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    if (contrast < 4.5) faults.add(`${contrast.toFixed(1)} ${each.className || each.tagName}: ${each.textContent.trim().slice(0, 30)}`);
  }
  return [...faults];
}"""
PAGES = ["dashboard", "cameras", "camera/cam-kitchen", "events", *(f"settings/{name}" for name in SECTIONS)]


def faults_on_every_size(page, is_long):
    found = {}
    for width, height in SIZES:
        page.set_viewport_size({"width": width, "height": height})
        for fault in page.evaluate(FAULTS, is_long):
            found.setdefault(fault, []).append(width)
    return found


@pytest.mark.parametrize("content", ["short", "long", "large"])
def test_the_dashboard_fits_every_size(admin, content):
    names = {"cam-kitchen": "Kitchen", "cam-hallway": "Front door", "cam-garage": "Garage"}
    for guard, name in names.items():
        label = LONG[:39] + name[0] if content == "long" else name
        admin.home.ask("PUT", f"/admin/guards/{guard}/setup", json={"label": label, "room_id": None, "general_view": False})
    admin.home.ask("PUT", "/admin/settings", json={"quota_bytes": 1_000_000_000_000})
    page = admin.open("#/dashboard")
    expect(page.locator(".moment")).to_have_count(3)
    expect(page.locator(".figure", has_text="Storage")).to_contain_text("%")
    if content == "large":
        page.add_style_tag(content="html { font-size: 125%; }")
    assert faults_on_every_size(page, content != "short") == {}


def leave_only_the_kitchen(home):
    for guard in ("cam-hallway", "cam-garage"):
        home.ask("DELETE", f"/admin/guards/{guard}")


@pytest.mark.parametrize("content", ["short", "long", "large"])
def test_the_dashboard_with_one_camera_fits_every_size(admin, content):
    leave_only_the_kitchen(admin.home)
    label = LONG if content == "long" else "Kitchen"
    admin.home.ask("PUT", "/admin/guards/cam-kitchen/setup", json={"label": label, "room_id": None, "general_view": False})
    page = admin.open("#/dashboard")
    expect(page.locator(".lane")).to_have_count(1)
    if content == "large":
        page.add_style_tag(content="html { font-size: 125%; }")
    # The removed cameras have only their ids left, which are longer than a short name
    assert faults_on_every_size(page, content != "short") == {}


def test_one_camera_stands_beside_its_day_and_nothing_is_stretched(admin):
    leave_only_the_kitchen(admin.home)
    page = admin.open("#/dashboard")
    expect(page.locator(".lane")).to_have_count(1)
    for width, height in ((900, 700), (1280, 860), (1800, 950), (2560, 1300)):
        page.set_viewport_size({"width": width, "height": height})
        dash, tile, lower = (page.locator(part).bounding_box() for part in (".dash", ".wall-tile", ".dash-lower"))
        assert tile["width"] <= min(720, dash["width"] / 2) + 1, width
        assert abs(tile["y"] - lower["y"]) < 1 and lower["x"] > tile["x"] + tile["width"], width
        assert page.locator(".lane").bounding_box()["height"] < 60, width
    page.set_viewport_size(PHONE)
    assert page.locator(".lane").bounding_box()["height"] < 60


@pytest.fixture
def told(admin):
    """The open notifications, with one of every kind that the server writes."""
    kinds = [
        ("cloud", "", "Cloud limits", "The introducer used 80% of its free requests today."),
        ("outside", "", "Outside connection", "The connection to the introducer is down."),
        ("alerts", "", "Alerts have no second way", "Telegram is not set up."),
        ("security", "", "Introducer updated", f"{LONG}. " * 4),
        ("movement", "cam-hallway", "Camera moved: Front door", "The camera moved at 17:20:11"),
        ("online", "cam-hallway", "Camera online: Front door", "Front door is back online"),
        ("offline", "cam-hallway", f"Camera offline: {LONG}", "It went offline"),
        ("motion", "cam-hallway", "Motion: Front door", "Motion at 00:17:33, score 0.77"),
        ("later", "", "A kind of a later version", "It has the bell."),
    ]
    items = [
        {"id": 100 - at, "created_at": NOW - 4000 * at, "kind": kind, "guard_id": guard, "ref_id": None, "title": title, "message": message, "muted": at == 6}
        for at, (kind, guard, title, message) in enumerate(kinds)
    ]
    page = admin.open("#/dashboard")
    page.route("**/notifications?*", lambda route: route.fulfill(json={"items": items, "unread": 0}))
    page.get_by_role("button", name="Notifications").click()
    expect(page.locator(".notif-row")).to_have_count(len(kinds))
    return page


def test_all_notifications_look_the_same_on_every_size(told):
    for width, height in SIZES:
        told.set_viewport_size({"width": width, "height": height})
        assert told.evaluate(FAULTS, True) == [], width
        places = told.evaluate("""() => [...document.querySelectorAll(".notif-row")].map((row) =>
          [".icon", ".notif-title", ".notif-text", ".notif-when"].map((part) => {
            const box = row.querySelector(part).getBoundingClientRect();
            return Math.round(part === ".notif-when" ? box.right : box.left);
          }).join())""")
        assert len(set(places)) == 1, (width, places)
    expect(told.locator(".notif-row").nth(5)).to_contain_text("Front door")
    expect(told.locator(".notif-text").nth(5)).to_have_text("Online again")
    expect(told.locator(".notif-text").nth(6)).to_have_text("Offline · muted")


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_every_notification_can_be_read(told, scheme):
    told.emulate_media(color_scheme=scheme)
    assert told.evaluate(FAINT) == []


@pytest.mark.parametrize("content", ["short", "long", "large"])
def test_the_page_of_a_camera_fits_every_size(admin, content):
    label = LONG if content == "long" else "Kitchen"
    admin.home.ask("PUT", "/admin/guards/cam-kitchen/setup", json={"label": label, "room_id": None, "general_view": False})
    # A little late, so that the shown time is long too
    page = admin.open(f"#/camera/cam-kitchen?t={int(admin.home.footage_from + 5)}")
    expect(page.locator(".stage-time")).not_to_be_empty()
    expect(page.locator(".moment-row")).to_have_count(2)
    page.locator(".stage-bar .play").click()
    if content == "large":
        page.add_style_tag(content="html { font-size: 125%; }")
    found = {}
    for name in ("Footage", "Camera", "Motion", "Grid", "List", "1 h", "Select range"):
        page.get_by_role("button", name=name, exact=True).click()
        if name == "Select range":
            # Before and after a part is chosen
            found["hint"] = faults_on_every_size(page, content != "short")
            page.set_viewport_size(LAPTOP)
            box = page.locator(".timeline-wrap").bounding_box()
            page.mouse.move(box["x"] + 20, box["y"] + 10)
            page.mouse.down()
            page.mouse.move(box["x"] + 200, box["y"] + 10, steps=2)
            page.mouse.up()
            expect(page.locator(".tl-note span")).to_have_count(2)
        faults = faults_on_every_size(page, content != "short")
        page.set_viewport_size(LAPTOP)
        if faults:
            found[name] = faults
    assert {name: faults for name, faults in found.items() if faults} == {}


@pytest.mark.parametrize("content", ["short", "long", "large"])
def test_the_lists_and_the_player_fit_every_size(admin, content):
    label = LONG if content == "long" else "Kitchen"
    admin.home.ask("PUT", "/admin/guards/cam-kitchen/setup", json={"label": label, "room_id": admin.home.kitchen, "general_view": False})
    found = {}
    large = "document.head.append(Object.assign(document.createElement('style'), { textContent: 'html { font-size: 125%; }' }))"
    for address in ("cameras", "cameras?room=none", "events", "events?from=2026-01-01&to=2026-12-31&camera=cam-kitchen"):
        page = admin.open(f"#/{address}")
        page.reload()
        expect(page.locator(".wall-tile, .list-page .moment, .event-days .muted").first).to_be_visible()
        expect(page.locator("#view")).not_to_contain_text("Loading")
        if content == "large":
            page.evaluate(large)
        found[address] = faults_on_every_size(page, content != "short")
        page.set_viewport_size(LAPTOP)
    page = admin.open("#/events")
    expect(page.locator(".list-page .moment")).to_have_count(3)
    page.get_by_role("button", name="Grid").click()
    found["grid"] = faults_on_every_size(page, content != "short")
    page.set_viewport_size(LAPTOP)
    page.locator(".list-page .moment", has_text=label).first.click()
    expect(page.locator(".modal-actions .btn")).to_have_count(4)
    found["player"] = faults_on_every_size(page, content != "short")
    assert {name: faults for name, faults in found.items() if faults} == {}


WINDOWS = {
    "guide": ["Test alert"], "storage": ["Clean up"], "alerts": ["Test", "Pause", "Last alarm", "Bot"], "cameras": ["Pair a phone", "Hallway"],
    "accounts": ["anna", "Family", "Add account"], "security": ["Second factor", "Recovery codes", "Pixel 9", "Lost a device"],
    "outside": ["Connection", "30 days"], "server": ["Details", "Update server", "Log"],
}


@pytest.mark.parametrize("content", ["short", "long", "large"])
@pytest.mark.parametrize("section", SECTIONS)
def test_the_settings_and_their_windows_fit_every_size(admin, section, content):
    draw(admin, remote={"devices": [{"name": LONG if content == "long" else "Pixel 9", "username": "admin", "since": NOW - 700}]})
    label = LONG if content == "long" else "Kitchen"
    admin.home.ask("PUT", "/admin/guards/cam-kitchen/setup", json={"label": label, "room_id": admin.home.hallway, "general_view": False})
    admin.home.ask("PUT", "/admin/settings", json={"quota_bytes": 1_000_000_000_000})
    page = admin.open(f"#/settings/{section}")
    expect(page.locator(".settings .box:visible").first).to_be_visible()
    if content == "large":
        page.add_style_tag(content="html { font-size: 125%; }")
    # One name in the drawn answers is always too long for a phone
    is_long = content != "short" or section in ("security", "server")
    found = {"page": faults_on_every_size(page, is_long)}
    page.set_viewport_size(LAPTOP)
    if section in ("storage", "alerts"):
        page.locator(".stepper button").last.click()
        expect(page.locator(".save-bar")).to_be_visible()
        found["save bar"] = faults_on_every_size(page, is_long)
        page.set_viewport_size(LAPTOP)
        page.get_by_role("button", name="Discard").click()
    for name in [*WINDOWS.get(section, []), *([label] if section == "cameras" else [])]:
        row(page, name).first.click()
        expect(dialog(page)).to_be_visible()
        found[name] = faults_on_every_size(page, is_long)
        page.set_viewport_size(LAPTOP)
        page.keyboard.press("Escape")
    assert {name: faults for name, faults in found.items() if faults} == {}


@pytest.mark.parametrize("content", ["short", "large"])
def test_the_list_of_the_settings_fits_every_size(admin, content):
    draw(admin, "/admin/guide")
    page = admin.open("#/settings")
    expect(page.locator("#setup-count")).to_have_text("3 / 8")
    if content == "large":
        page.add_style_tag(content="html { font-size: 125%; }")
    page.set_viewport_size(PHONE)
    page.goto("/#/dashboard")
    page.goto("/#/settings")
    expect(page.locator(".is-list")).to_be_visible()
    assert faults_on_every_size(page, content != "short") == {}


def test_a_window_comes_from_below_on_a_phone(phone):
    page = phone.open("#/settings/cameras")
    row(page, "Kitchen camera").click()
    box = page.locator(".settings-dialog").bounding_box()
    assert (box["x"], box["width"]) == (0, PHONE["width"])
    assert box["y"] > 0 and abs(box["y"] + box["height"] - PHONE["height"]) < 1


def test_the_player_comes_from_below_on_a_phone(phone):
    page = phone.open("#/events")
    page.locator(".list-page .moment", has_text="Kitchen camera").first.click()
    box = page.locator(".modal").bounding_box()
    assert (box["x"], box["width"]) == (0, PHONE["width"])
    assert box["y"] > 0 and abs(box["y"] + box["height"] - PHONE["height"]) < 1


def test_the_page_of_a_camera_fills_the_screen_without_scrolling(admin):
    page = admin.open("#/camera/cam-kitchen")
    expect(page.locator(".moment-row")).to_have_count(2)
    for size in ((1024, 768), (1280, 860), (1920, 1080)):
        page.set_viewport_size({"width": size[0], "height": size[1]})
        assert page.evaluate("document.documentElement.scrollHeight") <= size[1]
        end = page.locator(".day-box").bounding_box()
        assert 0 <= size[1] - end["y"] - end["height"] <= 32


def test_the_controls_are_in_view_on_a_phone_held_sideways(phone):
    page = phone.open("#/camera/cam-kitchen")
    page.set_viewport_size({"width": PHONE["height"], "height": PHONE["width"]})
    bar = page.locator(".stage-bar").bounding_box()
    assert bar["y"] + bar["height"] <= page.locator(".nav-bar").bounding_box()["y"]


def test_the_state_stays_when_the_name_is_cut(admin):
    label = LONG
    admin.home.ask("PUT", "/admin/guards/cam-garage/setup", json={"label": label, "room_id": None, "general_view": False})
    page = admin.open("#/dashboard")
    page.set_viewport_size(PHONE)
    title = page.locator("#topbar-title")
    expect(title).to_have_attribute("title", f"{label} offline")
    state, bar = title.locator("span").last.bounding_box(), title.bounding_box()
    assert state["x"] + state["width"] <= bar["x"] + bar["width"] + 1


def test_the_theme_is_chosen_and_kept(admin):
    page = admin.open("#/settings/theme")
    themes, body = page.locator(".theme-choice"), page.locator("body")
    expect(themes.locator("[aria-pressed=true]")).to_have_text("System")
    for name, color in (("Light", LIGHT), ("Dark", DARK), ("Light", LIGHT)):
        themes.get_by_role("button", name=name).click()
        expect(themes.locator("[aria-pressed=true]")).to_have_text(name)
        expect(body).to_have_css("background-color", color)
    page.reload()
    expect(themes.locator("[aria-pressed=true]")).to_have_text("Light")
    expect(body).to_have_css("background-color", LIGHT)


def test_the_viewer_app_hears_the_theme_and_the_bar(visit, home):
    guest = visit(home, size=PHONE, app=True, color_scheme="light")
    guest.page.add_init_script("window.heard = []; OnlyGuarderApp.look = (theme, hasBar) => window.heard.push([theme, hasBar]);")
    page = guest.open()
    expect(page.locator("form")).to_be_visible()
    assert page.evaluate("heard.at(-1)") == ["system", False]
    guest.log_in(ADMIN, ADMIN_PASSWORD).open("#/dashboard")
    page.reload()
    expect(page.locator("#nav")).to_be_visible()
    assert page.evaluate("heard.at(-1)") == ["system", True]
    page.goto("/#/settings/theme")
    page.get_by_role("button", name="Dark").click()
    assert page.evaluate("heard.at(-1)") == ["dark", True]
    page.reload()
    expect(page.locator("#nav")).to_be_visible()
    assert page.evaluate("heard[0]") == ["dark", False]
    page.evaluate("clearSignedInPage()")
    assert page.evaluate("heard.at(-1)") == ["dark", False]


def test_the_theme_follows_the_system_only_when_told(admin):
    page = admin.open("#/settings/theme")
    body = page.locator("body")
    for scheme, color in (("dark", DARK), ("light", LIGHT)):
        page.emulate_media(color_scheme=scheme)
        expect(body).to_have_css("background-color", color)
    page.get_by_role("button", name="Dark").click()
    expect(body).to_have_css("background-color", DARK)
    page.emulate_media(color_scheme="dark")
    page.emulate_media(color_scheme="light")
    expect(body).to_have_css("background-color", DARK)


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_every_text_can_be_read(visit, home, scheme):
    guest = visit(home, color_scheme=scheme)
    page = guest.open()
    expect(page.locator("form")).to_be_visible()
    found = {"login": page.evaluate(FAINT)}
    guest.log_in(ADMIN, ADMIN_PASSWORD).open("#/dashboard")
    page.reload()
    for address in PAGES:
        page.goto(f"/#/{address}")
        expect(page.locator("#view")).not_to_contain_text("Loading")
        page.wait_for_load_state("networkidle")
        found[address] = page.evaluate(FAINT)
        if address == "camera/cam-kitchen":
            for name in ("Footage", "Camera", "Select range"):
                page.get_by_role("button", name=name, exact=True).click()
                found[f"{address} {name}"] = page.evaluate(FAINT)
            page.get_by_role("button", name="Pause recording").click()
            expect(page.locator(".toast")).to_be_visible()
            found["toast"] = page.evaluate(FAINT)
            page.locator(".toast").click()
        if address == "events":
            page.locator(".list-page .moment", has_text="Front door").click()
            found["player without footage"] = page.evaluate(FAINT)
            page.keyboard.press("Escape")
            page.locator(".list-page .moment", has_text="Kitchen camera").first.click()
            found["player"] = page.evaluate(FAINT)
            page.keyboard.press("Escape")
    assert {address: faults for address, faults in found.items() if faults} == {}


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_every_text_of_the_settings_can_be_read(visit, home, scheme):
    guest = visit(home, color_scheme=scheme).log_in(ADMIN, ADMIN_PASSWORD)
    draw(guest, offline_alarm={"state": "failed"}, outside={"state": "broken", "reason": "The introducer did not answer.", "needs_update": True})
    page = guest.open("#/settings/theme")
    found = {}
    for section in SECTIONS:
        page.goto(f"/#/settings/{section}")
        expect(page.locator(".settings .box:visible").first).to_be_visible()
        page.wait_for_timeout(300)
        found[section] = page.evaluate(FAINT)
        for name in WINDOWS.get(section, []):
            row(page, name).click()
            expect(dialog(page)).to_be_visible()
            found[f"{section} {name}"] = page.locator(".settings-backdrop").evaluate(FAINT.replace('"body *"', '".settings-dialog *"'))
            page.keyboard.press("Escape")
    assert {name: faults for name, faults in found.items() if faults} == {}


def doors(visit, home, **options):
    """Every page before the login, one after the other: what it is called, and the page itself."""
    guest = visit(home, app=True, **options)
    guest.expected |= {(401, "/login")}
    from_outside(guest)
    page = guest.open()
    yield "from outside", page
    page.get_by_role("button", name="I can't log in").click()
    yield "lost from outside", page
    page.unroute("**/admin/status")
    page.reload()
    page.get_by_label("Password").fill("wrong")
    page.get_by_role("button", name="Log in", exact=True).click()
    expect(page.get_by_role("alert")).to_be_visible()
    yield "wrong password", page
    page.get_by_role("button", name="I can't log in").click()
    page.get_by_role("button", name="Set new password").wait_for()
    yield "lost", page
    page.get_by_role("button", name="Viewer", exact=True).click()
    yield "lost by a viewer", page
    page.evaluate("showLogin('This login took too long. Enter your password again.')")
    yield "message", page
    page.evaluate("showCodeStep('token')")
    page.get_by_label("Code").fill("123 456")
    yield "code", page
    page.get_by_role("button", name="Use a recovery code").click()
    page.get_by_label("Recovery code").fill("WXYZ-WXYZ-WXYZ-WXYZ")
    yield "recovery code", page
    page.evaluate("showSetup()")
    yield "first visit", page
    page.get_by_role("button", name="I missed the setup code").click()
    yield "lost setup code", page
    page.keyboard.press("Escape")
    page.route("**/admin/status", lambda route: route.abort())
    page.reload()
    expect(page.get_by_role("heading", name="No connection")).to_be_visible()
    yield "no answer", page
    page.evaluate("showPhoneBrowser()")
    yield "no app for this phone", page
    page.evaluate("Object.defineProperty(navigator, 'userAgent', { value: 'Android' }); showPhoneBrowser()")
    expect(page.get_by_role("link", name="Get the app")).to_be_visible()
    yield "browser of a phone", page


@pytest.mark.parametrize("content", ["short", "large"])
def test_every_page_before_the_login_fits_every_size(visit, home, content):
    found = {}
    for name, page in doors(visit, home):
        if content == "large":
            page.add_style_tag(content="html { font-size: 125%; }")
        found[name] = faults_on_every_size(page, content != "short")
        cut = page.evaluate("[...document.querySelectorAll('.login input')].filter((each) => each.scrollWidth > each.clientWidth + 1).map((each) => each.id)")
        assert cut == [], name
    assert {name: faults for name, faults in found.items() if faults} == {}


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_every_text_before_the_login_can_be_read(visit, home, scheme):
    found = {name: page.evaluate(FAINT) for name, page in doors(visit, home, color_scheme=scheme)}
    assert {name: faults for name, faults in found.items() if faults} == {}


def test_the_login_stands_in_the_middle(visit, home):
    page = visit(home).open()
    box = page.locator(".login").bounding_box()
    assert abs(box["x"] + box["width"] / 2 - LAPTOP["width"] / 2) < 1
    assert abs(box["y"] + box["height"] / 2 - LAPTOP["height"] / 2) < 2


def test_the_login_has_the_theme_too(visit, home):
    page = visit(home, color_scheme="light").open()
    expect(page.locator("form")).to_be_visible()
    expect(page.locator("body")).to_have_css("background-color", LIGHT)


def test_the_bar_of_the_phone_floats_and_names_the_open_page(phone):
    page = phone.open("#/events")
    bar = page.locator(".nav-bar").bounding_box()
    assert bar["x"] >= 8 and bar["y"] + bar["height"] <= PHONE["height"] - 8
    for name in ("Dashboard", "Cameras", "Events", "Settings"):
        # Also a page without a visible name is found by it
        page.locator("#nav").get_by_role("link", name=name).click()
        expect(page.locator("#nav a.current .nav-name")).to_have_text(name)
        wide = page.locator("#nav .nav-name").evaluate_all("(all) => all.filter((each) => each.offsetWidth > 1).map((each) => each.textContent)")
        assert wide == [name]


def test_the_end_of_every_page_is_above_the_bar(phone):
    page = phone.open("#/dashboard")
    for address, last in (("dashboard", ".dash-lower"), ("camera/cam-kitchen", ".cam-side .more-row"), ("cameras", ".camera-wall"), ("events", ".list-page .box"), ("settings", ".settings-nav")):
        page.goto(f"/#/{address}")
        page.locator(last).wait_for()
        page.wait_for_load_state("networkidle")
        page.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
        end = page.locator(last).bounding_box()
        assert end["y"] + end["height"] <= page.locator(".nav-bar").bounding_box()["y"], address


@pytest.mark.parametrize("name, password", [(ADMIN, ADMIN_PASSWORD), (VIEWER, VIEWER_PASSWORD)])
def test_the_phone_logs_out_in_the_settings(visit, home, name, password):
    page = visit(home, size=PHONE, app=True).log_in(name, password).open("#/dashboard")
    expect(page.locator("#logout")).to_be_hidden()
    page.locator("#nav").get_by_role("link", name="Settings").click()
    page.get_by_role("button", name="Log out").click()
    expect(page.locator("#nav")).to_be_hidden()
    expect(page.locator("#topbar-title")).to_be_hidden()
