"""The offline alarm on the server's side. introducer/test/alarms.test.js has the other side."""
import datetime
import json
import sqlite3
import time
from contextlib import closing

import pytest

from app import alerts, cloud_limits, offline_alarm, outside, pairing
from app.main import create_app
from test_pairing import ADMIN, Introducer, log_in
from test_phone_alerts import admin, app, backup, forget_all, google, new_phone, query  # noqa: F401 (fixtures)

pytestmark = pytest.mark.needs_package("cryptography", "websockets")
PATH = "/admin/offline-alarm"


@pytest.fixture
def introducer(app):
    return Introducer(app, version=4)


def with_alarm(phone):
    """What the newest app does when it is opened."""
    phone.say("ask", alarm=True)
    phone.turn_on()
    return phone


@pytest.fixture
def phone(app, new_phone, introducer, google, backup):
    phone = with_alarm(new_phone(name="Poco"))
    phone.say("shown", ids=[phone.read(google.messages.pop())["id"]])
    app.state.home_alarm.sync()
    app.state.home_alarm.received({"type": "alarms", "count": 1})
    forget_all(app, google, backup)
    introducer.take()
    return phone


def open_sealed(phone, message):
    body = pairing.from_text(message["body"])
    return phone.read((message["address"], None, body, None))


def valid_until(message):
    token = message["authorization"].removeprefix("vapid t=").split(", k=")[0]
    return json.loads(pairing.from_text(token.split(".")[1]))["exp"]


def of(kind, sent):
    return [message for message in sent if message["type"] == kind]


def sync(app, introducer):
    introducer.take()
    app.state.home_alarm.sync()
    return introducer.take()


# What the introducer gets


def test_each_phone_gets_an_alarm_that_only_it_can_read(phone, app, introducer):
    *sealed, settings = sync(app, introducer)
    assert [message["type"] for message in sealed] == ["alarm"]
    assert settings == {"type": "alarm_settings", "ids": [phone.id], "wait_s": 180, "pause_s": 0}
    message = sealed[0]["message"]
    content = open_sealed(phone, message)
    assert (content["kind"], content["title"], content["confirm"]) == ("silent", offline_alarm.TITLE, False)
    assert offline_alarm.TITLE not in json.dumps(sealed)
    assert (message["ttl"], message["urgency"], sealed[0]["kept_s"]) == (86400, "high", 23 * 3600)
    assert 22.9 * 3600 < valid_until(message) - time.time() <= 23 * 3600


def test_a_clock_that_is_set_right_later_changes_nothing(phone, app, introducer, google, monkeypatch):
    """A push service refuses everything that is valid for more than a day."""
    real, behind_s = time.time, 2 * 3600
    monkeypatch.setattr(time, "time", lambda: real() - behind_s)
    connection = app.state.outside_connection
    assert connection.learn_time({"error": "time", "now": int(real() * 1000)})
    assert abs(connection.right_time() - real()) < 5
    lasts = lambda: valid_until(of("alarm", sync(app, introducer))[0]["message"]) - real()
    assert 22.9 * 3600 < lasts() <= 23 * 3600 + 5
    monkeypatch.setattr(time, "time", real)
    assert abs(connection.right_time() - real()) < 5
    assert 22.9 * 3600 < lasts() <= 23 * 3600 + 5
    now = int(real() * 1000)
    silence(introducer, since=now - 600_000, until=now - 60_000)
    assert offline_alarm.describe_time(now / 1000 - 600, now / 1000 - 60) in phone.read(google.messages.pop())["text"]


def test_only_phones_of_admins_with_a_new_app_are_watched(phone, new_phone, app, admin, introducer):
    old_app = new_phone(name="Old app")
    old_app.say("ask")
    old_app.turn_on()
    new_phone(name="Without alerts").say("ask", alarm=True)
    assert [message["id"] for message in of("alarm", sync(app, introducer))] == [phone.id]
    shown = admin.get(PATH).json()
    assert [one["name"] for one in shown["phones"]] == ["Poco"] and [one["name"] for one in shown["other_phones"]] == ["Old app"]
    # Going back to an older app
    introducer.take()
    phone.say("ask")
    assert of("alarm", introducer.take()) == [] and of("alarm_settings", sync(app, introducer))[0]["ids"] == []


def test_the_introducer_hears_of_every_change_at_once(phone, new_phone, app, admin, introducer, monkeypatch):
    told, send = [], introducer.send
    monkeypatch.setattr(introducer, "send", lambda text: (told.append(json.loads(text)), send(text)))

    def ids_after(change):
        told.clear()
        change()
        return of("alarm_settings", told)[-1]["ids"]

    second_admin = admin.post("/admin/users", json={"username": "second", "password": "second-password-1", "is_admin": True}).json()["id"]
    log_in(app, "second", "second-password-1")
    other = new_phone(second_admin, name="Other")
    assert ids_after(lambda: with_alarm(other)) == [phone.id, other.id]
    assert ids_after(lambda: admin.put(f"/admin/users/{second_admin}", json={"is_admin": False})) == [phone.id]
    phone.renew()
    assert ids_after(phone.turn_on) == [phone.id]
    assert of("alarm", told)[-1]["message"]["address"] == phone.address
    assert ids_after(lambda: phone.say("off")) == []


def test_alarms_are_renewed_after_six_hours_and_after_a_new_connection(phone, app, introducer, monkeypatch):
    alarm, now = app.state.home_alarm, time.monotonic()
    introducer.take()
    alarm.check(time.time())
    assert of("alarm", introducer.take()) == []
    monkeypatch.setattr(offline_alarm.time, "monotonic", lambda: now + 6 * 3600 + 60)
    alarm.check(time.time())
    assert len(of("alarm", introducer.take())) == 1
    alarm.lost()
    assert alarm.watched is None
    alarm.connected()
    assert len(of("alarm", introducer.take())) == 1
    # What was changed without a word is noticed within a minute
    query(app, "DELETE FROM paired_devices")
    alarm.check(time.time())
    assert introducer.take()[-1]["ids"] == []


def test_an_older_introducer_gets_none_of_this(phone, app, admin, introducer):
    introducer.outside.version = 3
    app.state.home_alarm.connected()
    app.state.home_alarm.check(time.time())
    assert introducer.take() == [] and admin.get(PATH).json()["state"] == "old introducer"
    for path, body in ((f"{PATH}/pause", {"hours": 1}), (f"{PATH}/test", None)):
        reply = admin.post(path, json=body)
        assert reply.status_code == 409 and "Run the setup" in reply.json()["detail"]
    introducer.outside.connection = None
    assert "no outside connection" in admin.post(f"{PATH}/pause", json={"hours": 1}).json()["detail"]
    assert admin.get(PATH).json()["state"] == "not connected"


def test_a_long_break_says_what_it_means_for_the_phones(phone, app):
    message = lambda: query(app, "SELECT message FROM notifications ORDER BY id DESC LIMIT 1")[0][0]
    app.state.outside_connection.send_alert()
    assert message().startswith("The outside connection has been down for ten minutes. Phones may say")
    query(app, "UPDATE paired_devices SET alarm_app = 0")
    app.state.outside_connection.send_alert()
    assert message() == "The outside connection has been down for ten minutes."


def test_an_introducer_that_vanishes_in_the_middle_is_tried_again(phone, app, introducer):
    introducer.broken = True
    app.state.home_alarm.connected()
    assert app.state.home_alarm.synced is None
    introducer.broken = False
    app.state.home_alarm.check(time.time())
    assert len(of("alarm_settings", introducer.take())) == 1


# Settings


def test_waiting_time_and_pause_need_a_check_and_are_told(phone, app, admin, introducer, google):
    query(app, "UPDATE sessions SET verified_at = ?", (time.time() - 601,))
    assert admin.put(PATH, json={"wait_minutes": 10}).status_code == 428
    assert admin.post(f"{PATH}/pause", json={"hours": 4}).status_code == 428
    query(app, "UPDATE sessions SET verified_at = ?", (time.time(),))
    # Also in Home mode
    admin.put("/admin/alerts-mode", json={"mode": "home"})
    google.messages.clear()
    introducer.take()
    assert admin.put(PATH, json={"wait_minutes": 10}).json()["wait_minutes"] == 10
    assert of("alarm_settings", introducer.take())[-1]["wait_s"] == 600
    assert "10 minutes" in phone.read(google.messages.pop())["text"]

    shown = admin.post(f"{PATH}/pause", json={"hours": 4}).json()
    assert (shown["state"], shown["paused_by"]) == ("paused", "admin")
    assert 4 * 3600 - 5 < of("alarm_settings", introducer.take())[-1]["pause_s"] <= 4 * 3600
    told = phone.read(google.messages.pop())
    assert told["title"] == "Offline alarm paused" and "Done by admin." in told["text"]
    assert admin.post(f"{PATH}/pause", json={"hours": 0}).json()["state"] == "watching"
    assert of("alarm_settings", introducer.take())[-1]["pause_s"] == 0
    assert phone.read(google.messages.pop())["title"] == "Offline alarm resumed"
    for wrong in (-1, 2, 48, "x"):
        assert admin.post(f"{PATH}/pause", json={"hours": wrong}).status_code == 422
    assert admin.put(PATH, json={"wait_minutes": 1}).status_code == 422


def test_viewers_see_and_change_nothing(phone, app, admin):
    admin.post("/admin/users", json={"username": "viewer", "password": "viewer-password-1", "is_admin": False})
    viewer = log_in(app, "viewer", "viewer-password-1")
    replies = [viewer.get(PATH), viewer.put(PATH, json={"wait_minutes": 5}), viewer.post(f"{PATH}/pause", json={"hours": 1}), viewer.post(f"{PATH}/test")]
    assert [reply.status_code for reply in replies] == [403] * 4


def test_disconnecting_is_no_silence_but_is_told(phone, app, admin, introducer, google, backup):
    with closing(sqlite3.connect(app.state.database)) as db, db:
        outside.save_host(db, "introducer.example.workers.dev")
    google.messages.clear()
    introducer.take()
    assert admin.delete("/admin/outside").json() == {"ok": True, "alarm_stays": False}
    assert introducer.take()[-1] == {"type": "alarm_off"}
    told = phone.read(google.messages.pop())
    # No phone can confirm it any more, so nobody waits for that and no phone is blamed
    assert (told["title"], told["confirm"]) == ("Outside connection off", False)
    assert [text.splitlines()[0] for text in backup] == ["Outside connection off"] and alerts.NOT_CONFIRMED not in backup[0]
    introducer.outside.connection = None
    assert admin.delete("/admin/outside").json()["alarm_stays"] is True


# Tests of the way


def test_a_visible_test_shows_what_each_phone_said(phone, app, admin, introducer):
    introducer.take()
    assert admin.post(f"{PATH}/test").status_code == 200
    [sent] = introducer.take()
    content = open_sealed(phone, sent["message"])
    assert (sent["type"], sent["id"], content["kind"], content["confirm"]) == ("alarm_test", phone.id, "try", True)
    introducer.says(type="alarm_test", id=phone.id, result="accepted")
    test = lambda: admin.get(PATH).json()["phones"][0]["test"]
    assert (test()["result"], test()["confirmed_at"]) == ("accepted", None)
    phone.say("shown", ids=[content["id"]])
    assert test()["confirmed_at"]
    assert admin.post(f"{PATH}/test").status_code == 409


def test_an_ordinary_alert_does_not_prove_the_alarm(phone, app, google):
    app.state.phone_alerts.submit("Motion: Hall", "Motion at 12:00")
    phone.say("shown", ids=[phone.read(google.messages.pop())["id"]])
    assert query(app, "SELECT alarm_confirmed_at FROM paired_devices") == [(None,)]


def test_a_dead_address_found_by_a_test_is_forgotten(phone, app, admin, introducer, backup):
    admin.post(f"{PATH}/test")
    introducer.take()
    introducer.says(type="alarm_test", id=phone.id, result="gone")
    assert phone.state()["address"] is None and any("Alerts stopped" in text for text in backup)
    assert of("alarm_settings", introducer.take())[-1]["ids"] == []
    for wrong in ({"id": "x"}, {}, {"id": ["x"]}, {"id": phone.id, "result": {}}):
        introducer.says(type="alarm_test", **wrong)


def test_without_a_phone_there_is_nothing_to_test(app, admin, introducer):
    assert admin.get(PATH).json()["state"] == "no phones"
    assert "newest Viewer app" in admin.post(f"{PATH}/test").json()["detail"]


class Days:
    def __init__(self, app, phone, introducer, monkeypatch):
        self.app, self.phone, self.introducer, self.monkeypatch = app, phone, introducer, monkeypatch
        self.midnight = datetime.datetime(2027, 1, 11).timestamp()
        app.state.home_alarm.outage_at = app.state.phone_alerts.outage_at = 0.0
        moment = self.midnight + 12 * 3600
        query(
            app, "UPDATE paired_devices SET push_tested_at = ?1, push_confirmed_at = ?1, alarm_tested_at = ?1, alarm_confirmed_at = ?1", (moment,)
        )

    def check(self, day, hour, minute=0, push_works=True):
        """Returns the tests that went to the introducer."""
        now = self.midnight + day * 86400 + hour * 3600 + minute * 60
        self.monkeypatch.setattr(alerts.time, "time", lambda: now)
        self.introducer.take()
        self.app.state.phone_alerts.check()
        tests = [open_sealed(self.phone, sent["message"]) for sent in of("alarm_test", self.introducer.take())]
        if push_works:
            query(self.app, "UPDATE paired_devices SET push_confirmed_at = push_tested_at, push_warned_at = NULL")
        return tests


@pytest.fixture
def days(app, phone, introducer, monkeypatch):
    return Days(app, phone, introducer, monkeypatch)


def warnings(app, words="offline alarm does not reach"):
    return query(app, "SELECT COUNT(*) FROM notifications WHERE title LIKE ?", (f"%{words}%",))[0][0]


def test_every_morning_the_way_is_tested_without_a_sound(days, app, phone):
    assert days.check(1, 8, 59) == []
    [content] = days.check(1, 9)
    assert (content["kind"], content["title"]) == ("test", "") and days.check(1, 9, 1) == []
    phone.say("shown", ids=[content["id"]])
    assert days.check(1, 18, 30) == [] and warnings(app) == 0
    assert len(days.check(2, 9)) == 1
    days.check(2, 17, 59)
    assert warnings(app) == 0
    days.check(2, 18)
    days.check(2, 18, 1)
    assert warnings(app) == 1


def test_a_phone_without_any_alerts_is_named_only_once(days, app):
    days.check(1, 9, push_works=False)
    days.check(1, 18, push_works=False)
    assert warnings(app) == 0 and warnings(app, "gets no alerts") == 1
    assert app.state.home_alarm.describe()["phones"][0]["missed"] is True


def test_a_daily_test_that_never_left_is_sent_again(days, app, phone, introducer, monkeypatch):
    # The introducer could not reach Google
    assert len(days.check(1, 9)) == 1
    introducer.says(type="alarm_test", id=phone.id, result="later")
    assert len(days.check(1, 9, 1)) == 1
    introducer.says(type="alarm_test", id=phone.id, result="accepted")
    # The answer to a visible test says nothing about the daily one
    introducer.says(type="alarm_test", id=phone.id, result="later")
    assert days.check(1, 9, 2) == []
    # The connection was lost in this moment
    introducer.broken = True
    assert days.check(2, 9) == []
    introducer.broken = False
    [content] = days.check(2, 9, 1)
    phone.say("shown", ids=[content["id"]])
    days.check(2, 18, 30)
    assert warnings(app) == 0


def test_the_daily_test_waits_while_the_allowance_is_saved(days, app, introducer, monkeypatch):
    monkeypatch.setattr(cloud_limits.CloudLimits, "must_save", lambda self, now: True)
    assert days.check(1, 9) == []
    monkeypatch.setattr(cloud_limits.CloudLimits, "must_save", lambda self, now: False)
    assert len(days.check(1, 10)) == 1


# Home is back


def silence(introducer, minutes=38, **changes):
    now = int(time.time() * 1000)
    message = {"since": now - minutes * 60_000, "until": now, "rounds": 1, "confirmed": True, **changes}
    introducer.says(type="silence", **message)
    return message


def test_the_admins_hear_that_home_is_back_once(phone, app, admin, introducer, google):
    introducer.take()
    message = silence(introducer)
    assert introducer.take()[-1] == {"type": "silence_noted", "since": message["since"]}
    told = phone.read(google.messages.pop())
    assert told["title"] == "Your home is back" and "It was silent from" in told["text"]
    # The introducer had not heard the answer
    introducer.says(type="silence", **message)
    assert google.messages == [] and introducer.take()[-1]["type"] == "silence_noted"
    [shown] = admin.get(PATH).json()["silences"]
    assert (shown["since"], shown["sent"], shown["confirmed"]) == (message["since"] / 1000, True, True)
    for wrong in ({"since": "x"}, {"until": None}, {"rounds": "1"}, {"until": 10**12}, {"since": True}):
        silence(introducer, 50, **wrong)
    assert len(admin.get(PATH).json()["silences"]) == 1


def test_the_likely_cause():
    since = 10_000.0
    cause = offline_alarm.likely_cause
    assert cause(since, since - 500, since - 9000, None) == "internet"
    assert cause(since, since - 500, since - 9000, since - 7000) == "internet"
    assert cause(since, since - 500, since - 9000, since - 60) == "power"
    assert cause(since, since - 500, since - 9000, since + 60) == "power"
    assert cause(since, since + 500, since - 9000, None) == "program"
    assert cause(since, since + 500, since + 400, since + 1) == "computer"


def test_the_server_that_ran_all_the_time_says_so(phone, app, introducer, google, monkeypatch):
    alarm = app.state.home_alarm
    monkeypatch.setattr(offline_alarm, "uptime", lambda: 900_000.0)
    alarm.program_started_at_uptime = 800_000.0
    silence(introducer)
    assert "internet was probably down" in phone.read(google.messages.pop())["text"]
    alarm.program_started_at_uptime = 900_000.0 - 60
    silence(introducer, 39)
    assert "OnlyGuarder was started again" in phone.read(google.messages.pop())["text"]


def test_the_mains_power_of_a_laptop(tmp_path):
    assert offline_alarm.has_mains_power(tmp_path / "missing") is None and offline_alarm.has_mains_power(tmp_path) is None
    for name, files in {"BAT0": {"type": "Battery"}, "AC": {"type": "Mains", "online": "1"}}.items():
        (tmp_path / name).mkdir()
        for file, text in files.items():
            (tmp_path / name / file).write_text(text + "\n")
    assert offline_alarm.has_mains_power(tmp_path) is True
    (tmp_path / "AC" / "online").write_text("0\n")
    assert offline_alarm.has_mains_power(tmp_path) is False


def test_times_over_midnight_have_a_date():
    noon = datetime.datetime(2027, 1, 11, 12).timestamp()
    assert offline_alarm.describe_time(noon, noon + 2280) == "from 12:00 to 12:38"
    assert offline_alarm.describe_time(noon, noon + 86400) == "from 2027-01-11 12:00 to 2027-01-12 12:00"


def test_the_database_survives_an_older_version(phone, app, tmp_path):
    silence(phone.introducer)
    with closing(sqlite3.connect(app.state.database)) as db, db:
        db.execute("DROP TABLE home_outages")
        # Built anew, because older versions of SQLite cannot drop a column next to a comment
        columns = [row[1] for row in db.execute("PRAGMA table_info(paired_devices)") if not row[1].startswith("alarm_")]
        columns.remove("id")
        db.execute(f"CREATE TABLE older (id INTEGER PRIMARY KEY, {', '.join(columns)})")
        db.execute(f"INSERT INTO older (id, {', '.join(columns)}) SELECT id, {', '.join(columns)} FROM paired_devices")
        db.execute("DROP TABLE paired_devices")
        db.execute("ALTER TABLE older RENAME TO paired_devices")
    again = create_app(data_dir=tmp_path, admin_password=ADMIN, admins_need_second_factor=False)
    again.state.database = app.state.database
    shown = log_in(again).get(PATH).json()
    assert shown["phones"] == [] and len(shown["other_phones"]) == 1 and shown["silences"] == []
