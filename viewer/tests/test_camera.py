"""The page of a camera: the live view, the timeline, playback, the keyboard and the controls."""
import re
from datetime import date, timedelta

import pytest
from playwright.sync_api import expect

from conftest import PHONE, drawn_lines, until
from home import ADMIN, ADMIN_PASSWORD

DAY_S = 86_400
SHOWN = "[...document.querySelectorAll('.live-frame video')].find((video) => !video.hidden)"


def open_at(visit, seconds):
    """The camera page at this many seconds after the start of the footage, already playing."""
    page = visit.open(f"#/camera/cam-kitchen?t={int(visit.home.footage_from + seconds)}")
    until(page, f"{SHOWN}?.readyState >= 2")
    return page


def open_live(visit, guard="cam-kitchen"):
    """The camera page with its day loaded."""
    page = visit.open(f"#/camera/{guard}")
    expect(page.locator(".cam-side")).not_to_contain_text("Loading")
    return page


def tab(page, name):
    page.locator(".cam-side .tabs").get_by_role("button", name=name, exact=True).click()


def facts(page):
    return dict(zip(page.locator(".facts dt:visible").all_inner_texts(), page.locator(".facts dd:visible").all_inner_texts()))


def drag(page, start, end):
    """Moves the mouse over the timeline, between two parts of the first recorded piece."""
    box = page.locator(".tl-seg").first.bounding_box()
    middle = box["y"] + box["height"] / 2
    page.mouse.move(box["x"] + box["width"] * start, middle)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] * end, middle, steps=4)


def pause(page):
    page.locator(".stage-bar .play").click()
    until(page, f"{SHOWN}.paused && !{SHOWN}.seeking")


def moment(page):
    """The recording that is shown and the second in it."""
    return page.evaluate(f"[Number({SHOWN}.dataset.segId), {SHOWN}.currentTime]")


def test_the_live_picture_is_shown(admin):
    page = open_live(admin)
    until(page, "document.querySelector('.live-frame img')?.naturalWidth > 0")
    live = page.get_by_role("button", name="Live", exact=True)
    expect(live).to_have_class(re.compile(r"\bon\b"))
    expect(live).to_be_disabled()
    expect(page.locator(".stage-time")).to_be_empty()
    expect(page.locator("#topbar-title")).to_have_attribute("title", "Kitchen camera, online")
    # The three recordings follow each other, so they are one piece
    expect(page.locator(".tl-seg")).to_have_count(1)
    expect(page.locator(".tl-inc")).to_have_count(2)
    # The line stands at now, half an hour after the footage began
    line, piece = page.locator(".tl-playhead").bounding_box(), page.locator(".tl-seg").bounding_box()
    track = page.locator(".timeline-track").bounding_box()
    assert abs((line["x"] - piece["x"]) / track["width"] * 24 * 60 - 30) < 3


def test_the_way_back_leads_to_the_cameras(admin):
    page = open_live(admin)
    page.get_by_role("link", name="Back to the cameras").click()
    expect(page).to_have_url(f"{admin.home.url}/#/cameras")
    expect(page.locator("#page-back")).to_be_hidden()


def test_an_offline_camera_says_so(admin):
    page = open_live(admin, "cam-garage")
    expect(page.locator(".live-frame")).to_contain_text("This camera is offline.")
    expect(page.locator(".go-live")).not_to_have_class(re.compile(r"\bon\b"))
    expect(page.locator(".tl-note")).to_have_text("No footage")
    expect(page.locator(".stage-bar .play")).to_be_disabled()
    expect(page.get_by_role("button", name="Select range")).to_be_disabled()


def test_play_pause_and_back_to_live(admin):
    page = open_live(admin)
    play = page.locator(".stage-bar .play")
    expect(play).to_have_accessible_name("Play (K)")
    play.click()
    until(page, f"{SHOWN}?.currentTime > 0.3")
    # From the live picture, the newest recording follows
    assert moment(page)[0] == admin.home.segments[-1]
    expect(play).to_have_accessible_name("Pause (K)")
    expect(page.locator(".live-frame img")).to_be_hidden()
    pause(page)
    play.click()
    until(page, f"!{SHOWN}.paused")
    page.get_by_role("button", name="Live", exact=True).click()
    expect(page.locator(".live-frame img")).to_be_visible()
    expect(page.locator(".stage-time")).to_be_empty()


def test_live_leads_back_to_today(admin):
    page = open_live(admin)
    page.get_by_role("button", name="Previous day").click()
    expect(page.locator(".day-choice")).to_contain_text("Yesterday")
    # The live picture belongs to no other day
    expect(page.locator(".tl-playhead")).to_be_hidden()
    page.get_by_role("button", name="Today").click()
    page.locator(".stage-bar .play").click()
    until(page, f"{SHOWN}?.readyState >= 2")
    page.get_by_role("button", name="Previous day").click()
    expect(page.locator(".tl-note")).to_have_text("No footage")
    page.get_by_role("button", name="Live", exact=True).click()
    expect(page.locator(".day-choice")).to_contain_text("Today")
    expect(page.locator(".tl-seg")).to_have_count(1)


def test_an_address_with_a_moment_opens_there(admin):
    page = open_at(admin, 75)
    pause(page)
    segment, second = moment(page)
    assert segment == admin.home.segments[1] and 15 <= second < 20


def test_playback_goes_on_into_the_next_recording(admin):
    page = open_at(admin, 58)
    until(page, f"Number({SHOWN}.dataset.segId) === {admin.home.segments[1]} && {SHOWN}.currentTime > 0.2")
    expect(page.locator(".stage-bar .play")).to_have_accessible_name("Pause (K)")


def test_a_motion_plays_in_the_page_or_as_its_clip(admin):
    page = open_live(admin)
    expect(page.locator(".cam-side h2")).to_have_text("2 today")
    row = page.locator(".moment-row").last
    row.locator(".moment").click()
    until(page, f"{SHOWN}?.readyState >= 2 && {SHOWN}.currentTime >= 10")
    assert moment(page)[0] == admin.home.segments[1]
    row.get_by_role("button", name="Open the clip").click()
    until(page, "document.querySelector('.modal video').readyState >= 1")
    page.locator(".modal").get_by_role("button", name="Close").click()
    expect(page.locator(".modal")).to_be_hidden()


def test_the_motion_is_shown_as_a_grid_too(admin):
    page = open_live(admin)
    for look, count in (("Grid", 1), ("List", 0)):
        page.get_by_role("button", name=look, exact=True).click()
        expect(page.locator(".moments.tiles")).to_have_count(count)
        expect(page.locator(".moment-row")).to_have_count(2)
    page.get_by_role("link", name="All days").click()
    expect(page).to_have_url(f"{admin.home.url}/#/events?camera=cam-kitchen")
    expect(page.locator(".list-page .moment")).to_have_count(2)


def test_the_buttons_jump_ten_seconds(admin):
    page = open_at(admin, 30)
    pause(page)
    before = moment(page)[1]
    page.get_by_role("button", name="Forward 10 seconds").click()
    until(page, f"Math.abs({SHOWN}.currentTime - {before + 10}) < 0.6")
    page.get_by_role("button", name="Back 10 seconds").click()
    until(page, f"Math.abs({SHOWN}.currentTime - {before}) < 0.6")


@pytest.mark.parametrize("key, change", [("ArrowRight", 5), ("ArrowLeft", -5), ("l", 10), ("j", -10)])
def test_the_keyboard_jumps(admin, key, change):
    page = open_at(admin, 30)
    pause(page)
    before = moment(page)[1]
    page.keyboard.press(key)
    until(page, f"Math.abs({SHOWN}.currentTime - {before + change}) < 0.6")


def test_the_keyboard_plays_mutes_and_fills_the_screen(admin):
    page = open_at(admin, 10)
    pause(page)
    page.locator("body").focus()
    page.evaluate("document.activeElement.blur()")
    page.keyboard.press("k")
    until(page, f"!{SHOWN}.paused")
    page.keyboard.press("m")
    expect(page.get_by_role("button", name="Unmute")).to_be_visible()
    assert page.evaluate(f"{SHOWN}.muted")
    page.keyboard.press("f")
    until(page, "document.fullscreenElement?.className.includes('live-frame')")
    page.keyboard.press("f")
    until(page, "!document.fullscreenElement")


def test_keys_typed_into_a_field_do_not_play(admin):
    page = open_live(admin)
    page.get_by_label("Day", exact=True).focus()
    page.keyboard.press("k")
    expect(page.locator(".stage-bar .play")).to_have_accessible_name("Play (K)")


def test_the_speed_changes(admin):
    page = open_at(admin, 5)
    page.get_by_label("Playback speed").select_option("4")
    assert page.evaluate(f"{SHOWN}.playbackRate") == 4
    # The keys belong to the video again, not to the list of speeds
    page.keyboard.press("k")
    until(page, f"{SHOWN}.paused")


def test_the_timeline_seeks_and_zooms(admin):
    page = open_at(admin, 90)
    pause(page)
    for step, wide in (("6 h", 4), ("1 h", 24), ("10 min", 144)):
        page.get_by_role("button", name=step, exact=True).click()
        assert page.evaluate("document.querySelector('.timeline-track').offsetWidth / document.querySelector('.timeline-wrap').clientWidth") == pytest.approx(wide, abs=0.1)
        # The shown moment stays in view
        line, wrap = page.locator(".tl-playhead").bounding_box(), page.locator(".timeline-wrap").bounding_box()
        assert abs(line["x"] - wrap["x"] - wrap["width"] / 2) < 3
    # A sixth of the three minutes is the middle of the first recording. The line shows the way before the video follows
    drag(page, 0.5, 1 / 6)
    expect(page.locator(".day-choice")).to_contain_text(re.compile(r"\d\d:\d\d:\d\d"))
    assert moment(page)[0] == admin.home.segments[1]
    page.mouse.up()
    until(page, f"Number({SHOWN}?.dataset.segId) === {admin.home.segments[0]} && {SHOWN}.currentTime > 25")
    assert moment(page)[1] < 40
    expect(page.locator(".day-choice")).to_contain_text("Today")


def test_the_wheel_zooms_between_the_steps(admin):
    page = open_live(admin)
    page.locator(".timeline-track").hover()
    page.keyboard.down("Control")
    page.mouse.wheel(0, -300)
    page.keyboard.up("Control")
    expect(page.locator(".timeline-wrap")).to_have_class(re.compile("zoomed"))
    expect(page.get_by_role("group", name="Timeline zoom").locator("[aria-pressed=true]")).to_have_count(0)


class Fingers:
    """Real touches on the timeline. Places are parts of its width."""

    def __init__(self, page):
        self.page = page
        self.line = page.context.new_cdp_session(page)
        self.box = page.locator(".timeline-wrap").bounding_box()

    def send(self, kind, *places, lower=0):
        points = [
            {"x": self.box["x"] + part * self.box["width"], "y": self.box["y"] + 20 + lower, "id": number}
            for number, part in enumerate(places)
        ]
        self.line.send("Input.dispatchTouchEvent", {"type": f"touch{kind}", "touchPoints": points})

    def move(self, before, after, steps=8, lower=0):
        self.send("Start", *before)
        for step in range(1, steps + 1):
            self.send("Move", *[a + (b - a) * step / steps for a, b in zip(before, after)], lower=lower * step / steps)


ZOOM = "document.querySelector('.timeline-track').offsetWidth / document.querySelector('.timeline-wrap').clientWidth"
CENTRE = """(() => { const wrap = document.querySelector(".timeline-wrap");
  return (wrap.scrollLeft + wrap.clientWidth / 2) / document.querySelector(".timeline-track").offsetWidth; })()"""


@pytest.fixture
def touched(visit, home):
    page = open_at(visit(home, size=PHONE, has_touch=True).log_in(ADMIN, ADMIN_PASSWORD), 5)
    pause(page)
    page.locator(".timeline-wrap").scroll_into_view_if_needed()
    page.wait_for_timeout(200)
    return page


def test_two_fingers_zoom_the_timeline(touched):
    before = moment(touched)
    fingers = Fingers(touched)
    fingers.move((0.4, 0.6), (0.1, 0.9))
    # Four times as far apart is four times as large, and the moment between the fingers stays there
    assert touched.evaluate(ZOOM) == pytest.approx(4, abs=0.2)
    assert touched.evaluate(CENTRE) == pytest.approx(0.5, abs=0.01)
    fingers.send("End", 0.1)
    fingers.send("End")
    fingers.move((0.1, 0.9), (0.45, 0.55))
    assert touched.evaluate(ZOOM) == 1
    fingers.send("End")
    # Nothing was sought
    assert moment(touched) == before


def test_a_finger_moves_a_zoomed_timeline_and_a_tap_seeks(touched):
    touched.get_by_role("button", name="10 min", exact=True).click()
    before, place = moment(touched), touched.evaluate(CENTRE)
    fingers = Fingers(touched)
    for start, end in ((0.2, 0.4), (0.4, 0.2)):
        fingers.move((start,), (end,))
        fingers.send("End")
        assert touched.evaluate(CENTRE) == pytest.approx(place - (0.2 / 144 if end > start else 0), abs=0.02 / 144)
        assert moment(touched) == before
    footage = touched.locator(".tl-seg").last.bounding_box()
    fingers.send("Start", (footage["x"] + footage["width"] * 0.8 - fingers.box["x"]) / fingers.box["width"])
    fingers.send("End")
    until(touched, f"{SHOWN}?.dataset.segId !== '{before[0]}'")


def test_a_second_finger_ends_the_choice_of_a_part(touched):
    touched.get_by_role("button", name="Select range").click()
    fingers = Fingers(touched)
    fingers.send("Start", 0.4)
    fingers.send("Move", 0.45)
    expect(touched.locator(".tl-selection")).to_be_visible()
    fingers.send("Start", 0.45, 0.6)
    expect(touched.locator(".tl-selection")).to_be_hidden()
    fingers.send("Move", 0.3, 0.8)
    until(touched, f"{ZOOM} > 2")
    fingers.send("End")


def test_a_finger_scrolls_the_page_over_the_timeline(touched):
    before = moment(touched)
    top = touched.evaluate("scrollY")
    fingers = Fingers(touched)
    fingers.move((0.5,), (0.5,), lower=-200)
    fingers.send("End")
    until(touched, f"scrollY > {top + 50}")
    assert moment(touched) == before


def test_a_click_near_a_mark_opens_its_beginning(admin):
    page = open_live(admin)
    mark = page.locator(".tl-inc").last.bounding_box()
    # Four pixels are five minutes, so without help nobody would hit the motion
    page.mouse.click(mark["x"] + mark["width"] + 4, mark["y"] + 5)
    until(page, f"{SHOWN}?.readyState >= 2")
    segment, second = moment(page)
    assert segment == admin.home.segments[2] and 10 <= second < 15


def test_the_days_can_be_changed(admin):
    page = open_live(admin)
    day = page.locator(".day-choice")
    expect(page.get_by_role("button", name="Next day")).to_be_disabled()
    expect(page.get_by_role("button", name="Today")).to_be_hidden()
    page.get_by_role("button", name="Previous day").click()
    expect(day).to_contain_text("Yesterday")
    expect(page.locator(".tl-note")).to_have_text("No footage")
    expect(page.locator(".cam-side")).to_contain_text("No motion on this day.")
    page.get_by_role("button", name="Next day").click()
    expect(page.locator(".tl-seg")).to_have_count(1)
    today = page.evaluate("new Date().toLocaleDateString('sv')")
    page.get_by_label("Day", exact=True).fill(str(date.fromisoformat(today) - timedelta(days=9)))
    expect(page.locator(".tl-note")).to_have_text("No footage")
    page.get_by_role("button", name="Today").click()
    expect(page.locator(".tl-seg")).to_have_count(1)
    expect(day).to_contain_text("Today")


def test_a_range_is_downloaded_as_one_video(admin):
    page = open_at(admin, 90)
    pause(page)
    page.get_by_role("button", name="10 min", exact=True).click()
    page.get_by_role("button", name="Select range").click()
    download = page.get_by_role("button", name="Download merged video")
    expect(download).to_be_disabled()
    before = moment(page)
    drag(page, 0.1, 0.6)
    page.mouse.up()
    expect(page.locator(".tl-note")).to_have_text(re.compile(r"^\d\d:\d\d:\d\d – \d\d:\d\d:\d\d 1 min \d+ s$"))
    # The video stays where it was
    assert moment(page) == before
    with page.expect_download() as started:
        download.click()
    assert started.value.suggested_filename == "cam-kitchen_range.mp4"
    expect(page.locator(".tl-note")).to_have_text("The download has started")
    page.get_by_role("button", name="Cancel selection").click()
    expect(download).to_be_hidden()
    expect(page.locator(".tl-selection")).to_be_hidden()
    expect(page.get_by_role("button", name="Select range")).to_be_visible()


def test_a_range_that_fails_says_why(admin):
    admin.expected.add((500, "/guards/cam-kitchen/range/prepare"))
    page = open_live(admin)
    page.route("**/range/prepare*", lambda route: route.fulfill(status=500, json={"detail": "The disk is full."}))
    page.get_by_role("button", name="10 min", exact=True).click()
    page.locator(".tl-seg").scroll_into_view_if_needed()
    page.get_by_role("button", name="Select range").click()
    drag(page, 0.1, 0.6)
    page.mouse.up()
    page.get_by_role("button", name="Download merged video").click()
    expect(page.locator(".tl-note.alert")).to_have_text("The disk is full.")
    expect(page.get_by_role("button", name="Download merged video")).to_be_enabled()


def test_the_controls_reach_the_phone(admin):
    page = open_live(admin)
    said = page.locator(".toast")
    page.get_by_role("button", name="Pause recording").click()
    expect(said).to_have_text("Recording pauses within about 30 seconds.")
    expect(page.get_by_role("button", name="Resume recording")).to_be_visible()
    tab(page, "Camera")
    for group, choice, answer in (
        ("Recording size", "720", "Recording size changes within about 30 seconds."),
        ("Motion sensitivity", "High", "Sensitivity set to High. The phone applies it within about 30 seconds."),
        ("Live preview frame rate", "10", "The live preview shows up to 10 pictures a second."),
    ):
        button = page.get_by_role("group", name=group).get_by_role("button", name=choice, exact=True)
        button.click()
        expect(said).to_have_text(answer)
        expect(button).to_have_attribute("aria-pressed", "true")
    answer = admin.home.phone("cam-kitchen", "POST", "heartbeat", json={"battery": 80, "queue_size": 0})
    wanted = {name: answer[name] for name in ("recording", "resolution", "motion_sensitivity", "preview_fps")}
    assert wanted == {"recording": False, "resolution": "HD", "motion_sensitivity": "high", "preview_fps": 10}


def test_an_answer_can_be_put_away(admin):
    page = open_live(admin)
    page.get_by_role("button", name="Pause recording").click()
    page.locator(".toast").click()
    expect(page.locator(".toast")).to_have_count(0)


def test_a_refused_change_says_so_and_changes_nothing(admin):
    admin.expected.add((500, "/admin/guards/cam-kitchen/control"))
    page = open_live(admin)
    page.route("**/control", lambda route: route.fulfill(status=500, json={"detail": "The database is locked."}))
    page.get_by_role("button", name="Pause recording").click()
    expect(page.locator(".toast.alert")).to_have_text("The database is locked.")
    expect(page.get_by_role("button", name="Pause recording")).to_be_visible()


def test_the_state_of_the_camera_is_told(admin):
    kitchen = {"battery": 80, "queue_size": 0, "recording": True, "moving": False}
    admin.home.phone("cam-kitchen", "POST", "heartbeat", json=kitchen)
    page = open_live(admin)
    tab(page, "Camera")
    assert facts(page) == {
        "Connection": "Online", "Last seen": "Now", "Battery": "80%", "Upload queue": "Empty", "Recording": "On", "Room": "Kitchen", "Phone": "Still", "Last moved": "Never",
    }
    page.get_by_role("link", name="Name and room").click()
    expect(page.get_by_role("region", name="Cameras")).to_be_visible()


@pytest.mark.parametrize("sent, shown", [
    ({"battery": 80, "queue_size": 3}, ("80%", "3 waiting")),
    ({"battery": 0, "queue_size": 0}, ("0%", "Empty")),
    ({"battery": None, "queue_size": None}, ("Unknown", "Unknown")),
])
def test_battery_and_queue_follow_the_phone(admin, sent, shown):
    def change(route):
        reply = route.fetch()
        layout = reply.json()
        for camera in layout["cameras"]:
            del camera["battery"], camera["queue_size"]
            camera.update(now)
        route.fulfill(response=reply, json=layout)

    # A server of an earlier version says nothing about them
    now = {}
    admin.page.route("**/layout", change)
    page = open_live(admin)
    tab(page, "Camera")
    battery = page.locator(".facts div", has_text="Battery")
    expect(battery).to_be_hidden()
    # The next answer brings them, without a new page
    now.update(sent)
    expect(battery).to_be_visible()
    seen = facts(page)
    assert (seen["Battery"], seen["Upload queue"]) == shown
    assert list(seen)[2:4] == ["Battery", "Upload queue"]


def test_a_phone_that_does_not_record_is_noticed(admin):
    stopped = {"battery": 80, "queue_size": 0, "recording": False}
    admin.home.phone("cam-kitchen", "POST", "heartbeat", json=stopped)
    page = open_live(admin)
    expect(page.locator(".watch-only[role=status]")).to_contain_text("The phone is not recording, although it should.")
    # Told to pause, it is right
    page.get_by_role("button", name="Pause recording").click()
    expect(page.locator(".watch-only[role=status]")).to_be_hidden()
    expect(page.locator("#topbar-title")).to_have_attribute("title", "Kitchen camera, paused")


def test_an_unusual_preview_rate_is_shown(admin):
    admin.home.ask("PUT", "/admin/guards/cam-kitchen/control", json={"recording": True, "resolution": None, "preview_fps": 7.5})
    page = open_live(admin)
    tab(page, "Camera")
    rates = page.get_by_role("group", name="Live preview frame rate")
    expect(rates.get_by_role("button")).to_have_text(["0.5", "1", "2", "5", "7.5", "10", "15"])
    expect(rates.locator("[aria-pressed=true]")).to_have_text("7.5")


def test_the_footage_is_listed_and_plays(admin):
    page = open_live(admin)
    tab(page, "Footage")
    rows = page.locator(".moment-row")
    expect(rows).to_have_count(3)
    expect(rows.first).to_contain_text("1 min 0 s")
    expect(rows.first).to_contain_text("1 motion")
    rows.nth(1).locator(".moment").click()
    until(page, f"{SHOWN}?.readyState >= 2")
    assert moment(page)[0] == admin.home.segments[1]
    rows.first.get_by_role("button", name="Open the recording").click()
    until(page, "document.querySelector('.modal video').readyState >= 1")
    page.locator(".modal").get_by_role("button", name="Close").click()
    expect(page.locator(".modal")).to_be_hidden()


def test_deleted_footage_leaves_the_day(admin):
    page = open_live(admin)
    tab(page, "Footage")
    page.get_by_role("button", name="Open the recording").nth(1).click()
    page.get_by_role("button", name="Delete this footage").click()
    page.get_by_role("dialog", name="Delete this footage?").get_by_role("button", name="Delete").click()
    expect(page.locator(".moment-row")).to_have_count(2)
    # A hole of a minute remains
    expect(page.locator(".tl-seg")).to_have_count(2)


def test_new_footage_appears_while_the_page_is_open(admin):
    page = admin.context.new_page()
    page.clock.install()
    page.goto("/#/camera/cam-kitchen")
    expect(page.locator(".tl-seg")).to_have_count(1)
    tab(page, "Footage")
    expect(page.locator(".moment-row")).to_have_count(3)
    admin.home.segment("cam-kitchen", admin.home.footage_from + 180)
    page.clock.run_for(61_000)
    expect(page.locator(".moment-row")).to_have_count(4)


def test_a_page_left_open_over_midnight_shows_the_new_day(admin):
    page = admin.context.new_page()
    page.clock.install()

    def last_longer(route):
        reply = route.fetch()
        ends = {name: reply.json()[name] + 2 * DAY_S for name in ("expires_at", "extend_limit")}
        route.fulfill(response=reply, json={**reply.json(), **ends})

    # The end of the session would build the page anew too
    page.route("**/admin/status", last_longer)
    page.goto("/#/camera/cam-kitchen")
    expect(page.locator(".tl-seg")).to_have_count(1)
    page.clock.set_system_time(page.evaluate("Date.now()") / 1000 + DAY_S)
    page.clock.run_for(61_000)
    expect(page.locator(".tl-seg")).to_have_count(0)
    expect(page.locator(".day-choice")).to_contain_text("Today")


def test_the_day_stays_where_it_is_when_a_phone_is_turned(phone):
    page = open_live(phone)
    page.get_by_role("button", name="1 h", exact=True).click()
    middle = "(() => { const wrap = document.querySelector('.timeline-wrap'); return wrap.scrollLeft / wrap.scrollWidth; })()"
    before = page.evaluate(middle)
    page.set_viewport_size({"width": 844, "height": 390})
    until(page, f"document.querySelector('.timeline-wrap').clientWidth > 600 && Math.abs({middle} - {before}) < 0.001")


def test_new_motion_appears_without_stopping_the_video(admin):
    page = open_at(admin, 5)
    admin.home.event("cam-kitchen", admin.home.footage_from + 160, score=0.8)
    expect(page.locator(".tl-inc")).to_have_count(3)
    expect(page.locator(".moment-row")).to_have_count(3)
    assert page.evaluate(f"!{SHOWN}.paused")
    assert moment(page)[0] == admin.home.segments[0]


def test_the_lines_of_earlier_recordings_do_not_stay(admin):
    page = open_at(admin, 5)
    for turn in range(5):
        page.locator(".moment-row .moment").nth(turn % 2).click()
        until(page, f"{SHOWN}.currentTime > 10.3 && {SHOWN}.textTracks[0].activeCues?.length === 1")
        page.wait_for_timeout(200)
        assert drawn_lines(page) == 1
