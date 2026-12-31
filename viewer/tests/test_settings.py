"""The settings: every form is saved, the server has it afterwards, and the page says so."""
import re

import pytest
from playwright.sync_api import expect

from conftest import PHONE
from home import ADMIN, ADMIN_PASSWORD, VIEWER


@pytest.fixture
def settings(admin):
    def open_section(name):
        page = admin.open(f"#/settings/{name}")
        expect(page.locator(".settings .box:visible").first).to_be_visible()
        return page

    return open_section


def said(page, text):
    expect(page.locator(".toast")).to_have_text(text)


def dialog(page):
    return page.get_by_role("dialog").last


def row(page, name):
    return page.locator(".settings .item", has=page.locator(".item-name", has_text=re.compile(f"^{re.escape(name)}$")))


def press(page, name):
    dialog(page).get_by_role("button", name=name, exact=True).click()


def save(page):
    page.locator(".save-bar").get_by_role("button", name="Save").click()


def test_the_storage_limit_is_saved(settings, home):
    page = settings("storage")
    expect(page.locator(".save-bar")).to_be_hidden()
    expect(page.get_by_label("Storage limit", exact=True)).to_have_attribute("placeholder", "No limit")
    page.get_by_role("button", name="Storage limit, more").click()
    expect(page.get_by_label("Storage limit", exact=True)).to_have_value("50")
    expect(page.locator(".save-bar")).to_contain_text("Unsaved")
    save(page)
    said(page, "Saved.")
    expect(page.locator(".save-bar")).to_be_hidden()
    saved = home.ask("GET", "/admin/settings")
    assert (saved["quota_bytes"], saved["alert_min_score"], saved["incident_gap_seconds"]) == (50_000_000_000, 0.5, 2)
    expect(page.locator(".settings")).to_contain_text("Free50.00 GB")
    page.locator(".toast").click()
    page.get_by_label("Storage limit", exact=True).fill("")
    save(page)
    said(page, "Saved.")
    assert home.ask("GET", "/admin/settings")["quota_bytes"] is None


@pytest.mark.parametrize("wrong", ["0", "0,0", "-5", "many"])
def test_a_storage_limit_that_would_delete_everything_is_refused(settings, home, wrong):
    page = settings("storage")
    page.get_by_label("Storage limit", exact=True).fill(wrong)
    save(page)
    expect(page.get_by_role("alert")).to_have_text("Enter a number above 0, or leave it empty for no limit.")
    assert home.ask("GET", "/admin/settings")["quota_bytes"] is None
    assert len(home.ask("GET", "/guards/cam-kitchen/segments")) == 3


def test_the_alerts_are_saved(settings, home):
    page = settings("alerts")
    page.get_by_label("Alert from motion score", exact=True).fill("0,8")
    page.get_by_label("Alert from motion score", exact=True).press("ArrowUp")
    for _ in range(3):
        page.get_by_role("button", name="Incident gap, more").click()
    save(page)
    said(page, "Saved.")
    saved = home.ask("GET", "/admin/settings")
    assert (saved["quota_bytes"], saved["alert_min_score"], saved["incident_gap_seconds"]) == (None, 0.85, 5)


def test_a_wrong_value_is_not_saved(settings, home):
    page = settings("alerts")
    before = home.ask("GET", "/admin/settings")
    score = page.get_by_label("Alert from motion score", exact=True)
    score.fill("7")
    page.get_by_label("Incident gap", exact=True).fill("1.5")
    save(page)
    expect(page.get_by_role("alert")).to_have_text(["Enter a number from 0 to 1.", "Enter a whole number of seconds from 0 to 3600."])
    score.fill("0.4")
    expect(page.get_by_role("alert")).to_have_text(["Enter a whole number of seconds from 0 to 3600."])
    page.get_by_role("button", name="Discard").click()
    expect(score).to_have_value(str(before["alert_min_score"]))
    expect(page.locator(".save-bar")).to_be_hidden()
    assert home.ask("GET", "/admin/settings") == before


def test_leaving_with_unsaved_changes_asks_first(settings):
    page = settings("storage")
    page.get_by_label("Storage limit", exact=True).fill("20")
    page.locator("#nav").get_by_role("link", name="Cameras").click()
    expect(dialog(page)).to_contain_text("Discard unsaved changes?")
    press(page, "Stay")
    expect(page.get_by_label("Storage limit", exact=True)).to_have_value("20")
    page.locator("#nav").get_by_role("link", name="Cameras").click()
    press(page, "Leave without saving")
    expect(page.locator(".wall-tile")).to_have_count(3)
    expect(page.locator("body")).not_to_have_class("unsaved")


def test_the_bar_to_save_takes_the_place_of_the_menu_on_a_phone(phone):
    page = phone.open("#/settings/storage")
    page.get_by_role("button", name="Storage limit, more").click()
    expect(page.locator("#nav")).to_be_hidden()
    bar = page.locator(".save-bar").bounding_box()
    assert bar["x"] >= 8 and bar["y"] + bar["height"] <= PHONE["height"] - 8
    page.get_by_role("button", name="Back to the settings").click()
    press(page, "Stay")
    save(page)
    expect(page.locator("#nav")).to_be_visible()


def test_footage_is_cleaned_up_as_chosen(settings, home):
    page = settings("storage")
    row(page, "Clean up").click()
    boxes = dialog(page).get_by_role("checkbox")
    expect(boxes).to_have_count(3)
    # The recordings with the lowest score come first, so the last one has the strongest motion
    boxes.last.uncheck()
    expect(dialog(page)).to_contain_text("2 selected")
    press(page, "Delete")
    expect(dialog(page)).to_contain_text("Delete 2 recordings?")
    press(page, "Delete")
    expect(page.locator(".toast")).to_contain_text("Deleted 2 recordings")
    assert [each["id"] for each in home.ask("GET", "/guards/cam-kitchen/segments")] == [home.segments[1]]


def test_a_camera_is_renamed_and_moved(settings, home):
    page = settings("cameras")
    row(page, "Garage camera").click()
    general = dialog(page).get_by_label("General view of the room")
    expect(general).to_be_disabled()
    dialog(page).get_by_label("Room", exact=True).select_option(label="Hallway")
    general.check()
    dialog(page).get_by_label("Name", exact=True).fill("Back door")
    press(page, "Max")
    press(page, "Save")
    said(page, "Back door was saved.")
    expect(row(page, "Back door")).to_contain_text("Hallway")
    camera = next(each for each in home.ask("GET", "/admin/guards") if each["guard_id"] == "cam-garage")
    assert (camera["label"], camera["room_id"], camera["general_view"], camera["motion_sensitivity"]) == ("Back door", home.hallway, True, "maximum")


def test_the_details_of_a_camera_are_shown(settings):
    page = settings("cameras")
    row(page, "Kitchen camera").click()
    press(page, "Details")
    expect(dialog(page)).to_contain_text("Idcam-kitchen")
    expect(dialog(page)).to_contain_text("Battery80 %")
    page.keyboard.press("Escape")
    expect(dialog(page).get_by_label("Name", exact=True)).to_have_value("Kitchen camera")


def test_a_camera_is_removed_and_its_footage_stays(settings, admin):
    # Its live picture is gone, and the page may still ask for it
    admin.expected.add((404, "/guards/cam-kitchen/snapshot"))
    page = settings("cameras")
    row(page, "Kitchen camera").click()
    press(page, "Remove phone")
    press(page, "Remove phone")
    said(page, "Kitchen camera was removed.")
    expect(row(page, "Kitchen camera")).to_have_count(0)
    page.goto("/#/cameras")
    expect(page.locator(".wall-tile")).to_have_count(2)
    page.get_by_label("Room").select_option(label="Removed")
    expect(page.locator(".wall-tile")).to_contain_text("Its footage remains")
    page.locator(".wall-tile", has_text="Removed").click()
    expect(page.locator(".tl-seg")).to_have_count(1)
    expect(page.locator(".live-frame")).to_contain_text("This camera was removed.")
    expect(page.get_by_role("button", name="Pause recording")).to_have_count(0)
    page.get_by_role("button", name="Camera", exact=True).click()
    expect(page.locator(".cam-side")).to_contain_text("Its recorded footage stays")


def test_rooms_are_added_and_removed(settings, home):
    page = settings("cameras")
    row(page, "Add room").click()
    press(page, "Add room")
    expect(dialog(page)).to_contain_text("Enter a room name.")
    dialog(page).get_by_label("Room name").fill("Cellar")
    press(page, "Add room")
    expect(row(page, "Cellar")).to_contain_text("0")
    assert "Cellar" in [room["name"] for room in home.ask("GET", "/admin/rooms")]
    row(page, "Cellar").click()
    press(page, "Remove room")
    press(page, "Remove room")
    expect(row(page, "Cellar")).to_have_count(0)
    assert "Cellar" not in [room["name"] for room in home.ask("GET", "/admin/rooms")]


def test_a_change_of_the_rooms_is_confirmed(settings):
    page = settings("cameras")
    row(page, "Add room").click()
    dialog(page).get_by_label("Room name").fill("Cellar")
    press(page, "Add room")
    expect(row(page, "Cellar")).to_be_visible()
    # Longer than the page takes to notice the change
    page.wait_for_timeout(4000)
    expect(page.locator(".toast")).to_have_text("Cellar was added.", timeout=100)


def test_a_change_from_elsewhere_appears_but_not_under_a_window(settings, home):
    page = settings("cameras")
    row(page, "Kitchen camera").click()
    dialog(page).get_by_label("Name", exact=True).fill("Half a na")
    setup = {"label": "Barn", "room_id": None, "general_view": False}
    with page.expect_response("**/layout"):
        home.ask("PUT", "/admin/guards/cam-garage/setup", json=setup)
    page.wait_for_timeout(3500)
    expect(dialog(page).get_by_label("Name", exact=True)).to_have_value("Half a na")
    expect(row(page, "Garage camera")).to_have_count(1)
    page.keyboard.press("Escape")
    expect(row(page, "Barn")).to_be_visible()


def test_a_motion_does_not_build_the_page_again(settings, home):
    page = settings("storage")
    row(page, "Clean up").focus()
    with page.expect_response(lambda reply: reply.url.endswith("/layout") and "Barn" in reply.text()):
        home.ask("PUT", "/admin/guards/cam-garage/setup", json={"label": "Barn", "room_id": None, "general_view": False})
        home.event("cam-hallway", home.footage_from + 900)
    page.wait_for_timeout(500)
    expect(row(page, "Clean up")).to_be_focused()


def test_a_pairing_code_pairs_a_new_phone(settings, home):
    page = settings("cameras")
    row(page, "Pair a phone").click()
    expect(dialog(page).get_by_label("Guard id")).to_have_value("guard-1")
    press(page, "Create code")
    code = dialog(page).locator(".code").inner_text()
    home.ask("POST", "/pairing/complete", json={"guard_id": "guard-1", "code": code})
    press(page, "Done")
    expect(page.get_by_role("dialog")).to_have_count(0)
    assert "guard-1" in [guard["guard_id"] for guard in home.ask("GET", "/admin/guards")]
    expect(row(page, "guard-1")).to_be_visible()


@pytest.mark.parametrize("way", ["by its id", "from its window"])
def test_a_phone_is_replaced_only_after_a_question(settings, home, way):
    page = settings("cameras")
    if way == "by its id":
        row(page, "Pair a phone").click()
        dialog(page).get_by_label("Guard id").fill("cam-garage")
        press(page, "Create code")
    else:
        row(page, "Garage camera").click()
        press(page, "Replace the phone")
    expect(dialog(page)).to_contain_text("Replace the phone of Garage camera?")
    press(page, "Cancel")
    expect(page.locator(".code")).to_have_count(0)
    press(page, "Create code" if way == "by its id" else "Replace the phone")
    press(page, "Replace the phone")
    code = page.locator(".code").inner_text()
    home.ask("POST", "/pairing/complete", json={"guard_id": "cam-garage", "code": code})


def test_an_account_is_added_changed_and_deleted(settings, home):
    page = settings("accounts")
    row(page, "Add account").click()
    dialog(page).get_by_label("Username").fill("ben")
    dialog(page).get_by_label("Password").fill("short")
    press(page, "Add account")
    expect(dialog(page)).to_contain_text("The password must be at least 8 characters.")
    dialog(page).get_by_label("Password").fill("long-enough-for-ben")
    press(page, "Add account")
    said(page, 'Account "ben" was added.')
    expect(row(page, "ben")).to_contain_text("Viewer")
    row(page, "ben").click()
    press(page, "Admin")
    dialog(page).get_by_label("Family").check()
    press(page, "Save")
    expect(row(page, "ben")).to_contain_text("Admin")
    ben = next(user for user in home.ask("GET", "/admin/users") if user["username"] == "ben")
    group = home.ask("GET", "/admin/groups")[0]
    assert (group["name"], group["room_ids"], sorted(group["user_ids"])) == ("Family", [home.kitchen], sorted([home.viewer, ben["id"]]))
    row(page, "ben").click()
    dialog(page).get_by_label("Family").uncheck()
    press(page, "Save")
    expect(page.get_by_role("dialog")).to_have_count(0)
    assert home.ask("GET", "/admin/groups")[0]["user_ids"] == [home.viewer]
    row(page, "ben").click()
    press(page, "Delete account")
    press(page, "Delete account")
    said(page, 'Account "ben" was deleted.')
    assert "ben" not in [user["username"] for user in home.ask("GET", "/admin/users")]


def test_a_new_password_for_an_account_works(settings, visit, home):
    page = settings("accounts")
    row(page, VIEWER).click()
    press(page, "New password")
    press(page, "Generate")
    password = dialog(page).get_by_label("New password").input_value()
    press(page, "Reset password")
    expect(dialog(page).locator(".settings-password-value")).to_have_text(password)
    press(page, "Done")
    visit(home).log_in(VIEWER, password)


def test_a_group_opens_another_room(settings, home):
    page = settings("accounts")
    row(page, "Family").click()
    dialog(page).get_by_label("Hallway").check()
    press(page, "Save")
    said(page, "Saved.")
    expect(row(page, "Family")).to_contain_text("2 rooms")
    group = home.ask("GET", "/admin/groups")[0]
    assert (sorted(group["room_ids"]), group["user_ids"]) == (sorted([home.kitchen, home.hallway]), [home.viewer])
    row(page, "Add group").click()
    dialog(page).get_by_label("Group name").fill("Neighbours")
    press(page, "Add group")
    said(page, 'Group "Neighbours" was added.')
    row(page, "Neighbours").click()
    press(page, "Delete group")
    press(page, "Delete group")
    said(page, 'Group "Neighbours" was deleted.')


def test_the_own_password_is_changed(settings, visit, home):
    page = settings("security")
    row(page, "Password").click()
    dialog(page).get_by_label("New password, at least 8 characters").fill("another-good-one")
    dialog(page).get_by_label("Again").fill("a-different-one")
    press(page, "Change password")
    expect(dialog(page)).to_contain_text("The two passwords are not the same.")
    dialog(page).get_by_label("Again").fill("another-good-one")
    dialog(page).get_by_label("Again").press("Enter")
    said(page, "Your password was changed. Your other devices were signed out.")
    visit(home).log_in(ADMIN, "another-good-one")


def test_a_device_is_removed(settings, visit, home):
    other = visit(home).log_in(ADMIN, ADMIN_PASSWORD)
    page = settings("security")
    devices = page.locator(".settings .box", has=page.get_by_role("heading", name="Signed in")).locator(".item")
    # The browser of this test, the other one, and the one that furnished the home
    expect(devices).to_have_count(3)
    expect(devices.filter(has_text="This one")).to_have_count(1)
    devices.filter(has_not_text="This one").first.click()
    press(page, "Remove")
    press(page, "Remove")
    expect(devices).to_have_count(2)
    other.context.close()


def test_the_update_button_starts_the_updater(settings, home):
    page = settings("server")
    # Nothing has gone wrong before the first update, so nothing is said
    expect(page.locator(".settings")).to_contain_text("No update yet")
    expect(page.locator(".settings")).not_to_contain_text("No update has run yet.")
    row(page, "Update server").click()
    assert home.updates_started == []
    press(page, "Update")
    expect(page.locator(".loading")).to_be_visible()
    expect(row(page, "Update server")).to_be_disabled()
    assert len(home.updates_started) == 1
    row(page, "Log").click()
    expect(page.locator(".log")).to_have_text("No log yet.")


def test_the_session_is_extended(settings):
    page = settings("server")
    session = page.locator(".settings .box", has=page.get_by_role("heading", name="Session"))
    expect(session).to_contain_text(ADMIN)
    with page.expect_response(lambda reply: reply.url.endswith("/session/extend") and reply.ok):
        row(page, "Extend").click()
    said(page, "Session extended.")


def test_the_windows_hold_the_keyboard(settings):
    page = settings("cameras")
    row(page, "Add room").click()
    for _ in range(4):
        page.keyboard.press("Tab")
        assert page.evaluate("document.querySelector('[role=dialog]').contains(document.activeElement)")
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(row(page, "Add room")).to_be_focused()


def test_only_the_newest_window_is_visible_and_closes(settings):
    page = settings("cameras")
    row(page, "Hallway").focus()
    page.keyboard.press("Enter")
    expect(dialog(page).get_by_role("button", name="Remove room")).to_be_focused()
    page.keyboard.press("Enter")
    windows = page.locator(".settings-dialog")
    expect(windows).to_have_count(2)
    expect(windows.first).to_be_hidden()
    expect(windows.last).to_be_visible()
    page.keyboard.press("Escape")
    expect(windows).to_have_count(1)
    expect(windows).to_be_visible()
    expect(dialog(page).get_by_role("button", name="Remove room")).to_be_focused()
    page.keyboard.press("Escape")
    expect(row(page, "Hallway")).to_be_focused()
