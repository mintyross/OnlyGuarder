"""The first setup, the login with one and two steps, the way back for a lost login, and the end of a session."""
import sqlite3
import time

from playwright.sync_api import expect

from conftest import PHONE
from home import ADMIN, ADMIN_PASSWORD, VIEWER, VIEWER_PASSWORD, main
from states import from_outside

from app.recover import create_code


def fill_login(page, password, name=ADMIN):
    page.locator("input[name=username]").fill(name)
    page.locator("input[name=password]").fill(password)
    page.get_by_role("button", name="Log in", exact=True).click()


def said(page, text):
    expect(page.locator(".login").get_by_role("alert")).to_have_text(text)


def code_now(secret, steps=0):
    return main.totp_code(secret, int(time.time() // 30) + steps)


def fill_setup(page, code, password, again=None):
    page.get_by_label("Setup code").fill(code)
    page.get_by_label("New password").fill(password)
    page.get_by_label("Again").fill(again or password)
    page.get_by_role("button", name="Create admin account").click()


def test_the_first_admin_is_created_on_the_first_visit(visit, empty_home):
    guest = visit(empty_home)
    guest.expected.add((401, "/admin/setup"))
    # The older address, which is still in some guides
    page = guest.open("admin")
    expect(page.get_by_role("heading", name="Welcome")).to_be_visible()
    expect(page.get_by_label("Setup code")).to_be_focused()
    code = empty_home.app.state.setup_code
    fill_setup(page, code, "short")
    said(page, "The password must be at least 8 characters.")
    fill_setup(page, code, ADMIN_PASSWORD, "something-else")
    said(page, "The two passwords are not the same.")
    page.get_by_label("Admin name").fill("Anna B")
    fill_setup(page, code, ADMIN_PASSWORD)
    said(page, "A name can have letters, digits, dots, dashes and underscores.")
    page.get_by_label("Admin name").fill("anna")
    fill_setup(page, "not-the-code", ADMIN_PASSWORD)
    said(page, "Wrong setup code")
    # Only the code was wrong, so only the code is typed again
    expect(page.get_by_label("Setup code")).to_be_focused()
    page.keyboard.type(code)
    page.keyboard.press("Enter")
    expect(page.get_by_role("dialog")).to_contain_text("Set up your second factor")
    page.get_by_role("button", name="Not now").click()
    expect(page.get_by_role("region", name="Security")).to_be_visible()
    visit(empty_home).log_in("anna", ADMIN_PASSWORD)
    # From now on, both addresses lead to the login
    later = visit(empty_home).open("admin")
    expect(later.get_by_role("heading", name="Log in")).to_be_visible()


def test_the_setup_code_can_be_found_again(visit, empty_home):
    page = visit(empty_home).open()
    page.get_by_label("New password").fill("half a pass")
    page.get_by_role("button", name="I missed the setup code").click()
    expect(page.get_by_role("dialog").locator(".copy-line span")).to_contain_text("journalctl -u onlyguarder")
    page.keyboard.press("Escape")
    expect(page.get_by_label("New password")).to_have_value("half a pass")


def test_the_browser_of_a_phone_can_create_the_first_account(visit, empty_home):
    page = visit(empty_home, size=PHONE, user_agent="Mozilla/5.0 (Linux; Android 13) Mobile").open()
    fill_setup(page, empty_home.app.state.setup_code, ADMIN_PASSWORD)
    # The rest is done in the app
    expect(page.get_by_role("heading", name="Use the app")).to_be_visible()
    visit(empty_home).log_in(ADMIN, ADMIN_PASSWORD)


def test_a_wrong_password_is_refused_and_the_right_one_opens(visit, home):
    guest = visit(home)
    guest.expected.add((401, "/login"))
    page = guest.open()
    expect(page.locator(".topbar")).to_be_hidden()
    expect(page.get_by_label("Password")).to_be_focused()
    fill_login(page, "not-the-password")
    said(page, "Wrong username or password")
    # The next try only has to be typed
    page.keyboard.type(ADMIN_PASSWORD)
    page.keyboard.press("Enter")
    expect(page.locator("#nav a.current .nav-name")).to_have_text("Dashboard")
    page.get_by_role("dialog").get_by_role("button", name="Not now").click()
    # A picture that is asked for during the logout would be refused
    page.wait_for_load_state("networkidle")
    page.locator("#logout").click()
    expect(page.locator(".login")).to_contain_text("You have logged out.")
    expect(page.locator("#nav")).to_be_hidden()
    page.reload()
    expect(page.get_by_role("heading", name="Log in")).to_be_visible()


def test_the_address_is_kept_through_the_login(visit, home):
    page = visit(home).open("#/events?camera=cam-kitchen")
    fill_login(page, ADMIN_PASSWORD)
    expect(page.locator(".list-page .moment")).to_have_count(2)


def test_an_admin_sets_up_the_second_factor_and_logs_in_with_it(visit, strict_home):
    first = visit(strict_home)
    page = first.open()
    fill_login(page, ADMIN_PASSWORD)
    expect(page.locator("#watch-only")).to_contain_text("until you set up your second factor")
    page.get_by_role("dialog").get_by_role("button", name="Set up").click()
    page.get_by_label("Your password").fill(ADMIN_PASSWORD)
    page.get_by_role("button", name="Continue").click()
    secret = page.locator(".authenticator-key").inner_text().replace(" ", "")
    page.get_by_label("The 6-digit code the app shows now").fill(code_now(secret))
    page.get_by_role("button", name="Switch on").click()
    codes = page.locator(".recovery-codes li")
    expect(codes).to_have_count(10)
    recovery = codes.first.inner_text()
    # A key or a click beside the dialog must not lose the codes
    page.keyboard.press("Escape")
    expect(codes).to_have_count(10)
    page.get_by_role("button", name="I saved them").click()
    expect(page.locator("#watch-only")).to_be_hidden()

    second = visit(strict_home)
    second.expected.add((401, "/login/code"))
    page = second.open()
    fill_login(page, ADMIN_PASSWORD)
    expect(page.get_by_role("heading", name="Enter your code")).to_be_visible()
    page.get_by_label("Code").fill("000000" if code_now(secret) != "000000" else "111111")
    page.get_by_role("button", name="Log in", exact=True).click()
    expect(page.locator(".login").get_by_role("alert")).to_be_visible()
    page.get_by_label("Code").fill(code_now(secret, 1))
    page.get_by_role("button", name="Log in", exact=True).click()
    expect(page.locator("#nav a.current .nav-name")).to_have_text("Dashboard")

    page = visit(strict_home).open()
    fill_login(page, ADMIN_PASSWORD)
    page.get_by_role("button", name="Use a recovery code").click()
    page.get_by_label("Recovery code").fill(recovery)
    page.get_by_role("button", name="Log in", exact=True).click()
    expect(page.get_by_role("dialog")).to_contain_text("You used a recovery code, and 9 are left.")


def test_the_way_back_for_a_lost_login(visit, home):
    page = visit(home).open()
    page.get_by_role("button", name="I can't log in").click()
    expect(page.locator(".copy-line span")).to_have_text("sudo bash /opt/onlyguarder/server/recover.sh")
    page.get_by_role("button", name="Viewer", exact=True).click()
    expect(page.locator(".login")).to_contain_text("Ask an admin for a new password")
    expect(page.locator(".login input")).to_have_count(0)
    page.get_by_role("button", name="Back to login").click()
    expect(page.get_by_role("heading", name="Log in")).to_be_visible()


def test_an_admin_gets_back_in_with_a_code_from_the_server(visit, home, tmp_path):
    with sqlite3.connect(tmp_path / "data" / "onlyguarder.sqlite3") as db:
        user = db.execute("SELECT id FROM users WHERE username = ?", (ADMIN,)).fetchone()[0]
        code = create_code(db, user)
    guest = visit(home)
    guest.expected.add((401, "/login/recover"))
    page = guest.open()
    page.get_by_role("button", name="I can't log in").click()
    set_password = page.get_by_role("button", name="Set new password")
    page.get_by_label("Code from the home server").fill("AAAA-AAAA-AAAA-AAAA")
    page.get_by_label("New password").fill("short")
    page.get_by_label("Again").fill("short")
    set_password.click()
    said(page, "The password must be at least 8 characters.")
    page.get_by_label("New password").fill("another-good-one")
    page.get_by_label("Again").fill("a-different-one")
    set_password.click()
    said(page, "The two passwords are not the same.")
    page.get_by_label("Again").fill("another-good-one")
    set_password.click()
    said(page, "Wrong account name, or the code is wrong or too old.")
    expect(page.get_by_label("Code from the home server")).to_be_focused()
    page.get_by_label("Code from the home server").fill(code)
    set_password.click()
    expect(page.locator("#nav a.current .nav-name")).to_have_text("Dashboard")
    visit(home).log_in(ADMIN, "another-good-one")


def test_from_outside_the_login_says_so(visit, home):
    guest = visit(home, size=PHONE, app=True)
    from_outside(guest)
    page = guest.open()
    expect(page.locator(".login")).to_contain_text("From outside")
    expect(page.locator(".login")).to_contain_text("This login is separate from the one at home.")
    page.get_by_role("button", name="I can't log in").click()
    expect(page.locator(".login")).to_contain_text("The code works only at home.")
    expect(page.locator(".login input")).to_have_count(0)
    page.get_by_role("button", name="Back to login").click()
    page.get_by_role("button", name="App settings").click()
    assert page.evaluate("window.appSettingsOpened")
    fill_login(page, VIEWER_PASSWORD, VIEWER)
    expect(page.locator("#nav a.current .nav-name")).to_have_text("Dashboard")


def test_a_login_that_took_too_long_begins_again(visit, home):
    guest = visit(home)
    guest.expected.add((410, "/login/code"))
    guest.page.route("**/login", lambda route: route.fulfill(json={"code_required": True, "login_token": "old"}))
    page = guest.open()
    fill_login(page, ADMIN_PASSWORD)
    page.get_by_label("Code").fill("123456")
    page.get_by_role("button", name="Log in", exact=True).click()
    expect(page.locator(".login")).to_contain_text("This login took too long. Enter your password again.")
    expect(page.get_by_label("Password")).to_be_focused()


def test_a_server_that_does_not_answer_is_named(visit, home):
    guest = visit(home)
    guest.page.route("**/admin/status", lambda route: route.abort())
    page = guest.open()
    expect(page.get_by_role("heading", name="No connection")).to_be_visible()
    page.unroute("**/admin/status")
    page.get_by_role("button", name="Try again").click()
    page.route("**/login", lambda route: route.abort())
    fill_login(page, ADMIN_PASSWORD)
    said(page, "The server does not answer. Try again.")
    page.unroute("**/login")
    page.get_by_role("button", name="Log in", exact=True).click()
    expect(page.locator("#nav a.current .nav-name")).to_have_text("Dashboard")


def test_a_late_answer_does_not_clear_the_login(admin):
    page = admin.open("#/cameras")
    expect(page.locator(".wall-tile")).to_have_count(3)
    page.locator("#logout").click()
    expect(page.locator(".login")).to_contain_text("You have logged out.")
    page.get_by_label("Password").fill("half a pass")
    admin.expected.add((401, "/layout"))
    page.evaluate("loadLayout(true)")
    expect(page.get_by_label("Password")).to_have_value("half a pass")
    expect(page.locator(".login")).to_contain_text("You have logged out.")


def test_a_session_that_ended_leads_to_the_login(admin):
    page = admin.open("#/cameras")
    expect(page.locator(".wall-tile")).to_have_count(3)
    # Whatever the page asks for next is refused
    for path in ("/layout", "/guards/cam-kitchen/snapshot", "/guards/cam-hallway/snapshot", "/notifications"):
        admin.expected.add((401, path))
    admin.context.clear_cookies()
    expect(page.locator(".login")).to_contain_text("Your session ended. Log in again.")
    expect(page.locator(".wall-tile")).to_have_count(0)


def test_a_session_is_extended_shortly_before_its_end(admin):
    page = admin.open("#/dashboard")
    prompt = page.locator("#session")
    expect(page.locator(".moment")).to_have_count(3)
    expect(prompt).to_be_hidden()
    page.evaluate("sessionEndsAt = Date.now() + 5 * 60000; updateSessionText()")
    expect(prompt).to_be_visible()
    prompt.get_by_role("button", name="Extend").click()
    expect(prompt).to_be_hidden()
    expect(page.locator(".toast")).to_have_text("Session extended.")


FIELDS = "[...document.querySelectorAll('form input')].map((each) => [each.autocomplete, each.name, each.value])"


def test_a_password_manager_knows_the_fields_of_the_login(visit, home):
    page = visit(home).open()
    expect(page.get_by_role("heading", name="Log in")).to_be_visible()
    assert page.evaluate(FIELDS) == [["username", "username", "admin"], ["current-password", "password", ""]]


def test_a_password_manager_knows_whose_password_a_window_asks_for(admin):
    page = admin.open("#/settings/security")
    page.locator(".settings .item", has_text="Password").first.click()
    window = page.get_by_role("dialog")
    expect(window).to_be_visible()
    assert page.evaluate(FIELDS) == [["username", "username", ADMIN], ["new-password", "new-password", ""], ["new-password", "new-password", ""]]
    # The name is only for the manager: nobody sees it, and the keyboard does not stop there
    expect(window.get_by_label("New password, at least 8 characters")).to_be_focused()
    assert page.evaluate("getComputedStyle(document.querySelector('.account-name')).opacity") == "0"
    # Enter presses the button of the window and does not send the form to the server
    page.keyboard.press("Enter")
    expect(window).to_contain_text("The password must be at least 8 characters.")
    assert "?" not in page.url
