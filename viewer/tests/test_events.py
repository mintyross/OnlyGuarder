"""The events, the player that pops up over the page, and the notifications."""
import time

from playwright.sync_api import expect

from conftest import drawn_lines, until
from home import CLIP, picture


def events_of(page):
    return page.locator(".list-page .moment")


def choice(page, name):
    return page.get_by_role("combobox", name=name)


def shows_day(page, text):
    return expect(page.locator(".day-name", has_text=text))


def open_incident(visit):
    page = visit.open("#/events")
    # The newer of the two is weak
    events_of(page).filter(has_text="Kitchen camera").nth(1).click()
    expect(page.locator(".modal")).to_be_visible()
    return page


def in_player(page, name):
    return page.locator(".modal").get_by_role("button", name=name)


def test_the_filters_narrow_the_list_and_stay_in_the_address(admin):
    page = admin.open("#/events")
    events = events_of(page)
    expect(events).to_have_count(3)
    expect(page.locator(".box-head h2")).to_have_text("3 events")
    choice(page, "Camera").select_option(label="Kitchen camera")
    expect(events).to_have_count(2)
    # The page is built again, and the keyboard stays where it was
    expect(choice(page, "Camera")).to_be_focused()
    choice(page, "Score").select_option(label="From 0.5")
    expect(events).to_have_count(1)
    expect(page.locator(".box-head h2")).to_have_text("1 event")
    page.reload()
    expect(events).to_have_count(1)
    expect(choice(page, "Camera")).to_have_value("cam-kitchen")
    choice(page, "Room").select_option(label="Hallway")
    expect(choice(page, "Camera")).to_have_value("")
    expect(events).to_have_count(1)
    expect(events).to_contain_text("Front door")
    choice(page, "Score").select_option(label="From 0.8")
    expect(page.locator("#view")).to_contain_text("No events match this filter.")


def test_an_address_may_hold_any_score_and_any_days(admin):
    page = admin.open("#/events?min_score=0.65&from=2020-01-01")
    expect(events_of(page)).to_have_count(2)
    expect(choice(page, "Score").locator("option:checked")).to_have_text("From 0.65")
    expect(choice(page, "Days").locator("option:checked")).to_have_text("Other dates")
    page.get_by_label("To day").fill("2020-01-02")
    page.get_by_label("To day").press("Tab")
    expect(page.locator("#view")).to_contain_text("No events match this filter.")
    choice(page, "Days").select_option(label="All days")
    expect(events_of(page)).to_have_count(2)
    expect(page.get_by_label("To day")).to_have_count(0)


def test_the_days_are_counted_from_today(admin):
    home, day = admin.home, 24 * 3600
    for days in (1, 3, 20, 40):
        home.event("cam-garage", home.footage_from - days * day)
    page = admin.open("#/events?day=today")
    expect(page.locator(".box-head h2")).to_have_text("3 today")
    # The day stands in the heading already
    expect(page.locator(".day-name")).to_have_count(0)
    for name, count in (("Yesterday", 1), ("7 days", 5), ("30 days", 6), ("All days", 7)):
        choice(page, "Days").select_option(label=name)
        expect(events_of(page)).to_have_count(count)
    shows_day(page, "Today").to_have_count(1)
    shows_day(page, "Yesterday").to_have_count(1)
    expect(page.locator(".day-name")).to_have_count(5)
    choice(page, "Days").select_option(label="7 days")
    choice(page, "Days").select_option(label="Other dates")
    # The days that were shown are where the choice begins
    expect(events_of(page)).to_have_count(5)
    expect(page.get_by_label("From day")).not_to_have_value("")


def test_a_filter_for_a_camera_that_is_gone_says_so(admin):
    page = admin.open("#/events?camera=cam-unknown")
    expect(page.locator("#view")).to_contain_text("No camera matches this filter.")


def test_earlier_events_are_loaded_and_stay(admin):
    home = admin.home
    for n in range(64):
        home.event("cam-garage", home.footage_from - 60 * (n + 1), seconds=5)
    page = admin.open("#/events")
    events = events_of(page)
    expect(events).to_have_count(60)
    expect(page.locator(".box-head h2")).to_have_text("60+ events")
    page.get_by_role("button", name="Show earlier events").click()
    expect(events).to_have_count(67)
    expect(page.locator(".box-head h2")).to_have_text("67 events")
    expect(page.get_by_role("button", name="Show earlier events")).to_be_hidden()
    home.event("cam-hallway", time.time() - 30)
    expect(events).to_have_count(68)
    expect(page.get_by_role("button", name="Show earlier events")).to_be_hidden()


def test_news_change_only_what_is_different(admin):
    page = admin.open("#/events")
    expect(events_of(page)).to_have_count(3)
    page.evaluate("document.querySelectorAll('.list-page .moment').forEach((row) => { row.dataset.same = 'yes'; })")
    admin.home.event("cam-hallway", time.time() - 30)
    expect(events_of(page)).to_have_count(4)
    expect(page.locator(".list-page .moment[data-same=yes]")).to_have_count(3)
    expect(events_of(page).first).not_to_have_attribute("data-same", "yes")


def test_motions_that_follow_each_other_are_one_event(admin):
    began = admin.home.footage_from - 600
    admin.home.event("cam-garage", began, seconds=10)
    admin.home.event("cam-garage", began + 11, seconds=10)
    page = admin.open("#/events")
    expect(events_of(page)).to_have_count(4)
    expect(events_of(page).last).to_contain_text("2 motions")


def test_the_grid_is_remembered(admin):
    page = admin.open("#/events")
    page.get_by_role("button", name="Grid").click()
    tiles = page.locator(".moments.tiles .moment")
    expect(tiles).to_have_count(3)
    until(page, "[...document.querySelectorAll('.moment-picture img')].filter((picture) => picture.naturalWidth > 0).length === 3")
    page.reload()
    expect(tiles).to_have_count(3)
    page.get_by_role("button", name="List").click()
    expect(tiles).to_have_count(0)
    expect(events_of(page)).to_have_count(3)


def test_an_incident_plays_with_its_camera_and_time(admin):
    page = open_incident(admin)
    expect(page.locator(".modal .caption")).to_contain_text("Kitchen camera")
    expect(page.locator(".caption-time")).to_have_text(events_of(page).nth(1).locator(".moment-when span").first.inner_text())
    until(page, "document.querySelector('.modal video').readyState >= 1")
    until(page, "document.querySelector('.modal track')?.track.cues?.length > 0")
    page.keyboard.press("Escape")
    expect(page.locator(".modal")).to_be_hidden()
    expect(events_of(page).nth(1)).to_be_focused()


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
    question = page.get_by_role("dialog", name="Delete this footage?")
    in_player(page, "Delete this footage").click()
    # The question stands alone
    expect(page.locator(".modal")).to_be_hidden()
    page.keyboard.press("Escape")
    expect(question).to_have_count(0)
    expect(page.locator(".modal")).to_be_visible()
    assert len(admin.home.ask("GET", "/guards/cam-kitchen/segments")) == 3
    in_player(page, "Delete this footage").click()
    question.get_by_role("button", name="Delete").click()
    expect(page.locator(".modal-note")).to_have_text("The footage was deleted.")
    expect(page.locator(".modal-actions .btn")).to_have_count(0)
    assert len(admin.home.ask("GET", "/guards/cam-kitchen/segments")) == 2


def test_an_incident_without_footage_says_so(admin):
    page = admin.open("#/events")
    events_of(page).filter(has_text="Front door").click()
    expect(page.locator(".modal-note")).to_contain_text("The footage is still on its way.")
    expect(page.locator(".modal video")).to_be_hidden()
    page.keyboard.press("Escape")
    events_of(page).filter(has_text="Kitchen camera").first.click()
    expect(page.locator(".modal video")).to_be_visible()
    expect(page.locator(".modal-note")).to_be_hidden()


def test_the_whole_recording_replaces_a_clip_that_fails(admin):
    clip = f"/guards/cam-kitchen/events/{admin.home.incident}/video"
    admin.expected.add((503, clip))
    page = admin.open("#/events")
    page.route(f"**{clip}*", lambda route: route.fulfill(status=503, body="{}"))
    events_of(page).filter(has_text="Kitchen camera").nth(1).click()
    expect(page.locator(".modal-note")).to_contain_text("the whole recording is shown")
    # Two seconds before the motion begins
    until(page, "Math.abs(document.querySelector('.modal video').currentTime - 8) < 1.5")


def test_a_recording_that_fails_too_says_so(admin):
    clip = f"/guards/cam-kitchen/events/{admin.home.incident}/video"
    recording = f"/guards/cam-kitchen/segments/{admin.home.segments[1]}/video"
    admin.expected |= {(503, clip), (503, recording)}
    page = admin.open("#/events")
    for address in (clip, recording):
        page.route(f"**{address}*", lambda route: route.fulfill(status=503, body="{}"))
    events_of(page).filter(has_text="Kitchen camera").nth(1).click()
    expect(page.locator(".modal-note")).to_have_text("The recording could not be played.")


def test_a_viewer_can_watch_but_neither_keep_nor_delete(viewer):
    page = open_incident(viewer)
    expect(page.locator(".modal button")).to_have_text(["", "Timeline", "Download"])


def test_the_bell_counts_and_opens_the_incident(admin):
    page = admin.open("#/cameras")
    expect(page.locator("#bell-count")).to_be_visible()
    page.get_by_role("button", name="Notifications").click()
    expect(page.locator("#bell-count")).to_be_hidden()
    page.locator("#notif-panel .notif-row", has_text="Kitchen camera").first.click()
    expect(page.locator(".modal .caption")).to_contain_text("Kitchen camera")
    expect(page.locator("#notif-panel")).to_be_hidden()


def test_a_click_beside_the_notifications_closes_them(admin):
    page = admin.open("#/cameras")
    page.get_by_role("button", name="Notifications").click()
    expect(page.locator("#notif-panel")).to_be_visible()
    page.locator("#topbar-title").click()
    expect(page.locator("#notif-panel")).to_be_hidden()


def test_the_lines_of_earlier_clips_do_not_stay(admin):
    page = admin.open("#/events")
    expect(events_of(page)).to_have_count(3)
    for turn in range(3):
        # The next clip opens before the browser has drawn that the last one is closed
        page.evaluate("""(turn) => {
          document.querySelector(".modal [aria-label=Close]")?.click();
          [...document.querySelectorAll(".event-days .moment")].filter((row) => row.textContent.includes("Kitchen camera"))[turn % 2].click();
          document.querySelector(".modal video").play();
        }""", turn)
        until(page, "document.querySelector('.modal video').currentTime > 0.5 && document.querySelector('.modal video').textTracks[0].activeCues?.length === 1")
        page.wait_for_timeout(200)
        assert drawn_lines(page) == 1


def test_events_without_footage_are_shown_only_when_asked(admin):
    admin.home.ask("DELETE", f"/admin/guards/cam-kitchen/segments/{admin.home.segments[1]}")
    # The storage limit leaves the pictures, and only a deletion by hand takes them too
    admin.page.route(f"**/events/{admin.home.incident}/picture", lambda route: route.fulfill(body=picture((90, 90, 90)), content_type="image/jpeg"))
    page = admin.open("#/events")
    switch = page.get_by_role("button", name="Events without footage")
    expect(events_of(page)).to_have_count(2)
    expect(switch).to_have_attribute("aria-pressed", "false")
    switch.click()
    expect(page).to_have_url(f"{admin.home.url}/#/events?missing=1")
    expect(events_of(page)).to_have_count(3)
    expect(page.locator(".moment.missing")).to_have_count(1)
    expect(page.locator(".moment.missing")).to_contain_text("No footage")
    assert "grayscale" in page.locator(".moment.missing img").evaluate("(img) => getComputedStyle(img).filter")
    expect(switch).to_have_attribute("aria-pressed", "true")
    expect(switch).to_be_focused()
    switch.click()
    expect(events_of(page)).to_have_count(2)
    for address, rows in (("#/dashboard", 2), ("#/camera/cam-kitchen", 1)):
        admin.open(address)
        expect(page.locator(".moment")).to_have_count(rows)
    expect(page.locator(".tl-inc")).to_have_count(1)


def test_an_event_leaves_the_dashboard_with_its_footage(admin):
    page = admin.open("#/dashboard")
    expect(page.locator(".moment")).to_have_count(3)
    page.locator(".moment", has_text="Kitchen camera").first.click()
    in_player(page, "Delete this footage").click()
    page.get_by_role("dialog", name="Delete this footage?").get_by_role("button", name="Delete").click()
    expect(page.locator(".modal-note")).to_have_text("The footage was deleted.")
    page.keyboard.press("Escape")
    expect(page.locator(".moment")).to_have_count(2)
