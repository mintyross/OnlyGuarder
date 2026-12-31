"""The events, the player that pops up over the page, and the notifications."""
from playwright.sync_api import expect

from home import CLIP


def open_incident(visit):
    page = visit.open("#/events")
    page.locator(".event", has_text="score 0.90").click()
    expect(page.locator(".modal")).to_be_visible()
    return page


def in_player(page, name):
    return page.locator(".modal").get_by_role("button", name=name)


def test_the_filters_narrow_the_list_and_stay_in_the_address(admin):
    page = admin.open("#/events")
    events = page.locator(".event-list .event")
    expect(events).to_have_count(3)
    page.get_by_role("combobox", name="Camera").select_option(label="Kitchen camera")
    expect(events).to_have_count(2)
    page.get_by_label("Min score").fill("0.5")
    page.get_by_label("Min score").press("Tab")
    expect(events).to_have_count(1)
    page.reload()
    expect(events).to_have_count(1)
    expect(page.get_by_role("combobox", name="Camera")).to_have_value("cam-kitchen")
    page.get_by_label("Room").select_option(label="Hallway")
    expect(page.get_by_role("combobox", name="Camera")).to_have_value("")
    expect(events).to_have_count(1)
    expect(events).to_contain_text("Front door")
    page.get_by_label("Min score").fill("1")
    page.get_by_label("Min score").press("Tab")
    expect(page.locator("#view")).to_contain_text("No incidents match this filter.")


def test_a_day_without_incidents_is_empty(admin):
    page = admin.open("#/events?from=2020-01-01&to=2020-01-02")
    expect(page.locator("#view")).to_contain_text("No incidents match this filter.")


def test_the_grid_is_remembered(admin):
    page = admin.open("#/events")
    page.get_by_role("button", name="Grid").click()
    expect(page.locator(".event-grid .tile")).to_have_count(3)
    page.wait_for_function("[...document.querySelectorAll('.tile-pic')].every((picture) => picture.naturalWidth > 0)")
    page.reload()
    expect(page.locator(".event-grid .tile")).to_have_count(3)
    page.get_by_role("button", name="Details").click()
    expect(page.locator(".event-list .event")).to_have_count(3)


def test_an_incident_plays_with_its_camera_and_time(admin):
    page = open_incident(admin)
    expect(page.locator(".modal .caption")).to_contain_text("Motion from Kitchen camera at")
    page.wait_for_function("document.querySelector('.modal video').readyState >= 1")
    page.wait_for_function("document.querySelector('.modal track')?.track.cues?.length > 0")
    page.keyboard.press("Escape")
    expect(page.locator(".modal")).to_be_hidden()


def test_a_click_beside_the_player_closes_it(admin):
    page = open_incident(admin)
    page.mouse.click(5, 5)
    expect(page.locator(".modal")).to_be_hidden()


def test_an_incident_can_be_kept_and_downloaded(admin):
    page = open_incident(admin)
    in_player(page, "Keep").click()
    expect(in_player(page, "Kept")).to_be_disabled()
    kept = admin.home.ask("GET", f"/stats?day_start={admin.home.footage_from}")["storage"]["protected_bytes"]
    assert kept == CLIP.stat().st_size
    with page.expect_download() as started:
        in_player(page, "Download").click()
    assert started.value.suggested_filename == f"cam-kitchen_event_{admin.home.incident}.mp4"


def test_an_incident_opens_in_the_timeline(admin):
    page = open_incident(admin)
    in_player(page, "Open in timeline").click()
    expect(page).to_have_url(f"{admin.home.url}/#/camera/cam-kitchen?t={int(admin.home.incident_at)}")
    expect(page.locator(".modal")).to_be_hidden()


def test_footage_is_deleted_only_after_a_question(admin):
    page = open_incident(admin)
    page.once("dialog", lambda dialog: dialog.dismiss())
    in_player(page, "Delete this footage").click()
    assert len(admin.home.ask("GET", "/guards/cam-kitchen/segments")) == 3
    page.once("dialog", lambda dialog: dialog.accept())
    in_player(page, "Delete this footage").click()
    expect(page.locator(".modal .caption")).to_have_text("The footage was deleted.")
    assert len(admin.home.ask("GET", "/guards/cam-kitchen/segments")) == 2


def test_an_incident_without_footage_says_so(admin):
    page = admin.open("#/events")
    page.locator(".event", has_text="Front door").click()
    expect(page.locator(".modal .caption")).to_contain_text("footage of this incident is still on its way from Front door")


def test_the_whole_recording_replaces_a_clip_that_fails(admin):
    clip = f"/guards/cam-kitchen/events/{admin.home.incident}/video"
    admin.expected.add((503, clip))
    page = admin.open("#/events")
    page.route(f"**{clip}*", lambda route: route.fulfill(status=503, body="{}"))
    page.locator(".event", has_text="score 0.90").click()
    expect(page.locator(".modal .caption")).to_contain_text("the whole recording is shown")
    # Two seconds before the motion begins
    page.wait_for_function("Math.abs(document.querySelector('.modal video').currentTime - 8) < 1.5")


def test_a_viewer_can_watch_but_neither_keep_nor_delete(viewer):
    page = open_incident(viewer)
    expect(page.locator(".modal button")).to_have_text(["Close", "Open in timeline", "Download"])


def test_the_bell_counts_and_opens_the_incident(admin):
    page = admin.open("#/cameras")
    expect(page.locator("#bell-count")).to_be_visible()
    page.get_by_role("button", name="Notifications").click()
    expect(page.locator("#bell-count")).to_be_hidden()
    page.locator("#notif-panel .notif-row", has_text="Motion: Kitchen camera").click()
    expect(page.locator(".modal .caption")).to_contain_text("Motion: Kitchen camera")
    expect(page.locator("#notif-panel")).to_be_hidden()


def test_a_click_beside_the_notifications_closes_them(admin):
    page = admin.open("#/cameras")
    page.get_by_role("button", name="Notifications").click()
    expect(page.locator("#notif-panel")).to_be_visible()
    page.locator("#topbar-title").click()
    expect(page.locator("#notif-panel")).to_be_hidden()
