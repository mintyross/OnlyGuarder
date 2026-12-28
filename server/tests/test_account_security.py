"""The 24-hour limit, the recent check, the password change and the list of trusted devices."""
import sqlite3
import time
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app import main
from app.main import create_app, describe_browser, totp_code

ADMIN = "correct-horse-battery"
VIEWER = "viewer-password-1"
NEW = "another-password-1"
HOUR_S = 3600
ANDROID = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Mobile Safari/537.36"


@pytest.fixture
def app(tmp_path):
    return create_app(
        data_dir=tmp_path, guard_tokens={"guard-1": "token-1"}, admin_password=ADMIN, admins_need_second_factor=False
    )


@pytest.fixture
def clock(monkeypatch):
    """Moves the server's time forward or back."""
    real = time.time
    moved = {"by": 0.0}
    monkeypatch.setattr(main.time, "time", lambda: real() + moved["by"])

    def move(seconds):
        moved["by"] += seconds

    return move


def query(tmp_path, sql, params=()):
    with closing(sqlite3.connect(tmp_path / "onlyguarder.sqlite3")) as db, db:
        return db.execute(sql, params).fetchall()


def log_in(app, password=ADMIN, username="admin", agent=None):
    client = TestClient(app, headers={"User-Agent": agent} if agent else None)
    reply = client.post("/login", json={"username": username, "password": password})
    assert reply.status_code == 200, reply.text
    return client


def add_viewer(client, username="viewer"):
    reply = client.post("/admin/users", json={"username": username, "password": VIEWER, "is_admin": False})
    assert reply.status_code == 200, reply.text
    return reply.json()["id"]


def code_now(secret, steps=0):
    return totp_code(secret, int(main.time.time() // 30) + steps)


def set_up_second_factor(client, tmp_path, password=ADMIN):
    secret = client.post("/me/second-factor/setup", json={"password": password}).json()["secret"]
    assert client.post("/me/second-factor/confirm", json={"code": code_now(secret)}).status_code == 200
    # The same code can be used again, instead of waiting for the next one
    query(tmp_path, "UPDATE users SET totp_last_step = NULL")
    return secret


def devices(client):
    return client.get("/me/devices").json()


def device_id(client):
    return next(device["id"] for device in devices(client) if device["current"])


# The 24-hour limit

def test_extending_stops_24_hours_after_the_login(app, clock):
    client = log_in(app)
    status = client.get("/admin/status").json()
    limit = status["extend_limit"]
    assert limit - status["expires_at"] == pytest.approx(20 * HOUR_S, abs=1)
    for _ in range(6):
        clock(3.5 * HOUR_S)
        reply = client.post("/session/extend")
        assert reply.status_code == 200
        assert reply.json()["expires_at"] <= limit
    # 21 hours have passed, so the last one gave only the 3 hours that were left
    assert reply.json()["expires_at"] == pytest.approx(limit, abs=1)
    refused = client.post("/session/extend")
    assert refused.status_code == 409 and "Log in again" in refused.json()["detail"]
    assert client.get("/layout").status_code == 200
    clock(3 * HOUR_S + 1)
    assert client.get("/layout").status_code == 401


def test_cookie_ends_with_the_session(app, clock):
    client = log_in(app)
    def cookie_age(reply):
        return int(reply.headers["set-cookie"].lower().split("max-age=")[1].split(";")[0])

    assert cookie_age(client.post("/session/extend")) == pytest.approx(4 * HOUR_S, abs=2)
    for _ in range(6):
        clock(3.5 * HOUR_S)
        reply = client.post("/session/extend")
    assert cookie_age(reply) == pytest.approx(3 * HOUR_S, abs=2)
    assert "Secure" not in reply.headers["set-cookie"]


def test_login_reply_and_status_name_the_same_limit(app):
    client = TestClient(app)
    reply = client.post("/login", json={"username": "admin", "password": ADMIN}).json()
    assert reply["extend_limit"] == pytest.approx(client.get("/admin/status").json()["extend_limit"], abs=1)


# The recent check

def sensitive_requests(user_id, other_device):
    return [
        # A new password removes the other devices, so the device goes first
        ("DELETE", f"/me/devices/{other_device}", None),
        ("PUT", "/me/password", {"password": NEW}),
        ("POST", "/me/second-factor/recovery-codes", None),
        ("POST", "/admin/users", {"username": "third", "password": VIEWER}),
        ("PUT", f"/admin/users/{user_id}", {"password": NEW}),
        ("PUT", f"/admin/users/{user_id}", {"is_admin": True}),
        ("DELETE", f"/admin/users/{user_id}/second-factor", None),
        ("DELETE", f"/admin/users/{user_id}", None),
    ]


def test_sensitive_changes_ask_again_after_ten_minutes(app, tmp_path, clock):
    admin = log_in(app)
    secret = set_up_second_factor(admin, tmp_path)
    user_id = add_viewer(admin)
    other = TestClient(app)
    token = other.post("/login", json={"username": "admin", "password": ADMIN}).json()["login_token"]
    assert other.post("/login/code", json={"login_token": token, "code": code_now(secret)}).status_code == 200
    query(tmp_path, "UPDATE users SET totp_last_step = NULL")
    requests = sensitive_requests(user_id, device_id(other))

    clock(10 * 60 + 1)
    before = query(tmp_path, "SELECT * FROM users") + query(tmp_path, "SELECT id FROM trusted_devices")
    for method, path, body in requests:
        assert admin.request(method, path, json=body).status_code == 428, path
    assert before == query(tmp_path, "SELECT * FROM users") + query(tmp_path, "SELECT id FROM trusted_devices")
    # Watching and other settings do not need it
    assert admin.get("/admin/users").status_code == 200
    assert admin.post("/admin/rooms", json={"name": "Hall"}).status_code == 200

    assert admin.post("/me/check", json={"password": ADMIN, "code": code_now(secret)}).status_code == 200
    clock(9 * 60)
    for method, path, body in requests:
        assert admin.request(method, path, json=body).status_code == 200, path


def test_check_needs_the_password_and_the_code(app, tmp_path, clock):
    admin = log_in(app)
    secret = set_up_second_factor(admin, tmp_path)
    clock(11 * 60)
    code = code_now(secret)
    wrong = "000000" if code != "000000" else "111111"
    for proof in ({"password": "nope", "code": code}, {"password": ADMIN}, {"password": ADMIN, "code": wrong}):
        assert admin.post("/me/check", json=proof).status_code == 403
        assert admin.post("/me/second-factor/recovery-codes").status_code == 428
    assert admin.post("/me/check", json={"password": ADMIN, "code": code}).status_code == 200
    assert admin.post("/me/second-factor/recovery-codes").status_code == 200


def test_check_needs_only_the_password_without_a_second_factor(app, clock):
    add_viewer(log_in(app))
    viewer = log_in(app, VIEWER, "viewer")
    clock(11 * 60)
    assert viewer.put("/me/password", json={"password": NEW}).status_code == 428
    assert viewer.post("/me/check", json={"password": VIEWER}).status_code == 200
    assert viewer.put("/me/password", json={"password": NEW}).status_code == 200


def test_wrong_checks_count_like_wrong_logins(app):
    client = log_in(app)
    for _ in range(6):
        assert client.post("/me/check", json={"password": "nope"}).status_code == 403
    assert client.post("/me/check", json={"password": ADMIN}).status_code == 429


def test_login_without_a_code_is_no_recent_check(app, tmp_path):
    """Otherwise a stolen password would be enough on a remembered device to make new recovery codes."""
    admin = log_in(app)
    secret = set_up_second_factor(admin, tmp_path)
    admin.post("/logout")
    reply = admin.post("/login", json={"username": "admin", "password": ADMIN})
    assert "code_required" not in reply.json() and reply.json()["can_change"] is True
    assert admin.get("/admin/users").status_code == 200
    assert admin.post("/me/second-factor/recovery-codes").status_code == 428
    assert admin.put("/me/password", json={"password": NEW}).status_code == 428
    assert admin.post("/me/check", json={"password": ADMIN, "code": code_now(secret)}).status_code == 200
    assert admin.post("/me/second-factor/recovery-codes").status_code == 200


def test_clock_that_was_set_back_does_not_keep_a_check_valid(app, clock):
    client = log_in(app)
    clock(-HOUR_S)
    assert client.put("/me/password", json={"password": NEW}).status_code == 428


def test_check_does_not_give_a_viewer_admin_rights(app):
    admin = log_in(app)
    user_id = add_viewer(admin)
    viewer = log_in(app, VIEWER, "viewer")
    assert viewer.post("/me/check", json={"password": VIEWER}).status_code == 200
    assert viewer.put(f"/admin/users/{user_id}", json={"is_admin": True}).status_code == 403
    assert TestClient(app).post("/me/check", json={"password": VIEWER}).status_code == 401


# A new password

def test_own_password_change_ends_the_other_sessions_and_trust(app, tmp_path):
    here, other = log_in(app), log_in(app)
    add_viewer(here)
    viewer = log_in(app, VIEWER, "viewer")
    assert here.put("/me/password", json={"password": "short"}).status_code == 422
    assert here.put("/me/password", json={"password": NEW}).status_code == 200
    assert here.get("/layout").status_code == 200
    assert other.get("/layout").status_code == 401
    assert viewer.get("/layout").status_code == 200
    assert [device["current"] for device in devices(here)] == [True]
    assert TestClient(app).post("/login", json={"username": "admin", "password": ADMIN}).status_code == 401
    log_in(app, NEW)


def test_admin_keeps_the_session_when_setting_the_own_password_in_accounts(app):
    here, other = log_in(app), log_in(app)
    assert here.put("/admin/users/1", json={"password": NEW}).status_code == 200
    assert here.get("/layout").status_code == 200
    assert other.get("/layout").status_code == 401


def test_admin_without_a_second_factor_can_change_the_own_password(tmp_path):
    app = create_app(data_dir=tmp_path, admin_password=ADMIN)
    admin = log_in(app)
    assert admin.get("/admin/users").status_code == 403
    assert admin.put("/me/password", json={"password": NEW}).status_code == 200


# The device list

def test_list_shows_the_own_devices_only(app, tmp_path):
    admin = log_in(app)
    add_viewer(admin)
    log_in(app, VIEWER, "viewer")
    phone = log_in(app, agent=ANDROID)
    listed = devices(phone)
    assert [(device["name"], device["current"], device["logged_in"]) for device in listed] == [
        ("Chrome on Android", True, True), (None, False, True),
    ]
    admin.post("/logout")
    assert devices(phone)[1]["logged_in"] is False
    assert TestClient(app).get("/me/devices").status_code == 401
    assert "token_hash" not in listed[0]


def test_last_use_follows_the_activity(app, clock):
    client = log_in(app)
    first = devices(client)[0]["last_used_at"]
    clock(60)
    client.get("/layout")
    assert devices(client)[0]["last_used_at"] == first
    clock(HOUR_S)
    client.get("/layout")
    assert devices(client)[0]["last_used_at"] == pytest.approx(first + HOUR_S + 60, abs=5)


def test_removing_a_device_ends_its_sessions_and_its_trust(app, tmp_path):
    here = log_in(app)
    secret = set_up_second_factor(here, tmp_path)
    clients = [TestClient(app), TestClient(app)]
    for client in clients:
        token = client.post("/login", json={"username": "admin", "password": ADMIN}).json()["login_token"]
        assert client.post("/login/code", json={"login_token": token, "code": code_now(secret)}).status_code == 200
        query(tmp_path, "UPDATE users SET totp_last_step = NULL")
    lost, tablet = clients
    reply = here.delete(f"/me/devices/{device_id(lost)}")
    assert reply.status_code == 200 and reply.json()["logged_out"] is False
    assert lost.get("/layout").status_code == 401
    assert here.get("/layout").status_code == tablet.get("/layout").status_code == 200
    # The code is asked for again on the removed device, and not on the other one
    login = {"username": "admin", "password": ADMIN}
    assert lost.post("/login", json=login).json()["code_required"] is True
    assert "code_required" not in tablet.post("/login", json=login).json()


def test_removing_this_device_logs_out_here(app):
    here, other = log_in(app), log_in(app)
    reply = here.delete(f"/me/devices/{device_id(here)}")
    assert reply.json()["logged_out"] is True
    assert here.get("/layout").status_code == 401
    assert other.get("/layout").status_code == 200


def test_devices_of_others_cannot_be_removed(app):
    admin = log_in(app)
    add_viewer(admin)
    viewer = log_in(app, VIEWER, "viewer")
    assert viewer.delete(f"/me/devices/{device_id(admin)}").status_code == 404
    assert admin.delete(f"/me/devices/{device_id(viewer)}").status_code == 404
    assert admin.get("/layout").status_code == viewer.get("/layout").status_code == 200


def test_shared_browser_keeps_the_trust_of_the_other_account(app):
    client = log_in(app)
    add_viewer(client)
    assert client.post("/login", json={"username": "viewer", "password": VIEWER}).status_code == 200
    client.delete(f"/me/devices/{device_id(client)}")
    client.post("/login", json={"username": "admin", "password": ADMIN})
    assert len(devices(client)) == 1


@pytest.mark.parametrize("agent, name", [
    (ANDROID, "Chrome on Android"),
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0 Safari/537.36 Edg/130.0", "Edge on Windows"),
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Version/18.0 Mobile/15E148 Safari/604.1", "Safari on iPhone"),
    ("Mozilla/5.0 (X11; Linux x86_64; rv:130.0) Gecko/20100101 Firefox/130.0", "Firefox on Linux"),
    ("<script>alert(1)</script>", None),
    ("", None),
])
def test_device_names(agent, name):
    assert describe_browser(agent) == name


# Moving over

def older_database(tmp_path):
    """Takes the new columns away again, as in a database of the version before."""
    for statement in (
        "ALTER TABLE sessions DROP COLUMN created_at",
        "ALTER TABLE sessions DROP COLUMN trusted_device_id",
        "ALTER TABLE trusted_devices DROP COLUMN name",
    ):
        query(tmp_path, statement)


def test_open_sessions_run_to_their_end_and_cannot_be_extended(app, tmp_path, clock):
    old = log_in(app)
    expires_at = old.get("/admin/status").json()["expires_at"]
    set_up_second_factor(old, tmp_path)
    older_database(tmp_path)

    updated = create_app(data_dir=tmp_path)
    client = TestClient(updated, cookies=dict(old.cookies))
    status = client.get("/admin/status").json()
    assert status["logged_in"] and status["second_factor"] and status["can_change"]
    assert status["expires_at"] == status["extend_limit"] == expires_at
    assert client.post("/session/extend").status_code == 409
    assert [(device["name"], device["current"]) for device in devices(client)] == [(None, True)]
    # The device is still remembered, so the next login needs no code, and then it can be extended
    assert "code_required" not in client.post("/login", json={"username": "admin", "password": ADMIN}).json()
    clock(60)
    assert client.post("/session/extend").status_code == 200


def test_removing_a_device_also_ends_sessions_without_a_known_device(app, tmp_path):
    here, lost, unknown = log_in(app), log_in(app), log_in(app)
    lost_id = device_id(lost)
    query(tmp_path, "UPDATE sessions SET trusted_device_id = NULL")
    assert here.delete(f"/me/devices/{lost_id}").status_code == 200
    assert here.get("/layout").status_code == 200
    assert lost.get("/layout").status_code == unknown.get("/layout").status_code == 401
