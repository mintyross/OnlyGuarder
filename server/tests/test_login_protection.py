import re
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app import main
from app.main import create_app, describe_wait, login_wait_s

ADMIN = "correct-horse-battery"
VIEWER = "viewer-password-1"


@pytest.fixture
def app(tmp_path):
    return create_app(data_dir=tmp_path, admin_password=ADMIN, admins_need_second_factor=False)


def log_in(client, password=ADMIN, username="admin"):
    return client.post("/login", json={"username": username, "password": password})


def trusted(app, password=ADMIN, username="admin"):
    client = TestClient(app)
    assert log_in(client, password, username).status_code == 200
    return client


def fail(client, times, username="admin"):
    for _ in range(times):
        assert log_in(client, "nope", username).status_code == 401


def query(tmp_path, sql, params=()):
    with closing(sqlite3.connect(tmp_path / "onlyguarder.sqlite3")) as db, db:
        return db.execute(sql, params).fetchall()


def let_time_pass(tmp_path, seconds):
    query(tmp_path, "UPDATE login_attempts SET last_failure_at = last_failure_at - ?", (seconds,))


def add_viewer(admin, username="viewer"):
    response = admin.post("/admin/users", json={"username": username, "password": VIEWER, "is_admin": False})
    assert response.status_code == 200
    return response.json()["id"]


# Waits

def test_waits_grow_and_stop_at_fifteen_minutes():
    assert [login_wait_s(n) for n in range(0, 14)] == [0] * 6 + [30, 60, 120, 240, 480, 900, 900, 900]


@pytest.mark.parametrize("seconds, text", [
    (0.2, "1 second"), (29.1, "30 seconds"), (60, "60 seconds"), (61, "2 minutes"), (900, "15 minutes"),
])
def test_wait_is_described_rounded_up(seconds, text):
    assert describe_wait(seconds) == text


def test_sixth_wrong_password_starts_a_wait(app, tmp_path):
    stranger = TestClient(app)
    fail(stranger, 6)
    response = log_in(stranger)
    assert response.status_code == 429
    assert re.fullmatch(r"Too many wrong tries\. Try again in (2\d|30) seconds\.", response.json()["detail"])
    assert 0 < int(response.headers["Retry-After"]) <= 30
    let_time_pass(tmp_path, 31)
    assert log_in(stranger).status_code == 200


def test_tries_during_a_wait_do_not_make_it_longer(app, tmp_path):
    stranger = TestClient(app)
    fail(stranger, 6)
    for _ in range(5):
        assert log_in(stranger, "nope").status_code == 429
    assert query(tmp_path, "SELECT failures FROM login_attempts") == [(6,)]


def test_next_mistake_after_a_wait_doubles_it(app, tmp_path):
    stranger = TestClient(app)
    fail(stranger, 6)
    let_time_pass(tmp_path, 31)
    fail(stranger, 1)
    let_time_pass(tmp_path, 31)
    assert log_in(stranger).status_code == 429
    let_time_pass(tmp_path, 30)
    assert log_in(stranger).status_code == 200


def test_login_clears_the_count(app):
    client = TestClient(app)
    fail(client, 5)
    assert log_in(client).status_code == 200
    fail(client, 5)
    assert log_in(client).status_code == 200


def test_a_day_without_mistakes_clears_the_count(app, tmp_path):
    stranger = TestClient(app)
    fail(stranger, 6)
    let_time_pass(tmp_path, 24 * 3600)
    fail(stranger, 5)
    assert log_in(stranger).status_code == 200


def test_waits_survive_a_restart(app, tmp_path):
    fail(TestClient(app), 6)
    assert log_in(TestClient(create_app(data_dir=tmp_path))).status_code == 429


def test_a_clock_set_back_does_not_lock_anyone_out(app, tmp_path):
    fail(TestClient(app), 6)
    let_time_pass(tmp_path, -365 * 24 * 3600)
    assert log_in(TestClient(app)).status_code == 200


def test_logins_sent_together_cannot_pass_the_limit(app, tmp_path, monkeypatch):
    checked = []

    def slow_check(password, stored):
        checked.append(password)
        time.sleep(0.02)
        return False

    monkeypatch.setattr(main, "verify_password", slow_check)
    with ThreadPoolExecutor(12) as pool:
        codes = list(pool.map(lambda _: log_in(TestClient(app), "nope").status_code, range(40)))
    assert set(codes) <= {401, 429}
    assert len(checked) <= 6
    assert query(tmp_path, "SELECT failures FROM login_attempts") == [(len(checked),)]


def test_login_that_queued_for_the_database_still_has_to_wait(app, tmp_path):
    """The sixth mistake is saved while another login waits for the database, so it is newer than that login."""
    fail(TestClient(app), 5)
    with closing(sqlite3.connect(tmp_path / "onlyguarder.sqlite3")) as db, ThreadPoolExecutor(1) as pool:
        db.execute("BEGIN IMMEDIATE")
        queued = pool.submit(lambda: log_in(TestClient(app)).status_code)
        time.sleep(0.5)
        db.execute("UPDATE login_attempts SET failures = 6, last_failure_at = ?", (time.time(),))
        db.commit()
        assert queued.result() == 429


# Trusted and unknown devices

def test_stranger_cannot_lock_out_a_trusted_device(app):
    phone = trusted(app)
    fail(TestClient(app), 6)
    assert log_in(TestClient(app)).status_code == 429
    assert log_in(phone).status_code == 200


def test_login_of_a_trusted_device_does_not_end_the_strangers_wait(app):
    phone = trusted(app)
    fail(TestClient(app), 6)
    assert log_in(phone).status_code == 200
    assert log_in(TestClient(app)).status_code == 429


def test_trusted_devices_have_separate_limits(app):
    phone, computer = trusted(app), trusted(app)
    fail(phone, 6)
    assert log_in(phone).status_code == 429
    assert log_in(computer).status_code == 200
    assert log_in(TestClient(app)).status_code == 200


def test_other_accounts_are_not_affected(app):
    add_viewer(trusted(app))
    fail(TestClient(app), 6)
    assert log_in(TestClient(app), VIEWER, "viewer").status_code == 200


def test_device_is_trusted_only_for_the_accounts_used_on_it(app):
    add_viewer(trusted(app))
    viewer = trusted(app, VIEWER, "viewer")
    fail(TestClient(app), 6)
    assert log_in(viewer).status_code == 429


def test_shared_computer_is_trusted_for_each_of_its_accounts(app):
    computer = trusted(app)
    add_viewer(computer)
    assert log_in(computer, VIEWER, "viewer").status_code == 200
    stranger = TestClient(app)
    fail(stranger, 6)
    fail(stranger, 6, "viewer")
    assert log_in(computer).status_code == 200
    assert log_in(computer, VIEWER, "viewer").status_code == 200


def test_logout_keeps_the_device_trusted(app):
    phone = trusted(app)
    phone.post("/logout")
    fail(TestClient(app), 6)
    assert phone.get("/layout").status_code == 401
    assert log_in(phone).status_code == 200


def test_trusted_cookie_does_not_log_anyone_in(app):
    phone = trusted(app)
    other = TestClient(app, cookies={main.TRUSTED_COOKIE: phone.cookies[main.TRUSTED_COOKIE]})
    assert other.get("/layout").status_code == 401


def test_made_up_cookie_is_not_trusted_and_is_replaced(app):
    made_up = {"Cookie": f"{main.TRUSTED_COOKIE}=made-up"}
    client = TestClient(app, headers=made_up)
    assert log_in(client).status_code == 200
    assert client.cookies[main.TRUSTED_COOKIE] != "made-up"
    fail(TestClient(app), 6)
    assert log_in(TestClient(app, headers=made_up)).status_code == 429


def test_cookie_works_over_plain_http(app):
    response = log_in(TestClient(app))
    cookies = response.headers.get_list("set-cookie")
    assert len(cookies) == 2
    for cookie in cookies:
        assert "Secure" not in cookie
        assert "HttpOnly" in cookie
        assert "samesite=strict" in cookie.lower()


def test_device_token_is_stored_as_a_hash(app, tmp_path):
    token = trusted(app).cookies[main.TRUSTED_COOKIE]
    assert query(tmp_path, "SELECT token_hash FROM trusted_devices") == [(main.hash_token(token),)]


def test_first_setup_makes_the_device_trusted(tmp_path):
    app = create_app(data_dir=tmp_path)
    client = TestClient(app)
    client.post("/admin/setup", json={"setup_code": app.state.setup_code, "password": ADMIN})
    fail(TestClient(app), 6)
    assert log_in(client).status_code == 200


def test_new_password_ends_the_trust_of_other_devices(app, tmp_path):
    here, other = trusted(app), trusted(app)
    new = "another-password-1"
    assert here.put("/admin/users/1", json={"password": new}).status_code == 200
    fail(TestClient(app), 6)
    assert log_in(other, new).status_code == 429
    assert log_in(here, new).status_code == 200


def test_deleting_an_account_removes_its_devices(app, tmp_path):
    admin = trusted(app)
    user_id = add_viewer(admin)
    trusted(app, VIEWER, "viewer")
    admin.delete(f"/admin/users/{user_id}")
    assert query(tmp_path, "SELECT user_id FROM trusted_devices") == [(1,)]


# Names without an account

def test_unknown_names_behave_like_real_ones(app, monkeypatch):
    client = TestClient(app)
    monkeypatch.setattr(main, "describe_wait", lambda seconds: "a moment")
    answers = []
    for name in ("admin", "nobody"):
        wrong = log_in(client, "nope", name)
        fail(client, 5, name)
        waiting = log_in(client, "nope", name)
        answers.append([(reply.status_code, reply.json()) for reply in (wrong, waiting)])
    assert answers[0] == answers[1]
    assert [status for status, _ in answers[0]] == [401, 429]
    assert log_in(client, "nope", "NOBODY").status_code == 429


def test_password_is_checked_for_unknown_names_too(app, monkeypatch):
    checked = []
    monkeypatch.setattr(main, "verify_password", lambda password, stored: checked.append(stored))
    log_in(TestClient(app), "nope", "nobody")
    assert checked == [main.UNUSED_PASSWORD_HASH]


def test_records_of_unknown_names_are_limited(app, tmp_path, monkeypatch):
    monkeypatch.setattr(main, "MAX_UNKNOWN_NAMES", 3)
    monkeypatch.setattr(main, "verify_password", lambda password, stored: False)
    client = TestClient(app)
    fail(client, 1)
    for number in range(6):
        fail(client, 1, f"name-{number}")
    assert query(tmp_path, "SELECT has_account, COUNT(*) FROM login_attempts GROUP BY has_account") == [(0, 3), (1, 1)]


def test_typed_names_are_not_stored_in_readable_form(app, tmp_path):
    fail(TestClient(app), 1, "secret-typed-as-name")
    assert "secret-typed-as-name" not in str(query(tmp_path, "SELECT * FROM login_attempts"))


# Pairing codes

def pairing_code(admin, guard="guard-1"):
    return admin.post("/admin/pairing-codes", json={"guard_id": guard}).json()["code"]


def pair(app, code, address="10.0.0.1", guard="guard-1"):
    client = TestClient(app, client=(address, 5000))
    return client.post("/pairing/complete", json={"guard_id": guard, "code": code}).status_code


def wrong(code):
    return "000000" if code != "000000" else "111111"


def test_blocked_address_does_not_stop_another_one(app):
    code = pairing_code(trusted(app))
    assert [pair(app, wrong(code)) for _ in range(6)] == [401] * 5 + [429]
    assert pair(app, code, "10.0.0.2") == 200


def test_one_phone_does_not_block_another(app):
    admin = trusted(app)
    first, second = pairing_code(admin, "guard-1"), pairing_code(admin, "guard-2")
    for _ in range(5):
        pair(app, wrong(first))
    assert pair(app, second, guard="guard-2") == 200


def test_tries_without_an_active_code_are_not_counted(app):
    admin = trusted(app)
    for _ in range(10):
        assert pair(app, "123456") == 401
    assert pair(app, pairing_code(admin)) == 200


def test_new_code_starts_again_from_zero(app):
    admin = trusted(app)
    code = pairing_code(admin)
    for _ in range(5):
        pair(app, wrong(code))
    assert pair(app, pairing_code(admin)) == 200


def test_code_dies_after_twenty_wrong_tries(app):
    code = pairing_code(trusted(app))
    for number in range(20):
        assert pair(app, wrong(code), f"10.0.0.{number // 5}") == 401
    assert pair(app, code, "10.0.0.99") == 401


# Moving over from the version before these tables existed

def test_older_database_keeps_its_users_and_sessions(app, tmp_path):
    client = trusted(app)
    for table in ("trusted_devices", "login_attempts", "pairing_attempts"):
        query(tmp_path, f"DROP TABLE {table}")
    updated = create_app(data_dir=tmp_path)
    old_session = TestClient(updated, cookies={main.SESSION_COOKIE: client.cookies[main.SESSION_COOKIE]})
    assert old_session.get("/layout").status_code == 200
    assert log_in(TestClient(updated)).status_code == 200
