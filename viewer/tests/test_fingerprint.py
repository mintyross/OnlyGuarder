"""The login with a fingerprint. The app around the page is played here, with a real key, and the server checks its signatures."""
import json
import re

from cryptography.hazmat.primitives.asymmetric import ec
from playwright.sync_api import expect

from conftest import PHONE
from home import ADMIN, ADMIN_PASSWORD

from app import fingerprint, keys, pairing

APP = """
  Object.assign(window.OnlyGuarderApp, {
    fingerprint: () => window.appState(),
    askForFingerprint: (id, name, challenge) => window.appSigns(name, challenge).then((text) => onlyGuarderFingerprint(id, JSON.parse(text))),
    forgetFingerprint: () => window.appForgets(),
  });
"""


class Finger:
    """The app's side. The state is kept in the page too, because the app answers it at once and Python cannot."""

    def __init__(self, visit, home):
        self.key, self.answer, self.asked = None, None, []
        self.visit = visit(home, size=PHONE, app=True)
        self.page = self.visit.page
        self.server_key = self.visit.context.request.get("/app/proof", params={"challenge": "A" * 43}).json()["key"]
        self.page.expose_function("appSigns", self.sign)
        self.page.add_init_script(
            APP.replace("window.appState()", "localStorage.getItem('test-finger') || 'none'")
            .replace("window.appForgets()", "localStorage.setItem('test-finger', 'none')")
        )

    def sign(self, name, challenge):
        self.asked.append(name)
        if self.answer is not None:
            return json.dumps(self.answer)
        if name == "add":
            self.key = ec.generate_private_key(ec.SECP256R1())
            self.page.evaluate("localStorage.setItem('test-finger', 'ready')")
        text = fingerprint.signed_text(name, self.server_key, challenge)
        return json.dumps({"key": keys.public_key_text(self.key), "signature": pairing.to_text(keys.short_signature(self.key, text))})

    def state(self):
        return self.page.evaluate("OnlyGuarderApp.fingerprint()")

    def turn_on(self):
        self.visit.log_in(ADMIN, ADMIN_PASSWORD).open("#/settings/security")
        switch = self.page.get_by_role("switch", name="Fingerprint on this phone")
        expect(switch).to_have_attribute("aria-checked", "false")
        switch.click()
        expect(switch).to_have_attribute("aria-checked", "true")
        return switch

    def end_login(self):
        self.visit.login_ended = True
        self.visit.context.request.post("/logout")

    def log_out(self):
        self.visit.login_ended = True
        self.page.evaluate("logOut()")
        expect(self.page.get_by_text("You have logged out.")).to_be_visible()


def signed_in(page):
    expect(page.locator("body")).to_have_class(re.compile("signed-in"))


def test_it_is_turned_on_used_and_turned_off(visit, home):
    finger = Finger(visit, home)
    finger.turn_on()
    finger.log_out()
    # After a logout, the app does not ask by itself
    assert finger.asked == ["add"]
    finger.page.get_by_role("button", name="Use your fingerprint").click()
    signed_in(finger.page)
    # A login that has ended asks at once when the app starts again
    finger.page.goto("about:blank")
    finger.end_login()
    finger.visit.open()
    signed_in(finger.page)
    assert finger.asked == ["add", "login", "login"]
    # A new admin is asked to set up the second factor after each login
    finger.page.get_by_role("dialog").get_by_role("button", name="Not now").click()
    finger.page.goto("/#/settings/security")
    switch = finger.page.get_by_role("switch", name="Fingerprint on this phone")
    switch.click()
    expect(switch).to_have_attribute("aria-checked", "false")
    assert finger.state() == "none"
    finger.log_out()
    expect(finger.page.get_by_text("Use your fingerprint")).to_have_count(0)


def test_an_open_page_asks_only_once_when_its_login_ends(visit, home):
    finger = Finger(visit, home)
    finger.turn_on()
    finger.page.goto("/#/dashboard")
    expect(finger.page.get_by_text("Kitchen").first).to_be_visible()
    finger.page.wait_for_load_state("networkidle")
    # Nobody touches the sensor, so a second question would show
    finger.answer = {}
    finger.end_login()
    finger.page.evaluate("Promise.all([refreshNotifications(), refreshNotifications(), loadLayout(true)])")
    expect(finger.page.get_by_text("Your session ended. Log in again.")).to_be_visible()
    finger.page.wait_for_timeout(500)
    assert finger.asked == ["add", "login"]


def test_logging_out_does_not_ask_for_the_finger(visit, home):
    finger = Finger(visit, home)
    finger.turn_on()
    # The answer to the logout is slow, and a refused request comes first
    finger.page.route("**/logout", lambda route: (finger.page.wait_for_timeout(700), route.continue_()))
    finger.visit.context.request.post("/logout")
    finger.visit.login_ended = True
    finger.page.evaluate("void logOut(), refreshNotifications()")
    expect(finger.page.get_by_text("You have logged out.")).to_be_visible()
    assert finger.asked == ["add"]


def test_the_password_stays_when_the_finger_does_not_work(visit, home):
    finger = Finger(visit, home)
    finger.turn_on()
    finger.log_out()
    button = finger.page.get_by_role("button", name="Use your fingerprint")
    # Somebody who does not want to keeps what was typed
    finger.page.get_by_label("Password").fill("half a pass")
    finger.answer = {}
    button.click()
    finger.page.wait_for_timeout(300)
    expect(finger.page.get_by_label("Password")).to_have_value("half a pass")
    finger.answer = {"problem": "Too many attempts. Try again later."}
    button.click()
    expect(finger.page.get_by_text("Too many attempts. Try again later.")).to_be_visible()
    finger.page.get_by_label("Password").fill(ADMIN_PASSWORD)
    finger.page.get_by_role("button", name="Log in", exact=True).click()
    signed_in(finger.page)


def test_a_key_that_home_has_ended_is_forgotten(visit, home):
    finger = Finger(visit, home)
    finger.turn_on()
    finger.visit.context.request.delete("/me/fingerprint")
    finger.log_out()
    finger.visit.expected.add((404, "/login/fingerprint"))
    finger.page.get_by_role("button", name="Use your fingerprint").click()
    expect(finger.page.get_by_text("The fingerprint login of this phone has ended.")).to_be_visible()
    expect(finger.page.get_by_text("Use your fingerprint")).to_have_count(0)
    assert finger.state() == "none"


def test_turning_it_on_can_be_cancelled_and_fail(visit, home):
    finger = Finger(visit, home)
    finger.visit.log_in(ADMIN, ADMIN_PASSWORD).open("#/settings/security")
    switch = finger.page.get_by_role("switch", name="Fingerprint on this phone")
    for answer in ({}, {"problem": "The fingerprint did not work. Use your password."}):
        finger.answer = answer
        switch.click()
        expect(switch).to_be_enabled()
        expect(switch).to_have_attribute("aria-checked", "false")
    expect(finger.page.get_by_text("The fingerprint did not work.")).to_be_visible()


def test_only_an_app_that_can_do_it_offers_it(visit, home, phone):
    for page in (phone.open("#/settings/security"), visit(home).log_in(ADMIN, ADMIN_PASSWORD).open("#/settings/security")):
        expect(page.get_by_role("button", name="Second factor")).to_be_visible()
        expect(page.get_by_text("Fingerprint on this phone")).to_have_count(0)
