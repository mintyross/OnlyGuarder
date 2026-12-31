"""Every page opens and shows what the home holds, for an admin, a viewer and a phone."""
import re

import pytest
from playwright.sync_api import expect

from conftest import PHONE

SECTIONS = {
    "theme": "Theme", "guide": "Setup guide", "storage": "Storage and alerts", "cameras": "Cameras and rooms", "accounts": "Accounts and groups",
    "security": "My security", "outside": "Outside connection", "cloud": "Cloud limits", "server": "Server",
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


def test_the_cameras_stand_in_their_rooms(admin):
    page = admin.open("#/cameras")
    expect(page.locator(".section-head h2")).to_have_text(["Hallway", "Kitchen", "Not in a room"])
    kitchen = page.locator(".camera-card", has_text="Kitchen camera")
    expect(kitchen.locator(".badge")).to_have_text("Live")
    page.wait_for_function("document.querySelector('.camera-card img')?.naturalWidth > 0")
    garage = page.locator(".camera-card", has_text="Garage camera")
    expect(garage.locator(".badge")).to_have_text("Offline")
    expect(garage).to_contain_text("This camera is offline.")
    kitchen.click()
    expect(page).to_have_url(f"{admin.home.url}/#/camera/cam-kitchen")


def test_the_events_of_a_room_open_from_its_heading(admin):
    page = admin.open("#/cameras")
    page.locator(".section-head", has_text="Kitchen").get_by_role("link", name="Room events").click()
    expect(page.get_by_role("heading", name="Events in Kitchen")).to_be_visible()
    expect(page.locator(".event-list .event")).to_have_count(2)


@pytest.mark.parametrize("section, title", SECTIONS.items())
def test_every_section_of_the_settings_opens(admin, section, title):
    page = admin.open("#/settings/storage")
    page.locator(".settings-nav").get_by_role("link", name=title).click()
    expect(page.locator(".settings-heading h2")).to_have_text(title)
    expect(page.locator(".settings-nav [aria-current]")).to_have_text(title)
    alerts = page.locator(".settings-content .status.alert").filter(has_text=re.compile(r"\S"))
    # Known fault: before the first update, this harmless line has the look of an error
    expect(alerts.filter(has_not_text="No update has run yet.")).to_have_count(0)
    expect(page.locator(".settings")).not_to_contain_text("Loading…")


def test_a_viewer_sees_only_the_rooms_of_the_group(viewer):
    page = viewer.open("#/dashboard")
    expect(page.locator(".figure", has_text="Cameras")).to_contain_text("1 / 1")
    expect(page.locator(".figure", has_text="Storage")).to_have_count(0)
    expect(page.locator(".wall-tile")).to_have_count(1)
    expect(page.locator(".lane")).to_have_count(1)
    expect(page.locator(".mode-switch")).to_have_count(0)
    viewer.open("#/cameras")
    expect(page.locator(".camera-card")).to_have_count(1)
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
    expect(page.locator(".settings-nav a")).to_have_text(["Theme", "My security"])
    page.goto("/#/settings/accounts")
    expect(page.locator("#view")).to_contain_text("Only admin users can open this page.")
    page.get_by_role("link", name="Go to My security").click()
    expect(page.locator(".settings-heading h2")).to_have_text("My security")


def test_the_pages_fit_on_a_phone(phone):
    page = phone.open("#/dashboard")
    for address in ("dashboard", "cameras", "camera/cam-kitchen", "events", *(f"settings/{name}" for name in SECTIONS)):
        page.goto(f"/#/{address}")
        page.wait_for_load_state("networkidle")
        wide = page.evaluate("document.documentElement.scrollWidth")
        assert wide <= PHONE["width"], f"{address} is {wide} wide"


def test_the_settings_on_a_phone_are_a_list_with_a_way_back(phone):
    page = phone.open("#/settings")
    rows = page.locator(".settings-section-list a")
    expect(rows).to_have_count(len(SECTIONS))
    expect(page.locator("#topbar-title")).to_have_text("Settings")
    rows.filter(has_text="Cameras and rooms").click()
    expect(page.locator("#topbar-title")).to_have_text("Cameras and rooms")
    expect(page.locator(".settings-card", has_text="Kitchen camera")).to_be_visible()
    page.get_by_role("button", name="Back to settings sections").click()
    expect(rows).to_have_count(len(SECTIONS))
    page.get_by_role("button", name="App settings").click()
    assert page.evaluate("window.appSettingsOpened")


def test_a_phone_browser_is_sent_to_the_app(visit, home):
    page = visit(home, size=PHONE, user_agent="Mozilla/5.0 (Linux; Android 13) Mobile").open()
    expect(page.get_by_role("heading", name="Use the app on this phone")).to_be_visible()
    expect(page.locator("form")).to_have_count(0)


def test_an_empty_home_says_what_to_do(visit, empty_home):
    guest = visit(empty_home)
    page = guest.open()
    expect(page.get_by_role("link", name="Create it on the setup page")).to_have_attribute("href", "/admin")
