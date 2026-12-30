"""Alerts for the Viewer app. Google is played by a list, and the introducer by the one of test_pairing.py."""
import datetime
import json
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path

import pytest

import app.main as main
import pairing_helpers
from app import alerts, cloud_limits, keys, pairing
from app.main import create_app
from test_pairing import ADMIN, HOST, Introducer, log_in, pair

# The tests of the Viewer app check the same example
EXAMPLE = json.loads((Path(__file__).parent / "alert_example.json").read_text(encoding="utf-8"))
TOKEN = "token-guard-1"
pytestmark = pytest.mark.needs_package("cryptography", "websockets")


def query(app, sql, params=()):
    return pairing_helpers.query(app.state.database, sql, params)


def decrypt(message, private_key, public_key, secret):
    """The phone's side of RFC 8291."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    salt, point, sealed = message[:16], message[21:86], message[86:]
    derive = lambda start, material, info, size: HKDF(hashes.SHA256(), size, start, info).derive(material)
    shared = private_key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point))
    info = b"WebPush: info\0" + pairing.from_text(public_key) + point
    material = derive(pairing.from_text(secret), shared, info, 32)
    key = derive(salt, material, b"Content-Encoding: aes128gcm\0", 16)
    text = AESGCM(key).decrypt(derive(salt, material, b"Content-Encoding: nonce\0", 12), sealed, None)
    assert text[-1:] == b"\x02"
    return json.loads(text[:-1])


class Google:
    """Notes every message. answers holds the next statuses, or errors, and after them everything is accepted."""

    def __init__(self):
        self.messages, self.answers = [], []

    def __call__(self, address, headers, body):
        answer = self.answers.pop(0) if self.answers else 201
        if isinstance(answer, Exception):
            raise answer
        self.messages.append((address, headers, body, answer))
        return answer


class Phone:
    """The Viewer app of a paired phone."""

    def __init__(self, app, introducer, device, row_id):
        self.app, self.introducer, self.device, self.row_id = app, introducer, device, row_id
        [(self.id,)] = query(app, "SELECT device_id FROM paired_devices WHERE id = ?", (row_id,))
        self.time = int(time.time() * 1000)
        self.renew()

    def renew(self):
        from cryptography.hazmat.primitives.asymmetric import ec

        self.push_key = ec.generate_private_key(ec.SECP256R1())
        self.key, self.secret = keys.public_key_text(self.push_key), "BTBZMqHH6r4Tts7J_aSIgg"
        self.address = f"{alerts.PUSH_SERVICE}/fcm/send/{self.key}"

    def signed(self, name, **body):
        self.time += 1
        return json.dumps({"name": name, **alerts.sign(self.device.private_key, name, self.id, {"time": self.time, **body})})

    def bring(self, data):
        """The introducer passes on a message, and the answers for this phone are returned."""
        self.introducer.take()
        self.introducer.says(type="from_device", id=self.id, data=data)
        answers = [json.loads(sent["data"]) for sent in self.introducer.take() if sent["type"] == "to_device" and sent["id"] == self.id]
        with closing(sqlite3.connect(self.app.state.database)) as db:
            server_key = keys.public_key_text(keys.server_key(db))
        for answer in answers:
            pairing.check_signature(server_key, answer["signature"], alerts.signed_text(answer["name"], self.id, answer["body"]))
        return [(answer["name"], json.loads(answer["body"])) for answer in answers]

    def say(self, name, **body):
        return self.bring(self.signed(name, **body))

    def turn_on(self, **changes):
        return self.say("on", **{"address": self.address, "key": self.key, "secret": self.secret, **changes})

    def read(self, message):
        address, _, body, _ = message
        assert address == self.address
        signed = decrypt(body, self.push_key, self.key, self.secret)
        with closing(sqlite3.connect(self.app.state.database)) as db:
            server_key = keys.public_key_text(keys.server_key(db))
        pairing.check_signature(server_key, signed["signature"], alerts.signed_text("alert", self.id, signed["body"]))
        return json.loads(signed["body"])

    def state(self):
        [row] = query(
            self.app, "SELECT push_address, push_confirmed_at, push_tested_at, push_warned_at, push_failed_at FROM paired_devices WHERE id = ?",
            (self.row_id,),
        )
        return dict(zip(("address", "confirmed", "tested", "warned", "failed"), row))


@pytest.fixture
def google(monkeypatch):
    google = Google()
    monkeypatch.setattr(alerts, "post", google)
    monkeypatch.setattr(alerts, "RETRY_AFTER_S", 0)
    return google


@pytest.fixture
def backup(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "send_telegram", lambda token, chat, text: calls.append(text))
    return calls


@pytest.fixture
def app(tmp_path, google, backup):
    app = create_app(data_dir=tmp_path, guard_tokens={"guard-1": TOKEN}, admin_password=ADMIN, admins_need_second_factor=False)
    app.state.database = tmp_path / "onlyguarder.sqlite3"
    with closing(sqlite3.connect(app.state.database)) as db, db:
        values = [("outside_host", HOST), ("telegram_bot_token", "1:x"), ("telegram_chat_id", "42")]
        db.executemany("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", values)
    return app


@pytest.fixture
def introducer(app):
    return Introducer(app, version=3)


@pytest.fixture
def admin(app):
    return log_in(app)


@pytest.fixture
def new_phone(app, admin, introducer, google):
    def build(user_id=None, **options):
        return Phone(app, introducer, *pair(admin, introducer, user_id, **options))

    return build


@pytest.fixture
def phone(app, new_phone, google, backup):
    """Has alerts on, and has confirmed the first test."""
    phone = new_phone(name="Poco")
    assert phone.turn_on() == [("saved", {}), ("tested", {"result": "accepted"})]
    first = phone.read(google.messages.pop())
    assert (first["kind"], first["title"], first["text"]) == ("test", "", "")
    phone.say("shown", ids=[first["id"]])
    forget_all(app, google, backup)
    return phone


def forget_all(app, google, backup):
    """Pairing a device and other changes send alerts of their own."""
    app.state.phone_alerts.waiting.clear()
    google.messages.clear()
    backup.clear()


def alert(app, title="Motion: Hall", message="Motion at 12:00"):
    app.state.phone_alerts.submit(title, message)


def half_a_minute_later(app):
    app.state.phone_alerts.send_due_backups(time.monotonic() + alerts.CONFIRM_WAIT_S + 1)


# The rules that the server and the app share


def test_the_published_example_of_web_push():
    from cryptography.hazmat.primitives.asymmetric import ec

    sender = ec.derive_private_key(int.from_bytes(pairing.from_text("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), ec.SECP256R1())
    made = alerts.encrypt(
        b"When I grow up, I want to be a watermelon",
        "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
        "BTBZMqHH6r4Tts7J_aSIgg", pairing.from_text("DGv6ra1nlYgDCS1FRnbzlw"), sender,
    )
    assert pairing.to_text(made) == (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_"
        "yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"
    )


def test_the_shared_example():
    from cryptography.hazmat.primitives.serialization import load_der_private_key

    private_key = load_der_private_key(pairing.from_text(EXAMPLE["push_private_key"]), None)
    signed = decrypt(pairing.from_text(EXAMPLE["alert"]["message"]), private_key, EXAMPLE["push_public_key"], EXAMPLE["push_secret"])
    text = alerts.signed_text("alert", EXAMPLE["device_id"], signed["body"])
    pairing.check_signature(EXAMPLE["server_key"], signed["signature"], text)
    assert json.loads(signed["body"]) == EXAMPLE["alert"]["content"]
    name, body = alerts.read_signed(EXAMPLE["device_key"], EXAMPLE["device_id"], json.dumps(EXAMPLE["from_phone"]))
    assert name == "on" and alerts.ADDRESS.fullmatch(body["address"])
    with pytest.raises(ValueError):
        alerts.read_signed(EXAMPLE["device_key"], "another-phone", json.dumps(EXAMPLE["from_phone"]))


def test_google_gets_a_signed_request_without_a_personal_address(phone, app, google):
    alert(app)
    address, headers, _, _ = google.messages[0]
    token, key = headers["Authorization"].removeprefix("vapid t=").split(", k=")
    unsigned, signature = token.rsplit(".", 1)
    pairing.check_signature(key, signature, unsigned.encode())
    claims = json.loads(pairing.from_text(unsigned.split(".")[1]))
    assert claims["aud"] == "https://fcm.googleapis.com" and claims["sub"].startswith("https://github.com/")
    assert time.time() < claims["exp"] <= time.time() + 24 * 3600
    assert (headers["TTL"], headers["Urgency"], headers["Content-Encoding"]) == ("3600", "high", "aes128gcm")
    assert key == phone.say("ask")[0][1]["key"]


# An alert and its backup


def test_a_confirmed_alert_needs_no_backup(phone, app, google, backup):
    alert(app)
    shown = phone.read(google.messages.pop())
    assert (shown["kind"], shown["title"], shown["text"], shown["confirm"]) == ("alert", "Motion: Hall", "Motion at 12:00", True)
    before = phone.state()["confirmed"]
    phone.say("shown", ids=[shown["id"]])
    half_a_minute_later(app)
    assert backup == [] and phone.state()["confirmed"] > before


def test_an_unconfirmed_alert_goes_out_in_the_older_way_once(phone, app, google, backup):
    alert(app)
    assert backup == []
    half_a_minute_later(app)
    assert len(backup) == 1 and "Motion: Hall" in backup[0] and alerts.NOT_CONFIRMED in backup[0]
    half_a_minute_later(app)
    # A late confirmation changes nothing here, but the phone counts as reached
    phone.say("shown", ids=[phone.read(google.messages.pop())["id"]])
    assert len(backup) == 1 and app.state.phone_alerts.waiting == {}


def test_one_of_two_phones_is_enough(phone, new_phone, app, google, backup):
    second = new_phone(name="Second")
    second.turn_on()
    forget_all(app, google, backup)
    alert(app)
    to_first, to_second = google.messages
    assert phone.read(to_first)["id"] == second.read(to_second)["id"]
    second.say("shown", ids=[second.read(to_second)["id"]])
    half_a_minute_later(app)
    assert backup == []


def test_a_confirmation_counts_only_from_the_phone_that_got_the_message(phone, new_phone, app, google, backup):
    stranger = new_phone(name="Without alerts")
    forget_all(app, google, backup)
    alert(app)
    id = phone.read(google.messages.pop())["id"]
    stranger.say("shown", ids=[id])
    for wrong in (None, "x", [1, None, "x"], {}):
        phone.say("shown", ids=wrong)
    half_a_minute_later(app)
    assert len(backup) == 1 and stranger.state()["confirmed"] is None


def test_nobody_waits_when_nobody_can_confirm(phone, app, introducer, google, backup, monkeypatch):
    def now():
        backup.clear()
        google.messages.clear()
        alert(app)
        return len(google.messages), len(backup), alerts.NOT_CONFIRMED in "".join(backup)

    introducer.outside.version = 2
    assert now() == (1, 1, False)
    assert phone.read(google.messages[0])["confirm"] is False
    introducer.outside.version, introducer.outside.connection = 3, None
    assert now() == (1, 1, False)
    introducer.outside.connection = introducer
    monkeypatch.setattr(cloud_limits.CloudLimits, "must_save", lambda self, now: True)
    assert now() == (1, 1, False)
    monkeypatch.undo()
    monkeypatch.setattr(alerts, "post", google)
    monkeypatch.setattr(main, "send_telegram", lambda token, chat, text: backup.append(text))
    google.answers = [403]
    assert now() == (1, 1, True)
    phone.say("off")
    assert now() == (0, 1, False)


def test_a_dead_address_is_forgotten_and_the_admins_hear_of_it(phone, app, admin, google, backup):
    google.answers = [410]
    alert(app)
    assert phone.state()["address"] is None and phone.state()["failed"]
    # The alert itself, and the warning
    assert len(backup) == 2 and any("Alerts stopped" in text and "Poco" in text for text in backup)
    [device] = admin.get("/me/paired-devices").json()
    assert device["alerts"]["state"] == "stopped"
    phone.renew()
    phone.turn_on()
    assert admin.get("/me/paired-devices").json()[0]["alerts"]["state"] == "on"


@pytest.mark.parametrize("problem", [429, 503, OSError("no internet")])
def test_a_passing_problem_gets_one_more_try(phone, app, google, backup, problem):
    google.answers = [problem]
    alert(app)
    assert google.messages[-1][3] == 201 and backup == []
    google.answers = [problem, problem]
    alert(app)
    assert google.answers == [] and len(backup) == 1
    assert phone.state()["address"]


def test_a_camera_is_answered_at_once_although_google_hangs(phone, app, admin, monkeypatch, backup):
    monkeypatch.setattr(alerts, "THREADED", True)
    monkeypatch.setattr(alerts, "CONFIRM_WAIT_S", 0.3)
    hangs, called = threading.Event(), threading.Event()

    def post(*_):
        called.set()
        hangs.wait(10)
        return 201

    monkeypatch.setattr(alerts, "post", post)
    app.state.phone_alerts.start()
    began = time.monotonic()
    body = {"started_at": 3000.0, "ended_at": 3002.0, "score": 1.0}
    assert admin.post("/guards/guard-1/events", json=body, headers={"X-Guard-Token": TOKEN}).status_code == 200
    assert time.monotonic() - began < 5 and called.wait(5)
    ends = time.monotonic() + 5
    while not backup and time.monotonic() < ends:
        time.sleep(0.02)
    hangs.set()
    assert len(backup) == 1


def test_home_mode_stays_silent(phone, app, admin, google, backup):
    assert admin.put("/admin/alerts-mode", json={"mode": "home"}).status_code == 200
    google.messages.clear()
    backup.clear()
    body = {"started_at": 3000.0, "ended_at": 3002.0, "score": 1.0}
    assert admin.post("/guards/guard-1/events", json=body, headers={"X-Guard-Token": TOKEN}).status_code == 200
    assert google.messages == [] and backup == []


# Turning alerts on and off


def test_only_phones_of_admins_get_alerts(phone, app, admin, new_phone, introducer, google):
    user_id = admin.post("/admin/users", json={"username": "viewer", "password": "viewer-password-1", "is_admin": False}).json()["id"]
    log_in(app, "viewer", "viewer-password-1")
    others = new_phone(user_id)
    assert others.say("ask")[0][1]["wanted"] is False
    assert others.turn_on() == [("saved", {"refused": "not admin"})]
    computer = new_phone(kind="computer")
    assert computer.turn_on() == [("saved", {"refused": "not admin"})]
    # An admin who loses the role gets nothing from then on
    query(app, "UPDATE users SET is_admin = 0")
    google.messages.clear()
    alert(app)
    assert google.messages == []


def test_only_an_address_at_google_is_accepted(new_phone, google):
    phone = new_phone()
    for address in ("https://fcm.googleapis.com.example.net/fcm/send/" + "x" * 40, "http://fcm.googleapis.com/fcm/send/" + "x" * 40,
                    "https://fcm.googleapis.com@example.net/" + "x" * 40, "https://192.168.1.1/fcm/send/" + "x" * 40, "", None, 5,
                    phone.address + "\n", phone.address + "?x=1"):
        assert phone.turn_on(address=address) == [("saved", {"refused": "address"})], address
    for wrong in ({"key": "x"}, {"secret": "x"}, {"key": None}, {"secret": 5}):
        assert phone.turn_on(**wrong) == [("saved", {"refused": "address"})]
    assert google.messages == [] and phone.state()["address"] is None


def test_an_address_that_is_dead_from_the_start(new_phone, google, backup):
    phone = new_phone()
    backup.clear()
    google.answers = [410]
    assert phone.turn_on() == [("saved", {}), ("tested", {"result": "gone"})]
    assert phone.state()["address"] is None and backup == []


def test_old_changed_and_foreign_messages_have_no_effect(phone, new_phone, app, google):
    turned_on = phone.signed("on", address=phone.address, key=phone.key, secret=phone.secret)
    assert phone.bring(turned_on)[0] == ("saved", {})
    assert phone.say("off") == [("saved", {})]
    refused = [("saved", {"refused": "time", "newer_than": phone.time})]
    assert phone.bring(turned_on) == refused and phone.state()["address"] is None

    changed = json.loads(phone.signed("on", address=phone.address, key=phone.key, secret=phone.secret))
    changed["body"] = changed["body"].replace("/fcm/send/", "/wp/")
    other = new_phone(name="Other")
    for wrong in (json.dumps(changed), other.signed("on"), "", "[]", "[" * 10_000, "{}", None, 5, phone.signed("unknown"),
                  phone.signed("off", time=2**70), phone.signed("off", time="1"), phone.signed("off", time=True)):
        assert phone.bring(wrong) == []
    phone.introducer.says(type="from_device", id=["x"], data=turned_on)
    phone.introducer.says(type="from_device", id="unknown", data=turned_on)


def test_a_removed_phone_gets_and_says_nothing(phone, app, admin, google):
    assert admin.delete(f"/me/paired-devices/{phone.row_id}").status_code == 200
    google.messages.clear()
    assert phone.introducer.take() is not None
    phone.introducer.says(type="from_device", id=phone.id, data=phone.signed("ask"))
    alert(app)
    assert google.messages == [] and phone.introducer.take() == []


def test_a_test_alert_on_request(phone, new_phone, app, admin, google, backup):
    path = f"/me/paired-devices/{phone.row_id}/test-alert"
    admin.put("/admin/alerts-mode", json={"mode": "home"})
    google.messages.clear()
    assert admin.post(path).status_code == 200
    sent = phone.read(google.messages.pop())
    assert sent["kind"] == "try" and sent["title"] == "Test alert"
    assert admin.post(path).status_code == 409
    assert google.messages == []
    without = new_phone(name="Without alerts")
    assert "Turn them on" in admin.post(f"/me/paired-devices/{without.row_id}/test-alert").json()["detail"]
    assert admin.post("/me/paired-devices/999/test-alert").status_code == 404
    # A test needs no backup
    forget_all(app, google, backup)
    phone.app.state.phone_alerts.last_try.clear()
    assert admin.post(path).status_code == 200
    half_a_minute_later(app)
    assert backup == []


def test_a_phone_of_somebody_else_cannot_be_tested(phone, app, admin, google):
    admin.post("/admin/users", json={"username": "second", "password": "second-password-1", "is_admin": True})
    second = log_in(app, "second", "second-password-1")
    assert second.post(f"/me/paired-devices/{phone.row_id}/test-alert").status_code == 404
    assert google.messages == []


def test_the_state_that_the_viewer_shows():
    states = [pairing.describe_alerts(*row) for row in [
        ("computer", 1, 0, None, None, None), ("phone", 0, 1, None, None, None), ("phone", 1, 0, None, None, None),
        ("phone", 1, 0, 5.0, None, 3.0), ("phone", 1, 1, None, None, 3.0), ("phone", 1, 1, None, 5.0, 3.0),
    ]]
    assert states[0] is None
    assert [state["state"] for state in states[1:]] == ["not admin", "off", "stopped", "on", "silent"]


# The daily test


class Days:
    """Runs the check of every minute at chosen local times, counted in days from today."""

    def __init__(self, app, phone, monkeypatch):
        self.checks, self.monkeypatch = app.state.phone_alerts, monkeypatch
        # A week without a change of the clock, so every day has 24 hours
        self.midnight = datetime.datetime(2027, 1, 11).timestamp()
        self.checks.outage_at = 0.0
        query(app, "UPDATE paired_devices SET push_tested_at = ?, push_confirmed_at = ?", (self.at(0, 12), self.at(0, 13)))

    def at(self, day, hour, minute=0):
        return self.midnight + day * 86400 + hour * 3600 + minute * 60

    def check(self, *moment):
        now = self.at(*moment)
        self.monkeypatch.setattr(alerts.time, "time", lambda: now)
        self.checks.check_phones(now)
        # What was just sent as a warning goes out in the older way too, because the phone does not answer
        self.checks.send_due_backups(time.monotonic() + alerts.CONFIRM_WAIT_S + 1)


@pytest.fixture
def days(app, phone, monkeypatch):
    return Days(app, phone, monkeypatch)


def daily_tests(phone, google):
    return [content for content in map(phone.read, google.messages) if content["kind"] == "test"]


def test_every_morning_one_silent_test(days, phone, google, backup):
    days.check(1, 8, 59)
    assert google.messages == []
    days.check(1, 9, 0)
    days.check(1, 9, 1)
    [message] = google.messages
    assert phone.read(message)["kind"] == "test" and message[1]["Urgency"] == "normal"
    phone.say("shown", ids=[phone.read(message)["id"]])
    days.check(1, 18, 30)
    assert backup == [] and len(google.messages) == 1
    days.check(2, 9, 0)
    assert len(google.messages) == 2


def test_a_silent_phone_is_named_once(days, phone, google, backup):
    days.check(1, 9, 0)
    days.check(1, 17, 59)
    assert backup == []
    days.check(1, 18, 0)
    days.check(1, 18, 1)
    assert sum("Poco" in text and "has not confirmed an alert since" in text for text in backup) == 1
    assert phone.state()["warned"] == days.at(1, 18)
    days.check(2, 9, 0)
    days.check(2, 18, 30)
    assert sum("has not confirmed" in text for text in backup) == 1
    # Once it is back, it can be missed again
    phone.say("shown", ids=[phone.read(google.messages[-1])["id"]])
    assert phone.state()["warned"] is None
    days.check(3, 9, 0)
    days.check(3, 18, 0)
    assert sum("has not confirmed" in text for text in backup) == 2


def test_a_server_that_was_off_in_the_morning_tests_later(days, phone, google, backup):
    days.check(1, 16, 0)
    assert len(google.messages) == 1
    days.check(1, 18, 0)
    assert backup == []
    days.check(1, 20, 0)
    assert len(backup) == 1


def test_no_phone_is_blamed_for_a_missing_connection(days, phone, introducer, google, backup):
    days.check(1, 9, 0)
    introducer.outside.connection = None
    days.check(1, 14, 0)
    introducer.outside.connection = introducer
    days.check(1, 14, 1)
    assert len(google.messages) == 2
    introducer.outside.connection = None
    days.check(1, 17, 0)
    introducer.outside.connection = introducer
    days.check(1, 18, 30)
    days.check(2, 8, 0)
    assert backup == [] and len(google.messages) == 2
    days.check(2, 9, 0)
    days.check(2, 18, 0)
    assert len(daily_tests(phone, google)) == 3 and len(backup) == 1


@pytest.mark.parametrize("problem", [OSError("no answer"), 429, 503])
def test_a_test_that_never_left_is_sent_again(days, phone, google, backup, problem):
    google.answers = [problem, problem]
    for minute in range(4):
        days.check(1, 9, minute)
    arrived = [message for message in google.messages if message[3] == 201]
    assert len(arrived) == 1
    phone.say("shown", ids=[phone.read(arrived[0])["id"]])
    days.check(1, 18, 30)
    assert backup == []


def test_changed_clocks_give_no_second_test(days, phone, google):
    days.check(1, 9, 30)
    # The clock goes back by an hour and passes nine o'clock again
    days.check(1, 8, 30)
    days.check(1, 9, 0)
    days.check(1, 9, 30)
    assert len(google.messages) == 1


# Versions


def test_the_database_survives_an_older_version(phone, app, tmp_path, admin):
    with closing(sqlite3.connect(app.state.database)) as db, db:
        for column in ("push_confirmed_at", "push_tested_at", "push_warned_at", "push_reported_at"):
            db.execute(f"ALTER TABLE paired_devices DROP COLUMN {column}")
    again = create_app(data_dir=tmp_path, admin_password=ADMIN, admins_need_second_factor=False)
    again.state.database = app.state.database
    [device] = log_in(again).get("/me/paired-devices").json()
    assert device["alerts"] == {"state": "on", "confirmed_at": None}
