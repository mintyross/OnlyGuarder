"""Every page opens and shows what the home holds, for an admin, a viewer and a phone."""
import pytest
from playwright.sync_api import expect

from conftest import PHONE
from home import ADMIN, ADMIN_PASSWORD

SECTIONS = {
    "theme": "Theme", "guide": "Setup", "storage": "Storage", "alerts": "Alerts", "cameras": "Cameras", "accounts": "People",
    "security": "Security", "outside": "Remote access", "server": "Server",
}


def test_the_navigation_opens_every_page(admin):
    page = admin.open()
    title = page.locator("#topbar-title")
    # The Dashboard has the state of the home as its title
    for name, text in (("Cameras", "Cameras"), ("Events", "Events"), ("Settings", "Settings"), ("Dashboard", "Garage camera offline")):
        page.locator("#nav").get_by_role("link", name=name).click()
        expect(title).to_have_text(text)
        expect(page.locator("#nav a.current .nav-name")).to_have_text(name)
        expect(page.locator("#nav a[aria-current=page]")).to_have_count(1)


@pytest.mark.parametrize("section, title", SECTIONS.items())
def test_every_section_of_the_settings_opens(admin, section, title):
    page = admin.open("#/settings/storage")
    page.locator(".settings-nav").get_by_role("link", name=title).click()
    expect(page.get_by_role("region", name=title, exact=True).locator(".box").first).to_be_visible()
    expect(page.locator(".settings-nav [aria-current] .item-name")).to_have_text(title)
    expect(page.locator(".settings")).not_to_contain_text("Loading…")
    # In a new home nothing has gone wrong yet
    expect(page.locator(".settings .alert, .toast")).to_have_count(0)


def test_a_viewer_sees_only_the_rooms_of_the_group(viewer):
    page = viewer.open("#/dashboard")
    expect(page.locator(".figure", has_text="Cameras")).to_contain_text("1 / 1")
    expect(page.locator(".figure", has_text="Storage")).to_have_count(0)
    expect(page.locator(".wall-tile")).to_have_count(1)
    expect(page.locator(".lane")).to_have_count(1)
    expect(page.locator(".mode-switch")).to_have_count(0)
    viewer.open("#/cameras")
    expect(page.locator(".wall-tile")).to_have_count(1)
    expect(page.locator("#view")).not_to_contain_text("Front door")
    page.goto("/#/camera/cam-hallway")
    expect(page.locator("#view")).to_contain_text("This camera is not available to your account.")


def test_a_viewer_cannot_change_a_camera(viewer):
    page = viewer.open("#/camera/cam-kitchen")
    page.get_by_role("button", name="Camera", exact=True).click()
    expect(page.locator(".cam-side")).to_contain_text("Only admin users can change this camera.")
    expect(page.get_by_role("button", name="Pause recording")).to_have_count(0)
    choices = page.locator(".control button")
    expect(choices).to_have_count(14)
    assert all(each.is_disabled() for each in choices.all())


def test_a_viewer_has_only_the_theme_and_the_own_security_in_the_settings(viewer):
    page = viewer.open("#/settings")
    expect(page.locator(".settings-nav a")).to_have_text(["Theme", "Security"])
    page.goto("/#/settings/accounts")
    expect(page.locator("#view")).to_contain_text("Only admin users can open this page.")
    page.get_by_role("link", name="Open Security").click()
    expect(page.get_by_role("region", name="Security")).to_contain_text("Second factor")


def test_the_pages_fit_on_a_phone(phone):
    page = phone.open("#/dashboard")
    for address in ("dashboard", "cameras", "camera/cam-kitchen", "events", *(f"settings/{name}" for name in SECTIONS)):
        page.goto(f"/#/{address}")
        page.wait_for_load_state("networkidle")
        wide = page.evaluate("document.documentElement.scrollWidth")
        assert wide <= PHONE["width"], f"{address} is {wide} wide"


def test_the_settings_on_a_phone_are_a_list_with_a_way_back(phone):
    page = phone.open("#/settings")
    rows = page.locator(".settings-nav a")
    expect(rows).to_have_count(len(SECTIONS))
    expect(page.locator("#topbar-title")).to_have_text("Settings")
    rows.filter(has_text="Cameras").click()
    expect(page.locator("#topbar-title")).to_have_text("Cameras")
    expect(page.locator(".settings .item", has_text="Kitchen camera")).to_be_visible()
    page.get_by_role("button", name="Back to the settings").click()
    expect(rows).to_have_count(len(SECTIONS))
    page.get_by_role("button", name="App settings").click()
    assert page.evaluate("window.appSettingsOpened")


def test_a_phone_browser_is_sent_to_the_app(visit, home):
    page = visit(home, size=PHONE, user_agent="Mozilla/5.0 (Linux; Android 13) Mobile").open()
    expect(page.get_by_role("heading", name="Use the app")).to_be_visible()
    expect(page.locator("form")).to_have_count(0)


def go_back(page):
    """What the Viewer app does when somebody goes back. False closes the app."""
    return page.evaluate("onlyGuarderBack()")


def test_going_back_in_the_app_follows_the_way_that_was_taken(phone):
    page = phone.open("#/dashboard")
    title = page.locator("#topbar-title")
    page.locator(".nav a[data-route=settings]").click()
    page.locator(".settings-nav a", has_text="Cameras").click()
    expect(title).to_have_text("Cameras")
    # Its own arrow leads back too, and does not count as a way forward
    page.get_by_role("button", name="Back to the settings").click()
    expect(title).to_have_text("Settings")
    page.locator(".settings-nav a", has_text="Cameras").click()
    page.locator(".settings .item", has_text="Kitchen camera").click()
    page.get_by_role("dialog").get_by_role("button", name="Remove phone").click()
    for windows in (1, 0):
        assert go_back(page)
        expect(page.locator(".settings-dialog")).to_have_count(windows)
    expect(title).to_have_text("Cameras")
    assert go_back(page)
    expect(title).to_have_text("Settings")
    assert go_back(page)
    expect(page.locator(".dash")).to_be_visible()
    assert not go_back(page)


@pytest.mark.parametrize("address, steps", [
    ("camera/cam-kitchen", ["cameras", "dashboard"]), ("settings/cameras", ["settings", "dashboard"]), ("events", ["dashboard"]),
])
def test_going_back_from_a_page_that_was_opened_directly(phone, address, steps):
    page = phone.open(f"#/{address}")
    expect(page.locator("#view > *").first).to_be_visible()
    for step in steps:
        assert go_back(page)
        expect(page).to_have_url(f"{phone.home.url}/#/{step}")
    assert not go_back(page)


def test_going_back_closes_the_player_and_the_notifications_first(phone):
    page = phone.open("#/events")
    page.locator(".list-page .moment").first.click()
    expect(page.locator(".modal")).to_be_visible()
    assert go_back(page)
    expect(page.locator(".modal")).to_be_hidden()
    page.get_by_role("button", name="Notifications").click()
    expect(page.locator("#notif-panel")).to_be_visible()
    assert go_back(page)
    expect(page.locator("#notif-panel")).to_be_hidden()
    expect(page.locator("#topbar-title")).to_have_text("Events")


def test_going_back_asks_about_unsaved_changes(phone):
    page = phone.open("#/settings")
    page.locator(".settings-nav a", has_text="Storage").click()
    page.locator(".settings .stepper button").last.click()
    expect(page.locator(".save-bar")).to_be_visible()
    assert go_back(page)
    page.get_by_role("dialog", name="Discard unsaved changes?").get_by_role("button", name="Leave without saving").click()
    expect(page.locator("#topbar-title")).to_have_text("Settings")


def test_going_back_leaves_the_app_from_the_login(visit, home):
    page = visit(home, size=PHONE, app=True).open()
    expect(page.get_by_role("heading", name="Log in")).to_be_visible()
    assert not go_back(page)


@pytest.mark.parametrize("height", [340, 700])
def test_the_frame_of_the_settings_stays_while_the_page_scrolls(admin, height):
    page = admin.open("#/settings/people")
    page.set_viewport_size({"width": 1280, "height": height})
    expect(page.locator(".settings .item").first).to_be_visible()
    page.evaluate("document.querySelector('.settings').style.minHeight = '2000px'")
    for place in (0, 300, 99_999):
        page.evaluate(f"scrollTo(0, {place})")
        bar, menu = page.locator(".topbar").bounding_box(), page.locator(".settings-nav").bounding_box()
        assert bar["y"] == 0
        assert (menu["y"], menu["y"] + menu["height"]) == (bar["height"], height)


@pytest.mark.parametrize("size", [(915, 340), (915, 412), (1280, 600)])
def test_the_rail_shows_everything_on_a_phone_on_its_side(admin, size):
    page = admin.open("#/dashboard")
    page.set_viewport_size({"width": size[0], "height": size[1]})
    mark = page.locator(".nav-brand svg").bounding_box()
    assert mark["y"] >= 0 and mark["height"] == 28
    leave = page.locator("#logout").bounding_box()
    assert leave["y"] + leave["height"] <= size[1]
    places = [each.bounding_box() for each in page.locator(".nav-bar > *").all()]
    assert all(above["y"] + above["height"] <= below["y"] + 0.5 for above, below in zip(places, places[1:]))


@pytest.fixture
def moving(visit, home):
    """A phone whose owner did not switch movement off."""
    return visit(home, size=PHONE, app=True, has_touch=True, reduced_motion="no-preference").log_in(ADMIN, ADMIN_PASSWORD)


def test_a_page_and_a_window_come_and_go_softly(moving):
    page = moving.open("#/settings/cameras")
    camera = page.locator(".settings .item", has_text="Kitchen camera")
    camera.click()
    window = page.locator(".settings-dialog")
    assert page.evaluate("document.querySelector('.settings-dialog').getAnimations().length") == 1
    window.get_by_role("button", name="Remove phone").click()
    # The second window takes the place of the first one without a flash
    assert page.evaluate("getComputedStyle([...document.querySelectorAll('.settings-backdrop')].at(-1)).animationName") == "none"
    for _ in range(2):
        page.keyboard.press("Escape")
    # It is closed at once, although it can still be seen for a moment
    assert page.evaluate("openWindows.length") == 0
    camera.click(timeout=1000)
    page.keyboard.press("Escape")
    expect(window).to_have_count(0)
    page.goto("/#/dashboard")
    assert page.evaluate("document.querySelector('.dash').getAnimations().length") == 1


def test_a_window_is_pulled_down_with_a_finger(moving):
    page = moving.open("#/settings/cameras")
    row = page.locator(".settings .item", has_text="Kitchen camera")
    line = page.context.new_cdp_session(page)
    window = page.locator(".settings-dialog")

    def pull(far):
        page.wait_for_timeout(350)
        head = window.locator(".box-head").bounding_box()
        for step in range(6):
            point = {"x": 120, "y": head["y"] + 20 + far * step / 5}
            line.send("Input.dispatchTouchEvent", {"type": "touchMove" if step else "touchStart", "touchPoints": [point]})
            page.wait_for_timeout(20)
        line.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})

    row.click()
    page.wait_for_timeout(350)
    place = window.bounding_box()["y"]
    pull(50)
    page.wait_for_timeout(300)
    assert window.bounding_box()["y"] == place
    pull(200)
    expect(window).to_have_count(0)


def test_the_timeline_arrives_exactly_at_the_step(moving):
    page = moving.open("#/camera/cam-kitchen")
    expect(page.locator(".tl-seg")).to_have_count(1)
    wide = "document.querySelector('.timeline-track').offsetWidth / document.querySelector('.timeline-wrap').clientWidth"
    for step, zoom in (("1 h", 24), ("24 h", 1)):
        button = page.get_by_role("button", name=step, exact=True)
        button.click()
        expect(button).to_have_attribute("aria-pressed", "true")
        page.wait_for_function(f"Math.abs({wide} - {zoom}) < 0.05")
    expect(page.locator(".timeline-wrap")).to_have_class("timeline-wrap")
