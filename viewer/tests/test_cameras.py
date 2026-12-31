"""The page of all cameras: the choice of a room, the order, and what a tile says."""
import pytest
from playwright.sync_api import expect

from conftest import until
from home import JPEG, picture


def names(page):
    return page.locator(".wall-link")


def setup(home, guard, label, room, general=False):
    home.ask("PUT", f"/admin/guards/{guard}/setup", json={"label": label, "room_id": room, "general_view": general})


def test_the_cameras_stand_room_by_room(admin):
    page = admin.open("#/cameras")
    expect(names(page)).to_have_text(["Front door", "Kitchen camera", "Garage camera"])
    kitchen, garage = page.locator(".wall-tile").nth(1), page.locator(".wall-tile").nth(2)
    until(page, "document.querySelector('.wall-tile img')?.naturalWidth > 0")
    expect(kitchen.locator(".state-dot")).to_have_class("state-dot")
    expect(garage.locator(".wall-state")).to_have_text("Offline")
    expect(garage).to_contain_text("No picture yet")
    kitchen.click(position={"x": 60, "y": 60})
    expect(page).to_have_url(f"{admin.home.url}/#/camera/cam-kitchen")


def test_one_room_is_chosen_and_kept(admin):
    page = admin.open("#/cameras")
    room = page.get_by_label("Room")
    for label, shown in (("Kitchen", ["Kitchen camera"]), ("No room", ["Garage camera"]), ("Hallway", ["Front door"])):
        room.select_option(label=label)
        expect(names(page)).to_have_text(shown)
        expect(room).to_be_focused()
    page.reload()
    expect(names(page)).to_have_text(["Front door"])
    expect(room.locator("option")).to_have_text(["All rooms", "Hallway", "Kitchen", "No room"])
    room.select_option(label="All rooms")
    expect(names(page)).to_have_count(3)


def test_the_events_of_the_chosen_room_open(admin):
    page = admin.open("#/cameras")
    events = page.locator(".filters").get_by_role("link", name="Events")
    page.get_by_label("Room").select_option(label="Kitchen")
    expect(names(page)).to_have_count(1)
    events.click()
    expect(page).to_have_url(f"{admin.home.url}/#/events?room={admin.home.kitchen}")
    expect(page.locator(".list-page .moment")).to_have_count(2)
    page.goto("/#/cameras?room=none")
    events.click()
    expect(page).to_have_url(f"{admin.home.url}/#/events")


def test_an_empty_room_and_a_room_that_is_gone(admin):
    empty = admin.home.ask("POST", "/admin/rooms", json={"name": "Attic"})["id"]
    page = admin.open(f"#/cameras?room={empty}")
    expect(page.locator("#view")).to_contain_text("No cameras here.")
    page.goto("/#/cameras?room=999")
    expect(names(page)).to_have_count(3)
    expect(page.get_by_label("Room")).to_have_value("")


def test_the_dashboard_asks_for_the_offline_cameras_first(admin):
    page = admin.open("#/cameras?offline=1")
    expect(names(page)).to_have_text(["Garage camera", "Front door", "Kitchen camera"])


def test_the_general_view_stands_first(admin):
    home = admin.home
    setup(home, "cam-garage", "Fridge", home.kitchen)
    page = admin.open(f"#/cameras?room={home.kitchen}")
    # Neither its name nor its id would put it there
    expect(names(page)).to_have_text(["Fridge", "Kitchen camera"])
    setup(home, "cam-kitchen", "Whole kitchen", home.kitchen, general=True)
    expect(names(page)).to_have_text(["Whole kitchen", "Fridge"])


def test_the_general_view_borrows_a_picture(admin):
    home = admin.home
    setup(home, "cam-garage", "Whole kitchen", home.kitchen, general=True)
    page = admin.open(f"#/cameras?room={home.kitchen}")
    expect(names(page)).to_have_text(["Whole kitchen", "Kitchen camera"])
    whole = page.locator(".wall-tile").first
    expect(whole.locator(".wall-note")).to_have_text("Shows Kitchen camera")
    # The borrowed picture is a living one
    expect(whole.locator("img")).to_have_attribute("data-guard", "cam-kitchen")
    expect(whole.locator(".wall-state")).to_have_text("Offline")
    home.phone("cam-garage", "POST", "heartbeat", json={"battery": 80, "queue_size": 0})
    home.phone("cam-garage", "POST", "snapshot", content=picture((60, 60, 60)), headers=JPEG)
    expect(whole.locator(".wall-note")).to_have_count(0)
    expect(whole.locator("img")).to_have_attribute("data-guard", "cam-garage")


def test_news_build_only_the_tile_that_changed(admin):
    page = admin.open("#/cameras")
    expect(names(page)).to_have_count(3)
    page.evaluate("document.querySelectorAll('.wall-tile').forEach((tile) => { tile.dataset.same = 'yes'; })")
    admin.home.phone("cam-kitchen", "POST", "heartbeat", json={"battery": 80, "queue_size": 0, "recording": False})
    kitchen = page.locator(".wall-tile", has_text="Kitchen camera")
    expect(kitchen.locator(".wall-state")).to_have_text("Paused")
    expect(kitchen).not_to_have_attribute("data-same", "yes")
    expect(page.locator(".wall-tile[data-same=yes]")).to_have_count(2)


def test_a_new_room_reaches_the_open_page(admin):
    page = admin.open("#/cameras")
    expect(names(page)).to_have_count(3)
    attic = admin.home.ask("POST", "/admin/rooms", json={"name": "Attic"})["id"]
    setup(admin.home, "cam-garage", "Garage camera", attic)
    expect(names(page)).to_have_text(["Garage camera", "Front door", "Kitchen camera"])
    page.get_by_label("Room").select_option(label="Attic")
    expect(names(page)).to_have_text(["Garage camera"])


@pytest.mark.parametrize("who, hint", [("admin", "Pair a phone in Settings"), ("viewer", "No cameras are shared with your account yet.")])
def test_a_page_without_cameras_says_why(request, home, who, hint):
    if who == "admin":
        for guard in ("cam-kitchen", "cam-hallway", "cam-garage"):
            home.phone(guard, "POST", "heartbeat", json={"battery": 80, "queue_size": 0})
            home.ask("DELETE", f"/admin/guards/{guard}")
    else:
        home.ask("PUT", f"/admin/groups/{home.group}", json={"name": "Family", "room_ids": [], "user_ids": [home.viewer]})
    page = request.getfixturevalue(who).open("#/cameras")
    expect(page.locator("#view")).to_contain_text(hint)
