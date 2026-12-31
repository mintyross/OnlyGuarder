"""The settings: every form is saved, and the server has it afterwards."""
import pytest
from playwright.sync_api import expect

from home import ADMIN, ADMIN_PASSWORD, VIEWER


@pytest.fixture
def settings(admin):
    def open_section(name):
        page = admin.open(f"#/settings/{name}")
        expect(page.locator(".settings-heading")).to_be_visible()
        return page

    return open_section


def said(page, text):
    expect(page.locator(".settings-content > .status")).to_have_text(text)


def dialog(page):
    return page.get_by_role("dialog").last


def choose(page, row, action):
    page.get_by_role("button", name=f"Actions for {row}").click()
    page.get_by_role("menuitem", name=action).click()


def test_the_storage_limit_and_the_alerts_are_saved(settings, home):
    page = settings("storage")
    save = page.get_by_role("button", name="Save", exact=True)
    expect(save).to_be_hidden()
    page.get_by_label("Storage limit").fill("50")
    page.get_by_label("Alert from motion score").fill("0.8")
    page.get_by_label("Incident gap").fill("30")
    expect(page.locator(".settings-savebar")).to_contain_text("Unsaved changes")
    save.click()
    said(page, "Saved.")
    saved = home.ask("GET", "/admin/settings")
    assert (saved["quota_bytes"], saved["alert_min_score"], saved["incident_gap_seconds"]) == (50_000_000_000, 0.8, 30)
    expect(page.locator(".settings-usage-line")).to_contain_text("/ 50.00 GB")


def test_a_wrong_value_is_not_saved(settings, home):
    page = settings("storage")
    before = home.ask("GET", "/admin/settings")
    page.get_by_label("Alert from motion score").fill("7")
    page.get_by_role("button", name="Save", exact=True).click()
    said(page, "Fix the highlighted fields before saving.")
    expect(page.locator(".settings-error:visible")).to_have_text("Enter a number from 0 to 1.")
    page.get_by_role("button", name="Discard").click()
    expect(page.get_by_label("Alert from motion score")).to_have_value(str(before["alert_min_score"]))
    assert home.ask("GET", "/admin/settings") == before


def test_leaving_with_unsaved_changes_asks_first(settings):
    page = settings("storage")
    page.get_by_label("Storage limit").fill("20")
    page.locator("#nav").get_by_role("link", name="Cameras").click()
    expect(dialog(page)).to_contain_text("Discard unsaved changes?")
    page.get_by_role("button", name="Stay").click()
    expect(page.get_by_label("Storage limit")).to_have_value("20")
    page.locator("#nav").get_by_role("link", name="Cameras").click()
    page.get_by_role("button", name="Leave without saving").click()
    expect(page.locator(".wall-tile")).to_have_count(3)


def test_footage_is_cleaned_up_as_chosen(settings, home):
    page = settings("storage")
    page.get_by_role("button", name="Clean up").click()
    boxes = dialog(page).get_by_role("checkbox")
    expect(boxes).to_have_count(3)
    # The recordings with the lowest score come first, so the last one has the strongest motion
    boxes.last.uncheck()
    expect(dialog(page)).to_contain_text("2 selected")
    dialog(page).get_by_role("button", name="Delete", exact=True).click()
    expect(dialog(page)).to_contain_text("Delete 2 recordings?")
    dialog(page).get_by_role("button", name="Delete", exact=True).click()
    expect(page.locator(".settings-content > .status")).to_contain_text("Deleted 2 recordings")
    assert [each["id"] for each in home.ask("GET", "/guards/cam-kitchen/segments")] == [home.segments[1]]


def test_a_camera_is_renamed_and_moved(settings, home):
    page = settings("cameras")
    choose(page, "Garage camera (cam-garage)", "Edit settings")
    expect(dialog(page).get_by_role("switch")).to_be_disabled()
    dialog(page).get_by_label("Room", exact=True).select_option(label="Hallway")
    said(page, "Saved.")
    dialog(page).get_by_label("Name", exact=True).fill("Back door")
    dialog(page).get_by_label("Motion sensitivity").fill("3")
    dialog(page).get_by_role("button", name="Save").click()
    expect(page.locator(".settings-table tr", has_text="Back door")).to_contain_text("Hallway")
    camera = next(each for each in home.ask("GET", "/admin/guards") if each["guard_id"] == "cam-garage")
    assert (camera["label"], camera["room_id"], camera["motion_sensitivity"]) == ("Back door", home.hallway, "maximum")


def test_a_camera_is_removed_and_its_footage_stays(settings, admin):
    # Its live picture is gone, and the page may still ask for it
    admin.expected.add((404, "/guards/cam-kitchen/snapshot"))
    page = settings("cameras")
    choose(page, "Kitchen camera (cam-kitchen)", "Remove phone")
    dialog(page).get_by_role("button", name="Remove phone").click()
    expect(page.locator(".settings-table tr", has_text="cam-kitchen")).to_have_count(0)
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
    page.get_by_role("button", name="Add room").click()
    dialog(page).get_by_role("button", name="Add room").click()
    expect(dialog(page)).to_contain_text("Enter a room name.")
    dialog(page).get_by_label("Room name").fill("Cellar")
    dialog(page).get_by_role("button", name="Add room").click()
    expect(page.locator(".settings-table tr", has_text="Cellar")).to_contain_text("0 cameras")
    assert "Cellar" in [room["name"] for room in home.ask("GET", "/admin/rooms")]
    choose(page, "Cellar", "Remove room")
    dialog(page).get_by_role("button", name="Remove room").click()
    expect(page.locator(".settings-table tr", has_text="Cellar")).to_have_count(0)
    assert "Cellar" not in [room["name"] for room in home.ask("GET", "/admin/rooms")]


@pytest.mark.xfail(strict=True, reason="known fault: the page is rebuilt with the new room, which removes the message at once")
def test_a_change_of_the_rooms_is_confirmed(settings):
    page = settings("cameras")
    page.get_by_role("button", name="Add room").click()
    dialog(page).get_by_label("Room name").fill("Cellar")
    dialog(page).get_by_role("button", name="Add room").click()
    expect(page.locator(".settings-table tr", has_text="Cellar")).to_be_visible()
    # Longer than the page takes to notice the change
    page.wait_for_timeout(4000)
    expect(page.locator(".settings-content > .status")).to_have_text("Cellar added.", timeout=100)


def test_a_pairing_code_pairs_a_new_phone(settings, home):
    page = settings("cameras")
    page.get_by_role("button", name="Create pairing code").click()
    expect(dialog(page).get_by_label("Guard id")).to_have_value("guard-1")
    dialog(page).get_by_role("button", name="Create pairing code").click()
    code = dialog(page).locator(".code").inner_text()
    home.ask("POST", "/pairing/complete", json={"guard_id": "guard-1", "code": code})
    dialog(page).get_by_role("button", name="Done").click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    assert "guard-1" in [guard["guard_id"] for guard in home.ask("GET", "/admin/guards")]


def test_an_account_is_added_changed_and_deleted(settings, home):
    page = settings("accounts")
    page.get_by_role("button", name="Add account").click()
    dialog(page).get_by_label("Username").fill("ben")
    dialog(page).get_by_label("Password").fill("short")
    dialog(page).get_by_role("button", name="Add account").click()
    expect(dialog(page)).to_contain_text("The password must be at least 8 characters.")
    dialog(page).get_by_label("Password").fill("long-enough-for-ben")
    dialog(page).get_by_role("button", name="Add account").click()
    said(page, 'Account "ben" added.')
    row = page.locator(".settings-table tr", has_text="ben")
    expect(row).to_contain_text("Viewer")
    choose(page, "ben", "Edit account")
    dialog(page).get_by_role("radio", name="Admin").check()
    dialog(page).get_by_role("button", name="Save").click()
    expect(row).to_contain_text("Admin")
    choose(page, "ben", "Delete account")
    dialog(page).get_by_role("button", name="Delete account").click()
    said(page, 'Account "ben" deleted.')
    assert "ben" not in [user["username"] for user in home.ask("GET", "/admin/users")]


def test_a_new_password_for_an_account_works(settings, visit, home):
    page = settings("accounts")
    choose(page, VIEWER, "New password")
    dialog(page).get_by_role("button", name="Generate").click()
    password = dialog(page).get_by_label("New password").input_value()
    dialog(page).get_by_role("button", name="Reset password").click()
    expect(dialog(page).locator(".settings-password-value")).to_have_text(password)
    dialog(page).get_by_role("button", name="Done").click()
    visit(home).log_in(VIEWER, password)


def test_a_group_opens_another_room(settings, home):
    page = settings("accounts")
    choose(page, "Family", "Edit group")
    dialog(page).get_by_label("Hallway").check()
    dialog(page).get_by_role("button", name="Save group").click()
    said(page, "Saved.")
    group = home.ask("GET", "/admin/groups")[0]
    assert sorted(group["room_ids"]) == sorted([home.kitchen, home.hallway])
    page.get_by_role("button", name="Add group").click()
    dialog(page).get_by_label("Group name").fill("Neighbours")
    dialog(page).get_by_role("button", name="Add group").click()
    said(page, 'Group "Neighbours" added.')
    choose(page, "Neighbours", "Delete group")
    dialog(page).get_by_role("button", name="Delete group").click()
    said(page, 'Group "Neighbours" deleted.')


def test_the_own_password_is_changed(settings, visit, home):
    page = settings("security")
    page.get_by_role("button", name="Change password").click()
    dialog(page).get_by_label("New password, at least 8 characters").fill("another-good-one")
    dialog(page).get_by_label("New password again").fill("a-different-one")
    dialog(page).get_by_role("button", name="Change password").click()
    expect(dialog(page)).to_contain_text("The two passwords are not the same.")
    dialog(page).get_by_label("New password again").fill("another-good-one")
    dialog(page).get_by_label("New password again").press("Enter")
    said(page, "Your password was changed. Your other devices were signed out.")
    visit(home).log_in(ADMIN, "another-good-one")


def test_a_device_is_removed(settings, visit, home):
    other = visit(home).log_in(ADMIN, ADMIN_PASSWORD)
    page = settings("security")
    cards = page.locator(".settings-group", has_text="Your devices").locator(".settings-card")
    # The browser of this test, the other one, and the one that furnished the home
    expect(cards).to_have_count(3)
    cards.filter(has_not_text="this device").first.get_by_role("button").click()
    dialog(page).get_by_role("button", name="Remove").click()
    expect(cards).to_have_count(2)
    other.context.close()


def test_the_update_button_starts_the_updater(settings, home):
    page = settings("server")
    page.get_by_role("button", name="Update server").click()
    expect(page.locator(".loading")).to_be_visible()
    assert len(home.updates_started) == 1
    page.locator(".settings-switch").click()
    expect(page.locator(".log")).to_have_text("No log yet.")


def test_the_dialogs_hold_the_keyboard(settings):
    page = settings("cameras")
    page.get_by_role("button", name="Add room").click()
    for _ in range(4):
        page.keyboard.press("Tab")
        assert page.evaluate("document.querySelector('[role=dialog]').contains(document.activeElement)")
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(page.get_by_role("button", name="Add room")).to_be_focused()


def test_a_menu_works_with_the_keyboard(settings):
    page = settings("cameras")
    dots = page.get_by_role("button", name="Actions for Kitchen", exact=True)
    dots.focus()
    page.keyboard.press("Enter")
    expect(page.get_by_role("menuitem", name="Remove room")).to_be_focused()
    page.keyboard.press("Escape")
    expect(dots).to_be_focused()
