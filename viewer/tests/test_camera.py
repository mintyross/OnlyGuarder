"""The page of a camera: the live view, the timeline, playback, the keyboard and the controls."""
import re

import pytest
from playwright.sync_api import expect

SHOWN = "[...document.querySelectorAll('.live-frame video')].find((video) => !video.hidden)"


def open_at(visit, seconds):
    """The camera page at this many seconds after the start of the footage, already playing."""
    page = visit.open(f"#/camera/cam-kitchen?t={int(visit.home.footage_from + seconds)}")
    page.wait_for_function(f"{SHOWN}?.readyState >= 2")
    return page


def pause(page):
    page.get_by_role("button", name="Pause", exact=True).click()
    page.wait_for_function(f"{SHOWN}.paused && !{SHOWN}.seeking")


def moment(page):
    """The recording that is shown and the second in it."""
    return page.evaluate(f"[Number({SHOWN}.dataset.segId), {SHOWN}.currentTime]")


def test_the_live_picture_is_shown(admin):
    page = admin.open("#/camera/cam-kitchen")
    page.wait_for_function("document.querySelector('.live-frame img')?.naturalWidth > 0")
    expect(page.locator(".player-bar .spacer + span")).to_have_text("Live")
    expect(page.get_by_role("button", name="Live", exact=True)).to_be_disabled()
    expect(page.locator(".cam-side .stat", has_text="Connection")).to_contain_text("Online")
    expect(page.locator(".tl-seg")).to_have_count(3)
    expect(page.locator(".tl-inc")).to_have_count(2)


def test_an_offline_camera_says_so(admin):
    page = admin.open("#/camera/cam-garage")
    expect(page.locator(".live-frame")).to_contain_text("This camera is offline.")
    expect(page.locator(".day-nav")).to_contain_text("No footage on this day")


def test_play_pause_and_back_to_live(admin):
    page = admin.open("#/camera/cam-kitchen")
    expect(page.locator(".tl-seg")).to_have_count(3)
    page.get_by_role("button", name="Play", exact=True).click()
    page.wait_for_function(f"{SHOWN}?.currentTime > 0.3")
    assert moment(page)[0] == admin.home.segments[0]
    expect(page.locator(".live-frame img")).to_be_hidden()
    pause(page)
    page.get_by_role("button", name="Play", exact=True).click()
    page.wait_for_function(f"!{SHOWN}.paused")
    page.get_by_role("button", name="Live", exact=True).click()
    expect(page.locator(".live-frame img")).to_be_visible()
    expect(page.locator(".tl-playhead")).to_be_hidden()


def test_an_address_with_a_moment_opens_there(admin):
    page = open_at(admin, 75)
    pause(page)
    segment, second = moment(page)
    assert segment == admin.home.segments[1] and 15 <= second < 20


def test_playback_goes_on_into_the_next_recording(admin):
    page = open_at(admin, 58)
    page.wait_for_function(f"Number({SHOWN}.dataset.segId) === {admin.home.segments[1]} && {SHOWN}.currentTime > 0.2")
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()


def test_an_incident_of_the_day_plays_its_moment(admin):
    page = admin.open("#/camera/cam-kitchen")
    page.locator(".day-incidents .event", has_text="score 0.90").click()
    page.wait_for_function(f"{SHOWN}?.readyState >= 2 && {SHOWN}.currentTime >= 10")
    assert moment(page)[0] == admin.home.segments[1]


@pytest.mark.parametrize("key, change", [("ArrowRight", 5), ("ArrowLeft", -5), ("l", 10), ("j", -10)])
def test_the_keyboard_jumps(admin, key, change):
    page = open_at(admin, 30)
    pause(page)
    before = moment(page)[1]
    page.keyboard.press(key)
    page.wait_for_function(f"Math.abs({SHOWN}.currentTime - {before + change}) < 0.6")


def test_the_keyboard_plays_mutes_and_fills_the_screen(admin):
    page = open_at(admin, 10)
    pause(page)
    page.locator("body").focus()
    page.evaluate("document.activeElement.blur()")
    page.keyboard.press("k")
    page.wait_for_function(f"!{SHOWN}.paused")
    page.keyboard.press("m")
    expect(page.get_by_role("button", name="Unmute")).to_be_visible()
    assert page.evaluate(f"{SHOWN}.muted")
    page.keyboard.press("f")
    page.wait_for_function("document.fullscreenElement?.className.includes('live-frame')")
    page.keyboard.press("f")
    page.wait_for_function("!document.fullscreenElement")


def test_keys_typed_into_a_field_do_not_play(admin):
    page = admin.open("#/camera/cam-kitchen")
    expect(page.locator(".tl-seg")).to_have_count(3)
    page.locator(".day-nav input[type=date]").focus()
    page.keyboard.press("k")
    expect(page.get_by_role("button", name="Play", exact=True)).to_be_visible()


def test_the_speed_changes(admin):
    page = open_at(admin, 5)
    page.get_by_label("Playback speed").fill("4")
    assert page.evaluate(f"{SHOWN}.playbackRate") == 4
    expect(page.locator(".player-bar")).to_contain_text("4×")


def test_the_timeline_seeks_and_zooms(admin):
    page = open_at(admin, 90)
    pause(page)
    page.get_by_label("Timeline zoom").fill("8")
    expect(page.locator(".day-nav")).to_contain_text("256×")
    page.locator(".tl-seg").first.scroll_into_view_if_needed()
    # The middle of the first recording. The marks lie over the timeline, so the place is clicked and not the mark
    box = page.locator(".tl-seg").first.bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.wait_for_function(f"Number({SHOWN}?.dataset.segId) === {admin.home.segments[0]} && {SHOWN}.currentTime > 25")
    assert moment(page)[1] < 40


def test_the_days_can_be_changed(admin):
    page = admin.open("#/camera/cam-kitchen")
    expect(page.locator(".tl-seg")).to_have_count(3)
    page.get_by_role("button", name="←").click()
    expect(page.locator(".day-nav")).to_contain_text("No footage on this day")
    expect(page.locator(".day-incidents")).to_contain_text("No incidents on this day.")
    page.get_by_role("button", name="→").click()
    expect(page.locator(".tl-seg")).to_have_count(3)
    page.get_by_role("button", name="←").click()
    page.get_by_role("button", name="Today").click()
    expect(page.locator(".tl-seg")).to_have_count(3)


def test_a_range_is_downloaded_as_one_video(admin):
    page = open_at(admin, 90)
    pause(page)
    page.get_by_label("Timeline zoom").fill("8")
    download = page.get_by_role("button", name="Download merged video")
    expect(download).to_be_disabled()
    page.get_by_role("button", name="Select range").click()
    page.locator(".tl-seg").first.scroll_into_view_if_needed()
    box = page.locator(".tl-seg").first.bounding_box()
    middle = box["y"] + box["height"] / 2
    page.mouse.move(box["x"] + 5, middle)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] - 5, middle, steps=4)
    page.mouse.up()
    expect(page.locator(".timeline-panel")).to_contain_text(re.compile(r"\(\d+ s\)"))
    with page.expect_download() as started:
        download.click()
    assert started.value.suggested_filename == "cam-kitchen_range.mp4"
    expect(page.locator(".timeline-panel")).to_contain_text("The video is ready.")


def test_the_controls_reach_the_phone(admin):
    page = admin.open("#/camera/cam-kitchen")
    page.get_by_role("button", name="Pause recording").click()
    expect(page.locator(".cam-side")).to_contain_text("Recording pauses within about 30 seconds.")
    expect(page.get_by_role("button", name="Resume recording")).to_be_visible()
    page.get_by_label("Recording size").select_option(label="720p")
    expect(page.locator(".cam-side")).to_contain_text("Recording size changes within about 30 seconds.")
    page.get_by_label("Motion sensitivity").select_option(label="High")
    expect(page.locator(".cam-side")).to_contain_text("Sensitivity set to High.")
    page.get_by_label("Live preview frame rate").fill("10")
    expect(page.locator(".player-bar")).to_contain_text("10.0 FPS target")
    expect(page.locator(".cam-side")).to_contain_text("Preview target set to 10.0 FPS.")
    answer = admin.home.phone("cam-kitchen", "POST", "heartbeat", json={"battery": 80, "queue_size": 0})
    wanted = {name: answer[name] for name in ("recording", "resolution", "motion_sensitivity", "preview_fps")}
    assert wanted == {"recording": False, "resolution": "HD", "motion_sensitivity": "high", "preview_fps": 10}


def test_the_footage_is_listed_and_plays(admin):
    page = admin.open("#/camera/cam-kitchen")
    page.get_by_role("button", name="Footage", exact=True).click()
    rows = page.locator(".cam-lists .event")
    expect(rows).to_have_count(3)
    expect(rows.first).to_contain_text("1 min 0 s · 1 motion")
    rows.first.click()
    page.wait_for_function("document.querySelector('.modal video').readyState >= 1")
    page.locator(".modal").get_by_role("button", name="Close").click()
    expect(page.locator(".modal")).to_be_hidden()
    page.get_by_role("button", name="Motion events").click()
    expect(page.locator(".cam-lists .event")).to_have_count(2)


def test_new_motion_appears_without_stopping_the_video(admin):
    page = open_at(admin, 5)
    admin.home.event("cam-kitchen", admin.home.footage_from + 160, score=0.8)
    expect(page.locator(".tl-inc")).to_have_count(3)
    expect(page.locator(".day-incidents .event")).to_have_count(3)
    assert page.evaluate(f"!{SHOWN}.paused")
    assert moment(page)[0] == admin.home.segments[0]
