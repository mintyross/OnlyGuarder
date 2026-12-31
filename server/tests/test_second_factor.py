import base64
import sqlite3
import time
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app import main, serve
from app.main import create_app, matching_totp_step, totp_code
from app.recover import create_code

ADMIN = "correct-horse-battery"
VIEWER = "viewer-password-1"
DAY_S = 24 * 3600


@pytest.fixture
def alerts():
    return []


@pytest.fixture
def app(tmp_path, alerts):
    return create_app(
        data_dir=tmp_path,
        guard_tokens={"guard-1": "token-1"},
        admin_password=ADMIN,
        notify=lambda title, message: alerts.append((title, message)),
    )


def query(tmp_path, sql, params=()):
    with closing(sqlite3.connect(tmp_path / "onlyguarder.sqlite3")) as db, db:
        return db.execute(sql, params).fetchall()


def first_step(client, password=ADMIN, username="admin"):
    return client.post("/login", json={"username": username, "password": password})


def second_step(client, login_token, code):
    return client.post("/login/code", json={"login_token": login_token, "code": code})


def set_up(client, password=ADMIN, code=None):
    """Switches the second factor on. Returns the key and the recovery codes."""
    started = client.post("/me/second-factor/setup", json={"password": password, "code": code})
    assert started.status_code == 200, started.text
    secret = started.json()["secret"]
    confirmed = client.post("/me/second-factor/confirm", json={"code": code_now(secret)})
    assert confirmed.status_code == 200, confirmed.text
    return secret, confirmed.json()["recovery_codes"]


def code_now(secret, steps=0):
    return totp_code(secret, int(time.time() // 30) + steps)


def wrong_code(secret):
    accepted = {code_now(secret, steps) for steps in range(-2, 4)}
    return next(code for code in ("000000", "111111", "222222", "333333", "444444", "555555", "666666") if code not in accepted)


def forget_used_code(tmp_path):
    """Lets a test use the current code again, instead of waiting 30 seconds for the next one."""
    query(tmp_path, "UPDATE users SET totp_last_step = NULL")


@pytest.fixture
def admin(app):
    client = TestClient(app)
    assert first_step(client).status_code == 200
    return client


@pytest.fixture
def secured(admin, tmp_path):
    """An admin with a second factor. The code of the setup can be used again."""
    admin.secret, admin.recovery_codes = set_up(admin)
    forget_used_code(tmp_path)
    return admin


def add_viewer(client, username="viewer", is_admin=False):
    response = client.post("/admin/users", json={"username": username, "password": VIEWER, "is_admin": is_admin})
    assert response.status_code == 200, response.text
    return response.json()["id"]


def viewer_client(app, username="viewer"):
    client = TestClient(app)
    assert first_step(client, VIEWER, username).status_code == 200
    return client


# The codes

@pytest.mark.parametrize("seconds, code", [
    (59, "287082"), (1111111109, "081804"), (1111111111, "050471"),
    (1234567890, "005924"), (2000000000, "279037"), (20000000000, "353130"),
])
def test_codes_match_the_examples_of_the_standard(seconds, code):
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert totp_code(secret, seconds // 30) == code


def test_neighbouring_codes_are_accepted_and_older_ones_are_not():
    secret = base64.b32encode(b"12345678901234567890").decode()
    now = 1234567890
    step = now // 30
    accepted = [matching_totp_step(secret, totp_code(secret, step + drift), now) for drift in (-2, -1, 0, 1, 2)]
    assert accepted == [None, step - 1, step, step + 1, None]
    assert matching_totp_step(secret, " 005 924 ", now) == step
    assert matching_totp_step(secret, "００５９２４", now) is None


# The rule for admins

ADMIN_CHANGES = [
    ("PUT", "/admin/alerts-mode", {"mode": "home"}),
    ("PUT", "/admin/guards/guard-1/control", {"recording": False}),
    ("PUT", "/admin/guards/guard-1/protect", {"from": 1, "to": 2, "protected": True}),
    ("DELETE", "/admin/guards/guard-1/segments/1", None),
    ("POST", "/admin/pairings", None),
    ("DELETE", "/admin/users/1/logins", None),
    ("GET", "/admin/settings", None),
    ("GET", "/admin/users", None),
    ("POST", "/admin/users", {"username": "x", "password": VIEWER}),
    ("PUT", "/admin/users/1", {"password": "another-password"}),
    ("POST", "/admin/update", None),
    ("PUT", "/admin/update/source", {"source": "main"}),
]


def test_admin_without_a_second_factor_can_watch_but_not_change(app, admin):
    for method, path, body in ADMIN_CHANGES:
        response = admin.request(method, path, json=body)
        assert response.status_code == 403, path
        assert "second factor" in response.json()["detail"]
    layout = admin.get("/layout").json()
    assert layout["user"] == {"username": "admin", "is_admin": True, "second_factor": False, "can_change": False}
    assert [camera["guard_id"] for camera in layout["cameras"]] == ["guard-1"]
    assert layout["alerts_mode"] == "away"
    for path in ("/incidents", "/stats?day_start=0", "/notifications", "/guards/guard-1/segments"):
        assert admin.get(path).status_code == 200, path


def test_every_admin_route_checks_the_rule(app, admin):
    """A new admin route without the check would show up here."""
    open_routes = {"/admin", "/admin/status", "/admin/setup", "/admin/login", "/admin/logout", "/admin/update", "/admin/guide"}
    checked = 0
    for path, methods in app.openapi()["paths"].items():
        for method in methods:
            if not path.startswith("/admin") or (path in open_routes and (method, path) != ("post", "/admin/update")):
                continue
            url = path.format(guard_id="guard-1", user_id=1, room_id=1, group_id=1, segment_id=1, device_id=1, pairing_id=1)
            # A wrong body is refused with 422 only after the check, because the check runs first
            assert admin.request(method.upper(), url).status_code in (403, 422), (method, path)
            source = [route for route in app.routes if getattr(route, "path", None) == path and method.upper() in route.methods]
            names = {dependency.call.__name__ for route in source for dependency in route.dependant.dependencies}
            assert "require_admin" in names, (method, path)
            checked += 1
    assert checked > 20


def test_rule_is_on_in_a_normal_start(tmp_path, monkeypatch):
    started = {}
    monkeypatch.setattr(serve.uvicorn, "run", lambda app, host, port, **options: started.update(app=app))
    serve.main(["--data-dir", str(tmp_path)])
    app = started["app"]
    client = TestClient(app)
    reply = client.post("/admin/setup", json={"setup_code": app.state.setup_code, "password": ADMIN}).json()
    assert reply["is_admin"] is True and reply["can_change"] is False
    assert client.get("/admin/settings").status_code == 403
    set_up(client)
    assert client.get("/admin/settings").status_code == 200


def test_end_of_an_update_can_be_read_without_a_second_factor(app, admin, tmp_path):
    assert admin.get("/admin/update").status_code == 200
    set_up(admin)
    add_viewer(admin)
    assert viewer_client(app).get("/admin/update").status_code == 403
    assert TestClient(app).get("/admin/update").status_code == 401


# Setup

def test_setup_unlocks_changes_at_once(admin):
    secret, codes = set_up(admin)
    assert admin.get("/admin/users").json()[0]["second_factor"] is True
    assert admin.get("/admin/status").json()["can_change"] is True
    assert len(set(codes)) == 10
    state = admin.get("/me/second-factor").json()
    assert state["enabled"] is True and state["recovery_codes_left"] == 10
    assert secret not in str(state)


def test_setup_needs_the_password(admin):
    assert admin.post("/me/second-factor/setup", json={"password": "nope"}).status_code == 403
    assert TestClient(admin.app).post("/me/second-factor/setup", json={"password": ADMIN}).status_code == 401


def test_wrong_passwords_in_setup_count_like_at_the_login(admin):
    for _ in range(6):
        assert admin.post("/me/second-factor/setup", json={"password": "nope"}).status_code == 403
    assert admin.post("/me/second-factor/setup", json={"password": ADMIN}).status_code == 429


def test_setup_is_off_until_a_right_code_arrives(app, admin):
    secret = admin.post("/me/second-factor/setup", json={"password": ADMIN}).json()["secret"]
    refused = admin.post("/me/second-factor/confirm", json={"code": wrong_code(secret)})
    assert refused.status_code == 403
    assert time.strftime("%Y-%m-%d") in refused.json()["detail"]
    assert admin.get("/me/second-factor").json()["enabled"] is False
    assert first_step(TestClient(app)).json().get("code_required") is None
    assert admin.post("/me/second-factor/confirm", json={"code": code_now(secret)}).status_code == 200


def test_setup_belongs_to_the_session_that_started_it(app, admin):
    other = TestClient(app)
    first_step(other)
    secret = admin.post("/me/second-factor/setup", json={"password": ADMIN}).json()["secret"]
    assert other.post("/me/second-factor/confirm", json={"code": code_now(secret)}).status_code == 410


def test_setup_link_names_the_account(admin):
    started = admin.post("/me/second-factor/setup", json={"password": ADMIN}).json()
    assert started["uri"] == f"otpauth://totp/OnlyGuarder:admin?secret={started['secret']}&issuer=OnlyGuarder"
    assert len(base64.b32decode(started["secret"])) == 20


def test_setup_ends_the_other_sessions_of_the_account(app, admin):
    other = TestClient(app)
    first_step(other)
    set_up(admin)
    assert other.get("/layout").status_code == 401
    assert admin.get("/layout").status_code == 200


def test_recovery_codes_are_stored_as_hashes(secured, tmp_path):
    stored = str(query(tmp_path, "SELECT * FROM recovery_codes"))
    assert len(query(tmp_path, "SELECT * FROM recovery_codes")) == 10
    for code in secured.recovery_codes:
        assert code not in stored and code.replace("-", "") not in stored


# Logging in

def test_password_alone_gives_no_access_on_a_new_device(app, secured):
    client = TestClient(app)
    reply = first_step(client)
    assert reply.status_code == 200
    assert set(reply.json()) == {"code_required", "login_token"}
    assert not client.cookies and "set-cookie" not in reply.headers
    for path in ("/layout", "/me/second-factor", "/admin/users", "/guards/guard-1/segments"):
        assert client.get(path).status_code == 401
    logged_in = second_step(client, reply.json()["login_token"], code_now(secured.secret))
    assert logged_in.status_code == 200
    assert logged_in.json()["can_change"] is True and logged_in.json()["used_recovery_code"] is False
    assert client.get("/admin/users").status_code == 200


def test_code_is_asked_again_after_thirty_days(app, secured, tmp_path):
    client = TestClient(app)
    second_step(client, first_step(client).json()["login_token"], code_now(secured.secret))
    forget_used_code(tmp_path)
    assert first_step(client).json()["can_change"] is True
    query(tmp_path, "UPDATE trusted_devices SET code_valid_until = code_valid_until - ?", (30 * DAY_S - 60,))
    assert "code_required" not in first_step(client).json()
    # A login with only the password does not start the thirty days again
    query(tmp_path, "UPDATE trusted_devices SET code_valid_until = code_valid_until - 61")
    asked = first_step(client).json()
    assert asked["code_required"] is True
    assert second_step(client, asked["login_token"], code_now(secured.secret)).status_code == 200
    assert "code_required" not in first_step(client).json()


def test_code_works_once(app, secured):
    code = code_now(secured.secret)
    first, second = TestClient(app), TestClient(app)
    assert second_step(first, first_step(first).json()["login_token"], code).status_code == 200
    login_token = first_step(second).json()["login_token"]
    assert second_step(second, login_token, code).status_code == 401
    assert second_step(second, login_token, code_now(secured.secret, 1)).status_code == 200


def test_code_of_the_setup_cannot_be_used_to_log_in(app, admin):
    secret = admin.post("/me/second-factor/setup", json={"password": ADMIN}).json()["secret"]
    code = code_now(secret)
    assert admin.post("/me/second-factor/confirm", json={"code": code}).status_code == 200
    client = TestClient(app)
    assert second_step(client, first_step(client).json()["login_token"], code).status_code == 401


def test_code_of_another_account_is_refused(app, secured):
    add_viewer(secured)
    viewer = viewer_client(app)
    viewer_secret, viewer_codes = set_up(viewer, VIEWER)
    client = TestClient(app)
    login_token = first_step(client).json()["login_token"]
    assert second_step(client, login_token, code_now(viewer_secret, 1)).status_code == 401
    assert second_step(client, login_token, viewer_codes[0]).status_code == 401


def test_clock_that_ran_ahead_does_not_block_new_codes(app, secured, tmp_path):
    query(tmp_path, "UPDATE users SET totp_last_step = ?", (int(time.time() // 30) + 100_000,))
    client = TestClient(app)
    code = code_now(secured.secret)
    assert second_step(client, first_step(client).json()["login_token"], code).status_code == 200
    other = TestClient(app)
    assert second_step(other, first_step(other).json()["login_token"], code).status_code == 401


def test_second_step_ends_after_five_minutes(app, secured, monkeypatch):
    client = TestClient(app)
    login_token = first_step(client).json()["login_token"]
    real = time.time
    monkeypatch.setattr(main.time, "time", lambda: real() + 5 * 60 + 1)
    assert second_step(client, login_token, code_now(secured.secret)).status_code == 410
    assert second_step(client, "made-up", "123456").status_code == 410


def test_login_token_works_for_one_login(app, secured):
    client = TestClient(app)
    login_token = first_step(client).json()["login_token"]
    assert second_step(client, login_token, code_now(secured.secret)).status_code == 200
    assert second_step(TestClient(app), login_token, secured.recovery_codes[0]).status_code == 410


def test_new_password_ends_a_login_that_waits_for_its_code(app, secured):
    client = TestClient(app)
    login_token = first_step(client).json()["login_token"]
    assert secured.put("/admin/users/1", json={"password": "another-password"}).status_code == 200
    assert second_step(client, login_token, code_now(secured.secret)).status_code == 410


# Wrong tries

def failures(tmp_path):
    return query(tmp_path, "SELECT failures FROM login_attempts WHERE device_id = 0")


def test_wrong_codes_count_like_wrong_passwords(app, secured, tmp_path):
    client = TestClient(app)
    for _ in range(3):
        assert first_step(client, "nope").status_code == 401
    # The right password neither clears the count nor adds to it
    login_token = first_step(client).json()["login_token"]
    assert failures(tmp_path) == [(3,)]
    for _ in range(3):
        assert second_step(client, login_token, wrong_code(secured.secret)).status_code == 401
    assert failures(tmp_path) == [(6,)]
    assert second_step(client, login_token, code_now(secured.secret)).status_code == 429
    assert first_step(client).status_code == 429


def test_complete_login_clears_the_count(app, secured, tmp_path):
    client = TestClient(app)
    login_token = first_step(client).json()["login_token"]
    second_step(client, login_token, wrong_code(secured.secret))
    assert second_step(client, login_token, code_now(secured.secret)).status_code == 200
    assert failures(tmp_path) == []


def test_right_password_after_a_wait_leaves_room_for_the_code(app, secured, tmp_path):
    client = TestClient(app)
    for _ in range(6):
        first_step(client, "nope")
    query(tmp_path, "UPDATE login_attempts SET last_failure_at = last_failure_at - 31")
    login_token = first_step(client).json()["login_token"]
    assert failures(tmp_path) == [(6,)]
    assert second_step(client, login_token, code_now(secured.secret)).status_code == 200


def test_repeating_the_right_password_does_not_shorten_a_wait(app, secured, tmp_path):
    client = TestClient(app)
    login_token = first_step(client).json()["login_token"]
    for _ in range(6):
        second_step(client, login_token, wrong_code(secured.secret))
    before = query(tmp_path, "SELECT failures, last_failure_at FROM login_attempts")
    for _ in range(3):
        assert first_step(client).status_code == 429
    assert query(tmp_path, "SELECT failures, last_failure_at FROM login_attempts") == before


def test_wrong_codes_do_not_block_a_trusted_device(app, secured):
    stranger = TestClient(app)
    login_token = first_step(stranger).json()["login_token"]
    for _ in range(6):
        second_step(stranger, login_token, wrong_code(secured.secret))
    assert first_step(secured).json()["can_change"] is True


def test_five_wrong_codes_warn_the_admins_even_in_home_mode(app, secured, alerts, tmp_path):
    secured.put("/admin/alerts-mode", json={"mode": "home"})
    add_viewer(secured)
    stranger = TestClient(app)
    login_token = first_step(stranger).json()["login_token"]
    for _ in range(4):
        second_step(stranger, login_token, wrong_code(secured.secret))
    assert alerts == []
    second_step(stranger, login_token, wrong_code(secured.secret))
    assert [title for title, _ in alerts] == ["Wrong login codes: admin"]
    # At most one warning an hour
    query(tmp_path, "DELETE FROM login_attempts")
    for _ in range(5):
        second_step(stranger, login_token, wrong_code(secured.secret))
    assert len(alerts) == 1
    seen = [(item["title"], item["muted"]) for item in secured.get("/notifications").json()["items"]]
    assert seen == [("Wrong login codes: admin", False), ("Alerts: Home", True)]
    assert viewer_client(app).get("/notifications").json() == {"items": [], "unread": 0}


def test_wrong_passwords_alone_send_no_warning(app, secured, alerts):
    stranger = TestClient(app)
    for _ in range(6):
        first_step(stranger, "nope")
    assert alerts == []


# Recovery codes

def test_recovery_code_works_once_and_not_without_the_password(app, secured):
    code = secured.recovery_codes[0]
    client = TestClient(app)
    assert first_step(client, code).status_code == 401
    typed = code.replace("-", " ").lower()
    reply = second_step(client, first_step(client).json()["login_token"], typed)
    assert reply.status_code == 200
    assert reply.json()["used_recovery_code"] is True and reply.json()["recovery_codes_left"] == 9
    other = TestClient(app)
    assert second_step(other, first_step(other).json()["login_token"], code).status_code == 401


def test_last_recovery_code_is_enough_for_a_new_authenticator(app, secured, tmp_path):
    query(tmp_path, "DELETE FROM recovery_codes WHERE code_hash != ?", (main.hash_recovery_code(secured.recovery_codes[0]),))
    client = TestClient(app)
    second_step(client, first_step(client).json()["login_token"], secured.recovery_codes[0])
    assert client.get("/me/second-factor").json()["setup_needs_code"] is False
    new_secret, codes = set_up(client)
    assert client.get("/me/second-factor").json()["setup_needs_code"] is True
    # The lost phone stops working: its session, its remembered code and its authenticator
    assert secured.get("/layout").status_code == 401
    login_token = first_step(secured).json()["login_token"]
    assert second_step(secured, login_token, code_now(secured.secret)).status_code == 401
    assert second_step(secured, login_token, code_now(new_secret, 1)).status_code == 200


def test_time_for_a_new_authenticator_without_a_code_is_short(app, secured, monkeypatch):
    client = TestClient(app)
    second_step(client, first_step(client).json()["login_token"], secured.recovery_codes[0])
    real = time.time
    monkeypatch.setattr(main.time, "time", lambda: real() + 15 * 60 + 1)
    assert client.post("/me/second-factor/setup", json={"password": ADMIN}).status_code == 403


def test_new_recovery_codes_replace_the_old_ones(app, secured):
    codes = secured.post("/me/second-factor/recovery-codes").json()["recovery_codes"]
    assert len(codes) == 10 and not set(codes) & set(secured.recovery_codes)
    client = TestClient(app)
    login_token = first_step(client).json()["login_token"]
    assert second_step(client, login_token, secured.recovery_codes[0]).status_code == 401
    assert second_step(client, login_token, codes[0]).status_code == 200


# Replacing, switching off and resetting

def test_replacing_needs_a_code_and_keeps_the_old_one_until_the_end(app, secured, tmp_path):
    path = "/me/second-factor/setup"
    assert secured.post(path, json={"password": ADMIN}).status_code == 403
    started = secured.post(path, json={"password": ADMIN, "code": code_now(secured.secret)})
    assert started.status_code == 200
    forget_used_code(tmp_path)
    client = TestClient(app)
    login = second_step(client, first_step(client).json()["login_token"], code_now(secured.secret))
    assert login.status_code == 200


def test_admin_cannot_switch_it_off(secured):
    proof = {"password": ADMIN, "code": code_now(secured.secret)}
    assert secured.post("/me/second-factor/off", json=proof).status_code == 409
    assert secured.get("/admin/users").status_code == 200


def test_viewer_may_choose(app, secured):
    add_viewer(secured)
    viewer = viewer_client(app)
    assert viewer.get("/admin/status").json()["second_factor"] is False
    secret, _ = set_up(viewer, VIEWER)
    assert first_step(TestClient(app), VIEWER, "viewer").json()["code_required"] is True
    assert viewer.get("/admin/users").status_code == 403
    assert viewer.post("/me/second-factor/off", json={"password": VIEWER}).status_code == 403
    proof = {"password": VIEWER, "code": code_now(secret, 1)}
    assert viewer.post("/me/second-factor/off", json=proof).status_code == 200
    assert "code_required" not in first_step(TestClient(app), VIEWER, "viewer").json()


def test_admin_resets_the_second_factor_of_others_only(app, secured):
    user_id = add_viewer(secured)
    set_up(viewer_client(app), VIEWER)
    reset = secured.delete(f"/admin/users/{user_id}/second-factor")
    assert reset.status_code == 200 and reset.json()["second_factor"] is False
    assert "code_required" not in first_step(TestClient(app), VIEWER, "viewer").json()
    assert secured.delete("/admin/users/1/second-factor").status_code == 409
    assert secured.delete("/admin/users/99/second-factor").status_code == 404
    assert viewer_client(app).delete("/admin/users/1/second-factor").status_code == 403


def test_reset_admin_can_only_watch_until_the_next_setup(app, secured):
    user_id = add_viewer(secured, "second", is_admin=True)
    second = viewer_client(app, "second")
    assert second.get("/admin/users").status_code == 403
    set_up(second, VIEWER)
    assert second.get("/admin/users").status_code == 200
    secured.delete(f"/admin/users/{user_id}/second-factor")
    assert second.get("/admin/users").status_code == 403
    assert second.get("/layout").status_code == 200


# The recovery command

def test_recovery_removes_the_second_factor(app, secured, tmp_path):
    with closing(sqlite3.connect(tmp_path / "onlyguarder.sqlite3")) as db:
        code = create_code(db, 1)
    client = TestClient(app)
    waiting = first_step(TestClient(app)).json()["login_token"]
    reply = client.post("/login/recover", json={"username": "admin", "code": code, "password": "brand-new-password"})
    assert reply.status_code == 200
    assert reply.json()["second_factor"] is False and reply.json()["can_change"] is False
    assert query(tmp_path, "SELECT totp_secret, totp_confirmed_at, totp_last_step FROM users") == [(None, None, None)]
    assert query(tmp_path, "SELECT * FROM recovery_codes") == []
    assert second_step(TestClient(app), waiting, code_now(secured.secret)).status_code == 410
    assert secured.get("/layout").status_code == 401
    set_up(client, "brand-new-password")
    assert client.get("/admin/users").status_code == 200


# Sessions from elsewhere

def test_home_address_refuses_a_session_from_another_channel(secured, tmp_path):
    assert secured.get("/admin/users").status_code == 200
    query(tmp_path, "UPDATE sessions SET channel = 'remote'")
    assert secured.get("/layout").status_code == 401
    assert secured.get("/admin/users").status_code == 401
    assert secured.post("/session/extend").status_code == 401
    assert secured.post("/me/check", json={"password": ADMIN, "code": code_now(secured.secret)}).status_code == 401
    assert secured.get("/admin/status").json()["logged_in"] is False
    # The refusal does not end the session, and the same session works again once it is a home session
    query(tmp_path, "UPDATE sessions SET channel = 'home'")
    assert secured.get("/admin/users").status_code == 200


# Moving over

def older_database(tmp_path):
    """Takes the new columns and tables away again, as in a database of the version before."""
    for statement in (
        "DROP TABLE recovery_codes",
        "ALTER TABLE users DROP COLUMN totp_secret",
        "ALTER TABLE users DROP COLUMN totp_confirmed_at",
        "ALTER TABLE users DROP COLUMN totp_last_step",
        "ALTER TABLE sessions DROP COLUMN verified_at",
        "ALTER TABLE sessions DROP COLUMN channel",
        "ALTER TABLE trusted_devices DROP COLUMN code_valid_until",
    ):
        query(tmp_path, statement)


def test_users_passwords_and_open_sessions_survive_the_update(tmp_path):
    old = create_app(data_dir=tmp_path, admin_password=ADMIN, admins_need_second_factor=False)
    admin = TestClient(old)
    first_step(admin)
    add_viewer(admin)
    viewer = viewer_client(old)
    older_database(tmp_path)

    updated = create_app(data_dir=tmp_path)
    admin_now = TestClient(updated, cookies=dict(admin.cookies))
    viewer_now = TestClient(updated, cookies=dict(viewer.cookies))
    assert admin_now.get("/layout").json()["user"]["can_change"] is False
    assert viewer_now.get("/layout").status_code == 200
    assert first_step(TestClient(updated)).status_code == 200
    viewer_client(updated)
    # The open session can do the setup, and may change things afterwards
    set_up(admin_now)
    assert admin_now.get("/admin/users").status_code == 200
    assert viewer_now.get("/layout").status_code == 200


def test_session_that_never_asked_for_the_code_can_only_watch(app, secured, tmp_path):
    """As after going back to the version before and forward again."""
    query(tmp_path, "UPDATE sessions SET verified_at = NULL")
    assert secured.get("/layout").status_code == 200
    refused = secured.get("/admin/users")
    assert refused.status_code == 403 and "Log in again" in refused.json()["detail"]
