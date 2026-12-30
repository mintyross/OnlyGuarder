"""The setup guide: the state of every step, and the two tests that a new phone gets once."""
import sqlite3
import time
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app import cloud_limits
from app.main import create_app
from test_offline_alarm import introducer, of, open_sealed  # noqa: F401 (fixture)
from test_pairing import ADMIN, log_in
from test_phone_alerts import admin, app, backup, google, new_phone, query  # noqa: F401 (fixtures)
from test_second_factor import add_viewer, first_step, set_up, viewer_client

pytestmark = pytest.mark.needs_package("cryptography", "websockets")
PATH = "/admin/guide"


@pytest.fixture
def connected(app, introducer, monkeypatch):
    """The connection of the tests has no thread that would report its state."""
    status = {"state": "connected", "host": "", "since": 1.0, "reason": None}
    monkeypatch.setattr(app.state.outside_connection, "describe", lambda: status)
    return status


@pytest.fixture
def remote_state(app, monkeypatch):
    """The line service does not run in these tests."""
    status = {"state": "off"}
    monkeypatch.setattr(app.state.remote_access, "describe", lambda: status)
    return status


def states(client):
    return {step["id"]: step["state"] for step in client.get(PATH).json()["steps"]}


def done(client):
    return [step["id"] for step in client.get(PATH).json()["steps"] if step["done"]]


def confirm(phone, google):
    """The phone shows the newest message from Google and says so."""
    message = phone.read(google.messages[-1])
    phone.say("shown", ids=[message["id"]])
    return message


def alarm_tests(introducer):
    return of("alarm_test", introducer.take())


def confirm_alarm(phone, test):
    phone.say("shown", ids=[open_sealed(phone, test["message"])["id"]])


def set_up_phone(phone, google, introducer):
    """Everything that a person and the app do, up to the tick at the offline alarm."""
    phone.say("ask", alarm=True)
    phone.turn_on()
    confirm(phone, google)
    introducer.take()
    message = phone.read(google.messages[-1])
    # Not through say, which would throw away what the introducer gets
    phone.introducer.says(type="from_device", id=phone.id, data=phone.signed("shown", ids=[message["id"]]))
    [test] = alarm_tests(introducer)
    confirm_alarm(phone, test)


def watching(app):
    app.state.home_alarm.received({"type": "alarms", "count": 1})


# The tests of a new phone


def test_a_new_phone_gets_both_tests_once(app, admin, new_phone, introducer, google):
    phone = new_phone(name="Poco")
    phone.say("ask", alarm=True)
    phone.turn_on()
    assert [phone.read(message)["kind"] for message in google.messages] == ["test"]
    # Alerts work on the phone, so the visible test follows by itself
    confirm(phone, google)
    assert [phone.read(message)["kind"] for message in google.messages] == ["test", "try"]
    assert alarm_tests(introducer) == []

    message = phone.read(google.messages[-1])
    introducer.says(type="from_device", id=phone.id, data=phone.signed("shown", ids=[message["id"]]))
    [test] = alarm_tests(introducer)
    assert test["id"] == phone.id and open_sealed(phone, test["message"])["kind"] == "try"
    confirm_alarm(phone, test)

    # Neither the next minutes nor alerts that are turned off and on again repeat them
    sent = len(google.messages)
    for _ in range(3):
        app.state.phone_alerts.test_new_phones()
    phone.say("off")
    phone.turn_on()
    confirm(phone, google)
    assert [phone.read(message)["kind"] for message in google.messages[sent:]] == ["test"]
    assert alarm_tests(introducer) == []


def test_each_new_phone_is_tested_alone(app, new_phone, introducer, google):
    first, second = new_phone(name="First"), new_phone(name="Second")
    set_up_phone(first, google, introducer)
    before = len(google.messages)
    set_up_phone(second, google, introducer)
    assert {address for address, *_ in google.messages[before:]} == {second.address}


def test_the_tests_wait_until_they_can_arrive(app, admin, new_phone, introducer, google, monkeypatch):
    phone = new_phone(name="Poco")
    phone.turn_on()
    # A used up allowance, so nobody could confirm
    monkeypatch.setattr(cloud_limits.CloudLimits, "must_save", lambda *_: True)
    confirm(phone, google)
    assert len(google.messages) == 1 and states(admin)["test"] == "not sent"
    monkeypatch.undo()
    monkeypatch.setattr("app.alerts.post", google)
    app.state.phone_alerts.test_new_phones()
    assert len(google.messages) == 2 and states(admin)["test"] == "sent"

    # An older app does not know the offline alarm. After its update, the test follows
    confirm(phone, google)
    assert alarm_tests(introducer) == [] and states(admin)["alarm"] == "old app"
    phone.say("ask", alarm=True)
    introducer.take()
    app.state.phone_alerts.test_new_phones()
    assert len(alarm_tests(introducer)) == 1


def test_phones_of_viewers_are_not_tested(app, admin, new_phone, google):
    guest = admin.post("/admin/users", json={"username": "guest", "password": "viewer-password-1"}).json()["id"]
    log_in(app, "guest", "viewer-password-1")
    phone = new_phone(guest, name="Guest")
    phone.turn_on()
    app.state.phone_alerts.test_new_phones()
    assert google.messages == []


def test_a_phone_from_before_the_guide_is_not_tested_again(app, admin, new_phone, introducer, google, tmp_path):
    used, silent = new_phone(name="Used"), new_phone(name="Silent")
    set_up_phone(used, google, introducer)
    silent.turn_on()
    with closing(sqlite3.connect(app.state.database)) as db, db:
        # Built anew, because older versions of SQLite cannot drop a column next to a comment
        new = ("guide_alert_at", "guide_alarm_at", "try_confirmed_at")
        columns = ", ".join(row[1] for row in db.execute("PRAGMA table_info(paired_devices)") if row[1] not in new)
        db.execute(f"CREATE TABLE older AS SELECT {columns} FROM paired_devices")
        db.execute("DROP TABLE paired_devices")
        db.execute("ALTER TABLE older RENAME TO paired_devices")
    create_app(data_dir=tmp_path, admin_password=ADMIN, admins_need_second_factor=False)
    before = len(google.messages)
    introducer.take()
    silent.say("shown", ids=[silent.read(google.messages[-1])["id"]])
    app.state.phone_alerts.test_new_phones()
    assert len(google.messages) == before and alarm_tests(introducer) == []
    rows = query(app, "SELECT name, guide_alert_at, guide_alarm_at, try_confirmed_at IS NOT NULL FROM paired_devices ORDER BY id")
    assert rows == [("Used", 0, 0, 1), ("Silent", 0, 0, 0)]


def test_only_a_visible_test_alert_counts_as_one(app, admin, new_phone, introducer, google):
    phone = new_phone(name="Poco")
    phone.say("ask", alarm=True)
    phone.turn_on()
    confirm(phone, google)
    app.state.phone_alerts.submit("Motion: Hall", "Motion at 12:00")
    confirm(phone, google)
    assert states(admin)["test"] == "sent"


# The steps


def test_the_way_through_all_steps(app, admin, connected, new_phone, introducer, google, remote_state):
    with closing(sqlite3.connect(app.state.database)) as db, db:
        db.execute("DELETE FROM settings WHERE key LIKE 'telegram%'")
    connected["state"] = "off"
    shown = admin.get(PATH).json()
    assert [step["id"] for step in shown["steps"]] == ["factor", "outside", "phone", "alerts", "test", "alarm", "backup", "remote"]
    assert (shown["next"], shown["phone"]) == ("outside", None)
    assert states(admin) == {
        "factor": "on", "outside": "off", "phone": "none", "alerts": "none", "test": "none", "alarm": "none", "backup": "off", "remote": "none",
    }

    connected["state"] = "connected"
    assert admin.get(PATH).json()["next"] == "phone"
    phone = new_phone(name="Poco")
    shown = admin.get(PATH).json()
    assert (shown["next"], shown["phone"]) == ("alerts", {"id": phone.row_id, "name": "Poco"})
    assert states(admin)["alerts"] == "off"
    phone.say("ask", alarm=True)
    phone.turn_on()
    assert states(admin)["alerts"] == "waiting" and "alerts" not in done(admin)
    confirm(phone, google)
    assert admin.get(PATH).json()["next"] == "test" and states(admin)["test"] == "sent"
    introducer.take()
    message = phone.read(google.messages[-1])
    introducer.says(type="from_device", id=phone.id, data=phone.signed("shown", ids=[message["id"]]))
    assert admin.get(PATH).json()["next"] == "alarm" and states(admin)["test"] == "arrived"
    [test] = alarm_tests(introducer)
    app.state.home_alarm.sync()
    assert states(admin)["alarm"] == "starting"
    watching(app)
    assert states(admin)["alarm"] == "not tested"
    confirm_alarm(phone, test)
    assert states(admin)["alarm"] == "watching"
    # Only the recommended steps are left
    assert admin.get(PATH).json()["next"] == "backup"
    with closing(sqlite3.connect(app.state.database)) as db, db:
        rows = [("telegram_bot_token", "1:x"), ("telegram_chat_id", "42")]
        db.executemany("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", rows)
    assert admin.get(PATH).json()["next"] == "remote"
    remote_state["state"] = "ready"
    shown = admin.get(PATH).json()
    assert shown["next"] is None and all(step["done"] for step in shown["steps"])


def test_video_from_outside_is_a_step(app, admin, connected, new_phone, introducer, remote_state):
    phone = new_phone(name="Poco")
    for state in ("off", "not installed", "loading", "failed", "starting", "down"):
        remote_state["state"] = state
        assert states(admin)["remote"] == state and "remote" not in done(admin)
    remote_state["state"] = "ready"
    assert states(admin)["remote"] == "ready" and "remote" in done(admin)

    def remember(row_id):
        with closing(sqlite3.connect(app.state.database)) as db, db:
            sql = "INSERT INTO trusted_devices (user_id, token_hash, created_at, last_used_at) VALUES (1, ?, 1, 1)"
            db.execute(sql, (f"remote:{row_id}:abc",))

    # The login of another phone does not count
    remember(f"{phone.row_id}1")
    assert states(admin)["remote"] == "ready"
    remember(phone.row_id)
    assert states(admin)["remote"] == "used" and "remote" in done(admin)


def test_a_step_that_breaks_later_loses_its_tick(app, admin, connected, new_phone, introducer, google, remote_state):
    phone = new_phone(name="Poco")
    set_up_phone(phone, google, introducer)
    app.state.home_alarm.sync()
    watching(app)
    remote_state["state"] = "ready"
    everything = done(admin)
    assert everything == ["factor", "outside", "phone", "alerts", "test", "alarm", "backup", "remote"]

    def without(sql, step, state):
        with closing(sqlite3.connect(app.state.database)) as db, db:
            before = db.execute("SELECT * FROM paired_devices").fetchone()
            columns = [row[1] for row in db.execute("PRAGMA table_info(paired_devices)")]
            db.execute(sql)
        assert states(admin)[step] == state and step not in done(admin)
        with closing(sqlite3.connect(app.state.database)) as db, db:
            db.execute(f"UPDATE paired_devices SET {', '.join(f'{column} = ?' for column in columns)}", before)
        assert done(admin) == everything

    without("UPDATE paired_devices SET push_warned_at = 1", "alerts", "silent")
    without("UPDATE paired_devices SET push_address = NULL", "alerts", "off")
    without("UPDATE paired_devices SET push_address = NULL, push_failed_at = 1", "alerts", "stopped")
    without("UPDATE paired_devices SET push_address = NULL", "alarm", "none")
    without("UPDATE paired_devices SET alarm_warned_at = 1", "alarm", "missed")

    for state in ("connecting", "broken"):
        connected["state"] = state
        assert states(admin)["outside"] == state and "outside" not in done(admin)
    connected["state"] = "connected"
    app.state.home_alarm.pause(1, "admin")
    assert states(admin)["alarm"] == "paused" and "alarm" not in done(admin)
    app.state.home_alarm.pause(0, "admin")
    app.state.outside_connection.version = 3
    assert states(admin)["outside"] == "old" and states(admin)["alarm"] == "old introducer"
    # Other code than this server's copy is an open step too, but the alarm goes on
    app.state.outside_connection.version, app.state.outside_connection.build = 4, "0" * 16
    assert states(admin)["outside"] == "old" and states(admin)["alarm"] == "watching"


def test_the_newest_phone_counts_and_only_the_own_one(app, admin, connected, new_phone, introducer, google):
    set_up_phone(new_phone(name="Old phone"), google, introducer)
    second = admin.post("/admin/users", json={"username": "second", "password": "second-password-1", "is_admin": True}).json()["id"]
    other = log_in(app, "second", "second-password-1")
    assert states(other)["phone"] == "none"
    new_phone(second, name="Of the second admin")
    assert admin.get(PATH).json()["phone"]["name"] == "Old phone"
    time.sleep(0.01)
    new_phone(name="New phone")
    shown = admin.get(PATH).json()
    assert shown["phone"]["name"] == "New phone" and states(admin)["alerts"] == "off"


def test_who_can_see_it(tmp_path):
    app = create_app(data_dir=tmp_path, admin_password=ADMIN)
    admin = TestClient(app)
    assert first_step(admin).status_code == 200
    # Without a second factor there is only this one step
    assert admin.get(PATH).json() == {"steps": [{"id": "factor", "done": False, "state": "off"}], "next": "factor", "phone": None}
    set_up(admin)
    shown = admin.get(PATH).json()
    assert shown["steps"][0] == {"id": "factor", "done": True, "state": "on"} and shown["next"] == "outside" and len(shown["steps"]) == 8
    add_viewer(admin)
    assert viewer_client(app).get(PATH).status_code == 403
    assert TestClient(app).get(PATH).status_code == 401
