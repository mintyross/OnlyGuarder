"""The first setup, the login with one and two steps, and the end of a session."""
import time

from playwright.sync_api import expect

from home import ADMIN, ADMIN_PASSWORD, main


def fill_login(page, password, name=ADMIN):
    page.locator("input[name=username]").fill(name)
    page.locator("input[name=password]").fill(password)
    page.get_by_role("button", name="Log in", exact=True).click()


def code_now(secret, steps=0):
    return main.totp_code(secret, int(time.time() // 30) + steps)


def test_the_first_admin_is_created_on_the_setup_page(visit, empty_home):
    guest = visit(empty_home)
    page = guest.open("admin")
    page.get_by_label("Setup code").fill(empty_home.app.state.setup_code)
    page.get_by_label("New password (at least 8 characters)").fill(ADMIN_PASSWORD)
    page.get_by_label("Repeat password").fill("something-else")
    page.get_by_role("button", name="Create admin account").click()
    expect(page.get_by_role("status")).to_have_text("The two passwords do not match.")
    page.get_by_label("Repeat password").fill(ADMIN_PASSWORD)
    page.get_by_role("button", name="Create admin account").click()
    expect(page.locator(".settings-heading h2")).to_have_text("My security")
    guest.open("admin")
    expect(page.get_by_role("link", name="Open the viewer")).to_be_visible()


def test_a_wrong_password_is_refused_and_the_right_one_opens(visit, home):
    guest = visit(home)
    guest.expected.add((401, "/login"))
    page = guest.open()
    fill_login(page, "not-the-password")
    expect(page.locator(".login .status.alert")).not_to_be_empty()
    fill_login(page, ADMIN_PASSWORD)
    expect(page.locator("#nav a.current .nav-name")).to_have_text("Dashboard")
    page.get_by_role("dialog").get_by_role("button", name="Not now").click()
    page.locator("#logout").click()
    expect(page.locator(".login")).to_contain_text("You have logged out.")
    expect(page.locator("#nav")).to_be_hidden()
    page.reload()
    expect(page.get_by_role("heading", name="Log in")).to_be_visible()


def test_the_address_is_kept_through_the_login(visit, home):
    page = visit(home).open("#/events?camera=cam-kitchen")
    fill_login(page, ADMIN_PASSWORD)
    expect(page.locator(".event-list .event")).to_have_count(2)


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
    expect(page.locator(".login .status.alert")).not_to_be_empty()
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
    expect(page.locator(".login-command")).to_have_text("sudo bash /opt/onlyguarder/server/recover.sh")
    page.get_by_role("button", name="Back to login").click()
    expect(page.get_by_role("heading", name="Log in")).to_be_visible()


def test_a_session_that_ended_leads_to_the_login(admin):
    page = admin.open("#/cameras")
    expect(page.locator(".camera-card")).to_have_count(3)
    # Whatever the page asks for next is refused
    for path in ("/layout", "/guards/cam-kitchen/snapshot", "/guards/cam-hallway/snapshot", "/notifications"):
        admin.expected.add((401, path))
    admin.context.clear_cookies()
    expect(page.locator(".login")).to_contain_text("Your session ended. Log in again.")
    expect(page.locator(".camera-card")).to_have_count(0)


def test_a_session_is_extended_shortly_before_its_end(admin):
    page = admin.open("#/dashboard")
    prompt = page.locator("#session")
    expect(page.locator(".moment")).to_have_count(3)
    expect(prompt).to_be_hidden()
    page.evaluate("sessionEndsAt = Date.now() + 5 * 60000; updateSessionText()")
    expect(prompt).to_be_visible()
    prompt.get_by_role("button", name="Extend").click()
    expect(prompt).to_be_hidden()
    expect(page.locator("#status")).to_have_text("Session extended.")
