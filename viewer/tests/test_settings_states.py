"""The settings in states that need Cloudflare, Google, Telegram or a real phone. Their answers are drawn in states.py."""
import pytest
from playwright.sync_api import expect

from home import ADMIN, ADMIN_PASSWORD
from states import NOW, OFF, STATES, draw, from_outside, steps
from test_settings import dialog, press, row, said, save


def box(page, name):
    return page.locator(".settings .box", has=page.get_by_role("heading", name=name, exact=True))


def test_the_drawn_answers_look_like_the_real_ones(home):
    for path, drawn in STATES.items():
        real = home.ask("GET", path)
        if isinstance(real, dict):
            # Before the first report and the first update, two times are missing
            assert set(real) <= set(drawn), path
            assert set(drawn) - set(real) <= {"reported_at", "starts_again_at", "updated_at"}, path
    assert [step["id"] for step in home.ask("GET", "/admin/guide")["steps"]] == [step["id"] for step in STATES["/admin/guide"]["steps"]]


def test_the_setup_shows_what_is_next_and_goes_on_by_itself(admin):
    drawn = draw(admin, "/admin/guide", "/me/paired-devices")
    page = admin.open("#/settings/guide")
    expect(box(page, "Needed")).to_contain_text("3 / 6")
    expect(row(page, "Alerts on the phone")).to_contain_text("Next")
    expect(row(page, "Second factor").get_by_role("img", name="Done")).to_have_count(1)
    expect(row(page, "Alerts on the phone").get_by_role("img", name="Open")).to_have_count(1)
    count = page.locator("#setup-count")
    expect(count).to_have_text("3 / 8")
    expect(count).to_have_class("waits")
    row(page, "Test alert").click()
    expect(dialog(page)).to_contain_text("This follows after alerts are turned on.")
    # The open window follows the state
    drawn.state["/admin/guide"] = steps(alerts="on", test="not sent")
    press(page, "Send a test alert")
    said(page, 'A test alert is on its way to "Pixel 9".')
    assert drawn.sent == [("POST", "/me/paired-devices/1/test-alert", None)]
    drawn.state["/admin/guide"] = steps(alerts="on", test="arrived", alarm="watching")
    expect(dialog(page)).to_contain_text('A test alert was shown on "Pixel 9".')
    page.keyboard.press("Escape")
    expect(box(page, "Needed")).to_contain_text("Done")
    # What is left is only recommended
    expect(count).not_to_have_class("waits")


def test_the_steps_of_the_setup_lead_to_their_pages(admin):
    draw(admin, "/admin/guide", "/admin/telegram", telegram={"is_on": False, "bot": "", "chat": ""})
    page = admin.open("#/settings/guide")
    row(page, "A second way for alerts").click()
    press(page, "Set up Telegram")
    expect(page.locator(".settings-nav [aria-current]")).to_contain_text("Alerts")
    expect(dialog(page)).to_contain_text("Open BotFather")


def test_the_offline_alarm_is_tested_and_paused(admin):
    drawn = draw(admin, "/admin/offline-alarm", "/admin/outside")
    paused = {**drawn.state["/admin/offline-alarm"], "state": "paused", "paused_until": NOW + 14_400, "paused_by": "admin"}
    drawn.answers[("POST", "/admin/offline-alarm/pause")] = paused
    drawn.answers[("POST", "/admin/offline-alarm/test")] = drawn.state["/admin/offline-alarm"]
    page = admin.open("#/settings/alerts")
    alarm = box(page, "Offline alarm")
    expect(alarm.locator(".box-state")).to_have_text("Watching")
    row(page, "Test").click()
    expect(dialog(page)).to_contain_text("Last test arrived")
    press(page, "Send a test")
    said(page, "The test is on its way through the introducer.")
    page.keyboard.press("Escape")
    row(page, "Last alarm").click()
    expect(dialog(page)).to_contain_text("The internet was gone. A phone showed the alarm.")
    page.keyboard.press("Escape")
    row(page, "Pause").click()
    press(page, "4 h")
    drawn.state["/admin/offline-alarm"] = paused
    press(page, "Pause")
    expect(alarm.locator(".box-state")).to_have_text("Paused")
    assert drawn.sent == [("POST", "/admin/offline-alarm/test", None), ("POST", "/admin/offline-alarm/pause", {"hours": 4})]
    drawn.answers[("POST", "/admin/offline-alarm/pause")] = STATES["/admin/offline-alarm"]
    row(page, "Pause").click()
    drawn.state["/admin/offline-alarm"] = STATES["/admin/offline-alarm"]
    press(page, "End the pause")
    expect(alarm.locator(".box-state")).to_have_text("Watching")
    assert drawn.sent[-1] == ("POST", "/admin/offline-alarm/pause", {"hours": 0})


def test_the_waiting_time_is_saved_and_not_changed_under_the_hand(admin):
    drawn = draw(admin, "/admin/offline-alarm", "/admin/outside")
    page = admin.open("#/settings/alerts")
    wait = page.get_by_label("Waiting time", exact=True)
    expect(wait).to_have_value("5")
    for minutes in ("10", "30"):
        page.get_by_role("button", name="Waiting time, more").click()
        expect(wait).to_have_value(minutes)
    expect(page.get_by_role("button", name="Waiting time, more")).to_be_disabled()
    # The page looks every three seconds, and what is typed stays
    drawn.change("/admin/offline-alarm", state="starting")
    expect(box(page, "Offline alarm").locator(".box-state")).to_have_text("Starting…")
    expect(wait).to_have_value("30")
    save(page)
    said(page, "Saved.")
    assert drawn.sent == [("PUT", "/admin/offline-alarm", {"wait_minutes": 30})]


@pytest.mark.parametrize("state, word, note", [
    ("not connected", "Not watching", "The outside connection is down."),
    ("no phones", "Not watching", "No phone can get the alarm yet."),
    ("failed", "Not watching", "Turn alerts off and on again on the phone."),
    ("old introducer", "Not watching", "Update it under Remote access."),
])
def test_an_offline_alarm_that_does_not_watch_says_why(admin, state, word, note):
    draw(admin, "/admin/offline-alarm", "/admin/outside", offline_alarm={"state": state})
    page = admin.open("#/settings/alerts")
    expect(box(page, "Offline alarm").locator(".box-state")).to_have_text(word)
    expect(box(page, "Offline alarm")).to_contain_text(note)


def test_telegram_is_set_up_step_by_step(admin):
    drawn = draw(admin, "/admin/telegram", telegram={"is_on": False, "bot": "", "chat": ""})
    waiting = {"is_on": False, "bot": "", "chat": "", "setup": {"bot": "my_home_bot", "code": "k3v9x2m7", "seconds_left": 600, "problem": None}}
    drawn.answers[("POST", "/admin/telegram/setup")] = waiting
    drawn.answers[("POST", "/admin/telegram/setup/look")] = waiting
    page = admin.open("#/settings/alerts")
    expect(row(page, "Bot")).to_contain_text("Off")
    row(page, "Bot").click()
    press(page, "Set up Telegram")
    expect(dialog(page).get_by_role("link", name="Open BotFather")).to_have_attribute("href", "https://t.me/BotFather")
    field = dialog(page).get_by_label("4. Copy its whole answer and paste it here")
    field.fill("Done! Congratulations")
    press(page, "Next")
    expect(dialog(page)).to_contain_text("There is no token in this text.")
    token = "123456789:" + "A" * 35
    field.fill(f"Use this token to access the HTTP API:\n{token}\nKeep it secure")
    press(page, "Next")
    expect(dialog(page).get_by_role("link", name="Open your bot")).to_have_attribute("href", "https://t.me/my_home_bot?start=k3v9x2m7")
    expect(row(page, "Bot")).to_contain_text("Waits for you")
    assert drawn.sent[0] == ("POST", "/admin/telegram/setup", {"token": token})
    drawn.answers[("POST", "/admin/telegram/setup/look")] = STATES["/admin/telegram"]
    said(page, "Telegram works. A first message has arrived there.")
    expect(row(page, "Bot")).to_contain_text("Connected")
    press(page, "Send a test message")
    said(page, "The test message is in Telegram.")
    drawn.answers[("DELETE", "/admin/telegram")] = {"is_on": False, "bot": "", "chat": "", "setup": None}
    press(page, "Remove")
    press(page, "Remove")
    expect(row(page, "Bot")).to_contain_text("Off")


def test_video_from_outside_asks_for_a_proof(admin):
    drawn = draw(admin)
    off = {"is_on": False, "state": "off", "devices": []}
    drawn.answers[("PUT", "/admin/remote")] = off
    page = admin.open("#/settings/outside")
    switch = page.get_by_role("switch", name="Video from outside")
    expect(switch).to_be_checked()
    expect(box(page, "Cloudflare")).to_contain_text("Pixel 9 (admin)")
    switch.click()
    expect(dialog(page)).to_contain_text("1 phone is connected and will be cut off at once.")
    page.keyboard.press("Escape")
    expect(switch).to_be_checked()
    switch.click()
    press(page, "Turn off")
    expect(dialog(page)).to_contain_text("Enter your password.")
    dialog(page).get_by_label("Your password").fill("secret-enough")
    dialog(page).get_by_label("Code from your app, or a recovery code").fill("123456")
    drawn.state["/admin/remote"] = off
    press(page, "Turn off")
    expect(switch).not_to_be_checked()
    said(page, "Video from outside is off.")
    assert drawn.sent == [("PUT", "/admin/remote", {"is_on": False, "password": "secret-enough", "code": "123456"})]


def test_the_introducer_is_set_up_from_the_page(admin):
    drawn = draw(admin, "/admin/outside", outside=OFF)
    code = {**drawn.state["/admin/outside"], "setup": {"step": "code", "is_running": True, "is_stopping": False, "is_answered": False, "code": "WXYZ-1234", "seconds_left": 280}}
    drawn.answers[("POST", "/admin/outside/setup")] = code
    page = admin.open("#/settings/outside")
    setup = box(page, "Setup")
    expect(row(page, "Connection")).to_contain_text("Not set up")
    expect(page.get_by_role("switch")).to_have_count(0)

    drawn.state["/admin/outside"] = code
    setup.get_by_role("button", name="Set up", exact=True).click()
    expect(setup.locator(".code")).to_have_text("WXYZ-1234")
    expect(setup).to_contain_text("Valid for 4:")
    expect(setup.get_by_role("link", name="Open Cloudflare")).to_have_attribute("href", "https://dash.cloudflare.com/oauth2/device/verify")

    accounts = {**code, "setup": {"step": "accounts", "is_running": True, "is_stopping": False, "is_answered": False, "names": ["Mine", "Work"]}}
    drawn.state["/admin/outside"] = accounts
    setup.get_by_label("Cloudflare account").select_option(label="Work")
    # A new look at the state does not take the choice away
    page.wait_for_timeout(3500)
    expect(setup.get_by_label("Cloudflare account")).to_have_value("1")
    going_on = {**accounts, "setup": {**accounts["setup"], "is_answered": True}}
    drawn.answers[("POST", "/admin/outside/setup/answer")] = drawn.state["/admin/outside"] = going_on
    setup.get_by_role("button", name="Use this account").click()
    expect(setup).to_contain_text("Going on…")
    assert drawn.sent[-1] == ("POST", "/admin/outside/setup/answer", {"step": "accounts", "account": 1})

    done = {**STATES["/admin/outside"], "setup": {"step": "done", "result": "new", "is_running": False, "logged_out": True}}
    drawn.state["/admin/outside"] = done
    expect(setup).to_contain_text("The introducer is set up.")
    expect(row(page, "Connection")).to_contain_text("Connected")


def test_the_connection_can_be_ended(admin):
    drawn = draw(admin, "/admin/outside", outside={"state": "broken", "reason": "The introducer did not answer."})
    page = admin.open("#/settings/outside")
    expect(row(page, "Connection")).to_contain_text("Not connected")
    row(page, "Connection").click()
    expect(dialog(page)).to_contain_text("The introducer did not answer.")
    press(page, "Disconnect")
    drawn.change("/admin/outside", **OFF)
    press(page, "Disconnect")
    said(page, "Remote access is off.")
    expect(row(page, "Connection")).to_contain_text("Not set up")
    assert drawn.sent == [("DELETE", "/admin/outside", None)]


def test_the_free_allowance_warns(admin):
    draw(admin, "/admin/cloud-limits")
    # The older address of this page still works
    page = admin.open("#/settings/cloud")
    figures = box(page, "Free allowance").locator(".readings b")
    expect(figures).to_have_text(["75 %", "< 1 %", "9 h"])
    expect(figures.first).to_have_class("waits")
    row(page, "30 days").click()
    expect(dialog(page).locator("svg.allowance")).to_have_count(2)
    dialog(page).get_by_text("As a table").click()
    expect(dialog(page).locator("tbody tr")).to_have_count(26)


def test_the_health_names_what_is_wrong(admin):
    drawn = draw(admin, "/admin/system")
    page = admin.open("#/settings/server")
    health = box(page, "Health")
    expect(health.locator(".box-state")).to_have_text("Critical")
    expect(health.locator(".readings b")).to_have_text(["23 %", "95 %", "63 %", "54 °C"])
    row(page, "Details").click()
    expect(dialog(page)).to_contain_text("Memory use is critical.")
    expect(dialog(page).locator(".health-chart .line")).to_have_count(2)
    expect(dialog(page)).to_contain_text("Computer running for10 d 10 h")
    # The open window follows the server
    drawn.change("/admin/system", memory_used_bytes=1e9)
    expect(dialog(page)).to_contain_text("Every reading is in its normal range.")


def test_an_update_goes_on_with_the_introducer(admin):
    drawn = draw(admin, "/admin/update", "/admin/outside", update={"state": "running", "message": "Running the tests…"})
    drawn.answers[("POST", "/admin/outside/setup")] = {
        **STATES["/admin/outside"], "setup": {"step": "preparing", "is_running": True, "is_stopping": False, "is_answered": False},
    }
    page = admin.open("#/settings/server")
    expect(box(page, "Version")).to_contain_text("Running the tests…")
    expect(page.locator(".loading")).to_be_visible()
    expect(box(page, "Introducer")).to_have_count(0)
    drawn.change("/admin/outside", needs_update=True)
    drawn.change("/admin/update", state="success", message="The server is up to date.")
    expect(box(page, "Introducer")).to_contain_text("Preparing.")
    expect(page.locator(".loading")).to_be_hidden()
    expect(box(page, "Version").locator(".alert")).to_have_count(0)
    assert drawn.sent == [("POST", "/admin/outside/setup", None)]


def test_updates_come_from_released_versions_or_from_the_newest_changes(admin):
    drawn = draw(admin, "/admin/update")
    drawn.answers[("PUT", "/admin/update/source")] = {"source": "main"}
    page = admin.open("#/settings/server")
    expect(box(page, "Version")).to_contain_text("1.0.0")
    expect(row(page, "Install")).to_contain_text("Released versions")
    row(page, "Install").click()
    press(page, "Newest changes")
    press(page, "Save")
    expect(row(page, "Install")).to_contain_text("Newest changes")
    assert drawn.sent == [("PUT", "/admin/update/source", {"source": "main"})]
    # A server that runs a commit has no version to show
    drawn.change("/admin/update", installed_version=None, source="main")
    page.reload()
    expect(box(page, "Version")).to_contain_text("0123456")


def test_a_failed_update_is_red(admin):
    draw(admin, "/admin/update", update={"state": "error", "message": "The tests failed, so the old version stays."})
    page = admin.open("#/settings/server")
    expect(box(page, "Version").locator(".box-note.alert")).to_have_text("The tests failed, so the old version stays.")


def test_a_paired_device_is_renamed_tested_and_removed(admin):
    drawn = draw(admin, "/me/paired-devices", "/me/second-factor")
    page = admin.open("#/settings/security")
    expect(row(page, "Pixel 9")).to_contain_text("Alerts on")
    expect(row(page, "The old phone in the kitchen drawer")).to_contain_text("Silent")
    expect(row(page, "Recovery codes")).to_contain_text("2 left")
    row(page, "Pixel 9").click()
    dialog(page).get_by_label("Name", exact=True).fill("My phone")
    press(page, "Rename")
    said(page, "The name was saved.")
    row(page, "Pixel 9").click()
    press(page, "Send a test alert")
    said(page, 'A test alert is on its way to "Pixel 9".')
    row(page, "Laptop").click()
    expect(dialog(page).get_by_role("button", name="Send a test alert")).to_have_count(0)
    press(page, "Remove")
    press(page, "Remove")
    said(page, '"Laptop" was removed.')
    assert drawn.sent == [
        ("PUT", "/me/paired-devices/1", {"name": "My phone"}), ("POST", "/me/paired-devices/1/test-alert", None), ("DELETE", "/me/paired-devices/3", None),
    ]


def test_a_lost_device_is_removed_in_one_window(admin):
    drawn = draw(admin, "/me/paired-devices", "/me/second-factor")
    page = admin.open("#/settings/security")
    row(page, "Lost a device").click()
    press(page, "Remove")
    expect(dialog(page)).to_contain_text("Choose the device you lost.")
    dialog(page).get_by_label("The device you lost").select_option(label="Pixel 9")
    press(page, "Remove")
    expect(dialog(page)).to_contain_text("choose a new password too")
    assert drawn.sent == [("DELETE", "/me/paired-devices/1", None)]
    press(page, "Change password")
    expect(dialog(page).get_by_label("Again")).to_be_visible()


@pytest.fixture
def away(visit, home):
    guest = visit(home, app=True).log_in(ADMIN, ADMIN_PASSWORD)
    from_outside(guest)
    return guest


def test_from_outside_the_settings_are_only_for_looking(away):
    drawn = draw(away)
    page = away.open("#/settings/theme")
    forbidden = ["Add", "Save", "Clean", "Pair", "Update", "more", "less", "Pause", "Recovery"]
    for section in ("guide", "storage", "alerts", "cameras", "accounts", "security", "outside", "server"):
        page.goto(f"/#/settings/{section}")
        expect(page.locator(".settings .box:visible").first).to_be_visible()
        expect(page.locator(".outside-note")).to_be_visible()
        names = [each.inner_text() or each.get_attribute("aria-label") for each in page.locator(".settings button:visible").all()]
        assert [name for name in names if any(word in name for word in forbidden)] == [], section
        if section == "security":
            # What cannot be opened there is still told
            expect(row(page, "Second factor").get_by_text("On", exact=True)).to_be_visible()
            expect(row(page, "Recovery codes").get_by_text("2 left")).to_be_visible()
    page.goto("/#/settings/outside")
    expect(row(page, "Video from outside")).to_contain_text("On")
    row(page, "Connection").click()
    expect(dialog(page).get_by_role("button")).to_have_count(1)
    assert drawn.sent == []


def test_from_outside_a_window_offers_only_what_works_there(away):
    drawn = draw(away)
    page = away.open("#/settings/cameras")
    row(page, "Kitchen camera").click()
    expect(dialog(page)).to_contain_text("Battery80 %")
    expect(dialog(page).get_by_role("button")).to_have_count(1)
    # Another page takes the window along
    page.goto("/#/settings/accounts")
    expect(page.get_by_role("dialog")).to_have_count(0)
    row(page, "anna").click()
    expect(dialog(page).get_by_role("button")).to_have_count(2)
    press(page, "Paired devices")
    expect(dialog(page)).to_contain_text("No device is paired yet.")
    page.goto("/#/settings/security")
    row(page, "Pixel 9").click()
    expect(dialog(page).get_by_role("button")).to_have_count(2)
    press(page, "Remove")
    press(page, "Remove")
    said(page, '"Pixel 9" was removed.')
    row(page, "Password").click()
    expect(dialog(page).get_by_role("button", name="Change password")).to_be_visible()
    assert drawn.sent == [("DELETE", "/me/paired-devices/1", None)]


def test_the_open_log_goes_on(admin):
    drawn = draw(admin, "/admin/update", update={"state": "running", "message": "Running the tests…", "log": "first line"})
    page = admin.open("#/settings/server")
    row(page, "Log").click()
    log = dialog(page).locator("pre.log")
    expect(log).to_have_text("first line")
    lines = "\n".join(f"line {number}" for number in range(200))
    drawn.change("/admin/update", log=lines)
    expect(log).to_contain_text("line 199")
    at_end = "(node) => node.scrollHeight - node.scrollTop - node.clientHeight < 2"
    assert log.evaluate(at_end)
    # Whoever reads further up is not moved
    log.evaluate("(node) => { node.scrollTop = 100; }")
    drawn.change("/admin/update", log=lines + "\nthe end")
    expect(log).to_contain_text("the end")
    assert log.evaluate("(node) => node.scrollTop") == 100
