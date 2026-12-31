"""The Dashboard shows the state of the home and leads to what it shows, without building itself anew."""
import time

import pytest
from playwright.sync_api import expect

from home import ADMIN, ADMIN_PASSWORD, JPEG, picture


def bring_garage_online(home, **state):
    home.phone("cam-garage", "POST", "heartbeat", json={"battery": 80, "queue_size": 0, **state})


def test_the_title_names_what_matters_most(admin):
    page = admin.open("#/dashboard")
    title = page.locator("#topbar-title")
    expect(title).to_have_text("Garage camera offline")
    bring_garage_online(admin.home, recording=False)
    expect(title).to_have_text("Garage camera paused")
    bring_garage_online(admin.home, recording=True)
    expect(title).to_have_text("All quiet")
    admin.home.event("cam-hallway", time.time() - 20)
    expect(title).to_have_text("Motion: Front door")


def test_the_figures_count_what_the_home_holds(admin):
    page = admin.open("#/dashboard")
    expect(page.locator(".figure", has_text="Cameras")).to_contain_text("2 / 3")
    expect(page.locator(".pips i")).to_have_count(3)
    expect(page.locator(".pips i.gone")).to_have_count(1)
    expect(page.locator(".figure", has_text="Last motion")).to_be_visible()
    motion = page.locator(".figure").nth(1)
    expect(motion.locator("strong")).to_have_text("3+3")
    expect(motion).to_have_attribute("title", "Today 3, yesterday by this hour 0, yesterday in all 0")
    storage = page.locator(".figure", has_text="Storage")
    expect(storage.locator("strong")).to_contain_text("kB")
    expect(storage.locator(".figure-side")).to_be_hidden()


def test_the_storage_shows_how_full_it_is(admin):
    admin.home.ask("PUT", "/admin/settings", json={"quota_bytes": 1_000_000_000_000})
    page = admin.open("#/dashboard")
    storage = page.locator(".figure", has_text="Storage")
    expect(storage.locator("strong")).to_have_text("0 %")
    expect(storage.locator(".meter")).to_be_visible()


@pytest.mark.parametrize("at, address", [(0, "#/cameras?offline=1"), (1, "#/events?day=today"), (3, "#/settings/storage")])
def test_a_figure_opens_its_page(admin, at, address):
    page = admin.open("#/dashboard")
    page.locator(".figure").nth(at).click()
    expect(page).to_have_url(f"{admin.home.url}/{address}")


def test_the_last_motion_opens_its_moment(admin):
    page = admin.open("#/dashboard")
    figure = page.locator(".figure", has_text="Last motion")
    expect(figure.locator("img")).to_be_visible()
    figure.click()
    expect(page).to_have_url(f"{admin.home.url}/#/camera/cam-kitchen?t={int(admin.home.weak_at)}")
    expect(page.locator(".stage-time")).not_to_be_empty()


def test_a_tile_opens_the_camera_and_its_time_the_moment(admin):
    page = admin.open("#/dashboard")
    tile = page.locator(".wall-tile", has_text="Kitchen camera")
    # The link lies over the whole tile
    tile.click(position={"x": 60, "y": 60})
    expect(page).to_have_url(f"{admin.home.url}/#/camera/cam-kitchen")
    page.go_back()
    tile.locator("a.wall-state").click()
    expect(page).to_have_url(f"{admin.home.url}/#/camera/cam-kitchen?t={int(admin.home.weak_at)}")


def test_a_camera_that_is_offline_stands_last_with_its_last_picture(admin):
    admin.home.phone("cam-garage", "POST", "snapshot", content=picture((60, 60, 60)), headers=JPEG)
    page = admin.open("#/dashboard")
    tiles = page.locator(".wall-tile")
    expect(tiles).to_have_count(3)
    garage = tiles.last
    expect(garage).to_contain_text("Garage camera")
    expect(garage.locator(".wall-state")).to_have_text("Offline")
    # Without this, the page would ask for the same old picture every two seconds
    expect(garage.locator("img")).not_to_have_attribute("data-guard", "cam-garage")
    expect(tiles.first.locator("img[data-guard]")).to_have_count(1)


def test_a_camera_without_a_picture_says_so(admin):
    page = admin.open("#/dashboard")
    expect(page.locator(".wall-tile", has_text="Garage camera")).to_contain_text("No picture yet")


def test_the_day_shows_footage_and_motion_and_opens_the_time(admin):
    page = admin.open("#/dashboard")
    lanes = page.locator(".lane")
    expect(lanes).to_have_count(3)
    kitchen = lanes.filter(has_text="Kitchen camera")
    # Three minutes that follow each other are one recording
    expect(kitchen.locator(".recorded")).to_have_count(1)
    expect(kitchen.locator(".motion")).to_have_count(2)
    day = kitchen.locator(".lane-day")
    box, mark = day.bounding_box(), kitchen.locator(".motion").last.bounding_box()
    # Beside the mark, but near enough to mean it. The two marks are a minute apart, so either is right
    day.click(position={"x": mark["x"] - box["x"] + 5, "y": 20})
    moments = [f"{admin.home.url}/#/camera/cam-kitchen?t={int(at)}" for at in (admin.home.weak_at, admin.home.incident_at)]
    page.wait_for_url(lambda url: "?t=" in url)
    assert page.url in moments


def test_the_time_to_come_opens_the_camera_live(admin):
    page = admin.open("#/dashboard")
    day = page.locator(".lane", has_text="Front door").locator(".lane-day")
    day.click(position={"x": day.bounding_box()["width"] - 4, "y": 20})
    expect(page).to_have_url(f"{admin.home.url}/#/camera/cam-hallway")


def test_the_latest_incidents_play(admin):
    page = admin.open("#/dashboard")
    moments = page.locator(".moment")
    expect(moments).to_have_count(3)
    moments.nth(1).click()
    expect(page.locator(".modal .caption")).to_contain_text("Kitchen camera")
    page.keyboard.press("Escape")
    expect(page.locator(".modal")).to_be_hidden()
    page.get_by_role("link", name="All", exact=True).click()
    expect(page).to_have_url(f"{admin.home.url}/#/events")


def test_an_incident_without_footage_says_so(admin):
    page = admin.open("#/dashboard")
    page.locator(".moment", has_text="Front door").click()
    expect(page.locator(".modal .caption")).to_contain_text("Front door")
    expect(page.locator(".modal-note")).to_contain_text("The footage is still on its way.")


def test_news_change_only_what_is_different(admin):
    page = admin.open("#/dashboard")
    expect(page.locator(".moment")).to_have_count(3)
    page.evaluate("document.querySelector('.dash').dataset.same = 'yes'")
    admin.home.event("cam-hallway", time.time() - 30, score=0.8)
    expect(page.locator(".figure").nth(1).locator("strong")).to_have_text("4+4")
    expect(page.locator(".moment").first).to_contain_text("Front door")
    expect(page.locator(".lane", has_text="Front door").locator(".motion")).to_have_count(2)
    expect(page.locator(".dash")).to_have_attribute("data-same", "yes")


def test_a_new_name_reaches_the_open_dashboard(admin):
    page = admin.open("#/dashboard")
    expect(page.locator(".lane")).to_have_count(3)
    setup = {"label": "Pantry", "room_id": admin.home.kitchen, "general_view": False}
    admin.home.ask("PUT", "/admin/guards/cam-kitchen/setup", json=setup)
    for part in (".wall-tile", ".lane", ".moment"):
        expect(page.locator(part, has_text="Pantry").first).to_be_visible()


def test_home_and_away_is_kept(admin):
    page = admin.open("#/dashboard")
    switch = page.locator(".mode-switch")
    switch.get_by_role("button", name="Home").click()
    expect(switch.locator(".on")).to_have_text("Home")
    page.reload()
    expect(switch.locator(".on")).to_have_text("Home")
    switch.get_by_role("button", name="Away").click()
    expect(switch.locator(".on")).to_have_text("Away")
    page.locator("#nav").get_by_role("link", name="Cameras").click()
    expect(switch).to_have_count(0)


def test_without_the_second_factor_the_switch_only_shows(visit, strict_home):
    page = visit(strict_home).log_in(ADMIN, ADMIN_PASSWORD).open("#/dashboard")
    expect(page.locator(".mode-switch .on")).to_have_text("Away")
    expect(page.locator(".mode-switch button:disabled")).to_have_count(2)


def test_a_home_without_cameras_says_what_to_do(admin):
    for guard in ("cam-kitchen", "cam-hallway", "cam-garage"):
        admin.home.ask("DELETE", f"/admin/guards/{guard}")
    page = admin.open("#/dashboard")
    expect(page.locator("#topbar-title")).to_have_text("No cameras")
    expect(page.locator(".dash")).to_contain_text("Pair a phone in Settings")
    expect(page.locator(".figures")).to_be_hidden()


def test_an_open_step_of_the_setup_marks_the_settings(admin):
    page = admin.open("#/dashboard")
    expect(page.locator("#nav-settings")).to_have_class("waits")
