"""
Access from outside, without a real line: what a phone outside may do, its login, and its request through the introducer.
test_line.py tries the same with two real ends.
"""
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import pairing_helpers
from app import keys, main, pairing, remote
from app.main import create_app
from pairing_helpers import current_code, log_in_with_code
from test_pairing import HOST, Introducer, pair

ADMIN = "correct-horse-battery"
VIEWER = "viewer-password-1"
pytestmark = pytest.mark.needs_package("cryptography", "websockets")

# What works only at home. A new request must be added here, or to ALLOWED in app/remote.py when a stolen, unlocked phone
# may do it too
ONLY_AT_HOME = {
    # The first setup, the recovery and the older panel
    ("GET", "/admin"),
    ("POST", "/admin/setup"),
    ("POST", "/admin/login"),
    ("POST", "/admin/logout"),
    ("POST", "/login/recover"),
    # The own account
    ("DELETE", "/me/devices/{device_id}"),
    ("POST", "/me/fingerprint/challenge"),
    ("PUT", "/me/fingerprint"),
    ("DELETE", "/me/fingerprint"),
    ("PUT", "/me/paired-devices/{device_id}"),
    ("POST", "/me/paired-devices/{device_id}/test-alert"),
    ("POST", "/me/second-factor/setup"),
    ("POST", "/me/second-factor/confirm"),
    ("POST", "/me/second-factor/recovery-codes"),
    ("POST", "/me/second-factor/off"),
    # Pairing of phones, computers and cameras
    ("POST", "/admin/pairings"),
    ("GET", "/admin/pairings/{pairing_id}"),
    ("POST", "/admin/pairings/{pairing_id}/add"),
    ("DELETE", "/admin/pairings/{pairing_id}"),
    ("POST", "/admin/pairing-codes"),
    ("POST", "/pairing/complete"),
    # Alerts and the ways to the outside
    ("PUT", "/admin/settings"),
    ("POST", "/admin/telegram/setup"),
    ("POST", "/admin/telegram/setup/look"),
    ("DELETE", "/admin/telegram/setup"),
    ("POST", "/admin/telegram/test"),
    ("DELETE", "/admin/telegram"),
    ("POST", "/admin/outside/setup"),
    ("POST", "/admin/outside/setup/answer"),
    ("DELETE", "/admin/outside/setup"),
    ("POST", "/admin/outside/code"),
    ("DELETE", "/admin/outside"),
    ("PUT", "/admin/offline-alarm"),
    ("POST", "/admin/offline-alarm/pause"),
    ("POST", "/admin/offline-alarm/test"),
    ("PUT", "/admin/remote"),
    ("POST", "/outside/begin"),
    ("POST", "/outside/progress"),
    ("POST", "/outside/finish"),
    # Cameras, rooms, footage, accounts and the server
    ("PUT", "/admin/guards/{guard_id}/sensitivity"),
    ("PUT", "/admin/guards/{guard_id}/setup"),
    ("PUT", "/admin/guards/{guard_id}/control"),
    ("DELETE", "/admin/guards/{guard_id}"),
    ("DELETE", "/admin/guards/{guard_id}/segments/{segment_id}"),
    ("GET", "/admin/cleanup"),
    ("POST", "/admin/cleanup"),
    ("POST", "/admin/rooms"),
    ("DELETE", "/admin/rooms/{room_id}"),
    ("POST", "/admin/users"),
    ("PUT", "/admin/users/{user_id}"),
    ("DELETE", "/admin/users/{user_id}"),
    ("DELETE", "/admin/users/{user_id}/second-factor"),
    ("DELETE", "/admin/users/{user_id}/logins"),
    ("POST", "/admin/groups"),
    ("PUT", "/admin/groups/{group_id}"),
    ("DELETE", "/admin/groups/{group_id}"),
    ("POST", "/admin/update"),
    ("PUT", "/admin/update/source"),
    # What the cameras send
    ("POST", "/guards/{guard_id}/segments"),
    ("POST", "/guards/{guard_id}/events"),
    ("POST", "/guards/{guard_id}/events/{started_at}/picture"),
    ("POST", "/guards/{guard_id}/heartbeat"),
    ("GET", "/guards/{guard_id}/setup"),
    ("PUT", "/guards/{guard_id}/setup"),
    ("PUT", "/guards/{guard_id}/sensitivity"),
    ("POST", "/guards/{guard_id}/movements"),
    ("POST", "/guards/{guard_id}/snapshot"),
}


@pytest.fixture
def app(tmp_path):
    app = create_app(
        data_dir=tmp_path / "data", admin_password=ADMIN, guard_tokens={"guard-1": "token-1"}, line_starter=lambda: None,
    )
    app.state.database = tmp_path / "data" / "onlyguarder.sqlite3"
    pairing_helpers.query(app.state.database, "INSERT INTO settings (key, value) VALUES ('outside_host', ?)", (HOST,))
    yield app
    app.state.remote_access.stop()


@pytest.fixture
def introducer(app):
    return Introducer(app, version=4)


@pytest.fixture
def clock(monkeypatch):
    real, moved = time.time, {"by": 0.0}
    monkeypatch.setattr(time, "time", lambda: real() + moved["by"])
    return lambda seconds: moved.update(by=moved["by"] + seconds)


@pytest.fixture
def admin(app):
    return log_in_with_code(app, app.state.database, "admin", ADMIN)


def query(app, sql, params=()):
    return pairing_helpers.query(app.state.database, sql, params)


def new_code(app, username="admin"):
    """Each code works once, and a test needs more of them than a minute has."""
    query(app, "UPDATE users SET totp_last_step = NULL")
    return current_code(app.state.database, username)


def notifications(app):
    return query(app, "SELECT title, message, muted FROM notifications ORDER BY id")


class Outside:
    """A paired phone with a line, as the entrance shows it to the server."""

    def __init__(self, app, admin, introducer, name="Test phone", user_id=None):
        self.app = app
        self.device, self.row = pair(admin, introducer, user_id, name=name)
        [row] = query(
            app, "SELECT p.id, p.device_id, p.public_key, p.name, p.user_id, u.username FROM paired_devices p "
            "JOIN users u ON u.id = p.user_id WHERE p.id = ?", (self.row,),
        )
        self.known = remote.Device(*row)
        self.reconnect()

    def reconnect(self):
        cookies = self.client.cookies if hasattr(self, "client") else None
        self.line = remote.Line(1, self.known)
        self.client = TestClient(self.app.state.remote_access.app_for(self.line), base_url="https://home", cookies=cookies)

    def proof(self, challenge=None, signer=None):
        challenge = challenge or self.client.get("/remote/challenge").json()["challenge"]
        text = remote.signed_text("login", self.known.device_id, challenge)
        signature = pairing.to_text(keys.short_signature((signer or self.device).private_key, text))
        return {"X-OnlyGuarder-Challenge": challenge, "X-OnlyGuarder-Signature": signature}

    def give_password(self, username="admin", password=ADMIN, headers=None):
        body = {"username": username, "password": password}
        return self.client.post("/login", json=body, headers=self.proof() if headers is None else headers)

    def log_in(self, username="admin", password=ADMIN):
        reply = self.give_password(username, password)
        assert reply.status_code == 200, reply.text
        if "login_token" in reply.json():
            body = {"login_token": reply.json()["login_token"], "code": new_code(self.app, username)}
            reply = self.client.post("/login/code", json=body)
            assert reply.status_code == 200, reply.text
        return reply


@pytest.fixture
def outside(app, admin, introducer):
    return Outside(app, admin, introducer)


# The list


def test_the_page_knows_where_it_is_shown(admin, outside):
    assert admin.get("/admin/status").json()["outside"] is False
    assert outside.client.get("/admin/status").json()["outside"] is True


def test_both_ends_sign_the_same_texts():
    """OutsideTest.kt checks the same example."""
    example = json.loads((Path(__file__).parent / "remote_example.json").read_text(encoding="utf-8"))
    device = example["device_id"]
    assert remote.signed_text("connect", device, example["connect_body"]).decode() == example["connect_text"]
    assert remote.signed_text("login", device, example["challenge"]).decode() == example["login_text"]
    message = json.loads(example["connected"])
    pairing.check_signature(example["server_key"], message["signature"], remote.signed_text("connected", device, message["body"]))
    assert json.loads(message["body"]) == {"to": example["time"], "answer": example["answer"]}


def requests_of(app):
    return {(method, route.path) for route in app.routes for method in getattr(route, "methods", None) or () if method != "HEAD"}


def test_every_request_is_on_one_of_the_two_lists(app):
    known = requests_of(app)
    assert not known - remote.ALLOWED - ONLY_AT_HOME, "decide whether this is possible from outside"
    assert not (remote.ALLOWED | ONLY_AT_HOME) - known, "this request does not exist any more"
    assert not remote.ALLOWED & ONLY_AT_HOME


def filled(path):
    for name in ("guard_id", "user_id", "device_id", "segment_id", "event_id", "started_at", "pairing_id", "room_id", "group_id"):
        path = path.replace("{" + name + "}", "guard-1" if name == "guard_id" else "1")
    return path


@pytest.mark.parametrize("method, path", sorted(ONLY_AT_HOME))
def test_an_admin_outside_is_refused_what_works_only_at_home(shared_outside, method, path):
    reply = shared_outside.client.request(method, filled(path), json={}, headers={"X-Guard-Token": "token-1"})
    assert (reply.status_code, reply.json()) == (403, {"detail": "This is possible only at home."})


@pytest.fixture(scope="module")
def shared_outside(tmp_path_factory):
    folder = tmp_path_factory.mktemp("shared") / "data"
    app = create_app(data_dir=folder, admin_password=ADMIN, guard_tokens={"guard-1": "token-1"}, line_starter=lambda: None)
    app.state.database = folder / "onlyguarder.sqlite3"
    pairing_helpers.query(app.state.database, "INSERT INTO settings (key, value) VALUES ('outside_host', ?)", (HOST,))
    phone = Outside(app, log_in_with_code(app, app.state.database, "admin", ADMIN), Introducer(app, version=4))
    phone.log_in()
    return phone


@pytest.mark.parametrize("path", sorted(path for method, path in remote.ALLOWED if method == "GET" and "{" not in path))
def test_an_admin_outside_can_look(shared_outside, path):
    assert shared_outside.client.get(path, params={"challenge": "A" * 43}).status_code in (200, 422)


def test_unusual_ways_to_write_a_request_open_nothing(shared_outside):
    for method, path in (
        ("DELETE", "//admin/guards/guard-1"), ("DELETE", "/admin/guards/guard-1/"), ("DELETE", "/x/../admin/guards/guard-1"),
        ("DELETE", "/admin%2Fguards/guard-1"), ("PUT", "/index.html"), ("PATCH", "/admin/settings"), ("HEAD", "/admin"),
    ):
        reply = shared_outside.client.request(method, path)
        assert reply.status_code in (403, 404), (method, path, reply.status_code)
    # Another method in a header, or a claim to be at home, changes nothing
    headers = {"X-HTTP-Method-Override": "GET", "X-Forwarded-For": "192.168.1.20", "Forwarded": "for=192.168.1.20"}
    assert shared_outside.client.delete("/admin/guards/guard-1", headers=headers).status_code == 403


def test_the_public_files_of_the_viewer_are_there(outside):
    assert outside.client.get("/").status_code == 200
    assert outside.client.get("/server/app/main.py").status_code == 404


def test_only_small_requests_are_read(outside):
    outside.log_in()
    assert outside.client.post("/me/check", content=b" " * (remote.MOST_BODY_BYTES + 1)).status_code == 413
    assert outside.client.post("/me/check", content=iter([b"{}"])).status_code == 413


# The login


def test_a_login_needs_the_phone_itself(app, admin, introducer, outside):
    other = Outside(app, admin, introducer, name="Other phone")
    used = outside.proof()
    assert outside.give_password(headers=used).status_code == 200
    challenge = other.client.get("/remote/challenge").json()["challenge"]
    for headers in (
        {}, used, outside.proof(challenge="A" * 43), outside.proof(signer=other.device), outside.proof(challenge=challenge),
        {**outside.proof(), "X-OnlyGuarder-Signature": "A" * 86}, {**outside.proof(), "X-OnlyGuarder-Signature": "?"},
    ):
        assert outside.give_password(headers=headers).status_code == 401
    # Nothing of this counted as a wrong password
    assert query(app, "SELECT COUNT(*) FROM login_attempts") == [(0,)]


def test_a_challenge_ends(outside, monkeypatch):
    proof = outside.proof()
    real = time.monotonic
    monkeypatch.setattr(time, "monotonic", lambda: real() + remote.CHALLENGE_S + 1)
    assert outside.give_password(headers=proof).status_code == 401


def test_there_is_no_challenge_at_home(admin):
    assert admin.get("/remote/challenge").status_code == 404


def test_a_phone_works_only_with_its_own_account(app, admin, outside):
    admin.post("/me/check", json={"password": ADMIN, "code": new_code(app)})
    viewer = {"username": "viewer", "password": VIEWER, "is_admin": False}
    assert admin.post("/admin/users", json=viewer).status_code == 200
    replies = [outside.give_password(*login) for login in (("viewer", VIEWER), ("viewer", "wrong"), ("nobody", "wrong"))]
    assert {reply.status_code for reply in replies} == {403} and len({reply.text for reply in replies}) == 1


def test_the_code_is_asked_for_outside_too_and_the_admins_hear_of_it(app, outside, clock):
    reply = outside.log_in()
    assert reply.json()["can_change"] is True
    assert notifications(app)[-1][0] == "Login from outside" and notifications(app)[-1][2] == 0
    assert "admin" in notifications(app)[-1][1] and "Test phone" in notifications(app)[-1][1]
    count = len(notifications(app))
    # Then only the password for 30 days, also with a new line, and without an alert
    outside.client.post("/logout")
    outside.reconnect()
    assert outside.give_password().json()["ok"] is True
    assert len(notifications(app)) == count
    clock(main.CODE_REMEMBERED_S + 1)
    assert outside.give_password().json()["code_required"] is True


def test_a_phone_that_is_remembered_at_home_still_needs_the_code_outside(app, admin, outside):
    # The app would never send it, but somebody who copied the mark could
    outside.client.cookies.set(main.TRUSTED_COOKIE, admin.cookies[main.TRUSTED_COOKIE])
    assert outside.give_password().json()["code_required"] is True
    outside.client.cookies.clear()
    outside.log_in()
    at_home = TestClient(app, base_url="http://192.168.1.50:8000")
    at_home.cookies.set(main.TRUSTED_COOKIE, outside.client.cookies[main.TRUSTED_COOKIE])
    assert at_home.post("/login", json={"username": "admin", "password": ADMIN}).json()["code_required"] is True


def test_the_two_steps_of_a_login_come_the_same_way(app, admin, introducer, outside):
    other = Outside(app, admin, introducer, name="Other phone")
    at_home = TestClient(app, base_url="http://192.168.1.50:8000")
    token = at_home.post("/login", json={"username": "admin", "password": ADMIN}).json()["login_token"]
    assert outside.client.post("/login/code", json={"login_token": token, "code": new_code(app)}).status_code == 410
    token = outside.give_password().json()["login_token"]
    for client in (at_home, other.client):
        assert client.post("/login/code", json={"login_token": token, "code": new_code(app)}).status_code == 410
    assert outside.client.post("/login/code", json={"login_token": token, "code": new_code(app)}).status_code == 200


def test_a_login_works_only_where_it_was_made(app, admin, introducer, outside):
    other = Outside(app, admin, introducer, name="Other phone")
    outside.log_in()
    token = outside.client.cookies[main.SESSION_COOKIE]
    at_home = TestClient(app, base_url="http://192.168.1.50:8000", cookies={main.SESSION_COOKIE: token})
    assert outside.client.get("/layout").status_code == 200 and admin.get("/layout").status_code == 200
    assert at_home.get("/layout").status_code == 401
    other.client.cookies.set(main.SESSION_COOKIE, token)
    assert other.client.get("/layout").status_code == 401
    outside.client.cookies.clear()
    outside.client.cookies.set(main.SESSION_COOKIE, admin.cookies[main.SESSION_COOKIE])
    assert outside.client.get("/layout").status_code == 401


def test_a_login_from_outside_ends_like_one_at_home(outside, clock):
    outside.log_in()
    clock(main.SESSION_TTL_S - 60)
    assert outside.client.post("/session/extend").status_code == 200
    clock(3600)
    assert outside.client.get("/layout").status_code == 200
    clock(main.SESSION_TTL_S)
    assert outside.client.get("/layout").status_code == 401


# What needs more than a login


def test_silencing_the_alerts_needs_a_new_check(app, admin, outside, clock):
    outside.log_in()
    clock(main.RECENT_CHECK_S + 1)
    assert outside.client.put("/admin/alerts-mode", json={"mode": "home"}).status_code == 428
    assert outside.client.put("/admin/alerts-mode", json={"mode": "away"}).status_code == 200
    assert outside.client.post("/me/check", json={"password": ADMIN, "code": new_code(app)}).status_code == 200
    assert outside.client.put("/admin/alerts-mode", json={"mode": "home"}).status_code == 200
    # At home nothing changes
    assert admin.put("/admin/alerts-mode", json={"mode": "home"}).status_code == 200


def test_footage_can_be_protected_but_not_released(admin, outside):
    outside.log_in()
    times = {"from": 1000, "to": 2000}
    path = "/admin/guards/guard-1/protect"
    assert outside.client.put(path, json={**times, "protected": True}).status_code == 200
    assert outside.client.put(path, json={**times, "protected": False}).status_code == 403
    assert admin.put(path, json={**times, "protected": False}).status_code == 200


def test_a_lost_phone_can_be_removed_from_another_one(app, admin, introducer, outside, clock):
    lost = Outside(app, admin, introducer, name="Lost phone")
    for phone in (lost, outside):
        phone.log_in()
    clock(main.RECENT_CHECK_S + 1)
    path = f"/me/paired-devices/{lost.row}"
    assert outside.client.delete(path).status_code == 428
    outside.client.post("/me/check", json={"password": ADMIN, "code": new_code(app)})
    assert outside.client.delete(path).status_code == 200
    assert lost.client.get("/layout").status_code == 401 and outside.client.get("/layout").status_code == 200
    # Neither its login nor its mark is left, and a proof does not help
    assert query(app, "SELECT paired_device_id FROM sessions WHERE channel = 'remote'") == [(outside.row,)]
    assert len(query(app, "SELECT 1 FROM trusted_devices WHERE token_hash LIKE 'remote:%'")) == 1
    assert lost.give_password().status_code == 401


# The request through the introducer


def ask(app, introducer, phone, signer=None, name="connect", **changes):
    body = json.dumps({"time": int(time.time() * 1000), "offer": "v=0", **changes})
    signature = keys.short_signature((signer or phone.device).private_key, remote.signed_text(name, phone.known.device_id, body))
    introducer.take()
    data = {"name": "connect", "body": body, "signature": pairing.to_text(signature)}
    introducer.says(type="from_device", id=phone.known.device_id, data=json.dumps(data))
    answers = [message for message in introducer.take() if message["type"] == "to_device"]
    if not answers:
        return None
    answer = json.loads(answers[0]["data"])
    with closing(sqlite3.connect(app.state.database)) as db:
        key = keys.public_key_text(keys.server_key(db))
    pairing.check_signature(key, answer["signature"], remote.signed_text("connected", phone.known.device_id, answer["body"]))
    return json.loads(answer["body"])


def is_on(app, on=True):
    # Without the thread, which needs the sockets of Linux
    query(app, "INSERT INTO settings (key, value) VALUES ('remote_access', '1')" if on else "DELETE FROM settings WHERE key = 'remote_access'")


def test_a_phone_hears_why_it_cannot_connect(app, introducer, outside):
    assert ask(app, introducer, outside)["refused"] == "off"
    is_on(app)
    assert ask(app, introducer, outside)["refused"] == "not ready"
    query(app, "UPDATE paired_devices SET kind = 'computer'")
    assert ask(app, introducer, outside)["refused"] == "account"
    query(app, "UPDATE paired_devices SET kind = 'phone'")
    query(app, "UPDATE users SET totp_confirmed_at = NULL")
    assert ask(app, introducer, outside)["refused"] == "account"


def test_a_repeated_or_changed_request_is_refused(app, admin, introducer, outside):
    is_on(app)
    other = Outside(app, admin, introducer, name="Other phone")
    now = int(time.time() * 1000)
    assert ask(app, introducer, outside, time=now) == {"to": now, "refused": "not ready"}
    again = ask(app, introducer, outside, time=now)
    assert again["refused"] == "time" and abs(again["now"] - now) < 60_000
    for wrong in (now - remote.TIME_WINDOW_MS - 1000, now + remote.TIME_WINDOW_MS + 60_000):
        assert ask(app, introducer, outside, time=wrong)["refused"] == "time"
    # The clock of the other phone and its requests are its own
    assert ask(app, introducer, other, time=now)["refused"] == "not ready"
    # No answer at all for what the phone has not signed
    assert ask(app, introducer, outside, signer=other.device) is None
    assert ask(app, introducer, outside, name="ask") is None
    # Each is newer than the one before, also when two of them are made in the same millisecond
    for later, changes in enumerate(({"time": "now"}, {"time": True}, {"offer": None}, {"offer": ""}, {"offer": "x" * 8001})):
        assert ask(app, introducer, outside, **{"time": int(time.time() * 1000) + 5000 + later, **changes}) is None


@pytest.mark.parametrize("data", [
    None, 5, "", "[]", "[" * 5000, '{"name":"connect"}', '{"name":"connect","body":"{}","signature":"?"}',
    '{"name":"connect","body":[],"signature":{}}',
])
def test_nonsense_changes_nothing(app, introducer, outside, data):
    introducer.take()
    introducer.says(type="from_device", id=outside.known.device_id, data=data)
    introducer.says(type="from_device", id=["x"], data=data)
    assert introducer.take() == []


def test_the_messages_of_alerts_still_arrive(app, introducer, outside):
    from app import alerts

    message = alerts.sign(outside.device.private_key, "ask", outside.known.device_id, {"time": 1, "alarm": True})
    introducer.take()
    introducer.says(type="from_device", id=outside.known.device_id, data=json.dumps({"name": "ask", **message}))
    assert any(json.loads(sent["data"])["name"] == "info" for sent in introducer.take() if sent["type"] == "to_device")


# The switch


def switch(app, client, on, **changes):
    return client.put("/admin/remote", json={"is_on": on, "password": ADMIN, "code": new_code(app), **changes})


@pytest.fixture
def no_thread(app, monkeypatch):
    """The entrance needs the sockets of Linux. test_line.py tries the real one."""
    monkeypatch.setattr(app.state.remote_access, "begin", lambda: None)


def test_the_switch_is_off_until_an_admin_turns_it_on(app, admin, no_thread):
    assert admin.get("/admin/remote").json() == {"is_on": False, "state": "off", "devices": []}
    assert switch(app, admin, True).json()["is_on"] is True
    assert switch(app, admin, True).json()["is_on"] is True
    assert switch(app, admin, False).json()["is_on"] is False
    told = [row for row in notifications(app) if row[0].startswith("Video from outside")]
    assert [(title, muted) for title, _, muted in told] == [("Video from outside on", 0), ("Video from outside off", 0)]
    assert all("Done by admin." in message for _, message, _ in told)


def test_the_switch_always_asks_for_the_password_and_a_code(app, admin, no_thread):
    # Although the login is new
    assert admin.put("/admin/remote", json={"is_on": True}).status_code == 422
    assert switch(app, admin, True, password="wrong").status_code == 403
    assert switch(app, admin, True, code="").status_code == 403
    assert switch(app, admin, True, code="000000").status_code == 403
    assert admin.get("/admin/remote").json()["is_on"] is False and notifications(app) == []


def test_the_switch_works_only_at_home(app, admin, no_thread):
    away = TestClient(app, base_url="http://192.168.1.50:8000", client=("100.100.1.2", 5000), cookies=admin.cookies)
    assert switch(app, away, True).status_code == 409
    is_on(app)
    assert switch(app, away, False).status_code == 409


def test_viewers_do_not_see_the_switch(app, admin, no_thread):
    admin.post("/admin/users", json={"username": "viewer", "password": VIEWER, "is_admin": False})
    viewer = TestClient(app, base_url="http://192.168.1.50:8000", client=("192.168.1.20", 5000))
    viewer.post("/login", json={"username": "viewer", "password": VIEWER})
    assert viewer.get("/admin/remote").status_code == 403 and switch(app, viewer, True).status_code == 403


def test_turning_it_off_ends_the_logins(app, outside, admin, no_thread):
    is_on(app)
    outside.log_in()
    assert switch(app, admin, False).status_code == 200
    assert outside.client.get("/layout").status_code == 401 and admin.get("/layout").status_code == 200


@pytest.mark.parametrize("state, seen", [(None, "loading"), ("loading", "loading"), ("failed", "failed"), ("ready", "off")])
def test_it_cannot_be_turned_on_before_everything_is_there(tmp_path, monkeypatch, state, seen):
    app = create_app(data_dir=tmp_path / "data", admin_password=ADMIN)
    app.state.database = tmp_path / "data" / "onlyguarder.sqlite3"
    admin = log_in_with_code(app, app.state.database, "admin", ADMIN)
    monkeypatch.setattr(app.state.remote_access, "begin", lambda: None)
    assert admin.get("/admin/remote").json()["state"] == "not installed"
    assert switch(app, admin, True).status_code == 409
    # What line-service.sh and line/prepare.sh leave
    (tmp_path / "data-line").mkdir()
    (tmp_path / "unit").touch()
    monkeypatch.setattr(main, "LINE_UNIT_FILE", tmp_path / "unit")
    monkeypatch.setattr(main, "LINE_PACKAGES_STATUS", tmp_path / "status.json")
    if state:
        (tmp_path / "status.json").write_text(json.dumps({"state": state}))
    assert admin.get("/admin/remote").json()["state"] == seen
    assert switch(app, admin, True).status_code == (200 if seen == "off" else 409)


def test_the_admins_hear_once_that_the_service_is_away(app):
    access = app.state.remote_access
    for _ in range(3):
        access.report_failure()
    assert [title for title, *_ in notifications(app)] == ["Video from outside"]
    access.forget_failure()
    access.report_failure()
    assert len(notifications(app)) == 2


def test_the_registration_and_the_server_agree():
    script = (Path(__file__).resolve().parents[1] / "line-service.sh").read_text(encoding="utf-8")
    loader = (Path(__file__).resolve().parents[1] / "line" / "prepare.sh").read_text(encoding="utf-8")
    assert f"NAME={main.LINE_UNIT.removesuffix('.service')}\n" in script
    assert "NOPASSWD: /usr/bin/systemctl start --no-block $NAME.service" in script
    assert 'MEETING_DIR="${DATA_DIR%/}-line"' in script
    assert main.LINE_PACKAGES_STATUS.parent.name == "line-packages"
    assert 'PACKAGES="$INSTALL_DIR/line-packages"' in script and 'PACKAGES="$INSTALL_DIR/line-packages"' in loader
    first = (Path(__file__).resolve().parents[1] / "introducer-service.sh").read_text(encoding="utf-8")
    # The updater of older versions starts only this script
    assert first.index("line-service.sh") < first.index("mktemp")
