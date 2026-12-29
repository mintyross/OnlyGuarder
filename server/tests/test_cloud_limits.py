"""What the introducer has used of the free allowance: storing it, showing it and the warning."""
import datetime
import json
import sqlite3
import threading
import time
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app import cloud_limits, outside
from app.main import create_app

ADMIN = "correct-horse-battery"
VIEWER = "viewer-password-1"
# 2026-12-28 12:00 UTC
NOON = 1798459200.0
DAY = "2026-12-28"


def usage(day=DAY, **amounts):
    return {"day": day, "connections": 1, "messages": 720, "checks": 720, "rows_written": 2162, **amounts}


@pytest.fixture
def app(tmp_path):
    sent = []
    made = create_app(
        data_dir=tmp_path, admin_password=ADMIN, admins_need_second_factor=False,
        notify=lambda title, message: sent.append((title, message)),
    )
    made.state.sent = sent
    yield made
    made.state.outside_connection.stop()


@pytest.fixture
def report(app):
    """Passes a report on like the connection does."""
    return app.state.outside_connection.note_usage


def log_in(app, username="admin", password=ADMIN):
    client = TestClient(app)
    assert client.post("/login", json={"username": username, "password": password}).status_code == 200
    return client


def query(tmp_path, sql):
    with closing(sqlite3.connect(tmp_path / "onlyguarder.sqlite3")) as db:
        return db.execute(sql).fetchall()


def warnings(tmp_path):
    return [text for (text,) in query(tmp_path, "SELECT message FROM notifications WHERE kind = 'cloud' ORDER BY id")]


@pytest.fixture
def at(monkeypatch, app):
    """Sets the time that the page is asked for."""
    return lambda now: monkeypatch.setattr(app.state.outside_connection, "right_time", lambda: now)


def test_the_page_shows_today_and_the_last_report(app, report, at):
    client = log_in(app)
    at(NOON)
    empty = client.get("/admin/cloud-limits").json()
    assert (empty["state"], empty["today"], empty["reported_at"]) == ("off", None, None)

    report(usage(), NOON)
    report(usage(messages=721, rows_written=2163), NOON + 60)
    shown = client.get("/admin/cloud-limits").json()
    assert shown["today"] == {"rows_written": 2163, "requests": 1442}
    assert (shown["reported_at"], shown["limit"], shown["warn_at_percent"]) == (NOON + 60, 100_000, 70)
    midnight = datetime.datetime(2026, 12, 29, tzinfo=datetime.timezone.utc).timestamp()
    assert shown["starts_again_at"] == midnight

    # After midnight UTC the old numbers are not shown as today's
    at(midnight)
    shown = client.get("/admin/cloud-limits").json()
    assert shown["today"] is None and shown["days"][-2]["used"]["rows_written"] == 2163


def test_the_last_30_days(app, report, at):
    client = log_in(app)
    at(NOON)
    days = client.get("/admin/cloud-limits").json()["days"]
    assert len(days) == 30 and all(day["used"] is None for day in days)
    # Over the end of a month, in the order of the calendar
    assert (days[0]["day"], days[1]["day"], days[2]["day"], days[-1]["day"]) == ("2026-11-29", "2026-11-30", "2026-12-01", DAY)

    report(usage(), NOON)
    after_a_gap = datetime.datetime(2026, 12, 31, 23, 59, 59, tzinfo=datetime.timezone.utc).timestamp()
    report(usage(day="2026-12-31", messages=0, connections=0, checks=0, rows_written=150_000), after_a_gap)

    def shown(now):
        at(now)
        return {day["day"]: day["used"] for day in client.get("/admin/cloud-limits").json()["days"]}

    december = shown(after_a_gap)
    assert list(december)[-1] == "2026-12-31" and december["2026-12-29"] is december["2026-12-30"] is None
    assert december[DAY] == {"rows_written": 2162, "requests": 1441}
    # A day over the limit keeps its number, and zero is a report
    assert december["2026-12-31"] == {"rows_written": 150_000, "requests": 0}
    # One second later it is a new day, and old days leave at the other end
    january = shown(after_a_gap + 1)
    assert list(january)[-1] == "2027-01-01" and january["2027-01-01"] is None and january["2026-12-31"] is not None
    assert DAY in shown(NOON + 29 * 86400) and DAY not in shown(NOON + 30 * 86400)


def test_only_admins_see_it(app):
    client = log_in(app)
    assert client.post("/admin/users", json={"username": "guest", "password": VIEWER}).status_code == 200
    assert log_in(app, "guest", VIEWER).get("/admin/cloud-limits").status_code == 403
    assert TestClient(app).get("/admin/cloud-limits").status_code == 401


def test_a_new_introducer_on_the_same_day_does_not_lower_the_count(app, report, at):
    report(usage(), NOON)
    report(usage(connections=2, messages=1, checks=0, rows_written=5), NOON + 60)
    at(NOON)
    assert log_in(app).get("/admin/cloud-limits").json()["today"] == {"rows_written": 2162, "requests": 1442}


@pytest.mark.parametrize(
    "damaged",
    [
        None, [], "usage", {}, {"day": DAY},
        usage(messages=-1), usage(messages=1.5), usage(messages=True), usage(messages="720"), usage(messages=None),
        usage(rows_written=10**30), usage(day=None), usage(day=20261228), usage(day=[DAY]), usage(day="nonsense"),
        usage(day="2026-12-26"), usage(day="2026-12-30"),
    ],
)
def test_a_damaged_report_is_ignored(app, report, tmp_path, damaged):
    report(damaged, NOON)
    assert query(tmp_path, "SELECT * FROM cloud_usage") == []


def test_one_warning_a_day_at_70_percent(app, report, tmp_path):
    report(usage(rows_written=69_999), NOON)
    assert warnings(tmp_path) == []
    report(usage(rows_written=70_000), NOON + 60)
    report(usage(rows_written=95_000), NOON + 120)
    assert len(warnings(tmp_path)) == 1 and warnings(tmp_path)[0].startswith("70% of today's free allowance")
    assert [title for title, _ in app.state.sent] == ["Cloud limits"]

    # The next day counts again, and connections, messages and checks count together
    next_day = NOON + 86400
    report(usage(day="2026-12-29", messages=35_000, checks=34_998, rows_written=5), next_day)
    assert len(warnings(tmp_path)) == 1
    report(usage(day="2026-12-29", messages=35_000, checks=34_999, rows_written=5), next_day)
    assert len(warnings(tmp_path)) == 2
    # A late report for the day before does not warn again
    report(usage(rows_written=99_000), next_day)
    assert len(warnings(tmp_path)) == 2


def test_a_restart_does_not_repeat_the_warning(app, report, tmp_path):
    report(usage(rows_written=80_000), NOON)
    again = create_app(data_dir=tmp_path, admin_password=ADMIN, admins_need_second_factor=False, notify=lambda *_: None)
    again.state.outside_connection.note_usage(usage(rows_written=81_000), NOON + 60)
    assert len(warnings(tmp_path)) == 1


def test_a_warning_that_cannot_be_stored_is_tried_again(app, tmp_path):
    tries = []

    def warn(message):
        tries.append(message)
        if len(tries) == 1:
            raise sqlite3.OperationalError("database is locked")

    limits = cloud_limits.CloudLimits(app.state.outside_connection.open_db, warn)
    with pytest.raises(sqlite3.OperationalError):
        limits.note_report(usage(rows_written=80_000), NOON)
    for _ in range(2):
        limits.note_report(usage(rows_written=80_000), NOON)
    assert len(tries) == 2


@pytest.mark.needs_package("cryptography", "websockets")
def test_neither_a_damaged_report_nor_a_failing_count_ends_the_connection(tmp_path, monkeypatch):
    from websockets.sync.server import serve

    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    replies = [
        '{"type":"alive"}', '{"type":"alive","usage":"none"}', '{"type":"alive","usage":{"day":[],"messages":{}}}',
        # Too deep to be read. The good answer after it still counts
        "[" * 60_000, json.dumps({"type": "alive", "usage": usage(day=today)}),
    ]
    opened = []
    answered = threading.Event()

    def talk(connection):
        opened.append(1)
        for _ in connection:
            connection.send(replies.pop(0))
            if len(replies) == 1:
                connection.send(replies.pop(0))
            if not replies:
                replies.append(json.dumps({"type": "alive", "usage": usage(day=today)}))
                answered.set()

    monkeypatch.setattr(outside, "ALIVE_EVERY_S", 0.1)
    monkeypatch.setattr(outside, "CHANGE_CHECK_S", 0.02)
    counted = []

    with serve(talk, "127.0.0.1", 0) as introducer:
        threading.Thread(target=introducer.serve_forever, daemon=True).start()
        app = create_app(
            data_dir=tmp_path, admin_password=ADMIN, admins_need_second_factor=False, local_introducer=True,
        )
        connection = app.state.outside_connection
        store = connection.note_usage

        def busy_then_store(report, now):
            counted.append(report)
            if len(counted) == 5:
                raise sqlite3.OperationalError("database is locked")
            store(report, now)

        connection.note_usage = busy_then_store
        with connection.open_db() as db:
            outside.save_host(db, "127.0.0.1:%d" % introducer.socket.getsockname()[1])
        connection.address_changed()
        try:
            assert answered.wait(10)
            ends = time.monotonic() + 10
            while len(counted) < 8 and time.monotonic() < ends:
                time.sleep(0.02)
            assert len(counted) >= 8 and opened == [1]
            assert connection.describe()["state"] == "connected"
            assert query(tmp_path, "SELECT amount FROM cloud_usage WHERE kind = 'rows_written'") == [(2162,)]
        finally:
            connection.stop()
            introducer.shutdown()
